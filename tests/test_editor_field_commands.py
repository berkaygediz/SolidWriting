# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for field/TOC commands."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime

from docx_fixture import (
    CONTENT_TYPES_XML,
    PNG_1PX,
    REL_TYPES,
    RelSpec,
    document_xml,
    drawing_xml,
    make_docx,
    rels_xml,
    simple_docx,
    styled_docx,
    styles_part_xml,
)

from solidwriting.editor.commands import (
    edit_field_cmd,
    field_at_block,
    insert_field_cmd,
    insert_toc_cmd,
    replace_field_result_cmd,
    set_toc_switches_cmd,
    update_toc_field_cmd,
)
from solidwriting.editor.state import EditorState
from solidwriting.formats.docx.fragment import parse_ooxml_fragment
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import RunImportOpts
from solidwriting.model.document import (
    Block,
    Document,
    FieldSpecDate,
    FieldSpecIf,
    FieldSpecPage,
    Paragraph,
    Run,
)
from solidwriting.model.ops import apply_op
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.toc import LevelRange, TocSwitches

# --- module-level helpers --------------

def fld(t: str) -> str:
    return f'<w:r><w:fldChar w:fldCharType="{t}"/></w:r>'


def instr(s: str) -> str:
    return f'<w:r><w:instrText xml:space="preserve">{s}</w:instrText></w:r>'


def txt(s: str) -> str:
    return f"<w:r><w:t>{s}</w:t></w:r>"


MYCHART_INSTR = ' MYCHART "x" '  
TOC_INSTR = ' TOC \\o "1-3" \\h '  


def apply(state: EditorState, cmd: object) -> Document:
    trn = cmd(state)  # type: ignore[operator]
    assert trn is not None, "no transaction"
    doc = state.doc
    for op in trn.ops:
        doc = apply_op(doc, op).doc
    return doc


def custom_field_doc() -> Document:
    body = (
        f"<w:p>{txt('Intro')}</w:p>"
        f"<w:p>{fld('begin')}{instr(MYCHART_INSTR)}{fld('separate')}"
        f"{txt('[old]')}{fld('end')}</w:p>"
        f"<w:p>{txt('Outro')}</w:p>"
    )
    return run_import(simple_docx(body)).doc


def para_of(doc: Document) -> Paragraph:
    return next(b for b in doc.blocks if isinstance(b, Paragraph))


def first_field_id(doc: Document) -> str:
    assert doc.fields, "fixture has no fields"
    return next(iter(doc.fields))


def text_of(p: Paragraph) -> str:
    return "".join(r.text for r in p.runs)


def paragraphs(blocks: Sequence[Block]) -> list[Paragraph]:
    return [b for b in blocks if isinstance(b, Paragraph)]


def toc_entries(blocks: Sequence[Block]) -> list[Paragraph]:
    return [b for b in paragraphs(blocks) if b.style.toc_entry is not None]


# ---------------------------------------------------------------------------


def test_parses_a_fragment_of_paragraphs_a_table_into_blocks() -> None:
    r"""parses a fragment of paragraphs + a table into blocks"""
    blocks = parse_ooxml_fragment(
        f"<w:p>{txt('A')}</w:p>"
        '<w:tbl><w:tblGrid><w:gridCol w:w="5000"/></w:tblGrid>'
        f"<w:tr><w:tc><w:p>{txt('cell')}</w:p></w:tc></w:tr></w:tbl>"
        f"<w:p>{txt('B')}</w:p>"
    )
    assert [b.kind for b in blocks] == ["paragraph", "table", "paragraph"]


# ---------------------------------------------------------------------------


def test_classifies_custom_field_blocks_and_ignores_plain_ones() -> None:
    """classifies custom-field blocks and ignores plain ones"""
    doc = custom_field_doc()
    field_para = next(
        b for b in doc.blocks if isinstance(b, Paragraph) and b.field_id is not None
    )
    at = field_at_block(doc, field_para.id)
    assert at is not None
    assert at.kind == "custom"
    assert doc.fields is not None
    assert at.def_ == doc.fields[field_para.field_id]

    plain = next(b for b in doc.blocks if isinstance(b, Paragraph) and not b.field_id)
    assert field_at_block(doc, plain.id) is None


# ---------------------------------------------------------------------------


