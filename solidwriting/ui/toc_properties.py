# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
r"""TOC properties (the table-of-contents field's option modal)."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtGui import QFont, QPalette
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from solidwriting.model.toc import LevelRange, TocSwitches, escape_toc_quoted
from solidwriting.ui.dialog_shell import (
    DialogShell,
    DialogShellOptions,
    WrappingCheckBox,
    create_dialog_shell,
)
from solidwriting.ui.native_theme import ThemeName, palette_with
from solidwriting.ui.ui_tokens import accent_button_palette, tokens_for

__all__ = [
    "TocPropertiesHandle",
    "TocPropertiesOptions",
    "show_toc_properties",
]


def _label_hex(theme: ThemeName) -> str:
    """Field-label text, per theme."""
    if theme == "light":
        return "#5f6670"
    if theme == "dark":
        return "#9aa0a6"
    if theme == "high_contrast":
        return tokens_for(theme).accent_text
    return tokens_for(theme).ink_muted


def _instr_palette(theme: ThemeName) -> QPalette:
    """Instruction-label colours as a palette.

    The light theme uses a pale grey ground with muted ink. An
    auto-filling label paints from the ``Window`` role, so other themes
    point that role at their subtle surface and keep theme ink.
    """
    if theme == "light":
        return palette_with(
            "light",
            {
                QPalette.ColorRole.Window: "#f6f7f9",
                QPalette.ColorRole.WindowText: "#5f6368",
            },
        )
    if theme == "dark":
        return palette_with("dark", {QPalette.ColorRole.Window: "#1e1f22"})
    t = tokens_for(theme)
    ink = t.ink_primary if theme == "high_contrast" else t.ink_secondary
    return palette_with(
        theme,
        {
            QPalette.ColorRole.Window: t.surface_subtle,
            QPalette.ColorRole.WindowText: ink,
        },
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class TocPropertiesOptions:

    initial: TocSwitches
    on_apply: Callable[[TocSwitches], None]


@dataclass(frozen=True, slots=True)
class TocPropertiesHandle:

    shell: DialogShell
    outline_toggle: QCheckBox
    from_spin: QSpinBox
    to_spin: QSpinBox
    use_outline: QCheckBox
    hyperlinks: QCheckBox
    hide_web: QCheckBox
    separator: QLineEdit
    instruction: QLabel
    cancel: QPushButton
    apply: QPushButton
    read: Callable[[], TocSwitches]
    refresh: Callable[[], None]

    @property
    def dialog(self) -> QDialog:
        """The modal dialog (``shell.dialog``)."""
        return self.shell.dialog

    def close(self) -> None:
        """Close the dialog once; repeated calls are no-ops."""
        self.shell.close()


def _field(label_text: str, *, theme: ThemeName) -> tuple[QWidget, QVBoxLayout]:
    field = QWidget()
    field.setObjectName("sw-toc-field")
    lay = QVBoxLayout(field)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    label = QLabel(label_text)
    label.setWordWrap(True)
    # ``text-transform:uppercase`` - the text stays verbatim.
    font = label.font()
    font.setCapitalization(QFont.Capitalization.AllUppercase)
    label.setFont(font)
    label.setPalette(palette_with(theme, {QPalette.ColorRole.WindowText: _label_hex(theme)}))
    lay.addWidget(label)
    return field, lay


def _check(text: str, checked: bool) -> QCheckBox:
    box = WrappingCheckBox(text)
    box.setObjectName("sw-toc-check")
    box.setChecked(checked)
    return box


def show_toc_properties(
    o: TocPropertiesOptions,
    *,
    on_close: Callable[[], None] | None = None,
    theme: ThemeName = "light",
) -> TocPropertiesHandle:
    init = o.initial

    shell = create_dialog_shell(
        DialogShellOptions(
            prefix="sw-toc",
            title="Table of contents: field options",
            width=560,
            body_gap=14,
            head_gap=10,
            foot_gap=8,
            on_close=on_close,
            theme=theme,
        )
    )
    # the design has no head_extras, so the native title bar owns the chrome).
    shell.body_layout.setContentsMargins(16, 14, 16, 14)
    shell.foot_layout.setContentsMargins(16, 11, 16, 11)

    # --- \o "from-to" - heading level range -------------------------
    o_field, o_lay = _field("Heading levels", theme=theme)
    o_toggle = _check("Build from heading levels (\\o)", init.outline_range is not None)
    o_lay.addWidget(o_toggle)
    o_range = QWidget()  # ``sw-toc-range``
    o_range.setObjectName("sw-toc-range")
    o_range_lay = QHBoxLayout(o_range)
    o_range_lay.setContentsMargins(0, 0, 0, 0)
    o_range_lay.setSpacing(8)
    levels = QLabel("Levels")
    from_in = QSpinBox()
    from_in.setRange(1, 9)
    from_in.setFixedWidth(64)
    from_in.setValue(init.outline_range.from_ if init.outline_range is not None else 1)
    to_in = QSpinBox()
    to_in.setRange(1, 9)
    to_in.setFixedWidth(64)
    to_in.setValue(init.outline_range.to if init.outline_range is not None else 3)
    o_range_lay.addWidget(levels)
    o_range_lay.addWidget(from_in)
    o_range_lay.addWidget(QLabel("to"))
    o_range_lay.addWidget(to_in)
    o_range_lay.addStretch(1)
    o_lay.addWidget(o_range)
    shell.body_layout.addWidget(o_field)

    # --- \u, \h, \z -------------------------------------------------
    u_chk = _check("Include paragraphs with a direct outline level (\\u)", init.use_outline_levels)
    h_chk = _check("Make entries hyperlinks to their heading (\\h)", init.hyperlinks)
    z_chk = _check("Hide leader && page numbers in web view (\\z)", init.hide_in_web)
    flags, flags_lay = _field("Options", theme=theme)
    for chk in (u_chk, h_chk, z_chk):
        flags_lay.addWidget(chk)
    shell.body_layout.addWidget(flags)

    # --- \p separator ----------------------------------------------
    sep_field, sep_lay = _field("Label / page-number separator (\\p)", theme=theme)
    sep_in = QLineEdit()
    sep_in.setPlaceholderText("tab (default)")
    sep_in.setText(init.separator or "")
    sep_lay.addWidget(sep_in)
    shell.body_layout.addWidget(sep_field)

    # --- live instruction preview ----------------------------------
    instr_field, instr_lay = _field("Field instruction", theme=theme)
    instr = QLabel()  # ``sw-toc-instr``
    instr.setObjectName("sw-toc-instr")
    instr.setWordWrap(True)
    instr.setAutoFillBackground(True)
    instr.setPalette(_instr_palette(theme))
    instr_lay.addWidget(instr)
    shell.body_layout.addWidget(instr_field)

    cancel = QPushButton("Cancel")
    cancel.setObjectName("sw-toc-btn")
    apply = QPushButton("Apply")
    apply.setObjectName("sw-toc-btn-primary")
    apply.setPalette(accent_button_palette(theme))
    shell.foot_layout.addWidget(cancel)
    shell.foot_layout.addWidget(apply)

    def read() -> TocSwitches:
        outline: LevelRange | None = None
        if o_toggle.isChecked():  
            start = max(1, min(9, from_in.value() or 1))  
            end = max(start, min(9, to_in.value() or start))  
            outline = LevelRange(from_=start, to=end)
        text = sep_in.text()
        return TocSwitches(
            outline_range=outline,
            use_outline_levels=u_chk.isChecked(),
            # - preserve the \t / \n switches this modal doesn't edit
            custom_styles=init.custom_styles if init.custom_styles else None,
            hyperlinks=h_chk.isChecked(),
            hide_page_number_range=init.hide_page_number_range,
            separator=text if len(text) > 0 else None,  
            hide_in_web=z_chk.isChecked(),
        )

    def refresh() -> None:
        dim = not o_toggle.isChecked()
        o_range.setProperty("dimmed", dim)
        from_in.setEnabled(not dim)  
        to_in.setEnabled(not dim)
        # Inline-built instruction string (mirrors shared buildTocInstruction).
        sw = read()  
        parts = ["TOC"]
        if sw.outline_range is not None:  
            parts.append(f'\\o "{sw.outline_range.from_}-{sw.outline_range.to}"')
        if sw.use_outline_levels:  
            parts.append("\\u")
        if sw.hyperlinks:  
            parts.append("\\h")
        if sw.separator is not None:  
            parts.append(f'\\p "{escape_toc_quoted(sw.separator)}"')
        if sw.hide_in_web:  
            parts.append("\\z")
        instr.setText(f" {' '.join(parts)} ")  

    for chk in (o_toggle, u_chk, h_chk, z_chk):  # ``change``
        chk.toggled.connect(lambda _c=False: refresh())
    from_in.valueChanged.connect(lambda _v=0: refresh())  # ``input``
    to_in.valueChanged.connect(lambda _v=0: refresh())
    sep_in.textChanged.connect(lambda _t="": refresh())

    def apply_clicked() -> None:
        o.on_apply(read())
        shell.close()

    cancel.clicked.connect(shell.close)  
    apply.clicked.connect(apply_clicked)

    refresh()  
    shell.show()
    return TocPropertiesHandle(
        shell=shell,
        outline_toggle=o_toggle,
        from_spin=from_in,
        to_spin=to_in,
        use_outline=u_chk,
        hyperlinks=h_chk,
        hide_web=z_chk,
        separator=sep_in,
        instruction=instr,
        cancel=cancel,
        apply=apply,
        read=read,
        refresh=refresh,
    )
