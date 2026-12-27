# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Action handlers for Meshranium Connect envelopes targeting SolidWriting."""

from __future__ import annotations

import base64
import secrets
import sys
import tempfile
from dataclasses import replace
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import Any, Protocol

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.integrations.ipc_security import (
    atomic_write_with,
    normalize_path,
)
from solidwriting.integrations.meshranium.policy import (
    MeshraniumPolicy,
    canonical_app_key,
)
from solidwriting.integrations.meshranium.protocol import (
    PIPE_NAME_UNIX,
    PIPE_NAME_WINDOWS,
    PROTOCOL_VERSION,
    SUPPORTED_VERSIONS,
    TYPED_TEMPLATES,
    MeshraniumEnvelope,
    MeshraniumResponse,
)
from solidwriting.model.document import DocProperties, Document, Paragraph, TableBlock

__all__ = [
    "CAPABILITIES",
    "EditorBridge",
    "StagedConsentItem",
    "apply_staged_preview",
    "approve_staged_preview",
    "build_documentize_doc",
    "clear_staged_previews",
    "commit_staged_preview",
    "dispatch_envelope",
]

_STARTED = monotonic()
_PREVIEW_TTL_SECONDS = 300.0
_MAX_STAGED_PREVIEWS = 64
_MAX_IMPORT_BYTES = 64 * 1024 * 1024
_MAX_SEND_FILE_BYTES = 32 * 1024 * 1024
_STAGED_LOCK = Lock()
_STAGED_PREVIEWS: dict[str, dict[str, Any]] = {}
_EXTENSIONS = {
    ".doc", ".docx", ".docm", ".dotx", ".odt", ".ott", ".fodt", ".rtf", ".md",
    ".markdown", ".html", ".htm", ".txt", ".json", ".png", ".jpg", ".jpeg", ".gif", ".bmp",
}
_DOCUMENT_EXTENSIONS = _EXTENSIONS - {".png", ".jpg", ".jpeg", ".gif", ".bmp"}
CAPABILITIES: tuple[str, ...] = (
    "ping",
    "hello",
    "capabilities",
    "prepare",
    "commit",
    "undo",
    "documentize",
    "insert_content",
    "fill_template",
    "export_blocked_items",
    "export_moderation_report",
    "apply_review",
    "convert_and_return",
    "send_file",
    "share_word_to_solidwriting",
    "summarize_llm",
    "apply_embedded_chart_update",
    "close_embedded_chart",
)


def _sweep_staged_locked(now: float | None = None) -> None:
    current = monotonic() if now is None else now
    expired = [
        token
        for token, entry in _STAGED_PREVIEWS.items()
        if current - float(entry.get("created_at", 0.0)) > _PREVIEW_TTL_SECONDS
    ]
    for token in expired:
        _STAGED_PREVIEWS.pop(token, None)


def _stage_locked(entry: dict[str, Any]) -> str:
    _sweep_staged_locked()
    while len(_STAGED_PREVIEWS) >= _MAX_STAGED_PREVIEWS:
        oldest = min(
            _STAGED_PREVIEWS,
            key=lambda token: float(_STAGED_PREVIEWS[token].get("created_at", 0.0)),
        )
        _STAGED_PREVIEWS.pop(oldest, None)
    token = secrets.token_urlsafe(24)
    _STAGED_PREVIEWS[token] = entry
    return token


def clear_staged_previews() -> None:
    with _STAGED_LOCK:
        _STAGED_PREVIEWS.clear()


def approve_staged_preview(token: str, *, target: str | None = None) -> bool:
    """Record explicit user approval for one staged preview token."""
    with _STAGED_LOCK:
        _sweep_staged_locked()
        entry = _STAGED_PREVIEWS.get(token)
        if entry is None:
            return False
        if entry.get("committed") or entry.get("in_progress"):
            return False
        entry["user_approved"] = True
        entry["approved_at"] = monotonic()
        if target:
            entry["approved_target"] = target
        policy_obj = entry.get("policy")
        source_app = entry.get("source_app")
        consent_path = entry.get("consent_path")
        if isinstance(policy_obj, MeshraniumPolicy) and isinstance(source_app, str):
            policy_obj.grant_consent(source_app, consent_path)
        return True


