# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""A list bullet must never stroke a rope to the page origin.

Root cause (probe-verified): ``QPainterPaintSurface`` asked the path’s
``elementCount()`` whether it already had a subpath, but PySide6’s
``setFillRule`` on a fresh ``QPainterPath`` leaves a stray ``MoveTo(0, 0)``
behind, so ``arc()`` connected from the page origin and stroked the rope.
The fix tracks subpath creation with an explicit ``_path_started`` flag
(``solidwriting/ui/qt_canvas.py`` - ``QPainterPaintSurface._connect``).

Three seams, all real pixels off a ``QImage``:"""

from __future__ import annotations

import math
from dataclasses import replace

from e2e_helpers import CHAR, PARA, SECTION
from PySide6.QtGui import QColor, QImage

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.paint_style import BulletDisc, BulletRing, BulletShape, BulletSquare
from solidwriting.model.document import Document, Paragraph, ParaListRef, Run
from solidwriting.model.lists import (
    DEFAULT_BULLET_LIST_ID,
    DEFAULT_MULTILEVEL_LIST_ID,
    ListDefinition,
    bullet_list_definition,
    default_list_definition,
    multilevel_list_definition,
    number_list_definition,
)
from solidwriting.ui.qt_canvas import QPainterPaintSurface
from solidwriting.ui.renderer import PaintInputs, paint_bullet_shape, paint_page

#: The ray a rope would take: shape centre → the page's (0, 0).
_RAY_STEPS = (0.15, 0.3, 0.45, 0.6, 0.75, 0.9)


# --- helpers ----------------------------------------------------------------


def surface(
    width: int, height: int, *, fill: str | None = None
) -> tuple[QImage, QPainterPaintSurface]:
    """A ``width × height`` backing store (optionally opaque) + its adapter."""
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(QColor(fill) if fill is not None else QColor(0, 0, 0, 0))
    return image, QPainterPaintSurface(image)


def _off_the_ray(image: QImage, cx: float, cy: float, *, ink: str = "#ff0000") -> list[str]:
    """Every sampled point on the ray to the origin, as ``"x,y=alpha"``."""
    target = QColor(ink)
    leaks: list[str] = []
    for t in _RAY_STEPS:
        x, y = int(round(cx * t)), int(round(cy * t))
        got = image.pixelColor(x, y)
        if got.alpha() == 0:
            continue
        if abs(got.red() - target.red()) < 64 and abs(got.green() - target.green()) < 64:
            leaks.append(f"({x},{y}) alpha={got.alpha()}")
    return leaks


#: Every list style the Home tab's Bulleted / Numbered / Multilevel menus
#: offer  - ``(label, list_id, definition, level)``.
ALL_BULLET_STYLES: tuple[tuple[str, str, ListDefinition, int], ...] = (
    ("disc", DEFAULT_BULLET_LIST_ID, default_list_definition("bullet"), 0),
    ("ring", "bullets-circle", bullet_list_definition("bullets-circle", "\u25e6"), 0),
    ("square", "bullets-square", bullet_list_definition("bullets-square", "\u25aa"), 0),
    ("dash", "bullets-dash", bullet_list_definition("bullets-dash", "\u2013"), 0),
    ("arrow", "bullets-arrow", bullet_list_definition("bullets-arrow", "\u27a4"), 0),
    ("decimal", "numbers", number_list_definition("numbers", "decimal", "."), 0),
    ("decimal-paren", "numbers-paren", number_list_definition("numbers-paren", "decimal", ")"), 0),
    (
        "lower-letter",
        "numbers-lalpha",
        number_list_definition("numbers-lalpha", "lowerLetter", "."),
        0,
    ),
    (
        "upper-letter",
        "numbers-ualpha",
        number_list_definition("numbers-ualpha", "upperLetter", "."),
        0,
    ),
    (
        "lower-roman",
        "numbers-lroman",
        number_list_definition("numbers-lroman", "lowerRoman", "."),
        0,
    ),
    (
        "upper-roman",
        "numbers-uroman",
        number_list_definition("numbers-uroman", "upperRoman", "."),
        0,
    ),
    ("multilevel-1", DEFAULT_MULTILEVEL_LIST_ID, multilevel_list_definition(), 0),
    ("multilevel-2", DEFAULT_MULTILEVEL_LIST_ID, multilevel_list_definition(), 1),
)


def bullet_document() -> Document:
    """One paragraph per offered bullet/number style, all on one page."""
    lists: dict[str, ListDefinition] = {}
    blocks = []
    for i, (label, list_id, definition, level) in enumerate(ALL_BULLET_STYLES):
        lists.setdefault(definition.id, definition)
        blocks.append(
            Paragraph(
                id=f"p{i}",
                revision=0,
                runs=(Run(text=f"item {label}", style=CHAR),),
                style=replace(PARA, list=ParaListRef(list_id=list_id, level=level)),
            )
        )
    return Document(section=SECTION, blocks=tuple(blocks), lists=lists)


def paint_document(doc: Document) -> QImage:
    """Lay ``doc`` out and rasterize page 0 through the real 19-step pass."""
    tree = create_layout_engine().layout(doc)
    page = tree.pages[0]
    image = QImage(round(page.width_px), round(page.height_px), QImage.Format.Format_ARGB32)
    image.fill(QColor(0, 0, 0, 0))
    ctx = QPainterPaintSurface(image)
    paint_page(ctx, page, PaintInputs(scale=1.0))
    ctx.end()
    return image


# --- tests ------------------------------------------------------------------


def test_a_fresh_begin_path_arc_stroke_draws_no_rope_from_the_page_origin() -> None:
    """The raw adapter seam: a fresh path + ``arc`` must start AT the arc.

    PySide6's ``setFillRule`` on a fresh ``QPainterPath`` leaves a stray
    ``MoveTo(0, 0)``; the old ``elementCount()`` emptiness test believed it
    and connected from the page origin. Every point on the ray from the
    circle's centre to (0, 0) must stay transparent, while the ring itself
    must be inked.
    """
    image, ctx = surface(64, 64)
    ctx.begin_path()
    ctx.arc(32, 32, 20, 0, 6.283185307179586)
    ctx.stroke_style = "#ff0000"
    ctx.line_width = 2
    ctx.stroke()
    ctx.end()

    # The circle owns radius 20 ± 1 around (32, 32); anything inked further
    # out than 24 px from the centre can only be the rope from (0, 0).
    stray = [
        (x, y)
        for y in range(image.height())
        for x in range(image.width())
        if image.pixelColor(x, y).alpha() > 0 and math.hypot(x - 32, y - 32) > 24
    ]
    assert stray == [], f"stroke outside the circle: {stray[:8]}"
    # …and the early stretch of the ray to the origin is the part a rope
    # crosses before it could ever reach the circle.
    for t in (0.1, 0.15, 0.2, 0.25, 0.3):
        x, y = int(round((32 + 20) * t)), int(round(32 * t))
        assert image.pixelColor(x, y).alpha() == 0, f"rope ink at ({x},{y})"

    # the ring itself: left edge (12, 32) and top edge (32, 12), stroke 2px.
    assert image.pixelColor(12, 32).alpha() > 0, "the ring's left edge is missing"
    assert image.pixelColor(32, 12).alpha() > 0, "the ring's top edge is missing"


def test_paint_bullet_shape_leaves_the_origin_untouched_for_all_three_vector_bullets() -> None:
    """``paintBulletShape`` (renderer ) for disc, ring and square.

