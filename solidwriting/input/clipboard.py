# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Clipboard bridge (implemented in full)."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from html.parser import HTMLParser
from math import isfinite
from typing import Any, Final, Literal, cast
from uuid import uuid4

from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    Block,
    CharStyle,
    Document,
    Paragraph,
    ParaStyle,
    Run,
    ShapeBlock,
    TableBlock,
)
from solidwriting.model.ops import (
    container_blocks,
    container_of,
    normalize_runs,
    slice_runs,
)
from solidwriting.model.position import DocPosition
from solidwriting.model.table_grid import GridRect, GridSlot, build_table_grid, normalize_rect
from solidwriting.model.text import paragraphs_of, text_of_runs

__all__ = [
    "BlockFragment",
    "ClipboardContent",
    "ClipboardFlavors",
    "DocFragment",
    "FragmentBlock",
    "block_fragment_char_count",
    "clipboard_payload_for",
    "content_for_token",
    "extract_block_fragment",
    "extract_fragment",
    "fragment_char_count",
    "fragment_to_html",
    "fragment_to_plain_text",
    "html_to_fragment",
    "register_content",
    "table_rect_to_clipboard",
    "text_to_fragment",
]

#: Clipboard flavour carrying the token of an in-process copy. The system
#: clipboard is shared with every application, so the payload itself stays in
#: this process; the token only names it.
CONTENT_MIME: Final[str] = "application/x-solidwriting-blocks"

#: External flavors are skipped above these sizes. A whole 64k-page document
#: would be hundreds of megabytes of HTML that no other application accepts,
#: and building it costs seconds. The in-process token carries the full copy
#: regardless, so a very large selection still pastes inside SolidWriting.
EXTERNAL_HTML_MAX_CHARS: Final[int] = 4_000_000
EXTERNAL_TEXT_MAX_CHARS: Final[int] = 32_000_000
#: Above this many characters the paragraph fallback is not built either.
EXTERNAL_FRAGMENT_MAX_CHARS: Final[int] = 4_000_000


@dataclass(frozen=True, slots=True)
class FragmentBlock:

    runs: tuple[Run, ...]
    style: ParaStyle


@dataclass(frozen=True, slots=True)
class DocFragment:

    blocks: tuple[FragmentBlock, ...]
    # True for a partial single paragraph (inline paste, no paragraph breaks).
    inline: bool


@dataclass(frozen=True, slots=True)
class BlockFragment:
    """Whole blocks copied as-is, so tables, images, shapes and equations survive."""

    blocks: tuple[Block, ...]


@dataclass(frozen=True, slots=True)
class ClipboardContent:
    """What a copy put on the clipboard for this process.

    ``blocks`` is the lossless form and is used when the paste can splice whole
    blocks; ``fragment`` is the paragraph-only form that every other paste path
    (cells, text-only consumers, external apps) still understands.
    """

    blocks: BlockFragment | None = None
    fragment: DocFragment | None = None


@dataclass(frozen=True, slots=True)
class ClipboardFlavors:

    html: str
    text: str
    #: Present for a copy made by this process; ``None`` for a foreign payload.
    content: ClipboardContent | None = None


#: One copy is live at a time. Replacing it drops the previous blocks, so a
#: long editing session cannot pile up copied documents.
_content_token: str = ""
_content: ClipboardContent | None = None


def register_content(content: ClipboardContent) -> str:
    """Remember a copied content for this process and return its token."""
    global _content_token, _content
    _content_token = uuid4().hex
    _content = content
    return _content_token


def content_for_token(token: str) -> ClipboardContent | None:
    """The content named by ``token``, or ``None`` for a stale/foreign token."""
    if not token or token != _content_token:
        return None
    return _content


def clear_content() -> None:
    """Drop the remembered copy (tests and teardown)."""
    global _content_token, _content
    _content_token = ""
    _content = None


def _block_text_length(block: Block) -> int:
    if isinstance(block, Paragraph):
        return u16_len(text_of_runs(block.runs))
    if isinstance(block, TableBlock):
        return sum(
            _block_text_length(child)
            for row in block.rows
            for cell in row.cells
            for child in cell.blocks
        )
    if isinstance(block, ShapeBlock) and block.text is not None:
        return sum(_block_text_length(child) for child in block.text.blocks)
    return 0


