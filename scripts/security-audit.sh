#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
echo '[AETHER] non-invasive security preflight'
for tool in openssl cosign syft opa; do command -v "$tool" || echo "OPTIONAL TOOL MISSING: $tool"; done
[[ -e /sys/kernel/security/lockdown ]] && cat /sys/kernel/security/lockdown || echo 'Secure Boot lockdown status unavailable'
[[ -e /sys/firmware/efi ]] && echo 'UEFI firmware present' || echo 'UEFI firmware not detected'
[[ -e /sys/class/tpm/tpm0 ]] && echo 'TPM device present' || echo 'TPM device not detected'
[[ -e /sys/kernel/security/ima ]] && echo 'IMA securityfs present' || echo 'IMA status not detected'
echo 'This is a preflight only; it does not attest boot integrity or change security settings.'
