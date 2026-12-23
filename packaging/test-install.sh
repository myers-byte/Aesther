#!/usr/bin/env bash
# Install, use, upgrade and remove the package on a throwaway systemd machine.
set -euo pipefail
[ "${AETHER_DISPOSABLE_MACHINE:-}" = 1 ] || { echo "This removes any installed aether package. Set AETHER_DISPOSABLE_MACHINE=1 on a throwaway machine." >&2; exit 2; }
DEB="$(realpath "$1")"
API=http://127.0.0.1:8787
trap 'status=$?; [ $status = 0 ] || { sudo journalctl -u aether-control --no-pager -n 60; sudo cat /var/lib/aether/vms/features/tpm.log /var/lib/aether/vms/*/tpm.log 2>/dev/null; sudo dmesg | grep -i apparmor | tail -5; }; exit $status' EXIT

ok() { echo "ok: $*"; }
field() { python3 -c 'import json,sys; value=json.load(sys.stdin)
for key in sys.argv[1].split("."): value=value[key]
print(value)' "$1"; }
healthy() { curl --silent --fail --retry 30 --retry-delay 1 --retry-all-errors "$API/api/health" >/dev/null; }
post() {
  local answer
  answer="$(curl --silent --show-error --fail-with-body -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d "$2" "$API$1")" || { echo "$1 was refused: $answer" >&2; return 1; }
  echo "$answer"
}
run_job() {
  local id status
  id="$(post /api/jobs "$1" | field id)"
  for _ in $(seq 60); do
    status="$(curl --silent -H "Authorization: Bearer $TOKEN" "$API/api/jobs/$id" | field status)"
    case "$status" in completed) return 0 ;; failed | cancelled) break ;; esac
    sleep 0.5
  done
  echo "job $1 ended as $status" >&2
  return 1
}

sudo apt-get install -y "$DEB"
healthy
ok "installed and running on a clean machine"
TOKEN="$(sudo sed -n 's/^AETHER_OPERATOR_TOKEN=//p' /etc/aether/aether.env)"
test ${#TOKEN} = 64
test "$(sudo stat -c '%a %U' /etc/aether/aether.env)" = "600 root"
test "$(ps -o user= -p "$(systemctl show -P MainPID aether-control)")" = aether
sudo aether doctor
ok "own account, private token, doctor passes"
test "$(curl --silent -o /dev/null -w '%{http_code}' -d '{}' "$API/api/jobs")" = 401
ok "changes without the token are refused"

run_job '{"kind":"workspace_write","payload":{"path":"kept.txt","content":"kept"}}'
ok "a job wrote a file"
post /api/vms/default/start '{}' >/dev/null 2>&1 && { echo "a guest started without a disk" >&2; exit 1; }
post /api/vm/disk '{"size_gib":4}' >/dev/null
post /api/vms/default/features '{"tpm":true}' >/dev/null
post /api/vms/default/start '{"memory_mib":512,"cpus":1}' >/dev/null
GUEST="$(curl --silent "$API/api/vm" | field pid)"
ok "a guest with its own TPM is running as process $GUEST"
post /api/vms/default/set-cpu '{"cpu_percent":50}' >/dev/null
GROUP="/sys/fs/cgroup$(cut -d: -f3 "/proc/$GUEST/cgroup")"
test "$(basename "$GROUP") $(sudo cat "$GROUP/cpu.max")" = "guest-default 50000 100000"
ok "the kernel limits the guest to half a processor"
sudo aether fence default on | grep -q '"fenced": true'
sudo aether fence default off | grep -q '"fenced": false'
ok "the guest's network can be fenced off and restored"

sudo systemctl kill --kill-whom=main --signal=KILL aether-control
sleep 3
healthy
test "$(curl --silent "$API/api/vm" | field pid)" = "$GUEST"
ok "after a crash the service restarts and still manages the guest"

NEXT="$(mktemp -d)"
dpkg-deb --raw-extract "$DEB" "$NEXT/tree"
sed -i 's/^Version: .*/&+upgrade/' "$NEXT/tree/DEBIAN/control"
dpkg-deb --root-owner-group --build "$NEXT/tree" "$NEXT/next.deb" >/dev/null
sudo apt-get install -y "$NEXT/next.deb"
healthy
test "$(sudo sed -n 's/^AETHER_OPERATOR_TOKEN=//p' /etc/aether/aether.env)" = "$TOKEN"
test "$(curl --silent "$API/api/vm" | field pid)" = "$GUEST"
run_job '{"kind":"workspace_read","payload":{"path":"kept.txt"}}'
ok "upgraded with the guest, token and data intact"
sudo apt-get install -y --allow-downgrades "$DEB"
healthy
run_job '{"kind":"workspace_read","payload":{"path":"kept.txt"}}'
ok "rolled back to the earlier package with data intact"

BACKUP="$(sudo aether backup)"
run_job '{"kind":"host_snapshot","idempotency_key":"after-backup"}'
if sudo aether restore "$BACKUP" 2>/dev/null; then echo "restore ran under a live service" >&2; exit 1; fi
sudo systemctl stop aether-control
sudo aether restore "$BACKUP"
sudo systemctl start aether-control
healthy
test "$(curl --silent "$API/api/jobs" | grep -c after-backup)" = 0
ok "backup restored; restore is refused while the service runs"

sudo kill "$GUEST"
sudo apt-get remove -y aether
! systemctl is-active --quiet aether-control
sudo test -f /var/lib/aether/workspace/files/kept.txt
sudo apt-get purge -y aether
! test -e /etc/aether
! grep -qs aether /etc/apparmor.d/local/usr.bin.swtpm
sudo test -f /var/lib/aether/workspace/files/kept.txt
ok "removed; user data kept until deleted by hand"
echo "PASS: install, crash recovery, upgrade, rollback, restore and removal"
