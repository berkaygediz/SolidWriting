# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
# ruff: noqa: E501 - moved lines keep the widths they had in
# ``solidwriting.ui.ribbon_commands``.

"""Ribbon overflow menu, quick access toolbar and chrome presets."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QToolButton, QWidget

from solidwriting.ui.command_palette import PaletteCommand, show_command_palette
from solidwriting.ui.i18n import tl
from solidwriting.ui.native_theme import ThemeName
from solidwriting.ui.ribbon_widgets import (
    TAB_OVERFLOW_GLYPH,
    MenuItem,
    RibbonAction,
    _insert_widget,
    set_control_icon,
)
from solidwriting.ui.toggle_switch import MaterialSwitch

if TYPE_CHECKING:  # pragma: no cover - typing only, never imported at runtime
    from solidwriting.ui.main_window import EditorApp


def _run_registered(app: EditorApp, command_id: str) -> None:
    """
    ``run_registered_command`` reports whether anything matched; the palette's
    ``run`` slot is void, so the boolean is dropped here.
    """
    app.run_registered_command(command_id)


class OverflowMixin:
    """The tab-overflow menu that lists every hidden group and item."""
    if TYPE_CHECKING:
        # facade members (generated for mypy)
        # Declared here so the mixin type-checks on its own; the facade
        # supplies the real implementations (see ribbon_commands.py).
        _overflow_btn: Any
    # ------------------------------------------------------------------
    # - the tab-strip overflow ``...``
    # ------------------------------------------------------------------

    def build_overflow(self: Any) -> None:
        host = self.app.toolbar
        button = QToolButton(host.tabs_bar())
        button.setObjectName("rib-tab-overflow")
        button.setText(TAB_OVERFLOW_GLYPH)
        button.setToolTip(tl("More tabs"))
        button.setAccessibleName("More tabs")
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setAutoRaise(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setVisible(False)  # - display none
        button.clicked.connect(self._open_overflow_menu)
        host.tabs_layout().addWidget(button)  # next to the tab scroll area
        self._overflow_btn = button
        if hasattr(host, "set_on_tab_strip_resize"):
            host.set_on_tab_strip_resize(self.refresh_overflow)

    def refresh_overflow(self: Any) -> None:
        button = self._overflow_btn
        host = self.app.toolbar
        profile = getattr(host, "_platform_profile", None)
        mobile = bool(profile is not None and getattr(profile, "is_mobile", False))
        # Touch-sized ribbon controls on mobile (the strip scrolls vertically
        # if the larger targets outgrow the default body height).
        sync_controls = getattr(self, "_sync_ribbon_touch_targets", None)
        if callable(sync_controls):
            changed = bool(sync_controls(mobile))
            if changed and hasattr(host, "_pin_body_height"):
                host._pin_body_height()
        if mobile:
            tab_scroll = host.tab_scroll() if hasattr(host, "tab_scroll") else None
            if tab_scroll is not None and hasattr(tab_scroll, "horizontalScrollBar"):
                install = getattr(tab_scroll, "_sw_kinetic_scroller", None)
                if install is None:
                    from solidwriting.ui.mobile_sheet import install_touch_scroll

                    install_touch_scroll(tab_scroll, horizontal=True, vertical=False)
        if button is None:
            return
        if mobile:
            # Mobile keeps every tab on a horizontally scrollable strip, so
            # there is no clipped-tab overflow menu to show.
            button.setVisible(False)
            return
        scroll = host.tab_scroll()
        row = host.tab_scroll_layout()
        want = row.sizeHint().width()
        vp = scroll.viewport() if hasattr(scroll, "viewport") else None
        vp_w = vp.width() if vp is not None else scroll.width()
        have = vp_w if vp_w > 0 else scroll.width()
        has_clipped = any(
            bool(node.button.property("narrow_clipped"))
            for node in self.tabs_by_id.values()
        )
        button.setVisible((have > 20 and want > have + 2) or has_clipped)

    def _open_overflow_menu(self: Any) -> None:
        host = self.app.toolbar
        scroll = host.tab_scroll() if hasattr(host, "tab_scroll") else None
        vp_w = scroll.viewport().width() if (scroll is not None and scroll.viewport() is not None) else 0
        hval = scroll.horizontalScrollBar().value() if scroll is not None else 0
        overflow_items: list[MenuItem] = []
        all_items: list[MenuItem] = []
        for tab_id, node in self.tabs_by_id.items():
            clipped = bool(node.button.property("narrow_clipped"))
            if node.button.isHidden() and not clipped:
                continue
            item = MenuItem(label=node.label, on_click=partial(self.show_tab, tab_id))
            all_items.append(item)
            geo = node.button.geometry()
            off_edge = vp_w > 0 and (geo.left() < hval or geo.right() > hval + vp_w)
            if clipped or off_edge:
                overflow_items.append(item)
        items = overflow_items or all_items
        if self._overflow_btn is not None:
            self.open_pop(self._overflow_btn, self.menu(items))

    # ------------------------------------------------------------------
    # - the quick-access toolbar
    # ------------------------------------------------------------------

    def _ident_insert(self: Any, widget: QWidget) -> None:
        """The identity row's layout is ``[stretch, headerReview]`` (the stretch
        is Qt's stand-in for ``headerReview``'s ``margin-left:auto``), so the
        QAT lands in front of the stretch - and the minibar, inserted the same
        way afterwards, lands directly after it, "between quick-access
        and the mode controls"."""
        layout = self.host.ident_layout()
        reference = self.host.header_review
        for i in range(layout.count()):
            item = layout.itemAt(i)
            if item is not None and item.widget() is reference:
                _insert_widget(layout, i, widget)
                return
        layout.addWidget(widget)  # pragma: no cover - headerReview is always laid out


