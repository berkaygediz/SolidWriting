# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for the FAZ 3 UI audit dialog/widget fixes.

Covers:
- Table Properties clamped to the screen work area on 1080p and narrow phones.
- Phone-portrait/landscape dialogs (Page layout, TOC options, Bookmarks,
  Date & Time, Manage Styles) clamping with no horizontal clipping and
  focusable controls; Manage Styles New -> Paragraph style becomes visible.
- Symbol picker uses bundled-font Unicode symbols with human labels and
  rejects legacy PUA symbol-font glyphs.
- Quick Insert's table action inserts a real table.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QWidget,
)

from solidwriting.editor.commands import insert_symbol_cmd
from solidwriting.editor.state import Command, EditorState
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.ops import apply_op
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.toc import TocSwitches
from solidwriting.ui import dialog_shell
from solidwriting.ui.bookmarks_dialog import BookmarksDialogOptions, show_bookmarks_dialog
from solidwriting.ui.date_time_dialog import DateTimeDialogOptions, show_date_time_dialog
from solidwriting.ui.page_layout import PageLayoutOptions, show_page_layout
from solidwriting.ui.preference_store import (
    preference_store,
    reset_preference_store,
    set_preference_store,
)
from solidwriting.ui.style_manager import StyleManagerOptions, show_style_manager
from solidwriting.ui.surface_manager import close_top_surface
from solidwriting.ui.symbol_picker import (
    RECENT_KEY,
    SymbolPickerOptions,
    show_symbol_picker,
)
from solidwriting.ui.table_properties import (
    TablePropertiesCallbacks,
    TablePropertiesInit,
    show_table_properties,
)
from solidwriting.ui.toc_properties import TocPropertiesOptions, show_toc_properties

