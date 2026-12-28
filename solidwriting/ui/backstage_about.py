# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""In-app Backstage About page: legal notices, licenses, and contributors."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Final

from PySide6.QtCore import QSize, QSortFilterProxyModel, QStringListModel, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QFont, QIcon, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from solidwriting.resources import fonts_dir, icon_path
from solidwriting.ui.i18n import tl
from solidwriting.ui.icons import ICONS
from solidwriting.ui.mobile_sheet import install_touch_scroll
from solidwriting.ui.native_theme import ThemeName, palette_with
from solidwriting.ui.ribbon_widgets import set_control_icon
from solidwriting.ui.ui_tokens import (
    FONT_BODY,
    FONT_CAPTION,
    FONT_HEADING,
    FONT_TITLE,
    RADIUS_SM,
    SPACE_MD,
    SPACE_SM,
    UiTokens,
    tokens_for,
)

__all__ = [
    "APP_COPYRIGHT",
    "APP_DESCRIPTION",
    "APP_NAME",
    "BRAND_VERSION",
    "ISSUES_URL",
    "LICENSE_NAME",
    "LICENSE_URL",
    "PROJECT_URL",
    "THIRD_PARTY_LIBRARIES",
    "AboutPage",
    "app_version",
    "display_version",
    "legal_text",
]

APP_NAME: Final[str] = "SolidWriting"
BRAND_VERSION: Final[str] = "2026.12"
APP_DESCRIPTION: Final[str] = "Desktop and mobile word processor."
APP_COPYRIGHT: Final[str] = "Copyright 2026 Berkay Gediz and SolidWriting contributors"
APP_AUTHOR: Final[str] = "Berkay Gediz"
PROJECT_URL: Final[str] = "https://github.com/berkaygediz/SolidWriting"
ISSUES_URL: Final[str] = "https://github.com/berkaygediz/SolidWriting/issues"
LICENSE_NAME: Final[str] = "Apache License 2.0"
LICENSE_URL: Final[str] = "https://www.apache.org/licenses/LICENSE-2.0"

THIRD_PARTY_LIBRARIES: Final[tuple[tuple[str, str, str], ...]] = (
    ("PySide6-Essentials (Qt)", "LGPL-3.0", "UI framework, canvas painting, PDF"),
    ("unified-libs", "Apache-2.0", "Stdlib XML, OOXML, ODF, math, and text libs"),
    ("fontTools", "MIT", "OpenType metrics and glyph table parsing"),
    ("ReportLab", "BSD", "PDF layout and font embedding"),
    ("Pillow", "MIT-CMU", "Image support for PDF export"),
    ("uharfbuzz", "Apache-2.0", "Complex script text shaping (HarfBuzz: Old-MIT)"),
    ("charset-normalizer", "MIT", "Character encoding detection for PDF export"),
    ("Python runtime", "PSF-2.0", "Native artifacts runtime"),
    ("OpenSSL", "Apache-2.0", "Cryptography/TLS runtime in Python"),
    ("libffi", "MIT", "Foreign function runtime for _ctypes"),
    ("Unicode Character Database", "Unicode-3.0", "Segmentation and bidi tables"),
    (
        "Bundled fonts (15 families)",
        "OFL-1.1 / Bitstream Vera / GUST",
        "PDF export and UI fonts; see THIRD_PARTY_NOTICES.md",
    ),
    (
        "Microsoft VC++ / Universal CRT",
        "Microsoft Redistributable",
        "Native Windows runtime components",
    ),
)


def _project_root() -> Path:
    """Return the repository or source distribution root when available."""
    return Path(__file__).resolve().parents[2]


def app_version() -> str:
    """Return the SolidWriting version from the VERSION file or package metadata."""
    version_file = _project_root() / "VERSION"
    try:
        version = version_file.read_text(encoding="utf-8").strip()
    except OSError:
        version = ""
    if version:
        return version
    try:
        from importlib.metadata import PackageNotFoundError
        from importlib.metadata import version as metadata_version

        return metadata_version("solidwriting")
    except (PackageNotFoundError, ValueError):
        return "2.2.0"


def display_version() -> str:
    """Return branding and technical version string (e.g. '2026.12 (2.1.0)')."""
    ver = app_version()
    if BRAND_VERSION and BRAND_VERSION not in ver:
        return f"{BRAND_VERSION} ({ver})"
    return ver


