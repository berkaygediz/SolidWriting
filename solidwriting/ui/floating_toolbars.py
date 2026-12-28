# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Context toolbar manager and its floating toolbar host."""

from __future__ import annotations

import math
from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING, Any, Final, Literal

from PySide6.QtCore import QPoint, QTimer

from solidwriting.editor.commands import (
    adjust_indent_cmd,
    apply_named_style,
    bring_image_to_front,
    bring_shape_to_front,
    cell_rect_at_selection,
    clear_char_formatting,
    delete_table_column_cmd,
    delete_table_row_cmd,
    insert_page_break,
    insert_table,
    insert_table_column_cmd,
    insert_table_row_cmd,
    link_at_position,
    locate_image,
    locate_shape,
    merge_cells_cmd,
    note_at_position,
    selected_row_range,
    send_image_to_back,
    send_shape_to_back,
    set_equation_align_cmd,
    set_link_cmd,
    set_row_props_cmd,
    split_cells_cmd,
    table_at_selection,
    toggle_highlight,
    toggle_list,
    update_toc_field_cmd,
)
from solidwriting.layout.clones import ToolbarFontsConfig, toolbar_fonts
from solidwriting.layout.geometry import (
    caret_rect,
    cell_range_rects,
    compare_positions,
    object_rect,
)
from solidwriting.model.document import Paragraph
from solidwriting.model.text import block_by_id, block_index_of, text_of_runs
from solidwriting.model.units import pt_to_px, px_to_pt
from solidwriting.ui.config import ContextToolbarSpec, ToolbarContext
from solidwriting.ui.context_overlay_bars import OverlayActionItem, create_overlay_action_toolbar
from solidwriting.ui.context_toolbar import (
    CUSTOM_CONTEXT_TOOLBAR_PRIORITY,
    ActivePick,
    ContextToolbar,
    NoteCaretInfo,
    ReviewCaretInfo,
    pick_active,
    resolve_custom,
    resolve_equation,
    resolve_hyperlink,
    resolve_image,
    resolve_insert_menu,
    resolve_list,
    resolve_note,
    resolve_review,
    resolve_shape,
    resolve_toc,
)
from solidwriting.ui.floating_bar_position import AnchorRect, Viewport
from solidwriting.ui.floating_format_bar import (
    FloatingFormatBarActions,
    FloatingFormatBarDeps,
    FloatingToolbarButtonSpec,
    FontChoice,
    ToggleKey,
    create_floating_format_bar,
)
from solidwriting.ui.table_context_toolbar import (
    TableContextToolbarActions,
    TableContextToolbarDeps,
    create_table_context_toolbar,
)

if TYPE_CHECKING:  # pragma: no cover - typing only, never imported at runtime.
    from solidwriting.ui.main_window import EditorApp

__all__ = [
    "TEXT_FORMAT_AUTOSHOW",
    "ContextToolbarManager",
    "page_rect_to_client",
    "register_context_toolbars",
    "selection_anchor_rect",
]

#: caret/selection auto-pop; its actions live in the right-click context menu
TEXT_FORMAT_AUTOSHOW: Final[bool] = False
#: A debounced refresh re-arms by this much while the page layout is rebuilding.
_BUSY_RETRY_MS: Final[int] = 150


# ===========================================================================
# 1. Anchor geometry
# ===========================================================================


def page_rect_to_client(
    app: EditorApp,
    page_index: int,
    x: float,
    y: float,
    width: float,
    height: float,
) -> AnchorRect | None:
    """Return the page rectangle in global screen pixels.

    The page geometry is converted from scene units by the zoom, minus the
    scroll offset, plus the canvas widget's global origin.
    """
    if page_index < 0:
        return None
    layer = app.view.layer
    try:
        left, top, _pw, _ph = layer.page_geometry(page_index)
    except (IndexError, KeyError):
        return None
    zoom = layer.get_zoom()
    scroll_x, scroll_y = app.view.scroll_offset()
    origin = app.view.viewport().mapToGlobal(QPoint(0, 0))
    return AnchorRect(
        left=float(origin.x()) + (left + x) * zoom - scroll_x,
        top=float(origin.y()) + (top + y) * zoom - scroll_y,
        width=width * zoom,
        height=height * zoom,
    )


