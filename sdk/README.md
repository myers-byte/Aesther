# Client libraries

All four do the same three things: call any route, act on a guest, and run a job to its end. The API describes itself at `/api/openapi.json` (OpenAPI 3.1), so other languages can generate a client.

| Language | Use |
|---|---|
| Python | `from aether.client import Client`, installed with AETHER |
| TypeScript | `sdk/typescript/aether.ts`; Node 22.18 or a browser, no dependencies |
| Go | `sdk/go`; standard library only |
| Rust | `sdk/rust`; loopback only |
| Ansible | `sdk/ansible/library/aether_machine.py`: `ansible-playbook -M sdk/ansible/library …` |

They are used from this repository and are not published to npm, crates.io or Ansible Galaxy.
