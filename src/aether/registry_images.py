"""Machine images in any container registry (OCI distribution 1.1), beside your container images."""

import base64
import hashlib
import json
import re
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urljoin
from urllib.request import HTTPRedirectHandler, Request, build_opener

KIND = "application/vnd.aether.machine-image.v1"
MANIFEST = "application/vnd.oci.image.manifest.v1+json"
REFERENCE = re.compile(r"([a-z0-9.-]+(?::\d+)?)/([a-z0-9._/-]+?)(?::([\w.-]{1,128})|@(sha256:[0-9a-f]{64}))?")
PIECE = 8 << 20


class RegistryError(ValueError):
    pass


class _NoCredentialsElsewhere(HTTPRedirectHandler):
    """Registries send downloads to other servers, which must not see the password."""

    def redirect_request(self, *args):
        request = super().redirect_request(*args)
        if request is not None:
            request.remove_header("Authorization")
        return request


class Registry:
    def __init__(self, reference, user="", password=""):
        found = REFERENCE.fullmatch(reference or "")
        if not found:
            raise RegistryError("write an address like registry.example.com/team/web:1.0")
        self.host, self.name, self.tag = found[1], found[2], found[4] or found[3] or "latest"
        local = re.match(r"(localhost|127\.0\.0\.1)(:|$)", self.host)
        self.base = f"{'http' if local else 'https'}://{self.host}/v2/{self.name}/"
        self.basic = base64.b64encode(f"{user}:{password}".encode()).decode() if user else None
        self.token, self.open = None, build_opener(_NoCredentialsElsewhere).open

    def _call(self, method, url, data=None, headers=None, tried=False):
        headers = dict(headers or {})
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        elif self.basic:
            headers["Authorization"] = f"Basic {self.basic}"
        try:
            return self.open(Request(urljoin(self.base, url), data, headers, method=method), timeout=300)
        except HTTPError as error:
            challenge = error.headers.get("WWW-Authenticate", "")
            if error.code == 401 and not tried and challenge.lower().startswith("bearer "):
                self._sign_in(challenge)
                return self._call(method, url, data, headers, True)
            raise RegistryError(f"{self.host} said {error.code} {error.reason}") from None
        except OSError as error:
            raise RegistryError(f"{self.host} did not answer: {error}") from None

    def _sign_in(self, challenge):
        fields = dict(re.findall(r'(\w+)="([^"]*)"', challenge))
        if not fields.get("realm", "").startswith("https://"):
            raise RegistryError("the registry asks to sign in without encryption")
        scope = f"repository:{self.name}:pull,push" if self.basic else f"repository:{self.name}:pull"
        query = f"?service={quote(fields.get('service', ''))}&scope={quote(scope)}"
        headers = {"Authorization": f"Basic {self.basic}"} if self.basic else {}
        try:
            with self.open(Request(fields["realm"] + query, headers=headers), timeout=60) as answer:
                said = json.loads(answer.read(1 << 20))
        except HTTPError as error:
            raise RegistryError(f"signing in failed: {error.code}") from None
        self.token = said.get("token") or said.get("access_token")

    def _has(self, digest):
        try:
            self._call("HEAD", f"blobs/{digest}").close()
            return True
        except RegistryError as error:
            if " 404 " in str(error):
                return False
            raise

    def _send(self, digest, read, size, check):
        if self._has(digest):
            return
        with self._call("POST", "blobs/uploads/", b"") as answer:
            where = answer.headers["Location"]
        sent = 0
        while sent < size:
            check()
            data = read(PIECE)
            span = {"Content-Type": "application/octet-stream", "Content-Range": f"{sent}-{sent + len(data) - 1}"}
            with self._call("PATCH", where, data, span) as answer:
                where = answer.headers["Location"]
            sent += len(data)
        self._call("PUT", f"{where}{'&' if '?' in where else '?'}digest={quote(digest)}", b"").close()

    def push(self, path, digest, details, check=lambda: None):
        path = Path(path)
        config = json.dumps(details, sort_keys=True).encode()
        marks = [{"digest": f"sha256:{hashlib.sha256(config).hexdigest()}", "size": len(config), "mediaType": KIND}]
        parts = iter((config,))
        self._send(marks[0]["digest"], lambda _: next(parts), len(config), check)
        size = path.stat().st_size
        with path.open("rb") as stream:
            self._send(digest, stream.read, size, check)
        layer = {"digest": digest, "size": size, "mediaType": "application/octet-stream"}
        manifest = json.dumps(
            {"schemaVersion": 2, "mediaType": MANIFEST, "artifactType": KIND, "config": marks[0], "layers": [layer]}
        ).encode()
        self._call("PUT", f"manifests/{self.tag}", manifest, {"Content-Type": MANIFEST}).close()
        where = f"{self.host}/{self.name}"
        return {"pushed": f"{where}:{self.tag}", "manifest": f"sha256:{hashlib.sha256(manifest).hexdigest()}"}

    def pull(self, target, room=lambda size: None, check=lambda: None):
        """Download an image and check every byte against the name it goes by."""
        with self._call("GET", f"manifests/{self.tag}", headers={"Accept": MANIFEST}) as answer:
            body = answer.read(4 << 20)
        if self.tag.startswith("sha256:") and "sha256:" + hashlib.sha256(body).hexdigest() != self.tag:
            raise RegistryError("the registry answered with something else")
        manifest = json.loads(body)
        if manifest.get("artifactType") != KIND or len(manifest.get("layers", [])) != 1:
            raise RegistryError("that is a container image, not an AETHER machine image")
        layer = manifest["layers"][0]
        room(layer["size"])
        hashed, size = hashlib.sha256(), 0
        with self._call("GET", f"blobs/{layer['digest']}") as answer, Path(target).open("wb") as stream:
            while data := answer.read(1 << 20):
                check()
                size += len(data)
                if size > layer["size"]:
                    break
                hashed.update(data)
                stream.write(data)
        if "sha256:" + hashed.hexdigest() != layer["digest"] or size != layer["size"]:
            raise RegistryError("the download does not match its fingerprint")
        with self._call("GET", f"blobs/{manifest['config']['digest']}") as answer:
            config = answer.read(1 << 20)
        if "sha256:" + hashlib.sha256(config).hexdigest() != manifest["config"]["digest"]:
            raise RegistryError("the description does not match its fingerprint")
        return {"image": layer["digest"], "bytes": size, "details": json.loads(config)}
