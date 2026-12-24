# Move a machine to AETHER

Disks move. Settings such as networks, firewalls and schedules do not, so write those down first. Always work on a copy and keep the original until the new guest has run for a while.

1. Shut the old machine down properly.
2. Export its disk:

| From | Command or place |
|---|---|
| Proxmox | `qm config ID` names the disk; then `qemu-img convert -O qcow2 /dev/zvol/… disk.qcow2`, or copy the `.qcow2` file |
| VMware ESXi | `ovftool vi://HOST/VM machine.ova` |
| Incus | `incus export VM machine.tar.gz`, then take `disk.qcow2` or `root.img` out of it |
| KubeVirt | `virtctl vmexport download NAME --volume=DISK --output=disk.img.gz`, then unpack it |
| VirtualBox | `VBoxManage export VM -o machine.ova` |
| Hyper-V | Copy the `.vhdx` |

3. Put the file in `images/incoming` inside AETHER's data folder, which is `/var/lib/aether` when installed as a package.
4. Import it and make a guest:

```python
from aether.client import Client

aether = Client()
image = aether.run_job("image_import", {"file": "disk.qcow2", "name": "old-web"})["image"]  # or: aether os import
aether.post("/api/vms/create", id="web", image=image, size_gib=40)
aether.guest("web", "features", hardware="compatible")  # for Windows, or if it does not start
aether.guest("web", "start", memory_mib=4096, cpus=2)
```

- `size_gib` must be at least the size of the old disk.
- A raw disk without a partition table needs `"raw": True`.
- Machines with several disks are not supported yet.
- The network card changes, so fixed addresses inside the guest may need setting again.
