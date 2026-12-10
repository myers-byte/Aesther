# Engine registry

| Engine | Implementation | Status | CLI / UI | Fallback |
|---|---|---|---|---|
| OS | Buildroot x86_64/AArch64/RISC-V configs | Partial | make os AETHER_ARCH=... | host Linux |
| VM | QEMU + QMP | Partial | make vm-run; limited dashboard | TCG |
| UI | local dashboard + XFCE installer | Partial | make api / make desktop | CLI |
| Browser | Chromium/Firefox profile script | Partial | make browser | host browser |
| Microsoft apps | Microsoft 365 web-app launcher | Partial | make microsoft-webapps | browser tabs |
| Developer | Devcontainer + SDK profile | Partial | make devsdk | host SDK |
| Engineering | apt package profile | Partial | make engineering | host apps |
| Architecture/BIM | base CAD only | Partial | engineering profile | host apps |
| AI | Ollama CPU profile + checks | Partial | make ai | CPU |
| Agents | allowlisted SQLite job API and worker | Partial | make agents / make workers | manual CLI |
| CPU workers | local read-only job worker | Partial | make workers | host processes |
| GPU workers | detection only | Partial | make workers GPU=auto | CPU |
| Gaming | dependency preflight | Partial | make gaming | host desktop |
| Real-time | kernel fragment + cyclictest | Partial | make rt-bench | normal scheduler |
| Security | SBOM + OPA policy/preflight | Partial | make security | manual audit |
| Observability | Compose services | Partial | docker compose --profile meta up | logs |
| Benchmarks | CPU/storage/RT subset | Partial | make bench | skip missing tools |
| Backup | offline disk copy | Partial | make backup / make restore | manual copy |
| Update | no transactional updater | Missing | planned | rebuild image |
| Meta tuning | read-only observer | Partial | make meta | no actuation |
