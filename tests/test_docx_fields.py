# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for custom field import."""

from __future__ import annotations

from docx_fixture import simple_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.model.document import FieldSpecDate, Paragraph


def fld(kind: str) -> str:
    return f'<w:r><w:fldChar w:fldCharType="{kind}"/></w:r>'


def instr(s: str) -> str:
    return f'<w:r><w:instrText xml:space="preserve">{s}</w:instrText></w:r>'


def txt(s: str) -> str:
    return f"<w:r><w:t>{s}</w:t></w:r>"


def paras(blocks: list[Paragraph]) -> list[Paragraph]:
    return [b for b in blocks if b.kind == "paragraph"]


def text(p: Paragraph) -> str:
    return "".join(r.text for r in p.runs)


# ---------------------------------------------------------------------------


def test_captures_a_single_paragraph_custom_field_keeps_its_cached_result() -> None:
    r"""
    "captures a single-paragraph custom field + keeps its cached result"
    """
    chart = instr(' MYCHART "sales-2026" ')
    body = (
        f'<w:p>{fld("begin")}{chart}{fld("separate")}'
        f'{txt("[chart]")}{fld("end")}</w:p>'
    )
    doc = run_import(simple_docx(body)).doc

    assert doc.fields is not None
    defs = list(doc.fields.values())
    assert len(defs) == 1
    assert defs[0].name == "MYCHART"
    assert defs[0].instruction == ' MYCHART "sales-2026" '
    assert defs[0].kind == "custom"

    p = paras(list(doc.blocks))[0]
    assert p.field_id == defs[0].id
    assert text(p) == "[chart]"  # cached result preserved


def test_tags_every_block_of_a_field_whose_result_spans_multiple_paragraphs() -> None:
    r"""
    "tags every block of a field whose result spans multiple paragraphs"
    """
    body = (
        f'<w:p>{fld("begin")}{instr(" WIDGET ")}{fld("separate")}{txt("Line1")}</w:p>'
        f"<w:p>{txt('Line2')}</w:p>"
        f'<w:p>{txt("Line3")}{fld("end")}</w:p>'
        f"<w:p>{txt('After')}</w:p>"
    )
    doc = run_import(simple_docx(body)).doc

    assert doc.fields is not None
    id_ = list(doc.fields.values())[0].id
    ps = paras(list(doc.blocks))
    assert all(p.field_id == id_ for p in ps[:3])
    assert text(ps[3]) == "After"
    assert ps[3].field_id is None  # outside the field


def test_captures_a_builtin_inline_field_date_as_a_field_object_not_a_custom_field() -> None:
    r"""
    "captures a built-in inline field (DATE) as a field OBJECT, not a custom field"
    """
    date_instr = instr(' DATE \\@ "M/d/yyyy" ')
    body = (
        f'<w:p>{fld("begin")}{date_instr}{fld("separate")}'
        f'{txt("1/1/2026")}{fld("end")}</w:p>'
    )
    doc = run_import(simple_docx(body)).doc

    defs = list(doc.fields.values()) if doc.fields else []
    assert len(defs) == 1
    assert defs[0].kind == "builtin"
    assert defs[0].name == "DATE"
    assert defs[0].spec == FieldSpecDate(format="M/d/yyyy")

    p = paras(list(doc.blocks))[0]
    assert p.field_id is None  # inline field - the BLOCK isn't tagged
    assert text(p) == "1/1/2026"  # cached result kept…
    run = next(r for r in p.runs if r.text == "1/1/2026")
    assert run.style.field_id == defs[0].id  # …and tagged on the run


def test_field_instruction_does_not_add_blank_paragraphs() -> None:
    r"""
    A field's INSTRUCTION code takes no line.

    A field code that spans paragraphs leaves an instruction-only paragraph
    (begin..separate with no result text) plus, in this fixture, a stray
    empty ``<w:p/>`` between two instruction paragraphs. Both are hidden so
    the layout does not push the visible text down by the field's own code;
    the result paragraph keeps its line even when its cached text is empty.
    """
    from solidwriting.layout.engine import create_layout_engine  # noqa: PLC0415

    body = (
        f'<w:p>{fld("begin")}{instr(" IF x ")}{fld("separate")}{txt("Visible")}{fld("end")}</w:p>'
    )
    doc = run_import(simple_docx(body)).doc
    ps = paras(list(doc.blocks))
    assert text(ps[0]) == "Visible"
    assert ps[0].style.mark_hidden is not True  # the result paragraph keeps its line
    ids = {p.id for p in ps}
    placed = [
        b
        for page in create_layout_engine().layout(doc).pages
        for b in page.blocks
        if b.block_id in ids
    ]
    assert len(placed) == 1  # the field's code paragraph takes no line


def test_instruction_only_paragraph_is_marked_hidden() -> None:
    r"""
    An instruction-only paragraph (no result text) is marked hidden so the
    layout takes no line for it.
    """
    body = (
        f'<w:p>{fld("begin")}{instr(" IF x = \"y\" ")}</w:p>'
        f"<w:p/>"
        f'<w:p>{fld("separate")}{txt("Visible")}{fld("end")}</w:p>'
    )
    doc = run_import(simple_docx(body)).doc
    ps = paras(list(doc.blocks))
    assert ps[0].style.mark_hidden is True  # instruction-only paragraph
    assert ps[1].style.mark_hidden is True  # stray empty <w:p/>
    assert ps[2].style.mark_hidden is not True  # the result paragraph keeps its line
    assert text(ps[2]) == "Visible"


def test_a_w_cr_outside_a_field_instruction_remains_an_inline_break() -> None:
    r"""
    Baseline: a ``w:cr`` outside a field instruction is a soft break and
    remains inside the paragraph (the instruction-phase drop is scoped to
    begin..separate).
    """
    body = '<w:p><w:r><w:t>a</w:t><w:cr/><w:t>b</w:t></w:r></w:p>'
    doc = run_import(simple_docx(body)).doc
    ps = paras(list(doc.blocks))
    assert len(ps) == 1
    assert text(ps[0]) == "a\u2028b"
