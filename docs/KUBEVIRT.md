# AETHER-VM KubeVirt guest virtualization

This is the KubeVirt integration layer for the independent self-hosted K3s
plane. KubeVirt adds Kubernetes-native VirtualMachine/VirtualMachineInstance
resources; CDI imports guest images into persistent PVC-backed virtual disks.
K3s/containerd remains the pod runtime. QEMU/KVM is provided by KubeVirt's
privileged virtualization components on the Linux nodes.

## Supported reference profile

- x86_64 Linux host with CPU VT-x (vmx) or AMD-V (svm), working /dev/kvm and
  KVM kernel modules. Hardware virtualization is mandatory for this profile.
- K3s Kubernetes API 1.35–1.37, matching KubeVirt v1.10.0's supported range.
- KubeVirt v1.10.0 and CDI v1.67.0 are pinned, not floating latest tags.
- amd64 worker nodes for the current AetherOS guest image.
- A working default or explicitly selected persistent StorageClass. The default
local-path/RWO configuration is single-node; use a CSI StorageClass that
supports ReadWriteMany and set AETHER_K8S_ACCESS_MODE=ReadWriteMany when the
cluster is intended to support shared-disk VM migration. The Control Center
exposes migration, but it will fail on a single-node or RWO-backed cluster.
- kubectl, virtctl v1.10.0, mkfs.ext4, truncate, sha256sum and a locally built
  AetherOS desktop ISO.

The Kubernetes API server must permit privileged pods (allow-privileged=true).
KubeVirt's operator and virt-handler require privileged host-level access.
KubeVirt control components run in a dedicated privileged namespace; VM launcher
pods run in the separate aether-vms namespace, also labeled privileged because
KubeVirt v1.10 launcher pods do not satisfy Kubernetes restricted Pod Security
Admission. Both namespaces emit restricted-policy warnings and audit events.
AETHER application services remain in aether-system with restricted Pod Security.
Protect these privileged namespaces with cluster-admin-only mutation, RBAC,
admission controls and node isolation. Do not install on a shared/untrusted cluster without a dedicated node
pool, admission controls, audit, and a reviewed host security boundary.

## Install KubeVirt and CDI

Bootstrap the pinned self-hosted K3s v1.37.3+k3s1 release on a fresh Linux
host, then deploy the AETHER application plane. The bootstrap uses embedded
etcd, secrets encryption and a root-only kubeconfig. It refuses to overwrite
an existing K3s installation. Run the following on the x86_64 KVM host:

    sudo make k3s-bootstrap
    sudo install -d -m 0700 "$HOME/.kube"
    sudo cp /etc/rancher/k3s/k3s.yaml "$HOME/.kube/config"
    sudo chown "$(id -u):$(id -g)" "$HOME/.kube/config"
    chmod 0600 "$HOME/.kube/config"
    export KUBECONFIG="$HOME/.kube/config"
    export AETHER_OPERATOR_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
    sudo -E bash scripts/k8s-deploy.sh
    sudo -E bash scripts/kubevirt-install.sh

The installer loads the CPU-matched KVM kernel modules before checking /dev/kvm,
and fails closed if hardware virtualization is unavailable. It checks the
Kubernetes version and node readiness/architecture, and
waits for KubeVirt to mark at least one node kubevirt.io/schedulable=true. It
installs the pinned KubeVirt operator and CR, sets useEmulation to false, then
installs CDI and waits for both operators to report Available. It does not
enable software emulation, expose upload services publicly, or install a
floating release.

The official KubeVirt installation procedure uses server-side apply for its
operator and custom resource manifests. CDI documentation explicitly warns
that port-forward upload is a convenience path and recommends trusted TLS for
production; this script binds the upload tunnel to localhost only. See the upstream installation guide:
https://kubevirt.io/user-guide/cluster_admin/installation/

## Build and provision the AetherOS desktop guest

Build the existing Debian/XFCE desktop ISO:

    sudo apt install live-build debootstrap squashfs-tools xorriso isolinux syslinux-common e2fsprogs
    make desktop-image

The live image is configured with Debian Live persistence. The provisioning
script creates an ext4 filesystem labeled persistence with /persistence.conf
set to / union, then uploads both the verified ISO and persistence image
through CDI's upload proxy using a localhost-only Kubernetes API port-forward.
It retrieves the CDI-managed cdi-uploadproxy-server-cert, adds it to a
temporary Go trust bundle via SSL_CERT_FILE, and maps the certificate's
cdi-uploadproxy DNS SAN to 127.0.0.1 in /etc/hosts for the duration of the
upload. The alias is removed on normal exit; no public upload endpoint is
created. Set AETHER_SYSTEM_CA_BUNDLE for a nonstandard host trust bundle.
AETHER_CDI_INSECURE=1 is a diagnostic fallback only; it disables certificate
verification and is not suitable for production.

