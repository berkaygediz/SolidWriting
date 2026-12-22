# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Read-only snapshot of the editor's layout state.

The snapshot is the single source of truth for page-count readouts. A page
count is definitive only in the ``final`` state; every other state exposes the
tree's page count as explicitly provisional materialized pages instead.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

LayoutState = Literal["laying_out", "final", "abandoned"]
LayoutSource = Literal["cold", "cache", "warm", "reflow"]

#: Status-bar text while a layout pass is still running.
LAYOUT_PREPARING_TEXT = "Laying out…"
#: Status-bar text when the recovery chain gave up on the layout pass.
LAYOUT_PAUSED_TEXT = "Layout paused - page count not final"
#: Readout placeholder used by dialogs and Backstage while pages are unknown.
PAGES_PREPARING_TEXT = "Preparing…"


@dataclass(frozen=True, slots=True)
class LayoutSnapshot:
    """Immutable, O(1) view of the editor's layout status."""

    state: LayoutState
    final_page_count: int | None = None
    pages_materialized: int = 0
    progress: tuple[int, int, int] | None = None
    layout_generation: int = 0
    doc_revision: int = 0
    source: LayoutSource = "cold"
    reason: str | None = None

    def __post_init__(self) -> None:
        if self.state == "final":
            if self.final_page_count is None:
                raise ValueError("a final layout snapshot must carry a page count")
        elif self.final_page_count is not None:
            raise ValueError("final_page_count is only valid in the final state")

    @property
    def is_final(self) -> bool:
        return self.state == "final"

    @property
    def pages_are_provisional(self) -> bool:
        return self.state != "final"


def provisional_pages_text(pages: int) -> str:
    """Footer text for a partially materialized tree."""
    noun = "page" if pages == 1 else "pages"
    return f"{LAYOUT_PREPARING_TEXT} {pages} {noun} (provisional)"


def warm_cache_footer_text(visible_page: int, total_pages: int) -> str:
    """Footer while the full cached tree is refreshed in the background."""
    return f"Page {visible_page} of {total_pages} (refreshing…)"
