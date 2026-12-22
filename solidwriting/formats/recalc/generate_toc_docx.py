# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Generate a table of contents in a DOCX package."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field

from unified_libs.xml.write import el, escape_text, text_el

from solidwriting.formats.docx.content_types import find_main_document_part
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.schema_order import PPR_ORDER, order_children
from solidwriting.formats.docx.style_props import para_core_xml, run_props_xml
from solidwriting.formats.recalc.recalc_toc import page_of_block_map
from solidwriting.formats.recalc.zip_sync import unzip_sync, zip_sync
from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import Document
from solidwriting.model.text import text_of_runs
from solidwriting.model.toc import (
    TocOptions,
    TocSwitches,
    detect_toc_headings,
    in_range,
    parse_toc_instruction,
    toc_entry_style,
)

__all__ = [
    "EntryPlan",
    "GenerateTocResult",
    "generate_toc_in_docx",
]

_FIELD_TOKEN = re.compile(
    r'<w:fldChar\b[^>]*?w:fldCharType="(begin|separate|end)"[^>]*?/?>'
    r"|<w:instrText\b[^>]*?>([\s\S]*?)</w:instrText>"
)
_P_OPEN = re.compile(r"<w:p(?:\s[^>]*)?>")
_HEADING_PARA = re.compile(r"<w:p(?:\s[^>]*)?>([\s\S]*?)</w:p>")
_PSTYLE_VAL = re.compile(r'<w:pStyle\b[^>]*\bw:val="([^"]+)"')
_OUTLINE_VAL = re.compile(r'<w:outlineLvl\b[^>]*\bw:val="([0-9]+)"')
_BOOKMARK_START = re.compile(r"<w:bookmarkStart\b[^>]*>")
_BOOKMARK_NAME = re.compile(r'\bw:name="([^"]*)"')
_BOOKMARK_ID = re.compile(r'\bw:id="([^"]*)"')
_FLDSIMPLE = re.compile(r'<w:fldSimple\b[^>]*?\bw:instr="([^"]*)"[^>]*?>')
_TOC_WORD_RE = re.compile(r"\bTOC\b")
_VT_RE = re.compile(r"\v")


# --- OOXML serialization for the generated entries (full rPr/pPr shared with
# the main exporter via ``style_props`` so the two can't drift) ----------------------


def _fld(t: str) -> str:
    return el("w:r", None, el("w:fldChar", {"w:fldCharType": t}))


def _instr_run(i: str) -> str:
    return el("w:r", None, el("w:instrText", {"xml:space": "preserve"}, escape_text(i)))


def _pageref_xml(anchor: str, num: str, r_pr: str) -> str:
    return (
        _fld("begin")
        + _instr_run(f" PAGEREF {anchor} \\h ")
        + _fld("separate")
        + el("w:r", None, r_pr + (text_el(num) if num else ""))
        + _fld("end")
    )


@dataclass
class EntryPlan:
    """Mutable, hence not frozen like the usual records."""

    label: str
    level: int
    #: Heading bookmark (when a page number / hyperlink is wanted).
    anchor: str | None = None
    #: New page-number string ("" when the page number is hidden (``\\n``) or
    #: unresolved).
    num_text: str = ""


@dataclass(frozen=True, slots=True)
class _EntryCtx:

    instr: str
    first: bool
    last: bool
    hyperlink: bool
    separator: str | None = None


def _entry_xml(e: EntryPlan, opts: TocOptions, content_width_px: float, ctx: _EntryCtx) -> str:
    styles = toc_entry_style(opts, e.level, content_width_px)
    r_pr = run_props_xml(styles.char)
    body = el("w:pPr", None, "".join(order_children(para_core_xml(styles.para), PPR_ORDER)))
    if ctx.first:
        body += _fld("begin") + _instr_run(ctx.instr) + _fld("separate")
    if ctx.separator and ctx.separator != "\t":
        sep = el("w:r", None, r_pr + text_el(ctx.separator))
    else:
        sep = el("w:r", None, r_pr + el("w:tab"))
    if e.num_text:
        num = (
            _pageref_xml(e.anchor, e.num_text, r_pr)
            if e.anchor
            else el("w:r", None, r_pr + text_el(e.num_text))
        )
    else:
        num = ""
    entry = el("w:r", None, r_pr + text_el(e.label)) + (sep + num if num else "")
    if ctx.hyperlink and e.anchor:
        entry = el("w:hyperlink", {"w:anchor": e.anchor, "w:history": "1"}, entry)
    body += entry
    if ctx.last:
        body += _fld("end")
    return el("w:p", None, body)


# --- locating the TOC field result region + heading paragraphs in raw XML ------


@dataclass(frozen=True, slots=True)
class _TocRegion:

    p_start: int
    p_end: int
    instr: str


@dataclass
class _FieldFrame:

    instr_parts: list[str] = field(default_factory=list)
    begin_idx: int = -1


