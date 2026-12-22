"""Least-privilege Kubernetes API adapter for the AETHER KubeVirt guest."""

import ipaddress
import json
import os
import re
import ssl
import urllib.error
import urllib.request
from pathlib import Path


def _dns_label(value):
    return bool(re.fullmatch(r"[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?", value))


def _dns_subdomain(value):
    return isinstance(value, str) and len(value) <= 253 and all(_dns_label(label) for label in value.split("."))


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
        if not _dns_label(self.namespace):
            raise KubeVirtError("KubeVirt namespace must be a valid Kubernetes DNS label")
        if not _dns_subdomain(self.vm_name):
            raise KubeVirtError("KubeVirt VM name must be a valid Kubernetes DNS subdomain")
        if self.host:
            try:
                ipaddress.ip_address(self.host)
            except ValueError:
                if not _dns_subdomain(self.host):
                    raise KubeVirtError("Kubernetes API host must be an IP address or DNS name") from None
        if not self.port.isdigit() or not 1 <= int(self.port) <= 65535:
            raise KubeVirtError("Kubernetes API port must be between 1 and 65535")
        self.authority = f"[{self.host}]" if ":" in self.host else self.host
        self.token_path = Path(
            os.environ.get("AETHER_K8S_TOKEN_FILE", "/var/run/secrets/kubernetes.io/serviceaccount/token")
        )
        self.ca_path = Path(
            os.environ.get("AETHER_K8S_CA_FILE", "/var/run/secrets/kubernetes.io/serviceaccount/ca.crt")
        )
        self.timeout = timeout

    @property
    def migration_enabled(self):
        return os.environ.get("AETHER_KUBEVIRT_MIGRATION_ENABLED") == "1"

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
                f"https://{self.authority}:{self.port}{path}",
                data=body,
                method=method,
                headers={
                    "Authorization": "Bearer " + token,
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                },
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
            raise KubeVirtError(
                f"Kubernetes API returned HTTP {error.code}" + (f": {detail}" if detail else ""),
                status=error.code,
            ) from None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
            raise KubeVirtError(f"Kubernetes API request failed: {error}") from None

    def _get_optional(self, path):
        try:
            return self._request(path)
        except KubeVirtError as error:
            if error.status == 404:
                return None
            raise

    def status(self):
        if not self.configured:
            return {
                "configured": False,
                "available": False,
                "migration_enabled": self.migration_enabled,
                "reason": "Kubernetes service-account token or CA is not mounted",
            }
        base = f"/apis/kubevirt.io/v1/namespaces/{self.namespace}"
        try:
            vm = self._get_optional(base + "/virtualmachines/" + self.vm_name)
            vmi = self._get_optional(base + "/virtualmachineinstances/" + self.vm_name)
            volumes = []
            for name in ("aetheros-live-iso", "aetheros-persistence"):
                item = self._get_optional(
                    f"/apis/cdi.kubevirt.io/v1beta1/namespaces/{self.namespace}/datavolumes/{name}"
                )
                volumes.append({"name": name, "phase": (item or {}).get("status", {}).get("phase", "NotFound")})
            vm_status = (vm or {}).get("status", {})
            vmi_status = (vmi or {}).get("status", {})
            return {
                "configured": True,
                "available": True,
                "migration_enabled": self.migration_enabled,
                "namespace": self.namespace,
                "name": self.vm_name,
                "vm_phase": vm_status.get("printableStatus", "NotCreated" if vm is None else "Unknown"),
                "run_strategy": (vm or {}).get("spec", {}).get("runStrategy", "Unknown"),
                "vmi_phase": vmi_status.get("phase", "NotRunning" if vmi is None else "Unknown"),
                "ready": any(
                    c.get("type") == "Ready" and c.get("status") == "True" for c in vmi_status.get("conditions", [])
                ),
                "node_name": vmi_status.get("nodeName"),
                "ip_address": vmi_status.get("interfaces", [{}])[0].get("ipAddress")
                if vmi_status.get("interfaces")
                else None,
                "data_volumes": volumes,
            }
        except KubeVirtError as error:
            return {
                "configured": True,
                "available": False,
                "migration_enabled": self.migration_enabled,
                "reason": str(error),
                "status": error.status,
            }

    def start(self):
        path = f"/apis/subresources.kubevirt.io/v1/namespaces/{self.namespace}/virtualmachines/{self.vm_name}/start"
        return self._request(
            path, method="PUT", payload={"apiVersion": "subresources.kubevirt.io/v1", "kind": "StartOptions"}
        )

    def stop(self):
        path = f"/apis/subresources.kubevirt.io/v1/namespaces/{self.namespace}/virtualmachines/{self.vm_name}/stop"
        return self._request(
            path, method="PUT", payload={"apiVersion": "subresources.kubevirt.io/v1", "kind": "StopOptions"}
        )

    def migrate(self):
        if not self.migration_enabled:
            raise KubeVirtError(
                "KubeVirt migration is disabled; enable it only after validating at least two schedulable KVM nodes and shared RWX storage",
                status=409,
            )
        path = f"/apis/subresources.kubevirt.io/v1/namespaces/{self.namespace}/virtualmachines/{self.vm_name}/migrate"
        return self._request(
            path, method="PUT", payload={"apiVersion": "subresources.kubevirt.io/v1", "kind": "MigrateOptions"}
        )
