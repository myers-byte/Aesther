"""A private directory that jobs may read and change.

Every path is walked one component at a time from an open directory handle and no
symbolic link is followed, so a path cannot leave the workspace even if its contents
change during the walk. Writes replace files atomically, and each version is kept by
its digest so it can be restored.
"""

import fcntl
import hashlib
import os
import re
import stat
import uuid
from contextlib import contextmanager
from pathlib import Path

MAX_FILE_BYTES = 1024 * 1024
MAX_HISTORY_BYTES = 256 * 1024 * 1024
MAX_ENTRIES = 1000
MAX_WORKSPACE_BYTES = 1024 * 1024 * 1024
MAX_WORKSPACE_FILES = 10000
MAX_DEPTH = 16
ABSENT = "absent"


class WorkspaceError(ValueError):
    pass


class WorkspaceConflict(WorkspaceError):
    """The file is not in the state the caller expected."""

    status = 409


def digest(content):
    return hashlib.sha256(content).hexdigest()


def _parts(path):
    if not isinstance(path, str) or not path or len(path) > 1024 or path.startswith("/"):
        raise WorkspaceError("path must be relative to the workspace")
    parts = path.split("/")
    if len(parts) > MAX_DEPTH or any(
        part in ("", ".", "..") or len(part.encode()) > 200 or re.search(r"[\x00-\x1f\x7f]", part) for part in parts
    ):
        raise WorkspaceError("path has an unsafe or overlong component")
    return parts


