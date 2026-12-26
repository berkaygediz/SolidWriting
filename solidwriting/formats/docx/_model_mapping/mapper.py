# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Map IR blocks and stories onto model blocks with the stateful DOCX Mapper."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from solidwriting.formats.docx._model_mapping.block_mapping import _BlocksMixin
from solidwriting.formats.docx._model_mapping.converters import (
    RefPgSize,
    RefSectionOwn,
    TocFieldRef,
    _BookmarkStart,
)
from solidwriting.formats.docx._model_mapping.core_mapping import _CoreMixin
from solidwriting.formats.docx._model_mapping.defaults import (
    WORD_UNSPECIFIED_SIZE_PX,
)
from solidwriting.formats.docx._model_mapping.mapper_helpers import (
    _last_paragraph_of,  # noqa: F401 - re-exported for direct imports
    _map_shape_fill,  # noqa: F401 - re-exported for direct imports
)
from solidwriting.formats.docx._model_mapping.paragraph_mapping import _ParagraphsMixin
from solidwriting.formats.docx._model_mapping.run_mapping import _RunsMixin
from solidwriting.formats.docx._model_mapping.shape_mapping import _ShapesMixin
from solidwriting.formats.docx._model_mapping.style_mapping import (
    map_char_style,
    map_para_style,
)
from solidwriting.formats.docx._model_mapping.table_mapping import _TablesMixin
from solidwriting.formats.docx.numbering import EMPTY_NUMBERING, NumberingData
from solidwriting.formats.docx.styles import (
    ResolvedTableStyle,
    StyleResolver,
    StylesData,
)
from solidwriting.formats.docx.types import (
    IRParaProps,
    IRRunProps,
    IRSdtProps,
    RevisionMarker,
    WarningSink,
)
from solidwriting.model.document import (
    CharStyle,
    ParaStyle,
    SectionPatch,
)
from solidwriting.model.lists import ListDefinition
from solidwriting.model.note_numbering import (
    KNOWN_NUM_FORMATS,
    NoteNumberFormat,
)
from solidwriting.model.position import DocPosition
from solidwriting.model.table_styles import TableStyle

# ---------------------------------------------------------------------------
# The mapper