def legal_text() -> str:
    """Return the bundled license and third-party notice texts."""
    root = _project_root()
    legal_parts: list[str] = []
    for legal_name in (
        "LICENSE",
        "NOTICE",
        "THIRD_PARTY_NOTICES.md",
        "COPYING",
        "COPYING.LESSER",
    ):
        legal_path = root / legal_name
        if legal_path.is_file():
            legal_parts.append(legal_path.read_text(encoding="utf-8", errors="replace"))
    return (
        "\n\n".join(legal_parts)
        if legal_parts
        else "Apache License, Version 2.0\nSee LICENSE and THIRD_PARTY_NOTICES.md."
    )


def _font_summary() -> tuple[int, int]:
    """Return the bundled font family-license count and TTF file count."""
    try:
        folder = fonts_dir()
        families = len(list(folder.glob("*-LICENSE.txt")))
        faces = len(list(folder.glob("*.ttf")))
    except OSError:
        return 11, 29
    return families or 11, faces or 29


def _style_card(frame: QFrame, theme: ThemeName, object_name: str) -> None:
    t = tokens_for(theme)
    frame.setObjectName(object_name)
    frame.setStyleSheet(
        f"QFrame#{object_name} {{ background: {t.surface_card}; "
        f"border: 1px solid {t.border_subtle}; border-radius: {RADIUS_SM}px; }}"
    )


def _set_label_palette(label: QLabel, theme: ThemeName, color: str) -> None:
    label.setPalette(palette_with(theme, {QPalette.ColorRole.WindowText: color}))


class _AboutTabPanel(QWidget):
    """Scroll-friendly tab panel whose labels wrap and shrink to the viewport."""

    def __init__(self, theme: ThemeName, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(12, 12, 12, 12)
        self._layout.setSpacing(10)

    @property
    def body(self) -> QVBoxLayout:
        return self._layout

    def add_heading(self, text: str, object_name: str = "") -> QLabel:
        t = tokens_for(self._theme)
        label = QLabel(text, self)
        if object_name:
            label.setObjectName(object_name)
        font = label.font()
        font.setPixelSize(FONT_HEADING)
        font.setWeight(QFont.Weight.DemiBold)
        label.setFont(font)
        label.setWordWrap(True)
        label.setMinimumWidth(0)
        label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        _set_label_palette(label, self._theme, t.ink_primary)
        self._layout.addWidget(label)
        return label

    def add_paragraph(
        self,
        text: str,
        *,
        object_name: str = "",
        muted: bool = False,
        rich_text: bool = False,
        open_external: bool = False,
    ) -> QLabel:
        t = tokens_for(self._theme)
        label = QLabel(text, self)
        if object_name:
            label.setObjectName(object_name)
        label.setWordWrap(True)
        label.setMinimumWidth(0)
        label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        if rich_text:
            label.setTextFormat(Qt.TextFormat.RichText)
            label.setOpenExternalLinks(open_external)
            label.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextBrowserInteraction
                if open_external
                else Qt.TextInteractionFlag.TextSelectableByMouse
            )
        else:
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        font = label.font()
        font.setPixelSize(FONT_BODY)
        label.setFont(font)
        _set_label_palette(label, self._theme, t.ink_muted if muted else t.ink_primary)
        self._layout.addWidget(label)
        return label

    def add_card(self, object_name: str) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame(self)
        _style_card(card, self._theme, object_name)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)
        self._layout.addWidget(card)
        return card, lay

    def add_compact_list_row(
        self,
        parent_layout: QVBoxLayout,
        title: str,
        body: str,
        *,
        badge: str | None = None,
        object_name: str = "sw-backstage-about-library-row",
        divider: bool = False,
    ) -> QFrame:
        t = tokens_for(self._theme)
        if divider:
            line = QFrame(self)
            line.setFrameShape(QFrame.Shape.HLine)
            line.setFixedHeight(1)
            line.setStyleSheet(f"background: {t.border_subtle}; border: none;")
            parent_layout.addWidget(line)
        row = QFrame(self)
        row.setObjectName(object_name)
        row.setMinimumWidth(0)
        row.setStyleSheet(f"QFrame#{object_name} {{ background: transparent; border: none; }}")
        lay = QVBoxLayout(row)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(8)
        name_lbl = QLabel(title, row)
        name_lbl.setWordWrap(True)
        name_lbl.setMinimumWidth(0)
        name_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        nf = name_lbl.font()
        nf.setPixelSize(FONT_BODY)
        nf.setWeight(QFont.Weight.DemiBold)
        name_lbl.setFont(nf)
        _set_label_palette(name_lbl, self._theme, t.ink_primary)
        top.addWidget(name_lbl, 1)
        if badge:
            lic_lbl = QLabel(badge, row)
            lic_lbl.setObjectName("sw-backstage-about-license-pill")
            lic_lbl.setAutoFillBackground(True)
            lic_lbl.setMargin(1)
            lf = lic_lbl.font()
            lf.setPixelSize(FONT_CAPTION - 1)
            lf.setWeight(QFont.Weight.DemiBold)
            lic_lbl.setFont(lf)
            lic_lbl.setPalette(
                palette_with(
                    self._theme,
                    {
                        QPalette.ColorRole.Window: t.accent_subtle,
                        QPalette.ColorRole.WindowText: t.accent_text,
                    },
                )
            )
            top.addWidget(lic_lbl, 0, Qt.AlignmentFlag.AlignTop)
        role_lbl = QLabel(body, row)
        role_lbl.setWordWrap(True)
        role_lbl.setMinimumWidth(0)
        role_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        rf = role_lbl.font()
        rf.setPixelSize(FONT_CAPTION)
        role_lbl.setFont(rf)
        _set_label_palette(role_lbl, self._theme, t.ink_muted)
        lay.addLayout(top)
        lay.addWidget(role_lbl)
        parent_layout.addWidget(row)
        return row


