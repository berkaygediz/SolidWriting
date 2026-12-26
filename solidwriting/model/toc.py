# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Pure and layout-free, so import, export, and the backend route all share it. The OOXML
``TOC`` field instruction (e.g. `` TOC \\o "1-3" \\h \\z \\u ``) governs WHICH paragraphs
become entries and some behaviors; the visual leader/right-tab live in the TOC paragraph
styles, not the instruction (see:class:`TocOptions`)."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, fields, replace
from typing import Any, Final, Literal, cast

from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.model.defaults import DEFAULT_CHAR_STYLE
from solidwriting.model.document import (
    Block,
    CharStyle,
    Document,
    Paragraph,
    ParaStyle,
    Run,
    ShapeBlock,
    TableBlock,
    TabStop,
    TocEntry,
)
from solidwriting.model.ids import fresh_id
from solidwriting.model.missing import MISSING, MissingType, is_missing
from solidwriting.model.numbering import number_paragraphs
from solidwriting.model.ops import delete_in_runs, insert_text_in_runs, slice_runs
from solidwriting.model.text import body_paragraphs, style_at_runs, text_of_runs

__all__ = [
    "LevelRange",
    "MarkTocResult",
    "TocEntryStyles",
    "TocGeneration",
    "TocHeading",
    "TocLevelStyle",
    "TocOptions",
    "TocRefreshResult",
    "TocStyleInherit",
    "TocSwitches",
    "TocTitleSpec",
    "TocTitleStyles",
    "build_toc_instruction",
    "build_toc_paragraphs",
    "detect_toc_headings",
    "escape_toc_quoted",
    "generate_toc_into_doc",
    "in_range",
    "mark_imported_toc_entries",
    "parse_toc_instruction",
    "refresh_toc_entries",
    "toc_entry_blocks",
    "toc_entry_paragraphs",
    "toc_entry_style",
    "toc_entry_target_ids",
    "toc_heading_level",
    "toc_options_from_existing",
    "toc_page_number_match",
    "toc_title_style",
]


@dataclass(frozen=True, slots=True)
class LevelRange:

    # field name `from` (a Python keyword) → `from_`.
    from_: int
    to: int


@dataclass(frozen=True, slots=True)
class TocSwitches:
    """
    See ECMA-376 §17.16.5.68.
    """

    # \o "1-3" - include built-in heading levels in this (inclusive) range.
    outline_range: LevelRange | None = None
    # \u - also include paragraphs with a directly-applied outline level.
    use_outline_levels: bool = False
    # \t "StyleName,level,…" - custom paragraph styles mapped to TOC levels.
    custom_styles: dict[str, int] | None = None
    # \h - emit each entry as a hyperlink to its heading.
    hyperlinks: bool = False
    # \n "1-3" - omit page numbers for levels in this (inclusive) range.
    hide_page_number_range: LevelRange | None = None
    # \p "sep" - text between the entry label and the page number (default tab).
    separator: str | None = None
    # \z - hide tab/leader/page numbers in Web layout view (display-only).
    hide_in_web: bool = False

    def __post_init__(self) -> None:
        if self.custom_styles is not None:
            object.__setattr__(self, "custom_styles", dict(self.custom_styles))


def _range_of(s: str | None) -> LevelRange | None:
    if not s:
        return None
    m = re.fullmatch(r"(\d+)\s*-\s*(\d+)", s)
    if m is not None:
        return LevelRange(from_=int(m.group(1)), to=int(m.group(2)))
    if re.fullmatch(r"\d+", s):
        n = int(s)
        return LevelRange(from_=n, to=n)
    return None


def parse_toc_instruction(instr: str) -> TocSwitches:
    o_m = re.search(r'\\o\s+"([^"]+)"', instr)
    n_m = re.search(r'\\n\s+"?([0-9-]+)"?', instr)
    p_m = re.search(r'\\p\s+"([^"]*)"', instr)
    t_m = re.search(r'\\t\s+"([^"]+)"', instr)

    custom: dict[str, int] | None = None
    if t_m is not None:
        pairs = t_m.group(1).split(",")
        found: dict[str, int] = {}
        for i in range(0, len(pairs) - 1, 2):
            key = pairs[i].strip()
            try:
                lvl = int(pairs[i + 1].strip())
            except ValueError:
                continue  # Non-numeric levels are skipped.
            if key and lvl >= 1:
                found[key] = lvl
        if found:
            custom = found

    return TocSwitches(
        outline_range=_range_of(o_m.group(1) if o_m else None),
        use_outline_levels=bool(re.search(r"\\u\b", instr)),
        custom_styles=custom,
        hyperlinks=bool(re.search(r"\\h\b", instr)),
        hide_page_number_range=_range_of(n_m.group(1) if n_m else None),
        separator=p_m.group(1) if p_m else None,
        hide_in_web=bool(re.search(r"\\z\b", instr)),
    )