def selection_anchor_rect(app: EditorApp) -> AnchorRect | None:
    """
    A bare caret becomes a zero-width ``CaretRect``; a range becomes the first
    line box of :func:`solidwriting.layout.geometry.selection_rects` (document order - the
    selection's start line, where OOXML anchors the mini-toolbar).
    """
    tree = app.tree
    selection = app.runtime.selection
    if selection is None:
        return None
    caret = caret_rect(tree, selection.focus, None)
    if caret is None:
        return None
    if selection.is_collapsed:
        return page_rect_to_client(app, caret.page_index, caret.x, caret.y, 0.0, caret.height)
    # Resolve the selection's start position in O(1) via caret_rect rather than
    # computing selection_rects() across the entire document (Ctrl+A on 10k+ pages).
    anchor_pos, focus_pos = selection.anchor, selection.focus
    if anchor_pos.block_id == focus_pos.block_id:
        start_pos = anchor_pos if anchor_pos.offset <= focus_pos.offset else focus_pos
    else:
        idx_a = block_index_of(app.runtime.doc, anchor_pos.block_id)
        idx_f = block_index_of(app.runtime.doc, focus_pos.block_id)
        start_pos = anchor_pos if idx_a <= idx_f else focus_pos
    scope = app._scope_for(start_pos)
    start_caret = caret_rect(tree, start_pos, scope)
    if start_caret is None:
        return page_rect_to_client(app, caret.page_index, caret.x, caret.y, 0.0, caret.height)
    return page_rect_to_client(
        app, start_caret.page_index, start_caret.x, start_caret.y, 0.0, start_caret.height
    )


# ===========================================================================
# 2. The manager
# ===========================================================================


class ContextToolbarManager:
    """
    Registers bars in priority order (descending, stable - so equal priorities
    keep registration order, exactly like ``b.priority - a.priority`` plus
    ``Array.sort``'s stability) and, on every refresh, shows only the single
    winner :func:`solidwriting.ui.context_toolbar.pick_active` hands back.
    """

    def __init__(
        self,
        viewport: Callable[[], Viewport],
        *,
        suppressed: Callable[[], bool] | None = None,
        busy: Callable[[], bool] | None = None,
    ) -> None:
        self._viewport = viewport
        self._suppressed = suppressed
        #: A background layout pass is running: a debounced refresh waits for it.
        self._busy = busy
        self._toolbars: list[ContextToolbar] = []
        self._active: ContextToolbar | None = None
        self._pending = False
        # one single-shot QTimer coalesces repaint requests.
        self._timer: QTimer | None = QTimer()
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._on_timeout)

    # --- registry ----------------------------------------------------------

    @property
    def toolbars(self) -> tuple[ContextToolbar, ...]:
        """Registration-ordered (priority-descending) set the manager owns."""
        return tuple(self._toolbars)

    @property
    def active(self) -> ContextToolbar | None:
        """The bar :meth:`refresh` currently shows, if any."""
        return self._active

    @property
    def refresh_pending(self) -> bool:
        return self._pending

    def register(self, toolbar: ContextToolbar) -> None:
        self._toolbars.append(toolbar)
        self._toolbars.sort(key=lambda t: t.priority, reverse=True)

    # --- refresh -----------------------------------------------------------

    def refresh(self) -> None:
        self._pending = False
        viewport = self._viewport()
        pick: ActivePick | None = None
        if self._suppressed is None or not self._suppressed():
            pick = pick_active(self._toolbars, viewport)
        for toolbar in self._toolbars:
            if pick is None or toolbar is not pick.toolbar:
                toolbar.hide()
        self._active = pick.toolbar if pick is not None else None
        if pick is not None:
            pick.toolbar.show(pick.anchor, viewport)

    def schedule_refresh(self) -> None:
        if self._pending:
            return
        self._pending = True
        timer = self._timer
        if timer is None:
            self.refresh()
        else:
            timer.start()

    def hide_active(self) -> None:
        if self._active is not None:
            self._active.hide()
            self._active = None

    def set_theme(self, theme: Any) -> None:
        for toolbar in self._toolbars:
            setter = getattr(toolbar, "set_theme", None)
            if callable(setter):
                setter(theme)
        if self._active is not None:
            self.schedule_refresh()

    def destroy(self) -> None:
        timer = self._timer
        if timer is not None:
            timer.stop()
            timer.deleteLater()
            self._timer = None
        for toolbar in self._toolbars:
            toolbar.destroy()
        self._toolbars.clear()
        self._active = None
        self._pending = False

    def _on_timeout(self) -> None:
        if self._busy is not None and self._busy():
            # The page layout is rebuilding. Picking the winner resolves the
            # caret's format, which on a huge document can rebuild a
            # document-wide index; that belongs after the pass, not on the
            # same turn as a flow slice. Re-arm and let the pass finish first.
            timer = self._timer
            if timer is not None:
                self._pending = True
                timer.start(_BUSY_RETRY_MS)
            return
        self.refresh()


# ===========================================================================
# 3. The deferred bar body
# ===========================================================================


