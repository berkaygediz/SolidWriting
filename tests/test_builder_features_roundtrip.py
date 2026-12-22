# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for builder features roundtrip."""

from __future__ import annotations

from datetime import datetime

from solidwriting.formats.builder import (
    CellSpec,
    CreateOptions,
    DocumentBuilder,
    ListDefinitionSpec,
    ListOptions,
    NamedStyle,
    SectionBreakOptions,
    SpacingOptions,
    TableOptions,
    TableStylePreset,
)
from solidwriting.formats.builder.document_builder import Columns
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.export_pipeline import run_export
from solidwriting.model.document import (
    AUTO_PARA_SPACING_PX,
    CellBorder,
    Document,
    FieldDef,
    ParaBorders,
    TabStop,
)
from solidwriting.model.sdt import SdtListItem

NOW = datetime(2026, 6, 16, 9, 0)


def _build_sample() -> Document:
    return (
        DocumentBuilder.create(CreateOptions(id_seed="rt"))
        .table_style_preset(
            "brand",
            TableStylePreset(
                header_row=True,
                header_shading="#1a73e8",
                header_char={"color": "#fff"},
            ),
        )
        .list_definition("rom", ListDefinitionSpec(kind="number", format="upperRoman"))
        .table_of_contents()
        .paragraph("Overview")
        .with_style("Heading1")
        .paragraph("Generated ")
        .date_field("MMMM d, yyyy", now=NOW)
        .text(", page ")
        .page_field()
        .paragraph("See ")
        .bookmark("intro", "the intro")
        .text(" — refer to ")
        .cross_reference("intro")
        .text(" on page ")
        .cross_reference("intro", kind="pageRef")
        .paragraph("Pick: ")
        .drop_down(
            "One",
            [SdtListItem(display="One", value="1"), SdtListItem(display="Two", value="2")],
            alias="Choice",
        )
        .paragraph("With a footnote")
        .footnote("a builder-authored footnote")
        .paragraph("Details")
        .with_style("Heading2")
        .list(["First", "Second"], ListOptions(list_id="rom"))
        .section_break(SectionBreakOptions(columns=Columns(count=2)))
        .paragraph("Two-column section body.")
        .table([["H1", "H2"], ["a", "b"]], TableOptions(style="brand"))
        .build()
    )


def _field_type(d: FieldDef) -> str:
    if d.kind != "builtin":
        return "custom"
    return f"builtin:{'absent' if d.spec is None else d.spec.type}"




def test_preserves_fields_content_controls_footnotes_bookmarks_and_the_toc_field() -> None:
    """
    "preserves fields, content controls, footnotes, bookmarks and the TOC field"
    """
    install_measure_host()
    doc = _build_sample()
    # Sanity: the built doc actually has the features.
    assert len(doc.fields or {}) >= 4  # DATE + PAGE + REF + PAGEREF
    assert len(doc.sdts or {}) == 1
    assert len(doc.footnotes or {}) == 1
    assert len(doc.bookmarks or {}) >= 1
    assert "TOC" in doc.toc_instruction

    back = run_import(run_export(doc, "docx").bytes).doc

    field_types = [_field_type(d) for d in (back.fields or {}).values()]
    assert "builtin:DATE" in field_types
    assert "builtin:PAGE" in field_types
    assert "builtin:REF" in field_types  # cross-reference (text) survives
    assert "builtin:PAGEREF" in field_types  # cross-reference (page) survives
    # The REF/PAGEREF fields target exactly `intro` - asserted on the parsed spec,
    # not a substring of the instruction, so a stray `intro2` can't satisfy it. The
    # length check keeps the filter from passing vacuously on an empty list.
    specs = [
        d.spec
        for d in (back.fields or {}).values()
        if d.spec is not None and d.spec.type in ("REF", "PAGEREF")
    ]
    xref_targets = [s.bookmark for s in specs]
    assert len(xref_targets) >= 2  # the REF and the PAGEREF
    assert set(xref_targets) == {"intro"}
    assert len(back.sdts or {}) == 1  # dropdown control survives
    assert len(back.footnotes or {}) == 1  # footnote survives
    assert len(back.bookmarks or {}) >= 1  # bookmark survives
    assert "TOC" in back.toc_instruction  # live TOC field round-trips
    # The TOC entries re-import as marked tocEntry paragraphs.
    toc_entries = [b for b in back.blocks if b.kind == "paragraph" and b.style.toc_entry]
    assert len(toc_entries) >= 2


