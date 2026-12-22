# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for solidwriting.ui.organize_pages - the Organize Pages dialog."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import FrozenInstanceError, replace

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QSize, Qt
from PySide6.QtGui import QEnterEvent, QFocusEvent, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QPushButton, QWidget

from solidwriting.editor.state import Command, EditorState
from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.layout_tree import LayoutTree, Page, PlacedBlock
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.ops import Op, SetParaStyleOp, apply_op
from solidwriting.ui import organize_pages as op_mod
from solidwriting.ui.organize_pages import (
    DRAG_THRESHOLD,
    EMPTY,
    HINT,
    MAX_THUMBS,
    THUMB_W,
    OrganizePagesEditor,
    OrganizePagesHandle,
    OrganizePagesOptions,
    _BodyScroll,
    _GroupFrame,
    _Tile,
    show_organize_pages,
)
from solidwriting.ui.paragraph_dialog import _BorderFrame
from solidwriting.ui.surface_manager import close_top_surface, has_open_surface
from solidwriting.ui.ui_tokens import tokens_for

# --- surface-drain fixture ---------------------------------------------------


def _drain() -> None:
    while has_open_surface():
        close_top_surface()


@pytest.fixture(autouse=True)
def _clean_state() -> Iterator[None]:
    _drain()
    yield
    _drain()


# --- document builders -------------------------------------------------------

