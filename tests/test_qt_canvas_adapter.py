# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for ``solidwriting.ui.qt_canvas`` - the QPainter ``PaintSurface`` adapter.

Every raster assertion reads real pixels off a ``QImage`` (the offscreen
platform + ``QT_QPA_FONTDIR`` come from ``tests/conftest.py``), so they also pin
the two Qt quirks the adapter papers over: fractional canvas font sizes and
pen-width dash units."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QImage

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.layout_tree import LayoutTree
from solidwriting.model.persist_serialize import deserialize_document, from_json
from solidwriting.ui.qt_canvas import QPainterPaintSurface, QtPaintImage, parse_canvas_font, qcolor
from solidwriting.ui.renderer import PaintInputs, paint_page

FIXTURE_DIR = Path(__file__).resolve().parents[1] / "tools" / "fixtures" / "layout"


# --- helpers ----------------------------------------------------------------


def surface(width: int = 64, height: int = 64) -> tuple[QImage, QPainterPaintSurface]:
    """A transparent ``width × height`` backing store + its adapter."""
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(QColor(0, 0, 0, 0))
    return image, QPainterPaintSurface(image)


def ink_bbox(image: QImage) -> tuple[int, int, int, int]:
    """``(top, bottom, left, right)`` of the non-transparent pixels."""
    rows: list[int] = []
    cols: list[int] = []
    for y in range(image.height()):
        for x in range(image.width()):
            if image.pixelColor(x, y).alpha() > 0:
                rows.append(y)
                cols.append(x)
    assert rows, "expected at least one inked pixel"
    return min(rows), max(rows), min(cols), max(cols)


def load_tree(fixture: str) -> LayoutTree:
    """Lay out one shared layout fixture through the fixture path."""
    snap = from_json(json.loads((FIXTURE_DIR / f"{fixture}.json").read_text(encoding="utf-8")))
    return create_layout_engine().layout(deserialize_document(snap))


class _RecordingPainter:
    """A stand-in painter that records the state setters a real ``QPainter`` hides.

    The adapter keeps the blend mode and opacity itself and pushes them onto Qt
    only when they change; a real painter cannot report how often that happened.
    """

    def __init__(self) -> None:
        self.sets: list[tuple[str, object]] = []

    def isActive(self) -> bool:  # noqa: N802 - QPainter's spelling
        return False

    def setCompositionMode(self, mode: object) -> None:  # noqa: N802
        self.sets.append(("mode", mode))

    def setOpacity(self, alpha: float) -> None:  # noqa: N802
        self.sets.append(("opacity", alpha))

    def save(self) -> None:
        self.sets.append(("save", None))

    def restore(self) -> None:
        self.sets.append(("restore", None))


def recording_surface() -> tuple[QPainterPaintSurface, _RecordingPainter]:
    """A surface whose painter is the recorder (the real painter is released)."""
    _image, ctx = surface()
    ctx.end()
    recorder = _RecordingPainter()
    ctx._painter = recorder  # type: ignore[assignment]
    return ctx, recorder


def setter_names(recorder: _RecordingPainter) -> list[str]:
    """The recorded call names, in order."""
    return [name for name, _ in recorder.sets]


# --- colors -----------------------------------------------------------------


def test_qcolor_parses_every_form_paint_uses() -> None:
    assert qcolor("#fff").getRgb() == (255, 255, 255, 255)
    assert qcolor("#112233").getRgb() == (0x11, 0x22, 0x33, 255)
    # The stored colour is RRGGBBAA; Qt would read 8 digits as AARRGGBB.
    assert qcolor("#11223344").getRgb() == (0x11, 0x22, 0x33, 0x44)
    assert qcolor("rgb(64, 64, 64)").getRgb() == (64, 64, 64, 255)
    assert qcolor("rgba(255, 255, 255, 0.5)").getRgb() == (255, 255, 255, 128)
    assert qcolor("rgba(60,64,67,0.85)").getRgb() == (60, 64, 67, 217)
    assert qcolor("white").getRgb() == (255, 255, 255, 255)
    assert qcolor("transparent").alpha() == 0
    assert qcolor("rgb(50% 50% 50% / 50%)").getRgb() == (128, 128, 128, 128)