def test_swaps_the_field_result_re_stamps_fieldid_and_keeps_the_field_definition() -> None:
    """swaps the field result, re-stamps fieldId, and keeps the field definition"""
    doc = custom_field_doc()
    field_id = first_field_id(doc)
    fresh = parse_ooxml_fragment(f"<w:p>{txt('New A')}</w:p><w:p>{txt('New B')}</w:p>")

    out = apply(
        EditorState(doc=doc, selection=None),
        replace_field_result_cmd(field_id, fresh),
    )

    # Definition preserved.
    assert doc.fields is not None and out.fields is not None
    assert out.fields[field_id].instruction == ' MYCHART "x" '
    # The result region is now the two new paragraphs, both tagged, in place.
    tagged = [
        b
        for b in out.blocks
        if isinstance(b, Paragraph) and b.field_id == field_id
    ]
    assert [text_of(p) for p in tagged] == ["New A", "New B"]
    # Surrounding content untouched and order preserved.
    all_text = [text_of(b) for b in out.blocks if isinstance(b, Paragraph) and text_of(b)]
    assert all_text == ["Intro", "New A", "New B", "Outro"]


def test_accepts_a_full_docx_result_with_an_image_blocks_splice_in_image_tagged() -> None:
    """accepts a full .docx result (with an image) - blocks splice in, image tagged"""
    # A full sample_d860a5bda0a5 is how a resolver passes images/rich content: imported
    # through the normal import pipeline (run_import wraps the core importer), then blocks.
    image_docx = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(
                f"<w:p><w:r>{drawing_xml('rId1', 914400, 914400)}</w:r></w:p>"
            ),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec(id="rId1", type=REL_TYPES.image, target="media/image1.png")]
            ),
            "word/media/image1.png": PNG_1PX,
        }
    )
    fresh = run_import(
        image_docx, None, RunImportOpts(collect_media_bytes=True)
    ).doc.blocks
    assert any(b.kind == "image" for b in fresh)

    doc = custom_field_doc()
    field_id = first_field_id(doc)
    out = apply(
        EditorState(doc=doc, selection=None),
        replace_field_result_cmd(field_id, fresh),
    )
    img = next((b for b in out.blocks if b.kind == "image"), None)
    assert img is not None
    assert img.field_id == field_id  # image carries field membership
    assert doc.fields is not None and out.fields is not None
    assert out.fields[field_id].name == "MYCHART"  # definition intact


# ---------------------------------------------------------------------------


def _toc_entry(anchor: str, label: str, page: str) -> str:
    rpr = '<w:rPr><w:rFonts w:ascii="Verdana"/><w:sz w:val="30"/></w:rPr>'
    return (
        f"<w:p><w:pPr>{rpr}</w:pPr>"
        f'<w:hyperlink w:anchor="{anchor}">'
        f"<w:r>{rpr}<w:t>{label}</w:t></w:r>"
        f"<w:r><w:tab/></w:r>"
        f"<w:r><w:t>{page}</w:t></w:r>"
        f"</w:hyperlink></w:p>"
    )


def _toc_head(anchor: str, label: str) -> str:
    i = re.sub(r"\D", "", anchor)
    return (
        f'<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
        f'<w:bookmarkStart w:id="{i}" w:name="{anchor}"/>'
        f"<w:r><w:t>{label}</w:t></w:r>"
        f'<w:bookmarkEnd w:id="{i}"/></w:p>'
    )


def _toc_field_open() -> str:
    return (
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        + instr(TOC_INSTR)
        + '<w:r><w:fldChar w:fldCharType="separate"/></w:r></w:p>'
    )


def test_adds_no_title_and_keeps_the_entry_font_15px_sz_30() -> None:
    r"""adds no title and keeps the entry font (15px = sz 30)"""
    body = (
        _toc_field_open()
        + _toc_entry("_Toc1", "Chapter One", "3")
        + _toc_entry("_Toc2", "Chapter Two", "5")
        + _toc_head("_Toc1", "Chapter One")
        + _toc_head("_Toc2", "Chapter Two")
    )
    doc = run_import(simple_docx(body)).doc
    assert len(toc_entries(doc.blocks)) == 2

    out = apply(EditorState(doc=doc, selection=None), update_toc_field_cmd())
    ps = paragraphs(out.blocks)
    # No injected "Table of Contents" title.
    assert not any(
        p.style.named_style == "tocTitle" or text_of(p) == "Table of Contents" for p in ps
    )
    # Entries preserved with their imported font (Verdana, 15px), not Georgia.
    entries = [p for p in ps if p.style.toc_entry is not None]
    assert len(entries) == 2
    run0 = entries[0].runs[0]
    assert "Verdana" in (run0.style.font_family or "")
    # sz 30 = 15pt = 20px (preserved, not the 14px default)
    assert run0.style.font_size_px == 20
    assert run0.style.link is None  # stale #anchor stripped


