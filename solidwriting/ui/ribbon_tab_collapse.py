# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
# ruff: noqa: E501 - moved lines keep the widths they had in
# ``solidwriting.ui.ribbon_commands``.

"""The ribbon collapse control and its Ctrl+F1 shortcut."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QHBoxLayout, QToolButton, QWidget

from solidwriting.ui.icons import ICONS
from solidwriting.ui.ribbon_chrome import set_control_icon


class CollapseMixin:
    """The collapse chevron and its Ctrl+F1 shortcut."""
    if TYPE_CHECKING:
        # facade members (generated for mypy)
        # Declared here so the mixin type-checks on its own; the facade
        # supplies the real implementations (see ribbon_commands.py).
        _collapse_btn: Any
        _collapse_shortcut: Any

    # ------------------------------------------------------------------
    # - the collapse chevron + Ctrl+F1
    # ------------------------------------------------------------------

    def build_collapse(self: Any) -> None:
        button = QToolButton(self.host.ident_row)
        button.setObjectName("rib-tab")
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setFixedSize(26, 26)
        button.setAutoRaise(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda _checked=False: self._toggle_collapsed())
        self._collapse_btn = button
        # The 6px gap before the chevron would be a stylesheet margin. A
        # holder widget carries it as a layout margin instead, so the button
        # itself keeps the palette and the theme's chrome.
        holder = QWidget(self.host.ident_row)
        holder_layout = QHBoxLayout(holder)
        holder_layout.setContentsMargins(6, 0, 0, 0)  # the gap before the chevron
        holder_layout.setSpacing(0)
        holder_layout.addWidget(button)
        self.host.ident_layout().addWidget(holder)
        self.host.set_on_collapse(self._on_host_collapse)
        self.set_collapsed(False)  # icon and title for the open state
        shortcut = QShortcut(QKeySequence("Ctrl+F1"), self.app.window)
        shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        shortcut.activated.connect(self._toggle_collapsed)
        self._collapse_shortcut = shortcut

    def _on_host_collapse(self: Any, collapsed: bool) -> None:
        """The host's ``set_on_collapse`` hook.
        ``RibbonHost.show_tab`` re-pins through the same path, so
        the chevron never drifts from the body it controls."""
        button = self._collapse_btn
        if button is None:
            return
        button.setText("")
        set_control_icon(
            button,
            ICONS["chevronDown"] if collapsed else ICONS["chevronUp"],
            14,
        )
        title = "Pin the ribbon" if collapsed else "Collapse the ribbon (Ctrl+F1)"
        button.setToolTip(title)
        button.setAccessibleName(title)

    def sync_collapse_icon(self: Any) -> None:
        """Refresh the collapse chevron icon tint after a theme switch."""
        self._on_host_collapse(bool(self.host.collapsed))

    def set_collapsed(self: Any, collapsed: bool) -> None:
        self.host.set_collapsed(collapsed)

    def _toggle_collapsed(self: Any) -> None:
        """Toggle the ribbon from a click or Ctrl+F1."""
        self.set_collapsed(not self.host.collapsed)
