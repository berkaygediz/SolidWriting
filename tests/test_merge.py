# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for merge."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

import pytest

from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    Block,
    BookmarkRange,
    Document,
    PageMargins,
    Paragraph,
    ParaListRef,
    Run,
    SectionBreak,
    SectionPatch,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
    TocEntry,
)
from solidwriting.model.document_editor import DocumentEditor, EditorError
from solidwriting.model.lists import ListDefinition, ListLevel
from solidwriting.model.merge import MergeOptions, merge_all, merge_documents
from solidwriting.model.persist_serialize import to_json
from solidwriting.model.position import DocPosition
from solidwriting.model.sdt import SdtProps
from solidwriting.model.stylesheet import NamedStyle, Stylesheet

# ---------------------------------------------------------------------------


def sec(**overrides: Any) -> SectionProps:
    values: dict[str, Any] = {
        "page_width_px": 794,
        "page_height_px": 1123,
        "margin_px": PageMargins(top=96, right=96, bottom=96, left=96),
    }
    values.update(overrides)
    return SectionProps(**values)


def run(text: str, **style: Any) -> Run:
    return Run(text=text, style=replace(DEFAULT_CHAR_STYLE, **style))


def para(
    id: str,
    text: str,
    style: Mapping[str, Any] | None = None,
    runs: Sequence[Run] | None = None,
) -> Paragraph:
    return Paragraph(
        id=id,
        revision=0,
        runs=tuple(runs) if runs is not None else (run(text),),
        style=replace(DEFAULT_PARA_STYLE, **dict(style or {})),
    )


def doc(blocks: Sequence[Block], **extra: Any) -> Document:
    if "section" not in extra:
        extra["section"] = sec()
    return Document(blocks=tuple(blocks), **extra)


def all_block_ids(d: Document) -> list[str]:
    ids: list[str] = []

    def walk(blocks: Sequence[Block]) -> None:
        for b in blocks:
            ids.append(b.id)
            if isinstance(b, TableBlock):
                for row in b.rows:
                    for cell in row.cells:
                        walk(cell.blocks)

    walk(d.blocks)
    for paras in (d.footnotes or {}).values():
        walk(paras)
    for paras in (d.endnotes or {}).values():
        walk(paras)
    return ids


def para_with_text(d: Document, text: str) -> Paragraph:
    return next(
        b
        for b in d.blocks
        if isinstance(b, Paragraph) and b.runs and b.runs[0].text == text
    )


def snapshot(d: Document) -> str:
    return json.dumps(to_json(d), sort_keys=True)


# ---------------------------------------------------------------------------


def test_appends_blocks_with_a_section_break_seam_by_default_next_page() -> None:
    dest = doc([para("d1", "Dest")])
    source = doc([para("s1", "Src")], section=sec(page_width_px=500))

    m = merge_documents(dest, source).doc

    assert len(m.blocks) == 3  # dest, seam carrier, source
    assert m.blocks[0].id == "d1"  # destination ids never change
    seam = m.blocks[1]
    assert isinstance(seam, Paragraph)
    assert seam.style.section_break is not None
    assert seam.style.section_break.type == "nextPage"
    # The seam fully describes the DESTINATION's section (dest content keeps it).
    assert seam.style.section_break.props.page_width_px == 794
    # The source's section governs the trailing (source) section.
    assert m.section.page_width_px == 500
    # The source paragraph was cloned with a fresh id.
    assert m.blocks[2].id != "s1"
    assert m.blocks[2].runs[0].text == "Src"


def test_continuous_none_appends_inline_with_no_seam_and_keeps_the_destination_section() -> None:
    dest = doc([para("d1", "Dest")])
    source = doc([para("s1", "Src")], section=sec(page_width_px=500))

    result = merge_documents(dest, source, MergeOptions(section_break="none"))
    m = result.doc

    assert len(m.blocks) == 2  # no seam carrier
    assert m.section.page_width_px == 794  # destination governs the whole tail
    assert any(w.code == "source-section-dropped" for w in result.warnings)


def test_adopts_the_source_section_when_the_destination_is_empty() -> None:
    dest = doc([])
    source = doc([para("s1", "Src")], section=sec(page_width_px=321))

    m = merge_documents(dest, source).doc

    assert len(m.blocks) == 1
    assert m.section.page_width_px == 321