def commit_staged_preview(
    token: str,
    bridge: EditorBridge,
    *,
    target: str = "new_document",
    source_app: str | None = None,
    approve: bool = False,
    envelope: MeshraniumEnvelope | None = None,
    v: int = PROTOCOL_VERSION,
) -> MeshraniumResponse:
    """Atomically consume one staged preview and apply it to the editor.

    The token is reserved while the document is applied; it becomes committed
    on success and can never be applied a second time. ``approve=True`` records
    the interactive user's approval and persistent consent in the same locked
    step before the token is consumed.
    """
    env_id = envelope.id if envelope is not None else ""

    def _error(code: str, message: str) -> MeshraniumResponse:
        return MeshraniumResponse(
            v=v, id=env_id, status="error", code=code, message=message
        )

    with _STAGED_LOCK:
        _sweep_staged_locked()
        entry = _STAGED_PREVIEWS.get(token)
        if entry is None:
            return _error("conflict", "No prepared preview matches preview_token.")
        if monotonic() - float(entry["created_at"]) > _PREVIEW_TTL_SECONDS:
            _STAGED_PREVIEWS.pop(token, None)
            return _error("preview_expired", "Prepared preview expired before commit.")
        if entry.get("committed"):
            return _error("conflict", "Preview token already committed.")
        if entry.get("in_progress"):
            return _error("conflict", "Preview token is already being applied.")
        entry_source = str(entry.get("source_app"))
        if source_app is None or canonical_app_key(source_app) != entry_source:
            return _error(
                "permission_denied",
                "Preview token belongs to a different source application.",
            )
        if approve:
            entry["user_approved"] = True
            entry["approved_at"] = monotonic()
            entry["approved_target"] = target
            policy_obj = entry.get("policy")
            consent_path = entry.get("consent_path")
            if isinstance(policy_obj, MeshraniumPolicy):
                policy_obj.grant_consent(entry_source, consent_path)
        elif not entry.get("user_approved"):
            return _error(
                "permission_denied",
                "User consent has not been recorded for this preview.",
            )
        entry["in_progress"] = True
        doc = entry["doc"]
        title = str(entry["title"])
    try:
        res = _apply_doc_to_target(bridge, doc, title, target)
    except Exception as exc:  # noqa: BLE001
        with _STAGED_LOCK:
            if token in _STAGED_PREVIEWS:
                _STAGED_PREVIEWS[token]["in_progress"] = False
        return _error("app_error", str(exc))
    with _STAGED_LOCK:
        current = _STAGED_PREVIEWS.get(token)
        if current is not None:
            current["committed"] = True
            current["in_progress"] = False
            current["committed_target"] = target
    return MeshraniumResponse(v=v, id=env_id, status="ok", data=res)


def apply_staged_preview(
    token: str,
    bridge: EditorBridge,
    *,
    target: str = "new_document",
    source_app: str | None = None,
) -> MeshraniumResponse:
    """Apply one staged preview after explicit interactive user approval."""
    return commit_staged_preview(
        token,
        bridge,
        target=target,
        source_app=source_app,
        approve=True,
    )


class StagedConsentItem:
    """Normalized preview payload forwarded to interactive host consent UI."""

    def __init__(
        self,
        *,
        preview_token: str,
        source_app: str,
        action: str,
        title: str,
        preview_text: str,
        doc: Document | None = None,
        insert_kwargs: dict[str, Any] | None = None,
        path: str | None = None,
    ) -> None:
        self.preview_token = preview_token
        self.source_app = source_app
        self.action = action
        self.title = title
        self.preview_text = preview_text
        self.doc = doc
        self.insert_kwargs = insert_kwargs
        self.path = path


class EditorBridge(Protocol):
    """Minimal host interface implemented by EditorApp or a headless test double."""

    def open_document_from_meshranium(self, doc: Document, title: str) -> None: ...

    def open_file_from_meshranium(self, path: Path) -> None: ...

    def current_plain_text(self) -> str: ...


def _append_table_spec(b: DocumentBuilder, table_spec: Any) -> None:
    if isinstance(table_spec, dict):
        raw_headers = table_spec.get("headers")
        raw_rows = table_spec.get("rows")
        matrix: list[list[str]] = []
        if isinstance(raw_headers, list) and raw_headers:
            matrix.append([str(cell) for cell in raw_headers])
        if isinstance(raw_rows, list):
            for row in raw_rows:
                if isinstance(row, (list, tuple)):
                    matrix.append([str(cell) for cell in row])
        if matrix:
            b.table(matrix)
    elif isinstance(table_spec, list) and table_spec:
        matrix = [
            [str(cell) for cell in row]
            for row in table_spec
            if isinstance(row, (list, tuple))
        ]
        if matrix:
            b.table(matrix)


def _build_blocked_items_report(
    title: str,
    props: DocProperties,
    source: dict[str, Any],
    payload: dict[str, Any],
) -> tuple[Document, str] | None:
    items = source.get("items") or payload.get("items")
    content = source.get("content")
    rows: list[list[str]] = []
    headers = ["Item / Domain", "Type / Rule", "Category", "Count", "Timestamp"]

    if isinstance(items, list) and items:
        for entry in items:
            if isinstance(entry, dict):
                item_name = str(
                    entry.get("domain")
                    or entry.get("host")
                    or entry.get("name")
                    or entry.get("value")
                    or ""
                )
                rule = str(entry.get("rule") or entry.get("type") or "")
                cat = str(entry.get("category") or "")
                cnt = str(entry.get("count") or entry.get("hits") or "1")
                ts = str(entry.get("timestamp") or entry.get("blocked_at") or "")
                rows.append([item_name, rule, cat, cnt, ts])
            else:
                rows.append([str(entry), "item", "", "1", ""])
    elif isinstance(content, dict) and any(
        isinstance(content.get(k), list) for k in ("channels", "categories", "tags")
    ):
        headers = ["Value", "Kind", "Source", "Status"]
        for kind_key, label in (
            ("channels", "Channel"),
            ("categories", "Category"),
            ("tags", "Tag"),
        ):
            vals = content.get(kind_key)
            if isinstance(vals, list):
                for val in vals:
                    if isinstance(val, dict):
                        val_text = str(val.get("name") or val.get("id") or val)
                    else:
                        val_text = str(val)
                    rows.append([val_text, label, "uKick", "Blocked"])
        if not rows:
            rows.append(["(none)", "Summary", "uKick", "Empty list"])
    else:
        return None

    b = DocumentBuilder.create()
    b.paragraph(title, style={"bold": True, "font_size_px": 20.0})
    b.paragraph(f"Total blocked entries: {len(rows)}")
    b.table([headers, *rows])
    return replace(b.build(), properties=props), title