MARGIN = PageMargins(top=96, right=96, bottom=96, left=96)
SECTION = SectionProps(page_width_px=816, page_height_px=1056, margin_px=MARGIN)
RUN_STYLE = CharStyle(
    font_family="Georgia, serif",
    font_size_px=14,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
BASE_PARA = ParaStyle(
    align="left",
    line_height=1.35,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def para(block_id: str, *, page_break: bool = False) -> Paragraph:
    """One paragraph; ``page_break`` sets ``page_break_before`` ( trigger)."""
    style = replace(BASE_PARA, page_break_before=True) if page_break else BASE_PARA
    return Paragraph(
        id=block_id, revision=0, runs=(Run(text=block_id, style=RUN_STYLE),), style=style
    )


def doc_of(*blocks: Paragraph) -> Document:
    """A document on the test section."""
    return Document(section=SECTION, blocks=tuple(blocks))


def three_doc() -> Document:
    """Three one-page groups (alpha, beta, gamma) - the default fixture."""
    return doc_of(
        para("alpha"), para("beta", page_break=True), para("gamma", page_break=True)
    )


def flood_doc() -> Paragraph:
    """One unbroken paragraph whose body floods several pages ( badge arm)."""
    text = "The quick brown fox jumps over the lazy dog. " * 400
    return Paragraph(
        id="flood", revision=0, runs=(Run(text=text, style=RUN_STYLE),), style=BASE_PARA
    )


def five_doc() -> Document:
    """Five groups - two flow rows at the dialog width (re-hug fixture)."""
    return doc_of(
        para("a1"),
        para("a2", page_break=True),
        para("a3", page_break=True),
        para("a4", page_break=True),
        para("a5", page_break=True),
    )


def fake_tree(pages: tuple[tuple[str, ...], ...]) -> LayoutTree:
    """``computePageGroups`` reads ``page.index``, ``page.number`` and each
    page's first placed block id (``page.blocks[0].block_id``)."""
    return LayoutTree(
        pages=tuple(
            Page(
                index=i,
                number=i + 1,
                blocks=tuple(
                    PlacedBlock(block_id=block_id, x=0.0, y=0.0, first_line_index=0, lines=())
                    for block_id in block_ids
                ),
                width_px=816.0,
                height_px=1056.0,
                margin_px=MARGIN,
                content_top_px=96.0,
                content_bottom_px=960.0,
            )
            for i, block_ids in enumerate(pages)
        ),
        page_width_px=816.0,
        page_height_px=1056.0,
        margin_px=MARGIN,
    )


EMPTY_TREE = fake_tree(())


# --- fakes -------------------------------------------------------------------


class _FakeEditor:
    """``OrganizePagesEditor`` double - ``dispatch`` replays real ops.

Like the real editor it relayouts after a change, so ``repairPagination``
sees a clean tree on its next iteration. ``no_op`` models the
identity stop (dispatch does not touch the document)."""

    def __init__(self, doc: Document, tree: LayoutTree | None = None) -> None:
        self.doc = doc
        self.tree = create_layout_engine().layout(doc) if tree is None else tree
        self.revealed: list[str] = []
        self.dispatched = 0
        self.ops: list[Op] = []
        self.no_op = False

    def get_document(self) -> Document:
        return self.doc

    def get_layout_tree(self) -> LayoutTree:
        return self.tree

    def dispatch(self, cmd: Command) -> None:
        self.dispatched += 1
        if self.no_op:
            return  # - "couldn't repair": the document keeps its identity
        txn = cmd(EditorState(doc=self.doc, selection=None))
        if txn is None:
            return
        doc = self.doc
        for op in txn.ops:
            self.ops.append(op)
            doc = apply_op(doc, op).doc
        if doc is not self.doc:
            self.doc = doc
            self.tree = create_layout_engine().layout(doc)

    def reveal_block(self, block_id: str) -> None:
        self.revealed.append(block_id)


def _open(
    doc: Document | None = None,
    *,
    tree: LayoutTree | None = None,
    on_close: Callable[[], None] | None = None,
) -> tuple[OrganizePagesHandle, _FakeEditor]:
    """Open the panel ( ``showOrganizePages(opts)``)."""
    ed = _FakeEditor(three_doc() if doc is None else doc, tree)
    handle = show_organize_pages(OrganizePagesOptions(editor=ed, on_close=on_close))
    return handle, ed


def _del_button(group: _GroupFrame) -> QPushButton:
    """The group's ``×`` button, exactly one when groupCount > 1."""
    buttons = [b for b in group.findChildren(QPushButton) if b.text() == "×"]
    assert len(buttons) == 1, buttons
    return buttons[0]


def _tile_of(group: _GroupFrame) -> _Tile:
    """The group's first tile ( - one tile per page in these docs)."""
    item = group.layout().itemAt(0) if group.layout() is not None else None
    assert item is not None
    tile = item.widget()
    assert isinstance(tile, _Tile)
    return tile


def _ids(ed: _FakeEditor) -> tuple[str, ...]:
    return tuple(b.id for b in ed.doc.blocks)


def _hex(widget: QWidget, role: QPalette.ColorRole) -> str:
    """One role's hex of ``widget``'s live palette (Active group)."""
    return widget.palette().color(QPalette.ColorGroup.Active, role).name()


# ---------------------------------------------------------------------------


def test_the_numeric_constants_match_the_expected_source() -> None:
    assert THUMB_W == 120
    assert DRAG_THRESHOLD == 5
    assert MAX_THUMBS == 150


def test_the_organize_pages_dialog_wears_no_stylesheet_and_paints_from_the_palette() -> None:
    """No sheet at all; the inactive panel hexes ride palette roles.

    Both themes are probed on the roles the inactive sheet spelled out: the panel ground, the
    head ground + title ink, the close pair (rest and hover), the hint ink, the group card
    edge and its hover twin, the linked card, the thumbnail frame, the placeholder ink, the
    delete button, the badge and the marker accent, the Done button and the empty-state ink.
    Every border the card carries is the ``_BorderFrame`` spec the inactive rule painted.
    """
    for theme, ground in (
        ("light", "#f7f7f5"),
        ("dark", "#1e1f22"),
    ):
        tok = tokens_for(theme)
        muted = tok.ink_muted
        ed = _FakeEditor(three_doc())
        handle = show_organize_pages(OrganizePagesOptions(editor=ed), theme=theme)
        dlg = handle.shell.dialog
        assert dlg.styleSheet() == "", f"{theme}: the panel wears a sheet"
        # NATIVE TITLE BAR: the head ground/title ink/close ink are inactive
        # with the head row - the window name + × belong to the OS title bar.
        assert handle.shell.head is None, f"{theme}: retired head is back"
        assert handle.shell.title_el is None, f"{theme}: retired title is back"
        assert handle.shell.close_btn is None, f"{theme}: retired in-dialog × is back"
        for widget in (
            handle.shell.body,
            handle.shell.foot,
            handle.hint,
            handle.grid,
            handle.marker,
            handle.done,
        ):
            assert widget.styleSheet() == "", f"{theme}: {widget} wears a sheet"
        assert _hex(dlg, QPalette.ColorRole.Window) == ground
        assert _hex(handle.hint, QPalette.ColorRole.WindowText) == muted
        assert _hex(handle.grid, QPalette.ColorRole.Window) == tok.surface_subtle
        group = handle.grid.group_widgets()[0]
        assert group.border_spec == f"1px solid {tok.border_subtle}"
        group.enterEvent(QEnterEvent(QPointF(3, 3), QPointF(3, 3), QPointF(3, 3)))
        assert group.border_spec == f"1px solid {tok.border_strong}"
        group.leaveEvent(QEvent(QEvent.Type.Leave))
        thumb = _tile_of(group).layout().itemAt(0).widget()
        assert isinstance(thumb, _BorderFrame)
        assert thumb.border_spec == f"1px solid {tok.border_subtle}"
        num = _tile_of(group).layout().itemAt(1).widget()
        assert isinstance(num, QLabel)
        assert _hex(num, QPalette.ColorRole.WindowText) == tok.ink_primary
        button = _del_button(group)
        assert _hex(button, QPalette.ColorRole.ButtonText) == tok.danger_ink
        assert _hex(handle.done, QPalette.ColorRole.Button) == tok.accent_fill
        assert _hex(handle.done, QPalette.ColorRole.ButtonText) == tok.accent_ink
        assert _hex(handle.done, QPalette.ColorRole.Light) == tok.accent_fill
        assert _hex(handle.marker, QPalette.ColorRole.Window) == tok.accent_fill
        handle.close()

        linked = show_organize_pages(
            OrganizePagesOptions(editor=_FakeEditor(doc_of(flood_doc()))), theme=theme
        )
        card = linked.grid.group_widgets()[0]
        assert card.border_spec == f"1px solid {tok.accent_fill}"
        badges = [
            b for b in card.findChildren(QLabel) if b.objectName() == "sw-orgpg-badge"
        ]
        assert len(badges) == 1
        assert _hex(badges[0], QPalette.ColorRole.Window) == tok.accent_fill
        assert _hex(badges[0], QPalette.ColorRole.WindowText) == tok.accent_ink
        linked.close()

        empty = show_organize_pages(
            OrganizePagesOptions(editor=_FakeEditor(doc_of(), EMPTY_TREE)), theme=theme
        )
        label = empty.grid.layout().itemAt(0).widget()
        assert isinstance(label, QLabel)
        assert _hex(label, QPalette.ColorRole.WindowText) == muted
        empty.close()


def test_the_dialog_sizing_matches_the_viewport() -> None:
    """The dialog sizing matches the viewport style.

The QSS ``max-height`` is the style content box: the enforced widget
    maximum is ``86vh`` plus the 1px top/bottom borders (probe)."""
    handle, _ = _open()
    screen = QApplication.primaryScreen()
    assert screen is not None
    geo = screen.availableGeometry()
    expected_width = min(880, int(geo.width() * 0.92))
    expected_max = int(geo.height() * 0.86)
    dlg = handle.shell.dialog
    assert dlg.width() == expected_width
    assert dlg.maximumHeight() == expected_max + 2
    assert 200 < dlg.height() <= dlg.maximumHeight()


# ---------------------------------------------------------------------------


def test_the_dialog_builds_hint_body_foot_and_the_native_title() -> None:
    """NATIVE TITLE BAR: the inactive head row is gone from the scaffold.

    Without ``head_extras`` the panel stacks hint → body → foot, ``head``/
    ``title_el`` are ``None`` and the window name rides ``windowTitle`` (the
    OS title bar shows it and owns the ×).
    """
    handle, _ = _open()
    dlg = handle.shell.dialog
    root = dlg.layout()
    assert root is not None
    assert root.count() == 3  # hint, body, foot - no head row any more
    assert handle.shell.head is None
    assert root.itemAt(0).widget() is handle.hint
    assert handle.shell.body is root.itemAt(1).widget()
    assert handle.shell.foot is root.itemAt(2).widget()
    assert dlg.windowTitle() == "Organize Pages"  
    assert dlg.objectName() == "sw-orgpg-modal"
    assert handle.shell.body.objectName() == "sw-orgpg-body"
    assert handle.shell.body.objectName() == "sw-orgpg-body"  # extra_no_drag="#sw-orgpg-body"


def test_the_hint_sits_above_the_body() -> None:
    """The hint keeps the slot it had between the (inactive) head and the body:
    with the native title bar the head row is gone, so the hint leads the
    scaffold at index 0 - never below the body."""
    handle, _ = _open()
    root = handle.shell.dialog.layout()
    assert root is not None
    assert root.itemAt(0).widget() is handle.hint
    assert root.itemAt(1).widget() is handle.shell.body
    assert isinstance(handle.hint, QLabel)
    assert handle.hint.text() == HINT
    assert handle.hint.wordWrap()  # a long sentence on a narrow dialog
    assert handle.hint.objectName() == "sw-orgpg-hint"  


def test_the_grid_is_the_bodys_only_child_with_role_list() -> None:
    handle, _ = _open()
    body_layout = handle.shell.body_layout
    assert body_layout.count() == 1  # the scrolling body holds only the scroller
    scroll = body_layout.itemAt(0).widget()
    assert isinstance(scroll, _BodyScroll)
    assert scroll.widget() is handle.grid
    assert handle.grid.property("role") == "list"  
    assert handle.grid.accessibleName() == "Document pages"
    assert handle.grid.objectName() == "sw-orgpg-grid"  
    assert handle.marker.parent() is handle.grid  # marker inside grid
    assert not handle.marker.isVisibleTo(handle.grid)  # the marker stays hidden


def test_the_body_scroll_sizes_to_its_inner_grid() -> None:
    """The body scroll sizes to its inner grid.

``QScrollArea::sizeHint`` is clamped to 36x24 (qscrollarea.cpp), which
    would collapse the dialog hug; the override delegates to the grid."""
    handle, _ = _open()
    scroll = handle.shell.body_layout.itemAt(0).widget()
    assert isinstance(scroll, _BodyScroll)
    assert scroll.sizeHint() == handle.grid.sizeHint()
    assert scroll.sizeHint().height() > 0


def test_clicking_done_closes_the_panel() -> None:
    closed: list[int] = []
    handle, _ = _open(on_close=lambda: closed.append(1))
    assert handle.done.text() == "Done"  
    assert handle.done.property("primary") is True  
    assert has_open_surface()
    handle.done.click()
    assert closed == [1]  # onClose chain ran
    assert not has_open_surface()
    assert not handle.shell.dialog.isVisible()


# ---------------------------------------------------------------------------


def test_the_grid_offsets_carry_the_expected_body_padding() -> None:
    """The grid offsets carry the body padding."""
    handle, _ = _open()
    dlg = handle.shell.dialog
    body = handle.shell.body
    group = handle.grid.group_widgets()[0]
    body_abs = body.mapTo(dlg, body.rect().topLeft())
    group_abs = group.mapTo(dlg, group.rect().topLeft())
    body_margins = body.layout().contentsMargins()
    assert group_abs - body_abs == QPoint(body_margins.left() + 14, body_margins.top() + 12)


def test_each_page_group_becomes_a_listitem_frame() -> None:
    handle, _ = _open()
    groups = handle.grid.group_widgets()
    assert len(groups) == 3
    assert [g.group_index for g in groups] == [0, 1, 2]  # the group data value
    for i, group in enumerate(groups):
        assert isinstance(group, _GroupFrame)
        assert group.property("group") == i
        assert group.property("role") == "listitem"  
        assert group.objectName() == "sw-orgpg-group"  
        assert group.property("linked") is not True  # single-page groups
        assert group.focusPolicy() == Qt.FocusPolicy.TabFocus  # tabIndex=0
        assert group.cursor().shape() == Qt.CursorShape.OpenHandCursor  # third fix (styling)
        assert handle.grid.units[i].block_ids  # units mirror the widgets


def test_the_aria_label_names_the_page_and_the_keys() -> None:
    handle, _ = _open()
    single = handle.grid.group_widgets()[0]
    assert single.accessibleName() == "Page 1. Use Ctrl plus arrow keys to move it."

    linked, _ = _open(doc_of(flood_doc()))
    group = linked.grid.group_widgets()[0]
    units = linked.grid.units
    assert len(units[0].page_indices) > 1  # flood: one group spanning pages
    assert group.accessibleName().endswith(". Use Ctrl plus arrow keys to move it.")
    assert group.accessibleName().startswith("Pages ")


def test_the_linked_class_and_badge_mark_multi_page_groups() -> None:
    handle, ed = _open(doc_of(flood_doc()))
    group = handle.grid.group_widgets()[0]
    assert len(handle.grid.group_widgets()) == 1  # no break → one unit
    assert len(handle.grid.units[0].page_indices) > 1
    assert group.property("linked") is True  
    badges = [b for b in group.findChildren(QLabel) if b.objectName() == "sw-orgpg-badge"]
    assert len(badges) == 1
    badge = badges[0]
    nums = [ed.tree.pages[pi].number for pi in handle.grid.units[0].page_indices]
    assert badge.text() == f"Pages {nums[0]}–{nums[-1]}"  
    assert badge.toolTip() == (  
        "These pages have no break between them, so they move together."
    )
    # anchored inside the card instead of ``bottom:-9px``.
    assert badge.geometry().x() == 8
    assert 0 <= badge.geometry().y() <= group.height() - badge.geometry().height()


def test_linked_badge_stays_in_the_top_strip_above_page_captions() -> None:
    tree = fake_tree(tuple(("flood",) for _ in range(16)))
    handle = show_organize_pages(
        OrganizePagesOptions(editor=_FakeEditor(doc_of(flood_doc()), tree))
    )
    try:
        group = handle.grid.group_widgets()[0]
        assert len(handle.grid.units[0].page_indices) == 16
        badge = next(
            label
            for label in group.findChildren(QLabel)
            if label.objectName() == "sw-orgpg-badge"
        )
        badge_rect = QRect(badge.geometry())
        top = group.layout().contentsMargins().top()
        assert badge_rect.top() >= 0
        assert badge_rect.bottom() < top
        captions = [
            label
            for label in group.findChildren(QLabel)
            if label.objectName() == "sw-orgpg-num"
        ]
        assert len(captions) == 16
        for caption in captions:
            rect = QRect(caption.mapTo(group, QPoint(0, 0)), caption.size())
            assert not badge_rect.intersects(rect)
    finally:
        handle.close()


def test_delete_is_offered_only_when_more_than_one_group() -> None:
    handle, _ = _open()
    for group in handle.grid.group_widgets():
        button = _del_button(group)
        assert button.toolTip() == "Delete this page"  # single-page group
        # ``top:-9px;right:-9px`` clamped inside the card.
        assert button.geometry() == QRect(group.width() - 20, 0, 20, 20)

    single, _ = _open(doc_of(flood_doc()))
    group = single.grid.group_widgets()[0]
    buttons = [b for b in group.findChildren(QPushButton) if b.text() == "×"]
    assert buttons == []  # ``groupCount > 1`` is false


def test_delete_stays_hidden_until_hover_or_group_focus() -> None:
    """Delete stays hidden until hover or group focus.

Qt has no ``:focus-within``; the group reveals its del while hovered or
    while it holds window focus (setFocus first - offscreen windows never
    activate, so the reveal reads ``window().focusWidget()``)."""
    handle, _ = _open()
    group = handle.grid.group_widgets()[0]
    button = _del_button(group)
    assert not button.isVisibleTo(group)  # starts hidden

    group.enterEvent(QEnterEvent(QPointF(3, 3), QPointF(3, 3), QPointF(3, 3)))
    assert button.isVisibleTo(group)  # ``:hover``

    group.leaveEvent(QEvent(QEvent.Type.Leave))
    assert not button.isVisibleTo(group)

    group.setFocus()
    group.focusInEvent(QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.TabFocusReason))
    assert button.isVisibleTo(group)  # ``:focus-within``
    handle.done.setFocus()  # focus moves on (blur)…
    group.focusOutEvent(QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.OtherFocusReason))
    assert not button.isVisibleTo(group)


