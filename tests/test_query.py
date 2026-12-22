# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for query."""

from __future__ import annotations

import re
from dataclasses import replace

from solidwriting.model.document import (
    Block,
    BookmarkRange,
    CharStyle,
    Document,
    FieldDef,
    PageMargins,
    Paragraph,
    ParaListRef,
    ParaStyle,
    Run,
    SectionBreak,
    SectionPatch,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.lists import number_list_definition
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.query import (
    BlockContext,
    CellRef,
    NoteRef,
    NoteStory,
    RunContext,
    SdtValue,
    WalkOptions,
    block_path,
    find_paragraphs,
    get_block_by_id,
    get_bookmark,
    get_bookmarks,
    get_endnotes,
    get_field,
    get_field_blocks,
    get_fields,
    get_fields_by_name,
    get_footnotes,
    get_image_by_id,
    get_list_items,
    get_paragraph_by_id,
    get_paragraphs,
    get_sdt,
    get_sdt_ancestors,
    get_sdt_blocks,
    get_sdt_children,
    get_sdt_descendants,
    get_sdt_nodes,
    get_sdt_roots,
    get_sdt_value,
    get_sdts,
    get_sdts_by_alias,
    get_sdts_by_tag,
    get_sections,
    get_style_by_id,
    get_styles,
    get_table_by_id,
    get_tables,
    position_of_text,
    range_text,
    sdt_text,
    text_of,
    walk,
    walk_runs,
)
from solidwriting.model.sdt import SdtListItem, SdtProps
from solidwriting.model.stylesheet import NamedStyle, Stylesheet

_CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16.0,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
_PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0.0,
    space_after_px=0.0,
    indent_first_line_px=0.0,
    indent_left_px=0.0,
)


def _para(block_id: str, text: str, **extra: object) -> Paragraph:
    return Paragraph(
        id=block_id,
        revision=0,
        runs=(Run(text, _CHAR),),
        style=replace(_PARA, **extra),
    )


def _cell(cell_id: str, *blocks: Paragraph) -> TableCell:
    return TableCell(id=cell_id, blocks=tuple(blocks))


def _table(table_id: str, *paras: Paragraph) -> TableBlock:
    return TableBlock(
        id=table_id,
        revision=0,
        rows=(TableRow(cells=(_cell(f"{table_id}-c0", *paras),)),),
    )


def _section() -> SectionProps:
    return SectionProps(
        page_width_px=816.0,
        page_height_px=1056.0,
        margin_px=PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0),
    )


def _rich_doc() -> Document:
    """
    one footnote body."""
    return Document(
        section=replace(_section(), header=(_para("h1", "header text"),)),
        blocks=(
            _para("p1", "hello world"),
            _table("t1", _para("cellPara", "inside the cell")),
            _para("p2", "goodbye world"),
        ),
        footnotes={"fn1": (_para("fnp", "footnote body"),)},
    )


def _sdt_run(text: str, sdt_path: tuple[str, ...] | None = None) -> Run:
    return Run(text, replace(_CHAR, sdt_path=sdt_path) if sdt_path else _CHAR)


def _mk_para(
    block_id: str,
    runs: tuple[Run, ...],
    sdt_path: tuple[str, ...] | None = None,
) -> Paragraph:
    return Paragraph(id=block_id, revision=0, runs=runs, style=_PARA, sdt_path=sdt_path)


class TestWalk:
    def test_descends_into_body_cells_bands_and_notes_by_default(self) -> None:
        ids: list[str] = []
        walk(_rich_doc(), lambda b, _ctx: ids.append(b.id))
        assert ids == ["p1", "t1", "cellPara", "p2", "h1", "fnp"]

    def test_respects_opts_to_skip_cells_bands_and_notes(self) -> None:
        ids: list[str] = []
        walk(
            _rich_doc(),
            lambda b, _ctx: ids.append(b.id),
            WalkOptions(cells=False, bands=False, notes=False),
        )
        assert ids == ["p1", "t1", "p2"]

    def test_reports_cell_context_for_nested_blocks(self) -> None:
        ctx: BlockContext | None = None

        def visitor(b: Block, c: BlockContext) -> None:
            nonlocal ctx
            if b.id == "cellPara":
                ctx = c

        walk(_rich_doc(), visitor)
        assert ctx == BlockContext(container="body", cell=CellRef(table_id="t1", row=0, col=0))

    def test_reports_band_container_and_note_membership(self) -> None:
        seen: dict[str, BlockContext] = {}

        def visitor(b: Block, c: BlockContext) -> None:
            seen[b.id] = c

        walk(_rich_doc(), visitor)
        assert seen["h1"] == BlockContext(container="header")
        assert seen["fnp"] == BlockContext(
            container="body", note=NoteRef(kind="footnote", id="fn1")
        )


