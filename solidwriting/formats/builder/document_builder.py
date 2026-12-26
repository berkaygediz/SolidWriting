# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Build a document from shared block content and document-level settings."""

from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Literal, cast

from solidwriting.formats.builder.block_factory import BuilderContext, BuilderWarning
from solidwriting.formats.builder.story_builder import StoryBuilder
from solidwriting.formats.builder.table_styles import TableStylePreset
from solidwriting.formats.builder.template import prepare_template
from solidwriting.formats.builder.units import PAGE_SIZES, PageSize, PageSizeName
from solidwriting.model.document import (
    Block,
    ColumnsSpec,
    Document,
    LineNumbering,
    PageMargins,
    Paragraph,
    SectionBreak,
    SectionBreakType,
    SectionPatch,
    SectionProps,
)
from solidwriting.model.lists import (
    ListDefinition,
    ListLevel,
    ListNumberFormat,
    bullet_list_definition,
    multilevel_list_definition,
    number_list_definition,
)
from solidwriting.model.missing import MISSING, MissingType
from solidwriting.model.sections import band_attr
from solidwriting.model.stylesheet import NamedStyle, default_stylesheet, style_by_id
from solidwriting.model.table_styles import TableStyle
from solidwriting.model.toc import (
    LevelRange,
    TocOptions,
    TocSwitches,
    build_toc_instruction,
    generate_toc_into_doc,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from solidwriting.model.document import BandContainer
    from solidwriting.model.stylesheet import Stylesheet

__all__ = [
    "BandOptions",
    "Columns",
    "CreateOptions",
    "DocumentBuilder",
    "ListDefinitionSpec",
    "Margins",
    "PageSetup",
    "SectionBreakOptions",
    "TemplateOptions",
]

DEFAULT_MARGIN = 96

DEFAULT_COLUMN_GAP = 48

_BAND_ATTRS: tuple[str, ...] = (
    "header",
    "footer",
    "header_first",
    "footer_first",
    "header_even",
    "footer_even",
)


def _resolve_page_size(size: PageSizeName | PageSize) -> PageSize:
    return PAGE_SIZES[size] if isinstance(size, str) else size


def _merge_margins(base: PageMargins, extra: Margins | None) -> PageMargins:
    if extra is None:
        return base
    return PageMargins(
        top=base.top if extra.top is None else extra.top,
        right=base.right if extra.right is None else extra.right,
        bottom=base.bottom if extra.bottom is None else extra.bottom,
        left=base.left if extra.left is None else extra.left,
    )


def _columns_spec(columns: Columns) -> ColumnsSpec:
    gap = columns.gap_px
    return ColumnsSpec(
        count=columns.count, gap_px=DEFAULT_COLUMN_GAP if gap is None else gap
    )


@dataclass(frozen=True, slots=True)
class Margins:

    top: float | None = None
    right: float | None = None
    bottom: float | None = None
    left: float | None = None


@dataclass(frozen=True, slots=True)
class Columns:

    count: int
    # Gap between columns, px; omitted = 48 (≈ OOXML's 0.5in).
    gap_px: float | None = None


@dataclass(frozen=True, slots=True)
class PageSetup:

    # Page size by table name or explicit geometry.
    page_size: PageSizeName | PageSize | None = None
    # Swaps width/height of the effective page size when needed.
    orientation: Literal["portrait", "landscape"] | None = None
    # Per-side margins, px; omitted sides keep their current value.
    margins: Margins | None = None
    # Newspaper columns (gap_px defaults to 48 ≈ OOXML's 0.5in).
    columns: Columns | None = None
    header_distance_px: float | None = None
    footer_distance_px: float | None = None
    page_number_start: int | None = None
    # Line numbering in the margin (w:lnNumType) for the document section.
    line_numbering: LineNumbering | None = None
    # How the final (body) section starts: "nextPage" (default) or even/odd parity.
    break_type: SectionBreakType | None = None


@dataclass(frozen=True, slots=True)
class CreateOptions:

    page_size: PageSizeName | PageSize | None = None
    margins: Margins | None = None
    # Start from a custom stylesheet (default: the editor's default gallery).
    stylesheet: Stylesheet | None = None
    # Deterministic id namespace (tests); default is a random per-builder seed.
    id_seed: str | None = None


@dataclass(frozen=True, slots=True)
class TemplateOptions:

    # Keep the template's body content and append after it (default: the body is
    # discarded - the template contributes styles, lists, page setup, bands).
    keep_body: bool = False
    id_seed: str | None = None


@dataclass(frozen=True, slots=True)
class BandOptions:

    # Which page band variant: default (all pages), first page, or even pages.
    variant: Literal["default", "first", "even"] | None = None


@dataclass(frozen=True, slots=True)
class SectionBreakOptions:
    """
    A ``nextPage`` section break's per-section overrides. Geometry resolves like
    :meth:`DocumentBuilder.page_setup`; band callbacks compile to the section's
    own header/footer stories.
    """

    page_size: PageSizeName | PageSize | None = None
    orientation: Literal["portrait", "landscape"] | None = None
    margins: Margins | None = None
    # Newspaper columns for the new section; MISSING = absent (inherit),
    columns: Columns | None | MissingType = MISSING
    page_number_start: int | None = None
    # How the new section begins: "nextPage" (default) or force its first page
    # onto an even/odd page number ("evenPage"/"oddPage", a blank filler page is
    # inserted when the running parity is wrong).
    break_type: SectionBreakType | None = None
    # Line numbering in the margin (w:lnNumType) for the new section.
    line_numbering: LineNumbering | None = None
    header: Callable[[StoryBuilder], None] | None = None
    footer: Callable[[StoryBuilder], None] | None = None
    header_first: Callable[[StoryBuilder], None] | None = None
    footer_first: Callable[[StoryBuilder], None] | None = None
    header_even: Callable[[StoryBuilder], None] | None = None
    footer_even: Callable[[StoryBuilder], None] | None = None


@dataclass(frozen=True, slots=True)
class ListDefinitionSpec:

    kind: Literal["bullet", "number", "multilevel"] | None = None
    # bullet form: the marker glyph.
    char: str | None = None
    # number form: the counter format + marker suffix (default ".").
    format: ListNumberFormat | None = None
    suffix: str | None = None
    # explicit-levels form: the raw abstractNum levels.
    levels: tuple[ListLevel, ...] | None = None


class DocumentBuilder(StoryBuilder):

    __slots__ = ("_toc_requested", "_toc_opts")

    @staticmethod
    def create(opts: CreateOptions | None = None) -> DocumentBuilder:
        options = opts if opts is not None else CreateOptions()
        size = _resolve_page_size(
            options.page_size if options.page_size is not None else "Letter"
        )
        margin_px = _merge_margins(
            PageMargins(
                top=DEFAULT_MARGIN,
                right=DEFAULT_MARGIN,
                bottom=DEFAULT_MARGIN,
                left=DEFAULT_MARGIN,
            ),
            options.margins,
        )
        doc = Document(
            section=SectionProps(
                page_width_px=size.page_width_px,
                page_height_px=size.page_height_px,
                margin_px=margin_px,
            ),
            blocks=(),
            stylesheet=(
                options.stylesheet
                if options.stylesheet is not None
                else default_stylesheet()
            ),
        )
        return DocumentBuilder(BuilderContext(doc, options.id_seed))

    @staticmethod
    def from_template(
        docx: bytes, opts: TemplateOptions | None = None
    ) -> DocumentBuilder:
        """
        Body content is discarded unless ``keep_body``. Import warnings surface on
        ``builder.warnings``.
        """
        options = opts if opts is not None else TemplateOptions()
        doc, warnings = prepare_template(docx, options.keep_body)
        builder = DocumentBuilder(BuilderContext(doc, options.id_seed))
        for w in warnings:
            builder.ctx.warn(w.code, w.message)
        return builder

    def __init__(self, ctx: BuilderContext) -> None:
        super().__init__(ctx, ctx.body)
        self._toc_requested = False
        self._toc_opts = TocOptions()

    # ---- warnings ----------------------------------------------------------

    @property
    def warnings(self) -> list[BuilderWarning]:
        return self.ctx.warnings

    # ---- header/footer bands ----------------------------------------------

    def header(
        self, build: Callable[[StoryBuilder], None], opts: BandOptions | None = None
    ) -> DocumentBuilder:
        return self._band("header", build, opts if opts is not None else BandOptions())

    def footer(
        self, build: Callable[[StoryBuilder], None], opts: BandOptions | None = None
    ) -> DocumentBuilder:
        return self._band("footer", build, opts if opts is not None else BandOptions())

    def _band(
        self,
        kind: Literal["header", "footer"],
        build: Callable[[StoryBuilder], None],
        opts: BandOptions,
    ) -> DocumentBuilder:
        variant = opts.variant if opts.variant is not None else "default"
        if variant == "default":
            container: BandContainer = kind
        else:
            container = cast(
                "BandContainer", f"{kind}{'First' if variant == 'first' else 'Even'}"
            )
        object.__setattr__(
            self._ctx.doc.section, band_attr(container), self._compile_band(build)
        )
        return self

    def _compile_band(self, build: Callable[[StoryBuilder], None]) -> tuple[Block, ...]:
        blocks: list[Block] = []
        build(StoryBuilder(self._ctx, blocks))
        if len(blocks) == 0:
            blocks.append(self._ctx.paragraph([]))
        return tuple(blocks)

    # ---- page setup --------------------------------------------------------

    def page_setup(self, setup: PageSetup) -> DocumentBuilder:
        section = self._ctx.doc.section
        if setup.page_size is not None:
            size = _resolve_page_size(setup.page_size)
            object.__setattr__(section, "page_width_px", size.page_width_px)
            object.__setattr__(section, "page_height_px", size.page_height_px)
        if setup.orientation is not None:
            landscape = setup.orientation == "landscape"
            w, h = section.page_width_px, section.page_height_px
            if landscape != (w > h):
                object.__setattr__(section, "page_width_px", h)
                object.__setattr__(section, "page_height_px", w)
        if setup.margins is not None:
            object.__setattr__(
                section, "margin_px", _merge_margins(section.margin_px, setup.margins)
            )
        if setup.columns is not None:
            object.__setattr__(section, "columns", _columns_spec(setup.columns))
        if setup.header_distance_px is not None:
            object.__setattr__(section, "header_distance_px", setup.header_distance_px)
        if setup.footer_distance_px is not None:
            object.__setattr__(section, "footer_distance_px", setup.footer_distance_px)
        if setup.page_number_start is not None:
            object.__setattr__(section, "page_number_start", setup.page_number_start)
        if setup.line_numbering is not None:
            object.__setattr__(section, "line_numbering", setup.line_numbering)
        if setup.break_type is not None:
            object.__setattr__(section, "break_type", setup.break_type)
        return self

    def default_tab_stop(self, px: float) -> DocumentBuilder:
        if px > 0:
            object.__setattr__(self._ctx.doc, "default_tab_stop_px", px)
        return self

    # ---- styles ------------------------------------------------------------

    def style(self, def_: NamedStyle) -> DocumentBuilder:
        """
        Register BEFORE applying it - ``with_style()`` resolves at call time, not
        at build().
        """
        sheet = self.ctx.stylesheet()
        styles = list(sheet.styles)
        for i, existing in enumerate(styles):
            if existing.id == def_.id:
                styles[i] = def_
                break
        else:
            styles.append(def_)
        object.__setattr__(sheet, "styles", tuple(styles))
        return self

    def default_style(self, id: str) -> DocumentBuilder:
        sheet = self.ctx.stylesheet()
        if style_by_id(sheet, id) is None:
            # Distinct code from lookupStyle's `style-missing:${id}` - warn() dedupes
            # by code, and these are different diagnostics (a missing DEFAULT vs a
            # missing applied style); sharing the code silently swallowed the second.
            self.ctx.warn(
                f"default-style-missing:{id}",
                f'.defaultStyle("{id}") - no such style in the stylesheet; '
                "default unchanged.",
            )
            return self
        object.__setattr__(sheet, "default_style_id", id)
        self.ctx.refresh_defaults()
        return self

    # ---- lists + table styles ----------------------------------------------

    def list_definition(self, id: str, spec: ListDefinitionSpec) -> DocumentBuilder:
        doc = self._ctx.doc
        lists = doc.lists
        if lists is None:
            lists = {}
            object.__setattr__(doc, "lists", lists)
        if spec.levels is not None:
            lists[id] = ListDefinition(id=id, levels=tuple(spec.levels))
        elif spec.kind == "bullet":
            lists[id] = bullet_list_definition(id, "" if spec.char is None else spec.char)
        elif spec.kind == "number":
            fmt = spec.format if spec.format is not None else "decimal"
            lists[id] = number_list_definition(
                id, fmt, "." if spec.suffix is None else spec.suffix
            )
        else:
            lists[id] = replace(multilevel_list_definition(), id=id)
        return self

    def table_style_preset(
        self, name: str, preset: TableStylePreset
    ) -> DocumentBuilder:
        self.ctx.table_styles[name] = preset
        return self

    def table_style(self, def_: TableStyle) -> DocumentBuilder:
        doc = self._ctx.doc
        styles = doc.table_styles
        if styles is None:
            styles = {}
            object.__setattr__(doc, "table_styles", styles)
        styles[def_.id] = def_
        return self

    # ---- table of contents --------------------------------------------------

    def table_of_contents(self, opts: TocOptions | None = None) -> DocumentBuilder:
        self._toc_requested = True
        self._toc_opts = opts if opts is not None else TocOptions()
        sw = TocSwitches(
            outline_range=LevelRange(
                1,
                self._toc_opts.max_level
                if self._toc_opts.max_level is not None
                else 3,
            ),
            use_outline_levels=True,
            hyperlinks=(
                self._toc_opts.hyperlink
                if self._toc_opts.hyperlink is not None
                else True
            ),
            hide_in_web=True,
        )
        doc = self._ctx.doc
        object.__setattr__(doc, "toc_instruction", build_toc_instruction(sw))
        anchor = self._ctx.paragraph([])
        self._push(anchor)
        object.__setattr__(doc, "toc_anchor_block_id", anchor.id)
        return self

    # ---- sections -----------------------------------------------------------

    def section_break(self, opts: SectionBreakOptions | None = None) -> DocumentBuilder:
        options = opts if opts is not None else SectionBreakOptions()
        patch = self._compile_section_patch(options)
        break_type: SectionBreakType = (
            options.break_type if options.break_type is not None else "nextPage"
        )
        section_break = SectionBreak(type=break_type, props=patch)
        # Direct append - a pending page
        # break stays pending and lands on the NEXT pushed block.
        blocks = self.blocks
        last = blocks[len(blocks) - 1] if len(blocks) > 0 else None
        if isinstance(last, Paragraph):
            object.__setattr__(last.style, "section_break", section_break)
        else:
            blocks.append(self._ctx.paragraph([], {"section_break": section_break}))
        return self

    def _compile_section_patch(self, opts: SectionBreakOptions) -> SectionPatch:
        kw: dict[str, Any] = {}
        section = self._ctx.doc.section
        if opts.page_size is not None or opts.orientation is not None:
            w = section.page_width_px
            h = section.page_height_px
            if opts.page_size is not None:
                s = _resolve_page_size(opts.page_size)
                w = s.page_width_px
                h = s.page_height_px
            if opts.orientation is not None and (opts.orientation == "landscape") != (
                w > h
            ):
                w, h = h, w
            kw["page_width_px"] = w
            kw["page_height_px"] = h
        if opts.margins is not None:
            kw["margin_px"] = _merge_margins(section.margin_px, opts.margins)
        if not isinstance(opts.columns, MissingType):
            kw["columns"] = None if opts.columns is None else _columns_spec(opts.columns)
        if opts.page_number_start is not None:
            kw["page_number_start"] = opts.page_number_start
        # Line numbering is non-inheriting in the engine, so a new section without
        # its own w:lnNumType would silently lose numbering the current section has.
        # Carry the document section's setting forward by default; an explicit
        # option wins.
        if opts.line_numbering is not None:
            kw["line_numbering"] = replace(opts.line_numbering)
        elif section.line_numbering is not None:
            kw["line_numbering"] = replace(section.line_numbering)
        for key in _BAND_ATTRS:
            cb = getattr(opts, key)
            if cb is not None:
                kw[key] = self._compile_band(cb)
        return SectionPatch(**kw)

    # ---- build --------------------------------------------------------------

    def build(self) -> Document:
        self._flush_pending_page_break()
        self._ctx.sync()
        doc = copy.deepcopy(self._ctx.doc)
        # Resolve a requested TOC against the FINAL set of headings (splices entries
        # at the anchor + replaces it). Runs on the clone, so the live doc keeps the
        # anchor and a second build() regenerates cleanly (idempotent).
        if self._toc_requested and doc.toc_anchor_block_id is not None:
            doc = generate_toc_into_doc(doc, self._toc_opts).doc
        # The caret-home guard goes on the SNAPSHOT - building an empty document
        # must not leave a stray paragraph in the builder's live block list.
        if len(doc.blocks) == 0:
            object.__setattr__(doc, "blocks", doc.blocks + (self._ctx.paragraph([]),))
        return doc
