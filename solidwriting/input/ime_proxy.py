# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Pure IME composition state machine that emits editor callbacks."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.editor.state import Command, Transaction
from solidwriting.model.document import CharStyle, Document
from solidwriting.model.ops import DeleteRangeOp, InsertTextOp, Op
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.text import block_by_id, style_at_runs

__all__ = [
    "CompositionController",
    "ImeProxy",
    "ImeProxyDeps",
    "PastePayload",
    "create_ime_proxy",
]


@dataclass(frozen=True, slots=True)
class PastePayload:

    html: str | None
    text: str | None


@dataclass(frozen=True, slots=True)
class ImeProxyDeps:

    on_insert_text: Callable[[str], None]
    on_delete_backward: Callable[[], None]
    on_delete_forward: Callable[[], None]
    on_split_paragraph: Callable[[], None]
    on_paste: Callable[[PastePayload], None]
    on_composition_start: Callable[[], None]
    on_composition_update: Callable[[str], None]
    on_composition_end: Callable[[str], None]
    readonly: bool = False
    on_delete_word_backward: Callable[[], None] | None = None
    on_delete_word_forward: Callable[[], None] | None = None


class ImeProxy:

    def __init__(self, deps: ImeProxyDeps) -> None:
        self._deps = deps
        self._composing = False

    @property
    def composing(self) -> bool:
        return self._composing

    @property
    def readonly(self) -> bool:
        return self._deps.readonly

    def handle_input(
        self,
        input_type: str,
        *,
        data: str | None = None,
        html: str | None = None,
        text: str | None = None,
    ) -> None:
        """
        ``data`` carries text to insert; ``html`` and ``text`` carry the
        clipboard payload.
        """
        match input_type:
            case "insert_text":
                if data:
                    self._deps.on_insert_text(data)
                return
            case "split_paragraph":
                self._deps.on_split_paragraph()
                return
            case "soft_break":
                # Shift+Enter: a SOFT break - one "\v" character inside the paragraph.
                self._deps.on_insert_text("\v")
                return
            case "delete_backward":
                if self._composing:
                    return  # IME deletions arrive through composition updates
                self._deps.on_delete_backward()
                return
            case "delete_word_backward":
                if self._composing:
                    return
                if self._deps.on_delete_word_backward is not None:
                    self._deps.on_delete_word_backward()
                else:
                    self._deps.on_delete_backward()
                return
            case "delete_forward":
                self._deps.on_delete_forward()
                return
            case "delete_word_forward":
                if self._deps.on_delete_word_forward is not None:
                    self._deps.on_delete_word_forward()
                else:
                    self._deps.on_delete_forward()
                return
            case "paste":
                self._deps.on_paste(PastePayload(html=html or None, text=text or None))
                return
            case "composition_text":
                return  # not cancelable; composition events carry the truth
            case _:
                return

    def composition_start(self) -> None:
        self._composing = True
        self._deps.on_composition_start()

    def composition_update(self, data: str | None) -> None:
        self._deps.on_composition_update(data or "")

    def composition_end(self, data: str | None) -> None:
        self._composing = False
        self._deps.on_composition_end(data or "")


def create_ime_proxy(deps: ImeProxyDeps) -> ImeProxy:
    return ImeProxy(deps)


# ---------------------------------------------------------------------------
# Composition preview/commit
# The editor the proxy is attached to.


@dataclass(slots=True)
class _Transient:
    """``len`` is the previewed text's length in UTF-16 code units."""

    at: DocPosition
    len: int


def _composition_style(doc: Document, at: DocPosition) -> CharStyle | None:
    block = block_by_id(doc, at.block_id)
    inherited = style_at_runs(block.runs, at.offset) if block is not None else None
    return replace(inherited, underline=True) if inherited is not None else None


def _live_selection(
    selection: DocSelection | None | Callable[[], DocSelection | None],
) -> DocSelection | None:
    """Read the selection for one ``on_composition_start`` site.
    second read in ``start`` sees the post-dispatch caret."""
    return selection() if callable(selection) else selection


class CompositionController:
    """Every preview frame is a ``Transaction`` with origin ``"transient"``
    (it bypasses the undo stack); ``end`` removes the preview as one more
    transient transaction, then dispatches the final text as ONE undoable
    insert.
    """

    def __init__(
        self,
        commit: Callable[[Transaction], None],
        dispatch: Callable[[Command], None],
        delete_backward: Callable[[], Command],
        insert_text: Callable[[str], Command],
    ) -> None:
        self._commit = commit
        self._dispatch = dispatch
        self._delete_backward = delete_backward
        self._insert_text = insert_text
        self._transient: _Transient | None = None

    @property
    def preview_len(self) -> int | None:
        return None if self._transient is None else self._transient.len

    def start(
        self, selection: DocSelection | None | Callable[[], DocSelection | None]
    ) -> None:
        current = _live_selection(selection)
        if current is not None and not current.is_collapsed:
            self._dispatch(self._delete_backward())
        current = _live_selection(selection)  # live re-read after dispatch
        self._transient = _Transient(at=current.focus, len=0) if current else None

    def update(self, doc: Document, data: str) -> None:
        if self._transient is None:
            return
        transient = self._transient
        ops: list[Op] = []
        if transient.len > 0:
            ops.append(
                DeleteRangeOp(
                    block_id=transient.at.block_id,
                    start=transient.at.offset,
                    end=transient.at.offset + transient.len,
                )
            )
        style = _composition_style(doc, transient.at)
        if data:
            ops.append(InsertTextOp(at=transient.at, text=data, style=style))
        transient.len = u16_len(data)
        caret = DocPosition(
            block_id=transient.at.block_id,
            offset=transient.at.offset + u16_len(data),
        )
        self._commit(
            Transaction(
                ops=ops,
                selection_after=DocSelection(anchor=caret, focus=caret),
                origin="transient",
            )
        )

    def end(self, data: str) -> None:
        """
        Remove the transient preview, then commit the final text as ONE
        undoable insert.
        """
        if self._transient is None:
            return
        transient = self._transient
        if transient.len > 0:
            self._commit(
                Transaction(
                    ops=[
                        DeleteRangeOp(
                            block_id=transient.at.block_id,
                            start=transient.at.offset,
                            end=transient.at.offset + transient.len,
                        )
                    ],
                    selection_after=DocSelection(anchor=transient.at, focus=transient.at),
                    origin="transient",
                )
            )
        self._transient = None
        if data:
            self._dispatch(self._insert_text(data))
