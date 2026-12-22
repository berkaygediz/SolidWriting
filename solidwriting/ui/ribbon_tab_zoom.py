# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
# ruff: noqa: E501 - moved lines keep the widths they had in
# ``solidwriting.ui.ribbon_commands``.

"""The zoom mixin: the status-strip zoom select and its step buttons."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QWidget

from solidwriting.ui.icons import ICONS
from solidwriting.ui.ribbon_widgets import ZOOM_PRESETS, _pct, text_value


class ZoomMixin:
    """The zoom controls on the View tab."""

    def build_view_zoom(self: Any, panel: QWidget) -> None:
        self.group(panel, "Zoom")
        self.big_btn(
            ICONS["find"],
            "100%",
            "Reset zoom to 100%",
            lambda: self.app.apply_zoom_request(1.0),
        )
        prev = self.begin_col()
        self._zoom_in_btn = self.small_btn(
            ICONS["zoomIn"], "Zoom In", "Zoom in", self._zoom_in
        )
        self._zoom_out_btn = self.small_btn(
            ICONS["zoomOut"], "Zoom Out", "Zoom out", self._zoom_out
        )
        self.end_col(prev)
        prev = self.begin_col()
        self.small_btn(
            ICONS["columns"],
            "Page Width",
            "Fit page width to the editor window",
            self.app.apply_fit_width_interactive,
        )
        one_page_btn = self.small_btn(
            ICONS["pageSetup"],
            "One Page",
            "Display one page per row",
            lambda: self.app.set_page_layout_mode("single"),
        )
        self.end_col(prev)
        prev = self.begin_col()
        multi_page_btn = self.small_btn(
            ICONS["columns"],
            "Multiple Pages",
            "Display multiple pages side by side",
            self.app.apply_multiple_pages_zoom,
        )
        self.end_col(prev)
        self._view_one_page_btn = one_page_btn
        self._view_multi_page_btn = multi_page_btn
        self.sync_view_toggles()
        sel = self.select("Zoom level", 82)
        self._zoom_sel = sel
        for preset in ZOOM_PRESETS:
            self.opt(sel, text_value(preset), f"{_pct(preset)}%")
        sel.setCurrentIndex(sel.findData(text_value(1.0)))
        sel.currentIndexChanged.connect(
            lambda index, combo=sel: self._on_zoom_picked(combo.itemData(index))
        )

    def _zoom_out(self: Any) -> None:
        step = self.app.config.behavior.zoom_step
        base = (
            self.app._zoom_anim_target
            if self.app._zoom_anim_target is not None
            else self.app.view.layer.get_zoom()
        )
        self.app.apply_zoom_request(base / step)

    def _zoom_in(self: Any) -> None:
        step = self.app.config.behavior.zoom_step
        base = (
            self.app._zoom_anim_target
            if self.app._zoom_anim_target is not None
            else self.app.view.layer.get_zoom()
        )
        self.app.apply_zoom_request(base * step)

    def _on_zoom_picked(self: Any, value: Any) -> None:
        try:
            zoom = float(value)
        except (TypeError, ValueError):  # pragma: no cover - preset values only
            return
        self.app.apply_zoom_request(zoom)

    def _on_grid_spacing(self: Any, value: Any) -> None:
        try:
            spacing = float(value)
        except (TypeError, ValueError):  # pragma: no cover - preset values only
            return
        self.app.set_grid_spacing(spacing)
