# Install on Linux

The package runs the Control Center as a system service. It is tested on Ubuntu 24.04, on x86_64 and ARM64. Other distributions with Python 3.11 or later may work but are not tested.

## Install

Download the `.deb` for your processor from [Releases](https://github.com/myers-byte/Aesther/releases), then:

```bash
sudo apt install ./aether_<version>_amd64.deb    # or _arm64.deb
sudo aether doctor                               # what this machine can run
sudo aether image                                # download the AetherOS guest, about 4 GB on disk
sudo aether setup                                # the address that makes your account
```

Open that address, choose a name and password, and you are in [the console](CONSOLE.md). The microkernel starts from the first page.

To check the download first, see [signed releases](SECURITY-REVIEW.md#signed-releases). To test this computer, run `sudo aether qualify run`.

## Where things are

| Path | Contents |
|---|---|
| `/etc/aether/aether.env` | Settings and the operator token. Restart `aether-control` after changing it |
| `/var/lib/aether` | Guest disks, checkpoints, jobs, workspace and backups |
| `journalctl -u aether-control` | Service log |

The service runs as its own `aether` account and listens only on this machine.

## Upgrade, roll back and remove

- **Upgrade:** install the newer `.deb` the same way. Running guests, the token and your data stay.
- **Roll back:** `sudo apt install --allow-downgrades ./<older>.deb`.
- **Remove:** `sudo apt remove aether`. Shut guests down first.
- **Remove settings too:** `sudo apt purge aether`. Guest disks and jobs stay in `/var/lib/aether` until you delete that folder.

## If something is wrong

| Problem | Try |
|---|---|
| The page does not open | `systemctl status aether-control`, then the service log |
| Guests are very slow | `sudo aether doctor`. Without KVM, guests run in software emulation |
| A change is refused | Your account's role may not allow it. An admin can change it under People |
| The job database is damaged | [Restore a backup](JOBS.md#backup-and-restore) |