class TestQueryGetParagraphsGetTables:
    def test_collects_every_paragraph_across_stories(self) -> None:
        assert [p.id for p in get_paragraphs(_rich_doc())] == [
            "p1",
            "cellPara",
            "p2",
            "h1",
            "fnp",
        ]

    def test_body_only_paragraphs_when_bands_notes_cells_excluded(self) -> None:
        out = get_paragraphs(
            _rich_doc(), WalkOptions(bands=False, notes=False, cells=False)
        )
        assert [p.id for p in out] == ["p1", "p2"]

    def test_collects_tables(self) -> None:
        assert [t.id for t in get_tables(_rich_doc())] == ["t1"]


class TestTextOf:
    def test_returns_paragraph_run_text(self) -> None:
        assert text_of(_para("x", "abc")) == "abc"

    def test_joins_table_cells_with_tabs_and_rows_with_newlines(self) -> None:
        t = TableBlock(
            id="t",
            revision=0,
            rows=(
                TableRow(cells=(_cell("a", _para("a1", "A")), _cell("b", _para("b1", "B")))),
                TableRow(cells=(_cell("c", _para("c1", "C")),)),
            ),
        )
        assert text_of(t) == "A\tB\nC"


class TestFindParagraphs:
    def test_matches_by_substring_across_cells_bands_and_notes(self) -> None:
        hits = find_paragraphs(_rich_doc(), "world")
        assert [h.paragraph.id for h in hits] == ["p1", "p2"]

    def test_finds_text_inside_a_table_cell(self) -> None:
        hits = find_paragraphs(_rich_doc(), "inside")
        assert len(hits) == 1
        assert hits[0].context.cell == CellRef(table_id="t1", row=0, col=0)

    def test_matches_by_regexp_and_is_not_corrupted_by_a_global_flag(self) -> None:

        hits = find_paragraphs(_rich_doc(), re.compile("World", re.IGNORECASE))
        assert [h.paragraph.id for h in hits] == ["p1", "p2"]


class TestGetBlockByIdTypedGetters:
    def test_finds_a_nested_block_by_id(self) -> None:
        block = get_block_by_id(_rich_doc(), "cellPara")
        assert block is not None and block.id == "cellPara"

    def test_typed_getters_narrow_by_kind(self) -> None:
        doc = _rich_doc()
        para = get_paragraph_by_id(doc, "p1")
        assert para is not None and para.kind == "paragraph"
        assert get_paragraph_by_id(doc, "t1") is None  # t1 is a table
        table = get_table_by_id(doc, "t1")
        assert table is not None and table.kind == "table"
        assert get_image_by_id(doc, "p1") is None


class TestWalkSectionBreakBands:
    def test_visits_a_header_stored_on_an_earlier_sections_section_break_props(self) -> None:
        doc = Document(
            section=_section(),
            blocks=(
                _para(
                    "a",
                    "sec one",
                    section_break=SectionBreak(
                        type="nextPage",
                        props=SectionPatch(header=(_para("sbHeader", "break header"),)),
                    ),
                ),
                _para("b", "sec two"),
            ),
        )
        seen: dict[str, BlockContext] = {}

        def visitor(block: Block, ctx: BlockContext) -> None:
            seen[block.id] = ctx

        walk(doc, visitor)
        assert seen["sbHeader"] == BlockContext(container="header")
        assert "sbHeader" in [p.id for p in get_paragraphs(doc)]

    def test_keeps_the_band_container_for_a_table_nested_inside_a_header(self) -> None:
        # The context spread also carries `note` into cells; note bodies are
        # paragraph-only in the model, so `container` is the reachable field to pin.
        doc = Document(
            section=replace(_section(), header=(_table("htbl", _para("hcell", "head cell")),)),
            blocks=(_para("p1", "body"),),
        )
        ctx: BlockContext | None = None

        def visitor(block: Block, c: BlockContext) -> None:
            nonlocal ctx
            if block.id == "hcell":
                ctx = c

        walk(doc, visitor)
        assert ctx == BlockContext(
            container="header", cell=CellRef(table_id="htbl", row=0, col=0)
        )


