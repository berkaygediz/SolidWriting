# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Clean-room pure-Python RTF importer into SolidWriting's Document model."""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass, replace

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.model.document import (
    Block,
    CharStyle,
    Document,
    ImageBlock,
    InlineImage,
    Paragraph,
    ParaListRef,
    ParaStyle,
    Run,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.lists import default_list_definition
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
    }
)

_TABLE_CONTINUATION_WORDS = frozenset(
    {"trowd", "cellx", "intbl", "pard", "trgaph", "trleft"}
)

_MAX_PICT_BYTES = 16 * 1024 * 1024
_MAX_TABLE_GROUP_CHARS = 256 * 1024
_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")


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


def _extract_group(text: str, keyword: str) -> str | None:
    marker = "{\\" + keyword
    start = text.find(marker)
    if start == -1:
        return None
    limit = min(len(text), start + _MAX_TABLE_GROUP_CHARS)
    depth = 0
    index = start
    while index < limit:
        ch = text[index]
        if ch == "\\":
            index += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
        index += 1
    return None


def _parse_font_table(text: str) -> dict[int, str]:
    group = _extract_group(text, "fonttbl")
    if group is None:
        return {}
    fonts: dict[int, str] = {}
    for match in re.finditer(r"\\f(\d+)([^;{}]*);", group):
        try:
            index = int(match.group(1))
        except ValueError:
            continue
        raw = re.sub(r"\\[a-zA-Z]+-?\d*\s*", "", match.group(2))
        name = raw.strip()
        if name:
            fonts[index] = name
    return fonts


def _parse_color_table(text: str) -> dict[int, str]:
    group = _extract_group(text, "colortbl")
    if group is None:
        return {}
    body = group[len("{\\colortbl") : -1]
    colors: dict[int, str] = {}
    index = 1
    for entry in body.split(";"):
        if not entry.strip():
            continue
        red = re.search(r"\\red(-?\d+)", entry)
        green = re.search(r"\\green(-?\d+)", entry)
        blue = re.search(r"\\blue(-?\d+)", entry)
        if red and green and blue:
            try:
                r = max(0, min(255, int(red.group(1))))
                g = max(0, min(255, int(green.group(1))))
                b = max(0, min(255, int(blue.group(1))))
            except ValueError:
                continue
            colors[index] = f"#{r:02x}{g:02x}{b:02x}"
            index += 1
    return colors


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


@dataclass
class _State:
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False
    font_size_px: float = 16.0
    align: str = "left"
    skip: bool = False
    uc: int = 1
    font_name: str | None = None
    color: str | None = None
    link: str | None = None
    in_field_inst: bool = False
    in_pict: bool = False


