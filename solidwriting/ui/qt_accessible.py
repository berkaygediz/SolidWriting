# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Accessible mirror of the editor canvas."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast

from PySide6.QtCore import QObject, QPoint, QPointF, QRect
from PySide6.QtGui import (
    QAccessible,
    QAccessibleAttributesInterface,
    QAccessibleInterface,
    QAccessibleObject,
    QAccessibleTextInterface,
)
from PySide6.QtWidgets import QWidget
from unified_libs.unicode_text.utf16 import u16_len, u16_slice

from solidwriting.layout.geometry import caret_rect, hit_test
from solidwriting.layout.layout_tree import LayoutTree, Page, PlacedBlock
from solidwriting.model.document import Document
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.query import get_table_by_id
from solidwriting.model.stylesheet import style_by_id
from solidwriting.model.text import paragraphs_of, text_of_block

__all__ = [
    "AccessibleDocumentSource",
    "CanvasDocument",
    "enable_accessibility",
    "heading_level_of",
]

#: The view attribute :func:`enable_accessibility` writes (private, Qt-style).
_SOURCE_ATTR = "_accessible_source"

#: A caret-width ``characterRect`` in scene px (matches the painted bar).
_CARET_WIDTH_PX = 2.0

# PySide6's stubs model the C++ ``nullptr`` RETURNS of QAccessibleInterface as
# NON-optional pointers, so the type checker wants a value where Qt's contract
# is "no such child / no such interface" == nullptr. These two casts are that
# nullptr, stated once (Qt itself never reads them as anything else).
_ABSENT = cast("QAccessibleInterface", None)
_NO_TEXT = cast("QAccessibleTextInterface", None)
_NO_ATTRS = cast("QAccessibleAttributesInterface", None)


@dataclass(frozen=True, slots=True)
class AccessibleDocumentSource:
    """Everything the mirror reads from the live shell - callables, not values.

    The shell mutates its document/selection in place and swaps the layout tree
    wholesale on relayout (``EditorApp._seam_relayout``), so the mirror calls
    these on every query and caches nothing but the node tree it derived from a
    given tree object.
    """

    tree: Callable[[], LayoutTree]
    document: Callable[[], Document]
    selection: Callable[[], DocSelection | None]
    editable: Callable[[], bool]
    page_geometry: Callable[[int], tuple[float, float, float, float]]
    set_caret: Callable[[str, int], None] | None = None
    """``(block_id, utf16_offset)`` - the write half of ``setCursorPosition``.

    ``None`` (the default) makes the write a no-op, which Qt tolerates.
    """


# ---------------------------------------------------------------------------
# geometry helpers
# ---------------------------------------------------------------------------


def _viewport_of(view: QWidget) -> QWidget:
    """The widget that owns the pixels (a ``QAbstractScrollArea``'s viewport)."""
    getter = getattr(view, "viewport", None)
    if callable(getter):
        candidate = getter()
        if isinstance(candidate, QWidget):
            return candidate
    return view


def _page_origin(
    source: AccessibleDocumentSource, page_index: int
) -> tuple[float, float] | None:
    """Scene px of a page's top-left, or ``None`` when the layer has no box."""
    if page_index < 0:
        return None
    try:
        left, top, _width, _height = source.page_geometry(page_index)
    except (IndexError, KeyError, ValueError, RuntimeError):
        return None
    return (left, top)


def _to_global(
    view: QWidget,
    source: AccessibleDocumentSource,
    page_index: int,
    x: float,
    y: float,
    width: float,
    height: float,
) -> QRect:
    """Page-local layout px → the global rect ``rect()`` must return."""
    origin = _page_origin(source, page_index)
    if origin is None:
        return QRect()
    scene = QPointF(origin[0] + x, origin[1] + y)
    viewport = _viewport_of(view)
    mapper = getattr(view, "mapFromScene", None)
    if callable(mapper):
        local = mapper(scene)  # type: ignore[no-any-return]
    else:  # a plain widget: scene px and widget px are the same space
        local = QPoint(int(round(scene.x())), int(round(scene.y())))
    global_origin = viewport.mapToGlobal(QPoint(0, 0))
    return QRect(
        global_origin.x() + local.x(),
        global_origin.y() + local.y(),
        max(1, int(round(width))),
        max(1, int(round(height))),
    )


