#!/bin/sh
# Run the installed control plane with its packaged paths.
set -eu
export PYTHONPATH=/usr/lib/aether PYTHONDONTWRITEBYTECODE=1
export AETHER_UI_FILE=/usr/share/aether/index.html
export AETHER_STOCHASTICA_DIR=/usr/share/aether/stochastica
export AETHER_DATA_DIR=/var/lib/aether
export AETHER_BUILD_DIR=/var/lib/aether/build
if [ "$(id -u)" = 0 ] && [ "${1:-}" != host ] && [ "${1:-}" != attest ]; then
  # Files must stay readable by the service, so work as its account.
  set -a
  . /etc/aether/aether.env
  set +a
  exec setpriv --reuid=aether --regid=aether --init-groups python3 -m aether.cli "$@"
fi
exec python3 -m aether.cli "$@"
