# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for builder extended features."""

from __future__ import annotations

from solidwriting.formats.builder import (
    CellSpec,
    CreateOptions,
    DocumentBuilder,
    NamedStyle,
    SdtProps,
    StoryBuilder,
    TableOptions,
)
from solidwriting.formats.builder.story_builder import EquationOptions
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.export_pipeline import run_export
from solidwriting.model.document import (
    CellBorder,
    CellPreferredWidth,
    TableBorders,
    TableCondOverrides,
    TabStop,
)
from solidwriting.model.table_styles import TableCondProps, TableStyle

FRAC_ML = "<math><mfrac><mi>a</mi><mn>2</mn></mfrac></math>"




def test_equation_latex_appends_a_centered_display_equation_block() -> None:
    """
    "equation(latex) appends a centered display EquationBlock"
    """
    doc = (
        DocumentBuilder.create(CreateOptions(id_seed="eq"))
        .equation("\\frac{a}{2}", EquationOptions(align="right"))
        .build()
    )
    eq = next(b for b in doc.blocks if b.kind == "equation")
    assert eq.equation.display is True
    assert eq.align == "right"
    assert any(n.type == "frac" for n in eq.equation.root.children)


def test_equation_latex_scale_sets_a_clamped_uniform_scale_scale_1_is_omitted() -> None:
    """
    "equation(latex, {scale}) sets a clamped uniform scale; scale 1 is omitted"
    """
    doc = (
        DocumentBuilder.create()
        .equation("x", EquationOptions(scale=1.5))
        .equation("y", EquationOptions(scale=99))
        .equation("z", EquationOptions(scale=1))
        .build()
    )
    eqs = [b for b in doc.blocks if b.kind == "equation"]
    assert eqs[0].scale == 1.5
    assert eqs[1].scale == 4  # clamped to the max
    assert eqs[2].scale is None  # default size carries no field


def test_equation_mathml_builds_the_same_ast_from_a_mathml_string() -> None:
    """
    "equationMathml builds the same AST from a MathML string"
    """
    doc = DocumentBuilder.create().equation_mathml(FRAC_ML).build()
    eq = next(b for b in doc.blocks if b.kind == "equation")
    assert eq.equation.display is True
    assert any(n.type == "frac" for n in eq.equation.root.children)


def test_inline_equation_appends_a_u_fffc_run_carrying_an_inline_display_false_equation() -> None:
    """
    "inline_equation appends a U+FFFC run carrying an inline (display:false) equation"
    """
    doc = (
        DocumentBuilder.create()
        .paragraph("the identity ")
        .inline_equation("e^{i\\pi}+1=0")
        .text(".")
        .build()
    )
    runs = doc.blocks[0].runs
    eq_run = next(r for r in runs if r.style.equation)
    assert eq_run.text == "￼"
    assert eq_run.style.equation.display is False
    assert runs[-1].text == "."




def test_direction_rtl_sets_the_paragraph_base_direction() -> None:
    """
    "direction('rtl') sets the paragraph base direction"
    """
    doc = DocumentBuilder.create().paragraph("شلام").direction("rtl").build()
    assert doc.blocks[0].style.direction == "rtl"


def test_rtl_sets_the_per_run_w_rtl_flag_on_existing_and_later_runs() -> None:
    """
    "rtl() sets the per-run w:rtl flag on existing + later runs"
    """
    doc = DocumentBuilder.create().paragraph("a").rtl().text("b").build()
    runs = doc.blocks[0].runs
    assert all(r.style.rtl is True for r in runs)


def test_keep_together_and_outline_level_clamped_set_their_para_style_fields() -> None:
    """
    "keepTogether + outlineLevel (clamped) set their ParaStyle fields"
    """
    doc = DocumentBuilder.create().paragraph("h").keep_together().outline_level(99).build()
    assert doc.blocks[0].style.keep_lines_together is True
    assert doc.blocks[0].style.outline_level == 8


def test_contextual_spacing_sets_the_para_style_flag_and_clears_with_false() -> None:
    """
    "contextualSpacing() sets the ParaStyle flag (and clears with false)"
    """
    on = DocumentBuilder.create().paragraph("v").contextual_spacing().build()
    assert on.blocks[0].style.contextual_spacing is True
    off = DocumentBuilder.create().paragraph("v").contextual_spacing(False).build()
    assert off.blocks[0].style.contextual_spacing is False