def _scene_at(view: QWidget, global_x: float, global_y: float) -> QPointF | None:
    """Global screen px → scene px (the inverse of :func:`_to_global`)."""
    viewport = _viewport_of(view)
    local = viewport.mapToGlobal(QPoint(0, 0))
    offset = QPoint(int(round(global_x)), int(round(global_y))) - local
    mapper = getattr(view, "mapToScene", None)
    if callable(mapper):
        point = mapper(offset)  # type: ignore[no-any-return]
        if isinstance(point, QPointF):
            return point
        return QPointF(point)
    return QPointF(offset.x(), offset.y())


def _page_local(
    source: AccessibleDocumentSource, scene: QPointF
) -> tuple[int, float, float] | None:
    """Scene px → ``(page_index, x, y)`` inside that page, or ``None``."""
    tree = source.tree()
    for index in range(len(tree.pages)):
        try:
            left, top, width, height = source.page_geometry(index)
        except (IndexError, KeyError, ValueError, RuntimeError):
            continue
        if left <= scene.x() < left + width and top <= scene.y() < top + height:
            return (index, scene.x() - left, scene.y() - top)
    return None


def _block_extent(block: PlacedBlock) -> tuple[float, float, float, float]:
    """``(x, y, w, h)`` of a placed block in PAGE coordinates.

    Tables are placed absolutely (``PlacedTableCell`` header), everything else
    is block-relative to its own top-left, which is ``block.x``/``block.y``.
    """
    if block.table is not None:
        table = block.table
        return (table.x, table.y, table.width, table.height)
    if block.image is not None:
        return (block.x, block.y, block.image.width, block.image.height)
    if block.equation is not None:
        box = block.equation.box
        return (block.x, block.y, box.width, box.ascent + box.descent)
    if block.custom is not None:
        return (block.x, block.y, block.custom.width, block.custom.height)
    if block.shape is not None:
        return (block.x, block.y, block.shape.width, block.shape.height)
    height = max((line.y + line.height for line in block.lines), default=0.0)
    width = max(
        (frag.x + frag.width for line in block.lines for frag in line.fragments),
        default=0.0,
    )
    return (block.x, block.y, width, height)


def _text_type(value: Any) -> QAccessible.Text | None:
    """Normalise the enum Qt hands to ``text()`` (ints pass through).

    ``None`` when the value is neither - callers compare with ``==``, so an
    unknown kind simply matches nothing and never raises (Qt swallows
    exceptions raised inside accessibility callbacks).
    """
    if isinstance(value, QAccessible.Text):
        return value
    try:
        return QAccessible.Text(value)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# heading levels
# ---------------------------------------------------------------------------

_HEADING_NUMBER_RE = re.compile(r"(?:^|\s)heading\s*([1-9])", re.IGNORECASE)
#: ``Title`` alone, with optional surrounding whitespace.
_TITLE_ONLY_RE = re.compile(r"\s*title\s*", re.IGNORECASE)
_HEADING_BARE_RE = re.compile(r"(?:^|\s)heading(?:\s|$)", re.IGNORECASE)


def _label_level(label: str | None) -> int | None:
    """``"Heading 3"`` → 3, ``"Title"`` → 0, a bare ``"Heading"`` → 1, anything
    :func:`heading_level_of` is the public entry point."""
    if not label:
        return None
    match = _HEADING_NUMBER_RE.search(label)
    if match:
        return int(match.group(1))
    if _TITLE_ONLY_RE.fullmatch(label):
        return 0
    if _HEADING_BARE_RE.search(label):
        return 1
    return None


def heading_level_of(doc: Document, style_id: str | None) -> int | None:
    """A paragraph's named style → its heading level.
    ``0`` is ``Title``, ``1..9`` are ``Heading n``, ``None`` means body. The id itself is tried
    first (``"Heading2"``/``"Title"`` read
    directly), then the styledesign's name/id while walking the ``basedOn``
    chain, guarded by a ``seen`` set so a cycle terminates at ``None``. This is
    what decides whether a paragraph reaches a screen reader as a heading and
    at which level."""
    if not style_id:
        return None
    sheet = doc.stylesheet
    level = _label_level(style_id)
    seen: set[str] = set()
    current = style_by_id(sheet, style_id) if sheet is not None else None
    while current is not None and level is None and current.id not in seen:
        seen.add(current.id)
        level = _label_level(current.name)
        if level is None:  # A 0 (Title) must NOT fall through
            level = _label_level(current.id)
        current = (
            style_by_id(sheet, current.based_on)
            if current.based_on and sheet is not None  # truthiness (``""`` ⇒ stop)
            else None
        )
    return level


