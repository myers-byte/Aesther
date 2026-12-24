import ipaddress
import os
import shutil
import subprocess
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
    if not operator_token:
        raise RuntimeError("Non-loopback bind requires AETHER_OPERATOR_TOKEN")
    if os.environ.get("AETHER_ALLOW_REMOTE_BIND") != "1":
        raise RuntimeError("Non-loopback bind requires AETHER_ALLOW_REMOTE_BIND=1 and AETHER_OPERATOR_TOKEN")
    # Docker Compose publishes this service on host loopback only. The
    # explicit flag permits plain HTTP on the private container interface,
    # while API reads/writes still require the operator bearer token and the
    # Host header is checked against AETHER_ALLOWED_HOSTS.
    if os.environ.get("AETHER_LOOPBACK_PUBLISHED_CONTAINER") == "1":
        if not os.environ.get("AETHER_ALLOWED_HOSTS", "").strip():
            raise RuntimeError("Loopback-published container bind requires AETHER_ALLOWED_HOSTS")
        return
    cert = os.environ.get("AETHER_TLS_CERT", "")
    key = os.environ.get("AETHER_TLS_KEY", "")
    if not cert or not key or not Path(cert).is_file() or not Path(key).is_file():
        raise RuntimeError("Non-loopback bind requires readable AETHER_TLS_CERT and AETHER_TLS_KEY files")


def self_signed(certificate, key, name, addresses=""):
    """Make a certificate for ten years, if there is none yet."""
    certificate, key = Path(certificate), Path(key)
    if certificate.exists():
        return
    if not shutil.which("openssl"):
        raise RuntimeError("openssl is not installed")
    certificate.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    command = ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes"]
    command += ["-days", "3650", "-subj", f"/CN={name}", "-keyout", str(key)]
    command += ["-addext", f"subjectAltName={addresses}"] if addresses else []
    made = certificate.with_suffix(".new")
    old = os.umask(0o077)
    try:
        subprocess.run([*command, "-out", str(made)], check=True, capture_output=True, timeout=60)
    except subprocess.SubprocessError as error:
        raise RuntimeError(f"could not make a certificate: {error}") from error
    finally:
        os.umask(old)
    made.replace(certificate)
