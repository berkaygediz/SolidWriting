# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
# ruff: noqa: E501 - the ribbon titles keep the widths they were reviewed at.

"""The Design tab of the ribbon."""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Literal

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QScrollArea, QToolButton, QWidget

from solidwriting.editor.commands import (
    apply_page_setup,
    apply_paragraph_spacing_cmd,
    default_style_paragraphs,
    page_setup_at,
    set_char_style,
)
from solidwriting.model.document import PageBorderEdge, PageBorders
from solidwriting.ui.i18n import tl
from solidwriting.ui.icons import ICONS
from solidwriting.ui.mobile_sheet import install_touch_scroll
from solidwriting.ui.native_theme import ThemeName, resolve_theme_name
from solidwriting.ui.ribbon_widgets import MenuItem
from solidwriting.ui.ui_tokens import tokens_for

#: The model's ``PageBorderEdge["style"]`` union minus ``"none"`` - the same five
#: the page-layout dialog offers (``ui/page_layout.py`` ``BORDER_STYLES``).
PageBorderStyle = Literal["single", "double", "dashed", "dotted", "thick"]

BORDER_STYLES: tuple[PageBorderStyle, ...] = (
    "single",
    "double",
    "dashed",
    "dotted",
    "thick",
)

#: OOXML's page-colour swatch strip as ``(#rrggbb, label)`` - Office's standard
#: tints. Every select also offers a display-only "Custom".
PAGE_COLOURS: tuple[tuple[str, str], ...] = (
    ("#ffffff", "White"),
    ("#fff2cc", "Yellow"),
    ("#e2efda", "Green"),
    ("#deeaf6", "Blue"),
    ("#f2f2f2", "Grey"),
    ("#fbe5d6", "Orange"),
    ("#ead1dc", "Pink"),
)

#: ``(key, label, space_before_px, space_after_px)`` of the paragraph-spacing
#: gallery. "Default" is the app's own ``DEFAULT_PARA_STYLE`` (0 / 12); the
#: other entries are the usual Office steps around it.
PARAGRAPH_SPACING: tuple[tuple[str, str, float, float], ...] = (
    ("none", "No space", 0.0, 0.0),
    ("compact", "Compact", 0.0, 6.0),
    ("default", "Default", 0.0, 12.0),
    ("open", "Open", 12.0, 18.0),
    ("double", "Double", 24.0, 24.0),
)


def _boxed(style: PageBorderStyle) -> PageBorders:
    """The uniform four-edge box a "Box (style)" preset draws."""
    edge = PageBorderEdge(style=style, width_px=1.5, color="#000000")
    return PageBorders(
        offset_from="page",
        top=replace(edge),
        right=replace(edge),
        bottom=replace(edge),
        left=replace(edge),
    )


#: Preset key -> the box it applies, built once at import.
BORDER_BOXES: dict[str, PageBorders] = {style: _boxed(style) for style in BORDER_STYLES}

_COLOUR_KEYS = frozenset(value for value, _label in PAGE_COLOURS)
_SPACING_KEYS = frozenset(key for key, _label, _b, _a in PARAGRAPH_SPACING)