# ---------------------------------------------------------------------------
# the text interface
# ---------------------------------------------------------------------------


class _BlockText(QAccessibleTextInterface):
    """UTF-16-indexed text/caret/selection for one paragraph node.

    Reads come from the live shell: text from ``text_of_block``, caret and
    selection from ``AccessibleDocumentSource.selection``. Writes only move the
    caret (``set_caret`` when the shell supplies one); range-selection writes
    are no-ops because the shell's selection controller owns them.
    """

    def __init__(self, node: BlockNode) -> None:
        super().__init__()
        self._node = node

    # --- helpers -------------------------------------------------------------

    @property
    def _block_id(self) -> str:
        return self._node.block_id

    def _full(self) -> str:
        return self._node.block_text()

    def _range(self, start: int, end: int) -> tuple[int, int]:
        """Normalise Qt's ``-1`` conventions to a clamped UTF-16 range."""
        length = u16_len(self._full())
        start = 0 if start < 0 else min(start, length)
        end = length if end < 0 else min(end, length)
        if start > end:
            start = end
        return (start, end)

    def _ordered_selection(self) -> tuple[DocPosition, DocPosition] | None:
        selection = self._node.source.selection()
        if selection is None or selection.is_collapsed:
            return None
        return (selection.anchor, selection.focus)

    # --- QAccessibleTextInterface -------------------------------------------

    def text(self, start: int, end: int) -> str:
        lo, hi = self._range(start, end)
        return u16_slice(self._full(), lo, hi)

    def characterCount(self) -> int:
        return u16_len(self._full())

    def cursorPosition(self) -> int:
        """0 when the caret is elsewhere (this interface is not the one focused).

        ``DocPosition.offset`` already is a UTF-16 offset, so the model
        value is returned untouched.
        """
        selection = self._node.source.selection()
        if selection is None or selection.focus.block_id != self._block_id:
            return 0
        return selection.focus.offset

    def setCursorPosition(self, position: int) -> None:
        """Move the real caret (UTF-16 offsets, clamped to the block)."""
        sink = self._node.source.set_caret
        if sink is None:
            return
        lo, hi = self._range(0, -1)
        sink(self._block_id, max(lo, min(position, hi)))

    def selectionCount(self) -> int:
        return 1 if self._selection_in_block() is not None else 0

    def selection(self, selection_index: int) -> tuple[int, int]:
        """The ordered selection clamped to this block.

        An empty tuple-shaped ``(0, 0)`` is reported for an unknown index or a
        selection that does not touch this block.
        """
        if selection_index != 0:
            return (0, 0)
        found = self._selection_in_block()
        return (0, 0) if found is None else found

    @property
    def selections(self) -> tuple[tuple[int, int], ...]:
        """The read half Qt's binding cannot reach - for hosts and tests."""
        found = self._selection_in_block()
        return () if found is None else (found,)

    def _selection_in_block(self) -> tuple[int, int] | None:
        pair = self._ordered_selection()
        if pair is None:
            return None
        anchor, focus = pair
        length = u16_len(self._full())
        touches = anchor.block_id == self._block_id or focus.block_id == self._block_id
        if not touches:
            return None
        start = anchor.offset if anchor.block_id == self._block_id else 0
        end = focus.offset if focus.block_id == self._block_id else length
        if start > end:
            start, end = end, start
        return (start, end)

    def setSelection(self, selection_index: int, start: int, end: int) -> None:
        """No-op - range selection belongs to the shell's selection controller."""

    def addSelection(self, start: int, end: int) -> None:
        """No-op - see :meth:`setSelection`."""

    def removeSelection(self, selection_index: int) -> None:
        """No-op - see :meth:`setSelection`."""

    def characterRect(self, offset: int) -> QRect:
        """The caret bar at ``offset`` as a GLOBAL rect.

        The caret is the only exact per-offset geometry the layout publishes
        (``solidwriting.layout.geometry.caret_rect`` measures nothing), so a "character
        rectangle" is the caret's own box - ``QRect()`` when the offset has no
        placement (a block the tree not carries).
        """
        start, end = self._range(0, -1)
        if offset < start or offset > end:
            return QRect()
        caret = caret_rect(
            self._node.source.tree(), DocPosition(block_id=self._block_id, offset=offset), None
        )
        if caret is None:
            return QRect()
        return _to_global(
            self._node.view,
            self._node.source,
            caret.page_index,
            caret.x,
            caret.y,
            _CARET_WIDTH_PX,
            caret.height,
        )

    def offsetAtPoint(self, point: Any, boundary_type: Any = None) -> int:
        """Global screen px → the UTF-16 offset of that point in THIS block.

        Qt hands the point in global coordinates (its own widgets
        ``mapFromGlobal`` first); ``-1`` means "not on this block". The
        boundary type (word/line/…) is accepted and ignored - every offset we
        report is a character boundary.
        """
        scene = _scene_at(self._node.view, point.x(), point.y())
        if scene is None:
            return -1
        located = _page_local(self._node.source, scene)
        if located is None:
            return -1
        page_index, x, y = located
        position = hit_test(self._node.source.tree(), page_index, x, y, None)
        if position is None or position.block_id != self._block_id:
            return -1
        return position.offset

    def scrollToSubstring(self, start: int, end: int) -> None:
        """No-op: the shell scrolls itself when the caret moves (``ensure_visible``)."""


