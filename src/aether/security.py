import ipaddress
import os
from pathlib import Path


def is_loopback(host):
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host.lower() == "localhost"


def require_loopback(host):
    if not is_loopback(host):
        raise RuntimeError("Development control API must bind to loopback; remote exposure is disabled")


def require_bind(host, operator_token=None):
    if is_loopback(host):
        return
    if os.environ.get("AETHER_ALLOW_REMOTE_BIND") != "1" or not operator_token:
        raise RuntimeError(
            "Non-loopback bind requires AETHER_ALLOW_REMOTE_BIND=1 and AETHER_OPERATOR_TOKEN"
        )
    cert = os.environ.get("AETHER_TLS_CERT", "")
    key = os.environ.get("AETHER_TLS_KEY", "")
    if not cert or not key or not Path(cert).is_file() or not Path(key).is_file():
        raise RuntimeError(
            "Non-loopback bind requires readable AETHER_TLS_CERT and AETHER_TLS_KEY files"
        )
