"""Prove what a machine booted, using its TPM.

The machine being checked signs its boot measurements (PCRs) and the verifier's
random nonce with a key that never leaves the TPM. The verifier needs no TPM: it
checks the signature, the nonce, the key it enrolled earlier, and the PCR values.

The key is trusted on first use: enrol it while you know the machine is good. The
manufacturer's certificate for a physical TPM is not checked, so on its own this
does not prove that a key lives in a particular vendor's chip.
"""

import hashlib
import hmac
import json
import os
import secrets
import struct
import time
from pathlib import Path

from .untrusted import read_json

PCRS = (0, 1, 2, 3, 4, 5, 6, 7, 11)  # firmware, its settings, boot loader, Secure Boot keys, unified kernel image
DEVICE = "/dev/tpmrm0"
SHA256, RSA, RSASSA, NULL = 0x000B, 0x0001, 0x0014, 0x0010
ENDORSEMENT = 0x4000000B
BUSY = 0x922  # TPM_RC_RETRY: nothing happened, send the same command again
PASSWORD = struct.pack(">IIHBH", 9, 0x40000009, 0, 0, 0)
# Fixed to this TPM, made inside it, and restricted: it signs only what the TPM itself measured.
KEY_ATTRIBUTES = 0x00050072
DIGEST_INFO = bytes.fromhex("3031300d060960864801650304020105000420")
QUOTE_FIELDS = {"key", "message", "signature", "pcrs"}


class AttestationError(ValueError):
    pass


def _sized(data):
    return struct.pack(">H", len(data)) + data


def _selection(pcrs):
    bits = sum(1 << number for number in pcrs)
    return struct.pack(">IHB", 1, SHA256, 3) + bits.to_bytes(3, "little")


class _Reader:
    def __init__(self, data):
        self.data, self.at = data, 0

    def take(self, size):
        part = self.data[self.at : self.at + size]
        if len(part) != size:
            raise AttestationError("the TPM data is cut short")
        self.at += size
        return part

    def number(self, size):
        return int.from_bytes(self.take(size), "big")

    def sized(self):
        return self.take(self.number(2))


def _command(tpm, code, handle, parameters):
    body = struct.pack(">I", handle) + PASSWORD + parameters
    for _ in range(50):
        os.write(tpm, struct.pack(">HII", 0x8002, len(body) + 10, code) + body)
        reply = _Reader(os.read(tpm, 4096))
        reply.take(6)
        status = reply.number(4)
        if status != BUSY:
            break
        time.sleep(0.02)
    if status:
        raise AttestationError(f"the TPM refused the request, code {status:#x}")
    return reply


def _open(device):
    try:
        return os.open(device, os.O_RDWR | os.O_CLOEXEC)
    except OSError as error:
        raise AttestationError(f"cannot open {device}: {error.strerror}") from error


def quote(nonce, pcrs=PCRS, device=DEVICE, sysfs="/sys/class/tpm/tpm0/pcr-sha256"):
    """Sign this machine's boot measurements together with ``nonce``."""
    if not 16 <= len(nonce) <= 32:
        raise AttestationError("the nonce must be 16 to 32 bytes")
    template = struct.pack(">HHIHHHHHIH", RSA, SHA256, KEY_ATTRIBUTES, 0, NULL, RSASSA, SHA256, 2048, 0, 0)
    tpm = _open(device)
    try:
        # The same TPM always derives the same key from this template, so nothing needs storing.
        made = _command(
            tpm, 0x131, ENDORSEMENT, _sized(_sized(b"") + _sized(b"")) + _sized(template) + _sized(b"") + bytes(4)
        )
        handle, _ = made.number(4), made.number(4)
        public = made.sized()
        signed = _command(tpm, 0x158, handle, _sized(nonce) + struct.pack(">H", NULL) + _selection(pcrs))
        signed.take(4)
        message = signed.sized()
        signed.take(4)
        signature = signed.sized()
        values = {str(number): (Path(sysfs) / str(number)).read_text().strip().lower() for number in pcrs}
    finally:
        os.close(tpm)
    return {"key": public.hex(), "message": message.hex(), "signature": signature.hex(), "pcrs": values}


