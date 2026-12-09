# Runbook

Create a Python 3.11+ venv, install with `make install`, run `make verify`, then `make api` and open http://127.0.0.1:8787. Run `make host-check` to inspect hardware, `make vm-disk` then `make vm-run` for a QEMU guest. Default accelerator auto chooses KVM if /dev/kvm is usable, otherwise TCG. `make os` builds the Buildroot development image on a Linux build host. Back up VM images before experiments.
