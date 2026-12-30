# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
r"""The panel holds a seeded input, a LaTeX/MathML mode toggle with its bidirectional
conversion, a template + symbol palette, an insert-at-caret entry, a Display/Inline toggle,
a live hint, a live preview (``current_equation`` + ``update`` - the same typesetter the page
uses), the panel lifecycle (close/Cancel/Insert-Apply/Escape + ``FloatingDialog``) and the
module-level ``equation_to_mathml_string``."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final, Literal

from PySide6.QtCore import QEvent, QObject, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPaintEvent, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QWidget,
)
from unified_libs.math.layout import MathBox, equation_box
from unified_libs.math.math_ast import MathEquation
from unified_libs.math.mathml.latex import latex_to_math
from unified_libs.math.mathml.parse import parse_mathml
from unified_libs.math.mathml.serialize import serialize_mathml
from unified_libs.math.mathml.to_latex import math_to_latex

from solidwriting.layout.clones import MATH_FONT_FAMILY
from solidwriting.layout.layout_tree import PlacedEquation
from solidwriting.layout.paint_math import paint_math_box_canvas
from solidwriting.ui.dialog_shell import (
    DialogShell,
    DialogShellOptions,
    create_dialog_shell,
    dialog_viewport_size,
)
from solidwriting.ui.mobile_sheet import install_touch_scroll, is_mobile_viewport
from solidwriting.ui.native_theme import (
    THEME_NAMES,
    ThemeName,
    colors_for,
    palette_with,
    scrollbar_stylesheet,
    theme_pick,
)
from solidwriting.ui.qt_canvas import QPainterPaintSurface
from solidwriting.ui.ui_tokens import accent_button_palette, tokens_for

__all__ = [
    "FAMILY",
    "FIX_ERROR",
    "LATEX_HINT",
    "LATEX_PLACEHOLDER",
    "MML_HINT",
    "MML_PLACEHOLDER",
    "PARSE_ERROR",
    "PREVIEW_INK",
    "PREVIEW_INK_DARK",
    "PREVIEW_SIZE",
    "SYMBOLS",
    "TEMPLATES",
    "EquationEditorHandle",
    "EquationEditorOptions",
    "EquationTemplate",
    "EquationPreview",
    "InputMode",
    "equation_to_mathml_string",
    "serialize_mathml",
    "show_equation_editor",
]

FAMILY: Final = MATH_FONT_FAMILY

PREVIEW_SIZE: Final = 26

#: The canvas element's default bitmap/style size the preview starts at
#: (a fresh element is 300x150 before the first successful ``update()``).
CANVAS_DEFAULT_W: Final = 300.0
CANVAS_DEFAULT_H: Final = 150.0

PARSE_ERROR: Final = "Could not parse: check the syntax."

FIX_ERROR: Final = "Fix the MathML before inserting."

InputMode = Literal["latex", "mathml"]

LATEX_PLACEHOLDER: Final = r"e.g.  \frac{-b \pm \sqrt{b^2-4ac}}{2a}"
MML_PLACEHOLDER: Final = "<math> … </math>"
LATEX_HINT: Final = (
    r"Type LaTeX math: \frac{}{}, ^{}, _{}, \sqrt{}, \sum, \int, \alpha, "
    r"\left( \right), \begin{bmatrix}…\end{bmatrix}. "
    "Click a template or symbol to insert."
)
MML_HINT: Final = (
    "Edit Presentation MathML directly: <mi> variables, <mn> numbers, "
    "<mo> operators, <mfrac>, <msup>, <msqrt>…"
)

PREVIEW_INK: Final = "#1a1a2e"
PREVIEW_INK_DARK: Final = "#e6e6e6"


def _preview_ink(theme: ThemeName) -> str:
    """Preview math ink that stays readable on the theme's preview well."""
    if theme == "light":
        return PREVIEW_INK
    if theme == "dark":
        return PREVIEW_INK_DARK
    return colors_for(theme).text

#: The panel body text ink (the dialog design's panel ``color``), per theme.
_PANEL_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}