class Mapper(
    _CoreMixin,
    _BlocksMixin,
    _ParagraphsMixin,
    _ShapesMixin,
    _RunsMixin,
    _TablesMixin,
):
    """
    One mapper walks every story of one document (body, header/footer bands,
    footnote/endnote bodies, shape text boxes) so ids, list definitions,
    bookmark ranges and note numbering stay consistent across them.
    """

    __slots__ = (
        "_base_char_cache",
        "_bookmark_ends",
        "_bookmark_starts",
        "_comment_ends",
        "_comment_starts",
        "_document_char",
        "_document_para",
        "_endnote_num",
        "_endnote_numbering",
        "_endnote_order",
        "_effective_cache",
        "_extra_char_cache",
        "_footnote_num",
        "_footnote_numbering",
        "_footnote_order",
        "_mid_section_bands",
        "_heading_cache",
        "_mark_char_cache",
        "_model_table_styles",
        "_next_n",
        "_numbering",
        "_para_style_cache",
        "_ref_pg_size",
        "_ref_section_own",
        "_revision_ends",
        "_revision_meta",
        "_revision_starts",
        "_resolver",
        "_sdts",
        "_style_data",
        "_table_style",
        "_toc_anchor",
        "_unsized_size_px",
        "_used_lists",
        "_warnings",
    )

    def __init__(
        self,
        warnings: WarningSink,
        resolver: StyleResolver,
        sdts: dict[str, IRSdtProps],
        numbering: NumberingData,
        table_style: Callable[[str], ResolvedTableStyle],
        ref_pg_size: RefPgSize | None,
        ref_section_own: RefSectionOwn | None,
        has_style_definitions: bool = False,
        table_styles: dict[str, TableStyle] | None = None,
        style_data: StylesData | None = None,
        note_numbering: tuple[NoteNumberFormat, NoteNumberFormat] | None = None,
    ) -> None:
        self._warnings = warnings
        # Document-global note numbering (footnotes, endnotes): the first
        # declaring section wins. The raw token of an unknown numFmt is kept
        # so the import can warn once; the marker glyph falls back to decimal.
        self._footnote_numbering, self._endnote_numbering = (
            note_numbering
            if note_numbering is not None
            else (NoteNumberFormat(), NoteNumberFormat())
        )
        for _kind, _cfg in (
            ("footnote", self._footnote_numbering),
            ("endnote", self._endnote_numbering),
        ):
            _raw = _cfg.num_fmt
            if _raw is not None and _raw not in KNOWN_NUM_FORMATS:
                self._warnings.add(
                    "notes-numfmt-unknown",
                    f'The imported {_kind} number format "{_raw}" is not one'
                    f" solidwriting models; the {_kind}s use decimal numbering.",
                )
        self._resolver = resolver
        self._sdts = sdts
        self._numbering = numbering
        self._table_style = table_style
        # Model table styles (Document.table_styles) - table cells borrow
        # conditional shading (firstRow / band cells) from their style while
        # mapping; None for callers that map without a stylesheet.
        self._model_table_styles = table_styles
        # The raw stylesheet (w:tblStylePr borders keep an explicit
        # w:val="nil" cancel, which the model CellBorders view drops) - the
        # conditional border cascade merges from these IR defs.
        self._style_data = style_data
        self._ref_pg_size = ref_pg_size
        self._ref_section_own = ref_section_own
        # Size a run with no resolvable w:sz takes, when the document carries
        # style definitions at all (OOXML: 10pt). None keeps DEFAULT_CHAR's
        # 12pt, which is what OOXML renders when the file defines no styles.
        self._unsized_size_px: float | None = (
            WORD_UNSPECIFIED_SIZE_PX if has_style_definitions else None
        )
        # Memo for the common run style: resolved props -> concrete CharStyle.
        # resolver.run returns the SAME object for identical inputs (96.9% hit),
        # so keying on object identity (id + strong ref held by the tuple) is
        # safe from id-reuse and costs a dict lookup instead of dict-copy +
        # ~30 conditional writes + CharStyle(**kwargs) per run.
        self._base_char_cache: dict[int, tuple[IRRunProps, CharStyle]] = {}
        # Memo for the paragraph's mapped ParaStyle + list level indent, keyed
        # on (in_cell, id(raw IRParaProps)) so a hit skips the resolver call
        # entirely - its deep value hash measured own 3.8µs/call (own 0.073s
        # on schema sample) - as well as the dict-copy + apply_para_props +
        # ParaStyle(**kwargs) build. schema sample repeats just 881 distinct input
        # objects across 19,330 paragraphs (95.4% id-repeat). Tuple = (input
        # strong ref keeping the id unique, style, indent); the shared
        # instances are cloned at every cross-paragraph mutation site.
        self._para_style_cache: dict[
            tuple[bool, str | None, int], tuple[IRParaProps, ParaStyle, float]
        ] = {}
        # Memo for the paragraph-mark CharStyle, keyed exactly like the
        # resolver's own cache ((style_id, direct) BY VALUE): schema sample repeats the
        # same paragraph-mark formatting for almost every paragraph (only 42
        # distinct resolved props across 19,330 calls), so the hit path skips
        # the IRRunProps() default construction, the resolver round-trip and a
        # full map_char_style CharStyle build. Keys hold the strong refs; the
        # CharStyle is frozen, so the shared instance is read-only.
        self._mark_char_cache: dict[
            tuple[str | None, IRRunProps | None], CharStyle
        ] = {}
        # Memo for resolver.run: skip the resolver's deep value-hash + dict
        # probe entirely. The decode memos (props.py) hand out SHARED
        # IRRunProps instances, so schema sample's 81,853 calls hit only 6,079
        # distinct (style_id, id(direct)) pairs (92.6% id-repeat). The tuple
        # holds the strong ref on `direct` (keeps its id unique); the hit
        # path re-checks identity; values are (direct, effective).
        self._effective_cache: dict[
            tuple[str | None, int], tuple[IRRunProps, IRRunProps]
        ] = {}
        # Memo for the slow half of _map_run (runs carrying per-run extras:
        # links, footnotes, sdt, fields, rStyle). Part3 repeats the same
        # extras over ~36k slow calls, so a hit skips dict-copy + ~30
        # conditional writes + CharStyle(**kwargs). Key carries id(eff) (the
        # tuple holds the strong ref) plus every extra that shapes the style;
        # values are (eff, style) so the hit path re-checks identity.
        self._extra_char_cache: dict[
            tuple[int, tuple[str, ...] | None, str | None, str | None, bool],
            tuple[IRRunProps, CharStyle],
        ] = {}
        # Memo for the heading-label check: schema sample calls resolver.is_heading
        # 18,540 times with only 34 distinct style ids (99.8% repeat), and each
        # call walks the style chain + runs regex label checks (measured ~50ms
        # real on schema sample) - one dict lookup skips it. Stylesheet state is static
        # after load, so the bool is a pure function of the id (bounded by the
        # styledesign's style count - no cap needed).
        self._heading_cache: dict[str | None, bool] = {}
        # Import-distinct id prefix: commands mint `n…`, sample documents `b…`.
        self._next_n = 0
        # Bookmark markers resolved to model positions, keyed by w:id; paired into
        # ranges in bookmarks(). Start carries the name; end may live in a later block.
        self._bookmark_starts: dict[str, _BookmarkStart] = {}
        self._bookmark_ends: dict[str, DocPosition] = {}
        # Comment range markers resolved the very same way, keyed by the OOXML
        # w:id; paired in comment_ranges(). An end may live in a later block.
        self._comment_starts: dict[str, DocPosition] = {}
        self._comment_ends: dict[str, DocPosition] = {}
        # Tracked changes: the start (or the single point marker a deletion
        # produces) carries author/date/text, paired into RevisionDef records
        # in revisions(). An end may live in a later block.
        self._revision_meta: dict[str, RevisionMarker] = {}
        self._revision_starts: dict[str, DocPosition] = {}
        self._revision_ends: dict[str, DocPosition] = {}
        # Footnote/endnote markers numbered sequentially in document order
        # (docx id → marker text), matching the editor's renumber convention;
        # the glyph comes from the document's effective w:footnotePr/w:endnotePr.
        self._footnote_num: dict[str, str] = {}
        self._footnote_order: list[str] = []
        self._mid_section_bands: list[tuple[SectionPatch, Any, Any, bool]] = []
        self._endnote_num: dict[str, str] = {}
        self._endnote_order: list[str] = []
        # Model list definitions, built lazily as numIds are referenced during the
        # body walk; lists() then realizes any remaining DEFINED-but-unused ones so
        # authored list styles survive a round-trip before being applied.
        self._used_lists: dict[str, ListDefinition] = {}
        # The first TOC field's anchor (block id + instruction), captured as blocks
        # are mapped (a paragraph may split into several blocks).
        self._toc_anchor: TocFieldRef | None = None
        # What a run with no formatting at all resolves to in THIS document
        # (docDefaults + default paragraph style) - empty paragraphs and padded
        # table cells must carry the document's defaults, not the editor's.
        # Their font height still occupies a line box, so the size matters.
        self._document_char = map_char_style(
            resolver.run(None, IRRunProps()), unsized_size_px=self._unsized_size_px
        )
        self._document_para = map_para_style(resolver.para(IRParaProps()))


