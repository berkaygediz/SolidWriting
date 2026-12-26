# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Run XML: text, tabs, fields, content controls, and run property wrappers."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace
from typing import Literal

from unified_libs.math.mathml.to_omml import mathml_to_omml
from unified_libs.xml.write import el, escape_text, text_el

from solidwriting.formats.docx._document_writer.context import PartCtx, _sdt_id_at
from solidwriting.formats.docx._document_writer.images import image_paragraph_xml
from solidwriting.formats.docx.rel_writer import REL
from solidwriting.formats.docx.style_props import run_props_xml
from solidwriting.model.document import SOFT_LINE_BREAK, ImageBlock, Run
from solidwriting.model.sdt import SdtProps

# Run text carries tab characters: "\t" = ordinary tab (stop chain),
# "\x02"/"\x03" = w:ptab sentinels from the importer (margin-center/right
# positioned tabs, header/footer chrome). Split on all three; each separator
# round-trips to its own element (C0 controls are illegal in XML text, so
# they can never collide with real content).
_RUN_SEP_RE = re.compile("([\t\x02\x03\u2028\u00ad])")  # capture group = split keeps separators
_RUN_SEP_ELS: dict[str, str] = {
    "\t": el("w:tab"),
    "\x02": el("w:ptab", {"w:relativeTo": "margin", "w:alignment": "center", "w:leader": "none"}),
    "\x03": el("w:ptab", {"w:relativeTo": "margin", "w:alignment": "right", "w:leader": "none"}),
    SOFT_LINE_BREAK: el("w:br"),
    "\u00ad": el("w:softHyphen"),
}


def run_content(text: str) -> str:
    if len(text) == 0:
        return ""
    out = ""
    for i, piece in enumerate(_RUN_SEP_RE.split(text)):
        if i % 2 == 1:
            # Odd-index parts are the separators themselves.
            out += _RUN_SEP_ELS[piece]
        elif len(piece) > 0:
            out += text_el(piece)
    return out


# Page-number tokens the layout substitutes per page ({page}, {page:roman}, …,
# {pages}). On export they become live PAGE/NUMPAGES fields - the inverse of the
# importer's field token contract.
PAGE_TOKEN_RE = re.compile(r"\{(page(?::(?:roman|Roman|alpha|Alpha))?|pages)\}")
PAGE_TOKEN_TEST = re.compile(r"\{(?:page(?::(?:roman|Roman|alpha|Alpha))?|pages)\}")

_PAGE_FMT: dict[str, str] = {
    "roman": " \\* roman",
    "Roman": " \\* ROMAN",
    "alpha": " \\* alphabetic",
    "Alpha": " \\* ALPHABETIC",
}


def field_instr(token: str) -> str:
    if token == "pages":
        return " NUMPAGES \\* MERGEFORMAT "
    fmt = token[token.index(":") + 1 :] if ":" in token else None
    return f" PAGE{_PAGE_FMT.get(fmt or '', '')} \\* MERGEFORMAT "


def run_body_with_fields(text: str, r_pr: str) -> str:
    """
    Serialize a run's text, emitting each page-number token as a
    ``w:fldSimple`` field (carrying the run's rPr) and the literal segments
    around it as plain runs.
    """
    out = ""
    last = 0
    for m in PAGE_TOKEN_RE.finditer(text):
        if m.start() > last:
            out += el("w:r", None, r_pr + run_content(text[last : m.start()]))
        out += el("w:fldSimple", {"w:instr": field_instr(m.group(1))}, el("w:r", None, r_pr))
        last = m.end()
    if last < len(text):
        out += el("w:r", None, r_pr + run_content(text[last:]))
    return out