class TestTextOfMultiParagraphCell:
    def test_joins_paragraphs_within_a_cell_with_newlines(self) -> None:
        t = TableBlock(
            id="t",
            revision=0,
            rows=(TableRow(cells=(_cell("c0", _para("a", "A"), _para("b", "B")),)),),
        )
        assert text_of(t) == "A\nB"


class TestGetSections:
    def test_returns_one_section_for_a_plain_document_with_the_full_block_range(
        self,
    ) -> None:
        doc = _rich_doc()
        secs = get_sections(doc)
        assert len(secs) == 1
        assert secs[0].start_block == 0
        assert secs[0].end_block == len(doc.blocks) - 1

    def test_splits_at_a_section_break_paragraph_with_per_section_block_ranges(
        self,
    ) -> None:
        doc = Document(
            section=_section(),
            blocks=(
                _para(
                    "a",
                    "sec one",
                    section_break=SectionBreak(type="nextPage", props=SectionPatch()),
                ),
                _para("b", "sec two body"),
            ),
        )
        secs = get_sections(doc)
        assert len(secs) == 2
        assert (secs[0].index, secs[0].start_block, secs[0].end_block, secs[0].break_type) == (
            0,
            0,
            0,
            "nextPage",
        )
        assert (secs[1].index, secs[1].start_block, secs[1].end_block) == (1, 1, 1)


# --- SDTs (content controls) - the primary templating surface -----------------


class TestQuerySdtFlatLookups:
    @staticmethod
    def _doc() -> Document:
        return Document(
            section=_section(),
            blocks=(
                _mk_para(
                    "para",
                    (_sdt_run("before "), _sdt_run("Ada", ("name",)), _sdt_run(" after")),
                ),
            ),
            sdts={
                "name": SdtProps(type="plainText", tag="Name", alias="Full Name"),
                "note": SdtProps(type="richText", tag="Name"),  # shares a tag with `name`
            },
        )

    def test_get_sdt_returns_props_by_id_none_otherwise(self) -> None:
        assert get_sdt(self._doc(), "name") == SdtProps(
            type="plainText", tag="Name", alias="Full Name"
        )
        assert get_sdt(self._doc(), "missing") is None
        assert get_sdt(Document(section=_section(), blocks=()), "x") is None

    def test_get_sdts_lists_every_control(self) -> None:
        assert sorted(s.id for s in get_sdts(self._doc())) == ["name", "note"]

    def test_get_sdts_by_tag_returns_every_control_sharing_the_tag(self) -> None:
        assert sorted(s.id for s in get_sdts_by_tag(self._doc(), "Name")) == ["name", "note"]
        assert get_sdts_by_tag(self._doc(), "nope") == ()

    def test_get_sdts_by_alias_filters_by_title_alias(self) -> None:
        assert [s.id for s in get_sdts_by_alias(self._doc(), "Full Name")] == ["name"]

    def test_sdt_text_reads_an_inline_controls_text(self) -> None:
        assert sdt_text(self._doc(), "name") == "Ada"


