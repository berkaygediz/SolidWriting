# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The layout engine: prepare text, build the layout tree, and paginate."""

from __future__ import annotations

import gc
import math
import re
import sys
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Generator, Iterable, Iterator, Sequence
from dataclasses import dataclass, fields, replace
from datetime import date as _date
from datetime import datetime as _datetime
from functools import lru_cache
from itertools import islice
from time import perf_counter
from typing import Any, Final, Literal, Protocol, cast

from unified_libs.math.layout import EQUATION_DISPLAY_PX, MathBox, equation_box, scale_box
from unified_libs.textprep.rich_inline import (
    RichInlineCursor,
    layout_next_rich_inline_line_range,
    materialize_rich_inline_line_range,
)
from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.diagnostics import diag
from solidwriting.layout.bidi import (
    base_level_for,
    effective_align,
    has_rtl_chars,
    levels_for,
    visual_order,
)
from solidwriting.layout.block_registry import (
    CustomBlockMeasureCtx,
    _block_type_registry_generation,
    get_block_type,
)
from solidwriting.layout.clones import (
    MATH_FONT_FAMILY,
    char_style_to_font,
    clone_family_for,
    first_family_token,
    marker_ascent_ratio,
)
from solidwriting.layout.custom_registry import (
    CustomFontRegistry,
    active_font_registry,
    set_active_font_registry,
)
from solidwriting.layout.layout_tree import (
    BlockMarker,
    CellRotation,
    ClipRect,
    InlineFragment,
    LayoutTree,
    LineBox,
    LineLeader,
    LineNumberLabel,
    Page,
    ParaDecor,
    PlacedBlock,
    PlacedCustom,
    PlacedEquation,
    PlacedImage,
    PlacedShape,
    PlacedTable,
    PlacedTableCell,
    PlacedTableRow,
    ShapeChild,
    ShapeText,
    TabArrow,
    TocDecor,
)
from solidwriting.layout.metrics import font_metrics, measure_context_generation, measure_text_width
from solidwriting.layout.paint_style import PARA_BORDER_PAD_PX, toc_leader_dots, width_scale
from solidwriting.layout.prepare_cache import (
    WORD_PARA_WHITE_SPACE,
    PrepareCache,
    PreparedSegment,
    active_consecutive_hyphen_limit,
    active_hyphenation_zone_px,
    apply_cjk_locale,
    compact_inline_fractions,
    hidden_run_ranges,
    prepare_run_segment,
    set_active_arabic_fallback,
    set_active_auto_hyphenation,
    set_active_cjk_fallback,
    set_active_hangul_fallback,
    set_active_hebrew_fallback,
)
from solidwriting.layout.ruby import parse_ruby_xml
from solidwriting.layout.wrap_geometry import (
    parse_wrap_xml,
    polygon_horizontal_span,
    scale_wrap_polygon,
)
from solidwriting.model.document import (
    BandContainer,
    Block,
    CellBorder,
    CellBorders,
    CellMargin,
    CharStyle,
    CustomBlock,
    Document,
    EquationBlock,
    ImageAnchor,
    ImageBlock,
    NoteBlock,
    PageBorders,
    PageMargins,
    ParaBorders,
    Paragraph,
    ParaStyle,
    Run,
    SectionBreakType,
    SectionProps,
    ShapeBlock,
    TableBlock,
    TableCell,
    TablePreferredWidth,
    TableRow,
    TabStop,
)
from solidwriting.model.lists import ListDefinition, ListLevel, format_list_number, marker_text
from solidwriting.model.note_numbering import (
    NoteNumberFormat,
    absolute_note_number,
    first_note_numbering,
    format_note_number,
)
from solidwriting.model.ops import effective_fractions
from solidwriting.model.sections import (
    ResolvedSection,
    band_attr,
    effective_section,
    resolve_sections,
)
from solidwriting.model.text import is_hidden_paragraph

__all__ = [
    "CUSTOM_BLOCK_PLACEHOLDER_H",
    "LayoutEngine",
    "LayoutEngineOptions",
    "LayoutOptions",
    "create_layout_engine",
    "effective_section",
    "resolve_sections",
]

# ---------------------------------------------------------------------------
# Display equations + custom blocks.


def _eq_box(b: EquationBlock) -> MathBox:
    scale = b.scale if b.scale is not None else 1
    return equation_box(b.equation, MATH_FONT_FAMILY, EQUATION_DISPLAY_PX * scale)


#: Fallback box height (px) for a custom block whose type isn't registered (a
#: visible placeholder is painted so a missing ``registerBlockType`` is obvious).
CUSTOM_BLOCK_PLACEHOLDER_H: Final[float] = 28.0


def _measure_custom(b: CustomBlock, width: float) -> float:
    """``console.error(msg, err)`` becomes
``print(msg, err, file=sys.stderr)`` (no console in this editor)."""
    defn = get_block_type(b.custom_type)
    if defn is None:
        return CUSTOM_BLOCK_PLACEHOLDER_H
    try:
        h = defn.measure(b.data, CustomBlockMeasureCtx(width=width)).height
    except Exception as err:  # noqa: BLE001 - an embedder bug must not blank the document
        print(
            f'[solidwriting] custom block "{b.custom_type}" measure() threw',
            err,
            file=sys.stderr,
        )
        return CUSTOM_BLOCK_PLACEHOLDER_H
    return float(h) if math.isfinite(h) and h > 0 else 0.0


#: OOXML's default tab interval when a ``\\t`` runs past the last explicit stop
#: (0.5 inch at 96 dpi).
DEFAULT_TAB_STOP_PX: Final[float] = 48.0

#: Active default tab interval for the current layout pass - set from the
#: ``let activeDefaultTabStopPx``).
_active_default_tab_stop_px: float = DEFAULT_TAB_STOP_PX


# ---------------------------------------------------------------------------
# Paragraph decoration (w:shd / w:pBdr).


def _para_decor_for(style: ParaStyle, box_width: float, height: float) -> ParaDecor | None:
    borders = style.borders
    shading = style.shading
    if borders is None and shading is None:
        return None
    # Border-to-text padding: the painters expand the box outward by `pad` so a
    # wide/double rule sits OUTSIDE the glyphs. Only borders need the gap.
    pad = _para_border_gap_max(borders) if borders is not None else 0.0
    return ParaDecor(
        width=max(0.0, box_width),
        height=height,
        shading=shading,
        borders=borders,
        pad=pad,
    )


def _para_border_gap(edge: CellBorder | None) -> float:
    """Clearance (px) between one border rule and the text it encloses.

    An omitted OOXML w:space has the same clearance as an explicit zero.
    """
    if edge is None:
        return 0.0
    return max(0.0, edge.space_px or 0.0)


@lru_cache(maxsize=512)
def _para_border_gap_max(borders: ParaBorders) -> float:
    """The widest clearance among the edges the box actually draws.

    The painters expand the decoration box outward by ONE value on every side,
    so the gap has to be a single number: the largest edge clearance keeps every
    drawn rule clear of the glyphs. ``ParaBorders`` is frozen and hashable, and
    the layout calls this once per bordered block, so the result is memoized.
    """
    best = 0.0
    for edge in (borders.top, borders.right, borders.bottom, borders.left, borders.between):
        if edge is not None:
            gap = _para_border_gap(edge)
            if gap > best:
                best = gap
    return best


def _para_border_edge_reserve(edge: CellBorder) -> float:
    """Clearance from the text box to the outer edge of a centred rule.

    The painters expand the decoration box outward by the edge gap and centre
    the stroke on that box edge, so only half of the rule lies beyond the gap.
    Reserving the full width would double-count the other half.
    """
    return _para_border_gap(edge) + edge.width_px / 2


def _para_border_reserve_top(style: ParaStyle) -> float:
    borders = style.borders
    if borders is None:
        return 0.0
    top = borders.top
    # A box with no top rule keeps the plain padding fallback: the painters
    # still expand the decoration box outward by `pad` on every side, so the
    # follower has to clear that painted extent.
    if top is None:
        return PARA_BORDER_PAD_PX
    return _para_border_edge_reserve(top)


def _para_border_reserve_bottom(style: ParaStyle) -> float:
    borders = style.borders
    if borders is None:
        return 0.0
    bottom = borders.bottom
    if bottom is None:
        if (
            borders.top is not None
            and borders.left is None
            and borders.right is None
            and borders.between is None
            and style.shading is None
        ):
            # A top-only rule has no visible edge below the text. The padded
            # decoration box extends there, but reserving its fallback pad adds
            # a spurious gap before the next paragraph.
            return 0.0
        return PARA_BORDER_PAD_PX
    return _para_border_edge_reserve(bottom)


def _para_border_shared_bottom_reserve(style: ParaStyle) -> float:
    """Return the painted clearance for a bottomless border shared by a group."""
    borders = style.borders
    if borders is not None and borders.bottom is None:
        return _para_border_gap_max(borders)
    return _para_border_reserve_bottom(style)


def _sum_line_heights(lines: Sequence[LineBox]) -> float:
    total = 0.0
    for line in lines:
        total += line.height
    return total


# ---------------------------------------------------------------------------
# Public engine surface.


@dataclass(frozen=True, slots=True)
class LayoutOptions:
    """
    ``raw_band``: band being story-edited, rendered RAW ({page} tokens literal,
    real block ids) so geometry offsets align with the model during editing.
    """

    raw_band: Literal["header", "footer"] | None = None


@dataclass(frozen=True, slots=True)
class LayoutEngineOptions:
    """
    Per-engine script-fallback config, re-asserted at the top of every layout
    pass so it's never read across an ``await`` (see prepareCache).
    """

    #: CJK fallback family: script-split CJK runs render with it. None = no
    #: fallback (system fallback renders CJK on screen).
    cjk_fallback: str | None = None
    #: Analyzer locale (CJK line-break tuning) for this engine's layouts.
    cjk_locale: str | None = None
    #: Arabic fallback family: script-split Arabic runs render with it.
    arabic_fallback: str | None = None
    #: Hangul (Korean) fallback family: script-split Hangul runs render with it.
    hangul_fallback: str | None = None
    #: Hebrew fallback family: script-split Hebrew runs render with it.
    hebrew_fallback: str | None = None


class LayoutEngine(Protocol):

    def layout(
        self,
        doc: Document,
        dirty_block_ids: Sequence[str] | None = None,
        options: LayoutOptions | None = None,
        dirty_block_indices: Sequence[int] | None = None,
    ) -> LayoutTree:
        """Full or incremental relayout. Pass dirty ids from ApplyResult; omit for full."""
        ...

    def layout_progressive(
        self,
        doc: Document,
        slice_s: float = 0.02,
        options: LayoutOptions | None = None,
        dirty_block_ids: Sequence[str] | None = None,
        dirty_block_indices: Sequence[int] | None = None,
        sections: Sequence[ResolvedSection] | None = None,
    ) -> Generator[LayoutTree | None]:
        """
        Resumable full relayout: the same pass as :meth:`layout`, but it yields
        ``None`` at slice boundaries (every ~``slice_s`` seconds, between
        blocks) and finally yields the finished :class:`LayoutTree`. Driven by
        an event loop this keeps the UI responsive during a multi-second layout
        instead of freezing it in one call.

        A caller MUST fully drain it or ``close()`` it: while a pass is
        suspended the engine still depends on process-global font/fallback
        state, so starting a second pass before closing the first raises.
        """
        ...

    #: GC deferral hook: when set, ``layout_progressive``'s finally
    #: hands its saved thresholds to this callable instead of paying
    #: ``collect(1)+collect(2)`` inline (the multi-second full-document walk
    #: that would land inside the canceling keystroke / completion turn);
    #: thresholds stay suppressed until the owner pays the debt. ``None`` =
    #: legacy inline payment for direct callers.
    gc_defer_payment: Callable[[tuple[int, int, int]], None] | None

    def preview_lines(self, p: Paragraph, width: float) -> tuple[LineBox, ...]:
        """Break one paragraph for the optimistic caret preview.

        The editor calls this while an edit's reflow is still queued: the model
        has the newly typed text but the tree on screen does not. It shares the
        prepared-segment cache but deliberately leaves the pass's ``_touched``
        bookkeeping and line caches alone, so a preview cannot perturb the
        suspended layout pass. Callers must verify their paragraph's layout
        context and fall back to the tree for ambiguous geometry.
        """
        ...

    def drop_flow_cache(self) -> None:
        """Drop the prior pass's flow-adoption artifacts, keep measure caches.

        the editor lays out a 400-block SEED PREFIX before the full
        pass so the window paints immediately. That seed writes flow artifacts
        describing a TRUNCATED document; the full pass must not adopt them as
        a warm prior pass, or it would skip the cold measure/flow interleave
        that fills pages while measure runs. Line/prep/table caches survive
        (they are keyed by block id + revision).
        """
        ...

    @property
    def load_progress(self) -> tuple[int, int, int] | None:
        """``(measured_blocks, total_blocks, pages)`` of an in-flight
        :meth:`layout_progressive`, else ``None``.

        Lets a shell footer show honest load progress (measure percent, then
        the live page count) without reaching into generator internals.
        """
        ...

    @property
    def pending_tree(self) -> LayoutTree | None:
        """Partial :class:`LayoutTree` the in-flight interleave pass has
        published so far (virtual pagination), else ``None``.

        Lets a shell paint the growing page areas during a cold progressive
        layout instead of waiting for the finished tree.
        """
        ...

    def evict(self, block_id: str) -> None:
        """Drop one block's cached layout."""
        ...

    def reset(self) -> None:
        """Drop ALL cached layout - call when swapping in a wholly different document."""
        ...


# ---------------------------------------------------------------------------
# UTF-16 helpers (module-local; see the module docstring).


def _u16_view(s: str) -> str:
    """Each Python character is exactly one UTF-16 code unit: BMP text returns
    ``s`` unchanged (identity fast path), text with astral characters is cut so
    each surrogate pair becomes two lone surrogates."""
    units = s.encode("utf-16-le", errors="surrogatepass")
    if len(units) == len(s) * 2:  # UTF-16: already one unit per code point
        return s
    # UTF-16: split surrogate pairs into their code units.
    return "".join(
        units[i : i + 2].decode("utf-16-le", errors="surrogatepass")
        for i in range(0, len(units), 2)
    )


def _u16_text_slice(view: str, start: int, end: int) -> str:
    """Slice a :func:`_u16_view` by code-unit offsets, re-pairing surrogates.
    ``String.prototype.slice`` semantics)."""
    seg = view[start:end]
    if not any(0xD800 <= ord(c) <= 0xDFFF for c in seg):  # UTF-16: no pair to re-pair
        return seg
    # UTF-16: recombine adjacent surrogate halves (surrogatepass keeps lones).
    return seg.encode("utf-16-le", errors="surrogatepass").decode(
        "utf-16-le", errors="surrogatepass"
    )


# ---------------------------------------------------------------------------
# Paragraph -> LineBox[] helpers.


def _count_spaces(text: str) -> int:
    # UTF-16: U+0020 is BMP and no surrogate half equals it, so a code-point
    # count equals the code-unit count.
    return text.count(" ")


_COLLAPSIBLE_WS = frozenset(" \t\n\r")

#: U+00AD - an invisible break opportunity in the model text.
_SOFT_HYPHEN = "\u00ad"


def _map_fragment_to_run(
    run_text: str, from_offset: int, frag_text: str
) -> tuple[int, int, list[int] | None]:
    """
    Text preparation collapses consecutive whitespace, so the rendered fragment
    can be SHORTER than its model range - this tolerant walk skips extra model
    whitespace and emits an offset map only when the mapping is non-identity.
    Returns ``(start, end, map | None)`` in UTF-16 offsets.

    Two kinds of invisible characters are reconciled here. A model soft hyphen
    (U+00AD) occupies an offset and renders nothing, so the walk steps over it.
    A discretionary hyphen the line breaker appended ends the fragment without
    advancing the model cursor, so the next fragment still matches the model at
    the word's continuation.
    """
    rv = _u16_view(run_text)
    fv = _u16_view(frag_text)
    exact = rv.find(fv, from_offset)
    if exact >= 0:
        return exact, exact + len(fv), None

    out: list[int] = []
    i = from_offset
    j = 0
    start = -1
    while j < len(fv) and i < len(rv):
        if rv[i] == fv[j]:
            if start < 0:
                start = i
            out.append(i - start)
            i += 1
            j += 1
            continue
        if rv[i] in _COLLAPSIBLE_WS or rv[i] == _SOFT_HYPHEN:
            i += 1  # model-only character with no rendered width
            continue
        if fv[j] == "-" and rv.startswith(fv[j + 1 :], i):
            # A hyphenation the layout invented: the model continues with the
            # rest of the fragment, so the hyphen itself has no model offset.
            if start < 0:
                start = i
            out.append(i - start)
            j += 1
            continue
        start = -1  # hard mismatch
        break
    if start >= 0 and j == len(fv):
        # Trailing eaten whitespace belongs to the line break / next gap.
        out.append(i - start)
        if i - start == len(fv):
            return start, i, None
        return start, i, out
    # Last resort (should not happen): keep the old advancing fallback.
    return from_offset, from_offset + len(fv), None


@dataclass(slots=True)
class _Frag:

    block_id: str
    start_offset: int
    end_offset: int
    text: str
    style: CharStyle
    x: float
    width: float
    word_spacing_px: float | None = None
    offset_map: tuple[int, ...] | None = None
    level: int | None = None
    equation: MathBox | None = None


def _freeze_frag(f: _Frag) -> InlineFragment:
    return InlineFragment(
        block_id=f.block_id,
        start_offset=f.start_offset,
        end_offset=f.end_offset,
        text=f.text,
        style=f.style,
        x=f.x,
        width=f.width,
        word_spacing_px=f.word_spacing_px,
        offset_map=f.offset_map,
        level=f.level,
        equation=f.equation,
    )


@dataclass(slots=True)
class _RawFrag:

    frag: _Frag
    #: Eaten separator whitespace preceded this fragment.
    had_gap: bool
    #: Width (px) of that separator gap - needed to rebuild x after bidi reorder.
    gap: float
    #: U+0020 count inside the fragment text.
    spaces: int


@dataclass(slots=True)
class _BrokenLine:

    frags: list[_RawFrag]
    width: float
    height: float
    ascent: float
    end: RichInlineCursor
    metric_ascent: float
    metric_descent: float
    metric_gap: float
    font_size: float
    family_gaps: dict[str, float]
    has_non_text_metrics: bool


def _seg_run_offsets(runs: Sequence[Run], base: int) -> list[int]:
    starts: list[int] = []
    acc = base
    for run in runs:
        starts.append(acc)
        acc += u16_len(run.text)  
    return starts


def _is_hidden_layout_skip(p: Paragraph) -> bool:
    return (
        (is_hidden_paragraph(p) or p.style.mark_hidden is True)
        and p.style.section_break is None
        and p.style.page_break_before is not True
    )


#: Document-grid line pitch (px) for a section, or ``None`` when the section
#: carries no snapping grid. Snapping applies for ST_DocGrid types "lines",
#: "linesAndChars" and "snapToGrid" with a positive ``w:linePitch``;
#: ``default`` states no grid. Units are the model's verbatim twips (px =
#: twips / 15); layout computes px here and keeps twips out of its math.
_GRID_SNAP_TYPES: Final[tuple[str, ...]] = ("lines", "linesAndChars", "snapToGrid")


def _grid_pitch_px(props: SectionProps | None) -> float | None:
    if props is None:
        return None
    grid = props.doc_grid
    if grid is None or not grid.present:
        return None
    if grid.type not in _GRID_SNAP_TYPES:
        return None
    pitch = grid.line_pitch_twips
    if pitch is None or pitch <= 0.0:
        return None
    return pitch / 15.0


def _snap_to_grid(height: float, pitch_px: float) -> float:
    """
    Round a natural line height UP to the next whole grid pitch. A height
    that is already an exact multiple of the pitch is left alone
    (``math.ceil`` of an integral ratio).
    """
    return pitch_px * math.ceil(height / pitch_px)


def _line_box_height(
    style: ParaStyle,
    font_size_px: float,
    natural: float,
    line_grid_px: float | None = None,
    *,
    scale_line_height: bool = True,
) -> float:
    if style.line_rule == "exact":
        return style.line_height_px if style.line_height_px is not None else natural
    if style.line_rule == "atLeast":
        return max(natural, style.line_height_px if style.line_height_px is not None else 0.0)
    # w:lineRule="auto": OOXML scales the font's NATURAL single line by the
    # w:line/240 factor (276 -> 1.15). Multiplying the font SIZE instead and
    # clamping at natural under-renders every factor > 1 (Calibri 11 @276:
    # we produced 18px while OOXML lays out ~21px per line).
    if style.line_height is None or not scale_line_height:
        height = natural
    else:
        height = natural * style.line_height
    # Document-grid snap (ST_DocGrid): only a single-spaced line snaps - an
    # explicit multiple > 1, an "exact" or an "atLeast" rule keeps its own
    # height. A paragraph opts out with w:snapToGrid="false" (absent = on).
    if (
        line_grid_px is not None
        and line_grid_px > 0.0
        and style.snap_to_grid is not False
        and (style.line_height is None or style.line_height == 1.0)
    ):
        height = _snap_to_grid(height, line_grid_px)
    return height


def _empty_line_metrics(p: Paragraph, line_grid_px: float | None = None) -> tuple[float, float]:
    # OOXML's empty paragraph carrying a next-page section break does not add a
    # line: COM places the carrier at the same vertical position as the prior
    # paragraph. Keep the section metadata, but do not charge visible line height.
    if (
        p.style.section_break is not None
        and p.style.section_break.type == "nextPage"
        and not any(run.text for run in p.runs)
    ):
        return 0.0, 0.0
    has_text = any(run.text for run in p.runs)
    run_style = p.runs[0].style if p.runs else None
    # OOXML's single-spaced empty paragraph uses the 12pt line box even when the
    # paragraph mark has a different face or size (COM reports 12pt for empty
    # Calibri, Cambria, Times New Roman, and Arial paragraphs). For expanded
    # spacing, retain the mark face's natural metrics at the default 12pt size.
    if not has_text and p.style.line_height == 1.0 and p.style.line_rule not in (
        "exact",
        "atLeast",
    ):
        # OOXML's single-spaced empty paragraph uses the 12pt line box for
        # normal/large mark sizes, while explicit tiny spacer marks (< 7.5pt,
        # e.g. 2pt trailing paragraphs after full-page tables) keep their size.
        font_size = (
            run_style.font_size_px
            if run_style is not None and 0.0 < run_style.font_size_px < 10.0
            else 16.0
        )
        natural = font_size
        height = _line_box_height(p.style, font_size, natural, line_grid_px)
        return height, (height - natural) / 2 + font_size * 0.8
    style = (
        run_style
        if has_text or run_style is None
        else replace(run_style, font_size_px=16.0)
    )
    font_size = style.font_size_px if style is not None else 16.0
    if style is not None:
        m = font_metrics(char_style_to_font(style))
        ascent, descent, gap = float(m.ascent), float(m.descent), float(m.gap)
    else:
        ascent, descent, gap = font_size * 0.8, font_size * 0.2, 0.0
    natural = ascent + descent + gap
    height = _line_box_height(p.style, font_size, natural, line_grid_px)
    return height, (height - natural) / 2 + ascent


#: Maximum inter-word space compression allowed on justified lines (25%).
_JUSTIFY_MAX_SHRINK_RATIO: float = 0.25


def _line_range_space_width(prepared: Any, line_range: Any) -> tuple[float, int, bool]:
    """Return ``(total_space_width_px, gap_count, has_hard_break)`` for ``line_range``."""
    total_w = 0.0
    gap_count = 0
    has_hard_break = False
    items_by_src = prepared.items_by_source_item_index
    for fr in line_range.fragments:
        if fr.gap_before > 0:
            total_w += fr.gap_before
            gap_count += 1
        item = items_by_src[fr.item_index] if 0 <= fr.item_index < len(items_by_src) else None
        if item is None:
            continue
        kinds = item.prepared.kinds
        widths = item.prepared.widths
        s0 = fr.start.segment_index
        s1 = fr.end.segment_index
        # Exclude trailing collapsible/hanging space at the end of a fragment.
        eff_end = s1
        while eff_end > s0 and kinds[eff_end - 1] in ("space", "preserved-space"):
            eff_end -= 1
        for si in range(s0, eff_end):
            k = kinds[si]
            if k in ("space", "preserved-space"):
                total_w += widths[si]
                gap_count += 1
            elif k == "hard-break":
                has_hard_break = True
        for si in range(eff_end, s1):
            if kinds[si] == "hard-break":
                has_hard_break = True
    return total_w, gap_count, has_hard_break


def _break_next_line(
    p: Paragraph,
    seg: PreparedSegment,
    max_width: float,
    cursor: RichInlineCursor | None,
    run_starts: Sequence[int],
    run_cursors: list[int],
    line_grid_px: float | None = None,
    *,
    allow_soft_hyphen: bool = True,
    allow_justify_shrink: bool = False,
) -> _BrokenLine | None:
    """
    Mutates ``run_cursors`` (snapshot before calling if the line might be
    rejected and re-broken at another width).
    """
    start = cursor if cursor is not None else RichInlineCursor(0, 0, 0)
    line_range = layout_next_rich_inline_line_range(
        seg.prepared,
        max_width,
        start,
        hyphenation_zone=active_hyphenation_zone_px(),
        allow_soft_hyphen=allow_soft_hyphen,
    )
    if line_range is None:
        return None
    if allow_justify_shrink and line_range.end.item_index < len(seg.prepared.items):
        base_sw, base_gaps, has_hb = _line_range_space_width(seg.prepared, line_range)
        if not has_hb and base_gaps > 0 and base_sw > 0.0:
            # Estimate maximum budget including one extra space if another word fits.
            avg_sp = base_sw / base_gaps
            probe_budget = _JUSTIFY_MAX_SHRINK_RATIO * (base_sw + avg_sp)
            if probe_budget > 0.25:
                expanded = layout_next_rich_inline_line_range(
                    seg.prepared,
                    max_width + probe_budget,
                    start,
                    hyphenation_zone=active_hyphenation_zone_px(),
                    allow_soft_hyphen=allow_soft_hyphen,
                )
                if (
                    expanded is not None
                    and expanded.width > max_width
                    and (
                        expanded.end.item_index,
                        expanded.end.segment_index,
                        expanded.end.grapheme_index,
                    )
                    > (
                        line_range.end.item_index,
                        line_range.end.segment_index,
                        line_range.end.grapheme_index,
                    )
                ):
                    exp_sw, exp_gaps, exp_hb = _line_range_space_width(seg.prepared, expanded)
                    overflow = expanded.width - max_width
                    if (
                        not exp_hb
                        and exp_gaps > 0
                        and overflow <= _JUSTIFY_MAX_SHRINK_RATIO * exp_sw + 1e-6
                    ):
                        line_range = expanded
    line = materialize_rich_inline_line_range(seg.prepared, line_range)

    frags: list[_RawFrag] = []
    x = 0.0
    max_ascent = 0.0
    max_descent = 0.0
    max_gap = 0.0
    max_font_size = 0.0
    scaled_equation = False
    has_non_text_metrics = False
    has_other_non_text_metrics = False
    has_equation = False
    equation_ascent = 0.0
    equation_descent = 0.0
    text_ascent = 0.0
    text_descent = 0.0
    family_gaps: dict[str, float] = {}

    for f in line.fragments:
        x += f.gap_before
        run = seg.runs[f.item_index]
        # Inline equation: the math box drives the line's vertical metrics.
        if run.style.equation is not None:
            has_non_text_metrics = True
            has_equation = True
            box = equation_box(
                run.style.equation, MATH_FONT_FAMILY, run.style.font_size_px,
                compact_fraction=compact_inline_fractions(p.runs),
            )
            occupied = f.occupied_width
            # OOXML scales an over-wide inline object down to the text column
            # (its inline-picture rule). A width clamp alone would only lie to
            # the painter, so the BOX itself scales uniformly; the line width
            # follows via the accumulated x below.
            avail = max_width - x
            if occupied > avail > 0:
                factor = avail / occupied
                box = scale_box(box, factor)
                occupied *= factor
                scaled_equation = True
            max_ascent = max(max_ascent, box.ascent)
            max_descent = max(max_descent, box.descent)
            equation_ascent = max(equation_ascent, box.ascent)
            equation_descent = max(equation_descent, box.descent)
            max_font_size = max(max_font_size, run.style.font_size_px)
            m_start, m_end, _m_map = _map_fragment_to_run(
                run.text, run_cursors[f.item_index], f.text
            )
            run_cursors[f.item_index] = m_end
            frags.append(
                _RawFrag(
                    frag=_Frag(
                        block_id=p.id,
                        start_offset=run_starts[f.item_index] + m_start,
                        end_offset=run_starts[f.item_index] + m_end,
                        text=f.text,
                        style=run.style,
                        x=x,
                        width=occupied,
                        equation=box,
                    ),
                    had_gap=f.gap_before > 0,
                    gap=f.gap_before,
                    spaces=0,
                )
            )
            x += occupied
            continue
        if run.style.inline_image is not None:
            has_non_text_metrics = True
            has_other_non_text_metrics = True
            image = run.style.inline_image
            occupied = f.occupied_width
            max_ascent = max(max_ascent, image.height_px)
            max_font_size = max(max_font_size, run.style.font_size_px)
            m_start, m_end, _m_map = _map_fragment_to_run(
                run.text, run_cursors[f.item_index], f.text
            )
            run_cursors[f.item_index] = m_end
            frags.append(
                _RawFrag(
                    frag=_Frag(
                        block_id=p.id,
                        start_offset=run_starts[f.item_index] + m_start,
                        end_offset=run_starts[f.item_index] + m_end,
                        text=f.text,
                        style=run.style,
                        x=x,
                        width=occupied,
                    ),
                    had_gap=f.gap_before > 0,
                    gap=f.gap_before,
                    spaces=0,
                )
            )
            x += occupied
            continue
        fm = font_metrics(char_style_to_font(run.style))
        family = clone_family_for(first_family_token(run.style.font_family))[0]
        family_gaps[family] = max(family_gaps.get(family, 0.0), float(fm.gap))
        ascent_extra = 0.0
        ruby = getattr(run.style, "ruby_xml", None)
        if ruby is not None:
            _info = parse_ruby_xml(ruby, float(run.style.font_size_px))
            if _info is not None:
                ascent_extra = _info.annotation_ascent_px
                has_non_text_metrics = True
                has_other_non_text_metrics = True
        max_ascent = max(max_ascent, float(fm.ascent) + ascent_extra)
        max_descent = max(max_descent, float(fm.descent))
        text_ascent = max(text_ascent, float(fm.ascent))
        text_descent = max(text_descent, float(fm.descent))
        max_gap = max(max_gap, float(fm.gap))
        max_font_size = max(max_font_size, run.style.font_size_px)
        # Character width scaling (w:w): reserve the scaled width, advance by it.
        occupied = f.occupied_width * width_scale(run.style)
        if (
            len(f.text) > 0
            or getattr(run.style, "ruby_xml", None) is not None
            or getattr(run.style, "pict_xml", None) is not None
        ):
            m_start, m_end, m_map = _map_fragment_to_run(
                run.text, run_cursors[f.item_index], f.text
            )
            run_cursors[f.item_index] = m_end
            frag = _Frag(
                block_id=p.id,
                start_offset=run_starts[f.item_index] + m_start,
                end_offset=run_starts[f.item_index] + m_end,
                text=f.text,
                style=run.style,
                x=x,
                width=occupied,
            )
            if m_map is not None:
                frag.offset_map = tuple(m_map)
            frags.append(
                _RawFrag(
                    frag=frag,
                    had_gap=f.gap_before > 0,
                    gap=f.gap_before,
                    spaces=_count_spaces(f.text),
                )
            )
        x += occupied

    if max_font_size == 0 and p.runs:
        style = p.runs[0].style
        fm = font_metrics(char_style_to_font(style))
        max_ascent = float(fm.ascent)
        max_descent = float(fm.descent)
        max_gap = float(fm.gap)
        max_font_size = style.font_size_px

    # OOXML's measured 10pt AttributeList lines use both clone families'
    # leading when Arimo and Cousine runs share a text-only line. Keep this
    # correction to that exact pair; single-family lines retain their own gap.
    if (
        not has_non_text_metrics
        and set(family_gaps) == {"Arimo", "Cousine"}
    ):
        max_gap = sum(family_gaps.values())

    # OOXML keeps small inline math inside the surrounding text's line box: a
    # subscript whose ascent does not rise above the text ascent adds no
    # descent to the line height either. Tall math (matrices, fractions) does
    # raise the ascent, and then both its ascent and descent expand the line.
    if has_equation and not has_other_non_text_metrics:
        if equation_ascent <= text_ascent:
            max_ascent = text_ascent
            max_descent = text_descent

    # OOXML's single line step = ascent+descent+font line gap; the gap rides the
    # half-leading in _line_baseline below (center/baseline), mirroring OOXML's
    # symmetric typo-gap distribution.
    natural = max_ascent + max_descent + max_gap
    # A line that holds only inline images is sized by the image itself.
    # Proportional line spacing adds leading to text lines, not to the image's
    # own box; scaling it here would push every following block down.
    image_only_line = bool(frags) and all(
        f.frag.style.inline_image is not None for f in frags
    )
    height = _line_box_height(
        p.style,
        max_font_size,
        natural,
        line_grid_px,
        scale_line_height=not image_only_line,
    )
    ascent = _line_baseline(p.style.text_alignment, height, max_ascent, max_descent)
    return _BrokenLine(
        frags=frags,
        width=x if scaled_equation else line.width,
        height=height,
        ascent=ascent,
        end=line.end,
        metric_ascent=max_ascent,
        metric_descent=max_descent,
        metric_gap=max_gap,
        font_size=max_font_size,
        family_gaps=family_gaps,
        has_non_text_metrics=has_non_text_metrics,
    )


def _line_baseline(
    text_alignment: Literal["top", "center", "bottom", "baseline"] | None,
    height: float,
    max_ascent: float,
    max_descent: float,
) -> float:
    if text_alignment == "top":
        return max_ascent
    if text_alignment == "bottom":
        return height - max_descent
    return (height - (max_ascent + max_descent)) / 2 + max_ascent  # center / baseline


@dataclass(slots=True)
class _RawLine:
    """
    Fragments carry line-LOCAL x (no alignment applied) until stage 2.
    """

    frags: list[_RawFrag]
    width: float
    indent: float
    line_max_width: float
    height: float
    ascent: float
    last_of_segment: bool
    empty_offset: int | None = None
    leaders: list[LineLeader] | None = None
    tab_arrows: list[TabArrow] | None = None
    paragraph_end: bool = False
    line_break: bool = False
    #: Tab-stop line with absolute fragment x baked in - never bidi-reordered.
    tabbed: bool = False
    #: The line's own text ascent/descent (no leading), for the marker raise.
    metric_ascent: float = 0.0
    metric_descent: float = 0.0


def _lv(levels: Sequence[int], i: int, default: int = 0) -> int:
    if 0 <= i < len(levels):
        return levels[i]
    return default


def _resolve_tab_stop(cur_x: float, stops: Sequence[TabStop], content_width: float) -> TabStop:
    """
    Next tab stop strictly past ``cur_x``: the first explicit stop, else the
    next default-interval multiple.
    """
    for s in stops:
        if s.pos_px > cur_x + 0.5:
            return s
    interval = _active_default_tab_stop_px
    pos = (math.floor(cur_x / interval) + 1) * interval
    if pos <= cur_x:
        pos = cur_x + interval
    return TabStop(
        pos_px=min(pos, max(cur_x + 1, content_width)),
        align="left",
        leader="none",
    )


def _tab_image_width_adjustment(runs: Sequence[Run], prefix_length: int) -> float:
    """Replace sentinel advances with image advances in tab-stop measurements."""
    if not runs:
        return 0.0
    font = char_style_to_font(runs[0].style)
    adjustment = 0.0
    offset = 0
    for run in runs:
        length = u16_len(run.text)
        image = run.style.inline_image
        if image is not None and offset + length <= prefix_length:
            adjustment += (0.0 if run.style.hidden else image.width_px) - measure_text_width(
                run.text, font
            )
        offset += length
    return adjustment


def _decimal_prefix_width(runs: Sequence[Run]) -> float:
    """
    Measured with the piece's leading run font; the separator is "." with a ","
    fallback so a thousands comma in ``$1,234.50`` doesn't hijack alignment.
    """
    text = "".join(r.text for r in runs)
    font = char_style_to_font(runs[0].style if runs else _DEFAULT_DECIMAL_STYLE)
    view = _u16_view(text)
    m = view.find(".")
    if m < 0:
        m = view.find(",")
    prefix_length = m + 1 if m >= 0 else len(view)
    return measure_text_width(
        _u16_text_slice(view, 0, m + 1) if m >= 0 else text,
        font,
    ) + _tab_image_width_adjustment(runs, prefix_length)


_DEFAULT_DECIMAL_STYLE: Final = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16.0,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)

#: Paint style for margin line numbers (w:lnNumType) - small, muted, like OOXML.
LINE_NUMBER_STYLE: Final = CharStyle(
    font_family="Georgia, serif",
    font_size_px=12.0,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#9aa0a6",
)

#: Default gap (px) between the line numbers and the text edge when
#: w:distance is absent.
LINE_NUMBER_DISTANCE: Final = 18.0


def _layout_tabbed_segment(
    p: Paragraph,
    seg_runs: Sequence[Run],
    seg_start: int,
    content_width: float,
    first_indent: float,
    line_grid_px: float | None = None,
) -> list[_RawLine]:
    """
    Each tab-delimited piece is positioned at the next tab stop (left/center/
    right/decimal, with optional leaders); the piece's text then WRAPS normally
    - its first line continues from the stop and any overflow flows to new
    full-width lines at the left margin. Returns one RawLine per visual line.
    """
    # Split runs at tab characters into pieces, tracking each piece's global
    # start offset (the separator itself occupies one offset - caret can land
    # between pieces) and the tab stop that positions it. "\x02"/"\x03" are the
    # parser's sentinels for w:ptab (margin-center/right positioned tabs): they
    # carry their own synthesized stop and never consult the paragraph's chain
    # (OOXML semantics); a plain "\t" resolves through the chain as before.
    pieces: list[tuple[tuple[Run, ...], int, TabStop | None]] = []
    cur: list[Run] = []
    piece_start = seg_start
    pending_stop: TabStop | None = None
    pos = seg_start
    for r in seg_runs:
        local = 0
        while True:
            idx = -1
            sep = ""
            for cand in ("\t", "\x02", "\x03"):
                j = r.text.find(cand, local)
                if j >= 0 and (idx < 0 or j < idx):
                    idx = j
                    sep = cand
            if idx < 0:
                break
            piece = r.text[local:idx]
            if piece:
                cur.append(Run(text=piece, style=r.style))
            pos += u16_len(piece)  
            pieces.append((tuple(cur), piece_start, pending_stop))
            pos += 1  # the separator itself occupies one offset
            piece_start = pos
            cur = []
            if sep == "\x02":
                pending_stop = TabStop(pos_px=content_width / 2, align="center")
            elif sep == "\x03":
                pending_stop = TabStop(pos_px=content_width, align="right")
            else:
                pending_stop = None
            local = idx + 1
        rest = r.text[local:]
        if rest:
            cur.append(Run(text=rest, style=r.style))
        pos += u16_len(rest)  
    pieces.append((tuple(cur), piece_start, pending_stop))

    # Cleared stops are removal markers, not real stops - drop them
    # here; they exist only so export can re-emit the clear.
    stops = sorted(
        (t for t in (p.style.tab_stops or ()) if not t.cleared),
        key=lambda t: t.pos_px,
    )
    base_style: CharStyle | None = None
    for r in seg_runs:
        if r.text:
            base_style = r.style
            break
    if base_style is None and p.runs:
        base_style = p.runs[0].style

    out: list[_RawLine] = []

    # The current visual line being assembled.
    cur_frags: list[_RawFrag] = []
    cur_leaders: list[LineLeader] = []
    cur_arrows: list[TabArrow] = []
    cur_x = first_indent
    max_h = 0.0
    max_a = 0.0
    metric_ascent = 0.0
    metric_descent = 0.0
    metric_gap = 0.0
    metric_size = 0.0
    family_gaps: dict[str, float] = {}
    has_non_text_metrics = False
    has_tab = False

    def flush(is_last: bool) -> None:
        nonlocal cur_frags, cur_leaders, cur_arrows, cur_x, max_h, max_a, has_tab
        nonlocal metric_ascent, metric_descent, metric_gap, metric_size
        nonlocal family_gaps, has_non_text_metrics
        if metric_size:
            line_gap = metric_gap
            if (
                not has_non_text_metrics
                and set(family_gaps) == {"Arimo", "Cousine"}
            ):
                line_gap = sum(family_gaps.values())
            natural = metric_ascent + metric_descent + line_gap
            max_h = _line_box_height(p.style, metric_size, natural, line_grid_px)
            max_a = _line_baseline(p.style.text_alignment, max_h, metric_ascent, metric_descent)
        if max_h == 0 and base_style is not None:
            fm = font_metrics(char_style_to_font(base_style))
            natural = float(fm.ascent) + float(fm.descent) + float(fm.gap)
            max_h = _line_box_height(p.style, base_style.font_size_px, natural, line_grid_px)
            max_a = (max_h - natural) / 2 + float(fm.ascent)
        out.append(
            _RawLine(
                frags=cur_frags,
                width=cur_x,
                indent=0.0,  # fragment x is already absolute (tab/indent baked in)
                line_max_width=content_width,
                height=max_h,
                ascent=max_a,
                # A tab-positioned line stays ragged (its manual x must not be
                # re-justified); pure wrapped continuation lines justify normally.
                last_of_segment=is_last or has_tab,
                tabbed=has_tab,
                leaders=cur_leaders or None,
                tab_arrows=cur_arrows or None,
                metric_ascent=metric_ascent,
                metric_descent=metric_descent,
            )
        )
        cur_frags = []
        cur_leaders = []
        cur_arrows = []
        cur_x = 0.0
        max_h = 0.0
        max_a = 0.0
        metric_ascent = 0.0
        metric_descent = 0.0
        metric_gap = 0.0
        metric_size = 0.0
        family_gaps = {}
        has_non_text_metrics = False
        has_tab = False

    for i, (pc_runs, pc_start, override_stop) in enumerate(pieces):
        # Position this piece at its tab stop (relative to the running x cursor).
        # A w:ptab piece carries its own margin-relative override stop; a plain
        # tab resolves through the paragraph's stop chain as before.
        if i > 0:
            stop = (
                override_stop
                if override_stop is not None
                else _resolve_tab_stop(cur_x, stops, content_width)
            )
            align = stop.align or "left"
            piece_text = "".join(r.text for r in pc_runs)
            first_style = pc_runs[0].style if pc_runs else (base_style or _DEFAULT_DECIMAL_STYLE)
            full_w = measure_text_width(
                piece_text, char_style_to_font(first_style)
            ) + _tab_image_width_adjustment(pc_runs, u16_len(piece_text))
            fits = cur_x + full_w <= content_width  # right/center/decimal need one line
            # OOXML clamps a RIGHT stop that lands past the right content edge
            # back to that edge, so a footer's 624px right tab in a 576px body
            # still ends at the edge instead of wrapping into narrow slices
            # ("Page 1 of" / "797"). Center/decimal stops are left alone: no
            # measurement covers them past the edge, and centering on the edge
            # would hang half the piece off it anyway.
            stop_x = (
                min(stop.pos_px, content_width)
                if align == "right"
                else stop.pos_px
            )
            offset = 0.0
            if fits:
                if align == "right":
                    offset = full_w
                elif align == "center":
                    offset = full_w / 2
                elif align == "decimal":
                    offset = _decimal_prefix_width(pc_runs)
            target_x = stop_x - offset
            if target_x < cur_x:
                target_x = cur_x
            leader = stop.leader or "none"
            if leader != "none" and target_x > cur_x + 1 and base_style is not None:
                cur_leaders.append(
                    LineLeader(
                        x1=cur_x,
                        x2=target_x,
                        kind=leader,
                        color=base_style.color,
                        font_size_px=base_style.font_size_px,
                    )
                )
            # Formatting-marks overlay: remember the gap this tab opened ("→").
            cur_arrows.append(TabArrow(x1=cur_x, x2=max(target_x, cur_x)))
            cur_x = target_x
            has_tab = True
        if not pc_runs:
            continue  # empty piece (e.g. text before a leading tab)

        # Lay the piece out with wrapping: first sub-line continues from curX;
        # any overflow opens new full-width lines at the left margin. Use the
        # CJK-split runs the prepare actually saw so itemIndex/offsets stay in sync.
        prep = prepare_run_segment(
            pc_runs, WORD_PARA_WHITE_SPACE,
            compact_fraction=compact_inline_fractions(p.runs),
        )
        pseg = PreparedSegment(
            prepared=prep.prepared, runs=prep.runs, start_offset=pc_start
        )
        run_starts = _seg_run_offsets(prep.runs, pc_start)
        run_cursors = [0] * len(prep.runs)
        cursor: RichInlineCursor | None = None
        first_sub = True
        while True:
            max_w = max(24.0, content_width - (cur_x if first_sub else 0.0))
            bl = _break_next_line(
                p, pseg, max_w, cursor, run_starts, run_cursors, line_grid_px
            )
            if bl is None:
                break
            if not first_sub:
                flush(False)  # previous line complete; piece wrapped to a new line
            shift = cur_x if first_sub else 0.0
            for rf in bl.frags:
                rf.frag.x += shift
                cur_frags.append(rf)
            cur_x = shift + bl.width
            max_h = max(max_h, bl.height)
            max_a = max(max_a, bl.ascent)
            metric_ascent = max(metric_ascent, bl.metric_ascent)
            metric_descent = max(metric_descent, bl.metric_descent)
            metric_gap = max(metric_gap, bl.metric_gap)
            metric_size = max(metric_size, bl.font_size)
            for family, gap in bl.family_gaps.items():
                family_gaps[family] = max(family_gaps.get(family, 0.0), gap)
            has_non_text_metrics = has_non_text_metrics or bl.has_non_text_metrics
            cursor = bl.end
            first_sub = False

    flush(True)
    return out


def _justify_line(frags: Sequence[_RawFrag], slack: float) -> None:
    """
    Distribute ``slack`` px (positive expansion or negative up-to-25%
    compression) across every inter-word space (painted via ctx.word_spacing,
    so the fragment stays one text run) and every absorbed inter-fragment gap.
    Mutates each fragment's x / width / word_spacing_px in place; the caller
    applies any left-edge offset separately.
    """
    if abs(slack) < 1e-6:
        return
    total_gaps = sum(rf.spaces + (1 if rf.had_gap else 0) for rf in frags)
    if total_gaps <= 0:
        return
    extra = slack / total_gaps
    shift = 0.0
    for rf in frags:
        if rf.had_gap:
            shift += extra
        rf.frag.x += shift
        if rf.spaces > 0:
            rf.frag.word_spacing_px = extra
            rf.frag.width += rf.spaces * extra
            shift += rf.spaces * extra


def _paragraph_levels(p: Paragraph) -> list[int] | None:
    """
    Per-code-unit bidi embedding levels over the WHOLE paragraph text (global
    offsets), or None when the paragraph is purely its base direction (the LTR
    fast path AND a pure-Latin RTL paragraph - right-alignment only, handled by
    :func:`solidwriting.layout.bidi.effective_align`).
    """
    base = base_level_for(p.style.direction)
    text_parts: list[str] = []
    text_len = 0
    forced: list[tuple[int, int]] = []
    for r in p.runs:
        start = text_len
        text_parts.append(r.text)
        text_len += u16_len(r.text)  
        if r.style.rtl:
            forced.append((start, text_len))
    text = "".join(text_parts)
    if base == 0 and not forced and not has_rtl_chars(text):
        return None
    lv = levels_for(text, base)
    if lv is None:
        # No strong-RTL characters resolved (e.g. an RTL paragraph of Latin
        # text): alignment alone makes it right-aligned, so only an explicit
        # run `rtl` flag forces any reordering.
        if not forced:
            return None
        levels = [0] * text_len  # base-LTR fill; forced ranges go RTL below
    else:
        # per-code-point entries (BMP-identical) - index with OOB guards.
        levels = list(lv)
    for a, b in forced:
        for i in range(a, b):
            lvl = _lv(levels, i, 0)
            if i < len(levels) and (lvl & 1) == 0:
                levels[i] = lvl + 1
    return levels


def _split_frag_by_level(rf: _RawFrag, levels: Sequence[int]) -> list[_RawFrag]:
    """
    Split a fragment whose model range spans more than one embedding level into
    per-level sub-fragments (each becomes a single-direction text run). Skips
    the collapsed-whitespace case (offsetMap present), tagging the whole
    fragment with its start level. Returns sub-RawFrags in LOGICAL order; only
    the first keeps the gap.
    """
    frag = rf.frag
    s = frag.start_offset
    e = frag.end_offset
    start_level = _lv(levels, s, 0)
    # Keep collapsed-whitespace fragments and field results (PAGE/{page} tokens
    # resolve as ONE fragment by a later post-pass) atomic.
    if frag.offset_map is not None or frag.style.field_id is not None or (
        u16_len(frag.text) != e - s
    ):
        frag.level = start_level
        return [rf]
    # Find level-change boundaries within [s, e).
    bounds: list[int] = [0]
    for i in range(s + 1, e):
        if _lv(levels, i, 0) != _lv(levels, i - 1, 0):
            bounds.append(i - s)
    if len(bounds) == 1:
        frag.level = start_level
        return [rf]
    bounds.append(e - s)
    font = char_style_to_font(frag.style)
    full_w = measure_text_width(frag.text, font) or frag.width
    view = _u16_view(frag.text)
    out: list[_RawFrag] = []
    for k in range(len(bounds) - 1):
        a = bounds[k]
        b = bounds[k + 1]
        sub = _u16_text_slice(view, a, b)
        # Split the measured width proportionally. The stored fragment width
        # includes letter-spacing that the text measurement omits, so the
        # sub-pieces must scale back to the whole. Guard a zero denominator.
        w = (measure_text_width(sub, font) / full_w) * frag.width if full_w > 0 else 0.0
        out.append(
            _RawFrag(
                frag=_Frag(
                    block_id=frag.block_id,
                    start_offset=s + a,
                    end_offset=s + b,
                    text=sub,
                    style=frag.style,
                    x=frag.x,
                    width=w,
                    word_spacing_px=frag.word_spacing_px,
                    offset_map=frag.offset_map,
                    level=_lv(levels, s + a, start_level),
                    equation=frag.equation,
                ),
                had_gap=rf.had_gap if k == 0 else False,
                gap=rf.gap if k == 0 else 0.0,
                spaces=_count_spaces(sub),
            )
        )
    return out


def _bidi_reorder_line(
    frags: list[_RawFrag], levels: Sequence[int]
) -> tuple[list[_RawFrag], float]:
    """
    Reorder a line's fragments into VISUAL (left-to-right) order per UAX#9 L2
    and rebuild their line-local x. Returns the reordered frags and the new
    line width. Pure-LTR lines never reach here (paragraphLevels → None).
    """
    split: list[_RawFrag] = []
    for rf in frags:
        split.extend(_split_frag_by_level(rf, levels))
    order = visual_order([rf.frag.level or 0 for rf in split])
    visual = [split[i] for i in order]
    x = 0.0
    for rf in visual:
        x += rf.gap
        rf.frag.x = x
        x += rf.frag.width
    return visual, x


def _mirror_tabbed_line_rtl(
    rl: _RawLine, levels: Sequence[int] | None, content_width: float
) -> None:
    """
    Reflect a tab-stopped line about the content box for an RTL base direction
    (layoutTabbedSegment always lays stops out in LOGICAL-advance space).
    Reflecting fragments in logical order also yields the correct VISUAL order;
    embedding levels are assigned so caret/hit-testing take the bidi path.
    Mutates ``rl`` in place (frags, width, leaders, tab arrows).
    """
    split: list[_RawFrag] = []
    for rf in rl.frags:
        if levels is not None:
            # splitFragByLevel copies the parent x onto every sub-piece, so
            # re-spread the sub-pieces sequentially across the parent's box
            # before the reflection below.
            x = rf.frag.x
            for sub in _split_frag_by_level(rf, levels):
                sub.frag.x = x
                x += sub.frag.width
                split.append(sub)
        else:
            rf.frag.level = 1  # pure base-direction RTL line - all fragments RTL
            split.append(rf)
    for rf in split:
        rf.frag.x = content_width - rf.frag.x - rf.frag.width
    rl.frags = split
    # The reflected fragments already span the content box anchored at the right
    # edge, so neutralize phase-2 alignment (zero slack means no further shift).
    rl.width = content_width
    if rl.leaders:
        rl.leaders = [
            LineLeader(
                x1=content_width - leader.x2,
                x2=content_width - leader.x1,
                kind=leader.kind,
                color=leader.color,
                font_size_px=leader.font_size_px,
            )
            for leader in rl.leaders
        ]
    if rl.tab_arrows:
        rl.tab_arrows = [
            TabArrow(
                x1=content_width - arrow.x2, x2=content_width - arrow.x1
            )
            for arrow in rl.tab_arrows
        ]


def _marker_first_line_raise(
    line: _RawLine, style: ParaStyle, marker_ascent_px: float
) -> float:
    """Extra height OOXML charges on a numbered paragraph's FIRST line.

    The numbering marker sits on the first line's baseline and OOXML grows that line box so the
    marker's ascent fits above it. Measured on OOXML with 4-32pt markers in Symbol,
    Wingdings, Arial, Calibri, Times New Roman, Cambria and Consolas: the raise is ``marker
    ascent - line ascent``, and a wrapped paragraph's continuation lines keep the plain pitch
    - only the first line grows, pushing its baseline down.
    """
    if marker_ascent_px <= 0.0 or line.metric_ascent <= 0.0:
        return 0.0
    if style.line_rule == "exact":
        return 0.0
    if style.line_rule == "atLeast":
        box_ascent = line.height - line.metric_descent
    else:
        box_ascent = line.metric_ascent
    return max(0.0, marker_ascent_px - box_ascent)


def _has_wp_justification(doc: Document) -> bool:
    """Return True when OOXML ``w:wpJustification`` is enabled in ``compat_legacy_flags``."""
    for name, val in doc.compat_legacy_flags:
        if name == "wpJustification":
            return val is None or val.lower() not in ("0", "false", "off")
    return False


def paragraph_lines(
    p: Paragraph,
    content_width: float,
    cache: PrepareCache,
    marker_overhang: float = 0.0,
    line_grid_px: float | None = None,
    marker_ascent_px: float = 0.0,
    *,
    allow_justify_shrink: bool = False,
) -> tuple[LineBox, ...]:
    segments = cache.get(p)
    lines: list[LineBox] = []
    levels = _paragraph_levels(p)
    direction = p.style.direction

    # break lines per SEGMENT. Fragments are line-LOCAL; justification
    # needs to know each segment's last line (it stays ragged), so alignment is
    # a second pass.
    raw: list[_RawLine] = []

    first = True  # first line of the PARAGRAPH (first-line indent)
    # Index of the last raw line each segment contributed - the segment boundary
    # where a formatting mark lands (¶ for the paragraph's end, ↵ for a soft
    # break between segments).
    seg_last_line: list[int] = []
    for _si, seg in enumerate(segments):
        # A segment with hard tabs becomes one tab-stopped line so the
        # whitespace-collapse path cannot discard the tabs.
        if any(("\t" in r.text or "\x02" in r.text or "\x03" in r.text) for r in seg.runs):
            raw.extend(
                _layout_tabbed_segment(
                    p,
                    seg.runs,
                    seg.start_offset,
                    content_width,
                    (p.style.indent_first_line_px if first else 0.0)
                    + (marker_overhang if first else 0.0),
                    line_grid_px,
                )
            )
            first = False
            seg_last_line.append(len(raw) - 1)
            continue

        run_starts = _seg_run_offsets(seg.runs, seg.start_offset)
        run_cursors = [0] * len(seg.runs)
        cursor: RichInlineCursor | None = None
        produced = False
        consecutive_hyphens = 0
        hyphen_limit = active_consecutive_hyphen_limit()

        while True:
            indent = (p.style.indent_first_line_px if first else 0.0) + (
                marker_overhang if first else 0.0
            )
            line_max_width = content_width - indent
            allow_hyphen = (
                hyphen_limit is None
                or hyphen_limit <= 0
                or consecutive_hyphens < hyphen_limit
            )
            bl = _break_next_line(
                p,
                seg,
                line_max_width,
                cursor,
                run_starts,
                run_cursors,
                line_grid_px,
                allow_soft_hyphen=allow_hyphen,
                allow_justify_shrink=allow_justify_shrink and p.style.align == "justify",
            )
            if bl is None:
                break
            if bl.frags and bl.frags[-1].frag.text.endswith("-"):
                last_f = bl.frags[-1].frag
                # Only count discretionary hyphenations invented by the layout
                # (their offset_map marks the synthetic trailing hyphen).
                if last_f.offset_map is not None:
                    consecutive_hyphens += 1
                else:
                    consecutive_hyphens = 0
            else:
                consecutive_hyphens = 0
            raw.append(
                _RawLine(
                    frags=bl.frags,
                    width=bl.width,
                    indent=indent,
                    line_max_width=line_max_width,
                    height=bl.height,
                    ascent=bl.ascent,
                    last_of_segment=False,
                    metric_ascent=bl.metric_ascent,
                    metric_descent=bl.metric_descent,
                )
            )
            cursor = bl.end
            first = False
            produced = True

        if not produced:
            # Empty segment ("\v" at paragraph end, or "\v\v"): a blank line the
            # caret can land on - its offset is the segment start.
            height, ascent = _empty_line_metrics(p, line_grid_px)
            raw.append(
                _RawLine(
                    frags=[],
                    width=0.0,
                    indent=0.0,
                    line_max_width=content_width,
                    height=height,
                    ascent=ascent,
                    last_of_segment=True,
                    empty_offset=seg.start_offset,
                )
            )
            first = False
        else:
            raw[-1].last_of_segment = True
        seg_last_line.append(len(raw) - 1)

    # Formatting marks: each segment boundary carries a pilcrow (the paragraph's
    # final segment) or a line-break arrow (a soft return separating segments).
    for si, idx in enumerate(seg_last_line):
        if si == len(segments) - 1:
            raw[idx].paragraph_end = True
        else:
            raw[idx].line_break = True

    if raw:
        raise_px = _marker_first_line_raise(raw[0], p.style, marker_ascent_px)
        raw[0].height += raise_px
        raw[0].ascent += raise_px

    # bidi reorder (RTL/mixed only), alignment + justification, boxes.
    align = effective_align(p.style.align, direction)
    rtl_base = base_level_for(direction) == 1
    y = 0.0
    for rl in raw:
        # Tabbed lines bake absolute x at tab stops, so the generic edge-to-edge
        # bidi reorder (which discards those x positions) can't run on them. An
        # RTL paragraph instead REFLECTS the line about the content box.
        if rl.tabbed:
            has_geometry = bool(rl.frags) or bool(rl.leaders) or bool(rl.tab_arrows)
            if rtl_base and has_geometry:
                _mirror_tabbed_line_rtl(rl, levels, content_width)
        elif levels is not None and rl.frags:
            rl.frags, rl.width = _bidi_reorder_line(rl.frags, levels)
        slack = rl.line_max_width - rl.width
        start_x = rl.indent
        if align == "center":
            start_x += slack / 2
        elif align == "right":
            start_x += slack
        # Justify works on the VISUAL fragment order (bidi reorder already ran).
        # A compressed final line (slack < 0) also receives negative word spacing
        # so it fits flush within ``line_max_width``.
        elif align == "justify" and (not rl.last_of_segment or slack < 0):
            _justify_line(rl.frags, slack)
        for rf in rl.frags:
            rf.frag.x += start_x
        leaders: tuple[LineLeader, ...] | None = None
        if rl.leaders:
            leaders = tuple(
                replace(leader, x1=leader.x1 + start_x, x2=leader.x2 + start_x)
                for leader in rl.leaders
            )
        arrows: tuple[TabArrow, ...] | None = None
        if rl.tab_arrows:
            arrows = tuple(
                TabArrow(x1=a.x1 + start_x, x2=a.x2 + start_x) for a in rl.tab_arrows
            )
        lines.append(
            LineBox(
                y=y,
                height=rl.height,
                ascent=rl.ascent,
                fragments=tuple(_freeze_frag(rf.frag) for rf in rl.frags),
                empty_offset=rl.empty_offset,
                leaders=leaders,
                tab_arrows=arrows,
                paragraph_end=True if rl.paragraph_end else None,
                line_break=True if rl.line_break else None,
            )
        )
        y += rl.height

    return tuple(lines)


# ---------------------------------------------------------------------------
# Block flow + pagination (line-level page breaks: a paragraph may span pages).
# OOXML-default break rules: orphan control (≥2 lines stay at the bottom of the
# page where a paragraph starts, else the whole paragraph moves), widow control
# (≥2 lines reach the paragraph's final page), keep-with-next for headings.

ORPHAN_MIN: Final[int] = 2  # min lines kept on the starting page when breaking
WIDOW_MIN: Final[int] = 2  # min lines carried onto the paragraph's last page
TOC_GUTTER: Final[float] = 48.0  # right gutter reserved on TOC entries

# ---------------------------------------------------------------------------
# Sections: a section-break paragraph TERMINATES a section (OOXML sectPr
# placement); blocks after the last break belong to ``doc.section``. Absent
# patch fields inherit from doc.section ("link to previous").

BAND_KEYS: Final[tuple[BandContainer, ...]] = (
    "header",
    "footer",
    "headerFirst",
    "headerEven",
    "footerFirst",
    "footerEven",
)


def header_band_top(s: SectionProps, band_height: float) -> float:
    if s.header_distance_px is not None:
        return s.header_distance_px
    return max(8.0, (s.margin_px.top - band_height) / 2)


def footer_band_top(s: SectionProps, band_height: float) -> float:
    if s.footer_distance_px is not None:
        return s.page_height_px - s.footer_distance_px - band_height
    return (
        s.page_height_px
        - max(8.0, (s.margin_px.bottom - band_height) / 2)
        - band_height
    )


# ---------------------------------------------------------------------------
# place; :func:`_freeze_pb` / :func:`_freeze_page` turn them into the frozen
# :mod:`solidwriting.layout.layout_tree` records at the consumer boundary.


@dataclass(slots=True)
class _Cell:
    """
    ``blocks`` forward-references :class:`_PB` (declared just below); the module
    runs under ``from __future__ import annotations``, so the annotation is a
    lazy string.
    """

    x: float
    y: float
    width: float
    height: float
    origin_row: int
    origin_col: int
    blocks: list[_PB]
    shading: str | None
    borders: CellBorders | None
    content_clip: ClipRect
    rotation: CellRotation | None


@dataclass(slots=True)
class _Row:

    y: float
    height: float
    cells: list[_Cell]


@dataclass(slots=True)
class _Tbl:

    x: float
    y: float
    width: float
    height: float
    rows: list[_Row]
    col_widths: tuple[float, ...]
    bidi_visual: bool | None


@dataclass(slots=True)
class _PB:
    """
    ``lines`` is always a FRESH list (copy-on-place) so the line/table caches
    are never written through by the token-resolution post-pass.
    """

    block_id: str
    x: float
    y: float
    first_line_index: int
    lines: list[LineBox]
    marker: BlockMarker | None = None
    toc: TocDecor | None = None
    image: PlacedImage | None = None
    table: _Tbl | None = None
    equation: PlacedEquation | None = None
    custom: PlacedCustom | None = None
    shape: PlacedShape | None = None
    para_decor: ParaDecor | None = None
    #: Vertical-alignment shift this block has ALREADY received from the
    #: page valign pass. The pass re-applies only the delta (target minus
    #: this), so re-running over restored - or mixed restored/new - pages
    #: never shifts a block twice.
    align_dy: float = 0.0
    #: True paragraph-text length (UTF-16 units) - see PlacedBlock.text_len.
    text_len: int = 0
    hidden_ranges: tuple[tuple[int, int], ...] = ()
    #: Lazily memoized: does this block (or any block inside one of its table
    #: cells) carry an inline PAGE/NUMPAGES field? ``None`` = not scanned yet.
    #: The page-wide token post-pass otherwise re-walks every line and fragment
    #: on every page-count change (measured 1.49M ``line_has_page_field`` calls
    #: / ~1.2s on a 64k-page document, almost all of them field-free). A block's
    #: lines are final before the post-pass runs and adopted blocks keep their
    #: identity across passes, so one scan per block lifetime is enough.
    has_page_field: bool | None = None


@dataclass(slots=True)
class _Pg:

    index: int
    number: int
    blocks: list[_PB]
    width_px: float
    height_px: float
    margin_px: PageMargins
    content_top_px: float
    content_bottom_px: float
    page_color_hex: str | None = None
    page_borders: PageBorders | None = None
    column_separators_x: list[float] | None = None
    footnote_rule_y: float | None = None
    endnote_rule_y: float | None = None
    line_numbers: list[LineNumberLabel] | None = None
    #: Bands are laid out frozen (:func:`_layout_band`) and re-positioned with
    #: :func:`shift_placed`, so header/footer hold ALREADY-FROZEN placed blocks
    #: - unlike ``blocks``, which are working records frozen by
    header: list[PlacedBlock] | None = None
    footer: list[PlacedBlock] | None = None
    header_source: BandContainer | None = None
    footer_source: BandContainer | None = None


def _freeze_cell(c: _Cell) -> PlacedTableCell:
    return PlacedTableCell(
        x=c.x,
        y=c.y,
        width=c.width,
        height=c.height,
        origin_row=c.origin_row,
        origin_col=c.origin_col,
        blocks=tuple(_freeze_pb(b) for b in c.blocks),
        shading=c.shading,
        borders=c.borders,
        content_clip=c.content_clip,
        rotation=c.rotation,
    )


def _freeze_row(r: _Row) -> PlacedTableRow:
    return PlacedTableRow(y=r.y, height=r.height, cells=tuple(_freeze_cell(c) for c in r.cells))


def _freeze_table(t: _Tbl) -> PlacedTable:
    return PlacedTable(
        x=t.x,
        y=t.y,
        width=t.width,
        height=t.height,
        rows=tuple(_freeze_row(r) for r in t.rows),
        col_widths=t.col_widths,
        bidi_visual=t.bidi_visual,
    )


def _freeze_pb(b: _PB) -> PlacedBlock:
    return PlacedBlock(
        block_id=b.block_id,
        x=b.x,
        y=b.y,
        first_line_index=b.first_line_index,
        lines=tuple(b.lines),
        marker=b.marker,
        toc=b.toc,
        image=b.image,
        table=_freeze_table(b.table) if b.table is not None else None,
        equation=b.equation,
        custom=b.custom,
        shape=b.shape,
        para_decor=b.para_decor,
        text_len=b.text_len,
        hidden_ranges=b.hidden_ranges,
    )


def _freeze_page(p: _Pg) -> Page:
    return Page(
        index=p.index,
        number=p.number,
        blocks=tuple(_freeze_pb(b) for b in p.blocks),
        width_px=p.width_px,
        height_px=p.height_px,
        margin_px=p.margin_px,
        content_top_px=p.content_top_px,
        content_bottom_px=p.content_bottom_px,
        page_color_hex=p.page_color_hex,
        page_borders=p.page_borders,
        column_separators_x=tuple(p.column_separators_x) if p.column_separators_x else None,
        footnote_rule_y=p.footnote_rule_y,
        endnote_rule_y=p.endnote_rule_y,
        line_numbers=tuple(p.line_numbers) if p.line_numbers else None,
        header=tuple(p.header) if p.header is not None else None,
        footer=tuple(p.footer) if p.footer is not None else None,
        header_source=p.header_source,
        footer_source=p.footer_source,
    )


# ---------------------------------------------------------------------------
# Measured blocks.
# Measured blocks.


@dataclass(frozen=True, slots=True)
class _MPara:

    block: Paragraph
    lines: tuple[LineBox, ...]
    kind: Literal["para"] = "para"


def _simple_border_pair(
    first: object, second: object, *, collapse_equal_margins: bool = False
) -> bool:
    """Identify a conservative class of adjacent border boxes that can join."""
    if not isinstance(first, _MPara) or not isinstance(second, _MPara):
        return False
    a, b = first.block.style, second.block.style
    borders = a.borders
    zero_margins = a.space_after_px == 0.0 and b.space_before_px == 0.0
    equal_collapsed_margins = (
        collapse_equal_margins
        and a.space_after_px > 0.0
        and a.space_after_px == b.space_before_px
    )
    shaded_horizontal_keep_group = (
        borders is not None
        and borders.top is not None
        and borders.bottom is not None
        and borders.left is None
        and borders.right is None
        and a.shading is not None
        and a.keep_lines_together is True
        and b.keep_lines_together is True
    )
    has_supported_edges = (
        borders is not None
        and all(edge is not None for edge in (borders.top, borders.left, borders.right))
        and (
            borders.bottom is not None
            # OOXML keeps a shaded three-sided border group joined when the
            # explicit bottom edge is absent.
            or a.shading is not None
        )
    ) or shaded_horizontal_keep_group
    return (
        borders is not None
        and borders == b.borders
        and borders.between is None
        and has_supported_edges
        and a.shading == b.shading
        and a.indent_left_px == b.indent_left_px
        and (a.indent_right_px or 0) == (b.indent_right_px or 0)
        and (a.direction == "rtl") == (b.direction == "rtl")
        and (zero_margins or equal_collapsed_margins)
        and not any(
            any(
                (
                    s.keep_with_next, s.list, s.toc_entry,
                    s.page_break_before, s.column_break_before, s.section_break,
                )
            )
            for s in (a, b)
        )
        and (
            shaded_horizontal_keep_group
            or not any(s.keep_lines_together for s in (a, b))
        )
    )


@dataclass(frozen=True, slots=True)
class _MImage:

    block: ImageBlock
    height: float
    kind: Literal["image"] = "image"


@dataclass(frozen=True, slots=True)
class _MShape:

    block: ShapeBlock
    height: float
    kind: Literal["shape"] = "shape"


@dataclass(frozen=True, slots=True)
class _MEquation:

    block: EquationBlock
    box: MathBox
    height: float
    kind: Literal["equation"] = "equation"


@dataclass(frozen=True, slots=True)
class _MCustom:

    block: CustomBlock
    height: float
    kind: Literal["custom"] = "custom"


@dataclass(frozen=True, slots=True)
class _MTable:

    block: TableBlock
    rows: tuple[_MeasuredRow, ...]
    col_widths: tuple[float, ...]
    height: float
    table_width: float
    x_offset: float
    kind: Literal["table"] = "table"


_Measured = _MPara | _MImage | _MShape | _MEquation | _MCustom | _MTable


@dataclass(frozen=True, slots=True)
class _MCPara:

    block: Paragraph
    lines: tuple[LineBox, ...]
    # A nested-table terminator keeps its empty line for caret geometry, but
    # OOXML does not charge that line to the enclosing cell's flow height.
    flow_height_px: float | None = None
    kind: Literal["para"] = "para"


@dataclass(frozen=True, slots=True)
class _MCImage:

    block: ImageBlock
    width: float
    height: float
    kind: Literal["image"] = "image"


@dataclass(frozen=True, slots=True)
class _MCShape:

    block: ShapeBlock
    width: float
    height: float
    kind: Literal["shape"] = "shape"


@dataclass(frozen=True, slots=True)
class _MCEquation:

    block: EquationBlock
    box: MathBox
    width: float
    height: float
    kind: Literal["equation"] = "equation"


@dataclass(frozen=True, slots=True)
class _MCCustom:

    block: CustomBlock
    width: float
    height: float
    kind: Literal["custom"] = "custom"


@dataclass(frozen=True, slots=True)
class _MCTable:

    block: TableBlock
    rows: tuple[_MeasuredRow, ...]
    col_widths: tuple[float, ...]
    height: float
    table_width: float
    x_offset: float
    top_inset_px: float = 0.0
    kind: Literal["table"] = "table"


_MeasuredCellItem = (
    _MCPara | _MCImage | _MCShape | _MCEquation | _MCCustom | _MCTable
)


@dataclass(slots=True)
class _MeasuredCell:

    cell: TableCell
    items: tuple[_MeasuredCellItem, ...]
    height: float
    #: Rendered width - colSpan cells cover several columns.
    width: float
    #: First grid column this cell occupies (accounts for rowspan holes above).
    col_start: int
    #: Vertical merge: rows this cell covers (1 = normal).
    row_span: int
    #: Vertical text (w:textDirection) - laid out UNWRAPPED in a swapped frame.
    rot: Literal["clockwise", "counterclockwise"] | None = None


@dataclass(slots=True)
class _MeasuredRow:

    cells: list[_MeasuredCell]
    height: float = 0.0


@dataclass(frozen=True, slots=True)
class _TableMeasure:

    rows: tuple[_MeasuredRow, ...]
    col_widths: tuple[float, ...]
    height: float
    table_width: float
    x_offset: float


@dataclass(frozen=True, slots=True)
class _MarkerInfo:

    text: str
    style: CharStyle
    hanging_px: float
    suffix: str | None = None
    start_indent_px: float = 0.0


@dataclass(frozen=True, slots=True)
class _CellListCtx:
    """
    ``indent_of`` is the list-level indent (added on top of the cell paragraph's
    own indent); ``markers`` is the shared per-paragraph marker map filled by the
    numbering pass.
    """

    indent_of: Callable[[Paragraph], float]
    markers: dict[str, _MarkerInfo]


EMPTY_LIST_CTX: Final[_CellListCtx] = _CellListCtx(indent_of=lambda _p: 0.0, markers={})


def _marker_ascent_px(marker: _MarkerInfo | None) -> float:
    """Ascent (px) of a list marker's glyph, from the numbering level's face."""
    if marker is None:
        return 0.0
    style = marker.style
    ratio = marker_ascent_ratio(first_family_token(style.font_family))
    if ratio is not None:
        return ratio * float(style.font_size_px)
    return float(font_metrics(char_style_to_font(style)).ascent)


# ---------------------------------------------------------------------------
# Tables: equal column widths, padded cells of stacked paragraphs, atomic on
# the page.

ATOMIC_GAP: Final[float] = 12.0

DEFAULT_CELL_MARGIN: Final[CellMargin] = CellMargin(top=0.0, right=7.2, bottom=0.0, left=7.2)


def _cell_margin(c: TableCell) -> CellMargin:
    return c.margin if c.margin is not None else DEFAULT_CELL_MARGIN


def _table_outer_pad(t: TableBlock) -> float:
    """Side padding the table may add outside the text column.

    OOXML lays a table's cell boxes on the page: the first cell's left margin and
    the last cell's right margin sit outside the column when the table is wider
    than the body text.  The columns themselves are measured including their
    padding, so the solver needs that extra room in its budget.
    """
    for row in t.rows:
        if row.cells:
            return _cell_margin(row.cells[0]).left + _cell_margin(row.cells[-1]).right
    return 0.0


def _is_nested_table_terminator(
    block: Paragraph, previous: object, is_last: bool
) -> bool:
    """Return whether a paragraph is only the structural end mark after a table."""
    style = block.style
    return (
        is_last
        and isinstance(previous, TableBlock)
        and not any(run.text for run in block.runs)
        and style.named_style is None
        and style.space_before_px == 0.0
        and style.space_after_px == 0.0
        and style.space_before_auto is None
        and style.space_after_auto is None
        and style.line_height == 1.0
        and style.line_rule is None
        and style.line_height_px is None
        and style.keep_with_next is None
        and style.keep_lines_together is None
        and style.page_break_before is None
        and style.column_break_before is None
        and style.section_break is None
        and style.list is None
        and style.list_cleared is None
        and style.borders is None
        and style.borders_cleared is None
        and style.shading is None
        and style.shading_cleared is None
    )


# ---------------------------------------------------------------------------
# Autofit (content-driven) column sizing - only exercised when a table's
# widthMode is "autofitContents"/"autofitWindow". The fixed path never touches
# any of this.

#: A very wide line box used for natural-width measurement - effectively
#: unwrapped, with one line per hard break.
AUTOFIT_NATURAL_W: Final[float] = 1_000_000.0

#: Floor a solved column at this px so an empty/degenerate column never collapses.
AUTOFIT_MIN_COL: Final[float] = 16.0

#: Vertical gap around non-paragraph blocks in cells.
CELL_BLOCK_GAP: Final[float] = 4.0

#: The callable every measure/placement path uses to lay a paragraph out at a
#: given width. The optional ``line_grid_px`` is the section's grid line pitch
#: in px (``w:linePitch`` / 15) when the section snaps lines to a document
#: grid, else ``None``; implementations that cannot see a section simply
#: accept and ignore it.
class _GetLines(Protocol):

    def __call__(
        self, p: Paragraph, width: float, line_grid_px: float | None = None
    ) -> tuple[LineBox, ...]: ...

#: A column's content-width demand: ``min`` = it cannot be painted narrower than
#: this without clipping its widest unbreakable token; ``max`` = its natural
#: width if nothing wraps.
_ColMinMax = tuple[float, float]


def _line_content_width(ln: LineBox) -> float:
    w = 0.0
    for f in ln.fragments:
        w += f.width
    return w


def _paragraph_extent(p: Paragraph, get_lines: _GetLines, width: float) -> float:
    m = 0.0
    for ln in get_lines(p, width):
        m = max(m, _line_content_width(ln))
    return m


def _prepared_min_width(segments: Sequence[PreparedSegment]) -> float:
    """Widest unbreakable chunk of a prepared paragraph.

    The line breaker can always split inside a word when its width is pinned to
    one pixel, so measuring at ``1.0`` reports a single grapheme rather than the
    word.  The prepared items carry the real break opportunities: a normal item
    exposes its per-segment widths, while a ``never`` item is atomic.  Autofit
    needs both the widest chunk and this fallback for special runs (images,
    equations, ruby).
    """
    widest = 0.0
    for segment in segments:
        for item in segment.prepared.items:
            if item.break_ == "never":
                width = item.natural_width + item.extra_width
            else:
                inner = max(item.prepared.widths) if item.prepared.widths else 0.0
                width = inner + item.extra_width
            if width > widest:
                widest = width
    return widest


def _total_lines_height(lines: Sequence[LineBox]) -> float:
    h = 0.0
    for ln in lines:
        h += ln.height
    return h


def _block_min_max(
    b: Block,
    list_ctx: _CellListCtx,
    get_lines: _GetLines,
    available: float,
    get_prepared: Callable[[Paragraph], tuple[PreparedSegment, ...]] | None = None,
) -> _ColMinMax:
    if isinstance(b, Paragraph):
        indent = (
            b.style.indent_left_px
            + list_ctx.indent_of(b)
            + (b.style.indent_right_px if b.style.indent_right_px is not None else 0.0)
        )
        min_width = (
            _prepared_min_width(get_prepared(b))
            if get_prepared is not None
            else _paragraph_extent(b, get_lines, 1.0)
        )
        return (
            min_width + indent,
            _paragraph_extent(b, get_lines, AUTOFIT_NATURAL_W) + indent,
        )
    if isinstance(b, ImageBlock):
        # Anchored images are out of flow; in-flow images are unbreakable blocks.
        if b.anchor is not None:
            return 0.0, 0.0
        return b.width_px, b.width_px
    # A drawing shape is an unbreakable box, like an in-flow image.
    if isinstance(b, ShapeBlock):
        return b.width_px, b.width_px
    if isinstance(b, EquationBlock):
        w = _eq_box(b).width
        return w, w
    # A custom block is atomic and flexes to the content width.
    if isinstance(b, CustomBlock):
        return 0.0, 0.0
    cols = _autofit_col_min_max(b, list_ctx, get_lines, available, get_prepared)
    return sum(c[0] for c in cols), sum(c[1] for c in cols)


def _cell_min_max(
    cell: TableCell,
    list_ctx: _CellListCtx,
    get_lines: _GetLines,
    available: float,
    get_prepared: Callable[[Paragraph], tuple[PreparedSegment, ...]] | None = None,
) -> _ColMinMax:
    mgn = _cell_margin(cell)
    pad = mgn.left + mgn.right
    rot = _cell_rotation(cell.text_direction)
    if rot is not None:
        # Vertical-text cell: its column demand is the stack of line heights (the
        # page WIDTH after rotation), independent of the column width - so
        # min equals max. The text LENGTH lands on the row height.
        cross = 0.0
        for b in cell.blocks:
            if isinstance(b, Paragraph):
                cross += (
                    b.style.space_before_px
                    + _total_lines_height(get_lines(b, AUTOFIT_NATURAL_W))
                    + b.style.space_after_px
                )
            elif isinstance(b, ImageBlock):
                if b.anchor is None:
                    cross += b.height_px + CELL_BLOCK_GAP
            elif isinstance(b, ShapeBlock):
                if b.anchor is None:
                    cross += b.height_px + CELL_BLOCK_GAP
            elif isinstance(b, EquationBlock):
                box = _eq_box(b)
                cross += box.ascent + box.descent + CELL_BLOCK_GAP
            elif isinstance(b, CustomBlock):
                cross += _measure_custom(b, available) + CELL_BLOCK_GAP
            else:
                cross += _measure_table(
                    b, available, get_lines, list_ctx, get_prepared
                ).height
                cross += CELL_BLOCK_GAP
        w = cross + pad
        pref_r = cell.preferred_width
        if pref_r is not None:
            pref_px = pref_r.px * available if pref_r.type == "pct" else pref_r.px
            if pref_px > w:
                w = pref_px
        return w, w
    mn = 0.0
    mx = 0.0
    for b in cell.blocks:
        mm = _block_min_max(b, list_ctx, get_lines, available, get_prepared)
        if mm[0] > mn:
            mn = mm[0]
        if mm[1] > mx:
            mx = mm[1]
    mn += pad
    mx += pad
    pref = cell.preferred_width
    if pref is not None:
        # OOXML treats an authored cell width as the column's TARGET, not as a
        # floor: the unbreakable content may force it wider, and page pressure
        # may shrink it toward the content minimum.  Raising ``mn`` here would
        # pin the column at the authored width and hide the real demand.
        # abs: px is literal. pct: px holds the fraction (0..1) of the table
        # width, resolved against the available width (close enough; the exact
        # table width is circular with the solve).
        pref_px = pref.px * available if pref.type == "pct" else pref.px
        mx = max(pref_px, mn)
    return mn, mx


def _distribute_demand(arr: list[float], cols: Sequence[int], demand: float) -> None:
    cur = 0.0
    for c in cols:
        cur += arr[c]
    if demand <= cur:
        return
    extra = demand - cur
    wsum = 0.0
    for c in cols:
        wsum += arr[c] + 1
    for c in cols:
        arr[c] += extra * ((arr[c] + 1) / wsum)


_AUTOFIT_MEMO_MAX: Final[int] = 128
_AUTOFIT_MEMO: dict[
    tuple[int, int, int, float],
    tuple[TableBlock, _CellListCtx, _GetLines, list[_ColMinMax]],
] = {}


def _autofit_col_min_max(
    t: TableBlock,
    list_ctx: _CellListCtx,
    get_lines: _GetLines,
    available: float,
    get_prepared: Callable[[Paragraph], tuple[PreparedSegment, ...]] | None = None,
) -> list[_ColMinMax]:
    ncols = len(effective_fractions(t))
    memo_key = (id(t), id(list_ctx), id(get_lines), round(available, 2))
    cached = _AUTOFIT_MEMO.get(memo_key)
    if cached is not None and cached[0] is t and cached[1] is list_ctx and cached[2] is get_lines:
        return cached[3]
    col_min = [0.0] * ncols
    col_max = [0.0] * ncols
    spans: list[tuple[list[int], _ColMinMax]] = []
    rows_remaining = [0] * ncols
    for row in t.rows:
        col = row.grid_before or 0  # grid columns before this row's cells stay empty
        for cell in row.cells:
            while col < ncols and rows_remaining[col] > 0:
                col += 1
            span = max(1, cell.col_span if cell.col_span is not None else 1)
            row_span = max(1, cell.row_span if cell.row_span is not None else 1)
            col_start = col
            mm = _cell_min_max(cell, list_ctx, get_lines, available, get_prepared)
            if span == 1:
                if col_start < ncols:
                    if mm[0] > col_min[col_start]:
                        col_min[col_start] = mm[0]
                    if mm[1] > col_max[col_start]:
                        col_max[col_start] = mm[1]
            else:
                cols = [col_start + k for k in range(span) if col_start + k < ncols]
                if cols:
                    spans.append((cols, mm))
            if row_span > 1:
                for k in range(span):
                    if col_start + k < ncols:
                        rows_remaining[col_start + k] = row_span
            col = col_start + span
        for c in range(ncols):
            if rows_remaining[c] > 0:
                rows_remaining[c] -= 1
    # Narrower spans first, so a 2-col span settles before a 3-col span layered on it.
    spans.sort(key=lambda s: len(s[0]))
    for cols, mm in spans:
        _distribute_demand(col_min, cols, mm[0])
        _distribute_demand(col_max, cols, mm[1])
    out: list[_ColMinMax] = []
    for c in range(ncols):
        mn = max(AUTOFIT_MIN_COL, col_min[c])
        out.append((mn, max(mn, col_max[c])))
    if len(_AUTOFIT_MEMO) >= _AUTOFIT_MEMO_MAX:
        _AUTOFIT_MEMO.clear()
    _AUTOFIT_MEMO[memo_key] = (t, list_ctx, get_lines, out)
    return out


def _solve_columns(
    per_col: Sequence[_ColMinMax],
    available: float,
    mode: Literal["autofitContents", "autofitWindow"],
) -> list[float]:
    ncols = len(per_col)
    if ncols == 0:
        return []
    mn = [c[0] for c in per_col]
    mx = [c[1] for c in per_col]
    sum_min = sum(mn)
    sum_max = sum(mx)
    if sum_max <= available:
        if mode == "autofitWindow":
            slack = available - sum_max
            wsum = sum_max if sum_max > 0 else ncols
            return [m + slack * ((m if sum_max > 0 else 1) / wsum) for m in mx]
        return list(mx)
    if sum_min < available:
        slack = available - sum_min
        span = sum_max - sum_min
        if span > 0:
            return [lo + slack * ((mx[i] - lo) / span) for i, lo in enumerate(mn)]
        return [lo + slack / ncols for lo in mn]
    # Even the unbreakable chunks overflow the page. OOXML shrinks every column
    # in proportion to its minimum and lets the line breaker split the longest
    # chunks at character boundaries, so the table never exceeds the page.
    if sum_min > 0:
        scale = available / sum_min
        return [lo * scale for lo in mn]
    return list(mn)


def _cell_rotation(
    dir_: Literal["lrTb", "tbRl", "btLr", "lrTbV", "tbRlV", "tbLrV"] | None,
) -> Literal["clockwise", "counterclockwise"] | None:
    if dir_ in ("tbRl", "tbRlV", "tbLrV"):
        return "clockwise"
    if dir_ == "btLr":
        return "counterclockwise"
    return None


def _cell_rot_angle(
    rot: Literal["clockwise", "counterclockwise"],
) -> float:
    return math.pi / 2 if rot == "clockwise" else -math.pi / 2


def resolve_table_width(
    pref: TablePreferredWidth | None, content_width: float, ncols: int
) -> float:
    if pref is None:
        return content_width
    floor = min(content_width, max(1, ncols) * 24)  # never below ~24px/col
    if pref.type == "pct":
        raw = (pref.value / 100.0) * content_width
        return max(floor, min(content_width, raw))
    # OOXML lays an authored (non-percent) width out exactly as written, even
    # past the content box (charter APPENDIX tables exceed the margin span by
    # a few points); only percent widths stay capped at the box.
    return max(floor, pref.value)


def _table_align_offset(
    align: Literal["left", "center", "right"] | None,
    content_width: float,
    table_width: float,
) -> float:
    slack = content_width - table_width
    if align == "center":
        # Signed slack: a table wider than its band centers with equal overflow
        # on both sides (OOXML centers both exactly on the box
        # at 297.5pt even though each is wider than the 415pt content span).
        return slack / 2
    if slack <= 0:
        return 0.0
    return slack if align == "right" else 0.0


def _measure_table(
    t: TableBlock,
    content_width: float,
    get_lines: _GetLines,
    list_ctx: _CellListCtx,
    get_prepared: Callable[[Paragraph], tuple[PreparedSegment, ...]] | None = None,
) -> _TableMeasure:
    mode = t.width_mode if t.width_mode is not None else "fixed"
    col_widths: list[float]
    if mode == "fixed":
        fracs = effective_fractions(t)
        # A preferred width shrinks the whole grid (columns keep their
        # proportions); absent, the table spans the full content width.
        target = resolve_table_width(t.preferred_width, content_width, len(fracs))
        col_widths = [f * target for f in fracs]
    else:
        # Content-driven: measure each cell's min/max, solve the grid, THEN run
        # the height pass below at the solved widths.
        per_col = _autofit_col_min_max(t, list_ctx, get_lines, content_width, get_prepared)
        # OOXML lets an autofit table use the outer cell margins on top of the
        # text column.  A table whose cells carry 5.4pt of side padding spans
        # 5.4pt into each margin (the MIME table measures 442.8pt on a 432pt
        # column).  autofitWindow keeps filling exactly the content box.
        available = content_width
        if mode == "autofitContents":
            available += _table_outer_pad(t)
        col_widths = _solve_columns(per_col, available, mode)
    ncols = len(col_widths)

    # Grid walk: rows_remaining[c] > 0 means column c is still covered by a
    # rowspan started in an earlier row, so this row has a "hole" there and its
    # cells shift right past it (table column assignment).
    rows_remaining = [0] * ncols
    measured_rows: list[_MeasuredRow] = []
    for row in t.rows:
        col = row.grid_before or 0  # grid columns before this row's cells stay empty
        cells: list[_MeasuredCell] = []
        for cell in row.cells:
            while col < ncols and rows_remaining[col] > 0:
                col += 1
            span = max(1, cell.col_span if cell.col_span is not None else 1)
            row_span = max(1, cell.row_span if cell.row_span is not None else 1)
            col_start = col
            width = 0.0
            for k in range(span):
                idx = col + k
                if idx < ncols:
                    width += col_widths[idx]
                elif ncols > 0:
                    width += col_widths[ncols - 1]
                else:
                    width += 40.0
            if row_span > 1:
                for k in range(span):
                    if col + k < ncols:
                        rows_remaining[col + k] = row_span
            col += span
            mgn = _cell_margin(cell)
            inner_width = max(8.0, width - mgn.left - mgn.right)
            rot = _cell_rotation(cell.text_direction)
            if rot is not None:
                # Vertical-text cell: lay every paragraph out UNWRAPPED - after
                # the 90° rotation the laid-out text LENGTH becomes the cell's
                # content HEIGHT (`flow`); the stack of line heights becomes the
                # cell's content WIDTH (the column demand - see cellMinMax).
                flow = 0.0
                rot_items: list[_MeasuredCellItem] = []
                for b in cell.blocks:
                    if isinstance(b, Paragraph):
                        lines = get_lines(b, AUTOFIT_NATURAL_W)
                        w = 0.0
                        for ln in lines:
                            w = max(w, _line_content_width(ln))
                        extra = (
                            b.style.indent_right_px
                            if b.style.indent_right_px is not None
                            else 0.0
                        )
                        flow = max(
                            flow,
                            w + b.style.indent_left_px + list_ctx.indent_of(b) + extra,
                        )
                        rot_items.append(_MCPara(block=b, lines=lines))
                    elif isinstance(b, ImageBlock):
                        if b.anchor is None:
                            flow = max(flow, b.width_px + CELL_BLOCK_GAP)
                        rot_items.append(
                            _MCImage(block=b, width=b.width_px, height=b.height_px)
                        )
                    elif isinstance(b, ShapeBlock):
                        if b.anchor is None:
                            flow = max(flow, b.width_px + CELL_BLOCK_GAP)
                        rot_items.append(
                            _MCShape(block=b, width=b.width_px, height=b.height_px)
                        )
                    elif isinstance(b, EquationBlock):
                        box = _eq_box(b)
                        flow = max(flow, box.width + CELL_BLOCK_GAP)
                        rot_items.append(
                            _MCEquation(
                                block=b,
                                box=box,
                                width=box.width,
                                height=box.ascent + box.descent,
                            )
                        )
                    elif isinstance(b, CustomBlock):
                        ch = _measure_custom(b, inner_width)
                        flow = max(flow, inner_width + CELL_BLOCK_GAP)
                        rot_items.append(
                            _MCCustom(block=b, width=inner_width, height=ch)
                        )
                    else:
                        m = _measure_table(
                            b, inner_width, get_lines, list_ctx, get_prepared
                        )
                        flow = max(flow, m.table_width + CELL_BLOCK_GAP)
                        rot_items.append(
                            _MCTable(
                                block=b,
                                rows=m.rows,
                                col_widths=m.col_widths,
                                height=m.height,
                                table_width=m.table_width,
                                x_offset=m.x_offset,
                            )
                        )
                cells.append(
                    _MeasuredCell(
                        cell=cell,
                        items=tuple(rot_items),
                        height=flow + mgn.top + mgn.bottom,
                        width=width,
                        col_start=col_start,
                        row_span=row_span,
                        rot=rot,
                    )
                )
                continue
            h = 0.0
            prev_after = 0.0
            items: list[_MeasuredCellItem] = []
            cell_blocks = cell.blocks
            for block_index, b in enumerate(cell_blocks):
                if isinstance(b, Paragraph):
                    # Wrap at the cell's inner width minus the paragraph's own
                    # left/right indent and the list-level indent - mirroring the
                    # body wrap width (box.width - indentOf - rightIndentOf).
                    right = (
                        b.style.indent_right_px
                        if b.style.indent_right_px is not None
                        else 0.0
                    )
                    avail = (
                        inner_width
                        - b.style.indent_left_px
                        - list_ctx.indent_of(b)
                        - right
                    )
                    lines = get_lines(b, max(8.0, avail))
                    structural_end = _is_nested_table_terminator(
                        b,
                        cell_blocks[block_index - 1] if block_index else None,
                        block_index == len(cell_blocks) - 1,
                    )
                    flow_height_px = (
                        0.0 if structural_end else _total_lines_height(lines)
                    )
                    # OOXML's row height folds in EVERY paragraph's space-before, the first
                    # included: the charter's Revision History rows measure 32pt against TOC1
                    # spacing-before 360tw (18pt) + a 14.25pt line, and the cell's text sits
                    # 18pt below the row's top edge in OOXML's own PDF. The earlier "OOXML skips
                    # the first space-before" reading came from a table whose paragraphs all
                    # carried a zero before, so the branch never fired either way; space-after
                    # of the last paragraph still lands in the row height (29.0 vs 29.2
                    # measurement) and docDefaults-only spacing never reaches a cell (zeroed
                    sb = b.style.space_before_px
                    h += (
                        max(0.0, sb - prev_after)
                        + flow_height_px
                        + b.style.space_after_px
                    )
                    prev_after = b.style.space_after_px
                    items.append(
                        _MCPara(
                            block=b,
                            lines=lines,
                            flow_height_px=0.0 if structural_end else None,
                        )
                    )
                elif isinstance(b, ImageBlock):
                    if b.anchor is None:
                        # Photo-grid cells: scale wide images down to the cell's
                        # inner width (the renderer never upscales).
                        scale = min(1.0, inner_width / max(1.0, b.width_px))
                        h += b.height_px * scale + CELL_BLOCK_GAP
                        prev_after = 0.0
                        items.append(
                            _MCImage(
                                block=b,
                                width=b.width_px * scale,
                                height=b.height_px * scale,
                            )
                        )
                    else:
                        items.append(
                            _MCImage(block=b, width=b.width_px, height=b.height_px)
                        )
                elif isinstance(b, ShapeBlock):
                    if b.anchor is None:
                        scale = min(1.0, inner_width / max(1.0, b.width_px))
                        h += b.height_px * scale + CELL_BLOCK_GAP
                        prev_after = 0.0
                        items.append(
                            _MCShape(
                                block=b,
                                width=b.width_px * scale,
                                height=b.height_px * scale,
                            )
                        )
                    else:
                        items.append(
                            _MCShape(block=b, width=b.width_px, height=b.height_px)
                        )
                elif isinstance(b, EquationBlock):
                    box = _eq_box(b)
                    hh = box.ascent + box.descent
                    h += hh + CELL_BLOCK_GAP
                    prev_after = 0.0
                    items.append(
                        _MCEquation(block=b, box=box, width=box.width, height=hh)
                    )
                elif isinstance(b, CustomBlock):
                    ch = _measure_custom(b, inner_width)
                    h += ch + CELL_BLOCK_GAP
                    prev_after = 0.0
                    items.append(_MCCustom(block=b, width=inner_width, height=ch))
                else:
                    m = _measure_table(
                        b, inner_width, get_lines, list_ctx, get_prepared
                    )  # nested
                    # OOXML leaves about3pt above a nested table at the start of
                    # a cell (measured in Part3 Tables19/20), in addition to the
                    # existing clearance after it.
                    top_inset_px = CELL_BLOCK_GAP if block_index == 0 else 0.0
                    h += top_inset_px + m.height + CELL_BLOCK_GAP
                    prev_after = 0.0
                    items.append(
                        _MCTable(
                            block=b,
                            rows=m.rows,
                            col_widths=m.col_widths,
                            height=m.height,
                            table_width=m.table_width,
                            x_offset=m.x_offset,
                            top_inset_px=top_inset_px,
                        )
                    )
            cells.append(
                _MeasuredCell(
                    cell=cell,
                    items=tuple(items),
                    height=h + mgn.top + mgn.bottom,
                    width=width,
                    col_start=col_start,
                    row_span=row_span,
                    rot=None,
                )
            )
        for c in range(ncols):
            if rows_remaining[c] > 0:
                rows_remaining[c] -= 1
        measured_rows.append(_MeasuredRow(cells=cells, height=0.0))

    # Row heights: single-row cells fix their row; a rowspan cell only forces
    # extra height (added to its last row) when its content exceeds the rows it
    # covers.
    row_height = [
        max(
            [0.0]
            + [c.height for c in r.cells if c.row_span == 1]
        )
        for r in measured_rows
    ]
    # OOXML folds each row's bottom border into that row's height. The border is
    # shared with the next row's top edge, so it is charged once, not twice:
    # the sample document's 1pt grid lines make every body row 1pt taller and
    # the 2.25pt first-row rule adds 2.25pt to the header row.
    for ri, row in enumerate(t.rows):
        border = 0.0
        for cell in row.cells:
            bottom = cell.borders.bottom if cell.borders is not None else None
            if bottom is not None and bottom.width_px > border:
                border = bottom.width_px
        row_height[ri] += border
    # Fixed/min row height (w:trHeight): "atLeast" grows the row to the height
    # floor; "exact" pins it (content taller than the box is clipped at paint).
    for ri, row in enumerate(t.rows):
        rh = row.props.height if row.props is not None else None
        if rh is None:
            continue
        row_height[ri] = rh.value if rh.rule == "exact" else max(row_height[ri], rh.value)
    for ri, r in enumerate(measured_rows):
        for mc in r.cells:
            if mc.row_span <= 1:
                continue
            end_r = min(len(measured_rows) - 1, ri + mc.row_span - 1)
            span_h = 0.0
            for rr in range(ri, end_r + 1):
                span_h += row_height[rr]
            if mc.height > span_h:
                # An exact-height row (w:trHeight w:hRule="exact") is pinned and
                # cannot grow to absorb vertically merged cell overflow; grow the
                # last non-exact row in the span if one exists, otherwise clip.
                grow_r: int | None = None
                for rr in range(end_r, ri - 1, -1):
                    rr_props = t.rows[rr].props
                    rr_rh = rr_props.height if rr_props is not None else None
                    if rr_rh is None or rr_rh.rule != "exact":
                        grow_r = rr
                        break
                if grow_r is not None:
                    row_height[grow_r] += mc.height - span_h
    for ri, r in enumerate(measured_rows):
        r.height = row_height[ri]

    # Fixed tables render at exactly the box width (fractions sum to 1); autofit
    # tables render at the solved column total.
    table_width = (
        content_width
        if mode == "fixed" and t.preferred_width is None
        else sum(col_widths)
    )
    # Alignment only has room to act when the table is narrower than its band
    # (center keeps working past that edge with signed slack); a table indent
    # (w:tblInd) shifts left/right tables right ON TOP of that, but OOXML ignores
    # tblInd for a CENTERED table (charter APPENDIX: COM shows pure centering,
    # the -1329twips indent never moves the centered box).
    indent = t.indent_px if t.indent_px is not None else 0.0
    align_offset = _table_align_offset(t.align, content_width, table_width)
    x_offset = align_offset if t.align == "center" else align_offset + indent
    return _TableMeasure(
        rows=tuple(measured_rows),
        col_widths=tuple(col_widths),
        height=sum(row_height),
        table_width=table_width,
        x_offset=x_offset,
    )


def _safe_divide(a: float, b: float) -> float:
    if b == 0.0:
        if a == 0.0:
            return math.nan
        return math.inf if a > 0 else -math.inf
    return a / b


def _anchored_image_payload(img: ImageBlock, anchor: ImageAnchor) -> PlacedImage:
    return PlacedImage(
        src=img.src,
        width=img.width_px,
        height=img.height_px,
        z=anchor.z if anchor.z is not None else 0,
        crop=img.crop if img.crop else None,
        rotation=img.rotation if img.rotation else None,
        behind=True if anchor.behind else None,
        front=None if anchor.behind else True,
    )


def _placed_note_image(img: ImageBlock, x: float, y: float, width: float) -> _PB:
    """Place an atomic in-flow note image in the note's indented content box."""
    slack = width - img.width_px
    if img.align == "center":
        x += slack / 2
    elif img.align == "right":
        x += slack
    return _PB(
        block_id=img.id,
        x=x,
        y=y,
        first_line_index=0,
        lines=[],
        image=PlacedImage(
            src=img.src,
            width=img.width_px,
            height=img.height_px,
            crop=img.crop,
            rotation=img.rotation,
        ),
    )


def _split_paragraph_row(
    row: _MeasuredRow, limit: float
) -> tuple[_MeasuredRow, _MeasuredRow] | None:
    """Split a simple paragraph-only row at a line boundary.

    OOXML lets a row break across a page unless ``w:cantSplit`` is set: the
    lines that fit stay on the current page and the rest continue on the next.
    The split is only taken for rows whose cells hold one paragraph and no
    row span, vertical text, or cell top/bottom padding - the shape the row
    breaker can cut without moving a paragraph's spacing or a nested object.
    """
    if limit <= 0.0 or row.height <= limit:
        return None
    shaped: list[tuple[_MeasuredCell, _MCPara]] = []
    for mc in row.cells:
        if mc.row_span > 1 or mc.rot is not None:
            return None
        mgn = _cell_margin(mc.cell)
        if mgn.top or mgn.bottom:
            return None
        if len(mc.items) != 1 or not isinstance(mc.items[0], _MCPara):
            return None
        item = mc.items[0]
        if item.block.style.space_before_px or not item.lines:
            return None
        shaped.append((mc, item))
    if not shaped:
        return None
    # The tallest cell decides where the page's line grid ends; every other
    # cell contributes the lines that end at or above that boundary.
    _, dominant = max(shaped, key=lambda pair: pair[0].height)
    top_h = 0.0
    running = 0.0
    for line in dominant.lines:
        running += line.height
        if running <= limit + 0.01:
            top_h = running
        else:
            break
    if top_h <= 0.0:
        return None
    dominant_lines_h = sum(line.height for line in dominant.lines)
    if top_h >= dominant_lines_h - 0.01:
        return None
    top_cells: list[_MeasuredCell] = []
    bottom_cells: list[_MeasuredCell] = []
    for mc, item in shaped:
        keep = 0
        used = 0.0
        for line in item.lines:
            if used + line.height > top_h + 0.01:
                break
            used += line.height
            keep += 1
        if keep == 0:
            return None
        top_item = replace(item, lines=item.lines[:keep])
        bottom_item = replace(item, lines=item.lines[keep:])
        top_cells.append(replace(mc, items=(top_item,), height=top_h))
        bottom_cells.append(
            replace(mc, items=(bottom_item,), height=row.height - top_h)
        )
    return (
        _MeasuredRow(cells=top_cells, height=top_h),
        _MeasuredRow(cells=bottom_cells, height=row.height - top_h),
    )


def _place_table(
    t: TableBlock,
    rows: Sequence[_MeasuredRow],
    col_widths: Sequence[float],
    x: float,
    y: float,
    width: float,
    first_row_index: int,
    list_ctx: _CellListCtx,
    compat_spacing: bool = False,
) -> _PB:
    # Cumulative grid-column x offsets, so a cell lands at its colStart regardless
    # of rowspan holes in this row; and cumulative row y within the chunk, so a
    # rowspan cell's height = the sum of the rows it covers.
    col_x = [0.0]
    for w in col_widths:
        col_x.append(col_x[-1] + w)
    row_y = [y]
    for row in rows:
        row_y.append(row_y[-1] + row.height)
    # RTL visual column order (w:bidiVisual): mirror each cell's left edge about
    # the grid so grid column 0 paints at the right.
    grid_width = col_x[-1]

    placed_rows: list[_Row] = []
    for lr, row in enumerate(rows):
        ry = row_y[lr]
        cells: list[_Cell] = []
        for mc in row.cells:
            cx_start = col_x[mc.col_start] if mc.col_start < len(col_x) else col_x[-1]
            cx = x + (
                grid_width - cx_start - mc.width if t.bidi_visual else cx_start
            )
            end_lr = min(len(rows) - 1, lr + mc.row_span - 1)
            cell_height = row_y[end_lr + 1] - ry
            blocks: list[_PB] = []
            mgn = _cell_margin(mc.cell)
            inner_width = mc.width - mgn.left - mgn.right
            if mc.rot is not None:
                # Vertical-text cell: place the blocks in a LOCAL (pre-rotation)
                # frame whose local x-axis is the text-advance direction and
                # local y-axis is the stacked lines. paint/geometry map
                # local→page via translate(origin)+rotate(angle).
                inner_h = cell_height - mgn.top - mgn.bottom
                angle = _cell_rot_angle(mc.rot)
                origin_x = (
                    cx + mgn.left + inner_width
                    if mc.rot == "clockwise"
                    else cx + mgn.left
                )
                origin_y = (
                    ry + mgn.top
                    if mc.rot == "clockwise"
                    else ry + mgn.top + inner_h
                )
                ly = 0.0  # local stack axis (→ page width after rotation)
                prev_after_v = 0.0
                for it in mc.items:
                    if isinstance(it, _MCPara):
                        # Same collapse as the horizontal cell path (measure
                        # pass): gap = after + max(0, before - after).
                        ly += max(
                            0.0, it.block.style.space_before_px - prev_after_v
                        )
                        prev_after_v = it.block.style.space_after_px
                        lx = it.block.style.indent_left_px + list_ctx.indent_of(
                            it.block
                        )
                        para = _PB(
                            block_id=it.block.id,
                            x=lx,
                            y=ly,
                            first_line_index=0,
                            lines=list(it.lines),
                            text_len=sum(u16_len(r.text) for r in it.block.runs),
                            hidden_ranges=hidden_run_ranges(it.block.runs),
                        )
                        # Carry list markers and paragraph shading/border the same
                        # as the horizontal path - they're painted under the cell's
                        # rotation transform.
                        marker = list_ctx.markers.get(it.block.id)
                        if marker is not None:
                            para.marker = BlockMarker(
                                text=marker.text,
                                style=marker.style,
                                x=max(0.0, lx - marker.hanging_px),
                            )
                        right = (
                            it.block.style.indent_right_px
                            if it.block.style.indent_right_px is not None
                            else 0.0
                        )
                        cell_decor = _para_decor_for(
                            it.block.style,
                            inner_h
                            - it.block.style.indent_left_px
                            - list_ctx.indent_of(it.block)
                            - right,
                            _total_lines_height(it.lines),
                        )
                        if cell_decor is not None:
                            para.para_decor = cell_decor
                        blocks.append(para)
                        ly += _total_lines_height(it.lines) + it.block.style.space_after_px
                    elif isinstance(it, _MCImage):
                        anchor = it.block.anchor
                        if anchor is not None:
                            # Anchored image: positioned from the cell's content
                            # origin by its offsets; does NOT advance the stack.
                            blocks.append(
                                _PB(
                                    block_id=it.block.id,
                                    x=anchor.offset_x_px,
                                    y=anchor.offset_y_px,
                                    first_line_index=0,
                                    lines=[],
                                    image=_anchored_image_payload(it.block, anchor),
                                )
                            )
                            continue
                        blocks.append(
                            _PB(
                                block_id=it.block.id,
                                x=0.0,
                                y=ly,
                                first_line_index=0,
                                lines=[],
                                image=PlacedImage(
                                    src=it.block.src,
                                    width=it.width,
                                    height=it.height,
                                    rotation=(
                                        it.block.rotation if it.block.rotation else None
                                    ),
                                ),
                            )
                        )
                        ly += it.height + CELL_BLOCK_GAP
                    elif isinstance(it, _MCEquation):
                        blocks.append(
                            _PB(
                                block_id=it.block.id,
                                x=0.0,
                                y=ly,
                                first_line_index=0,
                                lines=[],
                                equation=PlacedEquation(
                                    box=it.box,
                                    width=it.width,
                                    height=it.height,
                                    baseline=it.box.ascent,
                                ),
                            )
                        )
                        ly += it.height + CELL_BLOCK_GAP
                    elif isinstance(it, _MCCustom):
                        blocks.append(
                            _PB(
                                block_id=it.block.id,
                                x=0.0,
                                y=ly,
                                first_line_index=0,
                                lines=[],
                                custom=PlacedCustom(
                                    custom_type=it.block.custom_type,
                                    data=it.block.data,
                                    width=it.width,
                                    height=it.height,
                                ),
                            )
                        )
                        ly += it.height + CELL_BLOCK_GAP
                    elif isinstance(it, _MCShape):
                        s_anchor = it.block.anchor
                        if s_anchor is not None:
                            ps = _placed_shape_of(it.block, compat_spacing=compat_spacing)
                            ps = replace(
                                ps,
                                z=s_anchor.z if s_anchor.z is not None else 0,
                                behind=True if s_anchor.behind else None,
                                front=None if s_anchor.behind else True,
                            )
                            blocks.append(
                                _PB(
                                    block_id=it.block.id,
                                    x=s_anchor.offset_x_px,
                                    y=s_anchor.offset_y_px,
                                    first_line_index=0,
                                    lines=[],
                                    shape=ps,
                                )
                            )
                            continue
                        blocks.append(
                            _PB(
                                block_id=it.block.id,
                                x=0.0,
                                y=ly,
                                first_line_index=0,
                                lines=[],
                                shape=_placed_shape_of(
                                    it.block, it.width, it.height, compat_spacing
                                ),
                            )
                        )
                        ly += it.height + CELL_BLOCK_GAP
                    else:
                        blocks.append(
                            _place_table(
                                it.block,
                                it.rows,
                                it.col_widths,
                                it.x_offset,
                                ly,
                                it.table_width,
                                0,
                                list_ctx,
                                compat_spacing,
                            )
                        )
                        ly += it.height + CELL_BLOCK_GAP
                cells.append(
                    _Cell(
                        x=cx,
                        y=ry,
                        width=mc.width,
                        height=cell_height,
                        origin_row=first_row_index + lr,
                        origin_col=mc.col_start,
                        blocks=blocks,
                        shading=mc.cell.shading,
                        borders=mc.cell.borders,
                        content_clip=ClipRect(
                            x=cx + mgn.left,
                            y=ry,
                            width=inner_width,
                            height=cell_height,
                        ),
                        rotation=CellRotation(
                            angle=angle, origin_x=origin_x, origin_y=origin_y
                        ),
                    )
                )
                continue
            # Vertical alignment: by default content hugs the top. For
            # center/bottom, offset the whole block stack by the slack between
            # the content height (mc.height already folds in the cell margins)
            # and the cell's painted box.
            v_align = mc.cell.v_align
            v_slack = (
                max(0.0, cell_height - mc.height)
                if v_align in ("center", "bottom")
                else 0.0
            )
            if v_align == "center":
                v_offset = v_slack / 2
            elif v_align == "bottom":
                v_offset = v_slack
            else:
                v_offset = 0.0
            py = ry + mgn.top + v_offset
            prev_after = 0.0
            for it in mc.items:
                if isinstance(it, _MCPara):
                    # The first paragraph's space-before sizes AND paints the
                    # cell's opening (charter COM: the text sits 18.25pt below
                    # the row's top edge); between consecutive paragraphs the
                    # spacing collapses exactly like the body's
                    # word_space_before: gap = max(prev after, before), never
                    # the sum - the charter's 3x-"Etc." row strands sit 57.9px
                    # apart in OOXML against a sum's 62.0px. The last
                    # paragraph's space-after still stands (mirror the measure
                    # pass).
                    py += max(
                        0.0, it.block.style.space_before_px - prev_after
                    )
                    prev_after = it.block.style.space_after_px
                    # List paragraphs shift right by the list indent; the marker
                    # hangs in that indent, clamped inside the cell's left padding.
                    lx = (
                        cx
                        + mgn.left
                        + it.block.style.indent_left_px
                        + list_ctx.indent_of(it.block)
                    )
                    para = _PB(
                        block_id=it.block.id,
                        x=lx,
                        y=py,
                        first_line_index=0,
                        lines=list(it.lines),  # line.y is already block-relative
                        text_len=sum(u16_len(r.text) for r in it.block.runs),
                        hidden_ranges=hidden_run_ranges(it.block.runs),
                    )
                    marker = list_ctx.markers.get(it.block.id)
                    if marker is not None:
                        para.marker = BlockMarker(
                            text=marker.text,
                            style=marker.style,
                            x=max(cx + 1, lx - marker.hanging_px),
                        )
                    right = (
                        it.block.style.indent_right_px
                        if it.block.style.indent_right_px is not None
                        else 0.0
                    )
                    cell_decor = _para_decor_for(
                        it.block.style,
                        inner_width
                        - it.block.style.indent_left_px
                        - list_ctx.indent_of(it.block)
                        - right,
                        _total_lines_height(it.lines),
                    )
                    if cell_decor is not None:
                        para.para_decor = cell_decor
                    blocks.append(para)
                    flow_height_px = (
                        _total_lines_height(it.lines)
                        if it.flow_height_px is None
                        else it.flow_height_px
                    )
                    py += flow_height_px + it.block.style.space_after_px
                elif isinstance(it, _MCImage):
                    anchor = it.block.anchor
                    if anchor is not None:
                        blocks.append(
                            _PB(
                                block_id=it.block.id,
                                x=cx + mgn.left + anchor.offset_x_px,
                                y=ry + mgn.top + anchor.offset_y_px,
                                first_line_index=0,
                                lines=[],
                                image=_anchored_image_payload(it.block, anchor),
                            )
                        )
                        continue
                    inner_h = cell_height - mgn.top - mgn.bottom
                    # A lone photo in a cell taller than it fits is filled
                    # object-fit:cover - scaled to cover the cell box, centered,
                    # and clipped - instead of sitting at the top over blank space.
                    if len(mc.items) == 1 and inner_h > it.height + 8:
                        scale = max(
                            _safe_divide(inner_width, it.block.width_px),
                            _safe_divide(inner_h, it.block.height_px),
                        )
                        w = it.block.width_px * scale
                        h = it.block.height_px * scale
                        ix0 = cx + mgn.left
                        iy0 = ry + mgn.top
                        blocks.append(
                            _PB(
                                block_id=it.block.id,
                                x=ix0 + (inner_width - w) / 2,
                                y=iy0 + (inner_h - h) / 2,
                                first_line_index=0,
                                lines=[],
                                image=PlacedImage(
                                    src=it.block.src,
                                    width=w,
                                    height=h,
                                    clip=ClipRect(
                                        x=ix0, y=iy0, width=inner_width, height=inner_h
                                    ),
                                    crop=it.block.crop,
                                    rotation=(
                                        it.block.rotation if it.block.rotation else None
                                    ),
                                ),
                            )
                        )
                        py += it.height + CELL_BLOCK_GAP
                        prev_after = 0.0
                    else:
                        slack = inner_width - it.width
                        if it.block.align == "center":
                            ix = cx + mgn.left + slack / 2
                        elif it.block.align == "right":
                            ix = cx + mgn.left + slack
                        else:
                            ix = cx + mgn.left
                        blocks.append(
                            _PB(
                                block_id=it.block.id,
                                x=ix,
                                y=py,
                                first_line_index=0,
                                lines=[],
                                image=PlacedImage(
                                    src=it.block.src,
                                    width=it.width,
                                    height=it.height,
                                    crop=it.block.crop,
                                    rotation=(
                                        it.block.rotation if it.block.rotation else None
                                    ),
                                ),
                            )
                        )
                        py += it.height + CELL_BLOCK_GAP
                        prev_after = 0.0
                elif isinstance(it, _MCEquation):
                    align = it.block.align if it.block.align is not None else "center"
                    slack = inner_width - it.width
                    if align == "center":
                        ix = cx + mgn.left + slack / 2
                    elif align == "right":
                        ix = cx + mgn.left + slack
                    else:
                        ix = cx + mgn.left
                    blocks.append(
                        _PB(
                            block_id=it.block.id,
                            x=ix,
                            y=py,
                            first_line_index=0,
                            lines=[],
                            equation=PlacedEquation(
                                box=it.box,
                                width=it.width,
                                height=it.height,
                                baseline=it.box.ascent,
                            ),
                        )
                    )
                    py += it.height + CELL_BLOCK_GAP
                    prev_after = 0.0
                elif isinstance(it, _MCCustom):
                    blocks.append(
                        _PB(
                            block_id=it.block.id,
                            x=cx + mgn.left,
                            y=py,
                            first_line_index=0,
                            lines=[],
                            custom=PlacedCustom(
                                custom_type=it.block.custom_type,
                                data=it.block.data,
                                width=it.width,
                                height=it.height,
                            ),
                        )
                    )
                    py += it.height + CELL_BLOCK_GAP
                    prev_after = 0.0
                elif isinstance(it, _MCShape):
                    s_anchor = it.block.anchor
                    if s_anchor is not None:
                        # Anchored cell shape: positioned absolutely from the cell's
                        # content origin; does NOT advance py.
                        ps = _placed_shape_of(it.block, compat_spacing=compat_spacing)
                        ps = replace(
                            ps,
                            z=s_anchor.z if s_anchor.z is not None else 0,
                            behind=True if s_anchor.behind else None,
                            front=None if s_anchor.behind else True,
                        )
                        blocks.append(
                            _PB(
                                block_id=it.block.id,
                                x=cx + mgn.left + s_anchor.offset_x_px,
                                y=ry + mgn.top + s_anchor.offset_y_px,
                                first_line_index=0,
                                lines=[],
                                shape=ps,
                            )
                        )
                        continue
                    slack = inner_width - it.width
                    if it.block.align == "center":
                        ix = cx + mgn.left + slack / 2
                    elif it.block.align == "right":
                        ix = cx + mgn.left + slack
                    else:
                        ix = cx + mgn.left
                    blocks.append(
                        _PB(
                            block_id=it.block.id,
                            x=ix,
                            y=py,
                            first_line_index=0,
                            lines=[],
                            shape=_placed_shape_of(it.block, it.width, it.height, compat_spacing),
                        )
                    )
                    py += it.height + CELL_BLOCK_GAP
                    prev_after = 0.0
                else:
                    # nested table - placed recursively, read-only inner cells
                    py += it.top_inset_px
                    blocks.append(
                        _place_table(
                            it.block,
                            it.rows,
                            it.col_widths,
                            cx + mgn.left + it.x_offset,
                            py,
                            it.table_width,
                            0,
                            list_ctx,
                            compat_spacing,
                        )
                    )
                    py += it.height + CELL_BLOCK_GAP
                    prev_after = 0.0
            cells.append(
                _Cell(
                    x=cx,
                    y=ry,
                    width=mc.width,
                    height=cell_height,
                    origin_row=first_row_index + lr,
                    origin_col=mc.col_start,
                    blocks=blocks,
                    shading=mc.cell.shading,
                    borders=mc.cell.borders,
                    # Horizontal content band (full cell height): clips over-wide
                    # text to the inner box.
                    content_clip=ClipRect(
                        x=cx + mgn.left,
                        y=ry,
                        width=inner_width,
                        height=cell_height,
                    ),
                    rotation=None,
                )
            )
        placed_rows.append(_Row(y=ry, height=row.height, cells=cells))
    height = sum(r.height for r in rows)
    return _PB(
        block_id=t.id,
        x=x,
        y=y,
        first_line_index=first_row_index,  # tables: the chunk's first ROW index
        lines=[],
        table=_Tbl(
            x=x,
            y=y,
            width=width,
            height=height,
            rows=placed_rows,
            col_widths=tuple(col_widths),
            bidi_visual=True if t.bidi_visual else None,
        ),
    )


# ---------------------------------------------------------------------------
# Margin-band layout: simple vertical stacking (no pagination - a band that
# outgrows its margin overlaps; OOXML would push content instead).


def _format_page_number(n: int, fmt: str | None) -> str:
    if fmt == "roman":
        return format_list_number(n, "lowerRoman")
    if fmt == "Roman":
        return format_list_number(n, "upperRoman")
    if fmt == "alpha":
        return format_list_number(n, "lowerLetter")
    if fmt == "Alpha":
        return format_list_number(n, "upperLetter")
    return str(n)


_PAGE_TOKEN_RE = re.compile(r"\{page(?::(roman|Roman|alpha|Alpha))?\}")
#: Page-number fields whose value can be patched into an already laid-out
#: band. Roman/alpha fields change the text LENGTH, so they stay on the full
#: layout path.
_BAND_TOKEN_RE = re.compile(r"\{page(?::(roman|Roman|alpha|Alpha))?\}|\{pages\}")
_DATE_TOKEN_RE = re.compile(r"\{date\}")
_TIME_TOKEN_RE = re.compile(r"\{time\}")


def _substitute_tokens(s: str, page: int, pages: int) -> str:
    """``{date}``/``{time}`` use fixed en-US-style Python formatting;
    locale- and host-dependent output is not reproducible in a test suite."""
    out = _PAGE_TOKEN_RE.sub(lambda m: _format_page_number(page, m.group(1)), s)
    out = out.replace("{pages}", str(pages))
    today = _date.today()
    out = _DATE_TOKEN_RE.sub(lambda _m: f"{today.month}/{today.day}/{today.year}", out)
    now = _datetime.now()
    out = _TIME_TOKEN_RE.sub(lambda _m: now.strftime("%I:%M %p"), out)
    return out


def _block_texts(blocks: Sequence[Block]) -> list[str]:
    out: list[str] = []

    def visit(bs: Sequence[Block]) -> None:
        for b in bs:
            if isinstance(b, Paragraph):
                for r in b.runs:
                    out.append(r.text)
            elif isinstance(b, TableBlock):
                for row in b.rows:
                    for cell in row.cells:
                        visit(cell.blocks)

    visit(blocks)
    return out


def _substitute_block(b: Block, page: int, pages: int) -> Block:

    def sub_para(p: Paragraph) -> Paragraph:
        if not any("{" in r.text for r in p.runs):
            return p
        return replace(
            p,
            id=f"{p.id}@p{page}",
            runs=tuple(
                replace(r, text=_substitute_tokens(r.text, page, pages)) for r in p.runs
            ),
        )

    if isinstance(b, Paragraph):
        return sub_para(b)
    if isinstance(b, TableBlock):
        return replace(
            b,
            rows=tuple(
                replace(
                    row,
                    cells=tuple(
                        replace(
                            cell,
                            blocks=tuple(
                                sub_para(cb) if isinstance(cb, Paragraph) else cb
                                for cb in cell.blocks
                            ),
                        )
                        for cell in row.cells
                    ),
                )
                for row in b.rows
            ),
        )
    return b


@dataclass(frozen=True, slots=True)
class _BandResult:

    placed: tuple[PlacedBlock, ...]
    height: float


@dataclass(frozen=True, slots=True)
class _BandTokenTemplate:
    """A band laid out with placeholder page fields.

    ``tokens`` maps the template's substituted paragraph id to
    ``(paragraph_offset, placeholder, kind)`` entries. ``kind`` is ``"page"``
    or ``"pages"``; the value at that offset is patched to the real number.
    The template is only used when the font's digits are tabular (verified by
    laying the band out with a second digit shape), so every field of the same
    digit count has the SAME advance - the patched text keeps the template's
    line breaks, x positions and widths exactly.
    """

    result: _BandResult
    page_ph: int
    tokens: dict[str, tuple[tuple[int, str, str], ...]]
    #: Token patch sites resolved ONCE from the template geometry:
    #: ``block_id -> ((line_index, fragment_index, local_offset, ph_len, kind), ...)``.
    #: Re-searching every fragment per page cost ~2.1s of a 7.3s profiled
    #: page-count pass at 64k pages; the template never moves, so the indexes
    #: are constant and each page only clones the fragments that carry a field.
    sites: dict[str, tuple[tuple[int, int, int, int, str], ...]]


def _band_token_supported(blocks: Sequence[Block]) -> bool | None:
    """True = page fields can be patched; False = no page fields; None = full layout.

    Roman/alpha page fields change the text length, and fields inside tables
    would need cell-level patching, so both stay on the full layout path.
    """
    found = False
    for b in blocks:
        if isinstance(b, Paragraph):
            for r in b.runs:
                for m in _BAND_TOKEN_RE.finditer(r.text):
                    if m.group(0) != "{pages}" and m.group(1) is not None:
                        return None
                    found = True
        elif isinstance(b, TableBlock):
            if any(
                _PAGE_TOKEN_RE.search(t) is not None or "{pages}" in t
                for t in _block_texts([b])
            ):
                return None
    return True if found else False


def _band_token_plan(
    blocks: Sequence[Block], page_ph: int, pages_ph: int
) -> dict[str, tuple[tuple[int, str, str], ...]]:
    """Map each template paragraph id to its page-field offsets.

    The offsets are into the SUBSTITUTED paragraph text (the same text the
    line fragments index), so a fragment can be patched without re-laying out
    the paragraph.
    """
    plan: dict[str, tuple[tuple[int, str, str], ...]] = {}
    for b in blocks:
        if not isinstance(b, Paragraph):
            continue
        if not any(_BAND_TOKEN_RE.search(r.text) for r in b.runs):
            continue
        offsets: list[tuple[int, str, str]] = []
        template_runs: list[Run] = []
        para_len = 0
        for r in b.runs:
            text = r.text
            out: list[str] = []
            run_len = 0
            last = 0
            for m in _BAND_TOKEN_RE.finditer(text):
                before = text[last : m.start()]
                out.append(before)
                run_len += len(before)
                if m.group(0) == "{pages}":
                    ph = str(pages_ph)
                    kind = "pages"
                else:
                    if m.group(1) is not None:
                        return {}
                    ph = str(page_ph)
                    kind = "page"
                offsets.append((para_len + run_len, ph, kind))
                out.append(ph)
                run_len += len(ph)
                last = m.end()
            tail = text[last:]
            out.append(tail)
            run_len += len(tail)
            para_len += run_len
            template_runs.append(replace(r, text="".join(out)))
        # _substitute_block mints this id for every paragraph containing "{".
        template_id = f"{b.id}@p{page_ph}" if any("{" in r.text for r in b.runs) else b.id
        plan[template_id] = tuple(offsets)
    return plan


def _band_token_sites(
    res: _BandResult, tokens: dict[str, tuple[tuple[int, str, str], ...]]
) -> dict[str, tuple[tuple[int, int, int, int, str], ...]] | None:
    """Resolve token offsets to (line, fragment, local) indexes, once per template.

    Returns None when a placeholder is not wholly inside one fragment (a line
    break split it, an unusual font shape, ...); the caller then skips the
    template and keeps the full per-page layout path. Substituting a same-length
    digit string never moves a fragment, so a site stays valid for every page.
    """
    sites: dict[str, tuple[tuple[int, int, int, int, str], ...]] = {}
    for pb in res.placed:
        toks = tokens.get(pb.block_id)
        if not toks:
            continue
        found: list[tuple[int, int, int, int, str]] = []
        for off, ph, kind in toks:
            hit: tuple[int, int, int, int, str] | None = None
            for li, line in enumerate(pb.lines):
                for fi, f in enumerate(line.fragments):
                    local = off - f.start_offset
                    if (
                        0 <= local
                        and local + len(ph) <= len(f.text)
                        and f.text[local : local + len(ph)] == ph
                    ):
                        hit = (li, fi, local, len(ph), kind)
                        break
                if hit is not None:
                    break
            if hit is None:
                return None
            found.append(hit)
        sites[pb.block_id] = tuple(found)
    # A token whose paragraph never surfaced in ``res.placed`` would otherwise
    # be silently skipped while ``patched == expected`` still held, freezing a
    # stale field on every page. Refuse the template instead.
    if sum(len(v) for v in sites.values()) != sum(len(v) for v in tokens.values()):
        return None
    return sites


def _band_geom(res: _BandResult) -> tuple[object, ...]:
    """Geometry-only signature - equal for two tabular digit shapes."""
    return (
        res.height,
        tuple(
            (
                pb.x,
                pb.y,
                pb.first_line_index,
                pb.text_len,
                len(pb.lines),
                tuple(
                    (
                        line.y,
                        line.height,
                        line.ascent,
                        len(line.fragments),
                        tuple((f.x, f.width) for f in line.fragments),
                    )
                    for line in pb.lines
                ),
            )
            for pb in res.placed
        ),
    )


def _patch_band_template(
    tpl: _BandTokenTemplate, page_num: int, page_count: int
) -> _BandResult | None:
    """Replace the template's placeholder fields with the real numbers.

    Returns None when a field cannot be found at its recorded site (a line
    break split it, the paragraph changed, ...); the caller then pays the full
    layout for this page. No wrong geometry is ever returned.

    Every page of a digit shape otherwise pays one clone per touched fragment
    plus one line and one block - not the old five ``dataclasses.replace``
    calls per band that re-created every line whether it changed or not.
    """
    page_text = str(page_num)
    pages_text = str(page_count)
    expected = sum(len(v) for v in tpl.sites.values())
    patched = 0
    suffix = f"@p{tpl.page_ph}"
    out: list[PlacedBlock] = []
    for pb in tpl.result.placed:
        sites = tpl.sites.get(pb.block_id)
        if not sites:
            out.append(pb)
            continue
        if not pb.block_id.endswith(suffix):
            return None
        by_line: dict[int, list[tuple[int, int, int, str]]] = {}
        for li, fi, local, ph_len, kind in sites:
            by_line.setdefault(li, []).append((fi, local, ph_len, kind))
        lines: list[LineBox] = []
        for li, line in enumerate(pb.lines):
            hits = by_line.get(li)
            if hits is None:
                lines.append(line)
                continue
            frags = list(line.fragments)
            for fi, local, ph_len, kind in hits:
                f = frags[fi]
                actual = page_text if kind == "page" else pages_text
                if len(actual) != ph_len:
                    return None
                text = f.text[:local] + actual + f.text[local + ph_len :]
                frags[fi] = _fast_clone(f, text=text)
                patched += 1
            lines.append(_fast_clone(line, fragments=tuple(frags)))
        out.append(
            _fast_clone(
                pb,
                block_id=pb.block_id[: -len(suffix)] + f"@p{page_num}",
                lines=tuple(lines),
            )
        )
    if patched != expected:
        return None
    return _BandResult(placed=tuple(out), height=tpl.result.height)


def _anchor_valign_y(valign: str, frame_top: float, frame_h: float, height: float) -> float:
    """OOXML's vertical anchor align (wp:positionV/wp:align or VML's
    ``mso-position-vertical``): the box is placed INSIDE the reference frame,
    never at an offset - a full-page picture watermark centred in the margin
    frame lands at the page top (reference engine: Top = -999995 = wdShapeCenter).
    """
    if valign == "center":
        return frame_top + (frame_h - height) / 2.0
    if valign == "bottom":
        return frame_top + frame_h - height
    return frame_top


def _margin_frame_h(s: SectionProps) -> float:
    """The margin frame's height - OOXML centres a picture watermark inside it
    (``mso-position-vertical:center relative:margin``).
    """
    return s.page_height_px - s.margin_px.top - s.margin_px.bottom


def _band_has_valign(blocks: Sequence[Block]) -> bool:
    """True when the band carries an anchored image/shape with a vertical
    anchor align - only then does the band need a second layout pass with the
    page's margin frame (see the header/footer placement in _layout_document).
    """
    return any(
        isinstance(b, ImageBlock)
        and b.anchor is not None
        and b.anchor.valign is not None
        for b in blocks
    )


def _layout_band(
    blocks: Sequence[Block],
    width: float,
    origin_x: float,
    page_num: int,
    page_count: int,
    band_cache: PrepareCache,
    raw_mode: bool,
    valign_ref: tuple[float, float, float] | None = None,
    compat_spacing: bool = False,
    suppress_first_before: bool = False,
) -> _BandResult:
    """
    Returns FROZEN placed blocks: the result is cached and copied by
    :func:`shift_placed`, so no consumer may see working-record mutation.
    """

    def get_band_lines(
        p: Paragraph, width: float, line_grid_px: float | None = None
    ) -> tuple[LineBox, ...]:
        return paragraph_lines(p, width, band_cache)

    placed: list[_PB] = []
    y = 0.0
    for index, original in enumerate(blocks):
        b = original if raw_mode else _substitute_block(original, page_num, page_count)
        if isinstance(b, Paragraph):
            prev = blocks[index - 1] if index else None
            following = blocks[index + 1] if index + 1 < len(blocks) else None
            before = b.style.space_before_px
            if isinstance(prev, Paragraph):
                if (b.style.contextual_spacing is True
                        and b.style.named_style == prev.style.named_style):
                    before = 0.0
                elif not compat_spacing and before > 0.0:
                    prev_after = prev.style.space_after_px
                    if (prev.style.contextual_spacing is True
                            and prev.style.named_style == b.style.named_style):
                        prev_after = 0.0
                    before = max(0.0, before - prev_after)
            if index == 0 and suppress_first_before:
                # OOXML suppresses space-before at the top of a text frame, just
                # like the first paragraph on a page.
                before = 0.0
            y += before
            lines = get_band_lines(b, width)
            pb = _PB(
                block_id=b.id,
                x=origin_x + b.style.indent_left_px,
                y=y,
                first_line_index=0,
                lines=list(lines),
                text_len=sum(u16_len(r.text) for r in b.runs),
                hidden_ranges=hidden_run_ranges(b.runs),
            )
            right = (
                b.style.indent_right_px if b.style.indent_right_px is not None else 0.0
            )
            decor = _para_decor_for(
                b.style, width - b.style.indent_left_px - right, _total_lines_height(lines)
            )
            if decor is not None:
                pb.para_decor = decor
            placed.append(pb)
            after = b.style.space_after_px
            if (isinstance(following, Paragraph)
                    and b.style.contextual_spacing is True
                    and b.style.named_style == following.style.named_style):
                after = 0.0
            y += _total_lines_height(lines) + after
        elif isinstance(b, ImageBlock):
            slack = width - b.width_px
            if b.align == "center":
                x = origin_x + slack / 2
            elif b.align == "right":
                x = origin_x + slack
            else:
                x = origin_x
            if b.anchor is not None:
                # Absolute anchor (e.g. OOXML's full-page picture watermark in a
                # header): paints behind the band and claims NO flow height, so
                # the body keeps the top margin exactly as OOXML lays it out
                # (2025 ÖSYM report: the 793x1122 watermark sits behind while
                # P1 starts at the margin, not under the picture).
                # valign (OOXML centres it in the MARGIN frame) resolves against
                # the page frame, so convert back into band coordinates here.
                img_x = x
                if b.anchor.align is None and b.anchor.offset_x_px != 0.0:
                    if b.anchor.rel_from_h == "page":
                        img_x = b.anchor.offset_x_px
                    else:
                        img_x = origin_x + b.anchor.offset_x_px
                img_y = 0.0
                if valign_ref is not None and b.anchor.valign is not None:
                    origin_y, frame_top, frame_h = valign_ref
                    img_y = (
                        _anchor_valign_y(b.anchor.valign, frame_top, frame_h, b.height_px)
                        - origin_y
                    )
                elif b.anchor.valign is None and b.anchor.offset_y_px != 0.0:
                    img_y = y + b.anchor.offset_y_px
                placed.append(
                    _PB(
                        block_id=b.id,
                        x=img_x,
                        y=img_y,
                        first_line_index=0,
                        lines=[],
                        image=PlacedImage(
                            src=b.src,
                            width=b.width_px,
                            height=b.height_px,
                            crop=b.crop if b.crop else None,
                            rotation=b.rotation if b.rotation else None,
                            z=b.anchor.z if b.anchor.z is not None else 0,
                            behind=True if b.anchor.behind else None,
                            front=None if b.anchor.behind else True,
                        ),
                    )
                )
                continue
            placed.append(
                _PB(
                    block_id=b.id,
                    x=x,
                    y=y,
                    first_line_index=0,
                    lines=[],
                    image=PlacedImage(
                        src=b.src,
                        width=b.width_px,
                        height=b.height_px,
                        crop=b.crop if b.crop else None,
                        rotation=b.rotation if b.rotation else None,
                    ),
                )
            )
            y += b.height_px
        elif isinstance(b, EquationBlock):
            box = _eq_box(b)
            align = b.align if b.align is not None else "center"
            slack = width - box.width
            if align == "center":
                x = origin_x + slack / 2
            elif align == "right":
                x = origin_x + slack
            else:
                x = origin_x
            placed.append(
                _PB(
                    block_id=b.id,
                    x=x,
                    y=y,
                    first_line_index=0,
                    lines=[],
                    equation=PlacedEquation(
                        box=box,
                        width=box.width,
                        height=box.ascent + box.descent,
                        baseline=box.ascent,
                    ),
                )
            )
            y += box.ascent + box.descent
        elif isinstance(b, CustomBlock):
            h = _measure_custom(b, width)
            placed.append(
                _PB(
                    block_id=b.id,
                    x=origin_x,
                    y=y,
                    first_line_index=0,
                    lines=[],
                    custom=PlacedCustom(
                        custom_type=b.custom_type, data=b.data, width=width, height=h
                    ),
                )
            )
            y += h
        elif isinstance(b, ShapeBlock):
            slack = width - b.width_px
            if b.align == "center":
                x = origin_x + slack / 2
            elif b.align == "right":
                x = origin_x + slack
            else:
                x = origin_x
            if b.anchor is not None:
                # Anchored shapes paint outside the flow and claim no height.
                a = b.anchor
                anchor_x, anchor_y = x, 0.0
                if (
                    a.rel_from_h == "column"
                    and a.rel_from_v == "paragraph"
                    and a.align is None
                    and a.valign is None
                ):
                    # Bands use the full text width; the current flow position
                    # is the origin of a drawing-only anchor paragraph.
                    anchor_x = origin_x + a.offset_x_px
                    anchor_y = y + a.offset_y_px
                ps = _placed_shape_of(b, compat_spacing=compat_spacing)
                placed.append(
                    _PB(
                        block_id=b.id,
                        x=anchor_x,
                        y=anchor_y,
                        first_line_index=0,
                        lines=[],
                        shape=replace(
                            ps,
                            z=a.z if a.z is not None else 0,
                            behind=True if a.behind else None,
                            front=None if a.behind else True,
                        ),
                    )
                )
                continue
            shaped = _placed_shape_of(b, compat_spacing=compat_spacing)
            placed.append(
                _PB(
                    block_id=b.id,
                    x=x,
                    y=y,
                    first_line_index=0,
                    lines=[],
                    shape=shaped,
                )
            )
            y += shaped.height
        else:
            m = _measure_table(b, width, get_band_lines, EMPTY_LIST_CTX)
            placed.append(
                _place_table(
                    b,
                    m.rows,
                    m.col_widths,
                    origin_x + m.x_offset,
                    y,
                    m.table_width,
                    0,
                    EMPTY_LIST_CTX,
                    compat_spacing,
                )
            )
            y += m.height
    return _BandResult(placed=tuple(_freeze_pb(p) for p in placed), height=y)


#: Default wps:bodyPr text insets in px - the padding between the shape box and
#: its text body (lIns/rIns 91440 EMU, tIns/bIns 45720 EMU, ÷ 9525 EMU/px).
SHAPE_TEXT_INSET_X: Final[float] = 9.6
SHAPE_TEXT_INSET_Y: Final[float] = 4.8

#: Width handed to a wrap="none" shape text body: the body never wraps, so it is
#: laid out against an effectively unbounded line.
_UNBOUNDED_SHAPE_TEXT_WIDTH: Final[float] = 1_000_000.0


def _band_content_bottom(blocks: Sequence[PlacedBlock]) -> float:
    bottom = 0.0
    for pb in blocks:
        for ln in pb.lines:
            bottom = max(bottom, pb.y + ln.y + ln.height)
        if pb.image is not None:
            bottom = max(bottom, pb.y + pb.image.height)
        if pb.shape is not None:
            bottom = max(bottom, pb.y + pb.shape.height)
        if pb.equation is not None:
            bottom = max(bottom, pb.y + pb.equation.height)
        if pb.table is not None:
            for row in pb.table.rows:
                for cell in row.cells:
                    bottom = max(bottom, _band_content_bottom(cell.blocks))
    return bottom


def _band_content_right(blocks: Sequence[PlacedBlock]) -> float:
    right = 0.0
    for pb in blocks:
        for ln in pb.lines:
            for frag in ln.fragments:
                right = max(right, pb.x + frag.x + frag.width)
        if pb.image is not None:
            right = max(right, pb.x + pb.image.width)
        if pb.shape is not None:
            right = max(right, pb.x + pb.shape.width)
        if pb.equation is not None:
            right = max(right, pb.x + pb.equation.width)
        if pb.table is not None:
            for row in pb.table.rows:
                for cell in row.cells:
                    right = max(right, _band_content_right(cell.blocks))
    return right


def _placed_shape_of(
    sb: ShapeBlock, width: float | None = None, height: float | None = None,
    compat_spacing: bool = False, avail_width: float | None = None,
) -> PlacedShape:
    """
    ``width``/``height`` default to the block's box but can be overridden when a
    cell scales the shape down to fit. ``avail_width`` is the room from the
    box's left edge to the column's right edge; a wrap="none" text body stops
    growing there and wraps the overflow, the way OOXML caps an auto-fitted frame.
    """
    w = sb.width_px if width is None else width
    h = sb.height_px if height is None else height
    rotation = sb.rotation if sb.rotation else None
    # Group container (wpg:wgp): map each child's local rect into this box so
    # resizing the group scales the members, and place it recursively.
    if sb.group is not None:
        g = sb.group
        sx = w / g.child_extent_x_px if g.child_extent_x_px > 0 else 1.0
        sy = h / g.child_extent_y_px if g.child_extent_y_px > 0 else 1.0
        children = tuple(
            ShapeChild(
                x=(c.x_px - g.child_offset_x_px) * sx,
                y=(c.y_px - g.child_offset_y_px) * sy,
                shape=_placed_shape_of(
                    c.shape, c.shape.width_px * sx, c.shape.height_px * sy, compat_spacing
                ),
            )
            for c in g.children
        )
        return PlacedShape(
            preset=sb.geometry.preset,
            width=w,
            height=h,
            rotation=rotation,
            children=children,
        )
    custom = sb.geometry.custom
    fill = sb.fill
    stroke = sb.stroke
    text: ShapeText | None = None
    # Text box body: lay the paragraphs out as a fixed-width sub-flow inside the
    # box (minus the bodyPr insets), then apply its vertical anchor. When
    # the text is taller than the box it's hard-clipped -
    # flag `overflow`.
    if sb.text is not None and len(sb.text.blocks) > 0:
        values = sb.text.insets_px or (None, None, None, None)
        left = SHAPE_TEXT_INSET_X if values[0] is None else values[0]
        top = SHAPE_TEXT_INSET_Y if values[1] is None else values[1]
        right = SHAPE_TEXT_INSET_X if values[2] is None else values[2]
        bottom = SHAPE_TEXT_INSET_Y if values[3] is None else values[3]
        inner_w = max(1.0, w - left - right)
        if sb.text.wrap_none:
            # wrap="none": the text body is laid out on unconstrained width (OOXML
            # does not wrap it to the stored extent), and a:spAutoFit then sizes
            # the box to its content. The growth still stops at the column edge:
            # OOXML caps an auto-fitted frame there and wraps what does not fit.
            limit = _UNBOUNDED_SHAPE_TEXT_WIDTH
            if avail_width is not None:
                limit = max(1.0, avail_width - left - right)
            band = _layout_band(
                sb.text.blocks, limit, 0.0, 1, 1, PrepareCache(), True,
                compat_spacing=compat_spacing, suppress_first_before=True,
            )
            if sb.text.auto_fit:
                w = max(w, left + _band_content_right(band.placed) + right)
        else:
            band = _layout_band(
                sb.text.blocks, inner_w, 0.0, 1, 1, PrepareCache(), True,
                compat_spacing=compat_spacing, suppress_first_before=True,
            )
        if sb.text.auto_fit:
            # a:spAutoFit - the stored extent is only a hint; OOXML sizes the box
            # to the painted text, so a stale (short) height must not clip it.
            # The frame also suppresses the first paragraph's space-before the
            # way the page flow does above a page's first paragraph.
            h = max(h, top + _band_content_bottom(band.placed) + bottom)
        avail = h - top - bottom
        remaining = max(0.0, avail - band.height)
        anchor = sb.text.vertical_anchor
        offset_y = top + (
            remaining if anchor == "b" else remaining / 2 if anchor == "ctr" else 0.0
        )
        # Overflow = the PAINTED text is clipped by the box. Measure the last
        # painted line's bottom - not `textH`, which also counts trailing
        # paragraph spacing that paints nothing.
        clipped = offset_y + _band_content_bottom(band.placed) > h + 0.5
        text = ShapeText(
            blocks=band.placed,
            offset_x=left,
            offset_y=offset_y,
            overflow=True if clipped else None,
        )
    return PlacedShape(
        preset=sb.geometry.preset,
        width=w,
        height=h,
        custom=custom,
        fill=fill,
        fill_image_src=sb.fill_image_src,
        fill_image_stretch=sb.fill_image_stretch,
        fill_extra_xml=sb.fill_extra_xml,
        effect_extra_xml=sb.effect_extra_xml,
        stroke=stroke,
        rotation=rotation,
        text=text,
    )


_CLONE_SLOTS: dict[type, tuple[str, ...]] = {}

_FAST_REBIND_FIELDS = (
    tuple(f.name for f in fields(InlineFragment))
    == (
        "block_id", "start_offset", "end_offset", "text", "style", "x", "width",
        "word_spacing_px", "offset_map", "level", "equation",
    )
    and tuple(f.name for f in fields(LineBox))
    == (
        "y", "height", "ascent", "fragments", "empty_offset", "leaders",
        "tab_arrows", "paragraph_end", "line_break",
    )
)


def _rebind_fragment(fragment: InlineFragment, block_id: str) -> InlineFragment:
    """Copy the fragment for another paragraph, preserving all other fields."""
    if not _FAST_REBIND_FIELDS or type(fragment) is not InlineFragment:
        return replace(fragment, block_id=block_id)
    return InlineFragment(
        block_id, fragment.start_offset, fragment.end_offset, fragment.text,
        fragment.style, fragment.x, fragment.width, fragment.word_spacing_px,
        fragment.offset_map, fragment.level, fragment.equation,
    )


def _rebind_line(line: LineBox, fragments: tuple[InlineFragment, ...]) -> LineBox:
    """Replace a line's fragments without losing its other layout metadata."""
    if not _FAST_REBIND_FIELDS or type(line) is not LineBox:
        return replace(line, fragments=fragments)
    return LineBox(
        line.y, line.height, line.ascent, fragments, line.empty_offset, line.leaders,
        line.tab_arrows, line.paragraph_end, line.line_break,
    )


def _fast_clone(obj: Any, **changes: Any) -> Any:
    """Clone a frozen slots dataclass without ``dataclasses.replace``.

    ``replace`` re-runs ``__init__`` with every field as a keyword argument;
    the band post-pass runs it hundreds of thousands of times on a
    page-count-changing edit (measured 322k calls / 2.1s inside a 7.3s
    profiled pass at 64k pages). These records are plain immutable data with no
    ``__post_init__``, so copying the slot values and overriding the changed
    ones is equivalent - the equality and layout tests still police the shape.
    """
    cls: Any = type(obj)
    names = _CLONE_SLOTS.get(cls)
    if names is None:
        names = tuple(f.name for f in fields(cls))
        _CLONE_SLOTS[cls] = names
    new = cls.__new__(cls)
    for name in names:
        if name in changes:
            object.__setattr__(new, name, changes[name])
        else:
            object.__setattr__(new, name, getattr(obj, name))
    return new


def shift_placed(p: PlacedBlock, dy: float) -> PlacedBlock:
    out = _fast_clone(p, y=p.y + dy)
    t = p.table
    if t is not None:
        rows = []
        for row in t.rows:
            cells = [
                _fast_clone(
                    cell,
                    y=cell.y + dy,
                    content_clip=(
                        _fast_clone(cell.content_clip, y=cell.content_clip.y + dy)
                        if cell.content_clip is not None
                        else None
                    ),
                    rotation=(
                        _fast_clone(cell.rotation, origin_y=cell.rotation.origin_y + dy)
                        if cell.rotation is not None
                        else None
                    ),
                    blocks=tuple(shift_placed(cb, dy) for cb in cell.blocks),
                )
                for cell in row.cells
            ]
            rows.append(_fast_clone(row, y=row.y + dy, cells=tuple(cells)))
        out = _fast_clone(out, table=_fast_clone(t, y=t.y + dy, rows=tuple(rows)))
    return out


def _is_anchored(b: _PB) -> bool:
    """Is this block an out-of-flow object (behind/in-front-of text)?"""
    if b.image is not None:
        return bool(b.image.behind or b.image.front)
    if b.shape is not None:
        return bool(b.shape.behind or b.shape.front)
    return False


def _shift_placed_inplace(p: _PB, dy: float) -> None:
    """
    The in-place twin of :func:`shift_placed` - object identity is kept.

    The TOC post-pass still holds the very chunk a shift moved and the
    line-number pass below reads the same records, so a copy would strand
    both; table rows/cells carry page-absolute y and move with the block.
    The applied delta is mirrored into ``align_dy`` (top-level blocks read
    it back on the next run; nested cell blocks only accumulate).
    """
    p.y += dy
    p.align_dy += dy
    t = p.table
    if t is None:
        return
    t.y += dy
    for row in t.rows:
        row.y += dy
        for cell in row.cells:
            cell.y += dy
            cell.content_clip = _fast_clone(cell.content_clip, y=cell.content_clip.y + dy)
            if cell.rotation is not None:
                cell.rotation = _fast_clone(cell.rotation, origin_y=cell.rotation.origin_y + dy)
            for cb in cell.blocks:
                _shift_placed_inplace(cb, dy)


# ---------------------------------------------------------------------------
# Block flow + pagination.


@dataclass(slots=True)
class _Float:

    left: float
    right: float
    #: Vertical span. An in-flow float starts at the flow position it was
    #: registered from; an ANCHORED float starts at its own page-absolute top,
    #: so a line above the object is left at full width (OOXML's behaviour: the
    #: text only yields from the object's own band downwards).
    top: float
    bottom: float
    side: Literal["left", "right", "center"]
    #: True for ``wp:wrapTopAndBottom`` (full-column vertical exclusion).
    top_and_bottom: bool = False
    #: Optional page-space wrap contour polygon (``wp:wrapTight`` / ``wp:wrapThrough``).
    polygon: tuple[tuple[float, float], ...] | None = None
    #: Left/right horizontal text distance (OOXML ``distL``/``distR`` or ``leftFromText``).
    gutter_left: float = 10.0
    gutter_right: float = 10.0


#: TOC page-number width memo for the post-pass below: every keystroke
#: re-resolved ~2.7k placements (8.3k measure calls = 94% of the warm
#: measure fan-out on the 707-page schema sample) even though the measured text is
#: just a small page number whose ``(font, text)`` pairs repeat across
#: entries. Same contract as the measure context's own cache: wholesale
#: clear at the cap; keys hold plain strings only.
_TOC_WIDTH_CACHE_MAX = 8_192
#: Cap for the content-keyed line cache (repeated pastes). The id cache still
#: holds the live document's lines; this one holds recent duplicate content.
_LINES_BY_CONTENT_MAX = 250_000
#: Hard caps for the per-id caches on very large documents. At 64k pages the
#: id line cache alone would otherwise hold one entry per block (~1.7M) for
#: the whole session; the tree already owns the LineBox objects, so the cache
#: only adds dict/tuple overhead. Eviction is FIFO in 25% batches, matching
#: the content cache above; a miss just re-breaks that one paragraph.
_LINES_CACHE_MAX = 500_000
#: Very large documents run a tighter per-id line cache. Each entry pins a
#: LineBox tuple that the measured list already owns during the pass; the
#: cache only speeds re-measurement of repeated ids (bands, tables, pastes).
#: At 165k pages the 500k cap is a material part of the pass peak while 150k
#: still covers the repeated band/table ids.
_LINES_CACHE_HUGE_MAX = 150_000
_TABLE_CACHE_MAX = 20_000
#: Above this block count the per-id line cache is dropped after a completed
#: pass. The tree and the flow artifacts already own the LineBox objects, so
#: the cache only adds dict/tuple overhead for every paragraph in the document;
#: measured 128MB at 904k blocks / 64k pages. A later edit re-breaks its own
#: paragraph on a miss, so dropping it costs one paragraph, not a re-flow.
_LINES_CACHE_DROP_BLOCKS = 250_000
#: Above this many measured blocks the one-previous-pass artifact set (kept
#: only for A->B->A undo/redo adoption) costs hundreds of MB. Drop it so a
#: huge document pays for one artifact set, not two.
_FLOW_PREV_MAX_BLOCKS = 250_000
#: How far candidate selection compares the (id, revision) prefix of a prior
#: pass whose key LENGTH differs from the incoming document. Such a candidate
#: is a different edit state (the pre-edit pass, or the other arm of an
#: undo/redo bounce), so its true prefix only breaks ties against a
#: same-length candidate - and one comparison per block measured 99ms at 905k
#: blocks (slower than rebuilding the key). A candidate that reaches the cap
#: is "good enough"; the downstream gates re-verify every adopted entry, so a
#: shorter pick can only cost work, never correctness.
_CANDIDATE_PREFIX_MAX = 512
#: How many prior blocks after a structural splice point may be scanned to
#: prove the numbering tail carries no relevance. A split/append at the end
#: leaves a handful; a mid-document edit leaves the whole suffix and takes the
#: full relevance sweep instead (its measure walk traverses that suffix too).
_NUMBERING_TAIL_CHECK_MAX = 64
_toc_width_cache: dict[tuple[str, str], float] = {}


def _evict_oldest(cache: dict[Any, Any], count: int) -> None:
    """Drop the oldest ``count`` entries in one traversal.

    ``dict`` preserves insertion order, but ``pop(next(iter(cache)))`` restarts
    the scan from the front for every key: at the 500k line-cache cap the old
    loop spent 1.75s dropping 125k entries. Snapshotting the prefix once makes
    the same eviction O(count) and leaves the newest entries in place.
    """
    for key in list(islice(cache, count)):
        del cache[key]


@dataclass(slots=True)
class _TocPlacement:

    chunk: _PB
    right_edge: float
    para: Paragraph


def _merge_marker_style(base: CharStyle, lvl: ListLevel) -> CharStyle:
    """``markerStyle`` carries camelCase ``Partial<CharStyle>`` keys (OOXML
    ``w:rPr``); they are converted with :func:`solidwriting.model.sections.band_attr` and
    unknown keys are ignored."""
    patch = lvl.marker_style
    if not patch:
        return base
    known = {f.name for f in fields(CharStyle)}
    values: dict[str, Any] = {f.name: getattr(base, f.name) for f in fields(CharStyle)}
    for key, val in patch.items():
        attr = band_attr(key)
        if attr in known:
            values[attr] = val
    return CharStyle(**values)


# Note images are atomic blocks; paragraph entries carry their measured lines.
_NoteMeasure = tuple[list[tuple[NoteBlock, tuple[LineBox, ...]]], float]


class LayoutSlice:
    """Time budget for a resumable layout pass.

    ``_layout_document`` is a generator: it checks ``expired()`` at the bottom of its two
    linear passes (measure, place) and yields between slices, so a caller can drive a
    full-document layout from an event loop in ~20ms bites instead of one multi-second freeze.
    Because a generator frame keeps every local - and every closure cell of the ~50 nested
    placement helpers - alive across a ``yield``, slicing needs no state extraction and
    computes exactly the same tree as the synchronous pass.
    """

    __slots__ = (
        "_slice_s",
        "_deadline",
        "measure_done",
        "measure_total",
        "pages_built",
        "tree",
    )

    def __init__(self, slice_s: float) -> None:
        self._slice_s = slice_s
        self._deadline = 0.0
        # Load-progress counters, written only at slice boundaries (yield
        # sites), so the shell footer can show an honest percent during the
        # measure walk (the pre-``pages`` phase) and the live page count once
        # flow starts - without a separate plumbing channel.
        self.measure_done = 0
        self.measure_total = 0
        self.pages_built = 0
        # Partial LayoutTree published during a progressive pass so the shell
        # can paint page areas while measure+flow interleave (virtual
        # pagination) instead of waiting for the final tree. ``None`` outside
        # progressive passes, and always replaced by the final tree at the end.
        self.tree: LayoutTree | None = None

    def arm(self) -> None:
        """Start a new slice: the pass runs until this deadline."""
        self._deadline = perf_counter() + self._slice_s

    def expired(self) -> bool:
        """True when the current slice is over and the pass should yield."""
        return perf_counter() >= self._deadline


#: One flow-state checkpoint, taken at the TOP of each flow-loop iteration
#: (pre-section-crossing, pre-marks): ``(page.index, y, col_idx,
#: col_start_count, footnote reserved, sec_idx, sec, _even_page, floats,
#: len(page.blocks), len(page_marks[page.index]), page_end_y value)``.
_Ckpt = tuple[
    int,
    float,
    int,
    int,
    float,
    int,
    "SectionProps",
    bool,
    "tuple[_Float, ...]",
    int,
    int,
    float,
]


def _measured_same(a: _Measured, b: _Measured) -> bool:
    """Identity-level equality of two measured entries (incremental gate).

    Two entries flow identically when they wrap the SAME block object with the
    SAME measured inputs: paragraph/table lines are cached per
    ``(revision, width, marker)`` and come back as one shared tuple, so
    ``is`` catches every input change (a keystroke, a renumbered marker, a
    width change) without comparing content.
    """
    if isinstance(a, _MPara) and isinstance(b, _MPara):
        return a.block is b.block and a.lines is b.lines
    if isinstance(a, _MTable) and isinstance(b, _MTable):
        return (
            a.block is b.block
            and a.rows is b.rows
            and a.height == b.height
            and a.col_widths == b.col_widths
        )
    return type(a) is type(b) and a.block is b.block


#: Positional dims digest: ``sum(hash((w, h)) * BASE**i) mod MOD`` over the
#: page sequence. Chosen so a warm partial can update it at the few indexes it
#: re-flowed, without re-walking 64k pages per publish; ``MOD`` is the Mersenne
#: prime 2**61-1 (fast modulo) and a collision is ~2**-61 - and the paint layer
#: only uses a match to SKIP work it would otherwise do, while a false mismatch
#: merely costs the old scan.
_DIMS_MOD: Final = (1 << 61) - 1
_DIMS_BASE: Final = 1_000_003


def _dims_at(page: Page) -> int:
    return hash((page.width_px, page.height_px)) % _DIMS_MOD


def _dims_rev(pages: Sequence[Page]) -> int:
    rev = 0
    weight = 1
    for pg in pages:
        rev = (rev + _dims_at(pg) * weight) % _DIMS_MOD
        weight = weight * _DIMS_BASE % _DIMS_MOD
    return rev


@dataclass(frozen=True, slots=True)
class _Artifacts:
    """The previous full pass's reusable flow state (keystroke incrementality).

    Written at the end of a clean main pass (no raw band, footnote/endnote
    free - the note machinery is deliberately not checkpointed); read by the
    next pass to restore the unchanged prefix and re-adopt the unchanged
    suffix. Every collection is an immutable snapshot: a pass that is
    cancelled mid-flight never reaches the write, so the artifacts stay
    consistent with the tree they describe.
    """

    measured: tuple[_Measured, ...]
    measured_doc: tuple[int, ...]
    #: Per-section props objects (identity-compared on the next pass - the
    #: wrappers are rebuilt per call, but the props objects come from the doc).
    sections_key: tuple[SectionProps, ...]
    #: (content_top, content_bottom) per section - the body flow band depends
    #: on these (band RESERVED space pushes/pulls the box). The section gate
    #: above is band-blind, so the flow re-adopts prior pages only while the
    #: boxes match: a height-changing band edit forces a full re-flow while
    #: measure/numbering reuse still applies.
    content_boxes: tuple[tuple[float, float], ...]
    doc_section: SectionProps
    mirror: bool
    #: len(measured) + 1 checkpoints; the last is the end-of-flow sentinel.
    ckpts: tuple[_Ckpt, ...]
    pages: tuple[_Pg, ...]
    page_sections: tuple[SectionProps, ...]
    page_marks: tuple[tuple[int, ...], ...]
    page_end_y: tuple[float, ...]
    page_notes: tuple[tuple[str, ...], ...]
    page_reserved: tuple[float, ...]
    toc: dict[str, _TocPlacement]
    #: TOC target id -> the page number that pass resolved it to. A page the
    #: next pass adopts verbatim still renders the same number, so rebuilding
    #: this map can skip it: without it the 64k-page fixture walked every block
    #: of every page on each keystroke (~0.4s wall) just to refill the map.
    toc_first: dict[str, int]
    #: Displayed page number per page (``pages[i].number``) as that pass left
    #: them. Page numbering depends only on the page -> section mapping (a
    #: section's ``page_number_start`` restarts the count on its first page), so
    #: a pass whose ``page_sections`` sequence is IDENTICAL and whose page count
    #: did not move cannot change a single number: it reuses this tuple instead
    #: of re-walking all 64,473 pages (~60ms of every 64k keystroke).
    numbers: tuple[int, ...]
    #: Frozen pages of that pass - identity-reused for every page the next
    #: pass did not touch (freezing is O(pages) on its own).
    frozen: tuple[Page, ...]
    #: ``_dims_rev(frozen)`` - lets the next pass update the digest at only the
    #: indexes it re-flowed instead of re-walking the whole sequence.
    dims_rev: int
    #: (block id, revision) for every body block, taken before measurement.
    #: Unchanged numbering inputs (any op bumps a revision) let the next
    #: pass skip the O(blocks) numbering walk entirely.
    numbering_key: tuple[tuple[str, int], ...]
    #: The numbering-RELEVANT subsequence of ``numbering_key``: every non-paragraph block (a
    #: table object freezes the list paragraphs inside its cells; images/shapes/section breaks
    #: sit out the counter walk but keep the structure conservative) plus every list-ref
    #: paragraph, in document order. A list paragraph contributes only its counter-relevant
    #: inputs - ``(id, list_id, level, numbering_change, has_runs, first_run_style)`` - NOT
    #: its text revision, so typing inside a list item (which cannot move any counter)
    #: compares EQUAL here and the next pass keeps the prior markers instead of re-walking
    #: every list paragraph (5027 ``number_paragraph`` calls per keystroke/Enter on a 707-page
    numbering_parts: tuple[tuple[object, ...], ...]
    markers: dict[str, _MarkerInfo]
    #: Ids of paragraphs whose list counters were mutated (superset of the
    #: marker keys - an empty-runs list paragraph counts too). A revision
    #: diff that only touches paragraphs outside this set cannot move any
    #: counter, so the next pass may keep the prior markers.
    numbering_ids: frozenset[str]
    #: ``doc.lists`` record - list indents feed the measure widths, so the
    #: measure-reuse gate needs unchanged definitions vs the prior pass.
    #: Compared by VALUE identity (``_same_lists``): the outer dict is
    #: copy-on-construct, but the frozen values keep their identity.
    lists_ref: dict[str, ListDefinition] | None
    section_ends: tuple[int, ...] = ()
    has_notes: bool = False
    footnotes_ref: object = None
    endnotes_ref: object = None


class _FlowSlot:
    """Engine-scoped holder for the last TWO full passes' incremental artifacts.

    A single slot forced a full re-flow whenever the doc bounced A→B→A (the
    undo/redo case: redo re-flows B, then undo's re-flow had lost A's
    artifacts). Keeping the current + one-previous artifacts lets the gate
    below pick whichever prior state shares the longest ``numbering_key``
    prefix with the incoming doc - usually an exact A match, so the re-flow
    adopts every page instead of recomputing 707 of them.
    """

    __slots__ = ("artifacts", "prev")

    def __init__(self) -> None:
        self.artifacts: _Artifacts | None = None
        #: The artifacts from one pass before ``artifacts`` (the state the
        #: document was in BEFORE the most recent pass published).
        self.prev: _Artifacts | None = None

    def publish(self, art: _Artifacts) -> None:
        """Record ``art`` as the newest state, demoting the old newest to ``prev``."""
        if len(art.measured) > _FLOW_PREV_MAX_BLOCKS:
            # A 64k-page document's previous artifact set is hundreds of MB.
            # Undo/redo adoption is a nice-to-have there; one set is enough.
            self.prev = None
        elif self.artifacts is not None and self.artifacts is not art:
            self.prev = self.artifacts
        self.artifacts = art

    def candidates(self) -> tuple[_Artifacts, ...]:
        """Prior artifacts newest-first, for longest-prefix candidate selection."""
        if self.artifacts is None:
            return ()
        if self.prev is None:
            return (self.artifacts,)
        return (self.artifacts, self.prev)


def _same_lists(
    a: dict[str, ListDefinition] | None,
    b: dict[str, ListDefinition] | None,
) -> bool:
    """Record dicts are copy-on-construct (``Document.__post_init__``), so
    every Document build copies ``lists`` into a fresh outer dict - outer
    identity NEVER matches across passes. The frozen ``ListDefinition``
    values inside keep their identity through shallow copies, so compare
    those: a definition edit swaps its value object (``setListDefinition``
    assigns a new def), which this detects, while an unrelated keystroke
    (new Document, same defs) still gates as unchanged.
    """
    if a is b:
        return True
    if a is None or b is None:
        return False
    return len(a) == len(b) and all(b.get(k) is v for k, v in a.items())


def _band_free(s: SectionProps) -> SectionProps:
    """``s`` with the six band (header/footer) block lists cleared.

    Band edits rewrite ``doc.section`` (``_with_container_blocks`` builds a
    fresh ``SectionProps``), so identity-gated incremental reuse died on
    every header/footer keystroke. Body measurement and numbering ignore band
    CONTENT entirely - only the reserved band SPACE matters, which the
    content-box gate compares separately.
    """
    return replace(
        s,
        header=None,
        header_first=None,
        header_even=None,
        footer=None,
        footer_first=None,
        footer_even=None,
    )


def _same_section_geom(a: SectionProps, b: SectionProps) -> bool:
    """True when ``a``/``b`` differ at most in band content.

    Also value-based (not identity) because ``resolve_sections`` rebuilds
    props per call for section breaks (``effective_section``), which made the
    old identity check a permanent miss on mid-document-section documents.
    """
    if a is b:
        return True
    return _band_free(a) == _band_free(b)


def _rebase_sections(
    art: _Artifacts,
    old_keys: tuple[SectionProps, ...],
    new_props: tuple[SectionProps, ...],
) -> _Artifacts:
    """Re-key a band-rebuilt section snapshot onto the CURRENT props objects.

    A band edit rebuilds ``SectionProps`` with identical geometry, but the
    prior checkpoints/pages still hold the OLD objects (``state_matches``
    compares ``sec is c[6]``, the finalize band pick reads
    ``page_sections``). The gates verified pairwise section equality, so
    rebasing by index adopts the suffix with CURRENT band content rendered.
    """
    remap = {
        id(old): new
        for old, new in zip(old_keys, new_props, strict=True)
        if old is not new
    }
    if not remap:
        return art
    ckpts = tuple(
        cast(_Ckpt, tuple(c[:6] + (remap[id(c[6])],) + c[7:]))
        if id(c[6]) in remap
        else c
        for c in art.ckpts
    )
    pss = tuple(remap.get(id(p), p) for p in art.page_sections)
    return replace(art, ckpts=ckpts, page_sections=pss)


def _numbering_relevance(block: Any) -> tuple[object, ...]:
    """The numbering-RELEVANT identity of one body block (the reuse key).

    A non-paragraph block (a table's cells hold nested list paragraphs, so any table revision
    bump must stay conservative) contributes its plain ``(id, revision)``. A list paragraph's
    markers depend only on its position among list paragraphs, ``(list_id, level)``, whether
    it has runs (an empty list paragraph still consumes a counter but shows no marker) and its
    first run's style (the marker inherits it via ``_merge_marker_style``) - NOT on its text
    revision. Keying on those lets a plain text keystroke inside a list paragraph keep the
    """
    if not isinstance(block, Paragraph):
        return (block.id, block.revision)
    ref = block.style.list
    if ref is None:
        return (block.id, block.revision)
    return (
        block.id,
        ref.list_id,
        ref.level,
        ref.numbering_change_xml,
        bool(block.runs),
        block.runs[0].style if block.runs else None,
    )


def _numbering_free(block: Block) -> bool:
    """True when the numbering walk cannot see this block (plain paragraph)."""
    return isinstance(block, Paragraph) and block.style.list is None


def _adopted_prefix(
    blocks: Sequence[Block],
    prior: Sequence[_Measured],
    prior_doc: Sequence[int],
) -> int:
    """How many leading blocks a structural pass can adopt without measuring.

    A split, paste or move can change block ids and indices. An identity match
    at one index does not prove that *all* earlier indexes match: a move can
    change a bounded range and leave the suffix in its original positions.
    Walk until the first mismatch rather than binary-searching that predicate.

    ``prior_doc[k] == k`` is required as well: with a hidden-layout-skip
    paragraph the prior array is shorter than the doc, so an identity match
    alone could pair a measured entry with the wrong doc index.
    """
    limit = min(len(blocks), len(prior), len(prior_doc))
    index = 0
    while index < limit and prior_doc[index] == index and prior[index].block is blocks[index]:
        index += 1
    return index


def _candidate_prefix(
    key: Sequence[tuple[str, int]], blocks: Sequence[Block]
) -> int:
    """How many leading ``(id, revision)`` entries a prior key shares.

    A length-mismatched key is a different edit state, so its true prefix can
    only break a tie between candidates - scoring ``_CANDIDATE_PREFIX_MAX``
    entries is enough. A same-length key still scans fully, so an undo bounce
    can prove an EXACT match and stop the candidate loop.
    """
    n = min(len(key), len(blocks))
    limit = n if len(key) == len(blocks) else min(n, _CANDIDATE_PREFIX_MAX)
    pref = 0
    while (
        pref < limit
        and key[pref][0] == blocks[pref].id
        and key[pref][1] == blocks[pref].revision
    ):
        pref += 1
    return pref


class _NumPagesReflow(Exception):
    """Restart synchronous flow when adopted page totals become stale."""


def _layout_document(
    doc: Document,
    get_lines: _GetLines,
    get_prepared: Callable[[Paragraph], tuple[PreparedSegment, ...]],
    raw_band: Literal["header", "footer"] | None,
    measure_table_cached: Callable[
        [TableBlock, float, _GetLines, _CellListCtx], _TableMeasure
    ] = _measure_table,
    layout_band_cached: Callable[
        [
            Sequence[Block],
            float,
            float,
            int,
            int,
            PrepareCache,
            bool,
            tuple[float, float, float] | None,
            bool,
        ],
        _BandResult,
    ] = _layout_band,
    publish_markers: Callable[[dict[str, _MarkerInfo]], None] | None = None,
    budget: LayoutSlice | None = None,
    flow_cache: _FlowSlot | None = None,
    touch: Callable[[Iterable[str]], None] | None = None,
    dirty_block_ids: Sequence[str] | None = None,
    dirty_block_indices: Sequence[int] | None = None,
    on_measure_complete: Callable[[], None] | None = None,
    sections_hint: Sequence[ResolvedSection] | None = None,
    on_sections: Callable[[tuple[ResolvedSection, ...]], None] | None = None,
) -> Iterator[LayoutTree | None]:
    """
    Yield ``None`` at slice boundaries when ``budget`` is given, then yield the
    finished :class:`LayoutTree` exactly once. With ``budget is None`` (the
    synchronous ``engine.layout`` path) nothing is ever yielded but the tree, so
    the pass runs straight through in a single uninterrupted frame.
    """
    # Tall bands PUSH the content box (OOXML): a header taller than its margin
    # moves contentTop down; a tall footer raises contentBottom. Heights are
    # estimated per section by pre-laying each band variant once with
    # representative page numbers.
    BAND_GAP = 6.0
    # keys this by SectionProps object identity (Map); Python
    # keys it by id() - every section object stays alive in `sections` for the
    # whole call, so no id can be recycled.
    band_box_cache: dict[int, tuple[float, float]] = {}
    band_probe_cache: PrepareCache | None = None

    def content_box_of(s: SectionProps) -> tuple[float, float]:
        nonlocal band_probe_cache
        hit = band_box_cache.get(id(s))
        if hit is not None:
            return hit
        top = s.margin_px.top
        bottom = s.page_height_px - s.margin_px.bottom
        headers = [b for b in (s.header, s.header_first, s.header_even) if b]
        footers = [b for b in (s.footer, s.footer_first, s.footer_even) if b]
        if headers or footers:
            if band_probe_cache is None:
                band_probe_cache = PrepareCache()
            probe = band_probe_cache
            content_w = (
                s.page_width_px - s.margin_px.left - s.gutter_px - s.margin_px.right
            )
            cx = s.margin_px.left + s.gutter_px

            def height_of(band_blocks: Sequence[Block]) -> float:
                return _layout_band(
                    band_blocks, content_w, cx, 999, 999, probe, False,
                    compat_spacing=doc.compat_do_not_use_html_paragraph_auto_spacing is True,
                ).height

            def footer_reserved_height(band_blocks: Sequence[Block]) -> float:
                # A footer with visible content reserves its whole flow, including
                # spacing and blank paragraphs before the first visible row.
                band = _layout_band(
                    band_blocks, content_w, cx, 999, 999, probe, False,
                    compat_spacing=doc.compat_do_not_use_html_paragraph_auto_spacing is True,
                )
                for pb in band.placed:
                    visible = (
                        pb.table is not None
                        or pb.image is not None
                        or pb.equation is not None
                        or pb.shape is not None
                        or pb.custom is not None
                        or any(
                            any(
                                f.text.strip() != "" or f.equation is not None
                                for f in ln.fragments
                            )
                            for ln in pb.lines
                        )
                    )
                    if visible:
                        return band.height
                return 0.0

            header_h = 0.0
            for b in headers:
                header_h = max(header_h, height_of(b))
            if header_h > 0:
                y0 = header_band_top(s, header_h)
                top = max(top, y0 + header_h + BAND_GAP)
            footer_h = 0.0
            for b in footers:
                footer_h = max(footer_h, height_of(b))
            if footer_h > 0:
                if s.footer_distance_px is not None:
                    # An entirely empty footer does not displace body content.
                    footer_bottom = s.page_height_px - s.footer_distance_px
                    visible_h = 0.0
                    for b in footers:
                        visible_h = max(visible_h, footer_reserved_height(b))
                    bottom = min(bottom, footer_bottom - visible_h)
                else:
                    bottom = min(bottom, footer_band_top(s, footer_h) - BAND_GAP)
            bottom = max(bottom, top + 24)  # degenerate giant bands: keep a sliver
        box = (top, bottom)
        band_box_cache[id(s)] = box
        return box

    diag.phase("sections", blocks=len(doc.blocks))
    # Page geometry is PER SECTION - mutable, swapped as the walk crosses
    # section boundaries.
    # The scan behind this is O(blocks): 435ms of the 904,851-block document
    # (0.66s inside the pass prologue) for a list that a typing pass cannot
    # have changed. ``sections_hint`` carries a caller-validated list from the
    # previous pass (see main_window's section cache); a hint is only ever
    # passed when the caller proved the break paragraphs and ``doc.section``
    # are unchanged, so the pass installs the same objects the scan would
    # have built. ``on_sections`` hands the resolved list back for the next
    # pass to reuse.
    sections = (
        tuple(sections_hint) if sections_hint is not None else resolve_sections(doc)
    )
    if on_sections is not None:
        on_sections(sections)
    diag.phase("measure", blocks=len(doc.blocks), sections=len(sections))
    sec: SectionProps = sections[0].props
    content_x = 0.0
    content_top = 0.0
    content_bottom = 0.0
    content_width = 0.0
    content_right = 0.0
    # Newspaper columns: flow fills column boxes left-to-right before paging.
    # col_width is the single MEASURE width (the narrowest box for unequal
    # columns, so wrapped content never overflows).
    col_count = 1
    col_width = 0.0
    col_boxes: list[tuple[float, float]] = []
    col_separators_x: list[float] = []

    # w:mirrorMargins - the inside edge (with its w:gutter binding margin) flips
    # from the left of an odd page to the right of an even one, so the content box
    # is stamped per page SIDE rather than once per section. `_even_page` tracks
    # the side the flow is currently placing into; `page_margins` the resulting
    # PageMargins (what the page record, and therefore the renderer, reports).
    _mirror = bool(getattr(doc, "mirror_margins", False))
    _even_page = False
    page_margins = sec.margin_px

    def side_geometry(
        s: SectionProps, even_page: bool
    ) -> tuple[float, float, PageMargins]:
        """
        ``(left, right, page margins)`` for a page of this side.

        Without mirroring the gutter rides on the left edge, as OOXML adds it to
        the binding side. With mirroring the pair swaps, which is the usual
        even-page shift ``dx = margin_right - margin_left - gutter``; the content
        WIDTH is identical on both sides and only the box's x moves.
        """
        m = s.margin_px
        gutter = s.gutter_px
        if _mirror and even_page:
            left, right = m.right, m.left + gutter
        else:
            left, right = m.left + gutter, m.right
        return left, right, PageMargins(
            top=m.top, right=right, bottom=m.bottom, left=left
        )

    def apply_section(props: SectionProps, even_page: bool | None = None) -> None:
        nonlocal sec, content_x, content_top, content_bottom, content_width
        nonlocal content_right, _even_page, page_margins
        nonlocal col_count, col_width, col_boxes, col_separators_x
        sec = props
        # None = keep the side the flow is already on (a section change mid-page).
        if even_page is not None:
            _even_page = even_page
        box_top, box_bottom = content_box_of(sec)
        left, right, page_margins = side_geometry(sec, _even_page)
        content_x = left
        content_top = box_top
        content_bottom = box_bottom
        content_width = sec.page_width_px - left - right
        content_right = sec.page_width_px - right
        cols_spec = sec.columns
        col_count = max(1, cols_spec.count if cols_spec is not None else 1)
        gap = cols_spec.gap_px if cols_spec is not None else 24.0
        cols = cols_spec.cols if cols_spec is not None else None
        if col_count > 1 and cols is not None and len(cols) == col_count:
            # Explicit per-column widths + per-column trailing gap (honored literally).
            x = content_x
            boxes: list[tuple[float, float]] = []
            for i, c in enumerate(cols):
                boxes.append((x, c.width_px))
                x += c.width_px + (c.space_after_px if i < col_count - 1 else 0.0)
            col_boxes = boxes
            col_width = min(c.width_px for c in cols)
        elif col_count > 1:
            col_width = (content_width - (col_count - 1) * gap) / col_count
            col_boxes = [
                (content_x + i * (col_width + gap), col_width) for i in range(col_count)
            ]
        else:
            col_width = content_width
            col_boxes = [(content_x, content_width)]
        if cols_spec is not None and cols_spec.sep:
            col_separators_x = [
                (col_boxes[i][0] + col_boxes[i][1] + col_boxes[i + 1][0]) / 2
                for i in range(len(col_boxes) - 1)
            ]
        else:
            col_separators_x = []

    apply_section(sec)

    # Effective note numbering, resolved once per kind: the first section in
    # resolve order whose verbatim fragment declares one governs the whole
    # document. Corrupt fragments fall back to decimal inside the parser;
    # numRestart is parsed but not applied (the engine has no restart map).
    _fn_numbering = first_note_numbering(s.props.footnote_pr_xml for s in sections)
    _en_numbering = first_note_numbering(s.props.endnote_pr_xml for s in sections)

    # Section-aware line breaking: reads the CURRENT section's grid at call
    # time, so crossing a section boundary carries the new pitch into
    # measure, tables and note/footnote paragraphs alike.
    def grid_lines(
        p: Paragraph, width: float, line_grid_px: float | None = None
    ) -> tuple[LineBox, ...]:
        pitch = line_grid_px if line_grid_px is not None else _grid_pitch_px(sec)
        return get_lines(p, width, pitch)

    # Incremental artifacts gate (shared): the flow cache from the previous
    # pass is reusable when the page geometry inputs are untouched. The flow
    # loop adds measured-entry equality plus content-box stability on top;
    # numbering only needs the revision key below. Band passes (raw_band)
    # never read or write. Section comparison is BAND-BLIND: a header/footer
    # edit rebuilds the props object (``_with_container_blocks``), and the
    # band CONTENT is gated separately where it matters (flow content boxes).
    prev_art_pre: _Artifacts | None = None
    if flow_cache is not None and raw_band is None:
        # Candidate selection: normally the newest artifacts win, but an
        # undo/redo bounce (A→B→A) leaves BOTH states in the ring - pick the
        # candidate sharing the longest (block id, revision) prefix with the
        # incoming doc. A full match means every measured entry / page is
        # adopted; the conservative gates below still re-verify each reuse.
        best: _Artifacts | None = None
        best_prefix = -1
        # a hinted in-place edit names its dirty blocks, so the
        # newest artifact set is already the base - no prefix scan needed.
        # The old scan walked up to 1.7M (id, revision) entries per candidate
        # on every key; typing near the end of a 64k-page document measured
        # 15-25s before the first partial. The fast-dirty gate below still
        # re-verifies every dirty index (identity, type, list style, id), and
        # a mismatch falls through to the full key build, so a wrong pick
        # cannot reuse stale geometry.
        hinted = bool(dirty_block_indices)
        for pre in flow_cache.candidates():
            if not (
                _same_section_geom(doc.section, pre.doc_section)
                and _same_lists(doc.lists, pre.lists_ref)
                and doc.footnotes is pre.footnotes_ref
                and doc.endnotes is pre.endnotes_ref
                and _mirror == pre.mirror
                and len(sections) == len(pre.sections_key)
                and all(
                    _same_section_geom(s.props, k)
                    for s, k in zip(sections, pre.sections_key, strict=False)
                )
            ):
                continue
            if hinted:
                prev_art_pre = pre
                break
            key = pre.numbering_key
            pref = _candidate_prefix(key, doc.blocks)
            if pref > best_prefix:
                best, best_prefix = pre, pref
                if pref == len(key) == len(doc.blocks):
                    break  # exact match: nothing can beat it
        if not hinted:
            prev_art_pre = best

    # List support: per-paragraph effective indent (style + level) and the
    # NUMBERING PASS - counters per (listId, level) in document order.
    lists: dict[str, ListDefinition] = doc.lists if doc.lists is not None else {}

    def list_level_of(p: Paragraph) -> ListLevel | None:
        ref = p.style.list
        if ref is None:
            return None
        defn = lists.get(ref.list_id)
        if defn is None or not defn.levels:
            return None
        return defn.levels[min(ref.level, len(defn.levels) - 1)]

    # Indents are mirrored for RTL paragraphs: the "start" indent (left + list)
    # moves to the RIGHT edge, and the "end" indent (right) moves to the left.
    def start_indent_of(p: Paragraph) -> float:
        lvl = list_level_of(p)
        return p.style.indent_left_px + (lvl.indent_left_px if lvl is not None else 0.0)

    def indent_of(p: Paragraph) -> float:
        if p.style.direction == "rtl":
            return p.style.indent_right_px if p.style.indent_right_px is not None else 0.0
        return start_indent_of(p)

    def right_indent_of(p: Paragraph) -> float:
        if p.style.direction == "rtl":
            return start_indent_of(p)
        return p.style.indent_right_px if p.style.indent_right_px is not None else 0.0

    # The list-level indent alone (table cells add it ON TOP of the paragraph's
    # own indent, which their placement already applies).
    def list_indent_of(p: Paragraph) -> float:
        lvl = list_level_of(p)
        return lvl.indent_left_px if lvl is not None else 0.0

    # would read one (see :func:`marker_text`).
    def materialize_counters(
        defn: ListDefinition, stack: Sequence[int | None]
    ) -> list[int]:
        out: list[int] = []
        for k, v in enumerate(stack):
            if v is not None:
                out.append(v)
                continue
            idx = min(k, len(defn.levels) - 1)
            out.append(defn.levels[idx].start if idx >= 0 else 1)
        return out

    counters: dict[str, list[int | None]] = {}
    pending_restarts: dict[str, set[int]] = {}
    previous_levels: dict[str, int] = {}
    seen_list_instances: set[str] = set()
    # Marker x is resolved at PLACEMENT time (placed.x - hangingPx) - with
    # columns, the numbering pass can't know which column the paragraph lands in.
    markers: dict[str, _MarkerInfo] = {}
    counter_ids: set[str] = set()

    def number_paragraph(p: Paragraph) -> None:
        ref = p.style.list
        if ref is None:
            return
        lvl = list_level_of(p)
        if lvl is None:
            return
        defn = lists.get(ref.list_id)
        if defn is None:
            return
        counter_key = defn.counter_group if defn.counter_group is not None else ref.list_id
        stack = counters.get(counter_key)
        if stack is None:
            stack = []
            counters[counter_key] = stack
        pending = pending_restarts.setdefault(counter_key, set())
        previous_level = previous_levels.get(counter_key)
        if previous_level is not None and ref.level > previous_level:
            pending.difference_update(range(previous_level + 1, ref.level))
        previous_levels[counter_key] = ref.level
        if ref.list_id not in seen_list_instances:
            seen_list_instances.add(ref.list_id)
            for level, start in defn.start_overrides:
                while len(stack) <= level:
                    stack.append(None)
                stack[level] = start - 1
                del stack[level + 1 :]
                pending.difference_update(range(level, max(pending, default=level) + 1))
        # The counter is the previous level's value, or one below the level
        # start, plus one.
        while len(stack) <= ref.level:
            stack.append(None)
        if ref.level in pending:
            stack[ref.level] = None
            pending.discard(ref.level)
        prev = stack[ref.level]
        stack[ref.level] = (lvl.start - 1 if prev is None else prev) + 1
        for deeper in range(ref.level + 1, len(stack)):
            deeper_level = defn.levels[min(deeper, len(defn.levels) - 1)]
            restart = deeper_level.restart_after_level
            if restart is None or (restart > 0 and restart - 1 == ref.level):
                pending.add(deeper)
        counter_ids.add(p.id)
        text = marker_text(defn, ref.level, materialize_counters(defn, stack))
        if len(text) == 0:
            return
        if not p.runs:
            return
        # OOXML formats a list number with the numbering level's run properties,
        # falling back to the paragraph's own defaults - never with a character
        # style applied inline to the paragraph's first word. A list that starts
        # with a monospaced or emphasised run would otherwise paint its number
        # in that face ("B.2.1)" in Courier because the item begins with a tag).
        base_style = next(
            (r.style for r in p.runs if r.style.char_style_id is None),
            p.runs[0].style,
        )
        markers[p.id] = _MarkerInfo(
            text=text,
            style=_merge_marker_style(base_style, lvl),
            hanging_px=lvl.hanging_px,
            suffix=lvl.suffix,
            start_indent_px=start_indent_of(p),
        )

    # Numbering runs over the whole body in reading order BEFORE measurement -
    # recursing into table cells so a list continues straight through them.
    def number_blocks(blocks: Sequence[Block]) -> None:
        for b in blocks:
            if isinstance(b, Paragraph):
                number_paragraph(b)
            elif isinstance(b, TableBlock):
                for row in b.rows:
                    for cell in row.cells:
                        number_blocks(cell.blocks)

    def number_candidates(blocks: Sequence[Block]) -> None:
        """Number only paragraphs that CAN carry a list marker.

        ``number_paragraph`` early-outs on non-list paragraphs, but the call
        itself still costs a frame + attribute chain on ~18.6k paragraphs -
        and the length-changing-edit path (Enter split) cannot reuse the
        prior markers, so it re-walks the whole body every time. Filtering
        here is behaviour-identical (the early-outs have no side effects) and
        cut the Enter numbering walk from 19424 to 5027 calls.
        """
        for b in blocks:
            if isinstance(b, Paragraph):
                if b.style.list is not None:
                    number_paragraph(b)
            elif isinstance(b, TableBlock):
                for row in b.rows:
                    for cell in row.cells:
                        number_candidates(cell.blocks)

    # Every mutation op bumps the block revision, so an unchanged numbering
    # RELEVANCE subsequence (the new ``numbering_parts`` key built in the
    # sweep below) means unchanged list inputs - reuse the prior markers
    # instead of re-walking the body. The old gate compared the FULL per-block
    # key index-wise, which any length change (Enter split/merge/paste/delete)
    # flipped False from index 0 onward - a whole-body renumber walk for an
    # edit that only moved body text. Comparing only the blocks the counter
    # walk can SEE (list paragraphs + non-paragraphs, see the field docs)
    # keeps those edits on the reuse path while still forcing a renumber for
    # list/structure changes, which is behaviour-identical for markers.
    # The key build, the relevance subsequence and the bulk-adoption verdict
    # share ONE O(blocks) sweep (the old shape ran four sweeps per keystroke).
    prev_m: tuple[_Measured, ...] = ()
    prev_md: tuple[int, ...] = ()
    # Bulk-adoption verdict, proved inside the same O(blocks) sweep as the
    # numbering key below - a second verify sweep would add back the cost we
    # remove from the measure walk (a short-circuited ``adopt_ok`` costs
    # nothing on the insert path where it turns False immediately).
    adopt_ok = False
    # Blocks whose object was REPLACED this turn (the edited paragraph: same id,
    # bumped revision) - the bulk path below re-measures just these instead of
    # walking all 18.6k entries.
    changed: list[int] = []
    # Identity prefix of a structural pass, computed once above the measure
    # walk and reused by it (the key splice below shares it).
    structural_prefix: int | None = None
    fast_dirty: list[int] | None = None
    if prev_art_pre is None:
        numbering_key: tuple[tuple[str, int], ...] = ()
        # Publish the REAL relevance subsequence on the cold pass too: the
        # first warm keystroke after open then keeps the prior markers (the
        # old cold key was empty, which forced one full renumber walk).
        numbering_parts: tuple[tuple[object, ...], ...] = tuple(
            _numbering_relevance(b)
            for b in doc.blocks
            if not isinstance(b, Paragraph) or b.style.list is not None
        )
        numbering_reuse = False
    else:
        prev_m = prev_art_pre.measured
        prev_md = prev_art_pre.measured_doc
        adopt_ok = len(prev_md) == len(doc.blocks) and len(prev_m) == len(doc.blocks)
        if (
            adopt_ok
            and dirty_block_indices
            and len(dirty_block_indices) <= 8
            and len(prev_art_pre.numbering_key) == len(doc.blocks)
        ):
            wanted = set(dirty_block_ids) if dirty_block_ids else None
            fast_dirty = []
            for i in dirty_block_indices:
                if not 0 <= i < len(doc.blocks) or prev_md[i] != i:
                    fast_dirty = None
                    break
                block = doc.blocks[i]
                old = prev_m[i].block
                if (
                    not isinstance(block, Paragraph)
                    or not isinstance(old, Paragraph)
                    or block.style.list != old.style.list
                    or (
                        block.style.list is not None
                        and _numbering_relevance(block) != _numbering_relevance(old)
                    )
                    or block.style.section_break != old.style.section_break
                    or old is block
                    or (wanted is not None and block.id not in wanted)
                ):
                    fast_dirty = None
                    break
                fast_dirty.append(i)
        if fast_dirty is not None:
            # the edit is a same-length in-place paragraph swap (the
            # typing case). Every doc index still maps 1:1, and neither the old
            # nor the new paragraph carries numbering relevance, so the prior
            # artifacts are valid as-is: skip the O(blocks) key build/verify
            # sweep entirely (measured 82-301ms per key at 400k blocks).
            changed = fast_dirty
            # One list copy plus one tuple copy measured 17ms at 1.7M
            # entries; slice concatenation measured 71ms, so keep the simple
            # form.
            key_parts = list(prev_art_pre.numbering_key)
            for i in fast_dirty:
                block = doc.blocks[i]
                key_parts[i] = (block.id, block.revision)
            numbering_key = tuple(key_parts)
            numbering_parts = prev_art_pre.numbering_parts
            numbering_reuse = True
        else:
            # A structural edit (Enter split, paste) changes at least one id,
            # but every block before it is still the same object at the same
            # doc index - and identical objects carry identical keys. The
            # same prefix walk the measure pass uses names a safe splice point;
            # rebuilding only the tail avoids allocating a
            # (id, revision) tuple per untouched block (58-69ms per 905k
            # blocks, paid on every Enter).
            structural_prefix = (
                _adopted_prefix(doc.blocks, prev_m, prev_md) if prev_md else 0
            )
            prev_key = prev_art_pre.numbering_key
            if len(prev_key) >= structural_prefix:
                tail = doc.blocks[structural_prefix:]
                numbering_key = prev_key[:structural_prefix] + tuple(
                    (block.id, block.revision) for block in tail
                )
                prior_tail_len = len(prev_key) - structural_prefix
            else:
                # The prior pass published no key (the cold pass skips the
                # build): there is nothing to splice, so pay the full build
                # once - the next pass can splice again.
                tail = doc.blocks
                numbering_key = tuple(
                    (block.id, block.revision) for block in doc.blocks
                )
                prior_tail_len = _NUMBERING_TAIL_CHECK_MAX + 1
            if (
                not adopt_ok
                and len(prev_m) == len(prev_key)
                and prior_tail_len <= _NUMBERING_TAIL_CHECK_MAX
                and all(_numbering_free(block) for block in tail)
                and all(
                    _numbering_free(prev_m[j].block)
                    for j in range(structural_prefix, len(prev_key))
                )
            ):
                # Both edited tails are relevance-free (the prior tail is
                # bounded by _NUMBERING_TAIL_CHECK_MAX; a mid-document edit
                # leaves a long suffix and takes the full sweep below), so the
                # counter inputs are exactly the prior ones: keep the relevance
                # subsequence and markers without an O(blocks) sweep. The
                # prefix blocks are the same objects, hence the same relevance.
                numbering_parts = prev_art_pre.numbering_parts
                numbering_reuse = True
            else:
                rel_parts = []
                for i, block in enumerate(doc.blocks):
                    if not isinstance(block, Paragraph) or block.style.list is not None:
                        rel_parts.append(_numbering_relevance(block))
                    if adopt_ok:
                        # prev_md maps doc index -> measured index; an index drift
                        # (insert/delete) disqualifies the bulk path entirely, while a
                        # replaced block object is recorded for an in-place re-measure
                        # (a warm keystroke edits exactly one - same id, bumped rev).
                        if prev_md[i] != i:
                            adopt_ok = False
                        elif prev_m[i].block is not block:
                            changed.append(i)
                            if len(changed) > 8:
                                adopt_ok = False
                numbering_parts = tuple(rel_parts)
                numbering_reuse = numbering_parts == prev_art_pre.numbering_parts
    if numbering_reuse and prev_art_pre is not None:
        markers = dict(prev_art_pre.markers)
        counter_ids = set(prev_art_pre.numbering_ids)
    else:
        counter_ids = set()
        number_candidates(doc.blocks)
    # Matching section geometry proves unchanged blocks reuse their measured
    # lines/table widths so long as each adopted block remains in a section
    # with identical geometry (verified per-block on multi-section structural
    # edits via ``prev_section_ends``).
    multi_sec_verified = (
        prev_art_pre is not None
        and len(prev_art_pre.section_ends) == len(sections)
        and len(prev_art_pre.sections_key) == len(sections)
    )
    measure_reuse = (
        prev_art_pre is not None
        and markers == prev_art_pre.markers
        and (len(sections) == 1 or fast_dirty is not None or multi_sec_verified)
    )
    if publish_markers is not None:
        publish_markers(markers)
    cell_list_ctx = _CellListCtx(indent_of=list_indent_of, markers=markers)

    # Measure every block first (prepare/line caches make re-runs cheap); break
    # rules need full sizes before placement decisions.
    measured: list[_Measured] = []
    # Doc-block index for each measured entry - hidden-layout-skip paragraphs are
    # dropped, so measured[] is SHORTER than doc.blocks and its indices not
    # align with the doc-index-based section boundaries.
    measured_doc: list[int] = []
    # Measure-reuse (2f): sections/lists/markers are identity/value-gated above,
    # so every UNCHANGED block object measures to exactly its prior entry - the
    # pass can adopt it instead of re-deriving lines/heights. The prior arrays
    # are walked by DOC index, so a hidden-skip (either pass) or an inserted
    # block simply degrades that region to the normal path.
    if not (measure_reuse and prev_art_pre is not None):
        prev_m = ()
        prev_md = ()
        adopt_ok = False
        changed = []
    n_prev = len(prev_md)
    pi = 0
    sec_idx = 0
    # Adopted ids batch here - one bulk mark at loop end instead of a method
    # call per adopted block (18k+ calls on a huge warm keystroke).
    touched_ids: list[str] = []
    cur_sec_ends = tuple(s.end_block for s in sections)
    cur_sec_keys = tuple(s.props for s in sections)
    sections_unchanged = (
        prev_art_pre is not None
        and prev_art_pre.section_ends == cur_sec_ends
        and len(prev_art_pre.sections_key) == len(cur_sec_keys)
        and all(
            _same_section_geom(a, b)
            for a, b in zip(cur_sec_keys, prev_art_pre.sections_key, strict=False)
        )
    )
    bulk = adopt_ok and measure_reuse and (len(sections) == 1 or sections_unchanged)
    if bulk:
        # Bulk adoption (the warm keystroke case): the verify sweep above
        # proved every prior entry sits at its own doc index, so copy the whole
        # prior measure and walk ONLY the replaced blocks below instead of the
        # per-block section/pi/identity walk - 18.6k iterations that were ~55%
        # of this function's Python line events on a 707-page doc. Section
        # props for the replaced block(s) are applied by the walk itself (the
        # same overwrites the full walk performed); the tail below re-seeds
        # sections[0] for the flow pass exactly like the walk's tail did.
        measured = list(prev_m)
        measured_doc = list(prev_md)
        if touch is not None:
            changed_set = set(changed)
            touch(
                [block.id for j, block in enumerate(doc.blocks) if j not in changed_set]
            )
        walk: Iterable[int] = changed
    else:
        # A structural batch (Enter split, paste) changes ids, so the bulk
        # verify above cannot run - but the identity-equal PREFIX of the doc
        # still holds the prior pass's entries verbatim. Adopt it without
        # re-measuring each block; the drift map below
        # then picks up the shifted suffix. A split at the end of the 64k-page
        # fixture turns 904,851 measure iterations into two list slices. The
        # key splice above computed the same prefix; reuse it (n_prev guards
        # the marker-change reset that emptied the prior arrays).
        adopt_prefix = (
            structural_prefix
            if n_prev and structural_prefix is not None
            else (_adopted_prefix(doc.blocks, prev_m, prev_md) if n_prev else 0)
        )
        measured = list(prev_m[:adopt_prefix])
        measured_doc = list(prev_md[:adopt_prefix])
        if touch is not None and adopt_prefix:
            touch([block.id for block in doc.blocks[:adopt_prefix]])
        pi = adopt_prefix
        walk = range(adopt_prefix, len(doc.blocks))
    # Adopt by identity once the doc index drifts (split/merge): an inserted
    # block shifts every later DOC index by one, which defeats the index-matched
    # ``pi`` cursor below and would re-measure the whole suffix of a big
    # document (~400 ms of a ~450 ms Enter on 707 pages). The unchanged suffix
    # blocks are the SAME objects, so they are adopted by identity instead - but
    # the identity map is built LAZILY, at the first block the cursor cannot
    # explain, and only for the prior entries still ahead of it: an edit near the
    # end of a 64k-page document never allocates it (904k entries, ~60MB, ~150ms).
    prev_by_block: dict[int, tuple[_Measured, int]] = {}
    prev_sec_ends: tuple[int, ...] = (
        prev_art_pre.section_ends if prev_art_pre is not None else ()
    )
    prev_sec_keys: tuple[SectionProps, ...] = (
        prev_art_pre.sections_key if prev_art_pre is not None else ()
    )
    check_sec_geom = len(sections) > 1 and not bulk and bool(prev_sec_ends)
    follow_drift = not bulk and n_prev > 0
    if budget is not None:
        budget.measure_total = len(doc.blocks)
        budget.measure_done = len(measured)
    # Measure's OWN section cursor (the flow's ``sec_idx`` below stays at its
    # 0 init, untouched) so the two passes can interleave without fighting over
    # the shared ``apply_section`` geometry. Function-scoped so the interleave
    # driver can re-seed ``col_width`` back to it after each flow range.
    m_sec = 0

    def _measure_walk() -> Iterator[None]:
        """Measure every block, yielding ``None`` at each slice boundary.

        Split out so the interleave driver can run flow on the measured prefix
        between slices (virtual pagination): pages fill in while measure is
        still running. The non-interleave driver drives this straight through -
        byte-identical behaviour to the old inline loop.
        """
        nonlocal m_sec, pi, prev_by_block
        for bi in walk:
            while bi > sections[m_sec].end_block:
                m_sec += 1
                apply_section(sections[m_sec].props)
            block = doc.blocks[bi]
            prev_entry: _Measured | None = None
            if follow_drift:
                if prev_by_block:
                    hit = prev_by_block.get(id(block))
                    if hit is not None:
                        cand_entry, cand_sec = hit
                        if not check_sec_geom or (
                            cand_sec < len(prev_sec_keys)
                            and _same_section_geom(
                                sections[m_sec].props, prev_sec_keys[cand_sec]
                            )
                        ):
                            prev_entry = cand_entry
                else:
                    if pi < n_prev and prev_md[pi] == bi:
                        if prev_m[pi].block is block:
                            if not check_sec_geom:
                                prev_entry = prev_m[pi]
                            else:
                                cand_sec = bisect_left(prev_sec_ends, prev_md[pi])
                                if cand_sec < len(prev_sec_keys) and _same_section_geom(
                                    sections[m_sec].props, prev_sec_keys[cand_sec]
                                ):
                                    prev_entry = prev_m[pi]
                        pi += 1
                    if prev_entry is None:
                        # The cursor cannot explain this block (a split/merge
                        # shifted the doc index, or a hidden-skip broke the
                        # alignment): switch the rest of the walk to identity.
                        start_idx = max(0, pi - 1)
                        if check_sec_geom:
                            prev_by_block = {
                                id(prev_m[k].block): (
                                    prev_m[k],
                                    bisect_left(prev_sec_ends, prev_md[k]),
                                )
                                for k in range(start_idx, n_prev)
                            }
                        else:
                            prev_by_block = {
                                id(entry.block): (entry, 0)
                                for entry in prev_m[start_idx:]
                            }
                        hit = prev_by_block.get(id(block))
                        if hit is not None:
                            cand_entry, cand_sec = hit
                            if not check_sec_geom or (
                                cand_sec < len(prev_sec_keys)
                                and _same_section_geom(
                                    sections[m_sec].props, prev_sec_keys[cand_sec]
                                )
                            ):
                                prev_entry = cand_entry
            if prev_entry is not None:
                # Identity implies unchanged revision/style/hidden state, and
                # the width inputs (sections, lists, markers) were gated - the
                # entry IS what a fresh measure would produce. ``touched_ids``
                # keeps its line/prep/table caches from the end-of-pass prune.
                measured.append(prev_entry)
                measured_doc.append(bi)
                if touch is not None:
                    touched_ids.append(block.id)
                if budget is not None and budget.expired():
                    budget.measure_done = bi + 1
                    budget.arm()
                    diag.progress(
                        budget.measure_done,
                        budget.measure_total,
                        budget.pages_built,
                    )
                    yield None
                continue
            entry: _Measured | None = None
            if isinstance(block, Paragraph):
                if _is_hidden_layout_skip(block):
                    # A run of hidden anchors contributes no layout, but it
                    # still has to respect the slice budget: the old bare
                    # ``continue`` let a long hidden prefix run in one tick.
                    if budget is not None and budget.expired():
                        budget.measure_done = bi + 1
                        budget.arm()
                        diag.progress(
                            budget.measure_done,
                            budget.measure_total,
                            budget.pages_built,
                        )
                        yield None
                    continue  # fully-hidden anchor: contributes no layout
                # Indented paragraphs (quotes, list levels) measure at the narrowed
                # width; col_width IS contentWidth in single-column sections. TOC
                # entries reserve a right gutter so their text never collides with
                # the page number.
                gutter = TOC_GUTTER if block.style.toc_entry else 0.0
                entry = _MPara(
                    block=block,
                    lines=grid_lines(
                        block,
                        col_width - indent_of(block) - right_indent_of(block) - gutter,
                    ),
                )
            elif isinstance(block, ImageBlock):
                # Anchored (out-of-flow) images contribute no flow height.
                entry = _MImage(
                    block=block, height=0.0 if block.anchor else block.height_px
                )
            elif isinstance(block, ShapeBlock):
                # Anchored shapes contribute no flow height; in-flow shapes occupy
                # their box height.
                entry = _MShape(
                    block=block, height=0.0 if block.anchor else block.height_px
                )
            elif isinstance(block, EquationBlock):
                box = _eq_box(block)
                entry = _MEquation(block=block, box=box, height=box.ascent + box.descent)
            elif isinstance(block, CustomBlock):
                entry = _MCustom(block=block, height=_measure_custom(block, col_width))
            else:
                t = measure_table_cached(block, col_width, grid_lines, cell_list_ctx)
                entry = _MTable(
                    block=block,
                    rows=t.rows,
                    col_widths=t.col_widths,
                    height=t.height,
                    table_width=t.table_width,
                    x_offset=t.x_offset,
                )
            if entry is not None:
                if bulk:
                    # Bulk path: slots 0..n-1 already carry the prior entries; the
                    # walk only holds replaced blocks, so swap their fresh measure
                    # in place (measured_doc already maps bi -> bi).
                    measured[bi] = entry
                else:
                    measured.append(entry)
                    measured_doc.append(bi)
            # Slice point: the measure pass is ~93% of a cold layout, so it is the
            # one that must not monopolise the event loop.
            if budget is not None and budget.expired():
                budget.measure_done = bi + 1
                budget.arm()
                diag.progress(
                    budget.measure_done,
                    budget.measure_total,
                    budget.pages_built,
                )
                yield None
        if touch is not None and touched_ids:
            touch(touched_ids)

    # Which section governs each page - bands and paint read per-page geometry.
    page_sections: list[SectionProps] = []

    # Vertical page alignment (w:sectPr/w:vAlign). `page_marks` records where
    # each top-level block STARTED on a page/column -
    # `PageBuilder.block_marks` - and `page_end_y` the flow cursor the free
    # space below it is measured from (end of the LAST column, space-after of
    # the last paragraph included).
    page_marks: list[list[int]] = []
    page_end_y: list[float] = []

    def mk_page() -> _Pg:
        page_sections.append(sec)
        page_marks.append([])
        page_end_y.append(content_top)
        p = _Pg(
            index=len(page_sections) - 1,
            number=len(page_sections),  # provisional; the post-pass sets the real value
            blocks=[],
            width_px=sec.page_width_px,
            height_px=sec.page_height_px,
            margin_px=page_margins,
            content_top_px=content_top,
            content_bottom_px=content_bottom,
        )
        if sec.page_color_hex is not None:
            p.page_color_hex = sec.page_color_hex
        if sec.page_borders is not None:
            p.page_borders = sec.page_borders
        if col_separators_x:
            p.column_separators_x = list(col_separators_x)
        return p

    pages: list[_Pg] = [mk_page()]
    page = pages[0]
    y = content_top

    def note_flow_end() -> None:
        """Remember how far the flow reached where this page/column stopped."""
        page_end_y[page.index] = max(page_end_y[page.index], y)

    # TOC entries: last placed chunk per entry block - the page-number
    # decoration is attached there in a post-pass once page numbers exist.
    toc_placements: dict[str, _TocPlacement] = {}

    # ---- footnotes ----------------------------------------------------------
    # A note reserves space at the bottom of the page its REFERENCE lands on.
    FN_SEP = 14.0  # separator rule + padding above the first note
    FN_INDENT = 18.0  # note text indent; the number marker hangs in it
    fns = doc.footnotes or {}
    has_notes = len(fns) > 0
    reserved = 0.0

    def bottom_y() -> float:
        return content_bottom - reserved

    placed_notes: set[str] = set()
    page_notes: list[list[str]] = [[]]
    page_reserved: list[float] = [0.0]
    note_numbers: dict[str, str] = {}  # id -> marker text (the ref run's text)
    # id -> 1-based document-order position among notes of the same kind,
    # assigned when the note is committed. The marker glyph is re-derived
    # from it with the effective numbering config.
    note_ordinals: dict[str, int] = {}
    # Page-index, note-id -> measure, filled only when an image note is placed
    # so the footnote pass can skip re-measuring unchanged image notes.
    note_overrides: dict[tuple[int, str], _NoteMeasure] = {}
    fn_ordinal = 0

    def note_marker_text(
        cfg: NoteNumberFormat, ordinal: int | None, minted: str | None
    ) -> str:
        """Marker glyph for a note: the effective config applied to the
        note's document-order ordinal; the minted ref text is only a
        fallback when the ordinal is unknown."""
        if ordinal is not None:
            return format_note_number(absolute_note_number(ordinal, cfg), cfg.num_fmt)
        return minted if minted else "1"


    def total_height(lines: Sequence[LineBox]) -> float:
        h = 0.0
        for ln in lines:
            h += ln.height
        return h

    def note_measure(note_id: str) -> _NoteMeasure | None:
        paras = fns.get(note_id)
        if not paras:
            return None
        w = max(40.0, content_width - FN_INDENT)
        height = 0.0
        out: list[tuple[NoteBlock, tuple[LineBox, ...]]] = []
        for p in paras:
            if isinstance(p, ImageBlock):
                height += p.height_px
                out.append((p, ()))
                continue
            lines = grid_lines(p, w)
            height += p.style.space_before_px + total_height(lines) + p.style.space_after_px
            out.append((p, lines))
        return out, height

    def refs_in_lines(
        lines: Sequence[LineBox], i: int, take: int
    ) -> list[tuple[str, str]]:
        """New (unplaced) refs inside lines[i..i+take): [refId, markerText][]."""
        out: list[tuple[str, str]] = []
        for k in range(i, i + take):
            for f in lines[k].fragments:
                fid = f.style.footnote_ref
                if fid and fid in fns and fid not in placed_notes and not any(
                    o == fid for o, _ in out
                ):
                    out.append((fid, f.text))
        return out

    # Column cursor: blocks place at colX(); flow-driven breaks advance the
    # column first, then the page. "Empty page" guards become "empty COLUMN"
    # guards (forced progress, atomic placement).
    col_idx = 0
    col_start_count = 0
    col_band_top = content_top
    col_band_max_y = content_top
    floats: list[_Float] = []
    FLOAT_GUTTER = 10.0

    def col_x() -> float:
        if 0 <= col_idx < len(col_boxes):
            return col_boxes[col_idx][0]
        return content_x

    def col_has_content() -> bool:
        return len(page.blocks) > col_start_count

    def hard_page() -> None:
        nonlocal col_idx, col_start_count, col_band_top, col_band_max_y
        nonlocal page, y, reserved, floats
        note_flow_end()
        col_idx = 0
        col_start_count = 0
        if _mirror:
            # The parity of the design about to start (`page.number` is provisional
            # here, so it is the physical sequence number - which is what mirror
            # margins key on, not the display numbering a w:pgNumType restart sets).
            apply_section(sec, even_page=(len(page_sections) + 1) % 2 == 0)
        page = mk_page()
        pages.append(page)
        page_notes.append([])
        page_reserved.append(0.0)
        reserved = 0.0  # footnote reservations are per PAGE
        y = content_top  # space-before is suppressed at the top of a page
        col_band_top = content_top
        col_band_max_y = content_top
        floats = []

    def new_page() -> None:
        nonlocal col_idx, col_start_count, col_band_max_y, y, floats
        if col_idx + 1 < col_count:
            col_band_max_y = max(col_band_max_y, y)
            col_idx += 1
            col_start_count = len(page.blocks)
            note_flow_end()
            y = col_band_top
            floats = []
        else:
            hard_page()

    def restamp_empty_page() -> None:
        nonlocal col_idx, col_start_count, col_band_top, col_band_max_y, y, floats
        page.width_px = sec.page_width_px
        page.height_px = sec.page_height_px
        page.margin_px = page_margins
        page.content_top_px = content_top
        page.content_bottom_px = content_bottom
        if sec.page_color_hex is not None:
            page.page_color_hex = sec.page_color_hex
        else:
            page.page_color_hex = None
        if sec.page_borders is not None:
            page.page_borders = sec.page_borders
        else:
            page.page_borders = None
        if col_separators_x:
            page.column_separators_x = list(col_separators_x)
        else:
            page.column_separators_x = None
        page_sections[page.index] = sec
        col_idx = 0
        col_start_count = 0
        y = content_top
        col_band_top = content_top
        col_band_max_y = content_top
        floats = []
        # The design now BEGINS under the new section - it aligns as that one asks.
        page_marks[page.index] = []
        page_end_y[page.index] = y

    def start_section_page(break_type: SectionBreakType) -> None:
        nonlocal col_idx, col_start_count, col_band_top, col_band_max_y, y, floats, page
        if break_type == "continuous":
            # A continuous break stays on this page; reconcile column-band y so
            # multi-column mid-page sections start and finish at the current y.
            y = max(y, col_band_max_y)
            col_idx = 0
            col_start_count = len(page.blocks)
            col_band_top = y
            col_band_max_y = y
            return
        if break_type == "nextColumn":
            # A nextColumn break moves the cursor to the next newspaper
            # column; when that column exists it is advanced here, and when
            # the cursor already sits in the last column new_page() rolls
            # over to the first column of a fresh page. An empty current
            # column is kept - no leading gap is introduced.
            if col_has_content():
                new_page()
            return
        if len(page.blocks) == 0:
            restamp_empty_page()
        else:
            hard_page()
        if break_type in ("evenPage", "oddPage"):
            want_even = break_type == "evenPage"
            if (page.number % 2 == 0) != want_even:
                # Current page is the wrong parity: leave it blank (the filler)
                # and push a fresh page for the content.
                hard_page()

    def marker_x(
        block: Paragraph,
        placed_x: float,
        line: LineBox | None,
        marker: _MarkerInfo,
    ) -> float:
        """Absolute x of a list marker (LTR hangs left; RTL hangs past the right edge)."""
        if block.style.direction != "rtl":
            return placed_x - marker.hanging_px
        right_edge = 0.0
        for f in (line.fragments if line is not None else ()):
            right_edge = max(right_edge, f.x + f.width)
        marker_w = measure_text_width(marker.text, char_style_to_font(marker.style))
        return placed_x + right_edge + max(0.0, marker.hanging_px - marker_w)

    def place_run(
        block: Paragraph, lines: Sequence[LineBox], frm: int, count: int
    ) -> None:
        nonlocal y
        placed = _PB(
            block_id=block.id,
            x=col_x() + indent_of(block),
            y=y,
            first_line_index=frm,
            lines=[],
            text_len=sum(u16_len(r.text) for r in block.runs),
            hidden_ranges=hidden_run_ranges(block.runs),
        )
        marker = markers.get(block.id) if frm == 0 else None
        if marker is not None:
            placed.marker = BlockMarker(
                text=marker.text,
                style=marker.style,
                x=marker_x(block, placed.x, lines[frm], marker),
            )
        if block.style.toc_entry:
            # The number decorates the LAST chunk's last line; right edge = this column's.
            toc_placements[block.id] = _TocPlacement(
                chunk=placed, right_edge=col_x() + col_width, para=block
            )
        page.blocks.append(placed)
        chunk_height = 0.0
        for k in range(frm, frm + count):
            line = lines[k]
            # An unchanged frozen line can be shared; later field updates clone
            # their affected lines instead of mutating the measured cache.
            line_y = y - placed.y
            if _FAST_REBIND_FIELDS and type(line) is LineBox and line.y == line_y:
                placed.lines.append(line)
            else:
                placed.lines.append(
                    LineBox(
                        y=line_y,
                        height=line.height,
                        ascent=line.ascent,
                        fragments=line.fragments,
                        empty_offset=line.empty_offset,
                        leaders=line.leaders,
                        tab_arrows=line.tab_arrows,
                        paragraph_end=line.paragraph_end,
                        line_break=line.line_break,
                    )
                )
            y += line.height
            chunk_height += line.height
        decor = _para_decor_for(
            block.style,
            col_width - indent_of(block) - right_indent_of(block),
            chunk_height,
        )
        if decor is not None:
            placed.para_decor = decor

    def count_fit(
        lines: Sequence[LineBox], frm: int, tolerance: float = 0.0
    ) -> int:
        """How many lines starting at ``frm`` fit above the effective bottom.

        ``tolerance`` absorbs sub-pixel rounding: a line whose bottom lands
        within this distance of the content bottom still belongs to the page.
        """
        fit = 0
        yy = y
        while (
            frm + fit < len(lines)
            and yy + lines[frm + fit].height <= bottom_y() + tolerance
        ):
            yy += lines[frm + fit].height
            fit += 1
        return fit

    def measure_notes(
        refs: Sequence[tuple[str, str]],
    ) -> tuple[float, list[tuple[str, str, _NoteMeasure]]]:
        """Page-bottom space the given refs' notes need, plus the measures to commit."""
        h = FN_SEP if len(page_notes[page.index]) == 0 else 0.0
        measures = []
        for note_id, num_text in refs:
            m = note_measure(note_id)
            if m is not None:
                h += m[1]
                measures.append((note_id, num_text, m))
        return h, measures

    def commit_notes(
        measures: Sequence[tuple[str, str, _NoteMeasure]],
        h: float,
    ) -> None:
        """Reserve ``h`` px at this page's bottom and mark the notes placed."""
        nonlocal reserved, fn_ordinal
        for note_id, num_text, measure in measures:
            placed_notes.add(note_id)
            if note_id not in note_ordinals:
                fn_ordinal += 1
                note_ordinals[note_id] = fn_ordinal
            page_notes[page.index].append(note_id)
            note_numbers[note_id] = num_text
            if any(
                isinstance(placed_block, ImageBlock)
                and isinstance(original, ImageBlock)
                and (placed_block.width_px != original.width_px
                     or placed_block.height_px != original.height_px)
                for (placed_block, _), original in zip(measure[0], fns[note_id], strict=True)
            ):
                note_overrides[(page.index, note_id)] = measure
        reserved += h
        page_reserved[page.index] = reserved

    def shrink_note_images(
        measures: Sequence[tuple[str, str, _NoteMeasure]], available: float, separator: float
    ) -> tuple[float, list[tuple[str, str, _NoteMeasure]]]:
        """Fit atomic image previews; model images and their source sizes stay unchanged."""
        image_height = sum(
            block.height_px
            for _, _, (entries, _) in measures
            for block, _ in entries
            if isinstance(block, ImageBlock)
        )
        total = sum(measure[1] for _, _, measure in measures)
        non_image = total - image_height
        scale = (
            min(1.0, max(0.0, available - separator - non_image) / image_height)
            if image_height > 0 else 1.0
        )
        result: list[tuple[str, str, _NoteMeasure]] = []
        for note_id, num, (entries, height) in measures:
            adjusted: list[tuple[NoteBlock, tuple[LineBox, ...]]] = []
            for block, lines in entries:
                if isinstance(block, ImageBlock):
                    height -= block.height_px * (1.0 - scale)
                    block = replace(
                        block, width_px=block.width_px * scale, height_px=block.height_px * scale
                    )
                adjusted.append((block, lines))
            result.append((note_id, num, (adjusted, height)))
        return separator + sum(measure[1] for _, _, measure in result), result

    def refs_in_rows(rows: Sequence[TableRow]) -> list[tuple[str, str]]:
        """New (unplaced) footnote refs in a set of rows, one nesting level deep."""
        out: list[tuple[str, str]] = []

        def visit(bs: Sequence[Block]) -> None:
            for b in bs:
                if isinstance(b, Paragraph):
                    for r in b.runs:
                        fid = r.style.footnote_ref
                        if (
                            fid
                            and fid in fns
                            and fid not in placed_notes
                            and not any(o == fid for o, _ in out)
                        ):
                            out.append((fid, r.text))
                elif isinstance(b, TableBlock):
                    for row in b.rows:
                        for cell in row.cells:
                            visit(cell.blocks)

        for row in rows:
            for cell in row.cells:
                visit(cell.blocks)
        return out

    def fit_chunk_with_notes(lines: Sequence[LineBox], i: int, take: int) -> int:
        """Reserve footnote space for refs in lines[i..i+take), shrinking ``take``."""
        while True:
            if take <= 0:
                return take
            refs = refs_in_lines(lines, i, take)
            if not refs:
                return take
            h, measures = measure_notes(refs)
            if not measures:
                return take
            chunk_h = 0.0
            for k in range(i, i + take):
                chunk_h += lines[k].height
            has_images = any(
                isinstance(block, ImageBlock)
                for _, _, (entries, _) in measures for block, _ in entries
            )
            flow_end = max(y + chunk_h, page_end_y[page.index])
            fits = flow_end + h <= bottom_y()
            if fits or (take == 1 and not col_has_content()):
                if not fits and has_images:
                    if col_idx > 0:
                        return 0
                    separator = FN_SEP if not page_notes[page.index] else 0.0
                    h, measures = shrink_note_images(measures, bottom_y() - flow_end, separator)
                # Commit (overflow rather than loop when even one line can't
                # co-fit in an empty column).
                commit_notes(measures, h)
                return take
            take -= 1

    def place_paragraph(block: Paragraph, lines: Sequence[LineBox]) -> None:
        nonlocal y
        # A glyph-bearing line that overhangs the content bottom by rounding
        # slop still belongs to the page; empty spacers get no allowance.
        tolerance = 0.5 if any(r.text.strip() for r in block.runs) else 0.0
        # keep-lines-together: a paragraph that would split moves WHOLE to the
        # next column/page - unless it can't fit on an empty one.
        if block.style.keep_lines_together is True and col_has_content():
            total = total_height(lines)
            if y + total > bottom_y() and total <= content_bottom - content_top:
                new_page()
        i = 0
        while i < len(lines):
            remaining = len(lines) - i
            fit = count_fit(lines, i, tolerance)
            if fit >= remaining:
                take = remaining
            else:
                take = fit
                # Widow/orphan control is OOXML's default (ON).
                widow = block.style.widow_control is not False
                if widow and remaining - take == 1:
                    take -= WIDOW_MIN - 1
                if widow and i == 0 and take > 0 and take < ORPHAN_MIN:
                    take = 0
                # Forced progress: in an empty column the rules yield.
                if take <= 0:
                    take = max(1, fit) if not col_has_content() else 0
            if take > 0 and has_notes:
                orig_take = take
                take = fit_chunk_with_notes(lines, i, take)
                # Re-verify widow/orphan constraints when footnote reservation shrank take.
                if take < orig_take and take > 0 and col_has_content():
                    widow = block.style.widow_control is not False
                    if widow and i == 0 and take < ORPHAN_MIN:
                        take = 0
                    elif widow and remaining - take == 1 and take > WIDOW_MIN - 1:
                        take -= WIDOW_MIN - 1
            if take > 0:
                place_run(block, lines, i, take)
                i += take
            if i >= len(lines):
                return
            new_page()

    def line_box_at(
        yy: float,
    ) -> tuple[float, float, tuple[float, float] | None] | None:
        """Line box at ``yy`` in the CURRENT column, shrunk by floats.

        ``None`` means no line box exists at all at this y - a float covers
        the whole line box with no usable gutter, and OOXML drops the text
        below the float rather than running it across the image.
        """
        x0 = col_x()
        x1 = col_x() + col_width
        center_band: tuple[float, float, float, float] | None = None
        band_h = 16.0
        for f in floats:
            if yy >= f.bottom or yy < f.top:
                continue
            if f.top_and_bottom:
                return None
            f_left, f_right = f.left, f.right
            if f.polygon is not None:
                span = polygon_horizontal_span(f.polygon, yy, min(f.bottom, yy + band_h))
                if span is None:
                    continue
                f_left, f_right = span
            if f.side == "left":
                x0 = max(x0, f_right + f.gutter_right)
            elif f.side == "right":
                x1 = min(x1, f_left - f.gutter_left)
            else:
                center_band = (f_left, f_right, f.gutter_left, f.gutter_right)
        if center_band is not None:
            c_left, c_right, c_gl, c_gr = center_band
            left_w = c_left - c_gl - x0
            right_x0 = c_right + c_gr
            right_w = x1 - right_x0
            left_ok = left_w >= 40
            right_ok = right_w >= 40
            if left_ok and right_ok:
                return x0, left_w, (right_x0, right_w)
            if left_ok:
                return x0, left_w, None
            if right_ok:
                return right_x0, right_w, None
            # A float spans the whole column and no gutter fits: OOXML drops the
            # text below the float instead of running it across the image.
            return None
        if x1 <= x0:
            # A side float swallowed the whole line box (full-page image).
            return None
        return x0, max(40.0, x1 - x0), None

    def register_anchored_float(
        ax: float,
        ay: float,
        w: float,
        h: float,
        wrap: Literal["block", "square"] | None,
        wrap_xml: str | None,
    ) -> None:
        info = parse_wrap_xml(wrap_xml)
        if info is not None:
            if info.mode == "none":
                return
            gl = info.dist_l_px if info.dist_l_px is not None else FLOAT_GUTTER
            gr = info.dist_r_px if info.dist_r_px is not None else FLOAT_GUTTER
            gt = info.dist_t_px if info.dist_t_px is not None else 0.0
            gb = info.dist_b_px if info.dist_b_px is not None else 0.0
            if info.mode == "topAndBottom":
                floats.append(
                    _Float(
                        left=ax,
                        right=ax + w,
                        top=ay - gt,
                        bottom=ay + h + gb,
                        side="center",
                        top_and_bottom=True,
                        gutter_left=gl,
                        gutter_right=gr,
                    )
                )
                return
            poly = (
                scale_wrap_polygon(info.polygon_norm, ax, ay, w, h)
                if info.polygon_norm is not None
                else None
            )
            floats.append(
                _Float(
                    left=ax,
                    right=ax + w,
                    top=ay - gt,
                    bottom=ay + h + gb,
                    side="center",
                    polygon=poly,
                    gutter_left=gl,
                    gutter_right=gr,
                )
            )
            return
        if wrap == "square":
            # Square wrap is symmetric in OOXML: text falls into whichever side
            # still has room, which is what the "center" carve-out does.
            floats.append(
                _Float(
                    left=ax,
                    right=ax + w,
                    top=ay,
                    bottom=ay + h,
                    side="center",
                )
            )

    def floats_active_at(yy: float) -> bool:
        return any(f.bottom > yy and yy >= f.top for f in floats)

    def place_anchored_image(img: ImageBlock) -> None:
        """wp:anchor: an absolutely-positioned image.

        ``anchor`` names the POSITION reference and ``wrap`` the TEXT FLOW, so
        the two are orthogonal exactly as in OOXML - an object may be placed
        absolutely AND yield text around itself. With ``wrap == "square"`` the
        block is still placed at its anchor, but it also claims a band that
        later text wraps around; without it the object is the ``wp:wrapNone``
        case and text simply runs behind/in front of it.
        """
        a = img.anchor
        if a is None:
            return
        if a.rel_from_h in ("page", "leftMargin"):
            ox = 0.0
        elif a.rel_from_h == "rightMargin":
            # Mirror margins move the right-hand edge with the binding side.
            ox = content_right
        elif a.rel_from_h == "column":
            ox = col_x()
        else:
            ox = content_x  # margin / character
        if a.rel_from_v in ("page", "topMargin"):
            oy = 0.0
        elif a.rel_from_v == "bottomMargin":
            oy = sec.page_height_px - sec.margin_px.bottom
        elif a.rel_from_v in ("paragraph", "line"):
            oy = y  # current flow position
        else:
            oy = sec.margin_px.top  # margin
        # wp:positionH/@wp:align positions the BOX inside its reference frame
        # instead of an offset (OOXML writes one OR the other, never both):
        # the page edges for relativeFrom="page", the column/text area
        # otherwise. OOXML's full-page behindDoc picture aligned right on the
        # page lands at page_width - width. Only ImageAnchor.align decides
        # this - ImageBlock.align also carries the paragraph alignment when no
        # anchor align was written, so it must not reposition offset anchors.
        if a.align is None:
            ax = ox + a.offset_x_px
        elif a.align == "right":
            if a.rel_from_h == "page":
                ax = sec.page_width_px - img.width_px
            elif a.rel_from_h == "column":
                ax = col_x() + col_width - img.width_px
            else:
                ax = content_right - img.width_px
        elif a.align == "center":
            if a.rel_from_h == "page":
                ax = (sec.page_width_px - img.width_px) / 2.0
            elif a.rel_from_h == "column":
                ax = col_x() + (col_width - img.width_px) / 2.0
            else:
                ax = content_x + (content_right - content_x - img.width_px) / 2.0
        else:
            ax = ox  # wp:align="left" - flush with the frame origin
        # wp:positionV/@wp:align - same "align OR offset, never both" contract
        # as the horizontal axis.
        if a.valign is None:
            ay = oy + a.offset_y_px
        elif a.rel_from_v == "page":
            ay = _anchor_valign_y(a.valign, 0.0, sec.page_height_px, img.height_px)
        elif a.rel_from_v == "margin":
            ay = _anchor_valign_y(
                a.valign,
                sec.margin_px.top,
                sec.page_height_px - sec.margin_px.top - sec.margin_px.bottom,
                img.height_px,
            )
        else:
            ay = oy + a.offset_y_px
        page.blocks.append(
            _PB(
                block_id=img.id,
                x=ax,
                y=ay,
                first_line_index=0,
                lines=[],
                image=_anchored_image_payload(img, a),
            )
        )
        register_anchored_float(ax, ay, img.width_px, img.height_px, img.wrap, img.wrap_xml)

    def place_image(img: ImageBlock) -> None:
        nonlocal y
        if img.anchor is not None:
            place_anchored_image(img)
            return
        if y + img.height_px > bottom_y() and col_has_content():
            new_page()
        floating = img.wrap == "square" and img.align != "center"
        slack = col_width - img.width_px
        if img.align == "center":
            x = col_x() + slack / 2
        elif img.align == "right":
            x = col_x() + slack
        else:
            x = col_x()
        page.blocks.append(
            _PB(
                block_id=img.id,
                x=x,
                y=y,
                first_line_index=0,
                lines=[],
                image=PlacedImage(
                    src=img.src,
                    width=img.width_px,
                    height=img.height_px,
                    crop=img.crop if img.crop else None,
                    rotation=img.rotation if img.rotation else None,
                ),
            )
        )
        if floating:
            # Text flows beside the image: register the float, do NOT advance y.
            floats.append(
                _Float(
                    left=x,
                    right=x + img.width_px,
                    top=y,
                    bottom=y + img.height_px,
                    side="right" if img.align == "right" else "left",
                )
            )
        else:
            y += img.height_px

    def place_equation(eqb: EquationBlock, box: MathBox) -> None:
        nonlocal y
        h = box.ascent + box.descent
        if y + h > bottom_y() and col_has_content():
            new_page()
        align = eqb.align if eqb.align is not None else "center"
        slack = col_width - box.width
        if align == "center":
            x = col_x() + slack / 2
        elif align == "right":
            x = col_x() + slack
        else:
            x = col_x()
        page.blocks.append(
            _PB(
                block_id=eqb.id,
                x=x,
                y=y,
                first_line_index=0,
                lines=[],
                equation=PlacedEquation(
                    box=box, width=box.width, height=h, baseline=box.ascent
                ),
            )
        )
        y += h

    def place_custom(cb: CustomBlock, h: float) -> None:
        nonlocal y
        if y + h > bottom_y() and col_has_content():
            new_page()
        page.blocks.append(
            _PB(
                block_id=cb.id,
                x=col_x(),
                y=y,
                first_line_index=0,
                lines=[],
                custom=PlacedCustom(
                    custom_type=cb.custom_type, data=cb.data, width=col_width, height=h
                ),
            )
        )
        y += h

    def place_anchored_shape(sb: ShapeBlock) -> None:
        """wp:anchor - mirrors place_anchored_image (see there for the
        anchor/wrap orthogonality)."""
        a = sb.anchor
        if a is None:
            return
        if a.rel_from_h in ("page", "leftMargin"):
            ox = 0.0
        elif a.rel_from_h == "rightMargin":
            # Mirror margins move the right-hand edge with the binding side.
            ox = content_right
        elif a.rel_from_h == "column":
            ox = col_x()
        else:
            ox = content_x  # margin / character
        if a.rel_from_v in ("page", "topMargin"):
            oy = 0.0
        elif a.rel_from_v == "bottomMargin":
            oy = sec.page_height_px - sec.margin_px.bottom
        elif a.rel_from_v in ("paragraph", "line"):
            oy = y
        else:
            oy = sec.margin_px.top
        ps = _placed_shape_of(
            sb, compat_spacing=doc.compat_do_not_use_html_paragraph_auto_spacing is True
        )
        ps = replace(
            ps,
            z=a.z if a.z is not None else 0,
            behind=True if a.behind else None,
            front=None if a.behind else True,
        )
        if a.align is None:
            ax = ox + a.offset_x_px
        elif a.align == "right":
            if a.rel_from_h == "page":
                ax = sec.page_width_px - sb.width_px
            elif a.rel_from_h == "column":
                ax = col_x() + col_width - sb.width_px
            else:
                ax = content_right - sb.width_px
        elif a.align == "center":
            if a.rel_from_h == "page":
                ax = (sec.page_width_px - sb.width_px) / 2.0
            elif a.rel_from_h == "column":
                ax = col_x() + (col_width - sb.width_px) / 2.0
            else:
                ax = content_x + (content_right - content_x - sb.width_px) / 2.0
        else:
            ax = ox
        if a.valign is None:
            ay = oy + a.offset_y_px
        elif a.rel_from_v == "page":
            ay = _anchor_valign_y(a.valign, 0.0, sec.page_height_px, ps.height)
        elif a.rel_from_v == "margin":
            ay = _anchor_valign_y(
                a.valign,
                sec.margin_px.top,
                sec.page_height_px - sec.margin_px.top - sec.margin_px.bottom,
                ps.height,
            )
        else:
            ay = oy + a.offset_y_px
        page.blocks.append(
            _PB(
                block_id=sb.id,
                x=ax,
                y=ay,
                first_line_index=0,
                lines=[],
                shape=ps,
            )
        )
        register_anchored_float(ax, ay, sb.width_px, ps.height, sb.wrap, sb.wrap_xml)

    def place_shape(sb: ShapeBlock) -> None:
        nonlocal y
        if sb.anchor is not None:
            place_anchored_shape(sb)
            return
        # A square-wrap shape floats at any alignment: center sits mid-column with
        # text wrapping on BOTH sides.
        floating = sb.wrap == "square"
        slack = col_width - sb.width_px
        if sb.align == "center":
            x = col_x() + slack / 2
        elif sb.align == "right":
            x = col_x() + slack
        else:
            x = col_x()
        ps = _placed_shape_of(
            sb,
            compat_spacing=doc.compat_do_not_use_html_paragraph_auto_spacing is True,
            avail_width=col_x() + col_width - x,
        )
        if y + ps.height > bottom_y() and col_has_content():
            new_page()
        page.blocks.append(
            _PB(
                block_id=sb.id,
                x=x,
                y=y,
                first_line_index=0,
                lines=[],
                shape=ps,
            )
        )
        if floating:
            side: Literal["left", "right", "center"] = (
                "center"
                if sb.align == "center"
                else ("right" if sb.align == "right" else "left")
            )
            floats.append(
                _Float(
                    left=x,
                    right=x + sb.width_px,
                    top=y,
                    bottom=y + ps.height,
                    side=side,
                )
            )
        else:
            y += ps.height

    def place_paragraph_floating(p: Paragraph) -> None:
        nonlocal y
        segments = get_prepared(p)
        levels = _paragraph_levels(p)
        palign = effective_align(p.style.align, p.style.direction)
        first = True
        line_idx = 0
        placed: _PB | None = None
        # Lines are assembled from mutable working fragments and frozen only when
        # this function returns: the justify pass mutates the PREVIOUS line's
        # fragments after that line was pushed.
        created: list[tuple[_PB, list[list[_RawFrag]]]] = []

        def decorate_float() -> None:
            if placed is not None and placed.lines:
                d = _para_decor_for(
                    p.style,
                    col_width - indent_of(p) - right_indent_of(p),
                    _sum_line_heights(placed.lines),
                )
                if d is not None:
                    placed.para_decor = d

        def push_line(
            frags: list[_RawFrag],
            height: float,
            ascent: float,
            empty_offset: int | None = None,
        ) -> None:
            nonlocal y, line_idx, placed
            if placed is None:
                placed = _PB(
                    block_id=p.id,
                    x=col_x() + indent_of(p),
                    y=y,
                    first_line_index=line_idx,
                    lines=[],
                    text_len=sum(u16_len(r.text) for r in p.runs),
                    hidden_ranges=hidden_run_ranges(p.runs),
                )
                marker = markers.get(p.id) if line_idx == 0 else None
                if marker is not None:
                    # Beside a float the line text is shifted right; hang the marker
                    # off the FIRST line's actual start. RTL: hang past the right edge.
                    if p.style.direction == "rtl":
                        right_edge = 0.0
                        for rf in frags:
                            right_edge = max(right_edge, rf.frag.x + rf.frag.width)
                        marker_w = measure_text_width(
                            marker.text, char_style_to_font(marker.style)
                        )
                        mx = placed.x + right_edge + max(
                            0.0, marker.hanging_px - marker_w
                        )
                    else:
                        mx = placed.x + (frags[0].frag.x if frags else 0.0) - marker.hanging_px
                    placed.marker = BlockMarker(
                        text=marker.text, style=marker.style, x=mx
                    )
                page.blocks.append(placed)
                created.append((placed, []))
            placed.lines.append(
                LineBox(
                    y=y - placed.y,
                    height=height,
                    ascent=ascent,
                    fragments=(),
                    empty_offset=empty_offset,
                )
            )
            created[-1][1].append(frags)
            y += height
            line_idx += 1

        for seg in segments:
            run_starts = _seg_run_offsets(seg.runs, seg.start_offset)
            run_cursors = [0] * len(seg.runs)
            cursor: RichInlineCursor | None = None
            produced = False
            # Buffered previous line for justify: held until the next line confirms
            # it isn't the segment's last. Reset per segment.
            justify_prev: tuple[list[_RawFrag], float] | None = None

            while True:
                snapshot = list(run_cursors)
                box = line_box_at(y)
                if box is None:
                    # OOXML drops text below a float that swallows the whole
                    # line box (full-page image); the paragraph continues
                    # under it, spilling to the next page when that is past
                    # the bottom margin.
                    yy = y
                    for f in floats:
                        if f.top <= yy < f.bottom:
                            yy = f.bottom
                    y = yy
                    if y >= bottom_y() and col_has_content():
                        new_page()
                    continue
                box_x0, box_width, box_right = box
                indent = p.style.indent_first_line_px if first else 0.0
                grid_pitch = _grid_pitch_px(sec)
                bl = _break_next_line(
                    p,
                    seg,
                    max(24.0, box_width - indent_of(p) - indent - right_indent_of(p)),
                    cursor,
                    run_starts,
                    run_cursors,
                    grid_pitch,
                    allow_justify_shrink=(
                        _has_wp_justification(doc) and palign == "justify" and box_right is None
                    ),
                )
                if bl is None:
                    break
                # Centered-float band: continue the SAME visual line
                # into the right-hand gap that flanks the shape.
                right = (
                    _break_next_line(
                        p,
                        seg,
                        max(24.0, box_right[1] - right_indent_of(p)),
                        bl.end,
                        run_starts,
                        run_cursors,
                        grid_pitch,
                    )
                    if box_right is not None
                    else None
                )
                line_height = max(bl.height, right.height if right is not None else 0.0)
                line_ascent = max(bl.ascent, right.ascent if right is not None else 0.0)
                if y + line_height > bottom_y() and col_has_content():
                    for k in range(len(run_cursors)):
                        run_cursors[k] = snapshot[k]
                    decorate_float()
                    new_page()  # floats cleared; the line re-breaks at full width
                    placed = None
                    continue
                if levels is not None and bl.frags:
                    reordered, new_width = _bidi_reorder_line(bl.frags, levels)
                    bl.frags = reordered
                    bl.width = new_width
                left_in = indent_of(p)
                slack = max(0.0, box_width - left_in - indent - right_indent_of(p) - bl.width)
                start_x = box_x0 - col_x() + left_in + indent
                if palign == "center":
                    start_x += slack / 2
                elif palign == "right":
                    start_x += slack
                for rf in bl.frags:
                    rf.frag.x += start_x
                frags = list(bl.frags)
                # `box.right!`); the extra guard is what lets Python narrow it.
                if right is not None and box_right is not None:
                    if levels is not None and right.frags:
                        reordered, new_width = _bidi_reorder_line(right.frags, levels)
                        right.frags = reordered
                        right.width = new_width
                    r_slack = box_right[1] - right_indent_of(p) - right.width
                    # placed.x already bakes in the paragraph's left indent, and the
                    # left gap adds it on top; the right gap must NOT - subtract it
                    # back so right-gap text lands at box.right.x0.
                    r_start_x = box_right[0] - col_x() - indent_of(p)
                    if palign == "center":
                        r_start_x += r_slack / 2
                    elif palign == "right":
                        r_start_x += r_slack
                    for rf in right.frags:
                        rf.frag.x += r_start_x
                    frags = frags + right.frags
                # Justify the PREVIOUS line now that this one exists; buffer this
                # line for the same decision next iteration. A two-gap
                # centered-float line stays ragged and flushes the buffer.
                if palign == "justify":
                    if justify_prev is not None:
                        _justify_line(justify_prev[0], justify_prev[1])
                    if right is None and slack < 0:
                        _justify_line(bl.frags, slack)
                        justify_prev = None
                    else:
                        justify_prev = None if right is not None else (list(bl.frags), slack)
                push_line(frags, line_height, line_ascent)
                cursor = right.end if right is not None else bl.end
                first = False
                produced = True

            if not produced:
                h_m, a_m = _empty_line_metrics(p, _grid_pitch_px(sec))
                if y + h_m > bottom_y() and col_has_content():
                    decorate_float()
                    new_page()
                    placed = None
                push_line([], h_m, a_m, seg.start_offset)
                first = False
        decorate_float()
        # Freeze every line this call assembled, now that justify cannot
        # touch the working fragments.
        for pb, raw_lines in created:
            pb.lines = [
                replace(line, fragments=tuple(_freeze_frag(rf.frag) for rf in raw))
                for line, raw in zip(pb.lines, raw_lines, strict=False)
            ]

    def place_table_float(m: _MTable) -> bool:
        """Floating table (``w:tblpPr``): anchor the table at its frame position.

        Mirrors the anchored-image path: the table is placed at an origin derived from the
        horizontal reference frame (``page``/``margin``/``text``) and the vertical frame
        (``text`` = the current flow position, ``margin``/ ``page`` absolute).
        ``left_align``/``top_align`` (``w:tblpXSpec`` / ``w:tblpYSpec``) supersede the
        explicit offset per axis; page- and margin- and text-relative horizontal
        inside/outside follows the displayed page number. The float registers a centre
        """
        fp = m.block.float_props
        if fp is None:
            return False
        has_row_span = any(
            c.row_span is not None and c.row_span > 1 for r in m.block.rows for c in r.cells
        )
        if has_row_span:
            return False
        if fp.horz_anchor == "page":
            ox, frame_w = 0.0, sec.page_width_px
        elif fp.horz_anchor in ("text", "column"):
            ox, frame_w = col_x(), col_width
        else:
            ox, frame_w = content_x, content_right - content_x
        # Match the displayed numbering computed by the page-number post-pass.
        # Most documents have no restart, so do not scan prior pages in that case.
        displayed_number = page.index + 1
        if (
            fp.horz_anchor in ("page", "margin", "text")
            and fp.left_align in ("inside", "outside")
            and any(section.props.page_number_start is not None for section in sections)
        ):
            for i in range(page.index, -1, -1):
                props = page_sections[i]
                if (
                    props.page_number_start is not None
                    and (i == 0 or page_sections[i - 1] is not props)
                ):
                    displayed_number = props.page_number_start + page.index - i
                    break
        if fp.left_align:
            if fp.left_align == "center":
                ax = ox + (frame_w - m.table_width) / 2.0
            elif fp.left_align == "right" or (
                fp.horz_anchor in ("page", "margin", "text")
                and (
                    (fp.left_align == "inside" and displayed_number % 2 == 0)
                    or (fp.left_align == "outside" and displayed_number % 2 == 1)
                )
            ):
                ax = ox + frame_w - m.table_width
            else:  # left edge or unsupported nonstandard anchor
                ax = ox
        else:
            ax = ox + (fp.left_offset_px if fp.left_offset_px is not None else 0.0)
        if fp.vert_anchor == "page":
            oy = 0.0
            frame_h = sec.page_height_px
        elif fp.vert_anchor == "margin":
            oy = sec.margin_px.top
            frame_h = sec.page_height_px - sec.margin_px.top - sec.margin_px.bottom
        else:  # text: anchor at the current flow position
            oy = y
            frame_h = max(0.0, bottom_y() - oy)
        if fp.top_align:
            if fp.vert_anchor == "text" and fp.top_align in ("top", "center", "bottom"):
                ay = oy
            elif fp.top_align == "center":
                ay = oy + max(0.0, (frame_h - m.height) / 2.0)
            elif fp.top_align == "bottom":
                ay = oy + max(0.0, frame_h - m.height)
            else:  # top (and inside/outside - unsupported, kept at frame origin)
                ay = oy
        else:
            ay = oy + (fp.top_offset_px if fp.top_offset_px is not None else 0.0)
        if ay + m.height > sec.page_height_px - sec.margin_px.bottom + 0.5:
            return False  # cannot hold it below/above the margins: in-flow fallback
        page.blocks.append(
            _place_table(
                m.block,
                m.rows,
                m.col_widths,
                ax,
                ay,
                m.table_width,
                0,
                cell_list_ctx,
                doc.compat_do_not_use_html_paragraph_auto_spacing is True,
            )
        )
        gl = fp.left_from_text_px if fp.left_from_text_px is not None else FLOAT_GUTTER
        gr = fp.right_from_text_px if fp.right_from_text_px is not None else FLOAT_GUTTER
        gt = fp.top_from_text_px if fp.top_from_text_px is not None else 0.0
        gb = fp.bottom_from_text_px if fp.bottom_from_text_px is not None else 0.0
        floats.append(
            _Float(
                left=ax,
                right=ax + m.table_width,
                top=ay - gt,
                bottom=ay + m.height + gb,
                side="center",
                gutter_left=gl,
                gutter_right=gr,
            )
        )
        return True

    def place_table_chunked(m: _MTable) -> None:
        nonlocal y
        rows = list(m.rows)
        # A vertical merge can't survive a row-boundary split, so a merged table
        # that fits on a full page moves WHOLE to the next column/page.
        has_row_span = any(
            c.row_span is not None and c.row_span > 1
            for r in m.block.rows
            for c in r.cells
        )
        if (
            has_row_span
            and col_has_content()
            and y + m.height > bottom_y()
            and m.height <= content_bottom - content_top
        ):
            new_page()
        # Repeat-header rows (w:tblHeader): the LEADING contiguous header rows are
        # re-drawn at the top of every continuation chunk.
        header_count = 0
        while header_count < len(rows) and header_count < len(m.block.rows):
            rp = m.block.rows[header_count].props
            if rp is None or not rp.repeat_header:
                break
            header_count += 1
        header_has_row_span = any(
            c.row_span > 1 for r in rows[:header_count] for c in r.cells
        )
        repeat_header = (
            header_count > 0 and header_count < len(rows) and not header_has_row_span
        )
        header_rows = list(rows[:header_count]) if repeat_header else []
        header_height = sum(r.height for r in header_rows)
        if repeat_header and header_rows:
            # OOXML: repeated header rows don't stay alone at the bottom of a page.
            # When the first row after the header rows can't start under
            # them there, and the page already holds something, the table starts
            # on the next page. Rows here are never split mid-row (the chunk
            # loop breaks on row boundaries only), so "can't start" is simply
            # the row being taller than the room left under the headers.
            if col_has_content():
                first_after = m.rows[header_count]
                room = bottom_y() - y - header_height
                if first_after.height > room:
                    new_page()
        ri = 0
        while ri < len(rows):
            repeat = repeat_header and ri >= header_count
            top_used = header_height if repeat else 0.0
            fit = 0
            yy = y + top_used
            while ri + fit < len(rows) and yy + rows[ri + fit].height <= bottom_y():
                yy += rows[ri + fit].height
                fit += 1
            if fit == 0:
                if col_has_content():
                    # OOXML breaks a row at a line boundary unless w:cantSplit
                    # holds it together.  Only plain paragraph rows are cut;
                    # anything with spacing, a span or an object moves whole.
                    row = rows[ri]
                    props = m.block.rows[ri].props if ri < len(m.block.rows) else None
                    room = bottom_y() - y - top_used
                    split = None
                    if (
                        (props is None or not props.cant_split)
                        and not (
                            props is not None
                            and props.height is not None
                            and props.height.rule == "exact"
                        )
                        and not refs_in_rows(m.block.rows[ri : ri + 1])
                    ):
                        split = _split_paragraph_row(row, room)
                    if split is not None:
                        top_row, bottom_row = split
                        if repeat:
                            page.blocks.append(
                                _place_table(
                                    m.block,
                                    header_rows,
                                    m.col_widths,
                                    col_x() + m.x_offset,
                                    y,
                                    m.table_width,
                                    0,
                                    cell_list_ctx,
                                    doc.compat_do_not_use_html_paragraph_auto_spacing
                                    is True,
                                )
                            )
                            y += header_height
                        page.blocks.append(
                            _place_table(
                                m.block,
                                [top_row],
                                m.col_widths,
                                col_x() + m.x_offset,
                                y,
                                m.table_width,
                                ri,
                                cell_list_ctx,
                                doc.compat_do_not_use_html_paragraph_auto_spacing is True,
                            )
                        )
                        y += top_row.height
                        rows[ri] = bottom_row
                        new_page()
                        continue
                    new_page()
                    continue
                fit = 1  # row taller than an empty column: overflow rather than loop
            # Footnote refs inside these rows reserve page-bottom space; shrink the
            # chunk until rows + notes co-fit.
            pending_notes: list[tuple[str, str, _NoteMeasure]] = []
            pending_notes_h = 0.0
            while True:
                refs = refs_in_rows(m.block.rows[ri : ri + fit])
                if not refs:
                    break
                h, measures = measure_notes(refs)
                if not measures:
                    break
                chunk_h = top_used
                for k in range(ri, ri + fit):
                    chunk_h += rows[k].height
                has_images = any(
                    isinstance(block, ImageBlock)
                    for _, _, (entries, _) in measures for block, _ in entries
                )
                flow_end = max(y + chunk_h, page_end_y[page.index]) if has_images else y + chunk_h
                if flow_end + h <= bottom_y() or (fit == 1 and not col_has_content()):
                    if flow_end + h > bottom_y() and has_images:
                        if col_idx > 0:
                            fit = 0
                            break
                        separator = FN_SEP if not page_notes[page.index] else 0.0
                        h, measures = shrink_note_images(
                            measures, bottom_y() - flow_end, separator
                        )
                    pending_notes = measures
                    pending_notes_h = h
                    break
                fit -= 1
                if fit == 0:
                    break  # even one row + its notes overflow → next page
            if fit == 0:
                new_page()
                continue
            if pending_notes:
                commit_notes(pending_notes, pending_notes_h)
            if repeat:
                # Repeated header band - its own contiguous placed block.
                page.blocks.append(
                    _place_table(
                        m.block,
                        header_rows,
                        m.col_widths,
                        col_x() + m.x_offset,
                        y,
                        m.table_width,
                        0,
                        cell_list_ctx,
                        doc.compat_do_not_use_html_paragraph_auto_spacing is True,
                    )
                )
                y += header_height
            chunk = rows[ri : ri + fit]
            page.blocks.append(
                _place_table(
                    m.block,
                    chunk,
                    m.col_widths,
                    col_x() + m.x_offset,
                    y,
                    m.table_width,
                    ri,
                    cell_list_ctx,
                    doc.compat_do_not_use_html_paragraph_auto_spacing is True,
                )
            )
            y += sum(r.height for r in chunk)
            ri += fit
            if ri < len(rows):
                # The next row may still leave at least one line worth of
                # room.  OOXML cuts it there instead of moving the whole row
                # and leaving a gap at the bottom of the page.
                row = rows[ri]
                props = m.block.rows[ri].props if ri < len(m.block.rows) else None
                room = bottom_y() - y
                split = None
                if (
                    (props is None or not props.cant_split)
                    and not (
                        props is not None
                        and props.height is not None
                        and props.height.rule == "exact"
                    )
                    and not refs_in_rows(m.block.rows[ri : ri + 1])
                ):
                    split = _split_paragraph_row(row, room)
                if split is not None:
                    top_row, bottom_row = split
                    page.blocks.append(
                        _place_table(
                            m.block,
                            [top_row],
                            m.col_widths,
                            col_x() + m.x_offset,
                            y,
                            m.table_width,
                            ri,
                            cell_list_ctx,
                            doc.compat_do_not_use_html_paragraph_auto_spacing is True,
                        )
                    )
                    y += top_row.height
                    rows[ri] = bottom_row
                new_page()

    def cs_suppresses(cur: _Measured | None, adj: _Measured | None) -> bool:
        """Contextual spacing (docx w:contextualSpacing) - same-style neighbours."""
        return (
            isinstance(cur, _MPara)
            and isinstance(adj, _MPara)
            and cur.block.style.contextual_spacing is True
            and cur.block.style.named_style == adj.block.style.named_style
        )

    def atomic_kind(x: _Measured | None) -> bool:
        """Two directly-adjacent atomics sit FLUSH - the gap belongs around them."""
        if x is None:
            return False
        if isinstance(x, (_MTable, _MEquation, _MCustom)):
            return True
        if isinstance(x, _MShape):
            return x.block.anchor is None
        if isinstance(x, _MImage):
            return x.block.anchor is None
        return False

    def prev_of(i: int) -> _Measured | None:
        return measured[i - 1] if i > 0 else None

    def next_of(i: int) -> _Measured | None:
        return measured[i + 1] if i + 1 < len(measured) else None

    def word_space_before(cur: _MPara, prev: _Measured | None) -> float:
        """Collapse adjacent paragraph spacing unless the compatibility flag adds it.

        Atomic neighbours do not participate in paragraph spacing collapse.
        """
        sb = cur.block.style.space_before_px
        if doc.compat_do_not_use_html_paragraph_auto_spacing is True:
            return sb
        if sb <= 0.0 or not isinstance(prev, _MPara):
            return sb
        return max(0.0, sb - prev.block.style.space_after_px)

    def apply_page_valign() -> None:
        """
        Vertical page alignment (``w:sectPr/w:vAlign``).

        Each page aligns the body as the section it STARTED in asks - a design
        finished when the next section begins still aligns as its own. The free
        space sits below the footnote reservation and INCLUDES the last
        paragraph's space-after (OOXML for Mac 16.113.4 keeps space-after inside
        the justified height); notes are appended after this pass has run.
        """
        if not any(s.props.valign in ("center", "both", "bottom") for s in sections):
            # No section asks for vertical alignment: the loop below would
            # read `page_sections[i].valign` only to continue, i.e. a 64k-step
            # Python walk for nothing on the common document.
            return
        for pg in pages:
            ps = page_sections[pg.index]
            want = ps.valign
            if want not in ("center", "both", "bottom") or not pg.blocks:
                continue
            cols = ps.columns
            if want == "both" and cols is not None and cols.count > 1:
                # Justify spreads blocks across a SINGLE column only; a
                # multi-column page stays where it is.
                continue
            space = pg.content_bottom_px - page_reserved[pg.index]
            space -= page_end_y[pg.index]
            if space <= 0.0:
                continue
            if want in ("center", "bottom"):
                # The whole body moves down - it still starts at contentTop.
                # Apply only the delta: a restored block already carries the
                # shift it received in the previous pass (align_dy).
                target = space * (0.5 if want == "center" else 1.0)
                for b in pg.blocks:
                    delta = target - b.align_dy
                    if delta:
                        _shift_placed_inplace(b, delta)
                continue
            # "both" = OOXML's Justified: even gaps between the top-level
            # blocks, the last one's bottom landing on the bottom margin.
            front = len(pg.blocks)
            start = 0
            while start < front and _is_anchored(pg.blocks[start]):
                start += 1  # leading out-of-flow objects open no gap
            cuts = sorted({mk for mk in page_marks[pg.index] if start < mk < front})
            if not cuts:
                continue  # one block on the page: it stays at the top
            gap = space / len(cuts)
            for i, b in enumerate(pg.blocks):
                k = bisect_right(cuts, i)
                if k:
                    delta = gap * k - b.align_dy
                    if delta:
                        _shift_placed_inplace(b, delta)

    # ---- keystroke-incremental flow (prefix/suffix jump) ------------------
    # Re-flowing every block costs ~0.7s of each keystroke. Placement is
    # deterministic - same measured inputs + same start state give the same pages -
    # so the previous full pass's artifacts can be ADOPTED around the edited
    # window: the unchanged prefix [0, t) restores its checkpoints (page
    # cursor, geometry, a truncated boundary page), and as soon as the live
    # state re-converges on a prior checkpoint (height-neutral edits
    # re-converge immediately) the unchanged suffix is attached verbatim from
    # the prior pages. Any mismatch - width/section/membership change,
    # footnotes/endnotes, a raw-band pass, a diverged cursor - falls back to
    # the full walk below, byte-identical to the non-incremental path.
    def capture_state() -> _Ckpt:
        return (
            page.index,
            y,
            col_idx,
            col_start_count,
            reserved,
            sec_idx,
            sec,
            _even_page,
            tuple(floats),
            len(page.blocks),
            len(page_marks[page.index]),
            page_end_y[page.index],
        )

    def state_matches(c: _Ckpt) -> bool:
        return (
            page.index == c[0]
            and y == c[1]
            and col_idx == c[2]
            and col_start_count == c[3]
            and reserved == c[4]
            and sec_idx == c[5]
            and sec is c[6]
            and _even_page == c[7]
            and tuple(floats) == c[8]
            and len(page.blocks) == c[9]
            and len(page_marks[page.index]) == c[10]
            and page_end_y[page.index] == c[11]
        )

    def checkpoint_has_anchors(art_in: _Artifacts, index: int) -> bool:
        # Checkpoints count flow-order blocks, but completed pages are sorted
        # into paint order. Their slices are unsafe when anchors are present,
        # except at index 0 (blocks[:0] / blocks[0:] never slice mid-page).
        ckpt = art_in.ckpts[index]
        if ckpt[9] == 0:
            return False
        return any(_is_anchored(b) for b in art_in.pages[ckpt[0]].blocks)

    def keep_predecessor(entries: Sequence[_Measured], index: int) -> bool:
        if index <= 0:
            return False
        previous = entries[index - 1]
        if not isinstance(previous, _MPara):
            return False
        if previous.block.style.keep_with_next is True:
            return True
        before_previous = entries[index - 2] if index > 1 else None
        return (
            all(not run.text.strip() for run in previous.block.runs)
            and isinstance(before_previous, _MPara)
            and before_previous.block.style.keep_with_next is True
        )

    def restore_prefix(art_in: _Artifacts, prefix_len: int) -> None:
        """Adopt the prior pass's pages/state for elements ``[0, prefix_len)``."""
        nonlocal pages, page, y, col_idx, col_start_count, reserved
        nonlocal sec_idx, floats, page_sections, page_marks, page_end_y
        nonlocal page_notes, page_reserved
        c = art_in.ckpts[prefix_len]
        p_idx, b_len, m_len = c[0], c[9], c[10]
        pages = list(art_in.pages[:p_idx]) + [
            replace(art_in.pages[p_idx], blocks=art_in.pages[p_idx].blocks[:b_len])
        ]
        page = pages[p_idx]
        page_sections = list(art_in.page_sections[: p_idx + 1])
        # The per-page inner lists are SHARED, not copied. An adopted page is
        # never appended to again - the flow fills only the page it is on, and
        # that page's entries are rebuilt below - so copying 64k of them on
        # every keystroke bought nothing (it was a third of the warm prologue
        # on the 64k-page fixture). The cast states that invariant for the
        # checker: only the live page is ever mutated, and it is a list.
        page_marks = cast(
            "list[list[int]]",
            list(art_in.page_marks[:p_idx]) + [list(art_in.page_marks[p_idx][:m_len])],
        )
        # The abandoned boundary page really ended at the restore cursor.
        page_end_y = list(art_in.page_end_y[:p_idx]) + [max(c[11], c[1])]
        page_notes = cast(
            "list[list[str]]",
            list(art_in.page_notes[:p_idx]) + [list(art_in.page_notes[p_idx])],
        )
        page_reserved = list(art_in.page_reserved[: p_idx + 1])
        y = c[1]
        col_idx = c[2]
        col_start_count = c[3]
        reserved = c[4]
        sec_idx = c[5]
        floats = list(c[8])
        apply_section(c[6], even_page=c[7])
        toc_placements.update(art_in.toc)

    def restore_suffix(art_in: _Artifacts, bi_at: int) -> None:
        """Attach the prior pass's output from element ``bi_at`` onward.

        The live cursor already matches the checkpoint (the caller verified),
        so only the page SEQUENCE after the current one is swapped in - plus
        the remainder of the current page, which the unchanged suffix would
        have continued filling verbatim. Live-built pages (prefix + the
        re-flowed window) are kept: they hold the edited content.
        """
        nonlocal pages, page_sections, page_marks, page_end_y
        nonlocal page_notes, page_reserved
        c = art_in.ckpts[bi_at]
        q, b_len, m_len = c[0], c[9], c[10]
        pages[q].blocks.extend(art_in.pages[q].blocks[b_len:])
        page_marks[q].extend(art_in.page_marks[q][m_len:])
        pages = pages + list(art_in.pages[q + 1 :])
        page_sections = page_sections + list(art_in.page_sections[q + 1 :])
        page_marks = cast(
            "list[list[int]]", page_marks + list(art_in.page_marks[q + 1 :])
        )
        page_end_y = page_end_y[: q + 1] + list(art_in.page_end_y[q + 1 :])
        # Shared inner lists: every page after q is adopted verbatim, so the
        # flow never appends to them (only page q, the live one, is extended).
        page_notes = cast(
            "list[list[str]]", page_notes[: q + 1] + list(art_in.page_notes[q + 1 :])
        )
        page_reserved = page_reserved[: q + 1] + list(art_in.page_reserved[q + 1 :])
        # Entries placed live during the re-flowed window win; the prior
        # suffix entries (whose chunks ride the attached pages) fill the rest.
        for k, v in art_in.toc.items():
            toc_placements.setdefault(k, v)
        page_end_y[q] = art_in.page_end_y[q]

    jump_page_delta = 0
    shifted_start_page: int | None = None
    _pending_shift_delta: int | None = None

    def _block_has_parity_float(blk: Block) -> bool:
        if isinstance(blk, TableBlock):
            fl = blk.float_props
            return fl is not None and (
                fl.left_align in ("inside", "outside")
                or fl.top_align in ("inside", "outside")
            )
        if isinstance(blk, (ImageBlock, ShapeBlock)):
            anc = blk.anchor
            return anc is not None and (
                getattr(anc, "align_h", None) in ("inside", "outside")
                or getattr(anc, "horz_align", None) in ("inside", "outside")
            )
        return False

    has_parity_float = any(
        _block_has_parity_float(b) for b in doc.blocks if not isinstance(b, Paragraph)
    )

    def state_matches_shifted(c: _Ckpt, live_bi: int, target_bi: int) -> int | None:
        if not can_shift_splice or prev_art is None:
            return None
        page_delta = page.index - c[0]
        if page_delta == 0:
            return None
        if not (
            y == c[1]
            and col_idx == c[2]
            and col_start_count == c[3]
            and reserved == c[4]
            and sec_idx == c[5]
            and sec is c[6]
            and (not _mirror or _even_page == c[7])
            and (not has_parity_float or page_delta % 2 == 0)
            and tuple(floats) == c[8]
            and len(page.blocks) == c[9]
            and len(page_marks[page.index]) == c[10]
            and page_end_y[page.index] == c[11]
        ):
            return None
        if c[9] > 0 and not (
            live_bi > 0
            and target_bi > 0
            and measured[live_bi - 1] is prev_art.measured[target_bi - 1]
            and not any(_is_anchored(b) for b in page.blocks)
            and not checkpoint_has_anchors(prev_art, target_bi)
        ):
            return None
        return page_delta

    def restore_suffix_shifted(
        art_in: _Artifacts, bi_at: int, page_delta: int
    ) -> None:
        nonlocal pages, page, page_sections, page_marks, page_end_y
        nonlocal page_notes, page_reserved, shifted_start_page, jump_page_delta
        c = art_in.ckpts[bi_at]
        q, b_len, m_len = c[0], c[9], c[10]
        cur_q = page.index
        jump_page_delta = page_delta
        if b_len == 0:
            shifted_start_page = cur_q
            pages.pop()
            page_sections.pop()
            page_marks.pop()
            page_end_y.pop()
            page_notes.pop()
            page_reserved.pop()
            src_slice = slice(q, None)
        else:
            shifted_start_page = cur_q + 1
            pages[cur_q].blocks.extend(art_in.pages[q].blocks[b_len:])
            page_marks[cur_q].extend(art_in.page_marks[q][m_len:])
            page_end_y[cur_q] = art_in.page_end_y[q]
            src_slice = slice(q + 1, None)
        pages.extend(
            replace(old_pg, index=old_pg.index + page_delta)
            for old_pg in art_in.pages[src_slice]
        )
        page_sections.extend(art_in.page_sections[src_slice])
        page_marks.extend(cast("list[list[int]]", list(art_in.page_marks[src_slice])))
        page_end_y.extend(art_in.page_end_y[src_slice])
        page_notes.extend(cast("list[list[str]]", list(art_in.page_notes[src_slice])))
        page_reserved.extend(art_in.page_reserved[src_slice])
        page = pages[-1]
        for k, v in art_in.toc.items():
            toc_placements.setdefault(k, v)

    def _try_suffix_match(target_bi: int, live_bi: int) -> bool:
        nonlocal _pending_shift_delta
        _pending_shift_delta = None
        assert prev_art is not None
        ckpt = prev_art.ckpts[target_bi]
        if state_matches(ckpt):
            return True
        p_delta = state_matches_shifted(ckpt, live_bi, target_bi)
        if p_delta is not None:
            _pending_shift_delta = p_delta
            return True
        return False

    def _apply_suffix_restore(art_in: _Artifacts, target_bi: int) -> None:
        if _pending_shift_delta is not None:
            restore_suffix_shifted(art_in, target_bi, _pending_shift_delta)
        else:
            restore_suffix(art_in, target_bi)

    # Flow outputs shared by both driver paths (annotated once for mypy).
    # Declared here - before the nested generators - so their nonlocal/closure
    # references (jump_at, prev_art, suf, live_ckpts) all bind ahead of use.
    prev_art: _Artifacts | None = (
        prev_art_pre
        if prev_art_pre is not None and not prev_art_pre.has_notes
        else None
    )
    band_sections_rebuilt = False
    whole_body_adopted = False
    n_flow = 0
    start_bi = 0
    jump_at: int | None = None
    suf: list[bool] = []
    live_ckpts: list[_Ckpt] = []
    # Length-changing edits (Enter split / merge) shift every post-mutation
    # block's index by this many slots, so the prior-pass checkpoints live at
    # ``ckpts[bi - ckpt_delta]`` for current block ``bi``. Non-zero only on
    # that path; it lets _flow_range re-converge on the prior suffix once the
    # shifted flow re-aligns with a page boundary (see the jump there).
    ckpt_delta = 0
    shifted_suffix_start = 0
    can_shift_splice = (
        prev_art_pre is not None
        and not has_notes
        and not doc.endnotes
        and not any(
            s.props.line_numbering is not None
            or s.props.valign in ("center", "both", "bottom")
            for s in sections
        )
        and not (
            doc.fields is not None
            and any(
                d.kind == "builtin"
                and d.spec is not None
                and d.spec.type in ("PAGE", "NUMPAGES")
                for d in doc.fields.values()
            )
        )
    )

    def _flow_slice_boundary(publish_partial: bool = False) -> Iterator[None]:
        """End the current flow slice after an atomic block.

        Atomic images/shapes/equations/tables/custom blocks would ``continue``
        without ever consulting the budget. A long run of them (or one giant
        table) could therefore run inside one Qt tick, which is the window the
        user experienced as a silent freeze. The boundary is a no-op until the
        slice budget expires, so ordinary documents keep the same page output;
        the only change is where the generator may suspend.
        """
        if budget is None or not budget.expired():
            return
        budget.pages_built = len(pages)
        budget.arm()
        diag.progress(
            budget.measure_done,
            budget.measure_total,
            budget.pages_built,
            measured=len(measured),
            ckpts=len(live_ckpts),
        )
        yield None
        if publish_partial:
            # ``_publish_flow_partial`` is defined later in this function; the
            # closure resolves it when this generator actually runs.
            yield from _publish_flow_partial(False)

    def _flow_range(lo: int, hi: int, publish_partial: bool = False) -> Iterator[None]:
        """Flow the measured range [lo, hi), yielding at slice boundaries.

        Split out so the interleave driver can fill pages in between measure
        slices (virtual pagination). Flow state (page/y/sec_idx/jump_at and
        the place closures) lives on the enclosing pass, so each call simply
        continues where the previous one stopped. ``publish_partial`` makes
        each slice boundary publish the pages closed so far (warm re-flow:
        pages grow while the suffix flows instead of only at the end).
        """
        nonlocal sec_idx, y, jump_at
        for bi in range(lo, hi):
            # Joining a box changes its predecessor, so a checkpoint at either
            # side of a bordered paragraph cannot safely adopt a cached suffix.
            previous_entry = prev_of(bi) if prev_art is not None else None
            current_entry = measured[bi]
            border_boundary = prev_art is not None and (
                (
                    isinstance(previous_entry, _MPara)
                    and previous_entry.block.style.borders is not None
                )
                or (
                    isinstance(current_entry, _MPara)
                    and current_entry.block.style.borders is not None
                )
            )
            # Suffix jump: the live cursor re-converged on a prior checkpoint and
            # every remaining entry is measured-same - the rest of the flow is
            # exactly the prior pass's output.
            if (
                not border_boundary
                and prev_art is not None
                and suf[bi]
                and _try_suffix_match(bi, bi)
                and not checkpoint_has_anchors(prev_art, bi)
            ):
                _apply_suffix_restore(prev_art, bi)
                jump_at = bi
                break
            # Re-convergence on the length-changing path (Enter split / merge):
            # the precomputed suf cannot fire there (it is seeded all-False), but
            # once the one-block shift is absorbed into a page boundary the live
            # state can match the prior checkpoint at the OFFSET index. The
            # identity + state_matches guards (the latter checks the convergence
            # page's block count) keep the splice safe; when it fires, the rest of
            # the flow is the prior pass's output from the matching index.
            if (
                not border_boundary
                and prev_art is not None
                and ckpt_delta
                and bi >= shifted_suffix_start
                and 0 <= bi - ckpt_delta < len(prev_art.measured)
                and measured[bi] is prev_art.measured[bi - ckpt_delta]
                and _try_suffix_match(bi - ckpt_delta, bi)
                and not checkpoint_has_anchors(prev_art, bi - ckpt_delta)
            ):
                _apply_suffix_restore(prev_art, bi - ckpt_delta)
                jump_at = bi - ckpt_delta
                break
            live_ckpts.append(capture_state())
            # Crossing into a new section: swap geometry, force its first page.
            di = measured_doc[bi]
            if di > sections[sec_idx].end_block:
                while di > sections[sec_idx].end_block:
                    sec_idx += 1
                    apply_section(sections[sec_idx].props)
                # w:type on a closing sectPr names THE SECTION IT CLOSES: the
                # entered section pages on its own closing break type.
                start_section_page(sections[sec_idx].break_type)
            m = measured[bi]
            # Vertical alignment: record where each top-level block STARTS on this
            # page - the justify cut points.
            # An out-of-flow object rides along and never opens a gap of its own.
            if not (isinstance(m, (_MImage, _MShape)) and m.block.anchor is not None):
                page_marks[page.index].append(len(page.blocks))

            prev_atomic = atomic_kind(prev_of(bi))
            next_atomic = atomic_kind(next_of(bi))

            if isinstance(m, _MImage):
                # Out-of-flow anchor: place absolutely, advance nothing, no gap.
                if m.block.anchor is not None:
                    place_image(m.block)
                    yield from _flow_slice_boundary(publish_partial)
                    continue
                # Explicit block-flow images come from wp:inline drawings and
                # supply their own paragraph box. Legacy images with no wrap
                # metadata keep the generic atomic gap; square-wrapped floats
                # keep only the leading gap before their flow position.
                if m.block.wrap != "block" and not prev_atomic:
                    y += ATOMIC_GAP
                # A block image is the content of its own zero-spacing OOXML
                # paragraph. Its dimensions supply that paragraph's line box;
                # explicit block flow has no extra atomic gap after it either.
                # A block image is atomic - drop below any float still active at y.
                for f in floats:
                    if f.top <= y < f.bottom:
                        y = f.bottom
                place_image(m.block)
                if (
                    m.block.wrap not in ("block", "square")
                    and not next_atomic
                ):
                    y += ATOMIC_GAP
                yield from _flow_slice_boundary(publish_partial)
                continue
            if isinstance(m, _MShape):
                if m.block.anchor is not None:
                    place_shape(m.block)
                    yield from _flow_slice_boundary(publish_partial)
                    continue
                if m.block.space_before_px is not None:
                    y += m.block.space_before_px
                elif not prev_atomic:
                    y += ATOMIC_GAP
                for f in floats:
                    if f.top <= y < f.bottom:
                        y = f.bottom
                place_shape(m.block)
                # A square-wrap shape (any alignment) floats - y wasn't advanced.
                if m.block.wrap != "square":
                    if m.block.space_after_px is not None:
                        y += m.block.space_after_px
                    elif not next_atomic:
                        y += ATOMIC_GAP
                yield from _flow_slice_boundary(publish_partial)
                continue
            if isinstance(m, _MEquation):
                if not prev_atomic:
                    y += ATOMIC_GAP
                for f in floats:
                    if f.top <= y < f.bottom:
                        y = f.bottom
                place_equation(m.block, m.box)
                if not next_atomic:
                    y += ATOMIC_GAP
                yield from _flow_slice_boundary(publish_partial)
                continue
            if isinstance(m, _MCustom):
                if not prev_atomic:
                    y += ATOMIC_GAP
                for f in floats:
                    if f.top <= y < f.bottom:
                        y = f.bottom
                place_custom(m.block, m.height)
                if not next_atomic:
                    y += ATOMIC_GAP
                yield from _flow_slice_boundary(publish_partial)
                continue
            if isinstance(m, _MTable):
                # OOXML adds NO table-adjacent gap of its own: the gap around a
                # table is the previous paragraph's space-after (already applied)
                # plus the next paragraph's space-before (applied when it flows).
                # Ground-truthed on the charter: para(sa=0) -> table gap 0.8px,
                # table -> heading gap = its 12px space-before exactly (the old
                # ATOMIC_GAP here inflated both edges by 12px).
                # A floating table (w:tblpPr) anchors absolutely and yields its
                # band to the text like an anchored square image; unsupported
                # shapes fall back to the in-flow path below.
                if m.block.float_props is not None and place_table_float(m):
                    yield from _flow_slice_boundary(publish_partial)
                    continue
                # Tables don't flow beside floats - drop below any float at y.
                for f in floats:
                    if f.top <= y < f.bottom:
                        y = f.bottom
                place_table_chunked(m)
                yield from _flow_slice_boundary(publish_partial)
                continue

            block = m.block
            lines = m.lines
            # Page break = fresh PAGE (even from column 2); column break = next column.
            fresh_page = False
            if block.style.page_break_before is True and (
                len(page.blocks) > 0 or col_idx > 0
            ):
                hard_page()
                fresh_page = True
            elif block.style.column_break_before is True and col_has_content():
                new_page()
                fresh_page = True
            # OOXML suppresses space-before on a paragraph that STARTS a page - the
            # first paragraph on a page never gets its space-before. The natural
            # overflow path already absorbs it via the y >= bottom new_page below;
            # the page/column-break path resets y BEFORE the space-before below, so
            # it must suppress here to match (a pbb heading would otherwise sit an
            # extra space-before down from the top margin).
            suppress_before = cs_suppresses(m, prev_of(bi)) or fresh_page
            suppress_after = cs_suppresses(m, next_of(bi))
            if not suppress_before:
                y += word_space_before(m, prev_of(bi))
            if y >= bottom_y() and col_has_content():
                new_page()

            # Float-affected paragraphs re-break per line with float-shrunk widths.
            floating_here = floats_active_at(y)
            image_note_ref = floating_here and has_notes and any(
                any(isinstance(b, ImageBlock) for b in fns.get(r.style.footnote_ref or "", ()))
                for r in block.runs
            )
            if floating_here and not image_note_ref:
                y += _para_border_reserve_top(block.style)
                place_paragraph_floating(block)
                y += _para_border_reserve_bottom(block.style)
                if not suppress_after:
                    y += block.style.space_after_px
                yield from _flow_slice_boundary(publish_partial)
                continue

            # Keep-with-next: if this block fits here but the keep-CHAIN hanging off
            # it can't start on this page, break before this block instead.
            if (
                block.style.keep_with_next is True
                and next_of(bi) is not None
                and col_has_content()
            ):
                yy = y + total_height(lines) + (
                    0.0 if suppress_after else block.style.space_after_px
                )
                ok = yy <= bottom_y()
                k = bi + 1
                while ok:
                    if k >= len(measured):
                        break
                    m2 = measured[k]
                    if not isinstance(m2, _MPara):
                        # Anchored/floating images and shapes consume 0 flow height.
                        if isinstance(m2, (_MImage, _MShape)) and m2.block.anchor is not None:
                            k += 1
                            continue
                        # Atomic chain end: images need to fit entirely; tables only
                        # their first row (they chunk at row boundaries).
                        if isinstance(m2, _MTable):
                            first_unit = m2.rows[0].height if m2.rows else m2.height
                            # Table edges carry no atomic gap (paragraph spacing
                            # only, already summed into yy by the chain walk).
                            ok = yy + first_unit <= bottom_y()
                        else:
                            first_unit = m2.height
                            if yy + ATOMIC_GAP + first_unit > bottom_y():
                                ok = False
                        break
                    if m2.block.style.page_break_before is True:
                        # A forced page break SEVERS the keep-chain: OOXML never
                        # drags kept blocks across a PBB boundary (Charter keeps
                        # the empty post-table heading on page 2 while the carried
                        # break paragraph break-starts page 3).
                        break
                    if not cs_suppresses(m2, measured[k - 1]):
                        yy += word_space_before(m2, measured[k - 1])
                    after_gap = (
                        0.0
                        if cs_suppresses(m2, next_of(k))
                        else m2.block.style.space_after_px
                    )
                    in_chain = (
                        m2.block.style.keep_with_next is True and k + 1 < len(measured)
                    )
                    if in_chain or m2.block.style.keep_lines_together is True:
                        # Chain member (or keep-lines paragraph): must fit WHOLE.
                        h = total_height(m2.lines)
                        if yy + h > bottom_y():
                            ok = False
                            break
                        yy += h + after_gap
                        if not in_chain:
                            break
                        k += 1
                        continue
                    # A blank separator only carries the keep when an atomic
                    # block ends the chain. Before text, OOXML keeps the
                    # heading with the blank paragraph itself.
                    if (
                        k + 1 < len(measured)
                        and not isinstance(measured[k + 1], _MPara)
                        and all(r.text.strip() == "" for r in m2.block.runs)
                    ):
                        h = total_height(m2.lines)
                        if yy + h > bottom_y():
                            ok = False
                            break
                        yy += h + after_gap
                        k += 1
                        continue
                    # Chain terminator: needs its orphan/widow-legal first take.
                    fit = 0
                    fy = yy
                    while fit < len(m2.lines) and fy + m2.lines[fit].height <= bottom_y():
                        fy += m2.lines[fit].height
                        fit += 1
                    take = fit
                    # Apply the orphan/widow take only when the terminator has widow
                    # control on (default).
                    if fit < len(m2.lines) and m2.block.style.widow_control is not False:
                        if len(m2.lines) - take == 1:
                            take -= WIDOW_MIN - 1  # widow
                        if take < ORPHAN_MIN:
                            take = 0  # orphan
                    if take <= 0:
                        ok = False
                    break
                if not ok:
                    new_page()

            # Reserve the paragraph border box (top/bottom rule widths + padding) in
            # the surrounding gaps (w:pBdr).
            prior = prev_of(bi)
            if (
                not has_notes
                and not floats
                and _simple_border_pair(
                    prior,
                    m,
                    collapse_equal_margins=(
                        doc.compat_do_not_use_html_paragraph_auto_spacing is not True
                    ),
                )
                and col_has_content()
                and isinstance(prior, _MPara)
            ):
                previous_box = page.blocks[-1]
                decor = previous_box.para_decor
                prior_is_joined = (
                    decor is not None
                    and decor.top_pad == 0.0
                    and prior.block.style.borders is not None
                    and (
                        prior.block.style.borders.bottom is None
                        or (
                            decor.borders is not None
                            and decor.borders.bottom is None
                        )
                    )
                )
                prior_bottom = (
                    _para_border_shared_bottom_reserve(prior.block.style)
                    if prior_is_joined
                    else _para_border_reserve_bottom(prior.block.style)
                )
                current_bottom = _para_border_shared_bottom_reserve(block.style)
                if (
                    previous_box.block_id == prior.block.id
                    and decor is not None
                    and decor.borders is not None
                    and abs(
                        previous_box.y
                        # Only the lines this page actually holds: a paragraph
                        # split across a page break leaves its first part on the
                        # previous page, so the measured height would overshoot
                        # and the join would be skipped.
                        + total_height(previous_box.lines)
                        + prior_bottom
                        + (
                            0.0
                            if cs_suppresses(prior, m)
                            else prior.block.style.space_after_px
                        )
                        + (
                            0.0
                            if suppress_before
                            else word_space_before(m, prior)
                        )
                        - y
                    )
                    < 1e-6
                    and y - prior_bottom + total_height(lines)
                    + current_bottom <= bottom_y()
                ):
                    # Copy the old placement: a restored prefix may still be
                    # owned by an earlier incremental layout artifact.
                    # The collapsed margin between the two boxes still occupies
                    # vertical space; OOXML paints the group's shading across it,
                    # so extend the upper box down to the lower box's top edge.
                    join_gap = max(
                        0.0,
                        y - prior_bottom - (previous_box.y + decor.height),
                    )
                    page.blocks[-1] = replace(
                        previous_box,
                        lines=list(previous_box.lines),
                        para_decor=replace(
                            decor,
                            borders=replace(decor.borders, bottom=None),
                            bottom_pad=join_gap,
                        ),
                    )
                    y -= prior_bottom
                    place_paragraph(block, lines)
                    current = page.blocks[-1]
                    current_decor = current.para_decor
                    if current_decor is not None and current_decor.borders is not None:
                        current.para_decor = replace(
                            current_decor,
                            borders=replace(current_decor.borders, top=None),
                            top_pad=0.0,
                        )
                    y += current_bottom
                    if not suppress_after:
                        y += block.style.space_after_px
                    yield from _flow_slice_boundary(publish_partial)
                    continue
            y += _para_border_reserve_top(block.style)
            place_paragraph(block, lines)
            y += _para_border_reserve_bottom(block.style)
            if not suppress_after:
                y += block.style.space_after_px
            # Slice point between BLOCKS only - never mid-block - so the page cursor
            # (page/y/floats/page_marks) is always a consistent flow position.
            yield from _flow_slice_boundary(publish_partial)

    diag.phase(
        "flow",
        measured=len(measured),
        pages=len(pages),
        ckpts=len(live_ckpts),
    )
    # --- flow driver: interleave measure+flow, or the classic two-pass --- A slice budget
    # means either the COLD full pass (the editor arms it right after the synchronous
    # seed-prefix layout) or - since warm edits now run through the sliced path (the async
    # re-flow seam) too - a WARM re-flow over full-document prior artifacts. Only the cold
    # case takes the interleave: artifacts that already cover the whole document hand the flow
    # to the adoption chain below (the same gates as the sync seam), so the re-flow touches
    # the edited window instead of re-placing every block from block 0 - before this branch
    # existed, every keystroke on a completed 707-page document re-flowed all 18615 blocks
    warm_adopt = (
        prev_art is not None
        and len(prev_art.ckpts) == len(prev_art.measured) + 1
    )
    if budget is not None and not warm_adopt:
        # Cold full pass: any prior artifacts cover only the seed prefix (or a
        # different document), so the flow decision is trivial - a straight
        # full-flow over the measured range, interleaved slice by slice so
        # pages fill in during measure (virtual pagination) instead of only
        # after it.
        prev_art = None
        flow_cursor = 0
        frozen_ready: list[Page] = []
        frozen_rev = 0
        frozen_weight = 1
        mw = _measure_walk()
        while True:
            try:
                next(mw)
            except StopIteration:
                break
            # Flow every measured block whose keep-chain fully resolves inside
            # the measured prefix (a trailing keep_with_next backs off).
            # The last measured block has no known successor yet. Paragraph
            # spacing and a blank keep-chain terminator can depend on it too.
            hi = max(flow_cursor, len(measured) - 1)
            # A kept paragraph waits until its complete chain and its
            # terminator's successor have been measured.
            while hi > flow_cursor:
                last_block = measured[hi - 1].block
                if (
                    not isinstance(last_block, Paragraph)
                    or last_block.style.keep_with_next is not True
                ):
                    break
                hi -= 1
            if hi > flow_cursor:
                apply_section(sections[sec_idx].props)
                yield from _flow_range(flow_cursor, hi)
                flow_cursor = hi
            apply_section(sections[m_sec].props)
            # Incremental freeze: cache each CLOSED page once and publish a
            # partial tree so the shell can paint it. The open page is not
            # published: it is still filling (the next measure batch flows more
            # blocks into it), and a half-filled page on screen is the "pages
            # look incomplete while processing" report. Closed pages are final
            # for this pass.
            while len(frozen_ready) < len(pages) - 1:
                frozen_ready.append(_freeze_page(pages[len(frozen_ready)]))
                frozen_rev = (
                    frozen_rev + _dims_at(frozen_ready[-1]) * frozen_weight
                ) % _DIMS_MOD
                frozen_weight = frozen_weight * _DIMS_BASE % _DIMS_MOD
            if frozen_ready:
                budget.tree = LayoutTree(
                    pages=tuple(frozen_ready),
                    page_width_px=doc.section.page_width_px,
                    page_height_px=doc.section.page_height_px,
                    margin_px=doc.section.margin_px,
                    dims_rev=frozen_rev,
                )
            budget.pages_built = len(pages)
            budget.arm()
            yield None
        # Measure complete: finish the remaining flow (every block is measured,
        # so all keep-chains resolve against real successors).
        if on_measure_complete is not None:
            on_measure_complete()
        n_flow = len(measured)
        if n_flow > flow_cursor:
            apply_section(sections[sec_idx].props)
            yield from _flow_range(flow_cursor, n_flow)
            flow_cursor = n_flow
    else:
        # Sync seam, or a budget-warm re-flow: measure first (already sliced
        # when a budget is set), then adopt the prior artifacts below.
        yield from _measure_walk()
        if on_measure_complete is not None:
            on_measure_complete()
        apply_section(sections[0].props)
        # Classic warm/incremental flow decision: adopt prior artifacts.
        # A progressive pass can publish partial pages before its total is
        # known. Keep it conservative; synchronous passes can check the final
        # count before publishing and retry when it changes.
        if budget is not None and prev_art is not None and any(
            definition.kind == "builtin"
            and definition.spec is not None
            and definition.spec.type == "NUMPAGES"
            for definition in (doc.fields or {}).values()
        ):
            prev_art = None
        if prev_art is not None:
            # Band CONTENT is excluded from the section gate above: a header/
            # footer keystroke rebuilds the props object, so the flow may only
            # adopt the prior pages when the band's RESERVED SPACE is unchanged
            # too - taller/shorter bands move the body content box (full re-flow;
            # measure/numbering reuse above still applies), while a height-neutral
            # edit keeps the boxes and reuses the flow.
            boxes = tuple(content_box_of(s.props) for s in sections)
            if boxes != prev_art.content_boxes:
                prev_art = None
            else:
                new_props = tuple(s.props for s in sections)
                if any(
                    k is not p
                    for k, p in zip(prev_art.sections_key, new_props, strict=False)
                ):
                    # Geometry-equal section rebuild (band edit): re-key the prior
                    # checkpoints/pages onto the CURRENT objects so suffix
                    # adoption renders fresh band content and the identity-based
                    # state checks keep matching. The finalize pass then re-renders
                    # every page's band onto those adopted pages - and their
                    # FROZEN twins must be rebuilt too (section identity is the
                    # only signal that band content may differ), or the emitted
                    # tree would keep the prior pass's header/footer.
                    band_sections_rebuilt = True
                    prev_art = _rebase_sections(
                        prev_art, prev_art.sections_key, new_props
                    )
        n_flow = len(measured)
        # A bulk walk copies prev_md into a list but changes no entry, so the
        # O(n_flow) tuple compare is redundant; keep the identity shortcut
        # for the hinted typing path (1.7M entries at 64k pages).
        same_doc_map = (
            bulk and prev_art is not None and prev_art.measured_doc is prev_md
        )
        if (
            prev_art is not None
            and len(prev_art.measured) == n_flow
            and len(prev_art.ckpts) == n_flow + 1
            and (same_doc_map or tuple(measured_doc) == prev_art.measured_doc)
        ):
            if bulk and prev_art.measured is prev_m and len(prev_m) == n_flow:
                # Bulk adoption (warm keystroke): the walk only re-measures the
                # `changed` blocks in place, so prior-vs-current identity differs
                # exactly there and both derivations fall out of that list - no
                # O(n_flow) reverse sweep and no forward scan for first_diff.
                # A changed block whose field-compare still reads equal only
                # loses the suffix jump (the flow produces the same output), so
                # deriving here is behaviour-safe while skipping ~27k line events.
                if changed:
                    first_diff = changed[0]  # appended in ascending doc order
                    thresh = changed[-1] + 1
                    suf = [False] * thresh
                    suf.extend([True] * (n_flow + 1 - thresh))
                else:
                    first_diff = n_flow
                    suf = [True] * (n_flow + 1)
            else:
                suf = [False] * (n_flow + 1)
                suf[n_flow] = True
                # Identity short-circuit: measure-reuse (4017-4032) keeps the PRIOR
                # _Measured object for every unchanged block, so `is` alone answers
                # the common case - the per-block field compare below was 18.6k
                # calls (~130ms) per keystroke on a 707-page doc.
                for k in range(n_flow - 1, -1, -1):
                    suf[k] = suf[k + 1] and (
                        prev_art.measured[k] is measured[k]
                        or _measured_same(prev_art.measured[k], measured[k])
                    )
                first_diff = 0
                while first_diff < n_flow and (
                    prev_art.measured[first_diff] is measured[first_diff]
                    or _measured_same(prev_art.measured[first_diff], measured[first_diff])
                ):
                    first_diff += 1
            if first_diff == n_flow:
                # Nothing changed at all: adopt the prior pass wholesale.
                restore_suffix(prev_art, 0)
                whole_body_adopted = True
                start_bi = n_flow
                live_ckpts = list(prev_art.ckpts)
            else:
                # A changed paragraph can alter its predecessor's bottom edge.
                # Rebuild from the start of the old or new matching run.
                while first_diff > 0 and (
                    keep_predecessor(measured, first_diff)
                    or keep_predecessor(prev_art.measured, first_diff)
                    or (
                        first_diff < n_flow
                        and cs_suppresses(measured[first_diff - 1], measured[first_diff])
                    )
                    or (
                        first_diff < len(prev_art.measured)
                        and cs_suppresses(
                            prev_art.measured[first_diff - 1], prev_art.measured[first_diff]
                        )
                    )
                    or (
                        first_diff < n_flow
                        and _simple_border_pair(
                            measured[first_diff - 1],
                            measured[first_diff],
                            collapse_equal_margins=(
                                doc.compat_do_not_use_html_paragraph_auto_spacing is not True
                            ),
                        )
                    )
                    or (
                        first_diff < len(prev_art.measured)
                        and _simple_border_pair(
                            prev_art.measured[first_diff - 1],
                            prev_art.measured[first_diff],
                            collapse_equal_margins=(
                                doc.compat_do_not_use_html_paragraph_auto_spacing is not True
                            ),
                        )
                    )
                    or checkpoint_has_anchors(prev_art, first_diff)
                ):
                    first_diff -= 1
                restore_prefix(prev_art, first_diff)
                start_bi = first_diff
                live_ckpts = list(prev_art.ckpts[:first_diff])
        elif prev_art is not None and len(prev_art.ckpts) == len(prev_art.measured) + 1:
            # Length-changing edit (paragraph split on Enter, merge on
            # backspace, paste): the arrays stay index-aligned only up to the
            # mutation point, so the bulk/sweep derivations above cannot run
            # and the old gate fell through to a FULL flow - every post-split
            # block re-placed from block 0 (measured 18576 place_paragraph
            # calls on a 707-page Enter). The measure walk adopted every
            # untouched block's PRIOR entry by object identity, so the
            # index-wise identity prefix IS positionally identical: adopt it
            # and re-flow only the remainder. The shifted suffix cannot use the
            # precomputed suf jump, but it CAN re-converge dynamically once the
            # shift is absorbed into a page boundary (ckpts[bi - ckpt_delta]),
            # so ckpt_delta below carries the index shift for that re-flow.
            same_prefix = 0
            align_lim = min(len(prev_art.measured), n_flow)
            while (
                same_prefix < align_lim
                and measured[same_prefix] is prev_art.measured[same_prefix]
            ):
                same_prefix += 1
            while same_prefix > 0 and (
                keep_predecessor(measured, same_prefix)
                or keep_predecessor(prev_art.measured, same_prefix)
                or (
                    same_prefix < n_flow
                    and cs_suppresses(measured[same_prefix - 1], measured[same_prefix])
                )
                or (
                    same_prefix < len(prev_art.measured)
                    and cs_suppresses(
                        prev_art.measured[same_prefix - 1], prev_art.measured[same_prefix]
                    )
                )
                or (
                    same_prefix < n_flow
                    and _simple_border_pair(
                        measured[same_prefix - 1],
                        measured[same_prefix],
                        collapse_equal_margins=(
                            doc.compat_do_not_use_html_paragraph_auto_spacing is not True
                        ),
                    )
                )
                or (
                    same_prefix < len(prev_art.measured)
                    and _simple_border_pair(
                        prev_art.measured[same_prefix - 1],
                        prev_art.measured[same_prefix],
                        collapse_equal_margins=(
                            doc.compat_do_not_use_html_paragraph_auto_spacing is not True
                        ),
                    )
                )
                or checkpoint_has_anchors(prev_art, same_prefix)
            ):
                same_prefix -= 1
            restore_prefix(prev_art, same_prefix)
            start_bi = same_prefix
            first_diff = same_prefix
            live_ckpts = list(prev_art.ckpts[:same_prefix])
            suf = [False] * (n_flow + 1)
            # Index shift between the current and prior arrays (Enter split adds
            # one, merge removes one). _flow_range reads this to look up the
            # matching prior checkpoint at ``ckpts[bi - ckpt_delta]`` so the
            # shifted suffix can re-converge on a page boundary instead of
            # re-flowing all the way to the end.
            ckpt_delta = n_flow - len(prev_art.measured)
            # A matching checkpoint and one matching block do not prove that
            # later blocks are unchanged. Find the complete shared suffix once.
            shifted_suffix_start = n_flow
            while (
                shifted_suffix_start > same_prefix
                and shifted_suffix_start - 1 - ckpt_delta >= 0
                and measured[shifted_suffix_start - 1]
                is prev_art.measured[shifted_suffix_start - 1 - ckpt_delta]
            ):
                shifted_suffix_start -= 1
        else:
            # No prior pass (or a gate above dropped it): full flow.
            prev_art = None

        # Reuse the prior frozen twins for every page BEFORE the edited page.
        # Freezing all 2778 pages of a 100k-block document measured ~3s and
        # delayed the typed character by exactly that much; only the pages
        # at/after the first changed block can differ.
        reuse_until = 0
        if prev_art is not None and not band_sections_rebuilt and prev_art.ckpts:
            ckpt_index = min(first_diff, len(prev_art.ckpts) - 1)
            reuse_until = min(
                prev_art.ckpts[ckpt_index][0],
                len(prev_art.frozen),
                len(pages),
            )
        # Frozen twins of the pages this pass built, in page order, starting at
        # ``reuse_until``. Each closed page is frozen ONCE (a later publish
        # only extends the tuple), so publishing every slice stays O(new pages)
        # instead of re-freezing the whole rebuilt window.
        frozen_live: list[Page] = []
        frozen_upto = reuse_until
        # Running dims-digest state for the publishes above (see the fold in
        # ``_publish_flow_partial``): pages before ``reuse_until`` are prior
        # pages verbatim, so their terms cancel and folding starts there.
        dims_delta = 0
        dims_folded = reuse_until
        dims_weight = pow(_DIMS_BASE, reuse_until, _DIMS_MOD)

        def _frozen_twin(pg: _Pg) -> Page:
            """The prior pass's frozen twin when the page was adopted verbatim."""
            if (
                prev_art is not None
                and not band_sections_rebuilt
                and pg.index < len(prev_art.frozen)
                and pg.index < len(prev_art.pages)
                and prev_art.pages[pg.index] is pg
            ):
                return prev_art.frozen[pg.index]
            return _freeze_page(pg)

        def _publish_flow_partial(complete: bool) -> Iterator[None]:
            """Publish the pages built so far, before the post-flow passes.

            The flow publishes as soon as the page carrying the edited block
            closes, so the typed character appears after one page of flow
            instead of after the whole suffix.

            ``complete`` is True once every block has been flowed (a suffix
            jump counts: the prior suffix is attached verbatim). Only then is
            the last page final; while the flow is still running that page is
            open and is NOT published - a half-filled page on screen is the
            "pages look incomplete while processing" report.
            """
            nonlocal frozen_upto, dims_delta, dims_folded, dims_weight
            if budget is None or not pages:
                return
            if band_sections_rebuilt and whole_body_adopted:
                # The entire body was adopted unchanged; until the post-flow
                # band pass runs, a partial tree would only publish stale bands.
                # Keep the current view instead of freezing every adopted page.
                return
            end = len(pages) if complete else len(pages) - 1
            if end > frozen_upto:
                frozen_live.extend(_frozen_twin(pg) for pg in pages[frozen_upto:end])
                frozen_upto = end
            if frozen_upto <= reuse_until:
                return
            frozen_partial = (
                list(prev_art.frozen[:reuse_until]) if prev_art is not None else []
            )
            frozen_partial.extend(frozen_live)
            if (
                prev_art is not None
                and not band_sections_rebuilt
                and len(prev_art.measured) == len(measured)
                and len(frozen_partial) < len(prev_art.frozen)
            ):
                # In-place edit: the block count did not change, so the prior
                # suffix pages are still the right pages to show. Start them
                # at the OPEN page's index (frozen_partial length), not after
                # it, so no blank page appears in the scene and the tree keeps
                # the size the shell's non-shrink guard expects. If the edit
                # legitimately shrank the page count, the one extra prior page
                # is a tail preview the final tree drops.
                frozen_partial.extend(prev_art.frozen[len(frozen_partial) :])
            # Dims digest of the spliced tree. When the total page count is unchanged, the
            # prior pages keep their indexes, so only the re-flowed window [reuse_until,
            # +live) can differ - everything before and after is the prior pass's page at the
            # same index. (A changed count already fails the paint layer's length gate, so an
            # unknown None costs nothing there.) Folded incrementally: a page is frozen once,
            # so its term is final, and a publish only folds the pages added since the last
            # one. The old form called pow(base, i, mod) for every page of the live window on
            # EVERY publish, which is quadratic in the window: a start-of-document edit
            dims_rev: int | None = None
            if prev_art is not None and len(frozen_partial) == len(prev_art.frozen):
                live_end = reuse_until + len(frozen_live)
                while dims_folded < live_end:
                    dims_delta = (
                        dims_delta
                        + (
                            _dims_at(frozen_partial[dims_folded])
                            - _dims_at(prev_art.frozen[dims_folded])
                        )
                        * dims_weight
                    ) % _DIMS_MOD
                    dims_weight = dims_weight * _DIMS_BASE % _DIMS_MOD
                    dims_folded += 1
                dims_rev = (prev_art.dims_rev + dims_delta) % _DIMS_MOD
            budget.tree = LayoutTree(
                pages=tuple(frozen_partial),
                page_width_px=doc.section.page_width_px,
                page_height_px=doc.section.page_height_px,
                margin_px=doc.section.margin_px,
                dims_rev=dims_rev,
            )
            budget.pages_built = len(frozen_partial)
            budget.arm()
            yield None

        if budget is not None and prev_art is not None and start_bi < n_flow:
            # Flow one block at a time until the edited page closes, publish
            # that page, then finish the remaining flow. A suffix jump means
            # the rest is already adopted; no more flow is needed.
            page_at_start = page.index
            bi = start_bi
            while bi < n_flow:
                yield from _flow_range(bi, bi + 1)
                bi += 1
                if jump_at is not None:
                    bi = n_flow
                    break
                if page.index != page_at_start:
                    break
            yield from _publish_flow_partial(bi >= n_flow)
            if bi < n_flow:
                yield from _flow_range(bi, n_flow, publish_partial=True)
                yield from _publish_flow_partial(True)
        else:
            yield from _flow_range(start_bi, n_flow, publish_partial=prev_art is not None)
            yield from _publish_flow_partial(True)

    # The flow is finished: the page count is final for the live footer even
    # though the post-flow passes (line numbers, notes, anchored layers, TOC,
    # bands, freeze) still yield. Without this write the footer would freeze
    # at the last flow-slice count for the whole post-pass (~1s on a 707-page
    # document) and only catch up when the final tree lands.
    if budget is not None:
        budget.pages_built = len(pages)

    # Assemble the checkpoint array for the next incremental pass: the live
    # prefix (seeded from the adopted artifacts), the re-flowed window, then
    # either the prior suffix (jump) or the end-of-flow sentinel.
    if prev_art is not None and jump_at is not None:
        # Splice the adopted suffix IN PLACE: ``tuple(live + list(suffix))``
        # copied the suffix into a list, then joined it into a third list, then
        # copied that into the tuple - three full passes over up to 450k
        # pointers. The builder list is dead after this block anyway.
        if jump_page_delta != 0:
            live_ckpts.extend(
                (
                    c[0] + jump_page_delta,
                    c[1],
                    c[2],
                    c[3],
                    c[4],
                    c[5],
                    c[6],
                    c[7],
                    c[8],
                    c[9],
                    c[10],
                    c[11],
                )
                for c in prev_art.ckpts[jump_at:]
            )
        else:
            live_ckpts.extend(prev_art.ckpts[jump_at:])
        ckpts_out: tuple[_Ckpt, ...] = tuple(live_ckpts)
    elif (
        prev_art is not None
        and start_bi == n_flow
        and len(live_ckpts) == n_flow + 1
    ):
        ckpts_out = tuple(live_ckpts)  # wholesale adoption: prior ckpts verbatim
    else:
        # Append the sentinel IN PLACE: ``tuple(live_ckpts + [sentinel])``
        # built a second full pointer list first (8 bytes/block, ~18MB on a
        # 2.3M-block document) just to copy it into the tuple.
        live_ckpts.append(capture_state())
        ckpts_out = tuple(live_ckpts)
    # The tuple is the artifact; the builder list is dead after this line and
    # dropping it releases its pointer block during the expensive post-flow.
    # (Assign an empty list instead of ``del``: ``_flow_range`` closes over the
    # name, and a deleted closure cell would turn a later call into a
    # NameError instead of a harmless empty append.)
    live_ckpts = []

    # Vertical page alignment (w:sectPr/w:vAlign): the flow is finished, the
    # footnote reservations are final, and no note block has been appended yet
    # - the line-number pass below must read the MOVED blocks.
    note_flow_end()
    apply_page_valign()

    # Margin line numbers (w:lnNumType). Runs BEFORE footnote paragraphs are
    # appended below, so notes are never numbered. The gate reads the RESOLVED
    # sections (one entry per section break), never ``page_sections`` - that
    # list has one entry per page, so testing it walked 64,473 entries (~24ms
    # of every keystroke on the 64k-page fixture) to answer a question the
    # section list answers in a handful of steps.
    if any(s.props.line_numbering is not None for s in sections):
        font = char_style_to_font(LINE_NUMBER_STYLE)
        counter = 1
        started = False  # "continuous": initialise the counter only once
        prev_section: SectionProps | None = None
        for pg in pages:
            # Line numbers are per-PAGE work (measure + label list).
            if budget is not None and budget.expired():
                budget.arm()
                yield None
            s = page_sections[pg.index]
            ln = s.line_numbering
            if ln is None:
                prev_section = s
                continue
            start = ln.start if ln.start is not None else 1
            count_by_raw = ln.count_by if ln.count_by is not None else 1
            count_by = max(1, math.floor(count_by_raw + 0.5))  # round half up
            restart = ln.restart if ln.restart is not None else "newPage"
            if restart == "newPage":
                counter = start
            elif restart == "newSection":
                if s is not prev_section:
                    counter = start
            elif not started:
                counter = start
            started = True
            right_edge = pg.margin_px.left - (
                ln.distance_px if ln.distance_px is not None else LINE_NUMBER_DISTANCE
            )
            labels: list[LineNumberLabel] = []
            for b in pg.blocks:
                # body paragraphs only
                if (
                    not b.lines
                    or b.image is not None
                    or b.table is not None
                    or b.equation is not None
                ):
                    continue
                for line in b.lines:
                    if counter % count_by == 0:
                        text = str(counter)
                        labels.append(
                            LineNumberLabel(
                                x=right_edge - measure_text_width(text, font),
                                baseline=b.y + line.y + line.ascent,
                                text=text,
                                style=LINE_NUMBER_STYLE,
                            )
                        )
                    counter += 1
            if labels:
                pg.line_numbers = labels
            prev_section = s

    # Footnote areas: each page's notes stack at the bottom under a separator
    # rule, inside the space reserved during the walk. A document without
    # notes has none on any page, so the per-page walk is skipped whole.
    for pg in pages if has_notes else ():
        # Footnotes re-lay out note paragraphs per page (measure work).
        if budget is not None and budget.expired():
            budget.arm()
            yield None
        ids = page_notes[pg.index]
        if not ids:
            continue
        ps = page_sections[pg.index]
        # Physical sheet parity (index 0 = page 1), the side the body was placed on.
        apply_section(ps, even_page=pg.index % 2 == 1)
        ny = content_bottom - page_reserved[pg.index]
        pg.footnote_rule_y = ny + 4
        ny += FN_SEP
        nx = content_x
        for note_id in ids:
            nm = note_overrides.get((pg.index, note_id)) or note_measure(note_id)
            if nm is None:
                continue
            first = True
            for np_p, np_lines in nm[0]:
                if isinstance(np_p, ImageBlock):
                    pg.blocks.append(
                        _placed_note_image(
                            np_p, nx + FN_INDENT, ny, max(40.0, content_width - FN_INDENT)
                        )
                    )
                    ny += np_p.height_px
                    continue
                ny += np_p.style.space_before_px
                placed = _PB(
                    block_id=np_p.id,
                    x=nx + FN_INDENT,
                    y=ny,
                    first_line_index=0,
                    lines=list(np_lines),
                    text_len=sum(u16_len(r.text) for r in np_p.runs),
                    hidden_ranges=hidden_run_ranges(np_p.runs),
                )
                if first and np_p.runs:
                    num = note_marker_text(
                        _fn_numbering, note_ordinals.get(note_id), note_numbers.get(note_id)
                    )
                    placed.marker = BlockMarker(
                        text=num,
                        style=replace(np_p.runs[0].style, vertical_align="super"),
                        x=nx,
                    )
                    first = False
                note_decor = _para_decor_for(
                    np_p.style,
                    content_width
                    - FN_INDENT
                    - np_p.style.indent_left_px
                    - (
                        np_p.style.indent_right_px
                        if np_p.style.indent_right_px is not None
                        else 0.0
                    ),
                    total_height(np_lines),
                )
                if note_decor is not None:
                    placed.para_decor = note_decor
                pg.blocks.append(placed)
                ny += total_height(np_lines) + np_p.style.space_after_px

    # Endnotes: collected at the END of the document, under a separator rule, in
    # reference order. They continue after the body flow when there is room on
    # its last page; a new page is needed only when the first endnote cannot fit.
    ens = doc.endnotes or {}
    if ens:
        en_refs: list[tuple[str, str]] = []
        seen_en: set[str] = set()

        def collect_en(bs: Sequence[Block]) -> None:
            for b in bs:
                if isinstance(b, Paragraph):
                    for r in b.runs:
                        eid = r.style.endnote_ref
                        if eid and eid in ens and eid not in seen_en:
                            seen_en.add(eid)
                            en_refs.append((eid, r.text))
                elif isinstance(b, TableBlock):
                    for row in b.rows:
                        for cell in row.cells:
                            collect_en(cell.blocks)

        collect_en(doc.blocks)
        if en_refs:
            # Endnotes use the document-end (last) section geometry, single column.
            apply_section(sections[-1].props, even_page=(len(pages) - 1) % 2 == 1)
            en_width = max(40.0, content_width - FN_INDENT)
            enx = content_x
            epage = pages[-1]
            body_end_y = page_end_y[epage.index]
            if page_sections[epage.index].valign in ("center", "both", "bottom"):
                body_end_y += max((block.align_dy for block in epage.blocks), default=0.0)
            ey = max(epage.content_top_px, body_end_y)
            endnote_page_started = False
            endnote_content_started = False

            def new_endnote_page() -> None:
                nonlocal epage, enx, ey, endnote_page_started
                if _mirror:
                    # An endnote page is its own sheet, so it needs its own side.
                    apply_section(
                        sections[-1].props, even_page=(len(page_sections) + 1) % 2 == 0
                    )
                epage = mk_page()
                enx = content_x
                epage.column_separators_x = None  # full-width single-column story
                pages.append(epage)
                page_notes.append([])
                page_reserved.append(0.0)
                ey = epage.content_top_px
                # The endnote separator belongs to the start of the endnote
                # story, not to every continuation page.
                endnote_page_started = endnote_content_started

            def ensure_endnote_room(height: float) -> None:
                nonlocal epage, ey, endnote_page_started
                bottom = epage.content_bottom_px - page_reserved[epage.index]
                separator = 0.0 if endnote_page_started else FN_SEP
                if ey + separator + height > bottom and epage.blocks:
                    new_endnote_page()
                if not endnote_page_started:
                    epage.endnote_rule_y = ey + 4
                    ey += FN_SEP
                    endnote_page_started = True

            for en_index, (eid, num_text) in enumerate(en_refs):
                # Endnote bodies are measured here (get_lines per paragraph).
                if budget is not None and budget.expired():
                    budget.arm()
                    yield None
                first = True
                for p in ens[eid]:
                    if isinstance(p, ImageBlock):
                        ensure_endnote_room(p.height_px)
                        bottom = epage.content_bottom_px - page_reserved[epage.index]
                        available_height = max(0.0, bottom - ey)
                        if p.height_px > available_height and p.height_px > 0:
                            scale = available_height / p.height_px
                            p = replace(
                                p,
                                width_px=p.width_px * scale,
                                height_px=available_height,
                            )
                        epage.blocks.append(
                            _placed_note_image(p, enx + FN_INDENT, ey, en_width)
                        )
                        ey += p.height_px
                        endnote_content_started = True
                        continue
                    lines = grid_lines(p, en_width)
                    # Page-break before a note paragraph that won't fit (notes
                    # aren't split). Gate on the page already holding content.
                    ensure_endnote_room(p.style.space_before_px + total_height(lines))
                    ey += p.style.space_before_px
                    placed = _PB(
                        block_id=p.id,
                        x=enx + FN_INDENT,
                        y=ey,
                        first_line_index=0,
                        lines=list(lines),
                        text_len=sum(u16_len(r.text) for r in p.runs),
                        hidden_ranges=hidden_run_ranges(p.runs),
                    )
                    if first and p.runs:
                        num = note_marker_text(_en_numbering, en_index + 1, num_text)
                        placed.marker = BlockMarker(
                            text=num,
                            style=replace(p.runs[0].style, vertical_align="super"),
                            x=enx,
                        )
                        first = False
                    note_decor = _para_decor_for(
                        p.style,
                        content_width
                        - FN_INDENT
                        - p.style.indent_left_px
                        - (
                            p.style.indent_right_px
                            if p.style.indent_right_px is not None
                            else 0.0
                        ),
                        total_height(lines),
                    )
                    if note_decor is not None:
                        placed.para_decor = note_decor
                    epage.blocks.append(placed)
                    ey += total_height(lines) + p.style.space_after_px
                    endnote_content_started = True

    # Z-order: anchored images/shapes are lifted out of the flow into a
    # behind-text or in-front-of-text layer. The FINAL paint order IS the array
    # order. Recurses into table cells (and nested tables).
    def reorder_anchored_layers(blocks: list[_PB]) -> list[_PB]:
        for b in blocks:
            if b.table is not None:
                for row in b.table.rows:
                    for cell in row.cells:
                        cell.blocks = reorder_anchored_layers(cell.blocks)

        # An anchored image OR shape carries the behind/front + z stacking info;
        # both share one z-space.
        def anchored_layer(b: _PB) -> PlacedImage | PlacedShape | None:
            if b.image is not None and (b.image.behind or b.image.front):
                return b.image
            if b.shape is not None and (b.shape.behind or b.shape.front):
                return b.shape
            return None

        if not any(anchored_layer(b) is not None for b in blocks):
            return blocks

        # Stable layer partition (behind → flow/text → front); within an anchored
        # layer, higher z paints later (on top). Flow blocks keep document order
        # (Python's sort is stable - that IS the ``p.i - q.i`` tiebreak).
        def sort_key(item: tuple[int, _PB]) -> tuple[int, int]:
            b = item[1]
            a = anchored_layer(b)
            lay = 0 if (a is not None and a.behind) else (2 if (a is not None and a.front) else 1)
            if lay == 1 or a is None:
                return (lay, 0)
            return (lay, a.z if a.z is not None else 0)

        indexed = list(enumerate(blocks))
        indexed.sort(key=sort_key)
        return [b for _i, b in indexed]

    # {pages} (NUMPAGES) renders embed the TOTAL page count: with a different
    # total, an adopted page's resolved band/field tokens are stale.
    pages_same_count = prev_art is not None and len(pages) == len(prev_art.pages)
    if (
        budget is None
        and prev_art is not None
        and not pages_same_count
        and any(
            definition.kind == "builtin"
            and definition.spec is not None
            and definition.spec.type == "NUMPAGES"
            for definition in (doc.fields or {}).values()
        )
    ):
        raise _NumPagesReflow

    # The part of the tree this pass actually PRODUCED: pages the prior pass
    # did not hand back verbatim. Every per-page post-pass below has work only
    # there, so they walk this window instead of re-checking all 64,473 pages
    # of the 64k-page fixture (~140ms of every keystroke went to those checks
    # alone: a Python-level identity test per page per pass).
    prev_pages = prev_art.pages if prev_art is not None else ()
    n_prev = len(prev_pages)
    live_pages = [
        i
        for i, pg in enumerate(pages)
        if (i >= n_prev or prev_pages[i] is not pg)
        and not (shifted_start_page is not None and i >= shifted_start_page)
    ]

    # Displayed page numbers: continue counting across sections unless a
    # section restarts the sequence (OOXML's "start at"). The prior numbers are
    # captured BEFORE the reassignment below so the field/band post-passes can
    # compare each adopted page's PRIOR number (the one its tokens were
    # resolved with) against the new one.
    # A pass that kept every page in the SAME section (``page_sections`` is the
    # same sequence - the list compare is a C-level identity walk, all but the
    # re-flowed pages share the prior objects) and kept the page count cannot
    # move a number: the count per section is unchanged. Reuse the prior array
    # instead of walking all 64,473 pages by hand (~60ms per 64k keystroke).
    page_numbers: list[int] = []
    # First page whose displayed number moved. Tokens resolved against the old
    # number (body fields, TOC decorations, band renders) are stale from here
    # on, even on adopted pages - a text edit leaves it at len(pages).
    renumbered_from = len(pages)
    numbers_out: tuple[int, ...]
    prior_numbers: list[int]
    if (
        prev_art is not None
        and len(prev_art.numbers) == len(pages)
        and list(prev_art.page_sections) == page_sections
    ):
        page_numbers = list(prev_art.numbers)
        # The tokens on every adopted page were resolved with exactly these
        # numbers, and no number moved - so "prior" IS "new" for all pages.
        prior_numbers = page_numbers
        numbers_out = prev_art.numbers
        # New page objects (the re-flowed window) do not carry the prior number
        # yet, so stamp the reused number onto them. Adopted pages already hold
        # it; re-assigning the same int is a no-op.
        for i in live_pages:
            pages[i].number = page_numbers[i]
    else:
        prior_numbers = [pg.number for pg in pages]
        n = 0
        for i in range(len(pages)):
            s = page_sections[i]
            first_of_section = i == 0 or page_sections[i - 1] is not s
            if first_of_section and s.page_number_start is not None:
                n = s.page_number_start
            else:
                n += 1
            page_numbers.append(n)
            pg = pages[i]
            if pg.number != n:
                if renumbered_from == len(pages):
                    renumbered_from = i
                pg.number = n
        numbers_out = tuple(page_numbers)

    # Pages whose tokens need a fresh {page}/{pages} resolution: the re-flowed
    # window, plus everything after a renumbering.
    if not pages_same_count and shifted_start_page is not None:
        renumbered_from = min(renumbered_from, shifted_start_page)
    first_live = live_pages[0] if live_pages else len(pages)
    token_pages: Sequence[int] = (
        range(min(renumbered_from, first_live), len(pages))
        if renumbered_from < len(pages)
        else live_pages
    )

    for i in live_pages:
        pg = pages[i]
        # Re-sort every page's blocks by anchored z-order (per-block walk).
        # An adopted page's blocks were ordered by the prior pass and its
        # content is unchanged - skip the O(blocks) walk.
        if budget is not None and budget.expired():
            budget.arm()
            yield None
        pg.blocks = reorder_anchored_layers(pg.blocks)

    # Inline body PAGE/NUMPAGES fields: resolve their {page}/{pages} tokens here
    # against the final page map, paint-only, clone-on-write per line.
    field_defs = doc.fields
    if field_defs is not None:

        def is_page_num_field(fid: str | None) -> bool:
            if fid is None:
                return False
            d = field_defs.get(fid)
            spec = d.spec if (d is not None and d.kind == "builtin") else None
            t = spec.type if spec is not None else None
            return t == "PAGE" or t == "NUMPAGES"

        def resolve_line_tokens(line: LineBox, page_num: int) -> LineBox:
            dx = 0.0
            frags: list[InlineFragment] = []
            for frag in line.fragments:
                if dx != 0:
                    frag = replace(frag, x=frag.x + dx)  # close the earlier gap
                if not is_page_num_field(frag.style.field_id):
                    frags.append(frag)
                    continue
                sub = _substitute_tokens(frag.text, page_num, len(pages))
                if sub == frag.text:
                    frags.append(frag)
                    continue
                model_len = frag.end_offset - frag.start_offset
                sub_len = u16_len(sub)
                old_width = frag.width
                new_width = measure_text_width(sub, char_style_to_font(frag.style))
                # Collapse every displayed cluster onto the field's model range so
                # a caret lands at the field's start/end, never mid-token.
                offset_map = tuple([0] * sub_len + [model_len])
                frag = replace(
                    frag, text=sub, width=new_width, offset_map=offset_map
                )
                frags.append(frag)
                dx += new_width - old_width
            return replace(line, fragments=tuple(frags))

        def line_has_page_field(line: LineBox) -> bool:
            return any(
                is_page_num_field(f.style.field_id) for f in line.fragments
            )

        def block_has_page_field(b: _PB) -> bool:
            flag = b.has_page_field
            if flag is None:
                flag = any(line_has_page_field(line) for line in b.lines)
                if not flag and b.table is not None:
                    flag = any(
                        block_has_page_field(cb)
                        for row in b.table.rows
                        for cell in row.cells
                        for cb in cell.blocks
                    )
                b.has_page_field = flag
            return flag

        def resolve_block_tokens(b: _PB, page_num: int) -> None:
            # Clone-on-write: copy any line that carries a page field - the cached
            # {page} token stays pristine for the next pass.
            out: list[LineBox] | None = None
            for i in range(len(b.lines)):
                line = b.lines[i]
                if not line_has_page_field(line):
                    continue
                if out is None:
                    out = list(b.lines)
                out[i] = resolve_line_tokens(line, page_num)
            if out is not None:
                b.lines = out
            if b.table is not None:
                for row in b.table.rows:
                    for cell in row.cells:
                        for cb in cell.blocks:
                            if block_has_page_field(cb):
                                resolve_block_tokens(cb, page_num)

        for i in token_pages:
            pg = pages[i]
            # An adopted page's tokens were resolved by the prior pass against
            # the same {page} number AND the same {pages} total. (Only reachable
            # on a renumbering: the common window excludes adopted pages.)
            if (
                pages_same_count
                and i < n_prev
                and prev_pages[i] is pg
                and prior_numbers[i] == page_numbers[i]
            ):
                continue
            # Clone-on-write token resolution walks every line + table cell.
            if budget is not None and budget.expired():
                budget.arm()
                yield None
            for b in pg.blocks:
                # A field-free block is the overwhelming majority; the memoized
                # flag keeps this loop to one attribute read per block instead
                # of a line/fragment walk on every page-count changing pass.
                if b.has_page_field is False:
                    continue
                if b.has_page_field is None and not block_has_page_field(b):
                    continue
                resolve_block_tokens(b, page_numbers[pg.index])

    # TOC page numbers: PAINT-ONLY decorations resolved against the final page map.
    # What this pass resolved, for the next one: a page the next pass adopts
    # verbatim still shows the same number, so it needs no block walk at all.
    toc_first_out: dict[str, int] = {}
    toc_modified = False
    if toc_placements:
        first_page_of: dict[str, int] = {}
        # Only the ids a TOC entry points at are ever read back. Filling the
        # map with every block id (904k inserts on the 64k-page fixture) cost
        # ~0.6s profiled per keystroke; a target set keeps the same walk but
        # replaces the inserts with a lookup and stops once every heading is
        # placed (a dangling target keeps the full walk, as before).
        targets: set[str] = set()
        for rec in toc_placements.values():
            entry = rec.para.style.toc_entry
            if entry is not None:
                targets.add(entry.target_id)

        def map_page(blocks: Sequence[_PB], num: int) -> None:
            for b in blocks:
                if b.block_id in targets:
                    first_page_of.setdefault(b.block_id, num)
                # Headings (TOC targets) can live inside table cells.
                if b.table is not None:
                    for row in b.table.rows:
                        for cell in row.cells:
                            map_page(cell.blocks, num)

        # Prior map: reusable only while the page count is unchanged (a
        # different total renumbers every page) - and then only for pages this
        # pass adopted verbatim AND whose displayed number did not shift.
        prior_first = (
            prev_art.toc_first if prev_art is not None and pages_same_count else None
        )
        for i in token_pages:
            pg = pages[i]
            if (
                prior_first is not None
                and prev_pages[i] is pg
                and prior_numbers[i] == page_numbers[i]
            ):
                # This page still renders exactly the number the prior pass
                # resolved its targets with: one dict copy instead of walking
                # every block (and table cell) of a page nobody edited.
                continue
            # TOC first-page map: walks every block + table cell recursively.
            if budget is not None and budget.expired():
                budget.arm()
                yield None
            map_page(pg.blocks, page_numbers[pg.index])
            if len(first_page_of) >= len(targets):
                break
        if prior_first:
            for prior_target, prior_page in prior_first.items():
                first_page_of.setdefault(prior_target, prior_page)
        toc_first_out = first_page_of
        for rec in toc_placements.values():
            assert rec.para.style.toc_entry is not None
            target = rec.para.style.toc_entry.target_id
            tnum = first_page_of.get(target)
            if tnum is None:
                continue  # dangling entry: heading was deleted
            style = rec.para.runs[0].style if rec.para.runs else None
            if style is None or not rec.chunk.lines:
                continue
            num_text = str(tnum)
            line_index = len(rec.chunk.lines) - 1
            font = char_style_to_font(style)
            wkey = (font, num_text)
            width = _toc_width_cache.get(wkey)
            if width is None:
                width = measure_text_width(num_text, font)
                if len(_toc_width_cache) >= _TOC_WIDTH_CACHE_MAX:
                    _toc_width_cache.clear()
                _toc_width_cache[wkey] = width
            num_x = rec.right_edge - width
            last_line = rec.chunk.lines[line_index]
            last_frag = last_line.fragments[-1] if last_line.fragments else None
            text_end = rec.chunk.x + (
                last_frag.x + last_frag.width if last_frag is not None else 0.0
            )
            dot_key = (font, ".")
            dot_advance = _toc_width_cache.get(dot_key)
            if dot_advance is None:
                dot_advance = measure_text_width(".", font)
                if len(_toc_width_cache) >= _TOC_WIDTH_CACHE_MAX:
                    _toc_width_cache.clear()
                _toc_width_cache[dot_key] = dot_advance
            # A right-aligned tab stop fills whole period advances up to the
            # number's left edge; the last advance's trailing space is what
            # leaves OOXML's small gap before the digits.
            leader_text = toc_leader_dots(num_x - text_end, dot_advance)
            prev = rec.chunk.toc
            if (
                prev is not None
                and prev.num_text == num_text
                and prev.num_x == num_x
                and prev.style is style
                and prev.line_index == line_index
                and prev.target_id == target
                and prev.leader_text == leader_text
            ):
                # Unchanged decor: skip the per-entry TocDecor rebuild on
                # the keystroke path (the chunk itself is adopted).
                continue
            toc_modified = True
            rec.chunk.toc = TocDecor(
                num_text=num_text,
                num_x=num_x,
                line_index=line_index,
                style=style,
                target_id=target,
                leader_text=leader_text,
            )

    # Margin-band stories: full blocks laid out per page so {page}/{pages} tokens
    # resolve. Each page uses ITS section's bands and geometry.
    def pick_band(
        ps: SectionProps,
        kind: Literal["header", "footer"],
        first_of_section: bool,
        even: bool,
    ) -> tuple[tuple[Block, ...], BandContainer] | None:
        first = ps.header_first if kind == "header" else ps.footer_first
        even_b = ps.header_even if kind == "header" else ps.footer_even
        if first_of_section and first:
            return first, "headerFirst" if kind == "header" else "footerFirst"
        if even and even_b:
            return even_b, "headerEven" if kind == "header" else "footerEven"
        base = ps.header if kind == "header" else ps.footer
        if base:
            return base, kind
        return None

    if any(
        getattr(sec.props, band_attr(k)) for sec in sections for k in BAND_KEYS
    ) or any(pg.header is not None or pg.footer is not None for pg in pages):
        band_cache = PrepareCache()
        # A {pages} (NUMPAGES) token embeds the TOTAL count, so a page-count
        # change invalidates every band render. Bands without it only depend
        # on the page number (gated per page below) - those can keep their
        # adopted render even when the count changed (the first Enter after
        # typing would re-render all 707 headers/footers for this).
        band_uses_total = any(
            "{pages}" in t
            for sec in sections
            for k in BAND_KEYS
            for t in _block_texts(getattr(sec.props, band_attr(k)) or ())
        )
        # A rebuilt section (a band edit) re-renders every page's bands even
        # when the page body itself was adopted verbatim.
        band_pages: Sequence[int] = (
            range(len(pages)) if band_sections_rebuilt else token_pages
        )
        volatile_bands: dict[int, bool] = {}

        def reuse_unchanged_band(
            pg: _Pg,
            kind: Literal["header", "footer"],
            selected: tuple[tuple[Block, ...], BandContainer] | None,
            first_of_section: bool,
            even: bool,
        ) -> bool:
            # Artifacts are recorded only for non-raw passes. Reuse only the
            # other story when a band is being edited, and use the immutable
            # snapshot: later raw passes may have changed the mutable _Pg.
            old = prev_art_pre
            i = pg.index
            if (
                not band_sections_rebuilt
                or not whole_body_adopted
                or old is None
                or selected is None
                or raw_band == kind
                or not pages_same_count
                or i >= len(old.pages)
                or old.pages[i] is not pg
                or old.numbers[i] != page_numbers[i]
            ):
                return False
            old_first = i == 0 or old.page_sections[i - 1] is not old.page_sections[i]
            if first_of_section != old_first:
                return False
            old_selected = pick_band(old.page_sections[i], kind, old_first, even)
            if old_selected is None or old_selected[0] is not selected[0]:
                return False
            key = id(selected[0])
            if key not in volatile_bands:
                volatile_bands[key] = any(
                    _DATE_TOKEN_RE.search(t) is not None or _TIME_TOKEN_RE.search(t) is not None
                    for t in _block_texts(selected[0])
                )
            if volatile_bands[key]:
                return False
            old_page = old.frozen[i]
            placed = old_page.header if kind == "header" else old_page.footer
            source = old_page.header_source if kind == "header" else old_page.footer_source
            if placed is None or source != selected[1]:
                return False
            if kind == "header":
                pg.header = list(placed)
                pg.header_source = source
            else:
                pg.footer = list(placed)
                pg.footer_source = source
            return True

        for i in band_pages:
            pg = pages[i]
            if budget is not None and budget.expired():
                budget.arm()
                yield None
            if (
                not band_sections_rebuilt
                and (pages_same_count or not band_uses_total)
                and prior_numbers[i] == page_numbers[i]
                and i < n_prev
                and prev_pages[i] is pg
            ):
                # Adopted page with unchanged inputs: its header/footer lists
                # already hold the prior pass's final render ({page} value and
                # {pages} total match, and a rebuilt section would have set
                # band_sections_rebuilt - fresh band content must re-render).
                continue
            ps = page_sections[pg.index]
            band_left, band_right, _band_margins = side_geometry(ps, pg.index % 2 == 1)
            content_w = ps.page_width_px - band_left - band_right
            cx = band_left
            first_of_section = (
                pg.index == 0 or page_sections[pg.index - 1] is not ps
            )
            page_num = page_numbers[pg.index]
            even = page_num % 2 == 0
            header = pick_band(ps, "header", first_of_section, even)
            if header is not None and reuse_unchanged_band(
                pg, "header", header, first_of_section, even
            ):
                pass
            elif header is not None:
                raw = raw_band == "header"
                band = layout_band_cached(
                    header[0],
                    content_w,
                    cx,
                    page_num,
                    len(pages),
                    band_cache,
                    raw,
                    None,
                    doc.compat_do_not_use_html_paragraph_auto_spacing is True,
                )
                y0 = header_band_top(ps, band.height)
                if _band_has_valign(header[0]):
                    # A vertically aligned anchor (OOXML's picture watermark)
                    # resolves against the page's MARGIN frame - lay the band
                    # out again with that frame once its origin is known. The
                    # band's own height never changes (anchored images claim no
                    # flow height), so y0 above stays valid.
                    band = layout_band_cached(
                        header[0],
                        content_w,
                        cx,
                        page_num,
                        len(pages),
                        band_cache,
                        raw,
                        (y0, ps.margin_px.top, _margin_frame_h(ps)),
                        doc.compat_do_not_use_html_paragraph_auto_spacing is True,
                    )
                pg.header = [shift_placed(b, y0) for b in band.placed]
                pg.header_source = header[1]
            elif pg.header is not None:
                # Adopted pages carry the prior pass's band render (the
                # section gate is band-blind) - clear it when this page's
                # section not has a header story.
                pg.header = None
                pg.header_source = None
            footer = pick_band(ps, "footer", first_of_section, even)
            if footer is not None and reuse_unchanged_band(
                pg, "footer", footer, first_of_section, even
            ):
                pass
            elif footer is not None:
                raw = raw_band == "footer"
                band = layout_band_cached(
                    footer[0],
                    content_w,
                    cx,
                    page_num,
                    len(pages),
                    band_cache,
                    raw,
                    None,
                    doc.compat_do_not_use_html_paragraph_auto_spacing is True,
                )
                y0 = footer_band_top(ps, band.height)
                if _band_has_valign(footer[0]):
                    band = layout_band_cached(
                        footer[0],
                        content_w,
                        cx,
                        page_num,
                        len(pages),
                        band_cache,
                        raw,
                        (y0, ps.margin_px.top, _margin_frame_h(ps)),
                        doc.compat_do_not_use_html_paragraph_auto_spacing is True,
                    )
                pg.footer = [shift_placed(b, y0) for b in band.placed]
                pg.footer_source = footer[1]
            elif pg.footer is not None:
                pg.footer = None
                pg.footer_source = None

    # Freezing the page tree is itself O(pages): measured ~217ms for the
    # 1136-page schema sample tree in one unsliced burst at the final yield - it was
    # the unattributed remainder of the 470ms completion-end tick. Slice it
    # per page so the freeze spreads over ~20ms ticks like the other per-page
    # post-passes; with budget=None the loop yields the identical tuple.
    diag.phase(
        "post_flow",
        pages=len(pages),
        measured=len(measured),
        ckpts=len(ckpts_out),
    )
    diag.phase("freeze", pages=len(pages))
    frozen_pages: list[Page] = []
    body_postprocessed = has_notes or bool(ens) or any(
        s.props.line_numbering is not None
        or s.props.valign in ("center", "both", "bottom")
        for s in sections
    )
    # Positional dims digest, accumulated in the same pass (two int ops per
    # page) so the final tree can offer the paint layer an O(1) size check
    # instead of a 64k-page float comparison on every publish. An adopted page
    # keeps its prior twin, so its contribution to the digest is the prior
    # pass's at the same index: when nothing forced a re-freeze, start from
    # that digest and patch only the pages this pass actually froze. The
    # per-page pair of modular multiplies cost ~60ms of every keystroke on the
    # 64k-page fixture, for a value that did not change.
    base_rev: int | None = (
        prev_art.dims_rev
        if prev_art is not None
        and not band_sections_rebuilt
        and len(prev_art.frozen) == len(pages)
        else None
    )
    frozen_rev = 0 if base_rev is None else base_rev
    # Weight of the next live page's term, advanced one multiply-mod per index
    # step. The term itself carried pow(base, i, mod) per page, which is fine
    # for the two or three pages a keystroke re-freezes but not for a
    # start-of-document edit, where every page of the document is live.
    frozen_weight = 1
    weighted_upto = 0
    if base_rev is not None:
        # Positional base: an adopted page keeps its prior twin, so the list
        # starts as the prior one (a C-level copy) and only the pages this
        # pass actually produced are written. The 64k-step Python loop that
        # re-read both lists per page cost ~50ms of every keystroke.
        assert prev_art is not None  # base_rev implies it
        frozen_pages = list(prev_art.frozen)
        for i in live_pages:
            if budget is not None and budget.expired():
                budget.arm()
                yield None
            while weighted_upto < i:
                frozen_weight = frozen_weight * _DIMS_BASE % _DIMS_MOD
                weighted_upto += 1
            frozen = _freeze_page(pages[i])
            frozen_pages[i] = frozen
            # Same page count, same order: swap this page's term in place.
            frozen_rev = (
                frozen_rev
                + (_dims_at(frozen) - _dims_at(prev_art.frozen[i])) * frozen_weight
            ) % _DIMS_MOD
    else:
        for pg in pages:
            # The freeze is microseconds per page; sampling the budget every
            # 64th page keeps the slice contract without 64k method calls.
            if budget is not None and not (pg.index & 63) and budget.expired():
                budget.arm()
                yield None
            # Not positional (the page count moved): the digest is rebuilt from
            # every page, but an adopted page still keeps its prior twin - only
            # the pages this pass produced are frozen.
            prior: Page | None = None
            if (
                prev_art is not None
                and not band_sections_rebuilt
                and pg.index < len(prev_art.frozen)
                and pg.index < len(prev_art.pages)
                and prev_art.pages[pg.index] is pg
            ):
                prior = prev_art.frozen[pg.index]
            # A height-neutral band-only edit can adopt the entire body flow.
            # When this page was adopted, numbering is unchanged, and the TOC
            # post-pass did not mutate body blocks, its old frozen body is
            # still valid; only the freshly rendered bands need replacing.
            elif (
                band_sections_rebuilt
                and prev_art is not None
                and pages_same_count
                and renumbered_from == len(pages)
                and not toc_modified
                and not body_postprocessed
                and pg.index < len(prev_art.frozen)
                and prev_art.pages[pg.index] is pg
            ):
                prior = replace(
                    prev_art.frozen[pg.index],
                    header=tuple(pg.header) if pg.header is not None else None,
                    footer=tuple(pg.footer) if pg.footer is not None else None,
                    header_source=pg.header_source,
                    footer_source=pg.footer_source,
                )
            if (
                prior is None
                and shifted_start_page is not None
                and pg.index >= shifted_start_page
                and prev_art is not None
                and not band_sections_rebuilt
                and not body_postprocessed
                and not toc_modified
            ):
                orig_idx = pg.index - jump_page_delta
                if (
                    0 <= orig_idx < len(prev_art.frozen)
                    and pg.blocks is prev_art.pages[orig_idx].blocks
                    and pg.line_numbers is prev_art.pages[orig_idx].line_numbers
                ):
                    orig_pg = prev_art.pages[orig_idx]
                    if pg.header is orig_pg.header and pg.footer is orig_pg.footer:
                        prior = replace(
                            prev_art.frozen[orig_idx],
                            index=pg.index,
                            number=pg.number,
                        )
                    else:
                        prior = replace(
                            prev_art.frozen[orig_idx],
                            index=pg.index,
                            number=pg.number,
                            header=tuple(pg.header) if pg.header is not None else None,
                            footer=tuple(pg.footer) if pg.footer is not None else None,
                            header_source=pg.header_source,
                            footer_source=pg.footer_source,
                        )
            frozen = prior if prior is not None else _freeze_page(pg)
            frozen_pages.append(frozen)
            frozen_rev = (
                frozen_rev + _dims_at(frozen) * frozen_weight
            ) % _DIMS_MOD
            frozen_weight = frozen_weight * _DIMS_BASE % _DIMS_MOD
    diag.phase(
        "artifacts",
        pages=len(frozen_pages),
        measured=len(measured),
        ckpts=len(ckpts_out),
    )
    # Publish the incremental artifacts for the NEXT pass, after every
    # post-pass: adopted pages then carry the final state (align_dy, resolved
    # tokens, TOC decor, bands) and their frozen twins stay byte-identical.
    # A cancelled pass never reaches this write, so the prior artifacts stay
    # consistent with the tree they describe.
    # One tuple for both consumers: the artifacts carry it and the tree exposes
    # it, so building it twice copied 64k pointers for nothing.
    frozen_tuple = tuple(frozen_pages)
    if flow_cache is not None and raw_band is None:
        doc_has_notes = bool(doc.footnotes or doc.endnotes)
        # Per-page mark/note lists are published as tuples, but an adopted page
        # carries the prior pass's inner list verbatim (``restore_prefix`` /
        # ``restore_suffix`` share it), so converting it again would rebuild
        # 64k identical tuples on every keystroke. Only the pages this pass
        # actually produced are converted; everything else reuses its tuple.
        if (
            prev_art is not None
            and len(prev_art.page_marks) == len(page_marks)
            and len(prev_art.page_notes) == len(page_notes)
        ):
            marks_out = list(prev_art.page_marks)
            notes_out = list(prev_art.page_notes)
            for i in live_pages:
                marks_out[i] = tuple(page_marks[i])
                notes_out[i] = tuple(page_notes[i])
        else:
            marks_out = [tuple(m) for m in page_marks]
            notes_out = [tuple(x) for x in page_notes]
        flow_cache.publish(_Artifacts(
            measured=tuple(measured),
            measured_doc=tuple(measured_doc),
            sections_key=tuple(s.props for s in sections),
            content_boxes=tuple(content_box_of(s.props) for s in sections),
            doc_section=doc.section,
            mirror=_mirror,
            ckpts=() if doc_has_notes else ckpts_out,
            pages=tuple(pages),
            page_sections=tuple(page_sections),
            page_marks=tuple(marks_out),
            page_end_y=tuple(page_end_y),
            page_notes=tuple(notes_out),
            page_reserved=tuple(page_reserved),
            toc=dict(toc_placements),
            toc_first=toc_first_out,
            numbers=numbers_out,
            frozen=frozen_tuple,
            dims_rev=frozen_rev,
            numbering_key=numbering_key,
            numbering_parts=numbering_parts,
            markers=dict(markers),
            numbering_ids=frozenset(counter_ids),
            lists_ref=doc.lists,
            section_ends=tuple(s.end_block for s in sections),
            has_notes=doc_has_notes,
            footnotes_ref=doc.footnotes,
            endnotes_ref=doc.endnotes,
        ))
    diag.phase("tree", pages=len(frozen_pages))
    yield LayoutTree(
        pages=frozen_tuple,
        page_width_px=doc.section.page_width_px,
        page_height_px=doc.section.page_height_px,
        margin_px=doc.section.margin_px,
        dims_rev=frozen_rev,
    )


# ---------------------------------------------------------------------------
# createLayoutEngine - the engine object + its four cache tiers.


#: linesCache value: ``(revision, width, lines, markerOverhang)`` - the
#: overhang is part of the key because a list marker wider than its hanging
#: indent pushes the FIRST line's text right (OOXML), so one (revision, width)
#: can yield two different line breaks for the same paragraph.
_LinesCacheVal = tuple[
    int,
    float,
    tuple[LineBox, ...],
    "_MarkerInfo | None",
    float | None,
    ParaStyle,
]

#: tableCache value: ``(revision, width, measured)`` -
_TableCacheVal = tuple[int, float, _TableMeasure]
_TableListContext = tuple[tuple[str, float, _MarkerInfo | None], ...]

#: bandLayoutCache value
_BandLayoutVal = _BandResult


class _EngineImpl:
    """
    Four cache tiers: prepared segments (:class:`PrepareCache`), line boxes per
    ``(revision, width)``, table measurements per ``(revision, width)``, and
    header/footer band layouts keyed by band-array identity. ``layout()`` prunes
    tiers 1-3 to the ids touched during a FULL pass and tier 4 to the keys
    touched, so deleted blocks cannot leak.
    """

    __slots__ = (
        "_active_slice",
        "_arabic_fallback",
        "_band_array_ids",
        "_band_array_seq",
        "_band_layout_cache",
        "_band_supported",
        "_band_token_templates",
        "_band_volatile",
        "_cjk_fallback",
        "_cjk_locale",
        "_flow_cache",
        "_font_registry",
        "_hangul_fallback",
        "_hebrew_fallback",
        "_last_auto_hyphenation",
        "_last_measure_fingerprint",
        "_last_page_fields",
        "_last_compat_spacing",
        "_last_wp_justification",
        "_last_tab_stop_px",
        "_lines_cache",
        "_lines_cache_limit",
        "_lines_by_content",
        "_markers",
        "_pass_running",
        "_prep",
        "_table_cache",
        "_table_list_context",
        "_touched",
        "_touched_bands",
        "gc_defer_payment",
        "last_sections",
    )

    def __init__(
        self,
        font_registry: CustomFontRegistry | None = None,
        opts: LayoutEngineOptions | None = None,
    ) -> None:
        o = opts if opts is not None else LayoutEngineOptions()
        self._font_registry = font_registry
        self._cjk_fallback = o.cjk_fallback
        self._cjk_locale = o.cjk_locale
        self._arabic_fallback = o.arabic_fallback
        self._hangul_fallback = o.hangul_fallback
        self._hebrew_fallback = o.hebrew_fallback
        self._last_page_fields: frozenset[str] | None = None
        self._last_measure_fingerprint: (
            tuple[int, CustomFontRegistry, int, int] | None
        ) = None
        self._last_compat_spacing: bool | None = None
        self._last_wp_justification: bool | None = None
        self._last_auto_hyphenation: tuple[bool, bool, float | None, int | None] | None = None
        self._last_tab_stop_px: float | None = None
        #: Tier 1: prepared rich-inline segments per (block id, revision).
        self._prep = PrepareCache()
        #: Tier 2: LineBox[] per (block revision, width). A keystroke re-breaks
        #: ONE paragraph; every other block's lines are reused as-is.
        self._lines_cache: dict[str, _LinesCacheVal] = {}
        #: Per-id cap; lowered for huge progressive passes and restored after.
        self._lines_cache_limit = _LINES_CACHE_MAX
        #: Tier 2b: the SAME LineBox[] keyed by paragraph CONTENT, not id.
        #: A paste of identical paragraphs (the user's repeated 707-page
        #: paste) mints new ids, so the id cache misses even though the text,
        #: style, width and marker are unchanged; this cache lets the second
        #: and later pastes reuse the first paste's line breaking instead of
        #: re-shaping 18k paragraphs (measured ~35s at 707 pages). Capped so a
        #: 760k-block document cannot grow it without bound; FIFO eviction.
        self._lines_by_content: dict[tuple[object, ...], tuple[LineBox, ...]] = {}
        #: List markers minted by the CURRENT numbering pass, published by
        #: ``_layout_document`` before it measures anything. Drives the
        #: first-line marker overhang (see :func:`paragraph_lines`).
        self._markers: dict[str, _MarkerInfo] = {}
        #: Tier 3: the full measureTable result per (table revision, width) -
        #: position-independent, so an unchanged table at the same width reuses
        #: its measurement verbatim.
        self._table_cache: dict[str, _TableCacheVal] = {}
        # Kept separately from persisted measurement tiers: a restored measure
        # has no verified context and must be measured again before reuse.
        self._table_list_context: dict[str, tuple[_TableMeasure, _TableListContext]] = {}
        #: Tier 4: band layout per (band array identity, width, page numbers …).
        #: Python has no weak-keyed dict keyed by object identity for arbitrary
        #: lists, so these are ``id()``-keyed dicts that
        #: hold a STRONG reference to the keyed array (``(value, blocks)``) so no
        #: id can be recycled while the engine lives. The values are identical.
        self._band_array_ids: dict[int, tuple[int, Sequence[Block]]] = {}
        self._band_array_seq = 0
        #: Page-field support per band array (``_id_of_band_array``): scanning
        #: the band text once per page measured 0.285s in a 64k page-count pass.
        self._band_supported: dict[int, bool | None] = {}
        self._band_volatile: dict[int, tuple[bool, Sequence[Block]]] = {}
        self._band_layout_cache: dict[str, _BandLayoutVal] = {}
        #: page-field band templates per (band, width, digit shape).
        #: A template is laid out once and patched for every page of that digit
        #: shape; None marks a band whose font is not tabular (full path).
        self._band_token_templates: dict[
            tuple[object, ...], _BandTokenTemplate | None
        ] = {}
        #: Ids visited during the current FULL layout (None during a partial
        #: rawBand pass, which touches one band and must not evict the rest).
        self._touched: set[str] | None = None
        self._touched_bands: set[str] | None = None
        #: True while a *progressive* layout generator is suspended inside
        #: ``_layout_document``. A second pass must not start over it: it would
        #: reset ``_touched`` and rewrite the process-global font/fallback state
        #: the parked frame still depends on, so the caller has to ``close()``
        #: the parked generator first (see ``layout_progressive``).
        self._pass_running = False
        #: Section list the in-flight (or last finished) pass resolved, for a
        #: caller that wants to short-circuit the O(blocks) scan next time.
        #: ``None`` until the pass reaches its prologue's resolve step.
        self.last_sections: tuple[ResolvedSection, ...] | None = None
        #: when set, a progressive pass's gc payment (the gen1+gen2
        #: collections that would run inline in ``finally``) is handed to
        #: this callback instead of running here. The app collects at IDLE, so
        #: neither the keystroke that cancels a live pass nor the completion
        #: turn pays the multi-second full-document walk (measured 3344ms
        #: cancel / 2853-4390ms completion at 100k blocks). None keeps the
        #: legacy inline payment (direct ``layout_progressive`` callers).
        self.gc_defer_payment: Callable[[tuple[int, int, int]], None] | None = None
        #: Slice budget of the in-flight progressive pass (``layout_progressive``
        #: arms it, the generator's ``finally`` clears it) - the read channel
        #: behind :attr:`load_progress`.
        self._active_slice: LayoutSlice | None = None
        #: The previous full pass's incremental flow artifacts (prefix/suffix
        #: adoption - see ``_layout_document``). Dropped by ``reset()``.
        self._flow_cache = _FlowSlot()

    # -- cache accessors ----------------------------------------------------

    def _set_markers(self, markers: dict[str, _MarkerInfo]) -> None:
        """Take the numbering pass's markers for the pass that follows."""
        self._markers = markers

    def _marker_overhang_of(self, p: Paragraph) -> float:
        """
        How far a list marker overruns its hanging indent on the FIRST line.

        OOXML pushes the first line's text right by ``marker_w - hanging`` when
        the marker is wider than the indent it hangs into, and leaves every
        continuation line at the base indent. RTL already measures the marker
        at placement time, so only LTR needs it here.
        """
        m = self._markers.get(p.id)
        if m is None or p.style.direction == "rtl":
            return 0.0
        marker_w = measure_text_width(m.text, char_style_to_font(m.style))
        if m.suffix is not None:
            marker_end = m.start_indent_px - m.hanging_px + marker_w
            if m.suffix == "space":
                marker_end += measure_text_width(" ", char_style_to_font(m.style))
            elif m.suffix == "tab":
                stops = [
                    t.pos_px
                    for t in (p.style.tab_stops or ())
                    if not t.cleared and t.pos_px > marker_end + 0.5
                ]
                if m.start_indent_px > marker_end + 0.5:
                    stops.append(m.start_indent_px)
                marker_end = min(stops) if stops else (
                    (math.floor(marker_end / _active_default_tab_stop_px) + 1)
                    * _active_default_tab_stop_px
                )
            return marker_end - m.start_indent_px - p.style.indent_first_line_px
        return max(0.0, marker_w - m.hanging_px)

    def _enforce_lines_cache_cap(self) -> None:
        """Keep the per-id cache at its current cap (content hits included).

        The content-cache hit path would insert without this check, so a
        document with many duplicate paragraphs drove the id cache past the
        nominal cap (measured 655k entries at 64k pages against a 500k cap).
        """
        if len(self._lines_cache) >= self._lines_cache_limit:
            _evict_oldest(self._lines_cache, max(1, self._lines_cache_limit // 4))

    def _get_lines(
        self, p: Paragraph, width: float, line_grid_px: float | None = None
    ) -> tuple[LineBox, ...]:
        if self._touched is not None:
            self._touched.add(p.id)
        # The marker itself validates the cache: the overhang it produces is
        # a pure function of (marker, direction) and direction lives in
        # p.revision, so a marker value-compare covers every input. Comparing
        # the marker first keeps the measure_text_width call below off the
        # hot path - only a miss pays for it. The grid pitch is part of the
        # key: the same paragraph lays out with different line heights in a
        # grid section and outside it.
        marker = self._markers.get(p.id)
        hit = self._lines_cache.get(p.id)
        if (
            hit is not None
            and hit[0] == p.revision
            and hit[1] == width
            and hit[3] == marker
            and hit[4] == line_grid_px
            and hit[5] == p.style
        ):
            return hit[2]
        # A pasted paragraph has a NEW id but the same content, style, width
        # and marker as the source. Reuse the source's line breaking instead
        # of re-shaping it (the user's repeated 707-page paste). The try
        # guards imported styles with an unhashable field; those simply skip
        # the content cache and keep the id-only behaviour.
        content_key: tuple[object, ...] | None
        try:
            # No grid: the key keeps its plain five-element form; a grid
            # pitch yields a six-element key that can never compare equal
            # with a five-element one.
            if line_grid_px is None:
                content_key = (p.revision, width, p.style, p.runs, marker)
            else:
                content_key = (p.revision, width, p.style, p.runs, marker, line_grid_px)
            cached = self._lines_by_content.get(content_key)
        except TypeError:
            content_key = None
            cached = None
        if cached is not None:
            # Geometry can be shared across equal paragraphs, but fragments
            # carry their own block identity for hit testing. Rebind those
            # immutable records without changing offsets or measured geometry.
            rebound_lines = []
            for line in cached:
                fragments = []
                changed = False
                for fragment in line.fragments:
                    if fragment.block_id != p.id:
                        fragment = _rebind_fragment(fragment, p.id)
                        changed = True
                    fragments.append(fragment)
                rebound_lines.append(_rebind_line(line, tuple(fragments)) if changed else line)
            lines = tuple(rebound_lines)
            self._lines_cache[p.id] = (
                p.revision,
                width,
                lines,
                marker,
                line_grid_px,
                p.style,
            )
            self._enforce_lines_cache_cap()
            return lines
        overhang = self._marker_overhang_of(p)
        lines = paragraph_lines(
            p,
            width,
            self._prep,
            overhang,
            line_grid_px,
            _marker_ascent_px(marker),
            allow_justify_shrink=bool(self._last_wp_justification),
        )
        self._lines_cache[p.id] = (
            p.revision,
            width,
            lines,
            marker,
            line_grid_px,
            p.style,
        )
        self._enforce_lines_cache_cap()
        if content_key is not None:
            if len(self._lines_by_content) >= _LINES_BY_CONTENT_MAX:
                _evict_oldest(self._lines_by_content, _LINES_BY_CONTENT_MAX // 4)
            self._lines_by_content[content_key] = lines
        return lines

    def preview_lines(
        self,
        p: Paragraph,
        width: float,
        line_grid_px: float | None = None,
    ) -> tuple[LineBox, ...]:
        """Break one paragraph for the caret preview without pass state.

        ``_get_lines`` records the block in ``_touched`` and fills the id /
        content caches; running it from a keystroke while a progressive pass is
        suspended would make that pass believe the preview block belongs to its
        slice. The preview only needs the freshly broken lines, so it calls the
        pure breaker directly. ``_prep`` is shared (keyed by content, revision
        and width) and is safe to read between slices. ``line_grid_px`` carries
        the section's grid pitch; callers that cannot see the section get
        unsnapped lines (the preview is advisory).
        """
        return paragraph_lines(
            p, width, self._prep, 0.0, line_grid_px, _marker_ascent_px(self._markers.get(p.id))
        )

    def _get_prepared(self, p: Paragraph) -> tuple[PreparedSegment, ...]:
        if self._touched is not None:
            self._touched.add(p.id)
        return self._prep.get(p)

    def _drop_measurement_caches(self, blocks: int) -> None:
        """Release line caches once a cold measure walk has consumed them.

        Every measured paragraph already owns its ``LineBox`` tuple, and the
        flow/post-flow passes read those tuples rather than the caches. On a
        64k-page document the id cache alone reaches 655k entries / ~128MB;
        keeping it alive through flow+freeze doubles the peak for no benefit.
        The next edit simply re-breaks its own paragraph on the miss.
        """
        if blocks <= _LINES_CACHE_DROP_BLOCKS:
            return
        diag.mark(
            "drop_measurement_caches",
            blocks=blocks,
            lines=len(self._lines_cache),
            content=len(self._lines_by_content),
        )
        self._lines_cache.clear()
        self._lines_by_content.clear()

    def _get_measured_table(
        self,
        t: TableBlock,
        width: float,
        get_lines_f: _GetLines,
        list_ctx: _CellListCtx,
    ) -> _TableMeasure:
        if self._touched is not None:
            self._touched.add(t.id)
        context_items: list[tuple[str, float, _MarkerInfo | None]] = []

        def collect(blocks: Sequence[Block]) -> None:
            for block in blocks:
                if isinstance(block, Paragraph) and block.style.list is not None:
                    context_items.append(
                        (block.id, list_ctx.indent_of(block), list_ctx.markers.get(block.id))
                    )
                elif isinstance(block, TableBlock):
                    for row in block.rows:
                        for cell in row.cells:
                            collect(cell.blocks)

        for row in t.rows:
            for cell in row.cells:
                collect(cell.blocks)
        context = tuple(context_items)
        hit = self._table_cache.get(t.id)
        verified = self._table_list_context.get(t.id)
        if (hit is not None and hit[0] == t.revision and hit[1] == width
                and verified is not None and verified[0] is hit[2] and verified[1] == context):
            return hit[2]
        measured = _measure_table(t, width, get_lines_f, list_ctx, self._get_prepared)
        self._table_cache[t.id] = (t.revision, width, measured)
        self._table_list_context[t.id] = (measured, context)
        if len(self._table_cache) >= _TABLE_CACHE_MAX:
            for _ in range(_TABLE_CACHE_MAX // 4):
                key = next(iter(self._table_cache))
                self._table_cache.pop(key, None)
                self._table_list_context.pop(key, None)
        return measured

    def _id_of_band_array(self, blocks: Sequence[Block]) -> int:
        key = id(blocks)
        hit = self._band_array_ids.get(key)
        if hit is None:
            self._band_array_seq += 1
            hit = (self._band_array_seq, blocks)
            self._band_array_ids[key] = hit
        return hit[0]

    def _has_volatile_token(self, blocks: Sequence[Block]) -> bool:
        """
        ``{date}``/``{time}`` resolve against the clock at layout time (not in
        the cache key), so a band carrying them must never be cached -
        otherwise a footer clock would freeze.
        """
        key = id(blocks)
        hit = self._band_volatile.get(key)
        if hit is None:
            volatile = any(
                _DATE_TOKEN_RE.search(t) is not None or _TIME_TOKEN_RE.search(t) is not None
                for t in _block_texts(blocks)
            )
            hit = (volatile, blocks)
            self._band_volatile[key] = hit
        return hit[0]

    def _get_band_layout(
        self,
        blocks: Sequence[Block],
        width: float,
        origin_x: float,
        page_num: int,
        page_count: int,
        band_cache: PrepareCache,
        raw_mode: bool,
        valign_ref: tuple[float, float, float] | None = None,
        compat_spacing: bool = False,
    ) -> _BandResult:
        if self._has_volatile_token(blocks):
            return _layout_band(
                blocks, width, origin_x, page_num, page_count, band_cache, raw_mode,
                valign_ref, compat_spacing,
            )
        # a page-number footer is the SAME paragraph on every page;
        # only the field text changes. Laying it out per page re-shapes the
        # whole footer (measured ~7ms x 13,481 new pages = 94s after a ten-paste
        # burst). Lay it out once per digit shape with placeholders, verify the
        # font's digits are tabular, then patch the field text into the frozen
        # template. The verification guarantees the patched x/width/line breaks
        # are identical to a full layout; anything unusual falls back.
        band_id = self._id_of_band_array(blocks)
        if band_id in self._band_supported:
            supported = self._band_supported[band_id]
        else:
            supported = _band_token_supported(blocks)
            self._band_supported[band_id] = supported
        if supported:
            page_digits = len(str(page_num))
            pages_digits = len(str(page_count))
            tkey = (
                band_id,
                width,
                origin_x,
                page_digits,
                pages_digits,
                raw_mode,
                valign_ref,
                compat_spacing,
            )
            if self._touched_bands is not None:
                # Keep this template alive across the pass; the full-pass
                # prune drops templates whose band was not laid out.
                self._touched_bands.add(f"tpl|{tkey}")
            tpl = self._band_token_templates.get(tkey)
            if tpl is None:
                page_ph = int("1" * page_digits)
                pages_ph = int("2" * pages_digits)
                plan = _band_token_plan(blocks, page_ph, pages_ph)
                if plan:
                    first = _layout_band(
                        blocks,
                        width,
                        origin_x,
                        page_ph,
                        pages_ph,
                        band_cache,
                        raw_mode,
                        valign_ref,
                        compat_spacing,
                    )
                    # A different digit shape of the same length must land on
                    # the exact same geometry - true for tabular figures, false
                    # for proportional ones (then every page pays the full path).
                    second = _layout_band(
                        blocks,
                        width,
                        origin_x,
                        int("8" * page_digits),
                        pages_ph,
                        band_cache,
                        raw_mode,
                        valign_ref,
                        compat_spacing,
                    )
                    if _band_geom(first) == _band_geom(second):
                        sites = _band_token_sites(first, plan)
                        if sites is not None:
                            tpl = _BandTokenTemplate(
                                result=first,
                                page_ph=page_ph,
                                tokens=plan,
                                sites=sites,
                            )
                self._band_token_templates[tkey] = tpl
            if tpl is not None:
                patched = _patch_band_template(tpl, page_num, page_count)
                if patched is not None:
                    return patched
        # A band with no page fields is the same layout on every page. Keying
        # it by page_num/page_count minted one cached band per page (64k pages
        # = 64k copies of the same static header); keep one entry instead.
        key_page = 0 if supported is False else page_num
        key_count = 0 if supported is False else page_count
        key = (
            f"{band_id}|{width}|{origin_x}|"
            f"{key_page}|{key_count}|{1 if raw_mode else 0}|{valign_ref}|{compat_spacing}"
        )
        if self._touched_bands is not None:
            self._touched_bands.add(key)
        hit = self._band_layout_cache.get(key)
        if hit is not None:
            return hit
        res = _layout_band(
            blocks, width, origin_x, page_num, page_count, band_cache, raw_mode,
            valign_ref, compat_spacing,
        )
        self._band_layout_cache[key] = res
        return res

    def _remember_sections(self, sections: tuple[ResolvedSection, ...]) -> None:
        """Hand the pass's resolved section list to the next pass's hint."""
        self.last_sections = sections

    # -- LayoutEngine -------------------------------------------------------

    def layout(
        self,
        doc: Document,
        dirty_block_ids: Sequence[str] | None = None,
        options: LayoutOptions | None = None,
        dirty_block_indices: Sequence[int] | None = None,
        sections: Sequence[ResolvedSection] | None = None,
    ) -> LayoutTree:
        """
        ``dirty_block_ids``/``dirty_block_indices`` are adoption hints: when they
        describe same-length in-place paragraph swaps the pass re-measures just
        those blocks and reflows from the first one, instead of sweeping every
        block for its key/identity. Unknown hints fall back to the
        full scan; cache correctness still comes from revision + width keys.

        ``sections`` is a caller-validated section list for ``doc`` (see
        :meth:`layout_progressive`); omit it to have the pass resolve its own.
        """
        # Drive the shared pass straight through. With slice_s=0 no budget is
        # armed, so the generator never suspends and this is one uninterrupted
        # frame - the same behaviour as the original synchronous implementation.
        for item in self.layout_progressive(
            doc,
            slice_s=0.0,
            options=options,
            dirty_block_ids=dirty_block_ids,
            dirty_block_indices=dirty_block_indices,
            sections=sections,
        ):
            if item is not None:
                return item
        raise AssertionError("layout pass produced no tree")

    def layout_progressive(
        self,
        doc: Document,
        slice_s: float = 0.02,
        options: LayoutOptions | None = None,
        dirty_block_ids: Sequence[str] | None = None,
        dirty_block_indices: Sequence[int] | None = None,
        sections: Sequence[ResolvedSection] | None = None,
    ) -> Generator[LayoutTree | None]:
        """
        Generator behind :meth:`layout`: same prologue, same pass, same cache
        pruning, but it yields ``None`` whenever the slice budget expires so an
        event loop can repaint between slices. See the Protocol docstring for
        the re-entrancy contract.

        ``sections`` short-circuits the O(blocks) section scan when the caller
        can prove the document's section boundaries did not move (the editor's
        section cache does: equal length, same ``doc.section``, and no dirty
        block whose paragraph break changed). The resolved list is exposed as
        :attr:`last_sections` for that cache.
        """
        global _active_default_tab_stop_px
        if self._pass_running:
            raise RuntimeError(
                "a layout pass is already in flight: close() the suspended "
                "layout_progressive() generator before starting another one"
            )
        self._pass_running = True
        # This pass resolves its own section list (or takes the caller's hint);
        # clear the record so a consumer can tell "this pass" from a previous
        # one until the prologue reaches the resolve step.
        self.last_sections = None
        # Generation-2 collections measured 0.7-1.2s each on a large document and always
        # landed inside a single slice (every multi-hundred-ms slice overlapped a gen2;
        # disabling gc dropped the floor from ~1s to 256ms). One collect(2) on this heap costs
        # ~1.05s of LIVE-GRAPH TRAVERSAL (measured: 1057ms with ZERO garbage to free), so the
        # payment cannot be made cheaper - only placed deterministically. Strategy for a
        # sliced pass:
        # * prologue: freeze + collect(2) + unfreeze (measured 401ms for a
        # plain collect(2) on schema sample, but only ~1ms frozen: freezing moves the whole
        saved_thresholds: tuple[int, int, int] | None = None
        # Periodic gen1 payments keep the deferred population small: measured
        # on schema sample, letting the whole pass accumulate makes the final
        # collect(1) cost ~1000ms (Qt event-loop churn joins the pass garbage),
        # while a collect(1) every ~8s only traverses 8s worth (~120ms, below
        # the ~230ms slice floor). Cap: every explicit collect(1) increments
        # the gen2 counter by one, so at most 5 periodic + 1 final keep it <=6;
        # after restore a gen2 then needs 6 natural gen1 runs (>=120k tracked
        # allocations) - far beyond the install refreshes (measured zero gen2
        # events there), while normal editing still reaches it at cadence.
        gc1_left = 0
        next_gc1 = 0.0
        if slice_s > 0:
            g0, g1, g2 = gc.get_threshold()
            if self.gc_defer_payment is None:
                gc.freeze()
                try:
                    gc.collect(2)
                finally:
                    gc.unfreeze()
                saved_thresholds = (g0, g1, g2)
                # Windows C long is 32-bit: sys.maxsize overflows set_threshold().
                gc.set_threshold(g0, 2**31 - 1, 2**31 - 1)
            elif g2 != 2**31 - 1:
                # app-owned gc policy: skip the freeze walk. It moves
                # the WHOLE heap and scales with the live object count, and it
                # ran inside the keystroke that starts a pass (measured
                # 621-1186ms first slice at 100k blocks, 58ms on schema sample). The
                # freeze existed only to make this prologue's own collect(2)
                # cheap; with the payment deferred to app idle it is dead
                # weight. Suppress only when an earlier pass's payment is not
                # already pending - in that case the thresholds are already
                # frozen off and the app holds the ORIGINAL tuple (first-wins),
                # so this pass must neither re-save the suppressed pair nor
                # restore it later (saved_thresholds stays None -> finally
                # does nothing).
                saved_thresholds = (g0, g1, g2)
                gc.set_threshold(g0, 2**31 - 1, 2**31 - 1)
            gc1_left = 5
            next_gc1 = perf_counter() + 8.0
        outcome = "closed"
        try:
            diag.begin_pass(
                doc, kind="progressive" if slice_s > 0 else "sync"
            )
            # Assert this engine's font registry for the whole layout pass so
            # cloneFamilyFor/metricsFor resolve against the right custom fonts.
            if self._font_registry is not None:
                set_active_font_registry(self._font_registry)
            # Same await-free re-assert for this engine's script-fallback config:
            # script_split_runs reads both fallbacks during this pass.
            set_active_cjk_fallback(self._cjk_fallback)
            set_active_arabic_fallback(self._arabic_fallback)
            set_active_hangul_fallback(self._hangul_fallback)
            set_active_hebrew_fallback(self._hebrew_fallback)
            apply_cjk_locale(self._cjk_locale)
            # Honor the document's w:defaultTabStop (settings.xml) for this pass;
            # a '\t' past the last explicit stop advances by this interval (OOXML).
            dts = doc.default_tab_stop_px
            _active_default_tab_stop_px = (
                dts if dts is not None and dts > 0 else DEFAULT_TAB_STOP_PX
            )
            # Automatic hyphenation (w:autoHyphenation) is a document-wide switch
            # that changes what every paragraph measures, so it is pass state like
            # the tab interval and the HTML-spacing flag above.
            auto_hyphenation = doc.auto_hyphenation is True
            do_not_hyphenate_caps = doc.do_not_hyphenate_caps is True
            hyphenation_zone_px = doc.hyphenation_zone_px
            consecutive_hyphen_limit = doc.consecutive_hyphen_limit
            hyphenation_state = (
                auto_hyphenation,
                do_not_hyphenate_caps,
                hyphenation_zone_px,
                consecutive_hyphen_limit,
            )
            set_active_auto_hyphenation(
                auto_hyphenation,
                do_not_hyphenate_caps=do_not_hyphenate_caps,
                hyphenation_zone_px=hyphenation_zone_px,
                consecutive_hyphen_limit=consecutive_hyphen_limit,
            )
            registry = active_font_registry()
            measure_fingerprint = (
                measure_context_generation(),
                registry,
                registry.font_state,
                _block_type_registry_generation(),
            )
            page_fields = frozenset(
                fid for fid, definition in (doc.fields or {}).items()
                if definition.kind == "builtin"
                and definition.spec is not None
                and definition.spec.type in ("PAGE", "NUMPAGES")
            )
            if (
                (self._last_tab_stop_px is not None
                 and self._last_tab_stop_px != _active_default_tab_stop_px)
                or (self._last_page_fields is not None
                    and self._last_page_fields != page_fields)
                or (self._last_compat_spacing is not None
                    and self._last_compat_spacing
                    != (doc.compat_do_not_use_html_paragraph_auto_spacing is True))
                or (
                    self._last_wp_justification is not None
                    and self._last_wp_justification != _has_wp_justification(doc)
                )
                or (
                    self._last_auto_hyphenation is not None
                    and self._last_auto_hyphenation != hyphenation_state
                )
                or (
                    self._last_measure_fingerprint is not None
                    and self._last_measure_fingerprint != measure_fingerprint
                )
            ):
                # Tab-dependent geometry and page-field classifications can
                # survive in tables and adopted pages even with unchanged blocks.
                self.reset()
            self._last_tab_stop_px = _active_default_tab_stop_px
            self._last_page_fields = page_fields
            self._last_compat_spacing = doc.compat_do_not_use_html_paragraph_auto_spacing is True
            self._last_wp_justification = _has_wp_justification(doc)
            self._last_auto_hyphenation = hyphenation_state
            self._last_measure_fingerprint = measure_fingerprint
            raw_band = options.raw_band if options is not None else None
            # A cold pass starts with every per-block cache empty, so there is
            # nothing to prune and tracking every visited block just builds a
            # throwaway set as large as the document. Only pay for membership
            # pruning when a prior pass left cached entries behind.
            has_cached_work = bool(
                self._lines_cache
                or self._table_cache
                or self._table_list_context
                or len(self._prep)
            )
            self._touched = set() if raw_band is None and has_cached_work else None
            self._touched_bands = set() if raw_band is None else None
            # a hinted in-place edit touches ONE block; building the
            # touched-id list and pruning the whole cache afterwards is an O(N)
            # sweep per keystroke (measured ~1s at 29k pages). The hint path
            # cannot add or remove blocks, and every cached key carries the
            # block revision, so keeping the caches for this pass is safe and
            # removes the sweep. Structural batches carry no hints, so their
            # membership prune (the re-mint correctness contract) still runs.
            if dirty_block_ids and dirty_block_indices:
                self._touched = None
            # slice_s <= 0 arms no budget at all: the pass runs unbroken.
            budget = LayoutSlice(slice_s) if slice_s > 0.0 else None
            if budget is not None and dirty_block_ids and dirty_block_indices:
                # a hinted in-place edit keeps every page, but the
                # new pass published pages_built=0 until flow adopted its
                # prefix, so the footer fell to "0%" and then jumped to the
                # adopted count. Seed it from the prior complete tree; flow
                # overwrites the counter at its first slice. Structural passes
                # may legitimately shrink the tree, so they keep the honest
                # measuring label instead of a count that can count down.
                prior = self._flow_cache.artifacts
                if prior is not None:
                    budget.pages_built = len(prior.frozen)
            self._active_slice = budget
            saved_lines_limit = self._lines_cache_limit
            if len(doc.blocks) > _LINES_CACHE_DROP_BLOCKS:
                # Bound the dead-weight id cache for the whole pass, not only
                # at its end: on the interleaved cold walk the measure cache
                # stays live until the final batch, which is exactly the peak.
                self._lines_cache_limit = _LINES_CACHE_HUGE_MAX
            try:
                def make_stream() -> Iterator[LayoutTree | None]:
                    return _layout_document(
                        doc,
                        self._get_lines,
                        self._get_prepared,
                        raw_band,
                        self._get_measured_table,
                        self._get_band_layout,
                        self._set_markers,
                        budget,
                        flow_cache=self._flow_cache,
                        touch=(
                            self._touched.update if self._touched is not None else None
                        ),
                        dirty_block_ids=dirty_block_ids,
                        dirty_block_indices=dirty_block_indices,
                        sections_hint=sections,
                        on_sections=self._remember_sections,
                        on_measure_complete=(
                            (lambda: self._drop_measurement_caches(len(doc.blocks)))
                            if slice_s > 0
                            else None
                        ),
                    )

                def retry_changed_total() -> Iterator[LayoutTree | None]:
                    try:
                        yield from make_stream()
                    except _NumPagesReflow:
                        # Both slots can contain resolved tokens for an old
                        # total; neither is safe for the retry.
                        self._flow_cache.artifacts = None
                        self._flow_cache.prev = None
                        yield from make_stream()

                stream = retry_changed_total()
                for item in stream:
                    if item is None:
                        if gc1_left and perf_counter() >= next_gc1:
                            # with the app-owned deferred payment the
                            # idle hook already pays collect(1)+collect(2), so a
                            # periodic collect here only re-introduces a stall
                            # inside the tick chain - measured 569ms at 64k
                            # pages, landing in the middle of a keystroke's
                            # background reflow. Keep the schedule (the final
                            # payment still happens at idle) but skip the walk
                            # while the app owns the debt.
                            if self.gc_defer_payment is None:
                                gc.collect(1)
                            gc1_left -= 1
                            next_gc1 = perf_counter() + 8.0
                        yield None
                        # Another engine may have run during the event-loop
                        # turn. Restore this pass's process-global settings
                        # before advancing the suspended layout generator.
                        if (
                            measure_context_generation() != measure_fingerprint[0]
                            or registry.font_state != measure_fingerprint[2]
                            or _block_type_registry_generation()
                            != measure_fingerprint[3]
                        ):
                            raise RuntimeError(
                                "measurement inputs changed during a layout pass; "
                                "start a new pass"
                            )
                        set_active_font_registry(registry)
                        set_active_cjk_fallback(self._cjk_fallback)
                        set_active_arabic_fallback(self._arabic_fallback)
                        set_active_hangul_fallback(self._hangul_fallback)
                        set_active_hebrew_fallback(self._hebrew_fallback)
                        apply_cjk_locale(self._cjk_locale)
                        _active_default_tab_stop_px = (
                            dts if dts is not None and dts > 0 else DEFAULT_TAB_STOP_PX
                        )
                        set_active_auto_hyphenation(
                            auto_hyphenation,
                            do_not_hyphenate_caps=do_not_hyphenate_caps,
                            hyphenation_zone_px=hyphenation_zone_px,
                            consecutive_hyphen_limit=consecutive_hyphen_limit,
                        )
                        if budget is not None:
                            budget.arm()
                        continue
                    # The finished tree: prune the caches to what this pass
                    # touched, then hand it back (order matches the original).
                    # Membership pruning is a CORRECTNESS contract, not just
                    # memory reclamation: a block absent for one full pass has
                    # its cache entry dropped, so a same-id/same-revision block
                    # that reappears later (a re-mint with different content)
                    # re-measures instead of hitting a stale entry. An earlier
                    # epoch-retention variant (keep entries for two passes)
                    # made delete-all->undo a cache hit but silently broke this
                    # - a re-minted table is indistinguishable from a restored
                    # one by (id, revision, width) alone, so it served the
                    # stale tall measurement (test_prunes_a_removed_table...).
                    diag.phase("cache_prune", blocks=len(doc.blocks))
                    touched = self._touched
                    if touched is not None:
                        for key in [k for k in self._lines_cache if k not in touched]:
                            del self._lines_cache[key]
                        for key in [k for k in self._table_cache if k not in touched]:
                            del self._table_cache[key]
                            self._table_list_context.pop(key, None)
                        self._prep.retain_only(touched)
                    touched_bands = self._touched_bands
                    if touched_bands is not None:
                        for key in [k for k in self._band_layout_cache if k not in touched_bands]:
                            del self._band_layout_cache[key]
                        for tkey in [
                            k
                            for k in self._band_token_templates
                            if f"tpl|{k}" not in touched_bands
                        ]:
                            del self._band_token_templates[tkey]
                    # the per-id line cache is a speed aid, not a
                    # second source of truth. On a 64k-page document it held
                    # 655k entries / 128MB after the pass even though the
                    # frozen pages and flow artifacts already own every
                    # LineBox. Drop it once the pass is complete; the next
                    # edit re-breaks its own paragraph on the miss, while a
                    # structural pass re-measures anyway.
                    if len(doc.blocks) > _LINES_CACHE_DROP_BLOCKS:
                        self._lines_cache.clear()
                    outcome = "complete"
                    yield item
            finally:
                self._touched = None
                self._touched_bands = None
        except GeneratorExit:
            # A consumer that takes the final tree and closes the generator
            # (or a superseding pass cancels a live one) is not a failure.
            raise
        except BaseException as exc:
            outcome = f"error:{type(exc).__name__}"
            diag.exception("layout_pass", exc)
            raise
        finally:
            if saved_thresholds is not None:
                if self.gc_defer_payment is not None:
                    # hand the payment to the app as idle debt. The
                    # cancel path (a keystroke superseding a live pass) and the
                    # completion turn would pay collect(1)+collect(2) here
                    # inline - measured 3344ms and 2853-4390ms at 100k blocks,
                    # ~1061ms already on schema sample - which is exactly the per-key
                    # freeze the user reports. Thresholds REMAIN SUPPRESSED
                    # until the app collects at idle: gen0 still frees churn,
                    # gen1/gen2 cannot fire mid-typing, and the next pass sees
                    # the suppressed pair and skips re-saving it (first-wins).
                    self.gc_defer_payment(saved_thresholds)
                else:
                    # Pay the gen1 population accumulated while gen1 was
                    # suppressed, then restore: with fresh gen0/gen1/gen2
                    # counters nothing fires at the moment the thresholds come
                    # back, and the gen2 counter is zeroed so the first edit
                    # stretch starts clear.
                    gc.collect(1)
                    gc.collect(2)
                    gc.set_threshold(*saved_thresholds)
            self._lines_cache_limit = saved_lines_limit
            self._pass_running = False
            self._active_slice = None
            diag.end_pass(outcome)

    @property
    def load_progress(self) -> tuple[int, int, int] | None:
        """``(measured_blocks, total_blocks, pages)`` of an in-flight
        :meth:`layout_progressive` pass, else ``None``.

        The slice budget is the single write channel (measure/flow yield sites
        update it at slice boundaries), so reading this costs one attribute
        lookup and never touches the suspended frame.
        """
        state = self._active_slice
        if state is None:
            return None
        return (state.measure_done, state.measure_total, state.pages_built)

    @property
    def pending_tree(self) -> LayoutTree | None:
        """Partial :class:`LayoutTree` the in-flight interleave has published so
        far (virtual pagination), else ``None``.

        The interleave driver writes ``budget.tree`` at each slice boundary as
        measure and flow advance together; the shell reads this to paint the
        growing page areas without waiting for the finished tree. Reading it
        costs one attribute lookup on the active slice's stored reference.
        """
        state = self._active_slice
        return state.tree if state is not None else None

    def evict(self, block_id: str) -> None:
        self._prep.evict(block_id)
        self._lines_cache.pop(block_id, None)
        self._table_cache.pop(block_id, None)
        self._table_list_context.pop(block_id, None)
        self._markers.pop(block_id, None)

    def drop_flow_cache(self) -> None:
        """Drop flow-adoption artifacts but keep the measure caches.

        a seed-prefix layout describes a truncated document. Its
        artifacts must not be adopted by the full pass (that would skip the
        cold interleave), while its line/prep/table caches are valid for the
        shared blocks and stay.
        """
        self._flow_cache.artifacts = None

    def reset(self) -> None:
        """
        Drop ALL cached layout - call when swapping in a wholly different
        document: the importer re-mints block ids from i0 at revision 0, so
        without a reset the new document's paragraphs hit the previous
        document's cached lines (same id+revision+width) and the two documents
        render merged.
        """
        self._prep.clear()
        self._lines_cache.clear()
        self._lines_by_content.clear()
        self._table_cache.clear()
        self._table_list_context.clear()
        self._band_layout_cache.clear()
        self._band_supported.clear()
        self._band_array_ids.clear()
        self._band_volatile.clear()
        self._band_token_templates.clear()
        self._markers.clear()
        self._flow_cache.artifacts = None
        self._flow_cache.prev = None
        self.last_sections = None
        # Process-global layout memos can pin blocks from the outgoing model.
        _AUTOFIT_MEMO.clear()
        _toc_width_cache.clear()
        self._last_page_fields = None
        self._last_compat_spacing = None
        self._last_wp_justification = None
        self._last_auto_hyphenation = None
        self._last_measure_fingerprint = None
        self._last_tab_stop_px = None


def create_layout_engine(
    font_registry: CustomFontRegistry | None = None,
    opts: LayoutEngineOptions | None = None,
) -> LayoutEngine:
    """
    @param font_registry custom-font registry to make active for this engine's
    layout passes (editor mount / export job). Omit to leave the active
    registry untouched (tests + recalc paths that use the process-default
    global).
    @param opts per-engine CJK fallback + locale (defaults: no fallback,
    neutral).
    """
    return _EngineImpl(font_registry, opts)



