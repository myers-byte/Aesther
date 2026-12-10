# Acceptance evidence
Portable CI: compile, pytest, shell syntax, QEMU TCG process and qcow2 smoke.
KVM: accessible /dev/kvm and successful guest boot on the target host.
OS: Buildroot image built, booted, serial login and service checks.
PREEMPT_RT: running RT kernel and cyclictest evidence under load.
GPU: vendor runtime and Vulkan tests; VFIO additionally requires IOMMU isolation and guest driver validation.
Security: Secure Boot chain, TPM quote verification, encrypted volume, verified rootfs, signed update and rollback tests each need separate evidence. Config declarations are not runtime proof.