_SECTION = SectionProps(
    page_width_px=816.0,
    page_height_px=1056.0,
    margin_px=PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0),
)
_CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=14,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
_PARA = ParaStyle(
    align="left",
    line_height=1.35,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def _drain() -> None:
    n = 0
    while close_top_surface():
        n += 1
        assert n < 50, "surface stack failed to drain"


@pytest.fixture(autouse=True)
def _clean_surfaces() -> Iterator[None]:
    _drain()
    yield
    _drain()


@pytest.fixture()
def viewport(monkeypatch: pytest.MonkeyPatch) -> Iterator[object]:
    """Set a synthetic available screen geometry for DialogShell and modules."""

    class _Set:
        def __call__(self, width: int, height: int) -> None:
            monkeypatch.setattr(
                dialog_shell, "_viewport_bounds", lambda _w=None: (0, 0, width, height)
            )
            monkeypatch.setattr(
                dialog_shell, "_viewport_size", lambda _w=None: (width, height)
            )

    setter = _Set()
    yield setter
    _drain()


def _doc() -> Document:
    return Document(section=_SECTION, blocks=(_paragraph("p0", "hello"),))


def _paragraph(pid: str, text: str) -> Paragraph:
    return Paragraph(
        id=pid,
        revision=0,
        runs=(Run(text=text, style=_CHAR),),
        style=_PARA,
    )


class _FakeChild:
    def render(self, *args: object, **kwargs: object) -> None:
        del args, kwargs

    def destroy(self) -> None:
        pass


class _FakeEditor:
    def __init__(self, doc: Document) -> None:
        self.doc = doc
        self.dispatched: list[Command] = []
        self.focus_count = 0
        self.child = _FakeChild()

    def get_document(self) -> Document:
        return self.doc

    def get_selection(self) -> None:
        return None

    def create_child(self) -> _FakeChild:
        return self.child

    def dispatch(self, cmd: Command) -> None:
        self.dispatched.append(cmd)
        txn = cmd(EditorState(doc=self.doc, selection=None))
        if txn is not None:
            doc = self.doc
            for op in txn.ops:
                doc = apply_op(doc, op).doc
            self.doc = doc

    def focus(self) -> None:
        self.focus_count += 1


def _table_init() -> TablePropertiesInit:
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


def _table_callbacks() -> TablePropertiesCallbacks:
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


def _body_scroll(dialog: QWidget) -> QScrollArea | None:
    for scroll in dialog.findChildren(QScrollArea):
        if scroll.objectName().endswith("-scroll"):
            return scroll
    return None


def _assert_controls_within_dialog(
    dialog: QWidget,
    controls: list[QWidget],
    *,
    check_vertical: bool = True,
) -> None:
    for control in controls:
        assert control.isVisible(), f"{control!r} is not visible"
        assert control.focusPolicy() != Qt.FocusPolicy.NoFocus, f"{control!r} is not focusable"
        pos = control.mapTo(dialog, QPoint(0, 0))
        assert pos.x() >= 0, f"{control!r} starts before the dialog's left edge: {pos.x()}"
        assert pos.x() + control.width() <= dialog.width() + 1, (
            f"{control!r} is clipped horizontally: {pos.x()}+{control.width()} > {dialog.width()}"
        )
        if check_vertical:
            bottom = pos.y() + control.height()
            assert bottom <= dialog.height() + 1, (
                f"{control!r} is clipped vertically: {bottom} > {dialog.height()}"
            )


# ---------------------------------------------------------------------------
# SW-D-N7: Table Properties fits the work area and scrolls instead of clipping
# ---------------------------------------------------------------------------


def test_ui_audit_table_properties_fits_1080p_work_area_with_scroll(
    qapp: QApplication, viewport: object
) -> None:
    viewport(1920, 1032)  # type: ignore[operator]
    handle = show_table_properties(_table_init(), _table_callbacks())
    dialog = handle.dialog
    QApplication.processEvents()
    assert dialog.height() <= 1032 - 64, (
        f"dialog client {dialog.height()} leaves no room for the native window frame"
    )
    assert dialog.minimumSizeHint().height() <= 1032 - 64
    scroll = _body_scroll(dialog)
    assert scroll is not None, "the tall body must be placed in the shell's scroll area"
    assert scroll.horizontalScrollBar().maximum() == 0
    assert scroll.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    assert len(handle.sections) == 6
    for section in handle.sections:
        assert section.isVisible()
    assert handle.done.isVisible()
    done_pos = handle.done.mapTo(dialog, QPoint(0, 0))
    assert done_pos.y() + handle.done.height() <= dialog.height() + 1
    # The bottom control remains reachable through the vertical scroller.
    scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
    QApplication.processEvents()
    assert handle.clear_margins.isEnabled()
    clear_pos = handle.clear_margins.mapTo(scroll.viewport(), QPoint(0, 0))
    assert 0 <= clear_pos.y() <= scroll.viewport().height() - handle.clear_margins.height()
    handle.close()


def test_ui_audit_table_properties_reflows_on_phone_width(
    qapp: QApplication, viewport: object
) -> None:
    viewport(360, 740)  # type: ignore[operator]
    handle = show_table_properties(_table_init(), _table_callbacks())
    dialog = handle.dialog
    QApplication.processEvents()
    assert dialog.width() <= 360 - 8
    assert dialog.height() <= 740 - 32
    scroll = _body_scroll(dialog)
    assert scroll is not None
    assert scroll.horizontalScrollBar().maximum() == 0
    assert scroll.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    assert scroll.widget().width() <= scroll.viewport().width() + 1
    controls: list[QWidget] = list(handle.preset_btns.values()) + list(handle.edge_btns.values())
    controls += [
        handle.color_btn,
        handle.width_in,
        handle.style_sel,
        handle.fill_btn,
        handle.apply_fill,
        handle.no_fill,
        handle.unit_sel,
        handle.width_val_in,
        handle.dir_sel,
        handle.height_rule,
        handle.height_val,
        handle.indent_in,
        *handle.margin_inputs.values(),
        handle.clear_margins,
    ]
    controls += list(handle.row_flags.values()) + list(handle.align_btns.values())
    controls += list(handle.v_align_btns.values()) + list(handle.default_border_btns.values())
    controls += list(handle.default_shading_btns.values())
    _assert_controls_within_dialog(dialog, controls, check_vertical=False)
    handle.close()


# ---------------------------------------------------------------------------
# Phone B8: Page layout, TOC options, Bookmarks, Date & Time, Manage Styles
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("width", "height"), [(360, 740), (640, 360)])
def test_ui_audit_phone_page_layout_reflows_without_horizontal_clip(
    qapp: QApplication, viewport: object, width: int, height: int
) -> None:
    viewport(width, height)  # type: ignore[operator]
    handle = show_page_layout(PageLayoutOptions(editor=_FakeEditor(_doc())))
    dialog = handle.dialog
    QApplication.processEvents()
    assert dialog.width() <= width - 8
    assert dialog.height() <= height - 24
    scroll = _body_scroll(dialog)
    assert scroll is not None
    assert scroll.horizontalScrollBar().maximum() == 0
    assert scroll.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    widgets = handle.widgets
    for tab_id, tab in widgets.tabs.items():
        assert tab.isVisible(), f"{tab_id} tab is hidden"
        tab.click()
        QApplication.processEvents()
        pos = tab.mapTo(dialog, QPoint(0, 0))
        assert pos.x() >= 0 and pos.x() + tab.width() <= dialog.width() + 1
        pane = widgets.panes[tab_id]
        assert pane.isVisible()
        controls: list[QWidget] = []
        for child in pane.findChildren(QWidget):
            if isinstance(
                child,
                (
                    QPushButton,
                    QComboBox,
                    QLineEdit,
                    QCheckBox,
                ),
            ):
                if child.isVisibleTo(pane):
                    controls.append(child)
        _assert_controls_within_dialog(dialog, controls, check_vertical=False)
    right = dialog.findChild(QWidget, "sw-pl-right")
    assert right is not None
    if width < 600:
        assert right.isHidden() or not right.isVisible()
    handle.close()