class _StagedBar:
    """A registered bar whose render half is a deferred placeholder.
:mod:`solidwriting.ui.context_toolbar` implemented only their ``id``/``priority``/
    ``resolve()`` halves (). Registering the real spec here keeps the
    manager's mutual exclusion and the priority matrix truthful while the bar
    body itself waits on its own UI stage."""

    __slots__ = ("_id", "_priority", "_resolve", "shown_at")

    def __init__(
        self, bar_id: str, priority: int, resolve: Callable[[], AnchorRect | None]
    ) -> None:
        self._id = bar_id
        self._priority = priority
        self._resolve = resolve
        #: The anchor the bar WOULD render at - set by :meth:`show`.
        self.shown_at: AnchorRect | None = None

    @property
    def id(self) -> str:
        return self._id

    @property
    def priority(self) -> int:
        return self._priority

    def resolve(self) -> AnchorRect | None:
        """Side-effect-free, as ``ContextToolbar.resolve`` requires."""
        return self._resolve()

    def show(self, anchor: AnchorRect, viewport: Viewport | None = None) -> None:
        self.shown_at = anchor

    def hide(self) -> None:
        """Clear the record so the bar not counts as open."""
        self.shown_at = None

    def destroy(self) -> None:
        self.shown_at = None


class _GatedBar:
    """(USER-DIRECTED) - a registered bar that never auto-shows.
    Wraps a real bar (today only ``text-format``) so the registration contract
    - ``id``, ``priority``, ``resolve()`` - stays intact for
    :func:`solidwriting.ui.context_toolbar.pick_active` and the priority matrix, while
    :meth:`ContextToolbarManager.refresh` can never pick it: ``resolve()`` is
    pinned to ``None`` and :meth:`show` is a no-op. The bar's functionality
    moved to :mod:`solidwriting.ui.format_context_menu`."""

    __slots__ = ("_inner",)

    def __init__(self, inner: ContextToolbar) -> None:
        self._inner = inner

    @property
    def id(self) -> str:
        return self._inner.id

    @property
    def priority(self) -> int:
        return self._inner.priority

    def resolve(self) -> AnchorRect | None:
        """Always ``None`` - the gate."""
        return None

    def show(self, anchor: AnchorRect, viewport: Viewport | None = None) -> None:
        """No-op: nothing may render above the caret."""

    def hide(self) -> None:
        self._inner.hide()

    def destroy(self) -> None:
        self._inner.destroy()


# ===========================================================================
# 4. Resolve deps
# ===========================================================================


class _ObjectDeps:
    """Live object-selection anchor resolver for Image, Shape, and Equation bars."""

    def __init__(
        self,
        app: EditorApp,
        kind: Literal["image", "shape", "equation"],
    ) -> None:
        self._app = app
        self._kind = kind

    def anchor_rect(self) -> AnchorRect | None:
        block_id = self._app.selected_object_id()
        if block_id is None:
            return None
        doc = self._app.runtime.doc
        if self._kind == "image":
            if locate_image(doc, block_id) is None:
                return None
        elif self._kind == "shape":
            if locate_shape(doc, block_id) is None:
                return None
        else:
            if not any(
                getattr(b, "id", None) == block_id and getattr(b, "kind", None) == "equation"
                for b in doc.blocks
            ):
                return None
        rect = object_rect(self._app.tree, block_id)
        if rect is None:
            return None
        return page_rect_to_client(
            self._app, rect.page_index, rect.x, rect.y, rect.width, rect.height
        )


class _TableDeps:
    """Anchor resolver for table selections (both multi-cell drag and single-cell caret)."""

    def __init__(self, app: EditorApp) -> None:
        self._app = app

    def is_multi_cell(self) -> bool:
        cell = self._app.runtime.cell_selection
        if cell is None:
            return False
        return cell.anchor.row != cell.focus.row or cell.anchor.col != cell.focus.col

    def anchor_rect(self) -> AnchorRect | None:
        cell = self._app.runtime.cell_selection
        if cell is not None and (
            cell.anchor.row != cell.focus.row or cell.anchor.col != cell.focus.col
        ):
            r0, r1 = sorted((cell.anchor.row, cell.focus.row))
            c0, c1 = sorted((cell.anchor.col, cell.focus.col))
            rects = cell_range_rects(self._app.tree, cell.table_id, r0, c0, r1, c1)
            if not rects:
                return None
            page_index = rects[0].page_index
            same = [r for r in rects if r.page_index == page_index]
            if not same:
                return None
            x0 = min(r.x for r in same)
            y0 = min(r.y for r in same)
            x1 = max(r.x + r.width for r in same)
            y1 = max(r.y + r.height for r in same)
            return page_rect_to_client(self._app, page_index, x0, y0, x1 - x0, y1 - y0)

        # Single-cell caret inside a table: resolve the active cell's bounding box.
        found = cell_rect_at_selection(self._app.runtime.state())
        if found is None:
            return None
        rects = cell_range_rects(
            self._app.tree,
            found.table.id,
            found.rect.r0,
            found.rect.c0,
            found.rect.r1,
            found.rect.c1,
        )
        if not rects:
            return None
        r = rects[0]
        return page_rect_to_client(self._app, r.page_index, r.x, r.y, r.width, r.height)


