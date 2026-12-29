# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The text-formatting section of the right-click menu."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Final, Literal, cast

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QColorDialog, QWidget

from solidwriting.editor.commands import (
    apply_table_style,
    bring_image_to_front,
    bring_shape_to_front,
    cell_rect_at_selection,
    delete_cells_cmd,
    delete_note_cmd,
    delete_table_cmd,
    delete_table_column_cmd,
    delete_table_row_cmd,
    distribute_columns_cmd,
    distribute_rows_cmd,
    field_at_block,
    field_at_position,
    formula_table_cmd,
    insert_table_column_cmd,
    insert_table_row_cmd,
    merge_cells_cmd,
    remove_block_object,
    remove_content_control,
    remove_inline_equation_cmd,
    restart_list_numbering,
    sdt_at_position,
    selected_row_range,
    send_image_to_back,
    send_shape_to_back,
    set_cell_text_direction_cmd,
    set_cell_v_align_cmd,
    set_cells_borders_cmd,
    set_cells_shading_cmd,
    set_equation_align_cmd,
    set_image_crop_cmd,
    set_image_layer,
    set_image_props,
    set_link_cmd,
    set_row_height_at_selection_cmd,
    set_row_props_cmd,
    set_sdt_content,
    set_shape_layer,
    set_shape_props,
    set_table_align_at_selection_cmd,
    set_table_defaults_at_selection_cmd,
    set_table_preferred_width_at_selection_cmd,
    set_table_props_at_selection_cmd,
    set_table_width_mode_at_selection_cmd,
    sort_table_cmd,
    split_cells_cmd,
    suggested_formula,
    table_at_selection,
    toggle_list,
    toggle_sdt_checkbox,
    unmerge_cell_cmd,
    update_toc_field_cmd,
)
from solidwriting.input import PagePoint
from solidwriting.layout.geometry import hit_test_selectable_object
from solidwriting.model.document import (
    CellBorder,
    CellBorders,
    TableBlock,
    TableBorders,
    TablePreferredWidth,
)
from solidwriting.model.ops import (
    ImagePropsPatch,
    ShapePropsPatch,
    TablePropsPatch,
    locate_image,
    locate_shape,
)
from solidwriting.model.table_grid import build_table_grid, normalize_rect
from solidwriting.model.text import block_by_id, style_at_runs
from solidwriting.ui.context_menu import (
    ContextMenuHandle,
    MenuEntry,
    MenuItem,
    MenuSeparator,
    MenuSubmenu,
    show_context_menu,
)
from solidwriting.ui.equation_target import equation_edit_at
from solidwriting.ui.floating_format_bar import HIGHLIGHT_COLORS, SIZE_PRESETS, ToggleKey, _swatch
from solidwriting.ui.icons import ICONS
from solidwriting.ui.native_theme import ThemeName, format_shortcut
from solidwriting.ui.table_formula_dialog import (
    TableFormulaDialogOptions,
    show_table_formula_dialog,
)
from solidwriting.ui.table_properties import (
    TablePropertiesCallbacks,
    TablePropertiesInit,
    show_table_properties,
)
from solidwriting.ui.table_sort_dialog import TableSortDialogOptions, show_table_sort_dialog
from solidwriting.ui.table_split_dialog import (
    TableSplitDialogOptions,
    show_table_split_dialog,
)

if TYPE_CHECKING:  # pragma: no cover - typing only, never imported at runtime.
    from solidwriting.ui.main_window import EditorApp

AlignValue = Literal["left", "center", "right", "justify"]

__all__ = [
    "DEFAULT_FONT_COLOR",
    "caret_context_entries",
    "context_menu_entries",
    "format_context_available",
    "format_context_entries",
    "object_context_entries",
    "open_format_context_menu",
    "table_context_entries",
]

DEFAULT_FONT_COLOR: Final[str] = "#e00000"

_SHORTCUTS: Final[dict[str, str]] = {
    "bold": format_shortcut("Ctrl+B"),
    "italic": format_shortcut("Ctrl+I"),
    "underline": format_shortcut("Ctrl+U"),
}

_SDT_CHOOSERS: Final[tuple[str, ...]] = ("dropDown", "comboBox")

_ALIGNMENTS: Final[tuple[tuple[str, str, str], ...]] = (
    ("left", "Left", "alignLeft"),
    ("center", "Center", "alignCenter"),
    ("right", "Right", "alignRight"),
    ("justify", "Justify", "alignJustify"),
)

#: offers as a ``ToggleKey`` too).
_TOGGLES: Final[tuple[tuple[ToggleKey, str], ...]] = (
    ("bold", "Bold"),
    ("italic", "Italic"),
    ("underline", "Underline"),
    ("strikethrough", "Strikethrough"),
)


def format_context_available(app: EditorApp) -> bool:
    """Whether the formatting group may appear at all.
    ``not readonly``, live ``mode == "edit"``, and the embedder's floating-toolbar preference."""
    return (
        not app.readonly and app.runtime.mode == "edit" and app.config.floating_toolbar.enabled
    )


def _caret_color(app: EditorApp) -> str:
    """The caret's current colour - the colour picker's initial value.
    ``current_format`` carries no colour field, so the run under the caret is
    read directly with the ``style_at_runs`` pattern
    ``solidwriting.ui.ribbon_commands.current_format`` uses, with
    ``pending_style`` layered on top and the bar's ``#e00000`` as the fallback."""
    rt = app.runtime
    selection = rt.selection
    focus = selection.focus if selection is not None else None
    block = block_by_id(rt.doc, focus.block_id) if focus is not None else None
    runs = getattr(block, "runs", None)
    char = (
        style_at_runs(runs, focus.offset)
        if (runs is not None and focus is not None)
        else None
    )
    value = getattr(char, "color", None)
    if not value and rt.pending_style:
        value = rt.pending_style.get("color")
    return str(value) if value else DEFAULT_FONT_COLOR


def _parent_widget(app: EditorApp) -> QWidget | None:
    """The dialog parent - the shell window, when it is a widget."""
    window = getattr(app, "window", None)
    return window if isinstance(window, QWidget) else None


def _act(app: EditorApp, run: Callable[[], object]) -> Callable[[], None]:
    """Returns the wrapped callable so it can be used as an ``on_click`` body.
    A Qt ``QMenu`` takes input focus by design, so
    every mutating row hands the caret back after it runs."""

    def wrapped() -> None:
        run()
        app.focus_editor()

    return wrapped


def _sort_click(app: EditorApp, table: TableBlock) -> Callable[[], None]:
    """
    Opens the Sort dialog for the
    table the caret is in. The dialog hands back ``(column, descending,
    header)`` and the command is dispatched with those exact values - the
    caret stays put, so the live cell selection still names the table.
    """

    def clicked() -> None:
        props = table.rows[0].props if table.rows else None
        repeat_header = bool(props is not None and props.repeat_header)
        column_count = max(1, len(table.rows[0].cells) if table.rows else 1)

        def submit(column: int, descending: bool, header: bool) -> None:
            app.runtime.dispatch(
                sort_table_cmd(column=column, descending=descending, header=header)
            )

        show_table_sort_dialog(
            TableSortDialogOptions(
                title="Sort",
                column_count=column_count,
                on_submit=submit,
                header=repeat_header,
                theme=app.theme_name,
            )
        )

    return _act(app, clicked)