def create_mapper(
    warnings: WarningSink,
    resolver: StyleResolver,
    sdts: dict[str, IRSdtProps] | None = None,
    numbering: NumberingData | None = None,
    table_style: Callable[[str], ResolvedTableStyle] | None = None,
    ref_pg_size: RefPgSize | None = None,
    ref_section_own: RefSectionOwn | None = None,
    has_style_definitions: bool = False,
    table_styles: dict[str, TableStyle] | None = None,
    style_data: StylesData | None = None,
    note_numbering: tuple[NoteNumberFormat, NoteNumberFormat] | None = None,
) -> Mapper:
    """``ref_pg_size`` is the document (body) section's page size in twips - section breaks that
    match it are geometry-preserving and flow rather than forcing a page. ``ref_section_own``
    is the body section's non-inheriting OWN properties (line numbering, page-number restart);
    the body sectPr describes the LAST section, so it's the "following section" for the final
    in-paragraph break - would stop those properties bleeding backward across a dropped break.
    ``has_style_definitions`` reports whether the document actually defines any styles; it
    selects OOXML's 10pt size for runs that resolve no w:sz (documented on
    ``WORD_UNSPECIFIED_SIZE_PX``) over the bare-document 12pt. ``table_styles`` is the
    """
    return Mapper(
        warnings=warnings,
        resolver=resolver,
        sdts={} if sdts is None else sdts,
        numbering=EMPTY_NUMBERING if numbering is None else numbering,
        table_style=(lambda _sid: ResolvedTableStyle()) if table_style is None else table_style,
        ref_pg_size=ref_pg_size,
        ref_section_own=ref_section_own,
        has_style_definitions=has_style_definitions,
        table_styles=table_styles,
        style_data=style_data,
        note_numbering=note_numbering,
    )
