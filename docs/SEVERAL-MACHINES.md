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

## How it behaves

- Both ends prove who they are with pinned certificates over TLS 1.3. A machine that is not paired cannot finish connecting.
- If a machine stops answering, its job moves to another one. **A job can therefore run twice**, so send work that is safe to repeat.
- Cancelling a job cancels it on the other machine.
- A machine sees only the jobs it sent. No machine can read another's files, open a shell or control its guests.
- Removing a machine takes effect at once.

Tested with several complete nodes on one computer, including strangers, impostors and a machine that disappears mid-job. Not yet tested between separate computers on a real network.