def _formula_click(app: EditorApp, table: TableBlock) -> Callable[[], None]:
    """
    Opens the Formula dialog for the
    table the caret is in, pre-filled with what the numbers next to that cell
    suggest. The dialog hands the formula back and the command is dispatched
    with that exact text - the caret stays put, so the live cell selection
    still names the cell the formula lands in.
    """

    def clicked() -> None:
        def submit(formula: str) -> None:
            app.runtime.dispatch(formula_table_cmd(formula))

        show_table_formula_dialog(
            TableFormulaDialogOptions(
                title="Formula",
                formula=suggested_formula(app.runtime.state()),
                on_submit=submit,
                theme=app.theme_name,
            )
        )

    return _act(app, clicked)


def _split_cells_click(app: EditorApp) -> Callable[[], None]:
    """
    Opens OOXML's Split Cells dialog (``ui/table_split_dialog.py``): two
    spinners for the piece counts, seeded with OOXML's own dialog defaults
    (2 columns x 1 row - the fast path the bare row would dispatch). The
    submit numbers drive ``split_cells_cmd(cols, rows)`` - the caret stays
    put, so the live cell selection still names the pick, exactly as Sort's
    dialog behaves.
    """

    def clicked() -> None:
        def submit(cols: int, rows: int) -> None:
            app.runtime.dispatch(split_cells_cmd(cols=cols, rows=rows))

        show_table_split_dialog(
            TableSplitDialogOptions(
                title="Split Cells",
                on_submit=submit,
                theme=app.theme_name,
            )
        )

    return _act(app, clicked)


def _manage_table_styles_click(app: EditorApp, table: TableBlock) -> Callable[[], None]:
    """
    Opens the style manager seeded to the table KIND (its "Table styles"
    column) and to the table's own style when the document carries one -
    ``table.style_id`` first, else the first entry of ``doc.table_styles``,
    else no seed (the manager falls back to its default selection). The
    manager's ``StyleKind`` carries ``"table"``, so the same front door the
    paragraph Styles… row uses opens on the right column here.
    """

    def clicked() -> None:
        styles = app.runtime.state().doc.table_styles or {}
        seed = table.style_id if table.style_id in styles else None
        if seed is None and styles:
            seed = next(iter(styles))
        app.open_style_manager(("table", seed) if seed is not None else None)

    return _act(app, clicked)


def _first_edge(borders: CellBorders | None) -> CellBorder | None:
    """Any set edge of a border group, in a stable order (for dialog seeding)."""
    if borders is None:
        return None
    for edge in (borders.top, borders.left, borders.right, borders.bottom):
        if edge is not None:
            return edge
    return None


def _table_properties_click(app: EditorApp, table: TableBlock) -> Callable[[], None]:

    def clicked() -> None:
        state = app.runtime.state()
        found = cell_rect_at_selection(state)
        if found is None:
            return
        grid = build_table_grid(found.table)
        rect = normalize_rect(grid, found.rect)
        slot = grid.slots[rect.r0][rect.c0]
        first = slot.cell if slot is not None else None

        # --- seed (TablePropertiesInit) from the live model -----------------
        # Border spec: the cell's own edges first, then the table's cascade
        # defaults; unset means the OOXML default (single, black, 0.5pt).
        edge = _first_edge(first.borders if first is not None else None)
        if edge is None:
            edge = _first_edge(table.default_borders)
        color = edge.color if edge is not None else "#000000"
        width_px = edge.width_px if edge is not None else 0.5 * 96 / 72
        style_raw = edge.style if edge is not None else None
        style = style_raw if style_raw in ("single", "double", "dashed", "dotted") else "single"
        shading = first.shading if first is not None else None
        rcount = rect.r1 - rect.r0 + 1
        ccount = rect.c1 - rect.c0 + 1
        total = rcount * ccount
        if total == 1:
            range_label = "1 cell"
        elif rcount == 1 or ccount == 1:
            range_label = f"{total} cells"
        else:
            range_label = f"{total} cells ({rcount}x{ccount})"
        v_align = first.v_align if first is not None and first.v_align else "top"
        dir_raw = first.text_direction if first is not None else None
        text_dir = dir_raw if dir_raw in ("lrTb", "tbRl", "btLr") else "lrTb"

        props = table.rows[rect.r0].props if rect.r0 < len(table.rows) else None
        init = TablePropertiesInit(
            color=color,
            width_px=width_px,
            style=style,  # type: ignore[arg-type]
            shading=shading,
            range_label=range_label,
            multi_cell=not (rcount == 1 and ccount == 1),
            table_width=table.preferred_width,
            table_align=table.align or "left",
            v_align=v_align,
            text_dir=text_dir,
            row_height=props.height if props is not None else None,
            cant_split=bool(props is not None and props.cant_split),
            repeat_header=bool(props is not None and props.repeat_header),
            table_indent_px=table.indent_px if table.indent_px is not None else 0.0,
            has_table_default_borders=table.default_borders is not None,
            table_default_shading=table.default_shading,
            table_default_cell_margin=table.default_cell_margin,
        )

        def apply_table_default_borders(spec: CellBorder | None) -> None:
            filled = (
                None
                if spec is None
                else TableBorders(
                    top=spec, right=spec, bottom=spec, left=spec,
                    inside_h=spec, inside_v=spec,
                )
            )
            app.runtime.dispatch(
                set_table_defaults_at_selection_cmd(TablePropsPatch(default_borders=filled))
            )

        cb = TablePropertiesCallbacks(
            apply_borders=lambda spec, edges: app.runtime.dispatch(
                set_cells_borders_cmd(spec, edges)
            ),
            apply_shading=lambda fill: app.runtime.dispatch(set_cells_shading_cmd(fill)),
            apply_table_width=lambda width: app.runtime.dispatch(
                set_table_preferred_width_at_selection_cmd(width)
            ),
            apply_table_align=lambda a: app.runtime.dispatch(
                set_table_align_at_selection_cmd(a)
            ),
            apply_v_align=lambda v: app.runtime.dispatch(set_cell_v_align_cmd(v)),
            apply_text_dir=lambda d: app.runtime.dispatch(set_cell_text_direction_cmd(d)),
            apply_row_height=lambda height: app.runtime.dispatch(
                set_row_height_at_selection_cmd(height)
            ),
            apply_row_flag=lambda flag, on: app.runtime.dispatch(
                set_row_props_cmd({"cant_split" if flag == "cantSplit" else "repeat_header": on})
            ),
            apply_table_indent=lambda px: app.runtime.dispatch(
                set_table_props_at_selection_cmd(TablePropsPatch(indent_px=px))
            ),
            apply_table_default_borders=apply_table_default_borders,
            apply_table_default_shading=lambda fill: app.runtime.dispatch(
                set_table_defaults_at_selection_cmd(TablePropsPatch(default_shading=fill))
            ),
            apply_table_default_cell_margin=lambda margin: app.runtime.dispatch(
                set_table_defaults_at_selection_cmd(TablePropsPatch(default_cell_margin=margin))
            ),
        )

        show_table_properties(init, cb, theme=app.theme_name)

    return _act(app, clicked)


