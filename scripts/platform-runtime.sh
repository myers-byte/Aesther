#!/usr/bin/env bash
set -euo pipefail
usage(){ echo "Usage: $0 cloud-hypervisor KERNEL DISK [VCPUS] [MEM_MIB] | firecracker KERNEL ROOTFS [VCPUS] [MEM_MIB] | virtiofs DIR SOCKET | update-status | ostree-stage REMOTE REF | rauc-info BUNDLE | rauc-install BUNDLE | secure-boot-check | build-uki KERNEL INITRD CMDLINE OUTPUT KEY CERT | verity-format DATA HASH"; }
[[ $# -ge 1 ]] || { usage >&2; exit 2; }
mode=$1; shift
need_kvm(){ [[ -c /dev/kvm && -r /dev/kvm && -w /dev/kvm ]] || { echo "$1 requires accessible /dev/kvm; no TCG fallback exists" >&2; exit 3; }; }
case "$mode" in
 cloud-hypervisor)
  [[ $# -ge 2 && $# -le 4 ]] || { usage >&2; exit 2; }; k=$1 d=$2 c=${3:-2} m=${4:-2048}
  [[ -r "$k" && -r "$d" && "$c" =~ ^[1-9][0-9]?$ && "$m" =~ ^[0-9]+$ ]] || { echo "Invalid kernel/disk/CPU/memory input" >&2; exit 2; }
  ((m>=256 && m<=1048576)) || exit 2; command -v cloud-hypervisor >/dev/null || exit 127; need_kvm Cloud-Hypervisor
  exec cloud-hypervisor --kernel "$k" --disk "path=$d" --cpus "boot=$c" --memory "size=$((m*1048576))" --serial tty --console off ;;
 firecracker)
  [[ $# -ge 2 && $# -le 4 ]] || { usage >&2; exit 2; }; k=$(realpath "$1"); d=$(realpath "$2"); c=${3:-2}; m=${4:-1024}
  [[ -r "$k" && -r "$d" && "$c" =~ ^[1-9][0-9]?$ && "$m" =~ ^[0-9]+$ ]] || exit 2; ((m>=128 && m<=1048576)) || exit 2
  for x in firecracker curl jq; do command -v "$x" >/dev/null || { echo "Missing $x" >&2; exit 127; }; done; need_kvm Firecracker
  w=$(mktemp -d "${TMPDIR:-/tmp}/aether-fc.XXXX"); s="$w/api.sock"; p=""
  cleanup(){ [[ -z "$p" ]] || { kill "$p" 2>/dev/null || true; wait "$p" 2>/dev/null || true; }; rm -rf "$w"; }; trap cleanup EXIT INT TERM
  firecracker --api-sock "$s" >"$w/log" 2>&1 & p=$!
  for _ in $(seq 1 100); do [[ -S "$s" ]] && break; sleep .05; done; [[ -S "$s" ]] || { cat "$w/log" >&2; exit 1; }
  api(){ curl -fsS --unix-socket "$s" -X PUT "http://localhost$1" -H 'Content-Type: application/json' -d "$2" >/dev/null; }
  api /machine-config "$(jq -nc --argjson c "$c" --argjson m "$m" '{vcpu_count:$c,mem_size_mib:$m}')"
  api /boot-source "$(jq -nc --arg p "$k" '{kernel_image_path:$p,boot_args:"console=ttyS0 reboot=k panic=1 pci=off"}')"
  api /drives/rootfs "$(jq -nc --arg p "$d" '{drive_id:"rootfs",path_on_host:$p,is_root_device:true,is_read_only:false}')"
  api /actions '{"action_type":"InstanceStart"}'; echo "Firecracker started; Ctrl-C stops the microVM."; wait "$p" ;;
 virtiofs)
  [[ $# -eq 2 ]] || { usage >&2; exit 2; }; d=$(realpath "$1"); s=$2
  [[ -d "$d" && "$s" = /* && ! -e "$s" ]] || { echo "Invalid directory/socket path or socket already exists" >&2; exit 2; }
  command -v virtiofsd >/dev/null || exit 127; mkdir -p "$(dirname "$s")"
  exec virtiofsd --socket-path="$s" --shared-dir="$d" --sandbox=chroot --cache=auto ;;
 update-status)
  command -v ostree >/dev/null && ostree admin status || true; command -v rauc >/dev/null && rauc status || true ;;
 ostree-stage)
  [[ $# -eq 2 ]] || { usage >&2; exit 2; }; command -v ostree >/dev/null || exit 127
  [[ "$1" =~ ^[A-Za-z0-9_.-]+$ && "$2" =~ ^[A-Za-z0-9_./:-]+$ ]] || exit 2
  ostree pull "$1" "$2"; ostree admin deploy "$1:$2"; echo "Staged; inspect ostree admin status. Reboot is not automatic." ;;
 rauc-info)
  [[ $# -eq 1 && -f "$1" ]] || exit 2; command -v rauc >/dev/null || exit 127; rauc info "$1" ;;
 rauc-install)
  [[ $# -eq 1 && -f "$1" ]] || exit 2; command -v rauc >/dev/null || exit 127; rauc info "$1"; rauc install "$1"; echo "Check rauc status; reboot is not automatic." ;;
 secure-boot-check)
  for x in ukify sbsign sbverify veritysetup cryptsetup tpm2_quote tpm2_checkquote mokutil; do command -v "$x" >/dev/null && echo "$x available" || echo "$x missing"; done ;;
 build-uki)
  [[ $# -eq 6 ]] || { usage >&2; exit 2; }; k=$1 i=$2 c=$3 o=$4 key=$5 cert=$6
  for f in "$k" "$i" "$c" "$key" "$cert"; do [[ -r "$f" && -f "$f" ]] || exit 2; done
  command -v ukify >/dev/null || exit 127; [[ "$(stat -c '%a' "$key")" == 600 ]] || { echo "Private key must be mode 0600" >&2; exit 3; }
  mkdir -p "$(dirname "$o")"; ukify build --linux="$k" --initrd="$i" --cmdline="@$c" --output="$o" --secureboot-private-key="$key" --secureboot-certificate="$cert"
  command -v sbverify >/dev/null && sbverify --list "$o" ;;
 verity-format)
  [[ $# -eq 2 && -b "$1" && -b "$2" && "$1" != "$2" ]] || exit 2
  command -v veritysetup >/dev/null || exit 127
  [[ "${AETHER_CONFIRM_DESTRUCTIVE:-}" == YES ]] || { echo "Destructive hash-device format: set AETHER_CONFIRM_DESTRUCTIVE=YES after verifying disposable devices" >&2; exit 3; }
  veritysetup format "$1" "$2" ;;
 *) usage >&2; exit 2 ;;
esac
