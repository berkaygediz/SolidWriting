# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The first paragraph must behave exactly like later ones.

Three byte-identical paragraphs, the same Home > RTL gesture on ``p0``
and (as control) ``p1``, and every seam compared: model direction, ribbon
state, layout fragment x/level, caret x/y, raster ink extents and typing.

VERDICT: NOT REPRODUCIBLE. Flipping ``p0`` produces the same numbers as
flipping ``p1``, shifted only by the block’s own y. There is no
first-line asymmetry to fix. Evidence for the final report, not a fix."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest
from e2e_helpers import (
    build as build,  # the shared mount fixture (re-export)
)
from e2e_helpers import (
    doc_of,
    place_caret,
    press_caret,
    type_chars,
)
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from solidwriting.layout.engine import create_layout_engine
from solidwriting.ui.qt_canvas import QPainterPaintSurface
from solidwriting.ui.renderer import PaintInputs, paint_page

RTL_BUTTON = "home.paragraph.right-to-left-paragraph"
TEXT = "hello world sample"


# --- helpers ----------------------------------------------------------------


@dataclass(frozen=True)
class BlockSeams:
    """Everything the symptom could have hidden in, for one paragraph."""

    direction: str | None
    align: str | None
    frag_x: float
    frag_width: float
    level: int | None
    caret_x: float
    caret_y: float
    ink_left: int | None
    ink_right: int | None


def _flip(editor: Any, block_id: str) -> None:
    """The real gesture: Home ▸ RTL, with the caret in ``block_id``."""
    press_caret(editor)
    place_caret(editor, block_id, 0)
    editor.ribbon.button("home").click()
    QApplication.processEvents()
    editor._ribbon_ctl.items_by_id[RTL_BUTTON].widget.click()
    QApplication.processEvents()


def _rtl_node(editor: Any) -> Any:
    editor.ribbon.button("home").click()
    QApplication.processEvents()
    return editor._ribbon_ctl.items_by_id[RTL_BUTTON]


def _paint(editor: Any) -> QImage:
    """Rasterize the document's first page off-screen."""
    tree = create_layout_engine().layout(editor.runtime.doc)
    page = tree.pages[0]
    image = QImage(round(page.width_px), round(page.height_px), QImage.Format.Format_ARGB32)
    image.fill(QColor("#ffffff"))
    ctx = QPainterPaintSurface(image)
    paint_page(ctx, page, PaintInputs(scale=1.0))
    ctx.end()
    return image


def _ink_span(image: QImage, block: Any) -> tuple[int | None, int | None]:
    """Leftmost and rightmost non-floor pixel inside ``block``'s own band."""
    last = block.lines[-1]
    y0, y1 = int(block.y), int(block.y + last.y + last.height) + 1
    left, right = None, None
    for y in range(y0, min(y1, image.height())):
        for x in range(90, image.width() - 90):
            if image.pixelColor(x, y) != QColor("#ffffff"):
                left = x if left is None else min(left, x)
                break
        for x in range(image.width() - 91, 89, -1):
            if image.pixelColor(x, y) != QColor("#ffffff"):
                right = x if right is None else max(right, x)
                break
    return left, right


def _seams(editor: Any, index: int, image: QImage) -> BlockSeams:
    """Collect every seam for paragraph ``index`` (a fresh layout each time)."""
    block = editor.runtime.doc.blocks[index]
    tree = create_layout_engine().layout(editor.runtime.doc)
    placed = tree.pages[0].blocks[index]
    frag = placed.lines[0].fragments[0]
    place_caret(editor, f"p{index}", 0)
    QApplication.processEvents()
    caret = editor._caret_of(editor.runtime.selection.focus)
    assert caret is not None, "the caret left the document"
    left, right = _ink_span(image, placed)
    return BlockSeams(
        direction=block.style.direction,
        align=block.style.align,
        frag_x=round(frag.x, 1),
        frag_width=round(frag.width, 1),
        level=frag.level,
        caret_x=round(caret.x, 1),
        caret_y=round(caret.y, 1),
        ink_left=left,
        ink_right=right,
    )


def _strip_y(seams: BlockSeams) -> tuple:
    """The same seams with ``caret_y`` removed (paragraphs sit at y 96/116/…)."""
    data = seams.__dict__.copy()
    data.pop("caret_y")
    return tuple(sorted(data.items()))


# --- tests ------------------------------------------------------------------


