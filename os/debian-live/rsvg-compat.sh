#!/bin/sh
# Compatibility for live-build's legacy: rsvg OPTIONS INPUT OUTPUT interface.
set -eu
format=png
height=
width=
while [ "$#" -gt 0 ]; do
  case "$1" in
    --format) [ "$#" -ge 2 ] || exit 2; format="$2"; shift 2 ;;
    --height) [ "$#" -ge 2 ] || exit 2; height="$2"; shift 2 ;;
    --width) [ "$#" -ge 2 ] || exit 2; width="$2"; shift 2 ;;
    --) shift; break ;;
    -*) echo "Unsupported legacy rsvg option: $1" >&2; exit 2 ;;
    *) break ;;
  esac
done
[ "$#" -eq 2 ] || { echo "Usage: rsvg [--format FORMAT] [--height N] [--width N] INPUT OUTPUT" >&2; exit 2; }
input="$1"
output="$2"
set -- --format "$format"
[ -z "$height" ] || set -- "$@" --height "$height"
[ -z "$width" ] || set -- "$@" --width "$width"
exec /usr/bin/rsvg-convert "$@" --output "$output" "$input"