def test_remaps_every_source_id_so_nothing_collides_with_the_destination() -> None:
    dest = doc([para("p1", "D"), para("p2", "D2")])
    source = doc([para("p1", "S"), para("p2", "S2")])  # same ids on purpose

    result = merge_documents(dest, source, MergeOptions(section_break="none"))
    m = result.doc

    ids = all_block_ids(m)
    assert len(set(ids)) == len(ids)  # all unique
    assert result.id_map.blocks.get("p1") is not None
    assert result.id_map.blocks["p1"] != "p1"


def test_remaps_ids_inside_nested_table_cells() -> None:
    cell_para = para("cp", "cell")
    table = TableBlock(
        id="t1",
        revision=0,
        rows=(TableRow(cells=(TableCell(id="c1", blocks=(cell_para,)),)),),
    )
    dest = doc([para("cp", "dest reuse")])  # collides with the source cell paragraph id
    source = doc([table])

    m = merge_documents(dest, source, MergeOptions(section_break="none")).doc

    merged_table = next(b for b in m.blocks if isinstance(b, TableBlock))
    assert merged_table.id != "t1"
    merged_cell = merged_table.rows[0].cells[0]
    assert merged_cell.id != "c1"  # cell ids are freshly minted
    assert merged_cell.blocks[0].id != "cp"  # and its block was remapped


def test_use_destination_repoints_a_same_named_style_source_only_styles_are_added() -> None:
    dest_sheet = Stylesheet(
        default_style_id="Normal",
        styles=(
            NamedStyle(id="Normal", name="Normal", char={}, para={}),
            NamedStyle(id="H", name="Heading 1", char={"bold": True}, para={}),
        ),
    )
    src_sheet = Stylesheet(
        default_style_id="Normal",
        styles=(
            NamedStyle(id="Normal", name="Normal", char={}, para={}),
            # same name, different look
            NamedStyle(id="H", name="Heading 1", char={"bold": False}, para={}),
            NamedStyle(id="Cap", name="Caption", char={"italic": True}, para={}),
        ),
    )
    dest = doc([para("d1", "D")], stylesheet=dest_sheet)
    source = doc(
        [para("s1", "S", {"named_style": "H"}), para("s2", "C", {"named_style": "Cap"})],
        stylesheet=src_sheet,
    )

    result = merge_documents(
        dest, source, MergeOptions(styles="useDestination", section_break="none")
    )
    m = result.doc

    # "Heading 1" collapsed onto the destination's; "Caption" added.
    names = sorted(s.name for s in m.stylesheet.styles)
    assert names == ["Caption", "Heading 1", "Normal"]
    assert result.id_map.styles["H"] == "H"  # repointed at the destination style
    # The source paragraph that used "H" now references the destination's "H".
    s_para = para_with_text(m, "S")
    assert s_para.style.named_style == "H"
    # Every referenced style resolves in the merged sheet.
    for b in m.blocks:
        if isinstance(b, Paragraph) and b.style.named_style:
            assert any(s.id == b.style.named_style for s in m.stylesheet.styles)


def test_keep_source_renames_a_colliding_style_id_and_repoints_the_sources_references() -> None:
    dest_sheet = Stylesheet(
        default_style_id="Normal",
        styles=(NamedStyle(id="H", name="Heading 1", char={"bold": True}, para={}),),
    )
    src_sheet = Stylesheet(
        default_style_id="Normal",
        styles=(NamedStyle(id="H", name="Heading 1", char={"bold": False}, para={}),),
    )
    dest = doc([para("d1", "D")], stylesheet=dest_sheet)
    source = doc([para("s1", "S", {"named_style": "H"})], stylesheet=src_sheet)

    result = merge_documents(
        dest, source, MergeOptions(styles="keepSource", section_break="none")
    )
    m = result.doc

    assert len(m.stylesheet.styles) == 2  # both kept
    assert result.id_map.styles["H"] != "H"
    s_para = para_with_text(m, "S")
    assert s_para.style.named_style == result.id_map.styles["H"]


