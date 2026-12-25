# AETHER for phones

The whole system in one app, for ARM64 phones with Android 10 or later. It also runs on Android with an Intel or AMD processor. It needs no root, no Termux and no account anywhere.

## What is inside

| Part | How it gets there |
|---|---|
| Control plane and [console](../docs/CONSOLE.md) | The same files as on a server |
| Python, QEMU, OpenSSL and their libraries | From Termux's signed package list, checked by fingerprint; [`runtime/build.py`](runtime/build.py) |
| [Microkernel](../microkernel/README.md) and [Lattice](../docs/LATTICE.md) | Built from this repository |
| A test of the phone's own hardware | This app; see [Test your phone](../docs/PHONE-TEST.md) |

Android runs only programs that came with an app, so each program is packed as one of the app's libraries. The app starts AETHER in a foreground service. It answers only on this phone, at `127.0.0.1`, unless you set an address for guests. The app makes the owner's account by itself and keeps its password encrypted with a key in the phone's security hardware. If you change that password, you sign in by hand from then on; clearing the app's storage starts afresh and erases its machines.

The console may reach AETHER and nothing else. The page that tests the hardware has no network at all.

## Limits

- Ordinary Android does not let apps use the processor's virtualisation. Machines are emulated: the microkernel is quick, Linux is slow.
- Allow about 1 GB of free memory for a Linux machine.
- Trusted boot, eBPF, Firecracker and GPU passthrough need a computer you control. Their pages say so.
- This is an app beside Android, not a replacement for it.

## Build

You need JDK 17, the Android SDK (platform 35, NDK 27.0.12077973, CMake 3.22.1), Rust, and `patchelf`, `gpgv`, `dpkg` and `device-tree-compiler`.

```bash
microkernel/build.sh
python3 android/runtime/build.py
gradle -p android assembleRelease
adb install -r android/app/build/outputs/apk/release/app-release.apk
```

`connectedReleaseAndroidTest` opens the app as a person does, uses the microkernel by keyboard and tests the hardware. Add `-Pandroid.testInstrumentationRunnerArguments.linux=true` to also make a Linux machine.

The programs keep their own licences. `assets/PROGRAMS.txt` lists each with its version, and [`runtime/sources.py`](runtime/sources.py) collects their source for a release.
