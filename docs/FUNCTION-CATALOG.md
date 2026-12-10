# Function catalog

| Function | Command / endpoint | Inputs / output | Dependencies | Security |
|---|---|---|---|---|
| Host inventory | GET /api/host | host facts JSON | Python | Low; loopback |
| Health | GET /api/health | health JSON | Python | Low |
| Queue safe task | POST /api/jobs | allowlisted kind; job ID | SQLite | Medium |
| VM disk | make vm-disk | qcow2 | qemu-img | Medium |
| VM run | make vm-run ACCEL=auto|kvm|tcg | guest process | QEMU | High |
| VM lifecycle | scripts/vm-control.sh status|pause|resume|shutdown | QMP state | QEMU QMP | High |
| VM snapshot | scripts/vm-control.sh snapshot-create NAME | snapshot | qcow2/QMP | High |
| OS build | make os | Buildroot image | Buildroot | Medium |
| AI preflight | make ai AI_BACKEND=cpu|cuda|rocm|vulkan | backend status | vendor runtime | Medium |
| Agent preflight | make agents | allowlist report | Python | Medium |
| Worker preflight | make workers GPU=MODE | capability report | host drivers | Medium |
| Gaming preflight | make gaming GPU=MODE | prerequisite report | optional tools | Medium |
| Meta observation | make meta | host observation | procfs | Low |
| Benchmarks | make bench | report under build/ | stress-ng/fio/cyclictest | Medium |
| RT setup | scripts/realtime-setup.sh --print | boot arg template | CPU topology | High |
| RT benchmark | make rt-bench | cyclictest log | rt-tests | Medium |
| VM backup/restore | scripts/backup-vm.sh / restore-vm.sh | offline qcow2 copy | qemu-img | Critical |
| Requirements audit | python scripts/requirements-audit.py | structural report | Python | Low |