# ---------------------------------------------------------------------------
# the attributes interface
# ---------------------------------------------------------------------------


class _BlockAttributes(QAccessibleAttributesInterface):
    """``QAccessible.Attribute.Level`` for one heading node.
    Qt has no ``level()`` method on ``QAccessibleInterface`` and PySide6 binds
    no text kind for it either, so the heading number rides the attributes
    (clamped to at least 1, so ``Title`` reads as level 1)."""

    def __init__(self, node: BlockNode) -> None:
        # The C++ base takes its owning ``QAccessibleInterface*``; PySide6's stub
        # models the abstract base as a no-arg ctor (and does not bind
        # ``interface()``), so the runtime call is right and the stub is not.
        super().__init__(node)  # type: ignore[call-arg]
        self._node = node

    def attributeKeys(self) -> list[Any]:  # noqa: N802 - Qt name
        """Only headings ask for attributes, so only ``Level`` is offered."""
        return [QAccessible.Attribute.Level]

    def attributeValue(self, key: Any) -> Any:  # noqa: N802 - Qt name
        """The heading level, or ``None`` for anything this node does not have."""
        if _attribute_is_level(key) and self._node.heading_level is not None:
            return max(1, self._node.heading_level)
        return None


def _attribute_is_level(key: Any) -> bool:
    """``key`` is ``Attribute.Level`` - the enum, or the raw int of the value."""
    level = QAccessible.Attribute.Level
    return key == level or key == level.value  # PySide6 enums do NOT == their int


def _index_of(items: tuple[str, ...], value: str) -> int:
    """First occurrence in ``items``, else ``-1``."""
    try:
        return items.index(value)
    except ValueError:
        return -1


# ---------------------------------------------------------------------------
# nodes
# ---------------------------------------------------------------------------


