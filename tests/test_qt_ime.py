# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for synthetic ``QInputMethodEvent`` → the real editor model."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtGui import QInputMethodEvent

from solidwriting.editor.commands import delete_backward, insert_text, split_paragraph
from solidwriting.editor.runtime import EditorRuntime, RuntimeSeams
from solidwriting.input.ime_proxy import (
    CompositionController,
    ImeProxyDeps,
    PastePayload,
    create_ime_proxy,
)
from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.layout_tree import PlacedBlock
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.text import block_by_id, text_of_runs
from solidwriting.ui.ime_adapter import CompositionCall, QtImeAdapter, create_ime_adapter

# --- suite-standard fixtures (816x1056 page, Georgia 16px) -------------------

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def para(block_id: str, text: str) -> Paragraph:
    """A single-run paragraph (the harness's only block)."""
    return Paragraph(id=block_id, revision=0, runs=(Run(text=text, style=CHAR),), style=PARA)


def doc_of(block: Paragraph) -> Document:
    """A one-paragraph document over SECTION."""
    return Document(section=SECTION, blocks=(block,))


def pos(block_id: str, offset: int) -> DocPosition:
    """A document position."""
    return DocPosition(block_id=block_id, offset=offset)


def collapsed(offset: int, block_id: str = "p0") -> DocSelection:
    """A collapsed caret selection."""
    p = pos(block_id, offset)
    return DocSelection(anchor=p, focus=p)


def ime(preedit: str = "", commit: str = "", cursor: int | None = None) -> QInputMethodEvent:
    """A synthetic ``QInputMethodEvent`` (preedit, optional commit, optional caret).

    PySide6 6.11.2 binds ``Attribute(type, start, length, value)`` - NOT the
    ``Attribute(type, value, start, length)`` of the Qt C++ docs (probe-verified
    with distinct values), so the cursor attribute is built in that order.
    """
    attrs = []
    if cursor is not None:
        attrs.append(
            QInputMethodEvent.Attribute(
                QInputMethodEvent.AttributeType.Cursor, 0, len(preedit), cursor
            )
        )
    event = QInputMethodEvent(preedit, attrs)
    if commit:
        event.setCommitString(commit)
    return event


def kinds(calls: list[CompositionCall]) -> list[tuple[str, str]]:
    """``[("start", ""), ("update", "に"), …]`` - readable call sequences."""
    return [(c.kind, c.data) for c in calls]


def block_text(block: PlacedBlock) -> str:
    """Block text."""
    return "".join(f.text for line in block.lines for f in line.fragments)