def escape_toc_quoted(value: str) -> str:
    """Escape backslashes and double quotes inside a quoted TOC switch."""
    return value.replace("\\", "\\\\").replace('"', '\\"')


def build_toc_instruction(sw: TocSwitches) -> str:
    parts = ["TOC"]
    if sw.outline_range is not None:
        parts.append(f'\\o "{sw.outline_range.from_}-{sw.outline_range.to}"')
    if sw.use_outline_levels:
        parts.append("\\u")
    if sw.custom_styles:
        t = ",".join(
            f"{escape_toc_quoted(name)},{lvl}"
            for name, lvl in sw.custom_styles.items()
        )
        parts.append(f'\\t "{t}"')
    if sw.hyperlinks:
        parts.append("\\h")
    if sw.hide_page_number_range is not None:
        r = sw.hide_page_number_range
        parts.append(f'\\n "{r.from_}-{r.to}"')
    if sw.separator is not None:
        parts.append(f'\\p "{escape_toc_quoted(sw.separator)}"')
    if sw.hide_in_web:
        parts.append("\\z")
    return f" {' '.join(parts)} "


def in_range(r: LevelRange | None, level: int) -> bool:
    return r is not None and r.from_ <= level <= r.to


# ---------------------------------------------------------------------------
# Heading detection (shared by the editor's TOC generation and the headless
# route) - robust to opaque style ids: tries the effective outline level, then
# the resolved style NAME ("Heading 1"), then a `named_style` like "heading1",
# then \t custom-style mappings.

_HEADING_NAME_RE: Final = re.compile(r"(?:^|\s)heading\s*\d", re.IGNORECASE)
_HEADING_EXACT_RE: Final = re.compile(r"^heading\s*(\d+)$", re.IGNORECASE)
_HEADING_LEVEL_RE: Final = re.compile(r"(?:^|\s)heading\s*(\d+)", re.IGNORECASE)


def _style_name_of(doc: Document, style_id: str | None) -> str | None:
    if not style_id or doc.stylesheet is None:
        return None
    by_id = {s.id: s for s in doc.stylesheet.styles}
    cur = by_id.get(style_id)
    seen: set[str] = set()
    while cur is not None and cur.id not in seen:
        if cur.name and _HEADING_NAME_RE.search(cur.name):
            return cur.name
        seen.add(cur.id)
        cur = by_id.get(cur.based_on) if cur.based_on else None
    found = by_id.get(style_id)
    return found.name if found is not None else None


def toc_heading_level(p: Paragraph, doc: Document, sw: TocSwitches | None = None) -> int | None:
    named = p.style.named_style
    # \t custom styles (match by opaque id or by friendly name).
    if sw is not None and sw.custom_styles and named:
        lv = sw.custom_styles.get(named)
        if lv is None:
            lv = sw.custom_styles.get(_style_name_of(doc, named) or "")
        if lv:
            return lv
    if p.style.outline_level is not None:
        return p.style.outline_level + 1
    if named:
        direct = _HEADING_EXACT_RE.match(named)
        if direct:
            return int(direct.group(1))
        m = _HEADING_LEVEL_RE.search(_style_name_of(doc, named) or "")
        if m:
            return int(m.group(1))
    return None


@dataclass(frozen=True, slots=True)
class TocHeading:

    block: Paragraph
    level: int


def detect_toc_headings(
    doc: Document,
    sw: TocSwitches | None = None,
    max_level: int = 3,
) -> tuple[TocHeading, ...]:
    cap = max_level
    if sw is not None and sw.outline_range is not None:
        cap = min(max_level, sw.outline_range.to)
    out: list[TocHeading] = []
    for p in body_paragraphs(doc):
        level = toc_heading_level(p, doc, sw)
        if level is None or level < 1 or level > cap:
            continue
        if sw is not None and sw.outline_range is not None:
            if level < sw.outline_range.from_ or level > sw.outline_range.to:
                continue
        out.append(TocHeading(block=p, level=level))
    return tuple(out)


# ---------------------------------------------------------------------------
# Imported-TOC unification: an imported TOC field flattens to plain paragraphs
# (label + "#anchor" hyperlink + cached "\t<number>" text). To round-trip it as
# a LIVE field on export, mark those paragraphs as tocEntry and STRIP the cached
# number text - so the number becomes layout-driven (paint decoration), exactly
# like an editor-created TOC, and export wraps it in a real TOC/PAGEREF field.


def _round_half_up(x: float) -> int:
    """Round half toward +Infinity (Python's round is banker's)."""
    return math.floor(x + 0.5)