def block_fragment_char_count(fragment: BlockFragment) -> int:
    """Text characters in the fragment, for sizing an external flavor."""
    return sum(_block_text_length(block) for block in fragment.blocks)


class UnsupportedClipboardContent(ValueError):
    """The available clipboard formats cannot preserve the selected content."""


_DEFAULT_CHAR: Final[CharStyle] = DEFAULT_CHAR_STYLE
_DEFAULT_PARA: Final[ParaStyle] = DEFAULT_PARA_STYLE


# ---------------------------------------------------------------------------
# Extraction


def extract_block_fragment(
    doc: Document,
    from_pos: DocPosition,
    to_pos: DocPosition,
) -> BlockFragment | None:
    """Whole top-level blocks covered exactly by the range, shared not copied.

    Select-All produces exactly this shape: offset 0 of the first block to the
    end of the last one. Anything else returns ``None`` so the caller falls back
    to the paragraph fragment, which can cut inside a paragraph. Cell paragraphs
    are not top-level and also answer ``None``.
    """
    start = container_of(doc, from_pos.block_id)
    if start is None:
        return None
    end = container_of(doc, to_pos.block_id)
    if end is None or end.where != start.where:
        return None
    if start.index > end.index or from_pos.offset != 0:
        return None
    blocks = container_blocks(doc, start.where)
    last = blocks[end.index]
    if isinstance(last, Paragraph):
        if to_pos.offset != u16_len(text_of_runs(last.runs)):
            return None
    elif to_pos.offset != 0:
        return None
    return BlockFragment(blocks=tuple(blocks[start.index : end.index + 1]))


def extract_fragment(
    paras: tuple[Paragraph, ...],
    from_pos: DocPosition,
    to_pos: DocPosition,
) -> DocFragment:
    """
    ``paras`` is the story's paragraph list (body incl. cells, or one band).
    """

    def index_of(block_id: str) -> int:
        for i, b in enumerate(paras):
            if b.id == block_id:
                return i
        # dereferences ``blocks[fi]!`` / ``blocks[ti]!`` - an unknown block id
        # raises IndexError when the block index runs past the list.
        raise IndexError(f"extractFragment: block {block_id!r} not in paragraph list")

    fi = index_of(from_pos.block_id)
    ti = index_of(to_pos.block_id)
    out: list[FragmentBlock] = []
    for i in range(fi, ti + 1):
        block = paras[i]
        length = u16_len(text_of_runs(block.runs))
        start = from_pos.offset if i == fi else 0
        end = to_pos.offset if i == ti else length
        out.append(FragmentBlock(runs=slice_runs(block.runs, start, end), style=block.style))
    return DocFragment(blocks=tuple(out), inline=len(out) == 1)


def fragment_char_count(fragment: DocFragment) -> int:
    """Text characters in a paragraph fragment, for sizing an external flavor."""
    return sum(u16_len(text_of_runs(block.runs)) for block in fragment.blocks)


def _paragraph_endpoints(
    doc: Document,
    from_pos: DocPosition,
    to_pos: DocPosition,
) -> tuple[DocPosition, DocPosition] | None:
    """The paragraph form of a range that may start or end on a non-paragraph.

    ``extract_fragment`` walks the paragraph list and cannot name an image, a
    table or a shape as an endpoint. The nearest paragraphs inside the range
    describe the text those external flavors can carry; the block payload keeps
    everything else.
    """
    start = container_of(doc, from_pos.block_id)
    end = container_of(doc, to_pos.block_id)
    if start is None or end is None:
        # Support copying text inside a single table cell, footnote, endnote, or shape textbox.
        paras = paragraphs_of(doc)
        idx_by_id = {p.id: i for i, p in enumerate(paras)}
        i0 = idx_by_id.get(from_pos.block_id)
        i1 = idx_by_id.get(to_pos.block_id)
        if i0 is None or i1 is None or i0 > i1:
            return None
        if i0 == i1 and from_pos.offset > to_pos.offset:
            return None
        return from_pos, to_pos
    if start.where != end.where or start.index > end.index:
        return None
    blocks = container_blocks(doc, start.where)
    span = blocks[start.index : end.index + 1]
    first_par = next((block for block in span if isinstance(block, Paragraph)), None)
    last_par = next(
        (block for block in reversed(span) if isinstance(block, Paragraph)), None
    )
    if first_par is None or last_par is None:
        return None
    frm = from_pos if blocks[start.index] is first_par else DocPosition(first_par.id, 0)
    to = (
        to_pos
        if blocks[end.index] is last_par
        else DocPosition(last_par.id, u16_len(text_of_runs(last_par.runs)))
    )
    if frm.block_id == to.block_id and frm.offset > to.offset:
        return None
    return frm, to


