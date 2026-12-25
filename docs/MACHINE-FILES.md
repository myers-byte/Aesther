# Operating systems and machine files

One small file describes a whole guest:

```toml
name = "web"
os = "debian"
memory_mib = 2048
cpus = 2
disk_gib = 20
ssh_key = "ssh-ed25519 AAAA… you@laptop"
packages = ["nginx"]
run = ["systemctl enable --now nginx"]

[features]
watchdog = true

[policy]
max_cpus = 2
```

```sh
sudo aether machine plan web.toml     # what would happen; changes nothing
sudo aether machine up web.toml
aether machine draft "a small web server with nginx"   # the local AI writes a file for you to read first
```

AETHER downloads the system from its publisher, checks it against the publisher's checksum, creates the guest and starts it. Applying the same file again changes nothing.

The plan shows a digest. The same file and image always give the same digest.

## Systems

| Ready to use | Boots an installer | You bring the disc |
|---|---|---|
| `debian` `ubuntu` `ubuntu-24` `fedora` `arch` `alpine` `opensuse` `rocky` `alma` `centos-stream` `freebsd` | `openbsd` `nixos` `alpine-installer` | Windows 10, 11 and Server, RHEL, ChromeOS Flex, Android, anything else |

`aether os list` shows them all with notes.

Commands, builds and trials work in copies of all of them. On Fedora, openSUSE, Rocky, AlmaLinux and CentOS Stream, SELinux stays on: AETHER only lets the guest agent it sets up run as an ordinary service. Machines made with version 0.7 keep the old rule; make them again to run commands in their copies.

macOS is refused: Apple's licence allows it only on Apple computers.

### Windows and other systems without virtio drivers

1. Put the disc in `images/incoming` and run `aether os import DISC.iso --name windows`.
2. Create the guest: `POST /api/vms/create` with `id`, `image` and `size_gib` (64 or more for Windows 11).
3. Set its hardware: `POST /api/vms/ID/features` with `{"hardware": "compatible", "gpu": "virtio", "tpm": true, "secure_boot": true}`.
4. Start it with 4096 MiB or more, and install through the **Screen** tab of its page.
5. Remove the disc afterwards: `{"disc": ""}`.

Use `"hardware": "retro"` for systems from the 1990s and hobby systems such as TempleOS. **Windows has not been tested here**, because it needs your licence.

## Policies

A policy is a promise the guest must keep. It is checked before every start and every five seconds against the process that is really running. A guest that breaks it is paused and the evidence is recorded.

| Rule | Example |
|---|---|
| `require` | `{"network": "isolated", "tpm": true}` |
| `deny` | `["teleport", "fork"]` |
| `max_memory_mib`, `max_cpus` | `4096` |
| `max_cpu_seconds` | A lifetime budget of processor time |
| `max_ai_tokens_per_day` | For guests with the `ai` feature |

Three are ready-made: `sealed`, `offline` and `sandbox`. Copies of a guest keep its policy. If the policy file is changed outside AETHER, the guest stops until you set the policy again.

## A local AI model for a guest

Turn on the `ai` feature. The guest can then ask the model running on this computer at `http://10.0.2.100/v1/chat/completions`, even with `network = "isolated"`. Each guest has a daily limit. Text that contains private keys, access tokens or card numbers is refused in both directions. This catches accidents, not someone determined to hide them.
