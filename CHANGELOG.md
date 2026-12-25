# Changelog

All notable changes to Aesther are documented here.

## 0.8.0

### Added
- [The console](docs/CONSOLE.md): one interface for everything, with a working page for each part, live terminals and screens, and the same on a phone. It replaces the dashboard and Studio pages.
- [The phone app](android/README.md) carries the whole system. It starts by itself and needs no Termux.
- Accounts with roles, access keys, and guest links that open one machine or tool until they end. `aether setup` shows the address for the first account.
- Every setting on one page, and a restart from the console.
- The [microkernel](microkernel/README.md) is a usable system: a shell, files that survive a power cut, TCP/IP with a web server, WebAssembly programs, and up to four processors.
- Studio runs 43 languages, from assembly, C and C++ to Common Lisp, Haskell and Python.
- [Client libraries](sdk/README.md) for C, C++ and Common Lisp.
- A [Terraform provider](terraform/README.md) and a [Kubernetes operator](docs/KUBERNETES.md#machines-as-cluster-objects).
- Private networks between guests, with rules such as `web may reach db on postgres`; stacks of several machines in one file; encrypted secrets.
- Vulnerability lookups, updates tried in a copy first, memory that follows need, alerts, traces, integrity watch, off-site backups locked against deletion, machine images in container registries, and plugins.
- Commands, builds and trials in copies of Fedora, openSUSE, Rocky, AlmaLinux and CentOS Stream, with SELinux on.

### Changed
- The first visit needs the set-up code instead of the operator token. A token you have set still works, as an admin key.
- An agent's token is told that something is not allowed (403) instead of that it is unknown (401).
- `/studio` leads to the console.

### Fixed
- The microkernel's serial line no longer goes silent when a key arrives while the last one is being read.
- Typing with a keyboard on the screen no longer doubles or loses letters in terminals.
- An idle microkernel uses about 1% of a processor instead of 50%: processors sleep until something is due.
- Every machine's details carry its own name, so a page never acts on another machine.
- The microkernel starts its random-number driver on QEMU 11, which offers a shorter queue.
- A message QEMU sends before its greeting no longer fails a command.

## 0.7.0

### Added
- [Any operating system](docs/MACHINE-FILES.md): eleven from their publishers, installers for others, compatible and retro hardware, and import from QCOW2, VMDK, VHDX, VHD, VDI, raw, ISO and OVA.
- [Machine files](docs/MACHINE-FILES.md): one file for a whole guest, with a plan before anything changes and a digest that is always the same.
- A [signed ledger](docs/LEDGER.md) of everything that changes a guest, with lineage, proofs and post-quantum signatures.
- Policies checked against the running process, processor budgets, and usage per guest.
- A local AI model for guests, with a daily limit and a filter for secrets.
- An OpenAPI 3.1 description, libraries for [four languages](sdk/README.md) and an Ansible module.
- Commands: `aether machine`, `aether os` and `aether ledger`.
- Formal models, fault injection and a [feature matrix](docs/FEATURE-MATRIX.md) of everything asked for.

### Fixed
- Guests started from a disk always have a graphics adapter. Debian 13 never started without one.
- A promote or rewind cut short by a crash no longer leaves the guest without its disk.
- **Copied and rewound KVM guests keep their own clock.** Before, a copy could hang for about as long as the original had been running. Make new checkpoints; older ones still have the wrong clock.
- A guest can be started right after its process was killed.
- Pausing waits for a busy guest's disk writes instead of giving up after 3 seconds.
- Copies start about 4 seconds sooner, because setting the clock is no longer waited for.
- Deeply nested JSON or TOML is an ordinary refusal instead of an internal error.
- Restoring a backup works when the database it replaces is damaged.

## 0.6.0

The Android app's name for updates changed, so it installs beside version 0.5.0. Remove the old one.

### Added
- [Lattice](docs/LATTICE.md), an ARM64 hypervisor in which a running computer, Linux included, can fork itself.
- [Hardware tests](docs/PHONE-TEST.md): `aether qualify` for computers and Termux, and **Test this phone** in the Android app, with a report signed by the phone's security chip.
- Guests that [heal themselves](docs/VIRTUAL-MACHINE.md#a-guest-that-heals-itself) after a crash, and a search for the checkpoint where something broke.
- [Checkpoints that move](docs/SEVERAL-MACHINES.md#move-a-running-machine) between paired computers.
- Microkernel drivers for disk, network, random numbers and clock, restarted when they crash.
- [Signed releases](docs/SECURITY-REVIEW.md#signed-releases), CodeQL, fuzzing and a guide for an independent reviewer.

### Fixed
- Branching works in folders with long names, such as Termux's on Android. It failed because Linux limits the length of socket paths.
- A late answer from a slow guest is no longer taken for the answer to the next question.
- AetherOS includes the Python module the control plane needs to start.
- STOCHASTICA shows typed settings as text, never as markup.

## 0.5.0

### Added
- [Guest hardware and live controls](docs/VIRTUAL-MACHINE.md): TPM, Secure Boot, encrypted disks, screen, CPU and disk limits, hot-add, balloon, disk growth, incremental backup, network isolation and more.
- Studio: an editor with live preview, code runs in guest copies, a live guest screen and local AI chat.
- An [AI engine](docs/AI-ENGINE.md) that runs local models on the CPU, CUDA, ROCm or Vulkan.
- [Trusted boot images](docs/TRUSTED-BOOT.md) and TPM attestation.
- A standalone [microkernel](microkernel/README.md) for ARM64.
- Managed Firecracker microVMs with snapshots.
- [Paired machines](docs/SEVERAL-MACHINES.md) that share work over mutual TLS.
- `aether host`, `watch`, `fence`, `latency`, `attest` and `node`. The `aether` command is now also inside AetherOS.
- [Jobs](docs/JOBS.md) accept details, priorities, delays, deadlines, dependencies and idempotency keys, and can be cancelled, approved and retried. Running jobs renew their lease, stop on request and return to the queue on shutdown. Existing job databases are copied, then upgraded.
- Workers can read and change files in a private workspace, and run commands in a disposable VM branch.
- An optional agent token can submit jobs but cannot approve them or control guests.
- A [Linux package](docs/INSTALL.md) for x86_64 and ARM64 with a system service, and the `aether` command: `doctor`, `image`, `backup` and `restore`.
- Releases can be started from the Actions page and carry build provenance.
- [Timelines](docs/TIMELINES.md): checkpoint a running guest, fork it, trial several changes in parallel, promote the winner into the original without a reboot, and rewind.
- The project is under the MIT licence. Releases include the source and licence texts for third-party software in the AetherOS images.
- Guests run natively on ARM64 hosts. The VM manager picks the QEMU binary, board, CPU, console, firmware and image for the host; `AETHER_VM_ARCH` overrides it. It previously supported x86_64 only.
- `scripts/android-termux.sh` installs and runs the Control Center and an ARM64 guest on Android, without root.
- The Android app opens the Control Center running on the same device.
- The release workflow builds, boot-tests and publishes the Android app, ARM64 and x86_64 images, desktop ISO and source, with checksums.

### Fixed
- Giving back memory from a guest that shares it with a checkpoint no longer damages the checkpoint.
- The AetherOS guest agent starts even if its device appears late, and the control plane starts when `/var` is empty.
- AetherOS kernels include the drivers for memory balloon, random numbers, TPM and screens, and use the processor's own encryption instructions.
- **Boot AetherOS** works on x86_64 and ARM64. Both shipped kernels lacked PCI, so guests waited forever for their disk; Kconfig had dropped the driver silently. CI missed it because the x86_64 test kernel enables PCI separately and the ARM64 test attached the disk differently. Builds now fail if a boot driver is dropped.
- Guests start on minimal QEMU installs that omit the network-boot ROM files, which guests do not use.
- AetherOS guests have networking: the kernels include the network driver and packet sockets, and the image requests an address by DHCP.
- The dashboard detects QEMU on ARM64 hosts and is usable on a phone screen.
- `make install && make verify` works on a clean checkout; the development extra now declares every test dependency.
- Reads for a guest that does not exist return 404. They previously dropped the connection.
- Actions on named guests are audited as `vm_action`. They were recorded as `bus_task_published`.
- `/api/bus/results` returns recent results per stream. It returned only the newest one.
- SQLite connections close after every operation instead of waiting for garbage collection.
- An operator token containing non-ASCII characters is rejected with 401 instead of raising.
- The chat length error states the enforced 2000-character limit.
- Buildroot download caches are restored through a per-process directory (`$$`, not a literal `$`).

### Changed
- The API is split into transport (`api.py`), routes, STOCHASTICA routes, diagnostics and supervision.
- Lint, formatting, endpoint, link and command checks run in `make verify`.

### Removed
- The STOCHASTICA v7 engines. Version 19 is the only one shipped.
- Superseded STOCHASTICA v6 and v8.2 HTML, README-only directories, an unused kernel fragment and example policy, duplicate preflight and closure scripts, redundant workflows, and documentation that duplicated or contradicted the operations manual. All remain in Git history.

### Added
- STOCHASTICA Ω v19 cognition engineering UI, temporal cognition runtime, browser acceptance coverage, and integration with the AETHER runtime.
- AETHER-VM guest and fleet foundations for x86_64 and ARM64, QEMU/KVM with QEMU/TCG fallback, an x86_64 Debian Live desktop ISO, and K3s/KubeVirt deployment manifests. The K3s base plane supports ARM64; the current KubeVirt guest profile is x86_64 only.
- NATS JetStream orchestration with bounded task payloads, retries, persisted dead-letter streams, and explicit operator-approval boundaries.
- Canonical `make verify` execution in CI, including Python compilation, shell syntax checks, and the complete test suite.
- Immutable SHA-256 image references, dependency/secret/container scanning, and SPDX SBOM provenance workflow.

### Security and reliability
- Require NATS credentials for every control-plane, agent, and CPU-worker client; Kubernetes clients use the internal CA for TLS.
- Default the API container to loopback binding; remote binding requires explicit operator authorization and TLS outside the loopback-published Compose mode.
- Keep Ollama on the internal Compose network and do not deploy Redis in the current runtime stack.
- Validate worker task payloads, bound message sizes, and reject malformed tasks rather than retrying them indefinitely.

### Validation status
- The integration candidate remains release-gated. Consult the exact-head GitHub Actions runs and the merge report before treating any feature or hardware path as verified.
- KVM, GPU/VFIO, Secure Boot, TPM measured boot, dm-verity, and physical-device behavior require validation on the target hardware. QEMU/TCG CI does not prove those hardware capabilities.

### Rollback
- For QCOW2 guests, stop the VM and use `make vm-snapshot-create NAME=before-upgrade`; verify the backup, then restore with `make vm-snapshot-restore NAME=before-upgrade`. See [the operations manual](docs/OPERATIONS-MANUAL.md#snapshot-and-restore) for the confirmation and integrity checks.
- `scripts/ostree-transaction.py` is an integration helper only. Production signed remotes and health-confirmed OSTree rollback are not complete and must not be treated as a production recovery guarantee.
- Retain persistent Compose/Kubernetes data volumes. Do not delete volumes or overwrite the previous bootable deployment during rollback.