class MirrorNode(QAccessibleObject):
    """Base for every mirror node. The view is the one backing QObject."""

    #: Overridden per subclass/instance; ``NoRole`` means "not classified".
    role_value: QAccessible.Role = QAccessible.Role.NoRole

    def __init__(
        self,
        view: QWidget,
        source: AccessibleDocumentSource,
        parent_node: MirrorNode | None,
    ) -> None:
        super().__init__(view)
        self._view = view
        self._source = source
        self._parent_node = parent_node

    # --- plumbing other nodes need ------------------------------------------

    @property
    def view(self) -> QWidget:
        """The opted-in widget every node maps its geometry through."""
        return self._view

    @property
    def source(self) -> AccessibleDocumentSource:
        """The live shell accessors this subtree was built from."""
        return self._source

    def root(self) -> CanvasDocument:
        """The document root this node hangs under - walks ``_parent_node``.

        Every node knows its parent, so the walk is O(depth) and never
        touches ``QObject``'s own tree.
        """
        node: MirrorNode = self
        while node._parent_node is not None:
            node = node._parent_node
        return cast("CanvasDocument", node)

    # --- QAccessibleObject: the four required overrides ----------------------

    def text(self, text_type: Any) -> str:
        """Name by default; subclasses serve the kinds they have."""
        if _text_type(text_type) == QAccessible.Text.Name:
            return self._name()
        return ""

    def setText(self, text_type: Any, value: str) -> None:
        """Read-only: the document is not an editable-text role."""

    def rect(self) -> QRect:
        return QRect()

    def state(self) -> QAccessible.State:
        state = QAccessible.State()
        state.invisible = not self._view.isVisible()
        return state

    # --- tree -----------------------------------------------------------------

    def role(self) -> QAccessible.Role:
        return self.role_value

    def parent(self) -> QAccessibleInterface:
        """Our tree, not ``QObject``'s; ``_ABSENT`` is Qt's nullptr."""
        return _ABSENT if self._parent_node is None else self._parent_node

    def _name(self) -> str:
        return ""


class PageNode(MirrorNode):
    """One laid-out page - ``Role.Pane`` (Qt has no ``Page`` role).

    Its children are the page's BODY blocks; header/footer bands stay out
    because the geometry index does not put a caret in them either.
    """

    role_value = QAccessible.Role.Pane

    def __init__(
        self,
        view: QWidget,
        source: AccessibleDocumentSource,
        parent_node: MirrorNode,
        page: Page,
    ) -> None:
        super().__init__(view, source, parent_node)
        self._page = page
        self._blocks: tuple[BlockNode, ...] | None = None

    def _name(self) -> str:
        return f"Page {self._page.number}"

    def _children(self) -> tuple[BlockNode, ...]:
        # ``Page`` is frozen: built once, valid for as long as this node lives.
        if self._blocks is None:
            self._blocks = tuple(
                BlockNode(self._view, self._source, self, block, self._page.index)
                for block in self._page.blocks
            )
        return self._blocks

    def childCount(self) -> int:
        return len(self._children())

    def child(self, index: int) -> QAccessibleInterface:
        children = self._children()
        if 0 <= index < len(children):
            return children[index]
        return _ABSENT

    def indexOfChild(self, child: QAccessibleInterface) -> int:
        for index, node in enumerate(self._children()):
            if node is child:
                return index
        return -1

    def rect(self) -> QRect:
        return _to_global(
            self._view, self._source, self._page.index, 0.0, 0.0,
            self._page.width_px, self._page.height_px,
        )

    def find_block(self, block_id: str) -> MirrorNode | None:
        """Depth-first lookup of a block id (cells included)."""
        for node in self._children():
            found = node.find_block(block_id)
            if found is not None:
                return found
        return None

    def focusChild(self) -> QAccessibleInterface:
        """The paragraph holding the caret, when it lives on this page."""
        found = self._caret_block()
        return _ABSENT if found is None else found

    def _caret_block(self) -> MirrorNode | None:
        selection = self._source.selection()
        if selection is None:
            return None
        return self.find_block(selection.focus.block_id)


