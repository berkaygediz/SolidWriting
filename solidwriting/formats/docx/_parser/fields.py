# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Inline field token, anchor, tracked-change, and fldChar handling for the DOCX parser."""

from __future__ import annotations

from solidwriting.formats.docx._parser.state import (
    _RE_HYPERLINK,
    _RE_PAGEREF,
    _RE_TOC_ANCHOR,
    FieldState,
    ParseCtx,
    decide_custom_field,
)
from solidwriting.formats.docx.types import IRInline, IRInlineRun, IRRunProps
from solidwriting.formats.docx.xml import XmlNode, attr, children, text_of
from solidwriting.model.document import CharStyle, FieldDef, FieldSpec
from solidwriting.model.field_eval import parse_field_spec
from solidwriting.model.fields import parse_field_instruction

BUILTIN_INLINE = frozenset({"PAGE", "NUMPAGES", "DATE", "TIME", "IF", "REF", "PAGEREF"})

FIELD_SPEC_STYLE = CharStyle(
    font_family="",
    font_size_px=16.0,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)


def page_token_for(spec: FieldSpec) -> str:
    """Return the layout token, with its format suffix inside the braces
    (``{page:Roman}``), that a page field expands to. Layout substitutes per page."""
    if spec.type == "NUMPAGES":
        return "{pages}"
    if spec.type == "PAGE":
        num_fmt = spec.num_fmt
        if num_fmt and num_fmt != "arabic":
            return f"{{page:{num_fmt}}}"
        return "{page}"
    return ""


def field_token(instr: str) -> str | None:
    """
    ``" PAGE \\* MERGEFORMAT "`` → ``"{page}"``. Layout substitutes per page.
    The number-format switch is carried into the token (``{page:Roman}`` and
    friends) so a roman/alpha page-number field keeps its format through the
    band path; NUMPAGES has no format token and always maps to ``{pages}``.
    The instruction is tokenized and keyed on its first keyword - a ``PAGE``
    appearing as a later argument (e.g. an IF comparison) is not a page field.
    """
    parsed = parse_field_instruction(instr)
    if parsed.name not in ("PAGE", "NUMPAGES"):
        return None
    spec = parse_field_spec(parsed, FIELD_SPEC_STYLE)
    if spec is None:
        return None
    return page_token_for(spec)


def anchor_from_instr(instr: str) -> str | None:
    """
    The in-document bookmark a TOC entry points at: `` PAGEREF _Toc12345 \\h ``
    or `` HYPERLINK \\l "_Toc12345" `` → ``"_Toc12345"``.
    """
    m = _RE_PAGEREF.search(instr)
    if m is None:
        m = _RE_HYPERLINK.search(instr)
    if m is None:
        return None
    token = m.group(1)
    if token.startswith('"'):
        token = token[1:]
    if token.endswith('"'):
        token = token[:-1]
    return token


def track_change_text(node: XmlNode) -> str:
    """
    Verbatim payload of a tracked change.

    A deletion keeps its run text in ``w:delText`` rather than ``w:t``, so a
    plain ``w:t`` walk would come back empty; tabs and soft breaks flatten to
    their character equivalents the same way run text is read. A DELETED FIELD
    CODE comes as ``w:delInstrText`` instead - same payload shape, and without
    it the instruction vanished from the point marker and the round trip
    emitted an empty ``<w:del/>`` (measured).
    """
    parts: list[str] = []

    def walk(n: XmlNode) -> None:
        tag = n.tagName
        if tag in ("w:delText", "w:t", "w:delInstrText"):
            parts.append(text_of(n))
            return
        if tag == "w:tab":
            parts.append("\t")
            return
        if tag in ("w:br", "w:cr"):
            parts.append("\n")
            return
        for child in children(n):
            walk(child)

    walk(node)
    return "".join(parts)


def handle_fld_char(
    node: XmlNode,
    run_props: IRRunProps,
    out: list[IRInline],
    ctx: ParseCtx,
    field: FieldState,
) -> None:
    ft = ctx.field_track
    kind = attr(node, "w:fldCharType")
    if kind == "begin":
        field.depth += 1
        if field.depth == 1:
            field.instr = ""
            field.suppress_result = False
            field.pageref_anchor = None
            field.result_field_id = None
        # w:dirty rides the BEGIN marker itself. ST_OnOff spellings: anything but
        # an explicit "0"/"false"/"off"/"none" (a bare attribute is ON).
        dirty = attr(node, "w:dirty")
        field.dirty = dirty is not None and dirty.lower() not in ("0", "false", "off", "none")
        if ctx.track_fields:
            ft.depth += 1
            if ft.depth == 1:
                ft.top_instr = ""
                ft.open_id = None
    elif kind == "separate":
        # Custom field's instruction is complete by `separate` - open it now so
        # its result blocks (which follow) get tagged with the field id.
        if ctx.track_fields and ft.depth == 1:
            decide_custom_field(ctx, field.dirty)
        if field.depth != 1:
            return
        # Built-in inline field → a field object (body only; bands keep the
        # token path below for back-compat). PAGE/NUMPAGES emit a tagged
        # {page}/{pages} token; DATE/TIME/IF keep their cached result runs,
        # tagged via resultFieldId.
        if ctx.track_fields:
            parsed = parse_field_instruction(field.instr)
            # A table formula's "keyword" is the formula itself, so it is
            # recognised by its leading `=` rather than by a fixed keyword set.
            if parsed.name in BUILTIN_INLINE or parsed.name.startswith("="):
                spec = parse_field_spec(parsed, FIELD_SPEC_STYLE)
                # A TOC entry's PAGEREF/REF (auto `_Toc…` anchor) belongs to
                # the tocEntry/pagerefAnchor path - capturing it as a cross-
                # reference field would freeze the TOC into un-regenerable
                # frozen references. Matched on the generated form only
                # (`_Toc` + digits), so a hand-made `_TocNotes` bookmark keeps
                # its editable field.
                is_toc_anchor = (
                    spec is not None
                    and spec.type in ("REF", "PAGEREF")
                    and _RE_TOC_ANCHOR.fullmatch(spec.bookmark) is not None
                )
                if spec is not None and not is_toc_anchor:
                    fid = f"field{ft.next_id}"
                    ft.next_id += 1
                    ft.registry[fid] = FieldDef(
                        kind="builtin",
                        id=fid,
                        instruction=field.instr,
                        name=parsed.name,
                        spec=spec,
                        dirty=field.dirty,
                    )
                    if spec.type in ("PAGE", "NUMPAGES"):
                        out.append(
                            IRInlineRun(
                                text=page_token_for(spec),
                                props=run_props,
                                field_id=fid,
                            )
                        )
                        field.suppress_result = True
                    else:
                        field.result_field_id = fid
                    return
        token = field_token(field.instr) if ctx.field_tokens else None
        if token:
            out.append(IRInlineRun(text=token, props=run_props))
            field.suppress_result = True  # the cached result would duplicate it
    elif kind == "end":
        if ctx.track_fields and ft.depth > 0:
            if ft.depth == 1:
                decide_custom_field(ctx)  # no `separate` → no cached result
                ft.open_id = None  # closed - but markBlock keeps this block
                ft.top_instr = ""
            ft.depth -= 1
        if field.depth > 0:
            field.depth -= 1
        if field.depth == 0:
            # Field without a "separate" (no cached result): emit the token now.
            if not field.suppress_result:
                token = field_token(field.instr) if ctx.field_tokens else None
                if token:
                    out.append(IRInlineRun(text=token, props=run_props))
            field.instr = ""
            field.suppress_result = False
            field.pageref_anchor = None
            field.result_field_id = None