class Workspace:
    def __init__(self, root):
        self.root = Path(root) / "files"
        self.history = Path(root) / "history"
        for folder in (self.root, self.history):
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)

    @contextmanager
    def _lock(self):
        """Serialise changes across threads and processes."""
        with (self.history / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    @contextmanager
    def _folder(self, parts, create=False):
        """Open a directory by walking from the root without following links."""
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        handle = os.open(self.root, flags)
        try:
            for part in parts:
                if create:
                    try:
                        os.mkdir(part, 0o700, dir_fd=handle)
                    except FileExistsError:
                        pass
                try:
                    following = os.open(part, flags, dir_fd=handle)
                except FileNotFoundError:
                    raise WorkspaceError("folder does not exist: " + "/".join(parts)) from None
                except OSError:
                    raise WorkspaceError("path goes through something that is not a folder") from None
                os.close(handle)
                handle = following
            yield handle
        finally:
            os.close(handle)

    @staticmethod
    def _load(folder, name):
        """Return a file's bytes, or ``None`` when it does not exist."""
        try:
            handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=folder)
        except FileNotFoundError:
            return None
        except OSError:
            raise WorkspaceError("path is not a regular file") from None
        with os.fdopen(handle, "rb") as stream:
            if not stat.S_ISREG(os.fstat(handle).st_mode):
                raise WorkspaceError("path is not a regular file")
            content = stream.read(MAX_FILE_BYTES + 1)
        if len(content) > MAX_FILE_BYTES:
            raise WorkspaceError(f"file is larger than {MAX_FILE_BYTES} bytes")
        return content

    @staticmethod
    def _replace(folder, name, content):
        partial = f".{uuid.uuid4().hex}.partial"
        handle = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
        try:
            with os.fdopen(handle, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(handle)
            os.replace(partial, name, src_dir_fd=folder, dst_dir_fd=folder)
        except BaseException:
            try:
                os.unlink(partial, dir_fd=folder)
            except FileNotFoundError:
                pass
            raise
        os.fsync(folder)

    def _remember(self, content):
        """Keep a version under its digest, dropping the oldest versions beyond the size limit."""
        name = digest(content)
        handle = os.open(self.history, os.O_RDONLY | os.O_DIRECTORY)
        try:
            self._replace(handle, name, content)
        finally:
            os.close(handle)
        versions = sorted(
            ((path.stat(), path) for path in self.history.iterdir() if len(path.name) == 64),
            key=lambda item: item[0].st_mtime_ns,
        )
        total = sum(info.st_size for info, _ in versions)
        for info, path in versions[:-1]:
            if total <= MAX_HISTORY_BYTES:
                break
            path.unlink()
            total -= info.st_size
        return name

    def _usage(self):
        sizes = [os.lstat(os.path.join(base, name)).st_size for base, _, names in os.walk(self.root) for name in names]
        return len(sizes), sum(sizes)

    @staticmethod
    def _expect(path, current, expected):
        found = ABSENT if current is None else digest(current)
        if expected is not None and expected != found:
            raise WorkspaceConflict(f"{path} changed: expected {expected}, found {found}")

    def read(self, path):
        *folders, name = _parts(path)
        with self._folder(folders) as folder:
            content = self._load(folder, name)
        if content is None:
            raise WorkspaceError("file does not exist: " + path)
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            raise WorkspaceError("only UTF-8 text files can be read") from None
        return {"path": path, "content": text, "sha256": digest(content), "bytes": len(content)}

    def write(self, path, content, expected_sha256=None):
        """Replace a file. Repeating a write that already happened changes nothing."""
        data = content.encode("utf-8")
        if len(data) > MAX_FILE_BYTES:
            raise WorkspaceError(f"content is larger than {MAX_FILE_BYTES} bytes")
        *folders, name = _parts(path)
        with self._lock(), self._folder(folders, create=True) as folder:
            current = self._load(folder, name)
            result = {"path": path, "sha256": digest(data), "bytes": len(data)}
            if current == data:
                return {**result, "changed": False}
            self._expect(path, current, expected_sha256)
            files, used = self._usage()
            if current is None and files >= MAX_WORKSPACE_FILES:
                raise WorkspaceError(f"the workspace already holds {files} files")
            if used + len(data) - len(current or b"") > MAX_WORKSPACE_BYTES:
                raise WorkspaceError(f"the workspace is limited to {MAX_WORKSPACE_BYTES} bytes")
            previous = None if current is None else self._remember(current)
            self._replace(folder, name, data)
            return {**result, "changed": True, "previous_sha256": previous}

    def delete(self, path, expected_sha256):
        *folders, name = _parts(path)
        with self._lock(), self._folder(folders) as folder:
            current = self._load(folder, name)
            if current is None:
                return {"path": path, "changed": False}
            self._expect(path, current, expected_sha256)
            previous = self._remember(current)
            os.unlink(name, dir_fd=folder)
            os.fsync(folder)
            return {"path": path, "changed": True, "previous_sha256": previous}

    def restore(self, path, sha256):
        if not re.fullmatch(r"[0-9a-f]{64}", sha256):
            raise WorkspaceError("sha256 must be 64 lowercase hexadecimal characters")
        try:
            content = (self.history / sha256).read_bytes()
        except FileNotFoundError:
            raise WorkspaceError("that version is not in the workspace history") from None
        if digest(content) != sha256:
            raise WorkspaceError("that version is damaged")
        return self.write(path, content.decode("utf-8"))

    def list(self, path=None):
        """List files below a folder, at most ``MAX_ENTRIES``."""
        parts = _parts(path) if path else []
        entries, truncated = [], False
        with self._folder(parts) as top:
            for base, folders, files, handle in os.fwalk(".", dir_fd=top, follow_symlinks=False):
                folders.sort()
                for name in sorted(files):
                    if name.startswith(".") and name.endswith(".partial"):
                        continue
                    if len(entries) >= MAX_ENTRIES:
                        truncated = True
                        break
                    info = os.stat(name, dir_fd=handle, follow_symlinks=False)
                    if stat.S_ISREG(info.st_mode):
                        relative = os.path.normpath("/".join([*parts, base, name]))
                        entries.append({"path": relative, "bytes": info.st_size, "modified": info.st_mtime})
                if truncated:
                    break
        return {"files": entries, "truncated": truncated}
