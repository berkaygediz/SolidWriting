# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Five-theme regression coverage for Manage Styles and the native dialog family.

The dialog palettes are built from theme tokens, not from a light/dark pair.
These tests open the real surfaces under every registered theme and assert
readable ink, themed grounds, themed borders and themed scrollbars.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from e2e_helpers import CHAR, doc_of
from e2e_helpers import build as build
from PySide6.QtCore import QPoint
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QComboBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QWidget,
)

from solidwriting.editor.commands import NamedStyleSpec
from solidwriting.model.lists import bullet_list_definition
from solidwriting.model.sdt import SdtProps
from solidwriting.model.table_styles import TableStyle
from solidwriting.model.toc import TocSwitches
from solidwriting.ui import dialog_shell, mobile_sheet
from solidwriting.ui.columns_dialog import ColumnsDialogOptions, show_columns_dialog
from solidwriting.ui.command_palette import PaletteCommand, show_command_palette
from solidwriting.ui.diagnostics_dialog import open_diagnostics_preview_dialog
from solidwriting.ui.field_constructor import FieldConstructorOptions, show_field_constructor
from solidwriting.ui.input_dialog import InputDialogOptions, show_input_dialog
from solidwriting.ui.native_theme import (
    DARK_THEMES,
    THEME_NAMES,
    build_palette,
    colors_for,
    contrast_ratio,
    scrollbar_stylesheet,
    theme_pick,
)
from solidwriting.ui.paragraph_dialog import (
    ParagraphDialogCallbacks,
    ParagraphDialogInit,
    show_paragraph_dialog,
)
from solidwriting.ui.phase3_dialogs import CustomizeShortcutsDialog, WatermarkDialog
from solidwriting.ui.ribbon_tab_insert import _CellFace
from solidwriting.ui.ribbon_widgets import (
    _CELL_EDGE,
    _CELL_FILL,
    _CELL_ON_EDGE,
    _CELL_ON_FILL,
    _paint_pop_select,
)
from solidwriting.ui.sdt_inspector import SdtInspectorData, show_sdt_inspector
from solidwriting.ui.style_editor_list import (
    ListStyleEditorInit,
    mount_list_style_editor,
)
from solidwriting.ui.style_editor_table import (
    TableStyleEditorInit,
    mount_table_style_editor,
)
from solidwriting.ui.style_editor_text import (
    TextStyleEditorInit,
    mount_text_style_editor,
)
from solidwriting.ui.style_manager import StyleManagerOptions, show_style_manager
from solidwriting.ui.surface_manager import close_top_surface
from solidwriting.ui.table_properties import (
    TablePropertiesCallbacks,
    TablePropertiesInit,
    show_table_properties,
)
from solidwriting.ui.toc_properties import TocPropertiesOptions, show_toc_properties
from solidwriting.ui.ui_tokens import tokens_for

_FIVE = frozenset(THEME_NAMES)
_DARK_SURFACES = frozenset(DARK_THEMES)


def _drain() -> None:
    n = 0
    while close_top_surface():
        n += 1
        assert n < 50, "surface stack failed to drain"


@pytest.fixture(autouse=True)
def _clean_theme_surfaces() -> Iterator[None]:
    _drain()
    yield
    _drain()


def _hex(widget: QWidget, role: QPalette.ColorRole) -> str:
    return widget.palette().color(QPalette.ColorGroup.Active, role).name()


def _contrast(fg: str, bg: str) -> float:
    return contrast_ratio(fg, bg)


# ---------------------------------------------------------------------------
# Static guard: every UI theme-hex table must name all seven themes
# ---------------------------------------------------------------------------