def _modulus(public):
    """Read the RSA modulus, insisting the key can sign only the TPM's own measurements."""
    reader = _Reader(public)
    if (reader.number(2), reader.number(2), reader.number(4)) != (RSA, SHA256, KEY_ATTRIBUTES):
        raise AttestationError("the key is not a restricted TPM signing key")
    reader.sized()
    if [reader.number(2) for _ in range(4)] != [NULL, RSASSA, SHA256, 2048] or reader.number(4) not in (0, 65537):
        raise AttestationError("the key has unexpected parameters")
    modulus = int.from_bytes(reader.sized(), "big")
    if modulus.bit_length() != 2048:
        raise AttestationError("the key has an unexpected size")
    return modulus


def _signature_is_valid(modulus, message, signature):
    if len(signature) != 256 or int.from_bytes(signature, "big") >= modulus:
        return False
    found = pow(int.from_bytes(signature, "big"), 65537, modulus).to_bytes(256, "big")
    tail = DIGEST_INFO + hashlib.sha256(message).digest()
    return hmac.compare_digest(found, b"\x00\x01" + b"\xff" * (253 - len(tail)) + b"\x00" + tail)


def verify(evidence, nonce, policy=None):
    """Check a quote. With a ``policy``, also require its enrolled key and PCR values."""
    if not isinstance(evidence, dict) or set(evidence) != QUOTE_FIELDS or not isinstance(evidence["pcrs"], dict):
        raise AttestationError("the quote is incomplete")
    try:
        public, message, signature = (bytes.fromhex(evidence[name]) for name in ("key", "message", "signature"))
        pcrs = {int(number): bytes.fromhex(value) for number, value in evidence["pcrs"].items()}
    except (TypeError, ValueError, AttributeError):
        raise AttestationError("the quote is not valid hexadecimal") from None
    if policy and not hmac.compare_digest(evidence["key"], policy["key"]):
        raise AttestationError("the quote comes from a different TPM")
    if not _signature_is_valid(_modulus(public), message, signature):
        raise AttestationError("the signature is wrong")
    reader = _Reader(message)
    if reader.number(4) != 0xFF544347 or reader.number(2) != 0x8018:
        raise AttestationError("the signed message is not a TPM quote")
    reader.sized()
    if not hmac.compare_digest(reader.sized(), nonce):
        raise AttestationError("the quote answers a different challenge")
    reader.take(25)
    numbers = sorted(pcrs)
    if not numbers or not all(0 <= number < 24 for number in numbers) or any(len(v) != 32 for v in pcrs.values()):
        raise AttestationError("the PCR list is not valid")
    if reader.take(10) != _selection(numbers):
        raise AttestationError("the quote covers different PCRs")
    if reader.sized() != hashlib.sha256(b"".join(pcrs[number] for number in numbers)).digest():
        raise AttestationError("the PCR values are not the signed ones")
    if policy:
        changed = [number for number, value in policy["pcrs"].items() if evidence["pcrs"].get(number) != value]
        if changed:
            raise AttestationError("the machine booted something else; changed PCRs: " + ", ".join(changed))
    return {"trusted": bool(policy), "pcrs": evidence["pcrs"]}


def enrol(evidence, nonce):
    """Turn a quote from a machine known to be good into the policy later quotes must meet."""
    verify(evidence, nonce)
    return {"key": evidence["key"], "pcrs": evidence["pcrs"]}


def main(args):
    """``aether attest challenge|quote|enrol|verify``; files are JSON, and - means standard input."""

    def load(name):
        return read_json(open(0).read() if name == "-" else Path(name).read_text())

    if args.step == "challenge":
        print(secrets.token_hex(32))
        return 0
    try:
        nonce = bytes.fromhex(args.nonce)
        if args.step == "quote":
            result = quote(nonce)
        elif args.step == "enrol":
            result = enrol(load(args.quote), nonce)
        else:
            result = verify(load(args.quote), nonce, load(args.policy))
    except (ValueError, KeyError, OSError) as error:
        print(json.dumps({"trusted": False, "error": str(error)}))
        return 1
    print(json.dumps(result, indent=2))
    return 0