#: The palette-button ground/ink/border and its hover pair, per theme.
_PALETTE_BTN_FILL: Final[dict[ThemeName, str]] = {
    theme: colors_for(theme).button for theme in THEME_NAMES
}
_PALETTE_BTN_TEXT: Final[dict[ThemeName, str]] = {
    theme: colors_for(theme).button_text for theme in THEME_NAMES
}
_PALETTE_BTN_BORDER: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_strong for theme in THEME_NAMES
}
_PALETTE_BTN_HOVER_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_hover for theme in THEME_NAMES
}
_PALETTE_BTN_HOVER_BORDER: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_strong for theme in THEME_NAMES
}

#: The textarea ground/ink/border, per theme.
_TA_FILL: Final[dict[ThemeName, str]] = {theme: colors_for(theme).base for theme in THEME_NAMES}
_TA_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}
_TA_BORDER: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_strong for theme in THEME_NAMES
}

#: The preview-well ground, per theme.
_PREV_WRAP_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_subtle for theme in THEME_NAMES
}

#: The hint ink and error ink, per theme.
_HINT_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_muted for theme in THEME_NAMES
}
_ERR_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).danger_ink for theme in THEME_NAMES
}

#: The foot ground, per theme.
_FOOT_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_card for theme in THEME_NAMES
}

#: The regular foot-button ground/ink/border, per theme.
_BTN_FILL: Final[dict[ThemeName, str]] = {theme: colors_for(theme).button for theme in THEME_NAMES}
_BTN_TEXT: Final[dict[ThemeName, str]] = {
    theme: colors_for(theme).button_text for theme in THEME_NAMES
}
_BTN_BORDER: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_strong for theme in THEME_NAMES
}

#: The primary-button ground and ink, per theme.
_PRIMARY_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_fill for theme in THEME_NAMES
}
_PRIMARY_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_ink for theme in THEME_NAMES
}

#: The dialog design's font ladder, in pixels (the panel is 13px).
_PANEL_FONT_PX = 13
_HINT_FONT_PX = 11
_ERR_FONT_PX = 12
_BTN_FONT_PX = 13
_PALETTE_BTN_FONT_PX = 14

@dataclass(frozen=True, slots=True)
class EquationTemplate:
    """One palette button: label + tooltip + per-mode snippet."""

    label: str
    title: str
    latex: str
    mml: str


TEMPLATES: Final[tuple[EquationTemplate, ...]] = (
    EquationTemplate(
        "x/y",
        "Fraction",
        r"\frac{}{}",
        "<mfrac><mrow></mrow><mrow></mrow></mfrac>",
    ),
    EquationTemplate(
        "x²",
        "Superscript",
        "^{}",
        "<msup><mrow></mrow><mrow></mrow></msup>",
    ),
    EquationTemplate(
        "xₙ",
        "Subscript",
        "_{}",
        "<msub><mrow></mrow><mrow></mrow></msub>",
    ),
    EquationTemplate(
        "√",
        "Square root",
        r"\sqrt{}",
        "<msqrt><mrow></mrow></msqrt>",
    ),
    EquationTemplate(
        "ⁿ√",
        "nth root",
        r"\sqrt[]{}",
        "<mroot><mrow></mrow><mrow></mrow></mroot>",
    ),
    EquationTemplate(
        "(◻)",
        "Parentheses",
        r"\left(\right)",
        '<mfenced open="(" close=")"><mrow></mrow></mfenced>',
    ),
    EquationTemplate(
        "∑",
        "Summation with limits",
        r"\sum_{}^{}",
        "<munderover><mo>∑</mo><mrow></mrow><mrow></mrow></munderover>",
    ),
    EquationTemplate(
        "∫",
        "Integral with limits",
        r"\int_{}^{}",
        "<munderover><mo>∫</mo><mrow></mrow><mrow></mrow></munderover>",
    ),
    EquationTemplate(
        "[ ]",
        "2×2 matrix",
        r"\begin{bmatrix} & \\ & \end{bmatrix}",
        (
            '<mfenced open="[" close="]"><mtable><mtr><mtd><mrow></mrow></mtd>'
            "<mtd><mrow></mrow></mtd></mtr><mtr><mtd><mrow></mrow></mtd>"
            "<mtd><mrow></mrow></mtd></mtr></mtable></mfenced>"
        ),
    ),
)