def test_every_ui_theme_hex_table_covers_all_themes() -> None:
    """No UI module may reintroduce a light/dark-only theme map."""
    checked = 0
    for path in sorted(Path("solidwriting/ui").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Dict):
                keys = [
                    k.value
                    for k in node.keys
                    if isinstance(k, ast.Constant) and isinstance(k.value, str)
                ]
                if "light" in keys or "dark" in keys:
                    checked += 1
                    missing = _FIVE - set(keys)
                    assert not missing, f"{path.name}:{node.lineno} missing {sorted(missing)}"
            elif isinstance(node, ast.DictComp):
                generator = node.generators[0]
                if isinstance(generator.iter, ast.Name) and generator.iter.id == "THEME_NAMES":
                    checked += 1
                elif isinstance(generator.iter, (ast.Tuple, ast.List, ast.Set)):
                    keys = [
                        e.value
                        for e in generator.iter.elts
                        if isinstance(e, ast.Constant) and isinstance(e.value, str)
                    ]
                    if "light" in keys or "dark" in keys:
                        checked += 1
                        missing = _FIVE - set(keys)
                        assert not missing, f"{path.name}:{node.lineno} missing {sorted(missing)}"
    assert checked >= 40, f"only {checked} theme tables inspected"


# ---------------------------------------------------------------------------
# Manage Styles and its embedded panes
# ---------------------------------------------------------------------------


def test_manage_styles_all_themes_keep_theme_surfaces_and_contrast(build: Any) -> None:
    """Manage Styles renders every workspace palette with readable controls."""
    for theme in THEME_NAMES:
        editor = build(theme_name=theme)
        editor._ribbon_ctl.open_style_manager()
        mgr = editor._ribbon_ctl._style_mgr
        assert mgr is not None, f"{theme}: no Manage Styles dialog"
        try:
            dlg = mgr.shell.dialog
            w = mgr.widgets
            window = build_palette(theme).color(QPalette.ColorRole.Window).name()
            assert dlg.styleSheet() == "", f"{theme}: dialog wears a sheet"
            assert _hex(dlg, QPalette.ColorRole.Window) == window
            assert _hex(w.editor_host, QPalette.ColorRole.Window) == window
            assert _hex(w.list_host, QPalette.ColorRole.Window) != "#ffffff", (
                f"{theme}: rail ground washed out"
            )
            assert _hex(w.preview_col, QPalette.ColorRole.Window) == _hex(
                w.list_host, QPalette.ColorRole.Window
            )
            headings = [
                lab
                for lab in w.list_host.findChildren(QLabel)
                if lab.objectName() == "h4"
            ]
            assert len(headings) == 4, f"{theme}: missing section captions"
            for lab in headings:
                ink = _hex(lab, QPalette.ColorRole.WindowText)
                ground = _hex(w.list_host, QPalette.ColorRole.Window)
                assert _contrast(ink, ground) >= 4.5, (theme, lab.text(), ink, ground)
            fields = dlg.findChildren(QLineEdit)
            assert fields, f"{theme}: no Manage Styles fields"
            field_base = colors_for(theme).base
            for field in fields:
                assert _hex(field, QPalette.ColorRole.Base) == field_base
                text = _hex(field, QPalette.ColorRole.Text)
                assert _contrast(text, field_base) >= 4.5, (theme, text, field_base)
                border = _hex(field, QPalette.ColorRole.Light)
                assert _contrast(border, field_base) >= 3.0, (
                    theme,
                    border,
                    field_base,
                )
            for button in (
                w.new_btn,
                w.del_btn,
                w.merge_btn,
                w.apply_btn,
                w.close_btn,
            ):
                assert (
                    _contrast(
                        _hex(button, QPalette.ColorRole.ButtonText),
                        _hex(button, QPalette.ColorRole.Button),
                    )
                    >= 4.5
                ), (theme, button.text())
            for scroll in dlg.findChildren(QScrollArea):
                if scroll.objectName() in (
                    "sw-sm-list-scroll",
                    "sw-sm-editor-scroll",
                ):
                    assert (
                        scroll.verticalScrollBar().styleSheet()
                        == scrollbar_stylesheet(theme)
                    ), (theme, scroll.objectName())
            image = dlg.grab().toImage()
            rail_point = w.list_host.mapTo(dlg, QPoint(8, 8))
            assert image.pixelColor(rail_point).name() == _hex(
                w.list_host, QPalette.ColorRole.Window
            ), f"{theme}: rail strip rendered the wrong ground"
            if theme in _DARK_SURFACES:
                assert image.pixelColor(8, 8).lightness() < 80
        finally:
            mgr.close()
        citation = editor.open_insert_citation_dialog()
        try:
            citation.show()
            assert (
                _hex(citation, QPalette.ColorRole.Window)
                == build_palette(theme).color(QPalette.ColorRole.Window).name()
            ), theme
            citation_field = citation.findChild(QLineEdit)
            assert citation_field is not None
            assert _hex(citation_field, QPalette.ColorRole.Base) == colors_for(theme).base
            assert (
                _contrast(
                    _hex(citation_field, QPalette.ColorRole.Text),
                    colors_for(theme).base,
                )
                >= 4.5
            ), theme
        finally:
            citation.close()


