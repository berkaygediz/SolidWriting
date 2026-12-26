# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression: caret/selection drift - the caret lands past the text.

Real-session symptom: clicking mid-sentence and typing put the caret where the layout THOUGHT
the text ended, not where the painted glyphs ended - a growing gap to the right of the text as
you type.
"""

from __future__ import annotations

from typing import Any

import pytest
from e2e_helpers import build as build  # noqa: F401 - fixture re-export
from e2e_helpers import (
    doc_of,
    focus_at,
    named_key,
    place_caret,
    press_caret,
    send,
    type_chars,
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.formats.pdf.measure_context import PdfMeasureContext
from solidwriting.layout.clones import char_style_to_font
from solidwriting.layout.geometry import caret_rect, selection_rects
from solidwriting.layout.metrics import _measure_context, measure_text_width
from solidwriting.model.position import DocPosition
from solidwriting.ui.main_window import ViewOptions, mount_editor
from solidwriting.ui.qt_canvas import QPainterPaintSurface
from solidwriting.ui.surface_manager import has_open_surface

#: Long enough to expose a per-character metric divergence, short enough to
#: stay on one line of the 672 px content box.
SENTENCE = "The quick brown fox jumps over the lazy dog"
BASE_TEXT = "hello world"


def _line_font(editor: Any) -> str:
    """The font string the layout measured the first line with."""
    run = editor.runtime.doc.blocks[0].runs[0]
    return char_style_to_font(run.style)


def _painted_advance(text: str, font: str) -> float:
    """The width PAINT records for ``text``: ``fill_text`` stretches the run to
    the layout seam's width (``measure_text_width`` - ``QPainter`` only
    rasters), so the painted end is the seam number, not Qt's raw advance."""
    return measure_text_width(text, font)


# ---------------------------------------------------------------------------
# layout vs paint: one font engine
# ---------------------------------------------------------------------------


def test_layout_and_paint_measure_the_same_width_for_the_same_font(build: Any) -> None:
    """The seam and the adapter must agree to the float - the drift invariant.

    Pre-fix this compared ``u16_len x size x 0.5`` (shim) against real glyph
    advances: 856 px vs 559 px on a 107-char line. Now the adapter's
    ``measure_text`` reads the layout seam itself and ``fill_text`` stretches
    the raster to that same number, so the equality holds by construction.
    """
    editor = build(doc=doc_of(SENTENCE))
    font = _line_font(editor)
    layout_width = measure_text_width(SENTENCE, font)

    image = QImage(64, 64, QImage.Format.Format_ARGB32)
    image.fill(0)
    ctx = QPainterPaintSurface(image)
    ctx.font = font
    paint_width = ctx.measure_text(SENTENCE).width

    assert layout_width == pytest.approx(paint_width, abs=1e-9)
    # Guard the install itself: without it the seam is the deterministic shim.
    assert isinstance(_measure_context(), PdfMeasureContext)


def test_the_caret_sits_at_the_end_of_the_painted_text(build: Any) -> None:
    """Click, type, and the caret's x is the painted run's end (the reported case).

    ``focus`` is asserted at ``click offset + typed length`` (UTF-16) and its
    rendered x against ``block.x + QFontMetricsF advance`` of the whole line -
    the exact number ``fill_text`` draws the glyphs with. Pre-fix the layout
    side used the shim's number, ~300 px adrift at this length.
    """
    editor = build(doc=doc_of(BASE_TEXT))
    focus_at(editor, "p0", u16_len(BASE_TEXT))  # click, then pin to the end
    type_chars(editor, SENTENCE)

    sel = editor.runtime.selection
    assert sel is not None
    # Selection end == typed length (the delivered assertion), UTF-16 units.
    assert sel.focus == DocPosition(block_id="p0", offset=u16_len(BASE_TEXT + SENTENCE))

    caret = caret_rect(editor.tree, sel.focus, None)
    assert caret is not None
    placed = editor.tree.pages[0].blocks[0]
    assert placed.block_id == "p0"
    painted_end = placed.x + _painted_advance(BASE_TEXT + SENTENCE, _line_font(editor))
    assert caret.x == pytest.approx(painted_end, abs=0.5), (
        f"caret x {caret.x} drifted from the painted end {painted_end}"
    )


def test_a_shift_end_after_typing_ends_the_selection_at_the_typed_length(
    build: Any,
) -> None:
    """Shift+End after typing ends the selection exactly at the typed length -
    hit-testing (same cluster advances) must not stop short of the text."""
    editor = build(doc=doc_of(BASE_TEXT))
    focus_at(editor, "p0", u16_len(BASE_TEXT))
    type_chars(editor, SENTENCE)
    send(editor, named_key(int(Qt.Key.Key_End), mods=Qt.KeyboardModifier.ShiftModifier))

    sel = editor.runtime.selection
    assert sel is not None
    assert sel.anchor.block_id == "p0"
    assert sel.focus == DocPosition(block_id="p0", offset=u16_len(BASE_TEXT + SENTENCE))


