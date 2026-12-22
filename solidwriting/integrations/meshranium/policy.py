# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Permission policy, persistent consent records, and audit log for Meshranium."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from solidwriting.integrations.ipc_security import is_path_within_roots, normalize_path
from solidwriting.integrations.meshranium.protocol import MeshraniumEnvelope

__all__ = [
    "AuditEntry",
    "ConsentGrant",
    "DEFAULT_APP_PERMISSIONS",
    "MeshraniumAuditLog",
    "MeshraniumConsentStore",
    "MeshraniumPolicy",
    "canonical_app_key",
    "extract_source_app",
]

DEFAULT_APP_PERMISSIONS: dict[str, bool] = {
    "ukick": False,
    "mobile": False,
    "connect": False,
    "scheme": False,
    "llm": False,
    "solidwriting": False,
}


def canonical_app_key(raw_name: object) -> str:
    """Normalize an application identifier to its canonical policy key."""
    normalized = str(raw_name or "").strip().lower()
    if normalized.startswith("ukick"):
        return "ukick"
    if normalized in ("android", "ios", "phone", "meshranium_mobile", "mobile"):
        return "mobile"
    if normalized in ("meshranium-connect", "meshranium_connect", "connect", "desktop"):
        return "connect"
    if normalized in ("solidwriting-automation", "automation"):
        return "solidwriting-automation"
    return normalized or "unknown"


def extract_source_app(envelope: MeshraniumEnvelope) -> str:
    """Resolve a canonical source identifier for display; policy uses transport identity."""
    source = envelope.source or {}
    raw_name = (
        source.get("app")
        or source.get("name")
        or source.get("id")
        or envelope.origin
        or "unknown"
    )
    return canonical_app_key(raw_name)


def _default_config_directory() -> Path:
    override = os.environ.get("SOLIDWRITING_CONFIG_HOME")
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        root = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
        return root / "SolidWriting"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "SolidWriting"
    root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return root / "solidwriting"


@dataclass(frozen=True, slots=True)
class ConsentGrant:
    """One persistent user consent record keyed by application identity and path."""

    app: str
    path: str | None
    granted_at: str

    def to_dict(self) -> dict[str, str | None]:
        return {"app": self.app, "path": self.path, "granted_at": self.granted_at}


class MeshraniumConsentStore:
    """Persistent, visible and revocable consent records keyed by app + path."""

    schema_version = 1

    def __init__(self, path: Path | None = None, *, persist: bool = True) -> None:
        self.path = path if path is not None else (
            _default_config_directory() / "meshranium-consent.json" if persist else None
        )
        self._grants: dict[tuple[str, str | None], ConsentGrant] = {}
        self.load_warning: str | None = None
        if self.path is not None:
            self._load()

    def _load(self) -> None:
        assert self.path is not None
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return
        except OSError as exc:
            self.load_warning = f"Consent records could not be read: {exc}"
            return
        try:
            data = json.loads(raw)
        except ValueError:
            self.load_warning = "Consent records are corrupt; all requests require consent."
            return
        if not isinstance(data, dict) or not isinstance(data.get("grants"), list):
            self.load_warning = (
                "Consent records have an invalid schema; all requests require consent."
            )
            return
        for raw_entry in data["grants"]:
            if not isinstance(raw_entry, dict):
                continue
            app_raw = raw_entry.get("app")
            path_raw = raw_entry.get("path")
            granted_at = raw_entry.get("granted_at")
            if not isinstance(app_raw, str) or not app_raw.strip():
                continue
            if path_raw is not None and not isinstance(path_raw, str):
                continue
            app = canonical_app_key(app_raw)
            normalized: str | None
            if path_raw:
                try:
                    normalized = str(normalize_path(path_raw))
                except ValueError:
                    continue
            else:
                normalized = None
            timestamp = (
                granted_at
                if isinstance(granted_at, str) and granted_at
                else datetime.now(UTC).isoformat()
            )
            self._grants[(app, normalized)] = ConsentGrant(app, normalized, timestamp)

    def _save(self) -> None:
        if self.path is None:
            return
        payload = {
            "schema_version": self.schema_version,
            "grants": [
                grant.to_dict()
                for grant in sorted(
                    self._grants.values(), key=lambda item: (item.app, item.path or "")
                )
            ],
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        pending: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                dir=self.path.parent,
                encoding="utf-8",
                delete=False,
            ) as handle:
                pending = Path(handle.name)
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            if os.name != "nt":
                try:
                    pending.chmod(0o600)
                except OSError:
                    pass
            os.replace(pending, self.path)
        finally:
            if pending is not None:
                pending.unlink(missing_ok=True)

    def grant(self, app: str, path: str | os.PathLike[str] | None = None) -> ConsentGrant:
        key_app = canonical_app_key(app)
        normalized = str(normalize_path(path)) if path is not None else None
        record = ConsentGrant(key_app, normalized, datetime.now(UTC).isoformat())
        self._grants[(key_app, normalized)] = record
        self._save()
        return record

    def revoke(self, app: str, path: str | os.PathLike[str] | None = None) -> bool:
        key_app = canonical_app_key(app)
        normalized = str(normalize_path(path)) if path is not None else None
        removed = self._grants.pop((key_app, normalized), None) is not None
        if removed:
            self._save()
        return removed

    def is_granted(self, app: str, path: str | os.PathLike[str] | None = None) -> bool:
        key_app = canonical_app_key(app)
        if path is None:
            return (key_app, None) in self._grants
        try:
            candidate = str(normalize_path(path))
        except ValueError:
            return False
        if (key_app, candidate) in self._grants:
            return True
        candidate_key = os.path.normcase(candidate)
        for (grant_app, grant_path), _record in self._grants.items():
            if grant_app != key_app or grant_path is None:
                continue
            root_key = os.path.normcase(grant_path)
            try:
                common = os.path.commonpath([candidate_key, root_key])
            except ValueError:
                continue
            if common == root_key:
                return True
        return False

    def list_grants(self) -> list[ConsentGrant]:
        return sorted(self._grants.values(), key=lambda item: (item.app, item.path or ""))

    def clear(self) -> None:
        self._grants.clear()
        self._save()