def format_context_entries(app: EditorApp) -> list[MenuEntry]:
    if not format_context_available(app):
        return []

    # 's bridge - the SAME action object the floating bar is handed
    # so a menu click and a bar click are one code path.
    from solidwriting.ui.floating_toolbars import _font_choices, _format_bar_actions, px_to_pt_round

    actions = _format_bar_actions(app)

    def act(run: Callable[[], None]) -> Callable[[], None]:
        return _act(app, run)

    entries: list[MenuEntry] = []

    # the four toggles
    def toggle_click(key: ToggleKey) -> Callable[[], None]:
        return act(lambda: actions.toggle(key))

    entries.extend(
        MenuItem(
            kind="item",
            label=label,
            shortcut=_SHORTCUTS.get(key),
            on_click=toggle_click(key),
        )
        for key, label in _TOGGLES
    )
    entries.append(MenuSeparator(kind="sep"))

    # Font ▸
    def font_entries() -> tuple[MenuEntry, ...]:
        current = app.current_format()
        cur = current.font_family.lower() if current.font_family else None
        built: list[MenuEntry] = []
        for choice in _font_choices(app):
            # - the current face is ticked, case-insensitively.
            ticked = "✓" if choice.value.lower() == cur else None
            built.append(
                MenuItem(
                    kind="item",
                    label=choice.label,
                    shortcut=ticked,
                    on_click=font_click(choice.value),
                )
            )
        return tuple(built)

    def font_click(value: str) -> Callable[[], None]:
        return act(lambda: actions.set_font_family(value))

    # Font size ▸
    def cur_pt() -> float:
        px = app.current_format().font_size_px
        return px_to_pt_round(px) if px is not None else 11.0

    def preset_click(preset: int) -> Callable[[], None]:
        return act(lambda: actions.set_font_size_pt(float(preset)))

    def size_entries() -> tuple[MenuEntry, ...]:
        return tuple(
            MenuItem(kind="item", label=str(preset), on_click=preset_click(preset))
            for preset in SIZE_PRESETS
        )

    # Font colour…
    def pick_font_color() -> None:
        chosen = QColorDialog.getColor(
            QColor(_caret_color(app)),
            _parent_widget(app),
            "Font colour",
            QColorDialog.ColorDialogOption.DontUseNativeDialog,
        )
        if chosen.isValid():
            act(lambda: actions.set_color(chosen.name()))()

    # Text highlight ▸
    def highlight_click(value: str) -> Callable[[], None]:
        return act(lambda: actions.set_highlight(value))

    highlight_items: list[MenuEntry] = [
        MenuItem(kind="item", label=label, icon=_swatch(value), on_click=highlight_click(value))
        for label, value in HIGHLIGHT_COLORS
    ]
    highlight_items.append(MenuSeparator(kind="sep"))  
    highlight_items.append(
        MenuItem(kind="item", label="No colour", on_click=act(actions.clear_highlight))
    )

    entries.append(MenuSubmenu(kind="submenu", label="Font", items=font_entries()))
    entries.append(
        MenuSubmenu(
            kind="submenu",
            label="Font size",
            items=(
                MenuItem(
                    kind="item",
                    label="Grow font",  # bar: A+
                    on_click=act(lambda: actions.set_font_size_pt(cur_pt() + 1)),
                ),
                MenuItem(
                    kind="item",
                    label="Shrink font",  # bar: A−
                    on_click=act(lambda: actions.set_font_size_pt(cur_pt() - 1)),
                ),
                MenuSeparator(kind="sep"),
                *size_entries(),
            ),
        )
    )
    entries.append(MenuItem(kind="item", label="Font colour…", on_click=pick_font_color))
    entries.append(
        MenuSubmenu(kind="submenu", label="Text highlight", items=tuple(highlight_items))
    )
    entries.append(MenuSeparator(kind="sep"))

    # Alignment ▸ / lists
    def align_entry(value: str, label: str, icon: str) -> MenuItem:
        def run() -> None:
            app.align_text(cast(AlignValue, value))

        return MenuItem(kind="item", label=label, icon=ICONS[icon], on_click=act(run))

    entries.append(
        MenuSubmenu(
            kind="submenu",
            label="Alignment",
            icon=ICONS["alignLeft"],
            items=tuple(align_entry(*row) for row in _ALIGNMENTS),
        )
    )
    entries.append(
        MenuItem(
            kind="item",
            label="Bullets",
            icon=ICONS["bullets"],
            on_click=act(lambda: app.runtime.dispatch(toggle_list("bullet"))),
        )
    )
    entries.append(
        MenuItem(
            kind="item",
            label="Numbering",
            icon=ICONS["numbering"],
            on_click=act(lambda: app.runtime.dispatch(toggle_list("decimal"))),
        )
    )
    focus = _caret_focus(app)
    focus_block = block_by_id(app.runtime.doc, focus.block_id) if focus is not None else None
    if getattr(getattr(focus_block, "style", None), "list", None) is not None:
        entries.append(
            MenuItem(
                kind="item",
                label="Restart numbering at 1",
                on_click=act(lambda: app.runtime.dispatch(restart_list_numbering())),
            )
        )
    entries.append(MenuSeparator(kind="sep"))
    entries.append(
        MenuItem(
            kind="item",
            label="Clear all formatting",
            on_click=act(actions.clear_formatting),
        )
    )
    return entries


def clipboard_context_entries(app: EditorApp) -> list[MenuEntry]:
    """The CLIPBOARD group - Cut / Copy / Paste, always first. ``buildContextEntries`` pushes
    these at the very top of the menu before any other section, and it does so in EVERY mode -
    this is a clipboard concern, not a formatting one, so 's edit-mode gate does not apply
    here (that gate still governs the Text-formatting / caret / object / table groups). The
    rows call the EditorApp methods the Ctrl+X/C/V chords and the ribbon buttons already use
    (:meth:`solidwriting.ui.main_window.EditorApp.cut` / ``copy`` / ``paste``), so there is
    exactly one paste ladder and one cut policy in the program. * ``edit`` - Cut, Copy, Paste.
    paste would have to be recorded as an insertion it cannot stage here. when there is
    """
    mode = app.runtime.mode
    readonly = app.readonly
    has_sel = _has_something_to_copy(app)
    blocked = app._sdt_blocks_edit()
    entries: list[MenuEntry] = []

    if mode == "view":
        entries.append(
            MenuItem(
                kind="item",
                label="Copy",
                icon=ICONS["copy"],
                shortcut="Ctrl+C",
                disabled=not has_sel,
                on_click=_act(app, app.copy),
            )
        )
        return entries if has_sel else []

    entries.append(
        MenuItem(
            kind="item",
            label="Cut",
            icon=ICONS["cut"],
            shortcut="Ctrl+X",
            disabled=readonly or not has_sel or blocked,
            on_click=_act(app, app.cut),
        )
    )
    entries.append(
        MenuItem(
            kind="item",
            label="Copy",
            icon=ICONS["copy"],
            shortcut="Ctrl+C",
            disabled=not has_sel,
            on_click=_act(app, app.copy),
        )
    )
    if mode != "suggest":
        entries.append(
            MenuItem(
                kind="item",
                label="Paste",
                icon=ICONS["paste"],
                shortcut=format_shortcut("Ctrl+V"),
                disabled=readonly or blocked,
                on_click=_act(app, app.paste),
            )
        )
    return entries


def _has_something_to_copy(app: EditorApp) -> bool:
    selection = app.runtime.selection
    if selection is not None and not selection.is_collapsed:
        return True
    return app.has_selected_object()


