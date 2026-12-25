#!/usr/bin/env python3
"""Print every finding in a folder of CodeQL results. Exit 1 if one is serious (7.0 or more out of 10)."""

import json
import sys
from pathlib import Path

# Findings that were read and are wrong. Each needs a reason a reviewer can check.
ACTIVITY = "android/app/src/main/java/com/aether/device/MainActivity.kt"
PACKAGED = (
    "the app shows only its own packaged pages and the AETHER inside it at 127.0.0.1; every other address is refused"
)
ACCEPTED = {
    ("java/android/webview-addjavascriptinterface", ACTIVITY): PACKAGED,
    ("java/android/websettings-javascript-enabled", ACTIVITY): PACKAGED,
    ("js/biased-cryptographic-random", "stochastica/engineering.html"): (
        "it counts how often each random byte occurs to estimate entropy; no random value is made from the result"
    ),
}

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
            reason = ACCEPTED.get((item["ruleId"], place["artifactLocation"]["uri"]))
            serious += score >= 7 and not reason
            line = place.get("region", {}).get("startLine", 0)
            text = " ".join(item["message"]["text"].split())[:200]
            print(f"  {score:4} {item['ruleId']} {place['artifactLocation']['uri']}:{line} {text}")
            if reason:
                print(f"       accepted: {reason}")
sys.exit(bool(serious))
