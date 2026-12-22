# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for builder features."""

from __future__ import annotations

from datetime import datetime

from solidwriting.formats.builder import (
    CellSpec,
    CreateOptions,
    DocumentBuilder,
    ListDefinitionSpec,
    ListOptions,
    RowBuilder,
    SectionBreakOptions,
    TableOptions,
    TableStylePreset,
)
from solidwriting.formats.builder.document_builder import Columns
from solidwriting.formats.builder.paragraph_builder import EffectsOptions
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    BookmarkRange,
    CellBorder,
    ColumnsSpec,
    FieldSpecPage,
    FieldSpecPageRef,
    FieldSpecRef,
    ParaListRef,
    TableBorders,
)
from solidwriting.model.field_eval import format_field_date
from solidwriting.model.position import DocPosition
from solidwriting.model.sdt import SdtListItem
from solidwriting.model.table_styles import TableCondProps, TableStyle

NOW = datetime(2026, 6, 16, 14, 30)  # 2026-06-16 14:30 local




def test_page_field_emits_a_page_token_tagged_with_a_builtin_page_field_def() -> None:
    """
    "pageField emits a {page} token tagged with a builtin PAGE field def"
    """
    doc = DocumentBuilder.create(CreateOptions(id_seed="t")).paragraph("p. ").page_field().build()
    tok = next(r for r in doc.blocks[0].runs if r.text == "{page}")
    assert tok.style.field_id is not None
    def_ = doc.fields[tok.style.field_id]
    assert def_.kind == "builtin"
    assert def_.spec == FieldSpecPage()
    assert "PAGE" in def_.instruction


def test_page_field_roman_uses_the_page_roman_token() -> None:
    """
    "pageField(roman) uses the {page:roman} token"
    """
    doc = DocumentBuilder.create().paragraph().page_field("roman").build()
    assert doc.blocks[0].runs[0].text == "{page:roman}"


def test_date_field_materializes_via_the_shared_formatter_deterministic_now() -> None:
    """
    "dateField materializes via the shared formatter (deterministic now)"
    """
    doc = DocumentBuilder.create().paragraph().date_field("MMMM d, yyyy", now=NOW).build()
    assert doc.blocks[0].runs[0].text == format_field_date(NOW, "MMMM d, yyyy")


def test_if_field_materializes_the_chosen_plain_text_branch() -> None:
    """
    "ifField materializes the chosen plain-text branch"
    """
    doc = DocumentBuilder.create().paragraph().if_field("2", ">", "1", "held", "nope").build()
    run = doc.blocks[0].runs[0]
    assert run.text == "held"
    assert doc.fields[run.style.field_id].spec.type == "IF"


def test_custom_field_registers_a_non_builtin_field_with_a_verbatim_instruction() -> None:
    """
    "customField registers a non-builtin field with a verbatim instruction"
    """
    doc = DocumentBuilder.create().paragraph().custom_field(" SEQ Figure ", "3", name="SEQ").build()
    def_ = doc.fields[doc.blocks[0].runs[0].style.field_id]
    assert def_.kind == "custom"
    assert def_.name == "SEQ"
    assert def_.spec is None


def test_cross_reference_emits_a_typed_pageref_field_over_a_bookmark() -> None:
    """
    "crossReference emits a typed PAGEREF field over a bookmark"
    """
    doc = DocumentBuilder.create().paragraph().cross_reference("intro", kind="pageRef").build()
    def_ = doc.fields[doc.blocks[0].runs[0].style.field_id]
    assert def_.kind == "builtin"
    assert def_.spec == FieldSpecPageRef(bookmark="intro")
    # exact: `intro2` must not satisfy it
    assert def_.instruction.strip() == "PAGEREF intro \\h"


def test_cross_reference_defaults_to_a_typed_ref_field() -> None:
    """
    "crossReference defaults to a typed REF field"
    """
    doc = DocumentBuilder.create().paragraph().cross_reference("intro").build()
    def_ = doc.fields[doc.blocks[0].runs[0].style.field_id]
    assert def_.kind == "builtin"
    assert def_.spec == FieldSpecRef(bookmark="intro")




