# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Pure-Python RTF 1.9.1 importer into SolidWriting's Document model."""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass, replace
from typing import Literal, cast

from unified_libs.ooxml.symbol_fonts import decode_symbol_codepoint

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.formats.metafile_shapes import metafile_to_shape_block
from solidwriting.formats.rtf._helpers import (
    RtfBorderSpec,
    RtfCellMeta,
    RtfStyleDef,
    apply_rtf_table_merges,
    border_spec_to_model,
    extract_named_groups,
    parse_color_table,
    parse_font_table,
    parse_list_tables,
    parse_stylesheet,
)
from solidwriting.model.document import (
    Block,
    CellBorders,
    CharStyle,
    Document,
    ImageAnchor,
    ImageBlock,
    InlineImage,
    NoteBlock,
    PageMargins,
    Paragraph,
    ParaListRef,
    ParaStyle,
    RowHeight,
    RowProps,
    Run,
    SectionProps,
    ShapeBlock,
    TableBlock,
    TableCell,
    TableRow,
    TabStop,
)
from solidwriting.model.lists import ListDefinition, default_list_definition
from solidwriting.model.persist_media import media_id_for_bytes

__all__ = ["is_rtf_document", "run_rtf_import"]

_SKIP_GROUPS = frozenset(
    {
        "fonttbl",
        "colortbl",
        "stylesheet",
        "info",
        "object",
        "header",
        "footer",
        "headerl",
        "headerr",
        "headerf",
        "footerl",
        "footerr",
        "footerf",
        "listtable",
        "listoverridetable",
        "listtext",
        "pntext",
        "revtbl",
        "generator",
        "nonshppict",
        "picprop",
        "blipuid",
        "themedata",
        "colorschememapping",
        "datastore",
        "latentstyles",
        "pgdsctbl",
        "xmlnstbl",
        "rsidtbl",
        "mmathPr",
        "nesttableprops",
        "bkmkstart",
        "bkmkend",
        "xe",
        "tc",
        "rxe",
        "atnid",
        "atnauthor",
        "atndate",
        "atnref",
        "annotation",
        "fldpriv",
        "datafield",
        "objdata",
        "objclass",
    }
)

_BAND_KEYWORDS = frozenset(
    {"header", "headerr", "headerl", "headerf", "footer", "footerr", "footerl", "footerf"}
)

_NAMED_CHARS: dict[str, str] = {
    "lquote": "\u2018",
    "rquote": "\u2019",
    "ldblquote": "\u201c",
    "rdblquote": "\u201d",
    "endash": "\u2013",
    "emdash": "\u2014",
    "bullet": "\u2022",
    "enspace": "\u2002",
    "emspace": "\u2003",
    "qmspace": "\u2005",
}

_MAX_PICT_BYTES = 16 * 1024 * 1024
_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")
_TWIPS_PER_PX = 15.0


def is_rtf_document(data: bytes) -> bool:
    """Return True if ``data`` begins with an RTF header."""
    return data.lstrip().startswith(b"{\\rtf")


def _combine_surrogates(text: str) -> str:
    """Join UTF-16 surrogate pairs emitted as two RTF ``\\u`` units."""
    if not any(0xD800 <= ord(ch) <= 0xDFFF for ch in text):
        return text
    out: list[str] = []
    index = 0
    while index < len(text):
        code = ord(text[index])
        if 0xD800 <= code <= 0xDBFF and index + 1 < len(text):
            low = ord(text[index + 1])
            if 0xDC00 <= low <= 0xDFFF:
                out.append(chr(0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00)))
                index += 2
                continue
        out.append(text[index])
        index += 1
    return "".join(out)


def _safe_link(url: str | None) -> str | None:
    if not url:
        return None
    raw = url.strip()
    if not raw or any(ord(ch) < 32 for ch in raw):
        return None
    colon = raw.find(":")
    if colon == -1:
        return raw
    slash = raw.find("/")
    hash_pos = raw.find("#")
    if (slash != -1 and slash < colon) or (hash_pos != -1 and hash_pos < colon):
        return raw
    return raw if raw[:colon].strip().lower() in ("http", "https", "mailto") else None


def _decode_symbol_field(instruction: str) -> str | None:
    m = re.search(r'\bSYMBOL\s+(\d+)(?:\s+\\f\s+"([^"]+)")?', instruction, re.IGNORECASE)
    if not m:
        return None
    code = int(m.group(1))
    font = m.group(2) or "Symbol"
    decoded = decode_symbol_codepoint(font, code)
    if decoded:
        return decoded
    if 0x20 <= code <= 0x10FFFF:
        return chr(code)
    return None


@dataclass
class _State:
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False
    caps: bool = False
    small_caps: bool = False
    hidden: bool = False
    vertical_align: Literal["normal", "super", "sub"] = "normal"
    font_size_px: float = 16.0
    align: str = "left"
    skip: bool = False
    uc: int = 1
    font_name: str | None = None
    codepage: str | None = None
    color: str | None = None
    link: str | None = None
    in_field_inst: bool = False
    suppress_fldrslt: bool = False
    in_pict: bool = False
    in_nonshppict: bool = False
    in_shp: bool = False
    in_shpinst: bool = False
    in_shprslt: bool = False
    in_footnote: bool = False


@dataclass
class _ParseResult:
    blocks: tuple[Block, ...]
    list_defs: dict[str, str]
    footnotes: dict[str, tuple[NoteBlock, ...]]
    page_w_twips: int
    page_h_twips: int
    marg_l_twips: int
    marg_r_twips: int
    marg_t_twips: int
    marg_b_twips: int
    headery_twips: int | None
    footery_twips: int | None
    title_pg: bool
    landscape: bool