class TestQuerySdtNested:
    # `sec` is a block-level control over two paragraphs; `field` is an inline
    # control on a run WITHIN the first paragraph → nested under `sec`.

    @staticmethod
    def _doc() -> Document:
        return Document(
            section=_section(),
            blocks=(
                _mk_para(
                    "b0",
                    (_sdt_run("Label: "), _sdt_run("42", ("field",))),
                    sdt_path=("sec",),
                ),
                _mk_para("b1", (_sdt_run("more"),), sdt_path=("sec",)),
            ),
            sdts={
                "sec": SdtProps(type="richText", tag="Section"),
                "field": SdtProps(type="plainText", tag="Field"),
            },
        )

    def test_derives_roots_children_ancestors_descendants(self) -> None:
        doc = self._doc()
        assert [n.id for n in get_sdt_roots(doc)] == ["sec"]
        assert [n.id for n in get_sdt_children(doc, "sec")] == ["field"]
        assert get_sdt_children(doc, "field") == ()
        assert [n.id for n in get_sdt_ancestors(doc, "field")] == ["sec"]
        assert get_sdt_ancestors(doc, "sec") == ()
        assert [n.id for n in get_sdt_descendants(doc, "sec")] == ["field"]

    def test_nodes_carry_parent_id_path_depth_child_ids(self) -> None:
        by_id = {n.id: n for n in get_sdt_nodes(self._doc())}
        sec = by_id["sec"]
        assert (sec.path, sec.depth, sec.child_ids) == (("sec",), 0, ("field",))
        assert sec.parent_id is None
        field = by_id["field"]
        assert (
            field.parent_id,
            field.path,
            field.depth,
            field.child_ids,
        ) == ("sec", ("sec", "field"), 1, ())

    def test_get_sdt_blocks_returns_block_level_members_only(self) -> None:
        doc = self._doc()
        assert [b.id for b in get_sdt_blocks(doc, "sec")] == ["b0", "b1"]
        assert get_sdt_blocks(doc, "field") == ()  # inline control has no block members

    def test_sdt_text_block_level_joins_its_blocks_inline_reads_its_runs(self) -> None:
        doc = self._doc()
        assert sdt_text(doc, "sec") == "Label: 42\nmore"
        assert sdt_text(doc, "field") == "42"


class TestQuerySdtDeeplyNestedInline:
    # One run belongs to control `b` nested inside `a` (inline path a→b).

    @staticmethod
    def _doc() -> Document:
        return Document(
            section=_section(),
            blocks=(
                _mk_para(
                    "p",
                    (_sdt_run("x"), _sdt_run("y", ("a", "b")), _sdt_run("z")),
                ),
            ),
            sdts={"a": SdtProps(type="richText"), "b": SdtProps(type="plainText")},
        )

    def test_reads_nesting_from_a_runs_full_inline_path(self) -> None:
        doc = self._doc()
        assert [n.id for n in get_sdt_roots(doc)] == ["a"]
        assert [n.id for n in get_sdt_children(doc, "a")] == ["b"]
        assert [n.id for n in get_sdt_ancestors(doc, "b")] == ["a"]
        node = next(n for n in get_sdt_nodes(doc) if n.id == "b")
        assert (node.parent_id, node.path, node.depth) == ("a", ("a", "b"), 1)

    def test_sdt_text_includes_descendants_membership_is_by_path_containment(
        self,
    ) -> None:
        doc = self._doc()
        assert sdt_text(doc, "a") == "y"
        assert sdt_text(doc, "b") == "y"


class TestQuerySdtCellsAndBands:
    @staticmethod
    def _doc() -> Document:
        return Document(
            section=replace(
                _section(),
                header=(_mk_para("h", (_sdt_run("H "), _sdt_run("hv", ("hdr",)))),),
            ),
            blocks=(
                _table("t", _mk_para("cp", (_sdt_run("cell "), _sdt_run("cv", ("cell",))))),
            ),
            sdts={
                "cell": SdtProps(type="plainText", tag="Cell"),
                "hdr": SdtProps(type="plainText", tag="Hdr"),
            },
        )

    def test_finds_inline_controls_inside_table_cells_and_header_bands(self) -> None:
        doc = self._doc()
        assert sdt_text(doc, "cell") == "cv"
        assert sdt_text(doc, "hdr") == "hv"
        assert sorted(n.id for n in get_sdt_roots(doc)) == ["cell", "hdr"]


