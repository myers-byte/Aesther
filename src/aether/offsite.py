"""Copies of backups in S3-compatible storage, locked so that not even this computer can delete them early."""

import base64
import datetime
import hashlib
import hmac
import os
import re
import xml.etree.ElementTree as Tree
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

PART = 64 << 20


class OffsiteError(ValueError):
    pass


def sign(method, url, headers, payload_hash, access, secret, region, now):
    """AWS Signature Version 4. Returns the headers to send."""
    parts = urlsplit(url)
    day, stamp = now.strftime("%Y%m%d"), now.strftime("%Y%m%dT%H%M%SZ")
    headers = {**headers, "host": parts.netloc, "x-amz-date": stamp, "x-amz-content-sha256": payload_hash}
    names = sorted(name.lower() for name in headers)
    lower = {name.lower(): " ".join(str(value).split()) for name, value in headers.items()}
    query = "&".join(sorted(item if "=" in item else item + "=" for item in parts.query.split("&") if item))
    listed = "".join(f"{name}:{lower[name]}\n" for name in names)
    request = "\n".join((method, parts.path or "/", query, listed, ";".join(names), payload_hash))
    scope = f"{day}/{region}/s3/aws4_request"
    text = "\n".join(("AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(request.encode()).hexdigest()))
    key = ("AWS4" + secret).encode()
    for item in (day, region, "s3", "aws4_request"):
        key = hmac.digest(key, item.encode(), "sha256")
    mark = hmac.new(key, text.encode(), "sha256").hexdigest()
    credential = f"Credential={access}/{scope}, SignedHeaders={';'.join(names)}, Signature={mark}"
    return {**headers, "Authorization": f"AWS4-HMAC-SHA256 {credential}"}


class Offsite:
    def __init__(self, endpoint, bucket, access, secret, region="us-east-1", lock_days=30):
        if not re.fullmatch(r"https?://[^/\s]+", endpoint or "") or not re.fullmatch(r"[a-z0-9.-]{3,63}", bucket or ""):
            raise OffsiteError("off-site storage needs an endpoint like https://s3.example.com and a bucket name")
        if endpoint.startswith("http://") and not re.match(r"http://(127\.|localhost|\[::1\])", endpoint):
            raise OffsiteError("off-site storage must use https")
        self.base, self.access, self.secret = f"{endpoint}/{bucket}", access or "", secret or ""
        self.region, self.lock_days = region, int(lock_days)

    def _call(self, method, path="", query="", body=b"", headers=None, timeout=600):
        url = self.base + (f"/{quote(path)}" if path else "") + (f"?{query}" if query else "")
        now = datetime.datetime.now(datetime.UTC)
        mark = hashlib.sha256(body).hexdigest()
        if body:  # locked buckets insist on it
            whole = hashlib.md5(body, usedforsecurity=False).digest()
            headers = {**(headers or {}), "content-md5": base64.b64encode(whole).decode()}
        signed = sign(method, url, headers or {}, mark, self.access, self.secret, self.region, now)
        signed.pop("host")
        try:
            with urlopen(Request(url, body or None, signed, method=method), timeout=timeout) as answer:
                return answer.read(), answer.headers
        except HTTPError as error:
            found = re.search(rb"<Message>(.*?)</Message>", error.read(4096))
            raise OffsiteError(
                f"the storage said {error.code}: {found[1].decode() if found else error.reason}"
            ) from None
        except OSError as error:
            raise OffsiteError(f"the storage did not answer: {error}") from None

    def _lock_headers(self):
        if not self.lock_days:
            return {}
        until = datetime.datetime.now(datetime.UTC) + datetime.timedelta(days=self.lock_days)
        return {
            "x-amz-object-lock-mode": "COMPLIANCE",
            "x-amz-object-lock-retain-until-date": until.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }

    def put(self, path, name, check=lambda: None):
        """Send a file in pieces, then ask the storage to confirm its size."""
        path = Path(path)
        with path.open("rb") as stream:
            whole = hashlib.file_digest(stream, "sha256").hexdigest()
        headers = {**self._lock_headers(), "x-amz-meta-sha256": whole}
        answer, _ = self._call("POST", name, "uploads=", headers=headers)
        upload = quote(Tree.fromstring(answer).findtext("{*}UploadId") or "", safe="")
        parts, size = [], 0
        try:
            with path.open("rb") as stream:
                while (data := stream.read(PART)) or not parts:
                    check()
                    number = len(parts) + 1
                    _, told = self._call("PUT", name, f"partNumber={number}&uploadId={upload}", data)
                    parts.append(told["ETag"])
                    size += len(data)
            listed = "".join(
                f"<Part><PartNumber>{n}</PartNumber><ETag>{mark}</ETag></Part>" for n, mark in enumerate(parts, 1)
            )
            body = f"<CompleteMultipartUpload>{listed}</CompleteMultipartUpload>".encode()
            done, _ = self._call("POST", name, f"uploadId={upload}", body)
            if b"<Error" in done:
                raise OffsiteError("the storage could not finish the upload")
        except BaseException:
            self._call("DELETE", name, f"uploadId={upload}")
            raise
        _, told = self._call("HEAD", name)
        if int(told["Content-Length"]) != size or told.get("x-amz-meta-sha256") != whole:
            raise OffsiteError("the storage kept something else than was sent")
        until = told.get("x-amz-object-lock-retain-until-date")
        if self.lock_days and not until:
            raise OffsiteError("the storage did not lock the copy; turn on object lock for this bucket")
        return {"name": name, "bytes": size, "sha256": whole, "locked_until": until}

    def list(self, prefix=""):
        answer, _ = self._call("GET", query=f"list-type=2&max-keys=1000&prefix={quote(prefix, safe='')}")
        tree = Tree.fromstring(answer)
        return [
            {"name": i.findtext("{*}Key"), "bytes": int(i.findtext("{*}Size")), "at": i.findtext("{*}LastModified")}
            for i in tree.iterfind("{*}Contents")
        ]

    def fetch(self, name, target):
        """Bring a copy back and check it against the fingerprint stored with it."""
        _, told = self._call("HEAD", name)
        size, hashed = int(told["Content-Length"]), hashlib.sha256()
        with Path(target).open("wb") as stream:
            for start in range(0, size, PART):
                span = f"bytes={start}-{min(size, start + PART) - 1}"
                data, _ = self._call("GET", name, headers={"range": span})
                hashed.update(data)
                stream.write(data)
        if hashed.hexdigest() != told.get("x-amz-meta-sha256"):
            Path(target).unlink()
            raise OffsiteError("the copy does not match its fingerprint")
        return {"name": name, "bytes": size, "sha256": hashed.hexdigest()}


def from_settings():
    """The storage chosen in Settings."""
    given = [os.environ.get(f"AETHER_OFFSITE_{name}", "") for name in ("ENDPOINT", "BUCKET", "KEY", "SECRET")]
    region = os.environ.get("AETHER_OFFSITE_REGION") or "us-east-1"
    return Offsite(*given, region, int(os.environ.get("AETHER_OFFSITE_LOCK_DAYS") or "30"))
