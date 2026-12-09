# AetherOS image targets

AetherOS has two deliberately separate image tracks:

- **Buildroot appliance**: compact x86_64 VM/embedded baseline, built by `sudo bash os/build-os.sh` or the existing OS workflow.
- **Debian live desktop**: full XFCE graphical workstation ISO, built with `sudo bash os/debian-live/build.sh` after installing `live-build debootstrap squashfs-tools xorriso`.

The desktop ISO includes the repository under `/opt/aesther`, Firefox ESR, XFCE/LightDM, PipeWire, QEMU tools, virt-manager and the Aether Control Center launcher. On first desktop login, the launcher starts the loopback API and opens the dashboard.

The live image is an amd64 development image, not a Secure Boot-signed production release. Secure Boot keys, TPM enrollment, dm-verity root hash, LUKS key provisioning and measured-boot policy must be provisioned per deployment. Never represent a locally generated unsigned ISO as attested.
