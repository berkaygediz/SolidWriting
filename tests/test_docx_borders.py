# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for border decode + cascade."""

from __future__ import annotations

from solidwriting.formats.docx.borders import (
    BorderSources,
    CellPosition,
    cell_borders_from_ir,
    decode_borders,
    decode_shd_fill,
    merge_borders,
    resolve_cell_borders,
)
from solidwriting.formats.docx.types import IRBorders, IRRawBorder
from solidwriting.formats.docx.xml import XmlNode, children, parse_xml
from solidwriting.model.document import CellBorder, CellBorders
from solidwriting.model.missing import MISSING


def _node(xml: str) -> XmlNode:
    return parse_xml(f'<w:x xmlns:w="urn">{xml}</w:x>', "t")[0]


def _elem(xml: str) -> XmlNode:
    return children(parse_xml(f'<root xmlns:w="urn">{xml}</root>', "t")[0])[0]


ALL_POS = CellPosition(top=True, bottom=True, left=True, right=True)
NO_POS = CellPosition(top=False, bottom=False, left=False, right=False)


# ---------------------------------------------------------------------------


def test_returns_absent_for_a_missing_element():
    """
    Returns absent for a missing element.
    """
    assert decode_borders(None) is None


def test_decodes_per_edge_val_size_color():
    """
    "decodes per-edge val/size/color"
    """
    b = decode_borders(
        _node(
            '<w:top w:val="single" w:sz="8" w:color="FF0000"/>'
            '<w:left w:val="double" w:sz="12"/>'
        )
    )
    assert b == IRBorders(
        top=IRRawBorder(val="single", size_eighth_pt=8, color="FF0000"),
        left=IRRawBorder(val="double", size_eighth_pt=12),
    )


def test_defaults_a_missing_w_val_to_single():
    """
    "defaults a missing w:val to 'single'"
    """
    b = decode_borders(_node('<w:top w:sz="4"/>'))
    assert b is not None
    assert b.top == IRRawBorder(val="single", size_eighth_pt=4)


def test_decodes_inside_edges_insideh_insidev():
    """
    "decodes inside edges (insideH/insideV)"
    """
    b = decode_borders(_node('<w:insideH w:val="single"/><w:insideV w:val="single"/>'))
    assert b == IRBorders(
        inside_h=IRRawBorder(val="single"), inside_v=IRRawBorder(val="single")
    )


def test_returns_absent_when_the_element_has_no_recognized_edges():
    """
    Returns absent when the element has no recognized edges.
    """
    assert decode_borders(_node("<w:bogus/>")) is None


# ---------------------------------------------------------------------------


def test_returns_absent_for_missing_shd_and_inherit():
    """
    Returns absent for missing shd (absent → inherit).
    """
    assert decode_shd_fill(None) is MISSING


def test_maps_a_concrete_w_fill_to_a_lowercased_hex_colour():
    """
    Maps a concrete w fill to a lowercased hex colour.
    """
    assert decode_shd_fill(_elem('<w:shd w:fill="FFFF00"/>')) == "#ffff00"


def test_treats_a_present_w_fill_auto_as_an_explicit_clear_none():
    """
    Treats a present w:fill='auto' as an explicit clear (None).
    """
    # Element PRESENT but no effective fill → None (distinct from absent's
    # None) so a paragraph clear can override an inherited style fill.
    assert decode_shd_fill(_elem('<w:shd w:fill="auto"/>')) is None


def test_blends_a_percent_pattern_with_its_foreground_and_background():
    """Blends a percent pattern with its foreground and background."""
    shd = _elem('<w:shd w:val="pct50" w:fill="auto" w:color="00FF00"/>')
    # 50% green over white bg = (128, 255, 128)
    assert decode_shd_fill(shd) == "#80ff80"
    # pct5 with auto/auto (charter milestone + name header rows): 5% black
    # over white = #f2f2f2, OOXML's light-gray tone - old code returned
    # None (explicit clear) here and the gray vanished from the render.
    pct5_auto = _elem('<w:shd w:val="pct5" w:fill="auto" w:color="auto"/>')
    assert decode_shd_fill(pct5_auto) == "#f2f2f2"
    # pct5 over a white background paints the same visible tone (the raw-fill
    # fast path would return solid #ffffff instead of the 5% dot blend).
    pct5_white = _elem('<w:shd w:val="pct5" w:fill="FFFFFF" w:color="auto"/>')
    assert decode_shd_fill(pct5_white) == "#f2f2f2"


def test_returns_none_explicit_clear_for_clear_nil_patterns():
    """
    Returns None (explicit clear) for clear/nil patterns.
    """
    clear = _elem('<w:shd w:val="clear" w:fill="auto" w:color="00FF00"/>')
    nil = _elem('<w:shd w:val="nil" w:fill="auto" w:color="auto"/>')
    assert decode_shd_fill(clear) is None
    assert decode_shd_fill(nil) is None


# ---------------------------------------------------------------------------
A = IRBorders(top=IRRawBorder(val="single"), left=IRRawBorder(val="single"))
B = IRBorders(top=IRRawBorder(val="double"), right=IRRawBorder(val="single"))


def test_returns_the_other_side_when_one_is_absent():
    """
    Returns the other side when one is absent.
    """
    assert merge_borders(None, B) is B
    assert merge_borders(A, None) is A


