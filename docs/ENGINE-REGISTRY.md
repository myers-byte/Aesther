# Engine registry

| Engine | Implementation | Status | CLI / UI | Fallback |
|---|---|---|---|---|
| OS | Buildroot x86_64 | Partial | make os | host Linux |
| VM | QEMU + QMP | Partial | make vm-run; limited dashboard | TCG |
| UI | local dashboard | Partial | make api | CLI |
| Browser | Chromium/Firefox profile script | Partial | scripts/browser-profile.sh | host browser |
| Microsoft apps | not integrated | Missing | planned | LibreOffice/OnlyOffice future |
| Developer | Devcontainer + SDK profile | Partial | devcontainer | host SDK |
| Engineering | apt package profile | Partial | install-engineering-profile.sh | host apps |
| Architecture/BIM | base CAD only | Partial | engineering profile | host apps |
| AI | Ollama CPU profile + checks | Partial | make ai | CPU |
| Agents | allowlisted SQLite job API | Partial | make agents | manual CLI |
| CPU workers | local job worker | Partial | make workers | host processes |
| GPU workers | detection only | Partial | make workers GPU=auto | CPU |
| Gaming | dependency preflight | Partial | make gaming | host desktop |
| Real-time | kernel fragment + cyclictest | Partial | make rt-bench | normal scheduler |
| Security | SBOM + policy/preflight | Partial | make security | manual audit |
| Observability | Compose services | Partial | docker compose --profile meta up | logs |
| Benchmarks | CPU/storage/RT subset | Partial | make bench | skip missing tools |
| Backup | offline disk copy | Partial | make backup | manual copy |
| Update | no transactional updater | Missing | planned | rebuild image |
| Meta tuning | read-only observer | Partial | make meta | no actuation |
