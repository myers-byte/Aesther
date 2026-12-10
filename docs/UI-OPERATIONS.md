# Aether Control Center

Run with `python -m aether.api`, then open http://127.0.0.1:8787.

The UI reads `GET /api/health`, `/api/host`, `/api/capabilities`, `/api/architecture`, and `/api/jobs`.

UI action buttons submit only named, allowlisted action records through `POST /api/actions`. They do not execute shell commands or privileged operations in the HTTP request. This is deliberate: production operation dispatch requires an authenticated local service, policy review, privilege separation, and an audit trail. The current API binds to loopback only.


## Operator authentication and audit

Set a high-entropy `AETHER_OPERATOR_TOKEN` in the service environment before starting the API or Compose profile. The dashboard sends it as an HTTP Bearer token for POST operations; it is held only in the current page and is not written to browser storage. If the variable is absent, POST operations fail closed with HTTP 503; an invalid token receives HTTP 401. Cross-origin POSTs remain rejected. The API exposes a bounded, read-only audit feed at `/api/audit`, recording job/action requests and authentication failures without recording the token. This protects the request/queue surface only: no privileged host executor is enabled, and the service must remain loopback-only until a separate TLS and identity deployment is reviewed.
