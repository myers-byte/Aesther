# Agent orchestration
The current API accepts a fixed allowlist of non-privileged task kinds. It is not a general shell agent. Before adding tools, use an unprivileged account, namespace/container or Wasm sandbox, per-tool capabilities, approval for privileged actions and append-only audit storage.
