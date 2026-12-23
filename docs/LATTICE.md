# Lattice, the forking hypervisor

Lattice is a small hypervisor for ARM64, written from scratch in Rust. It does not use Linux, KVM or QEMU's virtual machine support. It runs below every operating system and does one unusual thing: **a running computer can ask for a copy of itself.**

The copy starts at the same instruction with the same memory. Nothing is copied until one side changes it, so a fork takes microseconds to milliseconds and costs only the pages that differ. Programs have worked this way since the 1970s. Lattice does it to whole computers, including Linux with everything in it.

Research systems and Firecracker snapshots have related ideas. What is unusual here is that the machine asks from inside, and gets the answer as `fork()` does: the original learns its copies' numbers, and each copy learns that it is one.

## What runs side by side

| Machine | Purpose |
|---|---|
| Linux (the AetherOS kernel, unchanged) | Forks itself six times. Each copy changes 1 MiB; none sees another's changes |
| The AETHER microkernel, unchanged | Shows that different systems share one processor |
| Five hostile programs | Read another machine, write the interrupt hardware, switch the computer off, take all memory, never stop |

All five are stopped or contained, and every page is returned at the end.

## Measured

On an emulated processor, which is much slower than a real one:

| | |
|---|---|
| Fork a running Linux | 0.4 to 2.6 ms |
| Memory a fork copies | Under a tenth of the computer |
| Memory left behind | 0 pages |

## Run it

```bash
microkernel/build.sh
qemu-system-aarch64 -machine virt,virtualization=on,gic-version=2 -cpu cortex-a57 -m 1024 -nographic \
  -kernel microkernel/target/aarch64-unknown-none-softfloat/release/aether-lattice
```

With Linux inside, use `aether qualify run`, or [test it on a phone](PHONE-TEST.md).

A program in a machine that is allowed to fork prints `ESC ] aether;fork BEL` to its console. The original reads back the copy's number, such as `m07`. The copy reads `copy`.

## Limits

- One processor, up to 16 machines and 512 MiB for all of them.
- Machines have a console, timer and interrupts, but no disk or network. Use [QEMU guests](VIRTUAL-MACHINE.md) for daily work.
- It needs the processor's hypervisor level (EL2). Phones keep that for themselves, so on a phone it runs inside QEMU. It has not run on a physical board.
- It is for ARM64 only. On Intel and AMD it also runs inside QEMU.
- It has not been reviewed by anyone else. Do not rely on it to separate people who distrust each other.
