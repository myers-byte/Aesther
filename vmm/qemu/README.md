# QEMU backend
The current launcher supports QEMU system x86_64 with KVM auto-selection and TCG fallback. QMP is exposed through a local Unix socket. No remote QMP TCP listener is configured. virtio block/network are enabled. virtio-fs, cloud-init, SPICE/noVNC and libvirt integration remain pending.
