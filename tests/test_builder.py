# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the document builder."""

from __future__ import annotations

from typing import Any

from solidwriting.formats.builder import DocumentBuilder, PageSetup, TableBuilder
from solidwriting.formats.builder.block_factory import ShapeGroupChildGroup, ShapeGroupChildInput
from solidwriting.formats.builder.document_builder import BandOptions, CreateOptions, Margins
from solidwriting.formats.builder.paragraph_builder import IndentOptions, SpacingOptions
from solidwriting.formats.builder.story_builder import (
    ImageData,
    ImageOptions,
    ListItem,
    ListOptions,
    ShapeGroupOptions,
    ShapeOptions,
)
from solidwriting.formats.builder.table_builder import CellSpec, TableOptions
from solidwriting.model.document import (
    CellBorder,
    CellMargin,
    ImageAnchor,
    ParaListRef,
    PathClose,
    PathLineTo,
    PathMoveTo,
    ShapeFillSolid,
    ShapeStrokeSolid,
    TableBorders,
)
from solidwriting.model.lists import DEFAULT_BULLET_LIST_ID, DEFAULT_NUMBER_LIST_ID
from solidwriting.model.stylesheet import NamedStyle


def _para(block: Any) -> Any:
    return block


def _table(block: Any) -> Any:
    return block




def test_builds_concrete_runs_with_chain_order_precedence() -> None:
    """
    "builds concrete runs with chain-order precedence"
    """
    doc = (
        DocumentBuilder.create(CreateOptions(id_seed="t"))
        .paragraph("Title")
        .with_style("Heading1")
        .paragraph("Body text")
        .paragraph("Late override")
        .with_style("Heading1")
        .font_size(13)
        .build()
    )

    assert len(doc.blocks) == 3
    h1, body, overridden = doc.blocks

    assert _para(h1).style.named_style == "Heading1"
    assert _para(h1).runs[0].style.font_size_px == 24  # resolved through basedOn chain
    assert _para(h1).runs[0].style.bold is True
    assert _para(h1).style.keep_with_next is True

    assert _para(body).style.named_style is None
    assert _para(body).runs[0].text == "Body text"

    # direct formatting AFTER with_style wins
    assert _para(overridden).runs[0].style.font_size_px == 13
    assert _para(overridden).runs[0].style.bold is True  # untouched style field survives


def test_with_style_on_an_unknown_id_warns_and_is_a_no_op() -> None:
    """
    "with_style on an unknown id warns and is a no-op"
    """
    b = DocumentBuilder.create()
    b.paragraph("x").with_style("NoSuchStyle")
    doc = b.build()
    assert _para(doc.blocks[0]).style.named_style is None
    assert any(w.code == "style-missing:NoSuchStyle" for w in b.warnings)


def test_text_replaces_the_empty_placeholder_run_and_inherits_scope_formatting() -> None:
    """
    "text() replaces the empty placeholder run and inherits scope formatting"
    """
    doc = (
        DocumentBuilder.create()
        .paragraph()
        .bold()
        .text("first")
        .text("second", {"bold": False})
        .build()
    )
    runs = _para(doc.blocks[0]).runs
    assert [r.text for r in runs] == ["first", "second"]
    assert runs[0].style.bold is True  # inherited from .bold()
    assert runs[1].style.bold is False  # explicit patch wins


def test_shape_with_a_freeform_path_builds_a_custom_geometry() -> None:
    """
    ".shape() with a freeform path builds a custom geometry (and preset is the fallback)"
    """
    doc = (
        DocumentBuilder.create()
        .shape(
            "rect",
            ShapeOptions(
                width_px=100,
                height_px=100,
                path=[
                    PathMoveTo(x=0, y=0),
                    PathLineTo(x=1, y=1),
                    PathClose(),
                ],
            ),
        )
        .build()
    )
    shape = doc.blocks[0]
    assert shape.geometry.preset == "rect"
    assert shape.geometry.custom.segments == (
        PathMoveTo(x=0, y=0),
        PathLineTo(x=1, y=1),
        PathClose(),
    )