def test_each_tile_carries_its_page_number_block_and_thumb() -> None:
    handle, ed = _open()
    assert len(ed.tree.pages) == 3
    for i, group in enumerate(handle.grid.group_widgets()):
        assert group.layout() is not None and group.layout().count() == 1  # one page
        tile = _tile_of(group)
        assert tile.property("page") == i  # the tile's page data value
        assert tile.property("block") == ed.tree.pages[i].blocks[0].block_id  
        thumb_item = tile.layout().itemAt(0) if tile.layout() is not None else None
        assert thumb_item is not None
        thumb = thumb_item.widget()
        assert isinstance(thumb, QFrame)
        page = ed.tree.pages[i]
        content_h = round(page.height_px * (THUMB_W / page.width_px))  
        assert thumb.size() == QSize(THUMB_W + 2, content_h + 2)  # border box
        num_item = tile.layout().itemAt(1) if tile.layout() is not None else None
        assert num_item is not None
        num = num_item.widget()
        assert isinstance(num, QLabel)
        assert num.text() == str(page.number)  
        assert num.objectName() == "sw-orgpg-num"  


def test_the_placeholder_thumb_stays_unpainted() -> None:
    """
    A group whose first block is stranded by a stale tree (no pageIndices)
    renders a ``ph`` thumb with an em dash and no paint layer.
    """
    doc = three_doc()
    stale = fake_tree((("beta",), ("gamma",)))  # alpha never placed → zero pages
    handle, ed = _open(doc, tree=stale)
    groups = handle.grid.group_widgets()
    assert len(groups) == 3
    assert handle.grid.units[0].page_indices == ()  # the merged/zero-page unit
    tile = _tile_of(groups[0])
    assert tile.property("page") == -1  # ``pages = [-1]`` (editor sets it up front)
    thumb_item = tile.layout().itemAt(0) if tile.layout() is not None else None
    assert thumb_item is not None
    thumb = thumb_item.widget()
    assert isinstance(thumb, QFrame)
    assert thumb.property("ph") is True  
    assert thumb.size() == QSize(THUMB_W + 2, round(THUMB_W * 1.294) + 2)  
    ph_item = thumb.layout().itemAt(0) if thumb.layout() is not None else None
    assert ph_item is not None and isinstance(ph_item.widget(), QLabel)
    assert ph_item.widget().text() == "—"  
    num_item = tile.layout().itemAt(1) if tile.layout() is not None else None
    assert num_item is not None and isinstance(num_item.widget(), QLabel)
    assert num_item.widget().text() == "—"  
    # Only the two PLACED pages get paint layers (the guard lives on ``pi >= 0``).
    assert len(handle.grid.thumb_views) == 2