class _CaretDeps:
    """The shared caret deps.

    Structurally satisfies the TOC, note, review, list and insert-menu deps
    interfaces at once - they all read the same caret. The hyperlink bar needs
    ``in_toc`` as an OPTIONAL member instead, so it gets :class:`_LinkDeps`.
    """

    def __init__(self, app: EditorApp) -> None:
        self._app = app

    def anchor_rect(self) -> AnchorRect | None:
        return selection_anchor_rect(self._app)

    def has_range_selection(self) -> bool:
        sel = self._app.runtime.selection
        if sel is None:
            return False
        return sel.anchor.block_id != sel.focus.block_id or sel.anchor.offset != sel.focus.offset

    def in_toc(self) -> bool:
        sel = self._app.runtime.selection
        if sel is None:
            return False
        block_id = sel.focus.block_id
        doc = self._app.runtime.doc
        if doc.toc_anchor_block_id == block_id:
            return True
        block = block_by_id(doc, block_id)
        return isinstance(block, Paragraph) and block.style.toc_entry is not None

    def note(self) -> NoteCaretInfo | None:
        sel = self._app.runtime.selection
        if sel is None:
            return None
        hit = note_at_position(self._app.runtime.doc, sel.focus)
        if hit is None:
            return None
        return NoteCaretInfo(kind=hit.kind, id=hit.id)

    def review(self) -> ReviewCaretInfo | None:
        sel = self._app.runtime.selection
        if sel is None:
            return None
        caret = sel.focus
        tree = self._app.tree

        def in_anchor(anchor: Any) -> bool:
            return (
                compare_positions(tree, anchor.start, caret, None) <= 0
                and compare_positions(tree, caret, anchor.end, None) <= 0
            )

        layer = self._app.runtime.review
        for suggestion in layer.suggestions:
            if in_anchor(suggestion.anchor):
                return ReviewCaretInfo(kind="suggestion", id=suggestion.id)
        for thread in layer.threads:
            if in_anchor(thread.anchor):
                return ReviewCaretInfo(
                    kind="comment", id=thread.id, resolved=thread.status == "resolved"
                )
        return None

    def list_kind(self) -> Literal["bullet", "number"] | None:
        return self._app.current_format().list_kind

    def on_empty_paragraph(self) -> bool:
        sel = self._app.runtime.selection
        if sel is None:
            return False
        if sel.anchor.block_id != sel.focus.block_id or sel.anchor.offset != sel.focus.offset:
            return False
        block = block_by_id(self._app.runtime.doc, sel.focus.block_id)
        return isinstance(block, Paragraph) and len(text_of_runs(block.runs)) == 0


class _LinkDeps:
    """
    ``in_toc`` is OPTIONAL there (a callable returning bool), unlike the TOC
    bar's required method, so this wrapper carries it as a callable attribute -
    ``None`` would mean "the host doesn't model TOC, never defer", which never
    happens here because :class:`_CaretDeps` always answers.
    """

    def __init__(self, app: EditorApp, caret: _CaretDeps) -> None:
        self._app = app
        self._caret = caret
        self.in_toc: Callable[[], bool] | None = caret.in_toc

    def link_url(self) -> str | None:
        sel = self._app.runtime.selection
        if sel is None:
            return None
        return link_at_position(self._app.runtime.doc, sel.focus)

    def has_range_selection(self) -> bool:
        return self._caret.has_range_selection()

    def anchor_rect(self) -> AnchorRect | None:
        return self._caret.anchor_rect()


# ===========================================================================
# 5. Deps bridges for the one real bar
# ===========================================================================


def _font_choices(app: EditorApp) -> tuple[FontChoice, ...]:
    fonts = app.config.fonts
    built = toolbar_fonts(
        ToolbarFontsConfig(disable_builtin=fonts.disable_builtin, fonts=fonts.fonts)
    )
    return tuple(FontChoice(value=f.value, label=f.label) for f in built)


