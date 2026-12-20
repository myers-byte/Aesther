# Cloud-init guest provisioning

AETHER-VM can attach a NoCloud seed ISO to a QEMU guest. This is guest-side
provisioning: cloud-init configuration runs inside the guest, not on the host.
Treat user-data as executable guest configuration and review it before boot.

## Prepare a seed

Install cloud-localds (Debian/Ubuntu package: cloud-image-utils) and create a
directory containing:

- user-data — required cloud-init user-data.
- meta-data — optional NoCloud metadata. If omitted, a local instance ID and
  hostname are generated.
- network-config — optional cloud-init network configuration.

Example user-data:

    #cloud-config
    hostname: aether-guest
    manage_etc_hosts: true
    ssh_pwauth: false
    users:
      - default
      - name: aether
        groups: [sudo]
        shell: /bin/bash
        sudo: ["ALL=(ALL) NOPASSWD:ALL"]
        lock_passwd: true
        ssh_authorized_keys:
          - ssh-ed25519 REPLACE_WITH_YOUR_PUBLIC_KEY
    packages:
      - qemu-guest-agent
    runcmd:
      - systemctl enable --now qemu-guest-agent

Replace the SSH key with your own public key. Never commit private keys,
passwords, tokens or production secrets. The example sudo rule is suitable
only for an isolated disposable guest; tighten it for persistent deployments.

Build the seed:

    bash scripts/cloud-init-seed.sh ./cloud-init build/cloud-init/seed.iso

Attach it to the CLI VM:

    AETHER_DISK=build/aether-guest.qcow2 \
    AETHER_CLOUD_INIT_DIR=./cloud-init \
    AETHER_CLOUD_INIT_OUTPUT=build/cloud-init/seed.iso \
    make vm-run

When AETHER_CLOUD_INIT_DIR is set, scripts/run-vm.sh creates the seed and
attaches it as a read-only virtio block device. With the variable unset,
existing VM launch behavior is unchanged. The same environment variables are
honored by the authenticated Control Center VM start and AetherOS start API
routes, so the operator can provision API-launched guests without a second
seed-generation implementation.

The guest must contain cloud-init with the NoCloud datasource enabled. A
generic blank QCOW2 disk is not bootable merely because a seed ISO is attached.
Cloud-init is not a guest OS installer; use a cloud image or install an OS first.
The generated ISO carries the NoCloud cidata volume label and is exposed as a
read-only virtio disk for QEMU machine compatibility.

The seed builder rejects symlink inputs and bounds user-data (256 KiB),
network-config (64 KiB) and metadata (16 KiB). The host-side script does not
interpret or execute YAML. Network policy, guest firewalling and SSH access
remain the operator's responsibility.

## VMFleet: per-instance identity

Fleet guests must not share one NoCloud seed ISO because a shared instance-id or hostname can cause cloud-init identity collisions. Each newly created fleet member exposes a private `cloud_init_dir` at `<fleet-root>/<vm-id>/cloud-init`; place that guest's `user-data` and optional `meta-data` / `network-config` there. Alternatively set `AETHER_CLOUD_INIT_DIR` to a parent directory containing one subdirectory per VM ID. The generated ISO is stored under that VM's state directory and attached read-only. A single global seed directory is rejected for fleet guests.