def test_the_render_budget_paints_at_most_the_expected_allowance(monkeypatch) -> None:
    """``MAX_THUMBS`` is patched to 1 so the cap bites without a 151-page doc;
tiles past the cap still show their number and stay reorderable."""
    monkeypatch.setattr(op_mod, "MAX_THUMBS", 1)
    handle, _ = _open()
    groups = handle.grid.group_widgets()
    assert len(groups) == 3  # every group is still built
    assert len(handle.grid.thumb_views) == 1  # budget spent on the first tile only
    for i, group in enumerate(groups):
        tile = _tile_of(group)
        num_item = tile.layout().itemAt(1) if tile.layout() is not None else None
        assert num_item is not None and isinstance(num_item.widget(), QLabel)
        assert num_item.widget().text() == str(i + 1)  # numbers survive the cap


def test_the_thumb_zoom_is_the_surface_width_over_the_page_width() -> None:
    handle, ed = _open()
    views = handle.grid.thumb_views
    assert len(views) == len(ed.tree.pages) == 3  # one painter per page
    scale = THUMB_W / ed.tree.pages[0].width_px
    for view in views:
        # the surface width over the page width, like ``set_zoom(scale)``
        assert view.zoom == scale
        surface = view.surfaces[0]  # keyed by the single-page clone index
        assert not surface.image.isNull(), "thumbnail must be inked"