def test_lets_the_override_win_edge_by_edge():
    """
    "lets the override win edge-by-edge"
    """
    assert merge_borders(A, B) == IRBorders(
        top=IRRawBorder(val="double"),  # overridden
        left=IRRawBorder(val="single"),  # from base
        right=IRRawBorder(val="single"),  # from override
    )


# ---------------------------------------------------------------------------


def test_prefers_the_cell_layer_over_table_and_style_first_definition_wins():
    """
    "prefers the cell layer over table and style (first definition wins)"
    """
    out = resolve_cell_borders(
        BorderSources(
            cell=IRBorders(top=IRRawBorder(val="single", size_eighth_pt=24)),
            table=IRBorders(top=IRRawBorder(val="single", size_eighth_pt=8)),
            style=IRBorders(top=IRRawBorder(val="single", size_eighth_pt=4)),
        ),
        ALL_POS,
    )
    assert out.top == CellBorder(color="#000000", width_px=4)  # 24/6 = 4px


def test_uses_the_tables_named_edge_on_a_boundary_cell():
    """
    "uses the table's NAMED edge on a boundary cell"
    """
    out = resolve_cell_borders(
        BorderSources(
            table=IRBorders(
                top=IRRawBorder(val="single", size_eighth_pt=12),
                inside_h=IRRawBorder(val="single", size_eighth_pt=6),
            )
        ),
        ALL_POS,
    )
    assert out.top == CellBorder(color="#000000", width_px=2)  # named top: 12/6 = 2


def test_uses_the_tables_inside_edge_for_an_interior_non_boundary_edge():
    """
    "uses the table's INSIDE edge for an interior (non-boundary) edge"
    """
    out = resolve_cell_borders(
        BorderSources(
            table=IRBorders(
                top=IRRawBorder(val="single", size_eighth_pt=12),
                inside_h=IRRawBorder(val="single", size_eighth_pt=6),
            )
        ),
        NO_POS,
    )
    assert out.top == CellBorder(color="#000000", width_px=1)  # insideH: 6/6 = 1


def test_suppresses_an_edge_whose_most_specific_source_defines_w_val_nil():
    """
    "suppresses an edge whose most-specific source defines w:val='nil'"
    """
    out = resolve_cell_borders(
        BorderSources(
            cell=IRBorders(top=IRRawBorder(val="nil")),
            table=IRBorders(top=IRRawBorder(val="single", size_eighth_pt=8)),
        ),
        ALL_POS,
    )
    assert out.top is None


def test_returns_no_edges_for_empty_sources():
    """
    "returns no edges for empty sources"
    """
    assert resolve_cell_borders(BorderSources(), ALL_POS) == CellBorders()


# ---------------------------------------------------------------------------


def test_converts_eighth_points_to_px_with_the_6_factor():
    """
    "converts eighth-points to px with the /6 factor"
    """
    out = cell_borders_from_ir(IRBorders(top=IRRawBorder(val="single", size_eighth_pt=48)))
    assert out is not None
    assert out.top == CellBorder(color="#000000", width_px=8)


def test_clamps_hairlines_up_to_0_5px():
    """
    "clamps hairlines up to 0.5px"
    """
    # 2 eighths = 0.333px -> clamped to 0.5
    out = cell_borders_from_ir(IRBorders(top=IRRawBorder(val="single", size_eighth_pt=2)))
    assert out is not None and out.top is not None
    assert out.top.width_px == 0.5


def test_defaults_a_missing_size_to_4_eighths_0_67px():
    """
    "defaults a missing size to 4 eighths (0.67px)"
    """
    out = cell_borders_from_ir(IRBorders(top=IRRawBorder(val="single")))
    assert out is not None and out.top is not None
    assert out.top.width_px == 0.67


def test_defaults_a_missing_or_auto_color_to_black():
    """
    "defaults a missing/auto color to black"
    """
    auto = cell_borders_from_ir(IRBorders(top=IRRawBorder(val="single", color="auto")))
    hexed = cell_borders_from_ir(IRBorders(top=IRRawBorder(val="single", color="AABBCC")))
    assert auto is not None and auto.top is not None
    assert hexed is not None and hexed.top is not None
    assert auto.top.color == "#000000"
    assert hexed.top.color == "#aabbcc"


def test_maps_border_val_to_a_style_omitting_single():
    """
    "maps border val to a style (omitting 'single')"
    """
    double = cell_borders_from_ir(IRBorders(top=IRRawBorder(val="double")))
    dashed = cell_borders_from_ir(IRBorders(top=IRRawBorder(val="dashSmallGap")))
    dotted = cell_borders_from_ir(IRBorders(top=IRRawBorder(val="dotted")))
    thick = cell_borders_from_ir(IRBorders(top=IRRawBorder(val="thick")))
    assert double is not None and double.top is not None
    assert dashed is not None and dashed.top is not None
    assert dotted is not None and dotted.top is not None
    assert thick is not None and thick.top is not None
    assert double.top.style == "double"
    assert dashed.top.style == "dashed"
    assert dotted.top.style == "dotted"
    assert thick.top.style is None  # plain single


def test_drops_nil_none_edges_and_inside_edges_returning_absent_when_nothing_remains():
    """
    Drops nil/none edges and inside edges, returning absent when nothing remains.
    """
    assert cell_borders_from_ir(IRBorders(top=IRRawBorder(val="nil"))) is None
    assert cell_borders_from_ir(IRBorders(inside_h=IRRawBorder(val="single"))) is None
    assert cell_borders_from_ir(None) is None
