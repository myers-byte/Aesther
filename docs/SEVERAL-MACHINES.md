# Several machines

Pair AETHER machines so a job can run on whichever one is free. There is no central server: every machine is equal.

## Pair two machines

Each machine has its own certificate. Print it on both, then add each to the other.

```bash
aether node certificate > studio.pem                     # on the machine called studio
aether node add studio studio.local:8790 studio.pem      # on the other machine
aether node list
```

Set these for the service in `/etc/aether/aether.env`, then restart it:

| Setting | Meaning |
|---|---|
| `AETHER_NODE_LISTEN=0.0.0.0:8790` | Accept paired machines. Off unless set. |
| `AETHER_NODE_NAME=studio` | This machine's name. The default is its hostname. |
| `AETHER_NODE_ACCEPT=branch_command` | Also let paired machines run commands inside disposable guest copies. Off unless set. |

## Send a job

In **Jobs**, choose `remote_job`:

```json
{"kind": "branch_command", "payload": {"checkpoint": "base", "command": ["uname", "-a"]}}
```

The least busy machine that accepts the job runs it. Add `"machine": "studio"` to choose one yourself.

## Move a running machine

Checkpoint a guest, then submit a `vm_teleport` job:

```json
{"kind": "vm_teleport", "payload": {"checkpoint": "base", "machine": "studio"}}
```

Its memory, disk and processor state arrive as a checkpoint that can be branched there. It travels in 4 MiB pieces named by their content, so pieces the other computer already has are not sent.

- The receiver must set `AETHER_NODE_ACCEPT=receive_checkpoint`. **Turn it on only for machines you own.** It lets them place a whole guest on this computer.
- Both computers need the same QEMU version. Emulated guests can move between any processors. A KVM guest needs the same processor model.
- The receiver rebuilds the guest's hardware from a list it knows. Real devices, shared folders and port forwards do not travel.
- The original keeps running. Do not leave two copies of one machine in service.

## Mix processors

Intel, AMD and ARM64 computers pair with each other. Install the `amd64` or `arm64` [package](INSTALL.md) on each. A phone can join from Termux.

## How it behaves

- Both ends prove who they are with pinned certificates over TLS 1.3. A machine that is not paired cannot finish connecting.
- If a machine stops answering, its job moves to another one. **A job can therefore run twice**, so send work that is safe to repeat.
- Cancelling a job cancels it on the other machine.
- A machine sees only the jobs it sent. No machine can read another's files, open a shell or control its guests.
- Removing a machine takes effect at once.

Tested with several complete nodes on one computer, including strangers, impostors and a machine that disappears mid-job. CI also pairs an x86_64 node with an ARM64 one, each with its own network address, and has each do the other's work. The ARM64 one runs under emulation. Not yet tested between separate physical computers.