def _clamp_size_px(pt: float) -> float:
    if not math.isfinite(pt):
        return 6.0
    return min(96.0, max(6.0, pt_to_px(pt)))


def px_to_pt_round(px: float) -> float:
    return math.floor(px_to_pt(px) * 2 + 0.5) / 2


def _format_bar_actions(app: EditorApp) -> FloatingFormatBarActions:

    def toggle(key: ToggleKey) -> None:
        app.runtime.toggle_style(key)

    def set_font_family(value: str) -> None:
        app.set_char_style({"font_family": value})

    def set_font_size_pt(pt: float) -> None:
        if math.isfinite(pt):
            app.set_char_style({"font_size_px": _clamp_size_px(pt)})

    def set_color(color: str) -> None:
        app.set_char_style({"color": color})

    def set_highlight(color: str) -> None:
        app.runtime.dispatch(toggle_highlight(color))

    def clear_highlight() -> None:
        app.set_char_style({"highlight_color": None})

    def clear_formatting() -> None:
        app.runtime.dispatch(clear_char_formatting())
        app.runtime.dispatch(apply_named_style("Normal"))

    return FloatingFormatBarActions(
        toggle=toggle,
        set_font_family=set_font_family,
        set_font_size_pt=set_font_size_pt,
        set_color=set_color,
        set_highlight=set_highlight,
        clear_highlight=clear_highlight,
        clear_formatting=clear_formatting,
    )


def _table_actions(app: EditorApp) -> TableContextToolbarActions:
    """The Table tab's own dispatchers.

    Each action is ``dispatch(command())`` built at click time, so every
    command reads the state it will act on; the bar hands focus back to the
    editor after every action (via ``TableContextToolbarDeps.focus``), so the
    caret and the live cell selection survive the click.
    """

    def merge_cells() -> None:
        app.runtime.dispatch(merge_cells_cmd())

    def insert_row_above() -> None:
        app.runtime.dispatch(insert_table_row_cmd("above"))

    def insert_row_below() -> None:
        app.runtime.dispatch(insert_table_row_cmd("below"))

    def insert_column_left() -> None:
        app.runtime.dispatch(insert_table_column_cmd("left"))

    def insert_column_right() -> None:
        app.runtime.dispatch(insert_table_column_cmd("right"))

    def delete_row() -> None:
        app.runtime.dispatch(delete_table_row_cmd())

    def delete_column() -> None:
        app.runtime.dispatch(delete_table_column_cmd())

    def split_cells() -> None:
        from solidwriting.ui.table_split_dialog import (
            TableSplitDialogOptions,
            show_table_split_dialog,
        )

        show_table_split_dialog(
            TableSplitDialogOptions(
                title="Split Cells",
                on_submit=lambda cols, rows: app.runtime.dispatch(
                    split_cells_cmd(cols=cols, rows=rows)
                ),
                theme=app.theme_name,
            )
        )

    def repeat_header() -> None:
        state = app.runtime.state()
        rr = selected_row_range(state)
        row = (
            rr.table.rows[rr.r0]
            if rr is not None and 0 <= rr.r0 < len(rr.table.rows)
            else None
        )
        row_props = row.props if row is not None else None
        cur = bool(row_props is not None and row_props.repeat_header)
        app.runtime.dispatch(set_row_props_cmd({"repeat_header": not cur}))

    def table_properties() -> None:
        from solidwriting.ui.format_context_menu import _table_properties_click

        tbl = table_at_selection(app.runtime.state())
        if tbl is not None:
            _table_properties_click(app, tbl)()

    return TableContextToolbarActions(
        merge_cells=merge_cells,
        insert_row_above=insert_row_above,
        insert_row_below=insert_row_below,
        insert_column_left=insert_column_left,
        insert_column_right=insert_column_right,
        delete_row=delete_row,
        delete_column=delete_column,
        split_cells=split_cells,
        repeat_header=repeat_header,
        table_properties=table_properties,
    )


def _run_custom_button(app: EditorApp, spec: FloatingToolbarButtonSpec) -> None:
    try:
        spec.on_click(app.ribbon_context())
    except Exception as err:  # noqa: BLE001
        print("[solidwriting] custom context-toolbar button on_click threw", err)


# ===========================================================================
# 6. Registrations
# ===========================================================================


def _has_range(app: EditorApp) -> bool:
    sel = app.runtime.selection
    if sel is None:
        return False
    return sel.anchor.block_id != sel.focus.block_id or sel.anchor.offset != sel.focus.offset