class BlockNode(MirrorNode):
    """One placed block: paragraph text, a table, or a graphic object.

    The role follows the block's kind (``PlacedBlock`` carries which payload it
    has); only paragraphs get a :class:`_BlockText`.
    """

    def __init__(
        self,
        view: QWidget,
        source: AccessibleDocumentSource,
        parent_node: MirrorNode,
        block: PlacedBlock,
        page_index: int,
    ) -> None:
        super().__init__(view, source, parent_node)
        self._block = block
        self._page_index = page_index
        self._text_iface: _BlockText | None = None
        self._attrs: _BlockAttributes | None = None
        self._cells: tuple[BlockNode, ...] | None = None
        if block.table is not None:
            self.role_value = QAccessible.Role.Table
        elif block.equation is not None:
            self.role_value = QAccessible.Role.Equation
        elif block.lines or block.shape is not None or block.custom is not None:
            self.role_value = (
                QAccessible.Role.Paragraph if block.lines else QAccessible.Role.Graphic
            )
        else:
            self.role_value = QAccessible.Role.Graphic

    @property
    def block_id(self) -> str:
        """The model block this node speaks for."""
        return self._block.block_id

    @property
    def page_index(self) -> int:
        """Which page this placed chunk sits on."""
        return self._page_index

    @property
    def heading_level(self) -> int | None:
        """Heading level of the named style - ``None`` for a body style.
        Only a paragraph can be a heading, so every other payload answers
        per node in ``describe`` with ``headingLevelOf``; the
        resolution is wired identically here, level ``0`` (``Title``) included -
        it must NOT be mistaken for "no level"."""
        if self.role_value != QAccessible.Role.Paragraph:
            return None
        return heading_level_of(self._source.document(), self.root().named_style_of(self.block_id))

    def role(self) -> QAccessible.Role:
        """``Role.Heading`` when the named style resolves to a level.
        ``role_value`` stays the BASE kind: text/state/children still treat a
        ``<div>`` that behaves like a paragraph and only adds ``role="heading"``
        + ``aria-level``."""
        if self.heading_level is not None:
            return QAccessible.Role.Heading
        return self.role_value

    def block_text(self) -> str:
        """The whole paragraph's text (UTF-16 unit for unit).

        A paragraph split across pages reports the SAME text from both chunks -
        the model has one paragraph, and the paint/hit-test layers treat the
        chunks as windows onto it.
        """
        try:
            return text_of_block(self._source.document(), self.block_id)
        except (KeyError, ValueError, IndexError):
            return ""  # a block the tree lost between two queries

    def _name(self) -> str:
        if self.role_value == QAccessible.Role.Paragraph:
            return self.block_text()
        if self._block.image is not None:
            return "Image"
        if self._block.equation is not None:
            return "Equation"
        if self._block.table is not None:
            return "Table"
        if self._block.shape is not None:
            return "Drawing"
        if self._block.custom is not None:
            return self._block.custom.custom_type
        return ""

    def text(self, text_type: Any) -> str:
        kind = _text_type(text_type)
        # A paragraph's text is both what it IS called and what it HOLDS.
        if kind == QAccessible.Text.Name:
            return self._name()
        if kind == QAccessible.Text.Value:
            if self.role_value == QAccessible.Role.Paragraph:
                return self.block_text()
            return self._name()
        if kind == QAccessible.Text.Description and self._block.table is not None:
            return self._table_description()
        return ""

    def _table_description(self) -> str:
        """``w:tblDescription`` - the table's own accessibility metadata."""
        try:
            table = get_table_by_id(self._source.document(), self.block_id)
        except (KeyError, ValueError, IndexError):
            return ""
        return (table.description if table is not None else "") or ""

    def rect(self) -> QRect:
        x, y, width, height = _block_extent(self._block)
        return _to_global(self._view, self._source, self._page_index, x, y, width, height)

    def state(self) -> QAccessible.State:
        state = QAccessible.State()
        state.invisible = not self._view.isVisible()
        state.selectable = True
        state.selectableText = self.role_value == QAccessible.Role.Paragraph
        state.editable = (
            state.selectableText and self._source.editable() and self.block_text() != ""
        )
        state.readOnly = not self._source.editable()
        # document focus lives where the caret lives.
        state.focusable = self.role_value == QAccessible.Role.Paragraph
        state.focused = state.focusable and self._owns_caret()
        state.selected = self._selected_by_selection()
        return state

    def _selected_by_selection(self) -> bool:
        """Is this node inside the non-collapsed selection's document range?
        The mirror-side of ``aria-selected``: both selection ends must resolve
        in document order, the selection must not be collapsed, and THIS node's
        first position must sit between them (inclusive). A node the ordered
        attribute on ids the mirror built."""
        selection = self._source.selection()
        if selection is None or selection.is_collapsed:
            return False
        ordered = self.root().ordered_ids()
        anchor_index = _index_of(ordered, selection.anchor.block_id)
        focus_index = _index_of(ordered, selection.focus.block_id)
        if anchor_index < 0 or focus_index < 0:
            return False
        low, high = sorted((anchor_index, focus_index))
        own = _index_of(ordered, self.block_id)
        return low <= own <= high if own >= 0 else False

    def _owns_caret(self) -> bool:
        selection = self._source.selection()
        return selection is not None and selection.focus.block_id == self.block_id

    # --- children (tables expose their cell paragraphs) -----------------------

    def _children(self) -> tuple[BlockNode, ...]:
        table = self._block.table
        if table is None:
            return ()
        if self._cells is None:
            self._cells = tuple(
                BlockNode(self._view, self._source, self, cell_block, self._page_index)
                for row in table.rows
                for cell in row.cells
                for cell_block in cell.blocks
            )
        return self._cells

    def childCount(self) -> int:
        return len(self._children())

    def child(self, index: int) -> QAccessibleInterface:
        children = self._children()
        if 0 <= index < len(children):
            return children[index]
        return _ABSENT

    def indexOfChild(self, child: QAccessibleInterface) -> int:
        for index, node in enumerate(self._children()):
            if node is child:
                return index
        return -1

    def find_block(self, block_id: str) -> MirrorNode | None:
        if self._block.block_id == block_id:
            return self
        for node in self._children():
            if node.block_id == block_id:
                return node
        return None

    def focusChild(self) -> QAccessibleInterface:
        """The paragraph holding the caret (a cell paragraph when in a table)."""
        selection = self._source.selection()
        if selection is None:
            return _ABSENT
        found = self.find_block(selection.focus.block_id)
        return _ABSENT if found is None else found

    # --- text + attributes -----------------------------------------------------

    def textInterface(self) -> QAccessibleTextInterface:
        """Only paragraphs expose editable/selectable TEXT; the rest is read-only."""
        if self.role_value != QAccessible.Role.Paragraph:
            return _NO_TEXT
        if self._text_iface is None:
            self._text_iface = _BlockText(self)
        return self._text_iface

    def attributesInterface(self) -> QAccessibleAttributesInterface:  # noqa: N802
        """``QAccessible.Attribute.Level`` for a heading, nullptr otherwise.

        Qt reads the level through this interface (there is no ``level()`` on
        ``QAccessibleInterface``); a non-heading hands back the module's
        nullptr cast, exactly like ``textInterface`` does.
        """
        if self.heading_level is None:
            return _NO_ATTRS
        if self._attrs is None:
            self._attrs = _BlockAttributes(self)
        return self._attrs


