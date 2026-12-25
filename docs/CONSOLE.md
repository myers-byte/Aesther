# The console

One page in your browser, or the phone app, runs everything: machines, kernels, code, networks, people and settings. It is served by AETHER itself and loads nothing from anywhere else.

## First account

```bash
sudo aether setup     # from the Linux package; without sudo when you run AETHER yourself
```

It prints an address that makes the first account, an admin. The code in it can only be read by the owner of this computer. In the phone app this happens by itself: whoever can unlock the phone is the owner.

Forgot the password of the only admin? Stop AETHER, delete `access.sqlite3` in its data folder and start it again. Machines are not touched; accounts, keys and guest links are made anew.

## What is where

| Group | Pages |
|---|---|
| Machines | Machines, Timelines, Operating systems, Networks, Stacks, Secrets, Backups |
| Develop | Studio, Languages, Client libraries, Local AI, Workspace |
| Kernels | Microkernel, Lattice, Native runtime, STOCHASTICA |
| Hypervisors | QEMU and KVM, Firecracker, Cloud Hypervisor, libvirt, Kubernetes |
| Automate | Jobs, Plugins, Other computers, Message bus |
| Trust | Ledger, Policies, Integrity, Trusted boot |
| Watch | Readings, Alerts, Usage and energy, Traces, Diagnostics, Hardware |
| Admin | Guest links, People, Access keys, Settings, Audit trail, About, API |

A page whose technology is missing on your computer says what is missing. Nothing on it is a mock-up.

**Ctrl K** finds a page, a machine or an answer from the guides.

## People

| Role | May |
|---|---|
| Viewer | Look at everything except people, keys, settings and secrets |
| Operator | Also make, use, change and erase machines, and run jobs |
| Admin | Also manage people, access keys, guest links, settings and restarts |

Programs use an **access key** with one role and an end date, sent as `Authorization: Bearer aek_…`. `AETHER_OPERATOR_TOKEN` still works as an admin key if you set it.

## Give a guest one machine

1. **Settings → Address for guests:** choose what others reach, such as `0.0.0.0:8788`, and restart from the same page. AETHER makes a certificate; browsers warn about it until you use your own.
2. **Guest links → New guest link:** choose machines, the microkernel, Studio or the local AI, whether they may only watch, how long it lasts and how many people may use it.
3. Send the link. The guest types a name and sees only what you chose.

Consoles are live connections. Everyone in one sees the same screen, who else is there, and is recorded by name. **Close it** ends a link and cuts its open consoles at once.

Devices must be able to reach yours: the same Wi-Fi, a VPN, or a port you open in your router. AETHER does not pass connections through anyone else's server.

## Settings

Every setting is on one page, with its limits checked before it is saved. They are kept in `settings.json` in the data folder. A variable in the service's environment wins, and the page shows when one does.