def caret_context_entries(app: EditorApp) -> list[MenuEntry]:
    editable = format_context_available(app)
    link_url = app.link_at_caret()
    if not editable:
        if link_url is not None:
            return [
                MenuItem(
                    kind="item",
                    label="Open Hyperlink",
                    icon=ICONS["link"],
                    on_click=lambda: app.emit_event("openUrl", link_url),
                )
            ]
        return []

    entries: list[MenuEntry] = []

    # Hyperlink group
    if link_url is not None:

        def _open_link() -> None:
            app.emit_event("openUrl", link_url)

        entries.append(
            MenuItem(kind="item", label="Open Hyperlink", icon=ICONS["link"], on_click=_open_link)
        )
        entries.append(
            MenuItem(
                kind="item",
                label="Edit Hyperlink…",
                # No ``act``: the popover takes focus itself.
                on_click=lambda: app.open_link_dialog(link_url),
            )
        )
        entries.append(
            MenuItem(
                kind="item",
                label="Remove Hyperlink",
                on_click=_act(app, lambda: app.runtime.dispatch(set_link_cmd(None))),
            )
        )

        def _copy_link() -> None:
            from PySide6.QtGui import QGuiApplication

            cb = QGuiApplication.clipboard()
            if cb is not None:
                cb.setText(link_url)

        entries.append(
            MenuItem(
                kind="item",
                label="Copy Hyperlink",
                icon=ICONS["copy"],
                on_click=_copy_link,
            )
        )

    # --- Note group (the note bar's Go-to / Delete) -------------------------
    note = app.note_at_caret()
    if note is not None:
        if entries:
            entries.append(MenuSeparator(kind="sep"))
        noun = "endnote" if note.kind == "endnote" else "footnote"
        entries.append(
            MenuItem(
                kind="item",
                label=f"Go to this {noun}",
                on_click=lambda: app.go_to_note(note.kind, note.id),
            )
        )
        entries.append(
            MenuItem(
                kind="item",
                label=f"Delete this {noun}",
                on_click=_act(
                    app, lambda: app.runtime.dispatch(delete_note_cmd(note.kind, note.id))
                ),
            )
        )

    # Content control group
    # the right-click point, which this shell resolves separately.
    entries.extend(_sdt_context_entries(app))
    return entries


def _sdt_context_entries(app: EditorApp) -> list[MenuEntry]:
    doc = app.runtime.doc
    selection = app.runtime.selection
    focus = selection.focus if selection is not None else None
    sdt_id = sdt_at_position(doc, focus) if focus is not None else None
    props = (doc.sdts or {}).get(sdt_id) if sdt_id is not None else None
    if sdt_id is None or props is None:
        return []

    entries: list[MenuEntry] = [MenuSeparator(kind="sep")]
    if props.type == "checkbox":  
        entries.append(
            MenuItem(
                kind="item",
                label="Toggle Check Box",
                icon=ICONS["sdtCheckbox"],
                on_click=_act(
                    app, lambda: app.runtime.dispatch(toggle_sdt_checkbox(sdt_id))
                ),
            )
        )
    items = props.list_items or ()
    if props.type in _SDT_CHOOSERS and items:  
        entries.append(
            MenuSubmenu(
                kind="submenu",
                label="Choose Item",
                icon=ICONS["sdtDropdown"],
                items=tuple(
                    MenuItem(
                        kind="item",
                        label=item.display,
                        on_click=_sdt_pick(app, sdt_id, item.display),
                    )
                    for item in items
                ),
            )
        )
    entries.append(  
        MenuItem(
            kind="item",
            label="Properties & Edit Content…",
            icon=ICONS["sdtText"],
            # No ``act``: the dialog takes focus itself (like Edit Hyperlink…).
            on_click=_open_sdt_inspector(app, sdt_id),
        )
    )
    if not props.lock_control:  
        entries.append(
            MenuItem(
                kind="item",
                label="Remove Content Control",
                icon=ICONS["sdtRemove"],
                danger=True,
                on_click=_act(
                    app, lambda: app.runtime.dispatch(remove_content_control(sdt_id, False))
                ),
            )
        )
    return entries


def _sdt_pick(app: EditorApp, sdt_id: str, display: str) -> Callable[[], None]:
    return _act(app, lambda: app.runtime.dispatch(set_sdt_content(sdt_id, display)))


def _open_sdt_inspector(app: EditorApp, sdt_id: str) -> Callable[[], None]:
    controller = app.ribbon_controller

    def run() -> None:
        if controller is not None:
            controller.inspect_content_control(sdt_id)

    return run


