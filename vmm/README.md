# Virtualization layer

Integrated backend: QEMU system emulation for x86_64, KVM when explicitly requested and available, or TCG fallback. The local API controls one configured VM. Disk snapshots are offline copies and require a stopped guest.

Cloud Hypervisor, Firecracker, libvirt/QMP supervision, VFIO GPU passthrough, SR-IOV, vhost-user and virtio-fs are not integrated.
