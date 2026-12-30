# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
# ruff: noqa: E501 - moved lines keep the widths they had in
# ``solidwriting.ui.ribbon_commands``.

"""The Home tab mixin: clipboard, font, paragraph, style-gallery and editing groups
plus the small helpers only they call."""

from __future__ import annotations

import math
import warnings
from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING, Any, Literal, cast

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFontDatabase, QPalette, QResizeEvent
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from solidwriting.editor.commands import (
    CaseMode,
    adjust_indent_cmd,
    apply_char_style,
    apply_list_style_cmd,
    apply_named_style,
    change_case_cmd,
    clear_char_formatting,
    set_alignment,
    set_direction,
    set_para_props,
    toggle_highlight,
    toggle_list,
    toggle_multilevel_list,
    toggle_para_flag,
    toggle_vertical_align,
    update_style_to_selection,
)
from solidwriting.model.lists import bullet_list_definition, number_list_definition
from solidwriting.model.stylesheet import Stylesheet, style_by_id, style_type
from solidwriting.model.text import paragraphs_of
from solidwriting.model.units import pt_to_px, px_to_pt
from solidwriting.ui.current_format import CurrentFormat
from solidwriting.ui.i18n import tl
from solidwriting.ui.icons import ICONS
from solidwriting.ui.mobile_sheet import install_touch_scroll
from solidwriting.ui.native_theme import THEME_NAMES, colors_for
from solidwriting.ui.ribbon_widgets import (
    CASES,
    SIZE_PRESETS,
    SPACINGS,
    MenuItem,
    _class_with,
    _toolbar_fonts,
    current_format,
)
from solidwriting.ui.style_manager import SampleSpec, sample_spec, style_sample_char

_SYSTEM_FAMILIES_CACHE: tuple[str, ...] | None = None


def _cached_system_families() -> tuple[str, ...]:
    global _SYSTEM_FAMILIES_CACHE

    if _SYSTEM_FAMILIES_CACHE is None:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            _SYSTEM_FAMILIES_CACHE = tuple(QFontDatabase().families())
    return _SYSTEM_FAMILIES_CACHE


#: preview over the style's name, 2px of padding and a 3px gap between them.
_STYLE_CARD_W = 80
_STYLE_CARD_H = 62
_STYLE_CARD_PAD = 3
_STYLE_CARD_GAP = 3

_GALLERY_MAX_W = 340

_STYLE_PREVIEW_W = 72
_STYLE_PREVIEW_H = 32

#: on Dark the card face is ``#26282c`` and the swatch shows the DOCUMENT
#: style's own ink, which is near-black there. Measured (probe_preview_ink):
#: Normal contrast 1.09, Title/Heading 1.16, Code 2.31, Quote/Subtitle 2.44 -
#: overrides only the colour (size and emphasis still come from the style),
#: so Light keeps the honest document ink and Dark names a readable one.
_STYLE_PREVIEW_INK: dict[str, str | None] = {
    theme: (colors_for(theme).text if theme in ("dark", "high_contrast") else None)
    for theme in THEME_NAMES
}

#: white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
#: max-width: 72px``. The ``color`` is deliberately absent: see the comment
#: at the name label in ``_add_style_card``.
_STYLE_NAME_FONT_PX = 10
_STYLE_NAME_MAX_W = 74


class _ElidedLabel(QLabel):
    """A one-line label that ellipsizes instead of clipping mid-word.
asks for ``white-space: nowrap; overflow: hidden; text-overflow
    ellipsis`` on the card name. ``QLabel`` truncates the
    paint with no ellipsis at all, so a long style name was simply cut with no
    hint there was more. The full text stays on the widget - tooltip and
    accessibility keep reading it - while the shown text is elided to the
    width actually available."""

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._full_text = text

    def full_text(self) -> str:
        """The unelided name - what the tooltip and a11y should surface."""
        return self._full_text

    def resizeEvent(self, event: QResizeEvent) -> None:
        elided = self.fontMetrics().elidedText(
            self._full_text, Qt.TextElideMode.ElideRight, max(0, self.width())
        )
        if elided != self.text():
            self.setText(elided)
        super().resizeEvent(event)