def single_run(run: Run, ctx: PartCtx) -> str:
    s = run.style
    if s.inline_image is not None:
        image = s.inline_image
        block = ImageBlock(
            id="", revision=0, src=image.src, width_px=image.width_px,
            height_px=image.height_px, align="left", media_id=image.media_id,
            external_src=image.external_src, svg_src=image.svg_src,
            svg_media_id=image.svg_media_id, crop=image.crop, rotation=image.rotation,
            drawing_id=image.drawing_id,
        )
        drawing = image_paragraph_xml(
            block, ctx, inline=True, run_properties=run_props_xml(s, run.text)
        )
        if not drawing or not s.link:
            return drawing
        if s.link.startswith("#"):
            return el("w:hyperlink", {"w:anchor": s.link[1:]}, drawing)
        link_id = ctx.rels.add(REL["hyperlink"], s.link, True)
        return el("w:hyperlink", {"r:id": link_id}, drawing)
    # Inline equation: the run is a single U+FFFC carrying MathML; emit inline OMML
    # (m:oMath, a valid sibling of w:r in the paragraph) instead of a text run.
    if s.equation is not None:
        o_math = mathml_to_omml(replace(s.equation, display=False))
        if s.link:
            if s.link.startswith("#"):
                return el("w:hyperlink", {"w:anchor": s.link[1:]}, o_math)
            link_id = ctx.rels.add(REL["hyperlink"], s.link, True)
            return el("w:hyperlink", {"r:id": link_id}, o_math)
        return o_math
    # Ruby (w:ruby): the annotation subtree is kept verbatim on CharStyle.ruby_xml.
    # Re-emit it unchanged instead of a text run; Ruby island runs carry no field,
    # no sdt and no hyperlink, so flat grouping is undisturbed.
    if s.ruby_xml is not None:
        return s.ruby_xml
    # VML horizontal rule (w:pict, o:hr): the subtree is kept verbatim on
    # CharStyle.pict_xml. Re-emit it unchanged inside a run (the source
    # w:pict lives inside w:r); Pict runs carry no field, no sdt and no
    # hyperlink, so flat grouping is undisturbed.
    if s.pict_xml is not None:
        return el("w:r", None, s.pict_xml)
    r_pr = run_props_xml(s, run.text)
    if s.symbol is not None:
        # Symbol-font glyph: re-emit w:sym (font + hex code point) instead of w:t.
        return el(
            "w:r",
            None,
            r_pr + el("w:sym", {"w:font": s.symbol.font, "w:char": s.symbol.char}),
        )
    if s.footnote_ref:
        # model footnoteRef "fn<docxId>" -> w:footnoteReference w:id="<docxId>".
        docx_id = re.sub(r"^fn", "", s.footnote_ref)
        return el("w:r", None, r_pr + el("w:footnoteReference", {"w:id": docx_id}))
    if s.endnote_ref:
        # model endnoteRef "en<docxId>" -> w:endnoteReference w:id="<docxId>".
        docx_id = re.sub(r"^en", "", s.endnote_ref)
        return el("w:r", None, r_pr + el("w:endnoteReference", {"w:id": docx_id}))
    # Page-number tokens -> live PAGE/NUMPAGES fields (header/footer only). Skipped
    # inside hyperlinks so the wrapper logic below stays simple.
    if ctx.field_tokens and not s.link and PAGE_TOKEN_TEST.search(run.text):
        return run_body_with_fields(run.text, r_pr)
    r = el("w:r", None, r_pr + run_content(run.text))
    # Hyperlink wrapper. Anchor (#name) is in-document; otherwise an external rel.
    if s.link:
        if s.link.startswith("#"):
            return el("w:hyperlink", {"w:anchor": s.link[1:]}, r)
        link_id = ctx.rels.add(REL["hyperlink"], s.link, True)
        return el("w:hyperlink", {"r:id": link_id}, r)
    return r


def runs_xml(runs: Sequence[Run], ctx: PartCtx) -> str:
    return nest_run_sdt(runs, 0, ctx)


def nest_run_sdt(runs: Sequence[Run], depth: int, ctx: PartCtx) -> str:
    out = ""
    i = 0
    while i < len(runs):
        path = runs[i].style.sdt_path
        if not path or len(path) <= depth:
            seg: list[Run] = []
            while i < len(runs) and len(runs[i].style.sdt_path or ()) <= depth:
                seg.append(runs[i])
                i += 1
            out += field_runs_xml(seg, ctx)
        else:
            sdt_id = path[depth]
            seg = []
            while i < len(runs) and _sdt_id_at(runs[i].style.sdt_path, depth) == sdt_id:
                seg.append(runs[i])
                i += 1
            props = ctx.sdts.get(sdt_id)
            out += el(
                "w:sdt",
                None,
                sdt_pr_xml(props) + el("w:sdtContent", None, nest_run_sdt(seg, depth + 1, ctx)),
            )
    return out