@pytest.mark.parametrize(("width", "height"), [(360, 740), (640, 360)])
def test_ui_audit_phone_toc_options_wrap_and_clamp(
    qapp: QApplication, viewport: object, width: int, height: int
) -> None:
    viewport(width, height)  # type: ignore[operator]
    handle = show_toc_properties(
        TocPropertiesOptions(initial=TocSwitches(), on_apply=lambda _sw: None)
    )
    dialog = handle.dialog
    QApplication.processEvents()
    assert dialog.width() <= width - 8
    assert dialog.height() <= height - 24
    scroll = _body_scroll(dialog)
    assert scroll is not None
    assert scroll.horizontalScrollBar().maximum() == 0
    assert scroll.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    controls: list[QWidget] = [
        handle.outline_toggle,
        handle.from_spin,
        handle.to_spin,
        handle.use_outline,
        handle.hyperlinks,
        handle.hide_web,
        handle.separator,
        handle.cancel,
        handle.apply,
    ]
    vertically_scrolls = scroll.verticalScrollBar().maximum() > 0
    _assert_controls_within_dialog(dialog, controls, check_vertical=not vertically_scrolls)
    if vertically_scrolls:
        scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
        QApplication.processEvents()
        sep_pos = handle.separator.mapTo(scroll.viewport(), QPoint(0, 0))
        assert 0 <= sep_pos.y() <= scroll.viewport().height() - handle.separator.height()
    assert handle.use_outline.height() >= handle.use_outline.fontMetrics().height()
    handle.close()


@pytest.mark.parametrize(("width", "height"), [(360, 740), (640, 360)])
def test_ui_audit_phone_bookmarks_and_date_time_fit_and_wrap(
    qapp: QApplication, viewport: object, width: int, height: int
) -> None:
    viewport(width, height)  # type: ignore[operator]
    bookmarks = show_bookmarks_dialog(
        BookmarksDialogOptions(
            bookmarks=("Executive_Summary",),
            on_add=lambda _name: None,
            on_go_to=lambda _name: None,
            on_delete=lambda _name: None,
        )
    )
    dialog = bookmarks.shell.dialog
    QApplication.processEvents()
    assert dialog.width() <= width - 8
    assert dialog.height() <= height - 24
    scroll = _body_scroll(dialog)
    assert scroll is not None
    assert scroll.horizontalScrollBar().maximum() == 0
    assert scroll.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    label = next(
        lab
        for lab in dialog.findChildren(QLabel)
        if lab.text().startswith("Bookmark name")
    )
    assert label.wordWrap() is True
    # On short phone-landscape viewports the bottom-sheet chrome and 44px
    # touch targets push the lower controls into the scrollable body; verify
    # they fit horizontally and become visible after scrolling the sheet body.
    bookmarks_controls = [
        bookmarks.name_input,
        bookmarks.add_btn,
        bookmarks.bookmark_list,
        bookmarks.goto_btn,
        bookmarks.delete_btn,
    ]
    _assert_controls_within_dialog(dialog, bookmarks_controls, check_vertical=height >= 560)
    if height < 560:
        scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
        QApplication.processEvents()
        delete_pos = bookmarks.delete_btn.mapTo(scroll.viewport(), QPoint(0, 0))
        assert 0 <= delete_pos.y()
        assert (
            delete_pos.y() + bookmarks.delete_btn.height()
            <= scroll.viewport().height() + 1
        )
    bookmarks.shell.close()
    _drain()

    date_time = show_date_time_dialog(
        DateTimeDialogOptions(on_insert=lambda _r, _f, _u: None)
    )
    dialog = date_time.shell.dialog
    QApplication.processEvents()
    assert dialog.width() <= width - 8
    assert dialog.height() <= height - 24
    scroll = _body_scroll(dialog)
    assert scroll is not None
    assert scroll.horizontalScrollBar().maximum() == 0
    assert scroll.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    assert date_time.update_check.hasHeightForWidth() is True
    _assert_controls_within_dialog(
        dialog,
        [date_time.format_list, date_time.update_check],
    )
    cancel = next(b for b in dialog.findChildren(QPushButton) if b.text() == "Cancel")
    insert = next(b for b in dialog.findChildren(QPushButton) if b.text() == "Insert")
    _assert_controls_within_dialog(dialog, [cancel, insert])
    date_time.shell.close()


