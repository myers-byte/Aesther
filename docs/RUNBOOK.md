# Runbook
Install QEMU/qemu-utils, Python 3.11+, make and pytest. Then:
```sh
python3 -m pip install -e '.[dev]'
make verify test
make vm-disk
make vm-run ACCEL=tcg
```
Use `make vm-run ACCEL=kvm` only on a Linux host with usable /dev/kvm. Build the OS with `make os`; Buildroot downloads sources and needs substantial disk, memory and time.