def _fields_of(obj: Any) -> dict[str, Any]:
    return {f.name: getattr(obj, f.name) for f in fields(obj)}


_TOC_BASE_CHAR: Final[CharStyle] = replace(DEFAULT_CHAR_STYLE, font_size_px=13.0)
_TOC_INDENT_STEP_PX: Final[float] = 20.0
_TOC_LEVELS: Final[int] = 3
# OOXML's TOC field separates a numbered entry's number from its title with a
# left tab at w:pos="960" (48pt) - 64px on the 96dpi canvas we lay out in.
_TOC_NUMBER_TAB_PX: Final[float] = 64.0


@dataclass(frozen=True, slots=True)
class MarkTocResult:

    doc: Document
    count: int


def mark_imported_toc_entries(doc: Document, indent_step_px: float = 20.0) -> MarkTocResult:
    """
    Mark a document's imported TOC entries as tocEntry and strip their cached
    page numbers. Gated by the caller (only when a TOC field exists). An entry
    is a body paragraph with a "#anchor" link resolving to a bookmarked block
    plus a trailing "\\t<number>"; level is inferred from its left indent.
    """
    if not doc.bookmarks:
        return MarkTocResult(doc=doc, count=0)
    content_width_px = (
        doc.section.page_width_px - doc.section.margin_px.left - doc.section.margin_px.right
    )
    count = 0
    blocks: list[Block] = list(doc.blocks)
    for i, b in enumerate(doc.blocks):
        if not isinstance(b, Paragraph) or b.style.toc_entry is not None:
            continue
        anchor: str | None = None
        for r in b.runs:
            link = r.style.link
            if link is not None and link.startswith("#"):
                anchor = link[1:]
                break
        if not anchor:
            continue
        bookmark = doc.bookmarks.get(anchor)
        if bookmark is None:
            continue
        target_id = bookmark.start.block_id
        if not target_id:
            continue
        full = text_of_runs(b.runs)
        m = _toc_trailing_pattern(
            doc.toc_instruction
        ).search(full)  # trailing separator + page number
        if m is None:
            continue
        # Drop the separator + cached page number.
        new_runs = slice_runs(b.runs, 0, u16_len(full[: m.start()]))
        if len(new_runs) == 0:
            new_runs = (Run(text="", style=replace(_TOC_BASE_CHAR)),)
        level = min(9, max(1, _round_half_up((b.style.indent_left_px or 0) / indent_step_px) + 1))
        style = replace(b.style, toc_entry=TocEntry(target_id=target_id, level=level))
        # Right-aligned dot leader so the painted/exported number aligns (if none set).
        if not b.style.tab_stops and content_width_px > 0:
            style = replace(
                style,
                tab_stops=(TabStop(pos_px=content_width_px, align="right", leader="dot"),),
            )
        blocks[i] = replace(b, runs=new_runs, style=style, revision=b.revision + 1)
        count += 1
    if count == 0:
        return MarkTocResult(doc=doc, count=0)
    return MarkTocResult(doc=replace(doc, blocks=tuple(blocks)), count=count)


# ---------------------------------------------------------------------------
# Generation options - everything that would be hardcoded in
# build_toc_paragraphs, exposed so the editor AND the backend route can pass it.


@dataclass(frozen=True, slots=True)
class TocLevelStyle:

    # Partial<CharStyle> delta keyed by snake_case field names.
    char: dict[str, Any] | None = None
    # Partial<ParaStyle> delta keyed by snake_case field names.
    para: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.char is not None:
            object.__setattr__(self, "char", dict(self.char))
        if self.para is not None:
            object.__setattr__(self, "para", dict(self.para))


@dataclass(frozen=True, slots=True)
class TocTitleSpec:

    text: str | None = None
    # Partial<CharStyle> delta keyed by snake_case field names.
    char: dict[str, Any] | None = None
    # Partial<ParaStyle> delta keyed by snake_case field names.
    para: dict[str, Any] | None = None
    named_style: str | None = None

    def __post_init__(self) -> None:
        if self.char is not None:
            object.__setattr__(self, "char", dict(self.char))
        if self.para is not None:
            object.__setattr__(self, "para", dict(self.para))


@dataclass(frozen=True, slots=True)
class TocStyleInherit:
    """
    The document's own TOC styling, taken from its TOC field paragraph (its
    pStyle, e.g. "TOC 1", resolved on import).
    """

    char: CharStyle | None = None
    para: ParaStyle | None = None


@dataclass(frozen=True, slots=True)
class TocEntryStyles:

    char: CharStyle
    para: ParaStyle


@dataclass(frozen=True, slots=True)
class TocTitleStyles:

    text: str
    char: CharStyle
    para: ParaStyle