def test_style_editors_use_theme_controls_for_list_and_table_panes(qapp: Any) -> None:
    """The List and Table style panes use the same theme field tokens."""
    for theme in THEME_NAMES:
        host = QWidget()
        host.resize(420, 640)
        try:
            char_ctl = mount_text_style_editor(
                host,
                TextStyleEditorInit(
                    spec=NamedStyleSpec(name="Body", type="paragraph"),
                    resolved_char={},
                    resolved_para={},
                    based_on_options=(),
                    is_new=True,
                ),
                theme=theme,
            )
            char_ctl.dispose()
            list_ctl = mount_list_style_editor(
                host,
                ListStyleEditorInit(
                    definition=bullet_list_definition("ListA", "\u2022"), is_new=True
                ),
                theme=theme,
            )
            table_ctl = mount_table_style_editor(
                host,
                TableStyleEditorInit(
                    style=TableStyle(
                        id="TblA",
                        name="Table A",
                        conds={},
                        row_band_size=1,
                        col_band_size=1,
                    ),
                    is_new=True,
                ),
                theme=theme,
            )
            fields = host.findChildren(QLineEdit)
            selects = host.findChildren(QComboBox)
            buttons = host.findChildren(QPushButton)
            assert fields and selects and buttons, theme
            base = colors_for(theme).base
            for field in fields:
                assert _hex(field, QPalette.ColorRole.Base) == base, theme
                assert (
                    _contrast(
                        _hex(field, QPalette.ColorRole.Text),
                        base,
                    )
                    >= 4.5
                ), theme
                assert (
                    _contrast(
                        _hex(field, QPalette.ColorRole.Light),
                        base,
                    )
                    >= 3.0
                ), theme
            for select in selects:
                ground = _hex(select, QPalette.ColorRole.Button)
                assert ground == base, (theme, ground, base)
                assert (
                    _contrast(
                        _hex(select, QPalette.ColorRole.ButtonText), ground
                    )
                    >= 4.5
                ), theme
            for button in buttons:
                assert (
                    _contrast(
                        _hex(button, QPalette.ColorRole.ButtonText),
                        _hex(button, QPalette.ColorRole.Button),
                    )
                    >= 4.5
                ), (theme, button.text())
            list_ctl.dispose()
            table_ctl.dispose()
        finally:
            host.deleteLater()


# ---------------------------------------------------------------------------
# Scroll-wrapped dialog bodies and compact dialogs
# ---------------------------------------------------------------------------


def _paragraph_init() -> ParagraphDialogInit:
    return ParagraphDialogInit(
        borders=None,
        shading=None,
        contextual_spacing=False,
        line_rule="auto",
        line_height=1.15,
        line_height_px=16.0,
        widow_control=True,
        text_alignment="baseline",
        mirror_indents=False,
        suppress_line_numbers=False,
        adjust_right_ind=False,
    )


def _table_props_init() -> TablePropertiesInit:
    return TablePropertiesInit(
        color="#123456",
        width_px=1.5,
        style="single",
        shading=None,
        range_label="4 cells",
        multi_cell=True,
        table_width=None,
        table_align="center",
        v_align="top",
        text_dir="lrTb",
        row_height=None,
        cant_split=False,
        repeat_header=False,
        table_indent_px=7.4,
        has_table_default_borders=False,
        table_default_shading=None,
        table_default_cell_margin=None,
    )


