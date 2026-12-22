# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for text."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

import pytest
from unified_libs.unicode_text.utf16 import u16_len

import solidwriting.model.text as text_module
from solidwriting.model.document import (
    Block,
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    ShapeBlock,
    ShapeGeometry,
    ShapeTextBody,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.ops import InsertTextOp, apply_op
from solidwriting.model.position import DocPosition
from solidwriting.model.text import (
    BandLocation,
    CellLocation,
    FootnoteLocation,
    ShapeLocation,
    TopLocation,
    _para_scan_stats,
    band_paragraphs,
    block_by_id,
    block_exists,
    block_index_of,
    body_paragraphs,
    first_navigable_paragraph,
    is_hidden_paragraph,
    is_in_cell,
    locate_paragraph,
    navigable_band_paragraphs,
    navigable_paragraphs,
    next_grapheme,
    next_word_end,
    paragraph_at,
    paragraphs_of,
    prev_grapheme,
    prev_word_start,
    replace_paragraph_at,
    reset_para_scan_stats,
    shape_text_paragraph_ids,
    style_at_runs,
    style_of_char_at,
    text_of_block,
    text_of_runs,
)

# ---------------------------------------------------------------------------
# Fixtures.
# Fixtures.

_CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
_PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def section(
    header: tuple[Block, ...] | None = None,
    footer: tuple[Block, ...] | None = None,
    footer_even: tuple[Block, ...] | None = None,
) -> SectionProps:
    return SectionProps(
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
        header=header,
        footer=footer,
        footer_even=footer_even,
    )


def para(id: str, text: str) -> Paragraph:
    return Paragraph(id=id, revision=0, runs=(Run(text=text, style=_CHAR),), style=_PARA)


def para_runs(id: str, runs: Sequence[Run]) -> Paragraph:
    return Paragraph(id=id, revision=0, runs=tuple(runs), style=_PARA)


def doc_of(*blocks: Block) -> Document:
    return Document(section=section(), blocks=tuple(blocks))


def table_with(id: str, paras: Sequence[Paragraph]) -> TableBlock:
    cell = TableCell(id=f"{id}-c0", blocks=tuple(paras))
    return TableBlock(id=id, revision=0, rows=(TableRow(cells=(cell,)),))


def shape_with(id: str, paras: Sequence[Paragraph]) -> ShapeBlock:
    return ShapeBlock(
        id=id,
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=200,
        height_px=100,
        align="left",
        text=ShapeTextBody(blocks=tuple(paras)),
    )


class TestIsHiddenParagraph:
    def test_is_true_when_every_non_empty_run_is_hidden(self) -> None:
        p = para_runs("p", [Run(text="secret", style=replace(_CHAR, hidden=True))])
        assert is_hidden_paragraph(p) is True

    def test_is_false_for_a_truly_empty_paragraph(self) -> None:
        p = para_runs("p", [Run(text="", style=replace(_CHAR, hidden=True))])
        assert is_hidden_paragraph(p) is False

    def test_is_false_when_any_non_empty_run_is_visible(self) -> None:
        p = para_runs(
            "p",
            [
                Run(text="vis", style=_CHAR),
                Run(text="hid", style=replace(_CHAR, hidden=True)),
            ],
        )
        assert is_hidden_paragraph(p) is False

    def test_ignores_empty_runs_when_judging_hiddenness(self) -> None:
        p = para_runs(
            "p",
            [
                Run(text="", style=_CHAR),
                Run(text="secret", style=replace(_CHAR, hidden=True)),
            ],
        )
        assert is_hidden_paragraph(p) is True


class TestBodyParagraphs:
    def test_returns_top_level_paragraphs_in_document_order(self) -> None:
        doc = doc_of(para("a", "A"), para("b", "B"))
        assert [p.id for p in body_paragraphs(doc)] == ["a", "b"]

    def test_includes_table_cell_paragraphs_one_level_deep_in_order(self) -> None:
        doc = doc_of(
            para("a", "A"),
            table_with("t", [para("c0", "C0"), para("c1", "C1")]),
            para("b", "B"),
        )
        assert [p.id for p in body_paragraphs(doc)] == ["a", "c0", "c1", "b"]


class TestBandParagraphs:
    def test_returns_header_band_paragraphs_including_cell_paragraphs(self) -> None:
        doc = Document(
            section=section(header=(para("h0", "H0"), table_with("ht", [para("hc", "HC")]))),
            blocks=(para("body", "B"),),
        )
        assert [p.id for p in band_paragraphs(doc, "header")] == ["h0", "hc"]

    def test_returns_empty_array_for_an_absent_band(self) -> None:
        assert band_paragraphs(doc_of(para("a", "A")), "footerEven") == ()


class TestParagraphsOf:
    def test_orders_body_incl_cells_then_bands_then_footnotes(self) -> None:
        doc = Document(
            section=section(header=(para("h", "H"),), footer=(para("f", "F"),)),
            blocks=(para("a", "A"), table_with("t", [para("c", "C")])),
            footnotes={"n1": (para("fn", "FN"),)},
        )
        assert [p.id for p in paragraphs_of(doc)] == ["a", "c", "h", "f", "fn"]


class TestBlockByIdAndBlockIndex:
    def test_finds_a_paragraph_by_id_and_its_index_in_paragraphs_of_order(self) -> None:
        doc = doc_of(para("a", "A"), table_with("t", [para("c", "C")]), para("b", "B"))
        found = block_by_id(doc, "c")
        assert found is not None
        assert found.id == "c"
        assert block_index_of(doc, "c") == 1
        assert block_index_of(doc, "b") == 2

    def test_returns_none_and_minus_one_for_an_unknown_id(self) -> None:
        doc = doc_of(para("a", "A"))
        assert block_by_id(doc, "missing") is None
        assert block_index_of(doc, "missing") == -1


class TestBlockExists:
    def test_finds_top_level_table_cell_band_and_footnote_ids(self) -> None:
        doc = Document(
            section=section(header=(para("h", "H"),)),
            blocks=(para("a", "A"), table_with("t", [para("c", "C")])),
            footnotes={"n1": (para("fn", "FN"),)},
        )
        for block_id in ["a", "t", "c", "h", "fn"]:
            assert block_exists(doc, block_id) is True

    def test_does_not_treat_a_cell_id_as_a_block_id(self) -> None:
        doc = doc_of(para("a", "A"), table_with("t", [para("c", "C")]))
        assert block_exists(doc, "t-c0") is False

    def test_is_false_for_an_absent_id(self) -> None:
        assert block_exists(doc_of(para("a", "A")), "nope") is False


class TestLocateParagraph:
    def test_locates_a_top_level_body_paragraph(self) -> None:
        doc = doc_of(para("a", "A"), para("b", "B"))
        assert locate_paragraph(doc, "b") == TopLocation(bi=1)

    def test_locates_a_table_cell_paragraph_with_full_coordinates(self) -> None:
        doc = doc_of(para("a", "A"), table_with("t", [para("c", "C")]))
        assert locate_paragraph(doc, "c") == CellLocation(
            where="body", bi=1, ri=0, ci=0, pi=0
        )

    def test_locates_a_band_paragraph(self) -> None:
        doc = Document(
            section=section(footer=(para("x", "x"), para("f", "F"))),
            blocks=(para("a", "A"),),
        )
        assert locate_paragraph(doc, "f") == BandLocation(band="footer", bi=1)

    def test_locates_a_footnote_paragraph(self) -> None:
        doc = Document(
            section=section(),
            blocks=(para("a", "A"),),
            footnotes={"n1": (para("p0", "0"), para("p1", "1"))},
        )
        assert locate_paragraph(doc, "p1") == FootnoteLocation(note_id="n1", pi=1)

    def test_locates_a_shape_text_box_paragraph(self) -> None:
        doc = doc_of(para("a", "A"), shape_with("s", [para("t0", "T0"), para("t1", "T1")]))
        assert locate_paragraph(doc, "t1") == ShapeLocation(where="body", bi=1, pi=1)

    def test_locates_a_shape_text_box_paragraph_in_a_band_container(self) -> None:
        doc = Document(
            section=section(header=(shape_with("s", [para("t", "T")]),)),
            blocks=(para("a", "A"),),
        )
        assert locate_paragraph(doc, "t") == ShapeLocation(where="header", bi=0, pi=0)

    def test_returns_none_for_an_unknown_id(self) -> None:
        assert locate_paragraph(doc_of(para("a", "A")), "missing") is None

    def test_a_body_paragraph_is_stored_as_a_plain_index(self) -> None:
        # The index keeps 905k ints instead of 905k TopLocation dataclasses on
        # the 64k-page fixture (192ms vs 506ms to build) and wraps on lookup.
        from solidwriting.model import text as text_mod

        doc = doc_of(para("a", "A"), para("b", "B"))
        index = text_mod._build_loc_index(doc)
        assert index["b"] == 1
        assert type(index["b"]) is int
        assert locate_paragraph(doc, "b") == TopLocation(bi=1)

    def test_a_duplicate_id_resolves_to_the_first_block(self) -> None:
        doc = doc_of(para("dup", "first"), para("dup", "second"))
        assert locate_paragraph(doc, "dup") == TopLocation(bi=0)


class TestShapeTextBoxParagraphs:
    def test_are_in_paragraphs_of_and_block_by_id(self) -> None:
        doc = doc_of(para("a", "A"), shape_with("s", [para("t", "Box")]))
        assert "t" in [p.id for p in paragraphs_of(doc)]
        assert text_of_block(doc, "t") == "Box"

    def test_are_excluded_from_body_caret_navigation_a_closed_sub_flow(self) -> None:
        doc = doc_of(para("a", "A"), shape_with("s", [para("t", "Box")]), para("b", "B"))
        nav = [p.id for p in navigable_paragraphs(doc)]
        assert nav == ["a", "b"]
        assert "t" in shape_text_paragraph_ids(doc)

    def test_first_navigable_matches_the_streamed_first_entry(self) -> None:
        hidden = para_runs(
            "hid", [Run(text="x", style=replace(_CHAR, hidden=True))]
        )
        doc = doc_of(hidden, shape_with("s", [para("t", "Box")]), para("b", "B"))
        assert first_navigable_paragraph(doc) is not None
        assert first_navigable_paragraph(doc).id == "b"
        assert first_navigable_paragraph(doc) is navigable_paragraphs(doc)[0]

    def test_first_navigable_body_path_skips_full_band_and_shape_scans(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail(doc: Document) -> frozenset[str]:
            raise AssertionError("body fast path must not scan every block")

        monkeypatch.setattr(text_module, "band_paragraph_ids", fail)
        monkeypatch.setattr(text_module, "shape_text_paragraph_ids", fail)
        doc = doc_of(para("body", "Body"))
        assert first_navigable_paragraph(doc) is doc.blocks[0]

    def test_a_text_box_inside_a_table_cell_is_not_in_the_editable_paragraph_space(
        self,
    ) -> None:
        # A text box nested INSIDE a table cell is read-only: its paragraphs must
        # NOT be in the editable paragraph space (paragraphs_of / locate_paragraph) -
        # else a paragraphs_of-iterating editor would hand a content op a paragraph
        # it can't locate and throw.
        cell_shape = shape_with("cellbox", [para("bx", "boxed")])
        cell = TableCell(id="c0", blocks=(para("cellp", "cell"), cell_shape))
        table = TableBlock(id="tbl", revision=0, rows=(TableRow(cells=(cell,)),))
        doc = doc_of(para("a", "A"), table)
        ids = [p.id for p in paragraphs_of(doc)]
        # The cell-nested text box paragraph is invisible to content editing…
        assert "bx" not in ids
        assert locate_paragraph(doc, "bx") is None
        assert block_by_id(doc, "bx") is None
        # …but the ordinary cell paragraph is still reachable (regression guard).
        assert "cellp" in ids

    def test_applying_a_content_op_to_every_paragraph_never_throws(self) -> None:

        # loop - apply a content op to every paragraph paragraphs_of yields; none
        # is unlocatable, so nothing throws.
        cell_shape = shape_with("cellbox", [para("bx", "boxed")])
        table = TableBlock(
            id="tbl",
            revision=0,
            rows=(
                TableRow(
                    cells=(TableCell(id="c0", blocks=(para("cellp", "cell"), cell_shape)),)
                ),
            ),
        )
        doc = doc_of(para("a", "A"), table)
        for pp in paragraphs_of(doc):
            apply_op(doc, InsertTextOp(at=DocPosition(block_id=pp.id, offset=0), text="x"))


class TestParagraphAt:
    def test_round_trips_with_locate_paragraph_for_all_kinds(self) -> None:
        doc = Document(
            section=section(header=(para("h", "H"),)),
            blocks=(
                para("a", "A"),
                table_with("t", [para("c", "C")]),
                shape_with("s", [para("sx", "SX")]),
            ),
            footnotes={"n1": (para("fn", "FN"),)},
        )
        for block_id in ["a", "c", "h", "fn", "sx"]:
            loc = locate_paragraph(doc, block_id)
            assert loc is not None
            assert paragraph_at(doc, loc).id == block_id


class TestReplaceParagraphAt:
    def test_replaces_a_top_level_paragraph_without_mutating_the_input(self) -> None:
        doc = doc_of(para("a", "A"), para("b", "B"))
        loc = locate_paragraph(doc, "b")
        assert loc is not None
        next_doc = replace_paragraph_at(doc, loc, para("b", "B2"))
        assert text_of_block(next_doc, "b") == "B2"
        # input untouched
        assert text_of_block(doc, "b") == "B"
        assert doc.blocks is not next_doc.blocks

    def test_replaces_a_cell_paragraph_bumps_revision_and_leaves_input_intact(
        self,
    ) -> None:
        doc = doc_of(para("a", "A"), table_with("t", [para("c", "C")]))
        loc = locate_paragraph(doc, "c")
        assert loc is not None
        next_doc = replace_paragraph_at(doc, loc, para("c", "C2"))
        assert text_of_block(next_doc, "c") == "C2"
        orig_table = doc.blocks[1]
        new_table = next_doc.blocks[1]
        assert isinstance(orig_table, TableBlock)
        assert isinstance(new_table, TableBlock)
        assert new_table.revision == orig_table.revision + 1
        # input untouched
        assert text_of_block(doc, "c") == "C"
        assert orig_table.revision == 0

    def test_replaces_a_band_paragraph_immutably(self) -> None:
        doc = Document(section=section(footer=(para("f", "F"),)), blocks=(para("a", "A"),))
        loc = locate_paragraph(doc, "f")
        assert loc is not None
        next_doc = replace_paragraph_at(doc, loc, para("f", "F2"))
        assert text_of_block(next_doc, "f") == "F2"
        assert text_of_block(doc, "f") == "F"
        assert doc.section.footer is not next_doc.section.footer

    def test_replaces_a_footnote_paragraph_immutably(self) -> None:
        doc = Document(
            section=section(),
            blocks=(para("a", "A"),),
            footnotes={"n1": (para("fn", "FN"),)},
        )
        loc = locate_paragraph(doc, "fn")
        assert loc is not None
        next_doc = replace_paragraph_at(doc, loc, para("fn", "FN2"))
        assert text_of_block(next_doc, "fn") == "FN2"
        assert text_of_block(doc, "fn") == "FN"
        assert doc.footnotes is not next_doc.footnotes

    def test_replaces_a_shape_text_box_paragraph_bumps_revision_input_intact(
        self,
    ) -> None:
        doc = doc_of(para("a", "A"), shape_with("s", [para("t", "T")]))
        loc = locate_paragraph(doc, "t")
        assert loc is not None
        next_doc = replace_paragraph_at(doc, loc, para("t", "T2"))
        assert text_of_block(next_doc, "t") == "T2"
        orig_shape = doc.blocks[1]
        new_shape = next_doc.blocks[1]
        assert isinstance(orig_shape, ShapeBlock)
        assert isinstance(new_shape, ShapeBlock)
        assert new_shape.revision == orig_shape.revision + 1
        # input untouched
        assert text_of_block(doc, "t") == "T"
        assert orig_shape.revision == 0


class TestIsInCell:
    def test_is_true_for_a_table_cell_paragraph_false_for_a_body_paragraph(self) -> None:
        doc = doc_of(para("a", "A"), table_with("t", [para("c", "C")]))
        assert is_in_cell(doc, "c") is True
        assert is_in_cell(doc, "a") is False

    def test_is_false_for_an_unknown_id(self) -> None:
        assert is_in_cell(doc_of(para("a", "A")), "missing") is False


class TestTextOfRunsTextOfBlock:
    def test_concatenates_run_text_in_order(self) -> None:
        runs = (Run(text="foo", style=_CHAR), Run(text="bar", style=_CHAR))
        assert text_of_runs(runs) == "foobar"
        assert text_of_runs(()) == ""

    def test_text_of_block_returns_block_text_or_empty_for_unknown_id(self) -> None:
        doc = doc_of(
            para_runs("a", [Run(text="Hello, ", style=_CHAR), Run(text="world", style=_CHAR)])
        )
        assert text_of_block(doc, "a") == "Hello, world"
        assert text_of_block(doc, "missing") == ""


class TestPrevNextGrapheme:
    def test_steps_one_ascii_character(self) -> None:
        assert prev_grapheme("abc", 2) == 1
        assert next_grapheme("abc", 1) == 2

    def test_clamps_at_the_boundaries(self) -> None:
        assert prev_grapheme("abc", 0) == 0
        assert next_grapheme("abc", 3) == 3
        assert next_grapheme("abc", 99) == 3

    def test_treats_a_surrogate_pair_emoji_as_one_grapheme(self) -> None:
        s = "a\U0001F600b"  # a + grin + b, grin is offsets 1..3
        assert next_grapheme(s, 1) == 3
        assert prev_grapheme(s, 3) == 1

    def test_treats_a_zwj_family_emoji_as_a_single_grapheme_cluster(self) -> None:
        family = "\U0001F468\u200d\U0001F469\u200d\U0001F467"  # man+ZWJ+woman+ZWJ+girl
        s = f"{family}!"
        # a single next-step from 0 jumps the whole cluster
        assert next_grapheme(s, 0) == u16_len(family)
        assert prev_grapheme(s, u16_len(family)) == 0


class TestPrevWordStartNextWordEnd:
    def test_jumps_to_word_boundaries_within_a_sentence(self) -> None:
        s = "foo bar baz"  # foo[0..3] bar[4..7] baz[8..11]
        # from inside "bar", previous word start is "bar" at 4
        assert prev_word_start(s, 6) == 4
        # from the start of "bar", next word end is end of "bar" at 7
        assert next_word_end(s, 4) == 7

    def test_skips_whitespace_punctuation_to_the_next_word_like_segment(self) -> None:
        s = "foo, bar"
        # offset 3 is at the comma; next word-like end is end of "bar" (8)
        assert next_word_end(s, 3) == 8

    def test_clamps_at_the_ends(self) -> None:
        s = "foo bar"
        assert prev_word_start(s, 0) == 0
        assert next_word_end(s, 7) == 7  # already at end, no further word-like end


class TestStyleAtRuns:
    _bold = replace(_CHAR, bold=True)
    _italic = replace(_CHAR, italic=True)

    def test_returns_the_style_of_the_run_preceding_the_caret(self) -> None:
        runs = (Run(text="foo", style=self._bold), Run(text="bar", style=self._italic))
        # offset 1 falls inside the first run
        assert style_at_runs(runs, 1) is self._bold
        # offset 3 = end of first run, still inherits the first run's style
        assert style_at_runs(runs, 3) is self._bold
        # offset 4 falls inside the second run
        assert style_at_runs(runs, 4) is self._italic

    def test_at_offset_zero_falls_back_to_the_first_run_style(self) -> None:
        runs = (Run(text="foo", style=self._bold), Run(text="bar", style=self._italic))
        assert style_at_runs(runs, 0) is self._bold

    def test_returns_none_for_no_runs(self) -> None:
        assert style_at_runs((), 0) is None

    def test_skips_empty_runs_when_finding_the_preceding_style(self) -> None:
        runs = (
            Run(text="foo", style=self._bold),
            Run(text="", style=self._italic),
            Run(text="bar", style=self._bold),
        )
        # offset 3 = boundary; empty run is skipped, first run's style precedes
        assert style_at_runs(runs, 3) is self._bold


class TestTextPathsNotCoveredByTextTests:

    def test_para_scan_stats_counts_only_while_enabled(self) -> None:
        reset_para_scan_stats()
        doc = doc_of(para("a", "A"))
        paragraphs_of(doc)
        band_paragraphs(doc, "header")

        assert (_para_scan_stats.full_calls, _para_scan_stats.band_calls) == (0, 0)
        _para_scan_stats.enabled = True
        try:
            paragraphs_of(doc_of(para("b", "B")))  # fresh doc ⇒ index is rebuilt
            band_paragraphs(doc, "header")
            assert _para_scan_stats.full_calls == 1
            assert _para_scan_stats.full_slots == 1  # body 1 + 6 empty bands + no notes
            assert _para_scan_stats.band_calls == 7  # 6 from the build + 1 direct
            assert _para_scan_stats.band_slots == 0
        finally:
            _para_scan_stats.enabled = False
            reset_para_scan_stats()
        assert (
            _para_scan_stats.full_calls,
            _para_scan_stats.full_slots,
            _para_scan_stats.band_calls,
            _para_scan_stats.band_slots,
        ) == (0, 0, 0, 0)

    def test_navigable_band_paragraphs_skips_hidden_and_is_memoized(self) -> None:
        hidden = para_runs("hid", [Run(text="x", style=replace(_CHAR, hidden=True))])
        doc = Document(section=section(header=(para("h", "H"), hidden)), blocks=(para("a", "A"),))
        assert [p.id for p in navigable_band_paragraphs(doc, "header")] == ["h"]

        first = navigable_band_paragraphs(doc, "header")
        assert first is navigable_band_paragraphs(doc, "header")

    def test_block_exists_does_not_descend_into_shape_text_bodies(self) -> None:

        # paragraphs inside its text box do not.
        doc = doc_of(para("a", "A"), shape_with("s", [para("t", "Box")]))
        assert block_exists(doc, "s") is True
        assert block_exists(doc, "t") is False

    def test_nested_table_paragraphs_are_listed_but_not_locatable(self) -> None:
        # Faithful to: paragraphsInBlocks keeps walking cell blocks
        # (includeCells stays true ⇒ a nested table's paragraphs ARE in
        # paragraphs_of), while buildLocIndex stops one level deep ⇒ they have nono

        inner = table_with("inner", [para("deep", "D")])
        cell = TableCell(id="c0", blocks=(para("mid", "M"), inner))
        outer = TableBlock(id="outer", revision=0, rows=(TableRow(cells=(cell,)),))
        doc = doc_of(para("a", "A"), outer)
        ids = [p.id for p in paragraphs_of(doc)]
        assert "mid" in ids
        assert "deep" in ids
        assert locate_paragraph(doc, "deep") is None
        assert locate_paragraph(doc, "mid") == CellLocation(
            where="body", bi=1, ri=0, ci=0, pi=0
        )

    def test_style_offsets_are_utf16_code_units(self) -> None:
        # "\U0001F600" is ONE Python char but TWO UTF-16 units - UTF-16 offsets say 2.
        emoji_run = Run(text="\U0001F600", style=replace(_CHAR, bold=True))
        runs = (emoji_run, Run(text="x", style=_CHAR))
        assert style_at_runs(runs, 2) is emoji_run.style  # end of the emoji run
        assert style_of_char_at(runs, 1) is emoji_run.style  # inside the emoji
        assert style_of_char_at(runs, 2) is runs[1].style
        assert style_of_char_at(runs, 99) is None
        assert style_of_char_at(runs, -1) is None