@dataclass(frozen=True, slots=True)
class TocOptions:

    # TOC title paragraph; MISSING/None to skip a title
    # MISSING = "no opinion, decide from context", None = "explicitly no title".
    title: TocTitleSpec | None | MissingType = MISSING
    # Base char style applied to every entry before per-level overrides (partial).
    base_char: dict[str, Any] | None = None
    # Per-level (1-based) style overrides.
    levels: dict[int, TocLevelStyle] | None = None
    # Deepest heading level to include (default 3).
    max_level: int | None = None
    # Per-level left indent step in px (default 20).
    indent_step_px: float | None = None
    # Dot-leader between label and page number (default "dot").
    leader: Literal["dot", "dash", "underscore", "none"] | None = None
    # Show page numbers (default true).
    include_page_numbers: bool | None = None
    # Emit entries as hyperlinks (default true).
    hyperlink: bool | None = None

    def __post_init__(self) -> None:
        if self.base_char is not None:
            object.__setattr__(self, "base_char", dict(self.base_char))
        if self.levels is not None:
            object.__setattr__(self, "levels", dict(self.levels))


def toc_entry_style(
    opts: TocOptions,
    level: int,
    content_width_px: float,
    inherit: TocStyleInherit | None = None,
) -> TocEntryStyles:
    """
    Precedence: built-in defaults < the document's own TOC style (`inherit`)
    < caller `TocOptions`. When `inherit` is given we DON'T impose the built-in
    level-1 bold / size bumps - we respect the document's look.
    """
    indent_step = _TOC_INDENT_STEP_PX if opts.indent_step_px is None else opts.indent_step_px
    leader = "dot" if opts.leader is None else opts.leader
    lvl = opts.levels.get(level) if opts.levels else None
    lvl_char = lvl.char if lvl is not None else None
    lvl_para = lvl.para if lvl is not None else None

    # Shared paragraph base for every entry, before indent + per-level overrides.
    para_base = ParaStyle(
        align="left",
        line_height=1.5,
        space_before_px=0.0,
        space_after_px=2.0,
        indent_first_line_px=0.0,
        indent_left_px=0.0,
    )

    if inherit is not None and (inherit.char is not None or inherit.para is not None):
        # Merge the base character style, the inherited one, the options and the level.
        char = _TOC_BASE_CHAR
        if inherit.char is not None:
            char = replace(char, **_fields_of(inherit.char))
        if opts.base_char:
            char = replace(char, **opts.base_char)
        if lvl_char:
            char = replace(char, **lvl_char)
        # para = { ...paraBase, ...inherit.para, indentLeftPx, ...levels[lvl].para }
        para = para_base
        if inherit.para is not None:
            para = replace(para, **_fields_of(inherit.para))
            base_indent = inherit.para.indent_left_px or 0
        else:
            base_indent = 0
        para = replace(para, indent_left_px=base_indent + (level - 1) * indent_step)
        if lvl_para:
            para = replace(para, **lvl_para)
    else:
        # Merge the base style, the options, the heading size and the level override.
        # order), so they beat it; only levels[level].char beats them.
        char = replace(_TOC_BASE_CHAR, **(opts.base_char or {}))
        char = replace(
            char,
            font_size_px=14.0 if level == 1 else 13.0,
            bold=level == 1,
        )
        if lvl_char:
            char = replace(char, **lvl_char)
        # para = { ...paraBase, indentLeftPx, ...levels[lvl].para }
        para = replace(para_base, indent_left_px=(level - 1) * indent_step)
        if lvl_para:
            para = replace(para, **lvl_para)

    if leader != "none" and content_width_px > 0:
        stops: tuple[TabStop, ...] = (
            TabStop(pos_px=content_width_px, align="right", leader=leader),
        )
        if content_width_px > _TOC_NUMBER_TAB_PX:
            # OOXML separates a numbered entry's number from its title with a LEFT
            # tab (w:pos="960" = 48pt = 64px at 96dpi), ahead of the right
            # dot-leader tab that carries the page number.
            stops = (
                TabStop(pos_px=_TOC_NUMBER_TAB_PX, align="left", leader="none"),
                *stops,
            )
        para = replace(para, tab_stops=stops)
    else:
        # leader:"none" (or a zero-width box) overrides any inherited leader tab.
        para = replace(para, tab_stops=None)
    return TocEntryStyles(char=char, para=para)