class Harness:
    """``ImeProxy`` → ``CompositionController`` → ``EditorRuntime`` + real layout."""

    def __init__(self, text: str = "abc", *, doc: Document | None = None) -> None:
        self.clock = 10_000  # deterministic ``now`` seam (Date.now stand-in)
        self.layout_passes = 0
        self.notifications = 0
        self.pastes: list[PastePayload] = []
        self.engine = create_layout_engine()
        self.doc = doc if doc is not None else doc_of(para("p0", text))
        self.tree = self.engine.layout(self.doc)  # initial paint, NOT a frame
        seams = RuntimeSeams(
            relayout=self._relayout,
            notify_change=self._notify_change,
            now=lambda: self.clock,
        )
        self.runtime = EditorRuntime(self.doc, seams=seams)
        self.controller = CompositionController(
            commit=self.runtime.commit,
            dispatch=self.runtime.dispatch,
            delete_backward=delete_backward,
            insert_text=insert_text,
        )
        self.proxy = create_ime_proxy(
            ImeProxyDeps(
                on_insert_text=self._insert_text,
                on_delete_backward=lambda: self.runtime.dispatch(delete_backward()),
                on_delete_forward=lambda: None,  # not exercised by the IME scenarios
                on_split_paragraph=lambda: self.runtime.dispatch(split_paragraph()),
                on_paste=self.pastes.append,
                on_composition_start=self._composition_start,
                on_composition_update=self._composition_update,
                on_composition_end=self._composition_end,
            )
        )
        self.adapter: QtImeAdapter = create_ime_adapter(self.proxy)

    # --- seams ---------------------------------------------------------------

    def _relayout(self, doc: Document) -> None:
        self.layout_passes += 1
        self.tree = self.engine.layout(doc)

    def _notify_change(self) -> None:
        self.notifications += 1

    # --- proxy deps --------------------------------

    def _insert_text(self, text: str) -> None:
        """``autoCorrect`` is host-side shaping outside this wiring boundary,
        so the plain ``insert_text`` dispatch stands in."""
        self.runtime.dispatch(insert_text(text))

    def _composition_start(self) -> None:
        self.controller.start(lambda: self.runtime.selection)

    def _composition_update(self, data: str) -> None:
        self.controller.update(self.runtime.doc, data)

    def _composition_end(self, data: str) -> None:
        self.controller.end(data)

    # --- helpers --------------------------------------------------------------

    def select(self, anchor: int, focus: int, block_id: str = "p0") -> None:
        """Select."""
        self.runtime.selection = DocSelection(
            anchor=pos(block_id, anchor), focus=pos(block_id, focus)
        )
        self.runtime.cell_selection = None
        self.runtime.pending_style = None
        self.notifications += 1

    @property
    def text(self) -> str:
        """The live document's paragraph text."""
        block = block_by_id(self.runtime.doc, "p0")
        assert isinstance(block, Paragraph)
        return text_of_runs(block.runs)

    @property
    def runs(self) -> tuple[Run, ...]:
        """The live document's paragraph runs (style assertions)."""
        block = block_by_id(self.runtime.doc, "p0")
        assert isinstance(block, Paragraph)
        return block.runs

    @property
    def tree_text(self) -> str:
        """The laid-out text (the real engine's view of the model)."""
        assert self.tree.pages
        placed = [b for b in self.tree.pages[0].blocks if isinstance(b, PlacedBlock)]
        return "".join(block_text(b) for b in placed)


# ---------------------------------------------------------------------------


def test_a_preedit_starts_and_previews_the_composition_in_one_event() -> None:
    """The preview is a transient transaction: the model shows it, the real
    layout tree shows it, and neither the undo stack nor the change log hears
about it (``commit_core`` skips the undo stack and change log when the origin is transient)."""
    h = Harness()
    h.select(0, 0)
    calls = h.adapter.handle(ime(preedit="に"))
    assert kinds(calls) == [("start", ""), ("update", "に")]
    assert h.adapter.composing and h.proxy.composing
    assert h.text == "にabc"
    assert h.controller.preview_len == 1  # UTF-16 units (u16_len)
    assert h.runs[0].text == "に"
    assert h.runs[0].style.underline is True  # compositionStyle: inherited + underline
    assert h.layout_passes == 1  # one relayout for the preview frame
    assert h.tree_text == "にabc"  # the real engine laid the preview out
    assert h.runtime.can_undo is False and h.runtime.change_log() == ()


def test_a_second_preedit_replaces_the_previous_preview_in_place() -> None:
    h = Harness()
    h.select(0, 0)
    h.adapter.handle(ime(preedit="に"))
    h.adapter.handle(ime(preedit="にほ"))
    assert h.text == "にほabc"
    assert h.controller.preview_len == 2
    assert h.layout_passes == 2
    assert h.runtime.can_undo is False


def test_a_commit_only_event_commits_without_a_preedit() -> None:
    """A commit only event commits without a preedit."""
    h = Harness()
    h.select(0, 0)
    calls = h.adapter.handle(ime(commit="日"))
    assert kinds(calls) == [("start", ""), ("end", "日")]
    assert h.text == "日abc"
    assert not h.adapter.composing and not h.proxy.composing
    assert h.controller.preview_len is None
    assert h.runtime.can_undo is True  # the insert IS undoable


