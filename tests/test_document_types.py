# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for document types."""

from __future__ import annotations

import dataclasses
from dataclasses import replace

import pytest
from unified_libs.math.math_ast import (
    MathFenced,
    MathFrac,
    MathIdent,
    MathScript,
    MathText,
    as_math_row,
    empty_math_row,
    is_empty_math_row,
    map_math_slots,
    math_slots,
    math_to_plain_text,
    walk_math,
)

from solidwriting.model import MISSING
from solidwriting.model.defaults import DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    AUTO_PARA_SPACING_PX,
    BAND_CONTAINERS,
    ColumnsSpec,
    Document,
    FieldDef,
    FieldSpecPage,
    LineNumbering,
    PageMargins,
    Paragraph,
    SectionBreak,
    SectionPatch,
    SectionProps,
)
from solidwriting.model.fields import (
    is_builtin_field,
    is_custom_field_instruction,
    parse_field_instruction,
)
from solidwriting.model.highlight import HIGHLIGHT_HEX, HIGHLIGHT_NAME
from solidwriting.model.lists import bullet_list_definition
from solidwriting.model.sections import effective_section, resolve_sections

# --- (implemented) ------------------------------------------------


class TestParseFieldInstruction:
    def test_splits_keyword_and_quoted_args(self) -> None:
        p = parse_field_instruction(' MYCHART "sales-2026" ')
        assert p.name == "MYCHART"
        assert p.args == ("sales-2026",)
        assert p.raw == ' MYCHART "sales-2026" '

    def test_uppercases_keyword_and_keeps_switches_as_args(self) -> None:
        p = parse_field_instruction(' toc \\o "1-3" \\h ')
        assert p.name == "TOC"
        assert p.args == ("\\o", "1-3", "\\h")

    def test_handles_bare_keyword_and_blank_instruction(self) -> None:
        assert parse_field_instruction(" PAGE ").name == "PAGE"
        assert parse_field_instruction("   ").name == ""


class TestIsBuiltinField:
    def test_accepts_builtins_case_insensitively_and_rejects_custom(self) -> None:
        for n in ("TOC", "page", "PageRef", "HYPERLINK", "ref"):
            assert is_builtin_field(n) is True
        for n in ("MYCHART", "WIDGET", "salesTable"):
            assert is_builtin_field(n) is False


class TestIsCustomFieldInstruction:
    def test_true_only_for_non_builtin_keyworded_instructions(self) -> None:
        assert is_custom_field_instruction(' MYCHART "x" ') is True
        assert is_custom_field_instruction(' TOC \\o "1-3" ') is False
        assert is_custom_field_instruction(" PAGEREF _Toc1 \\h ") is False
        assert is_custom_field_instruction("   ") is False





def _base_section() -> SectionProps:
    return SectionProps(
        page_width_px=816.0,
        page_height_px=1056.0,
        margin_px=PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0),
        columns=ColumnsSpec(count=2, gap_px=18.0),
        page_number_start=3,
        header_distance_px=50.0,
        line_numbering=LineNumbering(count_by=2),
        break_type="evenPage",
        header=(Paragraph(id="h", revision=0, runs=(), style=DEFAULT_PARA_STYLE),),
    )


class TestEffectiveSection:
    def test_absent_patch_fields_inherit_base_geometry(self) -> None:
        base = _base_section()
        out = effective_section(base, SectionPatch())
        assert out.page_width_px == 816.0
        assert out.page_height_px == 1056.0
        assert out.margin_px == base.margin_px

    def test_columns_tristate_missing_inherit_none_clear_value_overrides(self) -> None:
        base = _base_section()

        assert effective_section(base, SectionPatch()).columns == ColumnsSpec(
            count=2, gap_px=18.0
        )

        assert effective_section(base, SectionPatch(columns=None)).columns is None
        # A patch value overrides.
        spec = ColumnsSpec(count=3, gap_px=10.0)
        assert effective_section(base, SectionPatch(columns=spec)).columns == spec
        # Base without columns + MISSING → stays None.
        empty = replace(base, columns=None)
        assert effective_section(empty, SectionPatch()).columns is None

    def test_page_number_start_is_own_property_never_inherited(self) -> None:
        base = _base_section()  # page_number_start = 3
        assert effective_section(base, SectionPatch()).page_number_start is None
        assert effective_section(base, SectionPatch(page_number_start=7)).page_number_start == 7

    def test_line_numbering_is_own_property_never_inherited(self) -> None:
        base = _base_section()  # lineNumbering set on the base
        assert effective_section(base, SectionPatch()).line_numbering is None
        own = LineNumbering(count_by=5)
        assert effective_section(base, SectionPatch(line_numbering=own)).line_numbering == own

    def test_band_arrays_override_even_when_empty(self) -> None:
        base = _base_section()  # header band set on the base
        assert effective_section(base, SectionPatch()).header == base.header

        assert effective_section(base, SectionPatch(header=())).header == ()

    def test_patch_geometry_and_band_distances_override(self) -> None:
        out = effective_section(
            _base_section(),
            SectionPatch(page_width_px=612.0, header_distance_px=40.0),
        )
        assert out.page_width_px == 612.0
        assert out.header_distance_px == 40.0

    def test_break_type_is_never_copied(self) -> None:
        base = _base_section()  # break_type = "evenPage"
        out = effective_section(base, SectionPatch())
        # Mid-document sections carry their type on the section_break paragraph.
        assert out.break_type is None