def test_dropdown_registers_sdt_props_and_tags_the_run() -> None:
    """
    "dropDown registers SdtProps and tags the run"
    """
    doc = (
        DocumentBuilder.create()
        .paragraph()
        .drop_down(
            "One",
            [SdtListItem(display="One", value="1"), SdtListItem(display="Two", value="2")],
            alias="Choice",
        )
        .build()
    )
    run = doc.blocks[0].runs[0]
    assert run.text == "One"
    props = doc.sdts[run.style.sdt_path[-1]]
    assert props.type == "dropDown"
    assert len(props.list_items) == 2
    assert props.alias == "Choice"


def test_checkbox_glyph_reflects_the_checked_state() -> None:
    """
    "checkbox glyph reflects the checked state"
    """
    doc = DocumentBuilder.create().paragraph().checkbox(True).checkbox(False).build()
    a, b = doc.blocks[0].runs[0], doc.blocks[0].runs[1]
    assert a.text == "☒"
    assert b.text == "☐"




def test_superscript_subscript_letter_spacing_hidden_patch_the_run_style() -> None:
    """
    "superscript/subscript/letterSpacing/hidden patch the run style"
    """
    doc = (
        DocumentBuilder.create()
        .paragraph()
        .text("x")
        .superscript()
        .paragraph()
        .text("y")
        .letter_spacing(2)
        .hidden()
        .build()
    )
    assert doc.blocks[0].runs[0].style.vertical_align == "super"
    assert doc.blocks[1].runs[0].style.letter_spacing_px == 2
    assert doc.blocks[1].runs[0].style.hidden is True


def test_toggling_superscript_off_clears_it() -> None:
    """
    "toggling superscript off clears it"
    """
    doc = DocumentBuilder.create().paragraph().text("x").superscript().superscript(False).build()
    assert doc.blocks[0].runs[0].style.vertical_align is None


def test_caps_small_caps_patch_the_run_style_off_writes_an_explicit_false_override() -> None:
    """
    "caps/smallCaps patch the run style; off writes an explicit false override"
    """
    doc = (
        DocumentBuilder.create()
        .paragraph()
        .text("a")
        .caps()
        .paragraph()
        .text("b")
        .small_caps()
        .paragraph()
        .text("c")
        .caps()
        .caps(False)
        .build()
    )
    assert doc.blocks[0].runs[0].style.caps is True
    assert doc.blocks[1].runs[0].style.small_caps is True
    # Explicit OFF (not deletion) so it can clear inherited casing - w:caps="0".
    assert doc.blocks[2].runs[0].style.caps is False




def test_auto_numbers_markers_and_registers_note_bodies() -> None:
    """
    "auto-numbers markers and registers note bodies"
    """
    doc = (
        DocumentBuilder.create()
        .paragraph("First")
        .footnote("first note")
        .paragraph("Second")
        .footnote(lambda s: s.paragraph("a").paragraph("b"))
        .build()
    )
    m1 = next(r for r in doc.blocks[0].runs if r.style.footnote_ref)
    m2 = next(r for r in doc.blocks[1].runs if r.style.footnote_ref)
    assert m1.text == "1"
    assert m2.text == "2"
    assert m1.style.vertical_align == "super"
    assert len(doc.footnotes[m1.style.footnote_ref]) == 1
    assert len(doc.footnotes[m2.style.footnote_ref]) == 2  # multi-paragraph callback




def test_bookmark_spans_exactly_the_appended_runs_offsets() -> None:
    """
    "bookmark spans exactly the appended run's offsets"
    """
    doc = (
        DocumentBuilder.create()
        .paragraph("hello ")
        .bookmark("mark", "TARGET")
        .text(" tail")
        .build()
    )
    p = doc.blocks[0]
    assert doc.bookmarks["mark"] == BookmarkRange(
        start=DocPosition(block_id=p.id, offset=6),
        end=DocPosition(block_id=p.id, offset=12),
    )


