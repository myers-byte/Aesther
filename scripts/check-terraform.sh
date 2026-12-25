#!/usr/bin/env bash
# Build the Terraform provider and let OpenTofu (or Terraform) make, change, import and destroy real things with it.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
work="$(mktemp -d)"
port="${PORT:-18788}"
tofu="$(command -v tofu || command -v terraform)" || { echo "install OpenTofu or Terraform" >&2; exit 1; }
export AETHER_URL="http://127.0.0.1:$port" AETHER_TOKEN="terraform-check" TF_CLI_CONFIG_FILE="$work/rc" TF_IN_AUTOMATION=1
export AETHER_OPERATOR_TOKEN="$AETHER_TOKEN"
AETHER_DATA_DIR="$work/data" AETHER_API_PORT="$port" PYTHONPATH="$root/src" python3 -m aether.api > "$work/log" 2>&1 &
server=$!
trap 'kill "$server"; wait "$server" 2>/dev/null || true; rm -rf "$work"' EXIT

(cd "$root/terraform" && go vet ./... && go build -o "$work/bin/terraform-provider-aether" .)
cat > "$work/rc" <<RC
provider_installation {
  dev_overrides { "myers-byte/aether" = "$work/bin" }
  direct {}
}
RC
for _ in $(seq 60); do curl -fs "$AETHER_URL/api/health" >/dev/null && break; sleep 0.5; done
"$tofu" -chdir="$root/terraform/examples" validate

# An empty disk is enough: what is tested here is the provider, not a guest system.
call() { curl -fsS -H "Authorization: Bearer $AETHER_TOKEN" -H "Content-Type: application/json" "$AETHER_URL$1" "${@:2}"; }
field() { python3 -c "import json,sys; print(json.load(sys.stdin)$1)"; }
mkdir -p "$work/data/images/incoming" "$work/plan"
qemu-img create -q -f qcow2 "$work/data/images/incoming/empty.qcow2" 1G
job="$(call /api/jobs -d '{"kind":"image_import","payload":{"file":"empty.qcow2","name":"empty"}}' | field "['id']")"
for _ in $(seq 60); do [[ "$(call "/api/jobs/$job" | field "['status']")" == completed ]] && break; sleep 0.5; done
image="$(call "/api/jobs/$job" | field "['result']['image']")"

write() {
  cat > "$work/plan/main.tf" <<TF
terraform {
  required_providers {
    aether = { source = "myers-byte/aether" }
  }
}
data "aether_host" "here" {}
resource "aether_network" "shop" {
  name  = "shop"
  rules = $2
}
resource "aether_secret" "password" {
  name          = "db-password"
  value         = "not-in-the-state"
  value_version = 1
  guests        = ["db"]
}
resource "aether_machine" "db" {
  name       = "db"
  image      = "$image"
  memory_mib = $1
  cpus       = 1
  disk_gib   = 4
  policy     = "offline"
  features   = jsonencode({ network = "isolated" })
}
resource "aether_guest_link" "bo" {
  label  = "Bo"
  kind   = "vm"
  item   = aether_machine.db.name
  rights = ["watch"]
  hours  = 1
  people = 1
}
output "version" { value = data.aether_host.here.version }
TF
}
cd "$work/plan"
same() { "$tofu" plan -input=false -detailed-exitcode >"$work/plan.log" 2>&1 || { cat "$work/plan.log"; echo "a second run would change something" >&2; exit 1; }; }

write 512 '["web may reach db on tcp/5432"]'
"$tofu" apply -input=false -auto-approve | tail -3
same
[[ "$(call /api/vms/db | field "['status']")" == running ]]
! grep -q "not-in-the-state" terraform.tfstate

write 768 '["web may reach db on tcp/5432", "* may reach web on tcp/443"]'
"$tofu" apply -input=false -auto-approve | tail -3
same
[[ "$(call /api/vms/db | field "['memory_mib']")" == 768 ]]

call /api/vms/db/stop -d '{}' >/dev/null # someone changes it by hand, and the next run puts it back
"$tofu" apply -input=false -auto-approve | tail -1
[[ "$(call /api/vms/db | field "['status']")" == running ]]

"$tofu" state rm aether_machine.db aether_network.shop >/dev/null
"$tofu" import -input=false aether_machine.db db >/dev/null
"$tofu" import -input=false aether_network.shop shop >/dev/null

"$tofu" destroy -input=false -auto-approve | tail -1
[[ "$(call /api/vms | field "['count']")" == 1 && "$(call /api/networks | field "['networks']")" == "[]" ]]
echo "PASS: Terraform provider"
