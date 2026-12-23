# AETHER microkernel

A small standalone ARM64 kernel in Rust. It runs by itself on QEMU's `virt` board and does not use Linux.

A microkernel keeps almost everything outside the kernel. This one provides only:

- **Isolation:** each task has its own memory, enforced by the processor.
- **Capabilities:** a task can touch only what it was explicitly given. Rights can be narrowed, passed on and taken back.
- **Messages:** tasks call each other through endpoints.
- **CPU budgets:** a task that never stops cannot starve the others.
- **Interrupts:** delivered to drivers as messages.

## Drivers

Drivers are ordinary programs. Each can reach one device and nothing else.

| Driver | Checked by |
|---|---|
| Disk (virtio) | Writing a sector, then reading it from the host |
| Network (virtio) | The gateway answers a ping |
| Random numbers (virtio) | Two reads differ |
| Clock (PL031) | Its alarm rings on time |

The kernel finds the devices when it starts. The test crashes every driver on purpose; each is restarted and works again, and the disk keeps its data.

[Lattice](../docs/LATTICE.md), the hypervisor in `lattice/`, runs this kernel beside Linux.

## Build and run

You need Rust with the `aarch64-unknown-none-softfloat` target, and `qemu-system-aarch64`.

```bash
rustup target add aarch64-unknown-none-softfloat
kernel="$(microkernel/build.sh | tail -1)"
qemu-system-aarch64 -machine virt -cpu cortex-a57 -nographic -kernel "$kernel"
```

It runs its own checks and prints `PASS`. They include six attacks, such as reading kernel memory and forging a capability, and 20,000 message round trips beside a task that spins at high priority. `tests/test_microkernel.py` runs the same thing in CI.

## Limits

- It is a working kernel to study and build on, not a replacement for Linux in AetherOS. It has no filesystem, no network stack beyond ping, and no drivers for real boards, screens or USB.
- One processor only.
- The board has no memory guard for devices (IOMMU). A crashed driver is contained; a hostile disk or network driver is not.
- Two devices that share a memory page are not used, because one driver could then reach both.
- It has not been formally verified or run on a physical board.