def test_qcolor_rejects_what_qt_misreads() -> None:
    with pytest.raises(ValueError, match="unsupported colour"):
        qcolor("chartreuse-ish")
    with pytest.raises(ValueError, match="unsupported colour"):
        qcolor("#12345")


# --- font parsing ------------------------------------------------------------


def test_parse_canvas_font_variants() -> None:
    italic = parse_canvas_font("italic 700 16.4px Carlito")
    assert (italic.style, italic.weight, italic.px, italic.families) == (
        "italic",
        700,
        16.4,
        ("Carlito",),
    )
    mono = parse_canvas_font("10px 'Cascadia Code', Consolas, monospace")
    assert mono.weight == 400
    assert mono.px == 10
    assert mono.families == ("Cascadia Code", "Consolas", "monospace")
    plain = parse_canvas_font("12px sans-serif")
    assert (plain.style, plain.weight, plain.px) == ("normal", 400, 12)
    keywords = parse_canvas_font("bold italic 20px x")
    assert (keywords.style, keywords.weight) == ("italic", 700)


def test_measure_text_applies_the_fractional_factor() -> None:
    """Qt rounds 16.4px → 16; the adapter scales by 16.4/16 to stay exact."""
    _, ctx = surface()
    ctx.font = "16px Arial"
    base = ctx.measure_text("Hamburgefonstiv").width
    ctx.font = "16.4px Arial"
    scaled = ctx.measure_text("Hamburgefonstiv").width
    ctx.end()
    assert base > 0
    assert scaled == pytest.approx(base * (16.4 / 16), rel=1e-6)


def test_measure_text_follows_word_spacing() -> None:
    _, ctx = surface()
    ctx.font = "16px Arial"
    tight = ctx.measure_text("two words").width
    ctx.word_spacing = "8px"
    loose = ctx.measure_text("two words").width
    ctx.end()
    assert loose == pytest.approx(tight + 8, abs=0.01)


def test_the_surface_keeps_each_font_string_resolved() -> None:
    """A page cycles through a few dozen font strings; each resolves once."""
    _, ctx = surface()
    ctx.font = "400 13.33px Arial"
    first, _ = ctx._current_font()
    ctx.font = "700 13.33px Arial"
    bold, _ = ctx._current_font()
    ctx.font = "400 13.33px Arial"
    again, _ = ctx._current_font()
    ctx.end()
    assert again is first
    assert bold is not first


# --- fills, blends, alpha ----------------------------------------------------


def test_fill_rect_uses_document_coordinates() -> None:
    image, ctx = surface()
    ctx.fill_style = "#ff0000"
    ctx.fill_rect(10, 10, 20, 20)
    ctx.end()
    assert image.pixelColor(15, 15) == QColor("#ff0000")
    assert image.pixelColor(9, 15).alpha() == 0
    assert image.pixelColor(29, 15) == QColor("#ff0000")  # fill_rect covers [x, x+w)
    assert image.pixelColor(31, 15).alpha() == 0


def test_fill_rect_normalizes_negative_extents() -> None:
    image, ctx = surface()
    ctx.fill_style = "#00ff00"
    ctx.fill_rect(30, 30, -20, -20)
    ctx.end()
    assert image.pixelColor(15, 15) == QColor("#00ff00")
    assert image.pixelColor(31, 31).alpha() == 0


def test_difference_blend_matches_the_selection_band() -> None:
    """``rgba(64,64,64,.5)`` in difference over white → 223 (WHATWG + Qt)."""
    image, ctx = surface()
    ctx.fill_style = "#ffffff"
    ctx.fill_rect(0, 0, 64, 64)
    ctx.composite_mode = "difference"
    ctx.global_alpha = 0.5
    ctx.fill_style = "rgb(64, 64, 64)"
    ctx.fill_rect(0, 0, 64, 64)
    ctx.end()
    assert image.pixelColor(32, 32).getRgb() == (223, 223, 223, 255)


