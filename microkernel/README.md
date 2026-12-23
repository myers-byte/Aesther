# AETHER microkernel

A small standalone ARM64 kernel in Rust. It runs by itself on QEMU's `virt` board and does not use Linux.

A microkernel keeps almost everything outside the kernel. This one provides only:

- **Isolation:** each task has its own memory, enforced by the processor.
- **Capabilities:** a task can touch only what it was explicitly given. Rights can be narrowed, passed on and taken back.
- **Messages:** tasks call each other through endpoints.
- **CPU budgets:** a task that never stops cannot starve the others.

## Build and run

You need Rust with the `aarch64-unknown-none-softfloat` target, and `qemu-system-aarch64`.

```bash
rustup target add aarch64-unknown-none-softfloat
kernel="$(microkernel/build.sh | tail -1)"
qemu-system-aarch64 -machine virt -cpu cortex-a57 -nographic -kernel "$kernel"
```

It runs its own checks and prints `PASS`. They include six attacks, such as reading kernel memory and forging a capability, and 20,000 message round trips beside a task that spins at high priority. `tests/test_microkernel.py` runs the same thing in CI.

## Limits

- It is a working kernel to study and build on, not a replacement for Linux in AetherOS. It has no drivers beyond a console and timer, no filesystem and no network.
- One processor only.
- It has not been formally verified or run on a physical board.
