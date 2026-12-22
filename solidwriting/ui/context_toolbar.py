# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Contextual floating-toolbar framework - the priority-based manager's pure half."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final, Literal, Protocol

from solidwriting.ui.config import ContextToolbarSpec, ToolbarContext
from solidwriting.ui.floating_bar_position import AnchorRect, Viewport, anchor_in_view

__all__ = [
    "ActivePick",
    "BUILTIN_CONTEXT_TOOLBAR_PRIORITIES",
    "CUSTOM_CONTEXT_TOOLBAR_PRIORITY",
    "ContextToolbar",
    "InsertMenuToolbarDeps",
    "LinkContextToolbarDeps",
    "ListContextToolbarDeps",
    "NoteCaretInfo",
    "NoteContextToolbarDeps",
    "ObjectAnchorDeps",
    "ReviewCaretInfo",
    "ReviewContextToolbarDeps",
    "TocContextToolbarDeps",
    "pick_active",
    "resolve_custom",
    "resolve_equation",
    "resolve_hyperlink",
    "resolve_image",
    "resolve_insert_menu",
    "resolve_list",
    "resolve_note",
    "resolve_review",
    "resolve_shape",
    "resolve_table",
    "resolve_toc",
]


class ContextToolbar(Protocol):
    """One context's floating bar. The manager coordinates many of these,
    showing only the highest-priority one whose context is active.

    """

    #: Stable id (for debugging / dedupe). Read-only here (a property) so the
    #: a plain attribute still satisfies it.
    @property
    def id(self) -> str:
        """Stable id (for debugging / dedupe)."""
        ...

    #: Higher wins when several contexts are active at once (same read-only rule).
    @property
    def priority(self) -> int:
        """Higher wins when several contexts are active at once."""
        ...

    def resolve(self) -> AnchorRect | None:
        """The context detector + anchor: return the viewport anchor rect when
        this toolbar's context is active right now, else ``None``. Should be
        side-effect-free.
        """
        ...

    def show(self, anchor: AnchorRect, viewport: Viewport | None = None) -> None:
        """Sync button state for the active context, then place + show at ``anchor``.

        ``viewport`` is the manager's ribbon-aware viewport; forward it to the
        bar's ``place`` so placement stays clear of the ribbon.
        """
        ...

    def hide(self) -> None: ...

    def destroy(self) -> None: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class ActivePick:
    """The winning toolbar + its anchor.

    """

    toolbar: ContextToolbar
    anchor: AnchorRect


def pick_active(
    toolbars: Sequence[ContextToolbar],
    viewport: Viewport,
) -> ActivePick | None:
    """Pure winner-selection.
    highest-priority toolbar whose ``resolve()`` returns a non-null anchor
    that is still within the viewport. Ties keep registration order (stable"""
    by_priority = sorted(toolbars, key=lambda t: t.priority, reverse=True)
    for toolbar in by_priority:
        anchor = toolbar.resolve()
        if anchor is not None and anchor_in_view(anchor, viewport):
            return ActivePick(toolbar=toolbar, anchor=anchor)
    return None


# ---- the floating bar priority matrix (acceptance-critical) -----------------

#: The built-in bars' fixed priorities, in descending order - the floating bar
#: registration (higher wins when several contexts are active).
BUILTIN_CONTEXT_TOOLBAR_PRIORITIES: Final[Mapping[str, int]] = MappingProxyType(
    {
        "shape": 31,
        "image": 30,
        "equation": 29,
        "table": 28,
        "review": 26,
        "hyperlink": 25,
        "note": 24,
        "toc": 22,
        # Staged bar - datum kept for the matrix only.
        "text-format": 20,
        "list": 18,
        "insert-menu": 16,
    }
)

#: The default priority of an embedder-registered custom toolbar - below every
#: built-in bar, so custom bars never shadow a content context by default.
CUSTOM_CONTEXT_TOOLBAR_PRIORITY: Final[int] = 15


# ---- the built-in resolve() predicates (pure spec halves) -------------------

class ObjectAnchorDeps(Protocol):
    """Deps shared by the four object bars' ``resolve()`` - the anchor only.

    the equation context toolbar (EquationContextToolbarDeps),
    the table context toolbar (TableContextToolbarDeps) and
    the shape context toolbar (ShapeContextToolbarDeps) - those interfaces
    additionally carry ``actions`` (host callbacks) and, for shape,
    ``canGroup``/``canUngroup`` (show-time signals); ``resolve()`` reads none
    of them, so they are deferred to the shell.
    """

    def anchor_rect(self) -> AnchorRect | None:
        """Viewport rect of the selected object, or null when none is selected."""
        ...


def resolve_image(deps: ObjectAnchorDeps) -> AnchorRect | None:
    return deps.anchor_rect()