class TestResolveSections:
    def test_splits_at_section_break_paragraphs(self) -> None:
        brk = Paragraph(
            id="p1",
            revision=0,
            runs=(),
            style=replace(
                DEFAULT_PARA_STYLE,
                section_break=SectionBreak(
                    type="nextPage", props=SectionPatch(page_number_start=1)
                ),
            ),
        )
        plain = Paragraph(id="p2", revision=0, runs=(), style=DEFAULT_PARA_STYLE)
        doc = Document(section=_base_section(), blocks=(brk, plain))
        sections = resolve_sections(doc)
        assert len(sections) == 2
        first, second = sections[0], sections[1]
        assert first.index == 0
        assert first.start_block == 0
        assert first.end_block == 0
        assert first.break_type == "nextPage"
        assert first.props.page_number_start == 1  # patch applied
        assert second.index == 1
        assert second.start_block == 1
        assert second.end_block == 1
        # Trailing body section keeps its own start type (doc.section.breakType).
        assert second.break_type == "evenPage"

    def test_trailing_section_defaults_to_next_page(self) -> None:
        base = replace(_base_section(), break_type=None)
        doc = Document(section=base, blocks=())
        sections = resolve_sections(doc)
        assert len(sections) == 1
        assert sections[0].break_type == "nextPage"
        assert sections[0].start_block == 0
        assert sections[0].end_block == -1





class TestMathHelpers:
    def test_empty_row_wrapping_and_identity(self) -> None:
        row = empty_math_row()
        assert row.children == ()
        assert is_empty_math_row(row) is True
        ident = MathIdent(text="x")
        assert is_empty_math_row(ident) is False
        wrapped = as_math_row(ident)
        assert wrapped.children == (ident,)
        assert as_math_row(wrapped) is wrapped  # already a row

    def test_math_slots_ordered_editable_sub_expressions(self) -> None:
        a, b = MathIdent(text="a"), MathIdent(text="b")
        frac = MathFrac(num=a, den=b)
        assert math_slots(frac) == (a, b)
        plus = MathText(text="+")
        script = MathScript(base=a, sub=b, sup=plus)
        assert math_slots(script) == (a, b, plus)
        assert math_slots(MathIdent(text="z")) == ()

    def test_map_math_slots_is_structural_and_immutable(self) -> None:
        a, b = MathIdent(text="a"), MathIdent(text="b")
        frac = MathFrac(num=a, den=b)
        mapped = map_math_slots(frac, lambda n: MathIdent(text="z"))
        assert isinstance(mapped, MathFrac)
        assert mapped.num == MathIdent(text="z")
        assert mapped.den == MathIdent(text="z")
        # The original is untouched (frozen structural map).
        assert frac.num == a
        assert frac.den == b

    def test_walk_math_visits_self_then_slots_depth_first(self) -> None:
        frac = MathFrac(num=MathIdent(text="a"), den=MathIdent(text="b"))
        seen: list[str] = []
        walk_math(frac, lambda n: seen.append(type(n).__name__))
        assert seen == ["MathFrac", "MathIdent", "MathIdent"]

    def test_math_to_plain_text_approximation(self) -> None:
        frac = MathFrac(num=MathIdent(text="a"), den=MathIdent(text="b"))
        assert math_to_plain_text(frac) == "a/b"
        fenced = MathFenced(open="(", close=")", child=MathIdent(text="x"))
        assert math_to_plain_text(fenced) == "(x)"





class TestHighlightVocabulary:
    def test_has_exactly_the_sixteen_word_highlight_colors(self) -> None:
        assert len(HIGHLIGHT_HEX) == 16
        assert HIGHLIGHT_HEX["darkBlue"] == "#000080"
        assert HIGHLIGHT_HEX["yellow"] == "#ffff00"
        assert HIGHLIGHT_HEX["white"] == "#ffffff"

    def test_inverse_map_round_trips_every_entry(self) -> None:
        assert len(HIGHLIGHT_NAME) == 16
        for name, hex_value in HIGHLIGHT_HEX.items():
            assert HIGHLIGHT_NAME[hex_value] == name





class TestDocumentModelTypes:
    def test_band_containers_are_the_six_margin_stories(self) -> None:
        assert BAND_CONTAINERS == (
            "header",
            "footer",
            "headerFirst",
            "headerEven",
            "footerFirst",
            "footerEven",
        )

    def test_auto_para_spacing_px_constant(self) -> None:
        assert AUTO_PARA_SPACING_PX == 14.0

    def test_paragraph_is_frozen_and_slotted(self) -> None:
        p = Paragraph(id="p", revision=0, runs=(), style=DEFAULT_PARA_STYLE)
        with pytest.raises(dataclasses.FrozenInstanceError):
            p.revision = 1  # type: ignore[misc]
        assert not hasattr(p, "__dict__")

    def test_section_patch_columns_is_tristate(self) -> None:

        assert SectionPatch().columns is MISSING
        assert SectionPatch(columns=None).columns is None

    def test_document_copies_record_dicts_on_construct(self) -> None:
        lists = {"b": bullet_list_definition("b", "•")}
        doc = Document(section=_base_section(), blocks=(), lists=lists)
        assert doc.lists is not lists  # copy-on-construct
        lists["extra"] = bullet_list_definition("x", "-")
        assert set(doc.lists) == {"b"}  # input mutation cannot leak in

    def test_document_record_fields_are_frozen(self) -> None:
        doc = Document(section=_base_section(), blocks=())
        with pytest.raises(dataclasses.FrozenInstanceError):
            doc.lists = {}  # type: ignore[misc]

    def test_field_def_built_in_and_custom(self) -> None:
        builtin = FieldDef(
            kind="builtin",
            id="f1",
            instruction=" PAGE ",
            name="PAGE",
            spec=FieldSpecPage(),
        )
        assert builtin.kind == "builtin"
        assert isinstance(builtin.spec, FieldSpecPage)
        custom = FieldDef(kind="custom", id="f2", instruction=' MYCHART "x" ', name="MYCHART")
        assert custom.spec is None