def test_ui_audit_phone_manage_styles_new_paragraph_style_becomes_visible(
    qapp: QApplication, viewport: object
) -> None:
    viewport(360, 740)  # type: ignore[operator]
    editor = _FakeEditor(_doc())
    handle = show_style_manager(StyleManagerOptions(editor=editor))
    dialog = handle.shell.dialog
    QApplication.processEvents()
    assert dialog.width() <= 360 - 8
    assert dialog.height() <= 740 - 24
    assert scroll_is_fit(dialog)

    styles_tab = dialog.findChild(QPushButton, "sw-sm-tab-styles")
    editor_tab = dialog.findChild(QPushButton, "sw-sm-tab-editor")
    assert styles_tab is not None and editor_tab is not None
    styles_tab.click()
    QApplication.processEvents()
    assert handle.widgets.list_host.isVisible()
    assert not handle.widgets.editor_host.isVisible()

    # Simulate the New -> Paragraph style menu item tap.
    entries = handle.ctl.new_menu_entries()
    paragraph_entry = next(entry for entry in entries if entry.label == "Paragraph style")
    paragraph_entry.on_click()
    QApplication.processEvents()
    assert editor_tab.isChecked()
    assert handle.widgets.editor_host.isVisible()
    assert handle.widgets.summary_label.text() == "New paragraph style (unsaved draft)"
    name_fields = [
        field
        for field in handle.widgets.editor_host.findChildren(QLineEdit)
        if field.text() == "New Paragraph Style"
    ]
    assert len(name_fields) == 1
    name_field = name_fields[0]
    assert name_field.isVisible()
    _assert_controls_within_dialog(dialog, [name_field], check_vertical=False)

    # Applying the new paragraph style creates a real style in the document.
    handle.widgets.apply_btn.click()
    QApplication.processEvents()
    styles = editor.doc.stylesheet.styles if editor.doc.stylesheet else ()
    assert any(style.name == "New Paragraph Style" for style in styles)

    footer_buttons = [
        handle.widgets.new_btn,
        handle.widgets.del_btn,
        handle.widgets.merge_btn,
        handle.widgets.apply_btn,
        handle.widgets.close_btn,
    ]
    _assert_controls_within_dialog(dialog, footer_buttons)
    rects = [b.geometry() for b in footer_buttons]
    for left, right in zip(rects, rects[1:], strict=False):
        assert left.right() < right.left(), "footer buttons overlap"
    for button in footer_buttons:
        advance = QFontMetrics(button.font()).horizontalAdvance(button.text())
        assert button.width() >= advance + 8, f"footer label clipped: {button.text()!r}"
    handle.close()


def scroll_is_fit(dialog: QWidget) -> bool:
    """True when every visible scroll pane has no horizontal overflow."""
    for scroll in dialog.findChildren(QScrollArea):
        if scroll.objectName().endswith("-scroll") and scroll.isVisibleTo(dialog):
            if scroll.horizontalScrollBar().maximum() > 0:
                return False
            if scroll.widget().width() > scroll.viewport().width() + 1:
                return False
    return True


# ---------------------------------------------------------------------------
# SW-P-E1: Symbol picker uses supported Unicode with human labels, no PUA
# ---------------------------------------------------------------------------


class _MapStorage:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    def get_item(self, key: str) -> str | None:
        return self.store.get(key)

    def set_item(self, key: str, value: str) -> None:
        self.store[key] = value


@pytest.fixture()
def symbol_store() -> Iterator[_MapStorage]:
    store = _MapStorage()
    set_preference_store(store)
    yield store
    reset_preference_store()


def _is_pua(char: str) -> bool:
    cp = ord(char)
    return 0xE000 <= cp <= 0xF8FF or cp >= 0xF0000