def _parse_rtf_stream(
    text: str,
    *,
    fonts: dict[int, str],
    font_codepages: dict[int, str],
    colors: dict[int, str],
    para_styles: dict[int, RtfStyleDef],
    char_styles: dict[int, RtfStyleDef],
    parsed_lists: dict[int, ListDefinition],
    default_font: str,
    default_codepage: str,
    is_band: bool = False,
    id_prefix: str = "rtf",
) -> _ParseResult:
    """Parse one RTF story (main body, header/footer band, or footnote)."""
    n = len(text)
    i = 0
    brace_depth = 0
    seen_root = False
    stack: list[_State] = []
    st = _State()

    normal_st = para_styles.get(0)
    base_font = (normal_st.font_name if normal_st and normal_st.font_name else None) or default_font
    base_size = (
        normal_st.font_size_px if normal_st and normal_st.font_size_px else 16.0
    )
    base_cs = CharStyle(
        font_family=base_font,
        font_size_px=base_size,
        bold=False,
        italic=False,
        underline=False,
        strikethrough=False,
        color="#000000",
    )
    st.font_size_px = base_size
    base_ps = ParaStyle(
        align="left",
        line_height=1.0,
        space_before_px=0.0,
        space_after_px=0.0,
        indent_first_line_px=0.0,
        indent_left_px=0.0,
    )

    # RTF 1.9.1 defaults: US Letter (12240 x 15840 twips). Modern documents
    # declaring \nouicompat default to 1.0in (1440 twips) L/R margins; legacy
    # RTF 1.x defaults to 1.25in (1800 twips).
    page_w_twips = 12240
    page_h_twips = 15840
    default_lr_twips = 1440 if "\\nouicompat" in text[:4096] else 1800
    marg_l_twips = default_lr_twips
    marg_r_twips = default_lr_twips
    marg_t_twips = 1440
    marg_b_twips = 1440
    headery_twips: int | None = None
    footery_twips: int | None = None
    title_pg = False
    landscape = False

    blocks: list[Block] = []
    cur_runs: list[Run] = []
    cur_align: str = "left"
    cur_buf: list[str] = []
    cur_style: CharStyle = base_cs
    paragraph_counter = 0

    cur_outline: int | None = None
    cur_list_ls: int | None = None
    cur_list_level = 0
    cur_list_kind: str | None = None
    cur_pn = False
    cur_sb_px = 0.0
    cur_sa_px = 0.0
    cur_sl: int | None = None
    cur_slmult = 0
    cur_li_px = 0.0
    cur_li_explicit = False
    cur_ri_px: float | None = None
    cur_fi_px = 0.0
    cur_keep_next = False
    cur_keep_lines = False
    cur_page_break = False
    cur_tab_stops: list[TabStop] = []
    pending_tab_align: Literal["left", "center", "right", "decimal"] = "left"
    pending_tab_leader: Literal["none", "dot", "dash", "underscore"] = "none"
    list_defs: dict[str, str] = {}

    field_instr_buf: list[str] = []
    pending_link: str | None = None
    pending_field_token: str | None = None

    pict_blip: str | None = None
    pict_w: int | None = None
    pict_h: int | None = None
    pict_wgoal: int | None = None
    pict_hgoal: int | None = None
    pict_scalex = 100
    pict_scaley = 100
    pict_data = bytearray()
    pict_nibble: str | None = None
    pict_too_big = False

    # Active \shp bounding box, anchor & suppression tracking.
    shp_left: int | None = None
    shp_top: int | None = None
    shp_right: int | None = None
    shp_bottom: int | None = None
    shp_bx: Literal["page", "margin", "column"] = "column"
    shp_by: Literal["page", "margin", "paragraph"] = "paragraph"
    shp_wr: int = 2
    shp_behind = False
    shp_z: int | None = None
    shp_fhdr = False
    shp_produced_stack: list[bool] = []
    pending_shapes: list[Block] = []

    # Footnotes collected inside body story.
    footnotes_out: dict[str, tuple[NoteBlock, ...]] = {}
    footnote_buf: list[str] = []
    footnote_depth = 0

    # Table accumulation state.
    in_table = False
    in_cell = False
    after_row = False
    table_rows: list[list[tuple[list[Paragraph], RtfCellMeta]]] = []
    table_row_cellx: list[tuple[int, list[int]]] = []
    table_row_heights: list[int | None] = []
    row_cells: list[tuple[list[Paragraph], RtfCellMeta]] = []
    cell_paragraphs: list[Paragraph] = []
    row_cell_metas: list[RtfCellMeta] = []
    row_cellx: list[int] = []
    row_trleft = 0
    row_trrh: int | None = None

    # Per-cell property accumulators before each \cellx.
    pending_cell_shading: str | None = None
    pending_cell_valign: Literal["top", "center", "bottom"] | None = None
    pending_h_first = False
    pending_h_cont = False
    pending_v_first = False
    pending_v_cont = False
    pending_borders: dict[str, RtfBorderSpec] = {}
    active_border_side: str | None = None

    def _next_id() -> str:
        nonlocal paragraph_counter
        paragraph_counter += 1
        return f"{id_prefix}-p-{paragraph_counter}"

    def _make_style() -> CharStyle:
        update: dict[str, object] = {
            "bold": st.bold,
            "italic": st.italic,
            "underline": st.underline,
            "strikethrough": st.strike,
            "font_size_px": st.font_size_px,
            "link": st.link,
            "caps": True if st.caps else None,
            "small_caps": True if st.small_caps else None,
            "vertical_align": st.vertical_align if st.vertical_align != "normal" else None,
        }
        if st.font_name:
            update["font_family"] = st.font_name
        if st.color:
            update["color"] = st.color
        return replace(base_cs, **update)  # type: ignore[arg-type]

    def _apply_style_def(sdef: RtfStyleDef) -> None:
        nonlocal cur_align, cur_outline, cur_sb_px, cur_sa_px, cur_sl, cur_slmult
        nonlocal cur_li_px, cur_ri_px, cur_fi_px, cur_keep_next, cur_keep_lines
        if sdef.font_name is not None:
            st.font_name = sdef.font_name
        if sdef.font_size_px is not None:
            st.font_size_px = sdef.font_size_px
        if sdef.bold is not None:
            st.bold = sdef.bold
        if sdef.italic is not None:
            st.italic = sdef.italic
        if sdef.underline is not None:
            st.underline = sdef.underline
        if sdef.strike is not None:
            st.strike = sdef.strike
        if sdef.caps is not None:
            st.caps = sdef.caps
        if sdef.small_caps is not None:
            st.small_caps = sdef.small_caps
        if sdef.color is not None:
            st.color = sdef.color
        if not sdef.is_char:
            if sdef.align is not None:
                cur_align = sdef.align
            if sdef.sb_px is not None:
                cur_sb_px = sdef.sb_px
            if sdef.sa_px is not None:
                cur_sa_px = sdef.sa_px
            if sdef.sl is not None:
                cur_sl = sdef.sl
            if sdef.slmult is not None:
                cur_slmult = sdef.slmult
            if sdef.li_px is not None:
                cur_li_px = sdef.li_px
            if sdef.ri_px is not None:
                cur_ri_px = sdef.ri_px
            if sdef.fi_px is not None:
                cur_fi_px = sdef.fi_px
            if sdef.keep_next is not None:
                cur_keep_next = sdef.keep_next
            if sdef.keep_lines is not None:
                cur_keep_lines = sdef.keep_lines
            if sdef.outline_level is not None and cur_outline is None:
                cur_outline = sdef.outline_level

    def _line_spacing() -> tuple[float, str | None, float | None]:
        if cur_sl is None or cur_sl == 0:
            return 1.0, None, None
        if cur_sl < 0:
            return 1.0, "exact", abs(cur_sl) / _TWIPS_PER_PX
        if cur_slmult == 1:
            return max(0.5, cur_sl / 240.0), None, None
        return 1.0, "atLeast", cur_sl / _TWIPS_PER_PX

    def _make_paragraph(
        runs: tuple[Run, ...],
        align: str,
        *,
        named_style: str | None = None,
        outline_level: int | None = None,
        list_ref: ParaListRef | None = None,
        page_break_before: bool = False,
    ) -> Paragraph:
        align_val = align if align in ("left", "center", "right", "justify") else "left"
        lh, lrule, lh_px = _line_spacing()
        li_px = cur_li_px
        fi_px = cur_fi_px
        if list_ref is not None and cur_list_ls is not None and cur_list_ls in parsed_lists:
            defn = parsed_lists[cur_list_ls]
            lvl = defn.levels[min(list_ref.level, len(defn.levels) - 1)]
            delta = round(li_px - lvl.indent_left_px, 2)
            li_px = delta if cur_li_explicit else max(0.0, delta)
            fi_px = 0.0
        stops = tuple(sorted(cur_tab_stops, key=lambda s: s.pos_px)) if cur_tab_stops else None
        ps: ParaStyle = replace(
            base_ps,
            align=align_val,  # type: ignore[arg-type]
            line_height=lh,
            line_rule=lrule,  # type: ignore[arg-type]
            line_height_px=lh_px,
            space_before_px=cur_sb_px,
            space_after_px=cur_sa_px,
            indent_left_px=li_px,
            indent_right_px=cur_ri_px,
            indent_first_line_px=fi_px,
            keep_with_next=True if cur_keep_next else None,
            keep_lines_together=True if cur_keep_lines else None,
            page_break_before=True if page_break_before else None,
            named_style=named_style,
            outline_level=outline_level,
            list=list_ref,
            tab_stops=stops,
        )
        return Paragraph(
            id=_next_id(),
            revision=1,
            runs=runs if runs else (Run(text="", style=_make_style()),),
            style=ps,
        )

    def _flush_run() -> None:
        nonlocal cur_buf
        if cur_buf:
            cur_runs.append(Run(text=_combine_surrogates("".join(cur_buf)), style=cur_style))
            cur_buf = []

    def _current_list_ref() -> ParaListRef | None:
        if cur_list_kind is None and (cur_list_ls is None or cur_list_ls <= 0) and not cur_pn:
            return None
        if cur_list_ls is not None and cur_list_ls > 0:
            list_id = f"rtf-list-{cur_list_ls}"
            if cur_list_ls not in parsed_lists:
                list_defs[list_id] = cur_list_kind or "bullet"
        else:
            kind = cur_list_kind or "bullet"
            list_id = f"rtf-{kind}"
            list_defs[list_id] = kind
        return ParaListRef(list_id=list_id, level=max(0, min(8, cur_list_level)))

    def _flush_pending_shapes() -> None:
        nonlocal pending_shapes
        if pending_shapes:
            blocks.extend(pending_shapes)
            pending_shapes.clear()

    def _flush_para() -> None:
        nonlocal cur_runs, cur_page_break
        _flush_run()
        pbb = cur_page_break
        cur_page_break = False
        if (
            len(cur_runs) == 1
            and cur_runs[0].text == "\ufffc"
            and cur_runs[0].style.inline_image is not None
        ):
            image = cur_runs[0].style.inline_image
            align = cur_align if cur_align in ("left", "center", "right") else "left"
            blocks.append(
                ImageBlock(
                    id=_next_id(),
                    revision=1,
                    src=image.src,
                    width_px=image.width_px,
                    height_px=image.height_px,
                    align=align,  # type: ignore[arg-type]
                    media_id=image.media_id,
                )
            )
            cur_runs = []
            _flush_pending_shapes()
            return
        if not cur_runs and pending_shapes:
            has_anchored = any(
                isinstance(s, ImageBlock) and s.anchor is not None for s in pending_shapes
            )
            _flush_pending_shapes()
            if has_anchored and (cur_sb_px > 0.0 or cur_sa_px > 0.0 or is_band):
                blocks.append(_make_paragraph((), cur_align, page_break_before=pbb))
            return
        heading_level = (
            cur_outline + 1 if cur_outline is not None and 0 <= cur_outline <= 5 else None
        )
        anchored_before = [
            s for s in pending_shapes if isinstance(s, ImageBlock) and s.anchor is not None
        ]
        inflow_after = [
            s for s in pending_shapes if not (isinstance(s, ImageBlock) and s.anchor is not None)
        ]
        pending_shapes.clear()
        if anchored_before:
            blocks.extend(anchored_before)
        blocks.append(
            _make_paragraph(
                tuple(cur_runs),
                cur_align,
                named_style=f"Heading{heading_level}" if heading_level else None,
                outline_level=cur_outline,
                list_ref=_current_list_ref(),
                page_break_before=pbb,
            )
        )
        cur_runs = []
        if inflow_after:
            blocks.extend(inflow_after)

    def _record_cell_paragraph() -> None:
        nonlocal cur_runs, cur_page_break
        _flush_run()
        cur_page_break = False
        heading_level = (
            cur_outline + 1 if cur_outline is not None and 0 <= cur_outline <= 5 else None
        )
        cell_paragraphs.append(
            _make_paragraph(
                tuple(cur_runs),
                cur_align,
                named_style=f"Heading{heading_level}" if heading_level else None,
                outline_level=cur_outline,
                list_ref=_current_list_ref(),
            )
        )
        cur_runs = []

    def _finish_cell() -> None:
        nonlocal cur_runs, cell_paragraphs, row_cells
        _flush_run()
        if cur_runs:
            _record_cell_paragraph()
        if not cell_paragraphs:
            cell_paragraphs.append(_make_paragraph((), cur_align))
        meta = (
            row_cell_metas[len(row_cells)]
            if len(row_cells) < len(row_cell_metas)
            else RtfCellMeta()
        )
        row_cells.append((cell_paragraphs, meta))
        cell_paragraphs = []

    def _finish_row() -> None:
        nonlocal row_cells, table_rows, after_row, in_cell
        if in_cell:
            _finish_cell()
            in_cell = False
        if row_cells:
            # Re-bind cell metadata if \trowd appeared AFTER \cell (Word RTF order).
            if row_cell_metas:
                rebound: list[tuple[list[Paragraph], RtfCellMeta]] = []
                for idx, (paras, _old) in enumerate(row_cells):
                    meta = row_cell_metas[idx] if idx < len(row_cell_metas) else RtfCellMeta()
                    rebound.append((paras, meta))
                row_cells = rebound
            table_rows.append(row_cells)
            table_row_cellx.append((row_trleft, list(row_cellx)))
            table_row_heights.append(row_trrh)
            row_cells = []
        after_row = True

    def _col_fractions_for_table(max_cols: int) -> tuple[float, ...] | None:
        if max_cols <= 0:
            return None
        for trleft, xs in table_row_cellx:
            if len(xs) != max_cols:
                continue
            prev = trleft
            widths: list[float] = []
            valid = True
            for edge in xs:
                w = edge - prev
                if w <= 0:
                    valid = False
                    break
                widths.append(float(w))
                prev = edge
            total = sum(widths)
            if valid and total > 0:
                return tuple(w / total for w in widths)
        return None

    def _finalize_table() -> None:
        nonlocal in_table, in_cell, after_row, table_rows, table_row_cellx, table_row_heights
        nonlocal row_cells, cell_paragraphs, cur_runs
        if in_cell:
            _finish_cell()
            in_cell = False
        if row_cells:
            table_rows.append(row_cells)
            table_row_cellx.append((row_trleft, list(row_cellx)))
            table_row_heights.append(row_trrh)
            row_cells = []
        table_index = len(blocks)
        rows_out: list[TableRow] = []
        metas_out: list[list[RtfCellMeta]] = []
        max_cols = 0
        for row_index, row in enumerate(table_rows):
            cells_out: list[TableCell] = []
            row_m: list[RtfCellMeta] = []
            max_cols = max(max_cols, len(row))
            for cell_index, (cell_paras, meta) in enumerate(row):
                paragraphs = list(cell_paras) if cell_paras else [_make_paragraph((), "left")]
                cells_out.append(
                    TableCell(
                        id=f"{id_prefix}-t{paragraph_counter}-r{row_index}-c{cell_index}",
                        blocks=tuple(paragraphs),
                        shading=meta.shading,
                        borders=meta.borders,
                        v_align=meta.v_align,
                    )
                )
                row_m.append(meta)
            trrh = (
                table_row_heights[row_index]
                if row_index < len(table_row_heights)
                else None
            )
            row_props: RowProps | None = None
            if trrh is not None and trrh != 0:
                row_props = RowProps(
                    height=RowHeight(
                        value=abs(trrh) / _TWIPS_PER_PX,
                        rule="exact" if trrh < 0 else "atLeast",
                    )
                )
            rows_out.append(TableRow(cells=tuple(cells_out), props=row_props))
            metas_out.append(row_m)
        if rows_out:
            merged_rows = apply_rtf_table_merges(rows_out, metas_out)
            blocks.append(
                TableBlock(
                    id=f"{id_prefix}-tbl-{table_index}",
                    revision=1,
                    rows=merged_rows,
                    col_fractions=_col_fractions_for_table(max_cols),
                )
            )
        table_rows = []
        table_row_cellx = []
        table_row_heights = []
        row_cells = []
        cell_paragraphs = []
        cur_runs = []
        in_table = False
        after_row = False
        in_cell = False

    def _finish_pict() -> None:
        if pict_too_big or not pict_data:
            return
        picture = bytes(pict_data)
        if not picture or len(picture) > _MAX_PICT_BYTES:
            return
        is_jpeg = picture.startswith(b"\xff\xd8\xff")
        is_png = picture.startswith(b"\x89PNG\r\n\x1a\n")
        is_emf = pict_blip == "emfblip" or (len(picture) >= 44 and picture[40:44] == b" EMF")
        is_wmf = pict_blip == "wmetafile" or picture.startswith(b"\xd7\xcd\xc6\x9a")

        scale_x = pict_scalex / 100.0 if pict_scalex > 0 else 1.0
        scale_y = pict_scaley / 100.0 if pict_scaley > 0 else 1.0
        if pict_wgoal is not None and pict_wgoal > 0:
            width = round((pict_wgoal / _TWIPS_PER_PX) * scale_x)
        elif shp_left is not None and shp_right is not None and shp_right > shp_left:
            width = round((shp_right - shp_left) / _TWIPS_PER_PX)
        elif pict_w is not None and pict_w > 0:
            width = pict_w
        else:
            width = 100
        if pict_hgoal is not None and pict_hgoal > 0:
            height = round((pict_hgoal / _TWIPS_PER_PX) * scale_y)
        elif shp_top is not None and shp_bottom is not None and shp_bottom > shp_top:
            height = round((shp_bottom - shp_top) / _TWIPS_PER_PX)
        elif pict_h is not None and pict_h > 0:
            height = pict_h
        else:
            height = 100
        width = max(1, min(100000, width))
        height = max(1, min(100000, height))

        if pict_blip == "jpegblip" or is_jpeg:
            if not is_jpeg:
                return
            mime = "image/jpeg"
        elif pict_blip == "pngblip" or is_png:
            if not is_png:
                return
            mime = "image/png"
        elif is_wmf or is_emf:
            shape = metafile_to_shape_block(_next_id(), picture, float(width), float(height))
            if shape is not None:
                pending_shapes.append(shape)
                if shp_produced_stack:
                    shp_produced_stack[-1] = True
            return
        else:
            return

        src = "data:" + mime + ";base64," + base64.b64encode(picture).decode("ascii")
        has_shp_anchor = (
            st.in_shp
            and shp_left is not None
            and shp_right is not None
            and shp_top is not None
            and shp_bottom is not None
            and shp_right > shp_left
            and shp_bottom > shp_top
        )
        if has_shp_anchor:
            assert shp_left is not None and shp_right is not None
            assert shp_top is not None and shp_bottom is not None
            bw = max(1.0, (shp_right - shp_left) / _TWIPS_PER_PX)
            bh = max(1.0, (shp_bottom - shp_top) / _TWIPS_PER_PX)
            in_band_ctx = is_band or shp_fhdr
            content_w_px = max(
                100.0, (page_w_twips - marg_l_twips - marg_r_twips) / _TWIPS_PER_PX
            )
            # Full-column-width body shapes behave as top-and-bottom in-flow blocks.
            if not in_band_ctx and shp_wr in (1, 2, 4, 5) and bw >= 0.78 * content_w_px:
                pending_shapes.append(
                    ImageBlock(
                        id=_next_id(),
                        revision=1,
                        src=src,
                        width_px=bw,
                        height_px=bh,
                        align="left",
                        media_id=media_id_for_bytes(picture),
                        wrap="block",
                    )
                )
                if shp_produced_stack:
                    shp_produced_stack[-1] = True
                return
            wrap_mode: Literal["block", "square"] | None
            wrap_xml: str | None = None
            if in_band_ctx or shp_wr == 3:
                wrap_mode = None
            elif shp_wr == 1:
                wrap_mode = "block"
                wrap_xml = "<wp:wrapTopAndBottom/>"
            else:
                wrap_mode = "square"
            pending_shapes.append(
                ImageBlock(
                    id=_next_id(),
                    revision=1,
                    src=src,
                    width_px=bw,
                    height_px=bh,
                    align="left",
                    media_id=media_id_for_bytes(picture),
                    wrap=wrap_mode,
                    wrap_xml=wrap_xml,
                    anchor=ImageAnchor(
                        behind=shp_behind,
                        offset_x_px=shp_left / _TWIPS_PER_PX,
                        offset_y_px=shp_top / _TWIPS_PER_PX,
                        rel_from_h=shp_bx,
                        rel_from_v=shp_by,
                        z=shp_z,
                    ),
                )
            )
            if shp_produced_stack:
                shp_produced_stack[-1] = True
            return

        _flush_run()
        image_style = replace(
            _make_style(),
            inline_image=InlineImage(
                src=src,
                width_px=float(width),
                height_px=float(height),
                media_id=media_id_for_bytes(picture),
            ),
        )
        cur_runs.append(Run(text="\ufffc", style=image_style))
        if shp_produced_stack:
            shp_produced_stack[-1] = True

    def _emit_char(ch: str) -> None:
        nonlocal cur_style
        if st.skip or st.hidden or st.suppress_fldrslt:
            return
        if in_table and after_row and not in_cell:
            _finalize_table()
        want = _make_style()
        if want != cur_style:
            _flush_run()
            cur_style = want
        cur_buf.append(ch)

    def _decode_hex_byte(val: int) -> str:
        cp = st.codepage or default_codepage
        try:
            return bytes([val]).decode(cp, errors="replace")
        except LookupError:
            return bytes([val]).decode("cp1252", errors="replace")

    def _reset_cell_pending() -> None:
        nonlocal pending_cell_shading, pending_cell_valign, pending_h_first, pending_h_cont
        nonlocal pending_v_first, pending_v_cont, pending_borders, active_border_side
        pending_cell_shading = None
        pending_cell_valign = None
        pending_h_first = False
        pending_h_cont = False
        pending_v_first = False
        pending_v_cont = False
        pending_borders = {}
        active_border_side = None

    while i < n:
        ch = text[i]
        # Capture footnote subgroup verbatim until its balanced closing brace.
        if st.in_footnote:
            if ch == "\\" and i + 1 < n:
                footnote_buf.append(text[i : i + 2])
                i += 2
                continue
            if ch == "{":
                footnote_depth += 1
                footnote_buf.append(ch)
                i += 1
                continue
            if ch == "}":
                footnote_depth -= 1
                if footnote_depth <= 0:
                    fn_id = f"fn{len(footnotes_out) + 1}"
                    fn_rtf = "{" + "".join(footnote_buf) + "}"
                    footnote_buf = []
                    fn_res = _parse_rtf_stream(
                        fn_rtf,
                        fonts=fonts,
                        font_codepages=font_codepages,
                        colors=colors,
                        para_styles=para_styles,
                        char_styles=char_styles,
                        parsed_lists=parsed_lists,
                        default_font=default_font,
                        default_codepage=default_codepage,
                        is_band=True,
                        id_prefix=f"{id_prefix}-{fn_id}",
                    )
                    fn_blocks = tuple(
                        b for b in fn_res.blocks if isinstance(b, (Paragraph, ImageBlock))
                    )
                    if fn_blocks:
                        footnotes_out[fn_id] = cast(tuple[NoteBlock, ...], fn_blocks)
                        _flush_run()
                        cur_runs.append(
                            Run(
                                text=str(len(footnotes_out)),
                                style=replace(
                                    _make_style(),
                                    footnote_ref=fn_id,
                                    vertical_align="super",
                                ),
                            )
                        )
                    if stack:
                        st = stack.pop()
                    cur_style = _make_style()
                    brace_depth = max(0, brace_depth - 1)
                    i += 1
                    continue
                footnote_buf.append(ch)
                i += 1
                continue
            footnote_buf.append(ch)
            i += 1
            continue

        if ch == "{":
            brace_depth += 1
            seen_root = True
            stack.append(replace(st))
            i += 1
        elif ch == "}":
            if st.in_pict and (not stack or not stack[-1].in_pict):
                _finish_pict()
                st.in_pict = False
            if st.in_shp and (not stack or not stack[-1].in_shp):
                if shp_produced_stack:
                    shp_produced_stack.pop()
                shp_left = shp_top = shp_right = shp_bottom = None
                shp_bx = "column"
                shp_by = "paragraph"
                shp_wr = 2
                shp_behind = False
                shp_z = None
                shp_fhdr = False
            if st.in_field_inst and (not stack or not stack[-1].in_field_inst):
                instruction = "".join(field_instr_buf).strip()
                upper_inst = instruction.upper()
                if is_band and re.search(r"\bNUMPAGES\b", upper_inst):
                    pending_field_token = "{pages}"
                    pending_link = None
                elif is_band and re.search(r"\bPAGE\b", upper_inst):
                    pending_field_token = "{page}"
                    pending_link = None
                else:
                    sym = _decode_symbol_field(instruction)
                    if sym is not None:
                        pending_field_token = sym
                        pending_link = None
                    else:
                        pending_field_token = None
                        match = re.search(
                            r"HYPERLINK\s+(?:\"([^\"]+)\"|(\S+))",
                            instruction,
                            re.IGNORECASE,
                        )
                        pending_link = (
                            _safe_link(match.group(1) or match.group(2)) if match else None
                        )
                st.in_field_inst = False
            _flush_run()
            if stack:
                st = stack.pop()
            cur_style = _make_style()
            brace_depth = max(0, brace_depth - 1)
            i += 1
            if seen_root and brace_depth == 0:
                break
        elif ch in ("\r", "\n"):
            i += 1
        elif ch == "\\":
            i += 1
            if i >= n:
                break
            nxt = text[i]
            if st.in_pict and not nxt.isalpha():
                if nxt == "*":
                    st.skip = True
                    i += 1
                elif nxt == "'":
                    i += 3
                else:
                    i += 1
                continue
            if nxt in ("\\", "{", "}"):
                if st.in_field_inst:
                    field_instr_buf.append(nxt)
                else:
                    _emit_char(nxt)
                i += 1
            elif nxt == "*":
                if not st.in_field_inst and not st.in_pict:
                    st.skip = True
                i += 1
            elif nxt == "~":
                _emit_char("\u00a0")
                i += 1
            elif nxt == "-":
                i += 1
            elif nxt == "_":
                _emit_char("\u2011")
                i += 1
            elif nxt == "'":
                hex_part = text[i + 1 : i + 3]
                if len(hex_part) == 2:
                    try:
                        decoded = _decode_hex_byte(int(hex_part, 16))
                        if st.in_field_inst:
                            field_instr_buf.append(decoded)
                        else:
                            _emit_char(decoded)
                    except ValueError:
                        pass
                    i += 3
                else:
                    i += 1
            elif nxt.isalpha():
                j = i
                while j < n and text[j].isalpha():
                    j += 1
                word = text[i:j]
                i = j
                sign = 1
                if i < n and text[i] == "-":
                    sign = -1
                    i += 1
                k = i
                while k < n and text[k].isdigit():
                    k += 1
                param = int(text[i:k]) * sign if k > i else None
                i = k
                if i < n and text[i] == " ":
                    i += 1

                # Shape container & sub-destinations (never activate inside skipped outer groups).
                if word == "shp":
                    if not st.skip:
                        st.in_shp = True
                        shp_produced_stack.append(False)
                        shp_left = shp_top = shp_right = shp_bottom = None
                        shp_bx = "column"
                        shp_by = "paragraph"
                        shp_wr = 2
                        shp_behind = False
                        shp_z = None
                        shp_fhdr = False
                    continue
                if word == "shpinst":
                    if st.in_shp:
                        st.in_shpinst = True
                        st.skip = True  # skip raw shape property names; \pict & \shptxt opt back in
                    continue
                if word == "shpleft" and param is not None and st.in_shpinst:
                    shp_left = param
                    continue
                if word == "shptop" and param is not None and st.in_shpinst:
                    shp_top = param
                    continue
                if word == "shpright" and param is not None and st.in_shpinst:
                    shp_right = param
                    continue
                if word == "shpbottom" and param is not None and st.in_shpinst:
                    shp_bottom = param
                    continue
                if word == "shpbxpage" and st.in_shpinst:
                    shp_bx = "page"
                    continue
                if word == "shpbxmargin" and st.in_shpinst:
                    shp_bx = "margin"
                    continue
                if word == "shpbxcolumn" and st.in_shpinst:
                    shp_bx = "column"
                    continue
                if word == "shpbypage" and st.in_shpinst:
                    shp_by = "page"
                    continue
                if word == "shpbymargin" and st.in_shpinst:
                    shp_by = "margin"
                    continue
                if word == "shpbypara" and st.in_shpinst:
                    shp_by = "paragraph"
                    continue
                if word == "shpwr" and param is not None and st.in_shpinst:
                    shp_wr = param
                    continue
                if word == "shpfblwtxt" and param is not None and st.in_shpinst:
                    shp_behind = param != 0
                    continue
                if word == "shpz" and param is not None and st.in_shpinst:
                    shp_z = param
                    continue
                if word == "shpfhdr" and param is not None and st.in_shpinst:
                    shp_fhdr = param != 0
                    continue
                if word == "shptxt":
                    if st.in_shpinst:
                        st.skip = False
                        if shp_produced_stack:
                            shp_produced_stack[-1] = True
                    continue
                if word == "shprslt":
                    if st.in_shp:
                        st.in_shprslt = True
                        if shp_produced_stack and shp_produced_stack[-1]:
                            st.skip = True
                    continue

                if word == "nonshppict":
                    st.skip = True
                    st.in_nonshppict = True
                    continue
                if word == "shppict":
                    parent_skip = stack[-1].skip if stack else False
                    if not st.in_nonshppict and not parent_skip:
                        st.skip = False
                    continue
                if word == "pict":
                    already_shp_pict = (
                        st.in_shp and bool(shp_produced_stack) and shp_produced_stack[-1]
                    )
                    allowed_in_context = (not st.skip) or st.in_shpinst
                    if (
                        allowed_in_context
                        and not st.in_nonshppict
                        and not (st.in_shprslt and st.skip)
                        and not already_shp_pict
                    ):
                        st.skip = False
                        st.in_pict = True
                        pict_blip = None
                        pict_w = None
                        pict_h = None
                        pict_wgoal = None
                        pict_hgoal = None
                        pict_scalex = 100
                        pict_scaley = 100
                        pict_data = bytearray()
                        pict_nibble = None
                        pict_too_big = False
                    continue
                if st.in_pict:
                    if word in _SKIP_GROUPS:
                        st.skip = True
                    elif not st.skip:
                        if word in ("pngblip", "jpegblip", "emfblip", "wmetafile", "macpict"):
                            pict_blip = word
                        elif word == "picw":
                            pict_w = param
                        elif word == "pich":
                            pict_h = param
                        elif word == "picwgoal":
                            pict_wgoal = param
                        elif word == "pichgoal":
                            pict_hgoal = param
                        elif word == "picscalex" and param is not None:
                            pict_scalex = param
                        elif word == "picscaley" and param is not None:
                            pict_scaley = param
                        elif word == "bin" and param is not None and param > 0:
                            i += min(param, n - i)
                    continue
                if st.in_field_inst:
                    if word == "fldrslt":
                        st.in_field_inst = False
                        st.link = pending_link
                    continue
                if word == "fldinst":
                    st.in_field_inst = True
                    st.skip = False
                    field_instr_buf = []
                    continue
                if word == "fldrslt":
                    st.link = pending_link
                    if pending_field_token is not None:
                        _flush_run()
                        cur_runs.append(Run(text=pending_field_token, style=_make_style()))
                        pending_field_token = None
                        st.suppress_fldrslt = True
                    continue

                if word == "footnote" and not is_band and not st.skip:
                    st.in_footnote = True
                    footnote_buf = []
                    footnote_depth = 1
                    continue

                # Skip header/footer keywords in the main body (bands start with them).
                if word in _BAND_KEYWORDS:
                    if is_band and brace_depth <= 1:
                        continue
                    st.skip = True
                    continue

                if word in _SKIP_GROUPS:
                    st.skip = True
                elif st.skip:
                    continue
                elif word in _NAMED_CHARS:
                    _emit_char(_NAMED_CHARS[word])
                elif word in ("paperw", "pgwsxn") and param is not None and param > 0:
                    page_w_twips = param
                elif word in ("paperh", "pghsxn") and param is not None and param > 0:
                    page_h_twips = param
                elif word in ("margl", "marglsxn") and param is not None and param >= 0:
                    marg_l_twips = param
                elif word in ("margr", "margrsxn") and param is not None and param >= 0:
                    marg_r_twips = param
                elif word in ("margt", "margtsxn") and param is not None and param >= 0:
                    marg_t_twips = param
                elif word in ("margb", "margbsxn") and param is not None and param >= 0:
                    marg_b_twips = param
                elif word == "headery" and param is not None and param >= 0:
                    headery_twips = param
                elif word == "footery" and param is not None and param >= 0:
                    footery_twips = param
                elif word == "titlepg":
                    title_pg = param != 0
                elif word in ("landscape", "lndscpsxn"):
                    landscape = True
                elif word == "trowd":
                    if not in_table:
                        in_table = True
                        table_rows = []
                        table_row_cellx = []
                        table_row_heights = []
                    if after_row or not row_cells:
                        row_cells = []
                        cell_paragraphs = []
                        cur_runs = []
                        in_cell = False
                        after_row = False
                        cur_align = "left"
                    row_cell_metas = []
                    row_cellx = []
                    row_trleft = 0
                    row_trrh = None
                    _reset_cell_pending()
                elif word == "intbl":
                    if not in_table:
                        in_table = True
                        table_rows = []
                        table_row_cellx = []
                        table_row_heights = []
                    in_cell = True
                    after_row = False
                elif word == "trleft" and param is not None:
                    row_trleft = param
                elif word == "trrh" and param is not None:
                    row_trrh = param if param != 0 else None
                elif word in ("clcbpat", "clcfpat"):
                    if param is not None:
                        pending_cell_shading = colors.get(param)
                elif word == "clvertalt":
                    pending_cell_valign = "top"
                elif word == "clvertalc":
                    pending_cell_valign = "center"
                elif word == "clvertalb":
                    pending_cell_valign = "bottom"
                elif word == "clmgf":
                    pending_h_first = True
                elif word == "clmrg":
                    pending_h_cont = True
                elif word == "clvmgf":
                    pending_v_first = True
                elif word == "clvmrg":
                    pending_v_cont = True
                elif word in ("clbrdrt", "clbrdrb", "clbrdrl", "clbrdrr"):
                    side_map = {
                        "clbrdrt": "top",
                        "clbrdrb": "bottom",
                        "clbrdrl": "left",
                        "clbrdrr": "right",
                    }
                    active_border_side = side_map[word]
                    pending_borders[active_border_side] = RtfBorderSpec()
                elif active_border_side is not None and word in (
                    "brdrs",
                    "brdrth",
                    "brdrdb",
                    "brdrdash",
                    "brdrdashsm",
                    "brdrdot",
                    "brdrhair",
                    "brdrnone",
                    "brdrw",
                    "brdrcf",
                ):
                    b = pending_borders[active_border_side]
                    if word == "brdrnone":
                        b.none = True
                    elif word == "brdrdb":
                        b.style = "double"
                    elif word in ("brdrdash", "brdrdashsm"):
                        b.style = "dashed"
                    elif word == "brdrdot":
                        b.style = "dotted"
                    elif word in ("brdrs", "brdrth", "brdrhair"):
                        b.style = "single"
                    elif word == "brdrw" and param is not None and param > 0:
                        b.width_twips = param
                    elif word == "brdrcf" and param is not None:
                        b.color_idx = param
                elif word == "cellx":
                    cb: CellBorders | None = None
                    if pending_borders:
                        top_b = border_spec_to_model(pending_borders.get("top"), colors)
                        bot_b = border_spec_to_model(pending_borders.get("bottom"), colors)
                        lef_b = border_spec_to_model(pending_borders.get("left"), colors)
                        rig_b = border_spec_to_model(pending_borders.get("right"), colors)
                        if any((top_b, bot_b, lef_b, rig_b)):
                            cb = CellBorders(top=top_b, bottom=bot_b, left=lef_b, right=rig_b)
                    row_cell_metas.append(
                        RtfCellMeta(
                            shading=pending_cell_shading,
                            borders=cb,
                            v_align=pending_cell_valign,
                            h_merge_first=pending_h_first,
                            h_merge_cont=pending_h_cont,
                            v_merge_first=pending_v_first,
                            v_merge_cont=pending_v_cont,
                        )
                    )
                    _reset_cell_pending()
                    if param is not None:
                        row_cellx.append(param)
                elif word == "trgaph":
                    pass
                elif word == "cell":
                    if in_table:
                        _finish_cell()
                        in_cell = False
                    else:
                        _emit_char("\t")
                elif word == "nestcell":
                    _emit_char("\t")
                elif word == "nestrow":
                    if in_table and in_cell:
                        _record_cell_paragraph()
                    else:
                        _flush_para()
                elif word == "row":
                    if in_table:
                        _finish_row()
                    else:
                        _flush_para()
                elif word == "par":
                    if in_table and in_cell:
                        _record_cell_paragraph()
                    else:
                        if in_table and after_row:
                            _finalize_table()
                        _flush_para()
                elif word == "page":
                    if in_table and not in_cell and after_row:
                        _finalize_table()
                    if not (in_table and in_cell):
                        if cur_buf or cur_runs:
                            _flush_para()
                        cur_page_break = True
                elif word == "pagebb":
                    cur_page_break = True
                elif word == "keepn":
                    cur_keep_next = True
                elif word == "keep":
                    cur_keep_lines = True
                elif word == "sb" and param is not None:
                    cur_sb_px = max(0.0, param / _TWIPS_PER_PX)
                elif word == "sa" and param is not None:
                    cur_sa_px = max(0.0, param / _TWIPS_PER_PX)
                elif word == "sl" and param is not None:
                    cur_sl = param
                elif word == "slmult" and param is not None:
                    cur_slmult = param
                elif word == "li" and param is not None:
                    cur_li_px = max(0.0, param / _TWIPS_PER_PX)
                    cur_li_explicit = True
                elif word == "ri" and param is not None:
                    cur_ri_px = max(0.0, param / _TWIPS_PER_PX) if param > 0 else None
                elif word == "fi" and param is not None:
                    cur_fi_px = param / _TWIPS_PER_PX
                elif word == "tqr":
                    pending_tab_align = "right"
                elif word == "tqc":
                    pending_tab_align = "center"
                elif word == "tqdec":
                    pending_tab_align = "decimal"
                elif word == "tldot":
                    pending_tab_leader = "dot"
                elif word == "tlhyph":
                    pending_tab_leader = "dash"
                elif word == "tlul":
                    pending_tab_leader = "underscore"
                elif word == "tx" and param is not None and param > 0:
                    cur_tab_stops.append(
                        TabStop(
                            pos_px=round(param / _TWIPS_PER_PX, 2),
                            align=pending_tab_align,
                            leader=pending_tab_leader,
                        )
                    )
                    pending_tab_align = "left"
                    pending_tab_leader = "none"
                elif word == "tab":
                    _emit_char("\t")
                elif word == "line":
                    _emit_char("\v")
                elif word == "b":
                    st.bold = param != 0
                elif word == "i":
                    st.italic = param != 0
                elif word == "ul":
                    st.underline = param != 0
                elif word == "ulnone":
                    st.underline = False
                elif word == "strike":
                    st.strike = param != 0
                elif word == "caps":
                    st.caps = param != 0
                elif word == "scaps":
                    st.small_caps = param != 0
                elif word == "v":
                    st.hidden = param != 0
                elif word == "super":
                    st.vertical_align = "super"
                elif word == "sub":
                    st.vertical_align = "sub"
                elif word == "nosupersub":
                    st.vertical_align = "normal"
                elif word == "fs" and param is not None and param > 0:
                    st.font_size_px = (param / 2.0) * (96.0 / 72.0)
                elif word == "f" and param is not None:
                    if param in fonts:
                        st.font_name = fonts[param]
                    if param in font_codepages:
                        st.codepage = font_codepages[param]
                elif word == "cf" and param is not None:
                    if param in colors:
                        st.color = colors[param]
                    elif param == 0:
                        st.color = None
                elif word == "outlinelevel" and param is not None:
                    cur_outline = param if 0 <= param <= 8 else None
                elif word == "s" and param is not None:
                    sdef = para_styles.get(param)
                    if sdef is not None:
                        _apply_style_def(sdef)
                    elif 1 <= param <= 6 and cur_outline is None and not para_styles:
                        cur_outline = param - 1
                elif word == "cs" and param is not None:
                    cdef = char_styles.get(param)
                    if cdef is not None:
                        _apply_style_def(cdef)
                elif word == "ls" and param is not None:
                    cur_list_ls = param
                elif word == "ilvl" and param is not None:
                    cur_list_level = max(0, min(8, param))
                elif word == "pn":
                    cur_pn = param != 0 if param is not None else True
                elif word == "pnlvlblt":
                    cur_list_kind = "bullet"
                elif word in ("pnlvlbody", "pndec"):
                    cur_list_kind = "number"
                elif word == "plain":
                    st.bold = False
                    st.italic = False
                    st.underline = False
                    st.strike = False
                    st.caps = False
                    st.small_caps = False
                    st.hidden = False
                    st.vertical_align = "normal"
                    st.font_size_px = base_size
                    st.font_name = None
                    st.codepage = None
                    st.color = None
                elif word == "pard":
                    cur_align = "left"
                    cur_outline = None
                    cur_list_ls = None
                    cur_list_level = 0
                    cur_list_kind = None
                    cur_pn = False
                    cur_sb_px = 0.0
                    cur_sa_px = 0.0
                    cur_sl = None
                    cur_slmult = 0
                    cur_li_px = 0.0
                    cur_li_explicit = False
                    cur_ri_px = None
                    cur_fi_px = 0.0
                    cur_keep_next = False
                    cur_keep_lines = False
                    cur_tab_stops = []
                    pending_tab_align = "left"
                    pending_tab_leader = "none"
                    in_cell = False
                elif word == "ql":
                    cur_align = "left"
                elif word == "qc":
                    cur_align = "center"
                elif word == "qr":
                    cur_align = "right"
                elif word == "qj":
                    cur_align = "justify"
                elif word == "uc" and param is not None and param >= 0:
                    st.uc = param
                elif word == "u" and param is not None:
                    code = param if param >= 0 else param + 65536
                    if 0 <= code <= 0x10FFFF:
                        _emit_char(chr(code))
                    skipped = 0
                    while skipped < st.uc and i < n:
                        if text[i] == "\\" and i + 1 < n and text[i + 1] == "'":
                            i += 4
                        else:
                            i += 1
                        skipped += 1
            else:
                i += 1
        else:
            if st.in_field_inst:
                field_instr_buf.append(ch)
                i += 1
                continue
            if st.in_pict:
                if st.skip:
                    i += 1
                    continue
                if pict_too_big:
                    close = text.find("}", i)
                    i = n if close == -1 else close
                    continue
                if ch in _HEX_DIGITS:
                    if pict_nibble is None:
                        pict_nibble = ch
                    else:
                        pict_data.append(int(pict_nibble + ch, 16))
                        pict_nibble = None
                        if len(pict_data) > _MAX_PICT_BYTES:
                            pict_too_big = True
                            pict_data.clear()
                i += 1
                continue
            _emit_char(ch)
            i += 1

    if in_table:
        _finalize_table()
    if cur_buf or cur_runs or pending_shapes or not blocks:
        _flush_para()

    return _ParseResult(
        blocks=tuple(blocks),
        list_defs=list_defs,
        footnotes=footnotes_out,
        page_w_twips=page_w_twips,
        page_h_twips=page_h_twips,
        marg_l_twips=marg_l_twips,
        marg_r_twips=marg_r_twips,
        marg_t_twips=marg_t_twips,
        marg_b_twips=marg_b_twips,
        headery_twips=headery_twips,
        footery_twips=footery_twips,
        title_pg=title_pg,
        landscape=landscape,
    )


