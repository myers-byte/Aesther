# AetherOS

AetherOS is the Linux guest operating-system layer for AETHER-VM Ω³. The repository currently carries two distinct image paths:

- **Buildroot x86_64 system image:** a small systemd-based control-plane image with a Linux 6.12 kernel, QEMU/virtio support and a PREEMPT_RT configuration request.
- **Debian Live desktop image:** a separate XFCE workstation image build path. Its success does not imply the Buildroot image or KVM host is validated.

## Buildroot image

On a supported Linux x86_64 build host, install the dependencies listed by the AetherOS image build GitHub Actions workflow, then run:

    ./os/build-os.sh
    python3 scripts/boot-test-buildroot.py --timeout 240 --require-assets

The build pins Buildroot 2025.02.1 and checks the final generated Linux .config, not just the requested fragment. The build fails closed unless both CONFIG_EXPERT=y and CONFIG_PREEMPT_RT=y survive Kconfig resolution. Kernel and rootfs artifacts are SHA-256 checksummed.

## Desktop image

    sudo bash os/debian-live/build.sh
    python3 scripts/boot-test-iso.py build/images/aetheros-desktop-amd64.iso

This is a separate Debian Live/XFCE image pipeline. The boot test is the acceptance gate; a successful ISO creation alone is not sufficient.

## Explicit limits

- The Buildroot image is currently x86_64. AArch64 and RISC-V configs are experimental and are not evidence of bootable images.
- PREEMPT_RT in the final kernel config is not a latency guarantee. Cyclictest/oslat measurements on target hardware are still required.
- QEMU TCG boot proves a portable emulated guest path, not KVM acceleration, VFIO, GPU passthrough or bare-metal performance.
- Secure Boot, TPM measured boot, dm-verity, LUKS, immutable/transactional updates and tested rollback are separate release gates.
- A desktop ISO must pass its own QEMU boot and desktop-service acceptance workflow before it is described as a usable desktop artifact.


Build parallelism defaults to the available CPU count. Set `AETHER_BUILD_JOBS` to a positive integer to tune memory/CPU usage; the builder refuses to delete an existing non-Git `build/buildroot` directory.
