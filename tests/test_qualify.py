import base64
import hashlib
import json
import random
import shutil
import subprocess

import pytest

from aether import device_report, noise, qualify
from aether.device_report import ReportError

needs_openssl = pytest.mark.skipif(not shutil.which("openssl"), reason="openssl is not installed")


def tlv(tag, *parts):
    value = b"".join(parts)
    size = bytes([len(value)]) if len(value) < 128 else b"\x82" + len(value).to_bytes(2, "big")
    return tag + size + value


def number(value, tag=b"\x02"):
    return tlv(tag, bytes([value]))


def description(challenge, level=1, app=b"com.aether.device", locked=True):
    """What a phone's security chip writes into the certificate."""
    package = tlv(b"\x30", tlv(b"\x04", app), number(1))
    application = tlv(b"\x30", tlv(b"\x31", package), tlv(b"\x31", tlv(b"\x04", b"\xab" * 32)))
    trust = tlv(b"\x30", tlv(b"\x04", b"k" * 32), tlv(b"\x01", b"\xff" if locked else b"\0"), number(0, b"\x0a"))
    fields = [number(4), number(level, b"\x0a"), number(4), number(level, b"\x0a"), tlv(b"\x04", challenge)]
    fields += [tlv(b"\x04", b""), tlv(b"\x30", tlv(b"\xbf\x85\x45", tlv(b"\x04", application)))]
    return tlv(b"\x30", *fields, tlv(b"\x30", tlv(b"\xbf\x85\x40", trust)))


@pytest.fixture
def phone(tmp_path):
    """A stand-in for a phone's certificate authority; the certificates and signatures are real."""

    def openssl(*command, data=None):
        return subprocess.run(["openssl", *command], cwd=tmp_path, input=data, capture_output=True, check=True).stdout

    curve = ["-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes"]
    openssl("req", "-x509", *curve, "-keyout", "ca.key", "-out", "ca.pem", "-subj", "/CN=root", "-days", "30")

    def make(body='{"model":"test"}', subject="/CN=key", challenge=None, extension=True, **facts):
        challenge = hashlib.sha256(body.encode()).digest() if challenge is None else challenge
        value = description(challenge, **facts).hex()
        (tmp_path / "ext").write_text(f"1.3.6.1.4.1.11129.2.1.17=DER:{value}\n" if extension else "")
        openssl("req", "-new", *curve, "-keyout", "leaf.key", "-out", "leaf.csr", "-subj", subject)
        signing = ["-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial", "-days", "30", "-extfile", "ext"]
        openssl("x509", "-req", "-in", "leaf.csr", "-out", "leaf.der", "-outform", "DER", *signing)
        signature = openssl("dgst", "-sha256", "-sign", "leaf.key", data=body.encode())
        ca = openssl("x509", "-in", "ca.pem", "-outform", "DER")
        chain = [(tmp_path / "leaf.der").read_bytes(), ca]
        report = {
            "report": body,
            "signature": base64.b64encode(signature).decode(),
            "certificates": [base64.b64encode(item).decode() for item in chain],
        }
        (tmp_path / "report.json").write_text(json.dumps(report))
        return tmp_path / "report.json"

    make.root = tmp_path / "ca.pem"
    return make


@needs_openssl
def test_a_genuine_phone_report_is_accepted(phone):
    found = device_report.verify(phone(), roots=phone.root, app_certificate="AB:" * 31 + "AB")
    assert found["genuine_phone"] and found["bootloader_locked"] and found["app_signature_checked"]
    assert found["key_held_in"] == "secure area of the processor" and found["report"] == {"model": "test"}


@needs_openssl
def test_a_phone_google_does_not_vouch_for_is_not_genuine(phone):
    assert device_report.verify(phone())["genuine_phone"] is False
    assert device_report.verify(phone(level=0), roots=phone.root)["genuine_phone"] is False


@needs_openssl
@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"challenge": b"x" * 32}, "different report"),
        ({"app": b"com.example.other"}, "different app"),
        ({"extension": False}, "no attestation"),
    ],
)
def test_forged_reports_are_refused(phone, change, message):
    with pytest.raises(ReportError, match=message):
        device_report.verify(phone(**change), roots=phone.root)


@needs_openssl
def test_edited_or_unsigned_reports_are_refused(phone):
    path = phone()
    good = json.loads(path.read_text())
    path.write_text(json.dumps({**good, "report": '{"model":"better"}'}))
    with pytest.raises(ReportError, match="signature"):
        device_report.verify(path, roots=phone.root)
    path.write_text(json.dumps({"report": good["report"]}))
    with pytest.raises(ReportError, match="not signed"):
        device_report.verify(path, roots=phone.root)
    path.write_text("[]")
    with pytest.raises(ReportError, match="not an AETHER"):
        device_report.verify(path)
    with pytest.raises(ReportError, match="signed by someone else"):
        device_report.verify(phone(), roots=phone.root, app_certificate="00" * 32)


def test_damaged_certificates_never_crash_the_reader():
    chooser = random.Random(1)
    whole = description(b"c" * 32)
    for _ in range(3000):
        data = bytearray(whole)
        for _ in range(chooser.randrange(1, 6)):
            data[chooser.randrange(len(data))] = chooser.randrange(256)
        try:
            device_report.der(bytes(data[: chooser.randrange(len(data))]))
        except ReportError:
            pass


@needs_openssl
def test_this_computer_can_be_tested_and_its_report_checked(tmp_path, monkeypatch):
    monkeypatch.setattr(qualify, "DATA_DIR", tmp_path)
    report = qualify.run(skip=("guest", "energy", "microkernel", "hypervisor"), report=lambda _: None)
    states = {item["name"]: item["state"] for item in report["results"]}
    assert states["processor"] in ("pass", "absent") and states["storage"] == "pass"
    path = tmp_path / "report.json"
    signed = qualify.sign(report)
    path.write_text(json.dumps(signed))
    assert qualify.verify(path)["report"] == report
    path.write_text(json.dumps({**signed, "report": signed["report"].replace("pass", "fail")}))
    with pytest.raises(ReportError):
        qualify.verify(path)


def test_a_broken_check_is_a_failure_and_missing_hardware_is_not_a_pass(monkeypatch):
    def broken():
        raise RuntimeError("bad core")

    def missing():
        raise qualify.Absent("no TPM")

    monkeypatch.setattr(qualify, "CHECKS", {"a": broken, "b": missing, "c": lambda: ("fine", {})})
    assert [item["state"] for item in qualify.run(report=lambda _: None)["results"]] == ["fail", "absent", "pass"]


def test_noise_cutoffs_match_the_standard():
    assert [noise.proportion_cutoff(h) for h in (0.5, 1, 2, 4, 8)] == [410, 311, 177, 62, 13]


def test_noise_estimates_do_not_flatter():
    chooser = random.SystemRandom()
    assert noise.estimate([chooser.randrange(16) for _ in range(30000)]) == pytest.approx(4, abs=0.2)
    assert noise.estimate([i & 255 for i in range(30000)]) < 0.1  # a counter
    assert noise.estimate([7] * 5000) == 0
    assert noise.health([7] * 100, 1.0) and noise.health([5 if i % 3 else i for i in range(4096)], 4.0)
    assert noise.health([chooser.randrange(256) for _ in range(50000)], 4.0) is None


def test_a_dead_noise_source_is_not_used(monkeypatch):
    monkeypatch.setattr(noise, "jitter", lambda: [3] * 20000)
    found = noise.gather()
    assert not found["healthy"] and not found["mixed_in"] and not found["certified"]
