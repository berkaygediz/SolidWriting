# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Shared local-IPC hardening: per-user runtime paths, tokens, and path allowlists."""

from __future__ import annotations

import getpass
import hashlib
import hmac
import os
import secrets
import stat
import sys
import tempfile
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

__all__ = [
    "atomic_write_bytes",
    "atomic_write_with",
    "default_user_endpoint",
    "endpoint_token_name",
    "ensure_allowed_path",
    "get_or_create_endpoint_token",
    "get_or_create_token",
    "is_path_within_roots",
    "normalize_path",
    "read_token",
    "runtime_directory",
    "safe_remove_unix_socket",
    "token_path",
    "user_scope_key",
    "verify_token",
]

def user_scope_key() -> str:
    """Return a stable, non-secret identifier for the current operating-system user."""
    try:
        user = getpass.getuser()
    except Exception:  # noqa: BLE001 - getuser can fail in service accounts
        user = os.environ.get("USERNAME") or os.environ.get("USER") or "user"
    if os.name != "nt" and hasattr(os, "getuid"):
        user = f"{user}:{os.getuid()}"
    seed = f"{os.name}:{user}"
    return hashlib.sha256(seed.encode("utf-8", errors="replace")).hexdigest()[:12]


def runtime_directory(*, create: bool = True) -> Path:
    """Return the per-user runtime directory for IPC endpoints and tokens."""
    override = os.environ.get("SOLIDWRITING_RUNTIME_DIR")
    if override:
        path = Path(override).expanduser()
    elif sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if base:
            path = Path(base) / "SolidWriting" / "runtime"
        else:
            path = Path(tempfile.gettempdir()) / f"solidwriting-{user_scope_key()}"
    elif sys.platform == "darwin":
        path = Path(tempfile.gettempdir()) / f"solidwriting-{user_scope_key()}"
    else:
        xdg = os.environ.get("XDG_RUNTIME_DIR")
        if xdg:
            path = Path(xdg) / "solidwriting"
        else:
            path = Path(tempfile.gettempdir()) / f"solidwriting-{user_scope_key()}"
    if create:
        path.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            try:
                path.chmod(0o700)
            except OSError:
                pass
    return path


def default_user_endpoint(name: str) -> str:
    """Return a per-user pipe (Windows) or runtime socket path (POSIX)."""
    if sys.platform == "win32":
        return rf"\\.\pipe\solidwriting.{name}.{user_scope_key()}"
    return str(runtime_directory(create=False) / f"{name}.sock")


def _safe_token_name(name: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in name)
    return cleaned or "token"


def token_path(name: str) -> Path:
    """Return the per-user secret token file for ``name``."""
    return runtime_directory() / f"{_safe_token_name(name)}.token"


def endpoint_token_name(scope: str, endpoint: str) -> str:
    """Return a stable token name scoped to one IPC endpoint."""
    digest = hashlib.sha256(endpoint.encode("utf-8", errors="replace")).hexdigest()[:20]
    return f"{_safe_token_name(scope)}-{digest}"


def _read_secret_file(path: Path) -> str | None:
    try:
        info = os.lstat(path)
    except OSError:
        return None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        return None
    try:
        value = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return value or None


def read_token(name: str) -> str | None:
    """Read an existing per-user token without creating one."""
    return _read_secret_file(token_path(name))


def _write_secret_file(path: Path, value: str) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        try:
            path.parent.chmod(0o700)
        except OSError:
            pass
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(path, flags, 0o600)
    except FileExistsError:
        return False
    except OSError:
        return False
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(value)
        return True
    except OSError:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def get_or_create_token(name: str) -> str:
    """Return a persistent high-entropy per-user token, creating it on first use."""
    existing = read_token(name)
    if existing is not None and len(existing) >= 32:
        return existing
    candidate = secrets.token_urlsafe(32)
    path = token_path(name)
    if _write_secret_file(path, candidate):
        return candidate
    # Another process may have won the creation race.
    raced = read_token(name)
    if raced is not None and len(raced) >= 32:
        return raced
    # Existing file was corrupt/empty or unwritable: replace it best-effort.
    try:
        tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
        if _write_secret_file(tmp, candidate):
            os.replace(tmp, path)
            return candidate
    except OSError:
        pass
    return candidate