def test_preserves_an_explicit_shading_clear_against_a_shaded_named_style() -> None:
    """
    "preserves an explicit shading clear against a shaded named style"
    """
    install_measure_host()
    doc = (
        DocumentBuilder.create(CreateOptions(id_seed="shd"))
        .style(
            NamedStyle(
                id="Callout",
                name="Callout",
                type="paragraph",
                char={},
                para={"shading": "#d9ead3"},
            )
        )
        .paragraph("inherits the callout fill")
        .with_style("Callout")
        .paragraph("clears the callout fill")
        .with_style("Callout")
        .clear_shading()
        .build()
    )

    # The builder bakes the style fill onto the first paragraph and marks the second cleared.
    built = [b for b in doc.blocks if b.kind == "paragraph"]
    assert built[0].style.shading == "#d9ead3"
    assert built[1].style.shading is None
    assert built[1].style.shading_cleared is True

    back = run_import(run_export(doc, "docx").bytes).doc
    paras = [b for b in back.blocks if b.kind == "paragraph"]
    assert paras[0].style.shading == "#d9ead3"  # still inherits the fill
    assert paras[1].style.shading is None  # clear survived - the fill did NOT return
    assert paras[1].style.shading_cleared is True


def test_keeps_shading_and_the_clear_marker_mutually_exclusive_across_builder_order() -> None:
    """
    "keeps shading and the clear marker mutually exclusive across builder order"
    """
    doc = (
        DocumentBuilder.create(CreateOptions(id_seed="shd2"))
        .style(
            NamedStyle(
                id="Callout",
                name="Callout",
                type="paragraph",
                char={},
                para={"shading": "#d9ead3"},
            )
        )
        # clearShading THEN with_style: the later style's fill wins, the stale marker is dropped.
        .paragraph("a")
        .clear_shading()
        .with_style("Callout")
        # with_style THEN clearShading: the later clear wins, the style fill is dropped.
        .paragraph("b")
        .with_style("Callout")
        .clear_shading()
        .build()
    )
    p = [b for b in doc.blocks if b.kind == "paragraph"]
    assert p[0].style.shading == "#d9ead3"
    assert p[0].style.shading_cleared is None
    assert p[1].style.shading is None
    assert p[1].style.shading_cleared is True


def test_preserves_a_cell_shading_clear_against_a_table_level_fill() -> None:
    """
    "preserves a cell shading clear against a table-level fill"
    """
    install_measure_host()
    doc = (
        DocumentBuilder.create(CreateOptions(id_seed="cellshd"))
        # Table default shading #eeeeee; the first cell explicitly clears it.
        .table(
            [[CellSpec(text="cleared", shading_cleared=True), "inherits"]],
            TableOptions(shading="#eeeeee"),
        )
        .build()
    )
    t0 = next(b for b in doc.blocks if b.kind == "table")
    # The cleared cell does NOT pick up the table default; the sibling does.
    assert t0.rows[0].cells[0].shading is None
    assert t0.rows[0].cells[0].shading_cleared is True
    assert t0.rows[0].cells[1].shading == "#eeeeee"

    back = run_import(run_export(doc, "docx").bytes).doc
    t = next(b for b in back.blocks if b.kind == "table")
    assert t.rows[0].cells[0].shading is None  # clear survived
    assert t.rows[0].cells[0].shading_cleared is True
    assert t.rows[0].cells[1].shading == "#eeeeee"  # sibling still shaded