def _build_moderation_report(
    title: str,
    props: DocProperties,
    source: dict[str, Any],
    payload: dict[str, Any],
) -> tuple[Document, str]:
    items = source.get("entries") or source.get("items") or payload.get("items") or []
    community = str(source.get("community") or payload.get("community") or "").strip()
    instance = str(source.get("instance") or payload.get("instance") or "").strip()
    headers = ["Target / User", "Action", "Reason", "Community", "Timestamp"]
    rows: list[list[str]] = []
    if isinstance(items, list):
        for entry in items:
            if isinstance(entry, dict):
                rows.append(
                    [
                        str(entry.get("target") or entry.get("user") or entry.get("name") or ""),
                        str(entry.get("action") or entry.get("type") or "note"),
                        str(entry.get("reason") or entry.get("note") or ""),
                        str(entry.get("community") or community),
                        str(entry.get("timestamp") or entry.get("created_at") or ""),
                    ]
                )
            else:
                rows.append([str(entry), "note", "", community, ""])
    if not rows:
        rows.append(["(none)", "summary", "No moderation entries supplied", community, ""])

    b = DocumentBuilder.create()
    b.paragraph(title, style={"bold": True, "font_size_px": 20.0})
    meta_parts = [part for part in (instance, community, f"Total entries: {len(rows)}") if part]
    b.paragraph(" | ".join(meta_parts))
    b.table([headers, *rows])
    return replace(b.build(), properties=props), title


def _source_file_path(envelope: MeshraniumEnvelope) -> str | None:
    payload = envelope.payload
    raw_src = payload.get("source")
    source: dict[str, Any] = raw_src if isinstance(raw_src, dict) else payload
    for container in (source, payload):
        raw_file = container.get("file")
        if isinstance(raw_file, dict):
            candidate = raw_file.get("path")
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
    return None


def _consent_path_for_envelope(envelope: MeshraniumEnvelope) -> str | None:
    raw_path = _source_file_path(envelope)
    if not raw_path:
        return None
    try:
        return str(normalize_path(raw_path))
    except ValueError:
        return raw_path


def _validate_read_path(
    raw_path: str,
    policy: MeshraniumPolicy,
    source_app: str,
    *,
    extensions: set[str],
) -> Path:
    resolved = normalize_path(raw_path)
    if not policy.is_path_allowed(source_app, resolved):
        raise PermissionError(f"Path is outside the allowed Meshranium allowlist: {raw_path}")
    if resolved.suffix.lower() not in extensions:
        raise PermissionError(
            f"File extension is not allowed for this action: {resolved.suffix or '(none)'}"
        )
    if not resolved.is_file():
        raise ValueError(f"Source file not found: {raw_path}")
    if resolved.stat().st_size > _MAX_IMPORT_BYTES:
        raise ValueError("Source file exceeds the Meshranium import size limit.")
    return resolved