def test_global_alpha_multiplies_the_source() -> None:
    image, ctx = surface()
    ctx.fill_style = "#ffffff"
    ctx.fill_rect(0, 0, 64, 64)
    ctx.global_alpha = 0.5
    ctx.fill_style = "#000000"
    ctx.fill_rect(0, 0, 64, 64)
    ctx.end()
    assert image.pixelColor(32, 32).red() in (127, 128)


def test_clear_rect_erases_to_transparent() -> None:
    image, ctx = surface()
    ctx.fill_style = "#ffffff"
    ctx.fill_rect(0, 0, 64, 64)
    ctx.clear_rect(16, 16, 16, 16)
    ctx.end()
    assert image.pixelColor(24, 24).alpha() == 0
    assert image.pixelColor(4, 4).alpha() == 255


def test_unknown_blend_warns_once_and_falls_back() -> None:
    """Qt has no HSL blend modes - the paint surface's ``hue`` degrades with a warning."""
    image, ctx = surface()
    with pytest.warns(RuntimeWarning, match="composite_mode"):
        ctx.composite_mode = "hue"
        ctx.fill_style = "#ff0000"
        ctx.fill_rect(0, 0, 4, 4)
    ctx.end()
    assert image.pixelColor(1, 1) == QColor("#ff0000")


def test_a_repeat_blend_and_alpha_leaves_the_painter_setters_alone() -> None:
    """One page repeats source-over at full opacity on nearly every draw."""
    ctx, recorder = recording_surface()
    ctx._sync()
    ctx._sync()
    assert setter_names(recorder) == ["mode", "opacity"]

    ctx.global_alpha = 0.25
    ctx._sync()
    assert setter_names(recorder) == ["mode", "opacity", "mode", "opacity"]


def test_save_restore_brings_the_tracked_blend_pair_back_in_step() -> None:
    """Qt restores blend and opacity itself, so the tracked pair has to follow."""
    ctx, recorder = recording_surface()
    ctx._sync()
    ctx.save()
    ctx.global_alpha = 0.25
    ctx._sync()
    ctx.restore()
    ctx._sync()
    assert setter_names(recorder) == [
        "mode",
        "opacity",
        "save",
        "mode",
        "opacity",
        "restore",
    ]


# --- save / restore ----------------------------------------------------------

def test_save_restore_round_trips_styles_and_transform() -> None:
    image, ctx = surface()
    ctx.fill_style = "#ff0000"
    ctx.save()
    ctx.fill_style = "#0000ff"
    ctx.translate(20, 20)
    ctx.fill_rect(0, 0, 4, 4)
    ctx.restore()
    assert ctx.fill_style == "#ff0000"
    ctx.fill_rect(0, 0, 4, 4)
    ctx.end()
    assert image.pixelColor(22, 22) == QColor("#0000ff")
    assert image.pixelColor(2, 2) == QColor("#ff0000")


def test_restore_without_save_is_a_no_op() -> None:
    _, ctx = surface()
    ctx.fill_style = "#ff0000"
    ctx.restore()
    ctx.restore()
    assert ctx.fill_style == "#ff0000"
    ctx.end()


def test_set_transform_is_absolute() -> None:
    image, ctx = surface()
    ctx.set_transform(2, 0, 0, 2, 0, 0)
    ctx.fill_style = "#ff0000"
    ctx.fill_rect(0, 0, 4, 4)  # → device 0…8
    ctx.set_transform(1, 0, 0, 1, 0, 0)
    ctx.fill_rect(20, 20, 4, 4)
    ctx.end()
    assert image.pixelColor(7, 7) == QColor("#ff0000")
    assert image.pixelColor(8, 8).alpha() == 0
    assert image.pixelColor(22, 22) == QColor("#ff0000")


