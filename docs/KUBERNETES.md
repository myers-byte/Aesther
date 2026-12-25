# AETHER-VM Kubernetes-native deployment

AETHER has an optional Kubernetes control plane independent of managed cloud
services. The reference target is a self-hosted, single-node K3s installation.
The repository includes a K3s bootstrapper that installs a checksum-pinned
release binary and a systemd service without a managed-cloud dependency.
K3s supplies the Kubernetes API, embedded containerd, local storage provisioner
and Flannel networking. No cloud account, hosted control plane, Docker Engine
runtime, Helm repository or external database is required at runtime.

The bootstrap enables embedded etcd on this single server, encrypts Kubernetes
Secrets at rest and configures scheduled etcd snapshots. A single etcd member is
not HA; export and test off-host snapshots before relying on recovery.

This is an additional deployment target. It does not replace the existing
QEMU/TCG local workflow, Buildroot/Debian OS images, Python control plane or
Docker Compose. KubeVirt integration for actual Kubernetes-managed guest VMs
is documented separately in KUBEVIRT.md.

## Components and controls

- control-center: existing AETHER API and dashboard, ClusterIP only.
- nats: one-replica JetStream StatefulSet with persistent storage.
- cpu-worker and agent-orchestrator: existing services on internal JetStream.
- aether-state: persistent claim for SQLite, VM disks and local state.
- NetworkPolicy restricts ingress to pods inside the AETHER namespace.
- Pods use non-root UIDs, RuntimeDefault seccomp, no service-account token,
  dropped Linux capabilities, read-only root filesystems and resource limits.
- Operator and NATS credentials are generated at deployment and stored in Kubernetes Secrets; no credentials are committed. NATS uses authenticated client connections over TLS with a persistent internal CA; all Control Center and worker clients verify the NATS server certificate. The same CA signs the Control Center HTTPS certificate. Its private key is held only in the encrypted aether-internal-ca Kubernetes Secret and is not mounted into application pods. Deployments rotate leaf certificates and credentials while retaining the CA. To deliberately rotate the trust root, run AETHER_ROTATE_INTERNAL_CA=1 sudo -E bash scripts/k8s-deploy.sh and re-trust the new CA. The deploy script rotates its secret and restarts the NATS StatefulSet before restarting clients.

## Prerequisites

1. A Linux host with systemd, network access to GitHub release assets and the
   container registries used by the pinned KubeVirt/CDI and NATS images, plus
   root access for the K3s bootstrap. This is cloud-independent, not an
   air-gapped installation profile. The supported bootstrap architectures are
   x86_64 and aarch64. For KubeVirt guest virtualization, use x86_64 with VT-x
   or AMD-V and accessible /dev/kvm; the current AetherOS guest image is amd64.
   The ARM64 K3s base plane is supported, but this x86_64 KubeVirt guest profile
   is not portable to ARM64.
2. For the supplied single-node workflow, build/import images on that K3s node.
3. kubectl, OpenSSL, and either Buildah or Docker for image builds, plus sudo
   permission for k3s ctr image import.
4. A default StorageClass; K3s local-path is suitable for one node.
5. Copy the root-only K3s kubeconfig into the operator account's protected
   ~/.kube/config as shown in Deploy; this is a cluster-admin credential.
6. A unique operator token, generated with:
   python3 -c 'import secrets; print(secrets.token_urlsafe(48))'

K3s/containerd runs the pods. Buildah or Docker is only a local image builder;
Docker Engine is not the Kubernetes runtime. For multi-node clusters, publish
images to an operator-owned registry or import them on each eligible node; the
single-node script does not claim to distribute images across a cluster.

## Deploy

    sudo make k3s-bootstrap
    sudo install -d -m 0700 "$HOME/.kube"
    sudo cp /etc/rancher/k3s/k3s.yaml "$HOME/.kube/config"
    sudo chown "$(id -u):$(id -g)" "$HOME/.kube/config"
    chmod 0600 "$HOME/.kube/config"
    export KUBECONFIG="$HOME/.kube/config"
    export AETHER_OPERATOR_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
    sudo -E bash scripts/k8s-deploy.sh

The script builds repository images with Buildah or Docker, imports them into
K3s containerd, creates operator/NATS/TLS Secrets, applies Kustomize and waits for
NATS, Control Center, CPU worker and agent rollouts. It does not install K3s,
alter firewall rules, create public Ingress, expose a LoadBalancer, mount
/dev/kvm or grant privileged access.

## Verify and operate

    kubectl -n aether-system get pods,services,pvc
    kubectl -n aether-system get networkpolicy
    kubectl -n aether-system logs deployment/control-center
    kubectl -n aether-system get secret aether-control-tls -o go-template='{{index .data "ca.crt"}}' | base64 -d > aether-control-ca.crt
    kubectl -n aether-system port-forward service/control-center 8787:8787

The Control Center serves HTTPS using a per-deployment internal CA and
certificate with service and localhost SANs. Import aether-control-ca.crt into
the operator browser trust store, then open https://localhost:8787. Validate
with curl --cacert aether-control-ca.crt https://localhost:8787/api/health.
The API requires a Bearer token for /api/* and /metrics when bound to a
non-loopback interface. Do not create public Ingress without a separate managed
certificate, authentication, host allowlisting and reviewed NetworkPolicy.

## Machines as cluster objects

The operator in `k8s/operator/` makes AETHER machines from Kubernetes objects. `scripts/k8s-deploy.sh` installs it.

| Kind | What it makes |
|---|---|
| Machine | A guest in AETHER, kept as described |
| Network | A private network and its rules |
| GuestSecret | A Kubernetes Secret handed to the machines you name |
| Checkpoint | A saved moment of a running machine |

    kubectl apply -n aether-system -f k8s/operator/examples/shop.yaml
    kubectl get -n aether-system aether

Mistakes are refused by the API server itself, with rules in the definitions and an admission policy, so no webhook has to be up. Two copies of the operator share a lease; when one dies, the other takes over. An object that AETHER already had is left alone unless you say that it may be adopted, and deleting an object erases only what the operator made. `scripts/check-kubernetes.py` checks all of this against a real API server.

## Independence and limits

This plane is self-hosted and can run without a managed cloud provider.
Single-node storage is node-local and is not high availability. HA requires at
least three suitable server nodes, a supported K3s embedded-etcd topology and
tested backups/restores. This base deliberately uses one NATS replica and one
control-plane replica; it is not an HA claim.

The control plane uses QEMU TCG unless KVM is explicitly available. The pod
does not receive /dev/kvm, VFIO devices, host networking or privileged
capabilities. Guest execution from this pod is therefore software-emulated
by default. A separately reviewed hardware overlay is required before granting
KVM or GPU devices.

GPU workers are not enabled in this base profile: device plugins, drivers,
runtime classes and node labels are hardware-specific. Existing Compose GPU
execution remains unchanged. The agent retains its current read-only and
approval-only policy; Kubernetes does not grant it API permissions.

KubeVirt is an optional, separately privileged virtualization extension;
install it only on a dedicated x86_64 KVM-capable host. See KUBEVIRT.md for
its pinned operator, CDI, guest image upload and graphical-console workflow.

Manifests are versioned source, not proof of a running cluster. Host kernel,
storage durability, TLS termination, image provenance, backup/restore,
multi-node failover and hardware paths need environment-specific acceptance
tests before production use.