def get_or_create_endpoint_token(scope: str, endpoint: str) -> str:
    """Return the shared per-user token for ``endpoint``."""
    return get_or_create_token(endpoint_token_name(scope, endpoint))


def verify_token(expected: str, actual: object) -> bool:
    """Constant-time token comparison; empty or non-string values never match."""
    if not isinstance(expected, str) or not isinstance(actual, str):
        return False
    if not expected or not actual:
        return False
    return hmac.compare_digest(expected.encode("utf-8"), actual.encode("utf-8"))


def normalize_path(path: str | os.PathLike[str]) -> Path:
    """Resolve symlinks/junctions and return an absolute canonical path."""
    raw = os.fspath(path)
    if not isinstance(raw, str) or "\x00" in raw or not raw.strip():
        raise ValueError("A non-empty filesystem path is required.")
    return Path(os.path.realpath(os.path.abspath(os.path.expanduser(raw))))


def is_path_within_roots(
    path: str | os.PathLike[str],
    roots: Iterable[str | os.PathLike[str]],
) -> bool:
    """Return True when the resolved ``path`` lies at or under a resolved root."""
    try:
        candidate = normalize_path(path)
    except ValueError:
        return False
    candidate_key = os.path.normcase(str(candidate))
    for root in roots:
        try:
            root_path = normalize_path(root)
        except ValueError:
            continue
        root_key = os.path.normcase(str(root_path))
        if candidate_key == root_key:
            return True
        try:
            common = os.path.commonpath([candidate_key, root_key])
        except ValueError:
            continue
        if common == root_key:
            return True
    return False


def ensure_allowed_path(
    path: str | os.PathLike[str],
    roots: Sequence[str | os.PathLike[str]],
    *,
    extensions: Iterable[str] | None = None,
    must_exist: bool = False,
    kind: str = "file",
) -> Path:
    """Validate ``path`` against configured roots and an optional extension allowlist."""
    if not roots:
        raise PermissionError("No allowed filesystem roots are configured.")
    resolved = normalize_path(path)
    if not is_path_within_roots(resolved, roots):
        raise PermissionError(f"Path is outside the allowed roots: {path}")
    if extensions is not None:
        allowed = {ext.lower() if ext.startswith(".") else f".{ext.lower()}" for ext in extensions}
        if resolved.suffix.lower() not in allowed:
            raise ValueError(f"Path extension is not allowed: {resolved.suffix or '(none)'}")
    if kind == "dir":
        if must_exist and not resolved.is_dir():
            raise ValueError(f"Directory does not exist: {path}")
    elif kind == "file" and must_exist and not resolved.is_file():
        raise ValueError(f"File does not exist: {path}")
    return resolved


def atomic_write_bytes(path: str | os.PathLike[str], data: bytes) -> None:
    """Atomically replace ``path`` with ``data``, preserving the old file on failure."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=target.parent
    )
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def atomic_write_with[T](
    path: str | os.PathLike[str],
    writer: Callable[[Path], T],
) -> T:
    """Run ``writer`` against a sibling temp path and atomically install it."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=target.parent
    )
    tmp = Path(tmp_name)
    os.close(fd)
    try:
        tmp.unlink(missing_ok=True)
        result = writer(tmp)
        if not tmp.is_file():
            raise OSError("Export did not produce a temporary output file.")
        os.replace(tmp, target)
        return result
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def safe_remove_unix_socket(endpoint: str | os.PathLike[str]) -> None:
    """Remove a stale socket without following symlinks or touching other file types."""
    path = Path(endpoint)
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return
    if stat.S_ISLNK(info.st_mode):
        raise PermissionError(f"Refusing to remove symlink at IPC endpoint: {path}")
    if not stat.S_ISSOCK(info.st_mode):
        raise PermissionError(f"Refusing to remove non-socket file at IPC endpoint: {path}")
    if hasattr(os, "getuid") and info.st_uid != os.getuid():
        raise PermissionError(f"Refusing to remove socket owned by another user: {path}")
    path.unlink()