def _find_toc_region(xml: str) -> _TocRegion | None:
    stack: list[_FieldFrame] = []
    begin_idx = -1
    end_idx = -1
    instr = ""
    for m in _FIELD_TOKEN.finditer(xml):
        if m.group(1) == "begin":
            stack.append(_FieldFrame(begin_idx=m.start()))
        elif m.group(1) == "end":
            f = stack.pop() if stack else None
            if f is not None and begin_idx < 0:
                raw_instr = "".join(f.instr_parts)
                if _TOC_WORD_RE.search(raw_instr):
                    begin_idx = f.begin_idx
                    end_idx = m.end()
                    instr = html.unescape(raw_instr)
        elif m.group(2) is not None:
            if stack:
                stack[-1].instr_parts.append(m.group(2))
    if begin_idx < 0:
        for fm in _FLDSIMPLE.finditer(xml):
            raw = html.unescape(fm.group(1))
            if not _TOC_WORD_RE.search(raw):
                continue
            p_start = -1
            for pm in _P_OPEN.finditer(xml):
                if pm.start() < fm.start():
                    p_start = pm.start()
                else:
                    break
            if p_start < 0:
                continue
            close = xml.find("</w:p>", fm.end())
            if close < 0:
                continue
            return _TocRegion(
                p_start=p_start, p_end=close + len("</w:p>"), instr=raw
            )
        return None
    p_start = -1
    for pm in _P_OPEN.finditer(xml):
        if pm.start() < begin_idx:
            p_start = pm.start()
        else:
            break
    if p_start < 0:
        return None
    close = xml.find("</w:p>", end_idx)
    if close < 0:
        return None
    return _TocRegion(p_start=p_start, p_end=close + len("</w:p>"), instr=instr)


@dataclass(frozen=True, slots=True)
class _Edit:

    start: int
    end: int
    text: str


def _apply_edits(xml: str, edits: list[_Edit]) -> str:
    ordered = sorted(edits, key=lambda e: (e.start, e.end))
    parts: list[str] = []
    cursor = 0
    for e in ordered:
        if e.start < cursor:
            continue
        parts.append(xml[cursor : e.start])
        parts.append(e.text)
        cursor = e.end
    parts.append(xml[cursor:])
    return "".join(parts)


def _bookmark_injections(
    xml: str,
    heading_style_ids: set[str],
    outline_levels: set[int],
    wants: dict[int, tuple[str, int]],
) -> list[_Edit]:
    if not wants:
        return []
    edits: list[_Edit] = []
    # Heading paragraphs in document order: a <w:p> referencing a heading
    # style id or carrying an allowed direct outline level.
    order = -1
    for m in _HEADING_PARA.finditer(xml):
        inner = m.group(1)
        sm = _PSTYLE_VAL.search(inner)
        style_match = sm is not None and sm.group(1) in heading_style_ids
        om = _OUTLINE_VAL.search(inner)
        outline_match = om is not None and int(om.group(1)) in outline_levels
        if not (style_match or outline_match):
            continue
        order += 1
        want = wants.get(order)
        if want is None:
            continue
        name, want_id = want
        ppr_end = inner.find("</w:pPr>")
        inner_start = m.start() + m.group(0).find(inner)
        start_mark = el("w:bookmarkStart", {"w:id": want_id, "w:name": name})
        end_mark = el("w:bookmarkEnd", {"w:id": want_id})
        if ppr_end >= 0:
            at = inner_start + ppr_end + len("</w:pPr>")
            edits.append(_Edit(start=at, end=at, text=start_mark))
        else:
            edits.append(_Edit(start=inner_start, end=inner_start, text=start_mark))
        end_at = inner_start + len(inner)
        edits.append(_Edit(start=end_at, end=end_at, text=end_mark))
    return edits


@dataclass(frozen=True, slots=True)
class GenerateTocResult:

    bytes: bytes
    #: Entries written into the field result.
    generated: int
    #: Headings detected in the document.
    headings: int
    #: Heading bookmarks synthesized + injected (those that had none).
    bookmarks_synthesized: int