def test_rotate_follows_canvas_direction() -> None:
    """``rotate(π/2)`` maps (10, 0) → (0, 10) - down, not up."""
    image, ctx = surface()
    ctx.translate(32, 32)
    ctx.rotate(math.pi / 2)
    ctx.fill_style = "#ff0000"
    ctx.fill_rect(0, 0, 10, 4)  # a bar off +x → lands on +y (x 28…32, y 32…42)
    ctx.end()
    assert image.pixelColor(30, 40) == QColor("#ff0000")
    assert image.pixelColor(34, 30).alpha() == 0  # the −π/2 landing spot


# --- paths -------------------------------------------------------------------


def test_arc_fills_a_circle() -> None:
    image, ctx = surface()
    ctx.begin_path()
    ctx.arc(32, 32, 20, 0, math.pi * 2)
    ctx.fill_style = "#ff0000"
    ctx.fill()
    ctx.end()
    assert image.pixelColor(32, 32) == QColor("#ff0000")
    assert image.pixelColor(32, 13) == QColor("#ff0000")  # 19px up → inside r=20
    assert image.pixelColor(32, 11).alpha() == 0  # 21px up → outside


def test_round_rect_leaves_the_corner_outside() -> None:
    image, ctx = surface(40, 40)
    ctx.begin_path()
    ctx.round_rect(0, 0, 40, 40, [10, 10, 0, 0])
    ctx.fill_style = "#ff0000"
    ctx.fill()
    ctx.end()
    assert image.pixelColor(0, 0).alpha() == 0  # rounded top-left
    assert image.pixelColor(39, 0).alpha() == 0  # rounded top-right
    assert image.pixelColor(0, 39) == QColor("#ff0000")  # square bottom-left
    assert image.pixelColor(20, 20) == QColor("#ff0000")


def test_round_rect_scalar_radius_hits_every_corner() -> None:
    image, ctx = surface(40, 40)
    ctx.begin_path()
    ctx.round_rect(0, 0, 40, 40, 6)
    ctx.fill_style = "#ff0000"
    ctx.fill()
    ctx.end()
    for corner in ((0, 0), (39, 0), (0, 39), (39, 39)):
        assert image.pixelColor(*corner).alpha() == 0
    assert image.pixelColor(20, 20) == QColor("#ff0000")


def test_arc_to_rounds_the_shape_preset_corner() -> None:
    """``arc_to`` rounds the shape's preset corner."""
    image, ctx = surface(60, 60)
    x, y, w, h, r = 10, 10, 40, 40, 8
    ctx.begin_path()
    ctx.move_to(x + r, y)
    ctx.arc_to(x + w, y, x + w, y + h, r)
    ctx.arc_to(x + w, y + h, x, y + h, r)
    ctx.arc_to(x, y + h, x, y, r)
    ctx.arc_to(x, y, x + w, y, r)
    ctx.close_path()
    ctx.fill_style = "#ff0000"
    ctx.fill()
    ctx.end()
    assert image.pixelColor(30, 30) == QColor("#ff0000")
    assert image.pixelColor(10, 10).alpha() == 0  # the rounded corner
    assert image.pixelColor(10, 30) == QColor("#ff0000")  # straight left edge
    assert image.pixelColor(8, 30).alpha() == 0  # outside the shape


def test_ellipse_is_a_full_round_shape() -> None:
    image, ctx = surface(60, 60)
    ctx.begin_path()
    ctx.ellipse(30, 30, 25, 15, 0, 0, math.pi * 2)
    ctx.fill_style = "#ff0000"
    ctx.fill()
    ctx.end()
    assert image.pixelColor(30, 30) == QColor("#ff0000")
    assert image.pixelColor(30, 42) == QColor("#ff0000")  # 12px down → inside ry=15
    assert image.pixelColor(30, 14).alpha() == 0  # 16px up → outside
    assert image.pixelColor(4, 30).alpha() == 0  # 26px left → outside rx=25


