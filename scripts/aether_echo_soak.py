#!/usr/bin/env python3
"""Verify a completed ECHO shadow journal after a continuous soak interval."""
import argparse
import sys
import time
from pathlib import Path

from aether.mini.echo import EchoJournal


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("journal", type=Path)
    parser.add_argument("--duration-seconds", type=int, default=3600)
    parser.add_argument("--poll-seconds", type=float, default=5.0)
    args = parser.parse_args()
    if args.duration_seconds < 3600:
        parser.error("Phase 1 requires at least 3600 seconds")
    if args.poll_seconds <= 0:
        parser.error("poll interval must be positive")
    if not args.journal.is_file():
        print("ECHO_GATE=FAIL reason=journal_missing", file=sys.stderr)
        return 1
    started = time.monotonic()
    initial_size = args.journal.stat().st_size
    while time.monotonic() - started < args.duration_seconds:
        if not args.journal.exists():
            print("ECHO_GATE=FAIL reason=journal_disappeared", file=sys.stderr)
            return 1
        time.sleep(min(args.poll_seconds, max(0.0, args.duration_seconds - (time.monotonic() - started))))
    try:
        result = EchoJournal.verify(args.journal)
    except (OSError, ValueError) as exc:
        print(f"ECHO_GATE=FAIL reason=journal_invalid detail={exc}", file=sys.stderr)
        return 1
    elapsed = int(time.monotonic() - started)
    if elapsed < 3600 or result["entries"] == 0 or args.journal.stat().st_size <= initial_size:
        print("ECHO_GATE=FAIL reason=insufficient_soak_or_events", file=sys.stderr)
        return 1
    print("ECHO_MODE=shadow")
    print(f"SOAK_SECONDS={elapsed}")
    print(f"REPLAY_EVENTS={result['entries']}")
    print(f"LIVE_SHA256={result['live_digest']}")
    print(f"REPLAY_SHA256={result['digest']}")
    if not result["identical"] or result["live_digest"] != result["digest"]:
        print("ECHO_GATE=FAIL reason=live_replay_digest_mismatch", file=sys.stderr)
        return 1
    print("REPLAY_IDENTICAL=true")
    print("GATE=PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