@dataclass(slots=True)
class MeshraniumPolicy:
    """Fail-closed per-source permission matrix and path allowlist."""

    allowed_apps: dict[str, bool] = field(
        default_factory=lambda: dict(DEFAULT_APP_PERMISSIONS)
    )
    allow_unknown_apps: bool = False
    allowed_paths: dict[str, tuple[str, ...]] = field(default_factory=dict)
    consent_store: MeshraniumConsentStore | None = None
    load_warning: str | None = None

    def is_allowed(
        self,
        envelope: MeshraniumEnvelope,
        *,
        source_app: str | None = None,
    ) -> tuple[bool, str | None]:
        """Return ``(True, None)`` when the transport-authenticated source is allowed."""
        del envelope  # Envelope-declared source identity is informational only.
        if source_app is None or not str(source_app).strip():
            return False, "permission_denied"
        src_app = canonical_app_key(source_app)
        if src_app in self.allowed_apps:
            if self.allowed_apps[src_app] is not True:
                return False, "permission_denied"
            return True, None
        if not self.allow_unknown_apps:
            return False, "permission_denied"
        return True, None

    def set_app_allowed(self, app_key: str, allowed: bool) -> None:
        self.allowed_apps[canonical_app_key(app_key)] = allowed is True

    def allow_path(self, app_key: str, path: str | os.PathLike[str]) -> None:
        key_app = canonical_app_key(app_key)
        normalized = str(normalize_path(path))
        roots = list(self.allowed_paths.get(key_app, ()))
        if normalized not in roots:
            roots.append(normalized)
            roots.sort()
        self.allowed_paths[key_app] = tuple(roots)

    def revoke_path(self, app_key: str, path: str | os.PathLike[str]) -> bool:
        key_app = canonical_app_key(app_key)
        normalized = str(normalize_path(path))
        roots = list(self.allowed_paths.get(key_app, ()))
        if normalized not in roots:
            return False
        roots.remove(normalized)
        if roots:
            self.allowed_paths[key_app] = tuple(roots)
        else:
            self.allowed_paths.pop(key_app, None)
        return True

    def allowed_roots_for(self, app_key: str) -> tuple[str, ...]:
        key_app = canonical_app_key(app_key)
        return (*self.allowed_paths.get(key_app, ()), *self.allowed_paths.get("*", ()))

    def is_path_allowed(
        self,
        app_key: str,
        path: str | os.PathLike[str],
    ) -> bool:
        key_app = canonical_app_key(app_key)
        roots = self.allowed_roots_for(key_app)
        if roots and is_path_within_roots(path, roots):
            return True
        if self.consent_store is not None and self.consent_store.is_granted(key_app, path):
            return True
        return False

    def has_consent(self, app_key: str, path: str | os.PathLike[str] | None = None) -> bool:
        if self.consent_store is None:
            return False
        return self.consent_store.is_granted(canonical_app_key(app_key), path)

    def grant_consent(
        self, app_key: str, path: str | os.PathLike[str] | None = None
    ) -> ConsentGrant:
        if self.consent_store is None:
            self.consent_store = MeshraniumConsentStore(persist=False)
        return self.consent_store.grant(canonical_app_key(app_key), path)

    def revoke_consent(
        self, app_key: str, path: str | os.PathLike[str] | None = None
    ) -> bool:
        if self.consent_store is None:
            return False
        return self.consent_store.revoke(canonical_app_key(app_key), path)

    def list_consents(self) -> list[ConsentGrant]:
        if self.consent_store is None:
            return []
        return self.consent_store.list_grants()

    def to_json(self) -> str:
        return json.dumps(
            {
                "allowed_apps": dict(sorted(self.allowed_apps.items())),
                "allow_unknown_apps": self.allow_unknown_apps,
                "allowed_paths": {
                    key: list(value)
                    for key, value in sorted(self.allowed_paths.items())
                },
            },
            separators=(",", ":"),
        )

    @classmethod
    def from_json(cls, raw: str | None) -> MeshraniumPolicy:
        policy = cls()
        if raw is None or not raw.strip():
            return policy
        try:
            data = json.loads(raw)
        except ValueError:
            policy.load_warning = (
                "Meshranium permission settings are corrupt; all applications are denied."
            )
            return policy
        if not isinstance(data, dict):
            policy.load_warning = (
                "Meshranium permission settings have an invalid schema; "
                "all applications are denied."
            )
            return policy

        apps = data.get("allowed_apps")
        if apps is not None:
            if isinstance(apps, dict):
                for key, val in apps.items():
                    app_key = canonical_app_key(key)
                    if isinstance(val, bool):
                        policy.allowed_apps[app_key] = val
                    else:
                        policy.allowed_apps[app_key] = False
                        policy.load_warning = (
                            "Meshranium permission settings contain a non-boolean value; "
                            "the affected application is denied."
                        )
            else:
                policy.load_warning = (
                    "Meshranium permission settings have an invalid allowed_apps entry; "
                    "all applications are denied."
                )
                policy.allowed_apps = {key: False for key in policy.allowed_apps}

        if "allow_unknown_apps" in data:
            value = data["allow_unknown_apps"]
            if isinstance(value, bool):
                policy.allow_unknown_apps = value
            else:
                policy.allow_unknown_apps = False
                policy.load_warning = (
                    "Meshranium permission settings contain a non-boolean allow_unknown_apps "
                    "value; unknown applications are denied."
                )

        raw_paths = data.get("allowed_paths")
        if raw_paths is not None:
            if isinstance(raw_paths, dict):
                for key, values in raw_paths.items():
                    if not isinstance(values, list) or not all(
                        isinstance(item, str) for item in values
                    ):
                        policy.load_warning = (
                            "Meshranium allowed_paths contains an invalid entry; "
                            "the affected path list is ignored."
                        )
                        continue
                    app_key = canonical_app_key(key)
                    normalized: list[str] = []
                    for item in values:
                        try:
                            path_text = str(normalize_path(item))
                        except ValueError:
                            policy.load_warning = (
                                "Meshranium allowed_paths contains an invalid path; "
                                "the path is ignored."
                            )
                            continue
                        if path_text not in normalized:
                            normalized.append(path_text)
                    if normalized:
                        policy.allowed_paths[app_key] = tuple(sorted(normalized))
            else:
                policy.load_warning = (
                    "Meshranium allowed_paths has an invalid schema; path access is denied."
                )
                policy.allowed_paths = {}
        return policy