def toc_title_style(opts: TocOptions) -> TocTitleStyles | None:
    raw = opts.title
    if isinstance(raw, MissingType):
        t = TocTitleSpec()  # absent title options fall back to defaults
    elif raw is None:
        return None  # explicit None disables titles
    else:
        t = raw
    # Merge the base character style, the document overrides and the title overrides.
    char = replace(_TOC_BASE_CHAR, **(opts.base_char or {}))
    char = replace(char, font_size_px=20.0, bold=True)
    if t.char:
        char = replace(char, **t.char)
    para = ParaStyle(
        align="left",
        line_height=1.4,
        space_before_px=8.0,
        space_after_px=12.0,
        indent_first_line_px=0.0,
        indent_left_px=0.0,
        named_style="tocTitle" if t.named_style is None else t.named_style,
    )
    if t.para:
        para = replace(para, **t.para)
    return TocTitleStyles(
        text="Table of Contents" if t.text is None else t.text,
        char=char,
        para=para,
    )


# ---------------------------------------------------------------------------
# TOC generation - entries are REAL paragraphs tagged with `tocEntry` (so they
# lay out, paint, hit-test, and export as a live field for free). Page numbers
# are paint-only: the layout engine resolves each entry's number per relayout,
# so they never go stale. Shared by the editor (insert_toc_cmd) and the headless
# PDF/DOCX render path.


def build_toc_paragraphs(doc: Document, opts: TocOptions | None = None) -> tuple[Paragraph, ...]:
    """
    Mutates nothing (apart from minting fresh block ids).
    """
    options = opts if opts is not None else TocOptions()
    # Honor the document's own TOC field switches (\o level range, \t custom styles, …).
    sw = parse_toc_instruction(doc.toc_instruction) if doc.toc_instruction else None
    if options.max_level is not None:
        max_level = options.max_level
    elif sw is not None and sw.outline_range is not None:
        max_level = sw.outline_range.to
    else:
        max_level = _TOC_LEVELS
    content_width_px = (
        doc.section.page_width_px - doc.section.margin_px.left - doc.section.margin_px.right
    )

    # Inherit the document's own TOC styling from the TOC field's paragraph.
    anchor: Paragraph | None = None
    if doc.toc_anchor_block_id is not None:
        for b in doc.blocks:
            if isinstance(b, Paragraph) and b.id == doc.toc_anchor_block_id:
                anchor = b
                break
    inherit: TocStyleInherit | None = None
    if anchor is not None:
        inherit = TocStyleInherit(
            char=anchor.runs[0].style if anchor.runs else None,
            para=anchor.style,
        )

    out: list[Paragraph] = []

    # Title: an explicit opts.title wins; otherwise add the default title only when
    # we're NOT filling an existing TOC field.
    if not is_missing(options.title):
        want_title = options.title is not None
    else:
        want_title = anchor is None
    if want_title:
        title = toc_title_style(options)
        if title is not None:
            out.append(
                Paragraph(
                    id=fresh_id(),
                    revision=0,
                    runs=(Run(text=title.text, style=title.char),),
                    style=title.para,
                )
            )

    # OOXML reprints a heading's list number in the TOC as its own run, then a
    # tab, then the title. Take the label from the same document-order numbering
    # pass the layout engine paints list markers with, so a regenerated entry
    # keeps the number the field already had.
    numbered = number_paragraphs(doc.blocks, doc.lists or {})
    for heading in detect_toc_headings(doc, sw, max_level):
        text = text_of_runs(heading.block.runs).replace("\v", " ").strip()
        if not text:
            continue
        styles = toc_entry_style(options, heading.level, content_width_px, inherit)
        marker = numbered.get(heading.block.id)
        runs: tuple[Run, ...]
        if marker is not None:
            runs = (
                Run(text=marker.text, style=styles.char),
                Run(text="\t", style=styles.char),
                Run(text=text, style=styles.char),
            )
        else:
            runs = (Run(text=text, style=styles.char),)
        out.append(
            Paragraph(
                id=fresh_id(),
                revision=0,
                runs=runs,
                style=replace(
                    styles.para,
                    toc_entry=TocEntry(target_id=heading.block.id, level=heading.level),
                ),
            )
        )
    return tuple(out)


@dataclass(frozen=True, slots=True)
class TocGeneration:

    doc: Document
    generated: int
    headings: int


def generate_toc_into_doc(doc: Document, opts: TocOptions | None = None) -> TocGeneration:
    """
    Page numbers stay paint-only - the layout engine resolves them on render.
    Returns a NEW document (input not mutated). If the TOC field ALREADY has
    entries (imported and marked as ``tocEntry``), they are PRESERVED untouched.
    """
    # Already populated (e.g. a OOXML/C#-rendered TOC) → keep it as-is.
    if any(isinstance(b, Paragraph) and b.style.toc_entry for b in doc.blocks):
        return TocGeneration(doc=doc, generated=0, headings=0)
    if doc.toc_anchor_block_id is None:
        return TocGeneration(doc=doc, generated=0, headings=0)
    at = -1
    for i, b in enumerate(doc.blocks):
        if b.id == doc.toc_anchor_block_id:
            at = i
            break
    if at < 0:
        return TocGeneration(doc=doc, generated=0, headings=0)

    fresh = build_toc_paragraphs(doc, opts)
    headings = sum(1 for p in fresh if p.style.toc_entry is not None)
    if headings == 0:
        return TocGeneration(doc=doc, generated=0, headings=0)

    blocks = (*doc.blocks[:at], *fresh, *doc.blocks[at + 1 :])  # splice(at, 1, ...fresh)
    return TocGeneration(
        doc=replace(doc, blocks=blocks),
        generated=headings,
        headings=headings,
    )


