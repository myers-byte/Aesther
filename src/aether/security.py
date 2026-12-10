import ipaddress
def require_loopback(host):
    try: allowed=ipaddress.ip_address(host).is_loopback
    except ValueError: allowed=host.lower()=="localhost"
    if not allowed: raise RuntimeError("Development API must bind to loopback; remote exposure is disabled")
