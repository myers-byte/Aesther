# QEMU TCG and QMP smoke test

Run `python3 scripts/qemu-tcg-smoke.py` on a Linux host with `qemu-system-x86_64` installed.

The test launches a minimal Q35 machine with TCG, no guest disk and no guest OS. It connects to a temporary Unix QMP socket, negotiates QMP, checks the paused state, resumes the VM, verifies the running state, and exits cleanly. It does not modify host settings or require /dev/kvm.

This validates the portable TCG/QMP control path only. KVM acceleration requires a separate self-hosted runner with accessible /dev/kvm. A bootable guest test is a separate acceptance gate.


## KVM hardware gate

The portable workflow runs with `accel=tcg` and proves QMP launch, pause, resume and quit without a guest OS. To test hardware acceleration, register a dedicated Linux GitHub Actions runner labelled `self-hosted`, `linux`, `kvm`, install `qemu-system-x86`, and grant that runner account read/write access to `/dev/kvm`. Then manually dispatch `.github/workflows/kvm-selfhosted.yml`. It fails closed when `/dev/kvm` is absent or inaccessible. A successful KVM smoke proves the hypervisor path on that runner only; it does not prove GPU passthrough or real-time latency.