def object_context_entries(
    app: EditorApp, at: PagePoint | None = None
) -> list[MenuEntry]:
    """Wrap, crop and layer rows for the selected image or shape.
    The anchoring commands existed in ``solidwriting.editor.commands`` with no
    UI caller: a ribbon-inserted image was in-flow and could not be dragged,
    and nothing in the UI could lift it onto the in-front layer or push it
    behind the text. These rows are that caller. Empty when no image or shape
    is selected, so a plain text right-click keeps its exact old menu.
    ``Crop`` / ``Reset Crop`` are the front door for
    the crop session that was complete but had no way to be entered."""
    if app.readonly or app.runtime.mode != "edit":
        return []
    # When actively editing text inside a Shape TextBox, right-click opens the
    # text/prose menu rather than selecting the enclosing shape and wiping selection.
    if getattr(app, "_active_shape_text", None) is not None and app.selected_object_id() is None:
        return []
    block_id = app.selected_object_id()
    if at is not None and at.inside:
        hit = hit_test_selectable_object(app.tree, at.page_index, at.x, at.y)
        if hit is not None:
            if hit.block_id != block_id:
                block_id = hit.block_id
                app.select_object(block_id)
        elif block_id is not None:
            # Right-clicked away from the selected object -> deselect it.
            app.select_object(None)
            block_id = None
    if block_id is None:
        return []
    doc = app.runtime.doc
    img_loc = locate_image(doc, block_id)
    shp_loc = None if img_loc is not None else locate_shape(doc, block_id)
    if img_loc is None and shp_loc is None:
        return []

    def wrap_click(wrap: Literal["block", "square"]) -> Callable[[], None]:
        def run() -> None:
            if img_loc is not None:
                app.runtime.dispatch(
                    set_image_props(block_id, ImagePropsPatch(wrap=wrap, anchor=None))
                )
            else:
                app.runtime.dispatch(
                    set_shape_props(block_id, ShapePropsPatch(wrap=wrap, anchor=None))
                )

        return _act(app, run)

    def layer_click(behind: bool) -> Callable[[], None]:
        def run() -> None:
            if img_loc is not None:
                app.runtime.dispatch(set_image_layer(block_id, behind))
            else:
                app.runtime.dispatch(set_shape_layer(block_id, behind))

        return _act(app, run)

    def order_click(front: bool) -> Callable[[], None]:
        def run() -> None:
            if img_loc is not None:
                cmd = bring_image_to_front(block_id) if front else send_image_to_back(block_id)
            else:
                cmd = bring_shape_to_front(block_id) if front else send_shape_to_back(block_id)
            app.runtime.dispatch(cmd)

        return _act(app, run)

    wrap_items: tuple[MenuEntry, ...] = (
        MenuItem(kind="item", label="In Line with Text", on_click=wrap_click("block")),
        MenuItem(kind="item", label="Square", on_click=wrap_click("square")),
        MenuItem(kind="item", label="In Front of Text", on_click=layer_click(False)),
        MenuItem(kind="item", label="Behind Text", on_click=layer_click(True)),
    )

    def crop_click() -> Callable[[], None]:
        def run() -> None:
            app.enter_crop_mode(block_id)

        return _act(app, run)

    def reset_crop_click() -> Callable[[], None]:
        def run() -> None:
            app.runtime.dispatch(set_image_crop_cmd(block_id, None))

        return _act(app, run)

    rows: list[MenuEntry] = []
    if shp_loc is not None and shp_loc.block.chart is not None:
        edit_data_items: list[MenuEntry] = [
            MenuItem(
                kind="item",
                label="Edit Data",
                icon=ICONS["table"],
                on_click=_act(app, lambda: app.open_chart_inline_data_editor(block_id)),
            ),
            MenuItem(
                kind="item",
                label="Edit Data in SolidSheets",
                icon=ICONS["externalLink"],
                on_click=_act(app, lambda: app.open_chart_in_solidsheets(block_id)),
            ),
            MenuItem(
                kind="item",
                label="Chart Data Dialog\u2026",
                on_click=_act(app, lambda: app.open_chart_data_editor(block_id)),
            ),
        ]
        select_elem_items: list[MenuEntry] = [
            MenuItem(
                kind="item",
                label="Chart Area",
                on_click=_act(app, lambda: app.select_chart_sub_element("chart_area")),
            ),
            MenuItem(
                kind="item",
                label="Plot Area",
                on_click=_act(app, lambda: app.select_chart_sub_element("plot_area")),
            ),
            MenuItem(
                kind="item",
                label="Chart Title",
                on_click=_act(app, lambda: app.select_chart_sub_element("title")),
            ),
            MenuItem(
                kind="item",
                label="Legend",
                on_click=_act(app, lambda: app.select_chart_sub_element("legend")),
            ),
            MenuItem(
                kind="item",
                label="Axes",
                on_click=_act(app, lambda: app.select_chart_sub_element("axis")),
            ),
            MenuItem(
                kind="item",
                label="Data Series",
                on_click=_act(app, lambda: app.select_chart_sub_element("series")),
            ),
        ]
        rows.extend(
            [
                MenuSubmenu(kind="submenu", label="Edit Data", items=tuple(edit_data_items)),
                MenuSubmenu(
                    kind="submenu", label="Select Element", items=tuple(select_elem_items)
                ),
                MenuItem(
                    kind="item",
                    label="Change Chart Type\u2026",
                    icon=ICONS["chart"],
                    on_click=_act(
                        app, lambda: app.open_format_object_pane(block_id, "chart_area")
                    ),
                ),
                MenuItem(
                    kind="item",
                    label="Toggle Data Labels",
                    on_click=_act(app, lambda: app.toggle_chart_data_labels(block_id)),
                ),
                MenuSeparator(kind="sep"),
                MenuSubmenu(kind="submenu", label="Wrap Text", items=wrap_items),
                MenuItem(kind="item", label="Bring to Front", on_click=order_click(True)),
                MenuItem(kind="item", label="Send to Back", on_click=order_click(False)),
                MenuSeparator(kind="sep"),
                MenuItem(
                    kind="item",
                    label="Format Plot Area\u2026",
                    on_click=_act(
                        app, lambda: app.open_format_object_pane(block_id, "plot_area")
                    ),
                ),
                MenuItem(
                    kind="item",
                    label="Format Legend\u2026",
                    on_click=_act(
                        app, lambda: app.open_format_object_pane(block_id, "legend")
                    ),
                ),
                MenuItem(
                    kind="item",
                    label="Format Chart Area\u2026",
                    on_click=_act(
                        app, lambda: app.open_format_object_pane(block_id, "chart_area")
                    ),
                ),
            ]
        )
        return rows

    if shp_loc is not None and shp_loc.block.diagram is not None:
        rows.extend(
            [
                MenuItem(
                    kind="item",
                    label="Show / Hide Text Pane",
                    icon=ICONS["bullets"],
                    on_click=_act(
                        app, lambda: app.toggle_diagram_text_pane(block_id)
                    ),
                ),
                MenuItem(
                    kind="item",
                    label="Add Shape After",
                    icon=ICONS["plus"],
                    on_click=_act(
                        app, lambda: app.add_diagram_shape(block_id)
                    ),
                ),
                MenuItem(
                    kind="item",
                    label="Change Layout\u2026",
                    icon=ICONS["diagram"],
                    on_click=_act(
                        app, lambda: app.open_diagram_editor(block_id)
                    ),
                ),
                MenuSeparator(kind="sep"),
                MenuSubmenu(kind="submenu", label="Wrap Text", items=wrap_items),
                MenuItem(kind="item", label="Bring to Front", on_click=order_click(True)),
                MenuItem(kind="item", label="Send to Back", on_click=order_click(False)),
                MenuSeparator(kind="sep"),
                MenuItem(
                    kind="item",
                    label="Reset Graphic",
                    on_click=_act(app, lambda: app.reset_diagram_graphic(block_id)),
                ),
                MenuItem(
                    kind="item",
                    label="Format Object\u2026",
                    on_click=_act(
                        app, lambda: app.open_format_object_pane(block_id, "shape")
                    ),
                ),
            ]
        )
        return rows

    rows = []
    if shp_loc is not None:
        is_tb = shp_loc.block.text is not None

        def _edit_shape_text() -> None:
            ctl = app._ribbon_ctl
            if ctl is not None:
                ctl._add_or_edit_shape_text()

        rows.append(
            MenuItem(
                kind="item",
                label="Edit Text" if is_tb else "Add / Edit Text",
                icon=ICONS["shapeTextBox"],
                on_click=_act(app, _edit_shape_text),
            )
        )
        rows.append(MenuSeparator(kind="sep"))
    rows.append(MenuSubmenu(kind="submenu", label="Wrap Text", items=wrap_items))
    if img_loc is not None:
        rows.append(MenuItem(kind="item", label="Crop", on_click=crop_click()))
        if img_loc.image.crop is not None:
            rows.append(MenuItem(kind="item", label="Reset Crop", on_click=reset_crop_click()))
    rows.append(MenuItem(kind="item", label="Bring to Front", on_click=order_click(True)))
    rows.append(MenuItem(kind="item", label="Send to Back", on_click=order_click(False)))
    rows.append(MenuSeparator(kind="sep"))
    if img_loc is not None:
        rows.append(
            MenuItem(
                kind="item",
                label="Format Picture\u2026",
                on_click=_act(
                    app, lambda: app.open_format_object_pane(block_id, "image")
                ),
            )
        )
    elif shp_loc is not None:
        is_tb = shp_loc.block.text is not None
        sec_target = "textbox" if is_tb else "shape"
        rows.append(
            MenuItem(
                kind="item",
                label="Format Text Box\u2026" if is_tb else "Format Shape\u2026",
                on_click=_act(
                    app,
                    lambda: app.open_format_object_pane(block_id, sec_target),
                ),
            )
        )
    return rows