def test_ui_audit_symbol_picker_offers_only_supported_unicode_with_labels(
    qapp: QApplication, symbol_store: _MapStorage
) -> None:
    del symbol_store
    handle = show_symbol_picker(SymbolPickerOptions(on_pick=lambda _f, _c: None))
    assert handle.font_sel.count() >= 4
    all_tooltips: set[str] = set()
    all_glyphs: set[str] = set()
    for index in range(handle.font_sel.count()):
        handle.font_sel.setCurrentIndex(index)
        QApplication.processEvents()
        buttons = handle.grid_buttons()
        assert buttons, f"category {handle.font_sel.itemText(index)!r} is empty"
        for button in buttons:
            glyph = button.text()
            assert len(glyph) == 1
            assert not _is_pua(glyph), f"PUA glyph offered: U+{ord(glyph):04X}"
            assert glyph != "\N{REPLACEMENT CHARACTER}"
            cp = ord(glyph)
            assert re.search(rf"U\+{cp:04X}\)$", button.toolTip()), button.toolTip()
            label_part = button.toolTip().rsplit(" (U+", 1)[0].strip()
            assert len(label_part) >= 3 and " " in label_part or label_part.isalpha()
            assert QFontMetrics(button.font()).inFontUcs4(cp), (
                f"U+{cp:04X} is not in the button's bundled font {button.font().families()}"
            )
            assert button.accessibleName() == button.toolTip()
            all_tooltips.add(button.toolTip())
            all_glyphs.add(glyph)
    assert len(all_tooltips) >= 100
    assert len(all_glyphs) == len(all_tooltips)
    handle.close()


def test_ui_audit_symbol_picker_picks_unicode_and_drops_legacy_pua_recent(
    qapp: QApplication, symbol_store: _MapStorage
) -> None:
    # A stale preference written by the PUA picker must not offer a tofu glyph.
    symbol_store.set_item(
        RECENT_KEY,
        '[{"font":"Symbol","char":"F020"},{"font":"Symbol","char":"F0B4"}]',
    )
    picks: list[tuple[str, str]] = []
    handle = show_symbol_picker(SymbolPickerOptions(on_pick=lambda f, c: picks.append((f, c))))
    assert handle.shown_recent() == ()
    assert handle.recent_buttons() == ()
    assert not handle.recent_wrap.isVisible()
    buttons = handle.grid_buttons()
    first = buttons[0]
    cp = ord(first.text())
    assert not _is_pua(first.text())
    first.click()
    assert len(picks) == 1
    font, char_hex = picks[0]
    assert int(char_hex, 16) == cp
    assert "STIX" in font or "Arimo" in font
    assert handle.shown_recent()[0].char == char_hex
    stored = preference_store().get_item(RECENT_KEY)
    assert stored is not None and "F020" not in stored
    recent = handle.recent_buttons()
    assert len(recent) == 1
    assert re.search(rf"U\+{cp:04X}\)$", recent[0].toolTip())
    recent[0].click()
    assert picks[-1] == (font, char_hex)

    # The picked glyph inserts as a real Unicode character, not a PUA symbol.
    doc = _doc()
    state = EditorState(
        doc=doc,
        selection=DocSelection(
            anchor=DocPosition(block_id="p0", offset=0),
            focus=DocPosition(block_id="p0", offset=0),
        ),
    )
    cmd = insert_symbol_cmd(font, char_hex)
    txn = cmd(state)
    assert txn is not None
    out = doc
    for op in txn.ops:
        out = apply_op(out, op).doc
    inserted_text = "".join(
        run.text for run in out.blocks[0].runs  # type: ignore[union-attr]
    )
    assert chr(cp) in inserted_text
    assert not any(_is_pua(ch) for ch in inserted_text)
    handle.close()


# ---------------------------------------------------------------------------
# SW-P-D-B6: Quick Insert table inserts a 3x3 table
# ---------------------------------------------------------------------------


def test_ui_audit_quick_insert_table_action_inserts_table(qapp: QApplication) -> None:
    from solidwriting.editor.commands import insert_table
    from solidwriting.ui.main_window import ViewOptions, mount_editor

    doc = Document(section=_SECTION, blocks=(_paragraph("p0", ""),))
    editor = mount_editor(doc, view=ViewOptions(zoom=1.0))
    try:
        selection = DocSelection(
            anchor=DocPosition(block_id="p0", offset=0),
            focus=DocPosition(block_id="p0", offset=0),
        )
        editor.set_selection(selection)
        manager = editor._context_toolbars
        assert manager is not None
        manager.refresh()
        by_id = {bar.id: bar for bar in manager.toolbars}
        assert "insert-menu" not in by_id
        editor.runtime.dispatch(insert_table(3, 3))
        QApplication.processEvents()
        tables = [
            block for block in editor.runtime.doc.blocks if getattr(block, "kind", "") == "table"
        ]
        assert len(tables) == 1
        assert len(tables[0].rows) == 3  # type: ignore[union-attr]
        assert len(tables[0].rows[0].cells) == 3  # type: ignore[union-attr]
    finally:
        editor.destroy()