class _StyleSetCard(QToolButton):
    """Compact visual preview card for document formatting presets."""

    def __init__(
        self,
        title: str,
        accent: str,
        gap: int,
        theme: ThemeName = "light",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._card_title = title
        self._accent = accent
        self._gap = gap
        self._theme: ThemeName = theme
        self.setFixedSize(84, 58)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAutoRaise(True)
        self.setToolTip(f"Apply {title} spacing preset")
        self.setAccessibleName(title)

    def set_theme(self, theme: ThemeName) -> None:
        if self._theme != theme:
            self._theme = theme
            self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        win = self.window()
        raw_theme = win.property("sw_theme") if win is not None else None
        live_theme = (
            resolve_theme_name(raw_theme)
            if isinstance(raw_theme, str) and raw_theme
            else self._theme
        )
        tok = tokens_for(live_theme)
        rect = QRectF(1.5, 1.5, self.width() - 3.0, self.height() - 3.0)
        painter.setBrush(QColor(tok.surface_card))
        painter.setPen(QPen(QColor(tok.border_subtle), 1.0))
        painter.drawRoundedRect(rect, 3.0, 3.0)

        painter.setPen(QColor(tok.ink_primary))
        f_title = QFont(self.font())
        f_title.setPixelSize(10)
        f_title.setBold(True)
        painter.setFont(f_title)
        painter.drawText(QRectF(7, 4, self.width() - 14, 13), int(Qt.AlignmentFlag.AlignLeft), tl("Sample"))

        # Accent text is the card-safe accent ink; accent_ink is the inverse
        # colour for filled accent buttons and would be white-on-white here
        # on the light and warm-paper cards.
        painter.setPen(QColor(tok.accent_text))
        f_sub = QFont(self.font())
        f_sub.setPixelSize(8)
        painter.setFont(f_sub)
        painter.drawText(QRectF(7, 16, self.width() - 14, 11), int(Qt.AlignmentFlag.AlignLeft), tl("Heading 1"))

        pen = QPen(QColor(tok.border_strong), 1.1)
        painter.setPen(pen)
        y1 = 29
        y2 = y1 + 4 + min(4, self._gap)
        painter.drawLine(7, y1, self.width() - 12, y1)
        painter.drawLine(7, y2, self.width() - 20, y2)

        painter.setPen(QColor(tok.ink_muted))
        f_cap = QFont(self.font())
        f_cap.setPixelSize(10)
        painter.setFont(f_cap)
        painter.drawText(
            QRectF(3, self.height() - 16, self.width() - 6, 13),
            int(Qt.AlignmentFlag.AlignCenter),
            tl(self._card_title),
        )


class DesignTabMixin:
    """The Design tab: page background and document formatting."""

    def build_design_tab(self: Any, panel: QWidget) -> None:
        app = self.app
        combos: dict[str, Any] = {}

        def geometry() -> Any:
            return page_setup_at(app.runtime.state())

        def apply(mut: Any) -> None:
            app.runtime.dispatch(apply_page_setup(mut(geometry())))
            self.sync_design_controls()

        # Page Background - Keep group order for test_ribbon_design_tab.
        self.group(panel, "Page Background")
        self.big_btn(
            ICONS["pageBreak"],
            "Watermark",
            "Watermark",
            app.open_watermark_dialog,
            caret=True,
        )

        def pick_custom_color() -> None:
            cur = geometry().page_color_hex or "#ffffff"
            self.pick_color(cur, lambda hex_c: apply(lambda g: replace(g, page_color_hex=hex_c)))

        colour_box = self.select_menu(
            ICONS["shading"],
            "Page\nColor",
            "Page Colour",
            big=True,
            extra_items=lambda: [MenuItem(label="More Colours\u2026", on_click=pick_custom_color)],
        )
        combos["colour"] = colour_box
        self.opt(colour_box, "none", "No Colour")
        for value, label in PAGE_COLOURS:
            self.opt(colour_box, value, label)
        self.opt(colour_box, "custom", "Custom")

        def on_colour(value: Any) -> None:
            key = str(value or "none")
            if key == "custom" or key not in _COLOUR_KEYS | {"none"}:
                return
            colour = None if key == "none" else key
            apply(lambda g: replace(g, page_color_hex=colour))

        colour_box.currentIndexChanged.connect(
            lambda _index, box=colour_box: on_colour(box.currentData())
        )

        border_box = self.select_menu(
            ICONS["borders"],
            "Page\nBorders",
            "Page Borders",
            big=True,
            extra_items=lambda: [
                MenuItem(label="Page Setup Borders\u2026", on_click=self.open_page_layout)
            ],
        )
        combos["borders"] = border_box
        self.opt(border_box, "none", "None")
        for style in BORDER_STYLES:
            self.opt(border_box, style, f"Box ({style})")
        self.opt(border_box, "custom", "Custom")

        def on_borders(value: Any) -> None:
            key = str(value or "none")
            if key == "none":
                apply(lambda g: replace(g, page_borders=None))
                return
            borders = BORDER_BOXES.get(key)
            if borders is None:
                return
            apply(lambda g: replace(g, page_borders=borders))

        border_box.currentIndexChanged.connect(
            lambda _index, box=border_box: on_borders(box.currentData())
        )

        # Document Formatting - preset cards + spacing and font-theme menus.
        self.group(panel, "Document Formatting")
        design_gallery = QScrollArea(self.controls)
        design_gallery.setObjectName("rib-design-gallery")
        design_gallery.setWidgetResizable(True)
        design_gallery.setFrameShape(QFrame.Shape.NoFrame)
        design_gallery.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        design_gallery.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        design_gallery.setFixedHeight(74)
        design_gallery.setFixedWidth(366)
        design_row = QWidget(design_gallery)
        design_lay = QHBoxLayout(design_row)
        design_lay.setContentsMargins(2, 2, 2, 2)
        design_lay.setSpacing(6)
        design_lay.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        design_cards: list[_StyleSetCard] = []
        accent_hex = tokens_for(app.theme_name).accent_text
        for key, title, before, after, gap in (
            ("none", "No Space", 0.0, 0.0, 0),
            ("compact", "Compact", 0.0, 6.0, 2),
            ("default", "Default", 0.0, 12.0, 4),
            ("open", "Open", 12.0, 18.0, 6),
        ):
            card = _StyleSetCard(title, accent_hex, gap, app.theme_name, design_row)
            card.clicked.connect(
                lambda _c=False, b=before, a=after: (
                    app.runtime.dispatch(apply_paragraph_spacing_cmd(b, a)),
                    self.sync_design_controls(),
                )
            )
            design_lay.addWidget(card)
            design_cards.append(card)
            self.register(card, f"preset-{key}", title=f"Style set: {title}", is_button=False)
        design_gallery.setWidget(design_row)
        install_touch_scroll(design_gallery, horizontal=True, vertical=False)
        self._append(design_gallery)
        self._design_cards = design_cards

        prev = self.begin_col(spacing=2)
        spacing_box = self.select_menu(
            ICONS["lineSpacing"],
            "Paragraph Spacing",
            "Paragraph Spacing",
            big=False,
        )
        combos["spacing"] = spacing_box
        for key, label, _before, _after in PARAGRAPH_SPACING:
            self.opt(spacing_box, key, label)
        self.opt(spacing_box, "custom", "Custom")

        def on_spacing(value: Any) -> None:
            key = str(value or "custom")
            preset = next((p for p in PARAGRAPH_SPACING if p[0] == key), None)
            if preset is None:
                return
            _key, _label, before, after = preset
            app.runtime.dispatch(apply_paragraph_spacing_cmd(before, after))
            self.sync_design_controls()

        spacing_box.currentIndexChanged.connect(
            lambda _index, box=spacing_box: on_spacing(box.currentData())
        )

        def apply_font_theme(family: str) -> None:
            from solidwriting.model.position import DocPosition, DocSelection
            from solidwriting.model.text import iter_paragraphs

            sel = app.runtime.selection
            if sel is not None and not sel.is_collapsed:
                app.runtime.dispatch(set_char_style({"font_family": family}))
            else:
                paras = list(iter_paragraphs(app.runtime.doc))
                if paras:
                    first_p, last_p = paras[0], paras[-1]
                    end_off = sum(len(r.text) for r in last_p.runs)
                    app.set_selection(
                        DocSelection(DocPosition(first_p.id, 0), DocPosition(last_p.id, end_off))
                    )
                    app.runtime.dispatch(set_char_style({"font_family": family}))
                    if sel is not None:
                        app.set_selection(sel)
                app.set_char_style({"font_family": family})
            app.flash_status(f"Theme font applied: {family}")
            self.focus_editor()

        self.menu_btn(
            ICONS["textEffects"],
            "Theme Fonts",
            "Apply a document font theme to selected text",
            lambda: [
                MenuItem(label="Classic (Georgia)", on_click=lambda: apply_font_theme("Georgia")),
                MenuItem(label="Modern (Segoe UI)", on_click=lambda: apply_font_theme("Segoe UI")),
                MenuItem(label="Clean (Calibri)", on_click=lambda: apply_font_theme("Calibri")),
                MenuItem(label="Editorial (Cambria)", on_click=lambda: apply_font_theme("Cambria")),
            ],
            big=False,
        )
        self.end_col(prev)

        self._design_combos = combos
        self.sync_design_controls()

    def sync_design_controls(self: Any) -> None:
        """Point every Design control at the caret's section / body text."""
        for card in getattr(self, "_design_cards", ()):
            card.set_theme(self.app.theme_name)
        combos: dict[str, Any] | None = getattr(self, "_design_combos", None)
        if not combos:
            return

        geometry = page_setup_at(self.app.runtime.state())
        colour = geometry.page_color_hex
        if colour is None:
            colour_key = "none"
        else:
            lowered = str(colour).lower()
            colour_key = lowered if lowered in _COLOUR_KEYS else "custom"
        _design_set_current(combos["colour"], colour_key)
        _design_set_current(combos["borders"], _border_key(geometry.page_borders))
        _design_set_current(combos["spacing"], _spacing_key(self.app))


def _design_set_current(box: Any, value: Any) -> None:
    """Point a select at ``value`` without re-firing its change handler."""
    index = box.findData(value)
    if index < 0 or index == box.currentIndex():
        return
    box.blockSignals(True)
    box.setCurrentIndex(index)
    box.blockSignals(False)


def _border_key(borders: PageBorders | None) -> str:
    """The preset a border box came from, else ``"custom"`` (or ``"none"``)."""
    if borders is None:
        return "none"
    edges = (borders.top, borders.right, borders.bottom, borders.left)
    first = edges[0]
    if first is None:
        return "custom"
    for other in edges[1:]:
        if other is None or other.style != first.style:
            return "custom"
    return first.style if first.style in BORDER_STYLES else "custom"


def _spacing_key(app: Any) -> str:
    """The gallery preset every body paragraph already uses, else ``"custom"``."""
    paragraphs = default_style_paragraphs(app.runtime.doc)
    if not paragraphs:
        return "none"
    before = paragraphs[0].style.space_before_px
    after = paragraphs[0].style.space_after_px
    matched: str | None = None
    for preset_key, _label, want_before, want_after in PARAGRAPH_SPACING:
        if before == want_before and after == want_after:
            matched = preset_key
            break
    if matched is None:
        return "custom"
    for p in paragraphs[1:]:
        if p.style.space_before_px != before or p.style.space_after_px != after:
            return "custom"
    return matched


__all__ = [
    "BORDER_BOXES",
    "BORDER_STYLES",
    "PAGE_COLOURS",
    "PARAGRAPH_SPACING",
    "DesignTabMixin",
]
