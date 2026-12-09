# Aether Control Center

Run with `python -m aether.api`, then open http://127.0.0.1:8787.

The UI reads `GET /api/health`, `/api/host`, `/api/capabilities`, `/api/architecture`, and `/api/jobs`.

UI action buttons submit only named, allowlisted action records through `POST /api/actions`. They do not execute shell commands or privileged operations in the HTTP request. This is deliberate: production operation dispatch requires an authenticated local service, policy review, privilege separation, and an audit trail. The current API binds to loopback only.