# ---------------------------------------------------------------------------
# TOC refresh: label/page recalculation and structural updates for open/export.

_TRAILING_PAGE_DEFAULT: Final = re.compile(r"\t([0-9]+)(\s*)\Z")


def _toc_trailing_pattern(instruction: str | None) -> re.Pattern[str]:
    separator: str | None = None
    if instruction:
        separator = parse_toc_instruction(instruction).separator
    if not separator or separator == "\t":
        return _TRAILING_PAGE_DEFAULT
    return re.compile(r"(?:\t|" + re.escape(separator) + r")([0-9]+)(\s*)\Z")


def toc_page_number_match(doc: Document, text: str) -> re.Match[str] | None:
    """Match a cached page number at the end of a TOC entry's flat text."""
    return _toc_trailing_pattern(doc.toc_instruction).search(text)


def _toc_link_anchor(paragraph: Paragraph) -> str | None:
    for run in paragraph.runs:
        link = run.style.link
        if link is not None and link.startswith("#"):
            return link[1:]
    return None


def toc_entry_paragraphs(doc: Document) -> tuple[Paragraph, ...]:
    """Every paragraph that looks like a TOC entry, including table/shape text."""
    pattern = _toc_trailing_pattern(doc.toc_instruction)
    out: list[Paragraph] = []
    for paragraph in body_paragraphs(doc):
        if paragraph.style.toc_entry is not None:
            out.append(paragraph)
            continue
        if _toc_link_anchor(paragraph) is None:
            continue
        if pattern.search(text_of_runs(paragraph.runs)) is not None:
            out.append(paragraph)
    return tuple(out)


def toc_entry_target_ids(paragraph: Paragraph, doc: Document) -> tuple[str, ...]:
    """Candidate target block ids/bookmark names for one TOC entry, in priority order."""
    out: list[str] = []

    def add(value: str | None) -> None:
        if value and value not in out:
            out.append(value)

    entry = paragraph.style.toc_entry
    if entry is not None:
        add(entry.target_id)
    for run in paragraph.runs:
        link = run.style.link
        if link is not None and link.startswith("#"):
            anchor = link[1:]
            add(anchor)
            if doc.bookmarks is not None:
                bookmark = doc.bookmarks.get(anchor)
                if bookmark is not None:
                    add(bookmark.start.block_id)
    return tuple(out)


def toc_entry_blocks(doc: Document) -> tuple[Paragraph, ...]:
    """Top-level TOC title and entry paragraphs, in document order."""
    out: list[Paragraph] = []
    for block in doc.blocks:
        if not isinstance(block, Paragraph):
            continue
        if block.style.toc_entry is not None or block.style.named_style == "tocTitle":
            out.append(block)
    return tuple(out)


def _toc_style_patch(style: ParaStyle | CharStyle) -> dict[str, Any]:
    return {
        field.name: getattr(style, field.name)
        for field in fields(style)
        if field.name != "inline_image" and getattr(style, field.name) is not None
    }


def toc_options_from_existing(doc: Document) -> TocOptions:
    """Derive options that reproduce the document's current TOC look."""
    blocks = toc_entry_blocks(doc)
    title_para = next(
        (
            block
            for block in blocks
            if block.style.named_style == "tocTitle" and block.style.toc_entry is None
        ),
        None,
    )
    title: TocTitleSpec | None
    if title_para is not None:
        title = TocTitleSpec(
            text=text_of_runs(title_para.runs),
            char=_toc_style_patch(title_para.runs[0].style) if title_para.runs else None,
            para=_toc_style_patch(title_para.style),
            named_style=title_para.style.named_style,
        )
    else:
        title = None
    levels: dict[int, TocLevelStyle] = {}
    for block in blocks:
        entry = block.style.toc_entry
        if entry is None or entry.level in levels:
            continue
        sample = block.runs[0].style if block.runs else None
        char: dict[str, Any] | None = None
        if sample is not None:
            char = _toc_style_patch(sample)
            if char.get("link"):
                char.pop("underline", None)
                char.pop("color", None)
                char.pop("char_style_id", None)
            char.pop("link", None)
        para_patch = _toc_style_patch(block.style)
        para_patch.pop("page_break_before", None)
        para_patch.pop("column_break_before", None)
        para_patch.pop("section_break", None)
        levels[entry.level] = TocLevelStyle(char=char, para=para_patch)
    return TocOptions(
        title=title,
        levels=levels if len(levels) > 0 else None,
    )


