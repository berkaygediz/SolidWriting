# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Native system menu bar (Windows, macOS, Linux) sharing live editor commands."""

from __future__ import annotations

import sys
from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QMenu, QMenuBar

from solidwriting.editor.commands import (
    delete_table_cmd,
    delete_table_column_cmd,
    delete_table_row_cmd,
    insert_endnote_cmd,
    insert_footnote_cmd,
    insert_page_break,
    insert_section_break,
    insert_table,
    insert_table_column_cmd,
    insert_table_row_cmd,
    merge_cells_cmd,
    restart_list_numbering,
    unmerge_cell_cmd,
)
from solidwriting.ui.i18n import tl
from solidwriting.ui.ribbon_widgets import current_format

if TYPE_CHECKING:
    from solidwriting.ui.main_window import EditorApp

__all__ = ["SystemMenuHandle", "build_system_menu_bar"]


class SystemMenuHandle:
    """Handle to the application's native QMenuBar with live enabled-state sync."""

    __slots__ = ("menubar", "menus", "_syncers", "_menu_keys", "_action_keys")

    def __init__(
        self,
        menubar: QMenuBar,
        menus: dict[str, QMenu],
        syncers: list[Callable[[], None]],
        menu_keys: list[tuple[QMenu, str]] | None = None,
        action_keys: list[tuple[QAction, str, str]] | None = None,
    ) -> None:
        self.menubar = menubar
        self.menus = menus
        self._syncers = syncers
        self._menu_keys = list(menu_keys) if menu_keys is not None else []
        self._action_keys = list(action_keys) if action_keys is not None else []

    def sync(self) -> None:
        """Synchronize every menu action's enabled/checked state with live editor state."""
        for fn in self._syncers:
            fn()

    def retranslate(self) -> None:
        """Refresh menu and action labels from the active interface locale catalog."""
        for menu, raw_title in self._menu_keys:
            menu.setTitle(_tl_mnemonic(raw_title))
        for action, raw_label, raw_desc in self._action_keys:
            action.setText(_tl_mnemonic(raw_label))
            if raw_desc:
                translated = tl(raw_desc)
                action.setToolTip(translated)
                action.setStatusTip(translated)


def _tl_mnemonic(text: str) -> str:
    """Translate a menu/action label while preserving a single ``&`` accelerator."""
    clean = text.replace("&&", "\0").replace("&", "").replace("\0", "&")
    translated = tl(clean)
    if translated == clean:
        return text
    return translated.replace("&", "&&")


def _add_action(
    menu: QMenu,
    label: str,
    slot: Callable[[], object],
    *,
    shortcut: str | None = None,
    checkable: bool = False,
    description: str = "",
) -> QAction:
    action = menu.addAction(_tl_mnemonic(label))
    action.setProperty("_sw_i18n_label", label)
    action.setProperty("_sw_i18n_desc", description)
    if shortcut:
        # Display shortcut hint without registering a conflicting duplicate grab
        # (EditorApp's QShortcuts own the window-level bindings).
        action.setShortcut(QKeySequence(shortcut))
        action.setShortcutVisibleInContextMenu(True)
    if description:
        translated_desc = tl(description)
        action.setToolTip(translated_desc)
        action.setStatusTip(translated_desc)
    action.setCheckable(checkable)
    action.triggered.connect(lambda _checked=False, fn=slot: fn())
    return action


def _add_menu(menubar: QMenuBar, title: str) -> QMenu:
    menu = menubar.addMenu(_tl_mnemonic(title))
    menu.setProperty("_sw_i18n_title", title)
    menu.setToolTipsVisible(True)
    return menu