def test_always_remaps_colliding_list_ids_and_rewrites_list_references() -> None:
    dest = doc(
        [para("d1", "D", {"list": ParaListRef(list_id="1", level=0)})],
        lists={
            "1": ListDefinition(
                id="1",
                levels=(
                    ListLevel(
                        format="decimal",
                        text="%1.",
                        indent_left_px=24,
                        hanging_px=24,
                        start=1,
                    ),
                ),
            )
        },
    )
    source = doc(
        [para("s1", "S", {"list": ParaListRef(list_id="1", level=0)})],
        lists={
            "1": ListDefinition(
                id="1",
                levels=(
                    ListLevel(
                        format="bullet",
                        text="",
                        indent_left_px=24,
                        hanging_px=24,
                        start=1,
                        bullet_char="•",
                    ),
                ),
            )
        },
    )

    result = merge_documents(dest, source, MergeOptions(section_break="none"))
    m = result.doc

    assert len(m.lists) == 2
    new_list_id = result.id_map.lists.get("1")
    assert new_list_id is not None
    assert new_list_id != "1"
    assert new_list_id in m.lists
    s_para = para_with_text(m, "S")
    assert s_para.style.list is not None
    assert s_para.style.list.list_id == new_list_id


def test_remaps_sdt_ids_on_both_block_and_inline_paths_preserving_nesting() -> None:
    dest = doc([para("d1", "D")], sdts={"a": SdtProps(type="richText")})
    src_para = para("s1", "S", runs=[run("S", sdt_path=("a", "b"))])
    src_para = replace(src_para, sdt_path=("a",))  # block-level control
    source = doc(
        [src_para],
        sdts={"a": SdtProps(type="plainText"), "b": SdtProps(type="richText")},
    )

    result = merge_documents(dest, source, MergeOptions(section_break="none"))
    m = result.doc

    assert len(m.sdts) == 3  # dest a + source a→renamed + b
    s_para = para_with_text(m, "S")
    new_a = result.id_map.sdts["a"]
    new_b = result.id_map.sdts["b"]
    assert s_para.sdt_path == (new_a,)
    assert s_para.runs[0].style.sdt_path == (new_a, new_b)
    for sid in (new_a, new_b):
        assert sid in m.sdts


def test_remaps_footnote_refs_and_carries_the_note_bodies() -> None:
    dest = doc([para("d1", "D")], footnotes={"1": (para("dn", "dest note"),)})
    source = doc(
        [para("s1", "S", runs=[run("S", footnote_ref="1")])],
        footnotes={"1": (para("sn", "src note"),)},
    )

    result = merge_documents(dest, source, MergeOptions(section_break="none"))
    m = result.doc

    assert len(m.footnotes) == 2
    new_ref = result.id_map.footnotes["1"]
    assert new_ref != "1"
    s_para = para_with_text(m, "S")
    assert s_para.runs[0].style.footnote_ref == new_ref
    assert new_ref in m.footnotes


def test_rebases_bookmark_positions_and_renames_colliding_names_or_drops_when_told() -> None:
    dest = doc(
        [para("d1", "D")],
        bookmarks={
            "bm": BookmarkRange(
                start=DocPosition(block_id="d1", offset=0),
                end=DocPosition(block_id="d1", offset=1),
            )
        },
    )
    source = doc(
        [para("s1", "S")],
        bookmarks={
            "bm": BookmarkRange(
                start=DocPosition(block_id="s1", offset=0),
                end=DocPosition(block_id="s1", offset=1),
            )
        },
    )

    renamed = merge_documents(dest, source, MergeOptions(section_break="none"))
    assert len(renamed.doc.bookmarks) == 2
    new_name = renamed.id_map.bookmarks["bm"]
    assert new_name != "bm"
    # The renamed bookmark points at the (remapped) source block, which exists.
    pos = renamed.doc.bookmarks[new_name].start
    assert pos.block_id in all_block_ids(renamed.doc)

    dropped = merge_documents(
        dest,
        source,
        MergeOptions(section_break="none", rename_bookmarks_on_collision=False),
    )
    assert len(dropped.doc.bookmarks) == 1
    assert any(w.code == "bookmark-dropped" for w in dropped.warnings)


