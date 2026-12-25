# AETHER microkernel

A standalone ARM64 kernel in Rust with a small live system on top. It runs by itself on QEMU's `virt` board, on up to four processors, and does not use Linux.

A microkernel keeps almost everything outside the kernel. This one provides only:

- **Isolation:** each task has its own memory, enforced by the processor.
- **Capabilities:** a task can touch only what it was explicitly given. Rights can be narrowed, passed on and taken back.
- **Messages:** tasks call each other through endpoints.
- **CPU budgets:** a task that never stops cannot starve the others.
- **Interrupts and signals:** delivered as messages, or as bits that never make the sender wait.
- **Memory:** a program asks for more while it runs, up to its own limit.
- **Several processors:** any program runs on any of them; one at a time is in the kernel. With nothing to do, they sleep until something is due.

## The live system

Start it with `-append live` and use it over the serial line. Each part is an ordinary program with only what it was given:

| Part | What it does |
|---|---|
| Shell | `ps`, files, `run`, `fetch`, `net`, and `crash NAME` to break a part and watch it come back |
| Files | Kept on the disk with checksums. A power cut leaves the old or the new contents, never a mixture |
| Network | TCP/IP, addresses by DHCP, names by DNS, and a web server on port 80 that shows the system and takes uploads |
| Apps | WebAssembly programs, one in front and one in the background, stopped with Ctrl-C |

Apps use WASI, so C, C++, Rust, Zig, Go and others can be used:

```bash
rustc --target wasm32-wasip1 -O -C strip=symbols hello.rs
curl -T hello.wasm http://127.0.0.1:8080/files/hello.wasm   # with hostfwd=tcp:127.0.0.1:8080-:80
```

Then type `run hello`. A program can read what you type, use its arguments, the clock and random numbers, and store files (`aether.store` and `aether.load`). It cannot open network connections. The web server asks for no password, so connect it only to a network you trust.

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
rustup target add aarch64-unknown-none-softfloat wasm32-unknown-unknown
kernel="$(microkernel/build.sh | tail -1)"
qemu-system-aarch64 -machine virt -cpu cortex-a57 -nographic -kernel "$kernel"
```

Without `-append live` it runs its own checks and prints `PASS`. They include six attacks, such as reading kernel memory and forging a capability, and 20,000 message round trips beside a task that spins at high priority. `tests/test_microkernel.py` runs the same thing in CI.

## Limits

- It is a working kernel to study and build on, not a replacement for Linux in AetherOS. It has no drivers for real boards, screens or USB, no folders, and files are at most 4 MiB.
- Up to four processors take turns in the kernel, which is simple but not fast on many.
- The board has no memory guard for devices (IOMMU). A crashed driver is contained; a hostile disk or network driver is not.
- Two devices that share a memory page are not used, because one driver could then reach both.
- It has not been formally verified or run on a physical board.