def test_shape_prepends_an_implicit_move_when_a_path_does_not_start_with_one() -> None:
    """``.shape()`` prepends an implicit move at (0, 0) when a path needs one."""
    doc = (
        DocumentBuilder.create()
        .shape(
            "rect",
            ShapeOptions(
                width_px=100,
                height_px=100,
                path=[
                    PathLineTo(x=1, y=0),
                    PathLineTo(x=1, y=1),
                    PathClose(),
                ],
            ),
        )
        .build()
    )
    shape = doc.blocks[0]
    segments = shape.geometry.custom.segments
    assert segments[0] == PathMoveTo(x=0, y=0)
    assert [s.type for s in segments] == ["moveTo", "lineTo", "lineTo", "close"]


def test_shape_authors_an_absolute_float_anchor() -> None:
    """
    ".shape() authors an absolute float anchor (behind/in-front + z-order)"
    """
    doc = (
        DocumentBuilder.create()
        .shape(
            "rect",
            ShapeOptions(
                width_px=150,
                height_px=90,
                anchor=ImageAnchor(
                    behind=True,
                    offset_x_px=20,
                    offset_y_px=120,
                    rel_from_h="margin",
                    rel_from_v="paragraph",
                    z=-1,
                ),
            ),
        )
        .shape(
            "ellipse",
            ShapeOptions(
                width_px=80,
                height_px=80,
                anchor=ImageAnchor(
                    behind=False,
                    offset_x_px=230,
                    offset_y_px=110,
                    rel_from_h="margin",
                    rel_from_v="paragraph",
                    z=3,
                ),
            ),
        )
        .build()
    )
    behind_block = doc.blocks[0]
    front = doc.blocks[1]
    assert behind_block.anchor.behind is True
    assert behind_block.anchor.offset_x_px == 20
    assert behind_block.anchor.offset_y_px == 120
    assert behind_block.anchor.z == -1
    assert behind_block.wrap is None  # no wrap requested, so nothing to wrap
    assert front.anchor.behind is False
    assert front.anchor.z == 3


def test_shape_keeps_its_square_wrap_when_it_is_also_anchored() -> None:
    """
    ".shape() keeps wrap when both are set: anchor names the position
    reference, wrap the text flow (wp:anchor + wp:wrapSquare)
    """
    doc = (
        DocumentBuilder.create()
        .shape(
            "rect",
            ShapeOptions(
                width_px=100,
                height_px=60,
                wrap="square",
                anchor=ImageAnchor(
                    behind=False,
                    offset_x_px=0,
                    offset_y_px=0,
                    rel_from_h="margin",
                    rel_from_v="paragraph",
                ),
            ),
        )
        .build()
    )
    s = doc.blocks[0]
    assert s.anchor is not None
    assert s.wrap == "square"


def test_shape_group_authors_a_nested_group() -> None:
    """
    ".shapeGroup() authors a NESTED group (a group inside a group)"
    """
    doc = (
        DocumentBuilder.create()
        .shape_group(
            ShapeGroupOptions(
                width_px=300,
                height_px=120,
                align="center",
                children=[
                    ShapeGroupChildInput(
                        preset="rect",
                        x_px=0,
                        y_px=0,
                        width_px=120,
                        height_px=60,
                        stroke=ShapeStrokeSolid(color="#333333", width_pt=1),
                    ),
                    ShapeGroupChildInput(
                        preset="rect",
                        x_px=140,
                        y_px=10,
                        width_px=120,
                        height_px=60,
                        group=ShapeGroupChildGroup(
                            children=(
                                ShapeGroupChildInput(
                                    preset="ellipse",
                                    x_px=0,
                                    y_px=0,
                                    width_px=50,
                                    height_px=50,
                                    fill=ShapeFillSolid(color="#ead1dc"),
                                ),
                                ShapeGroupChildInput(
                                    preset="triangle",
                                    x_px=60,
                                    y_px=0,
                                    width_px=50,
                                    height_px=50,
                                ),
                            )
                        ),
                    ),
                ],
            )
        )
        .build()
    )
    outer = doc.blocks[0]
    assert len(outer.group.children) == 2
    nested = outer.group.children[1].shape
    assert nested.group is not None
    assert [c.shape.geometry.preset for c in nested.group.children] == [
        "ellipse",
        "triangle",
    ]
    # the nested group's own box is the child's widthPx×heightPx.
    assert nested.width_px == 120
    assert nested.height_px == 60