class CanvasDocument(MirrorNode):
    """The root interface handed to :func:`enable_accessibility` for a view.

    Role ``Document``; children are the laid-out pages, rebuilt lazily whenever
    the shell's layout tree object changes identity (``_seam_relayout`` swaps
    ``EditorApp.tree`` wholesale on every mutation).
    """

    role_value = QAccessible.Role.Document

    def __init__(self, view: QWidget, source: AccessibleDocumentSource) -> None:
        super().__init__(view, source, None)
        self._pages: tuple[PageNode, ...] = ()
        self._tree_id: int | None = None
        self._ordered: tuple[str, ...] | None = None
        self._named_styles: dict[str, str | None] | None = None

    def _name(self) -> str:
        name = self._view.accessibleName()
        return name if name else "Document"

    # --- the tree -------------------------------------------------------------

    def _refresh(self) -> LayoutTree:
        """Detect a tree swap (``_seam_relayout`` mints a new ``LayoutTree``).

        A swap invalidates EVERYTHING derived from the previous tree: the page
        nodes, the memoized document order and the named-style map. That
        map keys off the tree too because every model mutation relayouts
        (``solidwriting.editor.runtime.after_mutation`` calls
        ``seams.relayout``), so a new tree object accompanies every document change.
        """
        tree = self._source.tree()
        identity = id(tree)
        if self._tree_id != identity:
            # A new LayoutTree object means every page/block node is stale; the old
            # ones die with their Python references (there is no QObject to reap).
            self._tree_id = identity
            self._ordered = None
            self._named_styles = None
            self._pages = tuple(
                PageNode(self._view, self._source, self, page) for page in tree.pages
            )
        return tree

    def _children(self) -> tuple[PageNode, ...]:
        self._refresh()
        return self._pages

    def ordered_ids(self) -> tuple[str, ...]:
        """Pages in order, then each page's blocks; a table contributes its CELL
        paragraphs, and shapes/custom blocks are skipped.
        A paragraph split across pages appears twice in the layout; only the
        for ``aria-selected``."""
        tree = self._refresh()
        if self._ordered is not None:
            return self._ordered
        ordered: list[str] = []
        seen: set[str] = set()
        for page in tree.pages:
            for block in page.blocks:
                if block.shape is not None or block.custom is not None:
                    continue
                table = block.table
                cell_blocks = (
                    tuple(
                        cell_block
                        for row in table.rows
                        for cell in row.cells
                        for cell_block in cell.blocks
                    )
                    if table is not None
                    else (block,)
                )
                for placed in cell_blocks:
                    if placed.block_id in seen:
                        continue
                    seen.add(placed.block_id)
                    ordered.append(placed.block_id)
        self._ordered = tuple(ordered)
        return self._ordered

    def named_style_of(self, block_id: str) -> str | None:
        """Named style of a paragraph block, or ``None`` (no such paragraph).

        ``Paragraph.style.named_style`` is read RAW on purpose: the absent
        style (``None``) and an empty-but-present one (``""``) must stay
        distinguishable for :func:`heading_level_of`, and a defaulting helper
        would collapse them. Memoized per tree - see :meth:`_refresh`.
        """
        self._refresh()
        if self._named_styles is None:
            self._named_styles = {
                paragraph.id: paragraph.style.named_style
                for paragraph in paragraphs_of(self._source.document())
            }
        return self._named_styles.get(block_id)

    def childCount(self) -> int:
        return len(self._children())

    def child(self, index: int) -> QAccessibleInterface:
        children = self._children()
        if 0 <= index < len(children):
            return children[index]
        return _ABSENT

    def indexOfChild(self, child: QAccessibleInterface) -> int:
        for index, node in enumerate(self._children()):
            if node is child:
                return index
        return -1

    def focusChild(self) -> QAccessibleInterface:
        """The paragraph holding the caret."""
        selection = self._source.selection()
        if selection is None:
            return _ABSENT
        for page in self._children():
            found = page.find_block(selection.focus.block_id)
            if found is not None:
                return found
        return _ABSENT

    # --- presentation ---------------------------------------------------------

    def text(self, text_type: Any) -> str:
        kind = _text_type(text_type)
        if kind == QAccessible.Text.Name:
            return self._name()
        if kind == QAccessible.Text.Description:
            return self._view.accessibleDescription()
        return ""

    def rect(self) -> QRect:
        viewport = _viewport_of(self._view)
        top_left = viewport.mapToGlobal(QPoint(0, 0))
        return QRect(top_left, viewport.size())

    def state(self) -> QAccessible.State:
        state = QAccessible.State()
        visible = self._view.isVisible()
        state.invisible = not visible
        state.focusable = True
        # the ROOT mirrors real Qt focus - the canvas is one widget.
        state.focused = bool(self._view.hasFocus())
        state.editable = self._source.editable()
        state.readOnly = not self._source.editable()
        return state


