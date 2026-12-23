"""Creates real keys, signs a release with them, then tries to pass off altered files."""

import base64
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
pytestmark = pytest.mark.skipif(
    not all(map(shutil.which, ("keytool", "ssh-keygen"))), reason="needs keytool and ssh-keygen"
)


@pytest.fixture
def release(tmp_path):
    copy = tmp_path / "repo"
    (copy / "packaging").mkdir(parents=True)
    shutil.copytree(ROOT / "scripts", copy / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    files = copy / "dist"
    files.mkdir()
    (files / "app.apk").write_bytes(b"app")
    (files / "package.deb").write_bytes(b"package")

    def run(script, *arguments, **settings):
        command = ["bash", str(copy / "scripts" / script), *map(str, arguments)]
        environment = {**os.environ, "HOME": str(tmp_path), **settings}
        return subprocess.run(command, env=environment, capture_output=True, text=True, check=False)

    return copy, files, run


def test_a_signed_release_is_accepted_and_any_change_is_refused(release, tmp_path):
    copy, files, run = release
    keys = tmp_path / "keys"
    made = run("release-keys.sh", keys)
    assert made.returncode == 0, made.stderr
    assert not [item for item in keys.iterdir() if item.stat().st_mode & 0o077]
    assert run("release-keys.sh", keys).returncode == 1  # existing keys are never replaced
    assert "PRIVATE" not in (copy / "packaging/allowed-signers").read_text()

    missing = run("sign-release.sh", files, files / "app.apk")
    assert missing.returncode == 1 and "promises signed releases" in missing.stderr

    fake = tmp_path / "apksigner"  # the real one needs a real app; the release workflow uses it
    fake.write_text('#!/bin/sh\n[ "$1" = verify ] && echo "Signer #1" && exit 0\ntest -s "$3" && test -n "$PASSWORD"\n')
    fake.chmod(0o755)
    signed = run(
        "sign-release.sh",
        files,
        files / "app.apk",
        APKSIGNER=str(fake),
        KEYSTORE=base64.b64encode((keys / "android.p12").read_bytes()).decode(),
        PASSWORD=(keys / "android.password").read_text().strip(),
        RELEASE_KEY=(keys / "release").read_text().strip(),
    )
    assert signed.returncode == 0 and "Signed by the release key" in signed.stdout, signed.stderr

    (files / "package.deb").write_bytes(b"altered")
    assert run("verify-release.sh", files).returncode != 0
    sums = subprocess.run(["sha256sum", "app.apk", "package.deb"], cwd=files, capture_output=True, check=True)
    (files / "SHA256SUMS").write_bytes(sums.stdout)  # the list altered to match
    assert "signature is WRONG" in run("verify-release.sh", files).stderr
    (files / "SHA256SUMS.sig").unlink()
    assert "signature is missing" in run("verify-release.sh", files).stderr


def test_a_release_without_keys_says_so(release):
    _, files, run = release
    done = run("sign-release.sh", files, files / "app.apk")
    assert done.returncode == 0 and "not signed" in done.stdout and "not forgery" in done.stderr