class AboutPage(QWidget):
    """In-app About page with structured tabs for product, people and notices."""

    def __init__(
        self,
        theme: ThemeName = "light",
        *,
        on_back: Callable[[], None] | None = None,
        compact: bool = False,
    ) -> None:
        super().__init__()
        self._theme = theme
        self._on_back = on_back
        self._compact = compact
        self._tab_buttons: list[QPushButton] = []
        self._tab_strip: QScrollArea | None = None
        self.setObjectName("sw-backstage-about")
        self.setMinimumWidth(0)
        self._root = QVBoxLayout(self)
        self._root.setSpacing(SPACE_MD)
        self._apply_margins()

        self._back_btn = QPushButton(tl("Back"), self)
        self._back_btn.setObjectName("sw-backstage-about-back")
        self._back_btn.setMinimumHeight(32)
        self._back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_control_icon(self._back_btn, ICONS["undo"], 14)
        self._back_btn.clicked.connect(lambda _c=False: self._go_back())
        self._root.addWidget(self._back_btn, 0, Qt.AlignmentFlag.AlignLeft)

        t = tokens_for(theme)
        title = QLabel(tl("About"), self)
        title.setObjectName("sw-backstage-about-title")
        title.setWordWrap(True)
        title.setMinimumWidth(0)
        title_font = title.font()
        title_font.setPixelSize(FONT_TITLE + 4)
        title_font.setWeight(QFont.Weight.Bold)
        title.setFont(title_font)
        _set_label_palette(title, theme, t.ink_primary)
        self._root.addWidget(title)

        self._tabs = QTabWidget(self)
        self._tabs.setObjectName("sw-backstage-about-tabs")
        self._tabs.setDocumentMode(True)
        self._tabs.setStyleSheet(self._tabs_stylesheet())

        self._tab_strip = self._build_tab_strip()
        self._root.addWidget(self._tab_strip)
        self._add_tabs()
        self._root.addWidget(self._tabs, 1)
        self.set_compact(compact)

    def _apply_margins(self) -> None:
        if self._compact:
            self._root.setContentsMargins(14, 10, 14, 12)
            self._root.setSpacing(SPACE_SM)
        else:
            self._root.setContentsMargins(28, 18, 28, 18)
            self._root.setSpacing(SPACE_MD)

    def _tabs_stylesheet(self) -> str:
        t: UiTokens = tokens_for(self._theme)
        return (
            f"QTabWidget#sw-backstage-about-tabs::pane {{ border: 1px solid {t.border_subtle}; "
            f"border-radius: {RADIUS_SM}px; background: {t.surface_window}; }}"
            f"QTabWidget#sw-backstage-about-tabs > QTabBar::tab {{ "
            f"background: {t.surface_subtle}; color: {t.ink_secondary}; "
            f"border: 1px solid {t.border_subtle}; border-bottom: none; "
            f"border-top-left-radius: {RADIUS_SM}px; border-top-right-radius: {RADIUS_SM}px; "
            "padding: 6px 14px; margin-right: 3px; }"
            f"QTabWidget#sw-backstage-about-tabs > QTabBar::tab:selected {{ "
            f"background: {t.surface_card}; color: {t.ink_primary}; font-weight: 600; "
            f"border-bottom: 2px solid {t.accent_fill}; }}"
            f"QTabWidget#sw-backstage-about-tabs > QTabBar::tab:hover {{ "
            f"background: {t.surface_hover}; }}"
        )

    def _build_tab_strip(self) -> QScrollArea:
        t = tokens_for(self._theme)
        strip = QScrollArea(self)
        strip.setObjectName("sw-backstage-about-tab-strip")
        strip.setFrameShape(QFrame.Shape.NoFrame)
        strip.setWidgetResizable(True)
        strip.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        strip.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        strip.setFixedHeight(58)
        host = QWidget(strip)
        host.setObjectName("sw-backstage-about-tab-host")
        host_lay = QHBoxLayout(host)
        host_lay.setContentsMargins(0, 0, 0, 0)
        host_lay.setSpacing(4)
        tab_qss = (
            f"QPushButton {{ background: {t.surface_subtle}; color: {t.ink_secondary}; "
            f"border: 1px solid {t.border_subtle}; border-radius: {RADIUS_SM}px; "
            "padding: 6px 14px; font-weight: 600; font-size: 12px; }"
            f"QPushButton:checked {{ background: {t.surface_card}; color: {t.ink_primary}; "
            f"border-bottom: 2px solid {t.accent_fill}; }}"
            f"QPushButton:hover {{ background: {t.surface_hover}; }}"
        )
        self._tab_labels: tuple[str, ...] = (
            tl("Legal notices"),
            tl("Licenses"),
            tl("Contributors"),
        )
        for index, label in enumerate(self._tab_labels):
            button = QPushButton(label, host)
            button.setObjectName("sw-backstage-about-tab-btn")
            bf = button.font()
            bf.setPixelSize(FONT_BODY)
            bf.setWeight(QFont.Weight.DemiBold)
            button.setFont(bf)
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.setMinimumHeight(44)
            label_w = button.fontMetrics().horizontalAdvance(label)
            button.setMinimumWidth(max(72, label_w + 34))
            button.setStyleSheet(tab_qss)
            button.clicked.connect(
                lambda _checked=False, idx=index: self._tabs.setCurrentIndex(idx)
            )
            host_lay.addWidget(button)
            self._tab_buttons.append(button)
        host_lay.addStretch(1)
        strip.setWidget(host)
        install_touch_scroll(strip, vertical=False, horizontal=True)
        self._tabs.currentChanged.connect(self._sync_tab_buttons)
        return strip

    def _sync_tab_buttons(self, index: int) -> None:
        for btn_index, button in enumerate(self._tab_buttons):
            button.setChecked(btn_index == index)
        if self._tab_strip is not None and 0 <= index < len(self._tab_buttons):
            self._tab_strip.ensureWidgetVisible(self._tab_buttons[index], 16, 0)

    def _go_back(self) -> None:
        if self._on_back is not None:
            self._on_back()

    def _add_tabs(self) -> None:
        self._tabs.addTab(self._build_legal_notices_tab(), tl("Legal notices"))
        self._tabs.addTab(self._build_licenses_tab(), tl("Licenses"))
        self._tabs.addTab(self._build_contributors_tab(), tl("Contributors"))
        self._tabs.setCurrentIndex(0)
        self._sync_tab_buttons(0)

    def _build_legal_notices_tab(self) -> QWidget:
        panel = _AboutTabPanel(self._theme, self._tabs)
        t = tokens_for(self._theme)
        card, card_lay = panel.add_card("sw-backstage-about-card")
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(14)
        icon_lbl = QLabel(card)
        icon_lbl.setObjectName("sw-backstage-about-icon")
        icon_lbl.setFixedSize(48, 48)
        icon_file = icon_path()
        if icon_file.is_file():
            pm = QIcon(str(icon_file)).pixmap(QSize(48, 48))
            if not pm.isNull():
                icon_lbl.setPixmap(pm)
        top.addWidget(icon_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(3)
        head_row = QHBoxLayout()
        head_row.setContentsMargins(0, 0, 0, 0)
        head_row.setSpacing(8)
        name_lbl = QLabel(APP_NAME, card)
        name_lbl.setObjectName("sw-backstage-about-name")
        nf = name_lbl.font()
        nf.setPixelSize(FONT_HEADING + 3)
        nf.setWeight(QFont.Weight.Bold)
        name_lbl.setFont(nf)
        _set_label_palette(name_lbl, self._theme, t.ink_primary)
        version_lbl = QLabel(display_version(), card)
        version_lbl.setObjectName("sw-backstage-about-version")
        version_lbl.setAutoFillBackground(True)
        vf = version_lbl.font()
        vf.setPixelSize(FONT_CAPTION)
        vf.setWeight(QFont.Weight.DemiBold)
        version_lbl.setFont(vf)
        version_lbl.setContentsMargins(6, 1, 6, 1)
        version_lbl.setPalette(
            palette_with(
                self._theme,
                {
                    QPalette.ColorRole.Window: t.accent_subtle,
                    QPalette.ColorRole.WindowText: t.accent_text,
                },
            )
        )
        head_row.addWidget(name_lbl)
        head_row.addWidget(version_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        head_row.addStretch(1)
        desc_lbl = QLabel(tl(APP_DESCRIPTION), card)
        desc_lbl.setObjectName("sw-backstage-about-description")
        desc_lbl.setWordWrap(True)
        desc_lbl.setMinimumWidth(0)
        desc_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        df = desc_lbl.font()
        df.setPixelSize(FONT_BODY)
        desc_lbl.setFont(df)
        _set_label_palette(desc_lbl, self._theme, t.ink_secondary)
        copy_lbl = QLabel(APP_COPYRIGHT, card)
        copy_lbl.setObjectName("sw-backstage-about-copyright")
        copy_lbl.setWordWrap(True)
        copy_lbl.setMinimumWidth(0)
        copy_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        cf = copy_lbl.font()
        cf.setPixelSize(FONT_CAPTION)
        copy_lbl.setFont(cf)
        _set_label_palette(copy_lbl, self._theme, t.ink_muted)
        text_col.addLayout(head_row)
        text_col.addWidget(desc_lbl)
        text_col.addWidget(copy_lbl)
        top.addLayout(text_col, 1)
        card_lay.addLayout(top)

        sep = QFrame(card)
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setFixedHeight(1)
        sep.setStyleSheet(f"background: {t.border_subtle}; border: none;")
        card_lay.addWidget(sep)
        link_qss = (
            f"QPushButton {{ background: {t.surface_subtle}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_subtle}; border-radius: {RADIUS_SM}px; "
            "padding: 5px 10px; font-size: 12px; font-weight: 500; }"
            f"QPushButton:hover {{ background: {t.surface_hover}; "
            f"border-color: {t.border_strong}; }}"
            f"QPushButton:focus {{ border-color: {t.focus_ring}; }}"
        )
        links_wrap = QWidget(card)
        links_wrap.setObjectName("sw-backstage-about-links")
        meta_row = QHBoxLayout(links_wrap)
        meta_row.setContentsMargins(0, 0, 0, 0)
        meta_row.setSpacing(8)
        for obj_name, icon_key, label_text, url in (
            ("sw-backstage-about-license", "", "Apache 2.0", LICENSE_URL),
            ("sw-backstage-about-github", "github", "GitHub", PROJECT_URL),
            ("sw-backstage-about-issues", "bug", "Issues", ISSUES_URL),
        ):
            link_btn = QPushButton(tl(label_text), links_wrap)
            link_btn.setObjectName(obj_name)
            link_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            link_btn.setToolTip(url)
            link_btn.setAccessibleName(f"{tl(label_text)} ({url})")
            link_btn.setMinimumHeight(30)
            lf = link_btn.font()
            lf.setPixelSize(FONT_CAPTION + 1)
            link_btn.setFont(lf)
            if icon_key:
                set_control_icon(link_btn, ICONS[icon_key], 14, ink=t.accent_text)
            link_btn.setStyleSheet(link_qss)
            link_btn.clicked.connect(
                lambda _checked=False, target=url: QDesktopServices.openUrl(QUrl(target))
            )
            meta_row.addWidget(link_btn)
        meta_row.addStretch(1)
        card_lay.addWidget(links_wrap)

        legal_card, legal_lay = panel.add_card("sw-backstage-about-legal-card")
        legal_title = QLabel(tl("Legal notices"), legal_card)
        ltf = legal_title.font()
        ltf.setPixelSize(FONT_HEADING)
        ltf.setWeight(QFont.Weight.DemiBold)
        legal_title.setFont(ltf)
        _set_label_palette(legal_title, self._theme, t.ink_primary)
        legal_lay.addWidget(legal_title)

        notices = QPlainTextEdit(legal_card)
        notices.setObjectName("sw-backstage-about-license-text")
        notices.setAccessibleName(tl("Legal notices"))
        notices.setReadOnly(True)
        notices.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        notices.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        mono = QFont("JetBrains Mono")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        mono.setPixelSize(FONT_CAPTION)
        notices.setFont(mono)
        notices.setPlainText(legal_text())
        notices.setMinimumHeight(280)
        notices.setMaximumHeight(540)
        notices.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        notices.setStyleSheet(
            f"QPlainTextEdit {{ background: {t.surface_subtle}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_subtle}; border-radius: {RADIUS_SM}px; "
            "padding: 10px; }"
        )
        install_touch_scroll(notices, vertical=True, horizontal=False)
        legal_lay.addWidget(notices)
        ship_note = QLabel(
            tl(
                "Full license and third-party notice files ship with SolidWriting as "
                "LICENSE, NOTICE, THIRD_PARTY_NOTICES.md, COPYING and COPYING.LESSER."
            ),
            legal_card,
        )
        ship_note.setWordWrap(True)
        ship_note.setMinimumWidth(0)
        ship_note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        snf = ship_note.font()
        snf.setPixelSize(FONT_CAPTION)
        ship_note.setFont(snf)
        _set_label_palette(ship_note, self._theme, t.ink_muted)
        legal_lay.addWidget(ship_note)
        panel.body.addStretch(1)
        return panel

    def _build_contributors_tab(self) -> QWidget:
        panel = _AboutTabPanel(self._theme, self._tabs)
        t = tokens_for(self._theme)
        card, card_lay = panel.add_card("sw-backstage-about-contributors-card")
        intro = QLabel(
            tl("SolidWriting is created and maintained by {author}.").format(
                author=APP_AUTHOR
            ),
            card,
        )
        intro.setObjectName("sw-backstage-about-contributors")
        intro.setWordWrap(True)
        intro.setMinimumWidth(0)
        _set_label_palette(intro, self._theme, t.ink_primary)
        card_lay.addWidget(intro)
        maintainer = QLabel(
            tl("Project maintainer: {author}").format(author=APP_AUTHOR),
            card,
        )
        maintainer.setObjectName("sw-backstage-about-maintainer")
        maintainer.setWordWrap(True)
        maintainer.setMinimumWidth(0)
        _set_label_palette(maintainer, self._theme, t.ink_muted)
        card_lay.addWidget(maintainer)

        search = QLineEdit(card)
        search.setObjectName("sw-backstage-about-contributors-search")
        search.setPlaceholderText(tl("Search contributors..."))
        search.setClearButtonEnabled(True)
        search.setMinimumHeight(30)
        search.setStyleSheet(
            f"QLineEdit {{ background: {t.surface_subtle}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_subtle}; border-radius: {RADIUS_SM}px; "
            "padding: 4px 8px; }"
        )
        card_lay.addWidget(search)

        known_entries = [APP_AUTHOR]
        model = QStringListModel(known_entries, panel)
        proxy = QSortFilterProxyModel(panel)
        proxy.setSourceModel(model)
        proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        search.textChanged.connect(proxy.setFilterFixedString)

        list_view = QListView(card)
        list_view.setObjectName("sw-backstage-about-contributors-list")
        list_view.setModel(proxy)
        list_view.setUniformItemSizes(True)
        list_view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        list_view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        list_view.setMinimumHeight(100)
        list_view.setMaximumHeight(220)
        list_view.setStyleSheet(
            f"QListView {{ background: {t.surface_card}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_subtle}; border-radius: {RADIUS_SM}px; "
            "padding: 2px; }"
            "QListView::item { padding: 8px 10px; }"
            f"QListView::item:selected {{ background: {t.selection_fill}; "
            f"color: {t.selection_ink}; }}"
        )
        install_touch_scroll(list_view, vertical=True, horizontal=False)
        card_lay.addWidget(list_view, 1)

        note = QLabel(
            tl(
                "Contributions are welcome through the project repository and issue tracker. "
                "The project follows the Contributor Covenant Code of Conduct, version 2.1."
            ),
            card,
        )
        note.setWordWrap(True)
        note.setMinimumWidth(0)
        nf = note.font()
        nf.setPixelSize(FONT_CAPTION)
        note.setFont(nf)
        _set_label_palette(note, self._theme, t.ink_muted)
        card_lay.addWidget(note)
        panel_lay = panel.layout()
        if isinstance(panel_lay, QVBoxLayout):
            panel_lay.addStretch(1)
        return panel

    def _build_licenses_tab(self) -> QWidget:
        panel = _AboutTabPanel(self._theme, self._tabs)
        t = tokens_for(self._theme)
        lib_card, lib_lay = panel.add_card("sw-backstage-about-libraries-card")
        lib_lay.setSpacing(2)
        lib_title = QLabel(tl("Third-party libraries"), lib_card)
        ltf = lib_title.font()
        ltf.setPixelSize(FONT_HEADING)
        ltf.setWeight(QFont.Weight.DemiBold)
        lib_title.setFont(ltf)
        _set_label_palette(lib_title, self._theme, t.ink_primary)
        lib_lay.addWidget(lib_title)
        for idx, (name, license_name, role) in enumerate(THIRD_PARTY_LIBRARIES):
            panel.add_compact_list_row(
                lib_lay,
                name,
                role,
                badge=license_name,
                object_name="sw-backstage-about-library-row",
                divider=(idx > 0),
            )

        data_card, data_lay = panel.add_card("sw-backstage-about-language-card")
        data_lay.setSpacing(2)
        data_title = QLabel(tl("Language and text data"), data_card)
        dtf = data_title.font()
        dtf.setPixelSize(FONT_HEADING)
        dtf.setWeight(QFont.Weight.DemiBold)
        data_title.setFont(dtf)
        _set_label_palette(data_title, self._theme, t.ink_primary)
        data_lay.addWidget(data_title)
        language_rows: tuple[tuple[str, str], ...] = (
            (
                tl("Unicode Character Database 17.0.0"),
                tl(
                    "Unicode License V3. Used for segmentation, bidi and text tables; "
                    "attribution is in NOTICE and THIRD_PARTY_NOTICES.md."
                ),
            ),
            (
                tl("Moby Hyphenator II"),
                tl(
                    "Public-domain word list compiled into the automatic hyphenation table "
                    "at unified_libs/hyphenation/hyph_data.py."
                ),
            ),
            (
                tl("Proofing dictionaries"),
                tl(
                    "Not bundled. Optional Hunspell-style .dic files are loaded from the "
                    "configured Dictionaries folder with no network access."
                ),
            ),
            (
                tl("Bundled fonts and licenses"),
                tl(
                    "{families} bundled families ({faces} TTF files) under SIL OFL 1.1 "
                    "ship with their license files in solidwriting/assets/fonts/. "
                    "See THIRD_PARTY_NOTICES.md."
                ).format(families=_font_summary()[0], faces=_font_summary()[1]),
            ),
        )
        for idx, (title, body) in enumerate(language_rows):
            panel.add_compact_list_row(
                data_lay,
                title,
                body,
                object_name="sw-backstage-about-language-row",
                divider=(idx > 0),
            )
        panel.body.addStretch(1)
        return panel

    def set_compact(self, compact: bool) -> None:
        """Apply the compact phone layout and show the scrollable tab strip."""
        self._compact = compact
        self._apply_margins()
        self._back_btn.setVisible(compact)
        if self._tab_strip is not None:
            self._tab_strip.setVisible(compact)
        if compact:
            self._tabs.tabBar().hide()
        else:
            self._tabs.tabBar().show()
        if compact:
            self._sync_tab_buttons(self._tabs.currentIndex())
