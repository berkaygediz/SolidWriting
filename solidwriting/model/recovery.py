# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Atomic, encrypted local recovery snapshots with document media."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from solidwriting.model.document import Document
from solidwriting.model.persist_serialize import (
    SNAPSHOT_VERSION,
    SerializedDocument,
    deserialize_document,
    from_json,
    to_json,
)
from solidwriting.model.recovery_crypto import (
    RecoveryCipher,
    RecoveryIntegrityError,
    RecoverySecurityStatus,
    create_recovery_cipher,
    recovery_platform,
    write_private_bytes,
)
from solidwriting.model.review_model import ReviewLayer
from solidwriting.model.review_serialize import from_json as review_from_json
from solidwriting.model.review_serialize import to_json as review_to_json
from solidwriting.model.text import iter_paragraphs, text_of_runs

RECOVERY_RETENTION_DAYS = 7
RECOVERY_MAX_DRAFTS = 20


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class RecoveryDraft:
    id: str
    title: str
    modified: datetime
    preview: str


def _normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class RecoveryStore:
    def __init__(
        self,
        directory: Path,
        *,
        platform: str | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.directory = directory
        self._platform = platform
        self._clock = clock or _utc_now
        self._cipher: RecoveryCipher | None = None
        self._status: RecoverySecurityStatus | None = None

    def _effective_platform(self) -> str:
        return self._platform or recovery_platform()

    def _resolve_cipher(self) -> RecoveryCipher:
        if self._cipher is None:
            self._cipher, self._status = create_recovery_cipher(
                self.directory, platform=self._platform
            )
        return self._cipher

    def security_status(self) -> RecoverySecurityStatus:
        """Return the active encryption backend and any fallback warning."""
        self._resolve_cipher()
        assert self._status is not None
        return self._status

    def _path(self, draft_id: str) -> Path:
        if len(draft_id) != 32 or any(ch not in "0123456789abcdef" for ch in draft_id):
            raise ValueError("Invalid recovery draft ID.")
        return self.directory / f"{draft_id}.sw-recovery"

    def save(
        self,
        draft_id: str,
        title: str,
        doc: Document,
        media: dict[str, bytes],
        review: ReviewLayer | None = None,
    ) -> None:
        path = self._path(draft_id)
        cipher = self._resolve_cipher()
        first = next(iter_paragraphs(doc), None)
        preview = " ".join(text_of_runs(first.runs).split())[:180] if first is not None else ""
        names = {src: f"media/{i}" for i, src in enumerate(media)}
        info = {
            "version": 1,
            "title": title,
            "modified": _normalize_utc(self._clock()).isoformat(),
            "preview": preview,
            "media": names,
            "review": review is not None,
        }
        buffer = BytesIO()
        with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps(info))
            snapshot = SerializedDocument(version=SNAPSHOT_VERSION, doc=doc)
            archive.writestr("document.json", json.dumps(to_json(snapshot)))
            if review is not None:
                archive.writestr("review.json", json.dumps(review_to_json(review)))
            for src, data in media.items():
                archive.writestr(names[src], data)
        encrypted = cipher.encrypt(buffer.getvalue())
        write_private_bytes(path, encrypted, self._effective_platform())
        self._apply_retention(self._scan_drafts(cipher), self._clock())

    def _scan_drafts(self, cipher: RecoveryCipher) -> list[tuple[RecoveryDraft, Path]]:
        drafts: list[tuple[RecoveryDraft, Path]] = []
        if not self.directory.is_dir():
            return drafts
        for path in self.directory.glob("*.sw-recovery"):
            try:
                if self._path(path.stem) != path:
                    continue
                plaintext = cipher.decrypt(path.read_bytes())
                with ZipFile(BytesIO(plaintext)) as archive:
                    info = json.loads(archive.read("manifest.json"))
                if not isinstance(info, dict) or info.get("version") != 1:
                    continue
                modified = _normalize_utc(datetime.fromisoformat(str(info["modified"])))
                drafts.append(
                    (
                        RecoveryDraft(
                            path.stem,
                            str(info["title"]),
                            modified,
                            str(info["preview"]),
                        ),
                        path,
                    )
                )
            except Exception:
                # Corrupt, tampered or foreign files are skipped without hiding
                # the remaining valid drafts.
                continue
        return sorted(drafts, key=lambda item: item[0].modified, reverse=True)

    @staticmethod
    def _unlink_quiet(path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass

    def _apply_retention(
        self,
        drafts: list[tuple[RecoveryDraft, Path]],
        now: datetime,
    ) -> list[tuple[RecoveryDraft, Path]]:
        cutoff = _normalize_utc(now) - timedelta(days=RECOVERY_RETENTION_DAYS)
        kept: list[tuple[RecoveryDraft, Path]] = []
        for draft, path in drafts:
            if draft.modified < cutoff:
                self._unlink_quiet(path)
                continue
            kept.append((draft, path))
        for _draft, path in kept[RECOVERY_MAX_DRAFTS:]:
            self._unlink_quiet(path)
        return kept[:RECOVERY_MAX_DRAFTS]

    def drafts(self) -> tuple[RecoveryDraft, ...]:
        if not self.directory.is_dir():
            return ()
        paths = sorted(self.directory.glob("*.sw-recovery"))
        if not paths:
            return ()
        cipher = self._resolve_cipher()
        kept = self._apply_retention(self._scan_drafts(cipher), self._clock())
        return tuple(draft for draft, _path in kept)

    def restore_with_review(
        self, draft_id: str
    ) -> tuple[Document, str, dict[str, bytes], ReviewLayer | None]:
        path = self._path(draft_id)
        cipher = self._resolve_cipher()
        plaintext = cipher.decrypt(path.read_bytes())
        review_payload: bytes | None = None
        try:
            with ZipFile(BytesIO(plaintext)) as archive:
                try:
                    info = json.loads(archive.read("manifest.json"))
                except (ValueError, UnicodeDecodeError) as exc:
                    raise RecoveryIntegrityError(
                        "Recovery draft manifest is corrupted."
                    ) from exc
                if not isinstance(info, dict):
                    raise ValueError("Recovery manifest is not an object.")
                if info.get("version") != 1:
                    raise ValueError("Unsupported recovery version.")
                snapshot_payload = archive.read("document.json")
                if "review.json" in archive.namelist():
                    review_payload = archive.read("review.json")
                media_names = info["media"]
                if not isinstance(media_names, dict):
                    raise ValueError("Recovery manifest has invalid media metadata.")
                media = {
                    str(src): archive.read(str(member))
                    for src, member in media_names.items()
                }
        except RecoveryIntegrityError:
            raise
        except ValueError:
            raise
        except (BadZipFile, KeyError, TypeError, OSError, RuntimeError) as exc:
            raise RecoveryIntegrityError(
                "Recovery draft is corrupted or has been tampered with."
            ) from exc
        try:
            snapshot = from_json(json.loads(snapshot_payload))
            review = (
                None
                if review_payload is None
                else review_from_json(json.loads(review_payload))
            )
        except (ValueError, TypeError, KeyError) as exc:
            raise RecoveryIntegrityError(
                "Recovery draft contains an invalid document snapshot."
            ) from exc
        if snapshot.version != SNAPSHOT_VERSION:
            raise ValueError("Unsupported document snapshot version.")
        return deserialize_document(snapshot), str(info["title"]), media, review

    def restore(self, draft_id: str) -> tuple[Document, str, dict[str, bytes]]:
        document, title, media, _review = self.restore_with_review(draft_id)
        return document, title, media

    def discard(self, draft_id: str) -> None:
        self._path(draft_id).unlink(missing_ok=True)