def test_a_commit_ends_the_composition_and_inserts_the_text_as_one_undoable_edit() -> None:
    h = Harness()
    h.select(0, 0)
    h.adapter.handle(ime(preedit="にほ"))
    assert h.runtime.change_log() == ()  # previews bypass the change log too
    h.adapter.handle(ime(commit="日本"))
    assert h.text == "日本abc"
    assert h.controller.preview_len is None
    assert len(h.runtime.change_log()) == 1  # ONE recorded change for the whole IME run
    h.runtime.undo()
    assert h.text == "abc"  # one Ctrl+Z removes the committed text only


def test_an_empty_commit_while_composing_cancels_the_preview_and_inserts_nothing() -> None:
    """An empty commit while composing cancels the preview and inserts nothing."""
    h = Harness()
    h.select(0, 0)
    h.adapter.handle(ime(preedit="にほ"))
    calls = h.adapter.handle(ime())
    assert kinds(calls) == [("end", "")]
    assert h.text == "abc"
    assert h.runtime.can_undo is False
    assert not h.proxy.composing


def test_translate_is_pure_and_apply_renders_the_same_calls() -> None:
    """``translate`` advances the state machine WITHOUT touching the proxy."""
    h = Harness()
    h.select(0, 0)
    calls = h.adapter.translate(ime(preedit="あ"))
    assert kinds(calls) == [("start", ""), ("update", "あ")]
    assert not h.proxy.composing and h.text == "abc"
    h.adapter.apply(calls)
    assert h.proxy.composing and h.text == "あabc"
    assert h.controller.preview_len == 1


def test_a_commit_alongside_a_residual_preedit_drops_the_preedit() -> None:
    """``replacementStart``/``replacementLength`` are ignored."""
    h = Harness()
    h.select(0, 0)
    h.adapter.handle(ime(preedit="あい"))
    calls = h.adapter.handle(ime(preedit="う", commit="AI"))
    assert kinds(calls) == [("update", "う"), ("end", "AI")]
    assert h.text == "AIabc"
    assert not h.adapter.composing


def test_the_preedit_cursor_comes_from_the_cursor_attribute() -> None:
    """Qt has no ``cursorPosition()``; the caret rides an attribute."""
    h = Harness()
    h.select(0, 0)
    h.adapter.handle(ime(preedit="にほ", cursor=1))
    assert h.adapter.preedit == "にほ"
    assert h.adapter.preedit_cursor == 1  # exposed to the HOST only
    assert h.text == "にほabc"  # the model caret stays at the END of the preedit
    assert h.runtime.selection is not None and h.runtime.selection.focus.offset == 2
    h.adapter.handle(ime(commit="日本"))
    assert h.adapter.preedit_cursor is None and h.adapter.preedit == ""

    # No cursor attribute ⇒ None (the IME simply didn't send one).
    plain = Harness()
    plain.select(0, 0)
    plain.adapter.handle(ime(preedit="あ"))
    assert plain.adapter.preedit_cursor is None


def test_cancel_ends_a_live_composition_without_inserting_and_is_a_noop_when_idle() -> None:
    """``QInputMethod.reset()``/focus loss ⇒ ``compositionend`` of ""."""
    h = Harness()
    h.select(0, 0)
    assert h.adapter.cancel() == []  # idle: nothing armed, nothing to end
    h.adapter.handle(ime(preedit="にほ"))
    assert h.text == "にほabc"
    calls = h.adapter.cancel()
    assert kinds(calls) == [("end", "")]
    assert h.text == "abc" and not h.adapter.composing
    assert h.runtime.can_undo is False
    assert h.adapter.cancel() == []  # back to idle → no-op again


def test_an_idle_event_without_preedit_or_commit_is_ignored() -> None:
    """Qt emits focus/reset noise: an empty method event must not arm anything."""
    h = Harness()
    h.select(0, 0)
    assert h.adapter.handle(ime()) == []
    assert h.text == "abc" and h.layout_passes == 0
    assert not h.adapter.composing and h.controller.preview_len is None


