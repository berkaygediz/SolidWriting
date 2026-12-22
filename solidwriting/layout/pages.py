# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Queries over the paginated page list."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from solidwriting.layout.custom_registry import CustomFontRegistry
from solidwriting.layout.engine import LayoutEngineOptions, create_layout_engine
from solidwriting.model.document import Document, PageMargins

__all__ = [
    "GetPagesOptions",
    "PageBlockRef",
    "PageInfo",
    "get_pages",
    "index_on_page",
    "page_of_block",
]


@dataclass(frozen=True, slots=True)
class PageInfo:
    """
    ``block_ids``: top-level body block ids placed on this page, in reading
    order. A block split across a page boundary appears on each page it covers.
    """

    #: 0-based sequence order.
    index: int
    #: Displayed page number (honors section pageNumberStart).
    number: int
    width_px: float
    height_px: float
    margin_px: PageMargins
    #: Body content-box top/bottom (differ from margins when a tall band pushes
    #: the body).
    content_top_px: float
    content_bottom_px: float
    #: Top-level body block ids placed on this page, in reading order.
    block_ids: tuple[str, ...]
    #: Page fill ("#rrggbb"); None = white/absent.
    page_color_hex: str | None = None


@dataclass(frozen=True, slots=True)
class PageBlockRef:

    #: Page the block first appears on (``PageInfo.index``).
    index: int
    #: 0-based position among that page's ``block_ids``.
    order: int


@dataclass(frozen=True, slots=True)
class GetPagesOptions:
    """
    ``font_registry`` is the custom-font registry made active for the layout
    pass (see :func:`solidwriting.layout.engine.create_layout_engine`); ``engine_options``
    carries the per-engine CJK/script fallback + locale.
    """

    font_registry: CustomFontRegistry | None = None
    engine_options: LayoutEngineOptions | None = None


def get_pages(doc: Document, options: GetPagesOptions | None = None) -> tuple[PageInfo, ...]:
    """
    Lay the document out and return a serializable per-page map - the answer to
    "what's on page 8-9". Page numbers can shift after edits, so re-run this
    after mutating the document.
    """
    opts = options if options is not None else GetPagesOptions()
    engine = create_layout_engine(opts.font_registry, opts.engine_options)
    tree = engine.layout(doc)
    pages: list[PageInfo] = []
    for page in tree.pages:
        seen: set[str] = set()
        block_ids: list[str] = []
        for block in page.blocks:
            if block.block_id not in seen:
                seen.add(block.block_id)
                block_ids.append(block.block_id)
        pages.append(
            PageInfo(
                index=page.index,
                number=page.number,
                width_px=page.width_px,
                height_px=page.height_px,
                margin_px=page.margin_px,
                content_top_px=page.content_top_px,
                content_bottom_px=page.content_bottom_px,
                block_ids=tuple(block_ids),
                page_color_hex=page.page_color_hex,
            )
        )
    return tuple(pages)


def page_of_block(
    doc: Document, block_id: str, options: GetPagesOptions | None = None
) -> int | None:
    """
    The displayed page number a top-level block first appears on, or ``None``
    if it isn't placed. For many lookups, call :func:`get_pages` once and scan
    the result instead of calling this repeatedly (each call runs a full layout
    pass).
    """
    for page in get_pages(doc, options):
        if block_id in page.block_ids:
            return page.number
    return None


def index_on_page(pages: Sequence[PageInfo], block_id: str) -> PageBlockRef | None:
    """
    Where a top-level block sits within a laid-out page map (from
    :func:`get_pages`): its page ``index`` and the 0-based ``order`` of the
    block among that page's ``block_ids``. ``None`` if the block isn't placed.
    Pure over the page map - no layout pass - so it pairs with a single
    :func:`get_pages` call. A block split across a page boundary reports its
    FIRST page.
    """
    for page in pages:
        try:
            order = page.block_ids.index(block_id)
        except ValueError:
            continue
        return PageBlockRef(index=page.index, order=order)
    return None
