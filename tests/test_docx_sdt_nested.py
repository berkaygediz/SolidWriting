# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for DOCX SDT nested."""

from __future__ import annotations

from docx_fixture import simple_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.model.document import Document, Paragraph


def txt(s: str) -> str:
    return f"<w:r><w:t>{s}</w:t></w:r>"


def sdt(tag: str, inner: str, extra_pr: str = "") -> str:
    return (
        f'<w:sdt><w:sdtPr><w:tag w:val="{tag}"/>{extra_pr}</w:sdtPr>'
        f"<w:sdtContent>{inner}</w:sdtContent></w:sdt>"
    )


def paras(blocks) -> list[Paragraph]:
    return [b for b in blocks if b.kind == "paragraph"]


def tags_of(doc: Document, path: tuple[str, ...] | None) -> list[str]:
    """Return the tags for the controls along ``path``."""
    return [doc.sdts[i].tag for i in (path or ())]


def run_chain_tags(doc: Document, block: Paragraph, text: str) -> list[str]:
    r = next(rn for rn in block.runs if rn.text == text)
    return [*tags_of(doc, block.sdt_path), *tags_of(doc, r.style.sdt_path)]


# ---------------------------------------------------------------------------


def test_inlineininline_run_carries_outer_inner() -> None:
    r"""
    "inline-in-inline → run carries [outer, inner]"
    """
    body = f'<w:p>{sdt("outer", txt("a") + sdt("inner", txt("b")) + txt("c"))}</w:p>'
    doc = run_import(simple_docx(body)).doc
    p = paras(doc.blocks)[0]
    assert run_chain_tags(doc, p, "a") == ["outer"]
    assert run_chain_tags(doc, p, "b") == ["outer", "inner"]
    assert run_chain_tags(doc, p, "c") == ["outer"]


def test_blockinblock_blocks_carry_outer_outer_inner() -> None:
    r"""
    "block-in-block → blocks carry [outer] / [outer, inner]"
    """
    body = sdt(
        "sec",
        f"<w:p>{txt('one')}</w:p>"
        + sdt("sub", f"<w:p>{txt('two')}</w:p>")
        + f"<w:p>{txt('three')}</w:p>",
    )
    doc = run_import(simple_docx(body)).doc
    ps = paras(doc.blocks)
    one = next(p for p in ps if any(r.text == "one" for r in p.runs))
    two = next(p for p in ps if any(r.text == "two" for r in p.runs))
    three = next(p for p in ps if any(r.text == "three" for r in p.runs))
    assert tags_of(doc, one.sdt_path) == ["sec"]
    assert tags_of(doc, two.sdt_path) == ["sec", "sub"]
    assert tags_of(doc, three.sdt_path) == ["sec"]


def test_inlineinblock_block_path_on_the_paragraph_inline_path_on_the_run_split_levels() -> None:
    r"""
    "inline-in-block → block path on the paragraph, inline path on the run (split levels)"
    """
    body = sdt("sec", f'<w:p>{txt("x")}{sdt("f", txt("y"))}</w:p>')
    doc = run_import(simple_docx(body)).doc
    p = paras(doc.blocks)[0]
    assert tags_of(doc, p.sdt_path) == ["sec"]  # block-level
    x = next(r for r in p.runs if r.text == "x")
    assert tags_of(doc, x.style.sdt_path) == []  # not in the inline control
    y = next(r for r in p.runs if r.text == "y")
    assert tags_of(doc, y.style.sdt_path) == ["f"]  # inline only
    assert run_chain_tags(doc, p, "y") == ["sec", "f"]  # full chain


def test_section_wrapping_a_table_carries_the_section_cells_do_not_reinherit_it() -> None:
    r"""
    "section wrapping a TABLE → table carries the section; cell paragraphs do NOT re-inherit it"
    """

    def cell(inner: str) -> str:
        return f"<w:tc><w:tcPr/><w:p>{inner}</w:p></w:tc>"

    table = (
        "<w:tbl><w:tblPr/><w:tblGrid/><w:tr>"
        f"{cell(txt('Label'))}{cell(sdt('val', txt('200')))}"
        "</w:tr></w:tbl>"
    )
    body = sdt("sec", table)
    doc = run_import(simple_docx(body)).doc
    tbl = next(b for b in doc.blocks if b.kind == "table")
    assert tags_of(doc, tbl.sdt_path) == ["sec"]  # section wraps the table
    cell_para = tbl.rows[0].cells[1].blocks[0]
    assert isinstance(cell_para, Paragraph)
    assert cell_para.sdt_path is None  # cell does NOT re-carry the section
    inner = next(r for r in cell_para.runs if r.text == "200")
    assert tags_of(doc, inner.style.sdt_path) == ["val"]  # inner inline control


def test_checkbox_as_the_inner_leaf_control_normalizes_the_glyph() -> None:
    r"""
    "checkbox as the inner (leaf) control normalizes the glyph"
    """
    checkbox_pr = "<w14:checkbox><w14:checked w14:val=\"1\"/></w14:checkbox>"
    body = f'<w:p>{sdt("outer", sdt("cb", txt("X"), checkbox_pr))}</w:p>'
    doc = run_import(simple_docx(body)).doc
    p = paras(doc.blocks)[0]
    r = next(rn for rn in p.runs if rn.text == "☒")  # glyph-normalized from checkbox state
    assert tags_of(doc, r.style.sdt_path) == ["outer", "cb"]
