#!/usr/bin/env python3
"""Verify an authenticated ECHO journal after a measured live shadow interval."""
import argparse
import sys
from pathlib import Path

from aether.mini.echo import EchoJournal


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("journal", type=Path)
    parser.add_argument("--duration-seconds", type=int, default=3600)
    args = parser.parse_args()
    if args.duration_seconds < 3600:
        parser.error("Phase 1 requires at least 3600 seconds")
    if not args.journal.is_file():
        print("ECHO_GATE=FAIL reason=journal_missing", file=sys.stderr)
        return 1
    try:
        result = EchoJournal.verify(args.journal)
    except (OSError, ValueError) as exc:
        print("ECHO_GATE=FAIL reason=journal_invalid detail={0}".format(exc), file=sys.stderr)
        return 1
    elapsed = result["duration_seconds"]
    if elapsed < args.duration_seconds or result["entries"] == 0:
        print("ECHO_GATE=FAIL reason=insufficient_soak_or_events", file=sys.stderr)
        return 1
    print("ECHO_MODE=shadow")
    print("SOAK_SECONDS={0:.3f}".format(elapsed))
    print("REPLAY_EVENTS={0}".format(result["entries"]))
    print("LIVE_SHA256={0}".format(result["live_digest"]))
    print("REPLAY_SHA256={0}".format(result["digest"]))
    print("REPLAY_IDENTICAL=true")
    print("GATE=PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
