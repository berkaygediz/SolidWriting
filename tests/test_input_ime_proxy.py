# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for ``solidwriting.input.ime_proxy``.

Offsets/lengths in assertions are UTF-16 model units (``unified_libs.unicode_text.utf16``)."""

from __future__ import annotations

from solidwriting.editor.state import Command, Transaction
from solidwriting.input.ime_proxy import (
    CompositionController,
    ImeProxy,
    ImeProxyDeps,
    PastePayload,
    create_ime_proxy,
)
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.ops import DeleteRangeOp, InsertTextOp
from solidwriting.model.position import DocPosition, DocSelection

# --- builders (mirrors tests/test_input_caret_skip.py's minimal document) ----

CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
PARA = ParaStyle(
    align="left",
    line_height=1,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)
SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


def doc_with(text: str = "ab") -> Document:
    """A one-paragraph document ``p0`` whose run carries ``CHAR``."""
    para = Paragraph(id="p0", revision=0, runs=(Run(text=text, style=CHAR),), style=PARA)
    return Document(section=SECTION, blocks=(para,))


def sel(offset: int, block_id: str = "p0") -> DocSelection:
    pos = DocPosition(block_id=block_id, offset=offset)
    return DocSelection(anchor=pos, focus=pos)





class Recorder:
    """Tests for Recorder."""

    def __init__(self) -> None:
        self.inserts: list[str] = []
        self.backward = 0
        self.forward = 0
        self.splits = 0
        self.pastes: list[PastePayload] = []
        self.comp_starts = 0
        self.comp_updates: list[str] = []
        self.comp_ends: list[str] = []

    def make_deps(self, readonly: bool = False) -> ImeProxyDeps:
        return ImeProxyDeps(
            on_insert_text=self.inserts.append,
            on_delete_backward=self.delete_backward,
            on_delete_forward=self.delete_forward,
            on_split_paragraph=self.split_paragraph,
            on_paste=self.pastes.append,
            on_composition_start=self.comp_start,
            on_composition_update=self.comp_updates.append,
            on_composition_end=self.comp_ends.append,
            readonly=readonly,
        )

    def delete_backward(self) -> None:
        self.backward += 1

    def delete_forward(self) -> None:
        self.forward += 1

    def split_paragraph(self) -> None:
        self.splits += 1

    def comp_start(self) -> None:
        self.comp_starts += 1


def make_proxy(readonly: bool = False) -> tuple[ImeProxy, Recorder]:
    rec = Recorder()
    return create_ime_proxy(rec.make_deps(readonly)), rec


class Harness:
    """CompositionController over recording commit/dispatch closures + factories."""

    def __init__(self) -> None:
        self.committed: list[Transaction] = []
        self.dispatched: list[Command] = []
        self.inserted: list[str] = []
        self.backward_deletes = 0
        self.controller = CompositionController(
            commit=self.committed.append,
            dispatch=self.dispatched.append,
            delete_backward=self._delete_backward,
            insert_text=self._insert_text,
        )

    def _delete_backward(self) -> Command:
        self.backward_deletes += 1
        return _noop_command

    def _insert_text(self, text: str) -> Command:
        self.inserted.append(text)
        return _noop_command


def _noop_command(state: object) -> None:
    """Stand-in Command (the harness records the factory call itself)."""
    return None


# ---------------------------------------------------------------------------


def test_handle_input_insert_text_and_split_paragraph_reach_their_callbacks() -> None:
    """
    Before input insert text and insert paragraph reach their callbacks."""
    proxy, rec = make_proxy()
    proxy.handle_input("insert_text", data="a")
    proxy.handle_input("insert_text")  
    proxy.handle_input("insert_text", data="")
    proxy.handle_input("split_paragraph")
    assert rec.inserts == ["a"]
    assert rec.splits == 1


def test_handle_input_soft_break_inserts_a_vertical_tab() -> None:
    """
    the paragraph."""
    proxy, rec = make_proxy()
    proxy.handle_input("soft_break")
    assert rec.inserts == ["\v"]


def test_handle_input_delete_cases_respect_the_composing_flag() -> None:
    """
    (IME deletions arrive through composition updates); ``delete_forward``
    always fires."""
    proxy, rec = make_proxy()
    proxy.handle_input("delete_backward")
    proxy.handle_input("delete_forward")
    proxy.composition_start()
    proxy.handle_input("delete_backward")  # suppressed
    proxy.composition_end("x")
    proxy.handle_input("delete_backward")
    assert rec.backward == 2  # before composition + after it
    assert rec.forward == 1


def test_handle_input_paste_maps_falsy_payloads_to_none_and_drops_the_rest() -> None:
    """
    ``composition_text`` (composition events carry the truth), and the
    default arm (never let the proxy accumulate arbitrary edits)."""
    proxy, rec = make_proxy()
    proxy.handle_input("paste", html="", text="hi")
    proxy.handle_input("paste", html="<b>x</b>")
    proxy.handle_input("composition_text", data="д")
    proxy.handle_input("formatBold")
    assert rec.pastes == [
        PastePayload(html=None, text="hi"),
        PastePayload(html="<b>x</b>", text=None),
    ]
    assert rec.inserts == [] and rec.splits == 0 and rec.backward == 0


def test_composition_events_drive_the_composing_flag_and_pass_data_through() -> None:
    proxy, rec = make_proxy()
    assert not proxy.composing
    proxy.composition_start()
    assert proxy.composing
    proxy.composition_update("あ")
    proxy.composition_update(None)
    proxy.composition_end("亜")
    assert not proxy.composing
    assert rec.comp_starts == 1
    assert rec.comp_updates == ["あ", ""]
    assert rec.comp_ends == ["亜"]


def test_readonly_is_surfaced_from_deps() -> None:
    proxy, _ = make_proxy(readonly=True)
    assert proxy.readonly
    proxy2, _ = make_proxy()
    assert not proxy2.readonly


# ---------------------------------------------------------------------------


def test_composition_start_consumes_a_range_selection_but_not_a_collapsed_caret() -> None:
    """
    composition (undoable, like typing over it); collapsed/absent selection
    just (re)arms the preview at the caret."""
    h = Harness()
    h.controller.start(sel(5))  # collapsed → no consumption
    assert h.backward_deletes == 0
    assert h.controller.preview_len == 0
    anchor, focus = DocPosition(block_id="p0", offset=1), DocPosition(block_id="p0", offset=5)
    h.controller.start(DocSelection(anchor=anchor, focus=focus))  # range → consumed
    assert h.backward_deletes == 1
    assert h.controller.preview_len == 0
    h.controller.start(None)
    assert h.controller.preview_len is None
    h.controller.update(doc_with(), "x")  # no preview → no commit
    assert h.committed == []


def test_composition_update_previews_as_a_transient_transaction() -> None:
    """
    origin "transient" (bypass the undo stack), caret at at + data.length, run
    style inherited + underline."""
    h = Harness()
    h.controller.start(sel(0))
    h.controller.update(doc_with(), "に")
    assert len(h.committed) == 1
    trn = h.committed[0]
    assert trn.origin == "transient"
    insert = trn.ops[0]
    assert isinstance(insert, InsertTextOp)
    assert insert.text == "に"
    assert insert.at == DocPosition(block_id="p0", offset=0)
    assert insert.style is not None and insert.style.underline  # compositionStyle
    assert trn.selection_after == sel(1)  # UTF-16: caret at 0 + 1 unit
    # A second frame first removes the previous preview…
    h.controller.update(doc_with(), "にほ")
    trn2 = h.committed[1]
    assert isinstance(trn2.ops[0], DeleteRangeOp)
    assert trn2.ops[0] == DeleteRangeOp(block_id="p0", start=0, end=1)  # UTF-16 units
    assert isinstance(trn2.ops[1], InsertTextOp)
    assert trn2.ops[1].text == "にほ"
    assert h.controller.preview_len == 2  # UTF-16 units of the live preview


def test_composition_update_without_an_inheritable_style_omits_the_style() -> None:
    """
    doesn't resolve; the insert op then carries no style."""
    h = Harness()
    h.controller.start(sel(0, block_id="missing"))
    h.controller.update(doc_with(), "x")
    assert len(h.committed) == 1
    insert = h.committed[0].ops[0]
    assert isinstance(insert, InsertTextOp)
    assert insert.style is None


