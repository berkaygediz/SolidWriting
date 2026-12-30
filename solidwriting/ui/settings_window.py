# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Searchable preferences in Backstage Options and the standalone modal."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Final, cast

import shiboken6
from PySide6.QtCore import (
    QMargins,
    QPoint,
    QRect,
    QSignalBlocker,
    QSize,
    Qt,
    QTimer,
)
from PySide6.QtGui import (
    QCloseEvent,
    QFont,
    QKeyEvent,
    QPainter,
    QPaintEvent,
    QPalette,
    QPen,
    QResizeEvent,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QButtonGroup,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLayoutItem,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QStyleOptionButton,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from solidwriting.ui.i18n import tl
from solidwriting.ui.mobile_sheet import (
    BottomSheetController,
    HorizontalSwipeFilter,
    apply_mobile_touch_targets,
    bottom_sheet_geometry,
    compact_mobile_typography,
    configure_mobile_combo_popup,
    install_horizontal_swipe,
    install_mobile_scroll_handlers,
    install_touch_scroll,
    is_mobile_viewport,
    keyboard_bottom_inset,
    polish_surface_buttons,
    restore_mobile_typography,
)
from solidwriting.ui.native_theme import (
    ThemeName,
    build_palette,
    colors_for,
    palette_with,
    pin_text_ink_deep,
)
from solidwriting.ui.settings_dialog import (
    ArrowFilter,
    SegmentedRowHandle,
    SettingsGroup,
    SettingsSegmentedRow,
    _paint_done,
)
from solidwriting.ui.settings_fields import SettingsFields
from solidwriting.ui.settings_support import DEFAULT_AUTHOR_NAME, resolve_author_name
from solidwriting.ui.surface_manager import (
    ManagedSurface,
    SurfaceHandle,
    handle_escape,
    open_surface,
)
from solidwriting.ui.toggle_switch import MaterialSwitch as _MaterialSwitch
from solidwriting.ui.ui_tokens import tokens_for

__all__ = [
    "SETTINGS_WINDOW_WIDTH",
    "SettingsWindow",
    "SettingsWindowHandle",
    "SettingsWindowOptions",
    "show_settings_window",
]

#: Comfortable desktop settings width for clean two-column layout.
SETTINGS_WINDOW_WIDTH: Final[int] = 880

#: Below this width settings switch to compact single-column navigation.
SETTINGS_COMPACT_BREAKPOINT: Final[int] = SETTINGS_WINDOW_WIDTH

#: Below this content width, rows stack and panel grids collapse to one column.
SETTINGS_STACK_BREAKPOINT: Final[int] = 640

#: Work-area inset used when clamping the standalone window to a small screen.
_SETTINGS_SCREEN_MARGIN: Final[int] = 16


def _compact_strip_stylesheet(theme: ThemeName) -> str:
    """Thin theme-aware horizontal scrollbar for the category strip."""
    t = tokens_for(theme)
    return (
        f"QScrollBar:horizontal {{ background: {t.surface_subtle}; height: 8px; "
        "margin: 0px; border-radius: 4px; }"
        f"QScrollBar::handle:horizontal {{ background: {t.border_strong}; "
        "min-width: 28px; border-radius: 3px; margin: 1px 2px; }"
        f"QScrollBar::handle:horizontal:hover {{ background: {t.ink_muted}; }}"
        "QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal "
        "{ width: 0px; }"
        "QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal "
        "{ background: transparent; }"
    )


class _WindowSurface:
    """Minimal surface adapter for this window.

    The dialog shell has an equivalent adapter, repeated here rather than
    imported because that one is module-private.
    """

    def __init__(self, widget: QWidget) -> None:
        self._widget = widget

    def set_z_index(self, z_index: int) -> None:
        del z_index  # stack order already raised the newest entry
        self._widget.raise_()

    def is_connected(self) -> bool:
        """False once Qt has destroyed the window."""
        return shiboken6.isValid(self._widget)


class _NavRailButton(QPushButton):
    """Category button drawing literal '&' without Qt mnemonic stripping."""

    def __init__(self, text: str, *, centered: bool = False) -> None:
        super().__init__(text)
        self._centered = centered

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        base = super().sizeHint()
        if self._centered:
            text_w = self.fontMetrics().horizontalAdvance(self.text())
            return QSize(max(base.width(), text_w + 24), max(32, base.height()))
        return base

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        del event
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pal = self.palette()
        checked = bool(opt.state & QStyle.StateFlag.State_On)
        hovered = bool(opt.state & QStyle.StateFlag.State_MouseOver)
        focused = bool(opt.state & QStyle.StateFlag.State_HasFocus)
        fill = pal.color(QPalette.ColorRole.Button)
        border = pal.color(QPalette.ColorRole.Light)
        if hovered and not checked:
            fill = pal.color(QPalette.ColorRole.Midlight)
            border = pal.color(QPalette.ColorRole.Dark)
        rect = self.rect().adjusted(1, 1, -1, -1)
        painter.setBrush(fill)
        painter.setPen(QPen(border, 1.25 if (checked or focused) else 1.0))
        painter.drawRoundedRect(rect, 6.0, 6.0)
        font = self.font()
        font.setWeight(QFont.Weight.DemiBold if checked else QFont.Weight.Medium)
        painter.setFont(font)
        painter.setPen(pal.color(QPalette.ColorRole.ButtonText))
        if self._centered:
            text_rect = self.rect().adjusted(8, 0, -8, 0)
            align = int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignHCenter)
        else:
            text_rect = self.rect().adjusted(12, 0, -10, 0)
            align = int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        painter.drawText(text_rect, align, self.text())


