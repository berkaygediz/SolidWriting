# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Real-life session extremes: large edits, pixels, zoom limits and teardown edges.

Covers a 10 000-character paste and unbroken word, a 500-paragraph chapter,
the first screenful's pixels, zoom clamps at 25% and 500%, RTL typing and
arrows, system-clipboard round trips, queued frames after teardown, and PNG
snapshot export. Keyboard bursts assert document, caret, undo and layout
correctness only; wall-clock budgets live in ``tools/perf_suite.py`` reports.

Harness: session ``qapp`` (tests/conftest.py); the clipboard test wraps itself
in ``e2e_helpers.clipboard_guard`` and asserts the restore.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

import pytest
from e2e_helpers import (
    build as build,  # the shared mount fixture (re-export; ruff-safe)
)
from e2e_helpers import (
    clipboard_guard,
    doc_of,
    image_has_color,
    image_stats,
    named_key,
    paint_ready,
    paragraph_texts,
    place_caret,
    press_caret,
    send,
    type_chars,
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from solidwriting.editor.commands import insert_text
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.main_window import ViewOptions

LIGHT_CANVAS = "#e8eaed"

_CTRL = Qt.KeyboardModifier.ControlModifier


def _layout_text(page: Any) -> str:
    """Concatenated fragment text on one laid-out page."""
    parts: list[str] = []
    for block in page.blocks:
        for line in getattr(block, "lines", ()):
            for fragment in getattr(line, "fragments", ()):
                parts.append(fragment.text)
    return "".join(parts)


def _assert_layout_in_sync(editor: Any, qapp: Any) -> None:
    """Pump one turn, flush paint and confirm layer boxes mirror the tree."""
    qapp.processEvents()
    editor.view.layer.flush()
    assert editor.tree.pages
    assert editor.view.layer.page_box_count() == len(editor.tree.pages)
    assert editor.view.layer.dirty_pages() == ()


def _undo_until(editor: Any, expected: list[str], limit: int) -> bool:
    """Undo until the paragraph texts match ``expected``, bounded by ``limit``."""
    for _ in range(limit):
        if paragraph_texts(editor) == expected:
            return True
        editor.runtime.undo()
    return paragraph_texts(editor) == expected


def _redo_until(editor: Any, expected: list[str], limit: int) -> bool:
    """Redo until the paragraph texts match ``expected``, bounded by ``limit``."""
    for _ in range(limit):
        if paragraph_texts(editor) == expected:
            return True
        editor.runtime.redo()
    return paragraph_texts(editor) == expected


def test_pasting_ten_thousand_characters_lands_in_one_edit(
    build: Any, qapp: Any
) -> None:
    """A 10 000-character paste dispatches once and lands complete with undo."""
    editor = build()
    press_caret(editor)
    place_caret(editor, "p0", 11)
    payload = "x" * 10_000

    editor.runtime.dispatch(insert_text(payload))

    assert paragraph_texts(editor) == ["hello world" + payload]
    assert len(editor.runtime.doc.blocks) == 1
    assert editor.runtime.selection.focus.offset == 11 + len(payload)
    assert editor.runtime.can_undo
    _assert_layout_in_sync(editor, qapp)
    assert _layout_text(editor.tree.pages[0]).startswith("hello world")

    assert _undo_until(editor, ["hello world"], 3)
    assert editor.runtime.selection.focus.offset == 11
    _assert_layout_in_sync(editor, qapp)


def test_a_five_hundred_paragraph_document_mounts_and_reports_its_pages(
    build: Any, qapp: Any
) -> None:
    """A chapter-length document: the mount must lay every page out and the
    status bar must agree with the layout, all inside a sane budget."""
    editor = build(
        doc=doc_of(
            *(
                f"paragraph number {i} of a long chapter with enough words to wrap"
                for i in range(500)
            )
        ),
        complete_layout=True,  # this test asserts the full sync layout's page/word count
    )
    qapp.processEvents()

    assert len(editor.tree.pages) >= 10, f"only {len(editor.tree.pages)} pages"
    assert editor.page_item.text() == f"Page 1 of {len(editor.tree.pages)}"
    # 500 paragraphs × 12 words each - the counter is real, not a paragraph count
    assert editor.word_item.text().startswith("6000 words · "), editor.word_item.text()

    # …and it is still editable at that size.
    press_caret(editor)
    place_caret(editor, "p0", 0)
    type_chars(editor, "start ")
    assert paragraph_texts(editor)[0].startswith("start paragraph number 0")


def test_the_first_screenful_of_a_real_document_has_real_pixels(
    build: Any, qapp: Any
) -> None:
    """Visual sanity on a live shell: a grabbed frame is not a flat fill.

    Three properties of an actually painted screen - more than a handful of
    colours, glyph-coloured pixels, the white paper and the canvas around it.
    """
    editor = build(
        doc=doc_of(
            "The quarterly report opens with a summary paragraph that a reader "
            "should be able to see rendered on the very first screenful.",
            "A second paragraph follows it so the page has body text, not just "
            "a headline, and the metrics below have something to count.",
        )
    )
    frame = paint_ready(editor, qapp)
    colors, dark_pixels = image_stats(frame)

    assert colors > 20, f"a flat {colors}-colour frame — nothing was painted"
    assert dark_pixels > 10, "no glyph pixels found on a page full of text"
    assert image_has_color(frame, "#ffffff"), "the white page box is missing"
    assert image_has_color(frame, LIGHT_CANVAS), "the canvas around it is missing"


def test_zoom_extremes_clamp_the_status_bar_to_25_and_500_percent(
    build: Any,
) -> None:
    """Both ends of the zoom window, and the labels a user reads back.

``set_zoom`` clamps to [0.25, 5.0]; the status bar shows the CLAMPED value,
    so a request for 1% still reads 25% instead of lying."""
    editor = build(view=ViewOptions(zoom=1.0))
    layer = editor.view.layer

    editor.set_zoom(3.5)  # a custom zoom → a one-off option in the select
    assert layer.get_zoom() == pytest.approx(3.5)
    assert editor.zoom_label.text() == "350%"

    editor.set_zoom(0.25)
    assert layer.get_zoom() == pytest.approx(0.25)
    assert editor.zoom_label.text() == "25%"

    editor.set_zoom(5.0)
    assert layer.get_zoom() == pytest.approx(5.0)
    assert editor.zoom_label.text() == "500%"

    editor.set_zoom(0.01)  # below the window
    assert layer.get_zoom() == pytest.approx(0.25)
    assert editor.zoom_label.text() == "25%"

    editor.set_zoom(50.0)  # above it
    assert layer.get_zoom() == pytest.approx(5.0)
    assert editor.zoom_label.text() == "500%"


def test_clicking_the_rtl_button_and_typing_hebrew_stays_right_to_left(
    build: Any,
) -> None:
    """The real RTL gesture: Home ▸ paragraph direction ▸ RTL, then type.

The button dispatches ``set_direction("rtl")`` (ribbon_commands.py ),
    which flags the paragraph WITHOUT touching its text - the Hebrew the user
    then types lands at the caret and the direction sticks."""
    editor = build()
    press_caret(editor)
    place_caret(editor, "p0", 11)
    before = paragraph_texts(editor)

    editor.ribbon.button("home").click()
    editor._ribbon_ctl.items_by_id[
        "home.paragraph.right-to-left-paragraph"
    ].widget.click()

    assert editor.runtime.doc.blocks[0].style.direction == "rtl"
    type_chars(editor, "שלום")
    assert paragraph_texts(editor) == [before[0] + "שלום"]
    assert editor.runtime.doc.blocks[0].style.direction == "rtl"


def test_ctrl_c_x_and_v_round_trip_through_the_system_clipboard(build: Any) -> None:
    """The clipboard round-trips through the system clipboard.

    The seam level is separately pinned by
    ``test_editor_frame.test_a_copied_fragment_round_trips_through_the_system_
    clipboard``. ``clipboard_guard`` restores whatever was on the clipboard
    before the test, and the assertion below proves it ran."""
    editor = build()
    with clipboard_guard() as clipboard:
        previous = clipboard.text()

        press_caret(editor)
        editor.set_selection(
            DocSelection(
                anchor=DocPosition(block_id="p0", offset=0),
                focus=DocPosition(block_id="p0", offset=5),
            )
        )

        # Ctrl+C - "hello" travels out, the document is untouched.
        send(editor, named_key(ord("C"), mods=_CTRL, vk=0x43, text="\x03"))
        assert clipboard.text() == "hello"
        assert paragraph_texts(editor) == ["hello world"]

        # Ctrl+X - the same payload, and the selection goes away.
        send(editor, named_key(ord("X"), mods=_CTRL, vk=0x58, text="\x18"))
        assert clipboard.text() == "hello"
        assert paragraph_texts(editor) == [" world"]

        # Ctrl+V - back in at the caret (the leading space survived the cut).
        send(editor, named_key(ord("V"), mods=_CTRL, vk=0x56, text="\x16"))
        assert paragraph_texts(editor) == ["hello world"]

    assert QApplication.clipboard().text() == previous, "the guard did not restore"


def test_a_frame_queued_after_teardown_is_answered_without_raising(
    build: Any, qapp: Any
) -> None:
    """A scroll or queued frame arriving after ``destroy()`` must not raise."""
    editor = build()
    editor.destroy()

    assert editor.view.layer.page_box_count() == 0, "the layer still has boxes"
    # the live scrollbar listeners, exactly as they are left after teardown
    editor.view.verticalScrollBar().valueChanged.emit(40)
    editor.view.horizontalScrollBar().valueChanged.emit(10)
    qapp.processEvents()

    assert editor._page_client_box(0) is None
    editor.refresh_ruler()  # pre-fix: IndexError out of the dead frame
    editor.refresh_vruler()
    qapp.processEvents()


def test_a_fifty_character_burst_lands_all_characters(
    build: Any, qapp: Any
) -> None:
    """Fifty real keystrokes land complete with valid caret, undo and layout."""
    editor = build()
    press_caret(editor)
    place_caret(editor, "p0", 11)
    burst = "The quick brown fox jumps over the lazy dog, twice!"
    expected = "hello world" + burst

    type_chars(editor, burst)

    assert paragraph_texts(editor) == [expected]
    selection = editor.runtime.selection
    assert selection.focus.block_id == "p0"
    assert selection.anchor.block_id == "p0"
    assert selection.focus.offset == 11 + len(burst)
    assert selection.anchor.offset == 11 + len(burst)
    assert editor.runtime.can_undo
    _assert_layout_in_sync(editor, qapp)
    assert _layout_text(editor.tree.pages[0]) == expected

    assert _undo_until(editor, ["hello world"], len(burst) + 2)
    assert editor.runtime.selection.focus.offset == 11
    assert editor.runtime.can_redo
    _assert_layout_in_sync(editor, qapp)
    assert _layout_text(editor.tree.pages[0]) == "hello world"

    assert _redo_until(editor, [expected], len(burst) + 2)
    assert editor.runtime.selection.focus.offset == 11 + len(burst)
    _assert_layout_in_sync(editor, qapp)
    assert _layout_text(editor.tree.pages[0]) == expected


def test_a_ten_thousand_character_unbroken_word_still_wraps_into_pages(
    build: Any, qapp: Any
) -> None:
    """One 10 000-character unbroken word wraps across pages without loss."""
    editor = build()
    press_caret(editor)
    place_caret(editor, "p0", 11)
    payload = "x" * 10_000

    editor.runtime.dispatch(insert_text(payload))

    expected = "hello world" + payload
    assert paragraph_texts(editor) == [expected]
    assert editor.runtime.selection.focus.offset == 11 + len(payload)
    assert editor.runtime.can_undo
    _assert_layout_in_sync(editor, qapp)
    pages = len(editor.tree.pages)
    assert pages >= 2, f"a 10 000-character word stayed on {pages} page(s)"
    assert all(page.blocks for page in editor.tree.pages)
    assert "".join(_layout_text(page) for page in editor.tree.pages) == expected

    assert _undo_until(editor, ["hello world"], 3)
    assert editor.runtime.selection.focus.offset == 11
    _assert_layout_in_sync(editor, qapp)
    assert len(editor.tree.pages) < pages


def test_typing_into_a_five_hundred_paragraph_chapter_lands_all_characters(
    build: Any, qapp: Any
) -> None:
    """Typing 17 characters into a 500-paragraph chapter stays complete and undoable."""
    editor = build(
        doc=doc_of(
            *(
                f"paragraph number {i} of a long chapter with enough words to wrap"
                for i in range(500)
            )
        )
    )
    qapp.processEvents()
    press_caret(editor)
    place_caret(editor, "p0", 0)
    initial = paragraph_texts(editor)
    assert len(initial) == 500
    burst = "Chapter opening: "
    expected = [burst + initial[0], *initial[1:]]

    type_chars(editor, burst)

    assert paragraph_texts(editor) == expected
    selection = editor.runtime.selection
    assert selection.focus.block_id == "p0"
    assert selection.focus.offset == len(burst)
    assert selection.anchor.offset == len(burst)
    assert editor.runtime.can_undo
    _assert_layout_in_sync(editor, qapp)
    assert len(editor.tree.pages) >= 10
    assert _layout_text(editor.tree.pages[0]).startswith(burst + initial[0])

    assert _undo_until(editor, initial, len(burst) + 2)
    assert editor.runtime.selection.focus.offset == 0
    assert editor.runtime.can_redo
    _assert_layout_in_sync(editor, qapp)
    assert _layout_text(editor.tree.pages[0]).startswith(initial[0])

    assert _redo_until(editor, expected, len(burst) + 2)
    assert editor.runtime.selection.focus.offset == len(burst)
    _assert_layout_in_sync(editor, qapp)
    assert _layout_text(editor.tree.pages[0]).startswith(burst + initial[0])


def test_scrolling_to_the_bottom_reports_the_last_page(build: Any, qapp: Any) -> None:
    """Scrolling to the bottom reports the last page."""
    editor = build(
        doc=doc_of(
            *(
                f"paragraph number {i} of a long chapter with enough words to wrap"
                for i in range(150)
            )
        )
    )
    editor.window.resize(1200, 800)
    editor.window.show()
    for _ in range(5):
        qapp.processEvents()

    pages = len(editor.tree.pages)
    assert pages >= 2, f"only {pages} pages"
    assert editor.page_item.text() == f"Page 1 of {pages}"

    bar = editor.view.verticalScrollBar()
    assert bar.maximum() > 0, "the document does not scroll"
    bar.setValue(bar.maximum())
    for _ in range(5):
        qapp.processEvents()
    assert editor.page_item.text() == f"Page {pages} of {pages}", (
        "the status bar did not follow the scroll",
        editor.page_item.text(),
    )


def test_arrow_keys_in_a_right_to_left_paragraph_keep_the_caret_at_the_end(
    build: Any,
) -> None:
    """Bidi arrows at session level: in an RTL-base paragraph the caret rests at
    the logical END (offset 15 after End), and Left - the VISUAL edge, which
    for this paragraph IS the logical end - stays put while Right steps back
    toward the start."""
    editor = build()
    press_caret(editor)
    place_caret(editor, "p0", 11)
    editor.ribbon.button("home").click()
    editor._ribbon_ctl.items_by_id[
        "home.paragraph.right-to-left-paragraph"
    ].widget.click()
    type_chars(editor, "שלום")

    assert paragraph_texts(editor) == ["hello worldשלום"]
    assert editor.runtime.selection.focus.offset == 15  # the logical end

    send(editor, named_key(int(Qt.Key.Key_Left)))
    assert editor.runtime.selection.focus.offset == 15, (
        "Left must not step off the visual edge"
    )
    send(editor, named_key(int(Qt.Key.Key_Right)))
    assert editor.runtime.selection.focus.offset == 14
    send(editor, named_key(int(Qt.Key.Key_End)))
    assert editor.runtime.selection.focus.offset == 15
    assert paragraph_texts(editor) == ["hello worldשלום"], "arrows edited the text"


def test_exporting_a_png_snapshot_writes_a_real_file_to_temp(
    build: Any, qapp: Any
) -> None:
    """A screenshot of the editor ("save this view as an image"): the grabbed
    frame must encode as a real PNG under ``%TEMP%`` - decodable, the same size
    as the grab, and clearly not a blank canvas. The file is removed again, so
    the suite never leaves anything behind.
    """
    editor = build(
        doc=doc_of("Export me: every glyph on this page must survive PNG encoding.")
    )
    frame = paint_ready(editor, qapp)
    colors, dark_pixels = image_stats(frame)
    assert colors > 10, f"a flat {colors}-colour frame was captured"
    assert dark_pixels > 10, "no glyph pixels to encode"

    out = Path(tempfile.gettempdir()) / f"solidwriting-e2e-{os.getpid()}.png"
    try:
        assert frame.save(str(out)), "the frame did not encode"
        assert out.exists() and out.stat().st_size > 1000, "the PNG came back tiny"
        reloaded = QImage(str(out))
        assert not reloaded.isNull(), "the saved PNG does not decode"
        assert (reloaded.width(), reloaded.height()) == (frame.width(), frame.height())
    finally:
        out.unlink(missing_ok=True)
