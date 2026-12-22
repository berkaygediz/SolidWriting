# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Ribbon customization - public API types + pure ordering helpers."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from solidwriting.ui.current_format import CurrentFormat

__all__ = [
    "CustomizeRibbon",
    "RibbonAnchor",
    "RibbonApi",
    "RibbonButtonSpec",
    "RibbonGroupSpec",
    "RibbonMoveTarget",
    "RibbonTabSpec",
    "anchor_before_id",
    "resolve_insert_index",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class RibbonAnchor:
    """Where to place a tab/group/button relative to an existing one (by id).

    absent (or omitted), the item is appended at the end.
    """

    before: str | None = None
    after: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class RibbonTabSpec:
    """A custom ribbon tab.

    """

    id: str
    label: str
    before: str | None = None
    after: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class RibbonGroupSpec:
    """A custom ribbon group.

    """

    id: str
    label: str
    before: str | None = None
    after: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class RibbonButtonSpec:
    """A custom ribbon button.
    receives a ``RibbonActionContext`` (the editor handle + macro helpers) -
    docstring), hence the ellipsis callable."""

    #: Stable id (namespace it to avoid clashes, e.g. "myco.macros.upper").
    id: str
    #: Button face: an SVG string, emoji, or text.
    icon: str | None = None
    #: Text label (used when ``icon`` is omitted; rendered like the B/I/U buttons).
    label: str | None = None
    #: Hover tooltip.
    tooltip: str | None = None
    #: Invoked on click with the editor handle + macro helpers.
    on_click: Callable[..., None]
    #: Optional pressed-state predicate, re-evaluated on every selection change.
    active: Callable[[CurrentFormat], bool] | None = None
    #: Optional enabled predicate; the button greys out when it returns False.
    enabled: Callable[[CurrentFormat], bool] | None = None
    before: str | None = None
    after: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class RibbonMoveTarget(RibbonAnchor):
    """Where ``moveItem`` sends an item.

    (the ``moveItem`` pos argument).
    """

    to_group: str | None = None


class RibbonApi(Protocol):
    """The mutation API passed to ``customize_ribbon``.
    an unknown id is a no-op with a warning (resilient to version drift).
    Implemented by the shell stage."""

    def tabs(self) -> tuple[str, ...]:
        """Built-in + custom tab ids in display order."""
        ...

    def groups(self, tab_id: str) -> tuple[str, ...]:
        """Group ids within a tab, in display order."""
        ...

    def items(self, group_id: str) -> tuple[str, ...]:
        """Item (button/control) ids within a group, in display order."""
        ...

    def add_tab(self, spec: RibbonTabSpec) -> None: ...

    def remove_tab(self, id: str) -> None: ...

    def move_tab(self, id: str, pos: RibbonAnchor) -> None: ...

    def add_group(self, tab_id: str, spec: RibbonGroupSpec) -> None: ...

    def remove_group(self, id: str) -> None: ...

    def move_group(self, id: str, pos: RibbonAnchor) -> None: ...

    def add_button(self, group_id: str, spec: RibbonButtonSpec) -> None: ...

    def remove_item(self, id: str) -> None: ...

    def move_item(self, id: str, pos: RibbonMoveTarget) -> None: ...


#: Hook signature for the ``customize_ribbon`` constructor option.
CustomizeRibbon = Callable[[RibbonApi], None]


def resolve_insert_index(order: Sequence[str], anchor: RibbonAnchor | None = None) -> int:
    """Index in ``order`` at which to insert, honoring before/after.
    when the anchor id is missing or no anchor is given. ``before`` wins over"""
    if anchor is not None:
        if anchor.before is not None and anchor.before in order:
            return order.index(anchor.before)
        if anchor.after is not None and anchor.after in order:
            return order.index(anchor.after) + 1
    return len(order)


def anchor_before_id(
    order: Sequence[str],
    anchor: RibbonAnchor | None,
    moving_id: str | None = None,
) -> str | None:
    """The id currently at the resolved insertion index, or ``None`` to append.
    against the list as if it were already removed."""
    if moving_id is None:
        filtered = tuple(order)
    else:
        filtered = tuple(i for i in order if i != moving_id)
    idx = resolve_insert_index(filtered, anchor)
    return filtered[idx] if idx < len(filtered) else None
