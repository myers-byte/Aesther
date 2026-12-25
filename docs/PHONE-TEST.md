# Test your phone

Nothing here needs root or changes the phone's settings. Charge the phone first.

## 1. The system: a few minutes

1. Download `aether-device-<version>-arm64.apk` from [Releases](https://github.com/myers-byte/Aesther/releases) and open it. Android asks you to allow the install. It takes about 300 MB once installed, and machines need more.
2. Open **AETHER**. The first start unpacks the system, then the console opens, signed in.
3. Press **Start it**. The microkernel boots in a few seconds. Type `help`, or press one of the commands under it.
4. **Machines → New machine → Make the machine** makes a real Alpine Linux. Without hardware support it is emulated, so allow several minutes for its first start. Then type in its console.

Machines keep running while you use other apps. **Stop everything** in the notification ends them. Android closes apps that use a lot of power on some phones; if machines disappear, allow AETHER unrestricted battery use in its app settings.

## 2. The hardware: about a minute

1. Open **All → This phone → Test this phone**, then **Test this phone** again, and put the phone down. Tap **Also use the microphone** first if you want a second noise source.
2. The signed report is saved in **Downloads** as `aether-report-….json`.

| Check | What really happens |
|---|---|
| Processor | Every core works out the same answer |
| Memory | 64 MiB written, read back and compared |
| Timing | How late Android wakes the app |
| Graphics | The GPU computes 65,536 pixels and each one is checked |
| Virtualisation | Whether this phone lets an app use it. Most do not |
| Noise | Electrical and thermal noise read from the motion and magnetic sensors, with health tests |
| Energy | Real watts in or out of the battery, at rest and with every core working |
| Security chip | The phone's own secure hardware signs the report |

**Absent** means this phone does not have it or keeps it closed. **Fail** means something is wrong.

## 3. The full test, in Termux: about 30 minutes

This is optional. It breaks and repairs things on purpose, which the app does not do by itself. Install [Termux](https://termux.dev) from F-Droid. Use `termux-setup-storage` if you want the report in Downloads. Then:

```bash
pkg install -y git
git clone https://github.com/myers-byte/Aesther && cd Aesther
bash scripts/android-termux.sh setup
bash scripts/android-termux.sh image
bash scripts/android-termux.sh test
```

This runs on the phone's own processor:

- the [microkernel](../microkernel/README.md) and its drivers, with each driver crashed on purpose;
- the [Lattice hypervisor](LATTICE.md), with real Linux inside, forked six times;
- AetherOS: branched, promoted, rewound, crashed and healed.

The report is `~/aether-termux-report.json`. Android may stop Termux when the screen is off. If it does, turn off battery optimisation for Termux and run the last command again.

## 4. Check a report on another computer

```bash
aether qualify verify aether-report-….json
```

It checks the signature, follows the certificates to Google's root, and says whether the report came from a genuine phone, whether its bootloader is locked and which app made it. The Termux report is not signed.

An Intel, AMD or ARM64 computer runs the same checks with `sudo aether qualify run`.

## What the phone can and cannot give you

### Energy

**Thermal noise cannot power anything.** Noise carries about 4 × 10⁻²¹ watts for each hertz of bandwidth at room temperature. A perfect receiver covering 1 GHz would collect 4 picowatts. A phone needs around a watt, hundreds of billions of times more. And a circuit at the same temperature as its source gives back as much as it takes, so the total is zero. No software or hardware gets around this.

What works, and is built:

- a live meter of the battery's real power;
- heavy work only when there is power to spare: plugged in, at least 80% full and cool;
- a signed ledger for a real external harvester, which needs a *difference* in temperature, light or movement. [Physical harvesting](STOCHASTICA-PHYSICAL-HARVESTING.md) lists the parts and the message format.

### Random numbers

Thermal noise is useful for this. The app and `aether qualify` measure it with the health tests and estimates from NIST SP 800-90B. On a computer, each run also stirs processor timing noise into the kernel's random pool, which every guest draws from. It never replaces the kernel's own source, and is given no credit, so it cannot make anything weaker.

**It is not certified.** Certification is done by an accredited laboratory on one exact device, and costs money. The report contains the measurements a laboratory would ask for first.