The ring is the shape the user saw break; the disc and square take the
    same path route (the square goes through ``fill_rect``), so all
    three are pinned on the same far-from-origin stage."""
    shapes: tuple[BulletShape, ...] = (
        BulletRing(kind="ring", cx=100.0, cy=100.0, r=6.0, line_width=1.6),
        BulletDisc(kind="disc", cx=100.0, cy=100.0, r=6.0),
        BulletSquare(kind="square", x=94.0, y=94.0, size=12.0),
    )
    for shape in shapes:
        image, ctx = surface(200, 200, fill="#ffffff")
        paint_bullet_shape(ctx, shape, "#ff0000")
        ctx.end()

        assert _off_the_ray(image, 100.0, 100.0) == [], f"{shape.kind} leaked ink toward (0,0)"
        inked = sum(
            1
            for y in range(88, 113)
            for x in range(88, 113)
            if image.pixelColor(x, y) != QColor("#ffffff")
        )
        assert inked > 4, f"{shape.kind} painted nothing at its own position ({inked} px)"


def test_every_list_bullet_style_paints_its_marker_without_a_line_to_the_page_origin() -> None:
    """All 13 offered bullet styles through the real ``paint_page`` pass.

    The user's "onlar için de test yap": every glyph the Bulleted / Numbered
    / Multilevel menus can produce (5 bullet glyphs, 6 number formats, the
    multilevel list at levels 1 and 2) is laid out and rasterized, then

    * the page's top-left corner - where the rope landed - must be pure page
      floor, and
    * every marker must actually paint its own ink in the hanging indent.
    """
    doc = bullet_document()
    image = paint_document(doc)
    floor = QColor("#ffffff")

    # 1) the rope's landing strip: x 0..40, y 0..50 sits inside the 96px
    #    margins, so nothing but the page floor may ever be there.
    off_floor = [
        (x, y)
        for y in range(0, 50)
        for x in range(0, 40)
        if image.pixelColor(x, y) != floor
    ]
    assert off_floor == [], f"stray ink in the page corner: {off_floor[:8]}"

    # 2) every marker painted something where its hanging indent is.
    tree = create_layout_engine().layout(doc)
    page = tree.pages[0]
    painted = 0
    for block in page.blocks:
        if block.marker is None or not block.lines:
            continue
        line = block.lines[0]
        baseline = block.y + line.y + line.ascent
        size = block.marker.style.font_size_px
        box = (
            (int(block.marker.x) - 2, int(block.marker.x + size)),
            (int(baseline - size), int(baseline) + 2),
        )
        inked = any(
            image.pixelColor(x, y) != floor
            for y in range(box[1][0], box[1][1])
            for x in range(box[0][0], box[0][1])
            if 0 <= x < image.width() and 0 <= y < image.height()
        )
        assert inked, f"marker {block.marker.text!r} of {block.block_id} painted no ink"
        painted += 1
    assert painted == len(ALL_BULLET_STYLES), f"{painted} markers painted, expected 13"