def build_documentize_doc(
    envelope: MeshraniumEnvelope,
    *,
    policy: MeshraniumPolicy | None = None,
    source_app: str | None = None,
) -> tuple[Document, str]:
    """Turn a ``documentize``, ``export_blocked_items``, or word-share payload into a Document."""
    payload = envelope.payload
    raw_src = payload.get("source")
    source: dict[str, Any] = raw_src if isinstance(raw_src, dict) else payload
    active_policy = policy if policy is not None else MeshraniumPolicy()
    src_key = canonical_app_key(source_app) if source_app is not None else "unknown"
    if src_key == "scheme":
        allowed, _deny_code = active_policy.is_allowed(envelope, source_app=src_key)
        if not allowed:
            raise PermissionError(
                f"Source '{src_key}' is blocked by SolidWriting permission settings."
            )
        consent_path = _consent_path_for_envelope(envelope)
        if not active_policy.has_consent(src_key, consent_path):
            raise PermissionError(
                "User consent is required for Meshranium scheme payloads."
            )
    if envelope.action == "export_blocked_items":
        default_title = "uKick Blocked Items"
    elif envelope.action == "export_moderation_report":
        default_title = "Lemmy Moderation Report"
    else:
        default_title = "Meshranium Document"
    title = str(source.get("title") or payload.get("title") or default_title).strip()

    b = DocumentBuilder.create()
    b.paragraph(title, style={"bold": True, "font_size_px": 20.0})

    if envelope.action == "share_word_to_solidwriting":
        raw_word = source.get("word")
        word_obj: dict[str, Any] = raw_word if isinstance(raw_word, dict) else source
        term = str(word_obj.get("word") or word_obj.get("term") or "").strip()
        definition = str(word_obj.get("definition") or word_obj.get("content") or "").strip()
        if term:
            b.paragraph(term, style={"bold": True, "font_size_px": 16.0})
        if definition:
            b.paragraph(definition)
        examples = word_obj.get("examples")
        if isinstance(examples, str):
            examples = [examples]
        if isinstance(examples, list):
            for example in examples:
                if isinstance(example, str) and example.strip():
                    b.paragraph(example.strip())
        attribution = word_obj.get("source")
        if isinstance(attribution, str) and attribution.strip():
            b.paragraph(attribution.strip())
        return b.build(), term or title

    metadata = source.get("metadata")
    text_fields: dict[str, str] = {}
    if isinstance(metadata, dict):
        for field in ("subject", "creator", "keywords", "description"):
            item = metadata.get(field)
            if isinstance(item, str):
                text_fields[field] = item
    props = DocProperties(title=title, **text_fields)

    if envelope.action == "export_blocked_items":
        report = _build_blocked_items_report(title, props, source, payload)
        if report is not None:
            return report

    if envelope.action == "export_moderation_report":
        return _build_moderation_report(title, props, source, payload)

    raw_file = source.get("file")
    if isinstance(raw_file, dict) and isinstance(raw_file.get("path"), str):
        fpath = _validate_read_path(
            raw_file["path"], active_policy, src_key, extensions=_DOCUMENT_EXTENSIONS
        )
        from solidwriting.formats.document_input import load_document_bytes

        pw = source.get("password") or payload.get("password")
        imported = load_document_bytes(
            fpath.read_bytes(), fpath.name, password=str(pw) if pw is not None else None
        )
        return replace(imported.doc, properties=props), fpath.stem or title

    markdown = source.get("body_markdown")
    if isinstance(markdown, str) and markdown.strip():
        from solidwriting.formats.markdown import run_markdown_import

        doc = run_markdown_import(markdown.encode("utf-8"))
        tables = source.get("tables")
        if isinstance(tables, list) and tables:
            tb = DocumentBuilder.create()
            for t_spec in tables:
                _append_table_spec(tb, t_spec)
            extra = tb.build().blocks
            return (
                replace(
                    doc,
                    blocks=(*b.build().blocks, *doc.blocks, *extra),
                    properties=props,
                ),
                title,
            )
        return replace(doc, blocks=(*b.build().blocks, *doc.blocks), properties=props), title

    content = source.get("sections", source.get("content"))
    if isinstance(content, str):
        for line in content.splitlines():
            if line.strip():
                b.paragraph(line.strip())
    elif isinstance(content, list):
        for item in content:
            if isinstance(item, dict):
                heading = str(item.get("title") or "").strip()
                body = str(item.get("body") or item.get("text") or "").strip()
                if heading:
                    b.paragraph(heading, style={"bold": True})
                if body:
                    b.paragraph(body)
                if "table" in item:
                    _append_table_spec(b, item["table"])
            else:
                b.paragraph(str(item))
    elif isinstance(content, dict):
        for k, v in content.items():
            b.paragraph(f"{k}: {v}")
    else:
        fallback = str(payload.get("text") or "").strip()
        if fallback:
            b.paragraph(fallback)

    tables = source.get("tables")
    if isinstance(tables, list):
        for t_spec in tables:
            _append_table_spec(b, t_spec)

    return replace(b.build(), properties=props), title


