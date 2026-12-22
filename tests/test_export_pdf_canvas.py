# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the PaintSurface-to-PDF shim.

No Qt, no I/O."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from solidwriting.formats.pdf.canvas_to_pdf import PdfPaintContext, render_custom_block_pdf
from solidwriting.layout.block_registry import CustomBlockBox, CustomBlockSize, CustomBlockType


def _resolve_font(family: str, bold: bool, italic: bool) -> str:
    return "Body"


class _Gradient:

    def __init__(self, doc: _MockDoc, kind: str) -> None:
        self._doc = doc
        self._kind = kind

    def stop(self, *args: object) -> _MockDoc:
        return self._doc._rec("stop", *args)


class _MockDoc:
    """A chainable fake of the PDF drawing surface.

    Every member records ``(name, args)`` and returns ``self`` so chains like
    ``doc.rect(...).clip()`` work; ``width_of_string`` is the deterministic
    metric and is deliberately NOT recorded."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    def _rec(self, name: str, *args: object, **kwargs: object) -> _MockDoc:
        # The PDF surface takes positional arguments; a Python call's kwargs ride along as a final

        self.calls.append((name, args if not kwargs else (*args, kwargs)))
        return self

    def names(self) -> list[str]:
        return [name for name, _ in self.calls]

    def find(self, name: str) -> tuple[str, tuple[Any, ...]] | None:
        for hit in self.calls:
            if hit[0] == name:
                return hit
        return None

    def count(self, name: str) -> int:
        return sum(1 for n, _ in self.calls if n == name)

    # ---- the members the shim may touch --------------------------------------
    def save(self) -> _MockDoc:
        return self._rec("save")

    def restore(self) -> _MockDoc:
        return self._rec("restore")

    def translate(self, *args: object) -> _MockDoc:
        return self._rec("translate", *args)

    def scale(self, *args: object) -> _MockDoc:
        return self._rec("scale", *args)

    def rotate(self, *args: object) -> _MockDoc:
        return self._rec("rotate", *args)

    def transform(self, *args: object) -> _MockDoc:
        return self._rec("transform", *args)

    def rect(self, *args: object) -> _MockDoc:
        return self._rec("rect", *args)

    def rounded_rect(self, *args: object) -> _MockDoc:
        return self._rec("rounded_rect", *args)

    def circle(self, *args: object) -> _MockDoc:
        return self._rec("circle", *args)

    def move_to(self, *args: object) -> _MockDoc:
        return self._rec("move_to", *args)

    def line_to(self, *args: object) -> _MockDoc:
        return self._rec("line_to", *args)

    def bezier_curve_to(self, *args: object) -> _MockDoc:
        return self._rec("bezier_curve_to", *args)

    def quadratic_curve_to(self, *args: object) -> _MockDoc:
        return self._rec("quadratic_curve_to", *args)

    def close_path(self) -> _MockDoc:
        return self._rec("close_path")

    def fill(self, *args: object) -> _MockDoc:
        return self._rec("fill", *args)

    def stroke(self, *args: object) -> _MockDoc:
        return self._rec("stroke", *args)

    def clip(self) -> _MockDoc:
        return self._rec("clip")

    def fill_color(self, *args: object) -> _MockDoc:
        return self._rec("fill_color", *args)

    def stroke_color(self, *args: object) -> _MockDoc:
        return self._rec("stroke_color", *args)

    def fill_opacity(self, *args: object) -> _MockDoc:
        return self._rec("fill_opacity", *args)

    def stroke_opacity(self, *args: object) -> _MockDoc:
        return self._rec("stroke_opacity", *args)

    def line_width(self, *args: object) -> _MockDoc:
        return self._rec("line_width", *args)

    def line_cap(self, *args: object) -> _MockDoc:
        return self._rec("line_cap", *args)

    def line_join(self, *args: object) -> _MockDoc:
        return self._rec("line_join", *args)

    def dash(self, *args: object, **kwargs: object) -> _MockDoc:
        return self._rec("dash", *args, **kwargs)

    def undash(self) -> _MockDoc:
        return self._rec("undash")

    def font(self, *args: object) -> _MockDoc:
        return self._rec("font", *args)

    def font_size(self, *args: object) -> _MockDoc:
        return self._rec("font_size", *args)

    def text(self, *args: object, **kwargs: object) -> _MockDoc:
        return self._rec("text", *args, **kwargs)

    def width_of_string(self, s: str) -> float:
        return float(len(s) * 6)

    def linear_gradient(self, *args: object) -> _Gradient:
        self._rec("linear_gradient", *args)
        return _Gradient(self, "linear")

    def radial_gradient(self, *args: object) -> _Gradient:
        self._rec("radial_gradient", *args)
        return _Gradient(self, "radial")


_WARN_LOG: list[str] = []


def _warn(code: str, detail: str | None = None) -> None:
    _WARN_LOG.append(code)


def _render(type_: CustomBlockType, data: object = None) -> tuple[bool, _MockDoc]:
    doc = _MockDoc()
    ok = render_custom_block_pdf(
        doc,  
        100,
        200,
        CustomBlockBox(width=300.0, height=80.0),
        type_,
        {} if data is None else data,
        _resolve_font,
        _warn,
    )
    return ok, doc


def _measure(data: object, ctx: Any) -> CustomBlockSize:
    return CustomBlockSize(height=80.0)


def _type(type_: str, paint: Callable[..., None]) -> CustomBlockType:
    return CustomBlockType(type=type_, measure=_measure, paint=paint)


def test_positions_and_clips_the_block_box_then_runs_paint() -> None:
    """positions + clips the block box, then runs paint"""
    ok, doc = _render(_type("t", lambda ctx, box, data: None))
    assert ok is True
    # save → translate(100,200) → rect(0,0,300,80) → clip → … → restore
    assert doc.names()[:4] == ["save", "translate", "rect", "clip"]
    assert doc.names()[-1] == "restore"


def test_forwards_fillrect_as_rect_fill_color() -> None:
    """forwards fill_rect as rect(...).fill(color)"""

    def paint(ctx: Any, box: Any, data: Any) -> None:
        ctx.fill_style = "#ff0000"
        ctx.fill_rect(1, 2, 3, 4)

    _, doc = _render(_type("t", paint))
    rect_call = next((c for c in doc.calls if c[0] == "rect" and c[1][2] == 3), None)
    assert rect_call is not None
    assert next((c for c in doc.calls if c[0] == "fill" and c[1][0] == "#ff0000"), None)


def test_draws_text_via_font_font_size_text_and_measures_via_width_of_string() -> None:
    """Text drawing uses font, size and text; measurement uses the width helper."""
    measured = -1

    def paint(ctx: Any, box: Any, data: Any) -> None:
        nonlocal measured
        ctx.font = "bold 14px Arial"
        measured = ctx.measure_text("hello").width
        ctx.fill_text("hello", 5, 20)

    _, doc = _render(_type("t", paint))
    assert measured == 30  # 5 chars * 6
    size = doc.find("font_size")
    assert size is not None and size[1][0] == 14
    assert next((c for c in doc.calls if c[0] == "text" and c[1][0] == "hello"), None)


def test_builds_a_linear_gradient_fill() -> None:
    """builds a linear gradient fill"""

    def paint(ctx: Any, box: Any, data: Any) -> None:
        g = ctx.create_linear_gradient(0, 0, 10, 0)
        g.add_color_stop(0, "#000")
        g.add_color_stop(1, "#fff")
        ctx.fill_style = g
        ctx.fill_rect(0, 0, 10, 10)

    _, doc = _render(_type("t", paint))
    assert doc.find("linear_gradient") is not None
    assert doc.count("stop") == 2


def test_a_bare_begin_path_arc_fill_starts_the_subpath_with_move_to_no_stray_line() -> None:
    """a bare begin_path()+arc()+fill() starts the subpath with move_to (no stray line)"""

    def paint(ctx: Any, box: Any, data: Any) -> None:
        ctx.begin_path()
        ctx.arc(30, 30, 10, 0, math.pi * 2)
        ctx.fill()

    _, doc = _render(_type("t", paint))
    # The replayed path must OPEN with move_to, and a full circle carries no line_to.
    first = next((c for c in doc.calls if c[0] in ("move_to", "line_to")), None)
    assert first is not None and first[0] == "move_to"
    assert doc.find("line_to") is None


def test_fill_rect_after_an_unpainted_open_path_is_isolated_no_stray_segments_filled() -> None:
    """fill_rect after an unpainted open path is isolated (no stray segments filled)"""

    def paint(ctx: Any, box: Any, data: Any) -> None:
        ctx.begin_path()
        ctx.move_to(0, 0)
        ctx.line_to(50, 50)
        ctx.fill_rect(1, 2, 3, 4)

    _, doc = _render(_type("t", paint))
    # The open path was never filled or stroked, so it is never replayed.
    assert doc.find("line_to") is None
    assert next((c for c in doc.calls if c[0] == "rect" and c[1][2] == 3), None)


def test_the_same_buffered_path_can_be_both_filled_and_stroked_canvas_keeps_the_path() -> None:
    """the same buffered path can be BOTH filled and stroked (canvas keeps the path)"""

    def paint(ctx: Any, box: Any, data: Any) -> None:
        ctx.begin_path()
        ctx.rect(0, 0, 10, 10)
        ctx.fill()
        ctx.stroke()

    _, doc = _render(_type("t", paint))
    assert doc.count("fill") == 1
    assert doc.count("stroke") == 1
    # The block's 10×10 rect is replayed for BOTH paints (the 300-wide box-clip
    # rect from the render wrapper is separate).
    assert sum(1 for c in doc.calls if c[0] == "rect" and c[1][2] == 10) == 2


def test_unwinds_a_save_the_block_left_open_no_state_leak() -> None:
    """unwinds a save() the block left open (no state leak)"""

    def paint(ctx: Any, box: Any, data: Any) -> None:
        ctx.save()  # never restores

    _, doc = _render(_type("t", paint))
    # The outer save + the block's leaked save must both be restored.
    assert doc.count("restore") == doc.count("save")


def test_a_throwing_paint_returns_false_warns_and_stays_balanced() -> None:
    """a throwing paint returns false, warns, and stays balanced"""
    _WARN_LOG.clear()

    def paint(ctx: Any, box: Any, data: Any) -> None:
        ctx.save()
        raise RuntimeError("bad paint")

    ok, doc = _render(_type("boom", paint))
    assert ok is False
    assert "custom-block-paint-failed" in _WARN_LOG
    assert doc.count("restore") == doc.count("save")


def test_exposes_a_subset_context_that_satisfies_the_paint_context_shape() -> None:
    """exposes a subset context that satisfies the PaintContext shape"""
    # The paint contract is typed PaintContext; the shim is passed via a
    # cast. Sanity-check a few members exist so plugin code doesn't hit None.
    doc = _MockDoc()
    ctx = PdfPaintContext(doc, _resolve_font)  # type: ignore[arg-type]
    for member in (
        "begin_path",
        "move_to",
        "line_to",
        "arc",
        "fill",
        "stroke",
        "fill_text",
        "measure_text",
        "save",
        "restore",
    ):
        assert callable(getattr(ctx, member)), member
