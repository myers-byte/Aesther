#!/usr/bin/env python3
"""Minimal TLS 1.3 mutual-authentication MVCF socket client."""
import argparse
import getpass
import json
import socket
import ssl
import sys


def main():
    parser = argparse.ArgumentParser(description="Connect to a self-hosted MVCF control socket")
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, default=8791)
    parser.add_argument("--ca", required=True, help="CA that issued the MVCF server certificate")
    parser.add_argument("--cert", required=True, help="client certificate")
    parser.add_argument("--key", required=True, help="client private key")
    parser.add_argument("--method", choices=("capabilities", "status", "start", "stop", "snapshot"), default="status")
    args = parser.parse_args()
    token = getpass.getpass("Presence lane token: ")
    context = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cafile=args.ca)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.maximum_version = ssl.TLSVersion.TLSv1_3
    context.load_cert_chain(args.cert, args.key)
    request = json.dumps({"token": token, "method": args.method, "args": {}}, separators=(",", ":")).encode() + b"\n"
    if len(request) > 8192:
        raise SystemExit("request too large")
    with socket.create_connection((args.host, args.port), timeout=10) as raw:
        with context.wrap_socket(raw, server_hostname=args.host) as connection:
            connection.sendall(request)
            stream = connection.makefile("rb")
            response = stream.readline(32769)
    if not response or len(response) > 32768:
        raise SystemExit("invalid or oversized server response")
    value = json.loads(response)
    print(json.dumps(value, indent=2))
    if not value.get("ok"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