Install the checksum-verified virtctl v1.10.0 binary:

    make virtctl-install
    export PATH="$HOME/.local/bin:$PATH"
    sudo apt install virt-viewer

Then provision and start the guest:

    make kubevirt-guest

The VM is isolated in aether-vms, separate from the restricted application
namespace. It has four virtual CPUs, 6 GiB memory, a read-only boot CD-ROM, a
persistent virtio disk and a virtio NIC with masquerade networking. The
single-node default uses ReadWriteOnce; a multi-node migration profile requires
shared CSI storage and ReadWriteMany, which must be explicitly configured. The live
desktop and AETHER Control Center autostart from the ISO; the persistence
volume stores the live root overlay across reboots. The guest is not silently
converted into an installed Debian system; it is a persistent Debian Live
system. For a conventional installed OS image, provide a separately built and
tested qcow2 installation artifact.

## Operate the VM and graphical UI

The AETHER Control Center includes a KubeVirt guest panel. After the
namespace RoleBinding is installed, its authenticated API reads the VM/VMI and
CDI volume phases and exposes start/stop/migrate actions. Migration is only
available when the cluster has another eligible KVM node and shared RWX storage. The API uses a projected,
rotating service-account token with get access restricted by resourceNames to
the AetherOS VM/VMI and its two DataVolumes, plus update access restricted to
the AetherOS VM start/stop/migrate subresources. The UI still
requires the operator Bearer token. Browser-native VNC streaming is not
implemented; use virtctl and a local VNC viewer.

    make kubevirt-verify
    virtctl vnc aetheros-desktop -n aether-vms
    virtctl console aetheros-desktop -n aether-vms
    virtctl stop aetheros-desktop -n aether-vms
    virtctl start aetheros-desktop -n aether-vms
    virtctl migrate aetheros-desktop -n aether-vms

The VNC command opens the guest graphical desktop on the operator workstation. Migration uses the KubeVirt migration subresource and requires another eligible KVM node plus shared RWX storage, compatible CPU/machine configuration and node-to-node migration network access.
The VM namespace NetworkPolicy permits ingress from the KubeVirt control
namespace and same-namespace VMI peers for migration; no external namespace,
public guest service or upload endpoint is exposed.
The dashboard autostart is inherited from the AetherOS Debian Live build.
Do not publish VNC, SSH or the CDI upload proxy to the public network. Use
Kubernetes RBAC, an authenticated bastion/VPN, network policy and audited
operator access for remote administration.

## Production acceptance gates

A passing source test does not prove the host can run KVM. Before production
sign-off, execute and archive evidence for:

1. K3s server and worker version, architecture and Ready state. The verification script checks schedulable KVM nodes, operator/CSI pod readiness, Control Center HTTPS with Bearer authentication, NATS TLS/authentication from inside the Control Center pod, PVC/DataVolume phases, VMI readiness and the live Control Center Kubernetes API adapter.
2. /dev/kvm permissions, VT-x/AMD-V exposure, KVM modules and virt-host-validate.
3. KubeVirt and CDI Available conditions, all pods Ready and no CrashLoopBackOff.
4. StorageClass provisioning, ISO and persistence DataVolume import completion.
5. VM start/stop/restart, VMI readiness, VNC/serial console and desktop autostart.
6. Persistence test: create a marker in the guest, stop/start VM and verify it.
7. Network policy, API authorization, TLS, backup/restore and node-reboot recovery.
8. On an HA profile, migrate the VM between eligible nodes and verify storage continuity, network reconnection and recovery after node loss.
9. Resource contention, guest I/O, thermal/power, and sustained uptime tests.

This repository currently has no credentials or connection to the user's K3s
host. Therefore the code can be tested in CI, but a live KubeVirt guest boot,
GUI session, persistence reboot and hardware acceleration cannot honestly be
reported as completed until those acceptance results are collected.


## Live migration gate

The Control Center keeps live migration disabled by default. An operator may set
`AETHER_KUBEVIRT_MIGRATION_ENABLED=1` only after verifying at least two
schedulable KVM nodes and shared RWX storage for every VM volume. The API
enforces the same gate and returns HTTP 409 while migration is disabled.
