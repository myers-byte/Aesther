#!/usr/bin/env python3
"""Structural audit. File presence never implies runtime validation."""
import json
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
data = json.loads((ROOT / "config/requirements.json").read_text())
missing = []
for plane in data["planes"]:
    evidence = [p for p in plane["evidence"] if (ROOT / p).exists()]
    absent = [p for p in plane["evidence"] if not (ROOT / p).exists()]
    state = plane["status"] if not absent else "missing-evidence"
    print(f"{state:18} {plane['name']}: {len(evidence)}/{len(plane['evidence'])} evidence paths")
    if absent: missing.append((plane["name"], absent))
print(f"\n{len(data['planes'])} planes inventoried; structural audit only.")
for name, paths in missing:
    print(f"  {name}: missing {', '.join(paths)}")
