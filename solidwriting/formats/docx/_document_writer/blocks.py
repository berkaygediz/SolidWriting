# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Block dispatch, streaming block emission, TOC fields, and custom fields."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator, Sequence
from dataclasses import replace

from unified_libs.math.layout.equation_layout import EQUATION_DISPLAY_PX
from unified_libs.math.mathml.to_omml import mathml_to_omml
from unified_libs.xml.write import el, text_el

from solidwriting.formats.docx._document_writer.context import PartCtx, _sdt_id_at
from solidwriting.formats.docx._document_writer.images import image_paragraph_xml
from solidwriting.formats.docx._document_writer.paragraph import p_pr_xml, paragraph_xml
from solidwriting.formats.docx._document_writer.runs import (
    fld_run,
    instr_run,
    runs_xml,
    sdt_pr_xml,
)
from solidwriting.formats.docx.style_props import run_props_xml
from solidwriting.formats.export_units import px_to_half_points
from solidwriting.layout.block_registry import get_block_type
from solidwriting.model.document import Block, CustomBlock, EquationBlock, Paragraph
from solidwriting.model.toc import in_range, parse_toc_instruction

# Keep the historical logger name so existing log filters keep matching.
logger = logging.getLogger("solidwriting.formats.docx.document_xml")


def block_xml(block: Block, ctx: PartCtx) -> str:
    if block.kind == "paragraph":
        return paragraph_xml(block, ctx)
    if block.kind == "table":
        from solidwriting.formats.docx._document_writer.tables import table_xml

        return table_xml(block, ctx)
    if block.kind == "equation":
        return equation_paragraph_xml(block, ctx)
    if block.kind == "custom":
        return custom_block_xml(block, ctx)
    if block.kind == "shape":
        from solidwriting.formats.docx._document_writer.shapes import shape_paragraph_xml

        return shape_paragraph_xml(block, ctx)
    return image_paragraph_xml(block, ctx)


def custom_block_xml(block: CustomBlock, ctx: PartCtx) -> str:
    type_def = get_block_type(block.custom_type)
    to_ooxml = getattr(type_def, "to_ooxml", None) if type_def is not None else None
    if to_ooxml is not None:
        try:
            return to_ooxml(block.data)
        except Exception as exc:  # noqa: BLE001
            logger.error('[solidwriting] custom block "%s" toOOXML() threw', block.custom_type, exc)
    ctx.warn("custom-block-dropped", block.custom_type)
    return el("w:p")  # placeholder so surrounding block indices stay sane


def equation_paragraph_xml(block: EquationBlock, ctx: PartCtx) -> str:
    # ctx is unused (OMML needs no part context) - kept for dispatch parity.
    o_math = mathml_to_omml(replace(block.equation, display=False))
    scale = block.scale if block.scale is not None else 1
    p_pr = ""
    if scale != 1:
        sz = px_to_half_points(EQUATION_DISPLAY_PX * scale)
        run_pr = el("w:rPr", None, el("w:sz", {"w:val": sz}) + el("w:szCs", {"w:val": sz}))
        # The paragraph mark preserves the model scale on import; OOXML uses the
        # math runs' own character properties to size the visible equation.
        o_math = re.sub(r"(<m:r>(?:<m:rPr>.*?</m:rPr>)?)", lambda m: m[1] + run_pr, o_math)
        p_pr = el("w:pPr", None, run_pr)
    jc = "left" if block.align == "left" else "right" if block.align == "right" else "center"
    pr = el("m:oMathParaPr", None, el("m:jc", {"m:val": jc}))
    math_para = el("m:oMathPara", None, pr + o_math)
    # m:oMathPara is NOT a valid child of w:body - it must live inside a paragraph.
    return el("w:p", None, p_pr + math_para)


def iter_emit_blocks(
    blocks: Sequence[Block], depth: int, ctx: PartCtx
) -> Iterator[str]:
    """Yield top-level XML chunks instead of building one huge string.

    the 64k-page document's ``word/document.xml`` is 423 MB. The
    writer streams these chunks straight into the zip entry, so the full
    string never has to exist in memory.
    """
    i = 0
    while i < len(blocks):
        path = getattr(blocks[i], "sdt_path", None)
        if not path or len(path) <= depth:
            seg: list[Block] = []
            while i < len(blocks) and len(getattr(blocks[i], "sdt_path", None) or ()) <= depth:
                seg.append(blocks[i])
                i += 1
            yield from iter_leaf_blocks(seg, ctx)
        else:
            sdt_id = path[depth]
            seg = []
            while (
                i < len(blocks)
                and _sdt_id_at(getattr(blocks[i], "sdt_path", None), depth) == sdt_id
            ):
                seg.append(blocks[i])
                i += 1
            props = ctx.sdts.get(sdt_id)
            inner = "".join(iter_emit_blocks(seg, depth + 1, ctx))
            yield el(
                "w:sdt",
                None,
                sdt_pr_xml(props) + el("w:sdtContent", None, inner),
            )


def emit_blocks(blocks: Sequence[Block], depth: int, ctx: PartCtx) -> str:
    return "".join(iter_emit_blocks(blocks, depth, ctx))


def is_toc_entry(b: Block) -> bool:
    return b.kind == "paragraph" and bool(b.style.toc_entry)