def test_flipping_the_first_paragraph_to_rtl_behaves_exactly_like_the_second(
    build: Any,
) -> None:
    """First vs later paragraph: every seam of ``p0`` == the same flip on ``p1``.

    Two shells over the same three-paragraph document; the only difference is
    WHICH paragraph the RTL button is pressed with. The model, ribbon, layout,
    caret and raster seams must all come out equal (modulo each block's own
    y-offset), and the unflipped neighbour must stay LTR in both shells.
    """
    first = build(doc=doc_of(TEXT, TEXT, TEXT))
    _flip(first, "p0")
    first_img = _paint(first)
    p0 = _seams(first, 0, first_img)
    p1_untouched = _seams(first, 1, first_img)
    first.destroy()
    first.window.hide()

    control = build(doc=doc_of(TEXT, TEXT, TEXT))
    _flip(control, "p1")
    control_img = _paint(control)
    p1 = _seams(control, 1, control_img)
    p0_untouched = _seams(control, 0, control_img)
    control.destroy()
    control.window.hide()

    assert p0.direction == "rtl", p0
    assert p1.direction == "rtl", p1
    assert _strip_y(p0) == _strip_y(p1), (
        "the FIRST paragraph flips differently from the second",
        p0,
        p1,
    )
    # …and the flipped block is the one that MOVED (right-hand side of the
    # text column) while its neighbour stayed at the left edge.
    assert p0.frag_x > p0_untouched.frag_x, (p0.frag_x, p0_untouched.frag_x)
    assert p0.caret_x > p0_untouched.caret_x, (p0.caret_x, p0_untouched.caret_x)
    assert p0.ink_left is not None and p0.ink_left > 400, p0
    assert p1_untouched.ink_left is not None and p1_untouched.ink_left < 200, p1_untouched


def test_the_rtl_toggle_reads_the_first_paragraph_through_the_ribbon_like_any_other(
    build: Any,
) -> None:
    """``current_format`` + the button's ``active`` class follow ``p0``.

    The symptom could also have been a READ-side bug (the ribbon showing the
    first paragraph as LTR after the flip), so both shells assert the same
    state: direction ``rtl`` on the block, ``direction == "rtl"`` in the
    current format, and the ``active`` token on the RTL button while the caret
    sits in the flipped paragraph.
    """
    for target in ("p0", "p1"):
        editor = build(doc=doc_of(TEXT, TEXT, TEXT))
        _flip(editor, target)
        index = int(target[1])

        assert editor.runtime.doc.blocks[index].style.direction == "rtl", target
        assert editor.current_format().direction == "rtl", target
        node = _rtl_node(editor)
        active = node.widget.property("active") is True
        assert active, f"{target}: the RTL button did not light up (active={active!r})"

        # the caret back in the untouched neighbour reads LTR again
        other = "p1" if target == "p0" else "p0"
        place_caret(editor, other, 0)
        QApplication.processEvents()
        assert editor.current_format().direction != "rtl", target
        active = node.widget.property("active") is True
        assert not active, f"{target}: the neighbour lit the RTL button (active={active!r})"

        editor.destroy()
        editor.window.hide()


def test_typing_into_the_flipped_first_paragraph_matches_the_flipped_second(
    build: Any,
) -> None:
    """Typing parity: the caret lands where it should and the text sticks.

    Same shell, both paragraphs flipped: typing at offset 0 of ``p0`` must
    insert at exactly the same relative position (and leave ``direction``
    alone) as typing at offset 0 of ``p1`` - the "other lines work, mine
    doesn't" part of the report.
    """
    editor = build(doc=doc_of(TEXT, TEXT, TEXT))
    _flip(editor, "p0")
    _flip(editor, "p1")
    image = _paint(editor)

    before_p0 = _seams(editor, 0, image)
    before_p1 = _seams(editor, 1, image)

    place_caret(editor, "p0", 0)
    QApplication.processEvents()
    caret = editor._caret_of(editor.runtime.selection.focus)
    type_chars(editor, "A")
    after_first = editor.runtime.doc.blocks[0]

    place_caret(editor, "p1", 0)
    QApplication.processEvents()
    caret1 = editor._caret_of(editor.runtime.selection.focus)
    type_chars(editor, "B")
    after_second = editor.runtime.doc.blocks[1]

    assert after_first.runs[0].text == "A" + TEXT, after_first.runs[0].text
    assert after_second.runs[0].text == "B" + TEXT, after_second.runs[0].text
    assert after_first.style.direction == "rtl" and after_second.style.direction == "rtl"

    # the two carets sat at the SAME x (same relative position, same width)
    assert caret is not None and caret1 is not None
    assert round(caret.x, 1) == round(caret1.x, 1), (caret.x, caret1.x)
    # …and the pre-typing seam snapshots are identical apart from paragraph y
    assert _strip_y(before_p0) == _strip_y(before_p1), (before_p0, before_p1)
    editor.destroy()
    editor.window.hide()


def test_flipping_the_first_paragraph_leaves_the_other_paragraphs_alone(
    build: Any,
) -> None:
    """Isolation: only ``p0`` reverses; ``p1``/``p2`` keep their LTR seams."""
    editor = build(doc=doc_of(TEXT, TEXT, TEXT))
    _flip(editor, "p0")
    image = _paint(editor)

    flipped = _seams(editor, 0, image)
    for index in (1, 2):
        neighbour = _seams(editor, index, image)
        assert neighbour.direction is None, (index, neighbour)
        assert neighbour.frag_x == 0.0, (index, neighbour)
        # Float seam widths make the subtraction land on 96.00000000000003 -
        # compare with tolerance, not exact equality.
        assert neighbour.caret_x == pytest.approx(
            flipped.caret_x - flipped.frag_x
        ), (
            index,
            neighbour.caret_x,
        )
        assert neighbour.ink_left is not None and neighbour.ink_left < 200, neighbour

    assert flipped.direction == "rtl"
    assert flipped.frag_x > 0.0, flipped
    editor.destroy()
    editor.window.hide()
