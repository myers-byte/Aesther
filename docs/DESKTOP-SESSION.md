# AetherOS desktop session

1. Provision the Debian/Ubuntu XFCE profile with `sudo bash scripts/install-desktop.sh`.
2. Clone Aesther into the guest user's home directory.
3. Run `bash scripts/start-desktop.sh` from the repository. The script creates a local Python virtual environment, installs the project editable, starts the loopback control API, and opens the browser dashboard.
4. Dashboard: http://127.0.0.1:8787.

The control API intentionally listens on loopback only. Remote control is disabled until authentication, CSRF protections, TLS and a privilege-separated action broker are implemented.
