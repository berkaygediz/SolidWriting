# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Qt application shell: window, ribbon, panes, dialogs and canvas."""

from solidwriting.ui.decorations import (
    BADGE_DOT_RADIUS,
    BADGE_HEIGHT,
    EMPTY_DECORATIONS,
    BadgeDecoration,
    DecorationBase,
    DecorationClick,
    DecorationGeometry,
    DecorationSpec,
    RangeDecoration,
    ResolvedBadge,
    ResolvedDecoBox,
    ResolvedDecorations,
    resolve_decorations,
)
from solidwriting.ui.icons import ICONS, IconName

__all__ = [
    "BADGE_DOT_RADIUS",
    "BADGE_HEIGHT",
    "ICONS",
    "BadgeDecoration",
    "DecorationBase",
    "DecorationClick",
    "DecorationGeometry",
    "DecorationSpec",
    "EMPTY_DECORATIONS",
    "IconName",
    "RangeDecoration",
    "ResolvedBadge",
    "ResolvedDecoBox",
    "ResolvedDecorations",
    "resolve_decorations",
]
