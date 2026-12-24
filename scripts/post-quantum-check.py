#!/usr/bin/env python3
"""With OpenSSL 3.5 or later: sign the ledger with ML-DSA, and agree keys between machines with ML-KEM."""

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from aether.federation import Federation
from aether.jobs import JobStore
from aether.ledger import Ledger, check_head

folder = Path(tempfile.mkdtemp())
print(subprocess.run(["openssl", "version"], capture_output=True, text=True).stdout.strip())
ledger = Ledger(folder / "ledger.sqlite3")
ledger.append("check", "one", "x")
head = ledger.signed_head()
check_head(head, list(ledger.public_keys().values()))
used = [item["algorithm"] for item in head["signatures"]]
if used != ["ED25519", "ML-DSA-65"]:
    raise SystemExit(f"FAIL: signed with {used}")
head["signatures"][1]["signature"] = head["signatures"][1]["signature"][:-8] + "AAAAAAA="
try:
    check_head(head)
except ValueError as error:
    print("ok: signed with both; a damaged ML-DSA signature is refused:", error)
else:
    raise SystemExit("FAIL: a damaged ML-DSA signature was accepted")

node = Federation(folder / "node", JobStore(folder / "jobs.sqlite3"), "here")
node.start("127.0.0.1", 8790)
seen = subprocess.run(
    ["openssl", "s_client", "-connect", "127.0.0.1:8790", "-tls1_3"],
    input="",
    capture_output=True,
    text=True,
    timeout=30,
)
node.stop()
line = next((x for x in (seen.stdout + seen.stderr).splitlines() if "group" in x.lower() or "Temp Key" in x), "")
if "MLKEM" not in line:
    raise SystemExit(f"FAIL: the machines agreed keys with: {line or seen.stderr[-500:]}")
print("ok: paired machines agree keys with", line.split(":")[-1].strip())
print("PASS")