# ---------------------------------------------------------------------------
# factory + opt-in
# ---------------------------------------------------------------------------

_FACTORY_INSTALLED = False


def _factory(key: str, obj: QObject) -> QAccessibleInterface | None:
    """Qt's ``InterfaceFactory``: answer ONLY for opted-in widgets.

    Qt consults factories most-recent-first and falls back to its default
    interface when one returns ``None``, so every other widget keeps exactly
    the accessibility it had before this module was imported.
    """
    if not isinstance(obj, QWidget):
        return None
    source = getattr(obj, _SOURCE_ATTR, None)
    if isinstance(source, AccessibleDocumentSource):
        return CanvasDocument(obj, source)
    return None


def enable_accessibility(view: QWidget, source: AccessibleDocumentSource) -> None:
    """Opt ``view`` into the mirror: stash ``source`` and install the factory.

    Idempotent - calling it twice only refreshes the source (the factory is
    installed once per process). The opt-in must happen before anything queries
    the view's interface: Qt caches one interface per ``QObject`` for the
    object's lifetime, and a default interface cached first can never be
    replaced by this one.
    """
    global _FACTORY_INSTALLED
    setattr(view, _SOURCE_ATTR, source)
    if not _FACTORY_INSTALLED:
        QAccessible.installFactory(_factory)
        _FACTORY_INSTALLED = True