def table_context_entries(app: EditorApp) -> list[MenuEntry]:
    """The rows a right-click inside a table adds. offers ``Insert ▸ / Delete ▸ / Split Cells /
    Merge Cells / Distribute Rows and Columns / AutoFit ▸ / Text Direction / Insert Caption… /
    Table Properties…`` gated on the caret sitting in a cell. Every command behind the rows
    below already existed in ``solidwriting.editor.commands`` and was already wired to the
    Table tab's ribbon buttons (``ui/ribbon_tab_misc.py``) - what was missing was only this
    front door, so a 2x2 table's menu came back byte-identical to plain text's. The commands
    are created at CLICK time, exactly as the ribbon's ``lambda: self._dispatch(
    insert_table_row_cmd("above"))`` does, so each row reads the state it will act on. **Split
    """
    if app.readonly or app.runtime.mode != "edit":
        return []
    state = app.runtime.state()
    table = table_at_selection(state)
    if table is None:
        return []

    def run(make: Callable[[], Any]) -> Callable[[], None]:
        def clicked() -> None:
            app.runtime.dispatch(make())

        return _act(app, clicked)

    insert_items: tuple[MenuEntry, ...] = (
        MenuItem(
            kind="item",
            label="Insert Row Above",
            on_click=run(lambda: insert_table_row_cmd("above")),
        ),
        MenuItem(
            kind="item",
            label="Insert Row Below",
            on_click=run(lambda: insert_table_row_cmd("below")),
        ),
        MenuItem(
            kind="item",
            label="Insert Column Left",
            on_click=run(lambda: insert_table_column_cmd("left")),
        ),
        MenuItem(
            kind="item",
            label="Insert Column Right",
            on_click=run(lambda: insert_table_column_cmd("right")),
        ),
    )
    delete_items: tuple[MenuEntry, ...] = (
        MenuItem(kind="item", label="Delete Cells", on_click=run(delete_cells_cmd)),
        MenuItem(kind="item", label="Delete Row", on_click=run(delete_table_row_cmd)),
        MenuItem(
            kind="item", label="Delete Column", on_click=run(delete_table_column_cmd)
        ),
        MenuItem(kind="item", label="Delete Table", on_click=run(delete_table_cmd)),
    )

    # OOXML's own three, and the same tick the Table tab's AutoFit menu uses.
    current_mode = table.width_mode or "fixed"
    preferred = table.preferred_width
    align = table.align or "left"

    def tick(label: str, on: bool) -> str:
        return f"{label}  \u2713" if on else label

    def fit(
        label: str, mode: Literal["fixed", "autofitContents", "autofitWindow"]
    ) -> MenuEntry:
        return MenuItem(
            kind="item",
            label=tick(label, current_mode == mode),
            on_click=run(lambda: set_table_width_mode_at_selection_cmd(mode)),
        )

    def width_item(label: str, value: int | None) -> MenuEntry:
        if value is None:
            on = preferred is None
        else:
            on = (
                preferred is not None
                and preferred.type == "pct"
                and round(preferred.value) == value
            )
        return MenuItem(
            kind="item",
            label=tick(label, on),
            on_click=run(
                lambda: set_table_preferred_width_at_selection_cmd(
                    None if value is None else TablePreferredWidth("pct", float(value))
                )
            ),
        )

    def align_item(label: str, a: Literal["left", "center", "right"]) -> MenuEntry:
        return MenuItem(
            kind="item",
            label=tick(label, align == a),
            on_click=run(lambda: set_table_align_at_selection_cmd(a)),
        )

    autofit_items: tuple[MenuEntry, ...] = (
        fit("AutoFit to Contents", "autofitContents"),
        fit("AutoFit to Window", "autofitWindow"),
        fit("Fixed Column Width", "fixed"),
        MenuSeparator(kind="sep"),
        width_item("Width: 25%", 25),
        width_item("Width: 50%", 50),
        width_item("Width: 75%", 75),
        width_item("Width: Full page", None),
        MenuSeparator(kind="sep"),
        align_item("Align Left", "left"),
        align_item("Align Center", "center"),
        align_item("Align Right", "right"),
    )

    # Vertical alignment and the row flags are resolved against the SAME range
    # the command will act on, so a tick can never disagree with the row.
    found = cell_rect_at_selection(state)
    cur_v: Literal["top", "center", "bottom"] = "top"
    if found is not None:
        grid = build_table_grid(found.table)
        rect = normalize_rect(grid, found.rect)
        slot = grid.slots[rect.r0][rect.c0]
        if slot is not None:
            cur_v = slot.cell.v_align or "top"

    def v_item(label: str, a: Literal["top", "center", "bottom"]) -> MenuEntry:
        value: Literal["top", "center", "bottom"] | None = None if a == "top" else a
        return MenuItem(
            kind="item",
            label=tick(label, cur_v == a),
            on_click=run(lambda: set_cell_v_align_cmd(value)),
        )

    valign_items: tuple[MenuEntry, ...] = (
        v_item("Align Top", "top"),
        v_item("Align Middle", "center"),
        v_item("Align Bottom", "bottom"),
    )

    rows = selected_row_range(state)
    props = rows.table.rows[rows.r0].props if rows is not None else None
    cant_split = bool(props is not None and props.cant_split)
    repeat_header = bool(props is not None and props.repeat_header)

    def row_flag(label: str, key: str, on: bool) -> MenuEntry:
        return MenuItem(
            kind="item",
            label=tick(label, on),
            on_click=run(lambda: set_row_props_cmd({key: not on})),
        )

    row_items: tuple[MenuEntry, ...] = (
        row_flag("Keep Row Together", "cant_split", cant_split),
        row_flag("Repeat as Header Row", "repeat_header", repeat_header),
    )

    # The document's own table styles, when it carries any - the same sheet the
    # Table Properties dialog edits. Manage Table Styles… below seeds the style
    # manager to the table KIND: its "StyleKind" carries "table" now).
    styles = state.doc.table_styles or {}
    style_id = table.style_id
    def style_click(sid: str) -> Callable[[], None]:
        return run(lambda: apply_table_style(sid))

    style_items: tuple[MenuEntry, ...] = tuple(
        MenuItem(
            kind="item",
            label=tick(style.name, style.id == style_id),
            on_click=style_click(style.id),
        )
        for style in styles.values()
    )

    entries: list[MenuEntry] = [
        MenuSubmenu(kind="submenu", label="Insert", items=insert_items),
        MenuSubmenu(kind="submenu", label="Delete", items=delete_items),
    ]
    if state.cell_selection is not None:
        entries.append(
            MenuItem(kind="item", label="Merge Cells", on_click=run(merge_cells_cmd))
        )
    entries.append(
        MenuItem(kind="item", label="Split Cells\u2026", on_click=_split_cells_click(app))
    )

    autofit_and_distribute: tuple[MenuEntry, ...] = (
        *autofit_items,
        MenuSeparator(kind="sep"),
        MenuItem(
            kind="item",
            label="Distribute Rows Evenly",
            on_click=run(distribute_rows_cmd),
        ),
        MenuItem(
            kind="item",
            label="Distribute Columns Evenly",
            on_click=run(distribute_columns_cmd),
        ),
    )
    entries.append(
        MenuSubmenu(kind="submenu", label="AutoFit & Size", items=autofit_and_distribute)
    )
    entries.append(MenuSubmenu(kind="submenu", label="Cell Alignment", items=valign_items))

    sort_table = rows.table if rows is not None else None
    if sort_table is None and found is not None:
        sort_table = found.table

    row_and_data_items: list[MenuEntry] = [
        *row_items,
        MenuSeparator(kind="sep"),
        MenuItem(kind="item", label="Unmerge Cell", on_click=run(unmerge_cell_cmd)),
    ]
    if sort_table is not None:
        row_and_data_items.append(
            MenuItem(kind="item", label="Sort Table\u2026", on_click=_sort_click(app, sort_table))
        )
        row_and_data_items.append(
            MenuItem(kind="item", label="Formula\u2026", on_click=_formula_click(app, sort_table))
        )
    if style_items or sort_table is not None:
        row_and_data_items.append(MenuSeparator(kind="sep"))
        row_and_data_items.extend(style_items)
        if sort_table is not None:
            row_and_data_items.append(
                MenuItem(
                    kind="item",
                    label="Manage Table Styles\u2026",
                    on_click=_manage_table_styles_click(app, sort_table),
                )
            )
    entries.append(
        MenuSubmenu(kind="submenu", label="Row & Data", items=tuple(row_and_data_items))
    )
    if sort_table is not None:
        entries.append(
            MenuItem(
                kind="item",
                label="Table Properties\u2026",
                on_click=_table_properties_click(app, sort_table),
            )
        )
    return entries