def test_remaps_a_toc_entry_target_to_the_merged_heading_id() -> None:
    source = doc(
        [
            para("h1", "Heading", {"outline_level": 0}),
            para("toc", "Heading", {"toc_entry": TocEntry(target_id="h1", level=0)}),
        ]
    )
    dest = doc([para("d1", "D")])

    result = merge_documents(dest, source, MergeOptions(section_break="none"))
    m = result.doc

    toc_para = next(
        b for b in m.blocks if isinstance(b, Paragraph) and b.style.toc_entry is not None
    )
    assert toc_para.style.toc_entry.target_id == result.id_map.blocks["h1"]
    assert toc_para.style.toc_entry.target_id in all_block_ids(m)


def test_does_not_mutate_the_inputs() -> None:
    dest = doc([para("d1", "D")], sdts={"a": SdtProps(type="richText")})
    sp = replace(para("d1", "S"), sdt_path=("a",))
    source = doc([sp], sdts={"a": SdtProps(type="plainText")})
    dest_before = snapshot(dest)
    source_before = snapshot(source)

    merge_documents(dest, source)

    assert snapshot(dest) == dest_before
    assert snapshot(source) == source_before


# --- mergeAll ----------------------------------------------------------------


def test_folds_n_documents_left_to_right_with_a_seam_between_each() -> None:
    a = doc([para("a1", "A")])
    b = doc([para("b1", "B")])
    c = doc([para("c1", "C")])

    m = merge_all([a, b, c]).doc

    # a, seam, b, seam, c
    assert len(m.blocks) == 5
    texts = [
        "".join(r.text for r in blk.runs)
        for blk in m.blocks
        if isinstance(blk, Paragraph)
    ]
    assert texts == ["A", "", "B", "", "C"]


def test_throws_on_an_empty_list() -> None:
    with pytest.raises(ValueError):
        merge_all([])


# --- DocumentEditor.replaceSdtContent ---------------------------------------


def with_sdt(sdt_id: str, count: int) -> Document:
    """
    plus a trailing non-member paragraph."""
    members: list[Block] = []
    for i in range(count):
        members.append(replace(para(f"m{i}", f"placeholder {i}"), sdt_path=(sdt_id,)))
    return doc(
        [*members, para("after", "after the control")],
        sdts={
            sdt_id: SdtProps(type="richText", tag="BODY", placeholder=True)
        },
    )


def test_replaces_the_controls_content_with_the_source_documents_blocks_reconciling_ids() -> None:
    editor = DocumentEditor(with_sdt("X", 2))
    source = doc(
        [para("s1", "New heading", {"named_style": "H"}), para("s2", "New body")],
        stylesheet=Stylesheet(
            default_style_id="Normal",
            styles=(NamedStyle(id="H", name="Heading 1", char={"bold": True}, para={}),),
        ),
    )

    result = editor.replace_sdt_content("X", source)

    # The two placeholders are gone; the two source blocks took their place, still
    # inside control X, and the trailing paragraph is untouched.
    texts = [
        "".join(r.text for r in b.runs) if isinstance(b, Paragraph) else ""
        for b in editor.doc.blocks
    ]
    assert texts == ["New heading", "New body", "after the control"]
    members = [b for b in editor.doc.blocks if b.sdt_path and "X" in b.sdt_path]
    assert len(members) == 2
    assert all(b.id not in ("s1", "s2") for b in members)  # ids remapped
    # The source's style was merged in and its reference resolves.
    assert any(s.name == "Heading 1" for s in editor.doc.stylesheet.styles)
    assert result.id_map.blocks.get("s1") is not None
    # The control now holds real content - its placeholder flag was cleared.
    assert editor.doc.sdts["X"].placeholder is False
    # One undoable step restores the placeholders.
    editor.undo()
    restored = [b for b in editor.doc.blocks if b.sdt_path and "X" in b.sdt_path]
    assert len(restored) == 2
    assert editor.doc.blocks[0].runs[0].text == "placeholder 0"


def test_preserves_ancestry_source_blocks_nest_inside_the_target_control() -> None:
    # Control X is nested inside an outer control O.
    p = replace(para("m0", "placeholder"), sdt_path=("O", "X"))
    dest = doc(
        [p, para("after", "tail")],
        sdts={"O": SdtProps(type="richText"), "X": SdtProps(type="richText")},
    )
    editor = DocumentEditor(dest)

    editor.replace_sdt_content("X", doc([para("s1", "in")]))

    member = next(b for b in editor.doc.blocks if b.sdt_path and "X" in b.sdt_path)
    assert member.sdt_path == ("O", "X")  # outer control retained, X preserved


