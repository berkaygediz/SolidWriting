# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Qt-thread-safe Live MCP bridge for an open SolidWriting EditorApp window."""

from __future__ import annotations

import threading
import weakref
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from PySide6.QtCore import QCoreApplication, QObject, QThread, Signal, Slot
from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.editor.commands import (
    apply_named_style,
    insert_block_fragment,
    insert_table,
    set_alignment,
    sheet_of,
)
from solidwriting.editor.paragraph_tools import rows_to_table_block
from solidwriting.input.clipboard import BlockFragment
from solidwriting.integrations.ipc_security import ensure_allowed_path
from solidwriting.integrations.live_ipc import LIVE_MCP_ENDPOINT, LiveMcpPipeServer
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.text import iter_paragraphs, text_of_runs

if TYPE_CHECKING:
    from solidwriting.formats.export_types import ExportFormat
    from solidwriting.ui.main_window import EditorApp

__all__ = ["LiveMcpQtBridge"]


class _PendingCall:
    __slots__ = ("done", "error", "result")

    def __init__(self) -> None:
        self.done = threading.Event()
        self.result: dict[str, Any] = {}
        self.error: Exception | None = None


class LiveMcpQtBridge(QObject):
    """Runs LiveMcpPipeServer off-thread and executes actions on the Qt GUI thread."""

    _dispatch_requested = Signal(str, object, object)

    def __init__(
        self,
        editor: EditorApp,
        parent: QObject | None = None,
        *,
        endpoint: str = LIVE_MCP_ENDPOINT,
        allowed_roots: Sequence[str | Path] = (),
    ) -> None:
        super().__init__(parent)
        self._editor = editor
        self._endpoint = endpoint
        self._closed = False
        self._allowed_roots: tuple[Path, ...] = tuple(Path(root) for root in allowed_roots)
        self._server = LiveMcpPipeServer(self._handle_ipc_call, endpoint=endpoint)
        self._dispatch_requested.connect(self._execute_on_gui)
        self_ref = weakref.ref(self)
        if parent is not None:
            parent.destroyed.connect(lambda _obj=None, r=self_ref: (b := r()) and b.shutdown())
        qt_app = QCoreApplication.instance()
        if qt_app is not None:
            qt_app.aboutToQuit.connect(lambda r=self_ref: (b := r()) and b.shutdown())

    @property
    def endpoint(self) -> str:
        return self._endpoint

    def set_allowed_roots(self, roots: Sequence[str | Path]) -> None:
        self._allowed_roots = tuple(Path(root) for root in roots)

    def is_running(self) -> bool:
        return self._server.is_running()

    def set_enabled(self, enabled: bool) -> None:
        if self._closed:
            return
        if enabled:
            self._server.start(wait_ready_s=1.0)
        else:
            self._server.stop()

    def shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._server.stop()

    def _handle_ipc_call(self, action: str, params: dict[str, Any]) -> dict[str, Any]:
        if self._closed:
            raise RuntimeError("SolidWriting window is closing.")
        if QThread.currentThread() is self.thread():
            return self.handle_action(action, params)
        pending = _PendingCall()
        self._dispatch_requested.emit(action, params, pending)
        while not pending.done.wait(timeout=0.1):
            if self._closed:
                raise RuntimeError("SolidWriting window closed before completing MCP call.")
        if pending.error is not None:
            raise pending.error
        return pending.result

    @Slot(str, object, object)
    def _execute_on_gui(self, action: str, params: object, pending_obj: object) -> None:
        pending = cast(_PendingCall, pending_obj)
        try:
            arg_map = dict(params) if isinstance(params, dict) else {}
            pending.result = self.handle_action(action, arg_map)
        except Exception as exc:  # noqa: BLE001
            pending.error = exc
        finally:
            pending.done.set()

    def handle_action(self, action: str, params: dict[str, Any]) -> dict[str, Any]:
        """Execute a live MCP action directly on the GUI thread."""
        handlers = {
            "live_status": self._act_status,
            "live_read": self._act_read,
            "live_insert_text": self._act_insert_text,
            "live_replace_text": self._act_replace_text,
            "live_preview_edit": self._act_preview_edit,
            "live_apply_edit": self._act_apply_edit,
            "live_format_selection": self._act_format_selection,
            "live_apply_style": self._act_apply_style,
            "live_insert_table": self._act_insert_table,
            "live_undo": self._act_undo,
            "live_save": self._act_save,
        }
        fn = handlers.get(action)
        if fn is None:
            raise ValueError(f"Unknown live MCP action: {action}")
        return fn(params)

    def _require_edit_mode(self) -> None:
        if self._editor.runtime.mode != "edit":
            raise RuntimeError("Editor is not in edit mode.")

    def _act_status(self, _params: dict[str, Any]) -> dict[str, Any]:
        """Report document and layout state.

        ``page_count`` is present only once the layout is final. While a
        progressive pass runs, ``pages_materialized`` and ``layout_progress``
        describe provisional work and must not be treated as the final count.
        """
        stats = self._editor.active_document_stats()
        save_path = self._editor._save_path
        snapshot = self._editor.layout_snapshot()
        final = snapshot.state == "final"
        return {
            "path": str(save_path) if save_path is not None else None,
            "title": self._editor.active_document_title(),
            "dirty": self._editor.is_document_dirty(),
            "autosave": self._editor.is_autosave_enabled(),
            "page_count": snapshot.final_page_count if final else None,
            "layout_state": snapshot.state,
            "layout_complete": final,
            "pages_materialized": snapshot.pages_materialized,
            "layout_progress": (
                list(snapshot.progress) if snapshot.progress is not None else None
            ),
            "paragraphs": int(stats.get("paragraphs", 0)),
            "words": int(stats.get("words", 0)),
            "mode": self._editor.runtime.mode,
            "zoom": round(float(self._editor.view.zoom), 4),
        }

    def _act_read(self, params: dict[str, Any]) -> dict[str, Any]:
        start = max(0, int(params.get("start_paragraph", 0)))
        limit = max(1, min(1000, int(params.get("max_paragraphs", 100))))
        all_paras = list(iter_paragraphs(self._editor.runtime.doc))
        rows = [
            {
                "index": idx,
                "id": p.id,
                "style": p.style.named_style or "Normal",
                "text": text_of_runs(p.runs),
            }
            for idx, p in enumerate(all_paras[start : start + limit], start=start)
        ]
        payload = self._editor.clipboard_payload()
        return {
            "title": self._editor.active_document_title(),
            "total_paragraphs": len(all_paras),
            "start_paragraph": start,
            "paragraphs": rows,
            "selected_text": payload.text if payload is not None else "",
        }

    def _act_insert_text(self, params: dict[str, Any]) -> dict[str, Any]:
        self._require_edit_mode()
        text = str(params.get("text") or "")
        para_idx = params.get("paragraph_index")
        if para_idx is not None:
            paras = list(iter_paragraphs(self._editor.runtime.doc))
            idx = int(para_idx)
            if not 0 <= idx < len(paras):
                raise ValueError(f"paragraph_index out of range: {idx}")
            target_p = paras[idx]
            end_u16 = u16_len(text_of_runs(target_p.runs))
            pos = DocPosition(target_p.id, end_u16)
            self._editor.set_selection(DocSelection(pos, pos))
        elif self._editor.runtime.selection is None:
            paras = list(iter_paragraphs(self._editor.runtime.doc))
            if not paras:
                raise RuntimeError("Document has no paragraphs.")
            last_p = paras[-1]
            end_u16 = u16_len(text_of_runs(last_p.runs))
            pos = DocPosition(last_p.id, end_u16)
            self._editor.set_selection(DocSelection(pos, pos))
        self._editor.insert_text(text)
        return {"inserted": True, "length": len(text)}

    def _act_replace_text(self, params: dict[str, Any]) -> dict[str, Any]:
        query = str(params.get("query") or "")
        if not query:
            raise ValueError("query must not be empty.")
        replacement = str(params.get("replacement") or "")
        replace_all = bool(params.get("replace_all", True))
        edit = {
            "action": "replace",
            "query": query,
            "replacement": replacement,
            "replace_all": replace_all,
        }
        if bool(params.get("preview", False)):
            return self._act_preview_edit({"edits": [edit]})
        if bool(params.get("as_suggestions", False)):
            return self._act_apply_edit(
                {
                    "edits": [edit],
                    "as_suggestions": True,
                    "author": str(params.get("author") or "AI Assistant"),
                }
            )
        self._require_edit_mode()
        search = self._editor._search
        res = search.search(query, match_case=True, whole_word=False)
        replaced = 0
        if res.total > 0:
            if replace_all:
                replaced = int(search.search_replace_all(replacement))
            else:
                search.search_replace_current(replacement)
                replaced = 1
        search.search_clear()
        self._editor.view.layer.set_search_rects(())
        return {"query": query, "replaced": replaced}

    def _act_preview_edit(self, params: dict[str, Any]) -> dict[str, Any]:
        from solidwriting.integrations.doc_patch import apply_edits_to_document
        from solidwriting.model.diff import diff_documents

        edits = params.get("edits")
        if not isinstance(edits, list):
            raise ValueError("'edits' must be a list of edit objects.")
        current = self._editor.runtime.doc
        proposed, applied = apply_edits_to_document(current, edits)
        diff = diff_documents(current, proposed)
        return {
            "dry_run": True,
            "applied_edits": applied,
            "diff": diff.to_dict(),
            "markdown": diff.to_markdown(),
        }

    def _act_apply_edit(self, params: dict[str, Any]) -> dict[str, Any]:
        from solidwriting.integrations.doc_patch import apply_edits_to_document
        from solidwriting.model.diff import build_tracked_changes_document, diff_documents

        self._require_edit_mode()
        edits = params.get("edits")
        if not isinstance(edits, list):
            raise ValueError("'edits' must be a list of edit objects.")
        as_suggestions = bool(params.get("as_suggestions", True))
        author = str(params.get("author") or "AI Assistant")
        current = self._editor.runtime.doc
        proposed, applied = apply_edits_to_document(current, edits)
        diff = diff_documents(current, proposed)
        if as_suggestions:
            tracked_doc, review_layer = build_tracked_changes_document(
                current, proposed, author=author
            )
            self._editor.replace_document(tracked_doc)
            self._editor.runtime.review = review_layer
            self._editor.refresh_review()
            self._editor.set_review_open(True)
        else:
            self._editor.replace_document(proposed)
        return {
            "applied": True,
            "as_suggestions": as_suggestions,
            "applied_edits": applied,
            "diff": diff.to_dict(),
            "markdown": diff.to_markdown(),
        }

    def _act_format_selection(self, params: dict[str, Any]) -> dict[str, Any]:
        self._require_edit_mode()
        patch: dict[str, Any] = {}
        for key in ("bold", "italic", "underline"):
            if key in params and params[key] is not None:
                patch[key] = bool(params[key])
        if params.get("font_size_px") is not None:
            patch["font_size_px"] = float(params["font_size_px"])
        if params.get("color") is not None:
            patch["color"] = str(params["color"])
        if patch:
            self._editor.set_char_style(patch)
        align = params.get("align")
        if align in {"left", "center", "right", "justify"}:
            self._editor.runtime.dispatch(set_alignment(align))
        applied = sorted([*patch.keys(), *(["align"] if align else [])])
        return {"formatted": True, "applied": applied}

    def _act_apply_style(self, params: dict[str, Any]) -> dict[str, Any]:
        self._require_edit_mode()
        style_name = str(params.get("style_name") or "").strip()
        if not style_name:
            raise ValueError("style_name must not be empty.")
        sheet = sheet_of(self._editor.runtime.state())
        resolved_id: str | None = None
        needle = style_name.casefold()
        for style in sheet.styles:
            if (
                style.id == style_name
                or style.id.casefold() == needle
                or style.name.casefold() == needle
            ):
                resolved_id = style.id
                break
        if resolved_id is None:
            raise ValueError(f"Unknown style: {style_name}")
        self._editor.runtime.dispatch(apply_named_style(resolved_id))
        return {"applied": True, "style_id": resolved_id, "style_name": style_name}

    def _act_insert_table(self, params: dict[str, Any]) -> dict[str, Any]:
        self._require_edit_mode()
        raw_data = params.get("data")
        if isinstance(raw_data, list) and raw_data:
            matrix = [
                [str(c) for c in row] for row in raw_data if isinstance(row, (list, tuple))
            ]
            if not matrix:
                raise ValueError("data must contain at least one row.")
            block = rows_to_table_block(matrix)
            self._editor.runtime.dispatch(insert_block_fragment(BlockFragment(blocks=(block,))))
            col_count = (
                len(block.col_fractions) if block.col_fractions is not None else len(matrix[0])
            )
            return {"inserted": True, "rows": len(block.rows), "cols": col_count}
        rows = max(1, min(100, int(params.get("rows", 2))))
        cols = max(1, min(32, int(params.get("cols", 2))))
        self._editor.runtime.dispatch(insert_table(rows, cols))
        return {"inserted": True, "rows": rows, "cols": cols}

    def _act_undo(self, params: dict[str, Any]) -> dict[str, Any]:
        steps = max(1, min(50, int(params.get("steps", 1))))
        undone = 0
        for _ in range(steps):
            if not self._editor.runtime.can_undo:
                break
            self._editor.runtime.undo()
            undone += 1
        return {"undone": undone}

    def _act_save(self, params: dict[str, Any]) -> dict[str, Any]:
        from solidwriting.formats.export_types import export_format_for_suffix

        raw_path = params.get("path")
        if raw_path is not None and str(raw_path).strip():
            target = ensure_allowed_path(
                str(raw_path).strip(),
                self._allowed_roots,
                extensions={
                    ".docx",
                    ".odt",
                    ".ott",
                    ".fodt",
                    ".pdf",
                    ".rtf",
                    ".md",
                    ".markdown",
                    ".html",
                    ".htm",
                },
                must_exist=False,
            )
            fmt = export_format_for_suffix(target.suffix)
            if fmt is None:
                raise ValueError(f"Unsupported save format: {target.suffix or '(no extension)'}")
            ok = self._editor._save_bytes_to(
                target, fmt, in_place=fmt in {"docx", "odt", "ott"}
            )
            if not ok:
                raise RuntimeError(f"Failed to save document to {target}")
            return {"saved": True, "path": str(target)}
        raw_current = self._editor._save_path
        if raw_current is None:
            raise ValueError("Document has no current save path; pass 'path' explicitly.")
        current_path = Path(raw_current)
        if current_path.suffix.lower() not in {".docx", ".odt", ".ott"}:
            raise ValueError("Document has no current save path; pass 'path' explicitly.")
        target_path = ensure_allowed_path(
            current_path,
            self._allowed_roots,
            extensions={".docx", ".odt", ".ott"},
            must_exist=False,
        )
        suffix = target_path.suffix.lower()
        fmt_auto: ExportFormat = (
            "ott" if suffix == ".ott" else "odt" if suffix == ".odt" else "docx"
        )
        ok = self._editor._save_bytes_to(target_path, fmt_auto, in_place=True)
        if not ok:
            raise RuntimeError(f"Failed to save document to {target_path}")
        return {"saved": True, "path": str(target_path)}