def test_bezier_curve_and_close_path() -> None:
    image, ctx = surface(40, 40)
    ctx.begin_path()
    ctx.move_to(0, 20)
    ctx.bezier_curve_to(10, 0, 30, 0, 40, 20)
    ctx.line_to(40, 40)
    ctx.line_to(0, 40)
    ctx.close_path()
    ctx.fill_style = "#ff0000"
    ctx.fill()
    ctx.end()
    assert image.pixelColor(20, 35) == QColor("#ff0000")
    assert image.pixelColor(20, 1).alpha() == 0  # the curve peaks at y≈5 mid-span


def test_fill_uses_winding_not_even_odd() -> None:
    """Two nested rects must cancel only with the even-odd rule (canvas: nonzero)."""
    image, ctx = surface(40, 40)
    ctx.begin_path()
    ctx.rect(4, 4, 32, 32)
    ctx.rect(12, 12, 16, 16)
    ctx.fill_style = "#ff0000"
    ctx.fill()
    ctx.end()
    assert image.pixelColor(20, 20) == QColor("#ff0000")


def test_rect_negative_extents_are_normalized() -> None:
    image, ctx = surface(40, 40)
    ctx.begin_path()
    ctx.rect(32, 32, -24, -24)
    ctx.fill_style = "#ff0000"
    ctx.fill()
    ctx.end()
    assert image.pixelColor(20, 20) == QColor("#ff0000")
    assert image.pixelColor(33, 33).alpha() == 0


# --- strokes -----------------------------------------------------------------


def test_stroke_rect_outlines_the_box() -> None:
    image, ctx = surface(40, 40)
    ctx.stroke_style = "#ff0000"
    ctx.line_width = 2
    ctx.stroke_rect(10, 10, 20, 20)
    ctx.end()
    assert image.pixelColor(10, 20) == QColor("#ff0000")
    assert image.pixelColor(20, 20).alpha() == 0  # interior untouched


def test_set_line_dash_is_in_pen_width_units() -> None:
    """Set line dash is in pen width units."""
    image, ctx = surface(60, 20)
    ctx.begin_path()
    ctx.move_to(0, 10)
    ctx.line_to(56, 10)
    ctx.stroke_style = "#ff0000"
    ctx.line_width = 2
    ctx.set_line_dash([6, 6])
    ctx.stroke()
    ctx.end()
    assert image.pixelColor(2, 10).red() > 200  # dash: 0…6
    assert image.pixelColor(9, 10).alpha() == 0  # gap: 6…12
    assert image.pixelColor(14, 10).red() > 200  # dash: 12…18


def test_odd_dash_arrays_are_doubled_like_the_canvas() -> None:
    image, ctx = surface(60, 20)
    ctx.begin_path()
    ctx.move_to(0, 10)
    ctx.line_to(56, 10)
    ctx.stroke_style = "#ff0000"
    ctx.line_width = 2
    ctx.set_line_dash([6])  # canvas repeats it → [6, 6]
    ctx.stroke()
    ctx.end()
    assert image.pixelColor(2, 10).red() > 200
    assert image.pixelColor(9, 10).alpha() == 0


def test_line_cap_square_extends_past_the_endpoints() -> None:
    image, ctx = surface(40, 20)
    ctx.begin_path()
    ctx.move_to(10, 10)
    ctx.line_to(30, 10)
    ctx.line_width = 6
    ctx.line_cap = "square"
    ctx.stroke_style = "#ff0000"
    ctx.stroke()
    ctx.end()
    assert image.pixelColor(7, 10).red() > 200  # 3px of cap before x=10
    assert image.pixelColor(4, 10).alpha() == 0


# --- clip --------------------------------------------------------------------


def test_clip_is_in_document_coordinates_under_a_transform() -> None:
    image, ctx = surface(80, 80)
    ctx.set_transform(2, 0, 0, 2, 0, 0)
    ctx.begin_path()
    ctx.rect(10, 10, 20, 20)
    ctx.clip()  # → device 20…60 on both axes
    ctx.fill_style = "#ff0000"
    ctx.fill_rect(0, 0, 40, 40)
    ctx.end()
    assert image.pixelColor(40, 40) == QColor("#ff0000")  # doc (20,20)
    assert image.pixelColor(10, 40).alpha() == 0  # device x=10 < clip
    assert image.pixelColor(62, 40).alpha() == 0  # device x=62 > clip