def generate_toc_in_docx(docx_bytes: bytes, opts: TocOptions | None = None) -> GenerateTocResult:
    """
    The caller MUST have run ``install_measure_host()`` (layout measures text).
    """
    options = opts if opts is not None else TocOptions()
    parts = unzip_sync(docx_bytes)
    ct_xml = parts.get("[Content_Types].xml")
    found = (
        find_main_document_part(ct_xml.decode("utf-8", errors="replace"))
        if ct_xml is not None
        else None
    )
    main_part = found if found is not None else "word/document.xml"
    doc_part = parts.get(main_part)
    if doc_part is None:
        return GenerateTocResult(bytes=docx_bytes, generated=0, headings=0, bookmarks_synthesized=0)
    xml0 = doc_part.decode("utf-8")

    region = _find_toc_region(xml0)
    if region is None:
        return GenerateTocResult(bytes=docx_bytes, generated=0, headings=0, bookmarks_synthesized=0)
    switches: TocSwitches = parse_toc_instruction(region.instr)

    doc: Document = run_import(docx_bytes).doc
    max_level = (
        switches.outline_range.to
        if switches.outline_range is not None
        else (options.max_level if options.max_level is not None else 3)
    )
    headings = detect_toc_headings(doc, switches, max_level)
    content_width_px = (
        doc.section.page_width_px - doc.section.margin_px.left - doc.section.margin_px.right
    )
    hyperlink = options.hyperlink if options.hyperlink is not None else switches.hyperlinks
    if options.include_page_numbers is not None:
        show_numbers = options.include_page_numbers
    else:
        show_numbers = True

    # Each heading's bookmark: reuse an existing _Toc* (or any) bookmark, else synth.
    name_by_block: dict[str, str] = {}
    for name, rng in (doc.bookmarks or {}).items():
        cur = name_by_block.get(rng.start.block_id)
        if cur is None or (not cur.startswith("_Toc") and name.startswith("_Toc")):
            name_by_block[rng.start.block_id] = name
    heading_style_ids = {
        h.block.style.named_style for h in headings if h.block.style.named_style is not None
    }
    min_level = switches.outline_range.from_ if switches.outline_range is not None else 1
    outline_levels = set(range(max(0, min_level - 1), max_level))

    used_names = set((doc.bookmarks or {}).keys())
    used_ids: set[str] = set()
    for bm in _BOOKMARK_START.finditer(xml0):
        tag = bm.group(0)
        nm = _BOOKMARK_NAME.search(tag)
        if nm is not None:
            used_names.add(nm.group(1))
        im = _BOOKMARK_ID.search(tag)
        if im is not None:
            used_ids.add(im.group(1))

    # heading order-index → injected bookmark (name, id)
    synth: dict[int, tuple[str, int]] = {}
    bm_id = 900000
    synth_n = 0
    plans: list[EntryPlan] = []
    for i, h in enumerate(headings):
        label = _VT_RE.sub(" ", text_of_runs(h.block.runs)).strip()
        want_number = show_numbers and not in_range(switches.hide_page_number_range, h.level)
        anchor: str | None = None
        if want_number or hyperlink:
            anchor = name_by_block.get(h.block.id)
            if anchor is None:
                while f"_SwToc{synth_n}" in used_names:
                    synth_n += 1
                anchor = f"_SwToc{synth_n}"
                synth_n += 1
                while str(bm_id) in used_ids:
                    bm_id += 1
                synth[i] = (anchor, bm_id)
                used_names.add(anchor)
                used_ids.add(str(bm_id))
                bm_id += 1
        # maps ALL headings first and filters after - a synthesized bookmark
        # for an empty label still lands in ``synth`` (counted) and is still
        plan = EntryPlan(
            label=label,
            level=h.level,
            anchor=anchor,
            num_text="1" if want_number else "",
        )
        if len(plan.label) > 0:
            plans.append(plan)

    if not plans:
        return GenerateTocResult(
            bytes=docx_bytes, generated=0, headings=len(headings), bookmarks_synthesized=0
        )

    bm_edits = _bookmark_injections(xml0, heading_style_ids, outline_levels, synth)

    def render_field(entries: list[EntryPlan]) -> str:
        return "".join(
            _entry_xml(
                e,
                options,
                content_width_px,
                _EntryCtx(
                    instr=region.instr,
                    first=i == 0,
                    last=i == len(entries) - 1,
                    hyperlink=hyperlink,
                    separator=switches.separator if switches.separator is not None else None,
                ),
            )
            for i, e in enumerate(entries)
        )

    def splice(entries: list[EntryPlan]) -> str:
        return _apply_edits(
            xml0,
            [_Edit(start=region.p_start, end=region.p_end, text=render_field(entries)), *bm_edits],
        )

    # Pass 1: splice with placeholder numbers so the TOC's height is in the layout.
    xml1 = splice(plans)
    parts1 = {**parts, main_part: xml1.encode("utf-8")}
    bytes1 = zip_sync(parts1)

    # Lay the result out to get each heading's real page (via its bookmark).
    doc2 = run_import(bytes1).doc
    page_of_block = page_of_block_map(create_layout_engine().layout(doc2))
    block_by_bookmark = {
        name: rng.start.block_id for name, rng in (doc2.bookmarks or {}).items()
    }
    for p in plans:
        if not p.num_text or not p.anchor:
            continue
        blk = block_by_bookmark.get(p.anchor)
        page = page_of_block.get(blk) if blk is not None else None
        p.num_text = str(page) if page is not None else ""

    # Pass 2: final splice with real numbers, into the original XML.
    parts[main_part] = splice(plans).encode("utf-8")
    return GenerateTocResult(
        bytes=zip_sync(parts),
        generated=len(plans),
        headings=len(headings),
        bookmarks_synthesized=len(synth),
    )