def test_tab_stops_are_stored_sorted_by_position() -> None:
    """
    "tabStops are stored sorted by position"
    """
    doc = (
        DocumentBuilder.create()
        .paragraph("x")
        .tab_stops([TabStop(pos_px=300, align="right"), TabStop(pos_px=100, leader="dot")])
        .build()
    )
    stops = doc.blocks[0].style.tab_stops
    assert [s.pos_px for s in stops] == [100, 300]




def test_char_style_bakes_the_styles_char_and_sets_the_w_rstyle_reference() -> None:
    """
    "charStyle bakes the style's char AND sets the w:rStyle reference"
    """
    doc = (
        DocumentBuilder.create()
        .style(
            NamedStyle(
                id="Code",
                name="Code",
                type="character",
                char={"font_family": "Consolas, monospace", "color": "#a31515"},
                para={},
            )
        )
        .paragraph("x = 1")
        .char_style("Code")
        .build()
    )
    run = doc.blocks[0].runs[0]
    assert run.style.char_style_id == "Code"
    assert run.style.font_family == "Consolas, monospace"
    assert run.style.color == "#a31515"


def test_char_style_rejects_a_paragraph_style_w_rstyle_must_be_a_character_style() -> None:
    """
    "charStyle rejects a PARAGRAPH style (w:rStyle must be a character style)"
    """
    builder = DocumentBuilder.create().style(
        NamedStyle(id="Body", name="Body", type="paragraph", char={"color": "#111"}, para={})
    )
    builder.paragraph("x").char_style("Body")
    doc = builder.build()
    assert doc.blocks[0].runs[0].style.char_style_id is None
    assert any(w.code.startswith("char-style-invalid") for w in builder.warnings)




def test_preferred_width_and_width_mode_reach_the_model() -> None:
    """
    "preferredWidth + widthMode reach the model"
    """
    doc = (
        DocumentBuilder.create()
        .table(
            [[CellSpec(text="A", preferred_width=CellPreferredWidth(px=120, type="abs")), "B"]],
            TableOptions(width_mode="autofitContents"),
        )
        .build()
    )
    t = doc.blocks[0]
    assert t.width_mode == "autofitContents"
    assert t.rows[0].cells[0].preferred_width == CellPreferredWidth(px=120, type="abs")



GRID_STYLE = TableStyle(
    id="GridAccent",
    name="Grid Accent",
    conds={
        "wholeTable": TableCondProps(
            borders=TableBorders(
                top=CellBorder(color="#888888", width_px=1),
                bottom=CellBorder(color="#888888", width_px=1),
                left=CellBorder(color="#888888", width_px=1),
                right=CellBorder(color="#888888", width_px=1),
            )
        ),
        "firstRow": TableCondProps(shading="#1a1a2e", char={"bold": True, "color": "#ffffff"}),
        "band2Horz": TableCondProps(shading="#f1f3f4"),
    },
)


def test_registers_the_style_and_bakes_shading_onto_the_header_and_sets_the_reference() -> None:
    """
    "registers the style and bakes shading onto the header + sets the reference"
    """
    doc = (
        DocumentBuilder.create(CreateOptions(id_seed="ts"))
        .table_style(GRID_STYLE)
        .table([["H1", "H2"], ["a", "b"], ["c", "d"]], TableOptions(style_id="GridAccent"))
        .build()
    )
    assert doc.table_styles["GridAccent"] is not None
    t = doc.blocks[0]
    assert t.style_id == "GridAccent"
    assert t.cond_overrides == TableCondOverrides(first_row=True, band_rows=True)
    # Header row shading is baked (firstRow band active by default tblLook).
    assert t.rows[0].cells[0].shading == "#1a1a2e"
    # Banded body row (row index 2, second body row) gets band2Horz shading.
    assert t.rows[2].cells[0].shading == "#f1f3f4"
    # The header band's char (bold + white) is baked onto the cell content so it
    # renders headlessly, not just shipped in w:tblStyle.
    header_run = t.rows[0].cells[0].blocks[0].runs[0]
    assert header_run.style.bold is True
    assert header_run.style.color == "#ffffff"