class _AutoSaveSwitch(MaterialSwitch):
    """Compact Material 3 expressive pill switch for AutoSave."""

    def __init__(self, theme: ThemeName = "light", parent: QWidget | None = None) -> None:
        super().__init__(
            theme,
            parent,
            label=tl("AutoSave"),
            compact=True,
            object_name="sw-qat-autosave",
        )
        font = self.font()
        font.setPixelSize(12)
        self.setFont(font)
        self.setMinimumSize(self.sizeHint())


class QatMixin:
    """The quick access toolbar (Save, Undo, Redo) in the top strip."""
    if TYPE_CHECKING:
        _qat_autosave: Any
        _qat_redo: Any
        _qat_undo: Any

    def build_qat(self: Any) -> None:
        qat_host = getattr(self.host, "qat_slot", None)
        parent = qat_host if qat_host is not None else self.host.ident_row
        strip = QWidget(parent)
        strip.setObjectName("sw-qat")
        row = QHBoxLayout(strip)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)

        def qat_btn(icon: str, title: str, run: Callable[[], None]) -> QToolButton:
            button = QToolButton(strip)
            button.setObjectName("sw-qat-btn")
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setAutoRaise(True)
            button.setFixedSize(24, 24)
            button.setToolTip(title)
            button.setAccessibleName(title)
            set_control_icon(button, icon, 14)

            def fire() -> None:
                run()
                self.focus_editor()

            button.clicked.connect(lambda _checked=False, fn=fire: fn())
            row.addWidget(button)
            return button

        # Keep quick-action handlers registered without cluttering the narrow
        # ribbon tab strip with redundant Save/Undo/Redo icons.
        strip.setVisible(False)
        self._qat_autosave = None
        self._qat_undo = None
        self._qat_redo = None
        self.quick_actions: list[RibbonAction] = []
        self._qat = strip
        qat_layout = getattr(self.host, "qat_layout", None)
        if callable(qat_layout):
            qat_layout().addWidget(strip)
        else:
            self._ident_insert(strip)

    def _qat_undo_run(self: Any) -> None:
        if self.app.runtime.can_undo:
            self.app.runtime.undo()

    def _qat_redo_run(self: Any) -> None:
        if self.app.runtime.can_redo:
            self.app.runtime.redo()

    def _qat_save_run(self: Any) -> None:
        self.app.save_docx()


class PaletteShortcutMixin:
    """The command palette entry point and its Ctrl+K shortcut."""
    if TYPE_CHECKING:
        # facade members (generated for mypy)
        # Declared here so the mixin type-checks on its own; the facade
        # supplies the real implementations (see ribbon_commands.py).
        _palette_shortcut: Any
    # ------------------------------------------------------------------
    # - the Ctrl/Cmd+K command palette
    # ------------------------------------------------------------------

    def gather_palette_commands(self: Any) -> list[PaletteCommand]:
        out: list[PaletteCommand] = []
        seen: set[str] = set()
        for item_id, node in self.items_by_id.items():
            # - skip anything that is not an enabled button.
            if not node.is_button:
                continue
            if isinstance(node.widget, QAbstractButton) and not node.widget.isEnabled():
                continue
            label = node.title.strip()  # tooltip first, then the label text
            if not label or label in seen:
                continue  # - the same command often sits on two tabs
            seen.add(label)
            group = self.groups_by_id.get(node.group_id)
            tab = self.tabs_by_id.get(group.tab_id) if group is not None else None
            hint = tab.button.text() if tab is not None else ""
            out.append(PaletteCommand(id=item_id, label=label, hint=hint, run=node.run))
        for command_id, command in self.app.commands.items():  
            out.append(
                PaletteCommand(
                    id=command_id,
                    label=command.label or command_id,
                    hint="Command",
                    run=partial(_run_registered, self.app, command_id),
                )
            )
        out.sort(key=lambda command: command.label.casefold())  
        return out

    def _open_palette(self: Any, initial_query: str = "") -> None:
        self._palette_handle = show_command_palette(
            self.gather_palette_commands(),
            on_close=self._on_palette_close,
            theme=self.app.theme_name,
            initial_query=initial_query,
        )

    def _on_palette_close(self: Any) -> None:
        """Handle the palette closing: drop the handle so ``destroy()`` is safe."""
        self._palette_handle = None

    def build_palette_shortcut(self: Any) -> None:
        shortcut = QShortcut(QKeySequence("Ctrl+K"), self.app.window)
        shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        shortcut.activated.connect(self._open_palette)
        self._palette_shortcut = shortcut
