# Third-party software in published images

The [MIT licence](../LICENSE) covers the code in this repository. The system images also contain software under other licences, including the Linux kernel, which is under GPL version 2.

| Download | Where the source and licences are |
|---|---|
| `aetheros-arm64-*`, `aetheros-x86_64-*` | `aetheros-<arch>-third-party-source.tar` in the same release: the source, patches, licence texts and a manifest for every package in the image |
| `aetheros-desktop-amd64.iso` | Debian packages, unmodified. Source for each exact version is at [snapshot.debian.org](https://snapshot.debian.org/); licence texts are in `/usr/share/doc` on the image |

The Buildroot images are built with the pinned Buildroot release in `os/build-os.sh` and `scripts/build-os-arm64.sh`, using the kernel configurations and package definitions in `os/buildroot-external/`.
