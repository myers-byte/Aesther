# The virtual machine

Each guest is a full computer run by QEMU, using the processor's own virtualisation (KVM) where the host offers it. This page lists what a guest can be given and how to use it.

Open a machine in [the console](CONSOLE.md) for its screen, hardware switches and the controls below.

## Technologies

- **Tested:** an automated test ran the real thing and saw it work.
- **Starts:** an automated test starts a guest with it, but does not check its effect inside the guest.
- **Needs hardware:** the code exists and its checks are tested against stand-ins. Nobody has run it on that hardware.

| # | Technology | What it gives you | Checked |
|---|---|---|---|
| 1 | Live branching ([Timelines](TIMELINES.md)) | Copy a running guest, try changes, keep the best without a reboot | Tested |
| 2 | Virtual TPM 2.0 | A private security chip per guest | Tested |
| 3 | UEFI Secure Boot | Only signed systems start | Tested |
| 4 | Encrypted disk (LUKS) | The host sees only ciphertext in the disk file | Tested |
| 5 | Signed, verified AetherOS ([trusted boot](TRUSTED-BOOT.md)) | One changed disk block stops the boot | Tested |
| 6 | Remote attestation | A guest proves what it booted | Tested |
| 7 | Live screen, keyboard and mouse in the browser | Use a guest without a separate viewer | Tested by hand on ARM64; screen capture and input tested |
| 8 | virtio-gpu display | A fast virtual screen | Starts; login screen used by hand on ARM64 |
| 9 | Host-GPU rendering (`gpu: gl`) | The host's GPU draws the guest's 3D | Needs hardware |
| 10 | GPU and PCI passthrough (VFIO) | A guest owns a real device | Needs hardware |
| 11 | SR-IOV slices | Split one network card or GPU between guests | Needs hardware |
| 12 | NVIDIA MIG partitions | Split one GPU into isolated parts | Needs hardware |
| 13 | CPU hot-add | More processors without a restart (x86_64) | Tested |
| 14 | Memory balloon | Take unused memory back, live | Tested |
| 15 | Free page return | The guest hands back memory by itself (QEMU 8.2+) | Starts |
| 16 | Live disk growth | A bigger disk without a restart | Tested |
| 17 | Disk speed limits | Stop one guest from starving others | Tested |
| 18 | Incremental backup | Copies only changed blocks, while running | Tested |
| 19 | Disk space return (TRIM) | Deleted files free host space | Tested |
| 20 | Dedicated disk thread | Disk work off the main loop | Starts |
| 21 | CPU share limits | A hard cap on host CPU time | Tested |
| 22 | CPU pinning | Fixed host processors for steady timing | Tested |
| 23 | Isolated network and virtual cable | Cut a guest off, or unplug it live | Tested |
| 24 | eBPF network fence | The host kernel drops a guest's traffic | Tested |
| 25 | Hardware random numbers | Good randomness from the first second | Tested |
| 26 | Generation ID | A copied guest knows to renew its random numbers | Starts |
| 27 | Watchdog and crash notice | Restart a hung guest; report a kernel crash | Starts |
| 28 | Debug interrupt | Make a stuck kernel say where it is stuck | Starts |
| 29 | Shared workspace folder | Read your workspace files inside the guest | Starts |
| 30 | Firecracker microVMs | Small guests that restore from a snapshot in milliseconds | Tested on KVM |
| 31 | [Self-healing](#a-guest-that-heals-itself) | A crashed or hung guest goes back to its last healthy moment without a reboot | Tested with a real kernel crash |
| 32 | [Find when it broke](#find-when-it-broke) | Searches a guest's checkpoints for the first one where a command fails | Tested |
| 33 | [Teleport](SEVERAL-MACHINES.md#move-a-running-machine) | Send a running machine's checkpoint to another computer; only missing pieces travel | Tested between nodes; not with a live guest on two computers |
| 34 | [Lattice](LATTICE.md) | A separate hypervisor in which a running computer forks itself | Tested on an emulated processor |

## Speed

A guest cannot be faster than the computer it runs on. With KVM it comes close. These numbers are from GitHub's test machines, with the 1 GiB guests in `tests/test_kvm.py` and `scripts/firecracker-acceptance.py`:

| Measurement | Result |
|---|---|
| Processor loop: host, KVM guest, emulated guest | 0.62 s, 0.65 s, 6.86 s |
| Pause while a 1 GiB guest is checkpointed | 62 to 113 ms |
| Start a copy from a checkpoint | 279 to 423 ms |
| Restore a Firecracker microVM | 2 to 3 ms |

Without `/dev/kvm`, guests are emulated and run many times slower. `aether doctor` says which one you have.

## Choose the hardware

Stop the guest, change the switches under **Hardware**, then start it. Or use the API:

```bash
curl -H "Authorization: Bearer $AETHER_OPERATOR_TOKEN" -H 'Content-Type: application/json' \
  -d '{"tpm": true, "gpu": "virtio", "cpu_percent": 150}' \
  http://127.0.0.1:8787/api/vms/default/features
```

- `encrypted_disk` must be chosen before the disk is created. **The key is stored beside the guest's state. If you lose it, the data is gone.**
- A guest with a TPM, Secure Boot, an encrypted disk, a shared folder or a passed-through device cannot be branched, because that state lives outside its memory and disk.
- After a checkpoint, the guest shares memory with it. Changing its memory then needs QEMU 8.2 or later.

## A guest that heals itself

```bash
curl -H "Authorization: Bearer $AETHER_OPERATOR_TOKEN" -H 'Content-Type: application/json' \
  -d '{"every_s": 300, "keep": 3, "hang_after_s": 60}' http://127.0.0.1:8787/api/vms/default/guard
```

AETHER checkpoints the guest at that interval while it is healthy. If its kernel crashes, or its agent stops answering, it goes back to the last healthy checkpoint and carries on. **Work since then is lost inside the guest**, and open network connections drop.

- The broken state is kept as a checkpoint, so you can branch it and look.
- If the same checkpoint fails again, the next older one is used. When none is left, healing stops and says so. It does not hide a problem by repeating it.
- `POST …/unguard` stops it. `GET /api/guardian` shows every guarded guest and what happened.

In the acceptance test, a guest that ran out of memory and panicked was running again in 7 seconds on emulated ARM64.

## Find when it broke

Submit a `vm_when_broken` job with a guest and a command. Each checkpoint is opened as a throwaway branch and the command runs in it, until the first failure is found.

```json
{"kind": "vm_when_broken", "payload": {"vm": "default", "command": ["test", "-f", "/etc/passwd"]}}
```

## Give a guest a real device

These commands change the host, so they need root and are not part of the service.

```bash
sudo aether host list                      # devices, and what shares each isolation group
sudo aether host assign 0000:01:00.0       # detach it from the host
sudo aether host release 0000:01:00.0      # give it back
sudo aether host slice 0000:03:00.0 4      # four SR-IOV slices
sudo aether host mig --gpu 0 3g.20gb 3g.20gb
```

`assign` refuses a disk controller in use, and refuses the GPU driving your screen unless you add `--screen`. Then list the address under `pci_devices` for the guest.

## Watch and fence

```bash
sudo aether watch --seconds 5              # which processes ask most of the kernel
sudo aether fence default on               # drop all of a guest's network traffic
sudo aether latency --seconds 60 --budget-us 100
```

`latency` measures how late the kernel wakes a real-time task. It fails if the worst case is above the budget. A pass describes that computer, under that load, for that long. **It is a measurement, not a guarantee.**