def build_system_menu_bar(app: EditorApp) -> SystemMenuHandle:
    """Attach a cross-platform native QMenuBar to ``app.window``.

    On macOS Qt places the menu bar in the global system menu bar next to the
    Apple menu. On Windows and Linux it integrates with the desktop window menu
    bar (or global desktop menu where supported) and shares the exact same
    command dispatch and live enabled states as the ribbon and shortcuts.
    """
    menubar = app.window.menuBar()
    menubar.clear()
    is_macos = sys.platform == "darwin"
    menubar.setNativeMenuBar(is_macos)
    menubar.setVisible(is_macos)
    syncers: list[Callable[[], None]] = []
    menus: dict[str, QMenu] = {}

    def editable() -> bool:
        return not app.readonly and app.runtime.mode != "view"

    def dispatch(factory: Callable[[], object]) -> None:
        if editable():
            app.runtime.dispatch(factory())  # type: ignore[arg-type]

    # --- File ---------------------------------------------------------------
    file_menu = _add_menu(menubar, "&File")
    menus["file"] = file_menu
    _add_action(
        file_menu, "&Start Screen...", lambda: app.open_start_screen(page="home"),
        description="Return to Start Screen templates and recent documents.",
    )
    _add_action(
        file_menu, "&New Document", app.new_document, shortcut="Ctrl+N",
        description="Create a blank document with default page settings.",
    )
    _add_action(
        file_menu, "&Open...", app.open_docx, shortcut="Ctrl+O",
        description="Open an existing DOCX, ODT, DOC, RTF, or Markdown file.",
    )
    _add_action(
        file_menu, "&Recover Drafts...", lambda: app.open_start_screen(page="recover"),
        description="Inspect and restore local auto-recovery snapshots.",
    )
    file_menu.addSeparator()
    _add_action(
        file_menu, "&Save", app.save_docx, shortcut="Ctrl+S",
        description="Save changes to the current document.",
    )
    _add_action(
        file_menu, "Save &As...", app.save_docx_as, shortcut="Ctrl+Shift+S",
        description="Save the active document under a new path or filename.",
    )
    _add_action(
        file_menu, "&Export...", lambda: app.open_start_screen(page="export"),
        description="Export the document to DOCX, ODT, or PDF.",
    )
    act_autosave = _add_action(
        file_menu,
        "AutoSa&ve",
        lambda: app.set_autosave_enabled(not app.is_autosave_enabled()),
        checkable=True,
        description="Automatically save document edits after short idle intervals.",
    )
    _add_action(
        file_menu, "Document &Info...", lambda: app.open_start_screen(page="info"),
        description="View document path, format, page dimensions, counts, and properties.",
    )
    _add_action(
        file_menu, "&Print...", app.open_print_preview, shortcut="Ctrl+P",
        description="Preview rendered pages and print the active document.",
    )
    file_menu.addSeparator()
    _add_action(
        file_menu,
        "S&ettings...",
        lambda: app._ribbon_ctl.open_settings() if app._ribbon_ctl is not None else None,
        description="Configure appearance, view guides, proofing, Meshranium, and MCP tools.",
    )

    def sync_file() -> None:
        act_autosave.setChecked(app.is_autosave_enabled())
        act_autosave.setEnabled(not app.readonly)

    file_menu.aboutToShow.connect(sync_file)
    syncers.append(sync_file)

    # --- Edit ---------------------------------------------------------------
    edit_menu = _add_menu(menubar, "&Edit")
    menus["edit"] = edit_menu
    act_undo = _add_action(
        edit_menu, "&Undo", lambda: app.runtime.undo(), shortcut="Ctrl+Z",
        description="Undo the most recent document edit.",
    )
    act_redo = _add_action(
        edit_menu, "&Redo", lambda: app.runtime.redo(), shortcut="Ctrl+Y",
        description="Reapply the last undone edit.",
    )
    edit_menu.addSeparator()
    act_cut = _add_action(
        edit_menu, "Cu&t", lambda: app.cut(), shortcut="Ctrl+X",
        description="Cut the current text or object selection to the clipboard.",
    )
    act_copy = _add_action(
        edit_menu, "&Copy", lambda: app.copy(), shortcut="Ctrl+C",
        description="Copy the selected text or object to the clipboard.",
    )
    act_paste = _add_action(
        edit_menu, "&Paste", lambda: app.paste(), shortcut="Ctrl+V",
        description="Paste clipboard content at the caret.",
    )
    act_paste_sp = _add_action(
        edit_menu, "Paste &Special...", app.open_paste_special_dialog,
        description="Choose plain text or formatted paste mode.",
    )
    edit_menu.addSeparator()
    _add_action(
        edit_menu, "Select &All",
        lambda: app._ribbon_ctl.select_all() if app._ribbon_ctl is not None else None,
        shortcut="Ctrl+A",
        description="Select all body paragraphs in the document.",
    )
    _add_action(
        edit_menu, "&Find...", app.open_find, shortcut="Ctrl+F",
        description="Search for matching text across the document.",
    )
    act_replace = _add_action(
        edit_menu, "&Replace...", app.open_find_replace, shortcut="Ctrl+H",
        description="Find and replace text occurrences across the document.",
    )
    _add_action(
        edit_menu, "&Go To...", app.open_go_to_dialog, shortcut="Ctrl+G",
        description="Jump directly to a specific page number.",
    )

    def sync_edit() -> None:
        can_edit = editable()
        act_undo.setEnabled(can_edit and app.runtime.can_undo)
        act_redo.setEnabled(can_edit and app.runtime.can_redo)
        sel = app.runtime.selection
        has_sel = sel is not None and not sel.is_collapsed
        act_cut.setEnabled(can_edit and has_sel)
        act_copy.setEnabled(has_sel or app.selected_object_id() is not None)
        act_paste.setEnabled(can_edit)
        act_paste_sp.setEnabled(can_edit)
        act_replace.setEnabled(can_edit)

    edit_menu.aboutToShow.connect(sync_edit)
    syncers.append(sync_edit)

    # --- View ---------------------------------------------------------------
    view_menu = _add_menu(menubar, "&View")
    menus["view"] = view_menu
    act_nav = _add_action(
        view_menu, "&Navigator", app.toggle_outline, checkable=True,
        description="Toggle the heading outline and search navigator sidebar.",
    )
    act_insp = _add_action(
        view_menu, "&Inspector",
        lambda: app.set_inspector_open(app.inspector.isHidden()),
        checkable=True,
        description="Toggle the formatting and object inspector side pane.",
    )
    act_rev = _add_action(
        view_menu, "&Review Pane",
        lambda: app.set_review_open(app.review.isHidden()),
        checkable=True,
        description="Toggle the comment threads and tracked changes pane.",
    )
    _add_action(
        view_menu, "Document &Tree Inspector...", app.open_document_tree_inspector,
        description="Inspect document structure blocks, sections, and hierarchy.",
    )
    view_menu.addSeparator()
    act_hruler = _add_action(
        view_menu, "Horizontal &Ruler", lambda: app.toggle_ruler(), checkable=True,
        description="Show or hide the horizontal margin and indent ruler.",
    )
    act_vruler = _add_action(
        view_menu, "&Vertical Ruler", lambda: app.toggle_vruler(), checkable=True,
        description="Show or hide the vertical page margin ruler.",
    )
    act_grid = _add_action(
        view_menu, "Alignment &Grid", lambda: app.toggle_grid(), checkable=True,
        description="Display the alignment mesh behind page content.",
    )
    act_twopage = _add_action(
        view_menu, "&Two Pages",
        lambda: app.set_page_layout_mode(
            "single" if app.view.layer.get_page_layout_mode() == "multiple" else "multiple"
        ),
        checkable=True,
        description="Arrange pages side by side in a two-page spread.",
    )
    act_read = _add_action(
        view_menu, "Read &Mode", lambda: app.toggle_read_mode(), checkable=True,
        description="Enter distraction-free reading mode.",
    )
    act_md = _add_action(
        view_menu, "&Markdown Source", lambda: app.toggle_markdown_source(), checkable=True,
        description="View or edit live Markdown representation of the document.",
    )
    act_focus = _add_action(
        view_menu, "&Focus View", app.toggle_focus_view, checkable=True,
        description="Hide toolbars to focus strictly on document pages.",
    )
    view_menu.addSeparator()
    _add_action(
        view_menu, "&Word Count...", app.open_word_count_dialog,
        description="View pages, words, characters, and paragraph counts.",
    )
    _add_action(
        view_menu, "&Columns...", app.open_columns_dialog,
        description="Configure multi-column section layout.",
    )
    _add_action(
        view_menu, "&Date && Time...", app.open_date_time_dialog,
        description="Insert a formatted date or timestamp at the caret.",
    )
    _add_action(
        view_menu, "&Bookmarks...", app.open_bookmarks_dialog,
        description="Add, jump to, or delete named bookmarks.",
    )
    view_menu.addSeparator()
    _add_action(
        view_menu, "Zoom &In", lambda: app.zoom_in_btn.click(),
        description="Zoom closer into the active page.",
    )
    _add_action(
        view_menu, "Zoom &Out", lambda: app.zoom_out_btn.click(),
        description="Zoom out for a broader page overview.",
    )

    def sync_view() -> None:
        act_nav.setChecked(not app.outline.isHidden())
        act_insp.setChecked(not app.inspector.isHidden())
        act_rev.setChecked(not app.review.isHidden())
        act_hruler.setChecked(bool(getattr(app, "show_h_ruler", True)))
        act_vruler.setChecked(bool(getattr(app, "show_v_ruler", False)))
        act_grid.setChecked(bool(app.view.layer.get_show_grid()))
        act_twopage.setChecked(app.view.layer.get_page_layout_mode() == "multiple")
        act_read.setChecked(bool(getattr(app, "_read_mode_active", False)))
        act_md.setChecked(bool(getattr(app, "_markdown_mode", False)))
        act_focus.setChecked(bool(getattr(app, "_focus_view", False)))

    view_menu.aboutToShow.connect(sync_view)
    syncers.append(sync_view)

    # --- Insert -------------------------------------------------------------
    insert_menu = _add_menu(menubar, "&Insert")
    menus["insert"] = insert_menu
    act_pb = _add_action(
        insert_menu, "&Page Break", lambda: dispatch(insert_page_break),
        description="Start a new page after the caret.",
    )
    act_sb = _add_action(
        insert_menu, "&Section Break", lambda: dispatch(insert_section_break),
        description="Insert a section break for independent headers or layout.",
    )
    insert_menu.addSeparator()
    act_tbl = _add_action(
        insert_menu, "&Table (3 x 3)", lambda: dispatch(lambda: insert_table(3, 3)),
        description="Insert a 3-row by 3-column table at the caret.",
    )
    act_link = _add_action(
        insert_menu, "Hyper&link...", app.open_link_dialog, shortcut="Ctrl+K",
        description="Insert or edit a web or bookmark hyperlink.",
    )
    act_sym = _add_action(
        insert_menu, "S&ymbol...",
        lambda: app._ribbon_ctl.open_symbol_picker() if app._ribbon_ctl is not None else None,
        description="Insert special characters and mathematical symbols.",
    )
    insert_menu.addSeparator()
    act_hdr = _add_action(
        insert_menu, "&Header", lambda: app.enter_band_story("header"),
        description="Edit the page header region for the current section.",
    )
    act_ftr = _add_action(
        insert_menu, "Foote&r", lambda: app.enter_band_story("footer"),
        description="Edit the page footer region for the current section.",
    )
    act_wm = _add_action(
        insert_menu, "&Watermark...", app.open_watermark_dialog,
        description="Configure diagonal or subtle background watermarks.",
    )
    act_fn = _add_action(
        insert_menu, "&Footnote", lambda: dispatch(insert_footnote_cmd),
        description="Insert a footnote referenced at the bottom of the page.",
    )
    act_en = _add_action(
        insert_menu, "&Endnote", lambda: dispatch(insert_endnote_cmd),
        description="Insert an endnote collected at the end of the document.",
    )

    def sync_insert() -> None:
        can_edit = editable()
        for act in (
            act_pb, act_sb, act_tbl, act_link, act_sym, act_hdr, act_ftr, act_wm, act_fn, act_en,
        ):
            act.setEnabled(can_edit)

    insert_menu.aboutToShow.connect(sync_insert)
    syncers.append(sync_insert)

    # --- Format -------------------------------------------------------------
    fmt_menu = _add_menu(menubar, "F&ormat")
    menus["format"] = fmt_menu
    act_bold = _add_action(
        fmt_menu, "&Bold", lambda: app.runtime.toggle_style("bold"),
        shortcut="Ctrl+B", checkable=True,
        description="Toggle bold weight on the active text selection.",
    )
    act_italic = _add_action(
        fmt_menu, "&Italic", lambda: app.runtime.toggle_style("italic"),
        shortcut="Ctrl+I", checkable=True,
        description="Toggle italic style on the active text selection.",
    )
    act_under = _add_action(
        fmt_menu, "&Underline", lambda: app.runtime.toggle_style("underline"),
        shortcut="Ctrl+U", checkable=True,
        description="Toggle underline formatting on the active text selection.",
    )
    fmt_menu.addSeparator()
    act_font = _add_action(
        fmt_menu, "&Font...",
        lambda: app._ribbon_ctl.open_font_dialog() if app._ribbon_ctl is not None else None,
        description="Configure font family, size, color, and character effects.",
    )
    act_para = _add_action(
        fmt_menu, "&Paragraph...",
        lambda: app._ribbon_ctl.open_paragraph_dialog() if app._ribbon_ctl is not None else None,
        description="Configure alignment, indentation, line spacing, and borders.",
    )
    act_pgl = _add_action(
        fmt_menu, "Page &Layout...",
        lambda: app._ribbon_ctl.open_page_layout() if app._ribbon_ctl is not None else None,
        description="Configure page margins, orientation, size, and page borders.",
    )
    fmt_menu.addSeparator()
    _add_action(
        fmt_menu, "&Manage Styles...", app.open_style_manager,
        description="Browse, create, modify, and apply document styles.",
    )
    act_tabs = _add_action(
        fmt_menu, "&Tabs...", lambda: app.open_tabs_dialog(),
        description="Set custom left, center, right, and decimal tab stops.",
    )
    act_restart_num = _add_action(
        fmt_menu, "Restart &Numbering at 1", lambda: dispatch(restart_list_numbering),
        description="Restart list numbering at 1 on the active paragraph.",
    )
    act_new_style = _add_action(
        fmt_menu,
        "Create &Style from Selection...",
        lambda: app.open_create_style_from_selection(),
        description="Save current paragraph formatting as a reusable style.",
    )

    def sync_format() -> None:
        can_edit = editable()
        fmt = current_format(app)
        act_bold.setEnabled(can_edit)
        act_bold.setChecked(bool(fmt.bold))
        act_italic.setEnabled(can_edit)
        act_italic.setChecked(bool(fmt.italic))
        act_under.setEnabled(can_edit)
        act_under.setChecked(bool(fmt.underline))
        act_font.setEnabled(can_edit)
        act_para.setEnabled(can_edit)
        act_pgl.setEnabled(can_edit)
        act_tabs.setEnabled(can_edit)
        act_restart_num.setEnabled(can_edit)
        act_new_style.setEnabled(can_edit)

    fmt_menu.aboutToShow.connect(sync_format)
    syncers.append(sync_format)

    # --- Table --------------------------------------------------------------
    tbl_menu = _add_menu(menubar, "&Table")
    menus["table"] = tbl_menu
    act_ra = _add_action(
        tbl_menu, "Insert Row &Above", lambda: dispatch(lambda: insert_table_row_cmd("above")),
        description="Insert a blank row immediately above the current row.",
    )
    act_rb = _add_action(
        tbl_menu, "Insert Row &Below", lambda: dispatch(lambda: insert_table_row_cmd("below")),
        description="Insert a blank row immediately below the current row.",
    )
    act_cl = _add_action(
        tbl_menu, "Insert Column &Left", lambda: dispatch(lambda: insert_table_column_cmd("left")),
        description="Insert a blank column immediately to the left.",
    )
    act_cr = _add_action(
        tbl_menu,
        "Insert Column &Right",
        lambda: dispatch(lambda: insert_table_column_cmd("right")),
        description="Insert a blank column immediately to the right.",
    )
    tbl_menu.addSeparator()
    act_merge = _add_action(
        tbl_menu, "&Merge Cells", lambda: dispatch(merge_cells_cmd),
        description="Combine the selected contiguous table cells.",
    )
    act_unmerge = _add_action(
        tbl_menu, "&Unmerge Cell", lambda: dispatch(unmerge_cell_cmd),
        description="Split a merged cell back into grid cells.",
    )
    tbl_menu.addSeparator()
    act_dr = _add_action(
        tbl_menu, "Delete &Row", lambda: dispatch(delete_table_row_cmd),
        description="Remove the active row from the table.",
    )
    act_dc = _add_action(
        tbl_menu, "Delete &Column", lambda: dispatch(delete_table_column_cmd),
        description="Remove the active column from the table.",
    )
    act_dt = _add_action(
        tbl_menu, "Delete &Table", lambda: dispatch(delete_table_cmd),
        description="Remove the entire table containing the caret.",
    )

    def sync_table() -> None:
        in_tbl = editable() and bool(current_format(app).in_table)
        for act in (
            act_ra,
            act_rb,
            act_cl,
            act_cr,
            act_merge,
            act_unmerge,
            act_dr,
            act_dc,
            act_dt,
        ):
            act.setEnabled(in_tbl)

    tbl_menu.aboutToShow.connect(sync_table)
    syncers.append(sync_table)

    # --- Review -------------------------------------------------------------
    review_menu = _add_menu(menubar, "&Review")
    menus["review"] = review_menu

    def _set_edit_mode(mode: str) -> None:
        idx = app.mode_select.findData(mode)
        if idx >= 0 and idx != app.mode_select.currentIndex():
            app.mode_select.setCurrentIndex(idx)

    act_suggest = _add_action(
        review_menu, "Track &Changes (Suggesting)",
        lambda: _set_edit_mode("edit" if app.runtime.mode == "suggest" else "suggest"),
        checkable=True,
        description="Toggle suggesting mode so edits are recorded as tracked changes.",
    )
    act_comment = _add_action(
        review_menu, "New &Comment",
        lambda: app._ribbon_ctl._new_review_comment(app) if app._ribbon_ctl is not None else None,
        description="Attach a review comment thread to the current selection.",
    )

    def sync_review() -> None:
        act_suggest.setEnabled(not app.readonly)
        act_suggest.setChecked(app.runtime.mode == "suggest")
        act_comment.setEnabled(not app.readonly and app.runtime.mode != "view")

    review_menu.aboutToShow.connect(sync_review)
    syncers.append(sync_review)

    # --- Help ---------------------------------------------------------------
    help_menu = _add_menu(menubar, "&Help")
    menus["help"] = help_menu
    _add_action(
        help_menu,
        "&User Guide...",
        lambda: app.open_about_guide_dialog(initial_tab="guide"),
        shortcut="F1",
        description="Read the quick-start guide and workspace feature overview.",
    )
    _add_action(
        help_menu,
        "&Keyboard Shortcuts...",
        app.open_shortcuts_cheatsheet,
        description="Browse and customize keyboard shortcuts across editing actions.",
    )
    _add_action(
        help_menu,
        "Meshranium && &MCP Tools...",
        lambda: app.open_about_guide_dialog(initial_tab="mcp"),
        description="View CLI commands, MCP tool catalog, and connection config.",
    )
    help_menu.addSeparator()
    _add_action(
        help_menu,
        "Export &Diagnostics...",
        app.export_diagnostics,
        description="Preview and save redacted local diagnostics.",
    )
    _add_action(
        help_menu,
        "&About SolidWriting...",
        lambda: app.open_about_guide_dialog(initial_tab="about"),
        description="Inspect application version, environment diagnostics, and licenses.",
    )

    menu_keys = [
        (menu, str(menu.property("_sw_i18n_title") or menu.title()))
        for menu in menus.values()
    ]
    action_keys: list[tuple[QAction, str, str]] = []
    for menu in menus.values():
        for action in menu.actions():
            if action.isSeparator():
                continue
            raw_label = action.property("_sw_i18n_label")
            if isinstance(raw_label, str) and raw_label:
                raw_desc = str(action.property("_sw_i18n_desc") or "")
                action_keys.append((action, raw_label, raw_desc))

    handle = SystemMenuHandle(
        menubar=menubar,
        menus=menus,
        syncers=syncers,
        menu_keys=menu_keys,
        action_keys=action_keys,
    )
    handle.sync()
    return handle
