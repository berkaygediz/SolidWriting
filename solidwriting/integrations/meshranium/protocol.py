# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Meshranium Protocol v1/v2 wire framing, envelopes, and URL scheme codec."""

from __future__ import annotations

import base64
import json
import re
import struct
import sys
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit

from solidwriting.integrations.ipc_security import runtime_directory

__all__ = [
    "FRIENDLY_ERROR_CODES",
    "MAX_FRAME_BYTES",
    "PIPE_NAME_UNIX",
    "PIPE_NAME_WINDOWS",
    "PROTOCOL_VERSION",
    "PROTOCOL_VERSION_V2",
    "REQUEST_ID_RE",
    "SUPPORTED_VERSIONS",
    "TYPED_TEMPLATES",
    "MeshraniumEnvelope",
    "MeshraniumResponse",
    "build_meshranium_request_id_url",
    "build_meshranium_url",
    "decode_frame",
    "encode_frame",
    "parse_meshranium_request_id",
    "parse_meshranium_url",
]

REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")

PROTOCOL_VERSION = 1
PROTOCOL_VERSION_V2 = 2
SUPPORTED_VERSIONS: tuple[int, ...] = (PROTOCOL_VERSION, PROTOCOL_VERSION_V2)
FRIENDLY_ERROR_CODES: tuple[str, ...] = (
    "app_not_running",
    "unsupported_action",
    "unsupported_version",
    "permission_denied",
    "conflict",
    "preview_expired",
    "invalid_message",
    "unknown_app",
)
TYPED_TEMPLATES: tuple[str, ...] = (
    "eksi.entries",
    "eksi.entry",
    "eksi.wordlists",
    "kick.chat",
    "kick.stream",
    "moderation.report",
)
MAX_FRAME_BYTES = 8 * 1024 * 1024
PIPE_NAME_WINDOWS = r"\\.\pipe\meshranium.solidwriting"
PIPE_NAME_UNIX = (
    str(runtime_directory(create=False) / "meshranium.sock")
    if sys.platform != "win32"
    else "/tmp/solidwriting.sock"
)


@dataclass(frozen=True, slots=True)
class MeshraniumEnvelope:
    """Incoming Meshranium Connect v1 request envelope."""

    v: int
    id: str
    origin: str
    app: str
    action: str
    payload: dict[str, Any] = field(default_factory=dict)
    source: dict[str, Any] = field(default_factory=dict)
    auth: str = ""

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> MeshraniumEnvelope:
        if not isinstance(raw, dict):
            raise ValueError("Envelope must be a JSON object")
        req_id = str(raw.get("id", "")).strip()
        app = str(raw.get("app", "")).strip().lower()
        action = str(raw.get("action", "")).strip()
        if action in ("ping", "hello", "capabilities") and not req_id:
            req_id = "probe"
        if not req_id or not app or not action:
            raise ValueError("Envelope requires non-empty id, app, and action")
        payload = raw.get("payload")
        source = raw.get("source")
        raw_auth = raw.get("auth", raw.get("auth_token", ""))
        return cls(
            v=int(raw.get("v", PROTOCOL_VERSION)),
            id=req_id,
            origin=str(raw.get("origin", "desktop")),
            app=app,
            action=action,
            payload=payload if isinstance(payload, dict) else {},
            source=source if isinstance(source, dict) else {},
            auth=raw_auth if isinstance(raw_auth, str) else "",
        )

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "v": self.v,
            "id": self.id,
            "origin": self.origin,
            "source": self.source,
            "app": self.app,
            "action": self.action,
            "payload": self.payload,
        }
        if self.auth:
            out["auth"] = self.auth
        return out


@dataclass(frozen=True, slots=True)
class MeshraniumResponse:
    """Outgoing Meshranium Connect v1 response envelope."""

    id: str
    status: str  # "ok" | "error"
    data: dict[str, Any] = field(default_factory=dict)
    code: str | None = None
    message: str | None = None
    v: int = PROTOCOL_VERSION

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "v": self.v,
            "id": self.id,
            "status": self.status,
        }
        if self.code is not None:
            out["code"] = self.code
        if self.data:
            out["data"] = self.data
        if self.message is not None:
            out["message"] = self.message
        return out