def test_strips_the_hyperlink_underline_blue_and_rstyle_from_regenerated_entries() -> None:
    """Strip the hyperlink underline, blue and rStyle from regenerated entries.

    No underscored links remain after a TOC field update.
    """

    # indent - split with a backslash continuation so the docstring VALUE stays
    # one verbatim string (precedent: test_editor_font_format_commands.py).
    # OOXML styles TOC entries with the "Hyperlink" character style (underline + blue),
    # applied via BOTH a `w:rStyle` reference (→ CharStyle.charStyleId) and the direct
    # formatting it resolves to, plus the internal `\l` link. Regenerating would
    # sample that look verbatim, so an updated TOC read as underlined blue links - and a
    # retained charStyleId would re-emit `w:rStyle` on export so OOXML reapplies it. The
    # link, its underline/colour, AND the style reference must all be dropped.
    styles = styles_part_xml(
        '<w:style w:type="character" w:styleId="Hyperlink"><w:name w:val="Hyperlink"/>'
        "<w:rPr><w:u w:val=\"single\"/><w:color w:val=\"0563C1\"/></w:rPr></w:style>"
    )

    def link_entry(anchor: str, label: str, page: str) -> str:
        return (
            '<w:p><w:pPr><w:pStyle w:val="TOC1"/></w:pPr>'
            f'<w:hyperlink w:anchor="{anchor}"><w:r><w:rPr>'
            '<w:rStyle w:val="Hyperlink"/><w:u w:val="single"/>'
            f'<w:color w:val="0563C1"/></w:rPr><w:t>{label}</w:t></w:r>'
            f"<w:r><w:tab/></w:r><w:r><w:t>{page}</w:t></w:r>"
            f"</w:hyperlink></w:p>"
        )

    body = (
        _toc_field_open()
        + link_entry("_Toc1", "Chapter One", "3")
        + link_entry("_Toc2", "Chapter Two", "5")
        + _toc_head("_Toc1", "Chapter One")
        + _toc_head("_Toc2", "Chapter Two")
    )
    doc = run_import(styled_docx(body, styles)).doc
    # Imported entries carry the hyperlink look - direct formatting AND the style ref.
    imported = toc_entries(doc.blocks)
    assert imported[0].runs[0].style.underline is True
    assert imported[0].runs[0].style.color.lower() == "#0563c1"
    assert imported[0].runs[0].style.char_style_id == "Hyperlink"

    out = apply(EditorState(doc=doc, selection=None), update_toc_field_cmd())
    regenerated = toc_entries(out.blocks)
    assert len(regenerated) == 2
    for e in regenerated:
        assert e.runs[0].style.underline is False  # no underline
        assert e.runs[0].style.color.lower() != "#0563c1"  # not the hyperlink blue
        assert e.runs[0].style.link is None  # no per-run link
        assert e.runs[0].style.char_style_id is None  # no "Hyperlink" rStyle reference


def test_the_ribbon_insert_update_insert_toc_cmd_no_opts_also_preserves_the_look() -> None:
    """the ribbon insert/update (insert_toc_cmd, no opts) also preserves the look"""
    # Regression: the ribbon "Insert / update table of contents" button calls
    # insert_toc_cmd() with NO options. Regenerating an existing imported TOC must
    # preserve its title presence + entry styling, not clobber it with the editor
    # defaults - the same fix the context-menu "Update Field (TOC)" already had.
    body = (
        _toc_field_open()
        + _toc_entry("_Toc1", "Chapter One", "3")
        + _toc_entry("_Toc2", "Chapter Two", "5")
        + _toc_head("_Toc1", "Chapter One")
        + _toc_head("_Toc2", "Chapter Two")
    )
    doc = run_import(simple_docx(body)).doc

    out = apply(EditorState(doc=doc, selection=None), insert_toc_cmd())
    ps = paragraphs(out.blocks)
    assert not any(
        p.style.named_style == "tocTitle" or text_of(p) == "Table of Contents" for p in ps
    )
    entries = [p for p in ps if p.style.toc_entry is not None]
    assert len(entries) == 2
    run0 = entries[0].runs[0]
    assert "Verdana" in (run0.style.font_family or "")
    assert run0.style.font_size_px == 20  # preserved, not the 14px default


