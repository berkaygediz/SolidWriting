# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
# ruff: noqa: E501
"""The Insert ▸ Header & Footer group."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QWidget

from solidwriting.ui.icons import ICONS

__all__ = ["HeaderFooterTabMixin"]


class HeaderFooterTabMixin:
    """Header & Footer group on the Insert tab."""

    def build_header_footer_group(self: Any, panel: QWidget) -> None:
        self.group(panel, "Header & Footer")

        self.big_btn(
            ICONS["pageSetup"],
            "Header",
            "Edit the header (creates an empty one first)",
            self._hf_edit_header,
        )
        self.big_btn(
            ICONS["pageSetup"],
            "Footer",
            "Edit the footer (creates an empty one first)",
            self._hf_edit_footer,
        )
        close_btn = self.big_btn(
            ICONS["clearFormat"],
            "Close\nHeader",
            "Close Header & Footer and return to the body",
            self._hf_close,
        )

        def in_story(_fmt: Any) -> bool:
            # ``CurrentFormat`` carries no story flag (it is character/context
            # state), so this reads the app directly - the same seam the
            # hyperlink toggle and the References tab's field gate use.
            return self.app.band_story() is not None

        self.enable(close_btn, in_story, "open a header or footer first")

    # ------------------------------------------------------------------
    # Handlers - thin wrappers over the app's story methods
    # ------------------------------------------------------------------

    def _hf_edit_header(self: Any) -> None:
        self.app.enter_band_story("header")

    def _hf_edit_footer(self: Any) -> None:
        self.app.enter_band_story("footer")

    def _hf_close(self: Any) -> None:
        self.app.exit_band_story()