def test_an_empty_document_shows_the_expected_empty_label() -> None:
    handle, _ = _open(doc_of(), tree=EMPTY_TREE)
    assert handle.grid.group_widgets() == []
    item = handle.grid.layout().itemAt(0) if handle.grid.layout() is not None else None
    assert item is not None
    label = item.widget()
    assert isinstance(label, QLabel)
    assert label.text() == EMPTY
    assert label.objectName() == "sw-orgpg-empty"  
    assert label.alignment() == Qt.AlignmentFlag.AlignHCenter  # text-align:center
    assert label.wordWrap()


# ---------------------------------------------------------------------------


def test_ctrl_down_moves_the_unit_and_refocuses_it() -> None:
    handle, ed = _open()
    dlg = handle.shell.dialog
    first = handle.grid.group_widgets()[0]
    first.setFocus()
    assert dlg.focusWidget() is first  # guard reads window focus
    QTest.keyClick(first, Qt.Key.Key_Down, Qt.KeyboardModifier.ControlModifier)
    assert _ids(ed) == ("beta", "alpha", "gamma")  # slot i+2 → before gamma
    groups = handle.grid.group_widgets()
    assert len(groups) == 3
    focused = dlg.focusWidget()
    assert focused is groups[1]  # - alpha's NEW position holds focus
    assert focused is not None and focused.property("group") == 1
    assert handle.grid.units[0].block_ids == ("beta",)