def test_preserves_a_paragraph_border_box_clear_against_a_boxed_named_style() -> None:
    """
    "preserves a paragraph border-box clear against a boxed named style"
    """
    install_measure_host()
    box = ParaBorders(
        top=CellBorder(color="#1a73e8", width_px=2),
        bottom=CellBorder(color="#1a73e8", width_px=2),
    )
    doc = (
        DocumentBuilder.create(CreateOptions(id_seed="pbdr"))
        .style(
            NamedStyle(
                id="Boxed",
                name="Boxed",
                type="paragraph",
                char={},
                para={"borders": box},
            )
        )
        .paragraph("keeps the box")
        .with_style("Boxed")
        .paragraph("clears the box")
        .with_style("Boxed")
        .clear_borders()
        .build()
    )
    p0 = [b for b in doc.blocks if b.kind == "paragraph"]
    assert p0[0].style.borders is not None
    assert p0[1].style.borders is None
    assert p0[1].style.borders_cleared is True

    back = run_import(run_export(doc, "docx").bytes).doc
    p = [b for b in back.blocks if b.kind == "paragraph"]
    assert p[0].style.borders is not None  # still inherits the box
    assert p[1].style.borders is None  # clear survived
    assert p[1].style.borders_cleared is True


def test_preserves_a_cleared_tab_stop_against_a_tabbed_named_style() -> None:
    """
    "preserves a cleared tab stop against a tabbed named style"
    """
    install_measure_host()
    doc = (
        DocumentBuilder.create(CreateOptions(id_seed="tab"))
        .style(
            NamedStyle(
                id="Tabbed",
                name="Tabbed",
                type="paragraph",
                char={},
                para={"tab_stops": [TabStop(pos_px=96)]},
            )
        )
        .paragraph("keeps the tab")
        .with_style("Tabbed")
        .paragraph("clears the tab")
        .with_style("Tabbed")
        .tab_stops([TabStop(pos_px=96, cleared=True)])
        .build()
    )
    p0 = [b for b in doc.blocks if b.kind == "paragraph"]
    assert list(p0[0].style.tab_stops) == [TabStop(pos_px=96)]
    assert list(p0[1].style.tab_stops) == [TabStop(pos_px=96, cleared=True)]

    back = run_import(run_export(doc, "docx").bytes).doc
    p = [b for b in back.blocks if b.kind == "paragraph"]
    assert any(not t.cleared and round(t.pos_px) == 96 for t in (p[0].style.tab_stops or []))
    cleared = p[1].style.tab_stops or []
    assert any(t.cleared and round(t.pos_px) == 96 for t in cleared)  # clear survived
    assert not any(not t.cleared and round(t.pos_px) == 96 for t in cleared)


def test_preserves_a_run_highlight_clear_against_a_highlighted_character_style() -> None:
    """
    "preserves a run highlight clear against a highlighted character style"
    """
    install_measure_host()
    doc = (
        DocumentBuilder.create(CreateOptions(id_seed="hl"))
        .style(
            NamedStyle(
                id="HL",
                name="Marker",
                type="character",
                char={"highlight_color": "#ffff00"},
                para={},
            )
        )
        .paragraph("")
        .text("inherits", {"char_style_id": "HL"})
        .paragraph("")
        .text("cleared", {"char_style_id": "HL"})
        .clear_highlight()
        .build()
    )
    built = [b for b in doc.blocks if b.kind == "paragraph"]
    assert built[1].runs[0].style.highlight_cleared is True

    back = run_import(run_export(doc, "docx").bytes).doc
    p = [b for b in back.blocks if b.kind == "paragraph"]
    assert p[0].runs[0].style.highlight_color is not None  # inherits the style highlight
    assert p[1].runs[0].style.highlight_color is None  # clear survived
    assert p[1].runs[0].style.highlight_cleared is True


def test_preserves_paragraph_auto_spacing() -> None:
    """
    "preserves paragraph auto-spacing"
    """
    install_measure_host()
    doc = (
        DocumentBuilder.create(CreateOptions(id_seed="auto"))
        .paragraph("autospaced")
        .spacing(SpacingOptions(before_auto=True, after_auto=True))
        .build()
    )
    built = next(b for b in doc.blocks if b.kind == "paragraph")
    assert built.style.space_before_auto is True
    assert built.style.space_before_px == AUTO_PARA_SPACING_PX

    back = run_import(run_export(doc, "docx").bytes).doc
    p = next(b for b in back.blocks if b.kind == "paragraph")
    assert p.style.space_before_auto is True
    assert p.style.space_after_auto is True
    assert p.style.space_before_px == AUTO_PARA_SPACING_PX