def _caret_focus(app: EditorApp) -> Any:
    """The caret's focus DocPosition, or None."""
    selection = app.runtime.selection
    return selection.focus if selection is not None else None


def comment_context_entries(app: EditorApp) -> list[MenuEntry]:
    """The COMMENT row - a tracking-safe
    anchor on the selection, wired to the Review tab's own composer through
    ``EditorApp.new_comment``. Disabled with nothing to comment on."""
    if not format_context_available(app):
        return []
    has_sel = _has_something_to_copy(app)
    return [
        MenuItem(
            kind="item",
            label="Comment",
            icon=ICONS["comment"],
            disabled=not has_sel,
            on_click=lambda: app.new_comment(),
        )
    ]


def styles_context_entries(app: EditorApp) -> list[MenuEntry]:
    if not format_context_available(app):
        return []
    focus = _caret_focus(app)
    block = block_by_id(app.runtime.doc, focus.block_id) if focus is not None else None
    named = getattr(getattr(block, "style", None), "named_style", None)
    sel: tuple[Literal["paragraph", "character"], str] | None = (
        ("paragraph", named) if named else None
    )
    return [
        MenuItem(
            kind="item",
            label="Styles\u2026",
            icon=ICONS["stylePencil"],
            on_click=lambda: app.open_style_manager(sel),
        )
    ]


def field_context_entries(app: EditorApp) -> list[MenuEntry]:
    if not format_context_available(app):
        return []
    focus = _caret_focus(app)
    if focus is None:
        return []

    # Detection reads the model directly (field_at_block / field_at_position) -
    # no ribbon required. Only the ACTIONS below route through the app's
    # ribbon-controller front doors.
    doc = app.runtime.doc
    rows: list[MenuEntry] = []
    block_field = field_at_block(doc, focus.block_id)
    if block_field is not None and block_field.kind == "toc":
        rows.append(
            MenuItem(
                kind="item",
                label="Update Field (TOC)",
                on_click=_act(app, lambda: app.runtime.dispatch(update_toc_field_cmd())),
            )
        )
        rows.append(
            MenuItem(
                kind="item",
                label="Table of Contents options\u2026",
                on_click=lambda: app.open_toc_properties(),
            )
        )
    elif block_field is not None and block_field.kind == "custom":
        def_ = block_field.def_
        rows.append(
            MenuItem(
                kind="item",
                label=f"Update Field ({def_.name})",
                on_click=_act(app, lambda: app.update_field_at_caret()),
            )
        )

    # Inline field half - independent of the block-level half.
    inline_id = field_at_position(doc, focus)
    fields = doc.fields or {}
    inline_def = fields.get(inline_id) if inline_id else None
    if inline_def is not None and inline_def.kind == "builtin" and inline_def.spec is not None:
        spec = inline_def.spec
        if rows:
            rows.append(MenuSeparator(kind="sep"))
        rows.append(
            MenuItem(
                kind="item",
                label=f"Edit Field ({inline_def.name})\u2026",
                on_click=lambda: app.open_field_constructor(spec),
            )
        )
        if getattr(spec, "type", None) not in ("PAGE", "NUMPAGES"):
            rows.append(
                MenuItem(
                    kind="item",
                    label=f"Update Field ({inline_def.name})",
                    on_click=_act(app, lambda: app.update_field_at_caret()),
                )
            )
    # Only show field actions when the caret actually sits inside a field or TOC.
    return rows


def equation_context_entries(app: EditorApp, at: PagePoint | None) -> list[MenuEntry]:
    """The ``Edit Equation\u2026`` row for the equation under the right-click point.
    OOXML parity: right-clicking a display-equation block (or an inline
    equation's U+FFFC) offers Edit Equation\u2026 - the caller the
    ``hit_test_equation`` docstring promises. Unlike the object group
    (SELECTION-based) this group is POINT-based; it is empty without a point,
    outside an equation, or under 's edit-mode gate."""
    if at is None or not at.inside or not format_context_available(app):
        return []
    target = equation_edit_at(app.tree, app.runtime.doc, at)
    if target is None:
        return []

    def edit() -> None:
        ctl = app.ribbon_controller
        if ctl is not None:
            ctl.open_equation_editor(edit=target)

    items: list[MenuEntry] = [
        MenuItem(kind="item", label="Edit Equation\u2026", on_click=_act(app, edit))
    ]
    if target.offset is None:
        align_items: list[MenuEntry] = [
            MenuItem(
                kind="item",
                label="Left",
                on_click=_act(
                    app,
                    lambda: app.runtime.dispatch(set_equation_align_cmd(target.block_id, "left")),
                ),
            ),
            MenuItem(
                kind="item",
                label="Center",
                on_click=_act(
                    app,
                    lambda: app.runtime.dispatch(set_equation_align_cmd(target.block_id, "center")),
                ),
            ),
            MenuItem(
                kind="item",
                label="Right",
                on_click=_act(
                    app,
                    lambda: app.runtime.dispatch(set_equation_align_cmd(target.block_id, "right")),
                ),
            ),
        ]
        items.append(
            MenuSubmenu(kind="submenu", label="Equation Alignment", items=tuple(align_items))
        )
        items.append(
            MenuItem(
                kind="item",
                label="Remove Equation",
                on_click=_act(
                    app,
                    lambda: app.runtime.dispatch(remove_block_object(target.block_id)),
                ),
            )
        )
    else:
        off = target.offset
        items.append(
            MenuItem(
                kind="item",
                label="Remove Equation",
                on_click=_act(
                    app,
                    lambda: app.runtime.dispatch(remove_inline_equation_cmd(target.block_id, off)),
                ),
            )
        )
    return items


def _open_font_dialog_click(app: EditorApp) -> Callable[[], None]:
    def run() -> None:
        ctl = app.ribbon_controller
        if ctl is not None:
            ctl.open_font_dialog()

    return run


def _open_paragraph_dialog_click(app: EditorApp) -> Callable[[], None]:
    def run() -> None:
        ctl = app.ribbon_controller
        if ctl is not None:
            ctl.open_paragraph_dialog()

    return run


