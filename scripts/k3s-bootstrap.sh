#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
VERSION="v1.37.3+k3s1"
fail() { echo "k3s-bootstrap: $*" >&2; exit 1; }
[[ "${EUID}" -eq 0 ]] || fail "run as root; this installs a system service and writes /etc/rancher/k3s"
command -v curl >/dev/null 2>&1 || fail "curl is required"
command -v sha256sum >/dev/null 2>&1 || fail "sha256sum is required"
command -v systemctl >/dev/null 2>&1 || fail "systemd/systemctl is required"
command -v install >/dev/null 2>&1 || fail "install is required"
systemctl is-active --quiet k3s && fail "K3s is already active; refusing to alter an existing cluster"
[[ ! -e /usr/local/bin/k3s ]] || fail "/usr/local/bin/k3s already exists; refusing to replace an existing installation"
[[ ! -e /etc/rancher/k3s/config.yaml ]] || fail "/etc/rancher/k3s/config.yaml already exists; refusing to overwrite cluster configuration"
case "$(uname -m)" in
  x86_64|amd64)
    ASSET="k3s"
    SHA256="08ff1663d3e1aa392785c3d8928a33b296ccb6753037e00b490ce35a9810ec3c"
    ;;
  aarch64|arm64)
    ASSET="k3s-arm64"
    SHA256="7bbdc4f00188922273a26ab6309a9faa5ae197bd9665a2c30f9449a51693af84"
    ;;
  *) fail "supported K3s bootstrap architectures are x86_64 and aarch64" ;;
esac
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
ENCODED_VERSION="${VERSION//+/%2B}"
URL="https://github.com/k3s-io/k3s/releases/download/${ENCODED_VERSION}/${ASSET}"
curl --fail --location --silent --show-error --retry 3 "$URL" -o "$TMP/k3s"
printf '%s  %s\n' "$SHA256" "$TMP/k3s" | sha256sum --check --status || fail "K3s release binary SHA-256 mismatch"
install -D -m 0755 "$TMP/k3s" /usr/local/bin/k3s
if [[ ! -e /usr/local/bin/kubectl && ! -L /usr/local/bin/kubectl ]]; then
  ln -s /usr/local/bin/k3s /usr/local/bin/kubectl
fi
command -v kubectl >/dev/null 2>&1 || fail "kubectl shim could not be installed"
install -d -m 0700 /etc/rancher/k3s
cat > "$TMP/config.yaml" <<'YAML'
write-kubeconfig-mode: "0600"
secrets-encryption: true
cluster-init: true
disable:
  - traefik
  - servicelb
etcd-snapshot-schedule-cron: "0 */6 * * *"
etcd-snapshot-retention: 14
YAML
install -m 0600 "$TMP/config.yaml" /etc/rancher/k3s/config.yaml
cat > "$TMP/k3s.service" <<'UNIT'
[Unit]
Description=Lightweight Kubernetes (AETHER self-hosted K3s)
Documentation=https://docs.k3s.io/
Wants=network-online.target
After=network-online.target

[Install]
WantedBy=multi-user.target

[Service]
Type=notify
EnvironmentFile=-/etc/systemd/system/k3s.service.env
KillMode=process
Delegate=yes
# K3s manages containerd, kubelet and the Kubernetes control plane.
LimitNOFILE=1048576
LimitNPROC=infinity
LimitCORE=infinity
TasksMax=infinity
TimeoutStartSec=0
Restart=always
RestartSec=5s
ExecStart=/usr/local/bin/k3s server
UNIT
install -m 0644 "$TMP/k3s.service" /etc/systemd/system/k3s.service
systemctl daemon-reload
systemctl enable --now k3s
ready=0
for _ in $(seq 1 120); do
  if /usr/local/bin/k3s kubectl get nodes --no-headers 2>/dev/null | grep -q .; then
    ready=1
    break
  fi
  sleep 5
done
[[ "$ready" == 1 ]] || fail "K3s API did not become ready; inspect journalctl -u k3s"
 /usr/local/bin/k3s kubectl wait nodes --all --for=condition=Ready --timeout=300s
echo "K3s ${VERSION} is installed and Ready on this self-hosted node."
echo "Kubeconfig: /etc/rancher/k3s/k3s.yaml (root-only; copy securely if an operator account needs access)."
echo "Default local-path storage remains enabled; Traefik and ServiceLB are disabled."
echo "Protect TCP/6443 with host firewall rules. This bootstrap does not expose a public ingress."
echo "K3s server is single-node; HA requires a separately designed embedded-etcd cluster."
