# Security review

## Automated, on every change

| Check | Covers | Where |
|---|---|---|
| CodeQL, extended rules | Python, JavaScript, C++, Kotlin, Rust and the workflows | `security-review.yml` |
| Fuzzing, two minutes a parser | Certificates, job requests, machines received from another computer, machine files, policies, attestation, ledger proofs, guest replies | `tests/test_fuzz.py` |
| Attack tests | Forged pairing, tampered releases, hostile guests, altered boot images, stolen quotes | `tests/` |
| Dependencies, images, secrets | Known vulnerabilities and leaked keys | `supply-chain.yml` |
| Provenance | Which commit and build made each release file | `release.yml` |

Serious CodeQL findings stop the build. Any that were judged wrong are listed with the reason in `scripts/list-findings.py`; a reviewer should check those first.

## Signed releases

`scripts/release-keys.sh` creates your keys on your computer. You give them to GitHub as secrets and commit the public half. After that, the release workflow signs the Android app and the list of files, and **refuses to publish unsigned**. Check a download with:

```bash
scripts/verify-release.sh FOLDER
gh attestation verify FILE --repo myers-byte/Aesther
```

Whoever holds the keys can publish as you. Keep the backup offline. If the Android key is lost, phones will not accept updates and people must reinstall.

## The part that needs somebody else

**No independent review has been done.** The author of a system cannot supply one, and neither can the tool that wrote its tests. This is a guide for whoever does.

Read in this order. The first items hold the most risk.

| # | Look at | Question |
|---|---|---|
| 1 | `src/aether/teleport.py`, `safe_command` | Can a paired machine make this one open a file or run a program? |
| 2 | `src/aether/federation.py` | Can anyone unpaired get an answer? Can a paired machine see another's work? |
| 3 | `src/aether/api.py`, `routes.py` | Is every change behind the operator token? Can a web page reach the API? |
| 4 | `src/aether/timelines.py`, `jobs.py` | Can an agent token run a command outside a disposable branch? |
| 5 | `src/aether/attestation.py`, `scripts/build-trusted-image.py` | Can an altered image pass? |
| 6 | `microkernel/lattice/src/memory.rs` | Can a machine keep a page after it was given to another? |
| 7 | `src/aether/images.py`, `add` and `inspect` | Can an imported disk or OVA make QEMU open another file? |
| 8 | `src/aether/warden.py`, `ledger.py` | Can a guest run against its policy, or history change without a trace? |
| 9 | `src/aether/modelgate.py` | Can a guest reach anything but its own gate? |
| 10 | `microkernel/user/src/drivers.rs` | There is no IOMMU. What can a hostile driver do? |
| 11 | `android/app/src/main/java/com/aether/device/DeviceBridge.kt` | What can the page ask the app to do? |
| 12 | `src/aether/hostctl.py` | Runs as root. Is every device address checked? |

Known weaknesses, stated so nobody has to find them:

- Someone with full control of this computer can write a whole new ledger. Only a signed head kept elsewhere shows it.
- `qemu-img` parses imported disks. It runs with little memory and time, but not in a sandbox.
- A paired machine with `receive_checkpoint` can send a guest that then runs here. Its description is rebuilt from an allowlist, but the guest itself is whatever they sent.
- Guest disk keys are stored on the same computer as the disks.
- Checkpoints contain guest memory, including secrets.
- One operator, no user accounts, no rate limit on token guesses beyond the token's length.
- QEMU is a large program that has had escapes. Keep it updated.

A reviewer should record the commit, what was read, what was tried and what was found. Put the signed result in `docs/reviews/` and only then change the register.
