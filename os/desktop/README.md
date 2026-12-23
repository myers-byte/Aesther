# AetherOS Desktop profile

The existing Buildroot image remains the compact appliance/VM kernel baseline. This separate Debian-family workstation profile provides a complete graphical desktop without pretending Buildroot's minimal BusyBox image is a full workstation.

Target packages: systemd, XFCE4, LightDM, Firefox ESR, NetworkManager, PipeWire, QEMU/KVM tools, virt-manager, Python control plane, and the Aether dashboard. Use Debian stable repositories and pin package versions in production image pipelines.

The host dashboard is loopback-only by default (127.0.0.1:8787). A remote bind needs an operator token, TLS certificates and an explicit opt-in; see [SECURITY.md](../../SECURITY.md).

Run `scripts/install-desktop.sh` inside a Debian/Ubuntu guest. This configures packages on the running guest; it does not create a bootable ISO by itself.