def test_bookmark_range_spans_the_paragraphs_the_callback_adds() -> None:
    """
    "bookmarkRange spans the paragraphs the callback adds"
    """
    doc = (
        DocumentBuilder.create()
        .paragraph("before")
        .bookmark_range("sec", lambda s: s.paragraph("one").paragraph("two and a bit"))
        .paragraph("after")
        .build()
    )
    one = next(p for p in doc.blocks if p.runs[0].text == "one")
    two = next(p for p in doc.blocks if p.runs[0].text == "two and a bit")
    assert doc.bookmarks["sec"].start == DocPosition(block_id=one.id, offset=0)
    assert doc.bookmarks["sec"].end == DocPosition(block_id=two.id, offset=len("two and a bit"))




def test_collects_headings_added_after_the_call_and_replaces_the_anchor() -> None:
    """
    "collects headings added AFTER the call and replaces the anchor"
    """
    b = (
        DocumentBuilder.create(CreateOptions(id_seed="t"))
        .table_of_contents()
        .paragraph("Alpha")
        .with_style("Heading1")
        .paragraph("Beta")
        .with_style("Heading2")
        .paragraph("body")
    )
    doc = b.build()
    entries = [p for p in doc.blocks if p.style.toc_entry]
    assert ["".join(r.text for r in p.runs) for p in entries] == ["Alpha", "Beta"]
    assert "TOC" in doc.toc_instruction
    # anchor placeholder is gone (replaced by the entries)
    assert not any(
        p.id == doc.toc_anchor_block_id and not p.style.toc_entry for p in doc.blocks
    )
    # idempotent: a second build regenerates identically
    doc2 = b.build()
    assert len([p for p in doc2.blocks if p.style.toc_entry]) == 2


def test_no_headings_does_not_crash_leaves_a_paragraph() -> None:
    """
    "no headings → does not crash, leaves a paragraph"
    """
    doc = DocumentBuilder.create().table_of_contents().paragraph("plain").build()
    assert len(doc.blocks) > 0




def test_section_break_sets_the_break_and_column_patch_on_the_last_paragraph() -> None:
    """
    "sectionBreak sets the break + column patch on the last paragraph"
    """
    doc = (
        DocumentBuilder.create()
        .paragraph("section one")
        .section_break(SectionBreakOptions(columns=Columns(count=2), page_number_start=1))
        .paragraph("section two")
        .build()
    )
    br = doc.blocks[0].style.section_break
    assert br.type == "nextPage"
    assert br.props.columns == ColumnsSpec(count=2, gap_px=48)
    assert br.props.page_number_start == 1


def test_column_break_sets_column_break_before_on_the_next_paragraph() -> None:
    """
    "columnBreak sets columnBreakBefore on the next paragraph"
    """
    doc = DocumentBuilder.create().paragraph("a").column_break().paragraph("b").build()
    assert doc.blocks[0].style.column_break_before is None
    assert doc.blocks[1].style.column_break_before is True




def test_default_style_makes_later_content_inherit_the_chosen_style() -> None:
    """
    "defaultStyle makes later content inherit the chosen style"
    """
    doc = DocumentBuilder.create().default_style("Heading1").paragraph("x").build()
    assert doc.blocks[0].runs[0].style.bold is True  # Heading1 char
    assert doc.blocks[0].runs[0].style.font_size_px == 24


def test_list_definition_registers_a_custom_numbered_list_referenced_by_id() -> None:
    """
    "listDefinition registers a custom numbered list referenced by id"
    """
    b = DocumentBuilder.create().list_definition(
        "rom", ListDefinitionSpec(kind="number", format="upperRoman")
    )
    b.paragraph("intro").list(["one", "two"], ListOptions(list_id="rom"))
    doc = b.build()
    assert doc.lists["rom"].levels[0].format == "upperRoman"
    assert not any(w.code.startswith("list-missing") for w in b.warnings)


def test_list_item_sets_per_paragraph_list_membership_on_a_rich_paragraph() -> None:
    """
    "listItem sets per-paragraph list membership on a rich paragraph"
    """
    b = DocumentBuilder.create().list_definition(
        "todo", ListDefinitionSpec(kind="bullet", char="☐")
    )
    b.paragraph().list_item("todo", 1).text("do ", {"italic": True}).text("this", {"bold": True})
    doc = b.build()
    assert doc.blocks[0].style.list == ParaListRef(list_id="todo", level=1)
    assert doc.blocks[0].runs[1].style.bold is True  # rich formatting preserved
    assert not any(w.code.startswith("list-missing") for w in b.warnings)