def test_ctrl_up_is_a_no_op_at_the_first_slot() -> None:
    handle, ed = _open()
    groups = handle.grid.group_widgets()
    dispatched = ed.dispatched
    groups[0].setFocus()
    QTest.keyClick(groups[0], Qt.Key.Key_Up, Qt.KeyboardModifier.ControlModifier)
    assert ed.dispatched == dispatched  # guard: first unit cannot move up
    last = handle.grid.group_widgets()[2]
    last.setFocus()
    QTest.keyClick(last, Qt.Key.Key_Down, Qt.KeyboardModifier.ControlModifier)
    assert ed.dispatched == dispatched  # guard: last unit cannot move down
    assert _ids(ed) == ("alpha", "beta", "gamma")


def test_the_key_guard_requires_the_modifier_and_the_target() -> None:
    handle, ed = _open()
    groups = handle.grid.group_widgets()
    dispatched = ed.dispatched

    # (a) no Ctrl/Meta → ignored
    groups[0].setFocus()
    QTest.keyClick(groups[0], Qt.Key.Key_Down)
    assert ed.dispatched == dispatched

    # (b) modifier, but the key went to a focused DESCENDANT of the dialog
    #     (``e.target`` is the Done button, not the group) → ignored
    handle.done.setFocus()
    QTest.keyClick(groups[0], Qt.Key.Key_Down, Qt.KeyboardModifier.ControlModifier)
    assert ed.dispatched == dispatched
    assert _ids(ed) == ("alpha", "beta", "gamma")


    groups[0].setFocus()
    QTest.keyClick(groups[0], Qt.Key.Key_Down, Qt.KeyboardModifier.MetaModifier)
    assert ed.dispatched == dispatched + 1
    assert _ids(ed) == ("beta", "alpha", "gamma")


# ---------------------------------------------------------------------------


def test_a_small_pointer_move_never_starts_a_drag() -> None:
    handle, ed = _open()
    group = handle.grid.group_widgets()[0]
    start = QPoint(group.rect().center().x() - 20, group.rect().center().y())
    QTest.mousePress(group, Qt.MouseButton.LeftButton, pos=start)
    assert handle.grid.drag is not None
    assert not handle.grid.drag.started
    QTest.mouseMove(group, start + QPoint(DRAG_THRESHOLD - 2, 0))
    assert not handle.grid.drag.started  # 3px < 5px → still just a press
    assert not handle.marker.isVisibleTo(handle.grid)
    dispatched = ed.dispatched
    QTest.mouseRelease(group, Qt.MouseButton.LeftButton, pos=start + QPoint(3, 0))
    assert handle.grid.drag is None
    assert ed.dispatched == dispatched  # ``d.started`` is false → no move
    assert _ids(ed) == ("alpha", "beta", "gamma")