def test_the_preview_survives_a_caret_move_and_reanchors_the_caret() -> None:
    """``set_selection`` clears only ``cell_selection``/``pending_style``;
``transient`` is assigned solely by ``on_composition_start`` and
``on_composition_end``. The preview therefore keeps its original
    anchor and the next frame's ``selectionAfter`` pulls the caret back to it
."""
    h = Harness()
    h.select(0, 0)
    h.adapter.handle(ime(preedit="に"))
    h.select(3, 3)  # the user clicks after "abc"
    assert h.runtime.selection is not None and h.runtime.selection.focus.offset == 3
    assert h.controller.preview_len == 1  # preview NOT dropped
    assert h.text == "にabc"  # still in the model
    h.adapter.handle(ime(preedit="ほ"))
    assert h.text == "ほabc"  # re-anchored at transient.at (the ORIGINAL anchor)
    assert h.runtime.selection is not None and h.runtime.selection.focus.offset == 1
    h.adapter.handle(ime(commit="にほ"))
    assert h.text == "にほabc"


def test_a_consumed_range_anchors_the_preview_at_the_caret_the_delete_left() -> None:
    """``dispatch(deleteBackward)`` collapses the range ( stores the new
    ``selectionAfter``), and the preview anchor uses THAT caret - not the
    range's stale focus. Without the live re-read the preview would land at
    offset 4 of a 2-character paragraph."""
    h = Harness("abcde")
    h.select(1, 4)
    calls = h.adapter.handle(ime(preedit="に"))
    assert kinds(calls) == [("start", ""), ("update", "に")]
    assert h.text == "aにe"  # "bcd" consumed, preview at the collapsed caret
    assert h.runtime.selection is not None and h.runtime.selection.focus.offset == 2
    assert h.runtime.can_undo is True  # the consumption itself is undoable ("typing")
    assert h.controller.preview_len == 1


def test_a_composition_without_a_live_selection_is_silently_dropped() -> None:
    """A composition without a live selection is silently dropped.

With no caret the preview never arms, ``on_composition_update`` returns
and ``on_composition_end`` returns - the proxy's ``composing``
    flag still flips, but no text ever reaches the document."""
    h = Harness()
    assert h.runtime.selection is None
    calls = h.adapter.handle(ime(preedit="あ"))
    assert kinds(calls) == [("start", ""), ("update", "あ")]
    assert h.proxy.composing and h.text == "abc"  # nothing previewed
    h.adapter.handle(ime(commit="い"))
    assert h.text == "abc"  
    assert h.runtime.can_undo is False


def test_the_adapter_state_mirrors_the_proxy_composing_flag_across_a_full_run() -> None:
    """One composition, every phase: start → update → update → end → idle."""
    h = Harness()
    h.select(0, 0)
    states = [h.adapter.composing, h.proxy.composing]
    assert states == [False, False]
    h.adapter.handle(ime(preedit="に"))
    assert (h.adapter.composing, h.proxy.composing) == (True, True)
    h.adapter.handle(ime(preedit="にほ"))
    assert (h.adapter.composing, h.proxy.composing) == (True, True)
    h.adapter.handle(ime(commit="日本"))
    assert (h.adapter.composing, h.proxy.composing) == (False, False)
    assert h.text == "日本abc"


def test_the_first_run_of_a_composition_inherits_the_caret_style_with_underline() -> None:
    bold = replace(CHAR, bold=True)
    doc = Document(
        section=SECTION,
        blocks=(
            Paragraph(id="p0", revision=0, runs=(Run(text="ab", style=bold),), style=PARA),
        ),
    )
    h = Harness(doc=doc)
    h.select(0, 0)
    h.adapter.handle(ime(preedit="あ"))
    first = h.runs[0]
    assert first.text == "あ"
    assert first.style.bold is True and first.style.underline is True