SYMBOLS: Final[tuple[str, ...]] = (
    "π", "∞", "±", "×", "÷", "≤", "≥", "≠", "≈", "→",
    "α", "β", "θ", "λ", "μ", "Σ", "Δ", "∂", "∇", "∈",
)

#: The serializer is imported at the top of this file rather than injected.
#: Both call sites read this module global at call time, so rebinding
#: ``equation_editor.serialize_mathml`` still substitutes an implementation.


def equation_to_mathml_string(eq: MathEquation) -> str:
    """Serialize an equation through the module global above."""
    return serialize_mathml(eq)


def _from_utf16(text: str, offset: int) -> int:
    """Map a UTF-16 offset to a Python string index.

    Both the original string slicing and Qt cursor positions count UTF-16
    units; Python ``str`` slices count code points.
    """
    if offset <= 0:
        return 0
    units = 0
    for i, ch in enumerate(text):
        if units >= offset:
            return i
        units += 2 if ord(ch) > 0xFFFF else 1
    return len(text)


def _to_utf16(text: str, index: int) -> int:
    """Return the UTF-16 offset of a Python string index.

    The inverse of :func:`_from_utf16`.
    """
    if index <= 0:
        return 0
    return sum(2 if ord(ch) > 0xFFFF else 1 for ch in text[:index])


