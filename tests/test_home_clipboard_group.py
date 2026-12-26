# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the Home-tab clipboard group and the format painter.

Paste, Cut, Copy and the format painter are wired end to end: the buttons and
the ``Ctrl+C``/``Ctrl+X``/``Ctrl+V`` chords reach the same handlers, and arming
the painter captures the source formatting.

Harness: session ``qapp`` (tests/conftest.py), offscreen, no event loop; every
clipboard test runs inside ``e2e_helpers.clipboard_guard`` so the developer's
clipboard comes back byte-for-byte."""

from __future__ import annotations

from typing import Any

from e2e_helpers import (
    build as build,
)
from e2e_helpers import (  # noqa: F401 - ``build`` is the fixture (re-exported)
    clipboard_guard,
    paragraph_texts,
    place_caret,
    press_caret,
    seed_clipboard_payload,
)
from PySide6.QtCore import Qt

from solidwriting.editor.commands import set_char_style
from solidwriting.editor.state import CellCoord, CellSelection
from solidwriting.input.keymap import KeyEventLike
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.text import style_at_runs

_CTRL = Qt.KeyboardModifier.ControlModifier

#: `` - the order ``clipboardPayload`` emits its flavors.
CELL_HTML_PREFIX = "<table>"


def _sel(editor: Any, start: int, end: int) -> None:
    """Pin a range inside the single ``p0`` paragraph of the suite document."""
    from solidwriting.model.position import DocPosition, DocSelection  # noqa: PLC0415

    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=start),
            focus=DocPosition(block_id="p0", offset=end),
        )
    )


# --------------------------------------------------------------------------- #
# Payload
# --------------------------------------------------------------------------- #


def test_the_copy_payload_carries_the_html_and_the_plain_text_of_the_range(build: Any) -> None:
    editor = build()
    press_caret(editor)
    _sel(editor, 0, 5)

    payload = editor.clipboard_payload()
    assert payload is not None
    assert payload.text == "hello"
    # The paragraph wrapper carries the block props and the run keeps its own
    # character span (``fragmentToHtml``), so the fragment re-pastes styled.
    assert payload.html == (
        '<p style="text-align:left;line-height:1.2">'
        '<span style="font-family:Georgia;font-size:16px;color:#000">hello</span></p>'
    )
    # Both flavors are produced together (a copy writes both).
    assert payload.html and payload.text


def test_formatted_text_carries_its_style_in_the_html_flavor(build: Any) -> None:
    """A copy carries the formatting too, not only the plain text.

    The HTML-flavour pin (``copying_bold_text_puts_html_on_the_clipboard``)
    asserts ``<strong>``; this app serializes character style as a styled span
    (``fragment_to_html`` -> ``font-weight:700`` for bold), so the same
    behaviour is pinned in this app's own vocabulary. The HTML flavor is what
    keeps another program's paste bold instead of flattening it to plain text.
    """
    editor = build()
    press_caret(editor)
    _sel(editor, 6, 11)  # the "world" half of "hello world"
    editor.runtime.dispatch(set_char_style({"bold": True}))

    payload = editor.clipboard_payload()
    assert payload is not None
    assert payload.text == "world"
    assert "font-weight:700" in payload.html, payload.html
    assert "hello" not in payload.html, payload.html


def test_a_collapsed_caret_has_no_payload_to_copy(build: Any) -> None:
    editor = build()
    press_caret(editor)
    place_caret(editor, "p0", 3)
    assert editor.clipboard_payload() is None


def test_a_cell_rectangle_serializes_as_an_html_table_first(build: Any) -> None:
    """
    ``tableRectToClipboard`` emits ``<table>…`` plus tab-separated columns
    (``solidwriting.input.clipboard.table_rect_to_clipboard``), which is what makes a
    copy out of a table land in a spreadsheet.
    """
    editor = build(doc=_table_doc())
    editor.runtime.cell_selection = CellSelection(
        table_id="t1",
        anchor=CellCoord(row=0, col=0),
        focus=CellCoord(row=0, col=1),
    )
    payload = editor.clipboard_payload()
    assert payload is not None
    assert payload.html.startswith(CELL_HTML_PREFIX), payload.html
    assert payload.text == "a\tb", payload.text


# --------------------------------------------------------------------------- #
# The four buttons ( → RibbonController._home_clipboard)
# --------------------------------------------------------------------------- #


def test_the_clipboard_group_registers_the_four_reference_ids(build: Any) -> None:
    """The clipboard group registers the four command ids."""
    editor = build()
    ids = editor._ribbon_ctl.items_by_id
    assert ids["home.clipboard.paste"].title == "Paste (Ctrl+V)"
    assert ids["home.clipboard.cut"].title == "Cut (Ctrl+X)"
    assert ids["home.clipboard.copy"].title == "Copy (Ctrl+C)"
    assert (
        ids["home.clipboard.format-painter"].title
        == "Format painter (double-click = sticky)"
    )
    for item_id in (
        "home.clipboard.paste",
        "home.clipboard.cut",
        "home.clipboard.copy",
        "home.clipboard.format-painter",
    ):
        node = ids[item_id]
        assert node.is_button and callable(node.run) and node.widget is not None


def test_clicking_copy_then_cut_then_paste_drives_the_real_clipboard(build: Any) -> None:
    """The user path: select, Copy (document untouched), Cut (payload + clear),
    Paste (payload back) - through the BUTTON widgets, not the seam methods."""
    with clipboard_guard() as clipboard:
        seed_clipboard_payload(clipboard, "STALE")
        editor = build()
        buttons = editor._ribbon_ctl.items_by_id
        press_caret(editor)
        _sel(editor, 0, 5)

        buttons["home.clipboard.copy"].run()
        assert clipboard.mimeData().text() == "hello"
        assert paragraph_texts(editor) == ["hello world"], "copy mutated the doc"

        buttons["home.clipboard.cut"].run()
        assert clipboard.mimeData().text() == "hello"
        assert paragraph_texts(editor) == [" world"], "cut did not delete"

        buttons["home.clipboard.paste"].run()
        assert paragraph_texts(editor) == ["hello world"], "paste did not restore"


def test_copy_writes_both_flavors_and_paste_prefers_the_html_fragment(build: Any) -> None:
    with clipboard_guard() as clipboard:
        editor = build()
        press_caret(editor)
        _sel(editor, 0, 5)
        editor.copy()
        assert clipboard.mimeData().hasHtml() and clipboard.mimeData().hasText()
        assert clipboard.mimeData().text() == "hello"

        _sel(editor, 0, 0)
        assert editor.paste() is True
        assert paragraph_texts(editor) == ["hellohello world"]


def test_cut_always_writes_the_payload_before_the_delete(build: Any) -> None:
    """Cut always writes the payload before the delete."""
    with clipboard_guard() as clipboard:
        editor = build()
        press_caret(editor)
        _sel(editor, 6, 11)

        assert editor.cut() is True
        assert clipboard.mimeData().text() == "world"
        assert paragraph_texts(editor) == ["hello "]


def test_the_cut_chord_deletes_only_after_the_write_succeeded(build: Any) -> None:
    """
    payload could not be built (collapsed caret ⇒ nothing to write)."""
    with clipboard_guard() as clipboard:
        seed_clipboard_payload(clipboard, "STALE")
        editor = build()
        press_caret(editor)
        place_caret(editor, "p0", 4)  # collapsed: clipboard_payload() is None

        assert editor._cut_from_chord() is False
        assert paragraph_texts(editor) == ["hello world"], "it deleted anyway"
        assert clipboard.mimeData().text() == "STALE"  # nothing was written


# --------------------------------------------------------------------------- #
# The chords (main_window._clipboard_chord - Qt delivers no native copy events)
# --------------------------------------------------------------------------- #


def test_the_chord_is_claimed_only_with_ctrl_or_cmd_and_no_shift_or_alt(build: Any) -> None:
    """``_clipboard_chord``'s contract: ctrl/meta XOR, never shift/alt.

    Ctrl+Shift+C is OOXML's "copy formatting" and Alt combinations belong to the
    host, so neither may be swallowed by the plain clipboard trio.
    """
    with clipboard_guard() as clipboard:
        seed_clipboard_payload(clipboard, "SENTINEL")
        editor = build()
        press_caret(editor)
        _sel(editor, 0, 5)

        assert editor._clipboard_chord(KeyEventLike(key="z", ctrl_key=True)) is False
        assert editor._clipboard_chord(KeyEventLike(key="c")) is False
        assert (
            editor._clipboard_chord(KeyEventLike(key="c", ctrl_key=True, shift_key=True))
            is False
        )
        assert editor._clipboard_chord(KeyEventLike(key="c", ctrl_key=True, alt_key=True)) is False
        # The claiming pair - both write the payload.
        assert editor._clipboard_chord(KeyEventLike(key="c", ctrl_key=True)) is True
        assert clipboard.mimeData().text() == "hello"
        assert editor._clipboard_chord(KeyEventLike(key="x", meta_key=True)) is True
        assert editor._clipboard_chord(KeyEventLike(key="v", ctrl_key=True)) is True


def test_ctrl_insert_copies_and_shift_insert_pastes_through_the_real_key_route(
    build: Any,
) -> None:
    """OOXML's Insert-key clipboard: ``Ctrl+Insert`` copies, ``Shift+Insert`` pastes.

    ``Mod+Insert`` -> copy,
    ``Shift+Insert`` -> paste). The seam is ``_clipboard_chord``'s Insert
    branch, a named key so it is layout-independent and needs no ctrl/meta
    gate; it must not swallow a bare ``Insert`` keypress (the host's own
    overtype toggle).
    """
    from e2e_helpers import named_key, send  # noqa: PLC0415

    with clipboard_guard() as clipboard:
        seed_clipboard_payload(clipboard, "SENTINEL")
        editor = build()
        press_caret(editor)
        _sel(editor, 0, 5)

        # Ctrl+Insert -> copy: both flavors land on the system clipboard.
        assert send(editor, named_key(Qt.Key.Key_Insert, mods=_CTRL)) is True
        assert clipboard.mimeData().text() == "hello"

        # Shift+Insert -> paste: the copied text replaces the selection.
        shift_ins = named_key(Qt.Key.Key_Insert, mods=Qt.KeyboardModifier.ShiftModifier)
        assert send(editor, shift_ins) is True
        assert paragraph_texts(editor) == ["hello world"]

        # A bare Insert keypress is NOT the clipboard seam (host overtype).
        _sel(editor, 0, 5)
        assert editor._clipboard_chord(KeyEventLike(key="insert")) is False


def test_ctrl_c_ctrl_x_and_ctrl_v_run_through_the_real_key_route(build: Any) -> None:
    """``handle_key_press`` routes to ``_clipboard_chord`` and claims the event.

    The event is claimed (returns True) and the operation runs; without the
    modifier the same letter falls through to the typing path untouched.
    """
    from e2e_helpers import named_key, send  # noqa: PLC0415

    with clipboard_guard() as clipboard:
        editor = build()
        press_caret(editor)
        _sel(editor, 0, 5)

        assert send(editor, named_key(ord("C"), mods=_CTRL, vk=0x43, text="\x03")) is True
        assert clipboard.mimeData().text() == "hello"
        assert paragraph_texts(editor) == ["hello world"]

        assert send(editor, named_key(ord("X"), mods=_CTRL, vk=0x58, text="\x18")) is True
        assert paragraph_texts(editor) == [" world"]

        assert send(editor, named_key(ord("V"), mods=_CTRL, vk=0x56, text="\x16")) is True
        assert paragraph_texts(editor) == ["hello world"]

        # Plain "x" (no modifier) is ordinary typing: NOT the cut chord.
        _sel(editor, 6, 11)
        assert send(editor, named_key(ord("X"), vk=0x58, text="x")) is False
        assert paragraph_texts(editor) == ["hello x"], "an unmodified x cut the text"


def test_paste_normalises_crlf_before_splitting_the_lines(build: Any) -> None:
    """
    ``splitParagraph`` per line (``_paste_text`` is that function verbatim)."""
    editor = build()
    place_caret(editor, "p0", 0)
    editor._paste_text("A\r\nB\rC")
    assert paragraph_texts(editor) == ["A", "B", "Chello world"]


# --------------------------------------------------------------------------- #
# Format painter
# --------------------------------------------------------------------------- #


def test_the_format_painter_button_arms_then_the_second_click_disarms(build: Any) -> None:
    editor = build()
    press_caret(editor)
    place_caret(editor, "p0", 2)
    button = editor._ribbon_ctl.items_by_id["home.clipboard.format-painter"]

    assert editor._painter_style is None and editor.painter_armed is False
    button.run()
    assert editor.painter_armed is True
    assert editor._painter_style is not None
    button.run()
    assert editor.painter_armed is False
    assert editor._painter_style is None


def test_the_format_painter_captures_the_char_style_minus_named_style_and_list(build: Any) -> None:
    """
    The captured char dict is a COPY of the run style at the caret, and the
    captured paragraph props drop ``named_style``/``list`` so painting never
    drags a heading or a list onto the target.
    """
    editor = build()
    press_caret(editor)
    _sel(editor, 0, 5)
    editor.set_char_style({"bold": True})
    place_caret(editor, "p0", 2)  # inside the now-bold run

    editor._ribbon_ctl.items_by_id["home.clipboard.format-painter"].run()
    char, para, sticky = editor._painter_style  # type: ignore[misc]
    assert char["bold"] is True
    assert "named_style" not in para
    assert "list" not in para
    assert "line_height" in para  # the rest of the paragraph props survive
    assert sticky is False


def test_a_mouse_up_with_the_painter_armed_paints_the_selected_range(build: Any) -> None:
    editor = build()
    press_caret(editor)
    _sel(editor, 0, 5)
    editor.set_char_style({"bold": True})
    place_caret(editor, "p0", 2)
    editor._ribbon_ctl.items_by_id["home.clipboard.format-painter"].run()

    # A drag would have produced this selection; the release applies the paint.
    _sel(editor, 6, 11)
    assert style_at_runs(editor.runtime.doc.blocks[0].runs, 7).bold is False
    editor.mouse_event("up", 40.0, 40.0)

    runs = editor.runtime.doc.blocks[0].runs
    assert style_at_runs(runs, 7).bold is True, "the painter did not paint"
    assert style_at_runs(runs, 2).bold is True, "the source run lost its style"
    assert editor.painter_armed is False, "non-sticky painter did not disarm"


def test_cancel_format_painter_clears_the_style_and_the_armed_flag(build: Any) -> None:
    editor = build()
    press_caret(editor)
    place_caret(editor, "p0", 2)
    editor._ribbon_ctl.items_by_id["home.clipboard.format-painter"].run()
    assert editor.painter_armed is True

    editor.cancel_format_painter()
    assert editor.painter_armed is False
    assert editor._painter_style is None


def test_arming_the_format_painter_on_a_readonly_document_is_a_noop(build: Any) -> None:
    editor = build(readonly=True)
    press_caret(editor)
    place_caret(editor, "p0", 2)
    editor._ribbon_ctl.items_by_id["home.clipboard.format-painter"].run()
    assert editor.painter_armed is False
    assert editor._painter_style is None


# --------------------------------------------------------------------------- #
# builders
# --------------------------------------------------------------------------- #

_SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
_CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
_PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def _cell(text: str, cid: str, pid: str) -> TableCell:
    """One single-run paragraph inside a table cell."""
    return TableCell(
        id=cid,
        blocks=(
            Paragraph(
                id=pid, revision=0, runs=(Run(text=text, style=_CHAR),), style=_PARA
            ),
        ),
    )


def _table_doc() -> Document:
    """A 2×2 table (``a b`` / ``c d``) under one plain paragraph."""
    table = TableBlock(
        id="t1",
        revision=0,
        rows=(
            TableRow(cells=(_cell("a", "c0", "q0"), _cell("b", "c1", "q1"))),
            TableRow(cells=(_cell("c", "c2", "q2"), _cell("d", "c3", "q3"))),
        ),
    )
    return Document(
        section=_SECTION,
        blocks=(
            Paragraph(
                id="p0", revision=0, runs=(Run(text="hello world", style=_CHAR),), style=_PARA
            ),
            table,
        ),
    )