@dataclass(frozen=True, slots=True)
class AuditEntry:
    """One recorded incoming or outgoing Meshranium route transaction."""

    timestamp: str
    direction: str  # "in" | "out"
    origin: str
    source_app: str
    target_app: str
    action: str
    status: str
    detail: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "timestamp": self.timestamp,
            "direction": self.direction,
            "origin": self.origin,
            "source_app": self.source_app,
            "target_app": self.target_app,
            "action": self.action,
            "status": self.status,
            "detail": self.detail,
        }


class MeshraniumAuditLog:
    """Bounded in-memory ring buffer tracking Meshranium protocol traffic."""

    def __init__(self, *, max_entries: int = 200) -> None:
        self._entries: deque[AuditEntry] = deque(maxlen=max(1, max_entries))

    def record(
        self,
        *,
        direction: str,
        origin: str,
        source_app: str,
        target_app: str,
        action: str,
        status: str,
        detail: str = "",
        timestamp: str | None = None,
    ) -> AuditEntry:
        ts = timestamp or datetime.now(UTC).astimezone().strftime("%Y-%m-%d %H:%M:%S")
        entry = AuditEntry(
            timestamp=ts,
            direction=direction,
            origin=origin,
            source_app=source_app,
            target_app=target_app,
            action=action,
            status=status,
            detail=detail,
        )
        self._entries.append(entry)
        return entry

    def entries(self) -> list[AuditEntry]:
        return list(self._entries)

    def clear(self) -> None:
        self._entries.clear()

    def to_json(self) -> list[dict[str, Any]]:
        return [entry.to_dict() for entry in self._entries]