def test_set_toc_switches_cmd_persists_the_new_instruction_and_regenerates_the_o_range() -> None:
    r"""setTocSwitchesCmd persists the new instruction and regenerates honoring the \o range"""
    # backslash continuation keeps the docstring VALUE verbatim


    def head_lvl(anchor: str, label: str, lvl: int) -> str:
        i = re.sub(r"\D", "", anchor)
        return (
            f'<w:p><w:pPr><w:pStyle w:val="Heading{lvl}"/></w:pPr>'
            f'<w:bookmarkStart w:id="{i}" w:name="{anchor}"/>'
            f"<w:r><w:t>{label}</w:t></w:r>"
            f'<w:bookmarkEnd w:id="{i}"/></w:p>'
        )

    body = (
        _toc_field_open()
        + _toc_entry("_Toc1", "Alpha", "1")
        + head_lvl("_Toc1", "Alpha", 1)
        + head_lvl("_Toc2", "Beta", 2)
        + head_lvl("_Toc3", "Gamma", 3)
    )
    doc = run_import(simple_docx(body)).doc

    # Narrow to levels 1-2 and add \z: Gamma (level 3) must drop out.
    out = apply(
        EditorState(doc=doc, selection=None),
        set_toc_switches_cmd(
            TocSwitches(
                outline_range=LevelRange(from_=1, to=2),
                use_outline_levels=False,
                hyperlinks=True,
                hide_in_web=True,
            )
        ),
    )
    assert out.toc_instruction == ' TOC \\o "1-2" \\h \\z '
    labels = [text_of(p) for p in toc_entries(out.blocks)]
    assert labels == ["Alpha", "Beta"]  # Gamma (level 3) excluded by the narrowed range


# ---------------------------------------------------------------------------


def hello_doc() -> Document:
    return run_import(simple_docx(f"<w:p>{txt('Hello')}</w:p>")).doc


def caret_end(doc: Document) -> DocSelection:
    pid = para_of(doc).id
    pos = DocPosition(block_id=pid, offset=5)
    return DocSelection(anchor=pos, focus=pos)


def test_page_inserts_a_fieldid_tagged_page_run_and_registers_a_builtin_def() -> None:
    r"""PAGE inserts a fieldId-tagged {page} run and registers a builtin def"""
    doc = hello_doc()
    out = apply(
        EditorState(doc=doc, selection=caret_end(doc)),
        insert_field_cmd(FieldSpecPage()),
    )
    r = next((x for x in para_of(out).runs if x.text == "{page}"), None)
    assert r is not None and r.style.field_id is not None
    assert out.fields is not None
    defn = out.fields[r.style.field_id]
    assert defn.kind == "builtin"
    assert defn.name == "PAGE"
    assert "PAGE" in defn.instruction


def test_date_materializes_formatted_text_tagged_with_the_field_id() -> None:
    """DATE materializes formatted text tagged with the field id"""
    doc = hello_doc()
    out = apply(
        EditorState(doc=doc, selection=caret_end(doc)),
        insert_field_cmd(FieldSpecDate(format="yyyy")),
    )
    yr = str(datetime.now().year)
    r = next((x for x in para_of(out).runs if x.text == yr), None)
    assert r is not None and r.style.field_id is not None


def test_if_inserts_the_chosen_rich_branch_as_the_result() -> None:
    """IF inserts the chosen rich branch as the result"""
    doc = hello_doc()
    base_style = para_of(doc).runs[0].style
    if_spec = FieldSpecIf(
        operand_a="2",
        op=">",
        operand_b="1",
        true_runs=(Run(text="BIG", style=base_style),),
        false_runs=(Run(text="small", style=base_style),),
    )
    out = apply(
        EditorState(doc=doc, selection=caret_end(doc)),
        insert_field_cmd(if_spec),
    )
    assert any(x.text == "BIG" and x.style.field_id for x in para_of(out).runs)


def test_edit_field_cmd_changes_a_page_fields_format_to_roman_in_place() -> None:
    """editFieldCmd changes a PAGE field's format to roman in place"""
    doc = hello_doc()
    doc1 = apply(
        EditorState(doc=doc, selection=caret_end(doc)),
        insert_field_cmd(FieldSpecPage()),
    )
    fid = next(x.style.field_id for x in para_of(doc1).runs if x.text == "{page}")
    doc2 = apply(
        EditorState(doc=doc1, selection=None),
        edit_field_cmd(fid, FieldSpecPage(num_fmt="roman")),
    )
    assert any(
        x.text == "{page:roman}" and x.style.field_id == fid for x in para_of(doc2).runs
    )
    assert doc2.fields is not None
    assert "roman" in doc2.fields[fid].instruction
