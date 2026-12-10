# AETHER-VM Ω³

AETHER-VM is an evolving VM and host-management platform. The integration branch preserves the existing Python control API, SQLite job store, dashboard, tests and Buildroot scaffold while adding QEMU KVM/TCG selection, QMP controls, read-only local workers, preflight tools, observability profiles, SBOM CI and subsystem launch profiles.

## Quick start

```sh
python3 -m pip install -e '.[dev]'
make verify test audit
make vm-disk
make vm-run ACCEL=auto
```

The VM disk is blank until an OS image is installed. Build AetherOS with `make os AETHER_ARCH=x86_64`; experimental Buildroot starting points are also provided for `aarch64` and `riscv64`. The latter are not boot-validated. GitHub-hosted CI uses QEMU TCG; KVM/GPU/real-time validation requires a correctly configured self-hosted machine.

## Local dashboard

Run `make api` and open http://127.0.0.1:8787. It is loopback-only and is not safe to expose to a public network. The dashboard currently provides host telemetry and allowlisted job submission, not a complete desktop or VM console.

## Optional guest profiles

- `make desktop` installs a basic XFCE/X11 desktop in a Debian/Ubuntu guest.
- `make devsdk` installs a base development SDK.
- `make engineering` installs available open CAD/scientific packages.
- `make browser` launches an isolated Chromium/Firefox profile.
- `make microsoft-webapps` creates Microsoft 365 web-app shortcuts using Edge/Chromium and your own account.
- `make workers` starts the local allowlisted SQLite worker; `make agents` prints its permitted task kinds.
- `make rt-bench` measures cyclictest where PREEMPT_RT and rt-tests are available.

## Audit before claiming completion

- `make audit` checks requirement evidence paths, not runtime readiness.
- `docs/REQUIREMENTS-MATRIX.md` lists known partial and missing areas.
- `docs/PLATFORM-LIMITS.md` records hardware and licensing constraints.
- `docs/ACCEPTANCE.md` defines evidence required for production claims.

Do not treat config files, directory names or workflow definitions as proof of hardware operation. See `docs/ROADMAP.md` for outstanding gates.