def _align_is(align: str, fmt: CurrentFormat) -> bool:
    """A bound predicate comparing a format's alignment with ``align``."""
    return fmt.align == align


def _para_break_is(flag: str, fmt: CurrentFormat) -> bool:
    """
    Pressed state for a Line-and-Page-Breaks toggle. ``CurrentFormat`` already
    resolved each flag's absent rule (``w:widowControl`` absent reads ON, the
    other three OFF), so this is a plain attribute read.
    """
    return bool(getattr(fmt, flag, False))


def _drop_status(run: Callable[[], bool]) -> Callable[[], None]:
    """
    ``paste``/``cut``/``copy`` also report a status bool (``False`` = nothing
    usable to write/read), which the ribbon's void callback slot drops - the
    same discard ``_run_registered`` performs for the palette.
    """
    def call() -> None:
        run()

    return call


def px_to_pt_half(px: float) -> float:
    """
    The model is px-native; the ribbon's size field shows POINTS (96 dpi).
    """
    return round(px_to_pt(px) * 2) / 2


def parse_number(text: str) -> float:
    s = text.strip()
    if not s:
        return 0.0
    try:
        return float(s)
    except ValueError:
        return math.nan


def _spacing_patch(value: float) -> Any:
    """Picking a multiplier clears the fixed rule and its line height."""
    return set_para_props(
        {"line_height": value, "line_rule": None, "line_height_px": None}
    )