def test_crossing_the_threshold_shows_the_marker_and_dragging_class() -> None:
    handle, _ = _open()
    group = handle.grid.group_widgets()[0]
    start = QPoint(group.rect().center().x() - 20, group.rect().center().y())
    QTest.mousePress(group, Qt.MouseButton.LeftButton, pos=start)
    assert handle.grid.drag is not None and not handle.grid.drag.started
    moved = start + QPoint(DRAG_THRESHOLD + 3, 0)
    QTest.mouseMove(group, moved)
    state = handle.grid.drag
    assert state is not None and state.started  
    assert group.property("dragging") is True  # set while the group is dragged
    assert group.cursor().shape() == Qt.CursorShape.ClosedHandCursor  # closed hand while dragging
    assert handle.marker.isVisibleTo(handle.grid)  # ``display = "block"``
    assert handle.marker.geometry().width() == 3  # design ``width:3px``
    QTest.mouseRelease(group, Qt.MouseButton.LeftButton, pos=moved)
    assert group.property("dragging") is not True  # removed
    assert group.cursor().shape() == Qt.CursorShape.OpenHandCursor
    assert not handle.marker.isVisibleTo(handle.grid)  # ``display = "none"``


def test_the_marker_sits_at_the_slot_boundary() -> None:
    handle, _ = _open()
    els = handle.grid.group_widgets()
    handle.grid.show_marker(0)
    assert handle.marker.isVisibleTo(handle.grid)
    assert handle.marker.geometry() == QRect(els[0].x() - 8, els[0].y(), 3, els[0].height())
    assert handle.marker.geometry().x() >= 0  # inside the grid's clip box
    handle.grid.show_marker(1)
    assert handle.marker.geometry() == QRect(els[1].x() - 8, els[1].y(), 3, els[1].height())
    last = els[2]
    handle.grid.show_marker(len(els))  # the end slot
    assert handle.marker.geometry() == QRect(
        last.x() + last.width() + 5, last.y(), 3, last.height()
    )
    handle.marker.hide()


def test_the_slot_tie_break_puts_the_exact_center_on_the_right() -> None:
    """The slot tie break puts the exact center on the right."""
    handle, _ = _open()
    els = handle.grid.group_widgets()
    r0 = els[0].geometry()
    y = r0.y() + r0.height() / 2
    assert handle.grid._slot_at(r0.x() - 4, y) == 0  # left of g0 → before it
    assert handle.grid._slot_at(r0.x() + r0.width() / 2, y) == 1  # exact center → after
    r2 = els[2].geometry()
    beyond = r2.x() + r2.width() + 50
    assert handle.grid._slot_at(beyond, r2.y() + r2.height() / 2) == 3  # end slot


