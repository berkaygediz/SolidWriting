# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for spec → geometry routing."""

from __future__ import annotations

from collections.abc import Sequence
from typing import cast

from solidwriting.layout.geometry import CaretRect, GeoScope, Rect
from solidwriting.layout.layout_tree import LayoutTree
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.decorations import (
    BadgeDecoration,
    DecorationGeometry,
    DecorationSpec,
    RangeDecoration,
    ResolvedBadge,
    ResolvedDecorations,
    resolve_decorations,
)

# --- builders --------------------------
# A fake layout tree + geometry so the routing/defaulting logic is testable
# without building a real LayoutTree.

TREE = cast(LayoutTree, object())


def range_() -> DocSelection:
    return DocSelection(
        anchor=DocPosition(block_id="b", offset=0),
        focus=DocPosition(block_id="b", offset=3),
    )


def _selection_rects(
    tree: LayoutTree, sel: DocSelection, scope: GeoScope | None
) -> list[Rect]:
    return [Rect(page_index=0, x=10, y=20, width=30, height=12)]


def _caret_rect(
    tree: LayoutTree, pos: DocPosition, scope: GeoScope | None
) -> CaretRect | None:
    if pos.block_id == "missing":
        return None
    return CaretRect(page_index=0, x=5, y=6, height=14)


GEO: DecorationGeometry = DecorationGeometry(
    selection_rects=_selection_rects,
    caret_rect=_caret_rect,
)


def resolve(specs: Sequence[DecorationSpec]) -> ResolvedDecorations:
    """Resolve decorations against the shared tree and geometry."""
    return resolve_decorations(specs, TREE, None, GEO)


# ---------------------------------------------------------------------------


def test_routes_each_spec_type_into_its_bucket():
    """routes each spec type into its bucket"""
    out = resolve(
        (
            RangeDecoration(type="highlight", range=range_(), color="yellow"),
            RangeDecoration(type="underline", range=range_(), color="red"),
            RangeDecoration(type="box", range=range_(), color="blue"),
            BadgeDecoration(
                type="badge",
                at=DocPosition(block_id="b", offset=0),
                color="green",
                label="1",
            ),
        )
    )
    assert len(out.highlights) == 1
    assert len(out.underlines) == 1
    assert len(out.boxes) == 1
    assert out.badges == (
        ResolvedBadge(
            page_index=0,
            x=5,
            y=6,
            color="green",
            label="1",
            spec_index=3,
            interactive=False,
        ),
    )


def test_tags_interactive_onclick_present_and_the_source_spec_index():
    """tags interactive (onClick present) + the source spec index"""
    out = resolve(
        (
            RangeDecoration(type="highlight", range=range_(), color="yellow"),  # 0
            BadgeDecoration(  # 1
                type="badge",
                at=DocPosition(block_id="b", offset=0),
                color="green",
                on_click=lambda e: None,
            ),
            RangeDecoration(type="box", range=range_(), color="blue", on_click=lambda e: None),  # 2
        )
    )
    assert out.highlights[0].spec_index == 0
    assert out.highlights[0].interactive is False
    assert out.badges[0].spec_index == 1
    assert out.badges[0].interactive is True
    assert out.boxes[0].spec_index == 2
    assert out.boxes[0].interactive is True


def test_applies_default_opacity_thickness_and_honors_overrides():
    """applies default opacity/thickness and honors overrides"""
    out = resolve(
        (
            RangeDecoration(type="highlight", range=range_(), color="yellow"),
            RangeDecoration(type="highlight", range=range_(), color="yellow", opacity=0.9),
            RangeDecoration(type="underline", range=range_(), color="red"),
            RangeDecoration(type="underline", range=range_(), color="red", thickness=3),
            RangeDecoration(type="box", range=range_(), color="blue"),
        )
    )
    assert out.highlights[0].opacity == 0.4
    assert out.highlights[1].opacity == 0.9
    assert out.underlines[0].thickness == 1.6
    assert out.underlines[1].thickness == 3
    assert out.boxes[0].thickness == 1


def test_carries_the_resolved_page_local_rect_through():
    """carries the resolved page-local rect through"""
    out = resolve((RangeDecoration(type="highlight", range=range_(), color="yellow"),))
    b = out.highlights[0]
    assert (
        b.page_index,
        b.x,
        b.y,
        b.width,
        b.height,
        b.color,
    ) == (0, 10, 20, 30, 12, "yellow")


def test_skips_specs_with_an_empty_color():
    """skips specs with an empty color"""
    out = resolve((RangeDecoration(type="highlight", range=range_(), color=""),))
    assert len(out.highlights) == 0


def test_skips_a_badge_whose_position_cant_be_resolved():
    """skips a badge whose position can't be resolved"""
    out = resolve(
        (
            BadgeDecoration(
                type="badge", at=DocPosition(block_id="missing", offset=0), color="green"
            ),
        )
    )
    assert len(out.badges) == 0


def test_omits_label_when_not_provided_plain_dot():
    """omits label when not provided (plain dot)"""
    out = resolve(
        (BadgeDecoration(type="badge", at=DocPosition(block_id="b", offset=0), color="green"),)
    )
    assert out.badges[0] == ResolvedBadge(
        page_index=0, x=5, y=6, color="green", spec_index=0, interactive=False
    )
    assert out.badges[0].label is None