# --- text --------------------------------------------------------------------


def test_fill_text_puts_the_baseline_on_y() -> None:
    image, ctx = surface(120, 60)
    ctx.font = "20px Arial"
    ctx.fill_style = "#000000"
    ctx.fill_text("H", 10, 40)
    ctx.end()
    top, bottom, left, right = ink_bbox(image)
    assert 0 <= 40 - bottom <= 2  # "H" rests on the baseline
    assert 10 <= top < 40
    assert left >= 10
    assert right < 40


def test_fill_text_respects_text_align_center() -> None:
    image, ctx = surface(120, 60)
    ctx.font = "20px Arial"
    ctx.text_align = "center"
    ctx.fill_style = "#000000"
    ctx.fill_text("MMMM", 60, 40)
    ctx.end()
    _, _, left, right = ink_bbox(image)
    assert abs((left + right) / 2 - 60) <= 2


def test_fill_text_respects_text_align_right() -> None:
    image, ctx = surface(120, 60)
    ctx.font = "20px Arial"
    ctx.text_align = "right"
    ctx.fill_style = "#000000"
    ctx.fill_text("MMMM", 60, 40)
    ctx.end()
    _, _, _left, right = ink_bbox(image)
    assert 0 <= 60 - right <= 3


def test_fill_text_start_align_flips_under_rtl() -> None:
    image, ctx = surface(120, 60)
    ctx.font = "20px Arial"
    ctx.text_align = "start"
    ctx.direction = "rtl"
    ctx.fill_style = "#000000"
    ctx.fill_text("MMMM", 60, 40)
    ctx.end()
    _, _, _left, right = ink_bbox(image)
    assert 0 <= 60 - right <= 3  # "start" in RTL anchors the right edge


def test_fill_text_top_baseline_sits_below_the_anchor() -> None:
    image, ctx = surface(120, 60)
    ctx.font = "20px Arial"
    ctx.text_baseline = "top"
    ctx.fill_style = "#000000"
    ctx.fill_text("H", 10, 10)
    ctx.end()
    top, bottom, _left, _right = ink_bbox(image)
    assert top >= 10
    assert bottom <= 34  # ascent (~18px at a 20px size) keeps the glyph under y=10


def test_fill_text_max_width_shrinks_but_never_grows() -> None:
    image, ctx = surface(160, 60)
    ctx.font = "20px Arial"
    ctx.fill_style = "#000000"
    ctx.fill_text("MMMMMMMM", 4, 40, 40)  # compressed into 40px
    ctx.end()
    _, _, _left, right = ink_bbox(image)
    assert right <= 46

    image2, ctx2 = surface(160, 60)
    ctx2.font = "20px Arial"
    ctx2.fill_style = "#000000"
    ctx2.fill_text("MMMMMMMM", 4, 40, 400)  # 400 > natural → untouched
    ctx2.end()
    _, _, _l2, right2 = ink_bbox(image2)
    assert right2 > 60


def test_fill_text_uses_the_fractional_font_size() -> None:
    """16.4px must draw wider than 16px even though Qt only has integer sizes."""
    small, ctx = surface(200, 60)
    ctx.font = "16px Arial"
    ctx.fill_style = "#000000"
    ctx.fill_text("Hamburgefonstiv", 4, 40)
    ctx.end()
    big, ctx2 = surface(200, 60)
    ctx2.font = "16.4px Arial"
    ctx2.fill_style = "#000000"
    ctx2.fill_text("Hamburgefonstiv", 4, 40)
    ctx2.end()
    assert ink_bbox(big)[3] > ink_bbox(small)[3]


# --- images ------------------------------------------------------------------


def quad_image() -> QImage:
    """A 4×4 bitmap with four unmistakable quadrants."""
    image = QImage(4, 4, QImage.Format.Format_ARGB32)
    for y in range(4):
        for x in range(4):
            if x < 2 and y < 2:
                color = QColor("#ff0000")
            elif x >= 2 and y < 2:
                color = QColor("#00ff00")
            elif x < 2:
                color = QColor("#0000ff")
            else:
                color = QColor("#ffffff")
            image.setPixelColor(x, y, color)
    return image