def test_preserves_explicit_cell_formatting_over_the_band_but_defaults_pick_it_up() -> None:
    """
    "preserves explicit cell content formatting over the band, but defaults pick it up"
    """
    doc = (
        DocumentBuilder.create(CreateOptions(id_seed="tp"))
        .table_style(GRID_STYLE)
        .table(
            [[CellSpec(text="Red", style={"color": "#ff0000"}), "Plain"]],
            TableOptions(style_id="GridAccent"),
        )
        .build()
    )
    t = doc.blocks[0]
    explicit = t.rows[0].cells[0].blocks[0].runs[0]
    plain = t.rows[0].cells[1].blocks[0].runs[0]
    assert explicit.style.color == "#ff0000"  # explicit color kept over the band's white
    assert explicit.style.bold is True  # bold was default → band's bold applies
    assert plain.style.color == "#ffffff"  # default color → band's white applies


def test_style_preset_and_style_id_are_mutually_exclusive_style_id_wins_with_a_warning() -> None:
    """
    "style (preset) and styleId (real) are mutually exclusive - styleId wins with a warning"
    """
    builder = (
        DocumentBuilder.create(CreateOptions(id_seed="tx"))
        .table_style(GRID_STYLE)
        .table([["H"], ["x"]], TableOptions(style="headerBand", style_id="GridAccent"))
    )
    doc = builder.build()
    assert doc.blocks[0].style_id == "GridAccent"
    assert any(w.code == "table-style-conflict" for w in builder.warnings)


def test_an_unregistered_style_id_sets_the_expected_but_warns_and_bakes_nothing() -> None:
    """
    "an unregistered styleId sets the reference but warns and bakes nothing"
    """
    builder = DocumentBuilder.create().table([["x"]], TableOptions(style_id="Missing"))
    doc = builder.build()
    assert doc.blocks[0].style_id == "Missing"
    assert any(w.code.startswith("table-style-ref-missing") for w in builder.warnings)




def test_content_control_range_wraps_every_appended_block_in_a_block_level_sdt() -> None:
    """
    "contentControlRange wraps every appended block in a block-level SDT"
    """

    def fill(s: StoryBuilder) -> None:
        s.paragraph("inside one")
        s.paragraph("inside two")

    builder = (
        DocumentBuilder.create(CreateOptions(id_seed="cc"))
        .content_control_range(SdtProps(type="richText", alias="Editable", tag="region1"), fill)
        .paragraph("outside")
    )
    doc = builder.build()
    inside = [doc.blocks[0], doc.blocks[1]]
    sid = inside[0].sdt_path[0]
    assert all(p.sdt_path[0] == sid for p in inside)
    assert doc.sdts[sid] == SdtProps(type="richText", alias="Editable", tag="region1")
    # The block after the range is not wrapped.
    assert doc.blocks[2].sdt_path is None


def test_nested_ranges_compose_outer_inner_on_the_shared_blocks() -> None:
    """
    "nested ranges compose outer→inner on the shared blocks"
    """
    doc = (
        DocumentBuilder.create(CreateOptions(id_seed="cc2"))
        .content_control_range(
            SdtProps(type="richText", tag="outer"),
            lambda s: s.content_control_range(
                SdtProps(type="richText", tag="inner"), lambda s2: s2.paragraph("deep")
            ),
        )
        .build()
    )
    path = doc.blocks[0].sdt_path
    assert len(path) == 2
    assert doc.sdts[path[0]].tag == "outer"
    assert doc.sdts[path[1]].tag == "inner"




def test_a_built_block_equation_and_real_table_style_survive_export_import() -> None:
    """
    "a built block equation + real table style survive export → import"
    """
    install_measure_host()
    doc = (
        DocumentBuilder.create(CreateOptions(id_seed="rt"))
        .table_style(
            TableStyle(
                id="RT", name="RT", conds={"firstRow": TableCondProps(shading="#1a1a2e")}
            )
        )
        .equation("\\frac{a}{2}")
        .table([["H"], ["x"]], TableOptions(style_id="RT"))
        .build()
    )

    back = run_import(run_export(doc, "docx").bytes).doc

    eq = next(b for b in back.blocks if b.kind == "equation")
    assert any(n.type == "frac" for n in eq.equation.root.children)
    t = next(b for b in back.blocks if b.kind == "table")
    assert t.style_id == "RT"
    assert back.table_styles["RT"] is not None