def encode_frame(obj: dict[str, Any]) -> bytes:
    """Encode a JSON object with a 4-byte little-endian unsigned length prefix."""
    body = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(body) > MAX_FRAME_BYTES:
        raise ValueError(f"Frame exceeds maximum size ({len(body)} > {MAX_FRAME_BYTES})")
    return struct.pack("<I", len(body)) + body


def decode_frame(data: bytes) -> tuple[dict[str, Any], bytes]:
    """Decode one length-prefixed JSON frame, returning ``(obj, remaining_bytes)``."""
    if len(data) < 4:
        raise ValueError("Incomplete frame header")
    length = struct.unpack_from("<I", data, 0)[0]
    if length > MAX_FRAME_BYTES:
        raise ValueError(f"Frame length {length} exceeds limit {MAX_FRAME_BYTES}")
    if len(data) < 4 + length:
        raise ValueError("Incomplete frame payload")
    raw = data[4 : 4 + length]
    obj = json.loads(raw.decode("utf-8"))
    if not isinstance(obj, dict):
        raise ValueError("Frame payload must be a JSON object")
    return obj, data[4 + length :]


def parse_meshranium_url(url: str) -> MeshraniumEnvelope:
    """Parse ``meshranium://<app>/<action>?d=<base64url envelope>`` into an envelope."""
    parts = urlsplit(url)
    if parts.scheme.lower() != "meshranium":
        raise ValueError(f"Expected meshranium:// URL scheme, got {parts.scheme!r}")
    app = parts.netloc.strip()
    action = parts.path.strip("/")
    qs = parse_qs(parts.query)
    raw_d = qs.get("d", [""])[0]
    if raw_d:
        pad = "=" * (-len(raw_d) % 4)
        decoded = base64.urlsafe_b64decode(raw_d + pad).decode("utf-8")
        obj = json.loads(decoded)
        if isinstance(obj, dict):
            obj.setdefault("origin", "scheme")
            if app:
                obj.setdefault("app", app)
            if action:
                obj.setdefault("action", action)
            return MeshraniumEnvelope.from_dict(obj)
    return MeshraniumEnvelope(
        v=PROTOCOL_VERSION,
        id="scheme-intent",
        origin="scheme",
        app=app or "solidwriting",
        action=action or "documentize",
        payload={},
    )


def build_meshranium_url(envelope: MeshraniumEnvelope) -> str:
    """Encode an envelope as a ``meshranium://`` URL for mobile/desktop handoff."""
    raw = json.dumps(envelope.to_dict(), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    return f"meshranium://{envelope.app}/{envelope.action}?d={b64}"


def parse_meshranium_request_id(url: str) -> tuple[str, str, str] | None:
    """Parse ``meshranium://<app>/<action>?request_id=<id>`` when present."""
    parts = urlsplit(url)
    if parts.scheme.lower() != "meshranium":
        raise ValueError(f"Expected meshranium:// URL scheme, got {parts.scheme!r}")
    qs = parse_qs(parts.query, keep_blank_values=True)
    if "request_id" not in qs:
        return None
    if set(qs) != {"request_id"} or len(qs["request_id"]) != 1:
        raise ValueError("Meshranium request_id link must contain only request_id.")
    req_id = qs["request_id"][0].strip()
    if not REQUEST_ID_RE.match(req_id):
        raise ValueError("Meshranium request_id contains invalid characters.")
    app = parts.netloc.strip().lower()
    action = parts.path.strip("/")
    if not app or not action or "/" in action:
        raise ValueError("Meshranium request_id link must specify app and single action.")
    return app, action, req_id


def build_meshranium_request_id_url(app: str, action: str, request_id: str) -> str:
    """Build a Meshranium v2 short ``request_id`` handoff URL."""
    clean_app = app.strip().lower()
    clean_action = action.strip().strip("/")
    clean_id = request_id.strip()
    if not clean_app or not clean_action or "/" in clean_action:
        raise ValueError("Meshranium request_id URL requires a valid app and action.")
    if not REQUEST_ID_RE.match(clean_id):
        raise ValueError("Meshranium request_id must be 1-128 ASCII alphanumeric/-/_ chars.")
    return f"meshranium://{clean_app}/{clean_action}?request_id={clean_id}"