def test_draw_image_four_argument_form_scales_into_the_box() -> None:
    image, ctx = surface(32, 32)
    ctx.draw_image(QtPaintImage(quad_image()), 8, 8, 16, 16)
    ctx.end()
    assert image.pixelColor(10, 10) == QColor("#ff0000")
    assert image.pixelColor(22, 22) == QColor("#ffffff")
    assert image.pixelColor(4, 4).alpha() == 0


def test_draw_image_eight_argument_form_crops_the_source() -> None:
    image, ctx = surface(32, 32)
    ctx.draw_image(QtPaintImage(quad_image()), 0, 0, 2, 2, 8, 8, 16, 16)
    ctx.end()
    assert image.pixelColor(10, 10) == QColor("#ff0000")  # the red quadrant
    assert image.pixelColor(22, 22) == QColor("#ff0000")  # whole dest = crop
    assert image.pixelColor(6, 6).alpha() == 0


def test_draw_image_two_argument_form_uses_natural_size() -> None:
    image, ctx = surface(32, 32)
    ctx.draw_image(QtPaintImage(quad_image()), 4, 4)
    ctx.end()
    assert image.pixelColor(5, 5) == QColor("#ff0000")
    assert image.pixelColor(7, 7) == QColor("#ffffff")
    assert image.pixelColor(3, 3).alpha() == 0


def test_draw_image_rejects_a_foreign_handle() -> None:
    _, ctx = surface()
    with pytest.raises(TypeError, match="QtPaintImage"):
        ctx.draw_image(object(), 0, 0, 4, 4)
    ctx.end()


def test_paint_image_reports_its_natural_size() -> None:
    handle = QtPaintImage(quad_image())
    assert handle.complete is True
    assert (handle.natural_width, handle.natural_height) == (4.0, 4.0)
    null = QtPaintImage(QImage())
    assert null.complete is False


# --- the real 19-step paint pass on the Qt backend ---------------------------


def test_paint_page_rasterizes_a_fixture_page() -> None:
    """``paint_page`` must survive the whole §4.2 pass on the QPainter adapter.

    Exercised in one shot: the prologue transform, page floor, cell/para fills,
    the ``difference`` selection band, text (``fill_text`` + ``measure_text``),
    shape arcs, dashed cell borders and the roundRect adornment tabs.
    """
    tree = load_tree("07_table_spans")
    page = tree.pages[0]
    image = QImage(round(page.width_px), round(page.height_px), QImage.Format.Format_ARGB32)
    image.fill(QColor(0, 0, 0, 0))
    ctx = QPainterPaintSurface(image)
    paint_page(ctx, page, PaintInputs(scale=1.0))
    ctx.end()

    floor = page.page_color_hex if page.page_color_hex is not None else "#fff"
    assert image.pixelColor(4, 4) == qcolor(floor)
    dark = sum(
        1
        for y in range(0, image.height(), 3)
        for x in range(0, image.width(), 3)
        if image.pixelColor(x, y).red() < 200
    )
    assert dark > 20  # the fixture's table borders + body text landed


def test_paint_page_applies_the_host_scale() -> None:
    """``PaintInputs.scale`` = dpr × zoom: the floor must cover scaled pixels."""
    tree = load_tree("01_plain_wrapping")
    page = tree.pages[0]
    scale = 2.0
    image = QImage(
        round(page.width_px * scale), round(page.height_px * scale), QImage.Format.Format_ARGB32
    )
    image.fill(QColor(0, 0, 0, 0))
    ctx = QPainterPaintSurface(image)
    paint_page(ctx, page, PaintInputs(scale=scale))
    ctx.end()
    assert image.pixelColor(2, 2) == QColor("#ffffff")
    assert image.pixelColor(image.width() - 3, image.height() - 3) == QColor("#ffffff")