def test_list_item_clamps_the_level_to_0_8_and_warns_on_an_unknown_list_id() -> None:
    """
    "listItem clamps the level to 0..8 and warns on an unknown list id"
    """
    b = DocumentBuilder.create()
    b.paragraph("x").list_item("ghost", 42)
    doc = b.build()
    assert doc.blocks[0].style.list == ParaListRef(list_id="ghost", level=8)
    assert doc.lists["ghost"] is not None  # default definition registered under the id
    assert any(w.code == "list-missing:ghost" for w in b.warnings)




def test_applies_header_styling_borders_and_shading_explicit_cell_wins_unknown_warns() -> None:
    """
    "applies header styling, borders and shading; explicit cell wins; unknown warns"
    """
    b = DocumentBuilder.create().table_style_preset(
        "brand",
        TableStylePreset(
            header_row=True,
            header_shading="#001a66",
            header_char={"color": "#ffffff"},
            borders=TableBorders(top=CellBorder(color="#ccc", width_px=1)),
        ),
    )
    b.table(
        [
            ["H1", "H2"],
            [CellSpec(text="own", shading="#eee"), "plain"],
        ],
        TableOptions(style="brand"),
    )
    t = b.build().blocks[0]
    header, body = t.rows
    assert header.cells[0].shading == "#001a66"  # header shading
    assert header.cells[0].blocks[0].runs[0].style.color == "#ffffff"  # header char
    assert header.cells[0].blocks[0].runs[0].style.bold is True
    assert body.cells[0].shading == "#eee"  # explicit CellSpec shading wins
    assert body.cells[0].borders is not None  # preset borders fill in
    assert body.cells[1].borders is not None

    b.table([["x"]], TableOptions(style="ghost"))
    assert any(w.code == "table-style-missing:ghost" for w in b.warnings)




def test_preserves_a_pinned_default_cell_color_while_unset_cells_pick_up_the_band() -> None:
    """
    "preserves a cell color explicitly set to the default while unset cells pick up the band"
    """
    default_color = DEFAULT_CHAR_STYLE.color  # the builder's resolved default text color
    b = DocumentBuilder.create().table_style(
        TableStyle(
            id="Hdr",
            name="Hdr",
            # header band recolors text white
            conds={"firstRow": TableCondProps(char={"color": "#ffffff"})},
        )
    )
    b.table(
        [[CellSpec(text="pinned", style={"color": default_color}), "auto"]],
        TableOptions(style_id="Hdr"),
    )
    header = b.build().blocks[0].rows[0]
    # Author explicitly pinned the default color → the band must NOT override it.
    assert header.cells[0].blocks[0].runs[0].style.color == default_color
    # No explicit color → genuinely default-valued → the band's white wins.
    assert header.cells[1].blocks[0].runs[0].style.color == "#ffffff"


# Real table-style content bake - callback-cell provenance


def test_preserves_a_callback_run_color_set_to_the_default_against_the_band() -> None:
    """
    "preserves a callback run color set to the default while an unset cell picks up the band"
    """
    default_color = DEFAULT_CHAR_STYLE.color  # the builder's resolved default text color
    b = DocumentBuilder.create().table_style(
        TableStyle(
            id="Hdr",
            name="Hdr",
            conds={"firstRow": TableCondProps(char={"color": "#ffffff"})},
        )
    )

    def build_row(r: RowBuilder) -> None:
        r.cell(lambda s: s.paragraph("pinned", {"color": default_color}))  # explicit equals default
        r.cell(lambda s: s.paragraph("auto"))  # no explicit color

    b.table(lambda t: t.row(build_row), TableOptions(style_id="Hdr"))
    header = b.build().blocks[0].rows[0]
    # Author explicitly pinned the default color in a callback cell → band must NOT override it.
    assert header.cells[0].blocks[0].runs[0].style.color == default_color
    # No explicit color → genuinely default-valued → the band's white wins.
    assert header.cells[1].blocks[0].runs[0].style.color == "#ffffff"