@dataclass(frozen=True, slots=True)
class TocRefreshResult:

    doc: Document
    changed: int = 0
    headings_changed: int = 0
    pages_changed: int = 0
    added: int = 0
    removed: int = 0


def _transform_paragraph_blocks(
    blocks: tuple[Block, ...],
    transform: Any,
) -> tuple[tuple[Block, ...], bool]:
    changed_any = False
    out: list[Block] = []
    for block in blocks:
        if isinstance(block, Paragraph):
            updated = transform(block)
            if updated is not block:
                changed_any = True
            out.append(updated)
        elif isinstance(block, TableBlock):
            rows = []
            table_changed = False
            for row in block.rows:
                cells = []
                row_changed = False
                for cell in row.cells:
                    cell_blocks, cell_changed = _transform_paragraph_blocks(
                        cell.blocks, transform
                    )
                    if cell_changed:
                        cells.append(replace(cell, blocks=cell_blocks))
                        row_changed = True
                    else:
                        cells.append(cell)
                if row_changed:
                    rows.append(replace(row, cells=tuple(cells)))
                    table_changed = True
                else:
                    rows.append(row)
            if table_changed:
                out.append(
                    replace(block, rows=tuple(rows), revision=block.revision + 1)
                )
                changed_any = True
            else:
                out.append(block)
        elif isinstance(block, ShapeBlock) and block.text is not None:
            shape_blocks, shape_changed = _transform_paragraph_blocks(
                block.text.blocks, transform
            )
            if shape_changed:
                out.append(
                    replace(
                        block,
                        text=replace(
                            block.text,
                            blocks=cast("tuple[Paragraph, ...]", shape_blocks),
                        ),
                        revision=block.revision + 1,
                    )
                )
                changed_any = True
            else:
                out.append(block)
        else:
            out.append(block)
    return tuple(out), changed_any