def _build_context(app: EditorApp) -> ToolbarContext:

    def selection_rect() -> AnchorRect | None:
        return selection_anchor_rect(app)

    def object_rect_fn() -> AnchorRect | None:
        bid = app.selected_object_id()
        if bid is None:
            return None
        r = object_rect(app.tree, bid)
        if r is None:
            return None
        return page_rect_to_client(app, r.page_index, r.x, r.y, r.width, r.height)

    sel = app.runtime.selection
    return ToolbarContext(
        format=app.current_format(),
        selection=sel,
        has_range=_has_range(app),
        link_url=link_at_position(app.runtime.doc, sel.focus) if sel is not None else None,
        selection_rect=selection_rect,
        object_rect=object_rect_fn,
    )


def _custom_spec_bar(app: EditorApp, spec: ContextToolbarSpec) -> _StagedBar:

    def resolve() -> AnchorRect | None:
        return resolve_custom(spec, _build_context(app))

    priority = CUSTOM_CONTEXT_TOOLBAR_PRIORITY if spec.priority is None else int(spec.priority)
    return _StagedBar(spec.id, priority, resolve)


def _canvas_viewport(app: EditorApp) -> Viewport:
    widget = app.view.viewport()
    origin = widget.mapToGlobal(QPoint(0, 0))
    size = widget.size()
    left = float(origin.x())
    top = float(origin.y())
    return Viewport(
        width=left + float(size.width()),
        height=top + float(size.height()),
        top=max(0.0, top),
    )