class SettingsWindow(QDialog):

    def __init__(self, o: SettingsWindowOptions, *, embedded: bool = False) -> None:
        super().__init__(o.anchor, Qt.WindowType.Widget if embedded else Qt.WindowType.Dialog)
        self._embedded = embedded
        if not embedded:
            self.setWindowModality(Qt.WindowModality.WindowModal)
        self._on_close: Callable[[], None] | None = o.on_close
        self._closed = False
        self._surface: SurfaceHandle | None = None
        self._anchor = o.anchor
        self._theme: ThemeName = o.theme
        self._groups: tuple[SettingsGroup, ...] = o.groups
        self._defaults = o.defaults
        self._panels = o.panels
        self._leading_panels = o.leading_panels
        self._panel_widgets: dict[str, QWidget] = {}
        self._leading_widgets: dict[str, QWidget] = {}
        self._author_row: QWidget | None = None
        self._author_input: QLineEdit | None = None
        self._author_binding = o.author_name
        self._on_shortcuts = o.on_shortcuts
        self._available_width = 0
        self._available_height = 0
        self._planned_width = 0
        self._mobile_sheet = False
        self._mobile_presentation = False
        self._last_narrow = False
        self._sheet_controller: BottomSheetController | None = None
        self._mobile_swipe_filter = HorizontalSwipeFilter(self._swipe_page_delta)
        self._grid_snapshots: dict[
            int,
            tuple[
                QGridLayout,
                list[tuple[QLayoutItem, int, int, int, int, Qt.AlignmentFlag]],
            ],
        ] = {}
        self._box_snapshots: dict[
            int, tuple[QBoxLayout, QBoxLayout.Direction, int, QMargins]
        ] = {}
        self._form_snapshots: dict[
            int,
            tuple[
                QFormLayout,
                QFormLayout.RowWrapPolicy,
                QFormLayout.FieldGrowthPolicy,
                int,
                int,
            ],
        ] = {}

        self.setObjectName("sw-setwin")  # the translated selector's own class
        self.setWindowTitle(tl("Settings"))  # the OS owns the head
        self.setAccessibleName(tl("Settings"))
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setAutoFillBackground(True)  # - the theme ground fills the window
        self.setPalette(build_palette(o.theme))

        root = QVBoxLayout(self)
        self._root_layout = root
        root.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        if embedded:
            root.setContentsMargins(10, 8, 10, 8)
            root.setSpacing(10)
        else:
            root.setContentsMargins(22, 18, 22, 16)
            root.setSpacing(14)

        self._rail = QFrame()
        self._rail.setObjectName("sw-set-rail")
        self._rail.setAutoFillBackground(True)
        self._rail.setPalette(
            palette_with(o.theme, {QPalette.ColorRole.Window: colors_for(o.theme).alternate_base})
        )
        rail_layout = QVBoxLayout(self._rail)
        rail_layout.setContentsMargins(10, 12, 10, 12)
        rail_layout.setSpacing(4)
        rail_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        rail_title = QLabel(tl("Settings").upper())
        rail_title.setObjectName("sw-set-rail-title")
        self._rail_title = rail_title
        rail_font = rail_title.font()
        rail_font.setPixelSize(10)
        rail_font.setWeight(QFont.Weight.Bold)
        rail_title.setFont(rail_font)
        rail_title.setPalette(
            palette_with(
                o.theme,
                {QPalette.ColorRole.WindowText: colors_for(o.theme).placeholder_text},
            )
        )
        rail_layout.addWidget(rail_title)

        self._content = QStackedWidget()
        self._content.setObjectName("sw-set-content")
        self._content.setAutoFillBackground(True)
        self._content.setPalette(build_palette(o.theme))
        self._nav_buttons: list[QPushButton] = []
        self._compact_buttons: list[QPushButton] = []
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        self._compact_group = QButtonGroup(self)
        self._compact_group.setExclusive(True)
        self._content_pages: list[QScrollArea] = []
        self._searchable_pages: list[tuple[SettingsGroup, tuple[SegmentedRowHandle, ...]]] = []
        self._retired_pages: list[QWidget] = []
        self._row_layouts: list[QBoxLayout] = []

        main = QHBoxLayout()
        self._main_layout = main
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(16)
        rail_scroll = QScrollArea(self)
        rail_scroll.setWidgetResizable(True)
        rail_scroll.setFrameShape(QFrame.Shape.NoFrame)
        rail_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        rail_scroll.setWidget(self._rail)
        rail_scroll.setFixedWidth(216)
        install_touch_scroll(rail_scroll, horizontal=False, vertical=True)
        self._rail_scroll = rail_scroll
        main.addWidget(rail_scroll)
        right_col = QVBoxLayout()
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(8)

        self._compact_strip = QScrollArea(self)
        self._compact_strip.setObjectName("sw-set-cat-strip")
        self._compact_strip.setWidgetResizable(False)
        self._compact_strip.setFrameShape(QFrame.Shape.NoFrame)
        self._compact_strip.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._compact_strip.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._compact_strip.setFixedHeight(54)
        self._compact_strip.setMinimumWidth(0)
        self._compact_strip.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._compact_host = QWidget(self._compact_strip)
        self._compact_host.setObjectName("sw-set-cat-host")
        self._compact_row = QHBoxLayout(self._compact_host)
        self._compact_row.setContentsMargins(0, 2, 0, 2)
        self._compact_row.setSpacing(6)
        self._compact_row.addStretch(1)
        self._compact_strip.setWidget(self._compact_host)
        install_touch_scroll(self._compact_strip, horizontal=True, vertical=False)
        right_col.addWidget(self._compact_strip)

        self.search_input = QLineEdit()
        self.search_input.setObjectName("sw-set-search")
        self.search_input.setPlaceholderText(tl("Search settings..."))
        self.search_input.setClearButtonEnabled(True)
        self.search_input.setFixedHeight(28)
        self.search_input.textChanged.connect(self._filter_settings)
        right_col.addWidget(self.search_input)
        right_col.addWidget(self._content, 1)
        main.addLayout(right_col, 1)
        root.addLayout(main, 1)

        foot = QFrame()
        foot.setObjectName("sw-set-foot")
        foot_layout = QHBoxLayout(foot)
        self._foot_layout = foot_layout
        foot_layout.setContentsMargins(0, 8, 0, 0)
        self.shortcuts_button: QPushButton | None = None
        if self._on_shortcuts is not None:
            on_sc = self._on_shortcuts
            sc_btn = QPushButton(tl("Shortcuts"))
            sc_btn.setObjectName("sw-set-shortcuts")
            sc_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            sc_btn.setMinimumHeight(34)
            sc_btn.clicked.connect(lambda _c=False: on_sc())
            foot_layout.addWidget(sc_btn)
            self.shortcuts_button = sc_btn
        foot_layout.addStretch(1)
        done = QPushButton(tl("Done"))
        done.setObjectName("sw-set-done")
        done.setCursor(Qt.CursorShape.PointingHandCursor)
        done.setMinimumWidth(104)
        done.setMinimumHeight(36)
        done.clicked.connect(self.close_window)
        foot_layout.addWidget(done)
        root.addWidget(foot)

        # NOT ``self.done`` - ``QDialog.done(int)`` is the close path.
        self.done_button = done
        panel_font = self.font()
        panel_font.setPixelSize(13)
        self.setFont(panel_font)
        _paint_done(done, o.theme)
        self.rows: tuple[SegmentedRowHandle, ...] = ()
        self._apply_chrome_styles(o.theme)
        self.rows = tuple(self._build_groups())
        self._sync_responsive_nav()

        # Exclusivity, z-order and one Escape path for this surface.
        if not embedded:
            self._surface = open_surface(
                ManagedSurface(el=_WindowSurface(self), close=self.close_window, kind="dialog")
            )

    @staticmethod
    def _widget_labels(widget: QWidget) -> tuple[str, ...]:
        """Collect visible copy from a custom settings panel for search."""
        labels = tuple(w.text() for w in widget.findChildren(QLabel)) + tuple(
            w.text() for w in widget.findChildren(QPushButton)
        )
        if isinstance(widget, QLabel):
            labels += (widget.text(),)
        return labels

    def _filter_settings(self, query: str) -> None:
        q = query.strip().casefold()
        first_visible: int | None = None
        for idx, (group, handles) in enumerate(self._searchable_pages):
            btn = self._nav_buttons[idx]
            whole_category = (
                q in group.title.casefold() or q in tl(group.title).casefold()
            )
            matched = whole_category
            for row, handle in zip(group.rows, handles, strict=True):
                labels = (row.label, row.hint or "", *(label for _, label in row.options))
                match = whole_category or q in " ".join(labels).casefold()
                handle.wrap.setVisible(match)
                matched |= match
            panel = self._panel_widgets.get(group.title)
            if panel is not None:
                labels = self._widget_labels(panel)
                panel_match = whole_category or any(q in label.casefold() for label in labels)
                panel.setVisible(panel_match)
                matched |= panel_match
            leading = self._leading_widgets.get(group.title)
            if leading is not None:
                labels = self._widget_labels(leading)
                leading_match = whole_category or any(q in label.casefold() for label in labels)
                leading.setVisible(leading_match)
                matched |= leading_match
            if group.title == "General" and self._author_row is not None:
                labels = self._widget_labels(self._author_row)
                author_match = whole_category or any(q in label.casefold() for label in labels)
                self._author_row.setVisible(author_match)
                matched |= author_match
            btn.setVisible(matched)
            if idx < len(self._compact_buttons):
                self._compact_buttons[idx].setVisible(matched)
            if matched and first_visible is None:
                first_visible = idx
        current = self._content.currentIndex()
        if first_visible is None:
            self._content.setCurrentWidget(self._no_matches)
        elif current not in range(len(self._nav_buttons)) or self._nav_buttons[current].isHidden():
            self._select_group(first_visible)
        self._sync_compact_strip_extent()

    # -- build --------------------------------------------------------------

    def _build_groups(self) -> list[SegmentedRowHandle]:
        """Append one frame per non-empty group and return the rows built into them.
        Everything the rows paint from (label ink, hint ink, segment palettes,
        hover swaps) is captured from ``self._theme`` here - see ."""
        built: list[SegmentedRowHandle] = []
        for group in self._groups:
            if not group.rows and group.title not in self._panels:
                continue
            category_index = len(self._content_pages)
            group_label = tl(group.title)
            if category_index >= len(self._nav_buttons):
                nav = _NavRailButton(group_label)
                nav.setObjectName("sw-set-nav")
                nav.setCheckable(True)
                nav.setMinimumHeight(38)
                nav.setAccessibleName(tl("{group} settings").format(group=group_label))
                nav.setAutoFillBackground(False)
                self._nav_group.addButton(nav, category_index)
                self._nav_buttons.append(nav)
                rail_layout = self._rail.layout()
                if isinstance(rail_layout, QVBoxLayout):
                    rail_layout.addWidget(nav)
                nav.clicked.connect(
                    lambda _checked=False, i=category_index: self._select_group(i)
                )

                pill = _NavRailButton(group_label, centered=True)
                pill.setObjectName("sw-set-cat-btn")
                pill.setCheckable(True)
                pill.setFixedHeight(32)
                pill.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                pill.setAccessibleName(tl("{group} settings").format(group=group_label))
                pill.setAutoFillBackground(False)
                self._compact_group.addButton(pill, category_index)
                self._compact_buttons.append(pill)
                self._compact_row.insertWidget(category_index, pill)
                pill.clicked.connect(
                    lambda _checked=False, i=category_index: self._select_group(i)
                )
            active = category_index == self._content.currentIndex()
            pal = self._nav_palette(self._theme, active=active)
            self._nav_buttons[category_index].setPalette(pal)
            self._compact_buttons[category_index].setPalette(pal)

            scroll = QScrollArea(self._content)
            scroll.setObjectName("sw-set-page-scroll")
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            scroll.setMinimumWidth(0)
            install_touch_scroll(scroll, horizontal=False, vertical=True)
            page = QWidget(scroll)
            page.setObjectName("sw-set-page")
            page.setMinimumWidth(0)
            page.setAutoFillBackground(True)
            page.setPalette(build_palette(self._theme))
            page_layout = QVBoxLayout(page)
            page_layout.setContentsMargins(8, 4, 8, 8)
            page_layout.setSpacing(12)

            heading = QLabel(group_label)
            heading.setObjectName("sw-set-group-ttl")
            heading.setAccessibleName(group_label)
            heading_font = heading.font()
            heading_font.setPixelSize(20)
            heading_font.setWeight(QFont.Weight.DemiBold)
            heading.setFont(heading_font)
            heading.setPalette(
                palette_with(
                    self._theme,
                    {QPalette.ColorRole.WindowText: colors_for(self._theme).window_text},
                )
            )
            page_layout.addWidget(heading)

            card = QFrame()
            card.setObjectName("sw-set-card")
            card.setFrameShape(QFrame.Shape.StyledPanel)
            card.setAutoFillBackground(True)
            card.setPalette(
                palette_with(
                    self._theme,
                    {QPalette.ColorRole.Window: colors_for(self._theme).base},
                )
            )
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(14, 6, 14, 6)
            card_layout.setSpacing(0)
            handles: list[SegmentedRowHandle] = []
            card_has_content = False
            author_leading = False
            if group.title == "General" and self._author_binding is not None:
                self._author_row = self._build_author_row()
                card_layout.addWidget(self._author_row)
                card_has_content = True
                author_leading = True
            leading_factory = self._leading_panels.get(group.title)
            if leading_factory is not None:
                if card_has_content and not author_leading:
                    divider = QFrame()
                    divider.setFrameShape(QFrame.Shape.HLine)
                    divider.setFrameShadow(QFrame.Shadow.Sunken)
                    divider.setObjectName("sw-set-divider")
                    card_layout.addWidget(divider)
                leading = leading_factory()
                self._leading_widgets[group.title] = leading
                card_layout.addWidget(leading)
                card_has_content = True
            for row in group.rows:
                if card_has_content:
                    divider = QFrame()
                    divider.setFrameShape(QFrame.Shape.HLine)
                    divider.setFrameShadow(QFrame.Shadow.Sunken)
                    divider.setObjectName("sw-set-divider")
                    card_layout.addWidget(divider)
                built_row = self._build_row(row)
                built.append(built_row)
                handles.append(built_row)
                card_layout.addWidget(built_row.wrap)
                card_has_content = True
            if card_layout.count():
                page_layout.addWidget(card)
            if group.title in self._panels:
                panel = self._panel_widgets.get(group.title)
                if panel is None:
                    panel = self._panels[group.title]()
                    self._panel_widgets[group.title] = panel
                page_layout.addWidget(panel)
            if any(row.id in self._defaults for row in group.rows) or (
                group.title == "General" and self._author_binding is not None
            ) or group.title in self._leading_panels or self._settings_fields(group.title):
                reset = QPushButton(tl("Reset to Defaults"))
                reset.setObjectName("sw-set-reset")
                reset.clicked.connect(lambda _checked=False, g=group: self._reset_group(g))
                page_layout.addWidget(reset, 0, Qt.AlignmentFlag.AlignLeft)
            page_layout.addStretch(1)
            scroll.setWidget(page)
            self._content_pages.append(scroll)
            self._searchable_pages.append((group, tuple(handles)))
            self._content.addWidget(scroll)

        self._no_matches = QLabel(tl("No matching settings"), self._content)
        self._no_matches.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._content.addWidget(self._no_matches)

        if self._nav_buttons:
            self._nav_buttons[0].setChecked(True)
            self._select_group(0)
        self._sync_compact_strip_extent()
        pin_text_ink_deep(self, theme=self._theme)
        return built

    def _reset_group(self, group: SettingsGroup) -> None:
        for row in group.rows:
            default = self._defaults.get(row.id)
            if default is not None and row.get() != default:
                row.set(default)
        if group.title == "General" and self._author_binding is not None:
            get_author, set_author = self._author_binding
            set_author(DEFAULT_AUTHOR_NAME)
            field = self._author_input
            if field is not None and shiboken6.isValid(field):
                with QSignalBlocker(field):
                    field.setText(resolve_author_name(get_author()))
        for fields in self._settings_fields(group.title):
            fields.reset_defaults()
        self.refresh_values()

    def _settings_fields(self, category: str) -> list[SettingsFields]:
        found: list[SettingsFields] = []
        for widget in (
            self._panel_widgets.get(category),
            self._leading_widgets.get(category),
        ):
            if isinstance(widget, SettingsFields):
                found.append(widget)
            elif widget is not None:
                found.extend(widget.findChildren(SettingsFields))
        return found

    def refresh_values(self) -> None:
        """Reflect changes made in another settings surface or editor control."""
        if self._author_binding is not None and self._author_input is not None:
            if shiboken6.isValid(self._author_input):
                with QSignalBlocker(self._author_input):
                    self._author_input.setText(
                        resolve_author_name(self._author_binding[0]())
                    )
        for row in self.rows:
            row.refresh()
        for category in set(self._panel_widgets) | set(self._leading_widgets):
            for fields in self._settings_fields(category):
                fields.refresh_values()

    def _build_author_row(self) -> QWidget:
        """Build the live Author Name input row on the General page."""
        assert self._author_binding is not None
        get_author, set_author = self._author_binding
        wrap = QWidget()
        wrap.setObjectName("sw-set-author-row")
        direction = (
            QBoxLayout.Direction.TopToBottom
            if self._last_narrow
            else QBoxLayout.Direction.LeftToRight
        )
        layout = QBoxLayout(direction, wrap)
        layout.setContentsMargins(2, 12, 2, 12)
        layout.setSpacing(16)
        self._row_layouts.append(layout)

        labels = QWidget()
        labels_layout = QVBoxLayout(labels)
        labels_layout.setContentsMargins(0, 0, 0, 0)
        labels_layout.setSpacing(4)
        label = QLabel(tl("Author name"))
        label.setObjectName("sw-set-row-lab")
        label.setWordWrap(True)
        label.setPalette(
            palette_with(
                self._theme,
                {QPalette.ColorRole.WindowText: colors_for(self._theme).window_text},
            )
        )
        lf = label.font()
        lf.setWeight(QFont.Weight.DemiBold)
        label.setFont(lf)
        hint = QLabel(tl("Shown on new comments and suggested edits."))
        hint.setObjectName("sw-set-row-hint")
        hint.setWordWrap(True)
        hint.setPalette(
            palette_with(
                self._theme,
                {QPalette.ColorRole.WindowText: colors_for(self._theme).placeholder_text},
            )
        )
        labels_layout.addWidget(label)
        labels_layout.addWidget(hint)
        layout.addWidget(labels, 1)

        field = QLineEdit(resolve_author_name(get_author()))
        field.setObjectName("sw-set-author-input")
        field.setPlaceholderText(tl("Your name"))
        field.setMaxLength(80)
        field.setPalette(
            palette_with(
                self._theme,
                {
                    QPalette.ColorRole.Base: tokens_for(self._theme).surface_card,
                    QPalette.ColorRole.Text: tokens_for(self._theme).ink_primary,
                    QPalette.ColorRole.PlaceholderText: tokens_for(
                        self._theme
                    ).placeholder_ink,
                },
            )
        )
        field.setFixedWidth(210)
        field.setMinimumHeight(30)
        self._author_input = field
        field.textChanged.connect(lambda text: set_author(text))
        layout.addWidget(field, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return wrap

    def _park_groups(self) -> None:
        """Remove old theme-specific pages without invalidating row handles."""
        for page in self._content_pages:
            page.hide()
            self._content.removeWidget(page)
            self._retired_pages.append(page)
        self._content_pages.clear()
        self._searchable_pages.clear()
        self._row_layouts.clear()
        self._leading_widgets.clear()
        self._author_row = None
        self._author_input = None
        self._grid_snapshots.clear()
        self._box_snapshots.clear()
        self._form_snapshots.clear()
        self._content.removeWidget(self._no_matches)
        self._no_matches.deleteLater()

    # -- lifecycle ----------------------------------------------------------

    @property
    def theme(self) -> ThemeName:
        """The theme this window's palettes were built for."""
        return self._theme

    def _apply_chrome_styles(self, theme: ThemeName) -> None:
        """Apply theme-coherent styling to Settings inputs and inner panels."""
        t = tokens_for(theme)
        pal = build_palette(theme)
        self.search_input.setPalette(
            palette_with(
                theme,
                {
                    QPalette.ColorRole.Base: t.surface_card,
                    QPalette.ColorRole.Text: t.ink_primary,
                    QPalette.ColorRole.PlaceholderText: t.placeholder_ink,
                },
            )
        )
        self.search_input.setStyleSheet(
            f"background: {t.surface_card}; color: {t.ink_primary}; "
            f"placeholder-text-color: {t.placeholder_ink}; "
            f"border: 1px solid {t.border_strong}; border-radius: 4px; padding: 4px 8px;"
        )
        self._compact_strip.horizontalScrollBar().setStyleSheet(
            _compact_strip_stylesheet(theme)
        )
        self._rail.setStyleSheet(
            f"QFrame#sw-set-rail {{ background: {t.surface_rail}; "
            f"border-right: 1px solid {t.border_subtle}; }}"
        )
        if self.shortcuts_button is not None:
            self.shortcuts_button.setPalette(pal)
            self.shortcuts_button.setStyleSheet(
                f"QPushButton {{ background: {t.surface_subtle}; color: {t.ink_primary}; "
                f"border: 1px solid {t.border_strong}; border-radius: 4px; padding: 4px 10px; }}"
                f"QPushButton:hover {{ background: {t.surface_hover}; }}"
            )
        self._content.setStyleSheet(
            f"QFrame#sw-set-card {{ background: {t.surface_card}; "
            f"border: 1px solid {t.border_subtle}; border-radius: 4px; }}"
            f"QFrame#sw-set-divider {{ background: {t.border_subtle}; "
            f"max-height: 1px; border: none; }}"
            f"QLineEdit, QPlainTextEdit, QComboBox {{ "
            f"background: {t.surface_card}; color: {t.ink_primary}; "
            f"placeholder-text-color: {t.placeholder_ink}; "
            f"border: 1px solid {t.border_strong}; border-radius: 4px; padding: 4px 8px; }}"
            f"QTableWidget {{ background: {t.surface_card}; color: {t.ink_primary}; "
            f"alternate-background-color: {t.surface_subtle}; gridline-color: {t.border_subtle}; "
            f"border: 1px solid {t.border_subtle}; border-radius: 4px; }}"
            f"QHeaderView::section {{ background: {t.surface_subtle}; color: {t.ink_secondary}; "
            f"border: none; border-bottom: 1px solid {t.border_strong}; "
            f"padding: 4px 6px; font-weight: 600; }}"
            f"QGroupBox {{ background: {t.surface_card}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_subtle}; border-radius: 6px; "
            f"margin-top: 8px; padding-top: 10px; }}"
            f"QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; "
            f"color: {t.ink_secondary}; font-weight: 600; }}"
            f"QCheckBox {{ color: {t.ink_primary}; background: transparent; }}"
            f"QLabel[role=\"folder-status\"] {{ color: {t.ink_secondary}; }}"
            f"QPushButton[swSettingsBtn=\"true\"], "
            f"QPushButton#sw-set-reset, QPushButton#sw-clear-recent-docs, "
            f"QPushButton#sw-set-folder, "
            f"QPushButton#sw-templates-folder-create, QPushButton#sw-templates-folder-open, "
            f"QPushButton#sw-mcp-copy-btn, QPushButton#sw-mcp-guide-btn {{ "
            f"background: {t.surface_subtle}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_strong}; border-radius: 4px; padding: 3px 10px; }}"
            f"QPushButton[swSettingsBtn=\"true\"]:hover, "
            f"QPushButton#sw-set-reset:hover, QPushButton#sw-clear-recent-docs:hover, "
            f"QPushButton#sw-set-folder:hover, "
            f"QPushButton#sw-templates-folder-create:hover, "
            f"QPushButton#sw-templates-folder-open:hover, "
            f"QPushButton#sw-mcp-copy-btn:hover, QPushButton#sw-mcp-guide-btn:hover {{ "
            f"background: {t.surface_hover}; }}"
            f"QPushButton[swSettingsBtn=\"true\"]:disabled, "
            f"QPushButton#sw-set-folder:disabled, "
            f"QPushButton#sw-templates-folder-create:disabled, "
            f"QPushButton#sw-templates-folder-open:disabled {{ "
            f"background: {t.surface_subtle}; color: {t.disabled_ink}; "
            f"border-color: {t.border_subtle}; }}"
            f"QPushButton#sw-set-seg-btn {{ background: {t.surface_subtle}; "
            f"color: {t.ink_primary}; border: 1px solid {t.border_strong}; "
            f"border-radius: 4px; padding: 4px 10px; }}"
            f"QPushButton#sw-set-seg-btn:hover {{ background: {t.surface_hover}; }}"
            f"QPushButton#sw-set-seg-btn:checked {{ background: {t.accent_fill}; "
            f"color: {t.accent_ink}; border-color: {t.accent_fill}; font-weight: 600; }}"
            f"QPushButton#sw-set-seg-btn:focus {{ border-color: {t.focus_ring}; }}"
            f"QComboBox#sw-set-combo QAbstractItemView {{ background: {t.surface_card}; "
            f"color: {t.ink_primary}; selection-background-color: {t.selection_fill}; "
            f"selection-color: {t.selection_ink}; outline: 0; }}"
        )

    def apply_theme(self, theme: ThemeName) -> None:
        if theme == self._theme:
            return
        self._theme = theme
        selected_index = max(self._content.currentIndex(), 0)
        saved_scrolls = [
            page.verticalScrollBar().value() if shiboken6.isValid(page) else 0
            for page in self._content_pages
        ]
        saved_compact_scroll = (
            self._compact_strip.horizontalScrollBar().value()
            if shiboken6.isValid(self._compact_strip)
            else 0
        )
        effective_w = self._effective_width()
        self._last_narrow = 0 < effective_w < SETTINGS_STACK_BREAKPOINT
        disable_updates = (
            not self.testAttribute(Qt.WidgetAttribute.WA_UpdatesDisabled)
            and self.updatesEnabled()
        )
        if disable_updates:
            self.setUpdatesEnabled(False)
        try:
            if self._sheet_controller is not None:
                self._sheet_controller.apply_theme(theme)
            self.setAutoFillBackground(True)
            self.setPalette(build_palette(theme))
            self._apply_chrome_styles(theme)
            self._rail.setPalette(
                palette_with(
                    theme, {QPalette.ColorRole.Window: colors_for(theme).alternate_base}
                )
            )
            self._content.setPalette(build_palette(theme))
            self._park_groups()
            self._panel_widgets.clear()
            self._leading_widgets.clear()
            self.rows = tuple(self._build_groups())
            self._select_group(min(selected_index, len(self._content_pages) - 1))
            self._filter_settings(self.search_input.text())
            self._sync_responsive_nav()
            _paint_done(self.done_button, theme)

            def _restore_scrolls() -> None:
                if not shiboken6.isValid(self):
                    return
                for idx, value in enumerate(saved_scrolls):
                    if idx < len(self._content_pages):
                        page = self._content_pages[idx]
                        if shiboken6.isValid(page):
                            bar = page.verticalScrollBar()
                            bar.setValue(max(bar.minimum(), min(bar.maximum(), value)))
                if shiboken6.isValid(self._compact_strip):
                    cbar = self._compact_strip.horizontalScrollBar()
                    cbar.setValue(
                        max(cbar.minimum(), min(cbar.maximum(), saved_compact_scroll))
                    )

            for page in self._content_pages:
                inner = page.widget()
                layout = inner.layout() if inner is not None else None
                if layout is not None:
                    layout.activate()
            _restore_scrolls()
            QTimer.singleShot(0, _restore_scrolls)
        finally:
            if disable_updates:
                self.setUpdatesEnabled(True)

    def _effective_width(self) -> int:
        if self._planned_width > 0:
            return self._planned_width
        if self.width() > 0:
            return self.width()
        if self._anchor is not None and self._anchor.width() > 0:
            return self._anchor.width()
        return SETTINGS_WINDOW_WIDTH

    def _available_rect(self) -> QRect:
        """Usable work area, intersected with a small visible host window."""
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            rect = screen.availableGeometry()
        else:  # pragma: no cover - headless Qt always has a screen
            rect = QRect(0, 0, 1024, 768)
        anchor = self._anchor
        if (
            anchor is not None
            and anchor.isVisible()
            and anchor.width() > 0
            and anchor.height() > 0
            and anchor.width() < SETTINGS_COMPACT_BREAKPOINT + 16
        ):
            anchor_rect = QRect(anchor.mapToGlobal(QPoint(0, 0)), anchor.size())
            inter = rect.intersected(anchor_rect)
            if inter.width() >= 200 and inter.height() >= 200:
                return inter
        return rect

    def _compact_mode_for_width(self, width: int) -> bool:
        if self._embedded:
            return True
        if 0 < width < SETTINGS_STACK_BREAKPOINT:
            return True
        if 0 < self._planned_width < SETTINGS_STACK_BREAKPOINT:
            return True
        if (
            self._anchor is not None
            and self._anchor.isVisible()
            and 0 < self._anchor.width() < SETTINGS_STACK_BREAKPOINT
        ):
            return True
        return False

    def _sync_compact_strip_extent(self) -> None:
        if not shiboken6.isValid(self._compact_host):
            return
        self._compact_row.invalidate()
        self._compact_host.adjustSize()
        width = max(
            self._compact_host.sizeHint().width(),
            self._compact_host.minimumSizeHint().width(),
            1,
        )
        self._compact_host.resize(
            width,
            48
            if (self._mobile_sheet or getattr(self, "_mobile_presentation", False))
            else 36,
        )

    def _swipe_page_delta(self, direction: int) -> None:
        """Switch settings categories from a horizontal content swipe."""
        if not self._mobile_sheet or not self._content_pages:
            return
        current = self._content.currentIndex()
        if current < 0 or current >= len(self._content_pages):
            return
        target = max(0, min(len(self._content_pages) - 1, current + direction))
        if target != current:
            self._select_group(target)

    def _install_mobile_page_gestures(self) -> None:
        """Attach vertical drag scrolling and horizontal page swipes."""
        for scroll in self._content_pages:
            if not shiboken6.isValid(scroll):
                continue
            install_touch_scroll(scroll)
            install_mobile_scroll_handlers(scroll)
            install_horizontal_swipe(scroll, self._mobile_swipe_filter)

    def _adapt_box_layout(self, layout: QBoxLayout, compact: bool) -> None:
        if layout.property("sw-keep-horizontal"):
            return
        key = id(layout)
        if compact:
            if key not in self._box_snapshots:
                if layout.direction() not in (
                    QBoxLayout.Direction.LeftToRight,
                    QBoxLayout.Direction.RightToLeft,
                ):
                    return
                self._box_snapshots[key] = (
                    layout,
                    layout.direction(),
                    layout.spacing(),
                    layout.contentsMargins(),
                )
            layout.setDirection(QBoxLayout.Direction.TopToBottom)
            layout.setSpacing(6)
            return
        snap = self._box_snapshots.pop(key, None)
        if snap is not None:
            snap_layout, direction, spacing, margins = snap
            if shiboken6.isValid(snap_layout):
                snap_layout.setDirection(direction)
                snap_layout.setSpacing(spacing)
                snap_layout.setContentsMargins(margins)

    def _adapt_grid_layout(self, layout: QGridLayout, compact: bool) -> None:
        key = id(layout)
        if compact:
            if key in self._grid_snapshots:
                return
            entries: list[tuple[QLayoutItem, int, int, int, int, Qt.AlignmentFlag]] = []
            while layout.count():
                pos = cast(tuple[int, int, int, int], layout.getItemPosition(0))
                row, column, row_span, column_span = pos
                item = layout.takeAt(0)
                if item is not None:
                    entries.append(
                        (
                            item,
                            row,
                            column,
                            row_span,
                            column_span,
                            cast(Qt.AlignmentFlag, item.alignment()),
                        )
                    )
            self._grid_snapshots[key] = (layout, entries)
            for index, (item, _r, _c, _rs, _cs, _align) in enumerate(entries):
                layout.addItem(item, index, 0, 1, 1)
            return
        snap = self._grid_snapshots.pop(key, None)
        if snap is None:
            return
        snap_layout, entries = snap
        if not shiboken6.isValid(snap_layout):
            return
        while snap_layout.count():
            snap_layout.takeAt(0)
        for item, row, column, row_span, column_span, alignment in entries:
            snap_layout.addItem(item, row, column, row_span, column_span, alignment)

    def _adapt_form_layout(self, layout: QFormLayout, compact: bool) -> None:
        key = id(layout)
        if compact:
            if key not in self._form_snapshots:
                self._form_snapshots[key] = (
                    layout,
                    layout.rowWrapPolicy(),
                    layout.fieldGrowthPolicy(),
                    layout.horizontalSpacing(),
                    layout.verticalSpacing(),
                )
            layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
            layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            layout.setHorizontalSpacing(6)
            layout.setVerticalSpacing(6)
            return
        snap = self._form_snapshots.pop(key, None)
        if snap is None:
            return
        snap_layout, wrap, growth, h_spacing, v_spacing = snap
        if shiboken6.isValid(snap_layout):
            snap_layout.setRowWrapPolicy(wrap)
            snap_layout.setFieldGrowthPolicy(growth)
            snap_layout.setHorizontalSpacing(h_spacing)
            snap_layout.setVerticalSpacing(v_spacing)

    def _adapt_layout_tree(self, layout: QLayout | None, compact: bool, seen: set[int]) -> None:
        if layout is None or id(layout) in seen:
            return
        seen.add(id(layout))
        if isinstance(layout, QGridLayout):
            self._adapt_grid_layout(layout, compact)
        elif isinstance(layout, QFormLayout):
            self._adapt_form_layout(layout, compact)
        elif isinstance(layout, QBoxLayout):
            self._adapt_box_layout(layout, compact)
        for index in range(layout.count()):
            item = layout.itemAt(index)
            if item is None:
                continue
            child_layout = item.layout()
            if child_layout is not None:
                self._adapt_layout_tree(child_layout, compact, seen)
            widget = item.widget()
            if widget is not None:
                if isinstance(widget, QTableWidget):
                    if compact:
                        widget.setMinimumWidth(0)
                        widget.setSizePolicy(
                            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
                        )
                self._adapt_layout_tree(widget.layout(), compact, seen)

    def _adapt_panels_for_width(self, compact: bool) -> None:
        for panel in (*self._panel_widgets.values(), *self._leading_widgets.values()):
            if shiboken6.isValid(panel):
                self._adapt_layout_tree(panel.layout(), compact, set())

    def _sync_footer_for_width(self, compact: bool, width: int) -> None:
        del width
        if self.shortcuts_button is not None:
            text = tl("Shortcuts")
            if self.shortcuts_button.text() != text:
                self.shortcuts_button.setText(text)
            needed = self.shortcuts_button.fontMetrics().horizontalAdvance(text) + 36
            self.shortcuts_button.setMinimumWidth(max(0, needed))
        self._foot_layout.setSpacing(6)

    def _is_mobile_presentation(self, width: int) -> bool:
        if self._mobile_sheet:
            return True
        if not self._embedded:
            return False
        probe_w = max(1, width if width > 0 else self.width())
        probe_h = max(1, self.height() if self.height() > 0 else 640)
        return is_mobile_viewport(probe_w, probe_h, self)

    def _sync_responsive_nav(self) -> None:
        w = self._effective_width()
        compact = self._compact_mode_for_width(w)
        narrow = 0 < w < SETTINGS_STACK_BREAKPOINT
        self._last_narrow = narrow
        mobile = self._is_mobile_presentation(w)
        self._mobile_presentation = mobile
        self._rail_scroll.setVisible(not compact)
        self._compact_strip.setVisible(compact)
        if mobile:
            self._compact_strip.setFixedHeight(60)
            self.search_input.setFixedHeight(44)
            if self.shortcuts_button is not None:
                self.shortcuts_button.setMinimumHeight(44)
            self.done_button.setMinimumHeight(44)
            for button in self._compact_buttons:
                button.setFixedHeight(44)
            self._install_mobile_page_gestures()
        else:
            self._compact_strip.setFixedHeight(54)
            self.search_input.setFixedHeight(28)
            if self.shortcuts_button is not None:
                self.shortcuts_button.setMinimumHeight(34)
            self.done_button.setMinimumHeight(36)
            for button in self._compact_buttons:
                button.setFixedHeight(32)
        self._compact_strip.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        margins = (
            (8, 4, 8, 6)
            if mobile
            else (
                (8, 6, 8, 6)
                if compact
                else ((8, 6, 8, 6) if self._embedded else (14, 12, 14, 10))
            )
        )
        self._root_layout.setContentsMargins(*margins)
        self._root_layout.setSpacing(6 if mobile else (8 if compact else 10))
        self._main_layout.setSpacing(6 if compact else 12)
        self._content.setMinimumWidth(0)
        self._content.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        for rl in self._row_layouts:
            keep_h = bool(rl.property("sw-keep-horizontal"))
            row_narrow = narrow and not keep_h
            row_dir = (
                QBoxLayout.Direction.TopToBottom
                if row_narrow
                else QBoxLayout.Direction.LeftToRight
            )
            if rl.direction() != row_dir:
                rl.setDirection(row_dir)
            rl.setSpacing(10 if keep_h else (4 if narrow else 12))
            rl.setContentsMargins(2, 5 if narrow else 6, 2, 5 if narrow else 6)
            if rl.count() >= 2:
                rl.setStretch(0, 0 if row_narrow else 1)
                last_index = rl.count() - 1
                rl.setStretch(last_index, 0)
                ctrl_item = rl.itemAt(last_index)
                if ctrl_item is not None:
                    h_align = (
                        Qt.AlignmentFlag.AlignLeft
                        if row_narrow
                        else Qt.AlignmentFlag.AlignRight
                    )
                    ctrl_item.setAlignment(h_align | Qt.AlignmentFlag.AlignVCenter)
        for scroll in self._content_pages:
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            page = scroll.widget()
            if page is None:
                continue
            page_layout = page.layout()
            if isinstance(page_layout, QVBoxLayout):
                page_layout.setContentsMargins(
                    *(
                        (2, 2, 2, 12)
                        if mobile
                        else ((2, 2, 2, 6) if compact else (6, 2, 6, 6))
                    )
                )
                page_layout.setSpacing(6 if mobile else 8)
            for card in page.findChildren(QFrame, "sw-set-card"):
                card_layout = card.layout()
                if isinstance(card_layout, QVBoxLayout):
                    card_layout.setContentsMargins(
                        *((8, 4, 8, 4) if compact else (12, 4, 12, 4))
                    )
        self._adapt_panels_for_width(narrow)
        self._sync_footer_for_width(compact, w)
        for combo in self._content.findChildren(QComboBox):
            configure_mobile_combo_popup(combo, mobile=mobile)
        if mobile:
            apply_mobile_touch_targets(self, 44)
            compact_mobile_typography(self)
        else:
            restore_mobile_typography(self)
        polish_surface_buttons(self)
        if compact:
            self._sync_compact_strip_extent()
            current = self._content.currentIndex()
            if 0 <= current < len(self._compact_buttons):
                self._compact_strip.ensureWidgetVisible(self._compact_buttons[current], 16, 0)

    def _select_group(self, index: int) -> None:
        """Show one category page and synchronize both category selectors."""
        if not 0 <= index < len(self._content_pages):
            return
        self._content.setCurrentIndex(index)
        for button_index, button in enumerate(self._nav_buttons):
            active = button_index == index
            pal = self._nav_palette(self._theme, active=active)
            button.setChecked(active)
            button.setPalette(pal)
            if button_index < len(self._compact_buttons):
                cbtn = self._compact_buttons[button_index]
                cbtn.setChecked(active)
                cbtn.setPalette(pal)
                if active and self._compact_strip.isVisible():
                    self._sync_compact_strip_extent()
                    self._compact_strip.ensureWidgetVisible(cbtn, 16, 0)

    @staticmethod
    def _group_description(title: str) -> str:
        """Return concise context for each built-in settings category."""
        if title == "Appearance":
            return "Choose the look and layout of your workspace."
        if title == "View":
            return "Control page guides, ruler units, scrolling, and editing aids."
        if title == "General":
            return "Configure author details, language, appearance, startup, and recent documents."
        if title == "Save":
            return "Configure save behavior, default format, and document privacy."
        return f"Configure {title.lower()} preferences."

    @staticmethod
    def _nav_palette(theme: ThemeName, *, active: bool) -> QPalette:
        """Paint a clear pill button and highlight the active selection crisply."""
        tok = tokens_for(theme)
        ground = tok.accent_subtle if active else tok.surface_card
        ink = tok.accent_text if active else tok.ink_primary
        edge = tok.accent_fill if active else tok.border_subtle
        return palette_with(
            theme,
            {
                QPalette.ColorRole.Window: ground,
                QPalette.ColorRole.Button: ground,
                QPalette.ColorRole.ButtonText: ink,
                QPalette.ColorRole.WindowText: ink,
                QPalette.ColorRole.Light: edge,
                QPalette.ColorRole.Midlight: tok.surface_hover,
                QPalette.ColorRole.Dark: tok.border_strong,
            },
        )

    @staticmethod
    def _segment_palette(theme: ThemeName, *, active: bool) -> QPalette:
        """Paint a selected option with restrained neutral slate and readable ink."""
        colors = colors_for(theme)
        tok = tokens_for(theme)
        ground = tok.accent_fill if active else colors.base
        ink = tok.accent_ink if active else colors.window_text
        return palette_with(
            theme,
            {
                QPalette.ColorRole.Window: ground,
                QPalette.ColorRole.Button: ground,
                QPalette.ColorRole.WindowText: ink,
                QPalette.ColorRole.ButtonText: ink,
                QPalette.ColorRole.Text: ink,
            },
        )

    def _build_row(self, row: SettingsSegmentedRow) -> SegmentedRowHandle:
        """Build a horizontal window row with accessible live radio segments."""
        wrap = QWidget()
        wrap.setObjectName("sw-set-row")
        opt_values = {str(val).lower() for val, _ in row.options}
        is_binary_toggle = len(row.options) == 2 and opt_values == {"on", "off"}
        direction = (
            QBoxLayout.Direction.TopToBottom
            if (self._last_narrow and not is_binary_toggle)
            else QBoxLayout.Direction.LeftToRight
        )
        layout = QBoxLayout(direction, wrap)
        if is_binary_toggle:
            layout.setProperty("sw-keep-horizontal", True)
        pad_y = 8 if is_binary_toggle else 12
        layout.setContentsMargins(2, pad_y, 2, pad_y)
        layout.setSpacing(10 if is_binary_toggle else 16)
        self._row_layouts.append(layout)

        labels = QWidget()
        labels.setMinimumWidth(0)
        labels_layout = QVBoxLayout(labels)
        labels_layout.setContentsMargins(0, 0, 0, 0)
        labels_layout.setSpacing(4)
        label = QLabel(row.label)
        label.setObjectName("sw-set-row-lab")
        label.setWordWrap(True)
        label.setPalette(
            palette_with(
                self._theme,
                {QPalette.ColorRole.WindowText: colors_for(self._theme).window_text},
            )
        )
        label_font = label.font()
        label_font.setWeight(QFont.Weight.DemiBold)
        label.setFont(label_font)
        labels_layout.addWidget(label)
        if row.hint:
            hint = QLabel(row.hint)
            hint.setObjectName("sw-set-row-hint")
            hint.setWordWrap(True)
            hint.setPalette(
                palette_with(
                    self._theme,
                    {QPalette.ColorRole.WindowText: colors_for(self._theme).placeholder_text},
                )
            )
            labels_layout.addWidget(hint)
        layout.addWidget(labels, 1)

        strip = QWidget()
        strip.setObjectName("sw-set-seg")
        strip.setProperty("role", "radiogroup")
        strip.setAccessibleName(row.label)
        strip.setAutoFillBackground(True)
        strip.setPalette(
            palette_with(
                self._theme,
                {
                    QPalette.ColorRole.Window: colors_for(self._theme).alternate_base,
                    QPalette.ColorRole.WindowText: colors_for(self._theme).window_text,
                },
            )
        )
        strip.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        strip_layout = QHBoxLayout(strip)
        strip_layout.setContentsMargins(3, 3, 3, 3)
        strip_layout.setSpacing(2)
        group = QButtonGroup(strip)
        group.setExclusive(True)
        buttons: list[QPushButton] = []
        use_combo = not is_binary_toggle and (
            row.presentation == "combo"
            or (row.presentation == "auto" and len(row.options) >= 3)
        )
        switch: _MaterialSwitch | None = None
        if is_binary_toggle:
            switch = _MaterialSwitch(self._theme, wrap)
            switch.setAccessibleName(row.label)
            switch.setAccessibleDescription(row.hint or row.label)
            switch.setToolTip(row.hint or row.label)
            current_on = str(row.get()).lower() == "on"
            switch.set_checked_immediate(current_on)

            def _on_switch_clicked(
                checked: bool = False, sw: _MaterialSwitch = switch
            ) -> None:
                del checked
                next_val = "on" if sw.isChecked() else "off"
                row.set(next_val)
                actual_on = str(row.get()).lower() == "on"
                with QSignalBlocker(sw):
                    sw.setChecked(actual_on)
                sw.setProperty("aria_checked", "true" if actual_on else "false")
                sw.setProperty("sw_value", "on" if actual_on else "off")
                sw.animate_to(actual_on)

            def _refresh_switch(sw: _MaterialSwitch = switch) -> None:
                actual_on = str(row.get()).lower() == "on"
                sw.set_checked_immediate(actual_on)

            switch.clicked.connect(_on_switch_clicked)
            layout.addWidget(
                switch, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
            strip.deleteLater()
            return SegmentedRowHandle(
                row_id=row.id,
                wrap=wrap,
                buttons=(cast(QPushButton, switch),),
                refresh=_refresh_switch,
            )
        combo: QComboBox | None = None
        if use_combo:
            combo = QComboBox(wrap)
            combo.setObjectName("sw-set-combo")
            combo.setAccessibleName(row.label)
            combo.setMinimumWidth(148)
            combo.setMinimumHeight(30)
            combo.setPalette(build_palette(self._theme))
            for value, option_label in row.options:
                combo.addItem(option_label, value)

        def refresh() -> None:
            current = row.get()
            for button in buttons:
                active = str(button.property("sw_value")) == current
                button.setProperty("active", bool(active))
                button.setProperty("aria_checked", "true" if active else "false")
                button.setChecked(active)
                button.setFocusPolicy(
                    Qt.FocusPolicy.StrongFocus if active else Qt.FocusPolicy.NoFocus
                )
                button.setPalette(self._segment_palette(self._theme, active=active))
                font = button.font()
                font.setWeight(QFont.Weight.DemiBold if active else QFont.Weight.Normal)
                button.setFont(font)
            if combo is not None:
                with QSignalBlocker(combo):
                    for idx in range(combo.count()):
                        if str(combo.itemData(idx)) == current:
                            combo.setCurrentIndex(idx)
                            break

        def pick(value: str) -> None:
            row.set(value)
            refresh()

        for value, option_label in row.options:
            button = QPushButton(option_label)
            button.setObjectName("sw-set-seg-btn")
            button.setCheckable(True)
            button.setProperty("sw_value", value)
            button.setAccessibleName(f"{row.label}: {option_label}")
            button.setAccessibleDescription(row.hint or row.label)
            button.setAutoFillBackground(False)
            button.setMinimumWidth(52 if len(row.options) > 2 else 78)
            button.setMinimumHeight(28)
            group.addButton(button)
            buttons.append(button)
            strip_layout.addWidget(button)
            button.clicked.connect(lambda _checked=False, v=value: pick(v))

        if combo is not None:
            combo.currentIndexChanged.connect(
                lambda idx, cb=combo: pick(str(cb.itemData(idx))) if idx >= 0 else None
            )

        final_buttons = tuple(buttons)
        for index, button in enumerate(final_buttons):
            button.installEventFilter(ArrowFilter(final_buttons, index, row.set, refresh))
        refresh()
        if combo is not None:
            strip.setVisible(False)
            layout.addWidget(strip)
            layout.addWidget(combo, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        else:
            layout.addWidget(strip, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return SegmentedRowHandle(
            row_id=row.id,
            wrap=wrap,
            buttons=final_buttons,
            refresh=refresh,
        )

    def _ensure_sheet_controller(self) -> BottomSheetController:
        if self._sheet_controller is None:
            self._sheet_controller = BottomSheetController(
                self,
                prefix="sw-set",
                title="Settings",
                theme=self._theme,
                on_dismiss=self.close_window,
                root_layout=self._root_layout,
                insert_index=0,
                min_hit_px=44,
            )
            self._sheet_controller.setParent(self)
        self._sheet_controller.apply_theme(self._theme)
        return self._sheet_controller

    def present(self) -> None:
        """Size, center and reveal - clamping cleanly on compact viewports."""
        avail = self._available_rect()
        avail_w = max(1, avail.width())
        avail_h = max(1, avail.height())
        self._available_width = avail_w
        self._available_height = avail_h
        layout = self.layout()
        mobile = not self._embedded and is_mobile_viewport(
            avail_w, avail_h, self._anchor
        )
        self._mobile_sheet = mobile
        compact = self._embedded or mobile or avail_w < SETTINGS_COMPACT_BREAKPOINT
        if mobile:
            controller = self._ensure_sheet_controller()
            controller.ensure_chrome()
            controller.prepare_window(True)
            gx, gy, gw, gh = bottom_sheet_geometry(
                (avail.x(), avail.y(), avail_w, avail_h),
                full_screen=True,
                bottom_inset=keyboard_bottom_inset(self),
            )
            self._planned_width = gw
            self.setMinimumWidth(0)
            self.setMaximumWidth(gw)
            self.setMaximumHeight(gh)
            self._sync_responsive_nav()
            if layout is not None:
                layout.activate()
            self.resize(gw, gh)
            self.move(gx, gy)
            self.show()
            self._planned_width = 0
            self._sync_responsive_nav()
            controller.last_geometry = (gx, gy, gw, gh)
            controller.after_show(animate=True)
            self.raise_()
            return
        if self._sheet_controller is not None:
            self._sheet_controller.prepare_window(False)
            self._sheet_controller.hide_chrome()
        if compact:
            self.setMinimumWidth(0)
            self.setMaximumWidth(avail_w)
            self.setMaximumHeight(max(200, avail_h))
            target_w = (
                min(SETTINGS_WINDOW_WIDTH, max(220, avail_w - _SETTINGS_SCREEN_MARGIN))
                if avail_w > 236
                else avail_w
            )
            self._planned_width = target_w
            self._sync_responsive_nav()
            if layout is not None:
                layout.activate()
            hint = self.sizeHint()
            natural_h = max(hint.height(), self.minimumSizeHint().height())
            max_h = max(200, avail_h - _SETTINGS_SCREEN_MARGIN)
            target_h = min(max(natural_h, min(720, max_h)), max_h)
            self.setMinimumWidth(0)
            self.resize(target_w, max(200, target_h))
        else:
            self._planned_width = SETTINGS_WINDOW_WIDTH
            self.setMinimumWidth(0)
            self.setMaximumWidth(max(SETTINGS_WINDOW_WIDTH, avail_w))
            self.setMaximumHeight(16777215)
            self._sync_responsive_nav()
            if layout is not None:
                layout.activate()
            hint = self.sizeHint()
            self.resize(
                SETTINGS_WINDOW_WIDTH, max(hint.height(), self.minimumSizeHint().height())
            )
        self.show()
        self._planned_width = 0
        self._sync_responsive_nav()
        # AFTER the show: a native window only learns its real frame (borders,
        # title bar) once the platform window exists, and the placement below
        # aligns FRAME edges. Nothing processes events in between, so the move
        # lands before the first paint.
        self._place_center()
        self._clamp_frame_to_available(avail)
        self.raise_()

    def _place_center(self) -> None:
        """Center on the available work area (the screen, or a visible narrow host)."""
        frame = self.frameGeometry()
        width, height = frame.width(), frame.height()
        avail = self._available_rect()
        left = avail.x() + (avail.width() - width) // 2
        top = avail.y() + (avail.height() - height) // 2
        self.move(left, top)

    def _clamp_frame_to_available(self, avail: QRect) -> None:
        margin = 4
        frame = self.frameGeometry()
        dx = 0
        dy = 0
        if frame.left() < avail.x() + margin:
            dx = avail.x() + margin - frame.left()
        elif frame.right() > avail.x() + avail.width() - 1 - margin:
            dx = avail.x() + avail.width() - 1 - margin - frame.right()
        if frame.top() < avail.y() + margin:
            dy = avail.y() + margin - frame.top()
        elif frame.bottom() > avail.y() + avail.height() - 1 - margin:
            dy = avail.y() + avail.height() - 1 - margin - frame.bottom()
        if dx or dy:
            self.move(self.x() + dx, self.y() + dy)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        self._sync_responsive_nav()

    def close_window(self) -> None:
        """Idempotent close - the surface is released and ``on_close`` runs once.
        The ``close`` closure ``create_dialog_shell`` builds, with 's
        hide in place of a deferred delete."""
        for category in set(self._panel_widgets) | set(self._leading_widgets):
            for fields in self._settings_fields(category):
                fields.flush()
        if self._embedded:
            if self._on_close is not None:
                self._on_close()
            return
        if self._closed:
            return
        self._closed = True
        if self._surface is not None:
            self._surface.release()
            self._surface = None
        self.hide()
        if self._on_close is not None:
            callback, self._on_close = self._on_close, None
            callback()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt API
        if event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Back):
            if self._mobile_sheet and not self._embedded:
                if event.key() == Qt.Key.Key_Back:
                    self.close_window()
                else:
                    handle_escape()
            else:
                handle_escape()
            event.accept()
            return
        super().keyPressEvent(event)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._sync_responsive_nav()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt API
        """A raw OS close (Alt+F4 / taskbar close) must release the surface too -
        the shell's own close hook, so ``has_open_surface()`` goes false on
        every close path."""
        super().closeEvent(event)
        self.close_window()


@dataclass(frozen=True, slots=True, kw_only=True)
class SettingsWindowOptions:
    """The build inputs - the dialog's options plus the three things only a real
    window has."""

    groups: tuple[SettingsGroup, ...]
    theme: ThemeName = "light"
    anchor: QWidget | None = None
    #: Runs once, on whichever close path wins.
    on_close: Callable[[], None] | None = None
    author_name: tuple[Callable[[], str], Callable[[str], object]] | None = None
    on_shortcuts: Callable[[], None] | None = None
    defaults: Mapping[str, str] = field(default_factory=dict)
    panels: Mapping[str, Callable[[], QWidget]] = field(default_factory=dict)
    leading_panels: Mapping[str, Callable[[], QWidget]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SettingsWindowHandle:
    """What the caller is handed back: the window, its rows and its button."""

    window: SettingsWindow
    done: QPushButton

    @property
    def dialog(self) -> QDialog:
        """The window itself - ``shell.dialog``'s counterpart."""
        return self.window

    @property
    def rows(self) -> tuple[SegmentedRowHandle, ...]:
        """The rows the window currently shows - a live theme pick rebuilds them, so this is
        read from the window rather than frozen."""
        return self.window.rows

    def row(self, row_id: str) -> SegmentedRowHandle | None:
        """The built row with this id, or ``None`` if its group was skipped."""
        return next((r for r in self.rows if r.row_id == row_id), None)

    def close(self) -> None:
        """Idempotent close (``SettingsWindow.close_window``)."""
        self.window.close_window()


def show_settings_window(o: SettingsWindowOptions) -> SettingsWindowHandle:
    window = SettingsWindow(o)
    window.present()
    return SettingsWindowHandle(window=window, done=window.done_button)