def test_preserves_a_callback_run_color_pinned_via_color_against_the_band() -> None:
    """
    "preserves a callback run color pinned via .color() against the band"
    """
    default_color = DEFAULT_CHAR_STYLE.color
    b = DocumentBuilder.create().table_style(
        TableStyle(
            id="Hdr",
            name="Hdr",
            conds={"firstRow": TableCondProps(char={"color": "#ffffff"})},
        )
    )
    b.table(
        # direct-formatting API
        lambda t: t.row(lambda r: r.cell(lambda s: s.paragraph("pinned").color(default_color))),
        TableOptions(style_id="Hdr"),
    )
    header = b.build().blocks[0].rows[0]
    assert header.cells[0].blocks[0].runs[0].style.color == default_color


def test_preserves_a_callback_paragraph_align_set_to_the_default_against_the_band() -> None:
    """
    "preserves a callback paragraph align set to the default while an unset cell picks up the band"
    """
    default_align = DEFAULT_PARA_STYLE.align  # resolved default align
    b = DocumentBuilder.create().table_style(
        TableStyle(
            id="Align",
            name="Align",
            # header band centers text
            conds={"firstRow": TableCondProps(para={"align": "center"})},
        )
    )

    def build_row(r: RowBuilder) -> None:
        # Explicit alignment equals the default.
        r.cell(lambda s: s.paragraph("pinned").align(default_align))
        r.cell(lambda s: s.paragraph("auto"))  # no explicit align

    b.table(lambda t: t.row(build_row), TableOptions(style_id="Align"))
    header = b.build().blocks[0].rows[0]
    # Author explicitly pinned the default align → band must NOT override it.
    assert header.cells[0].blocks[0].style.align == default_align
    # No explicit align → genuinely default-valued → the band's center wins.
    assert header.cells[1].blocks[0].style.align == "center"




def test_applies_every_effect_onto_the_paragraphs_runs() -> None:
    """
    "applies every effect onto the paragraph's runs"
    """
    doc = (
        DocumentBuilder.create(CreateOptions(id_seed="t"))
        .paragraph("fx")
        .effects(
            EffectsOptions(
                double_strikethrough=True,
                position_px=4,
                width_scale_pct=150,
                kerning_min_px=12,
                emphasis_mark="dot",
                outline=True,
                shadow=True,
                emboss=True,
                imprint=True,
                border=CellBorder(color="#1a73e8", width_px=1),
                fit_text_px=60,
            )
        )
        .build()
    )
    s = doc.blocks[0].runs[0].style
    assert s.double_strikethrough is True
    assert s.position_px == 4
    assert s.width_scale_pct == 150
    assert s.kerning_min_px == 12
    assert s.emphasis_mark == "dot"
    assert s.outline is True
    assert s.shadow is True
    assert s.emboss is True
    assert s.imprint is True
    assert s.run_border == CellBorder(color="#1a73e8", width_px=1)
    assert s.fit_text_px == 60


def test_warns_and_ignores_out_of_range_width_scale_pct_and_non_positive_fit_text_px() -> None:
    """
    "warns and ignores an out-of-range widthScalePct and a non-positive fitTextPx"
    """
    # Warn-and-continue (not throw) - the builder's uniform invalid-input contract.
    def check(effects: EffectsOptions, code: str, field: str) -> None:
        b = DocumentBuilder.create()
        doc = b.paragraph("x").effects(effects).build()
        assert any(w.code == code for w in b.warnings)
        assert getattr(doc.blocks[0].runs[0].style, field) is None

    check(EffectsOptions(width_scale_pct=0), "effects-width-scale-invalid", "width_scale_pct")
    check(EffectsOptions(width_scale_pct=700), "effects-width-scale-invalid", "width_scale_pct")
    check(EffectsOptions(fit_text_px=0), "effects-fit-text-invalid", "fit_text_px")
    check(EffectsOptions(fit_text_px=-1), "effects-fit-text-invalid", "fit_text_px")
