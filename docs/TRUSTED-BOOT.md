# Trusted boot

Build an AetherOS image that starts only if nobody has changed it, and let a machine prove what it started.

1. The firmware checks the signature on one file. That file holds the kernel and its command line.
2. The command line holds the root hash of the filesystem. The kernel checks every block against it as the block is read.
3. The TPM records each step. A machine can sign that record for someone else to check.

## Build an image

```bash
sudo apt install systemd-ukify systemd-boot-efi sbsigntool mtools dosfstools cryptsetup-bin python3-virt-firmware openssl
python3 scripts/build-trusted-image.py --arch x86_64 \
  --kernel build/buildroot/output/images/bzImage \
  --rootfs build/buildroot/output/images/rootfs.ext4 \
  --keys ~/aether-keys --out build/trusted
```

The first run creates your signing key. **Anyone who has that key can sign an image your machines will start, so keep it offline.** The output is `root.img`, `boot.img` and `uefi-vars.fd`, which holds firmware settings that trust only your key.

The root filesystem is read-only, and `/var` lives in memory. Give the machine a second disk for data that must last.

## Prove what a machine started

```bash
aether attest challenge > nonce                                      # on your computer
sudo aether attest quote --nonce "$(cat nonce)" > quote.json         # on the machine
aether attest enrol --nonce "$(cat nonce)" quote.json > policy.json  # once, while you know it is good
aether attest verify --nonce "$(cat nonce)" quote.json policy.json   # later, with a new nonce and quote
```

Use a new nonce every time. Verification fails if the signature, the nonce, the TPM or any measurement differs.

## What the test does

`scripts/trusted-boot-acceptance.py` runs real firmware, the real kernel and a software TPM in both OS builds. It checks that:

- the signed image starts, with Secure Boot on and a verified root filesystem;
- the same image proves itself after a restart;
- a different image signed with the same key is noticed;
- an image signed by someone else is refused;
- one changed disk block stops the boot.

## Limits

- A software TPM is controlled by the host. It protects against changes to the guest's files, not against the host's owner. A physical TPM is needed for that, and none has been tested.
- The first quote is trusted on sight. The TPM maker's certificate is not checked.
- Memory encryption (AMD SEV-SNP, Intel TDX) is not implemented. It needs a server with that processor to build and test.