def clipboard_payload_for(
    doc: Document,
    from_pos: DocPosition,
    to_pos: DocPosition,
) -> ClipboardFlavors | None:
    """Build the copy payload for an ordered range.

    A block-aligned range travels as whole blocks, so tables, images, shapes and
    equations survive the paste instead of being flattened to paragraphs. The
    two external flavors are still built for other applications, but only while
    the selection is small enough to be worth it: a whole 64k-page document is
    half a gigabyte of HTML that no other application would accept anyway. The
    in-process token always carries the full content, so a very large copy
    pastes inside SolidWriting at full fidelity.
    """
    blocks = extract_block_fragment(doc, from_pos, to_pos)
    chars = block_fragment_char_count(blocks) if blocks is not None else 0
    fragment: DocFragment | None = None
    # The paragraph fallback is only built for a small selection: pasting a
    # huge range through it is slower than rebuilding the document.
    if blocks is None or chars <= EXTERNAL_FRAGMENT_MAX_CHARS:
        endpoints = _paragraph_endpoints(doc, from_pos, to_pos)
        if endpoints is not None:
            fragment = extract_fragment(paragraphs_of(doc), endpoints[0], endpoints[1])
    if blocks is not None:
        size = chars
    elif fragment is not None:
        size = fragment_char_count(fragment)
    else:
        return None
    # A run holding an inline image cannot be serialised to HTML yet, but the
    # block payload carries it, and the same application can paste it back.
    # Losing the foreign flavors is far better than refusing the copy: a
    # Select-All on a document with one pasted image would fail outright.
    html = ""
    if fragment is not None and size <= EXTERNAL_HTML_MAX_CHARS:
        try:
            html = fragment_to_html(fragment)
        except UnsupportedClipboardContent:
            html = ""
    text = (
        ""
        if fragment is None or size > EXTERNAL_TEXT_MAX_CHARS
        else fragment_to_plain_text(fragment)
    )
    return ClipboardFlavors(
        html=html,
        text=text,
        content=ClipboardContent(blocks=blocks, fragment=fragment),
    )


# ---------------------------------------------------------------------------
# Serialization (export)