def _caret_has_link(app: EditorApp) -> bool:
    from solidwriting.editor.commands import link_at_position

    focus = _caret_focus(app)
    if focus is None:
        return False
    return link_at_position(app.runtime.doc, focus) is not None


def context_menu_entries(app: EditorApp, *, at: PagePoint | None = None) -> list[MenuEntry]:
    """Build a lean, strictly context-scoped right-click menu (6–11 rows).

    Text formatting toggles live in the companion Floating Mini-Toolbar above
    the menu (and remain accessible via a single ``Format`` submenu in prose),
    preventing vertical menu bloat across object, equation, table, and text
    right-clicks.
    """
    clip = clipboard_context_entries(app)
    objects = object_context_entries(app, at)
    equations = equation_context_entries(app, at)
    context = caret_context_entries(app)
    comment = comment_context_entries(app)
    styles = styles_context_entries(app)
    field = field_context_entries(app)
    tables = table_context_entries(app)
    editable = format_context_available(app)

    if not (
        editable or clip or objects or equations or context or comment or styles or field or tables
    ):
        return []

    def _join(groups: list[list[MenuEntry]]) -> list[MenuEntry]:
        out: list[MenuEntry] = []
        for grp in groups:
            if not grp:
                continue
            if out:
                out.append(MenuSeparator(kind="sep"))
            out.extend(grp)
        return out

    # 1. Selected image or shape: strictly clipboard + object actions.
    if objects:
        return _join([clip, objects])

    # 2. Equation under pointer: strictly clipboard + equation actions.
    if equations:
        return _join([clip, equations])

    # 3. Table cell / multi-cell selection: clipboard + contextual link/field + table actions.
    if tables:
        return _join([clip, context, field, tables])

    # 4. Prose / text selection: lean OOXML-style menu + compact Formatting submenu.
    prose_actions: list[MenuEntry] = []
    if editable:
        prose_actions.append(
            MenuItem(
                kind="item",
                label="Font\u2026",
                on_click=_open_font_dialog_click(app),
            )
        )
        prose_actions.append(
            MenuItem(
                kind="item",
                label="Paragraph\u2026",
                on_click=_open_paragraph_dialog_click(app),
            )
        )
        fmt_items = [
            e for e in format_context_entries(app) if isinstance(e, (MenuItem, MenuSeparator))
        ]
        if fmt_items:
            prose_actions.append(
                MenuSubmenu(kind="submenu", label="Formatting", items=tuple(fmt_items))
            )
        prose_actions.extend(styles)

    extra_actions: list[MenuEntry] = []
    if editable:
        extra_actions.append(
            MenuSubmenu(
                kind="submenu",
                label="Paste Options",
                items=(
                    MenuItem(
                        kind="item",
                        label="Paste without Formatting",
                        shortcut=format_shortcut("Ctrl+Shift+V"),
                        on_click=_act(app, app.paste_plain_text),
                    ),
                    MenuItem(
                        kind="item",
                        label="Paste Special\u2026",
                        shortcut=format_shortcut("Ctrl+Alt+V"),
                        on_click=lambda: app.open_paste_special_dialog(),
                    ),
                ),
            )
        )
    if editable and not _caret_has_link(app):
        extra_actions.append(
            MenuItem(
                kind="item",
                label="Insert Hyperlink\u2026",
                icon=ICONS["link"],
                on_click=lambda: app.open_link_dialog(""),
            )
        )
    extra_actions.extend(comment)
    return _join([clip, context, field, prose_actions, extra_actions])


def open_format_context_menu(
    app: EditorApp, x: int, y: int, *, theme: ThemeName | None = None
) -> ContextMenuHandle | None:
    """``x``/``y`` are GLOBAL screen px (Qt's ``QContextMenuEvent.globalPos()``),
    the space :func:`solidwriting.ui.context_menu.show_context_menu` places in. Returns
    ``None`` when the group is empty so the caller knows whether
    the right-click was consumed.
    When opening in edit mode over prose or a table cell, also shows the
    focus-safe in-window :class:`FloatingMiniToolbar` above the menu."""
    from PySide6.QtCore import QPoint

    from solidwriting.ui.mini_toolbar import show_mini_toolbar

    local = app.view.mapFromGlobal(QPoint(x, y))
    at = app._client_to_page(local.x(), local.y())
    # Move collapsed caret to right-click point when clicking prose/cell outside
    # an active range selection so context menus act on the clicked target.
    if (
        at is not None
        and at.inside
        and getattr(app, "_active_shape_text", None) is None
        and hit_test_selectable_object(app.tree, at.page_index, at.x, at.y) is None
    ):
        from solidwriting.layout.geometry import hit_test
        from solidwriting.model.position import DocSelection

        sel = app.runtime.selection
        hit_pos = hit_test(app.tree, at.page_index, at.x, at.y)
        if hit_pos is not None and (sel is None or sel.is_collapsed):
            app.set_selection(DocSelection(anchor=hit_pos, focus=hit_pos))
    entries = context_menu_entries(app, at=at)
    if not entries:
        return None
    resolved = theme if theme is not None else app.theme_name
    handle = show_context_menu(x, y, entries, theme=resolved)

    show_mini = (
        at is not None
        and at.inside
        and format_context_available(app)
        and not object_context_entries(app, at)
        and not equation_context_entries(app, at)
    )
    if show_mini:
        from PySide6.QtCore import QEvent, QObject
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtWidgets import QComboBox, QPushButton

        mini = show_mini_toolbar(app, x, y, theme=resolved)

        class _MiniClickForwarder(QObject):
            """Forward pointer clicks inside FloatingMiniToolbar past QMenu's popup grab."""

            def eventFilter(self, obj: QObject, ev: QEvent) -> bool:  # noqa: N802
                del obj
                et = ev.type()
                if et not in (
                    QEvent.Type.MouseButtonPress,
                    QEvent.Type.MouseButtonRelease,
                ):
                    return False
                if not isinstance(ev, QMouseEvent) or mini.bar.isHidden():
                    return False
                gp = ev.globalPosition().toPoint()
                local_pt = mini.bar.mapFromGlobal(gp)
                if not mini.bar.rect().contains(local_pt):
                    return False
                if et == QEvent.Type.MouseButtonPress:
                    target = mini.bar.childAt(local_pt) or mini.bar
                    cur: QWidget | None = target
                    while cur is not None and cur is not mini.bar:
                        if isinstance(cur, QPushButton):
                            cur.click()
                            return True
                        if isinstance(cur, QComboBox):
                            cur.showPopup()
                            return True
                        cur = cur.parentWidget()
                    return True
                return True

        forwarder = _MiniClickForwarder(handle.menu)
        handle.menu.installEventFilter(forwarder)
        # Connect directly to the QWidget slot (never a short-lived Python handle
        # weakref that would be GC'd when the caller drops the return value) and
        # pin the handle on the menu for lifecycle parity.
        handle.menu.aboutToHide.connect(mini.bar.hide)
        handle.menu._sw_mini_handle = mini  # type: ignore[attr-defined]
        handle.menu._sw_mini_forwarder = forwarder  # type: ignore[attr-defined]
        orig_close = handle.close

        def _close_both() -> None:
            mini.close()
            orig_close()

        return ContextMenuHandle(menu=handle.menu, close=_close_both)
    return handle