def _convert_and_return(
    envelope: MeshraniumEnvelope,
    *,
    policy: MeshraniumPolicy,
    source_app: str,
) -> dict[str, Any]:
    from solidwriting.formats.document_input import load_document_bytes
    from solidwriting.formats.export_pipeline import run_export, run_export_to_path

    payload = envelope.payload
    raw_src = payload.get("source")
    source: dict[str, Any] = raw_src if isinstance(raw_src, dict) else payload
    raw_fmt = str(payload.get("target_format") or payload.get("format") or "docx").strip().lower()
    if raw_fmt not in ("docx", "odt", "ott", "pdf"):
        raise ValueError(f"Unsupported target_format {raw_fmt!r}; expected docx, odt, ott, or pdf.")

    images: dict[str, bytes] = {}
    raw_file = source.get("file")
    file_path_str = ""
    if isinstance(raw_file, dict):
        file_path_str = str(raw_file.get("path") or "").strip()
    if file_path_str:
        src_path = _validate_read_path(
            file_path_str, policy, source_app, extensions=_DOCUMENT_EXTENSIONS
        )
        pw = source.get("password") or payload.get("password")
        loaded = load_document_bytes(
            src_path.read_bytes(),
            src_path.name,
            password=str(pw) if pw is not None else None,
        )
        doc = loaded.doc
        images = {m.src: m.bytes for m in loaded.media}
        stem = src_path.stem
    else:
        doc, title = build_documentize_doc(envelope, policy=policy, source_app=source_app)
        clean_title = "".join(c if c.isalnum() or c in "-_ " else "_" for c in title).strip()
        stem = clean_title or "converted"

    explicit_out = str(payload.get("output_path") or "").strip()
    out_path: Path
    if explicit_out:
        out_path = normalize_path(explicit_out)
        if out_path.suffix.lower() != f".{raw_fmt}":
            raise PermissionError(
                f"Output path extension must match target_format .{raw_fmt}: {explicit_out}"
            )
        if not policy.is_path_allowed(source_app, out_path):
            raise PermissionError(
                f"Output path is outside the allowed Meshranium allowlist: {explicit_out}"
            )
        out_path.parent.mkdir(parents=True, exist_ok=True)
    else:
        out_dir = Path(tempfile.mkdtemp(prefix="meshranium_convert_"))
        out_path = out_dir / f"{stem}.{raw_fmt}"

    def write_output(target: Path) -> None:
        if raw_fmt == "docx":
            run_export_to_path(doc, "docx", target, images=images)
        else:
            exported = run_export(doc, raw_fmt, images=images)  # type: ignore[arg-type]
            target.write_bytes(exported.bytes)

    if explicit_out:
        atomic_write_with(out_path, write_output)
    else:
        write_output(out_path)

    return {
        "output_path": str(out_path),
        "format": raw_fmt,
        "size_bytes": out_path.stat().st_size,
    }


def _doc_preview_text(doc: Document) -> str:
    lines: list[str] = []
    for blk in doc.blocks:
        if isinstance(blk, Paragraph):
            txt = "".join(r.text for r in blk.runs).strip()
            if txt:
                lines.append(txt)
        elif isinstance(blk, TableBlock):
            lines.append(f"[Table: {len(blk.rows)} rows]")
        if len(lines) >= 4:
            break
    return "\n".join(lines) or f"{len(doc.blocks)} block(s)"


def _apply_doc_to_target(
    bridge: EditorBridge, doc: Document, title: str, target: str
) -> dict[str, Any]:
    target_norm = target.strip().lower()
    if target_norm == "append_end":
        append_fn = getattr(bridge, "append_document_from_meshranium", None)
        if callable(append_fn):
            count = int(append_fn(doc, title) or len(doc.blocks))
            return {"title": title, "target": "append_end", "inserted_blocks": count}
    if target_norm == "current_document":
        bridge.open_document_from_meshranium(doc, title)
        return {"title": title, "target": "current_document", "blocks": len(doc.blocks)}
    open_new = getattr(bridge, "open_new_document_from_meshranium", None)
    if callable(open_new):
        open_new(doc, title)
        return {"title": title, "target": "new_document", "blocks": len(doc.blocks)}
    bridge.open_document_from_meshranium(doc, title)
    return {"title": title, "target": target_norm or "current_document", "blocks": len(doc.blocks)}


def _consent_required_response(
    envelope: MeshraniumEnvelope, v: int, message: str
) -> MeshraniumResponse:
    return MeshraniumResponse(
        v=v,
        id=envelope.id,
        status="error",
        code="permission_denied",
        message=message,
    )


