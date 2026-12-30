# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors

"""Local-only diagnostics preview and redacted export.

Diagnostics are opt-in through ``SW_DIAG=1``.  The export helper never sends
data over the network: it only reads local diagnostic files, redacts user and
machine identifiers, and writes a zip after the user has seen the preview.
"""

from __future__ import annotations

import getpass
import hashlib
import json
import os
import platform
import re
import socket
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

_USER_RE = re.compile(r"(?i)\b[A-Z]:\\Users\\[^\\\s\"']+")
_POSIX_HOME_RE = re.compile(r"/(?:home|Users)/[^/\s\"']+")
_PRIVATE_IP_RE = re.compile(r"\b(?:10|192\.168|172\.(?:1[6-9]|2\d|3[01]))(?:\.\d{1,3}){2,3}\b")
_EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_>])(?:[A-Za-z]:\\[^\s\"']+|/(?:[^\s\"']+))"
)
_SERIAL_RE = re.compile(
    r"\b(?=[A-Z0-9-]{8,}\b)(?=(?:[^A-Z]*[A-Z]){2})"
    r"(?=(?:[^0-9]*[0-9]){3})[A-Z0-9-]{8,}\b"
)


@dataclass(frozen=True, slots=True)
class DiagnosticEntry:
    """One redacted local diagnostic file staged for export."""

    name: str
    sanitized_text: str
    original_bytes: int


@dataclass(frozen=True, slots=True)
class DiagnosticPreview:
    """User-visible preview produced before any zip is written."""

    entries: tuple[DiagnosticEntry, ...]
    created_at: str
    platform_name: str
    python_version: str

    def summary_lines(self) -> list[str]:
        lines = [
            "SolidWriting diagnostics preview",
            f"Created: {self.created_at}",
            f"Platform: {self.platform_name}",
            f"Python: {self.python_version}",
            "",
        ]
        for entry in self.entries:
            lines.append(f"--- {entry.name} ({entry.original_bytes} bytes) ---")
            lines.append(entry.sanitized_text.rstrip("\n"))
            lines.append("")
        return lines

    def summary_text(self) -> str:
        return "\n".join(self.summary_lines())


def _known_tokens() -> list[str]:
    tokens: list[str] = []
    for candidate in (
        os.environ.get("USERNAME"),
        os.environ.get("USER"),
        _safe_username(),
        socket.gethostname(),
        os.environ.get("COMPUTERNAME"),
    ):
        text = (candidate or "").strip()
        if len(text) >= 3 and text.lower() not in {"user", "admin", "root"}:
            tokens.append(text)
    return sorted(set(tokens), key=len, reverse=True)


def _safe_username() -> str:
    try:
        return getpass.getuser()
    except Exception:
        return ""


def redact_text(text: str, *, extra_tokens: tuple[str, ...] = ()) -> str:
    """Mask local paths, usernames, hostnames, emails and private addresses."""
    result = text.replace("\r\n", "\n").replace("\r", "\n")
    result = _EMAIL_RE.sub("<EMAIL>", result)
    home_names = [
        match.group(0).replace("\\", "/").rsplit("/", 1)[-1]
        for pattern in (_USER_RE, _POSIX_HOME_RE)
        for match in pattern.finditer(result)
    ]
    result = _USER_RE.sub(r"<USER_HOME>", result)
    result = _POSIX_HOME_RE.sub("<HOME>", result)
    tokens = _known_tokens() + list(extra_tokens) + home_names
    for token in tokens:
        if not token:
            continue
        escaped = re.escape(token)
        result = re.sub(escaped, "<REDACTED>", result, flags=re.IGNORECASE)
    result = _PRIVATE_IP_RE.sub("<PRIVATE_IP>", result)
    result = _SERIAL_RE.sub("<ID>", result)
    # Remaining absolute paths outside the home directory keep the basename.
    def _basename(match: re.Match[str]) -> str:
        tail = match.group(0).replace("\\", "/").rsplit("/", 1)[-1]
        return f"<PATH>/{tail}"

    result = _PATH_RE.sub(_basename, result)
    return result


def _default_files() -> list[Path]:
    files: list[Path] = []
    configured = os.environ.get("SW_DIAG_FILE", "").strip()
    if configured:
        candidate = Path(configured)
        if candidate.is_file():
            files.append(candidate)
            for suffix in (".stack", ".crash"):
                sibling = candidate.with_suffix(candidate.suffix + suffix)
                if sibling.is_file() and sibling not in files:
                    files.append(sibling)
    temp_dir = Path(tempfile.gettempdir())
    patterns = (
        "solidwriting-diag-*.log",
        "solidwriting-diag-*.log.stack",
        "solidwriting-diag-*.log.crash",
    )
    for pattern in patterns:
        for candidate in sorted(temp_dir.glob(pattern)):
            if candidate.is_file() and candidate not in files:
                files.append(candidate)
    return files


def build_preview(
    paths: list[Path] | None = None,
    *,
    max_bytes: int = 2_000_000,
) -> DiagnosticPreview:
    """Read local files and produce a redacted preview without writing anything."""
    selected = list(paths) if paths is not None else _default_files()
    entries: list[DiagnosticEntry] = []
    for path in selected:
        try:
            raw = path.read_bytes()[:max_bytes]
        except OSError:
            continue
        text = raw.decode("utf-8", errors="replace")
        sanitized = redact_text(text)
        entries.append(
            DiagnosticEntry(
                name=path.name,
                sanitized_text=sanitized,
                original_bytes=len(raw),
            )
        )
    return DiagnosticPreview(
        entries=tuple(entries),
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        platform_name=platform.platform(),
        python_version=sys.version.split()[0],
    )


def _default_app_version() -> str:
    version_file = Path(__file__).resolve().parents[1] / "VERSION"
    try:
        text = version_file.read_text(encoding="utf-8").strip()
        if text:
            return text
    except OSError:
        pass
    return "2.5.0"


def write_preview_zip(
    preview: DiagnosticPreview,
    destination: Path,
    *,
    app_version: str | None = None,
) -> Path:
    """Write the already previewed/redacted diagnostics as a local zip file."""
    resolved_version = app_version or _default_app_version()
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        manifest_entries = []
        for entry in preview.entries:
            payload = entry.sanitized_text.encode("utf-8")
            archive.writestr(f"logs/{entry.name}", payload)
            manifest_entries.append(
                {
                    "name": entry.name,
                    "bytes": len(payload),
                    "sha256": hashlib.sha256(payload).hexdigest(),
                }
            )
        manifest = {
            "application": "SolidWriting",
            "version": resolved_version,
            "created_at": preview.created_at,
            "platform": preview.platform_name,
            "python": preview.python_version,
            "redaction": (
                "local paths, usernames, hostnames, emails, private IP addresses "
                "and identifier-like tokens"
            ),
            "files": manifest_entries,
        }
        archive.writestr("manifest.json", json.dumps(manifest, indent=2) + "\n")
    return destination


def export_diagnostics(destination: Path, *, paths: list[Path] | None = None) -> Path:
    """Convenience wrapper: preview/redact local diagnostics then write a zip."""
    return write_preview_zip(build_preview(paths), destination)


__all__ = [
    "DiagnosticEntry",
    "DiagnosticPreview",
    "build_preview",
    "export_diagnostics",
    "redact_text",
    "write_preview_zip",
]
