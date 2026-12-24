# The ledger

Every change to a guest is written to one signed, append-only history: `ledger.sqlite3`. It holds the audit trail, each guest's history, what came from what, policies and usage.

| Question | Ask |
|---|---|
| What happened to this guest? | `GET /api/vms/ID/history`, also after it was erased |
| What came from this image? | `POST /api/lineage/descendants` with `{"of": "image:sha256:…"}` |
| Has anyone rewritten history? | `POST /api/ledger/verify` with a head you kept |
| Show one entry to someone, without the rest | `POST /api/ledger/prove` with `{"entry": 12}` |

## Keep a head somewhere else

`aether ledger head > head.json` writes a few lines that commit to everything so far. Save them on another computer, and check with `aether ledger verify head.json`. If anyone later changes, removes or replaces an earlier entry, checking against that copy fails, **even if they hold the signing key**.

Without a copy elsewhere, someone with full control of this computer can write a whole new history. That is the limit of any log kept in one place.

It uses the same tree as web certificate logs (RFC 6962), with Ed25519 signatures. Where OpenSSL is 3.5 or later it adds ML-DSA-65, which quantum computers are not expected to break.

## If it is damaged

AETHER refuses to act, because it could not record what it did. `queue_backup` jobs and `aether backup` copy the ledger too. Stop the service, then run `aether restore …/backups/ledger-….sqlite3`. Policies set after that backup must be set again.