def run_rtf_import(data: bytes) -> Document:
    """Parse an RTF 1.9.1 byte stream into a SolidWriting :class:`Document`."""
    text = data.decode("latin-1", errors="replace")
    fonts, font_codepages = parse_font_table(text)
    colors = parse_color_table(text)
    deff_match = re.search(r"\\deff(-?\d+)\b", text[:4096])
    deff_index = int(deff_match.group(1)) if deff_match else 0
    default_font = fonts.get(deff_index) or fonts.get(0) or "Times New Roman"
    cpg_match = re.search(r"\\ansicpg(\d+)\b", text[:4096])
    default_codepage = f"cp{cpg_match.group(1)}" if cpg_match else "cp1252"

    para_styles, char_styles = parse_stylesheet(text, fonts, colors)
    parsed_lists = parse_list_tables(text)

    body_res = _parse_rtf_stream(
        text,
        fonts=fonts,
        font_codepages=font_codepages,
        colors=colors,
        para_styles=para_styles,
        char_styles=char_styles,
        parsed_lists=parsed_lists,
        default_font=default_font,
        default_codepage=default_codepage,
        is_band=False,
        id_prefix="rtf",
    )

    # Parse header/footer bands via the exact same parser.
    raw_bands = extract_named_groups(text, _BAND_KEYWORDS)
    band_blocks: dict[str, tuple[Block, ...]] = {}
    band_map = {
        "header": "header",
        "headerr": "header",
        "headerl": "header_even",
        "headerf": "header_first",
        "footer": "footer",
        "footerr": "footer",
        "footerl": "footer_even",
        "footerf": "footer_first",
    }
    for kw, raw_grp in raw_bands.items():
        slot = band_map[kw]
        b_res = _parse_rtf_stream(
            raw_grp,
            fonts=fonts,
            font_codepages=font_codepages,
            colors=colors,
            para_styles=para_styles,
            char_styles=char_styles,
            parsed_lists=parsed_lists,
            default_font=default_font,
            default_codepage=default_codepage,
            is_band=True,
            id_prefix=f"rtf-{slot}",
        )
        # Skip empty header/footer bands so they don't push body margins needlessly.
        has_content = any(
            (
                isinstance(b, Paragraph)
                and any(r.text.strip() or r.style.inline_image for r in b.runs)
            )
            or isinstance(b, (TableBlock, ImageBlock, ShapeBlock))
            for b in b_res.blocks
        )
        if has_content:
            band_blocks[slot] = b_res.blocks

    pw_px = body_res.page_w_twips / _TWIPS_PER_PX
    ph_px = body_res.page_h_twips / _TWIPS_PER_PX
    if body_res.landscape and pw_px < ph_px:
        pw_px, ph_px = ph_px, pw_px

    section = SectionProps(
        page_width_px=pw_px,
        page_height_px=ph_px,
        margin_px=PageMargins(
            top=body_res.marg_t_twips / _TWIPS_PER_PX,
            right=body_res.marg_r_twips / _TWIPS_PER_PX,
            bottom=body_res.marg_b_twips / _TWIPS_PER_PX,
            left=body_res.marg_l_twips / _TWIPS_PER_PX,
        ),
        header_distance_px=(
            body_res.headery_twips / _TWIPS_PER_PX if body_res.headery_twips is not None else None
        ),
        footer_distance_px=(
            body_res.footery_twips / _TWIPS_PER_PX if body_res.footery_twips is not None else None
        ),
        title_pg=True if body_res.title_pg else None,
        header=band_blocks.get("header"),
        header_even=band_blocks.get("header_even"),
        header_first=band_blocks.get("header_first"),
        footer=band_blocks.get("footer"),
        footer_even=band_blocks.get("footer_even"),
        footer_first=band_blocks.get("footer_first"),
    )

    definitions: dict[str, ListDefinition] = {}
    for ls_id, defn in parsed_lists.items():
        definitions[f"rtf-list-{ls_id}"] = defn
    for list_id, kind in body_res.list_defs.items():
        if list_id not in definitions:
            base_def = default_list_definition("decimal" if kind == "number" else "bullet")
            definitions[list_id] = replace(base_def, id=list_id)

    base_doc = DocumentBuilder.create().paragraph("").build()
    return replace(
        base_doc,
        blocks=body_res.blocks,
        section=section,
        lists=definitions or None,
        footnotes=body_res.footnotes or None,
    )