def refresh_toc_entries(
    doc: Document, pages: Mapping[str, int | str] | None = None
) -> TocRefreshResult:
    """Refresh every TOC entry in place: heading labels, targets and cached pages.

    ``pages`` maps block ids (or bookmark names) to displayed page numbers. When
    omitted, only heading labels/targets/levels are updated; page numbers of
    paint-only ``tocEntry`` entries are resolved by layout, and cached text
    numbers keep their previous value. Heading add/remove/reorder is handled by
    regenerating the TOC with the existing title and per-level styling preserved.
    Surrounding blocks are returned unchanged by identity.
    """
    entries = toc_entry_paragraphs(doc)
    if not entries:
        return TocRefreshResult(doc=doc)

    paragraphs = body_paragraphs(doc)
    para_by_id = {paragraph.id: paragraph for paragraph in paragraphs}
    pattern = _toc_trailing_pattern(doc.toc_instruction)
    switches = parse_toc_instruction(doc.toc_instruction) if doc.toc_instruction else None
    managed = switches is not None or any(
        entry.style.toc_entry is not None for entry in entries
    )

    desired_ids: list[str] = []
    desired_level: dict[str, int] = {}
    headings: tuple[TocHeading, ...] = ()
    if managed:
        max_level = (
            switches.outline_range.to
            if switches is not None and switches.outline_range is not None
            else 3
        )
        headings = detect_toc_headings(doc, switches, max_level)
        desired_ids = [heading.block.id for heading in headings]
        desired_level = {
            heading.block.id: heading.level for heading in headings
        }

    def resolve_entry_target(paragraph: Paragraph) -> str | None:
        for target_id in toc_entry_target_ids(paragraph, doc):
            if target_id in para_by_id:
                return target_id
        return None

    existing_targets = [resolve_entry_target(entry) for entry in entries]
    top_level_ids = {block.id for block in doc.blocks}
    can_rebuild = (
        managed
        and all(entry.id in top_level_ids for entry in entries)
        and existing_targets != desired_ids
    )
    if can_rebuild:
        options = toc_options_from_existing(doc)
        fresh = build_toc_paragraphs(doc, options)
        fresh_entries = [
            paragraph
            for paragraph in fresh
            if paragraph.style.toc_entry is not None
        ]
        old_label_by_target = {
            target: text_of_runs(entry.runs)
            for entry, target in zip(entries, existing_targets, strict=True)
            if target is not None
        }
        existing_block_ids = {block.id for block in toc_entry_blocks(doc)}
        old_ids = [target for target in existing_targets if target is not None]
        new_ids = [
            paragraph.style.toc_entry.target_id
            for paragraph in fresh_entries
            if paragraph.style.toc_entry is not None
        ]
        removed = len(entries) - sum(1 for target in old_ids if target in new_ids)
        added = sum(1 for target in new_ids if target not in old_ids)
        headings_changed = sum(
            1
            for paragraph in fresh_entries
            if text_of_runs(paragraph.runs)
            != old_label_by_target.get(
                paragraph.style.toc_entry.target_id
                if paragraph.style.toc_entry is not None
                else "",
                text_of_runs(paragraph.runs),
            )
        )
        blocks = list(doc.blocks)
        existing_indices = [
            index
            for index, block in enumerate(blocks)
            if block.id in existing_block_ids
        ]
        if existing_indices:
            insert_at = existing_indices[0]
            first_existing = blocks[insert_at]
            if (
                isinstance(first_existing, Paragraph)
                and first_existing.style.page_break_before
                and fresh
                and isinstance(fresh[0], Paragraph)
                and not fresh[0].style.page_break_before
            ):
                fresh = (
                    replace(
                        fresh[0],
                        style=replace(fresh[0].style, page_break_before=True),
                    ),
                    *fresh[1:],
                )
            kept = [
                block for block in blocks if block.id not in existing_block_ids
            ]
            new_blocks = (*kept[:insert_at], *fresh, *kept[insert_at:])
            changed = max(1, added + removed + headings_changed)
            return TocRefreshResult(
                doc=replace(doc, blocks=new_blocks),
                changed=changed,
                headings_changed=headings_changed,
                added=added,
                removed=removed,
            )

    numbered = number_paragraphs(doc.blocks, doc.lists or {})
    entry_ids = {entry.id for entry in entries}
    counters = {"changed": 0, "headings": 0, "pages": 0}

    def update_entry(paragraph: Paragraph) -> Paragraph:
        if paragraph.id not in entry_ids:
            return paragraph
        target_id = resolve_entry_target(paragraph)
        if target_id is None:
            return paragraph
        target = para_by_id.get(target_id)
        if target is None:
            return paragraph
        label_text = text_of_runs(target.runs).replace("\v", " ").strip()
        if not label_text:
            return paragraph
        marker = numbered.get(target_id)
        desired_label = (
            f"{marker.text}\t{label_text}" if marker is not None else label_text
        )
        full = text_of_runs(paragraph.runs)
        match = pattern.search(full)
        existing_label = full[: match.start()] if match is not None else full
        runs = paragraph.runs
        label_changed = existing_label != desired_label
        if label_changed:
            prefix_end = u16_len(existing_label)
            style = style_at_runs(runs, 0)
            if style is None:
                style = runs[0].style if runs else DEFAULT_CHAR_STYLE
            tail = slice_runs(runs, prefix_end, u16_len(full))
            runs = (Run(text=desired_label, style=style), *tail)
            full = text_of_runs(runs)
            match = pattern.search(full)

        style_changed = False
        new_para_style = paragraph.style
        entry = paragraph.style.toc_entry
        if entry is not None:
            new_level = desired_level.get(target_id, entry.level)
            if entry.target_id != target_id or entry.level != new_level:
                new_para_style = replace(
                    paragraph.style,
                    toc_entry=TocEntry(target_id=target_id, level=new_level),
                )
                style_changed = True

        page_changed = False
        if pages is not None and match is not None:
            page_value: int | str | None = None
            for candidate in toc_entry_target_ids(paragraph, doc):
                if candidate in pages:
                    page_value = pages[candidate]
                    break
            if page_value is None:
                page_value = pages.get(target_id)
            if page_value is not None:
                page_text = str(page_value)
                if match.group(1) != page_text:
                    start = u16_len(full[: match.start(1)])
                    end = start + u16_len(match.group(1))
                    number_style = style_at_runs(runs, start)
                    if number_style is None:
                        number_style = runs[0].style if runs else DEFAULT_CHAR_STYLE
                    runs = delete_in_runs(runs, start, end)
                    runs = insert_text_in_runs(
                        runs, start, page_text, number_style
                    )
                    page_changed = True

        if not (label_changed or style_changed or page_changed):
            return paragraph
        counters["changed"] += 1
        if label_changed or style_changed:
            counters["headings"] += 1
        if page_changed:
            counters["pages"] += 1
        return replace(
            paragraph,
            runs=runs,
            style=new_para_style,
            revision=paragraph.revision + 1,
        )

    new_blocks, _ = _transform_paragraph_blocks(doc.blocks, update_entry)
    if counters["changed"] == 0:
        return TocRefreshResult(doc=doc)
    return TocRefreshResult(
        doc=replace(doc, blocks=new_blocks),
        changed=counters["changed"],
        headings_changed=counters["headings"],
        pages_changed=counters["pages"],
    )