def dispatch_envelope(
    envelope: MeshraniumEnvelope,
    bridge: EditorBridge,
    *,
    endpoint: str | None = None,
    started: float = _STARTED,
    policy: MeshraniumPolicy | None = None,
    source_app: str | None = None,
) -> MeshraniumResponse:
    """Route a Meshranium v1/v2 envelope to SolidWriting and return a response."""
    if envelope.v not in SUPPORTED_VERSIONS:
        return MeshraniumResponse(
            v=PROTOCOL_VERSION,
            id=envelope.id,
            status="error",
            code="unsupported_version",
            message="SolidWriting supports Meshranium Protocol v1 and v2.",
        )
    if envelope.app not in ("solidwriting", "*"):
        return MeshraniumResponse(
            v=envelope.v,
            id=envelope.id,
            status="error",
            code="unknown_app",
            message=f"Unsupported target app {envelope.app!r}",
        )

    action = envelope.action
    rv = envelope.v
    active_policy = policy if policy is not None else MeshraniumPolicy()
    src_app = canonical_app_key(source_app) if source_app is not None else "unknown"
    allowed, deny_code = active_policy.is_allowed(envelope, source_app=src_app)
    if not allowed:
        return _denied_response(
            envelope,
            rv,
            deny_code or "permission_denied",
            f"Source '{src_app}' is blocked by SolidWriting permission settings.",
        )
    queue_fn = getattr(bridge, "queue_meshranium_consent", None)
    consent_path = _consent_path_for_envelope(envelope)
    try:
        if action in ("ping", "hello", "capabilities"):
            try:
                app_version = version("solidwriting")
            except PackageNotFoundError:
                app_version = "2.1.0"
            title_fn = getattr(bridge, "active_document_title", None)
            stats_fn = getattr(bridge, "active_document_stats", None)
            default_pipe = PIPE_NAME_WINDOWS if sys.platform == "win32" else PIPE_NAME_UNIX
            data: dict[str, Any] = {
                "ok": True,
                "demo": False,
                "app": "solidwriting",
                "protocol": f"v{rv}",
                "supported_versions": list(SUPPORTED_VERSIONS),
                "version": app_version,
                "pipe": endpoint or default_pipe,
                "uptime_ms": max(0, round((monotonic() - started) * 1000)),
                "active_document": title_fn() if callable(title_fn) else None,
                "capabilities": list(CAPABILITIES),
                "typed_templates": list(TYPED_TEMPLATES),
                "max_frame_bytes": 8 * 1024 * 1024,
            }
            if callable(stats_fn):
                extra_stats = stats_fn()
                if isinstance(extra_stats, dict):
                    data["stats"] = extra_stats
            return MeshraniumResponse(v=rv, id=envelope.id, status="ok", data=data)

        if action == "prepare":
            if not callable(queue_fn):
                return _consent_required_response(
                    envelope, rv, "Consent UI is unavailable; action denied."
                )
            inner_action = str(envelope.payload.get("target_action") or "documentize").strip()
            inner_env = replace(envelope, action=inner_action)
            doc, title = build_documentize_doc(
                inner_env, policy=active_policy, source_app=src_app
            )
            preview_text = _doc_preview_text(doc)
            with _STAGED_LOCK:
                token = _stage_locked(
                    {
                        "doc": doc,
                        "title": title,
                        "action": inner_action,
                        "source_app": src_app,
                        "consent_path": consent_path,
                        "policy": active_policy,
                        "created_at": monotonic(),
                        "committed": False,
                        "in_progress": False,
                        "user_approved": False,
                    }
                )
            queue_fn(
                StagedConsentItem(
                    preview_token=token,
                    source_app=src_app,
                    action=inner_action,
                    title=title,
                    preview_text=preview_text,
                    doc=doc,
                    path=consent_path,
                )
            )
            return MeshraniumResponse(
                v=rv,
                id=envelope.id,
                status="ok",
                data={
                    "pending_consent": True,
                    "preview_token": token,
                    "title": title,
                    "preview": preview_text,
                    "target_options": ["new_document", "append_end", "current_document"],
                    "expires_in_s": int(_PREVIEW_TTL_SECONDS),
                },
            )

        if action == "commit":
            token = str(envelope.payload.get("preview_token") or "").strip()
            target = str(envelope.payload.get("target") or "new_document").strip()
            return commit_staged_preview(
                token,
                bridge,
                target=target,
                source_app=src_app,
                envelope=envelope,
                v=rv,
            )

        if action == "undo":
            undo_fn = getattr(bridge, "undo_meshranium_last", None)
            if callable(undo_fn) and undo_fn():
                return MeshraniumResponse(v=rv, id=envelope.id, status="ok", data={"undone": True})
            return MeshraniumResponse(
                v=rv,
                id=envelope.id,
                status="error",
                code="conflict",
                message="No Meshranium operation is available to undo.",
            )

        if action in (
            "documentize",
            "export_blocked_items",
            "export_moderation_report",
            "share_word_to_solidwriting",
        ):
            doc, title = build_documentize_doc(
                envelope, policy=active_policy, source_app=src_app
            )
            if not active_policy.has_consent(src_app, consent_path):
                if not callable(queue_fn):
                    return _consent_required_response(
                        envelope, rv, "User consent is required and no consent UI is available."
                    )
                preview_text = _doc_preview_text(doc)
                with _STAGED_LOCK:
                    token = _stage_locked(
                        {
                            "doc": doc,
                            "title": title,
                            "action": action,
                            "source_app": src_app,
                            "consent_path": consent_path,
                            "policy": active_policy,
                            "created_at": monotonic(),
                            "committed": False,
                            "in_progress": False,
                            "user_approved": False,
                        }
                    )
                queue_fn(
                    StagedConsentItem(
                        preview_token=token,
                        source_app=src_app,
                        action=action,
                        title=title,
                        preview_text=preview_text,
                        doc=doc,
                        path=consent_path,
                    )
                )
                return MeshraniumResponse(
                    v=rv,
                    id=envelope.id,
                    status="ok",
                    data={
                        "pending_consent": True,
                        "preview_token": token,
                        "title": title,
                        "preview": preview_text,
                    },
                )
            insert = getattr(bridge, "insert_word_from_meshranium", None)
            if action == "share_word_to_solidwriting" and callable(insert):
                insert(doc, title)
            else:
                bridge.open_document_from_meshranium(doc, title)
            para_count = sum(1 for blk in doc.blocks if isinstance(blk, Paragraph))
            table_count = sum(1 for blk in doc.blocks if isinstance(blk, TableBlock))
            return MeshraniumResponse(
                v=rv,
                id=envelope.id,
                status="ok",
                data={"title": title, "paragraphs": para_count, "tables": table_count},
            )

        if action == "insert_content":
            if not active_policy.has_consent(src_app, consent_path):
                return _consent_required_response(
                    envelope, rv, "Persistent user consent is required for insert_content."
                )
            payload = envelope.payload
            raw_src = payload.get("source")
            src = raw_src if isinstance(raw_src, dict) else payload
            text = src.get("text") or src.get("content")
            markdown = src.get("body_markdown")
            table = src.get("table")
            insert_fn = getattr(bridge, "insert_content_from_meshranium", None)
            if callable(insert_fn):
                inserted_blocks = insert_fn(
                    text=str(text) if isinstance(text, str) else None,
                    markdown=str(markdown) if isinstance(markdown, str) else None,
                    table=table,
                )
                return MeshraniumResponse(
                    v=rv,
                    id=envelope.id,
                    status="ok",
                    data={"inserted_blocks": int(inserted_blocks or 0)},
                )
            doc, title = build_documentize_doc(
                replace(envelope, action="documentize"), policy=active_policy, source_app=src_app
            )
            bridge.open_document_from_meshranium(doc, title)
            return MeshraniumResponse(
                v=rv,
                id=envelope.id,
                status="ok",
                data={"title": title, "inserted_blocks": len(doc.blocks)},
            )

        if action == "fill_template":
            if not active_policy.has_consent(src_app, consent_path):
                return _consent_required_response(
                    envelope, rv, "Persistent user consent is required for fill_template."
                )
            raw_values = envelope.payload.get("values") or envelope.payload.get("fields") or {}
            if not isinstance(raw_values, dict):
                raise ValueError("fill_template requires a mapping in payload.values.")
            values = {str(k): str(v) for k, v in raw_values.items()}
            fill_fn = getattr(bridge, "fill_template_from_meshranium", None)
            if not callable(fill_fn):
                raise ValueError("Editor bridge does not support fill_template.")
            result = fill_fn(values)
            return MeshraniumResponse(v=rv, id=envelope.id, status="ok", data=dict(result))

        if action == "apply_review":
            if not active_policy.has_consent(src_app, consent_path):
                return _consent_required_response(
                    envelope, rv, "Persistent user consent is required for apply_review."
                )
            comments = envelope.payload.get("comments") or []
            suggestions = envelope.payload.get("suggestions") or []
            review_fn = getattr(bridge, "apply_review_from_meshranium", None)
            if not callable(review_fn):
                raise ValueError("Editor bridge does not support apply_review.")
            result = review_fn(
                comments=comments if isinstance(comments, list) else [],
                suggestions=suggestions if isinstance(suggestions, list) else [],
            )
            return MeshraniumResponse(v=rv, id=envelope.id, status="ok", data=dict(result))

        if action == "convert_and_return":
            if not active_policy.has_consent(src_app, consent_path):
                return _consent_required_response(
                    envelope, rv, "Persistent user consent is required for convert_and_return."
                )
            conv_data = _convert_and_return(
                envelope, policy=active_policy, source_app=src_app
            )
            return MeshraniumResponse(v=rv, id=envelope.id, status="ok", data=conv_data)

        if action == "send_file":
            raw_src = envelope.payload.get("source")
            source: dict[str, Any] = (
                raw_src if isinstance(raw_src, dict) else envelope.payload
            )
            raw_file = source.get("file")
            file_obj: dict[str, Any] = raw_file if isinstance(raw_file, dict) else source
            raw_path = str(file_obj.get("path") or "").strip()
            data_b64 = file_obj.get("bytes_base64", file_obj.get("data_base64"))
            confirm = getattr(bridge, "confirm_meshranium_file", None)
            if isinstance(data_b64, str):
                name = Path(str(file_obj.get("name") or raw_path)).name
                suffix = Path(name).suffix.lower()
                if suffix not in _EXTENSIONS:
                    raise ValueError(
                        "send_file requires the name of a supported document or image."
                    )
                if not active_policy.has_consent(src_app, None):
                    if callable(confirm) and not confirm(name):
                        return MeshraniumResponse(id=envelope.id, status="error", code="declined")
                    if not callable(confirm):
                        return _consent_required_response(
                            envelope, rv, "User consent is required for send_file."
                        )
                    active_policy.grant_consent(src_app, None)
                open_bytes = getattr(bridge, "open_bytes_from_meshranium", None)
                if not callable(open_bytes):
                    raise ValueError("This editor cannot import embedded file bytes.")
                try:
                    decoded = base64.b64decode(data_b64, validate=True)
                except Exception as exc:  # noqa: BLE001
                    raise ValueError("send_file contains invalid base64 data.") from exc
                if len(decoded) > _MAX_SEND_FILE_BYTES:
                    raise ValueError("send_file payload exceeds the size limit.")
                open_bytes(name, decoded)
                return MeshraniumResponse(
                    v=rv, id=envelope.id, status="ok", data={"opened": name}
                )
            if not raw_path:
                return MeshraniumResponse(
                    v=rv,
                    id=envelope.id,
                    status="error",
                    code="invalid_message",
                    message="send_file requires payload.source.file.path",
                )
            target_path = normalize_path(raw_path)
            actual_name = target_path.name
            suffix = target_path.suffix.lower()
            if suffix not in _EXTENSIONS:
                raise ValueError(
                    "send_file requires the actual path to be a supported document or image."
                )
            if not active_policy.is_path_allowed(src_app, target_path):
                raise PermissionError(
                    f"File path is outside the allowed Meshranium allowlist: {raw_path}"
                )
            if not target_path.is_file():
                return MeshraniumResponse(
                    v=rv,
                    id=envelope.id,
                    status="error",
                    code="app_error",
                    message=f"File not found: {raw_path}",
                )
            if not active_policy.has_consent(src_app, target_path):
                if callable(confirm):
                    if not confirm(actual_name):
                        return MeshraniumResponse(id=envelope.id, status="error", code="declined")
                    active_policy.grant_consent(src_app, target_path)
                else:
                    return _consent_required_response(
                        envelope, rv, "User consent is required for send_file."
                    )
            bridge.open_file_from_meshranium(target_path)
            return MeshraniumResponse(
                v=rv,
                id=envelope.id,
                status="ok",
                data={"opened": str(target_path)},
            )

        if action == "apply_embedded_chart_update":
            chart_payload = envelope.payload
            block_id = str(chart_payload.get("block_id") or "").strip()
            data_b64 = chart_payload.get("xlsx_base64")
            if not block_id or not isinstance(data_b64, str) or not data_b64.strip():
                return MeshraniumResponse(
                    v=rv,
                    id=envelope.id,
                    status="error",
                    code="invalid_message",
                    message="apply_embedded_chart_update requires block_id and xlsx_base64.",
                )
            try:
                xlsx_bytes = base64.b64decode(data_b64, validate=True)
            except Exception as exc:  # noqa: BLE001
                raise ValueError(
                    "apply_embedded_chart_update contains invalid base64 data."
                ) from exc
            if len(xlsx_bytes) > _MAX_SEND_FILE_BYTES:
                raise ValueError("apply_embedded_chart_update workbook exceeds the size limit.")
            updater = getattr(bridge, "apply_embedded_chart_update", None)
            if not callable(updater):
                return MeshraniumResponse(
                    v=rv,
                    id=envelope.id,
                    status="error",
                    code="unsupported_action",
                    message="This editor host does not support live embedded chart updates.",
                )
            updated = bool(updater(block_id, xlsx_bytes))
            if not updated:
                return MeshraniumResponse(
                    v=rv,
                    id=envelope.id,
                    status="error",
                    code="conflict",
                    message=f"No live chart matches block_id {block_id!r}.",
                )
            return MeshraniumResponse(
                v=rv,
                id=envelope.id,
                status="ok",
                data={"updated": True, "block_id": block_id},
            )

        if action == "close_embedded_chart":
            block_id = str(envelope.payload.get("block_id") or "").strip()
            closer = getattr(bridge, "close_embedded_chart", None)
            if callable(closer):
                closer(block_id)
            return MeshraniumResponse(
                v=rv,
                id=envelope.id,
                status="ok",
                data={"closed": True, "block_id": block_id},
            )

        if action == "summarize_llm":
            if not active_policy.has_consent(src_app, None):
                return _consent_required_response(
                    envelope, rv, "Persistent user consent is required for summarize_llm."
                )
            request_summary = getattr(bridge, "request_summary", None)
            if not callable(request_summary):
                return MeshraniumResponse(
                    v=rv,
                    id=envelope.id,
                    status="error",
                    code="unavailable",
                    message="No local summary service is configured.",
                )
            return MeshraniumResponse(
                v=rv,
                id=envelope.id,
                status="ok",
                data={"summary": request_summary(bridge.current_plain_text())},
            )

        return MeshraniumResponse(
            v=rv,
            id=envelope.id,
            status="error",
            code="invalid_message",
            message=f"Unknown SolidWriting action {action!r}",
        )
    except PermissionError as exc:
        return MeshraniumResponse(
            v=rv,
            id=envelope.id,
            status="error",
            code="permission_denied",
            message=str(exc),
        )
    except Exception as exc:  # noqa: BLE001
        return MeshraniumResponse(
            v=rv,
            id=envelope.id,
            status="error",
            code="app_error",
            message=str(exc),
        )


def _denied_response(
    envelope: MeshraniumEnvelope,
    v: int,
    code: str,
    message: str,
) -> MeshraniumResponse:
    return MeshraniumResponse(
        v=v,
        id=envelope.id,
        status="error",
        code=code,
        message=message,
    )
