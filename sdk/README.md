# Client libraries

All do the same three things: call any route, act on a guest, and run a job to its end. The API describes itself at `/api/openapi.json` (OpenAPI 3.1), so other languages can generate a client.

| Language | Use |
|---|---|
| Python | `from aether.client import Client`, installed with AETHER |
| TypeScript | `sdk/typescript/aether.ts`; Node 22.18 or a browser, no dependencies |
| Go | `sdk/go`; standard library only |
| Rust | `sdk/rust`; loopback only |
| C | `sdk/c/aether.h`; one header, needs libcurl |
| C++ | `sdk/cpp/aether.hpp`; C++17, over the C header |
| Common Lisp | `sdk/commonlisp/aether.lisp`; SBCL only, plain HTTP |
| Ansible | `sdk/ansible/library/aether_machine.py`: `ansible-playbook -M sdk/ansible/library …` |

They are used from this repository and are not published to npm, crates.io or Ansible Galaxy.