def test_keeps_the_sources_own_nested_controls_prepended_under_the_target() -> None:
    p = replace(para("m0", "placeholder"), sdt_path=("X",))
    dest = doc([p], sdts={"X": SdtProps(type="richText")})
    src_inner = replace(para("s1", "inner"), sdt_path=("inner",))
    source = doc([src_inner], sdts={"inner": SdtProps(type="richText")})
    editor = DocumentEditor(dest)

    result = editor.replace_sdt_content("X", source)

    member = next(b for b in editor.doc.blocks if b.id == result.id_map.blocks["s1"])
    new_inner = result.id_map.sdts["inner"]
    assert member.sdt_path == ("X", new_inner)  # X (target) wraps the source's control


def test_throws_for_an_unknown_inline_or_non_body_control() -> None:
    editor = DocumentEditor(with_sdt("X", 1))
    with pytest.raises(EditorError, match="not found"):
        editor.replace_sdt_content("nope", doc([para("s1", "x")]))

    # inline control
    inline_doc = doc(
        [para("p1", "hi", runs=[run("hi", sdt_path=("I",))])],
        sdts={"I": SdtProps(type="richText")},
    )
    inline_editor = DocumentEditor(inline_doc)
    with pytest.raises(EditorError, match="inline"):
        inline_editor.replace_sdt_content("I", doc([para("s1", "x")]))

    # block-level control NOT at the top level of the body (inside a table cell)
    cell_para = replace(para("cp", "in cell"), sdt_path=("C",))
    table = TableBlock(
        id="t1",
        revision=0,
        rows=(TableRow(cells=(TableCell(id="c1", blocks=(cell_para,)),)),),
    )
    cell_editor = DocumentEditor(
        doc([table], sdts={"C": SdtProps(type="richText")})
    )
    with pytest.raises(EditorError, match="not supported"):
        cell_editor.replace_sdt_content("C", doc([para("s1", "x")]))


# --- DocumentEditor.setSectionBand / setSectionFooter ------------------------


def test_sets_the_body_final_sections_footer_on_the_document() -> None:
    editor = DocumentEditor(doc([para("b1", "Body")]))
    editor.set_section_footer(0, [para("f1", "Footer")])
    assert editor.doc.section.footer is not None
    assert editor.doc.section.footer[0].runs[0].text == "Footer"
    editor.undo()
    assert editor.doc.section.footer is None


def test_sets_a_mid_document_sections_footer_on_its_break_paragraph() -> None:
    brk = para("b1", "", {"section_break": SectionBreak(type="nextPage", props=SectionPatch())})
    editor = DocumentEditor(doc([brk, para("b2", "Body 2")]))
    assert editor.doc.section.footer is None

    # section 0 ends at the break paragraph
    editor.set_section_footer(0, [para("f1", "First footer")])

    updated = editor.doc.blocks[0]
    assert isinstance(updated, Paragraph)
    assert updated.style.section_break is not None
    assert updated.style.section_break.props.footer is not None
    assert len(updated.style.section_break.props.footer) == 1
    assert editor.doc.section.footer is None  # the body section is untouched


def test_throws_when_the_section_index_is_out_of_range() -> None:
    editor = DocumentEditor(doc([para("b1", "Body")]))
    with pytest.raises(EditorError):
        editor.set_section_footer(3, None)


# --- DocumentEditor.append ---------------------------------------------------


def test_appends_as_one_undoable_step_and_reports_the_id_map() -> None:
    editor = DocumentEditor(doc([para("d1", "Dest")]))
    before = len(editor.doc.blocks)

    result = editor.append(doc([para("s1", "Src")]), MergeOptions(section_break="none"))

    assert len(editor.doc.blocks) == before + 1
    assert result.id_map.blocks.get("s1") is not None
    assert editor.can_undo

    editor.undo()
    assert len(editor.doc.blocks) == before
    assert editor.doc.blocks[0].id == "d1"

    editor.redo()
    assert len(editor.doc.blocks) == before + 1
