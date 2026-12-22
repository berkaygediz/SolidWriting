# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Public decoration/overlay API - types + the pure spec→geometry resolver."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from solidwriting.layout.geometry import Rect

if TYPE_CHECKING:
    from solidwriting.layout.geometry import CaretRect, GeoScope
    from solidwriting.layout.layout_tree import LayoutTree
    from solidwriting.model.position import DocPosition, DocSelection

__all__ = [
    "BADGE_DOT_RADIUS",
    "BADGE_HEIGHT",
    "EMPTY_DECORATIONS",
    "BadgeDecoration",
    "DecorationBase",
    "DecorationClick",
    "DecorationGeometry",
    "DecorationSpec",
    "RangeDecoration",
    "ResolvedBadge",
    "ResolvedDecoBox",
    "ResolvedDecorations",
    "resolve_decorations",
]


@dataclass(frozen=True, slots=True)
class DecorationClick:
    """The click event an interactive decoration's ``on_click`` receives.

    ``client_x`` / ``client_y`` are viewport coordinates.
    """

    client_x: float
    client_y: float


@dataclass(frozen=True, slots=True, kw_only=True)
class DecorationBase:
    """Shared fields for every decoration.

    the author's own bookkeeping (dedup / update); the editor doesn't interpret
    it. ``color`` is any colour.
    """

    id: str | None = None
    color: str
    #: Make the decoration interactive: clicking it invokes this instead of
    #: placing a caret, and the pointer shows a ``pointer`` cursor while
    #: hovering it (like a comment pin). None for a purely visual decoration
    #: that never intercepts clicks.
    on_click: Callable[[DecorationClick], None] | None = None


@dataclass(frozen=True, slots=True)
class RangeDecoration(DecorationBase):
    """A decoration spanning a document range.

    fills under the text; ``underline`` draws a line at the baseline; ``box``
    strokes a rect around it - both ``underline``/``box`` render over the text.
    """

    type: Literal["highlight", "underline", "box"]
    range: DocSelection
    #: Stroke thickness in px for ``underline``/``box`` (default 1.6 / 1).
    thickness: float | None = None
    #: Fill opacity for ``highlight``, 0..1 (default 0.4).
    opacity: float | None = None


@dataclass(frozen=True, slots=True)
class BadgeDecoration(DecorationBase):
    """A small marker anchored at a single document position.

    footnote-style number, a status dot). Rendered over the text.
    """

    type: Literal["badge"]
    at: DocPosition
    #: Short text inside the badge; None for a plain dot.
    label: str | None = None


#: One item passed to ``set_decorations``.
DecorationSpec = RangeDecoration | BadgeDecoration


# ---- resolved (page-local) forms consumed by the paint layer ----------------


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedDecoBox(Rect):
    """A page-local colored rect (a resolved highlight/underline/box).

    points back at the source spec (for click dispatch); ``interactive`` is
    true when that spec has an ``on_click``.
    """

    color: str
    thickness: float | None = None
    opacity: float | None = None
    spec_index: int
    interactive: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedBadge:
    """A page-local resolved badge.

    """

    page_index: int
    x: float
    y: float
    color: str
    label: str | None = None
    spec_index: int
    interactive: bool


@dataclass(frozen=True, slots=True)
class ResolvedDecorations:
    """Everything the renderer needs, bucketed by paint pass.

    (under-text fills vs. over-text lines/boxes/badges).
    """

    highlights: tuple[ResolvedDecoBox, ...] = ()
    underlines: tuple[ResolvedDecoBox, ...] = ()
    boxes: tuple[ResolvedDecoBox, ...] = ()
    badges: tuple[ResolvedBadge, ...] = ()


EMPTY_DECORATIONS: ResolvedDecorations = ResolvedDecorations()


@dataclass(frozen=True, slots=True)
class DecorationGeometry:
    """The geometry surface the resolver depends on.

    the editor (the real geometry helpers) - and injectable, so the
    routing/defaulting logic is unit-testable without a real LayoutTree.
    """

    selection_rects: Callable[
        [LayoutTree, DocSelection, GeoScope | None], Sequence[Rect]
    ]
    caret_rect: Callable[[LayoutTree, DocPosition, GeoScope | None], CaretRect | None]


def resolve_decorations(
    specs: Sequence[DecorationSpec],
    tree: LayoutTree,
    scope: GeoScope | None,
    geo: DecorationGeometry,
) -> ResolvedDecorations:
    """Resolve embedder decoration specs into page-local paint data.

    re-breaks lines). Invalid specs (empty color, a range/position the layout
    can't resolve) are skipped.
    """
    highlights: list[ResolvedDecoBox] = []
    underlines: list[ResolvedDecoBox] = []
    boxes: list[ResolvedDecoBox] = []
    badges: list[ResolvedBadge] = []
    for spec_index, spec in enumerate(specs):
        if not spec.color:
            continue
        interactive = spec.on_click is not None
        if isinstance(spec, RangeDecoration):
            rects = geo.selection_rects(tree, spec.range, scope)
            if len(rects) == 0:
                continue
            if spec.type == "highlight":
                opacity = 0.4 if spec.opacity is None else spec.opacity
                for r in rects:
                    highlights.append(
                        ResolvedDecoBox(
                            page_index=r.page_index,
                            x=r.x,
                            y=r.y,
                            width=r.width,
                            height=r.height,
                            color=spec.color,
                            opacity=opacity,
                            spec_index=spec_index,
                            interactive=interactive,
                        )
                    )
            elif spec.type == "underline":
                thickness = 1.6 if spec.thickness is None else spec.thickness
                for r in rects:
                    underlines.append(
                        ResolvedDecoBox(
                            page_index=r.page_index,
                            x=r.x,
                            y=r.y,
                            width=r.width,
                            height=r.height,
                            color=spec.color,
                            thickness=thickness,
                            spec_index=spec_index,
                            interactive=interactive,
                        )
                    )
            else:  # "box"
                thickness = 1.0 if spec.thickness is None else spec.thickness
                for r in rects:
                    boxes.append(
                        ResolvedDecoBox(
                            page_index=r.page_index,
                            x=r.x,
                            y=r.y,
                            width=r.width,
                            height=r.height,
                            color=spec.color,
                            thickness=thickness,
                            spec_index=spec_index,
                            interactive=interactive,
                        )
                    )
        else:
            c = geo.caret_rect(tree, spec.at, scope)
            if c is None:
                continue
            badges.append(
                ResolvedBadge(
                    page_index=c.page_index,
                    x=c.x,
                    y=c.y,
                    color=spec.color,
                    label=spec.label,
                    spec_index=spec_index,
                    interactive=interactive,
                )
            )
    return ResolvedDecorations(
        highlights=tuple(highlights),
        underlines=tuple(underlines),
        boxes=tuple(boxes),
        badges=tuple(badges),
    )


#: Badge geometry for hit-testing: a labelled badge is a pill of this height
#: sized to its label; a plain dot is a small disc. The paint layer uses the
#: same numbers.
BADGE_HEIGHT: float = 14.0
BADGE_DOT_RADIUS: float = 3.5
