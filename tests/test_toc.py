# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Table-of-contents entries: collection from headings, styling, page-number
updates, and generated entries."""

from __future__ import annotations

from dataclasses import replace

import pytest

from solidwriting.model.document import (
    BookmarkRange,
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaListRef,
    ParaStyle,
    Run,
    SectionProps,
    TabStop,
    TocEntry,
)
from solidwriting.model.lists import ListDefinition, ListLevel
from solidwriting.model.position import DocPosition
from solidwriting.model.stylesheet import NamedStyle, Stylesheet
from solidwriting.model.text import text_of_runs
from solidwriting.model.toc import (
    LevelRange,
    MarkTocResult,
    TocEntryStyles,
    TocGeneration,
    TocLevelStyle,
    TocOptions,
    TocStyleInherit,
    TocSwitches,
    TocTitleSpec,
    build_toc_instruction,
    build_toc_paragraphs,
    detect_toc_headings,
    generate_toc_into_doc,
    in_range,
    mark_imported_toc_entries,
    parse_toc_instruction,
    toc_entry_style,
    toc_heading_level,
    toc_title_style,
)

# ---------------------------------------------------------------------------
# Fixtures.


def section() -> SectionProps:
    return SectionProps(
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
    )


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


def para(id: str, text: str, *, style: ParaStyle | None = None) -> Paragraph:
    return Paragraph(
        id=id, revision=0, runs=(Run(text=text, style=_CHAR),), style=style or _PARA
    )


def doc_of(*blocks: Paragraph, **kwargs: object) -> Document:
    return Document(section=section(), blocks=blocks, **kwargs)  # type: ignore[arg-type]


def heading(id: str, text: str, level: int) -> Paragraph:
    """A paragraph whose NAMED style reads "Heading N" (direct name match)."""
    return para(id, text, style=replace(_PARA, named_style=f"Heading{level}"))


# ---------------------------------------------------------------------------

ROUNDTRIP_CASES: list[tuple[str, TocSwitches]] = [
    (
        "level range + hyperlinks + web-hide",
        TocSwitches(
            outline_range=LevelRange(from_=1, to=3),
            use_outline_levels=False,
            hyperlinks=True,
            hide_in_web=True,
        ),
    ),
    (
        "wide range, outline levels",
        TocSwitches(
            outline_range=LevelRange(from_=1, to=5),
            use_outline_levels=True,
            hyperlinks=False,
            hide_in_web=False,
        ),
    ),
    (
        "separator + hide-numbers range",
        TocSwitches(
            outline_range=LevelRange(from_=1, to=2),
            use_outline_levels=False,
            hyperlinks=True,
            hide_in_web=False,
            separator="—",
            hide_page_number_range=LevelRange(from_=3, to=4),
        ),
    ),
    (
        "no range (flags only)",
        TocSwitches(use_outline_levels=True, hyperlinks=True, hide_in_web=False),
    ),
]


@pytest.mark.parametrize(
    "sw", [c[1] for c in ROUNDTRIP_CASES], ids=[c[0] for c in ROUNDTRIP_CASES]
)
def test_reparses_to_the_same_switches(sw: TocSwitches) -> None:
    assert parse_toc_instruction(build_toc_instruction(sw)) == sw


def test_builds_a_word_shaped_instruction_string() -> None:
    sw = TocSwitches(
        outline_range=LevelRange(from_=1, to=3),
        use_outline_levels=False,
        hyperlinks=True,
        hide_in_web=True,
    )
    assert build_toc_instruction(sw) == ' TOC \\o "1-3" \\h \\z '


# ---------------------------------------------------------------------------



def test_parse_single_number_range_is_degenerate_pair() -> None:
    sw = parse_toc_instruction(' TOC \\o "2" ')
    assert sw.outline_range == LevelRange(from_=2, to=2)


def test_parse_custom_styles_switch_pairs_and_skips_invalid() -> None:
    sw = parse_toc_instruction(' TOC \\t "Heading1,1,My Style,2,Broken,0,Also,x" ')
    assert sw.custom_styles == {"Heading1": 1, "My Style": 2}

    assert parse_toc_instruction(' TOC \\t "Bad,0,Bad2,zz" ').custom_styles is None


def test_parse_all_switches() -> None:
    sw = parse_toc_instruction(' TOC \\u \\h \\z \\p "—" \\n "4-6" ')
    assert sw.use_outline_levels is True
    assert sw.hyperlinks is True
    assert sw.hide_in_web is True
    assert sw.separator == "—"
    assert sw.hide_page_number_range == LevelRange(from_=4, to=6)
    assert sw.outline_range is None
    assert sw.custom_styles is None


def test_in_range_is_inclusive_and_none_is_no() -> None:
    r = LevelRange(from_=1, to=3)
    assert in_range(r, 0) is False
    assert in_range(r, 1) is True
    assert in_range(r, 3) is True
    assert in_range(r, 4) is False
    assert in_range(None, 2) is False


# ---------------------------------------------------------------------------



def test_toc_heading_level_from_named_style_directly() -> None:
    doc = doc_of()
    assert toc_heading_level(heading("h", "Intro", 1), doc) == 1
    assert toc_heading_level(heading("h", "Sub", 3), doc) == 3
    assert toc_heading_level(para("p", "body"), doc) is None


def test_toc_heading_level_prefers_effective_outline_level() -> None:
    doc = doc_of()
    # w:outlineLvl is 0-based → TOC level = outline_level + 1; it beats the name.
    p = para("p", "Body", style=replace(_PARA, named_style="Heading1", outline_level=2))
    assert toc_heading_level(p, doc) == 3


def test_toc_heading_level_resolves_style_name_through_the_stylesheet() -> None:
    sheet = Stylesheet(
        styles=(
            NamedStyle(id="MyH2", name="Heading 2", char={}, para={}),
            NamedStyle(id="Child", name="Chapter", char={}, para={}, based_on="Base"),
            NamedStyle(id="Base", name="Heading 4", char={}, para={}),
            NamedStyle(id="Opaq", name="Fancy", char={}, para={}),
        ),
        default_style_id="Normal",
    )
    doc = Document(section=section(), blocks=(), stylesheet=sheet)
    # Friendly style name ("Heading 2") for an opaque id.
    assert toc_heading_level(para("p", "x", style=replace(_PARA, named_style="MyH2")), doc) == 2
    # basedOn chain followed to a heading-named parent.
    assert toc_heading_level(para("p", "x", style=replace(_PARA, named_style="Child")), doc) == 4
    # \t custom style matched by opaque id or by friendly name.
    sw = TocSwitches(custom_styles={"Opaq": 5, "Fancy": 6})
    p_opaq = para("p", "x", style=replace(_PARA, named_style="Opaq"))
    assert toc_heading_level(p_opaq, doc, sw) == 5  # id match wins
    sw2 = TocSwitches(custom_styles={"Fancy": 6})
    p_other = para("p", "x", style=replace(_PARA, named_style="Unknown"))
    assert toc_heading_level(p_other, doc, sw2) is None


def test_detect_toc_headings_honors_max_level_and_outline_range() -> None:
    doc = doc_of(
        heading("h1", "One", 1),
        heading("h2", "Two", 2),
        heading("h3", "Three", 3),
        para("p", "body"),
    )
    assert [h.level for h in detect_toc_headings(doc)] == [1, 2, 3]
    assert [h.level for h in detect_toc_headings(doc, max_level=2)] == [1, 2]
    sw = TocSwitches(outline_range=LevelRange(from_=2, to=3))
    assert [h.block.id for h in detect_toc_headings(doc, sw, max_level=3)] == ["h2", "h3"]


# ---------------------------------------------------------------------------
# Generation ( - toc_entry_style / toc_title_style / build_toc_paragraphs /



def test_toc_entry_style_defaults_and_leader() -> None:
    lvl1 = toc_entry_style(TocOptions(), 1, 624.0)
    assert lvl1.char.bold is True
    assert lvl1.char.font_size_px == 14
    assert lvl1.para.indent_left_px == 0
    # OOXML's TOC field pairs the number/title separator left tab (w:pos="960"
    # = 48pt = 64px) with the right dot-leader tab that carries the page number.
    assert lvl1.para.tab_stops == (
        TabStop(pos_px=64.0, align="left", leader="none"),
        TabStop(pos_px=624.0, align="right", leader="dot"),
    )
    lvl3 = toc_entry_style(TocOptions(), 3, 624.0)
    assert lvl3.char.bold is False
    assert lvl3.char.font_size_px == 13
    assert lvl3.para.indent_left_px == 40

    assert toc_entry_style(TocOptions(leader="none"), 1, 624.0).para.tab_stops is None
    assert toc_entry_style(TocOptions(), 1, 0.0).para.tab_stops is None


def test_toc_entry_style_option_overrides_beat_the_built_in_rule() -> None:
    opts = TocOptions(
        base_char={"font_size_px": 15.0, "font_family": "Inter, sans-serif"},
        levels={1: TocLevelStyle(char={"bold": False}, para={"space_after_px": 99.0})},
        indent_step_px=30.0,
    )
    lvl1 = toc_entry_style(opts, 1, 624.0)

    # ...levels[level].char } - baseChar wins on fields the built-in rule
    # doesn't touch, but the built-in font_size_px/bold come after it and beat it,
    # and the per-level override (spread last) wins over everything.
    assert lvl1.char.font_family == "Inter, sans-serif"
    assert lvl1.char.font_size_px == 14
    assert lvl1.char.bold is False  # level-1 default is bold; levels[1] wins
    assert lvl1.para.space_after_px == 99.0
    lvl2 = toc_entry_style(opts, 2, 624.0)
    assert lvl2.char.font_size_px == 13  # built-in 13 beats baseChar's 15
    assert lvl2.char.font_family == "Inter, sans-serif"
    assert lvl2.para.indent_left_px == 30


def test_toc_entry_style_inherit_respects_the_document_look() -> None:
    doc_char = replace(_CHAR, font_size_px=18.0, color="#123456")
    doc_para = replace(_PARA, indent_left_px=48.0, named_style="TOC 1")
    inherit = TocStyleInherit(char=doc_char, para=doc_para)
    lvl1 = toc_entry_style(TocOptions(), 1, 624.0, inherit)
    # No built-in level-1 bump when inheriting - the document's look wins.
    assert lvl1.char.font_size_px == 18
    assert lvl1.char.bold is False
    # indent = anchor indent + (level - 1) * step.
    assert lvl1.para.indent_left_px == 48
    lvl2 = toc_entry_style(TocOptions(), 2, 624.0, inherit)
    assert lvl2.para.indent_left_px == 68
    assert lvl2.para.named_style == "TOC 1"


def test_toc_title_style_defaults_and_explicit_options() -> None:
    default = toc_title_style(TocOptions())
    assert default is not None
    assert default.text == "Table of Contents"
    assert default.char.font_size_px == 20
    assert default.char.bold is True
    assert default.para.named_style == "tocTitle"
    assert default.para.space_before_px == 8
    assert default.para.space_after_px == 12
    # Explicit None → no title at all.
    assert toc_title_style(TocOptions(title=None)) is None
    # Custom title spec overrides text / named style / char.
    custom = toc_title_style(
        TocOptions(
            title=TocTitleSpec(
                text="Contents",
                named_style="myTitle",
                char={"font_size_px": 22.0},
            )
        )
    )
    assert custom is not None
    assert custom.text == "Contents"
    assert custom.para.named_style == "myTitle"
    assert custom.char.font_size_px == 22


def test_build_toc_paragraphs_title_and_entries() -> None:
    doc = doc_of(
        heading("h1", "Intro", 1),
        heading("h2", "Details", 2),
        heading("h3", "   ", 1),  # whitespace-only label is skipped
        para("p", "body"),
    )
    out = build_toc_paragraphs(doc)
    # Default title (no TOC anchor in the doc) + two entries.
    assert len(out) == 3
    title, e1, e2 = out
    assert title.style.toc_entry is None
    assert text_of_runs(title.runs) == "Table of Contents"
    assert e1.style.toc_entry == TocEntry(target_id="h1", level=1)
    assert text_of_runs(e1.runs) == "Intro"
    assert e2.style.toc_entry == TocEntry(target_id="h2", level=2)
    assert text_of_runs(e2.runs) == "Details"
    # An explicit title: None suppresses it entirely.
    assert len(build_toc_paragraphs(doc, TocOptions(title=None))) == 2


def test_regenerated_toc_keeps_a_heading_s_list_number() -> None:
    """
    OOXML's TOC field reprints the heading's list number ahead of its title
    (``run("1.1")`` + tab + ``run("Introduction")``), so a regeneration has to
    carry the number too - otherwise updating the field strips the numbering.
    """
    defn = ListDefinition(
        id="num",
        levels=(
            ListLevel(
                format="decimal", text="%1.", indent_left_px=24, hanging_px=18, start=1
            ),
            ListLevel(
                format="decimal", text="%1.%2.", indent_left_px=48, hanging_px=18, start=1
            ),
        ),
    )

    def numbered(id: str, text: str, level: int) -> Paragraph:
        return para(
            id,
            text,
            style=replace(
                _PARA,
                named_style=f"Heading{level + 1}",
                list=ParaListRef(list_id="num", level=level),
            ),
        )

    doc = doc_of(
        numbered("h1", "Intro", 0),
        numbered("h2", "Details", 1),
        para("p", "body"),
        lists={"num": defn},
    )
    entries = [
        b for b in build_toc_paragraphs(doc, TocOptions(title=None)) if b.style.toc_entry
    ]
    assert [r.text for r in entries[0].runs] == ["1.", "\t", "Intro"]
    assert [r.text for r in entries[1].runs] == ["1.1.", "\t", "Details"]


def test_build_toc_paragraphs_honors_the_doc_toc_instruction_range() -> None:
    anchor = para("anchor", "")
    doc = Document(
        section=section(),
        blocks=(heading("h1", "One", 1), anchor, heading("h2", "Two", 2)),
        toc_instruction=' TOC \\o "1-1" ',
        toc_anchor_block_id="anchor",
    )
    out = build_toc_paragraphs(doc)
    # Existing TOC field → no generated title; the \o range caps at level 1.
    assert len(out) == 1
    assert out[0].style.toc_entry == TocEntry(target_id="h1", level=1)
    # Inherited look comes from the anchor paragraph (its run style + pStyle).
    assert out[0].runs[0].style == _CHAR


def test_generate_toc_into_doc_splices_entries_at_the_anchor() -> None:
    anchor = para("anchor", "")
    doc = Document(
        section=section(),
        blocks=(heading("h1", "One", 1), anchor, para("p", "body")),
        toc_anchor_block_id="anchor",
    )
    gen = generate_toc_into_doc(doc)
    assert isinstance(gen, TocGeneration)
    assert gen.generated == gen.headings == 1
    assert len(gen.doc.blocks) == 3
    inserted = gen.doc.blocks[1]
    assert isinstance(inserted, Paragraph)
    assert inserted.style.toc_entry == TocEntry(target_id="h1", level=1)

    assert doc.blocks[1] is anchor


def test_generate_toc_into_doc_short_circuits() -> None:
    # Already populated → keep as-is, report zero.
    marked = para("marked", "Old", style=replace(_PARA, toc_entry=TocEntry("h", 1)))
    populated = doc_of(heading("h1", "One", 1), marked)
    gen = generate_toc_into_doc(populated)
    assert gen.doc is populated
    assert (gen.generated, gen.headings) == (0, 0)
    # No anchor configured → nothing to fill.
    no_anchor = doc_of(heading("h1", "One", 1))
    assert generate_toc_into_doc(no_anchor).doc is no_anchor
    # Anchor id not present in the blocks → unchanged.
    missing_anchor = Document(
        section=section(),
        blocks=(heading("h1", "One", 1),),
        toc_anchor_block_id="nope",
    )
    assert generate_toc_into_doc(missing_anchor).doc is missing_anchor
    # Anchor present but no headings → unchanged.
    only_anchor = Document(
        section=section(),
        blocks=(para("anchor", ""),),
        toc_anchor_block_id="anchor",
    )
    assert generate_toc_into_doc(only_anchor).doc is only_anchor


def _imported_entry_doc(text: str = "Intro\t12", *, mark: bool = False) -> Document:
    toc_entry = TocEntry("target", 1) if mark else None
    entry_style = replace(_PARA, indent_left_px=20.0, toc_entry=toc_entry)
    entry = Paragraph(
        id="entry",
        revision=0,
        runs=(Run(text=text, style=replace(_CHAR, link="#sec1")),),
        style=entry_style,
    )
    target_range = BookmarkRange(start=DocPosition("target", 0), end=DocPosition("target", 5))
    bookmarks = {"sec1": target_range}
    return Document(
        section=section(),
        blocks=(para("target", "Target heading"), entry),
        bookmarks=bookmarks,
    )


def test_mark_imported_toc_entries_strips_cached_numbers_and_marks() -> None:
    doc = _imported_entry_doc()
    result = mark_imported_toc_entries(doc)
    assert isinstance(result, MarkTocResult)
    assert result.count == 1
    # New document; the input is untouched.
    assert result.doc is not doc
    assert text_of_runs(doc.blocks[1].runs) == "Intro\t12"  # type: ignore[union-attr]
    new_entry = result.doc.blocks[1]
    assert isinstance(new_entry, Paragraph)
    assert text_of_runs(new_entry.runs) == "Intro"  # cached "\t<number>" stripped
    # Level from left indent: round(20 / 20) + 1 = 2.
    assert new_entry.style.toc_entry == TocEntry(target_id="target", level=2)
    # Right-aligned dot leader added (content width = 816 - 96 - 96 = 624).
    assert new_entry.style.tab_stops == (
        TabStop(pos_px=624.0, align="right", leader="dot"),
    )
    assert new_entry.revision == 1


def test_mark_imported_toc_entries_skips_non_entries() -> None:
    # No bookmarks at all → untouched.
    bare = Document(section=section(), blocks=(para("p", "Intro\t12"),))
    assert mark_imported_toc_entries(bare) == MarkTocResult(doc=bare, count=0)
    # Already-marked paragraphs are preserved as-is.
    marked = _imported_entry_doc(mark=True)
    assert mark_imported_toc_entries(marked) == MarkTocResult(doc=marked, count=0)
    # Entry without the trailing "\t<number>" pattern → skipped.
    no_number = _imported_entry_doc(text="Intro")
    assert mark_imported_toc_entries(no_number).count == 0
    # Entry whose link has no bookmark target → skipped.
    dangling = _imported_entry_doc()
    dangling_doc = replace(dangling, bookmarks={})
    assert mark_imported_toc_entries(dangling_doc).count == 0
    # Existing tab stops are kept (only added when absent).
    with_tabs = _imported_entry_doc()
    entry = with_tabs.blocks[1]
    assert isinstance(entry, Paragraph)
    fixed = replace(
        entry,
        style=replace(entry.style, tab_stops=(TabStop(pos_px=100.0, align="left"),)),
    )
    doc_with_tabs = replace(with_tabs, blocks=(with_tabs.blocks[0], fixed))
    result = mark_imported_toc_entries(doc_with_tabs)
    assert result.count == 1
    kept = result.doc.blocks[1]
    assert isinstance(kept, Paragraph)
    assert kept.style.tab_stops == (TabStop(pos_px=100.0, align="left"),)


def test_build_and_generate_do_not_mutate_the_source_document() -> None:
    doc = doc_of(heading("h1", "One", 1), para("p", "body"))
    before = doc.blocks
    build_toc_paragraphs(doc)
    generate_toc_into_doc(doc)  # no anchor → no-op
    assert doc.blocks == before
    assert isinstance(before[0], Paragraph)
    assert before[0].revision == 0


# Type-level smoke: the option/result dataclasses are constructible as declared.
def test_dataclass_shapes() -> None:
    assert TocEntryStyles is not None
    assert TocGeneration(doc=doc_of(), generated=0, headings=0).generated == 0
    assert TocSwitches().separator is None
    assert TocLevelStyle().char is None


def test_refresh_toc_entries_does_not_clone_first_entry_page_break_to_all_entries() -> None:
    """When rebuilding a TOC whose first entry carries page_break_before=True,
    only the first rebuilt entry preserves the break, not every level-1 entry."""
    from solidwriting.model.toc import refresh_toc_entries

    base = para("e1", "One")
    first_entry = replace(
        base,
        style=replace(
            base.style,
            toc_entry=TocEntry(target_id="h1", level=1),
            page_break_before=True,
        ),
    )
    doc = Document(
        section=section(),
        blocks=(
            para("cover", "Cover"),
            first_entry,
            heading("h1", "One", 1),
            heading("h2", "Two", 1),
            heading("h3", "Three", 1),
        ),
        toc_instruction='TOC \\o "1-3"',
    )
    refreshed = refresh_toc_entries(doc)
    entries = [
        b
        for b in refreshed.doc.blocks
        if isinstance(b, Paragraph) and b.style.toc_entry is not None
    ]
    assert len(entries) == 3
    assert entries[0].style.page_break_before is True
    assert entries[1].style.page_break_before is None
    assert entries[2].style.page_break_before is None