def test_char_formatting_patches_every_run_already_in_the_paragraph() -> None:
    """
    "char formatting patches every run already in the paragraph"
    """
    doc = (
        DocumentBuilder.create()
        .paragraph("a")
        .text("b")
        .color("#ff0000")
        .build()
    )
    for r in _para(doc.blocks[0]).runs:
        assert r.style.color == "#ff0000"


def test_paragraph_level_styling_align_spacing_indent_link() -> None:
    """
    "paragraph-level styling: align, spacing, indent, link"
    """
    doc = (
        DocumentBuilder.create()
        .paragraph("x")
        .align("center")
        .spacing(SpacingOptions(before=10, after=20, line_height=2))
        .indent(IndentOptions(left=30, first_line=15))
        .link("https://example.com")
        .build()
    )
    p = _para(doc.blocks[0])
    assert p.style.align == "center"
    assert p.style.space_before_px == 10
    assert p.style.space_after_px == 20
    assert p.style.line_height == 2
    assert p.style.indent_left_px == 30
    assert p.style.indent_first_line_px == 15
    assert p.runs[0].style.link == "https://example.com"


def test_spacing_sets_fixed_line_spacing() -> None:
    """Fixed line spacing sets the rule and the line height."""
    doc = (
        DocumentBuilder.create()
        .paragraph("exact")
        .spacing(SpacingOptions(line_rule="exact", line_height_px=28))
        .paragraph("atLeast")
        .spacing(SpacingOptions(line_rule="atLeast", line_height_px=24))
        .build()
    )
    assert _para(doc.blocks[0]).style.line_rule == "exact"
    assert _para(doc.blocks[0]).style.line_height_px == 28
    assert _para(doc.blocks[1]).style.line_rule == "atLeast"
    assert _para(doc.blocks[1]).style.line_height_px == 24


def test_spacing_line_rule_without_line_height_px_warns_and_is_a_no_op() -> None:
    """A fixed line rule without a line height warns and is a no-op."""
    b = DocumentBuilder.create()
    b.paragraph("x").spacing(SpacingOptions(line_rule="exact"))
    p = _para(b.build().blocks[0])
    assert p.style.line_rule is None
    assert p.style.line_height_px is None
    assert any(w.code == "spacing-line-height-missing" for w in b.warnings)


def test_reverting_to_multiplier_spacing_clears_a_previously_set_fixed_rule() -> None:
    """
    "reverting to multiplier spacing clears a earlier-set fixed rule"
    """
    doc = (
        DocumentBuilder.create()
        .paragraph("x")
        .spacing(SpacingOptions(line_rule="exact", line_height_px=28))
        .spacing(SpacingOptions(line_height=1.5))
        .build()
    )
    p = _para(doc.blocks[0])
    assert p.style.line_rule is None
    assert p.style.line_height_px is None
    assert p.style.line_height == 1.5


def test_mints_unique_ids_id_seed_makes_them_deterministic() -> None:
    """
    "mints unique ids; idSeed makes them deterministic"
    """

    def build() -> list[str]:
        return [
            b.id
            for b in DocumentBuilder.create(CreateOptions(id_seed="seed"))
            .paragraph("a")
            .paragraph("b")
            .table([["c"]])
            .build()
            .blocks
        ]

    ids = build()
    assert len(set(ids)) == len(ids)
    assert build() == ids  # same seed → same ids
    for id in ids:
        assert id.startswith("seed-")




def test_data_driven_shape_with_header_row_and_normalized_col_fractions() -> None:
    """
    "data-driven shape with headerRow and normalized colFractions"
    """
    doc = (
        DocumentBuilder.create()
        .table(
            [
                ["Name", "Qty"],
                ["Widget", CellSpec(text="3", align="right")],
            ],
            TableOptions(header_row=True, col_fractions=[3, 1]),
        )
        .build()
    )
    t = _table(doc.blocks[0])
    assert len(t.rows) == 2
    header_cell = _para(t.rows[0].cells[0].blocks[0])
    assert header_cell.runs[0].style.bold is True
    qty = _para(t.rows[1].cells[1].blocks[0])
    assert qty.style.align == "right"
    assert tuple(t.col_fractions) == (0.75, 0.25)


