# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Trusted transport/session identity for Meshranium IPC authorization."""

from __future__ import annotations

from dataclasses import dataclass

from solidwriting.integrations.meshranium.policy import canonical_app_key

__all__ = ["REMOTE_ORIGINS", "TransportIdentity"]

REMOTE_ORIGINS: frozenset[str] = frozenset({"lan", "mobile", "relay"})
_ALLOWED_ORIGINS: frozenset[str] = frozenset(
    {"local", "desktop", "lan", "mobile", "relay", "scheme"}
)


@dataclass(frozen=True, slots=True)
class TransportIdentity:
    """Source and origin established by the local transport or session.

    Client-asserted envelope fields (``origin`` and ``source``) are display
    metadata only; authorization uses these fields supplied by the endpoint
    configuration or the authenticated session credential.
    """

    source_app: str
    origin: str = "local"
    session: str = "local-ipc"

    def __post_init__(self) -> None:
        normalized_app = canonical_app_key(self.source_app)
        if not normalized_app or normalized_app == "unknown":
            raise ValueError("Transport identity requires a source application.")
        object.__setattr__(self, "source_app", normalized_app)
        origin = str(self.origin or "").strip().lower()
        if origin not in _ALLOWED_ORIGINS:
            raise ValueError(f"Unsupported transport origin {self.origin!r}.")
        object.__setattr__(self, "origin", origin)
        if not str(self.session).strip():
            raise ValueError("Transport identity requires a session label.")

    @property
    def is_remote(self) -> bool:
        """Return True when the transport entered through LAN, mobile, or relay."""
        return self.origin in REMOTE_ORIGINS