class HomeTabMixin:
    """The Home tab: clipboard, font, paragraph, styles and editing groups."""
    if TYPE_CHECKING:
        # facade members (generated for mypy)
        # Declared here so the mixin type-checks on its own; the facade
        # supplies the real implementations (see ribbon_commands.py).
        _cur_line_height: Any
        _size_caret: Any
        _size_input_widget: Any
        _style_gallery: Any
        app: Any
        controls: Any

        def _append(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def _dispatch(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def _menu_dispatch(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def _set_char_style(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def begin_col(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def big_btn(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def btn(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def end_col(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def small_btn(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def enable(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def group(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def group_rows(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def list_split(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def marks_toggle_btn(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def menu(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def open_font_dialog(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def open_paragraph_dialog(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def open_pop(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def opt(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def register(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def select(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def sep(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def swatch(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def toggle(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def txt_btn(self, *args: Any, **kwargs: Any) -> Any:
            ...

    # ------------------------------------------------------------------
    # - Home tab
    # ------------------------------------------------------------------

    def build_home_tab(self: Any, panel: QWidget) -> None:
        self._home_clipboard(panel)
        self._home_font(panel)
        self._home_paragraph(panel)
        self._home_styles(panel)
        self._home_editing(panel)

    def _home_clipboard(self: Any, panel: QWidget) -> None:
        self.group(panel, "Clipboard")
        self.big_btn(
            ICONS["paste"],
            "Paste",
            "Paste (Ctrl+V)",
            _drop_status(self.app.paste),
            caret=True,
        )
        prev = self.begin_col()
        self.small_btn(
            ICONS["cut"],
            "Cut",
            "Cut (Ctrl+X)",
            _drop_status(self.app.cut),
        )
        self.small_btn(
            ICONS["copy"],
            "Copy",
            "Copy (Ctrl+C)",
            _drop_status(self.app.copy),
        )
        self.end_col(prev)
        prev = self.begin_col()
        self.small_btn(
            ICONS["painter"],
            "Format",
            "Format painter (double-click = sticky)",
            lambda: self.app.arm_format_painter(False),
        )
        self.small_btn(
            ICONS["paste"],
            "Paste Special",
            "Paste Special (formatted or unformatted text)",
            lambda: self._dialog(self.app.open_paste_special_dialog()),
        )
        self.end_col(prev)

    def _home_font(self: Any, panel: QWidget) -> None:
        open_row = self.group_rows(panel, "Font")
        open_row()

        from solidwriting.ui.font_picker import WysiwygFontComboBox
        from solidwriting.ui.native_theme import resolve_theme_name
        from solidwriting.ui.ui_tokens import tokens_for

        theme_name = resolve_theme_name(getattr(self.app, "theme_name", "light"))
        tok = tokens_for(theme_name)
        doc_theme = getattr(getattr(self.app, "doc", None), "theme", None)
        major_font = (getattr(doc_theme, "major_latin", None) or "").strip() or "Carlito"
        minor_font = (getattr(doc_theme, "minor_latin", None) or "").strip() or "Carlito"
        picker = WysiwygFontComboBox(
            self.controls,
            heading_font=major_font,
            body_font=minor_font,
            theme_header=tl("Theme Fonts"),
            all_header=tl("All Fonts"),
            headings_badge=f"({tl('Headings')})",
            body_badge=f"({tl('Body')})",
        )
        picker.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        picker.setToolTip(tl("Font family"))
        picker.setAccessibleName("Font family")
        picker.setFixedWidth(148)
        self._append(picker)
        self.register(picker, "Font family", title="Font family", is_button=False)

        font_entries: list[tuple[str, str]] = [
            (entry.value, entry.label) for entry in _toolbar_fonts(self.app)
        ]
        _seen = {label for _, label in font_entries} | {val for val, _ in font_entries}
        for family in _cached_system_families():
            if not family or family in _seen:
                continue
            font_entries.append((family, family))
            _seen.add(family)
        picker.set_font_entries(
            font_entries,
            heading_font=major_font,
            body_font=minor_font,
        )
        picker.apply_theme(
            bg=tok.surface_card,
            fg=tok.ink_primary,
            muted=tok.ink_muted,
            border=tok.border_subtle,
            sel_bg=tok.accent_subtle,
            sel_fg=tok.ink_primary,
            scroll_track=tok.surface_subtle,
            scroll_thumb=tok.border_strong,
        )
        font_select: QComboBox = picker
        font_select.currentIndexChanged.connect(
            lambda _index: self._on_font_family(font_select)
        )
        edit = font_select.lineEdit()
        if edit is not None:
            edit.setPlaceholderText("Font family")
            edit.setCursorPosition(0)
            edit.setCursor(Qt.CursorShape.PointingHandCursor)
            edit.editingFinished.connect(lambda: self._on_font_family(font_select))
            self._install_combo_body_click_popup(font_select, edit)
        self._font_select: QComboBox | None = font_select

        # - an editable point size with a caret menu of OOXML
        # presets. The typed field + caret menu become ONE editable
        # QComboBox (type a size, or pick one), which is what OOXML's own
        # size box is.
        size_combo = QComboBox(self.controls)
        size_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        size_combo.setEditable(True)
        size_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        size_combo.setFixedWidth(54)
        size_combo.setToolTip(tl("Font size (pt)"))
        size_combo.setAccessibleName("Font size (pt)")
        for preset in SIZE_PRESETS:
            self.opt(size_combo, str(preset), str(preset))
        self._append(size_combo)
        self.register(size_combo, "font-size", title="Font size (pt)", is_button=False)
        self._size_input = size_combo
        self._size_input_widget = size_combo
        self._size_caret = None
        size_combo.activated.connect(
            lambda _index: self._on_size_committed(size_combo)
        )
        size_line = size_combo.lineEdit()
        if size_line is not None:
            size_line.setCursor(Qt.CursorShape.PointingHandCursor)
            size_line.editingFinished.connect(
                lambda: self._on_size_committed(size_combo)
            )
            self._install_combo_body_click_popup(size_combo, size_line)

        self.txt_btn(
            "A+",
            "Grow font",
            lambda: self._set_size_pt(self._cur_size_pt() + 1),
            style="font-size:13px;font-weight:600;",
        )
        self.txt_btn(
            "A\u2212",
            "Shrink font",
            lambda: self._set_size_pt(self._cur_size_pt() - 1),
            style="font-size:13px;font-weight:600;",
        )

        def case_cmd(mode: str) -> Any:
            return change_case_cmd(cast(CaseMode, mode))

        def open_case_menu() -> None:
            self.open_pop(
                case_btn,
                self.menu(
                    [
                        MenuItem(
                            label=label,
                            on_click=self._menu_dispatch(partial(case_cmd, mode)),
                        )
                        for label, mode in CASES
                    ]
                ),
            )

        case_btn = self.txt_btn(
            "Aa", "Change case", open_case_menu, style="font-weight:600;", caret=True
        )
        self._case_btn = case_btn
        self.btn(ICONS["clearFormat"], "Clear all formatting", self._clear_all_formatting)

        open_row()
        self.toggle(
            self.txt_btn(
                "B",
                "Bold (Ctrl+B)",
                lambda: self.app.runtime.toggle_style("bold"),
                style="font-weight:700;",
            ),
            lambda f: f.bold,
        )
        self.toggle(
            self.txt_btn(
                "I",
                "Italic (Ctrl+I)",
                lambda: self.app.runtime.toggle_style("italic"),
                style="font-style:italic;font-family:Georgia,serif;",
            ),
            lambda f: f.italic,
        )
        self.toggle(
            self.txt_btn(
                "U",
                "Underline (Ctrl+U)",
                lambda: self.app.runtime.toggle_style("underline"),
                style="text-decoration:underline",
            ),
            lambda f: f.underline,
        )
        self.toggle(
            self.txt_btn(
                "ab",
                "Strikethrough",
                lambda: self.app.runtime.toggle_style("strikethrough"),
                style="text-decoration:line-through",
            ),
            lambda f: f.strikethrough,
        )
        self.toggle(
            self.txt_btn(
                "x\u00b2",
                "Superscript",
                lambda: self._dispatch(toggle_vertical_align("super")),
            ),
            lambda f: f.superscript,
        )
        self.toggle(
            self.txt_btn(
                "x\u2082",
                "Subscript",
                lambda: self._dispatch(toggle_vertical_align("sub")),
            ),
            lambda f: f.subscript,
        )
        self.toggle(
            self.txt_btn(
                "AB",
                "All caps",
                lambda: self.app.runtime.toggle_style("caps"),
                style="font-size:11px;font-weight:600;letter-spacing:.5px;",
            ),
            lambda f: f.caps,
        )
        self.toggle(
            self.txt_btn(
                "Ab",
                "Small caps",
                lambda: self.app.runtime.toggle_style("smallCaps"),
                style="font-variant:small-caps;font-size:12px;font-weight:600;",
            ),
            lambda f: f.small_caps,
        )
        self.toggle(
            self.txt_btn(
                "ab",
                "Double strikethrough",
                lambda: self.app.runtime.toggle_style("doubleStrikethrough"),
                style="text-decoration:line-through double;",
            ),
            lambda f: f.double_strikethrough,
        )
        self.sep()
        # - the Home-tab launcher for the full Font dialog.
        # Let the glyph take the theme's own button ink: a fixed blue span
        # measured 2.6:1 on the dark and high-contrast ribbon faces.
        self.btn(
            '<span style="font-weight:700;">A</span>',
            "Font: effects, caps, underline style, spacing",
            self.open_font_dialog,
        )
        self.swatch(
            face=ICONS["highlight"],
            initial="#ffeb3b",
            title="Text highlight colour",
            apply=lambda c: self._dispatch(toggle_highlight(c)),
            clear_label="No Color",
            on_clear=lambda: self._set_char_style({"highlight_color": None}),
            active=lambda f: f.highlight,
        )
        self.swatch(
            face='<span style="font-weight:700;">A</span>',
            initial="#e00000",
            title="Font colour",
            apply=lambda c: self._set_char_style({"color": c}),
            clear_label="Automatic",
            on_clear=lambda: self._set_char_style({"color": "#202124"}),
        )

    def _install_combo_body_click_popup(
        self: Any, combo: QComboBox, line_edit: Any
    ) -> None:
        """Open the combo dropdown when clicking directly on its text box."""
        from PySide6.QtCore import QEvent, QObject, QTimer

        class _BodyClickPopup(QObject):
            def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
                if (
                    obj is line_edit
                    and event.type() == QEvent.Type.MouseButtonPress
                    and getattr(event, "button", lambda: None)() == Qt.MouseButton.LeftButton
                    and combo.isEnabled()
                ):
                    view = combo.view()
                    if view is None or not view.isVisible():
                        QTimer.singleShot(0, combo.showPopup)
                return False

        flt = _BodyClickPopup(line_edit)
        line_edit.installEventFilter(flt)
        line_edit._sw_combo_popup_filter = flt

    def _on_font_family(self: Any, combo: QComboBox) -> None:
        text = combo.currentText().strip()
        if not text:
            return
        value = text
        for index in range(combo.count()):
            if combo.itemText(index) == text:
                data = combo.itemData(index)
                if data:
                    value = str(data)
                break
        if not value or value in {tl("Theme Fonts"), tl("All Fonts")}:
            return
        fmt = current_format(self.app)
        if fmt.font_family and fmt.font_family.lower() == value.lower():
            return
        self._set_char_style({"font_family": value})
        self.focus_editor()

    def _cur_size_pt(self: Any) -> float:
        fmt = current_format(self.app)
        return px_to_pt_half(
            fmt.font_size_px if fmt.font_size_px is not None else 16.0
        )

    def _set_size_pt(self: Any, pt: float) -> None:
        if not math.isfinite(pt):
            return
        px = min(96.0, max(6.0, pt_to_px(pt)))
        self._set_char_style({"font_size_px": px})
        self.focus_editor()

    def _on_size_committed(self: Any, combo: QComboBox) -> None:
        """Commit the editable size box (a drop-down pick or a typed
        value that just lost focus / hit Enter)."""
        text = combo.currentText().strip()
        if not text:
            return
        self._set_size_pt(parse_number(text))

    def _clear_all_formatting(self: Any) -> None:
        self._dispatch(clear_char_formatting())
        self._dispatch(apply_named_style("Normal"))
        self.focus_editor()

    def _home_paragraph(self: Any, panel: QWidget) -> None:
        open_row = self.group_rows(panel, "Paragraph")
        open_row()
        self.list_split(
            ICONS["bullets"],
            "Bulleted list",
            lambda: toggle_list("bullet"),
            lambda f: f.list_kind == "bullet",
            [
                MenuItem(label="\u2022   Filled circle", on_click=lambda: toggle_list("bullet")),
                MenuItem(
                    label="\u25e6   Hollow circle",
                    on_click=lambda: apply_list_style_cmd(
                        bullet_list_definition("bullets-circle", "\u25e6")
                    ),
                ),
                MenuItem(
                    label="\u25aa   Filled square",
                    on_click=lambda: apply_list_style_cmd(
                        bullet_list_definition("bullets-square", "\u25aa")
                    ),
                ),
                MenuItem(
                    label="\u2013   Dash",
                    on_click=lambda: apply_list_style_cmd(
                        bullet_list_definition("bullets-dash", "\u2013")
                    ),
                ),
                MenuItem(
                    label="\u27a4   Arrow",
                    on_click=lambda: apply_list_style_cmd(
                        bullet_list_definition("bullets-arrow", "\u27a4")
                    ),
                ),
            ],
        )
        self.list_split(
            ICONS["numbering"],
            "Numbered list (Tab/Shift+Tab change level)",
            lambda: toggle_list("decimal"),
            lambda f: f.list_kind == "number",
            [
                MenuItem(label="1.   Decimal", on_click=lambda: toggle_list("decimal")),
                MenuItem(
                    label="1)   Decimal, parenthesis",
                    on_click=lambda: apply_list_style_cmd(
                        number_list_definition("numbers-paren", "decimal", ")")
                    ),
                ),
                MenuItem(
                    label="a.   Lower letter",
                    on_click=lambda: apply_list_style_cmd(
                        number_list_definition("numbers-lalpha", "lowerLetter", ".")
                    ),
                ),
                MenuItem(
                    label="A.   Upper letter",
                    on_click=lambda: apply_list_style_cmd(
                        number_list_definition("numbers-ualpha", "upperLetter", ".")
                    ),
                ),
                MenuItem(
                    label="i.   Lower roman",
                    on_click=lambda: apply_list_style_cmd(
                        number_list_definition("numbers-lroman", "lowerRoman", ".")
                    ),
                ),
                MenuItem(
                    label="I.   Upper roman",
                    on_click=lambda: apply_list_style_cmd(
                        number_list_definition("numbers-uroman", "upperRoman", ".")
                    ),
                ),
            ],
        )
        self.btn(
            ICONS["multilevel"],
            "Multilevel list (1, 1.1, 1.1.1; Tab / Shift+Tab change level)",
            lambda: self._dispatch(toggle_multilevel_list()),
        )
        self.sep()
        step = self.app.config.behavior.indent_step_px
        self.btn(
            ICONS["indentDecrease"],
            "Decrease indent",
            lambda: self._dispatch(adjust_indent_cmd(-step)),
        )
        self.btn(
            ICONS["indentIncrease"],
            "Increase indent",
            lambda: self._dispatch(adjust_indent_cmd(step)),
        )
        self.marks_toggle_btn()

        self.sep()
        for _icon, _title, _flag in (
            (ICONS["keepNext"], "Keep with next paragraph", "keep_with_next"),
            (ICONS["keepLines"], "Keep lines together", "keep_lines_together"),
        ):
            self.toggle(
                self.btn(_icon, _title, partial(self._dispatch, toggle_para_flag(_flag))),
                partial(_para_break_is, _flag),
            )

        open_row()
        align_rows: tuple[
            tuple[str, str, Literal["left", "center", "right", "justify"]], ...
        ] = (
            (ICONS["alignLeft"], "Align left", "left"),
            (ICONS["alignCenter"], "Center", "center"),
            (ICONS["alignRight"], "Align right", "right"),
            (ICONS["alignJustify"], "Justify", "justify"),
        )
        for icon, title, align in align_rows:
            self.toggle(
                self.btn(icon, title, partial(self._dispatch, set_alignment(align))),
                partial(_align_is, align),
            )
        self.sep()
        self.toggle(
            self.txt_btn(
                "LTR",
                "Left-to-right paragraph",
                lambda: self._dispatch(set_direction("ltr")),
            ),
            lambda f: f.direction != "rtl",
        )
        self.toggle(
            self.txt_btn(
                "RTL",
                "Right-to-left paragraph",
                lambda: self._dispatch(set_direction("rtl")),
            ),
            lambda f: f.direction == "rtl",
        )
        self.sep()

        def open_spacing_menu() -> None:
            entries = [
                MenuItem(
                    label=label,
                    current=(
                        self._cur_line_height is not None
                        and abs(self._cur_line_height - value) < 1e-6
                    ),
                    on_click=self._menu_dispatch(partial(_spacing_patch, value)),
                )
                for value, label in SPACINGS
            ]
            entries.append(
                MenuItem(label="Line Spacing Options\u2026", on_click=self.open_paragraph_dialog)
            )
            self.open_pop(spacing_btn, self.menu(entries))

        spacing_btn = self.btn(
            ICONS["lineSpacing"], "Line spacing", open_spacing_menu, caret=True
        )
        self._spacing_btn = spacing_btn
        # - one entry point covers borders AND shading.
        self.btn(
            ICONS["borders"], "Borders & shading", self.open_paragraph_dialog, caret=True
        )
        self.sep()
        for _icon, _title, _flag in (
            (ICONS["pageBreak"], "Page break before", "page_break_before"),
            (ICONS["widowControl"], "Widow/orphan control", "widow_control"),
        ):
            self.toggle(
                self.btn(_icon, _title, partial(self._dispatch, toggle_para_flag(_flag))),
                partial(_para_break_is, _flag),
            )

        self.group(panel, "Paragraph Tools")

        def open_paragraph_tools() -> None:
            entries = [
                MenuItem(label=label, on_click=partial(self.app.apply_paragraph_cleanup, action))
                for label, action in (
                    ("Delete Blank Paragraphs", "delete_blank"),
                    ("Remove Leading Spaces", "remove_leading"),
                    ("Remove Extra Spaces", "remove_extra"),
                    ("Sort A–Z", "sort_asc"),
                )
            ]
            self.open_pop(paragraph_tools, self.menu(entries))

        paragraph_tools = self.big_btn(
            ICONS["marks"],
            "Paragraph\nTools",
            "Paragraph Tools",
            open_paragraph_tools,
            caret=True,
            item_id="home.paragraph.paragraph-tools",
        )
        self.enable(paragraph_tools, lambda _fmt: self.app.runtime.mode == "edit", "Editing only")

    def _home_styles(self: Any, panel: QWidget) -> None:
        self.group(panel, "Styles")
        gallery = QScrollArea(self.controls)
        gallery.setObjectName("rib-gallery")
        gallery.setWidgetResizable(True)
        gallery.setFrameShape(QFrame.Shape.NoFrame)
        gallery.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        gallery.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        gallery.setFixedHeight(82)
        gallery.setFixedWidth(_GALLERY_MAX_W)
        row = QWidget(gallery)
        gallery_layout = QHBoxLayout(row)
        gallery_layout.setContentsMargins(2, 2, 2, 2)
        gallery_layout.setSpacing(4)
        gallery_layout.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        gallery.setWidget(row)
        install_touch_scroll(gallery, horizontal=True, vertical=False)
        self._append(gallery)
        self._style_gallery = row
        self.register(gallery, "gallery", title="Styles gallery", is_button=False)
        self._rebuild_style_gallery()
        prev = self.begin_col(spacing=1)
        self.small_btn(
            ICONS["stylePencil"],
            "",
            "Update current style to match selection",
            self._update_style_to_match,
        )
        self.small_btn(
            ICONS["styleNew"],
            "",
            "Manage styles\u2026",
            self._open_style_manager,
        )
        self.end_col(prev)
        prev = self.begin_col(spacing=1)
        self._filter_btn = self.small_btn(
            ICONS["filter"],
            "",
            "Show only styles in use",
            self._toggle_style_filter,
        )
        self.end_col(prev)

    def _sheet(self: Any) -> Stylesheet:
        """The document stylesheet, falling back to the configured default;
        every style lookup reads this."""
        return self.app.document.stylesheet or self.app.config.stylesheet

    def _used_style_ids(self: Any) -> set[str]:
        doc = self.app.document
        cached = getattr(self, "_used_style_ids_cache", None)
        if cached is not None and cached[0] is doc:
            return cached[1]
        used: set[str] = set()
        for p in paragraphs_of(doc):
            if p.style.named_style:
                used.add(p.style.named_style)
            for r in p.runs:
                if r.style.char_style_id:
                    used.add(r.style.char_style_id)
        self._used_style_ids_cache = (doc, used)
        return used

    def _style_preview_spec(self: Any, sheet: Stylesheet, style_id: str) -> SampleSpec:
        """The swatch's fitted spec: the style's own ink where that ink can be read.

        Split out of :meth:`_add_style_card` so the live theme switch re-applies
        the same cards instead of rebuilding them - the gallery is data about
        the document, and a theme flip changes only what the data is painted on.
        """
        char, line_height = style_sample_char(sheet, style_id)
        return sample_spec(
            char,
            text="AaBbCc",
            line_height=line_height,
            fit=True,
            box_w=_STYLE_PREVIEW_W,
            box_h=_STYLE_PREVIEW_H,
            ink=_STYLE_PREVIEW_INK.get(self.app.theme_name),
        )

    def retheme_style_gallery(self: Any) -> None:
        """Re-apply every swatch's ink after a live theme switch.

        The swatch's ink was baked into its font and palette at build time, so
        EditorApp.set_theme asks directly: without this pass the cards keep the
        PREVIOUS theme's ink - Light cards painted dark on a light face after a
        switch back. The theme is read off the app because the shell has already
        adopted it by the time this runs."""
        sheet = self._sheet()
        for style_id, card in self._style_cards.items():
            spec = self._style_preview_spec(sheet, style_id)
            ink = QColor(spec.colour)
            for label in card.findChildren(QLabel):
                if label.objectName() == "preview":
                    self._apply_style_preview(label, spec, ink)

    def _apply_style_preview(
        self: Any, label: QLabel, spec: SampleSpec, ink: QColor
    ) -> None:
        label.setFont(spec.font())
        palette = label.palette()
        palette.setColor(QPalette.ColorRole.WindowText, ink)
        palette.setColor(QPalette.ColorRole.ButtonText, ink)
        label.setPalette(palette)

    def _add_style_card(self: Any, style_id: str, name: str) -> QAbstractButton:
        sheet = self._sheet()
        style = style_by_id(sheet, style_id)
        is_char = style is not None and style_type(style) == "character"
        card = QPushButton()
        card.setObjectName("style-card")
        card.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        accessible_label = f"{name} (character style)" if is_char else name
        card.setToolTip(accessible_label)
        card.setAccessibleName(accessible_label)
        card.setFixedSize(_STYLE_CARD_W, _STYLE_CARD_H)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(
            _STYLE_CARD_PAD, _STYLE_CARD_PAD, _STYLE_CARD_PAD, _STYLE_CARD_PAD
        )
        layout.setSpacing(_STYLE_CARD_GAP)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview = QLabel("AaBbCc", card)
        preview.setObjectName("preview")
        preview.setFixedSize(_STYLE_PREVIEW_W, _STYLE_PREVIEW_H)
        preview_spec = self._style_preview_spec(sheet, style_id)
        preview_ink = QColor(preview_spec.colour)
        self._apply_style_preview(preview, preview_spec, preview_ink)
        label = _ElidedLabel(f"{name} \u24e0" if is_char else name, card)
        label.setObjectName("name")
        # 72px box instead of widening the card past 76px. The ink is NOT
        # named here: a QLabel inside a QPushButton is painted with the
        # BUTTON's ``ButtonText``, so the ``WindowText`` palette write
        # never reached the screen (measured: light #3c4043 contrast 9.83,
        # dark #e6e6e6 contrast 11.83 - both read, on the themed button ink).
        name_font = label.font()
        name_font.setPixelSize(_STYLE_NAME_FONT_PX)
        label.setFont(name_font)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setWordWrap(False)
        label.setMaximumWidth(_STYLE_NAME_MAX_W)
        layout.addWidget(preview, 0, Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(label, 0, Qt.AlignmentFlag.AlignCenter)
        card.clicked.connect(
            lambda _checked=False, sid=style_id: self._apply_style_card(sid)
        )
        self._style_cards[style_id] = card
        gallery_layout = (
            self._style_gallery.layout() if self._style_gallery is not None else None
        )
        if gallery_layout is not None:
            gallery_layout.addWidget(card)
        return card

    def _apply_style_card(self: Any, style_id: str) -> None:
        sheet = self._sheet()
        style = style_by_id(sheet, style_id)
        if style is not None and style_type(style) == "character":
            self._dispatch(apply_char_style(style_id))
        else:
            self._dispatch(apply_named_style(style_id))
        self.focus_editor()

    def _rebuild_style_gallery(self: Any) -> None:
        gallery = self._style_gallery
        if gallery is None:
            return
        layout = gallery.layout()
        if layout is not None:
            while layout.count():
                item = layout.takeAt(0)
                if item is None:
                    break
                widget = item.widget()
                if widget is not None:
                    widget.deleteLater()
        self._style_cards.clear()
        sheet = self._sheet()
        used = self._used_style_ids() if self._hide_unused_styles else None
        cur_id = current_format(self.app).style_id
        for style in sheet.styles:
            if used is not None and not (
                style.id in used
                or style.id == sheet.default_style_id
                or style.id == cur_id
            ):
                continue
            self._add_style_card(style.id, style.name)

    def _update_style_to_match(self: Any) -> None:
        style_id = current_format(self.app).style_id
        if style_id:
            self._dispatch(update_style_to_selection(style_id))
            self._rebuild_style_gallery()

    def _open_style_manager(self: Any) -> None:
        style_id = current_format(self.app).style_id
        self.open_style_manager(("paragraph", style_id) if style_id else None)

    def _toggle_style_filter(self: Any) -> None:
        self._hide_unused_styles = not self._hide_unused_styles
        button = self._filter_btn
        if button is not None:
            _class_with(button, "active", self._hide_unused_styles)
            button.setToolTip(
                "Show all styles"
                if self._hide_unused_styles
                else "Show only styles in use"
            )
        self._rebuild_style_gallery()

    def _home_editing(self: Any, panel: QWidget) -> None:
        self.group(panel, "Editing")
        prev = self.begin_col(spacing=1)

        def _open_replace_bar() -> None:
            self.app.open_find()
            rep = getattr(self.app.find_bar, "replace_input", None)
            if rep is not None:
                rep.setFocus()

        self.small_btn(ICONS["find"], "Find", "Find & Replace (Ctrl+F)", self.app.open_find)
        self.small_btn(ICONS["replace"], "Replace", "Replace (Ctrl+H)", _open_replace_bar)
        self.end_col(prev)
        prev = self.begin_col(spacing=1)
        self.small_btn(ICONS["select"], "Select All", "Select all (Ctrl+A)", self.select_all)
        self.end_col(prev)