def test_structural_shape_spans_shading_and_full_block_stories_in_cells() -> None:
    """
    "structural shape: spans, shading, and full block stories in cells"
    """

    def build(t: TableBuilder) -> None:
        t.row(
            lambda r: r.cell(
                "spans two", CellSpec(col_span=2, shading="#eeeeee")
            )
        )
        t.row(
            lambda r: r.cell("a").cell(
                lambda s: s.paragraph("one").paragraph("two").bullet_list(["x"])
            )
        )

    doc = DocumentBuilder.create().table(build).build()
    t = _table(doc.blocks[0])
    assert t.rows[0].cells[0].col_span == 2
    assert t.rows[0].cells[0].shading == "#eeeeee"
    assert len(t.rows[1].cells[1].blocks) == 3


def test_records_table_level_defaults_and_cascades_shading_and_margin_onto_cells() -> None:
    """
    "records table-level defaults and cascades shading + margin onto cells"
    """
    rule = CellBorder(color="#1a73e8", width_px=1)
    doc = (
        DocumentBuilder.create()
        .table(
            [
                ["A", "B"],
                ["c", CellSpec(text="d", shading="#ffffff")],
            ],
            TableOptions(
                borders=TableBorders(
                    top=rule,
                    right=rule,
                    bottom=rule,
                    left=rule,
                    inside_h=rule,
                    inside_v=rule,
                ),
                shading="#eef5ff",
                cell_margin=CellMargin(top=6, right=10, bottom=6, left=10),
            ),
        )
        .build()
    )
    t = _table(doc.blocks[0])
    # Table-level defaults live on the model (so export re-emits them at tblPr).
    assert t.default_borders.inside_h.color == "#1a73e8"
    assert t.default_shading == "#eef5ff"
    assert t.default_cell_margin == CellMargin(top=6, right=10, bottom=6, left=10)
    # Shading + margin + borders cascade onto cells that didn't set their own…
    assert t.rows[0].cells[0].shading == "#eef5ff"
    assert t.rows[0].cells[0].margin == CellMargin(top=6, right=10, bottom=6, left=10)
    corner = t.rows[0].cells[0].borders
    assert corner.top == rule
    assert corner.left == rule
    assert corner.right == rule  # interior insideV (same rule here)
    assert corner.bottom == rule  # interior insideH
    # …but an explicit per-cell value still wins.
    assert t.rows[1].cells[1].shading == "#ffffff"


def test_an_empty_table_warns_and_self_heals_to_one_cell() -> None:
    """
    "an empty table warns and self-heals to one cell"
    """
    b = DocumentBuilder.create()
    b.table(lambda t: None)
    doc = b.build()
    assert len(_table(doc.blocks[0]).rows[0].cells) == 1
    assert any(w.code == "table-empty" for w in b.warnings)




def test_inlines_raw_bytes_as_a_data_url() -> None:
    """
    "inlines raw bytes as a data: URL"
    """
    doc = (
        DocumentBuilder.create()
        .image(
            ImageData(data=b"\x01\x02\x03", mime="image/png"),
            ImageOptions(width_px=100, height_px=50, align="center"),
        )
        .build()
    )
    img = doc.blocks[0]
    assert img.kind == "image"
    assert img.src == "data:image/png;base64,AQID"
    assert img.width_px == 100
    assert img.height_px == 50
    assert img.align == "center"


def test_requires_explicit_dimensions_warns_and_skips_the_image() -> None:
    """
    "requires explicit dimensions (warns and skips the image)"
    """
    # Warn-and-continue (not throw) - the builder's uniform invalid-input contract.
    b = DocumentBuilder.create()
    doc = b.image(
        "data:image/png;base64,", ImageOptions(width_px=0, height_px=10)
    ).build()
    assert any(w.code == "image-size-invalid" for w in b.warnings)
    assert not any(blk.kind == "image" for blk in doc.blocks)




def test_registers_default_definitions_and_marks_list_membership_with_levels() -> None:
    """
    "registers default definitions and marks list membership with levels"
    """
    doc = (
        DocumentBuilder.create()
        .bullet_list(["a", ListItem(text="b", level=1)])
        .numbered_list(["one"])
        .build()
    )
    assert DEFAULT_BULLET_LIST_ID in doc.lists
    assert DEFAULT_NUMBER_LIST_ID in doc.lists
    assert _para(doc.blocks[0]).style.list == ParaListRef(
        list_id=DEFAULT_BULLET_LIST_ID, level=0
    )
    assert _para(doc.blocks[1]).style.list == ParaListRef(
        list_id=DEFAULT_BULLET_LIST_ID, level=1
    )
    assert _para(doc.blocks[2]).style.list == ParaListRef(
        list_id=DEFAULT_NUMBER_LIST_ID, level=0
    )