def test_a_click_mid_paragraph_then_type_keeps_the_caret_on_the_glyphs(
    build: Any,
) -> None:
    """The delivered click-mid-paragraph case: click inside a word, type three
    characters, and the caret sits exactly after them - against the painted
    advance of the text up to that offset, not the shim's guess."""
    editor = build(doc=doc_of(SENTENCE))
    press_caret(editor)  # the focus precondition
    place_caret(editor, "p0", 6)
    type_chars(editor, "XX ")

    sel = editor.runtime.selection
    assert sel is not None
    assert sel.focus == DocPosition(block_id="p0", offset=9)

    caret = caret_rect(editor.tree, sel.focus, None)
    assert caret is not None
    placed = editor.tree.pages[0].blocks[0]
    expected_text = SENTENCE[:6] + "XX " + SENTENCE[6:]  # in-place insert
    typed_prefix = expected_text[:9]  # "The quXX " - what the caret follows
    painted = placed.x + _painted_advance(typed_prefix, _line_font(editor))
    assert caret.x == pytest.approx(painted, abs=0.5), (
        f"caret x {caret.x} drifted from the painted prefix end {painted}"
    )


# ---------------------------------------------------------------------------
# The selection end pixel covers the last painted glyph
# ---------------------------------------------------------------------------


#: Wide capitals: Georgia paints ``M`` at ~14 px/char while the pre-fix
#: deterministic shim measured exactly ``16 x 0.5 == 8`` - the one shape where a
#: shim-measured selection end visibly FAILS to cover the last glyph (narrow
#: text overshoots instead, which still "covers").
WIDE_LINE = "M" * 30


def test_the_selection_end_pixel_covers_the_last_painted_glyph(build: Any) -> None:
    """The selection highlight's right edge reaches the painted glyph end.

    Shift+End selects the whole wide-capital line; the one selection rect's ``x + width`` must
    sit at ``block.x + QFontMetricsF.horizontalAdvance`` - the exact pixel ``fill_text`` draws
    the final ``M`` to - so the highlight covers the last glyph and stops there. Pre-fix the
    cluster advances (``solidwriting.layout.geometry._clusters_of``) came from the
    deterministic shim (8 px/char): the rect ended ~240 px in, ~180 px short of the painted
    ``M`` run, leaving the tail of the selection un-highlighted.
    """
    editor = build(doc=doc_of(WIDE_LINE))
    focus_at(editor, "p0", 0)
    send(editor, named_key(int(Qt.Key.Key_End), mods=Qt.KeyboardModifier.ShiftModifier))

    sel = editor.runtime.selection
    assert sel is not None
    assert sel.anchor == DocPosition(block_id="p0", offset=0)
    assert sel.focus == DocPosition(block_id="p0", offset=u16_len(WIDE_LINE))

    rects = selection_rects(editor.tree, sel, None)
    assert len(rects) == 1, "one line, one highlight rect"
    placed = editor.tree.pages[0].blocks[0]
    assert placed.block_id == "p0"
    painted_end = placed.x + _painted_advance(WIDE_LINE, _line_font(editor))
    right = rects[0].x + rects[0].width
    assert right >= painted_end - 0.5, (
        f"the selection ends at {right}, SHORT of the painted glyph end "
        f"{painted_end} — the last glyph is not covered"
    )
    assert right == pytest.approx(painted_end, abs=0.5), (
        f"selection end pixel {right} drifted from the painted end {painted_end}"
    )


# ---------------------------------------------------------------------------
# lifecycle: the context is mount-scoped
# ---------------------------------------------------------------------------


def test_the_pdf_measure_context_is_seated_for_the_life_of_a_mount() -> None:
    """Seated before the first layout, restored to the shim on destroy.

    The direct ``mount_editor`` (not the ``build`` fixture) makes the
    before/after observable inside one test; the mount pins the font-backed
    ``PdfMeasureContext`` (OOXML-parity widths) and destroy restores the
    deterministic shim, asserted with its own fingerprint, ``2 units x 16px x
    0.5 == 16``.
    """
    editor = mount_editor(doc_of("x"), view=ViewOptions(zoom=1.0))
    try:
        assert isinstance(_measure_context(), PdfMeasureContext)
    finally:
        editor.destroy()
        editor.window.hide()
    assert not isinstance(_measure_context(), PdfMeasureContext)
    assert measure_text_width("ab", "16px sans-serif") == 16.0
    assert not has_open_surface(), "a test leaked an open managed surface"
