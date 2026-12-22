# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
r"""Block-scope for anything that holds a Block story - the document body
(:class:`DocumentBuilder` extends this), header/footer bands, and table cells shares this
surface. Methods append eagerly and return ``self`` (or a:class:`ParagraphBuilder` that
delegates back), so chains never need a seal step."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Literal

from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.formats.builder.math_input import equation_from_latex, equation_from_mathml
from solidwriting.formats.builder.media import bytes_to_data_url
from solidwriting.formats.builder.paragraph_builder import ParagraphBuilder
from solidwriting.formats.builder.table_builder import TableBuilder, TableOptions
from solidwriting.model.document import (
    Block,
    BookmarkRange,
    ImageCrop,
    Paragraph,
    ParaListRef,
    ShapeFill,
    ShapePathSegment,
    ShapeStroke,
)
from solidwriting.model.lists import (
    DEFAULT_BULLET_LIST_ID,
    DEFAULT_NUMBER_LIST_ID,
    default_list_definition,
)
from solidwriting.model.position import DocPosition
from solidwriting.model.sdt import SdtProps
from solidwriting.model.text import text_of_runs

if TYPE_CHECKING:  # pragma: no cover - typing only
    from solidwriting.formats.builder.block_factory import BuilderContext, ShapeGroupChildInput

__all__ = [
    "EquationOptions",
    "ImageData",
    "ImageOptions",
    "ListItem",
    "ListOptions",
    "ShapeGroupOptions",
    "ShapeOptions",
    "StoryBuilder",
]

#: Aligns of a drawing/image inside the content flow (model Literal).
FlowAlign = Literal["left", "center", "right"]
#: Wrap mode of a drawing/image (model Literal).
FlowWrap = Literal["block", "square"]


@dataclass(frozen=True, slots=True)
class ImageData:

    data: bytes
    mime: str


@dataclass(frozen=True, slots=True)
class ImageOptions:

    width_px: float
    height_px: float
    align: FlowAlign | None = None
    # 'block' (default): own line. 'square': floats per align, text wraps.
    wrap: FlowWrap | None = None
    # Crop insets (OOXML a:srcRect), each a 0..1 fraction trimmed off that edge.
    crop: ImageCrop | None = None
    # Clockwise rotation in degrees (OOXML a:xfrm@rot); omit for none.
    rotation: float | None = None
    # Linked ("Link to File") image: ``src`` must be an http(s) URL whose bytes stay
    # OUTSIDE the document. Ignored for raw-byte sources (those embed as data:).
    linked: bool = False


@dataclass(frozen=True, slots=True)
class ShapeOptions:

    width_px: float
    height_px: float
    align: FlowAlign | None = None
    wrap: FlowWrap | None = None
    # Absolute position reference (wp:anchor) - independent of `wrap`, exactly
    # as wp:wrapSquare is independent of wp:anchor in OOXML.
    anchor: Any = None
    fill: ShapeFill | None = None
    stroke: ShapeStroke | None = None
    rotation: float | None = None
    # Raw a:avLst adjust guides (name → number) for parametric presets.
    adjust: Mapping[str, float] | None = None
    # Text box body - one paragraph per string.
    text: Sequence[str] | None = None
    # Freeform custom geometry (OOXML a:custGeom) - segments in box coordinates.
    path: Sequence[ShapePathSegment] | None = None


@dataclass(frozen=True, slots=True)
class ShapeGroupOptions:

    # The group box (the single resize lever).
    width_px: float
    height_px: float
    align: FlowAlign | None = None
    wrap: FlowWrap | None = None
    # The member shapes (≥1), each at its local rect within the group box.
    children: Sequence[ShapeGroupChildInput] = ()


@dataclass(frozen=True, slots=True)
class ListItem:

    text: str
    level: int | None = None
    style: Mapping[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class ListOptions:

    kind: Literal["bullet", "number"] | None = None
    # Reference an existing list definition (e.g. one carried by the template).
    list_id: str | None = None
    # Default nesting level for all items (per-item `level` overrides).
    level: int | None = None


@dataclass(frozen=True, slots=True)
class EquationOptions:

    # Horizontal placement of the display equation (default "center").
    align: FlowAlign | None = None
    # Uniform size multiplier (drag-to-resize), default 1. Clamped to [0.25, 4].
    scale: float | None = None


class StoryBuilder:

    __slots__ = ("_ctx", "_blocks", "_pending_page_break", "_pending_column_break")

    def __init__(self, ctx: BuilderContext, blocks: list[Block]) -> None:
        self._ctx = ctx
        self._blocks = blocks
        self._pending_page_break = False
        self._pending_column_break = False

    @property
    def ctx(self) -> BuilderContext:
        return self._ctx

    @property
    def blocks(self) -> list[Block]:
        return self._blocks

    def _push(self, block: Block) -> None:
        if self._pending_page_break or self._pending_column_break:
            if isinstance(block, Paragraph):
                if self._pending_page_break:
                    object.__setattr__(block.style, "page_break_before", True)
                if self._pending_column_break:
                    object.__setattr__(block.style, "column_break_before", True)
            else:
                # Only paragraphs carry the break flag, so a break before a
                # table/image lands on an injected empty paragraph.
                patch: dict[str, Any] = {}
                if self._pending_page_break:
                    patch["page_break_before"] = True
                if self._pending_column_break:
                    patch["column_break_before"] = True
                self._blocks.append(self._ctx.paragraph([], patch))
            self._pending_page_break = False
            self._pending_column_break = False
        self._blocks.append(block)

    def paragraph(
        self, text: str | None = None, style: Mapping[str, Any] | None = None
    ) -> ParagraphBuilder:
        runs = [self._ctx.run(text, style)] if text is not None else []
        para = self._ctx.paragraph(runs)
        self._push(para)
        return ParagraphBuilder(self, self._ctx, para)

    def table(
        self,
        arg: Sequence[Sequence[Any]] | Callable[[TableBuilder], None],
        opts: TableOptions | None = None,
    ) -> StoryBuilder:
        builder = TableBuilder(self._ctx, opts)
        if callable(arg):
            arg(builder)
        else:
            builder.rows(arg)
        self._push(builder.to_block())
        return self

    def image(self, src: str | ImageData, opts: ImageOptions) -> StoryBuilder:
        if (
            not math.isfinite(opts.width_px)
            or not math.isfinite(opts.height_px)
            or opts.width_px <= 0
            or opts.height_px <= 0
        ):
            # Warn-and-skip (not throw) - the builder's uniform invalid-input contract:
            # a fluent chain keeps going and the problem lands in .warnings.
            self._ctx.warn(
                "image-size-invalid",
                ".image() requires positive widthPx and heightPx "
                "(no measurement host installed); image skipped.",
            )
            return self
        if isinstance(src, str):
            url: str = src
        else:
            url = bytes_to_data_url(src.data, src.mime)
        # Linked only makes sense for an external URL source (raw bytes are embedded).
        external_src = url if opts.linked and isinstance(src, str) else None
        self._push(
            self._ctx.image(
                url,
                opts.width_px,
                opts.height_px,
                opts.align if opts.align is not None else "left",
                opts.wrap,
                opts.crop,
                external_src,
                opts.rotation,
            )
        )
        return self

    def shape(self, preset: str, opts: ShapeOptions) -> StoryBuilder:
        if (
            not math.isfinite(opts.width_px)
            or not math.isfinite(opts.height_px)
            or opts.width_px <= 0
            or opts.height_px <= 0
        ):
            self._ctx.warn(
                "shape-size-invalid",
                ".shape() requires positive widthPx and heightPx; shape skipped.",
            )
            return self
        self._push(
            self._ctx.shape(
                preset,
                opts.width_px,
                opts.height_px,
                opts.align if opts.align is not None else "left",
                opts.fill,
                opts.stroke,
                opts.rotation,
                opts.adjust,
                opts.text,
                opts.wrap,
                opts.path,
                opts.anchor,
            )
        )
        return self

    def shape_group(self, opts: ShapeGroupOptions) -> StoryBuilder:
        if (
            not math.isfinite(opts.width_px)
            or not math.isfinite(opts.height_px)
            or opts.width_px <= 0
            or opts.height_px <= 0
        ):
            self._ctx.warn(
                "shape-group-size-invalid",
                ".shapeGroup() requires positive widthPx and heightPx; group skipped.",
            )
            return self
        if not opts.children:
            self._ctx.warn(
                "shape-group-empty",
                ".shapeGroup() requires at least one child shape; group skipped.",
            )
            return self
        self._push(
            self._ctx.shape_group(
                opts.width_px,
                opts.height_px,
                opts.align if opts.align is not None else "left",
                opts.children,
                opts.wrap,
            )
        )
        return self

    def list(
        self, items: Sequence[str | ListItem], opts: ListOptions | None = None
    ) -> StoryBuilder:
        opts = opts if opts is not None else ListOptions()
        kind = opts.kind if opts.kind is not None else "bullet"
        doc = self._ctx.doc
        lists = doc.lists
        if lists is None:
            lists = {}
            object.__setattr__(doc, "lists", lists)
        definition_kind: Literal["bullet", "decimal"] = (
            "decimal" if kind == "number" else "bullet"
        )
        list_id = opts.list_id
        if list_id is not None:
            if list_id not in lists:
                self._ctx.warn(
                    f"list-missing:{list_id}",
                    f'List definition "{list_id}" is not in the document - '
                    f"a default {kind} definition was registered under that id.",
                )
                lists[list_id] = replace(
                    default_list_definition(definition_kind), id=list_id
                )
        else:
            list_id = DEFAULT_NUMBER_LIST_ID if kind == "number" else DEFAULT_BULLET_LIST_ID
            if list_id not in lists:
                lists[list_id] = default_list_definition(definition_kind)
        for item in items:
            entry = ListItem(text=item) if isinstance(item, str) else item
            level = entry.level if entry.level is not None else (
                opts.level if opts.level is not None else 0
            )
            level = max(0, min(8, level))
            self._push(
                self._ctx.paragraph(
                    [self._ctx.run(entry.text, entry.style)],
                    {"list": ParaListRef(list_id=list_id, level=level)},
                )
            )
        return self

    def equation(self, latex: str, opts: EquationOptions | None = None) -> StoryBuilder:
        opts = opts if opts is not None else EquationOptions()
        self._push(self._ctx.equation(equation_from_latex(latex, True), opts.align, opts.scale))
        return self

    def equation_mathml(
        self, mathml: str, opts: EquationOptions | None = None
    ) -> StoryBuilder:
        opts = opts if opts is not None else EquationOptions()
        self._push(
            self._ctx.equation(equation_from_mathml(mathml, True), opts.align, opts.scale)
        )
        return self

    def bullet_list(self, items: Sequence[str | ListItem]) -> StoryBuilder:
        return self.list(items, ListOptions(kind="bullet"))

    def numbered_list(self, items: Sequence[str | ListItem]) -> StoryBuilder:
        return self.list(items, ListOptions(kind="number"))

    def page_break(self) -> StoryBuilder:
        self._pending_page_break = True
        return self

    def column_break(self) -> StoryBuilder:
        self._pending_column_break = True
        return self

    def bookmark_range(
        self, name: str, build: Callable[[StoryBuilder], None]
    ) -> StoryBuilder:
        start_idx = len(self._blocks)
        build(self)
        added = [b for b in self._blocks[start_idx:] if isinstance(b, Paragraph)]
        if not added:
            self._ctx.warn(
                f"bookmark-empty:{name}",
                f'bookmarkRange("{name}") wrapped no paragraphs - no bookmark was recorded.',
            )
            return self
        first, last = added[0], added[-1]
        doc = self._ctx.doc
        bookmarks = doc.bookmarks
        if bookmarks is None:
            bookmarks = {}
            object.__setattr__(doc, "bookmarks", bookmarks)
        bookmarks[name] = BookmarkRange(
            start=DocPosition(block_id=first.id, offset=0),
            end=DocPosition(block_id=last.id, offset=u16_len(text_of_runs(last.runs))),
        )
        return self

    def content_control_range(
        self, props: SdtProps, build: Callable[[StoryBuilder], None]
    ) -> StoryBuilder:
        doc = self._ctx.doc
        sdts = doc.sdts
        if sdts is None:
            sdts = {}
            object.__setattr__(doc, "sdts", sdts)
        sid = self._ctx.ids.next()
        sdts[sid] = props
        start_idx = len(self._blocks)
        build(self)
        if len(self._blocks) == start_idx:
            self._ctx.warn(
                f"sdt-range-empty:{sid}",
                "contentControlRange() wrapped no blocks - no control was recorded.",
            )
            del sdts[sid]
            return self
        # Prepend as the OUTER control: blocks an inner range already stamped keep
        # their inner ids, with this id ahead of them (outer→inner ancestry).
        for i in range(start_idx, len(self._blocks)):
            block = self._blocks[i]
            path = block.sdt_path
            object.__setattr__(
                block, "sdt_path", (sid, *path) if path else (sid,)
            )
        return self

    def _flush_pending_page_break(self) -> None:
        if not self._pending_page_break:
            return
        self._blocks.append(self._ctx.paragraph([], {"page_break_before": True}))
        self._pending_page_break = False
        self._pending_column_break = False
