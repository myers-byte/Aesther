"""Check a report made by the AETHER Android app's hardware test.

The phone's security chip issues a certificate that contains the report's digest, and Google's
root keys vouch for the chip. A valid report therefore came from a genuine Android phone. It does
not prove which build of the app made it unless the app's signing certificate is also given.
"""

import base64
import hashlib
import subprocess
import tempfile
from pathlib import Path

from .untrusted import read_json

ROOTS = Path(__file__).with_name("android_roots.pem")
ATTESTATION = bytes.fromhex("060a2b06010401d679020111")
LEVELS = {0: "software", 1: "secure area of the processor", 2: "separate security chip"}
BOOT = {0: "verified", 1: "self-signed", 2: "unverified", 3: "failed"}
PACKAGES = (b"com.aether.device", b"com.aether.device.debug")


class ReportError(ValueError):
    pass


def der(data):
    """Split DER into ``(tag, value, whole)`` items. Tags may be long, as in key attestation."""
    items, at = [], 0
    try:
        while at < len(data):
            begun = at
            first = tag = data[at]
            at += 1
            if first & 0x1F == 0x1F:
                tag = 0
                while True:
                    part = data[at]
                    at += 1
                    tag = tag << 7 | part & 0x7F
                    if not part & 0x80:
                        break
                tag |= 1 << 32  # keep long tags apart from short ones
            size = data[at]
            at += 1
            if size & 0x80:
                count = size & 0x7F
                if not 1 <= count <= 4:
                    raise ReportError("the certificate has an invalid length")
                size = int.from_bytes(data[at : at + count], "big")
                at += count
            if at + size > len(data):
                raise ReportError("the certificate is cut short")
            items.append((tag, data[at : at + size], data[begun : at + size]))
            at += size
    except IndexError:
        raise ReportError("the certificate is cut short") from None
    return items


def attestation(certificate):
    """Read the attestation extension from its proper place, never by searching the certificate."""
    signed = der(der(der(certificate)[0][1])[0][1])
    extensions = next((value for tag, value, _ in signed if tag == 0xA3), None)
    if extensions is None:
        raise ReportError("the certificate has no attestation")
    for _, extension, _ in der(der(extensions)[0][1]):
        parts = der(extension)
        if parts[0][2] == ATTESTATION:
            fields = der(der(parts[-1][1])[0][1])
            hardware = {tag: value for tag, value, _ in der(fields[7][1])}
            software = {tag: value for tag, value, _ in der(fields[6][1])}
            trust = hardware.get(704 | 1 << 32)
            trust = der(der(trust)[0][1]) if trust else None
            app = software.get(709 | 1 << 32)
            return {
                "level": min(fields[1][1][-1], fields[3][1][-1]),
                "challenge": fields[4][1],
                "locked": bool(trust and trust[1][1] != b"\0"),
                "boot": BOOT.get(trust[2][1][-1], "unknown") if trust else "not reported",
                "app": der(der(app)[0][1]) if app else [],
            }
    raise ReportError("the certificate has no attestation")


def _application(record):
    """The package names and signing certificate digests the phone recorded for the app."""
    if not record:
        return set(), set()
    packages, digests = der(record[0][1])[:2]
    return {der(item[1])[0][1] for item in der(packages[1])}, {item[1].hex() for item in der(digests[1])}


def _openssl(*command, **options):
    try:
        return subprocess.run(["openssl", *command], capture_output=True, timeout=30, **options)
    except FileNotFoundError:
        raise ReportError("openssl is not installed") from None


def verify(path, app_certificate=None, roots=ROOTS):
    """Return the report and what is proven about it, or raise ``ReportError``."""
    try:
        file = read_json(Path(path).read_text())
        body = file["report"].encode()
        report = read_json(body)
        chain = [base64.b64decode(item, validate=True) for item in file.get("certificates", [])]
        signature = base64.b64decode(file.get("signature", ""), validate=True)
    except (KeyError, TypeError, AttributeError, ValueError):
        raise ReportError("this is not an AETHER device report") from None
    if not chain or not signature:
        raise ReportError("the report is not signed")
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)

        def pem(certificates):
            text = "".join(
                f"-----BEGIN CERTIFICATE-----\n{base64.encodebytes(item).decode()}-----END CERTIFICATE-----\n"
                for item in certificates
            )
            return text.encode()

        (folder / "leaf").write_bytes(pem(chain[:1]))
        (folder / "rest").write_bytes(pem(chain[1:]))
        (folder / "signature").write_bytes(signature)
        (folder / "body").write_bytes(body)
        public = _openssl("x509", "-in", str(folder / "leaf"), "-noout", "-pubkey")
        (folder / "key").write_bytes(public.stdout)
        check = ["-verify", str(folder / "key"), "-signature", str(folder / "signature"), str(folder / "body")]
        if _openssl("dgst", "-sha256", *check).returncode:
            raise ReportError("the signature does not match the report")
        chained = ["-CAfile", str(roots), "-no-CApath", "-no-CAstore", "-untrusted", str(folder / "rest")]
        vouched = _openssl("verify", *chained, str(folder / "leaf")).returncode == 0
    try:
        proof = attestation(chain[0])
        names, digests = _application(proof["app"])
    except (IndexError, TypeError, ValueError) as error:
        raise ReportError(f"the phone's certificate cannot be read: {error}") from None
    if proof["challenge"] != hashlib.sha256(body).digest():
        raise ReportError("the security chip vouched for a different report")
    if names and not names & set(PACKAGES):
        raise ReportError("the report was made by a different app")
    known = app_certificate.lower().replace(":", "") in digests if app_certificate else None
    if known is False:
        raise ReportError("the app was signed by someone else")
    return {
        "genuine_phone": vouched and proof["level"] > 0,
        "key_held_in": LEVELS.get(proof["level"], "unknown"),
        "bootloader_locked": proof["locked"],
        "system": proof["boot"],
        "app_signature_checked": bool(known),
        "report": report,
    }
