#!/usr/bin/env python3
"""Print every finding in a folder of CodeQL results. Exit 1 if one is serious (7.0 or more out of 10)."""

import json
import sys
from pathlib import Path

serious = 0
files = sorted(Path(sys.argv[1]).rglob("*.sarif"))
if not files:
    raise SystemExit("no results were found")
for file in files:
    for run in json.loads(file.read_text())["runs"]:
        parts = [run["tool"]["driver"], *run["tool"].get("extensions", [])]
        rules = {rule["id"]: rule for part in parts for rule in part.get("rules", [])}
        print(f"{file.name}: {len(run['results'])} findings from {len(rules)} rules")
        for item in run["results"]:
            score = float(rules.get(item["ruleId"], {}).get("properties", {}).get("security-severity", 0))
            place = item["locations"][0]["physicalLocation"]
            dismissed = bool(item.get("suppressions"))
            serious += score >= 7 and not dismissed
            line = place.get("region", {}).get("startLine", 0)
            text = " ".join(item["message"]["text"].split())[:200]
            print(f"  {score:4} {item['ruleId']} {place['artifactLocation']['uri']}:{line} {text}")
sys.exit(bool(serious))