def _table_props_callbacks() -> TablePropertiesCallbacks:
    return TablePropertiesCallbacks(
        apply_borders=lambda _s, _e: None,
        apply_shading=lambda _f: None,
        apply_table_width=lambda _w: None,
        apply_table_align=lambda _a: None,
        apply_v_align=lambda _v: None,
        apply_text_dir=lambda _d: None,
        apply_row_height=lambda _h: None,
        apply_row_flag=lambda _f, _o: None,
        apply_table_indent=lambda _p: None,
        apply_table_default_borders=lambda _s: None,
        apply_table_default_shading=lambda _f: None,
        apply_table_default_cell_margin=lambda _m: None,
    )


def test_scroll_wrapped_dialog_body_keeps_theme_palette(
    qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A scrolling modal must not repaint its body with the system palette."""
    monkeypatch.setattr(dialog_shell, "_viewport_bounds", lambda _w=None: (0, 0, 800, 600))
    monkeypatch.setattr(dialog_shell, "_viewport_size", lambda _w=None: (800, 600))
    for theme in THEME_NAMES:
        handle = show_table_properties(
            _table_props_init(), _table_props_callbacks(), theme=theme
        )
        try:
            dialog = handle.shell.dialog
            scroll = dialog.findChild(QScrollArea, "sw-tbl-scroll")
            assert scroll is not None, f"{theme}: dialog did not scroll-wrap"
            window = build_palette(theme).color(QPalette.ColorRole.Window).name()
            body = handle.shell.body
            assert _hex(body, QPalette.ColorRole.Window) == window, theme
            assert body.autoFillBackground() is True
            assert _hex(body, QPalette.ColorRole.Window) != "#efefef"
            for field in dialog.findChildren(QLineEdit):
                assert _hex(field, QPalette.ColorRole.Base) == colors_for(theme).base
                assert (
                    _contrast(
                        _hex(field, QPalette.ColorRole.Text), colors_for(theme).base
                    )
                    >= 4.5
                ), theme
            image = dialog.grab().toImage()
            point = body.mapTo(dialog, body.rect().center())
            if 0 <= point.x() < image.width() and 0 <= point.y() < image.height():
                assert image.pixelColor(point).name() == window, theme
        finally:
            handle.close()


def test_compact_dialogs_follow_all_theme_palettes(qapp: Any) -> None:
    """Input, TOC, field constructor and table dialogs use all seven theme palettes."""
    for theme in THEME_NAMES:
        input_handle = show_input_dialog(
            InputDialogOptions(
                title="Input", label="Name", on_submit=lambda _v: None, theme=theme
            )
        )
        try:
            dialog = input_handle.dialog
            window = build_palette(theme).color(QPalette.ColorRole.Window).name()
            assert _hex(dialog, QPalette.ColorRole.Window) == window
            label_ink = _hex(input_handle.label, QPalette.ColorRole.WindowText)
            assert label_ink == colors_for(theme).placeholder_text
            assert _contrast(label_ink, window) >= 4.5, theme
            ok = input_handle.ok
            assert (
                _contrast(
                    _hex(ok, QPalette.ColorRole.ButtonText),
                    _hex(ok, QPalette.ColorRole.Button),
                )
                >= 4.5
            ), theme
        finally:
            input_handle.close()

        toc_handle = show_toc_properties(
            TocPropertiesOptions(initial=TocSwitches(), on_apply=lambda _s: None),
            theme=theme,
        )
        try:
            instr = toc_handle.instruction
            ground = _hex(instr, QPalette.ColorRole.Window)
            ink = _hex(instr, QPalette.ColorRole.WindowText)
            assert _contrast(ink, ground) >= 4.5, (theme, ink, ground)
            if theme not in ("light", "dark"):
                assert ground == tokens_for(theme).surface_subtle, theme
            for label in toc_handle.dialog.findChildren(QLabel):
                if label is instr or not label.text().strip():
                    continue
                label_ink = _hex(label, QPalette.ColorRole.WindowText)
                assert (
                    _contrast(
                        label_ink,
                        build_palette(theme)
                        .color(QPalette.ColorRole.Window)
                        .name(),
                    )
                    >= 4.5
                ), (theme, label.text(), label_ink)
        finally:
            toc_handle.close()

        fc_handle = show_field_constructor(
            FieldConstructorOptions(
                base_style=CHAR,
                on_apply=lambda _s: None,
                on_close=lambda: None,
            ),
            theme=theme,
        )
        try:
            right = fc_handle.dialog.findChild(QWidget, "sw-fc-right")
            assert right is not None
            right_ground = _hex(right, QPalette.ColorRole.Window)
            assert right_ground != "#efefef"
            if theme not in ("light", "dark"):
                assert right_ground == tokens_for(theme).surface_subtle, theme
        finally:
            fc_handle.close()

        columns = show_columns_dialog(
            ColumnsDialogOptions(on_apply=lambda _c, _s: None, theme=theme)
        )
        try:
            assert _hex(columns.shell.dialog, QPalette.ColorRole.Window) == (
                build_palette(theme).color(QPalette.ColorRole.Window).name()
            )
            spin = columns.count_spin
            assert _hex(spin, QPalette.ColorRole.Base) == colors_for(theme).base
            assert (
                _contrast(
                    _hex(spin, QPalette.ColorRole.Text),
                    _hex(spin, QPalette.ColorRole.Base),
                )
                >= 4.5
            ), theme
        finally:
            columns.shell.close()

        sdt = show_sdt_inspector(
            SdtInspectorData(
                id="sdt-theme",
                props=SdtProps(type="dropDown", alias="Pick one", tag="pick"),
                text="Pick one",
                paragraph_count=1,
                char_count=8,
            ),
            theme=theme,
        )
        try:
            sdt_dialog = sdt.dialog
            assert _hex(sdt_dialog, QPalette.ColorRole.Window) == (
                build_palette(theme).color(QPalette.ColorRole.Window).name()
            )
            for label in sdt_dialog.findChildren(QLabel):
                if not label.text().strip() or not label.isVisible():
                    continue
                label_ink = _hex(label, QPalette.ColorRole.WindowText)
                if label_ink == colors_for(theme).window_text:
                    assert (
                        _contrast(
                            label_ink,
                            build_palette(theme)
                            .color(QPalette.ColorRole.Window)
                            .name(),
                        )
                        >= 4.5
                    ), theme
        finally:
            sdt.close()

        inline = show_paragraph_dialog(
            _paragraph_init(),
            ParagraphDialogCallbacks(apply=lambda _p: None),
            theme=theme,
        )
        try:
            for field in inline.dialog.findChildren(QLineEdit):
                assert _hex(field, QPalette.ColorRole.Base) == colors_for(theme).base
                assert (
                    _contrast(
                        _hex(field, QPalette.ColorRole.Text), colors_for(theme).base
                    )
                    >= 4.5
                ), theme
        finally:
            inline.close()


# ---------------------------------------------------------------------------
# Mobile bottom sheets, adaptive dialogs, popovers
# ---------------------------------------------------------------------------


def test_mobile_sheet_dialogs_keep_theme_surfaces(
    qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mobile sheet chrome/body/fields stay themed after scroll wrapping."""
    monkeypatch.setenv("SOLIDWRITING_PLATFORM_PROFILE", "android")
    monkeypatch.setattr(dialog_shell, "_viewport_bounds", lambda _w=None: (0, 0, 390, 700))
    monkeypatch.setattr(dialog_shell, "_viewport_size", lambda _w=None: (390, 700))
    for theme in THEME_NAMES:
        window = build_palette(theme).color(QPalette.ColorRole.Window).name()
        input_handle = show_input_dialog(
            InputDialogOptions(
                title="Input", label="Name", on_submit=lambda _v: None, theme=theme
            )
        )
        try:
            dialog = input_handle.dialog
            assert bool(dialog.property("_swMobileSheet")) is True
            assert _hex(dialog, QPalette.ColorRole.Window) == window
            chrome = dialog.findChild(QWidget, "sw-input-sheet-chrome")
            assert chrome is not None and chrome.isVisible()
            assert _hex(chrome, QPalette.ColorRole.Window) == window
            title = dialog.findChild(QLabel, "sw-input-sheet-title")
            assert title is not None
            assert (
                _contrast(
                    _hex(title, QPalette.ColorRole.WindowText),
                    _hex(title, QPalette.ColorRole.Window),
                )
                >= 4.5
            ), theme
            close_btn = dialog.findChild(QPushButton, "sw-input-sheet-close")
            assert close_btn is not None
            assert (
                _contrast(
                    _hex(close_btn, QPalette.ColorRole.ButtonText),
                    _hex(close_btn, QPalette.ColorRole.Button),
                )
                >= 4.5
            ), theme
            field = input_handle.input
            assert _hex(field, QPalette.ColorRole.Base) == colors_for(theme).base
            assert _hex(field, QPalette.ColorRole.Base) != "#efefef"
            assert (
                _contrast(
                    _hex(field, QPalette.ColorRole.Text),
                    _hex(field, QPalette.ColorRole.Base),
                )
                >= 4.5
            ), theme
        finally:
            input_handle.close()

        table_handle = show_table_properties(
            _table_props_init(), _table_props_callbacks(), theme=theme
        )
        try:
            dialog = table_handle.dialog
            assert bool(dialog.property("_swMobileSheet")) is True
            scroll = dialog.findChild(QScrollArea, "sw-tbl-scroll")
            assert scroll is not None
            body = table_handle.shell.body
            assert _hex(body, QPalette.ColorRole.Window) == window
            assert _hex(body, QPalette.ColorRole.Window) != "#efefef"
            field = dialog.findChild(QLineEdit)
            assert field is not None
            assert _hex(field, QPalette.ColorRole.Base) == colors_for(theme).base
        finally:
            table_handle.close()

        parent = QWidget()
        parent.resize(390, 700)
        parent.setPalette(build_palette(theme))
        parent.show()
        try:
            diag = open_diagnostics_preview_dialog(parent, paths=[])
            try:
                diag.show()
                qapp.processEvents()
                assert diag.findChild(QWidget, "sw-diagnostics-sheet-chrome") is not None
                assert _hex(diag, QPalette.ColorRole.Window) == window
                assert _hex(diag.text_edit, QPalette.ColorRole.Base) == colors_for(theme).base
                assert (
                    _contrast(
                        _hex(diag.text_edit, QPalette.ColorRole.Text),
                        _hex(diag.text_edit, QPalette.ColorRole.Base),
                    )
                    >= 4.5
                ), theme
            finally:
                diag.close()
        finally:
            parent.close()


def test_manage_styles_mobile_sheet_keeps_theme_surfaces(
    qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Manage Styles keeps its chrome and editor fields themed as a phone sheet."""

    class _Preview:
        def render(self, host: object, content: object, opts: object) -> None:
            del host, content, opts

        def destroy(self) -> None:
            pass

    class _Editor:
        def __init__(self) -> None:
            self.doc = doc_of("Hello")

        def get_document(self) -> Any:
            return self.doc

        def dispatch(self, cmd: object) -> None:
            del cmd

        def create_child(self) -> _Preview:
            return _Preview()

        def focus(self) -> None:
            pass

    monkeypatch.setenv("SOLIDWRITING_PLATFORM_PROFILE", "android")
    monkeypatch.setattr(dialog_shell, "_viewport_bounds", lambda _w=None: (0, 0, 390, 700))
    monkeypatch.setattr(dialog_shell, "_viewport_size", lambda _w=None: (390, 700))
    for theme in THEME_NAMES:
        handle = show_style_manager(
            StyleManagerOptions(editor=_Editor(), theme=theme)  # type: ignore[arg-type]
        )
        try:
            dialog = handle.shell.dialog
            window = build_palette(theme).color(QPalette.ColorRole.Window).name()
            assert bool(dialog.property("_swMobileSheet")) is True, theme
            assert _hex(dialog, QPalette.ColorRole.Window) == window, theme
            chrome = dialog.findChild(QWidget, "sw-sm-sheet-chrome")
            assert chrome is not None and chrome.isVisible()
            assert _hex(chrome, QPalette.ColorRole.Window) == window
            title = dialog.findChild(QLabel, "sw-sm-sheet-title")
            assert title is not None
            assert (
                _contrast(
                    _hex(title, QPalette.ColorRole.WindowText),
                    _hex(title, QPalette.ColorRole.Window),
                )
                >= 4.5
            ), theme
            body = handle.shell.body
            assert _hex(body, QPalette.ColorRole.Window) == window
            assert _hex(body, QPalette.ColorRole.Window) != "#efefef"
            fields = dialog.findChildren(QLineEdit)
            assert fields
            for field in fields:
                base = _hex(field, QPalette.ColorRole.Base)
                assert base == colors_for(theme).base, theme
                assert base != "#efefef", theme
                assert (
                    _contrast(
                        _hex(field, QPalette.ColorRole.Text),
                        base,
                    )
                    >= 4.5
                ), theme
        finally:
            handle.close()


def test_adaptive_dialogs_infer_all_themes_from_parent(qapp: Any) -> None:
    """Adaptive dialogs resolve every workspace palette from the parent."""
    for theme in THEME_NAMES:
        parent = QWidget()
        parent.setPalette(build_palette(theme))
        try:
            assert mobile_sheet.infer_theme_name(parent) == theme
            watermark = WatermarkDialog(parent)
            try:
                assert (
                    _hex(watermark, QPalette.ColorRole.Window)
                    == build_palette(theme).color(QPalette.ColorRole.Window).name()
                )
            finally:
                watermark.close()
            customize = CustomizeShortcutsDialog(parent)
            try:
                assert (
                    _hex(customize, QPalette.ColorRole.Window)
                    == build_palette(theme).color(QPalette.ColorRole.Window).name()
                )
            finally:
                customize.close()
        finally:
            parent.deleteLater()


def test_popover_selects_grid_cells_and_command_palette_follow_all_themes(qapp: Any) -> None:
    """Ribbon popovers and the command palette use theme-aware surfaces."""
    for theme in THEME_NAMES:
        combo = QComboBox()
        try:
            _paint_pop_select(combo, theme)
            ground = _hex(combo, QPalette.ColorRole.Base)
            assert ground == colors_for(theme).base
            assert ground != "#efefef"
            assert (
                _contrast(
                    _hex(combo, QPalette.ColorRole.Text), ground
                )
                >= 4.5
            ), theme
            assert (
                _contrast(
                    _hex(combo, QPalette.ColorRole.Light), ground
                )
                >= 3.0
            ), theme
        finally:
            combo.deleteLater()

        cell = QPushButton()
        cell.resize(28, 24)
        try:
            face = _CellFace(cell, theme)
            cell.show()
            qapp.processEvents()
            image = cell.grab().toImage()
            assert image.pixelColor(14, 12).name() == theme_pick(_CELL_FILL, theme)
            face.set_on(True)
            qapp.processEvents()
            image = cell.grab().toImage()
            assert image.pixelColor(14, 12).name() == theme_pick(_CELL_ON_FILL, theme)
            if theme in _DARK_SURFACES:
                assert theme_pick(_CELL_FILL, theme) != "#ffffff"
                assert theme_pick(_CELL_EDGE, theme) != "#c8c6c4"
            assert (
                _contrast(
                    theme_pick(_CELL_FILL, theme),
                    theme_pick(_CELL_EDGE, theme),
                )
                >= 3.0
            ), theme
            assert theme_pick(_CELL_ON_EDGE, theme)
        finally:
            cell.close()
            cell.deleteLater()

        handle = show_command_palette(
            (
                PaletteCommand(
                    id="open",
                    label="Open settings",
                    hint="File",
                    run=lambda: None,
                ),
            ),
            theme=theme,
        )
        try:
            box = handle.dialog.findChild(QWidget, "sw-palette")
            assert box is not None
            assert _hex(box, QPalette.ColorRole.Window) == build_palette(theme).color(
                QPalette.ColorRole.Window
            ).name()
            field_base = _hex(handle.input, QPalette.ColorRole.Base)
            assert field_base == colors_for(theme).base
            assert (
                _contrast(
                    _hex(handle.input, QPalette.ColorRole.Text), field_base
                )
                >= 4.5
            ), theme
        finally:
            handle.close()