def _escape_html(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _parse_number(value: float) -> str:
    """``Number`` → string (template-literal interpolation): ``16`` not ``16.0``."""
    if value == int(value) and abs(value) < 1e21:
        return str(int(value))
    return repr(value)


def _run_to_html(run: Run) -> str:
    s = run.style
    if s.inline_image is not None:
        raise UnsupportedClipboardContent("Inline images cannot yet be copied to the clipboard.")
    styles = [
        f"font-family:{s.font_family}",
        f"font-size:{_parse_number(s.font_size_px)}px",
        f"color:{s.color}",
    ]
    if s.bold:
        styles.append("font-weight:700")
    if s.italic:
        styles.append("font-style:italic")
    if s.highlight_color:
        styles.append(f"background-color:{s.highlight_color}")
    if s.vertical_align:
        styles.append(f"vertical-align:{s.vertical_align}")
    deco: list[str] = []
    if s.underline:
        deco.append("underline")
    if s.strikethrough:
        deco.append("line-through")
    if deco:
        styles.append(f"text-decoration:{' '.join(deco)}")
    # Soft line breaks ("\v") become <br> inside the span.
    inner = "<br>".join(_escape_html(part) for part in run.text.split("\v"))
    span = f'<span style="{";".join(styles)}">{inner}</span>'
    if s.link:
        return f'<a href="{_escape_html(s.link)}">{span}</a>'
    return span


def fragment_to_html(fragment: DocFragment) -> str:
    paras = []
    for b in fragment.blocks:
        styles = f"text-align:{b.style.align};line-height:{_parse_number(b.style.line_height)}"
        paras.append(f'<p style="{styles}">{"".join(_run_to_html(r) for r in b.runs)}</p>')
    return "".join(paras)


def fragment_to_plain_text(fragment: DocFragment) -> str:
    return "\n".join(
        text_of_runs(b.runs).replace("\v", "\n") for b in fragment.blocks
    )


# --- rectangular table-cell selection --------------------------------------
# A whole-cell / multi-cell copy serializes to an HTML <table> (so paste into
# external word processors and spreadsheets keep the grid) plus tab-separated plain text
# (rows on their own line - the de-facto format spreadsheets parse into cells).


def _cell_paras(blocks: tuple[Block, ...]) -> tuple[FragmentBlock, ...]:
    return tuple(
        FragmentBlock(runs=b.runs, style=b.style)
        for b in blocks
        if b.kind == "paragraph"
    )


def _cell_to_html(blocks: tuple[Block, ...]) -> str:
    try:
        return fragment_to_html(DocFragment(blocks=_cell_paras(blocks), inline=False))
    except UnsupportedClipboardContent:
        return f"<p>{_escape_html(_cell_to_plain_text(blocks))}</p>"


def _cell_to_plain_text(blocks: tuple[Block, ...]) -> str:
    """
    Multiple paragraphs in one cell collapse to spaces so each table row stays a
    single tab-delimited line (keeps columns aligned when pasted into a design).
    """
    return (
        " ".join(text_of_runs(b.runs).replace("\v", " ") for b in _cell_paras(blocks))
        .strip()
    )


def table_rect_to_clipboard(table: TableBlock, rect: GridRect) -> ClipboardFlavors:
    """
    Serialize a (possibly merged-cell-spanning) grid rectangle of a table to the
    text/html + text/plain clipboard flavors. ``rect`` is the raw anchor/focus
    rectangle; it is normalized to whole merged cells here.
    """
    grid = build_table_grid(table)
    r = normalize_rect(grid, rect)
    trs: list[str] = []
    lines: list[str] = []
    for ri in range(r.r0, r.r1 + 1):
        tds: list[str] = []
        cells: list[str] = []
        for ci in range(r.c0, r.c1 + 1):
            s: GridSlot | None = grid.slots[ri][ci]
            # Emit each cell once, at its grid origin; continuation slots of a
            # colSpan/rowSpan cell contribute nothing (HTML) / an empty column (text).
            at_origin = s is not None and s.origin_row == ri and s.origin_col == ci
            if at_origin:
                assert s is not None  # at_origin implies a slot
                cspan = f' colspan="{s.col_span}"' if s.col_span > 1 else ""
                rspan = f' rowspan="{s.row_span}"' if s.row_span > 1 else ""
                tds.append(f"<td{cspan}{rspan}>{_cell_to_html(s.cell.blocks)}</td>")
                cells.append(_cell_to_plain_text(s.cell.blocks))
            elif s is None:
                tds.append("<td></td>")  # ragged hole
                cells.append("")
            else:
                cells.append("")  # continuation slot: blank column keeps tab alignment
        trs.append(f"<tr>{''.join(tds)}</tr>")
        lines.append("\t".join(cells))
    return ClipboardFlavors(html=f"<table>{''.join(trs)}</table>", text="\n".join(lines))


# ---------------------------------------------------------------------------
# Parsing (import) - whitelist mapping, everything else degrades to plain text

_BLOCK_TAGS: Final[frozenset[str]] = frozenset(
    {"P", "DIV", "H1", "H2", "H3", "H4", "H5", "H6", "LI", "BLOCKQUOTE", "TR", "PRE"}
)

# Elements the HTML tokenizer treats as void (never pushed on the open stack).
_VOID_TAGS: Final[frozenset[str]] = frozenset(
    {
        "AREA", "BASE", "BR", "COL", "EMBED", "HR", "IMG", "INPUT", "LINK",
        "META", "PARAM", "SOURCE", "TRACK", "WBR",
    }
)

# The HTML parser's auto-close rule: starting one of these closes a still-open <p>.
_CLOSES_P: Final[frozenset[str]] = frozenset(_BLOCK_TAGS)


def _parse_number_value(s: str) -> float:
    """Parse numeric text: empty text is 0, non-numeric text is NaN."""
    t = s.strip()
    if t == "":
        return 0.0
    try:
        return float(t)
    except ValueError:
        return float("nan")


def _parse_style_attr(raw: str | None) -> dict[str, str]:
    """An element's ``style`` attribute → lowercase property → value."""
    out: dict[str, str] = {}
    if not raw:
        return out
    for decl in raw.split(";"):
        if ":" not in decl:
            continue
        name, _, value = decl.partition(":")
        out[name.strip().lower()] = value.strip()
    return out


@dataclass(slots=True)
class _El:
    """A parsed element node (tag + attrs + children); text is ``_Text``."""

    tag: str
    attrs: dict[str, str]
    style: dict[str, str]
    children: list[_El | tuple[str]]


def _parse_inline_style(el: _El, base: CharStyle) -> CharStyle:
    out = base
    tag = el.tag
    if tag in ("B", "STRONG"):
        out = replace(out, bold=True)
    if tag in ("I", "EM"):
        out = replace(out, italic=True)
    if tag == "U":
        out = replace(out, underline=True)
    if tag in ("S", "STRIKE", "DEL"):
        out = replace(out, strikethrough=True)
    if tag == "CODE":
        out = replace(out, font_family="Consolas, monospace")
    if tag == "A":
        href = el.attrs.get("href")
        if href:
            out = replace(out, link=href)
    if tag == "SUP":
        out = replace(out, vertical_align="super")
    if tag == "SUB":
        out = replace(out, vertical_align="sub")
    if tag == "MARK":
        out = replace(out, highlight_color="#ffeb3b")
    st = el.style
    bg = st.get("background-color", "") or st.get("backgroundcolor", "")
    if bg and bg != "transparent":
        out = replace(out, highlight_color=bg)
    weight = st.get("font-weight", "") or st.get("fontweight", "")
    weight_num = _parse_number_value(weight)
    if weight == "bold" or (isfinite(weight_num) and weight_num >= 600):
        out = replace(out, bold=True)
    if weight == "normal" or (
        weight and isfinite(weight_num) and weight_num < 600 and weight_num > 0
    ):
        out = replace(out, bold=False)
    if (st.get("font-style") or st.get("fontstyle")) == "italic":
        out = replace(out, italic=True)
    deco = st.get("text-decoration", "") or st.get("textdecoration", "")
    deco_line = st.get("text-decoration-line", "") or st.get("textdecorationline", "")
    if "underline" in deco or "underline" in deco_line:
        out = replace(out, underline=True)
    if "line-through" in deco or "line-through" in deco_line:
        out = replace(out, strikethrough=True)
    if st.get("color"):
        out = replace(out, color=st["color"])
    fam = st.get("font-family") or st.get("fontfamily")
    if fam:
        out = replace(out, font_family=fam)
    font_size = (st.get("font-size", "") or st.get("fontsize", "")).strip().lower()
    size = float("nan")
    try:
        if font_size.endswith("px"):
            size = float(font_size[:-2])
        elif font_size.endswith("pt"):
            size = float(font_size[:-2]) * (96.0 / 72.0)
        elif font_size.endswith("em") or font_size.endswith("rem"):
            unit = 3 if font_size.endswith("rem") else 2
            size = float(font_size[:-unit]) * 16.0
    except ValueError:
        size = float("nan")
    if isfinite(size):
        out = replace(out, font_size_px=min(96.0, max(6.0, size)))
    if len(tag) == 2 and tag[0] == "H" and tag[1] in "123456":
        out = replace(out, bold=True, font_size_px=float((32, 26, 22, 19, 17, 16)[int(tag[1]) - 1]))
    return out


class _TreeBuilder(HTMLParser):

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _El(tag="body", attrs={}, style={}, children=[])
        self.stack: list[_El] = [self.root]
        self._skipping_head = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        upper = tag.upper()
        if upper == "HTML":
            return
        if upper == "HEAD":
            self._skipping_head = True
            return
        if self._skipping_head:
            return
        if upper == "BODY":
            return
        if upper in _VOID_TAGS:
            # Void elements: attach as an empty element child (walk maps BR to "\v").
            self.stack[-1].children.append(
                _El(
                    tag=upper,
                    attrs={k: ("" if v is None else v) for k, v in attrs},
                    style={},
                    children=[],
                )
            )
            return
        # The parser's auto-close rule: any block start closes a still-open <p>.
        if upper in _CLOSES_P and self.stack[-1].tag == "P":
            self.stack.pop()
        elif upper == "LI" and self.stack[-1].tag == "LI":
            self.stack.pop()
        elif upper in ("TR", "TD", "TH") and self.stack[-1].tag in ("TR", "TD", "TH"):
            self.stack.pop()
        style_raw = dict(attrs).get("style")
        node = _El(
            tag=upper,
            attrs={k: (v if v is not None else "") for k, v in attrs},
            style=_parse_style_attr(style_raw),
            children=[],
        )
        self.stack[-1].children.append(node)
        self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        upper = tag.upper()
        if upper in ("HTML", "BODY"):
            return
        if upper == "HEAD":
            self._skipping_head = False
            return
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == upper:
                del self.stack[i:]
                return
        # End tag with no matching open element: ignore it as tolerant parsers do.

    def handle_data(self, data: str) -> None:
        if self._skipping_head:
            return
        if data:
            self.stack[-1].children.append((data,))

    def handle_comment(self, data: str) -> None:
        # ``walk`` skips non-element, non-text nodes (comments included).
        return


def html_to_fragment(html: str) -> DocFragment | None:
    builder = _TreeBuilder()
    builder.feed(html)
    builder.close()
    blocks: list[FragmentBlock] = []
    current: list[Run] = []
    current_align: Literal["left", "center", "right", "justify"] = "left"

    def flush(list_prop: Any = None) -> None:
        nonlocal current, current_align
        if len(current) == 0:
            return
        para_style = replace(_DEFAULT_PARA, align=current_align)
        if list_prop is not None:
            para_style = replace(para_style, list=list_prop)
        blocks.append(
            FragmentBlock(
                runs=normalize_runs(current, _DEFAULT_CHAR),
                style=para_style,
            )
        )
        current = []
        current_align = "left"

    list_stack: list[Literal["bullet", "ordered"]] = []

    def walk(node: _El | tuple[str], style: CharStyle) -> None:
        nonlocal current, current_align
        if isinstance(node, tuple):
            text = re.sub(r"\s+", " ", node[0])
            if len(text) > 0 and text != " ":
                current.append(Run(text=text, style=style))
            elif text == " " and len(current) > 0:
                current.append(Run(text=text, style=style))
            return
        if node.tag == "BR":
            # <br> = soft line break within the paragraph (matches our "\v" export).
            current.append(Run(text="\v", style=style))
            return
        if node.tag in ("STYLE", "SCRIPT", "HEAD"):
            return
        if node.tag in ("UL", "OL"):
            flush()
            list_stack.append("ordered" if node.tag == "OL" else "bullet")
            for child in node.children:
                walk(child, style)
            flush()
            list_stack.pop()
            return
        if node.tag in ("TD", "TH"):
            # Separate adjacent table cells with a tab so Excel/HTML tables never glue "AB".
            if current and not current[-1].text.endswith("\t"):
                current.append(Run(text="\t", style=style))
            child_style = _parse_inline_style(node, style)
            for child in node.children:
                walk(child, child_style)
            return
        is_block = node.tag in _BLOCK_TAGS
        li_prop: Any = None
        if node.tag == "LI" and list_stack:
            from solidwriting.model.document import ParaListRef
            from solidwriting.model.lists import DEFAULT_BULLET_LIST_ID, DEFAULT_NUMBER_LIST_ID

            lid = DEFAULT_NUMBER_LIST_ID if list_stack[-1] == "ordered" else DEFAULT_BULLET_LIST_ID
            li_prop = ParaListRef(list_id=lid, level=min(8, max(0, len(list_stack) - 1)))
        if is_block:
            flush()
            ta = node.style.get("text-align", "") or node.style.get("textalign", "")
            if ta in ("center", "right", "justify"):
                current_align = cast(
                    Literal["left", "center", "right", "justify"], ta
                )
        child_style = _parse_inline_style(node, style)
        for child in node.children:
            walk(child, child_style)
        if is_block:
            flush(li_prop)

    walk(builder.root, _DEFAULT_CHAR)
    flush()
    if len(blocks) == 0:
        return None
    return DocFragment(blocks=tuple(blocks), inline=len(blocks) == 1)


def text_to_fragment(text: str) -> DocFragment:
    """Plain text → fragment: one block per line (CRLF/CR normalized to LF).

    A single line is ``inline`` (no paragraph break); multiple lines are a
    multi-block fragment that the bulk paste path splices in one op.
    """
    lines = re.sub(r"\r\n?", "\n", text).split("\n")
    blocks = tuple(
        FragmentBlock(
            runs=((Run(text=line, style=_DEFAULT_CHAR),) if line else ()),
            style=_DEFAULT_PARA,
        )
        for line in lines
    )
    return DocFragment(blocks=blocks, inline=len(blocks) == 1)