class TestQuerySdtEdgeCases:
    def test_a_declared_control_with_no_membership_path_is_a_childless_root_with_empty_text(
        self,
    ) -> None:
        doc = Document(
            section=_section(),
            blocks=(_mk_para("p", (_sdt_run("plain"),)),),
            sdts={"orphan": SdtProps(type="checkbox", tag="Agree", checked=True)},
        )
        first = get_sdt_nodes(doc)[0]
        assert (first.id, first.child_ids, first.path, first.depth) == (
            "orphan",
            (),
            ("orphan",),
            0,
        )
        assert first.parent_id is None
        assert sdt_text(doc, "orphan") == ""
        props = get_sdt(doc, "orphan")
        assert props is not None and props.checked is True  # checkbox value in props

    def test_no_sdts_empty_everywhere_unknown_ids_empty(self) -> None:
        doc = Document(section=_section(), blocks=(_mk_para("p", (_sdt_run("x"),)),))
        assert get_sdts(doc) == ()
        assert get_sdt_nodes(doc) == ()
        assert get_sdt_roots(doc) == ()
        assert get_sdt_children(doc, "x") == ()
        assert get_sdt_ancestors(doc, "x") == ()
        assert get_sdt_descendants(doc, "x") == ()
        assert get_sdt_blocks(doc, "x") == ()
        assert sdt_text(doc, "x") == ""
        assert get_sdt_value(doc, "x") is None


class TestQuerySdtGetValue:
    def test_reads_text_controls_as_plain_text(self) -> None:
        doc = Document(
            section=_section(),
            blocks=(_mk_para("p", (_sdt_run("Ada", ("name",)),)),),
            sdts={"name": SdtProps(type="plainText", tag="Name")},
        )
        assert get_sdt_value(doc, "name") == SdtValue(type="plainText", text="Ada")

    def test_reads_a_checkboxes_state(self) -> None:
        doc = Document(
            section=_section(),
            blocks=(_mk_para("p", (_sdt_run("x"),)),),
            sdts={"agree": SdtProps(type="checkbox", checked=True)},
        )
        assert get_sdt_value(doc, "agree") == SdtValue(type="checkbox", text="", checked=True)

    def test_resolves_a_dropdowns_selected_value_from_its_display_text(self) -> None:
        doc = Document(
            section=_section(),
            blocks=(_mk_para("p", (_sdt_run("Two", ("choice",)),)),),
            sdts={
                "choice": SdtProps(
                    type="dropDown",
                    list_items=(
                        SdtListItem(display="One", value="1"),
                        SdtListItem(display="Two", value="2"),
                    ),
                ),
            },
        )
        assert get_sdt_value(doc, "choice") == SdtValue(
            type="dropDown", text="Two", selected="2"
        )

    def test_falls_back_to_the_raw_text_for_a_combo_boxs_free_entry(self) -> None:
        doc = Document(
            section=_section(),
            blocks=(_mk_para("p", (_sdt_run("Custom", ("combo",)),)),),
            sdts={
                "combo": SdtProps(
                    type="comboBox",
                    list_items=(SdtListItem(display="Alpha", value="a"),),
                ),
            },
        )
        assert get_sdt_value(doc, "combo") == SdtValue(
            type="comboBox", text="Custom", selected="Custom"
        )

    def test_leaves_selected_none_for_a_dropdown_whose_text_matches_no_option(
        self,
    ) -> None:
        # A malformed/imported dropdown whose current text is not a listItem display.
        doc = Document(
            section=_section(),
            blocks=(_mk_para("p", (_sdt_run("Stale", ("choice",)),)),),
            sdts={
                "choice": SdtProps(
                    type="dropDown",
                    list_items=(SdtListItem(display="One", value="1"),),
                ),
            },
        )
        value = get_sdt_value(doc, "choice")
        assert value is not None
        assert value == SdtValue(type="dropDown", text="Stale")  # no `selected`
        assert value.selected is None