def test_release_reorders_the_document_to_the_pending_slot() -> None:
    """Release reorders the document to the pending slot."""
    handle, ed = _open()
    groups = handle.grid.group_widgets()
    g0, g1 = groups[0], groups[1]
    start = QPoint(g0.rect().center().x() - 20, g0.rect().center().y())
    QTest.mousePress(g0, Qt.MouseButton.LeftButton, pos=start)
    target = QPoint(g1.x() + g1.width() // 2, g1.y() + g1.height() // 2)
    local = g0.mapFrom(handle.grid, target)
    QTest.mouseMove(g0, local)
    assert handle.grid.drag is not None and handle.grid.drag.started
    assert handle.marker.isVisibleTo(handle.grid)
    QTest.mouseRelease(g0, Qt.MouseButton.LeftButton, pos=local)
    assert handle.grid.drag is None
    assert not handle.marker.isVisibleTo(handle.grid)
    assert _ids(ed) == ("beta", "alpha", "gamma")  # anchor = units[2] (gamma),
    assert [u.block_ids for u in handle.grid.units] == [
        ("beta",),
        ("alpha",),
        ("gamma",),
    ]


def test_a_release_in_place_keeps_the_document_order() -> None:
    """A release in place keeps the document order."""
    handle, ed = _open()
    group = handle.grid.group_widgets()[0]
    start = QPoint(group.rect().center().x() - 20, group.rect().center().y())
    QTest.mousePress(group, Qt.MouseButton.LeftButton, pos=start)
    moved = start + QPoint(DRAG_THRESHOLD + 15, 0)  # past the group's center → slot 1
    QTest.mouseMove(group, moved)
    dispatched = ed.dispatched
    QTest.mouseRelease(group, Qt.MouseButton.LeftButton, pos=moved)
    assert ed.dispatched == dispatched + 1  # fires the moveUnit
    assert _ids(ed) == ("alpha", "beta", "gamma")  # …in place
    assert handle.grid.drag is None


# ---------------------------------------------------------------------------


def test_double_click_reveals_the_tiles_block() -> None:
    handle, ed = _open()
    tile = _tile_of(handle.grid.group_widgets()[0])
    assert tile.property("block") == "alpha"  # the tile's block data value
    QTest.mouseDClick(tile, Qt.MouseButton.LeftButton, pos=tile.rect().center())
    assert ed.revealed == ["alpha"]  # ``editor.revealBlock``
    assert has_open_surface()  # - a non-blocking panel stays open


def test_a_double_click_during_a_drag_is_ignored() -> None:
    handle, ed = _open()
    group = handle.grid.group_widgets()[0]
    tile = _tile_of(group)
    handle.grid.begin_drag(group, QPointF(10, 10))  # a press is in flight…
    handle.grid.tile_dblclick(tile)  # …so the dblclick is swallowed
    assert ed.revealed == []
    handle.grid.end_drag()  # cleanup (never started: no move)
    assert handle.grid.drag is None
    handle.grid.tile_dblclick(tile)
    assert ed.revealed == ["alpha"]  # released, the reveal works


# ---------------------------------------------------------------------------


def test_deleting_a_group_drops_its_blocks_and_rebuilds() -> None:
    handle, ed = _open()
    assert len(handle.grid.group_widgets()) == 3
    _del_button(handle.grid.group_widgets()[0]).click()
    assert _ids(ed) == ("beta", "gamma")  # alpha's group is gone
    assert ed.dispatched == 1  # one command; repair found nothing to pin
    groups = handle.grid.group_widgets()
    assert len(groups) == 2
    assert [g.group_index for g in groups] == [0, 1]  # indices renumbered
    assert all(g.isVisible() for g in groups)  # rebuilt widgets are re-shown


def test_repair_pagination_repins_a_missing_break() -> None:
    """The stale tree never places ``alpha``, so its unit renders zero pages;
    the pin makes the next iteration
clean, so exactly ONE dispatch happens (well under the bound)."""
    doc = three_doc()
    stale = fake_tree((("beta",), ("gamma",)))  # alpha stranded → merged/zero-page
    handle, ed = _open(doc, tree=stale)
    assert handle.grid.units[0].page_indices == ()  # precondition: zero pages
    handle.grid.repair_pagination()
    assert ed.dispatched == 1  #: one pin, then ``merged`` is None
    assert len(ed.ops) == 1
    op = ed.ops[0]
    assert isinstance(op, SetParaStyleOp)
    assert op.block_id == "alpha"  # ``merged.blockIds[0]``
    assert op.patch == {"page_break_before": True}
    assert ed.doc.blocks[0].style.page_break_before  # the pin landed
    handle.grid.rebuild()
    assert handle.grid.units[0].page_indices == (0,)  # the unit renders a page now
    for group in handle.grid.group_widgets():  # no placeholder thumbs remain
        thumb_item = _tile_of(group).layout().itemAt(0)
        assert thumb_item is not None
        thumb = thumb_item.widget()
        assert thumb.property("ph") is not True


def test_repair_pagination_gives_up_when_the_document_does_not_change() -> None:
    """Repair pagination gives up when the document does not change."""
    doc = three_doc()
    stale = fake_tree((("beta",), ("gamma",)))
    handle, ed = _open(doc, tree=stale)
    ed.no_op = True
    handle.grid.repair_pagination()
    assert ed.dispatched == 1  # one attempt, then returns
    assert ed.doc is doc  # the editor document is still the same object as before
    assert ed.doc.blocks[0].style.page_break_before is not True
    assert handle.grid.units[0].page_indices == ()  # still unrepairable


def test_close_runs_on_close_and_destroys_the_paint_layers() -> None:
    torn: list[int] = []
    handle, _ = _open(on_close=lambda: torn.append(len(handle.grid.thumb_views)))
    assert len(handle.grid.thumb_views) == 3
    handle.close()  # ``return { close }``
    assert torn == [0]  # teardownThumbs ran BEFORE opts.onClose
    assert handle.grid.thumb_views == ()
    assert not has_open_surface()
    assert not handle.shell.dialog.isVisible()


def test_the_options_and_handle_satisfy_the_protocol() -> None:
    ed = _FakeEditor(three_doc())
    assert isinstance(ed, OrganizePagesEditor)  # runtime_checkable Protocol
    assert not isinstance(object(), OrganizePagesEditor)

    opts = OrganizePagesOptions(editor=ed)
    assert opts.font_registry is None and opts.theme is None  # optional
    assert opts.on_close is None  # optional
    with pytest.raises(FrozenInstanceError):  # frozen dataclass contract
        opts.editor = object()  # type: ignore[misc]

    handle, _ = _open()
    assert isinstance(handle, OrganizePagesHandle)
    assert callable(handle.close)  
    assert handle.hint is not None and handle.done is not None
    assert handle.marker.parent() is handle.grid


def test_rebuild_re_hugs_and_shows_the_fresh_groups() -> None:
    handle, ed = _open(five_doc())
    dlg = handle.shell.dialog
    assert len(handle.grid.group_widgets()) == 5
    assert dlg.layout() is not None
    before = dlg.height()
    assert before > 200

    _del_button(handle.grid.group_widgets()[0]).click()
    groups = handle.grid.group_widgets()
    assert len(groups) == 4  # 4 groups fit one row at this width → shorter panel
    assert all(g.isVisible() for g in groups)  # dynamically added widgets are shown
    assert dlg.height() < before  # the explicit re-hug
    assert _ids(ed) == ("a2", "a3", "a4", "a5")
