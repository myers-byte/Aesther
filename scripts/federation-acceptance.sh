#!/usr/bin/env bash
# Pair an Intel or AMD machine with an ARM64 one and have each do the other's work.
# The one that does not match this computer runs its own processor's Python under emulation.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
image="$(sed -n 's/^FROM \(chainguard\/wolfi-base[^ ]*\).*/\1/p' "$root/Dockerfile")"
network="aether-mixed-$$"
shared="$(mktemp -d)"
chmod 777 "$shared"
docker network create "$network" >/dev/null
trap 'docker rm -f "$network-amd64" "$network-arm64" >/dev/null 2>&1; docker network rm "$network" >/dev/null; rm -rf "$shared"' EXIT

for processor in amd64 arm64; do
  # The pinned image covers several processors. Docker can hold only one of them under that name, so use each by its own.
  one="${image%%:*}@$(docker buildx imagetools inspect --raw "$image" | python3 -c '
import json, sys
print(next(m["digest"] for m in json.load(sys.stdin)["manifests"] if m["platform"]["architecture"] == sys.argv[1]))
' "$processor")"
  docker run --detach --platform "linux/$processor" --name "$network-$processor" --hostname "$processor" \
    --network "$network" --network-alias "$processor" --user root \
    --volume "$root:/aether:ro" --volume "$shared:/shared" "$one" \
    sh -c "apk add --no-cache python-3.12 openssl >/dev/null && python3.12 /aether/scripts/federation-acceptance.py $processor $processor /shared 2" \
    >/dev/null
done
status=0
for processor in amd64 arm64; do
  timeout 600 docker wait "$network-$processor" | grep -qx 0 || status=1
  docker logs "$network-$processor" 2>&1 | tail -20
done
exit "$status"