def test_an_unknown_list_id_warns_and_registers_a_default_definition_under_that_id() -> None:
    """
    "an unknown listId warns and registers a default definition under that id"
    """
    b = DocumentBuilder.create()
    b.list(["x"], ListOptions(list_id="tmpl-list", kind="number"))
    doc = b.build()
    assert doc.lists["tmpl-list"].id == "tmpl-list"
    assert _para(doc.blocks[0]).style.list.list_id == "tmpl-list"
    assert any(w.code == "list-missing:tmpl-list" for w in b.warnings)




def test_lands_on_the_next_paragraph_injects_one_before_a_table_and_flushes_at_build() -> None:
    """
    "lands on the next paragraph, injects one before a table, and flushes at build"
    """
    doc = (
        DocumentBuilder.create()
        .paragraph("p1")
        .page_break()
        .paragraph("p2")
        .page_break()
        .table([["t"]])
        .page_break()
        .build()
    )
    assert _para(doc.blocks[1]).style.page_break_before is True
    # break before the table → injected empty paragraph carries it
    assert _para(doc.blocks[2]).style.page_break_before is True
    assert doc.blocks[3].kind == "table"
    # trailing break materializes
    assert _para(doc.blocks[4]).style.page_break_before is True




def test_composes_band_stories_including_variants() -> None:
    """
    "composes band stories including variants"
    """
    doc = (
        DocumentBuilder.create()
        .header(lambda h: h.paragraph("Acme Corp").align("right"))
        .footer(lambda f: f.paragraph("Page {page} of {pages}").align("center"))
        .header(
            lambda h: h.paragraph("First page only"), BandOptions(variant="first")
        )
        .build()
    )
    assert _para(doc.section.header[0]).runs[0].text == "Acme Corp"
    assert _para(doc.section.footer[0]).runs[0].text == "Page {page} of {pages}"
    assert _para(doc.section.header_first[0]).runs[0].text == "First page only"
    assert doc.section.header_even is None


def test_merges_page_setup_named_size_landscape_swap_partial_margins() -> None:
    """
    "merges page setup: named size, landscape swap, partial margins"
    """
    doc = (
        DocumentBuilder.create()
        .page_setup(
            PageSetup(
                page_size="A4",
                orientation="landscape",
                margins=Margins(top=48),
                page_number_start=5,
            )
        )
        .build()
    )
    assert doc.section.page_width_px == 1123
    assert doc.section.page_height_px == 794
    assert doc.section.margin_px.top == 48
    assert doc.section.margin_px.left == 96
    assert doc.section.page_number_start == 5




def test_style_registers_a_named_style_usable_by_with_style() -> None:
    """
    "style() registers a named style usable by with_style()"
    """
    doc = (
        DocumentBuilder.create()
        .style(
            NamedStyle(
                id="Brand",
                name="Brand",
                based_on="Normal",
                char={"color": "#123456", "bold": True},
                para={"align": "center"},
            )
        )
        .paragraph("hello")
        .with_style("Brand")
        .build()
    )
    p = _para(doc.blocks[0])
    assert p.style.named_style == "Brand"
    assert p.style.align == "center"
    assert p.runs[0].style.color == "#123456"




def test_returns_isolated_clones_the_builder_stays_usable() -> None:
    """
    "returns isolated clones; the builder stays usable"
    """
    b: DocumentBuilder = DocumentBuilder.create().paragraph("x").end()
    first = b.build()
    object.__setattr__(first.blocks[0].runs[0], "text", "mutated")
    second = b.build()
    assert second.blocks[0].runs[0].text == "x"
    b.paragraph("y")
    assert len(b.build().blocks) == 2
    assert len(first.blocks) == 1


def test_an_empty_build_still_has_a_caret_home() -> None:
    """
    "an empty build still has a caret home"
    """
    doc = DocumentBuilder.create().build()
    assert len(doc.blocks) == 1
    assert _para(doc.blocks[0]).runs[0].text == ""