class EquationPreview(QWidget):
    """The bitmap half of the preview.

    ``render_box`` is the synchronous paint (bitmap sized ``ceil(w * dpr)``,
    ``set_transform(dpr)``, clear, ``paint_math_box_canvas``); ``clear`` blanks
    the render (bitmap dropped, size kept); ``paintEvent`` blits the result.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        text_color: str = "#1a1a2e",
        max_width: float | None = None,
    ) -> None:
        super().__init__(parent)
        self._image: QImage | None = None
        # The typesetter paints this ink; the dark theme must switch it or the
        # equation would paint near-black on the darkened preview well.
        self._text_color = text_color
        # A fresh drawing surface is 300x150 and starts blank.
        initial_w = CANVAS_DEFAULT_W
        if max_width is not None:
            initial_w = max(40.0, min(CANVAS_DEFAULT_W, float(max_width)))
        self._surface_w = initial_w
        self._surface_h = CANVAS_DEFAULT_H
        self._max_width = max_width
        self._dpr = 1.0
        self.setFixedSize(round(initial_w), int(CANVAS_DEFAULT_H))

    @property
    def text_color(self) -> str:
        """The ink the typesetter paints with (light theme default)."""
        return self._text_color

    @property
    def image(self) -> QImage | None:
        """The last rendered bitmap (``None`` = blank / never rendered)."""
        return self._image

    @property
    def surface_size(self) -> tuple[float, float]:
        """The drawing surface width/height in fractional pixels."""
        return (self._surface_w, self._surface_h)

    @property
    def device_pixel_ratio(self) -> float:
        """The screen's device pixel ratio as of the last render."""
        return self._dpr

    def render_box(self, box: MathBox) -> None:
        """The success path of ``update()`` - size, then paint.

        (Named ``render_box`` - ``QWidget.render`` is taken by Qt.)
        """
        screen = self.screen() or QApplication.primaryScreen()
        dpr = float(screen.devicePixelRatio()) if screen is not None else 1.0
        pad = 14  # the preview padding
        w = max(40.0, box.width + 2 * pad)  # the 40px width clamp
        h = max(36.0, box.ascent + box.descent + 2 * pad)  # the 36px height clamp
        scale = 1.0
        if self._max_width is not None and w > self._max_width:
            scale = max(0.1, float(self._max_width) / w)
        image_w = w * scale
        image_h = h * scale
        image = QImage(
            math.ceil(image_w * dpr),
            math.ceil(image_h * dpr),
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        image.fill(QColor(0, 0, 0, 0))
        with QPainterPaintSurface(image) as ctx:
            ctx.set_transform(dpr * scale, 0, 0, dpr * scale, 0, 0)
            ctx.clear_rect(0, 0, w, h)
            paint_math_box_canvas(
                ctx,
                PlacedEquation(
                    box=box,
                    width=box.width,
                    height=box.ascent + box.descent,
                    baseline=box.ascent,
                ),
                pad,
                pad + box.ascent,
                FAMILY,
                self._text_color,  # the panel's text colour
            )
        self._image = image
        self._dpr = dpr
        self._surface_w = image_w
        self._surface_h = image_h
        # Canvas style width/height - fractional px round to whole Qt px.
        self.setFixedSize(round(image_w), round(image_h))
        self.update()

    def clear(self) -> None:
        """Blank the render so a parse failure doesn't show the previous
        result; the widget keeps its size."""
        self._image = None
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        super().paintEvent(event)
        if self._image is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawImage(QRectF(0.0, 0.0, self._surface_w, self._surface_h), self._image)
        painter.end()


@dataclass(frozen=True, slots=True, kw_only=True)
class EquationEditorOptions:

    #: The apply callback the panel hands the parsed equation to.
    on_apply: Callable[[MathEquation], None]
    #: Seed MathML when editing; empty for a fresh insert.
    initial_mathml: str | None = None
    #: Editing an existing equation: the button label becomes "Apply".
    editing: bool = False
    #: Display (block) vs inline; default true.
    initial_display: bool = True


@dataclass(frozen=True, slots=True, kw_only=True)
class EquationEditorHandle:

    shell: DialogShell
    input_radios: tuple[QRadioButton, QRadioButton]
    palette: QWidget
    template_buttons: tuple[QPushButton, ...]
    symbol_buttons: tuple[QPushButton, ...]
    mode_row: QWidget
    mode_radios: tuple[QRadioButton, ...]
    ta: QPlainTextEdit
    hint: QLabel
    prev_wrap: QWidget
    preview: EquationPreview
    err: QLabel
    cancel: QPushButton
    apply: QPushButton
    input_mode: Callable[[], InputMode]
    display_mode: Callable[[], bool]
    update: Callable[[], None]

    @property
    def dialog(self) -> QDialog:
        """The panel dialog (``shell.dialog``)."""
        return self.shell.dialog

    def close(self) -> None:
        """Idempotent close (``shell.close``)."""
        self.shell.close()


def _label_palette(theme: ThemeName, hexes: dict[ThemeName, str]) -> QPalette:
    """One text colour on the theme's own ground (labels fill nothing)."""
    return palette_with(theme, {QPalette.ColorRole.WindowText: theme_pick(hexes, theme)})


def _ta_palette(theme: ThemeName) -> QPalette:
    """The textarea: ground, ink and border."""
    border = theme_pick(_TA_BORDER, theme)
    return palette_with(
        theme,
        {
            QPalette.ColorRole.Window: theme_pick(_TA_FILL, theme),
            QPalette.ColorRole.Base: theme_pick(_TA_FILL, theme),
            QPalette.ColorRole.Text: theme_pick(_TA_TEXT, theme),
            QPalette.ColorRole.WindowText: theme_pick(_TA_TEXT, theme),
            QPalette.ColorRole.Light: border,
            QPalette.ColorRole.Mid: border,
            QPalette.ColorRole.Dark: border,
        },
    )


def _palette_button_palette(theme: ThemeName, *, hover: bool = False) -> QPalette:
    """One template/symbol button: the ground/ink/border pair,
    or its hover twin (ground and border) on ``hover``."""
    if hover:
        ground = theme_pick(_PALETTE_BTN_HOVER_FILL, theme)
        edge = theme_pick(_PALETTE_BTN_HOVER_BORDER, theme)
    else:
        ground = theme_pick(_PALETTE_BTN_FILL, theme)
        edge = theme_pick(_PALETTE_BTN_BORDER, theme)
    ink = theme_pick(_PALETTE_BTN_TEXT, theme)
    return palette_with(
        theme,
        {
            QPalette.ColorRole.Window: ground,
            QPalette.ColorRole.Button: ground,
            QPalette.ColorRole.WindowText: ink,
            QPalette.ColorRole.ButtonText: ink,
            QPalette.ColorRole.Light: edge,
            QPalette.ColorRole.Mid: edge,
            QPalette.ColorRole.Dark: edge,
        },
    )


def _button_palette(theme: ThemeName, *, primary: bool) -> QPalette:
    """One foot button: the regular button or its primary twin."""
    if primary:
        return accent_button_palette(theme)
    ground, ink, edge = (
        theme_pick(_BTN_FILL, theme),
        theme_pick(_BTN_TEXT, theme),
        theme_pick(_BTN_BORDER, theme),
    )
    return palette_with(
        theme,
        {
            QPalette.ColorRole.Window: ground,
            QPalette.ColorRole.Button: ground,
            QPalette.ColorRole.WindowText: ink,
            QPalette.ColorRole.ButtonText: ink,
            QPalette.ColorRole.Text: ink,
            QPalette.ColorRole.Light: edge,
            QPalette.ColorRole.Mid: edge,
            QPalette.ColorRole.Dark: edge,
        },
    )


class _HoverSwap(QObject):
    """Swap one widget between its rest and its hover palette.

    Qt has no hover palette role, so the widget carries two palettes and
    swaps between them on ``Enter`` and ``Leave``, the same shape the context
    menu uses for its rows.
    """

    def __init__(self, widget: QWidget, rest: QPalette, hover: QPalette) -> None:
        super().__init__(widget)
        self._widget = widget
        self._rest = rest
        self._hover = hover
        widget.installEventFilter(self)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        del obj
        etype = event.type()
        if etype == QEvent.Type.Enter:
            self._widget.setPalette(self._hover)
            self._widget.setAutoFillBackground(True)
            return False
        if etype == QEvent.Type.Leave:
            self._widget.setPalette(self._rest)
            self._widget.setAutoFillBackground(False)
            return False
        return False


def _radio(label: str, *, bold: bool, theme: ThemeName) -> QRadioButton:
    """One radio of the two toggle rows.
    ``bold`` is the input-mode row's ``font-weight:600`` (the mode row has no
    weight). 11 px is the hint size the labels inherit; ``cursor:pointer`` is
    set on both rows."""
    radio = QRadioButton(label)
    font = radio.font()
    font.setPixelSize(_HINT_FONT_PX)  # the hint size the toggle labels inherit
    if bold:
        font.setWeight(QFont.Weight.DemiBold)  # the input-mode labels only
    radio.setFont(font)
    radio.setCursor(Qt.CursorShape.PointingHandCursor)
    radio.setPalette(_label_palette(theme, _PANEL_TEXT))
    return radio


def show_equation_editor(
    o: EquationEditorOptions, *, theme: ThemeName = "light"
) -> EquationEditorHandle:
    # --- seed the input ------------------------------------------------------
    # LaTeX is the friendly default for new AND existing equations; if
    # converting the stored MathML fails, show the raw MathML.
    input_mode: InputMode = "latex"
    seed_text = ""
    if o.initial_mathml:
        try:
            seed_text = math_to_latex(parse_mathml(o.initial_mathml).root)
        except Exception:
            seed_text = o.initial_mathml
            input_mode = "mathml"
    display_mode = o.initial_display

    # --- panel shell ---------------------------------------------------------
    shell = create_dialog_shell(  # backdrop/floating helper
        DialogShellOptions(
            prefix="sw-eqe",
            title="Edit equation" if o.editing else "Insert equation",
            width=520,  # panel width
            head_gap=6,  # the head gap
            body_gap=10,  # the body gap
            foot_gap=8,  # the foot gap
            surface_kind="overlay",  # the panel never evicts
            theme=theme,
            mobile_fullscreen=True,
        )
    )
    shell.body_layout.setContentsMargins(12, 12, 12, 12)  # the body padding
    shell.foot_layout.setContentsMargins(12, 10, 12, 10)  # the foot padding
    panel_font = shell.dialog.font()
    panel_font.setPixelSize(_PANEL_FONT_PX)  # the panel font
    shell.dialog.setFont(panel_font)

    # --- input-mode row ------------------------------------------------------
    input_row = QWidget()
    input_row.setObjectName("sw-eqe-hint")
    input_lay = QHBoxLayout(input_row)
    input_lay.setContentsMargins(0, 0, 0, 0)
    input_lay.setSpacing(14)  # the radio gap
    latex_radio = _radio("LaTeX", bold=True, theme=theme)
    mml_radio = _radio("MathML", bold=True, theme=theme)
    latex_radio.setChecked(input_mode == "latex")
    mml_radio.setChecked(input_mode == "mathml")
    input_lay.addWidget(latex_radio)
    input_lay.addWidget(mml_radio)

    # --- textarea ------------------------------------------------------------
    ta = QPlainTextEdit()
    ta.setObjectName("sw-eqe-ta")
    ta.setMinimumHeight(120)  # the textarea min-height (no resize:vertical)
    ta_font = QFont("Consolas")  # the textarea font
    ta_font.setPixelSize(12)
    ta.setFont(ta_font)
    ta.setPalette(_ta_palette(theme))  # the textarea ground/ink/border
    sb = scrollbar_stylesheet(theme)
    ta.verticalScrollBar().setStyleSheet(sb)
    ta.horizontalScrollBar().setStyleSheet(sb)
    install_touch_scroll(ta)
    ta.setPlainText(seed_text)
    ta.setPlaceholderText(
        LATEX_PLACEHOLDER if input_mode == "latex" else MML_PLACEHOLDER
    )

    # --- palette -------------------------------------------------------------
    palette = QWidget()
    palette.setObjectName("sw-eqe-palette")
    palette_lay = QGridLayout(palette)  # wraps at 9 columns
    palette_lay.setContentsMargins(0, 0, 0, 0)
    palette_lay.setSpacing(4)  # the palette gap

    def _palette_button(text: str) -> QPushButton:
        """One template/symbol button in the palette chrome."""
        btn = QPushButton(text)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        rest = _palette_button_palette(theme)
        btn.setPalette(rest)
        btn.setAutoFillBackground(True)
        btn_font = btn.font()  # the palette-button size
        btn_font.setPixelSize(_PALETTE_BTN_FONT_PX)
        btn.setFont(btn_font)
        _HoverSwap(btn, rest, _palette_button_palette(theme, hover=True))
        return btn

    view_w, view_h = dialog_viewport_size(shell.dialog)
    compact_palette = is_mobile_viewport(view_w, view_h, shell.dialog)
    template_columns = 4 if compact_palette else len(TEMPLATES)
    symbol_columns = 4 if compact_palette else 9

    template_buttons: list[QPushButton] = []
    for i, tpl in enumerate(TEMPLATES):
        btn = _palette_button(tpl.label)
        btn.setToolTip(tpl.title)
        btn.setMinimumWidth(30)  # the palette-button min-width
        if compact_palette:
            btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        btn.clicked.connect(
            lambda _c=False, t=tpl: insert_at_caret(
                t.latex if input_mode == "latex" else t.mml
            )
        )
        if compact_palette:
            palette_lay.addWidget(
                btn, i // template_columns, i % template_columns
            )
        else:
            palette_lay.addWidget(btn, 0, i)
        template_buttons.append(btn)
    symbol_buttons: list[QPushButton] = []
    template_rows = (
        (len(TEMPLATES) + template_columns - 1) // template_columns
        if compact_palette
        else 1
    )
    for j, sym in enumerate(SYMBOLS):
        btn = _palette_button(sym)
        btn.setToolTip(f"Insert {sym}")
        btn.setMinimumWidth(30)  # the palette-button min-width
        if compact_palette:
            btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        btn.clicked.connect(
            lambda _c=False, s=sym: insert_at_caret(
                s if input_mode == "latex" else f"<mo>{s}</mo>"
            )
        )
        if compact_palette:
            palette_lay.addWidget(
                btn,
                template_rows + j // symbol_columns,
                j % symbol_columns,
            )
        else:
            palette_lay.addWidget(btn, 1 + j // 9, j % 9)
        symbol_buttons.append(btn)

    # --- display/inline row --------------------------------------------------
    mode_row = QWidget()
    mode_row.setObjectName("sw-eqe-hint")
    mode_lay = QHBoxLayout(mode_row)
    if compact_palette:
        mode_lay.setDirection(QBoxLayout.Direction.TopToBottom)
    mode_lay.setContentsMargins(0, 0, 0, 0)
    mode_lay.setSpacing(14)  # the radio gap
    mode_radios: tuple[QRadioButton, ...] = ()
    if not o.editing:  # hidden when editing (kind fixed by the click)
        display_radio = _radio("Display (own line)", bold=False, theme=theme)
        inline_radio = _radio("Inline (in text)", bold=False, theme=theme)
        display_radio.setChecked(display_mode)
        inline_radio.setChecked(not display_mode)
        mode_lay.addWidget(display_radio)
        mode_lay.addWidget(inline_radio)
        mode_radios = (display_radio, inline_radio)

    # --- hint ----------------------------------------------------------------
    hint = QLabel()
    hint.setObjectName("sw-eqe-hint")
    hint.setWordWrap(True)  # a wrapping div became a word-wrapping label
    hint_font = hint.font()  # the hint size
    hint_font.setPixelSize(_HINT_FONT_PX)
    hint.setFont(hint_font)
    hint.setPalette(_label_palette(theme, _HINT_TEXT))

    # --- preview well + error line ------------------------------------------
    prev_wrap = QWidget()
    prev_wrap.setObjectName("sw-eqe-prevwrap")
    prev_wrap.setMinimumHeight(64)  # the preview-well min-height
    prev_wrap.setPalette(
        palette_with(theme, {QPalette.ColorRole.Window: theme_pick(_PREV_WRAP_FILL, theme)})
    )
    prev_wrap.setAutoFillBackground(True)  # the preview-well ground
    prev_lay = QHBoxLayout(prev_wrap)
    prev_lay.setContentsMargins(8, 8, 8, 8)  # the preview-well padding
    prev_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
    preview = EquationPreview(
        text_color=_preview_ink(theme),
        max_width=(
            float(max(160, view_w - 72)) if compact_palette else None
        ),
    )
    prev_lay.addWidget(preview)
    err = QLabel()
    err.setObjectName("sw-eqe-err")
    err.setWordWrap(True)  # a wrapping div became a word-wrapping label
    err_font = err.font()  # the error size
    err_font.setPixelSize(_ERR_FONT_PX)
    err.setFont(err_font)
    err.setPalette(_label_palette(theme, _ERR_TEXT))

    # --- body (input row, palette, mode row, textarea, hint, well, error) ----
    shell.body_layout.addWidget(input_row)
    shell.body_layout.addWidget(palette)
    shell.body_layout.addWidget(mode_row)
    shell.body_layout.addWidget(ta)
    shell.body_layout.addWidget(hint)
    shell.body_layout.addWidget(prev_wrap)
    shell.body_layout.addWidget(err)

    # --- foot - the shell's stretch IS the justify-end twin ------------------
    cancel = QPushButton("Cancel")
    apply_btn = QPushButton("Apply" if o.editing else "Insert")
    apply_btn.setProperty("primary", True)
    foot_rest = palette_with(
        theme, {QPalette.ColorRole.Window: theme_pick(_FOOT_FILL, theme)}
    )
    shell.foot.setPalette(foot_rest)
    shell.foot.setAutoFillBackground(True)  # the foot ground
    for btn, primary in ((cancel, False), (apply_btn, True)):
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setPalette(_button_palette(theme, primary=primary))
        btn.setAutoFillBackground(True)
        btn_font = btn.font()  # the foot-button size
        btn_font.setPixelSize(_BTN_FONT_PX)
        if primary:  # the primary's font-weight:600
            btn_font.setWeight(QFont.Weight.DemiBold)
        btn.setFont(btn_font)
    shell.foot_layout.addWidget(cancel)
    shell.foot_layout.addWidget(apply_btn)

    # --- live preview --------------------------------------------------------

    def current_equation() -> MathEquation | None:
        xml = ta.toPlainText().strip()
        if not xml:
            return None
        try:
            # Display comes from the TOGGLE, not the parsed MathML attr.
            root = latex_to_math(xml) if input_mode == "latex" else parse_mathml(xml).root
            return MathEquation(root=root, display=display_mode)
        except Exception:  # the tolerant parsers keep this unreachable
            return None

    def update_hint() -> None:
        hint.setText(LATEX_HINT if input_mode == "latex" else MML_HINT)

    def update() -> None:
        eq = current_equation()
        if eq is None:
            # No equation: the parse-error line.
            err.setText(PARSE_ERROR)
            preview.clear()  # drop the stale render
            return
        err.setText("")
        try:
            box = equation_box(eq, FAMILY, PREVIEW_SIZE)
            preview.render_box(box)  
        except Exception as exc:
            err.setText(f"Render error: {exc}")

    def insert_at_caret(text: str) -> None:
        whole = ta.toPlainText()
        cursor = ta.textCursor()
        # UTF-16: slice indices and Qt cursor offsets are UTF-16 units.
        start = _from_utf16(whole, cursor.selectionStart())
        end = _from_utf16(whole, max(cursor.position(), cursor.anchor()))
        new_text = whole[:start] + text + whole[end:]
        # Caret inside the first empty {} / <mrow> hole.
        hole = text.find("{}") if input_mode == "latex" else text.find("></")
        caret = start + hole + 1 if hole >= 0 else start + len(text)
        ta.setPlainText(new_text)  # fires textChanged
        placed = ta.textCursor()
        placed.setPosition(_to_utf16(new_text, caret))
        ta.setTextCursor(placed)
        ta.setFocus()
        update()

    def on_input_mode(checked: bool, val: InputMode) -> None:
        nonlocal input_mode
        if not checked or input_mode == val:
            return
        # Convert the current content into the new representation so switching
        # views never loses or corrupts the equation.
        text = ta.toPlainText().strip()
        if text:
            try:
                root = latex_to_math(text) if input_mode == "latex" else parse_mathml(text).root
                ta.setPlainText(
                    math_to_latex(root)
                    if val == "latex"
                    else equation_to_mathml_string(MathEquation(root=root, display=display_mode))
                )  # , closed at: the real serializer
            except Exception:
                pass  # leave the text for the user to fix
        input_mode = val
        ta.setPlaceholderText(
            LATEX_PLACEHOLDER if input_mode == "latex" else MML_PLACEHOLDER
        )
        update_hint()
        update()

    def on_display_mode(checked: bool, val: bool) -> None:
        nonlocal display_mode
        if not checked:
            return
        display_mode = val
        update()

    def apply_clicked() -> None:
        eq = current_equation()
        if eq is None:
            err.setText(FIX_ERROR)
            return
        o.on_apply(eq)
        shell.close()

    # --- wiring --------------------------------------------------------------
    update_hint()
    ta.textChanged.connect(lambda _t="": update())
    latex_radio.toggled.connect(lambda c: on_input_mode(c, "latex"))
    mml_radio.toggled.connect(lambda c: on_input_mode(c, "mathml"))
    if mode_radios:
        mode_radios[0].toggled.connect(lambda c: on_display_mode(c, True))
        mode_radios[1].toggled.connect(lambda c: on_display_mode(c, False))
    cancel.clicked.connect(shell.close)
    apply_btn.clicked.connect(apply_clicked)

    update()  # the open-time pass (empty editor shows the parse-error line)
    shell.show()  
    ta.setFocus()
    return EquationEditorHandle(
        shell=shell,
        input_radios=(latex_radio, mml_radio),
        palette=palette,
        template_buttons=tuple(template_buttons),
        symbol_buttons=tuple(symbol_buttons),
        mode_row=mode_row,
        mode_radios=mode_radios,
        ta=ta,
        hint=hint,
        prev_wrap=prev_wrap,
        preview=preview,
        err=err,
        cancel=cancel,
        apply=apply_btn,
        input_mode=lambda: input_mode,
        display_mode=lambda: display_mode,
        update=update,
    )