def resolve_shape(deps: ObjectAnchorDeps) -> AnchorRect | None:
    return deps.anchor_rect()


def resolve_equation(deps: ObjectAnchorDeps) -> AnchorRect | None:
    return deps.anchor_rect()


def resolve_table(deps: ObjectAnchorDeps) -> AnchorRect | None:
    return deps.anchor_rect()


class TocContextToolbarDeps(Protocol):
    """
    ``update()`` (the "Update table of contents" click action) is deferred to
    the shell stage.
    """

    def in_toc(self) -> bool:
        """True when the caret is inside a TOC entry."""
        ...

    def has_range_selection(self) -> bool:
        """True when a non-empty range is selected (defers to the format bar then)."""
        ...

    def anchor_rect(self) -> AnchorRect | None: ...


def resolve_toc(deps: TocContextToolbarDeps) -> AnchorRect | None:
    if deps.has_range_selection() or not deps.in_toc():
        return None
    return deps.anchor_rect()


class LinkContextToolbarDeps(Protocol):
    """
    ``actions`` (open/edit/copy/remove) is deferred to the shell.
    """

    def link_url(self) -> str | None:
        """The hyperlink URL at the caret, or null when the caret isn't on a link."""
        ...

    def has_range_selection(self) -> bool:
        """True when a non-empty range is selected - the link bar defers to the
        format bar then, so it only appears at a collapsed caret inside a link.
        """
        ...

    in_toc: Callable[[], bool] | None

    def anchor_rect(self) -> AnchorRect | None: ...


def resolve_hyperlink(deps: LinkContextToolbarDeps) -> AnchorRect | None:
    if deps.has_range_selection():
        return None  # a range shows the format bar
    if deps.in_toc is not None and deps.in_toc():
        return None  # a TOC entry's internal link defers to the TOC bar
    return deps.anchor_rect() if deps.link_url() else None


@dataclass(frozen=True, slots=True, kw_only=True)
class NoteCaretInfo:
    """The note under the caret, as reported by the host.

    """

    kind: Literal["footnote", "endnote"]
    id: str


class NoteContextToolbarDeps(Protocol):
    """
    ``actions`` (goTo/remove) is deferred to the shell.
    """

    def note(self) -> NoteCaretInfo | None:
        """The note whose marker contains the caret, or null."""
        ...

    def has_range_selection(self) -> bool:
        """True when a non-empty range is selected (the bar defers to the format bar then)."""
        ...

    def anchor_rect(self) -> AnchorRect | None: ...


def resolve_note(deps: NoteContextToolbarDeps) -> AnchorRect | None:
    if deps.has_range_selection():
        return None
    return deps.anchor_rect() if deps.note() else None


@dataclass(frozen=True, slots=True, kw_only=True)
class ReviewCaretInfo:
    """The review item under the caret, as reported by the host.

    """

    kind: Literal["comment", "suggestion"]
    id: str
    resolved: bool | None = None


class ReviewContextToolbarDeps(Protocol):
    """
    ``actions`` (accept/reject/open/resolve) is deferred to the shell.
    """

    def review(self) -> ReviewCaretInfo | None:
        """The review item whose range contains the caret, or null."""
        ...

    def has_range_selection(self) -> bool:
        """True when a non-empty range is selected (the bar defers to the format bar then)."""
        ...

    def anchor_rect(self) -> AnchorRect | None: ...


def resolve_review(deps: ReviewContextToolbarDeps) -> AnchorRect | None:
    if deps.has_range_selection():
        return None
    return deps.anchor_rect() if deps.review() else None


class ListContextToolbarDeps(Protocol):
    """
    ``actions`` (promote/demote/removeList) is deferred to the shell.
    """

    def list_kind(self) -> Literal["bullet", "number"] | None:
        """Whether the caret paragraph is in a list ("bullet"/"number"), else null."""
        ...

    def has_range_selection(self) -> bool:
        """True when a non-empty range is selected (defers to the format bar then)."""
        ...

    def anchor_rect(self) -> AnchorRect | None: ...


def resolve_list(deps: ListContextToolbarDeps) -> AnchorRect | None:
    if deps.has_range_selection() or deps.list_kind() is None:
        return None
    return deps.anchor_rect()


class InsertMenuToolbarDeps(Protocol):

    def on_empty_paragraph(self) -> bool:
        """True when the caret is collapsed in an empty paragraph."""
        ...

    def anchor_rect(self) -> AnchorRect | None: ...


def resolve_insert_menu(deps: InsertMenuToolbarDeps) -> AnchorRect | None:
    return deps.anchor_rect() if deps.on_empty_paragraph() else None


def resolve_custom(spec: ContextToolbarSpec, ctx: ToolbarContext) -> AnchorRect | None:
    if not spec.when(ctx):
        return None
    return spec.anchor(ctx) if spec.anchor is not None else ctx.selection_rect()
