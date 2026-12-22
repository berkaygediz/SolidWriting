# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
# ruff: noqa: E501 - moved lines keep the widths they had in
# ``solidwriting.ui.ribbon_commands``.

"""The floating selection minibar."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QEvent, QObject, QPoint, Qt
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QToolButton, QWidget

from solidwriting.editor.commands import (
    apply_char_style,
    apply_named_style,
    insert_footnote_cmd,
    insert_page_break,
    insert_table,
    insert_toc_cmd,
    toggle_list,
)
from solidwriting.model.stylesheet import style_by_id, style_type
from solidwriting.ui.context_menu import MenuEntry, MenuItem, MenuSeparator
from solidwriting.ui.current_format import CurrentFormat
from solidwriting.ui.i18n import tl
from solidwriting.ui.icons import ICONS
from solidwriting.ui.ribbon_widgets import (
    TAB_OVERFLOW_GLYPH,
    _apply_face_style,
    _class_with,
    _sep_palette,
    current_format,
    set_control_icon,
)


def _flag_is(key: str, fmt: CurrentFormat) -> Any:
    """``lambda f, k=key: f[k]``, bound."""
    return getattr(fmt, key)


class _RefillOnPress(QObject):

    def __init__(self, fill: Callable[[], None]) -> None:
        super().__init__()
        self._fill = fill

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.MouseButtonPress:
            self._fill()
        return False


class MinibarMixin:
    """The selection minibar: styles, alignment, insert menu."""
    if TYPE_CHECKING:
        # facade members (generated for mypy)
        # Declared here so the mixin type-checks on its own; the facade
        # supplies the real implementations (see ribbon_commands.py).
        _minibar: Any
        _minibar_layout: Any
        _minibar_style: Any
        _ribbon_palette_button: Any

    # ------------------------------------------------------------------
    # - the minimal chrome's minibar
    # ------------------------------------------------------------------

    def build_minibar(self: Any) -> None:
        """Built ALWAYS: the chrome preset only shows or hides it,
        so the ribbon and the minibar stay live at the same time."""
        bar = QWidget(self.host.ident_row)
        bar.setObjectName("sw-minibar")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self._minibar = bar
        self._minibar_layout = layout

        style_sel = QComboBox(bar)
        # stay out of Qt's focus chain so a click on the minibar's
        # style combo never takes the keyboard from the view (ribbon-button rule).
        style_sel.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        style_sel.setObjectName("sw-minibar-style")
        style_sel.setMinimumWidth(88)
        style_sel.setToolTip(tl("Paragraph / character style"))
        style_sel.setAccessibleName("Style")
        style_sel.currentIndexChanged.connect(self._on_minibar_style)
        layout.addWidget(style_sel)
        self._minibar_style = style_sel
        self._fill_style_options()  
        # - refill on press, so a stylesheet an import swapped shows up.
        refill = _RefillOnPress(self._fill_style_options)
        style_sel.installEventFilter(refill)
        self._style_fill_filter = refill
        self._minibar_sep()

        glyphs: tuple[tuple[str, str, str, str], ...] = (
            ("B", "font-weight:800;", "Bold (Ctrl+B)", "bold"),
            ("I", "font-style:italic;font-weight:600;", "Italic (Ctrl+I)", "italic"),
            (
                "U",
                "text-decoration:underline;font-weight:600;",
                "Underline (Ctrl+U)",
                "underline",
            ),
            (
                "S",
                "text-decoration:line-through;font-weight:600;",
                "Strikethrough",
                "strikethrough",
            ),
        )
        for label, face, title, key in glyphs:
            button = self._minibar_button(
                title,
                partial(self.app.runtime.toggle_style, key),  
                label=label,
                face_style=face,
                post=True,
            )
            self._minibar_glyphs.append((button, partial(_flag_is, key)))
        bullets = self._minibar_button(
            "Bulleted list",  
            lambda: self._dispatch(toggle_list("bullet")),
            icon=ICONS["bullets"],
            post=True,
        )
        self._minibar_glyphs.append((bullets, lambda f: f.list_kind == "bullet"))
        numbering = self._minibar_button(
            "Numbered list",  
            lambda: self._dispatch(toggle_list("decimal")),
            icon=ICONS["numbering"],
            post=True,
        )
        self._minibar_glyphs.append((numbering, lambda f: f.list_kind == "number"))
        self._minibar_sep()

        # - the + insert menu (``show_context_menu``).
        insert_btn = self._minibar_button(
            "Insert",
            self._open_minibar_insert,
            label="+",
            face_style="font-size:15px;font-weight:700;",
        )
        insert_btn.setObjectName("sw-minibar-insert")
        self._minibar_insert_btn = insert_btn
        # -... opens the palette (no focus/refresh half).
        self._minibar_button(
            "More commands (Ctrl+K)",
            self._open_palette,
            label=TAB_OVERFLOW_GLYPH,
            face_style="font-size:16px;",
        )
        return_btn = self._minibar_button(
            "Return to the full ribbon toolbar",
            lambda: self.set_chrome_pref("ribbon"),
            label="Show Ribbon",
        )
        return_btn.setAccessibleName("Show full toolbar")

        self._ident_insert(bar)  # - after the QAT, before headerReview
        bar.setVisible(False)  # hidden until the chrome is minimal

        # The minibar is hidden in full-ribbon mode, so keep its command
        # palette entry available independently without duplicating the tab overflow glyph.
        palette_button = QToolButton(self.host.ident_row)
        set_control_icon(palette_button, ICONS["devtools"], 14)
        palette_button.setAutoRaise(True)
        palette_button.setToolTip(tl("More commands (Ctrl+K)"))
        palette_button.setAccessibleName("More commands (Ctrl+K)")
        palette_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        palette_button.clicked.connect(self._open_palette)
        self._ribbon_palette_button = palette_button
        self._ident_insert(palette_button)

    def _minibar_button(
        self: Any,
        title: str,
        run: Callable[[], None],
        *,
        label: str = "",
        icon: str = "",
        face_style: str = "",
        post: bool = False,
    ) -> QToolButton:
        """The minibar's glyph button and the two plain buttons."""
        bar = self._minibar
        if bar is None:  # pragma: no cover - build_minibar sets it first
            raise RuntimeError("minibar not built")
        button = QToolButton(bar)
        button.setObjectName("sw-minibar-btn")
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # keep focus in the editor
        button.setToolTip(title)
        button.setAccessibleName(title)
        if icon:
            set_control_icon(button, icon, 16)
        if label:
            button.setText(label)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            if face_style:
                _apply_face_style(button, face_style, self.app.theme_name)

        def fire() -> None:
            run()
            if post:
                self.focus_editor()
                self.refresh_minimal()

        button.clicked.connect(lambda _checked=False, fn=fire: fn())
        if self._minibar_layout is not None:
            self._minibar_layout.addWidget(button)
        return button

    def _minibar_sep(self: Any) -> None:
        if self._minibar_layout is None or self._minibar is None:
            return
        rule = QWidget(self._minibar)
        rule.setObjectName("sw-minibar-sep")
        rule.setFixedWidth(1)
        rule.setFixedHeight(18)
        rule.setAutoFillBackground(True)  # the separator's own fill colour
        rule.setPalette(_sep_palette(self.app.theme_name))
        self._minibar_layout.addWidget(rule)

    def _fill_style_options(self: Any) -> None:
        combo = self._minibar_style
        if combo is None:
            return
        current = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        for style in self._sheet().styles:
            combo.addItem(style.name, style.id)
        if current:
            # ``styleSel.value = cur`` - an id the design dropped goes blank.
            combo.setCurrentIndex(combo.findData(current))
        combo.blockSignals(False)

    def _on_minibar_style(self: Any, index: int) -> None:
        style_id = self._minibar_style.itemData(index) if self._minibar_style else None
        if not isinstance(style_id, str) or not style_id:
            return
        style = style_by_id(self._sheet(), style_id)
        if style is not None and style_type(style) == "character":
            self._dispatch(apply_char_style(style_id))
        else:
            self._dispatch(apply_named_style(style_id))
        self.focus_editor()

    def _open_minibar_insert(self: Any) -> None:
        button = self._minibar_insert_btn
        if button is None:
            return
        origin = button.mapToGlobal(QPoint(0, button.height() + 2))
        entries: list[MenuEntry] = [
            MenuItem(
                kind="item",
                label="Table",
                on_click=lambda: self._dispatch(insert_table(3, 3)),
            ),
            # (half-closed) - the ``<input type=file>``
            # picture picker now runs, same as Insert > Image.
            MenuItem(
                kind="item",
                label="Picture\u2026",
                on_click=self._pick_and_insert_image,
            ),
            MenuItem(
                kind="item",
                label="Page break",
                on_click=lambda: self._dispatch(insert_page_break()),
            ),
            MenuItem(
                kind="item",
                label="Table of contents",
                on_click=lambda: self._dispatch(insert_toc_cmd()),
            ),
            MenuItem(
                kind="item",
                label="Footnote",
                on_click=lambda: self._dispatch(insert_footnote_cmd()),
            ),
            MenuSeparator(kind="sep"),  
            MenuItem(
                kind="item",
                label="More commands\u2026",
                on_click=self._open_palette,
            ),
        ]
        # Function-local import so tests can patch ``ribbon_commands.show_context_menu``.
        from solidwriting.ui import ribbon_commands

        ribbon_commands.show_context_menu(
            origin.x(), origin.y(), entries, theme=self.app.theme_name
        )

    def refresh_minimal(self: Any) -> None:
        if self._minibar is None:
            return
        fmt = current_format(self.app)
        for button, active in self._minibar_glyphs:
            _class_with(button, "active", active(fmt))
        combo = self._minibar_style
        if combo is not None and fmt.style_id:
            index = combo.findData(fmt.style_id)
            if index >= 0 and index != combo.currentIndex():
                # sets ``styleSel.value`` programmatically - no ``change``.
                combo.blockSignals(True)
                combo.setCurrentIndex(index)
                combo.blockSignals(False)