def run_rtf_import(data: bytes) -> Document:
    """Parse an RTF byte stream into a SolidWriting :class:`Document`."""
    text = data.decode("latin-1", errors="replace")
    n = len(text)
    fonts = _parse_font_table(text)
    colors = _parse_color_table(text)
    i = 0
    stack: list[_State] = []
    st = _State()

    base_doc = DocumentBuilder.create().paragraph("").build()
    base_para = base_doc.blocks[0]
    assert isinstance(base_para, Paragraph)
    base_cs = base_para.runs[0].style if base_para.runs else CharStyle(
        font_family="Georgia",
        font_size_px=16.0,
        bold=False,
        italic=False,
        underline=False,
        strikethrough=False,
        color="#000000",
    )
    base_ps = base_para.style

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
    list_defs: dict[str, str] = {}

    field_instr_buf: list[str] = []
    pending_link: str | None = None

    pict_blip: str | None = None
    pict_w: int | None = None
    pict_h: int | None = None
    pict_wgoal: int | None = None
    pict_hgoal: int | None = None
    pict_data = bytearray()
    pict_nibble: str | None = None
    pict_too_big = False

    in_table = False
    in_cell = False
    after_row = False
    table_rows: list[list[tuple[list[tuple[tuple[Run, ...], str]], str | None]]] = []
    row_cells: list[tuple[list[tuple[tuple[Run, ...], str]], str | None]] = []
    cell_paragraphs: list[tuple[tuple[Run, ...], str]] = []
    row_cell_shadings: list[str | None] = []
    pending_cell_shading: str | None = None

    def _next_paragraph_id() -> str:
        nonlocal paragraph_counter
        paragraph_counter += 1
        return f"rtf-p-{paragraph_counter}"

    def _make_style() -> CharStyle:
        update: dict[str, object] = {
            "bold": st.bold,
            "italic": st.italic,
            "underline": st.underline,
            "strikethrough": st.strike,
            "font_size_px": st.font_size_px,
            "link": st.link,
        }
        if st.font_name:
            update["font_family"] = st.font_name
        if st.color:
            update["color"] = st.color
        return replace(base_cs, **update)  # type: ignore[arg-type]

    def _make_paragraph(
        runs: tuple[Run, ...],
        align: str,
        *,
        named_style: str | None = None,
        outline_level: int | None = None,
        list_ref: ParaListRef | None = None,
    ) -> Paragraph:
        align_val = align if align in ("left", "center", "right", "justify") else "left"
        ps: ParaStyle = replace(
            base_ps,
            align=align_val,  # type: ignore[arg-type]
            named_style=named_style,
            outline_level=outline_level,
            list=list_ref,
        )
        return Paragraph(
            id=_next_paragraph_id(),
            revision=1,
            runs=runs if runs else (Run(text="", style=base_cs),),
            style=ps,
        )

    def _flush_run() -> None:
        nonlocal cur_buf
        if cur_buf:
            cur_runs.append(
                Run(text=_combine_surrogates("".join(cur_buf)), style=cur_style)
            )
            cur_buf = []

    def _current_list_ref() -> ParaListRef | None:
        if cur_list_kind is None and cur_list_ls is None and not cur_pn:
            return None
        kind = cur_list_kind or "bullet"
        if cur_list_ls is not None:
            list_id = f"rtf-list-{cur_list_ls}"
        else:
            list_id = f"rtf-{kind}"
        list_defs[list_id] = kind
        return ParaListRef(list_id=list_id, level=max(0, min(8, cur_list_level)))

    def _flush_para() -> None:
        nonlocal cur_runs
        _flush_run()
        if (
            len(cur_runs) == 1
            and cur_runs[0].text == "\ufffc"
            and cur_runs[0].style.inline_image is not None
        ):
            image = cur_runs[0].style.inline_image
            align = cur_align if cur_align in ("left", "center", "right") else "left"
            blocks.append(
                ImageBlock(
                    id=_next_paragraph_id(),
                    revision=1,
                    src=image.src,
                    width_px=image.width_px,
                    height_px=image.height_px,
                    align=align,  # type: ignore[arg-type]
                    media_id=image.media_id,
                )
            )
            cur_runs = []
            return
        heading_level = (
            cur_outline + 1 if cur_outline is not None and 0 <= cur_outline <= 5 else None
        )
        blocks.append(
            _make_paragraph(
                tuple(cur_runs),
                cur_align,
                named_style=f"Heading{heading_level}" if heading_level else None,
                outline_level=cur_outline,
                list_ref=_current_list_ref(),
            )
        )
        cur_runs = []

    def _record_cell_paragraph() -> None:
        nonlocal cur_runs
        _flush_run()
        cell_paragraphs.append((tuple(cur_runs), cur_align))
        cur_runs = []

    def _finish_cell() -> None:
        nonlocal cur_runs, cell_paragraphs, row_cells
        _flush_run()
        if cur_runs:
            cell_paragraphs.append((tuple(cur_runs), cur_align))
            cur_runs = []
        if not cell_paragraphs:
            cell_paragraphs.append(((Run(text="", style=base_cs),), cur_align))
        shading = (
            row_cell_shadings[len(row_cells)]
            if len(row_cells) < len(row_cell_shadings)
            else None
        )
        row_cells.append((cell_paragraphs, shading))
        cell_paragraphs = []

    def _finish_row() -> None:
        nonlocal row_cells, table_rows, after_row, in_cell
        if in_cell:
            _finish_cell()
            in_cell = False
        if row_cells:
            table_rows.append(row_cells)
            row_cells = []
        after_row = True

    def _finalize_table() -> None:
        nonlocal in_table, in_cell, after_row, table_rows, row_cells
        nonlocal cell_paragraphs, cur_runs
        if in_cell:
            _finish_cell()
            in_cell = False
        if row_cells:
            table_rows.append(row_cells)
            row_cells = []
        table_index = len(blocks)
        rows_out: list[TableRow] = []
        for row_index, row in enumerate(table_rows):
            cells_out: list[TableCell] = []
            for cell_index, (cell_paras, shading) in enumerate(row):
                paragraphs = [
                    _make_paragraph(runs_tuple, align)
                    for runs_tuple, align in cell_paras
                ]
                if not paragraphs:
                    paragraphs = [_make_paragraph((), "left")]
                cells_out.append(
                    TableCell(
                        id=f"rtf-t{paragraph_counter}-r{row_index}-c{cell_index}",
                        blocks=tuple(paragraphs),
                        shading=shading,
                    )
                )
            rows_out.append(TableRow(cells=tuple(cells_out)))
        if rows_out:
            blocks.append(
                TableBlock(
                    id=f"rtf-tbl-{table_index}",
                    revision=1,
                    rows=tuple(rows_out),
                )
            )
        table_rows = []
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
        if pict_blip == "jpegblip" or is_jpeg:
            if not is_jpeg:
                return
            mime = "image/jpeg"
        elif pict_blip == "pngblip" or is_png:
            if not is_png:
                return
            mime = "image/png"
        else:
            return
        width = pict_w if pict_w is not None else (
            round(pict_wgoal / 15.0) if pict_wgoal else 100
        )
        height = pict_h if pict_h is not None else (
            round(pict_hgoal / 15.0) if pict_hgoal else 100
        )
        width = max(1, min(100000, width))
        height = max(1, min(100000, height))
        src = "data:" + mime + ";base64," + base64.b64encode(picture).decode("ascii")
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

    def _emit_char(ch: str) -> None:
        nonlocal cur_style
        if st.skip:
            return
        want = _make_style()
        if want != cur_style:
            _flush_run()
            cur_style = want
        cur_buf.append(ch)

    def _maybe_end_table_for_content() -> None:
        if in_table and after_row:
            _finalize_table()

    while i < n:
        ch = text[i]
        if ch == "{":
            _maybe_end_table_for_content()
            stack.append(replace(st))
            i += 1
        elif ch == "}":
            _maybe_end_table_for_content()
            if st.in_pict:
                _finish_pict()
                st.in_pict = False
            if st.in_field_inst:
                instruction = "".join(field_instr_buf)
                match = re.search(
                    r"HYPERLINK\s+(?:\"([^\"]+)\"|(\S+))", instruction, re.IGNORECASE
                )
                pending_link = (
                    _safe_link(match.group(1) or match.group(2)) if match else None
                )
                st.in_field_inst = False
            _flush_run()
            if stack:
                st = stack.pop()
            cur_style = _make_style()
            i += 1
        elif ch in ("\r", "\n"):
            i += 1
        elif ch == "\\":
            i += 1
            if i >= n:
                break
            nxt = text[i]
            if st.in_pict and not nxt.isalpha():
                if nxt == "'":
                    i += 4
                else:
                    i += 1
                continue
            if not nxt.isalpha():
                _maybe_end_table_for_content()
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
                        decoded = bytes([int(hex_part, 16)]).decode(
                            "cp1252", errors="replace"
                        )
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

                if word == "pict":
                    st.in_pict = True
                    pict_blip = None
                    pict_w = None
                    pict_h = None
                    pict_wgoal = None
                    pict_hgoal = None
                    pict_data = bytearray()
                    pict_nibble = None
                    pict_too_big = False
                    continue
                if st.in_pict:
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
                    continue

                if (
                    in_table
                    and after_row
                    and word not in _TABLE_CONTINUATION_WORDS
                ):
                    _finalize_table()

                if word in _SKIP_GROUPS:
                    st.skip = True
                elif word == "trowd":
                    if not st.skip:
                        if not in_table:
                            in_table = True
                            table_rows = []
                        row_cells = []
                        cell_paragraphs = []
                        row_cell_shadings = []
                        pending_cell_shading = None
                        cur_runs = []
                        in_cell = False
                        after_row = False
                        cur_align = "left"
                elif word == "intbl":
                    if not st.skip:
                        if not in_table:
                            in_table = True
                        in_cell = True
                        after_row = False
                elif word == "clcbpat" or word == "clcfpat":
                    if not st.skip and param is not None:
                        pending_cell_shading = colors.get(param)
                elif word == "cellx":
                    if not st.skip:
                        row_cell_shadings.append(pending_cell_shading)
                        pending_cell_shading = None
                elif word == "trgaph" or word == "trleft":
                    pass
                elif word == "cell":
                    if in_table and not st.skip:
                        _finish_cell()
                        in_cell = False
                    else:
                        _emit_char("\t")
                elif word == "row":
                    if in_table and not st.skip:
                        _finish_row()
                    elif not st.skip:
                        _flush_para()
                elif word == "par":
                    if in_table and in_cell and not st.skip:
                        _record_cell_paragraph()
                    elif not st.skip:
                        _flush_para()
                elif word == "tab":
                    _emit_char("\t")
                elif word == "line":
                    _emit_char("\n")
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
                elif word == "fs" and param is not None and param > 0:
                    st.font_size_px = (param / 2.0) * (96.0 / 72.0)
                elif word == "f" and param is not None:
                    if param in fonts:
                        st.font_name = fonts[param]
                elif word == "cf" and param is not None:
                    if param in colors:
                        st.color = colors[param]
                elif word == "outlinelevel" and param is not None:
                    cur_outline = param if 0 <= param <= 8 else None
                elif word == "s" and param is not None:
                    if 1 <= param <= 6 and cur_outline is None:
                        cur_outline = param - 1
                elif word == "ls" and param is not None:
                    cur_list_ls = param
                elif word == "ilvl" and param is not None:
                    cur_list_level = max(0, min(8, param))
                elif word == "pn":
                    cur_pn = param != 0 if param is not None else True
                elif word == "pnlvlblt":
                    cur_list_kind = "bullet"
                elif word == "pnlvlbody" or word == "pndec":
                    cur_list_kind = "number"
                elif word == "plain":
                    st.bold = False
                    st.italic = False
                    st.underline = False
                    st.strike = False
                    st.font_size_px = 16.0
                    st.font_name = None
                    st.color = None
                elif word == "pard":
                    cur_align = "left"
                    cur_outline = None
                    cur_list_ls = None
                    cur_list_level = 0
                    cur_list_kind = None
                    cur_pn = False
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
            _maybe_end_table_for_content()
            _emit_char(ch)
            i += 1

    if in_table:
        _finalize_table()
    if cur_buf or cur_runs or not blocks:
        _flush_para()

    doc = replace(base_doc, blocks=tuple(blocks))
    if list_defs:
        definitions = {}
        for list_id, kind in list_defs.items():
            base = default_list_definition("decimal" if kind == "number" else "bullet")
            definitions[list_id] = replace(base, id=list_id)
        doc = replace(doc, lists=definitions)
    return doc
