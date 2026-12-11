"""Least-privilege Kubernetes API adapter for the AETHER KubeVirt guest."""
import json
import os
import ssl
import urllib.error
import urllib.request
from pathlib import Path


class KubeVirtError(RuntimeError):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class KubeVirtClient:
    """Talk to one allowlisted VM through the pod's projected service account."""

    def __init__(self, namespace=None, vm_name=None, timeout=5):
        self.namespace = namespace or os.environ.get("AETHER_KUBEVIRT_NAMESPACE", "aether-vms")
        self.vm_name = vm_name or os.environ.get("AETHER_KUBEVIRT_VM", "aetheros-desktop")
        self.host = os.environ.get("KUBERNETES_SERVICE_HOST", "")
        self.port = os.environ.get("KUBERNETES_SERVICE_PORT_HTTPS", os.environ.get("KUBERNETES_SERVICE_PORT", "443"))
        self.token_path = Path(os.environ.get("AETHER_K8S_TOKEN_FILE", "/var/run/secrets/kubernetes.io/serviceaccount/token"))
        self.ca_path = Path(os.environ.get("AETHER_K8S_CA_FILE", "/var/run/secrets/kubernetes.io/serviceaccount/ca.crt"))
        self.timeout = timeout

    @property
    def configured(self):
        return bool(self.host and self.token_path.is_file() and self.ca_path.is_file())

    def _request(self, path, method="GET", payload=None):
        if not self.configured:
            raise KubeVirtError("Kubernetes service-account API access is not configured")
        try:
            token = self.token_path.read_text(encoding="utf-8").strip()
            if not token:
                raise KubeVirtError("Kubernetes service-account token is empty")
            body = None if payload is None else json.dumps(payload).encode("utf-8")
            request = urllib.request.Request(
                "https://{0}:{1}{2}".format(self.host, self.port, path),
                data=body,
                method=method,
                headers={"Authorization": "Bearer " + token, "Accept": "application/json",
                         "Content-Type": "application/json"},
            )
            context = ssl.create_default_context(cafile=str(self.ca_path))
            with urllib.request.urlopen(request, context=context, timeout=self.timeout) as response:
                raw = response.read()
            if not raw:
                return {"ok": True}
            return json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as error:
            detail = ""
            try:
                payload = json.loads(error.read().decode("utf-8"))
                detail = str(payload.get("message", ""))
            except (ValueError, OSError):
                pass
            raise KubeVirtError("Kubernetes API returned HTTP {0}{1}".format(
                error.code, ": " + detail if detail else ""), status=error.code) from None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
            raise KubeVirtError("Kubernetes API request failed: {0}".format(error)) from None

    def _get_optional(self, path):
        try:
            return self._request(path)
        except KubeVirtError as error:
            if error.status == 404:
                return None
            raise

    def status(self):
        if not self.configured:
            return {"configured": False, "available": False,
                    "reason": "Kubernetes service-account token or CA is not mounted"}
        base = "/apis/kubevirt.io/v1/namespaces/{0}".format(self.namespace)
        try:
            vm = self._get_optional(base + "/virtualmachines/" + self.vm_name)
            vmi = self._get_optional(base + "/virtualmachineinstances/" + self.vm_name)
            volumes = []
            for name in ("aetheros-live-iso", "aetheros-persistence"):
                item = self._get_optional(
                    "/apis/cdi.kubevirt.io/v1beta1/namespaces/{0}/datavolumes/{1}".format(self.namespace, name))
                volumes.append({"name": name, "phase": (item or {}).get("status", {}).get("phase", "NotFound")})
            vm_status = (vm or {}).get("status", {})
            vmi_status = (vmi or {}).get("status", {})
            return {
                "configured": True,
                "available": True,
                "namespace": self.namespace,
                "name": self.vm_name,
                "vm_phase": vm_status.get("printableStatus", "NotCreated" if vm is None else "Unknown"),
                "run_strategy": (vm or {}).get("spec", {}).get("runStrategy", "Unknown"),
                "vmi_phase": vmi_status.get("phase", "NotRunning" if vmi is None else "Unknown"),
                "ready": any(c.get("type") == "Ready" and c.get("status") == "True"
                             for c in vmi_status.get("conditions", [])),
                "node_name": vmi_status.get("nodeName"),
                "ip_address": vmi_status.get("interfaces", [{}])[0].get("ipAddress")
                              if vmi_status.get("interfaces") else None,
                "data_volumes": volumes,
            }
        except KubeVirtError as error:
            return {"configured": True, "available": False, "reason": str(error), "status": error.status}

    def start(self):
        path = "/apis/subresources.kubevirt.io/v1/namespaces/{0}/virtualmachines/{1}/start".format(
            self.namespace, self.vm_name)
        return self._request(path, method="PUT",
                             payload={"apiVersion": "subresources.kubevirt.io/v1", "kind": "StartOptions"})

    def stop(self):
        path = "/apis/subresources.kubevirt.io/v1/namespaces/{0}/virtualmachines/{1}/stop".format(
            self.namespace, self.vm_name)
        return self._request(path, method="PUT",
                             payload={"apiVersion": "subresources.kubevirt.io/v1", "kind": "StopOptions"})

    def migrate(self):
        path = "/apis/subresources.kubevirt.io/v1/namespaces/{0}/virtualmachines/{1}/migrate".format(
            self.namespace, self.vm_name)
        return self._request(path, method="PUT",
                             payload={"apiVersion": "subresources.kubevirt.io/v1", "kind": "MigrateOptions"})