def register_context_toolbars(app: EditorApp) -> ContextToolbarManager | None:
    """Returns ``None`` for a read-only editor and otherwise builds
    ties, which :meth:`ContextToolbarManager.register` keeps stable)."""
    if app.readonly:
        return None

    manager = ContextToolbarManager(
        viewport=lambda: _canvas_viewport(app),
        suppressed=lambda: bool(getattr(app, "_dragging", False)),
        busy=lambda: (
            app._layout_pass is not None
            or app._async_reflow
            or app._install_chain_pending
            or not app._layout_complete
        ),
    )
    image_deps = _ObjectDeps(app, "image")
    shape_deps = _ObjectDeps(app, "shape")
    equation_deps = _ObjectDeps(app, "equation")
    table_deps = _TableDeps(app)
    caret_deps = _CaretDeps(app)
    viewport_parent = app.view.viewport()
    get_theme = lambda: app.theme_name  # noqa: E731

    def _sel_id() -> str | None:
        return app.selected_object_id()

    def _image_wrap(wrap: Literal["block", "square"]) -> None:
        bid = _sel_id()
        if bid is not None:
            app.set_object_wrap_mode(bid, "inline" if wrap == "block" else "square")

    def _shape_wrap(wrap: Literal["block", "square"]) -> None:
        bid = _sel_id()
        if bid is not None:
            app.set_object_wrap_mode(bid, "inline" if wrap == "block" else "square")

    def _image_crop() -> None:
        bid = _sel_id()
        if bid is not None:
            app.enter_crop_mode(bid)

    def _image_order(front: bool) -> None:
        bid = _sel_id()
        if bid is not None:
            app.runtime.dispatch(
                bring_image_to_front(bid) if front else send_image_to_back(bid)
            )

    def _shape_order(front: bool) -> None:
        bid = _sel_id()
        if bid is not None:
            app.runtime.dispatch(
                bring_shape_to_front(bid) if front else send_shape_to_back(bid)
            )

    def _eq_edit() -> None:
        ctl = app.ribbon_controller
        if ctl is not None:
            ctl.open_equation_editor()

    def _eq_align(align: Literal["left", "center", "right"]) -> None:
        bid = _sel_id()
        if bid is not None:
            app.runtime.dispatch(set_equation_align_cmd(bid, align))

    def _open_link() -> None:
        sel = app.runtime.selection
        url = link_at_position(app.runtime.doc, sel.focus) if sel is not None else None
        if url:
            app._open_external_url(url)

    def _edit_link() -> None:
        sel = app.runtime.selection
        url = link_at_position(app.runtime.doc, sel.focus) if sel is not None else ""
        app.open_link_dialog(url or "")

    def _remove_link() -> None:
        app.runtime.dispatch(set_link_cmd(None))

    def _accept_all() -> None:
        from solidwriting.model.review_resolve import accept_all_suggestions

        app.runtime.commit_resolution(
            accept_all_suggestions(app.runtime.doc, app.runtime.review)
        )
        app.refresh_review()

    def _reject_all() -> None:
        from solidwriting.model.review_resolve import reject_all_suggestions

        app.runtime.commit_resolution(
            reject_all_suggestions(app.runtime.doc, app.runtime.review)
        )
        app.refresh_review()

    def _insert_quick_table() -> None:
        ctl = app.ribbon_controller
        if ctl is not None and hasattr(ctl, "_insert_table_grid"):
            ctl._insert_table_grid(3, 3)
            return
        app.runtime.dispatch(insert_table(3, 3))

    # All contextual floating bars are real focus-safe viewport child overlays.
    manager.register(
        create_overlay_action_toolbar(
            bar_id="image",
            priority=30,
            aria_label="Image",
            resolve=partial(resolve_image, image_deps),
            items=(
                OverlayActionItem(
                    "wrap_square", "Wrap square", lambda: _image_wrap("square"), "wrapSquare"
                ),
                OverlayActionItem(
                    "wrap_inline", "In line with text", lambda: _image_wrap("block"), "wrapInline"
                ),
                OverlayActionItem("crop", "Crop image", _image_crop, "crop"),
                None,
                OverlayActionItem(
                    "bring_front", "Bring to front", lambda: _image_order(True), "bringFront"
                ),
                OverlayActionItem(
                    "send_back", "Send to back", lambda: _image_order(False), "sendBack"
                ),
                None,
                OverlayActionItem(
                    "delete", "Delete image", app.delete_selected_object, "trash", danger=True
                ),
            ),
            focus=app.focus_editor,
            parent=viewport_parent,
            theme=app.theme_name,
            get_theme=get_theme,
        )
    )
    def _resolve_plain_shape() -> AnchorRect | None:
        sel_id = app.selected_object_id()
        if sel_id:
            loc = locate_shape(app.runtime.doc, sel_id)
            if loc is not None and (
                loc.block.chart is not None or loc.block.diagram is not None
            ):
                return None
        return resolve_shape(shape_deps)

    manager.register(
        create_overlay_action_toolbar(
            bar_id="shape",
            priority=31,
            aria_label="Shape",
            resolve=_resolve_plain_shape,
            items=(
                OverlayActionItem(
                    "wrap_square", "Wrap square", lambda: _shape_wrap("square"), "wrapSquare"
                ),
                OverlayActionItem(
                    "wrap_inline", "In line with text", lambda: _shape_wrap("block"), "wrapInline"
                ),
                None,
                OverlayActionItem(
                    "bring_front", "Bring to front", lambda: _shape_order(True), "bringFront"
                ),
                OverlayActionItem(
                    "send_back", "Send to back", lambda: _shape_order(False), "sendBack"
                ),
                None,
                OverlayActionItem(
                    "delete", "Delete shape", app.delete_selected_object, "trash", danger=True
                ),
            ),
            focus=app.focus_editor,
            parent=viewport_parent,
            theme=app.theme_name,
            get_theme=get_theme,
        )
    )
    manager.register(
        create_table_context_toolbar(
            TableContextToolbarDeps(
                anchor_rect=table_deps.anchor_rect,
                actions=_table_actions(app),
                focus=app.focus_editor,
                is_multi_cell=table_deps.is_multi_cell,
                get_theme=get_theme,
            ),
            theme=app.theme_name,
            parent=viewport_parent,
        )
    )
    manager.register(
        create_overlay_action_toolbar(
            bar_id="hyperlink",
            priority=25,
            aria_label="Hyperlink",
            resolve=partial(resolve_hyperlink, _LinkDeps(app, caret_deps)),
            items=(
                OverlayActionItem("open", "Open link", _open_link, "openLink", label="Open"),
                OverlayActionItem("edit", "Edit hyperlink\u2026", _edit_link, "link"),
                OverlayActionItem(
                    "remove", "Remove hyperlink", _remove_link, "removeLink", danger=True
                ),
            ),
            focus=app.focus_editor,
            parent=viewport_parent,
            theme=app.theme_name,
            get_theme=get_theme,
        )
    )
    if app.config.floating_toolbar.enabled:
        format_bar = create_floating_format_bar(
            FloatingFormatBarDeps(
                anchor_rect=partial(selection_anchor_rect, app),
                format=app.current_format,
                has_range_selection=partial(_has_range, app),
                fonts=lambda: _font_choices(app),
                px_to_pt=px_to_pt_round,
                focus=app.focus_editor,
                config=app.config.floating_toolbar,
                actions=_format_bar_actions(app),
                run_custom_button=partial(_run_custom_button, app),
            ),
            theme=app.theme_name,
        )
        if TEXT_FORMAT_AUTOSHOW:
            manager.register(format_bar)
        else:
            manager.register(_GatedBar(format_bar))
    manager.register(
        create_overlay_action_toolbar(
            bar_id="equation",
            priority=29,
            aria_label="Equation",
            resolve=partial(resolve_equation, equation_deps),
            items=(
                OverlayActionItem(
                    "edit", "Edit equation\u2026", _eq_edit, "equation", label="Edit"
                ),
                None,
                OverlayActionItem(
                    "align_left", "Align left", lambda: _eq_align("left"), "alignLeft"
                ),
                OverlayActionItem(
                    "align_center", "Align center", lambda: _eq_align("center"), "alignCenter"
                ),
                OverlayActionItem(
                    "align_right", "Align right", lambda: _eq_align("right"), "alignRight"
                ),
                None,
                OverlayActionItem(
                    "delete", "Delete equation", app.delete_selected_object, "trash", danger=True
                ),
            ),
            focus=app.focus_editor,
            parent=viewport_parent,
            theme=app.theme_name,
            get_theme=get_theme,
        )
    )
    manager.register(
        create_overlay_action_toolbar(
            bar_id="review",
            priority=26,
            aria_label="Review",
            resolve=partial(resolve_review, caret_deps),
            items=(
                OverlayActionItem(
                    "pane",
                    "Open review pane",
                    lambda: app.set_review_open(True),
                    "comment",
                    label="Review",
                ),
                OverlayActionItem("comment", "New comment", app.new_comment, "stylePencil"),
                None,
                OverlayActionItem("accept", "Accept all changes", _accept_all, "sdtCheckbox"),
                OverlayActionItem(
                    "reject", "Reject all changes", _reject_all, "trash", danger=True
                ),
            ),
            focus=app.focus_editor,
            parent=viewport_parent,
            theme=app.theme_name,
            get_theme=get_theme,
        )
    )
    manager.register(
        create_overlay_action_toolbar(
            bar_id="note",
            priority=24,
            aria_label="Footnote or Endnote",
            resolve=partial(resolve_note, caret_deps),
            items=(
                OverlayActionItem(
                    "open_notes",
                    "Show review & notes",
                    lambda: app.set_review_open(True),
                    "outline",
                    label="Notes",
                ),
            ),
            focus=app.focus_editor,
            parent=viewport_parent,
            theme=app.theme_name,
            get_theme=get_theme,
        )
    )
    manager.register(
        create_overlay_action_toolbar(
            bar_id="toc",
            priority=22,
            aria_label="Table of Contents",
            resolve=partial(resolve_toc, caret_deps),
            items=(
                OverlayActionItem(
                    "update_toc",
                    "Update Table of Contents",
                    lambda: app.runtime.dispatch(update_toc_field_cmd()),
                    "tocRefresh",
                    label="Update TOC",
                ),
                OverlayActionItem(
                    "toc_opts", "TOC options\u2026", app.open_toc_properties, "settings"
                ),
            ),
            focus=app.focus_editor,
            parent=viewport_parent,
            theme=app.theme_name,
            get_theme=get_theme,
        )
    )
    manager.register(
        create_overlay_action_toolbar(
            bar_id="list",
            priority=18,
            aria_label="List",
            resolve=partial(resolve_list, caret_deps),
            items=(
                OverlayActionItem(
                    "bullets",
                    "Bulleted list",
                    lambda: app.runtime.dispatch(toggle_list("bullet")),
                    "bullets",
                ),
                OverlayActionItem(
                    "numbering",
                    "Numbered list",
                    lambda: app.runtime.dispatch(toggle_list("decimal")),
                    "numbering",
                ),
                None,
                OverlayActionItem(
                    "outdent",
                    "Decrease indent",
                    lambda: app.runtime.dispatch(adjust_indent_cmd(-1)),
                    "indentDecrease",
                ),
                OverlayActionItem(
                    "indent",
                    "Increase indent",
                    lambda: app.runtime.dispatch(adjust_indent_cmd(1)),
                    "indentIncrease",
                ),
            ),
            focus=app.focus_editor,
            parent=viewport_parent,
            theme=app.theme_name,
            get_theme=get_theme,
        )
    )
    manager.register(
        create_overlay_action_toolbar(
            bar_id="insert-menu",
            priority=16,
            aria_label="Quick Insert",
            resolve=partial(resolve_insert_menu, caret_deps),
            items=(
                OverlayActionItem(
                    "page_break",
                    "Insert page break",
                    lambda: app.runtime.dispatch(insert_page_break()),
                    "pageBreak",
                ),
                OverlayActionItem("equation", "Insert equation", _eq_edit, "equation"),
                OverlayActionItem("table", "Insert 3x3 table", _insert_quick_table, "table"),
            ),
            focus=app.focus_editor,
            parent=viewport_parent,
            theme=app.theme_name,
            get_theme=get_theme,
        )
    )
    for spec in app.config.context_toolbars:
        manager.register(_custom_spec_bar(app, spec))
    return manager