class TestFields:
    @staticmethod
    def _doc() -> Document:
        return Document(
            section=_section(),
            blocks=(replace(_para("b", "chart"), field_id="f2"),),
            fields={
                "f1": FieldDef(
                    id="f1",
                    instruction=" PAGE ",
                    name="PAGE",
                    kind="builtin",
                ),
                "f2": FieldDef(
                    id="f2",
                    instruction=' MYCHART "x" ',
                    name="MYCHART",
                    kind="custom",
                ),
            },
        )

    def test_looks_up_by_id_all_by_name_case_insensitive(self) -> None:
        doc = self._doc()
        f1 = get_field(doc, "f1")
        assert f1 is not None and f1.name == "PAGE"
        assert get_field(doc, "nope") is None
        assert [f.id for f in get_fields(doc)] == ["f1", "f2"]  # doc.fields order
        assert [f.id for f in get_fields_by_name(doc, "page")] == ["f1"]

    def test_get_field_blocks_returns_the_region_blocks(self) -> None:
        doc = self._doc()
        assert [b.id for b in get_field_blocks(doc, "f2")] == ["b"]
        assert get_field_blocks(doc, "f1") == ()


class TestBookmarks:
    def test_returns_a_range_by_name_and_enumerates_entries(self) -> None:
        doc = Document(
            section=_section(),
            blocks=(_para("p", "hello"),),
            bookmarks={
                "bm": BookmarkRange(
                    start=DocPosition(block_id="p", offset=0),
                    end=DocPosition(block_id="p", offset=3),
                ),
            },
        )
        assert get_bookmark(doc, "bm") == BookmarkRange(
            start=DocPosition(block_id="p", offset=0),
            end=DocPosition(block_id="p", offset=3),
        )
        assert get_bookmark(doc, "x") is None
        assert [b.name for b in get_bookmarks(doc)] == ["bm"]


class TestNotes:
    def test_enumerates_footnote_and_endnote_stories(self) -> None:
        doc = Document(
            section=_section(),
            blocks=(_para("p", "body"),),
            footnotes={"fn1": (_para("fp", "foot"),)},
            endnotes={"en1": (_para("ep", "end"),)},
        )
        assert get_footnotes(doc) == (
            NoteStory(id="fn1", paragraphs=(_para("fp", "foot"),)),
        )
        assert [n.id for n in get_endnotes(doc)] == ["en1"]
        assert get_footnotes(Document(section=_section(), blocks=())) == ()


class TestGetListItems:
    def test_resolves_markers_in_body_reading_order_resetting_deeper_levels(self) -> None:
        def li(block_id: str, level: int) -> Paragraph:
            return _para(
                block_id,
                block_id,
                list=ParaListRef(list_id="L", level=level),
            )

        doc = Document(
            section=_section(),
            blocks=(li("a", 0), li("b", 1), li("c", 0), li("d", 1)),
            lists={"L": number_list_definition("L", "decimal", ".")},
        )
        items = get_list_items(doc, "L")
        assert [(i.paragraph.id, i.level, i.marker) for i in items] == [
            ("a", 0, "1."),
            ("b", 1, "1."),
            ("c", 0, "2."),  # back to level 0 → level-1 counter resets
            ("d", 1, "1."),  # level-1 restarts at 1, proving the reset
        ]
        assert get_list_items(doc, "other") == ()


class TestStyles:
    def test_enumerates_and_looks_up_named_styles(self) -> None:
        doc = Document(
            section=_section(),
            blocks=(_para("p", "x"),),
            stylesheet=Stylesheet(
                default_style_id="Normal",
                styles=(NamedStyle(id="H1", name="Heading 1", char={}, para={}),),
            ),
        )
        assert [s.id for s in get_styles(doc)] == ["H1"]
        style = get_style_by_id(doc, "H1")
        assert style is not None and style.name == "Heading 1"
        assert get_style_by_id(doc, "nope") is None
        assert get_styles(Document(section=_section(), blocks=())) == ()


class TestBlockPath:
    def test_reports_the_container_cell_note_context_of_a_block(self) -> None:
        doc = _rich_doc()
        assert block_path(doc, "p1") == BlockContext(container="body")
        assert block_path(doc, "cellPara") == BlockContext(
            container="body", cell=CellRef(table_id="t1", row=0, col=0)
        )
        assert block_path(doc, "h1") == BlockContext(container="header")
        assert block_path(doc, "fnp") == BlockContext(
            container="body", note=NoteRef(kind="footnote", id="fn1")
        )
        assert block_path(doc, "nope") is None


