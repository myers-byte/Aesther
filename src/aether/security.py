import ipaddress
import os
def is_loopback(host):
    try: return ipaddress.ip_address(host).is_loopback
    except ValueError: return host.lower()=="localhost"
def require_loopback(host):
    if not is_loopback(host):
        raise RuntimeError("Development control API must bind to loopback; remote exposure is disabled")
def require_bind(host,operator_token=None):
    if is_loopback(host): return
    if os.environ.get("AETHER_ALLOW_REMOTE_BIND")!="1" or not operator_token:
        raise RuntimeError("Non-loopback bind requires AETHER_ALLOW_REMOTE_BIND=1 and AETHER_OPERATOR_TOKEN")