def iter_leaf_blocks(blocks: Sequence[Block], ctx: PartCtx) -> Iterator[str]:
    i = 0
    while i < len(blocks):
        b = blocks[i]
        if is_toc_entry(b):
            group: list[Paragraph] = []
            while i < len(blocks) and is_toc_entry(blocks[i]):
                head = blocks[i]
                assert head.kind == "paragraph"
                group.append(head)
                i += 1
            yield from iter_toc_field_xml(group, ctx)
        elif b.field_id and ctx.fields and ctx.fields.get(b.field_id) is not None:
            field_id = b.field_id
            group_blocks: list[Block] = []
            while i < len(blocks) and blocks[i].field_id == field_id:
                group_blocks.append(blocks[i])
                i += 1
            yield field_region_xml(group_blocks, ctx)
        else:
            yield block_xml(b, ctx)
            i += 1


def emit_leaf_blocks(blocks: Sequence[Block], ctx: PartCtx) -> str:
    return "".join(iter_leaf_blocks(blocks, ctx))


# ---------------------------------------------------------------------------
# Live TOC field.


def pageref_field_xml(anchor: str, num_text: str, r_pr: str) -> str:
    return (
        fld_run("begin")
        + instr_run(f" PAGEREF {anchor} \\h ")
        + fld_run("separate")
        + el("w:r", None, r_pr + (text_el(num_text) if len(num_text) > 0 else ""))
        + fld_run("end")
    )


def iter_toc_field_xml(
    entries: Sequence[Paragraph], ctx: PartCtx
) -> Iterator[str]:
    """Yield one TOC entry paragraph at a time.

    The old whole-field string used ``out +=`` per entry, so a large TOC paid
    an O(n^2) copy and handed the streaming writer one multi-megabyte chunk
    (measured 4.7 MB / ~1s of GIL on the 707-page fixture). One paragraph per
    yield keeps the save loop responsive and lets the zip entry consume the
    field incrementally.
    """
    instr = (
        ctx.toc_instruction
        if ctx.toc_instruction is not None
        else ' TOC \\o "1-3" \\h \\z \\u '
    )
    sw = parse_toc_instruction(instr)
    # default TOC is \h when the document carried no preserved instruction
    hyperlink = sw.hyperlinks or ctx.toc_instruction is None
    last = len(entries) - 1
    for i, p in enumerate(entries):
        r_pr = run_props_xml(p.runs[0].style, p.runs[0].text) if p.runs else ""
        assert p.style.toc_entry is not None
        target_id = p.style.toc_entry.target_id
        level = p.style.toc_entry.level
        want_number = not in_range(sw.hide_page_number_range, level)
        anchor = (
            ctx.ensure_toc_bookmark(target_id)
            if (want_number or hyperlink) and ctx.ensure_toc_bookmark is not None
            else None
        )
        inner = ""
        if i == 0:
            inner += fld_run("begin") + instr_run(instr) + fld_run("separate")
        entry = runs_xml(p.runs, ctx)  # the entry label
        if anchor and want_number:
            page = ctx.toc_pages.get(target_id) if ctx.toc_pages is not None else None
            num_text = str(page) if page is not None else ""
            entry += el("w:r", None, r_pr + el("w:tab")) + pageref_field_xml(
                anchor, num_text, r_pr
            )
        if hyperlink and anchor:
            entry = el("w:hyperlink", {"w:anchor": anchor, "w:history": "1"}, entry)
        inner += entry
        if i == last:
            inner += fld_run("end")
        yield el("w:p", None, p_pr_xml(p.style, ctx) + inner)


def toc_field_xml(entries: Sequence[Paragraph], ctx: PartCtx) -> str:
    return "".join(iter_toc_field_xml(entries, ctx))


# ---------------------------------------------------------------------------
# Generic custom field.


def inject_after_p_pr(p_xml: str, frag: str) -> str:
    at = p_xml.find("</w:pPr>")
    if at >= 0:
        return p_xml[: at + 8] + frag + p_xml[at + 8 :]
    m = re.search(r"<w:p(?:\s[^>]*)?>", p_xml)
    if m:
        i = m.end()
        return p_xml[:i] + frag + p_xml[i:]
    return frag + p_xml


def inject_before_p_close(p_xml: str, frag: str) -> str:
    at = p_xml.rfind("</w:p>")
    return p_xml[:at] + frag + p_xml[at:] if at >= 0 else p_xml + frag


def field_region_xml(blocks: Sequence[Block], ctx: PartCtx) -> str:
    fields = ctx.fields if ctx.fields is not None else {}
    defn = fields.get(blocks[0].field_id) if blocks[0].field_id else None
    instruction = getattr(defn, "instruction", None) if defn is not None else None
    instr = instruction if instruction is not None else " "
    prefix = (
        fld_run("begin", dirty=bool(getattr(defn, "dirty", False)))
        + instr_run(instr)
        + fld_run("separate")
    )
    suffix = fld_run("end")
    rendered = [block_xml(b, ctx) for b in blocks]
    # The field boundary runs must live inside a paragraph; if the first/last result
    # block is a table/image, carry the boundary on a synthetic empty paragraph.
    head = ""
    tail = ""
    if blocks[0].kind == "paragraph":
        rendered[0] = inject_after_p_pr(rendered[0], prefix)
    else:
        head = el("w:p", None, prefix)
    last = len(rendered) - 1
    if blocks[last].kind == "paragraph":
        rendered[last] = inject_before_p_close(rendered[last], suffix)
    else:
        tail = el("w:p", None, suffix)
    return head + "".join(rendered) + tail