class TestRangeText:
    @staticmethod
    def _doc() -> Document:
        return Document(
            section=_section(),
            blocks=(
                _para("p1", "hello world"),
                _para("p2", "second"),
                _para("p3", "third"),
            ),
        )

    def test_slices_within_a_single_block_order_independent(self) -> None:
        sel = DocSelection(
            anchor=DocPosition(block_id="p1", offset=0),
            focus=DocPosition(block_id="p1", offset=5),
        )
        assert range_text(self._doc(), sel) == "hello"
        reversed_sel = DocSelection(
            anchor=DocPosition(block_id="p1", offset=5),
            focus=DocPosition(block_id="p1", offset=0),
        )
        assert range_text(self._doc(), reversed_sel) == "hello"  # reversed → same

    def test_spans_multiple_top_level_body_blocks_joined_by_newlines(self) -> None:
        sel = DocSelection(
            anchor=DocPosition(block_id="p1", offset=6),
            focus=DocPosition(block_id="p3", offset=2),
        )
        assert range_text(self._doc(), sel) == "world\nsecond\nth"

    def test_returns_empty_string_when_an_endpoint_block_is_unknown(self) -> None:
        sel = DocSelection(
            anchor=DocPosition(block_id="p1", offset=0),
            focus=DocPosition(block_id="nope", offset=2),
        )
        assert range_text(self._doc(), sel) == ""


class TestPositionOfText:
    def test_returns_the_first_doc_position_of_a_substring_in_reading_order(self) -> None:
        assert position_of_text(_rich_doc(), "world") == DocPosition(
            block_id="p1", offset=6
        )
        assert position_of_text(_rich_doc(), "inside") == DocPosition(
            block_id="cellPara", offset=0
        )
        assert position_of_text(_rich_doc(), "nowhere") is None


class TestWalkRuns:
    def test_visits_every_run_with_its_paragraph_index_and_full_sdt_chain(self) -> None:
        doc = Document(
            section=_section(),
            blocks=(
                Paragraph(
                    id="p",
                    revision=0,
                    runs=(
                        Run("a", _CHAR),
                        Run("b", replace(_CHAR, sdt_path=("inner",))),
                    ),
                    style=_PARA,
                    sdt_path=("outer",),
                ),
            ),
            sdts={"outer": SdtProps(type="richText"), "inner": SdtProps(type="plainText")},
        )
        seen: list[tuple[str, str, int, tuple[str, ...]]] = []

        def visitor(run: Run, ctx: RunContext) -> None:
            seen.append((run.text, ctx.block.id, ctx.run_index, ctx.sdt_chain))

        walk_runs(doc, visitor)
        assert seen == [
            ("a", "p", 0, ("outer",)),  # block ancestry only
            ("b", "p", 1, ("outer", "inner")),  # block ++ inline
        ]

    def test_descends_into_cells_and_bands_like_walk(self) -> None:
        texts: list[str] = []
        walk_runs(_rich_doc(), lambda run, _ctx: texts.append(run.text))
        assert texts == [
            "hello world",
            "inside the cell",
            "goodbye world",
            "header text",
            "footnote body",
        ]


class TestCellPath:
    # A table `outer` whose single cell contains a table `inner`.
    @staticmethod
    def _outer() -> TableBlock:
        inner_table = _table("inner", _para("deep", "deep cell"))
        return TableBlock(
            id="outer",
            revision=0,
            rows=(TableRow(cells=(TableCell(id="outer-c0", blocks=(inner_table,)),)),),
        )

    def test_reports_the_full_cell_ancestry_only_for_a_table_within_a_cell(self) -> None:
        doc = Document(section=_section(), blocks=(self._outer(),))
        assert block_path(doc, "deep") == BlockContext(
            container="body",
            cell=CellRef(table_id="inner", row=0, col=0),  # innermost, back-compat
            cell_path=(
                CellRef(table_id="outer", row=0, col=0),
                CellRef(table_id="inner", row=0, col=0),
            ),
        )

    def test_keeps_the_simple_shape_no_cell_path_for_a_single_level_cell(self) -> None:
        assert block_path(_rich_doc(), "cellPara") == BlockContext(
            container="body", cell=CellRef(table_id="t1", row=0, col=0)
        )
