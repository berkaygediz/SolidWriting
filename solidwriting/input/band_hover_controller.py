# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Hover affordance for the header/footer margin bands."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from solidwriting.layout.geometry import Rect
from solidwriting.layout.layout_tree import Page
from solidwriting.model.document import PageMargins
from solidwriting.model.text import BandName

__all__ = [
    "ACCENT",
    "BUTTON_TEXT",
    "BandButtonEvent",
    "BandHoverController",
    "BandHoverDeps",
    "BandHoverView",
    "BandName",
    "BandPageGeom",
    "band_region_rect",
    "create_band_hover_controller",
]

ACCENT = "#1a73e8"

BUTTON_TEXT = "Edit"


@dataclass(frozen=True, slots=True)
class BandPageGeom:
    """
    The slice of page geometry ``band_region_rect`` reads.

    A structural subset of the layout ``Page``, so a ``Page`` can be passed
    straight in. Python dataclasses are nominal, hence this record plus the
    ``band_region_rect`` union."""

    index: int
    width_px: float
    height_px: float
    margin_px: PageMargins
    content_top_px: float
    content_bottom_px: float


def band_region_rect(pg: BandPageGeom | Page, band: BandName) -> Rect:
    """Return the full page-width region of a header/footer band in document px."""
    if band == "header":
        return Rect(
            page_index=pg.index,
            x=0.0,
            y=0.0,
            width=pg.width_px,
            height=pg.content_top_px,
        )
    return Rect(
        page_index=pg.index,
        x=0.0,
        y=pg.content_bottom_px,
        width=pg.width_px,
        height=pg.height_px - pg.content_bottom_px,
    )


@dataclass(frozen=True, slots=True)
class BandHoverDeps:

    get_page_element: Callable[[int], object | None]
    get_zoom: Callable[[], float]
    on_edit: Callable[[BandName, int], None]


class BandHoverView(Protocol):

    def mount(self, host: object) -> None:
        ...

    def set_visible(self, visible: bool) -> None:
        ...

    def set_box(self, left: float, top: float, width: float, height: float) -> None:
        ...

    def set_label(self, text: str) -> None:
        ...

    def set_label_edge(self, edge: str, radius: str) -> None:
        """
        ``edge`` is the pinned side (``"-1px"`` or ``"auto"``) and ``radius``
        the matching corner (``"0 0 3px 0"`` or ``"0 3px 0 0"``)."""
        ...

    def set_button_edge(self, top: str, bottom: str) -> None:
        """
        ``top`` and ``bottom`` are the two button offsets; the unused edge is
        ``"auto"``."""
        ...

    def dispose(self) -> None:
        ...


@dataclass(slots=True)
class BandButtonEvent:
    """
    The event the band button's listeners receive.

    ``prevent_default()`` and ``stop_propagation()`` record the two calls so
    the host can assert routing."""

    stopped: bool = False
    prevented_default: bool = False

    def stop_propagation(self) -> None:
        self.stopped = True

    def prevent_default(self) -> None:
        self.prevented_default = True


@dataclass(slots=True)
class _Current:
    """
    The band and page the overlay currently sits over.

    ``None`` on the controller hides the affordance."""

    band: BandName
    page_index: int


class BandHoverController:
    """The controller behind the header/footer hover affordance."""

    def __init__(self, deps: BandHoverDeps, view: BandHoverView) -> None:
        self._deps = deps
        self._view = view
        # The active band/page and the last hover key.
        self._current: _Current | None = None
        self._last_key = ""
        # The page host currently mounted, tracked per host.
        self._parent_host: object | None = None
        self._visible = False

    # Hide.

    def hide(self) -> None:
        """
        Hide the affordance.

        State is cleared ONLY when the overlay was visible; the early return
        keeps the stale current band and hover key."""
        if not self._visible:
            return
        self._view.set_visible(False)
        self._visible = False
        self._current = None
        self._last_key = ""

    # Button press.

    def on_button_down(self, ev: BandButtonEvent) -> None:
        """
        Stop the press from reaching the canvas beneath the overlay.

        Deliberately no ``prevent_default()``: canceling the press can
        suppress the compatibility click the button relies on."""
        ev.stop_propagation()

    # Button click.

    def on_button_click(self, ev: BandButtonEvent) -> None:
        """
        Handle the click that drives the action: enter band-edit for the
        current band and page."""
        ev.prevent_default()
        ev.stop_propagation()
        current = self._current
        if current is not None:
            self._deps.on_edit(current.band, current.page_index)

    # Show.

    def show(self, band: BandName, page_index: int, rect: Rect) -> None:
        """
        Show the affordance over ``rect`` (a band region in document pixels)
        on ``page_index``."""
        host = self._deps.get_page_element(page_index)
        if host is None:
            self.hide()
            return
        z = self._deps.get_zoom()
        # Skip redundant writes while the pointer glides within the same band
        # (this runs every hover frame) - avoids per-frame layout thrash.
        key = f"{band}:{page_index}:{rect.x}:{rect.y}:{rect.width}:{rect.height}:{z}"
        if key == self._last_key and self._parent_host is host:
            return
        self._last_key = key
        self._current = _Current(band=band, page_index=page_index)
        if self._parent_host is not host:
            self._view.mount(host)
            self._parent_host = host

        self._view.set_visible(True)
        self._visible = True
        self._view.set_box(rect.x * z, rect.y * z, rect.width * z, rect.height * z)

        is_header = band == "header"
        self._view.set_label("")
        self._view.set_label_edge(
            "-1px" if is_header else "auto", "0 0 3px 0" if is_header else "0 3px 0 0"
        )
        self._view.set_button_edge("auto" if is_header else "6px", "6px" if is_header else "auto")

    # Destroy.

    def destroy(self) -> None:
        """
        Dispose the view and detach the button listeners.

        The current band and hover key are deliberately kept."""
        self._view.dispose()
        self._parent_host = None
        self._visible = False


def create_band_hover_controller(
    deps: BandHoverDeps, view: BandHoverView
) -> BandHoverController:
    """Return the handler object over an injected view.

    The host creates the widgets, mounts them on the page element and routes
    the button's press and click back into ``on_button_down`` and
    ``on_button_click``."""
    return BandHoverController(deps, view)