def test_composition_end_removes_the_preview_then_commits_one_insert() -> None:
    """
    transient transaction), then commit the final text as ONE undoable insert
    (origin "command" comes from ``InsertTextOp`` itself)."""
    h = Harness()
    h.controller.start(sel(0))
    h.controller.update(doc_with(), "日")
    h.controller.update(doc_with(), "日本語")
    h.controller.end("日本語")
    assert len(h.committed) == 3
    removal = h.committed[2]
    assert removal.origin == "transient"
    assert removal.ops == [DeleteRangeOp(block_id="p0", start=0, end=3)]  # UTF-16 units
    assert removal.selection_after == sel(0)  # caret back at the preview origin
    assert h.inserted == ["日本語"]  # exactly ONE dispatch
    assert len(h.dispatched) == 1
    assert h.controller.preview_len is None  # transient = None
    # Further events are no-ops.
    h.controller.end("x")
    h.controller.update(doc_with(), "x")
    assert h.committed[-1] is removal
    assert h.inserted == ["日本語"]


def test_composition_end_with_empty_data_only_removes_the_preview() -> None:
    """
    aborted composition (Esc) still clears the preview, inserts nothing."""
    h = Harness()
    h.controller.start(sel(2))
    h.controller.update(doc_with("abcd"), "я")
    h.controller.end("")
    assert len(h.committed) == 2  # preview + removal
    assert isinstance(h.committed[1].ops[0], DeleteRangeOp)
    assert h.inserted == []
    assert h.dispatched == []


def test_preview_lengths_count_utf16_units_for_astral_characters() -> None:
    """``len()`` would count code points, so the code uses ``u16_len``."""
    h = Harness()
    h.controller.start(sel(0))
    h.controller.update(doc_with(), "\U0001f600")  # 😀 = 1 code point, 2 UTF-16 units
    assert h.controller.preview_len == 2
    assert h.committed[0].selection_after == sel(2)  # UTF-16: caret advanced 2 units
    h.controller.update(doc_with(), "\U0001f600x")
    delete = h.committed[1].ops[0]
    assert isinstance(delete, DeleteRangeOp)
    assert delete.end == 2  # UTF-16: the previous preview spanned 2 units