def fld_run(kind: Literal["begin", "separate", "end"], *, dirty: bool = False) -> str:
    attrs: dict[str, str] = {"w:fldCharType": kind}
    if dirty:
        # OOXML carries w:dirty on the BEGIN marker alone, spelled `true`.
        attrs["w:dirty"] = "true"
    return el("w:r", None, el("w:fldChar", attrs))


def instr_run(instr: str) -> str:
    return el(
        "w:r",
        None,
        el("w:instrText", {"xml:space": "preserve"}, escape_text(instr)),
    )


def field_runs_xml(runs: Sequence[Run], ctx: PartCtx) -> str:
    out = ""
    i = 0
    while i < len(runs):
        fid = runs[i].style.field_id
        fields = ctx.fields if ctx.fields is not None else {}
        defn = fields.get(fid) if fid else None  # noqa: A001
        if fid and defn is not None and getattr(defn, "kind", None) in ("builtin", "custom"):
            j = i
            seg: list[Run] = []
            while j < len(runs) and runs[j].style.field_id == fid:
                seg.append(runs[j])
                j += 1
            spec = getattr(defn, "spec", None)
            is_token = spec is not None and getattr(spec, "type", None) in ("PAGE", "NUMPAGES")
            result = "".join(
                el(
                    "w:r",
                    None,
                    run_props_xml(r.style, r.text) + ("" if is_token else run_content(r.text)),
                )
                for r in seg
            )
            out += (
                fld_run("begin", dirty=bool(getattr(defn, "dirty", False)))
                + instr_run(getattr(defn, "instruction", ""))
                + fld_run("separate")
                + result
                + fld_run("end")
            )
            i = j
        else:
            out += single_run(runs[i], ctx)
            i += 1
    return out


def sdt_pr_xml(props: SdtProps | None) -> str:
    if props is None:
        return el("w:sdtPr")
    c: list[str] = []
    if props.alias:
        c.append(el("w:alias", {"w:val": props.alias}))
    if props.tag:
        c.append(el("w:tag", {"w:val": props.tag}))
    # w:lock is a metadata child and MUST precede the control-type element.
    if props.lock_content or props.lock_control:
        if props.lock_content and props.lock_control:
            v = "sdtContentLocked"
        elif props.lock_content:
            v = "contentLocked"
        else:
            v = "sdtLocked"
        c.append(el("w:lock", {"w:val": v}))
    if props.placeholder:
        c.append(el("w:showingPlcHdr"))
    if props.type == "plainText":
        c.append(el("w:text"))
    elif props.type in ("dropDown", "comboBox"):
        items = "".join(
            el("w:listItem", {"w:displayText": it.display, "w:value": it.value})
            for it in (props.list_items or ())
        )
        c.append(el("w:dropDownList" if props.type == "dropDown" else "w:comboBox", None, items))
    elif props.type == "date":
        c.append(
            el(
                "w:date",
                None,
                el("w:dateFormat", {"w:val": props.date_format}) if props.date_format else "",
            )
        )
    elif props.type == "checkbox":
        box = [el("w14:checked", {"w14:val": "1" if props.checked else "0"})]
        if props.checked_symbol:
            box.append(
                el(
                    "w14:checkedState",
                    {"w14:font": props.checked_symbol.font, "w14:val": props.checked_symbol.val},
                )
            )
        if props.unchecked_symbol:
            box.append(
                el(
                    "w14:uncheckedState",
                    {
                        "w14:font": props.unchecked_symbol.font,
                        "w14:val": props.unchecked_symbol.val,
                    },
                )
            )
        c.append(el("w14:checkbox", None, "".join(box)))
    return el("w:sdtPr", None, "".join(c))
