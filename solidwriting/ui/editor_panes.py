# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Pane bodies for the editor shell: outline, review and inspector."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from functools import partial
from typing import TYPE_CHECKING, Any, Final, Literal

import shiboken6
from PySide6.QtCore import (
    QAbstractListModel,
    QModelIndex,
    QPersistentModelIndex,
    QPoint,
    QRect,
    QSize,
    QStringListModel,
    Qt,
    QTimer,
)
from PySide6.QtGui import QColor, QFont, QKeyEvent, QMouseEvent, QPainter, QPalette
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.editor.commands import (
    TablePropsPatch,
    add_bookmark_cmd,
    apply_char_style,
    apply_named_style,
    apply_page_setup,
    clear_char_formatting,
    has_direct_formatting_at,
    page_setup_at,
    remove_bookmark_cmd,
    rename_bookmark_cmd,
    rename_named_style,
    set_cell_text_direction_cmd,
    set_cell_v_align_cmd,
    set_para_props,
    set_row_height_at_selection_cmd,
    set_row_props_cmd,
    set_table_align_at_selection_cmd,
    set_table_preferred_width_at_selection_cmd,
    set_table_props_at_selection_cmd,
    style_instance_ranges,
    update_style_to_selection,
)
from solidwriting.layout.clones import ToolbarFontsConfig, toolbar_fonts
from solidwriting.layout.geometry import caret_rect_for_block
from solidwriting.model.change import UserInfo, color_for_id
from solidwriting.model.defaults import make_default_char_style
from solidwriting.model.document import (
    Block,
    CharStyle,
    ColumnsSpec,
    Document,
    PageMargins,
    Paragraph,
    RowHeight,
    Run,
    ShapeBlock,
    TableBlock,
    TableCell,
    TablePreferredWidth,
)
from solidwriting.model.ops import SectionGeometry
from solidwriting.model.position import DocPosition
from solidwriting.model.query import get_block_by_id, get_bookmark
from solidwriting.model.review_model import Comment, CommentThread, Fragment, ReviewLayer
from solidwriting.model.review_resolve import (
    accept_all_suggestions,
    accept_suggestion,
    reject_all_suggestions,
    reject_suggestion,
)
from solidwriting.model.stylesheet import (
    Stylesheet,
    default_stylesheet,
    style_by_id,
    style_type,
)
from solidwriting.model.text import (
    block_index_of,
    container_list_of,
    iter_paragraphs,
    locate_paragraph,
)
from solidwriting.model.units import PX_PER_INCH, pt_to_px, px_to_pt
from solidwriting.ui.context_menu import (
    MenuEntry,
    MenuItem,
    show_context_menu,
)
from solidwriting.ui.current_format import CurrentFormat
from solidwriting.ui.decorations import RangeDecoration
from solidwriting.ui.i18n import tl
from solidwriting.ui.icons import ICONS
from solidwriting.ui.input_dialog import InputDialogOptions, show_input_dialog
from solidwriting.ui.native_theme import (
    ThemeName,
    clear_rest_face,
    contrast_ratio,
    install_hover_deep,
    palette_with,
    pin_text_ink_deep,
    set_rest_face,
)
from solidwriting.ui.organize_pages import OrganizePagesOptions, show_organize_pages
from solidwriting.ui.preference_store import preference_store
from solidwriting.ui.ribbon_widgets import set_control_icon
from solidwriting.ui.toggle_switch import checkbox_indicator_qss
from solidwriting.ui.ui_tokens import FONT_CAPTION, RADIUS_SM, tokens_for

if TYPE_CHECKING:  # pragma: no cover - typing only, never imported at runtime
    from solidwriting.ui.main_window import EditorApp

__all__ = [
    "NAV_LABELS",
    "OVERRIDE_KEY",
    "PL_MARGINS",
    "PL_MIRROR_MARGIN_PRESET",
    "PL_SIZES",
    "InspectorPane",
    "NavigatorPane",
    "OutlineEntry",
    "OutlineRow",
    "ReviewPane",
    "author_name",
    "bookmark_name_error",
    "build_inspector_pane",
    "build_navigator",
    "build_review_pane",
    "collect_entries",
    "heading_level",
    "has_children",
    "initials",
    "is_expanded",
    "label_level",
    "load_overrides",
    "object_rows",
    "outline_signature",
    "page_rows",
    "page_size_name",
    "page_summary",
    "paragraph_summary",
    "persist_overrides",
    "scope_of",
    "section_range",
    "after_anchor",
    "segment_comment_body",
    "text_summary",
    "tightest_section",
    "time_ago",
    "visible_rows",
]


# ===========================================================================
# 1. Outline / Navigator - pure helpers
# ===========================================================================

NAV_LABELS: Final[dict[str, str]] = {
    "headings": "Headings",
    "pages": "Pages",
    "objects": "Objects",
    "styles": "Styles",
    "marks": "Marks",
}

_HEADING_NUM_RE: Final = re.compile(r"(?:^|\s)heading\s*([1-9])", re.I)
_TITLE_RE: Final = re.compile(r"^\s*title\s*$", re.I)
_HEADING_BARE_RE: Final = re.compile(r"(?:^|\s)heading(?:\s|$)", re.I)
_BOOKMARK_SPACE_RE: Final = re.compile(r"\s")
_BOOKMARK_NAME_RE: Final = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


@dataclass(frozen=True, slots=True, kw_only=True)
class OutlineEntry:
    """
    ``index`` is the block's position in ``doc.blocks`` (a count → ``int``);
    ``level`` is the outline level 0..9 (a count → ``int``).
    """

    id: str
    index: int
    level: int
    text: str


def label_level(label: str | None) -> int | None:
    """``Heading 3`` → 3, ``Title`` → 0, a bare ``Heading`` → 1, anything else
    → ``None``."""
    if not label:
        return None
    match = _HEADING_NUM_RE.search(label)
    if match:
        return int(match.group(1))
    if _TITLE_RE.search(label):
        return 0
    if _HEADING_BARE_RE.search(label):
        return 1
    return None


def heading_level(style_id: str | None, sheet: Stylesheet | None = None) -> int | None:
    """
    Resolve the heading level through the stylesheet's ``based_on`` chain.
    Real .docx files name the style "Heading 1" but may keep an opaque
    ``style_id``; a ``seen`` guard prevents cycles. ``style_id`` itself is
    tried first (built-ins like ``Heading1``/``Title`` match directly).
    """
    if not style_id:
        return None
    sheet = sheet if sheet is not None else default_stylesheet()
    level = label_level(style_id)
    seen: set[str] = set()
    current = style_by_id(sheet, style_id)
    while current is not None and level is None and current.id not in seen:
        seen.add(current.id)
        level = label_level(current.name)
        if level is None:  # A 0 (Title) must NOT fall through to the id
            level = label_level(current.id)
        current = style_by_id(sheet, current.based_on) if current.based_on else None
    return level


def collect_entries(doc: Document, sheet: Stylesheet | None = None) -> list[OutlineEntry]:
    """
    Paragraph blocks whose named style resolves to an outline level AND whose
    text (runs joined, then trimmed) is non-empty; ``index`` is the block's
    index in ``doc.blocks``.

    The design is immutable, so per-call ``named_style`` -> level memoising
    turns the 18k+ ``heading_level`` walks of a large document into one walk
    per distinct style (~200 calls instead of 18573 - 1.0s -> ~0.1s).
    """
    sheet = sheet if sheet is not None else (doc.stylesheet or default_stylesheet())
    memo: dict[str, int | None] = {}
    out: list[OutlineEntry] = []
    for index, block in enumerate(doc.blocks):
        if block.kind != "paragraph":
            continue
        style_id = block.style.named_style
        if style_id is None:
            continue
        if style_id in memo:
            level = memo[style_id]
        else:
            level = heading_level(style_id, sheet)
            memo[style_id] = level
        if level is None:
            continue
        text = "".join(run.text for run in block.runs).strip()
        if text == "":
            continue  # skip empty heading-styled paragraphs (structural artifacts)
        out.append(OutlineEntry(id=block.id, index=index, level=level, text=text))
    return out


def outline_signature(
    entries: Sequence[OutlineEntry],
    collapsed: Sequence[str],
    filter_text: str,
) -> str:
    """``join("\\n")`` of ``id|level|text``, then ``"\\u0001"`` + the sorted
    collapsed ids joined by ``,``, then ``"\\u0001"`` + the lower-cased
    trimmed filter. Re-rendering is gated on this changing so typing doesn't
    reset the pane's scroll."""
    head = "\n".join(f"{e.id}|{e.level}|{e.text}" for e in entries)
    return f"{head}\x01{','.join(sorted(collapsed))}\x01{filter_text.strip().lower()}"


def has_children(entries: Sequence[OutlineEntry], i: int) -> bool:
    return i + 1 < len(entries) and entries[i + 1].level > entries[i].level


@dataclass(frozen=True, slots=True, kw_only=True)
class OutlineRow:
    """One rendered outline row.
    ``padding_left_px`` is the ``6 + level * 12`` indent; ``level_class``
    is the ``lvl-{min(level, 3)}`` token; ``chevron`` is the glyph or ``None`` for a leaf."""

    id: str
    index: int
    level: int
    text: str
    padding_left_px: float
    level_class: str
    has_children: bool
    collapsed: bool
    chevron: str | None


_VIRTUAL_HEADINGS_THRESHOLD = 256
_INVALID_MODEL_INDEX = QModelIndex()


class _VirtualHeadingsModel(QAbstractListModel):
    """Keep outline data in the model, not thousands of child widgets."""

    def __init__(self, app: EditorApp, parent: QWidget) -> None:
        super().__init__(parent)
        self.app = app
        self.rows: list[OutlineRow] = []
        self.active_id: str | None = None
        self._tree: object | None = None
        self._pages: dict[str, int | None] = {}

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = _INVALID_MODEL_INDEX) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def data(
        self, index: QModelIndex | QPersistentModelIndex, role: int = Qt.ItemDataRole.DisplayRole
    ) -> Any:
        if not index.isValid() or not 0 <= index.row() < len(self.rows):
            return None
        row = self.rows[index.row()]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return row.text
        if role == Qt.ItemDataRole.AccessibleTextRole:
            state = "" if row.chevron is None else (
                ", collapsed" if row.collapsed else ", expanded"
            )
            return f"{row.text}, level {row.level}{state}"
        if role == Qt.ItemDataRole.FontRole and row.id == self.active_id:
            font = QFont()
            font.setBold(True)
            return font
        return None

    def page(self, row: OutlineRow) -> int | None:
        if self._tree is not self.app.tree:
            self._tree = self.app.tree
            self._pages.clear()
        if row.id not in self._pages:
            self._pages[row.id] = self.app.block_page(row.id)
        return self._pages[row.id]

    def set_rows(self, rows: list[OutlineRow]) -> None:
        self.beginResetModel()
        self.rows = rows
        self._pages.clear()
        self.endResetModel()

    def set_active(self, block_id: str | None) -> None:
        old = self.active_id
        self.active_id = block_id
        for i, row in enumerate(self.rows):
            if row.id in (old, block_id):
                index = self.index(i, 0)
                self.dataChanged.emit(index, index, [Qt.ItemDataRole.FontRole])


class _VirtualHeadingDelegate(QStyledItemDelegate):
    def sizeHint(
        self, option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> QSize:
        size = super().sizeHint(option, index)
        return QSize(size.width(), size.height() + 12)

    def paint(
        self, painter: QPainter, option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        model = index.model()
        if not isinstance(model, _VirtualHeadingsModel):
            return super().paint(painter, option, index)
        row = model.rows[index.row()]
        adjusted = QStyleOptionViewItem(option)
        self.initStyleOption(adjusted, index)
        page = model.page(row)
        adjusted.rect.adjust(int(row.padding_left_px), 0, -30, 0)
        adjusted.text = f"{row.chevron or '  '}  {row.text}"
        style = adjusted.widget.style() if adjusted.widget is not None else None
        if style is not None:
            style.drawControl(
                QStyle.ControlElement.CE_ItemViewItem, adjusted, painter, adjusted.widget
            )
            if page is not None:
                painter.save()
                painter.setPen(option.palette.color(QPalette.ColorRole.Text))
                page_rect = QRect(option.rect)
                page_rect.setLeft(page_rect.right() - 30)
                page_rect.adjust(0, 0, -6, 0)
                painter.drawText(
                    page_rect,
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    str(page),
                )
                painter.restore()


class _PaddedItemDelegate(QStyledItemDelegate):
    """QStyledItemDelegate with 6 px of vertical padding and 8 px of horizontal padding."""

    def sizeHint(
        self, option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> QSize:
        size = super().sizeHint(option, index)
        return QSize(size.width(), size.height() + 12)

    def paint(
        self, painter: QPainter, option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        adjusted = QStyleOptionViewItem(option)
        adjusted.rect.adjust(8, 0, -8, 0)
        super().paint(painter, adjusted, index)


class _VirtualHeadingsView(QListView):
    def __init__(self, pane: NavigatorPane, parent: QWidget) -> None:
        super().__init__(parent)
        self._pane = pane

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        index = self.indexAt(event.position().toPoint())
        model = self.model()
        if event.button() == Qt.MouseButton.LeftButton and index.isValid():
            assert isinstance(model, _VirtualHeadingsModel)
            row = model.rows[index.row()]
            x = event.position().x()
            if row.chevron is not None and row.padding_left_px <= x < row.padding_left_px + 20:
                self._pane._toggle_collapse(row.id)
                event.accept()
                return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        index = self.currentIndex()
        model = self.model()
        if index.isValid() and isinstance(model, _VirtualHeadingsModel):
            row = model.rows[index.row()]
            if row.chevron is not None and (
                (event.key() == Qt.Key.Key_Left and not row.collapsed)
                or (event.key() == Qt.Key.Key_Right and row.collapsed)
            ):
                self._pane._toggle_collapse(row.id)
                event.accept()
                return
        super().keyPressEvent(event)


def visible_rows(
    entries: Sequence[OutlineEntry],
    collapsed: Sequence[str],
    filter_text: str,
) -> list[OutlineRow]:
    """
    A filter query makes the list FLAT (matching text only, collapse ignored,
    no chevrons); without one, a collapsed heading hides every entry deeper
    than it until the next same-or-shallower heading.
    """
    collapsed_set = set(collapsed)
    query = filter_text.strip().lower()
    out: list[OutlineRow] = []
    collapse_level: int | None = None  # while set, hide entries deeper than it
    for i, entry in enumerate(entries):
        if query:
            visible = query in entry.text.lower()
        elif collapse_level is not None and entry.level > collapse_level:
            visible = False
        else:
            collapse_level = None
            visible = True
            if entry.id in collapsed_set and has_children(entries, i):
                collapse_level = entry.level
        if not visible:
            continue
        children = has_children(entries, i)
        interactive = children and not query
        is_collapsed = entry.id in collapsed_set
        out.append(
            OutlineRow(
                id=entry.id,
                index=entry.index,
                level=entry.level,
                text=entry.text,
                padding_left_px=6 + entry.level * 12,
                level_class=f"lvl-{min(entry.level, 3)}",
                has_children=children,
                collapsed=is_collapsed,
                chevron=("\u25b8" if is_collapsed else "\u25be") if interactive else None,
            )
        )
    return out


def section_range(
    entries: Sequence[OutlineEntry],
    blocks: Sequence[Block],
    heading_id: str,
) -> tuple[str, str] | None:
    """
    A heading's whole section: the heading itself through the block before
    the next same-or-shallower heading (to end-of-document when there is
    none, or when the cached entry not exists in the document - the
    ``at > start_idx`` guard keeps a mid-drag edit from walking off the front).
    """
    index_in_entries = next((i for i, e in enumerate(entries) if e.id == heading_id), -1)
    start_idx = next((i for i, b in enumerate(blocks) if b.id == heading_id), -1)
    if index_in_entries < 0 or start_idx < 0:
        return None
    end_idx = len(blocks)
    for j in range(index_in_entries + 1, len(entries)):
        if entries[j].level <= entries[index_in_entries].level:
            at = next((i for i, b in enumerate(blocks) if b.id == entries[j].id), -1)
            if at > start_idx:
                end_idx = at
            break
    if end_idx - 1 >= len(blocks) or end_idx - 1 < start_idx:
        return None
    return (blocks[start_idx].id, blocks[end_idx - 1].id)


def after_anchor(entries: Sequence[OutlineEntry], heading_id: str) -> str | None:
    """Return the next entry at the same or a shallower level than ``heading_id``.

    This is the anchor used for an insert-after action.
    """
    index_in_entries = next((i for i, e in enumerate(entries) if e.id == heading_id), -1)
    if index_in_entries < 0:
        return None
    for j in range(index_in_entries + 1, len(entries)):
        if entries[j].level <= entries[index_in_entries].level:
            return entries[j].id
    return None


def drop_target(
    entries: Sequence[OutlineEntry],
    blocks: Sequence[Block],
    from_id: str,
    target_id: str,
    after: bool,
) -> tuple[str, str, str | None] | None:
    """
    ``None`` for a self-drop; otherwise the section's ``(first, last)``
    plus the anchor the block group should be inserted before.
    """
    if not from_id or from_id == target_id:
        return None
    rng = section_range(entries, blocks, from_id)
    if rng is None:
        return None
    anchor = after_anchor(entries, target_id) if after else target_id
    return (rng[0], rng[1], anchor)


# ===========================================================================
# 2. Objects / Pages panels - pure helpers
# ===========================================================================

_OBJECT_LABELS: Final[dict[str, str]] = {
    "image": "Image",
    "shape": "Shape",
    "table": "Table",
    "equation": "Equation",
}


@dataclass(frozen=True, slots=True, kw_only=True)
class ObjectRow:
    """One row of the Objects panel."""

    block_id: str
    #: ``"Image 1"`` / ``"Shape 2"`` … - the label plus this kind's running count.
    label: str
    kind: str


def object_rows(blocks: Sequence[Block]) -> list[ObjectRow]:
    """
    Counts are per-kind and run in document order; non-object blocks are
    skipped entirely.
    """
    out: list[ObjectRow] = []
    counts: dict[str, int] = {}
    for block in blocks:
        label = _OBJECT_LABELS.get(block.kind)
        if label is None:
            continue
        counts[label] = counts.get(label, 0) + 1
        out.append(
            ObjectRow(block_id=block.id, label=f"{label} {counts[label]}", kind=block.kind)
        )
    return out


@dataclass(frozen=True, slots=True, kw_only=True)
class PageRow:
    """One row of the Pages panel."""

    number: int
    #: The first block placed on this page - ``None`` renders a dead row.
    target_block_id: str | None


def page_rows(
    first_block_on_page: dict[int, str],
    page_count: int,
    *,
    organize_pages: bool,
) -> list[PageRow]:
    """Build one row per layout page from ``page_count``.

    The count comes from the layout, not from the blocks: an unplaced block has
    no page and a page can hold no top-level block at all, so deriving it from
    blocks drops pages. The ``Reorder pages…`` action row is represented by
    ``organize_pages``; the caller prepends it when set.
    """
    last_page = max(1, page_count)
    return [
        PageRow(number=p, target_block_id=first_block_on_page.get(p))
        for p in range(1, last_page + 1)
    ]


def first_block_on_page_map(
    doc: Document, page_of: Callable[[str], int | None]
) -> dict[int, str]:
    out: dict[int, str] = {}
    for block in doc.blocks:
        page = page_of(block.id)
        if page is not None and page not in out:
            out[page] = block.id
    return out


_VIRTUAL_PAGES_THRESHOLD = 128
_VIRTUAL_OBJECTS_THRESHOLD = 256


class _VirtualObjectsModel(QAbstractListModel):
    """Virtual list model for Navigator -> Objects on large documents."""

    def __init__(self, rows: tuple[ObjectRow, ...], parent: QWidget) -> None:
        super().__init__(parent)
        self._rows = rows

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = _INVALID_MODEL_INDEX) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def data(
        self, index: QModelIndex | QPersistentModelIndex, role: int = Qt.ItemDataRole.DisplayRole
    ) -> Any:
        if index.isValid() and 0 <= index.row() < len(self._rows):
            if role == Qt.ItemDataRole.DisplayRole:
                return self._rows[index.row()].label
        return None

    def block_id(self, row: int) -> str | None:
        if 0 <= row < len(self._rows):
            return self._rows[row].block_id
        return None


def _page_target_from_layout(app: EditorApp, page_index: int) -> str | None:
    """Resolve the first top-level paragraph starting on one laid-out page."""
    if not 0 <= page_index < len(app.tree.pages):
        return None
    # A windowed cache mount has placeholders: load only the requested page.
    if app._page_store is not None:
        app._materialize_page(page_index)
    page = app.tree.pages[page_index]
    candidates: list[tuple[int, str]] = []
    for placed in page.blocks:
        if placed.first_line_index != 0 or not placed.lines:
            continue
        order = block_index_of(app.runtime.doc, placed.block_id)
        if order < 0:
            continue
        caret = caret_rect_for_block(
            app.tree, DocPosition(block_id=placed.block_id, offset=0), page_index, bounded=True
        )
        if caret is not None and caret.page_index == page_index:
            candidates.append((order, placed.block_id))
    return min(candidates)[1] if candidates else None


class _VirtualPagesModel(QAbstractListModel):
    """A row per page without a widget or a document walk for every page."""

    def __init__(self, app: EditorApp, parent: QWidget) -> None:
        super().__init__(parent)
        self._app = app
        snapshot = app.layout_snapshot()
        page_count = (
            snapshot.final_page_count
            if snapshot.state == "final" and snapshot.final_page_count is not None
            else len(app.tree.pages)
        )
        self._count = max(1, page_count)
        self._doc = app.runtime.doc
        self._targets: dict[int, tuple[object, str | None]] = {}

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = _INVALID_MODEL_INDEX) -> int:
        return 0 if parent.isValid() else self._count

    def data(
        self, index: QModelIndex | QPersistentModelIndex, role: int = Qt.ItemDataRole.DisplayRole
    ) -> Any:
        if index.isValid() and 0 <= index.row() < self._count:
            if role == Qt.ItemDataRole.DisplayRole:
                return f"Page {index.row() + 1}"
        return None

    def target(self, row: int) -> str | None:
        if self._doc is not self._app.runtime.doc:
            self._doc = self._app.runtime.doc
            self._targets.clear()
        pages = self._app.tree.pages
        if not 0 <= row < len(pages):
            return None
        cached = self._targets.get(row)
        if cached is None or cached[0] is not pages[row]:
            target = _page_target_from_layout(self._app, row)
            self._targets[row] = (self._app.tree.pages[row], target)
            return target
        return cached[1]

    def flags(self, index: QModelIndex | QPersistentModelIndex) -> Qt.ItemFlag:
        if not index.isValid() or not 0 <= index.row() < self._count:
            return Qt.ItemFlag.NoItemFlags
        if self.target(index.row()) is None:
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable


def _style_instance_counts(doc: Document, sheet: Stylesheet) -> dict[str, int]:
    """Count style ranges in one document traversal, matching the command helper."""
    kinds: dict[str, str] = {}
    for style in sheet.styles:
        kinds.setdefault(style.id, style_type(style))
    counts = dict.fromkeys(kinds, 0)
    for paragraph in iter_paragraphs(doc):
        named = paragraph.style.named_style
        if named is not None and kinds.get(named) == "paragraph":
            counts[named] += 1
        previous: str | None = None
        for run in paragraph.runs:
            current = run.style.char_style_id
            if current != previous and current is not None and kinds.get(current) == "character":
                counts[current] += 1
            previous = current
    return counts


# ===========================================================================
# 3. Bookmarks - pure helpers
# ===========================================================================


def bookmark_name_error(
    raw: str, self_name: str | None = None, existing: Sequence[str] = ()
) -> str | None:
    """
    Returns the error message, or ``None`` when valid. ``self_name`` is the
    name being renamed (a rename may keep its own name); ``existing`` is
    the existing bookmark names.
    """
    n = raw.strip()
    if n == "":
        return "Enter a name."
    if len(n) > 40:
        return "Use 40 characters or fewer."
    if _BOOKMARK_SPACE_RE.search(n):
        return "No spaces: use letters, digits, or underscores."
    if not _BOOKMARK_NAME_RE.match(n):
        return "Start with a letter or _, then letters, digits, or _."
    if n != self_name and n in existing:
        return f'"{n}" already exists.'
    return None


BOOKMARK_HIDE_PREFIX = "_"
_VIRTUAL_MARKS_THRESHOLD = 256


def is_hidden_bookmark(name: str) -> bool:
    """OOXML's "Hidden bookmarks" set - its own underscore-prefixed names."""
    return name.startswith(BOOKMARK_HIDE_PREFIX)


def sorted_bookmark_names(doc: Document, *, by_location: bool = False) -> list[str]:
    """
    Every bookmark name, OOXML's own underscore-prefixed ones included.

    ``by_location`` walks the document (block order, then offset) instead of
    sorting alphabetically - the "Sort by Name or Location" pair in OOXML's
    Bookmark dialog.
    """
    names = list((doc.bookmarks or {}).keys())
    if not by_location:
        return sorted(names)
    order = {block.id: i for i, block in enumerate(doc.blocks)}

    def at(name: str) -> tuple[int, int, str]:
        rng = get_bookmark(doc, name)
        if rng is None:
            return (len(order), 0, name)
        pos = rng.start
        return (order.get(pos.block_id, len(order)), int(pos.offset or 0), name)

    return sorted(names, key=at)


def visible_bookmark_names(
    doc: Document, *, by_location: bool = False, hidden: bool = False
) -> list[str]:
    """
    What the Marks list draws: OOXML's dialog hides its own `_`-prefixed
    bookmarks unless "Hidden bookmarks" is ticked.
    """
    return [
        n
        for n in sorted_bookmark_names(doc, by_location=by_location)
        if hidden or not is_hidden_bookmark(n)
    ]


def bookmark_range(doc: Document, name: str) -> Any:
    return get_bookmark(doc, name)


# ===========================================================================
# 4. Review pane - pure helpers
# ===========================================================================


def author_name(author: UserInfo) -> str:
    """
    "Anonymous"``.

    ``None`` name parts (``solidwriting.model.change.UserInfo``'s "missing part") join
    as empty strings - the same normalization ``user_display_name`` does.
    """
    first = author.first_name or ""
    last = author.last_name or ""
    return f"{first} {last}".strip() or "Anonymous"


def initials(author: UserInfo) -> str:
    """Two-letter initials: the first letter of each name part, uppercased.
    A missing first name becomes ``?``; a missing last name adds nothing."""
    if author.id == "local-user":
        from solidwriting.ui.preference_store import preference_store

        custom = (preference_store().get_item("sw-author-initials") or "").strip()
        if custom:
            return custom[:4].upper()
    first = author.first_name or ""
    last = author.last_name or ""
    head = first[0] if first else "?"
    tail = last[0] if last else ""
    return (head + tail).upper()


def time_ago(ms: int, now_ms: int) -> str:
    s = max(0, round((now_ms - ms) / 1000))
    if s < 60:
        return "just now"
    m = round(s / 60)
    if m < 60:
        return f"{m}m ago"
    h = round(m / 60)
    if h < 24:
        return f"{h}h ago"
    return f"{round(h / 24)}d ago"


@dataclass(frozen=True, slots=True, kw_only=True)
class BodySegment:
    """A slice of a comment body: plain text, or a highlighted @mention."""

    kind: Literal["text", "mention"]
    text: str


def segment_comment_body(
    text: str, mentions: Sequence[UserInfo] = ()
) -> tuple[BodySegment, ...]:
    """Mention tokens (``@First Last``) are sorted longest-first so a shorter
    name can never swallow a longer one, then the body is scanned left to
    right, earliest match winning. No mentions → the whole body is one
    ``text`` segment."""
    tokens = sorted((f"@{author_name(u)}" for u in mentions), key=len, reverse=True)
    if not tokens:
        return (BodySegment(kind="text", text=text),)
    out: list[BodySegment] = []
    rest = text
    while rest:
        at = -1
        tok = ""
        for n in tokens:
            i = rest.find(n)
            if i >= 0 and (at < 0 or i < at):
                at = i
                tok = n
        if at < 0:
            out.append(BodySegment(kind="text", text=rest))
            break
        if at > 0:
            out.append(BodySegment(kind="text", text=rest[:at]))
        out.append(BodySegment(kind="mention", text=tok))
        rest = rest[at + len(tok) :]
    return tuple(out)


_SUGGESTION_VERBS: Final[dict[str, str]] = {
    "insert": "Insertion",
    "delete": "Deletion",
}


def suggestion_verb(kind: str) -> str:
    return _SUGGESTION_VERBS.get(kind, "Formatting")


@dataclass(frozen=True, slots=True, kw_only=True)
class SuggestionCard:
    """One suggestion row."""

    id: str
    verb: str
    author_color: str
    meta: str


def suggestion_cards(review: ReviewLayer, now_ms: int) -> list[SuggestionCard]:
    out: list[SuggestionCard] = []
    for s in review.suggestions:
        out.append(
            SuggestionCard(
                id=s.id,
                verb=suggestion_verb(s.kind),
                author_color=color_for_id(s.author.id),
                meta=f"{author_name(s.author)} \u00b7 {time_ago(s.created_at, now_ms)}",
            )
        )
    return out


def open_thread_count(review: ReviewLayer) -> int:
    return sum(1 for t in review.threads if t.status == "open")


# ===========================================================================
# 5. Inspector - pure helpers
# ===========================================================================

OVERRIDE_KEY: Final[str] = "solidwriting:inspector:collapse"

_ROW_RULES: Final[dict[str, Literal["atLeast", "exact"]]] = {
    "atLeast": "atLeast",
    "exact": "exact",
}

PL_SIZES: Final[dict[str, tuple[float, float]]] = {
    "Letter": (816.0, 1056.0),
    "A4": (794.0, 1123.0),
    "Legal": (816.0, 1344.0),
}

#: Margin presets offered by the Margins gallery, in display order. Each entry
#: holds the complete top/right/bottom/left margin box in pixels.
PL_MARGINS: Final[dict[str, PageMargins]] = {
    "Normal": PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0),
    "Narrow": PageMargins(top=48.0, right=48.0, bottom=48.0, left=48.0),
    "Moderate": PageMargins(top=96.0, right=72.0, bottom=96.0, left=72.0),
    "Wide": PageMargins(top=96.0, right=192.0, bottom=96.0, left=192.0),
    "Mirrored": PageMargins(top=96.0, right=96.0, bottom=96.0, left=120.0),
    "Classic": PageMargins(top=96.0, right=120.0, bottom=96.0, left=120.0),
}

#: The sole preset that enables mirrored margins; every other preset disables
#: the document-wide mirror flag when selected.
PL_MIRROR_MARGIN_PRESET: Final[str] = "Mirrored"


def to_pt(px: float) -> float:
    return round(px_to_pt(px) * 2) / 2


def from_pt(pt: float) -> float:
    return pt_to_px(pt)


def cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def load_overrides(raw: str | None) -> dict[str, bool]:
    """Parse stored overrides; unparseable or non-object JSON yields ``{}`` and
    values are coerced with ``bool``."""
    if not raw:
        return {}
    try:
        parsed: Any = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {str(k): bool(v) for k, v in parsed.items()}


def persist_overrides(storage: Any, overrides: MappingLike) -> str:
    """Persist ``overrides`` and return the payload written; store errors are ignored."""
    payload = json.dumps(dict(overrides))
    try:
        storage.set_item(OVERRIDE_KEY, payload)
    except Exception:  # noqa: BLE001
        pass
    return payload


MappingLike = dict[str, bool]


def is_expanded(
    name: str, overrides: MappingLike, tightest_section: str
) -> bool:
    """True when the section is expanded.

    An explicit user override wins; otherwise only the tightest-scope section
    starts expanded.
    """
    if name in overrides:
        return bool(overrides[name])
    return name == tightest_section


def toggle_override(
    name: str, overrides: MappingLike, tightest_section: str
) -> dict[str, bool]:
    out = dict(overrides)
    out[name] = not is_expanded(name, overrides, tightest_section)
    return out


def scope_of(fmt: CurrentFormat, has_selection: bool) -> Literal["object", "table", "text", "page"]:
    """
    The tightest scope the selection addresses: an object-selected image or
    shape wins, then a table caret, then any selection, else the page.
    """
    if fmt.image_selected or fmt.shape_selected:
        return "object"
    if fmt.in_table:
        return "table"
    if has_selection:
        return "text"
    return "page"


def tightest_section(scope: str, fmt: CurrentFormat) -> str:
    if scope == "object":
        return "Shape" if fmt.shape_selected else "Image"
    if scope == "table":
        return "Table"
    if scope == "text":
        return "Text"
    return "Page"


def line_label(line_height: float) -> str:
    if line_height == 1:
        return "Single"
    if line_height == 1.15:
        return "1.15"
    if line_height == 1.5:
        return "1.5"
    if line_height == 2:
        return "Double"
    return str(line_height)


def text_summary(fmt: CurrentFormat) -> str:
    """
    ``"Calibri · 12 · Bold Italic"``; no flags → ``Regular``; empty family →
    ``Default``.
    """
    fam = (fmt.font_family or "").split(",")[0].strip() or "Default"
    flags: list[str] = []
    if fmt.bold:
        flags.append("Bold")
    if fmt.italic:
        flags.append("Italic")
    if fmt.underline:
        flags.append("Underline")
    if fmt.strikethrough:
        flags.append("Strike")
    size = to_pt(fmt.font_size_px if fmt.font_size_px is not None else 16)
    return f"{fam} \u00b7 {size} \u00b7 {' '.join(flags) if flags else 'Regular'}"


def paragraph_summary(fmt: CurrentFormat, para_style: Any) -> str:
    line_height = para_style.line_height if para_style is not None else 1
    before = to_pt(para_style.space_before_px if para_style is not None else 0)
    after = to_pt(para_style.space_after_px if para_style is not None else 0)
    return f"{cap(fmt.align or 'left')} \u00b7 {line_label(line_height)} \u00b7 {before}/{after} pt"


def page_size_name(geo: SectionGeometry) -> str:
    """
    (w, h) matches the geometry in either orientation, else ``Custom``."""
    for name, (w, h) in PL_SIZES.items():
        if (w == geo.page_width_px and h == geo.page_height_px) or (
            h == geo.page_width_px and w == geo.page_height_px
        ):
            return name
    return "Custom"


def page_summary(geo: SectionGeometry) -> str:
    orient = "Landscape" if geo.page_width_px > geo.page_height_px else "Portrait"
    cm = round((geo.margin_px.top / PX_PER_INCH) * 2.54 * 10) / 10
    return f"{page_size_name(geo)} \u00b7 {orient} \u00b7 {cm} cm"


def table_summary(row_count: int, col_count: int, has_borders: bool) -> str:
    return f"{row_count}\u00d7{col_count} \u00b7 {'Grid' if has_borders else 'No borders'}"


def table_has_borders(table: TableBlock) -> bool:
    if table.default_borders:
        return True
    for row in table.rows:
        for cell in row.cells:
            borders = cell.borders
            if borders is not None and (
                borders.top or borders.bottom or borders.left or borders.right
            ):
                return True
    return False


def object_summary(width_px: float, height_px: float, wrap: str | None) -> str:
    return (
        f"{round(width_px)}\u00d7{round(height_px)} \u00b7 "
        f"{'Square' if wrap == 'square' else 'Inline'} wrap"
    )


def table_cell_context(doc: Document, block_id: str) -> tuple[TableBlock, int, int, int] | None:
    """
    ``(table, bi, ri, ci)`` for a caret inside a table cell, else ``None``.
    """
    loc = locate_paragraph(doc, block_id)
    if loc is None or loc.kind != "cell":
        return None
    container = container_list_of(doc, loc.where)[loc.bi]
    if not isinstance(container, TableBlock):
        return None
    return (container, loc.bi, loc.ri, loc.ci)


def table_cell(table: TableBlock, ri: int, ci: int) -> TableCell | None:
    if ri >= len(table.rows):
        return None
    row = table.rows[ri]
    if ci >= len(row.cells):
        return None
    return row.cells[ci]


def table_column_count(table: TableBlock) -> int:
    return max((len(row.cells) for row in table.rows), default=0)


def table_width_unit(table: TableBlock) -> Literal["full", "pct", "in"]:
    pw = table.preferred_width
    if pw is None:
        return "full"
    return "pct" if pw.type == "pct" else "in"


def inch_round(px: float) -> float:
    return round((px / PX_PER_INCH) * 100) / 100


def _runs_len(block: Any) -> int:
    """Python ``len`` counts code points, but run lengths are UTF-16 code units,
    so every run length goes through :func:`unified_libs.unicode_text.utf16.u16_len`
    rather than ``len``."""
    if block is None or getattr(block, "kind", None) != "paragraph":
        return 0
    return sum(u16_len(run.text) for run in block.runs)


# ===========================================================================
# 6. Shared Qt scaffolding
# ===========================================================================






def _clear(layout: QVBoxLayout | QHBoxLayout) -> None:
    """Drop every child widget from a layout.

    Clearing would detach every widget with ``setParent(None)`` + ``hide()`` +
    ``deleteLater()``. Detaching a widget to ``None`` makes it a transient top-level WINDOW,
    so each call paid the platform-window bookkeeping: the undo-of-delete-all pane rebuild on
    the 707-page schema measured 6.2s of teardown for 5,519 ``setParent`` calls (~1.1ms each)
    - the dominant term of the post-undo UI freeze (refresh_bookmarks 3.7s + refresh_outline
    3.1s).
    """
    if not layout.count():
        return
    graveyard = QWidget()
    graveyard.hide()
    while layout.count():
        item = layout.takeAt(0)
        if item is None:  # defensive: takeAt never returns None while count()
            break
        widget = item.widget()
        if widget is not None:
            widget.setParent(graveyard)
    graveyard.deleteLater()


def _vbox(host: QWidget) -> QVBoxLayout:
    layout = QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    layout.setAlignment(Qt.AlignmentFlag.AlignTop)
    return layout


def _avatar_ink(tint: str) -> str:
    """Pick black or white initials ink that clears WCAG AA on ``tint``."""
    white = contrast_ratio(tint, "#ffffff")
    black = contrast_ratio(tint, "#000000")
    return "#ffffff" if white >= black else "#000000"


def _style_pane_toggle(button: QToolButton, theme: ThemeName) -> None:
    """Keep checkable pane pills readable across all themes."""
    from solidwriting.ui.ui_tokens import tokens_for

    t = tokens_for(theme)
    if button.isChecked():
        fill = t.accent_subtle
        ink = t.accent_text
        button.setAutoFillBackground(True)
        button.setPalette(
            palette_with(
                theme,
                {
                    QPalette.ColorRole.Button: fill,
                    QPalette.ColorRole.Window: fill,
                    QPalette.ColorRole.ButtonText: ink,
                    QPalette.ColorRole.WindowText: ink,
                    QPalette.ColorRole.Text: ink,
                },
            )
        )
        set_rest_face(button, QColor(fill))
    else:
        clear_rest_face(button)
        ink = t.ink_primary
        base = t.surface_window
        button.setAutoFillBackground(False)
        button.setPalette(
            palette_with(
                theme,
                {
                    QPalette.ColorRole.Button: base,
                    QPalette.ColorRole.Window: base,
                    QPalette.ColorRole.ButtonText: ink,
                    QPalette.ColorRole.WindowText: ink,
                    QPalette.ColorRole.Text: ink,
                },
            )
        )


def _theme_pane_controls(root: QWidget, theme: ThemeName) -> None:
    """Re-pin text ink, scrollbars, cursors and active-toggle contrast after rebuilds."""
    from solidwriting.ui.native_theme import scrollbar_stylesheet

    apply_fn = getattr(root, "apply_theme", None)
    if callable(apply_fn):
        apply_fn(theme)
    pin_text_ink_deep(root, theme=theme)
    install_hover_deep(root, theme)
    sb_qss = scrollbar_stylesheet(theme)
    for scroll in root.findChildren(QScrollArea):
        scroll.verticalScrollBar().setStyleSheet(sb_qss)
        scroll.horizontalScrollBar().setStyleSheet(sb_qss)
    for btn in root.findChildren(QToolButton):
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        if btn.isCheckable():
            _style_pane_toggle(btn, theme)
    for push in root.findChildren(QPushButton):
        push.setCursor(Qt.CursorShape.PointingHandCursor)
    for combo in root.findChildren(QComboBox):
        combo.setCursor(Qt.CursorShape.PointingHandCursor)


def _nav_row_qss(theme: ThemeName, *, radius: int = RADIUS_SM) -> str:
    t = tokens_for(theme)
    return (
        f"QPushButton {{ background: transparent; color: {t.ink_primary}; "
        f"border: 1px solid transparent; border-radius: {radius}px; "
        "text-align: left; padding: 5px 8px; font-size: 12px; }"
        f"QPushButton:hover {{ background: {t.surface_hover}; "
        f"border-color: {t.border_subtle}; }}"
        f"QPushButton:pressed {{ background: {t.accent_subtle}; }}"
        f"QPushButton:focus {{ border-color: {t.focus_ring}; }}"
        f"QPushButton:disabled {{ color: {t.disabled_ink}; }}"
    )


def _nav_action_qss(theme: ThemeName) -> str:
    t = tokens_for(theme)
    return (
        f"QPushButton, QToolButton {{ background: {t.surface_card}; color: {t.ink_primary}; "
        f"border: 1px solid {t.border_strong}; border-radius: {RADIUS_SM}px; "
        "padding: 5px 10px; font-size: 12px; font-weight: 500; text-align: left; }"
        f"QPushButton:hover, QToolButton:hover {{ background: {t.surface_hover}; }}"
        f"QPushButton:focus, QToolButton:focus {{ border-color: {t.focus_ring}; }}"
        f"QPushButton:disabled, QToolButton:disabled {{ background: {t.surface_subtle}; "
        f"color: {t.disabled_ink}; border-color: {t.border_subtle}; }}"
    )


def _nav_list_qss(theme: ThemeName) -> str:
    t = tokens_for(theme)
    return (
        f"QListView {{ background: transparent; color: {t.ink_primary}; "
        "border: none; outline: none; padding: 4px; }"
        f"QListView::item {{ border-radius: {RADIUS_SM}px; padding: 2px 6px; "
        f"color: {t.ink_primary}; }}"
        f"QListView::item:hover {{ background: {t.surface_hover}; }}"
        f"QListView::item:selected {{ background: {t.accent_subtle}; "
        f"color: {t.accent_text}; }}"
    )


def _object_icon_key(label: str) -> str:
    low = label.lower()
    if low.startswith("image"):
        return "image"
    if low.startswith("table"):
        return "table"
    if low.startswith("equation"):
        return "equation"
    return "shapes"


def _pane_divider(parent: QWidget, theme: ThemeName) -> QFrame:
    from solidwriting.ui.ui_tokens import tokens_for

    line = QFrame(parent)
    line.setFrameShape(QFrame.Shape.HLine)
    line.setFixedHeight(1)
    color = tokens_for(theme).border_subtle
    line.setAutoFillBackground(True)
    line.setPalette(palette_with(theme, {QPalette.ColorRole.Window: color}))
    return line


def _style_pane_title(label: QLabel) -> None:
    font = label.font()
    font.setPixelSize(13)
    font.setWeight(QFont.Weight.DemiBold)
    label.setFont(font)


def _empty_label(text: str, parent: QWidget) -> QLabel:
    """An ``outline-empty`` placeholder that wraps instead of overflowing.

    These labels live in plain containers, so the pane reflows them onto as
    many lines as it is wide. A ``QLabel`` defaults to a single line and
    refuses to shrink: measured in a 238 px-wide navigator list, the headings
    hint needed 386 px, which pushed the whole drawer into a horizontal
    scrollbar, and the bookmarks hint (366 px) was cut off at the right edge.
    Word wrap makes Qt reflow them.
    """
    label = QLabel(text, parent)
    label.setObjectName("outline-empty")
    label.setWordWrap(True)
    return label


def _scroll_area(widget: QWidget, parent: QWidget) -> QScrollArea:
    """Wrap a widget in a frameless, resizable scroll area."""
    from solidwriting.ui.mobile_sheet import install_touch_scroll, is_mobile_viewport
    from solidwriting.ui.native_theme import scrollbar_stylesheet

    scroll = QScrollArea(parent)
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    scroll.setWidget(widget)
    sb_qss = scrollbar_stylesheet("light")
    scroll.verticalScrollBar().setStyleSheet(sb_qss)
    scroll.horizontalScrollBar().setStyleSheet(sb_qss)
    if is_mobile_viewport(parent.width() or 1200, parent.height() or 800, parent):
        install_touch_scroll(scroll, horizontal=False, vertical=True)
    return scroll


class _ClickWidget(QWidget):

    def __init__(
        self,
        parent: QWidget | None = None,
        on_click: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._click_handler = on_click
        self._click_armed = False

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton:
            self._click_armed = True
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        fire = (
            self._click_armed
            and event.button() == Qt.MouseButton.LeftButton
            and self._click_handler is not None
        )
        self._click_armed = False
        event.accept()
        if fire and self._click_handler is not None:
            self._click_handler()


# ===========================================================================
# 7. Navigator pane
# ===========================================================================


class NavigatorPane(QWidget):
    """``set_nav``, bound onto the app's ``_nav_show`` seam."""

    RAIL: Final[tuple[tuple[str, str, str], ...]] = (
        ("headings", "outline", "Headings"),
        ("pages", "organizePages", "Pages"),
        ("objects", "shapes", "Objects"),
        ("styles", "textEffects", "Styles"),
        ("marks", "bookmark", "Marks"),
    )

    def __init__(self, app: EditorApp, container: QWidget) -> None:
        super().__init__(container)
        self._app = app
        self._open = False
        self._entries: list[OutlineEntry] = []
        self._entries_doc: Document | None = None
        self._collapsed: set[str] = set()
        self._filter_text = ""
        self._last_sig: str | None = None
        # Signature skip: (entries generation, collapsed, filter) - the join
        # over 2780 entries (~5ms) only needs re-running when one of these
        # moved, and the same doc builds twice per keystroke (notify +
        # progressive finish).
        self._entries_gen = 0
        self._sig_key: tuple[int, tuple[str, ...], str] | None = None
        self._active_id: str | None = None
        self._row_order: list[str] | None = None
        self._row_snap: dict[str, OutlineRow] = {}
        self._row_widgets: dict[str, QWidget] = {}
        self._page_labels: dict[str, QLabel] = {}
        self._row_labels: dict[str, QLabel] = {}
        self._row_chevrons: dict[str, QToolButton] = {}
        self._rail_buttons: dict[str, QToolButton] = {}
        self._panels: dict[str, QWidget] = {}
        self._nav = "headings"

        # rail + content
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.rail = QWidget(self)
        self.rail.setObjectName("sw-nav-rail")
        self.rail.setFixedWidth(40)
        rail_layout = QVBoxLayout(self.rail)
        rail_layout.setContentsMargins(4, 6, 4, 6)
        rail_layout.setSpacing(4)
        rail_layout.addStretch(1)
        root.addWidget(self.rail)

        content = QWidget(self)
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        # head: title + close
        head = QWidget(content)
        head_layout = QHBoxLayout(head)
        head_layout.setContentsMargins(10, 8, 8, 8)
        head_layout.setSpacing(4)
        self.title = QLabel("", head)
        self.title.setProperty("role", "title")
        close_btn = QToolButton(head)
        close_btn.setText("\u00d7")
        close_btn.setToolTip(tl("Close navigator"))
        close_btn.setAccessibleName(tl("Close navigator"))
        close_btn.setAutoRaise(True)
        close_btn.setFixedSize(26, 26)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self._on_close)
        self._close_btn = close_btn
        _style_pane_title(self.title)
        head_layout.addWidget(self.title, 1)
        head_layout.addWidget(close_btn)
        content_layout.addWidget(head)
        self._head_divider = _pane_divider(content, self._app.theme_name)
        content_layout.addWidget(self._head_divider)

        # panels container
        self._panel_host = QWidget(content)
        self._panel_layout = QVBoxLayout(self._panel_host)
        self._panel_layout.setContentsMargins(0, 0, 0, 0)
        self._panel_layout.setSpacing(0)
        self._panel_layouts: dict[str, QVBoxLayout] = {}
        for panel_id in ("headings", "pages", "objects", "styles", "marks"):
            panel = QWidget(self._panel_host)
            panel.setProperty("nav", panel_id)
            panel_layout = QVBoxLayout(panel)
            panel_layout.setContentsMargins(0, 0, 0, 0)
            panel_layout.setSpacing(0)
            self._panel_layout.addWidget(panel)
            self._panels[panel_id] = panel
            self._panel_layouts[panel_id] = panel_layout
        content_layout.addWidget(self._panel_host, 1)
        root.addWidget(content, 1)

        # Headings panel: filter + list
        headings = self._panels["headings"]
        headings_layout = self._panel_layouts["headings"]
        filter_wrap = QWidget(headings)
        filter_layout = QHBoxLayout(filter_wrap)
        filter_layout.setContentsMargins(8, 8, 8, 6)
        self.filter_input = QLineEdit(filter_wrap)
        self.filter_input.setPlaceholderText(tl("Filter headings\u2026"))
        self.filter_input.setAccessibleName(tl("Filter headings"))
        self.filter_input.setClearButtonEnabled(True)
        self.filter_input.setMinimumHeight(30)
        self.filter_input.textChanged.connect(self._on_filter)
        filter_layout.addWidget(self.filter_input)
        headings_layout.addWidget(filter_wrap)
        self.list_host = QWidget(headings)
        self.list_layout = _vbox(self.list_host)
        self.list_layout.setContentsMargins(8, 6, 8, 8)
        self.list_layout.setSpacing(2)
        # A long outline scrolls instead of clipping at the drawer's bottom edge.
        self.list_scroll = _scroll_area(self.list_host, headings)
        # Page numbers only get measured for on-screen rows (see
        # _update_pages) - scrolling brings new rows into view, so refresh
        # them as the viewport moves.
        self.list_scroll.verticalScrollBar().valueChanged.connect(
            lambda _value: self._update_pages()
        )
        headings_layout.addWidget(self.list_scroll, 1)
        self._heading_virtual: _VirtualHeadingsView | None = None
        self._heading_model: _VirtualHeadingsModel | None = None

        # Marks panel: bookmarks (clean stacked options so nothing clips)
        marks = self._panels["marks"]
        marks_layout = self._panel_layouts["marks"]
        marks_layout.setContentsMargins(10, 8, 10, 8)
        marks_layout.setSpacing(8)
        self.add_bookmark_btn = QToolButton(marks)
        self.add_bookmark_btn.setObjectName("sw-bm-add-btn")
        self.add_bookmark_btn.setText(f"+ {tl('Add bookmark')}")
        self.add_bookmark_btn.setToolTip(tl("Add a bookmark for the current selection"))
        self.add_bookmark_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.add_bookmark_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_bookmark_btn.setMinimumHeight(32)
        self.add_bookmark_btn.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.add_bookmark_btn.clicked.connect(self._on_add_bookmark)
        marks_layout.addWidget(self.add_bookmark_btn)
        # The Marks panel exposes the same two controls as the Bookmark dialog:
        # a name-or-location sort selector above the list and a checkbox that
        # reveals hidden bookmarks whose names start with "_".
        self._bm_by_location = False
        self._bm_hidden = False
        self._bm_filter_text = ""
        self._bm_render_key: tuple[object, ...] | None = None
        self._bm_names_key: tuple[object, ...] | None = None
        self._bm_names: list[str] = []
        self.bm_filter_input = QLineEdit(marks)
        self.bm_filter_input.setObjectName("sw-bm-filter-input")
        self.bm_filter_input.setPlaceholderText(tl("Filter bookmarks\u2026"))
        self.bm_filter_input.setAccessibleName(tl("Filter bookmarks"))
        self.bm_filter_input.setClearButtonEnabled(True)
        self.bm_filter_input.setMinimumHeight(30)
        self.bm_filter_input.textChanged.connect(self._on_bm_filter_changed)
        marks_layout.addWidget(self.bm_filter_input)
        bm_opts = QWidget(marks)
        bm_opts_layout = QVBoxLayout(bm_opts)
        bm_opts_layout.setContentsMargins(0, 0, 0, 0)
        bm_opts_layout.setSpacing(6)
        self.bm_sort = QComboBox(bm_opts)
        self.bm_sort.addItem(tl("Sort by Name"), False)
        self.bm_sort.addItem(tl("Sort by Location"), True)
        self.bm_sort.setToolTip(
            tl("Order the list by name, or by position in the document")
        )
        self.bm_sort.setMinimumHeight(30)
        from solidwriting.ui.mobile_sheet import install_touch_scroll

        bm_view = self.bm_sort.view()
        if bm_view is not None:
            install_touch_scroll(bm_view, vertical=True, horizontal=False)
        self.bm_sort.currentIndexChanged.connect(self._on_bm_sort_changed)
        bm_opts_layout.addWidget(self.bm_sort)
        self.bm_hidden = QCheckBox(tl("Hidden bookmarks"), bm_opts)
        self.bm_hidden.setToolTip(tl('Show hidden "_"-prefixed bookmarks too'))
        self.bm_hidden.toggled.connect(self._on_bm_hidden_toggled)
        bm_opts_layout.addWidget(self.bm_hidden)
        marks_layout.addWidget(bm_opts)
        self.marks_host = QWidget(marks)
        self.marks_layout = _vbox(self.marks_host)
        self.marks_layout.setSpacing(2)
        self.marks_scroll = _scroll_area(self.marks_host, marks)
        marks_layout.addWidget(self.marks_scroll, 1)
        self._bm_virtual: QWidget | None = None
        self._bm_view: QListView | None = None
        self._bm_rename: QToolButton | None = None
        self._bm_delete: QToolButton | None = None

        # --- rail tabs -------------------------------------------------------
        for panel_id, icon_key, label in self.RAIL:
            button = QToolButton(self.rail)
            set_control_icon(button, ICONS.get(icon_key, ""), 16, resize=False)
            button.setToolTip(tl(label))
            button.setAccessibleName(tl(label))
            button.setAutoRaise(True)
            button.setCheckable(True)
            button.setFixedSize(32, 32)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(lambda _=False, key=panel_id: self.set_nav(key))
            rail_layout.insertWidget(rail_layout.count() - 1, button)
            self._rail_buttons[panel_id] = button

        self.apply_theme(self._app.theme_name)
        self.set_nav("headings")  # - default tab

    def apply_theme(self, theme: ThemeName) -> None:
        """Apply theme tokens to the Navigator rail, headers, and controls."""
        if getattr(self, "_applying_theme", False):
            return
        self._applying_theme = True
        try:
            self._apply_theme_inner(theme)
        finally:
            self._applying_theme = False

    def _apply_theme_inner(self, theme: ThemeName) -> None:
        t = tokens_for(theme)
        self.rail.setStyleSheet(
            f"QWidget#sw-nav-rail {{ background: {t.surface_subtle}; "
            f"border-right: 1px solid {t.border_subtle}; }}"
            "QToolButton { border: 1px solid transparent; border-radius: 6px; padding: 4px; }"
            f"QToolButton:hover {{ background: {t.surface_hover}; }}"
            f"QToolButton:checked {{ background: {t.accent_subtle}; "
            f"border: 1px solid {t.accent_fill}; }}"
        )
        self._head_divider.setPalette(
            palette_with(theme, {QPalette.ColorRole.Window: t.border_subtle})
        )
        self._close_btn.setStyleSheet(
            f"QToolButton {{ color: {t.ink_secondary}; border-radius: 4px; font-size: 16px; }}"
            f"QToolButton:hover {{ background: {t.surface_hover}; color: {t.ink_primary}; }}"
        )
        self.filter_input.setStyleSheet(
            f"QLineEdit {{ background: {t.surface_card}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_subtle}; border-radius: {RADIUS_SM}px; "
            "padding: 4px 8px; font-size: 12px; }"
            f"QLineEdit:focus {{ border-color: {t.focus_ring}; }}"
        )
        self.bm_filter_input.setStyleSheet(self.filter_input.styleSheet())
        self.add_bookmark_btn.setStyleSheet(
            f"QToolButton {{ background: {t.accent_fill}; color: {t.accent_ink}; "
            f"border: 1px solid {t.accent_fill}; border-radius: {RADIUS_SM}px; "
            "padding: 6px 12px; font-weight: 600; font-size: 12px; }"
            f"QToolButton:hover {{ background: {t.accent_hover_fill}; }}"
        )
        self.bm_sort.setStyleSheet(
            f"QComboBox {{ background: {t.surface_card}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_subtle}; border-radius: {RADIUS_SM}px; "
            "padding: 4px 8px; font-size: 12px; }"
            "QComboBox::drop-down { border: none; width: 20px; }"
            f"QComboBox:hover {{ border-color: {t.border_strong}; }}"
            f"QComboBox:focus {{ border-color: {t.focus_ring}; }}"
        )
        self.bm_hidden.setStyleSheet(
            f"QCheckBox {{ color: {t.ink_primary}; background: transparent; "
            "spacing: 6px; font-size: 12px; }"
            + checkbox_indicator_qss(theme, size=15, radius=3)
        )
        if self._heading_virtual is not None:
            self._heading_virtual.setStyleSheet(_nav_list_qss(theme))
        if self._bm_view is not None:
            self._bm_view.setStyleSheet(_nav_list_qss(theme))
        if self._bm_rename is not None:
            self._bm_rename.setStyleSheet(_nav_action_qss(theme))
        if self._bm_delete is not None:
            self._bm_delete.setStyleSheet(_nav_action_qss(theme))
        if self._open:
            nav = getattr(self, "_nav", "headings")
            if nav == "headings":
                self.refresh_outline()
            elif nav == "objects":
                self.build_objects()
            elif nav == "pages":
                self.build_pages()
            elif nav == "styles":
                self.build_styles()
            elif nav == "marks":
                self.refresh_bookmarks()

    # set_nav

    def set_nav(self, id_: str) -> None:
        """Switches the active rail tab + panel and refreshes the target panel"""
        self._nav = id_
        self.title.setText(tl(NAV_LABELS.get(id_, "")))
        for key, button in self._rail_buttons.items():
            button.setChecked(key == id_)
        for key, panel in self._panels.items():
            panel.setVisible(key == id_)
        if id_ == "objects":
            self.build_objects()
        if id_ == "pages":
            self.build_pages()
        if id_ == "styles":
            self.build_styles()
        if id_ == "marks":
            self.refresh_bookmarks()
        if id_ == "headings" and self._open:
            # Rebuild on entry: refresh_outline now skips the walk while
            # another rail panel owns the drawer, so returning here is the
            # catch-up point (build's signature gate makes it a no-op when
            # nothing moved). The _open guard keeps the constructor's default
            # set_nav("headings") a no-op - the drawer builds on first open.
            self.build()
        _theme_pane_controls(self, self._app.theme_name)

    # Open state / outline refresh

    def set_open(self, value: bool) -> None:
        """Track the drawer's open state, mirror the ``open`` class and rebuild on open."""
        self._open = value
        if value:
            # Both lists catch up on entry: the deferred refreshes are gated
            # on visibility, so a close-time doc change left them stale.
            self.build()
            self.refresh_bookmarks()

    def is_open(self) -> bool:
        return self._open

    def refresh_outline(self) -> None:
        # Headings-tab gate: while the drawer shows another rail panel the
        # entry walk + row rebuild is invisible work (it measured 3.1s of the
        # undo-of-delete-all turn). set_nav("headings") rebuilds on entry
        # (signature-gated), so the list is fresh when it becomes visible.
        if self._open and self._nav == "headings":
            self.build()

    def on_layout_status_changed(self, snapshot: object = None) -> None:
        del snapshot
        if self._nav == "pages":
            self.build_pages()

    def _on_close(self) -> None:
        """
        Route the drawer body's close button to the dock
        (``EditorApp.set_outline_open``), not just the ``open`` class.
        Closing only the class left the dock on screen while ``is_open()``
        already reported ``False``.
        """
        self._app.set_outline_open(False)
        self._app.auto_collapsed_outline = False

    def _on_filter(self, text: str) -> None:
        self._filter_text = text
        self.build()

    # build

    def build(self) -> None:
        """Rebuild the outline only when its signature changed.

        The signature covers entries, collapse state and filter. Page numbers
        and the active row are patched on every call.
        """
        doc = self._app.runtime.doc
        # collect_entries walks every heading (tens of thousands of calls on a
        # large document - ~2s); Document is frozen, so one doc instance means
        # one entry list. Keeping the previous doc as a strong ref also rules
        # out an id() reuse false hit.
        if doc is not self._entries_doc:
            self._entries_doc = doc
            self._entries = collect_entries(doc)
            self._entries_gen += 1
        sig_key = (self._entries_gen, tuple(sorted(self._collapsed)), self._filter_text)
        if sig_key != self._sig_key:
            self._sig_key = sig_key
            sig = outline_signature(
                self._entries, sorted(self._collapsed), self._filter_text
            )
            if sig != self._last_sig:
                self._last_sig = sig
                self.render_outline()
        self._update_pages()
        self._update_active()

    # render

    def render_outline(self) -> None:
        if not self._entries:
            if self._heading_virtual is not None:
                self._heading_virtual.hide()
            self.list_scroll.show()
            _clear(self.list_layout)
            self._row_widgets = {}
            self._page_labels = {}
            self._row_labels = {}
            self._row_chevrons = {}
            empty = _empty_label(
                "No headings yet. Apply a Heading style (Heading 1-9) to build an outline.",
                self.list_host,
            )
            self.list_layout.addWidget(empty)
            self._row_order = []
            self._row_snap = {}
            self._active_id = None  # rows are gone - drop the stale highlight
            return
        rows = visible_rows(self._entries, sorted(self._collapsed), self._filter_text)
        new_ids = [r.id for r in rows]
        # Keep the same view as filtering or collapsing reduces visible rows;
        # swapping widgets there would discard keyboard focus and selection.
        if len(self._entries) > _VIRTUAL_HEADINGS_THRESHOLD:
            self._show_virtual_headings(rows)
            return
        if self._heading_virtual is not None and not self._heading_virtual.isHidden():
            self._heading_virtual.hide()
            self.list_scroll.show()
            self._row_order = None
        if self._row_order == new_ids:
            # Same visible rows: typing into a heading only changes that row's
            # text, and recreating thousands of QWidgets per keystroke measured
            # ~14s (Python teardown) + ~66s (Qt-side destroy/show) on the 2780-
            # row schema sample outline. Patch the changed rows in place instead; the
            # per-row maps stay populated from the rebuild that created them.
            for row in rows:
                snap = self._row_snap.get(row.id)
                if snap is not None and snap == row:
                    continue
                self._patch_row(row)
                self._row_snap[row.id] = row
            return
        _clear(self.list_layout)
        self._row_widgets = {}
        self._page_labels = {}
        self._row_labels = {}
        self._row_chevrons = {}
        self._active_id = None  # fresh widgets carry no class - re-apply below
        for row in rows:
            self.list_layout.addWidget(self._build_row(row))
        self._row_order = new_ids
        self._row_snap = {r.id: r for r in rows}

    def _show_virtual_headings(self, rows: list[OutlineRow]) -> None:
        view = self._heading_virtual
        model = self._heading_model
        if view is None or model is None:
            panel = self._panels["headings"]
            view = _VirtualHeadingsView(self, panel)
            view.setObjectName("virtualHeadings")
            view.setAccessibleName("Headings")
            view.setUniformItemSizes(True)
            view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            model = _VirtualHeadingsModel(self._app, view)
            view.setModel(model)
            view.setItemDelegate(_VirtualHeadingDelegate(view))
            view.clicked.connect(self._activate_virtual_heading)
            view.activated.connect(self._activate_virtual_heading)
            self._panel_layouts["headings"].addWidget(view, 1)
            self._heading_virtual, self._heading_model = view, model
        old_index = view.currentIndex()
        selected = model.rows[old_index.row()].id if old_index.isValid() else None
        scroll = view.verticalScrollBar().value()
        model.set_rows(rows)
        if selected is not None:
            for i, row in enumerate(rows):
                if row.id == selected:
                    view.setCurrentIndex(model.index(i, 0))
                    break
        view.verticalScrollBar().setValue(scroll)
        model.set_active(self._active_id)
        _clear(self.list_layout)
        self._row_widgets = {}
        self._page_labels = {}
        self._row_labels = {}
        self._row_chevrons = {}
        self._row_order = None
        self._row_snap = {}
        self.list_scroll.hide()
        view.show()

    def _activate_virtual_heading(self, index: QModelIndex) -> None:
        model = self._heading_model
        if model is not None and index.isValid() and 0 <= index.row() < len(model.rows):
            self._app.reveal_block(model.rows[index.row()].id)

    def _patch_row(self, row: OutlineRow) -> None:
        """Update one surviving row in place (text / level / collapse changed).

        Structure (widget set, order, click wiring) is untouched - only the
        fields an ``OutlineRow`` can change: margins, the label text and the
        chevron face.
        """
        widget = self._row_widgets[row.id]
        layout = widget.layout()
        if isinstance(layout, QHBoxLayout):
            layout.setContentsMargins(int(row.padding_left_px), 2, 6, 2)
        label = self._row_labels[row.id]
        if label.text() != row.text:
            label.setText(row.text)
            label.setToolTip(row.text)
        chevron = self._row_chevrons[row.id]
        if row.chevron is None:
            chevron.setText("")
            chevron.setEnabled(False)
        else:
            chevron.setText(row.chevron)
            chevron.setEnabled(True)
            chevron.setToolTip(
                "Expand section" if row.collapsed else "Collapse section"
            )

    def _build_row(self, row: OutlineRow) -> QWidget:
        t = tokens_for(self._app.theme_name)
        widget = _ClickWidget(
            self.list_host, partial(self._app.reveal_block, row.id)
        )
        widget.setObjectName("sw-nav-heading-row")
        widget.setProperty("blockId", row.id)
        widget.setCursor(Qt.CursorShape.PointingHandCursor)
        widget.setMinimumHeight(28)
        widget.setStyleSheet(
            f"QWidget#sw-nav-heading-row {{ border-radius: {RADIUS_SM}px; }}"
            f"QWidget#sw-nav-heading-row:hover {{ background: {t.surface_hover}; }}"
        )
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(int(row.padding_left_px) + 6, 3, 8, 3)
        layout.setSpacing(4)

        chevron = QToolButton(widget)
        chevron.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        chevron.setAutoRaise(True)
        chevron.setFixedSize(18, 18)
        chevron.setArrowType(Qt.ArrowType.NoArrow)
        if row.chevron is None:
            chevron.setText("")
            chevron.setEnabled(False)
        else:
            chevron.setText(row.chevron)
            chevron.setToolTip(
                tl("Expand section") if row.collapsed else tl("Collapse section")
            )
            chevron.clicked.connect(lambda _=False, key=row.id: self._toggle_collapse(key))
        layout.addWidget(chevron)

        label = QLabel(row.text, widget)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        label.setMinimumWidth(0)
        label.setToolTip(row.text)
        lf = label.font()
        lf.setPixelSize(12)
        label.setFont(lf)
        layout.addWidget(label, 1)

        page = QLabel("", widget)
        pf = page.font()
        pf.setPixelSize(FONT_CAPTION)
        page.setFont(pf)
        page.setPalette(
            palette_with(self._app.theme_name, {QPalette.ColorRole.WindowText: t.ink_muted})
        )
        layout.addWidget(page)

        self._row_widgets[row.id] = widget
        self._page_labels[row.id] = page
        self._row_labels[row.id] = label
        self._row_chevrons[row.id] = chevron
        return widget

    def _toggle_collapse(self, block_id: str) -> None:
        if block_id in self._collapsed:
            self._collapsed.discard(block_id)
        else:
            self._collapsed.add(block_id)
        self.build()

    def _update_pages(self) -> None:
        # Page numbers are measured only for rows inside the scroll viewport: each
        # ``block_page`` walks the layout caret rect (~250us), so a full 2780-row sweep cost
        # ~0.75s per keystroke while ~30 visible rows cost ~8ms. Rows scrolled into view
        # refresh via the scrollbar's valueChanged hookup; off-screen labels keep their stale
        # value until then (they are not on screen to read it). The hit test runs against the
        # ROW widget's geometry, not the page label's: rows are list_host children (geometry()
        # is already in list_host coords - no mapTo needed), while an EMPTY page label has a
        # zero-width rect that never intersects anything (it stays empty forever, and the
        if self._heading_virtual is not None and self._heading_virtual.isVisible():
            self._heading_virtual.viewport().update()
            return
        if not self.isVisible():
            return  # collapsed/undocked drawer - nothing on screen to read
        viewport = self.list_scroll.viewport()
        # The hierarchy runs viewport <- list_host (setWidget makes list_host
        # the scroll's CHILD), so the mapping has to go child <- parent
        # (mapFrom); the other direction is not "parent in parent hierarchy"
        # and Qt warns.
        view_rect = QRect(
            self.list_host.mapFrom(viewport, QPoint(0, 0)), viewport.size()
        )
        view_top = view_rect.top()
        view_bottom = view_rect.bottom()
        labels = self._page_labels
        for block_id, row in self._row_widgets.items():
            if not row.isVisible():
                continue
            rect = row.geometry()
            if rect.bottom() < view_top:
                continue
            if rect.top() > view_bottom:
                break  # later rows sit even lower - out of the viewport
            label = labels.get(block_id)
            if label is None:
                continue
            page = self._app.block_page(block_id)
            label.setText(str(page) if page is not None else "")

    def _active_entry(self) -> OutlineEntry | None:
        selection = self._app.runtime.selection
        caret = selection.focus.block_id if selection is not None else None
        if caret is None:
            return None
        caret_index = next(
            (i for i, b in enumerate(self._app.runtime.doc.blocks) if b.id == caret), -1
        )
        active: OutlineEntry | None = None
        for entry in self._entries:
            if entry.index <= caret_index:
                active = entry
        return active

    def _update_active(self) -> None:
        active = self._active_entry()
        new_id = active.id if active is not None else None
        if new_id == self._active_id:
            return  # unchanged - toggling 2780 rows per keystroke cost ~0.2s
        self._active_id = new_id
        if self._heading_model is not None:
            self._heading_model.set_active(new_id)

    # Objects panel

    def build_objects(self) -> None:
        theme = self._app.theme_name
        t = tokens_for(theme)
        panel = self._panels["objects"]
        panel_layout = panel.layout()
        assert isinstance(panel_layout, QVBoxLayout)
        _clear(panel_layout)
        rows = object_rows(self._app.runtime.doc.blocks)
        if not rows:
            host = QWidget(panel)
            layout = _vbox(host)
            layout.setContentsMargins(10, 12, 10, 12)
            panel_layout.addWidget(_scroll_area(host, panel))
            empty = _empty_label(
                tl("No images, shapes, tables or equations yet."), host
            )
            empty.setPalette(
                palette_with(theme, {QPalette.ColorRole.WindowText: t.ink_muted})
            )
            layout.addWidget(empty)
            return
        count_lbl = QLabel(
            f"{len(rows)} {'object' if len(rows) == 1 else 'objects'}", panel
        )
        count_lbl.setObjectName("sw-nav-objects-count")
        cf = count_lbl.font()
        cf.setPixelSize(FONT_CAPTION)
        cf.setWeight(QFont.Weight.DemiBold)
        count_lbl.setFont(cf)
        count_lbl.setContentsMargins(10, 6, 10, 2)
        count_lbl.setPalette(
            palette_with(theme, {QPalette.ColorRole.WindowText: t.ink_muted})
        )
        panel_layout.addWidget(count_lbl)
        if len(rows) > _VIRTUAL_OBJECTS_THRESHOLD:
            view = QListView(panel)
            view.setAccessibleName(tl("Objects"))
            view.setUniformItemSizes(True)
            view.setItemDelegate(_PaddedItemDelegate(view))
            view.setStyleSheet(_nav_list_qss(theme))
            model = _VirtualObjectsModel(tuple(rows), view)
            view.setModel(model)

            def reveal_obj(index: QModelIndex) -> None:
                target = model.block_id(index.row())
                if target is not None:
                    self._app.reveal_block(target)

            view.clicked.connect(reveal_obj)
            view.activated.connect(reveal_obj)
            panel_layout.addWidget(view, 1)
            return
        host = QWidget(panel)
        layout = _vbox(host)
        layout.setContentsMargins(6, 4, 6, 8)
        layout.setSpacing(2)
        panel_layout.addWidget(_scroll_area(host, panel), 1)
        row_qss = _nav_row_qss(theme)
        for row in rows:
            button = QPushButton(row.label, host)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setMinimumHeight(32)
            button.setStyleSheet(row_qss)
            set_control_icon(
                button, ICONS.get(_object_icon_key(row.label), ICONS["shapes"]), 15,
                ink=t.ink_secondary,
            )
            button.clicked.connect(lambda _=False, key=row.block_id: self._app.reveal_block(key))
            layout.addWidget(button)

    # Pages panel

    def build_pages(self) -> None:
        theme = self._app.theme_name
        t = tokens_for(theme)
        panel = self._panels["pages"]
        panel_layout = panel.layout()
        assert isinstance(panel_layout, QVBoxLayout)
        _clear(panel_layout)
        snapshot = self._app.layout_snapshot()
        if snapshot.state != "final" or snapshot.final_page_count is None:
            if snapshot.state == "abandoned":
                text = tl("Layout paused - page list unavailable until layout completes.")
            else:
                text = tl("Preparing pages\u2026")
            preparing = QLabel(text, panel)
            preparing.setObjectName("sw-pages-preparing")
            preparing.setWordWrap(True)
            preparing.setContentsMargins(10, 12, 10, 12)
            preparing.setEnabled(False)
            panel_layout.addWidget(preparing)
            return
        page_count = snapshot.final_page_count
        if self._app.config.organize_pages:
            action_wrap = QWidget(panel)
            aw_lay = QHBoxLayout(action_wrap)
            aw_lay.setContentsMargins(8, 8, 8, 4)
            action = QPushButton(tl("Reorder pages\u2026"), action_wrap)
            action.setCursor(Qt.CursorShape.PointingHandCursor)
            action.setMinimumHeight(32)
            set_control_icon(action, ICONS["organizePages"], 14, ink=t.ink_primary)
            action.setStyleSheet(_nav_action_qss(theme))
            action.clicked.connect(lambda _=False: self.open_organize())
            aw_lay.addWidget(action)
            panel_layout.addWidget(action_wrap)
        if page_count > _VIRTUAL_PAGES_THRESHOLD:
            view = QListView(panel)
            view.setAccessibleName(tl("Pages"))
            view.setUniformItemSizes(True)
            view.setItemDelegate(_PaddedItemDelegate(view))
            view.setStyleSheet(_nav_list_qss(theme))
            model = _VirtualPagesModel(self._app, view)
            view.setModel(model)

            def reveal(index: QModelIndex) -> None:
                target = model.target(index.row())
                if target is not None:
                    self._app.reveal_block(target)

            view.clicked.connect(reveal)
            view.activated.connect(reveal)
            panel_layout.addWidget(view, 1)
            return
        host = QWidget(panel)
        layout = _vbox(host)
        layout.setContentsMargins(6, 4, 6, 8)
        layout.setSpacing(2)
        panel_layout.addWidget(_scroll_area(host, panel), 1)
        doc = self._app.runtime.doc
        mapping = first_block_on_page_map(doc, self._app.block_page)
        row_qss = _nav_row_qss(theme)
        for row in page_rows(
            mapping,
            page_count,
            organize_pages=self._app.config.organize_pages,
        ):
            button = QPushButton(f"{tl('Page')} {row.number}", host)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setMinimumHeight(32)
            button.setStyleSheet(row_qss)
            set_control_icon(button, ICONS["pageSetup"], 14, ink=t.ink_secondary)
            if row.target_block_id is not None:
                target = row.target_block_id
                button.clicked.connect(lambda _=False, key=target: self._app.reveal_block(key))
            else:
                button.setEnabled(False)
            layout.addWidget(button)

    def open_organize(self) -> None:
        ctl = self._app.ribbon_controller
        if ctl is not None:
            ctl.open_organize_pages()
            return
        # The ribbon is built on demand - open it directly.
        show_organize_pages(
            OrganizePagesOptions(
                editor=_PanesOrganizeHost(self._app),
                font_registry=None,
                theme=self._app.config.theme,
                on_close=lambda: None,
            ),
            theme=self._app.theme_name,
        )

    # Styles panel

    def build_styles(self) -> None:
        theme = self._app.theme_name
        t = tokens_for(theme)
        panel = self._panels["styles"]
        layout = panel.layout()
        assert isinstance(layout, QVBoxLayout)
        _clear(layout)
        app = self._app
        doc = app.runtime.doc
        sheet = doc.stylesheet or default_stylesheet()
        selection = app.runtime.selection
        caret = selection.focus if selection is not None else None

        if caret is not None and has_direct_formatting_at(doc, caret):
            chip = QFrame(panel)
            chip.setObjectName("sw-nav-direct-chip")
            chip.setStyleSheet(
                f"QFrame#sw-nav-direct-chip {{ background: {t.surface_subtle}; "
                f"border: 1px solid {t.border_subtle}; border-radius: {RADIUS_SM}px; }}"
            )
            chip_layout = QHBoxLayout(chip)
            chip_layout.setContentsMargins(8, 6, 8, 6)
            chip_layout.setSpacing(6)
            text = QLabel(tl("Direct formatting on this text"), chip)
            text.setWordWrap(True)
            tf = text.font()
            tf.setPixelSize(11)
            text.setFont(tf)
            clear = QPushButton(tl("Clear"), chip)
            clear.setToolTip(tl("Reset this text to its paragraph style"))
            clear.setCursor(Qt.CursorShape.PointingHandCursor)
            clear.setStyleSheet(_nav_action_qss(theme))
            clear.clicked.connect(lambda _=False: self._clear_direct_format())
            chip_layout.addWidget(text, 1)
            chip_layout.addWidget(clear)
            wrap = QWidget(panel)
            wl = QHBoxLayout(wrap)
            wl.setContentsMargins(8, 8, 8, 2)
            wl.addWidget(chip)
            layout.addWidget(wrap)

        host = QWidget(panel)
        host_layout = QVBoxLayout(host)
        host_layout.setContentsMargins(6, 6, 6, 8)
        host_layout.setSpacing(4)
        host_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        layout.addWidget(_scroll_area(host, panel), 1)

        if not sheet.styles:
            empty = _empty_label(tl("No styles defined."), host)
            host_layout.addWidget(empty)
            return

        counts = _style_instance_counts(doc, sheet)
        row_qss = (
            f"QFrame#sw-nav-style-row {{ background: {t.surface_card}; "
            f"border: 1px solid {t.border_subtle}; border-radius: {RADIUS_SM}px; }}"
            f"QFrame#sw-nav-style-row:hover {{ background: {t.surface_hover}; "
            f"border-color: {t.border_strong}; }}"
        )
        btn_qss = (
            f"QPushButton {{ background: transparent; color: {t.ink_primary}; "
            "border: none; text-align: left; padding: 5px 4px; font-size: 12px; }"
        )
        for style in sheet.styles:
            is_char = style_type(style) == "character"
            count = counts[style.id]
            row_widget = QFrame(host)
            row_widget.setObjectName("sw-nav-style-row")
            row_widget.setStyleSheet(row_qss)
            row_layout = QHBoxLayout(row_widget)
            row_layout.setContentsMargins(8, 2, 8, 2)
            row_layout.setSpacing(6)
            badge = QLabel("a" if is_char else "\u00b6", row_widget)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setFixedSize(18, 18)
            badge.setStyleSheet(
                f"background: {t.surface_subtle}; color: {t.ink_muted}; "
                "border-radius: 3px; font-size: 10px; font-weight: 600;"
            )
            card = QPushButton(row_widget)
            card.setText(style.name)
            card.setCursor(Qt.CursorShape.PointingHandCursor)
            card.setToolTip(
                f'Apply "{style.name}"' + (f" \u00b7 {count} in use" if count else "")
            )
            card.setStyleSheet(btn_qss)
            card.clicked.connect(
                lambda _=False, sid=style.id, ic=is_char: self._apply_style(sid, ic)
            )
            card.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            card.customContextMenuRequested.connect(
                lambda pos, sid=style.id, name=style.name, n=count, c=card: self._style_menu(
                    pos, sid, name, n, host=c
                )
            )
            row_layout.addWidget(badge)
            row_layout.addWidget(card, 1)
            if count > 0:
                count_label = QLabel(str(count), row_widget)
                count_label.setStyleSheet(
                    f"background: {t.surface_subtle}; color: {t.ink_muted}; "
                    "border-radius: 3px; padding: 1px 5px; font-size: 10px; font-weight: 600;"
                )
                row_layout.addWidget(count_label)
            host_layout.addWidget(row_widget)

    def _apply_style(self, style_id: str, is_char: bool) -> None:
        app = self._app
        app.runtime.dispatch(
            apply_char_style(style_id) if is_char else apply_named_style(style_id)
        )
        app.focus_editor()
        self.build_styles()

    def _clear_direct_format(self) -> None:
        app = self._app
        doc = app.runtime.doc
        selection = app.runtime.selection
        if selection is None:
            return
        collapsed = (
            selection.anchor.block_id == selection.focus.block_id
            and selection.anchor.offset == selection.focus.offset
        )
        if collapsed:
            block = get_block_by_id(doc, selection.focus.block_id)
            length = (
                _runs_len(block)
                if block is not None and block.kind == "paragraph"
                else 0
            )
            from solidwriting.model.position import DocPosition, DocSelection

            app.set_selection(
                DocSelection(
                    anchor=DocPosition(block_id=selection.focus.block_id, offset=0),
                    focus=DocPosition(block_id=selection.focus.block_id, offset=length),
                )
            )
        orig = selection.focus
        app.runtime.dispatch(clear_char_formatting())
        style_id = app.current_format().style_id
        if style_id:
            app.runtime.dispatch(apply_named_style(style_id))
        # restores the ORIGINAL focus (``orig``), collapsing the range back
        # to where the Clear button was invoked.
        from solidwriting.model.position import DocSelection

        app.set_selection(DocSelection(anchor=orig, focus=orig))
        app.focus_editor()
        self.build_styles()

    def _style_menu(
        self, pos: Any, style_id: str, name: str, count: int, *, host: QWidget | None = None
    ) -> None:
        anchor = host or self.focusWidget() or self
        entries: list[MenuEntry] = [
            MenuItem(
                kind="item",
                label="Select all instances",
                disabled=count == 0,
                on_click=lambda: self._select_all_instances(style_id),
            ),
            MenuItem(
                kind="item",
                label="Update to match selection",
                on_click=lambda: self._update_style(style_id),
            ),
            MenuItem(
                kind="item",
                label="Rename everywhere\u2026",
                on_click=lambda: self._rename_style(style_id, name),
            ),
        ]
        global_pos = anchor.mapToGlobal(pos)
        show_context_menu(global_pos.x(), global_pos.y(), entries, theme=self._app.theme_name)

    def _select_all_instances(self, style_id: str) -> None:
        from solidwriting.model.position import DocPosition, DocSelection

        app = self._app
        ranges = style_instance_ranges(app.runtime.doc, style_id)
        if not ranges:
            return
        first = ranges[0]
        app.set_selection(
            DocSelection(
                anchor=DocPosition(block_id=first.block_id, offset=first.start),
                focus=DocPosition(block_id=first.block_id, offset=first.end),
            )
        )
        app.reveal_block(first.block_id)
        # Highlight the matches for four seconds, then clear them.
        specs = tuple(
            RangeDecoration(
                type="highlight",
                range=DocSelection(
                    anchor=DocPosition(block_id=r.block_id, offset=r.start),
                    focus=DocPosition(block_id=r.block_id, offset=r.end),
                ),
                color="#1a73e8",
                opacity=0.26,
            )
            for r in ranges
        )
        app.set_decoration_specs(specs)
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(self._clear_instance_flash)
        timer.start(4000)
        app.register_cleanup(timer.stop)
        app.focus_editor()

    def _clear_instance_flash(self) -> None:
        self._app.set_decoration_specs(())

    def _update_style(self, style_id: str) -> None:
        self._app.runtime.dispatch(update_style_to_selection(style_id))
        self._app.focus_editor()
        self.build_styles()

    def _rename_style(self, style_id: str, current_name: str) -> None:
        def submit(next_name: str) -> None:
            if next_name.strip() != current_name:
                self._app.runtime.dispatch(rename_named_style(style_id, next_name.strip()))
            self._app.focus_editor()
            self.build_styles()

        show_input_dialog(
            InputDialogOptions(
                title="Rename style",
                label="Style name",
                initial=current_name,
                ok_label="Rename",
                validate=lambda v: "Enter a name." if v.strip() == "" else None,
                on_submit=submit,
                theme=self._app.theme_name,
            )
        )

    # Bookmarks

    def refresh_bookmarks(self) -> None:
        # Deferred-seam gate: the 5.5k-row list is rebuilt ONLY while the
        # Marks panel is the live tab of an open drawer - building it for a
        # hidden panel measured 3.7s of the undo-of-delete-all event-loop
        # turn on the 707-page schema (5478 rows x 3 widgets nobody shows).
        # set_nav("marks") rebuilds on entry and set_open(True) catches up a
        # close-time staleness, so the list is never stale when it becomes
        # visible; a sort/hidden toggle lives IN the panel and passes here.
        if not self._open or self._nav != "marks":
            return
        doc = self._app.runtime.doc
        # The list depends only on the bookmark set (identity changes only
        # when bookmarks actually move - the two-phase rebase leaves it
        # untouched on a plain keystroke), the two toggles and, for the
        # location sort, the block order. A strong-ref tuple keeps the
        # comparison O(1) via identity shortcuts; sorting 5k+ names on
        # every seam call is the cost this skips.
        names_key: tuple[object, ...] = (
            doc.bookmarks,
            self._bm_by_location,
            self._bm_hidden,
            doc.blocks if self._bm_by_location else None,
        )
        if self._bm_names_key != names_key:
            self._bm_names = visible_bookmark_names(
                doc, by_location=self._bm_by_location, hidden=self._bm_hidden
            )
            self._bm_names_key = names_key
        names = self._bm_names
        bm_query = self._bm_filter_text.strip().casefold()
        if bm_query:
            names = [n for n in names if bm_query in n.casefold()]
        render_key: tuple[object, ...] = (names_key, bm_query, self._app.theme_name)
        if self._bm_render_key == render_key:
            return
        layout = self.marks_layout
        if len(names) > _VIRTUAL_MARKS_THRESHOLD:
            _clear(layout)
            self.marks_scroll.hide()
            self._show_virtual_bookmarks(names)
            self._bm_render_key = render_key
            return
        if self._bm_virtual is not None:
            self._bm_virtual.hide()
        self.marks_scroll.show()
        _clear(layout)
        if not names:
            has_any_bookmarks = bool(doc.bookmarks)
            if bm_query:
                msg = tl("No matching bookmarks.")
            elif not has_any_bookmarks or self._bm_hidden:
                msg = tl(
                    "No bookmarks. Select text (or place the caret) and press + to add one."
                )
            else:
                msg = tl(
                    'No visible bookmarks. Enable "Hidden bookmarks" to include hidden entries.'
                )
            empty = _empty_label(msg, self.marks_host)
            layout.addWidget(empty)
            self._bm_render_key = render_key
            return
        theme = self._app.theme_name
        t = tokens_for(theme)
        row_qss = (
            f"QFrame#sw-nav-bm-row {{ background: {t.surface_card}; "
            f"border: 1px solid {t.border_subtle}; border-radius: {RADIUS_SM}px; }}"
            f"QFrame#sw-nav-bm-row:hover {{ background: {t.surface_hover}; "
            f"border-color: {t.border_strong}; }}"
        )
        go_qss = (
            f"QPushButton {{ background: transparent; color: {t.ink_primary}; "
            "border: none; text-align: left; padding: 4px 4px; font-size: 12px; }"
        )
        badge_qss = (
            f"QLabel {{ background: {t.surface_subtle}; color: {t.ink_muted}; "
            f"border: 1px solid {t.border_subtle}; border-radius: 3px; "
            "padding: 1px 5px; font-size: 10px; font-weight: 600; }"
        )
        bookmarks_map = doc.bookmarks or {}
        for name in names:
            mark = bookmarks_map.get(name)
            page_no: int | None = None
            snippet = ""
            if mark is not None:
                p_idx = self._app.block_page(mark.start.block_id)
                if p_idx is not None:
                    page_no = p_idx
                blk = get_block_by_id(doc, mark.start.block_id)
                if isinstance(blk, Paragraph):
                    raw_txt = "".join(r.text for r in blk.runs).strip()
                    if raw_txt:
                        snippet = raw_txt[:42] + ("\u2026" if len(raw_txt) > 42 else "")
            row = QFrame(self.marks_host)
            row.setObjectName("sw-nav-bm-row")
            row.setStyleSheet(row_qss)
            row.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            row.customContextMenuRequested.connect(
                lambda pos, key=name, widget=row: self._open_bookmark_context_menu(
                    widget.mapToGlobal(pos), key
                )
            )
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(6, 2, 4, 2)
            row_layout.setSpacing(4)
            go = QPushButton(name, row)
            go.setCursor(Qt.CursorShape.PointingHandCursor)
            go.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            go.setMinimumWidth(0)
            tip = f'Go to "{name}"'
            if snippet:
                tip = f'{tip} — {snippet}'
            go.setToolTip(tip)
            go.setStyleSheet(go_qss)
            set_control_icon(go, ICONS["bookmark"], 13, ink=t.accent_text)
            go.clicked.connect(lambda _=False, key=name: self._reveal_bookmark(key))
            row_layout.addWidget(go, 1)
            if page_no is not None:
                pg = QLabel(f"p. {page_no}", row)
                pg.setObjectName("sw-nav-bm-page")
                pg.setStyleSheet(badge_qss)
                row_layout.addWidget(pg, 0)
            row_layout.addWidget(
                self._mark_button(
                    row,
                    "stylePencil",
                    tl("Rename bookmark"),
                    partial(self._rename_bookmark, name),
                )
            )
            row_layout.addWidget(
                self._mark_button(
                    row,
                    "trash",
                    tl("Delete bookmark"),
                    partial(self._delete_bookmark, name),
                )
            )
            layout.addWidget(row)
        self._bm_render_key = render_key

    def _show_virtual_bookmarks(self, names: list[str]) -> None:
        """Display a large bookmark list with controls for the selected row."""
        if self._bm_virtual is None:
            theme = self._app.theme_name
            panel = self._panels["marks"]
            host = QWidget(panel)
            layout = QVBoxLayout(host)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(4)
            view = QListView(host)
            view.setObjectName("virtualBookmarks")
            view.setAccessibleName(tl("Bookmarks"))
            view.setUniformItemSizes(True)
            view.setItemDelegate(_PaddedItemDelegate(view))
            view.setStyleSheet(_nav_list_qss(theme))
            model = QStringListModel(view)
            view.setModel(model)
            layout.addWidget(view, 1)

            actions = QHBoxLayout()
            actions.setContentsMargins(4, 2, 4, 4)
            actions.setSpacing(6)
            self._bm_rename = QToolButton(host)
            self._bm_rename.setText(tl("Rename"))
            self._bm_rename.setAccessibleName(tl("Rename selected bookmark"))
            self._bm_rename.setToolTip(tl("Rename selected bookmark"))
            self._bm_rename.setStyleSheet(_nav_action_qss(theme))
            self._bm_delete = QToolButton(host)
            self._bm_delete.setText(tl("Delete"))
            self._bm_delete.setAccessibleName(tl("Delete selected bookmark"))
            self._bm_delete.setToolTip(tl("Delete selected bookmark"))
            self._bm_delete.setStyleSheet(_nav_action_qss(theme))
            actions.addWidget(self._bm_rename)
            actions.addWidget(self._bm_delete)
            actions.addStretch(1)
            layout.addLayout(actions)
            self._panel_layouts["marks"].addWidget(host, 1)
            self._bm_virtual = host
            self._bm_view = view
            self._bm_model = model

            def selected_name() -> str | None:
                index = view.currentIndex()
                value = model.data(index, Qt.ItemDataRole.DisplayRole)
                return value if isinstance(value, str) else None

            def selection_changed(*_args: object) -> None:
                enabled = selected_name() is not None
                if self._bm_rename is not None:
                    self._bm_rename.setEnabled(enabled)
                if self._bm_delete is not None:
                    self._bm_delete.setEnabled(enabled)

            def reveal(index: QModelIndex) -> None:
                value = model.data(index, Qt.ItemDataRole.DisplayRole)
                if isinstance(value, str):
                    self._reveal_bookmark(value)

            def rename() -> None:
                name = selected_name()
                if name is not None:
                    self._rename_bookmark(name)

            def delete() -> None:
                name = selected_name()
                if name is not None:
                    self._delete_bookmark(name)

            view.clicked.connect(reveal)
            view.activated.connect(reveal)
            view.selectionModel().currentChanged.connect(selection_changed)
            self._bm_rename.clicked.connect(rename)
            self._bm_delete.clicked.connect(delete)
        self._bm_model.setStringList(names)
        if self._bm_rename is not None:
            self._bm_rename.setEnabled(False)
        if self._bm_delete is not None:
            self._bm_delete.setEnabled(False)
        self._bm_virtual.show()

    def _mark_button(
        self, parent: QWidget, icon_key: str, tip: str, on_click: Callable[[], None]
    ) -> QToolButton:
        t = tokens_for(self._app.theme_name)
        button = QToolButton(parent)
        set_control_icon(button, ICONS.get(icon_key, ""), 15, resize=False, ink=t.ink_secondary)
        button.setToolTip(tip)
        button.setAutoRaise(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFixedWidth(26)
        button.setFixedHeight(26)
        button.setStyleSheet(
            f"QToolButton {{ border: none; border-radius: 4px; background: transparent; }}"
            f"QToolButton:hover {{ background: {t.surface_hover}; }}"
        )
        button.clicked.connect(lambda _=False: on_click())
        return button

    def _existing_bookmarks(self) -> list[str]:
        return list((self._app.runtime.doc.bookmarks or {}).keys())

    def _on_add_bookmark(self) -> None:
        def submit(name: str) -> None:
            self._app.runtime.dispatch(add_bookmark_cmd(name.strip()))
            self._app.focus_editor()
            self.refresh_bookmarks()

        show_input_dialog(
            InputDialogOptions(
                title="Add bookmark",
                label="Bookmark name",
                placeholder="e.g. Introduction",
                ok_label="Add",
                validate=lambda v: bookmark_name_error(v, None, self._existing_bookmarks()),
                on_submit=submit,
                theme=self._app.theme_name,
            )
        )

    def _rename_bookmark(self, name: str) -> None:
        def submit(next_name: str) -> None:
            if next_name.strip() != name:
                self._app.runtime.dispatch(rename_bookmark_cmd(name, next_name.strip()))
            self._app.focus_editor()

        show_input_dialog(
            InputDialogOptions(
                title="Rename bookmark",
                label="Bookmark name",
                initial=name,
                ok_label="Rename",
                validate=lambda v: bookmark_name_error(v, name, self._existing_bookmarks()),
                on_submit=submit,
                theme=self._app.theme_name,
            )
        )

    def _delete_bookmark(self, name: str) -> None:
        self._app.runtime.dispatch(remove_bookmark_cmd(name))
        self._app.focus_editor()
        self.refresh_bookmarks()

    def _reveal_bookmark(self, name: str) -> None:
        self._app.reveal_bookmark(name)

    def _on_bm_sort_changed(self, index: int) -> None:
        self._bm_by_location = bool(self.bm_sort.itemData(index))
        self.refresh_bookmarks()

    def _on_bm_hidden_toggled(self, checked: bool) -> None:
        self._bm_hidden = checked
        self.refresh_bookmarks()

    def _on_bm_filter_changed(self, text: str) -> None:
        self._bm_filter_text = text
        self.refresh_bookmarks()

    def _open_bookmark_context_menu(self, global_pos: QPoint, name: str) -> None:
        from PySide6.QtGui import QGuiApplication

        from solidwriting.ui.context_menu import MenuSeparator

        def _copy_link() -> None:
            cb = QGuiApplication.clipboard()
            if cb is not None:
                cb.setText(f"#{name}")

        entries: list[MenuEntry] = [
            MenuItem(kind="item", label=tl("Go to"), on_click=lambda: self._reveal_bookmark(name)),
            MenuItem(
                kind="item",
                label=tl("Rename\u2026"),
                on_click=lambda: self._rename_bookmark(name),
            ),
            MenuItem(kind="item", label=tl("Copy bookmark link"), on_click=_copy_link),
            MenuSeparator(kind="sep"),
            MenuItem(
                kind="item",
                label=tl("Delete"),
                danger=True,
                on_click=lambda: self._delete_bookmark(name),
            ),
        ]
        show_context_menu(global_pos.x(), global_pos.y(), entries, theme=self._app.theme_name)


class _PanesOrganizeHost:
    """
    for the Navigator's ``Reorder pages…`` action (the ribbon's twin is
    ``ribbon_commands._OrganizePagesHost``)."""

    def __init__(self, app: EditorApp) -> None:
        self._app = app

    def get_document(self) -> Document:
        return self._app.document

    def get_layout_tree(self) -> Any:
        return self._app.tree

    def dispatch(self, cmd: Any) -> None:
        self._app.runtime.dispatch(cmd)

    def reveal_block(self, block_id: str) -> None:
        self._app.reveal_block(block_id)


# ===========================================================================
# 8. Review pane
# ===========================================================================

_COMMENT_STYLE: Final[CharStyle] = make_default_char_style()


def _comment_fragment(text: str) -> Fragment:
    return (Run(text=text, style=_COMMENT_STYLE),)


@dataclass(frozen=True, slots=True)
class _ReplyBox:
    """The two handles ``_thread_actions`` needs from ``_reply_box``."""

    widget: QWidget
    text: Any


class ReviewPane(QWidget):

    def __init__(self, app: EditorApp, container: QWidget) -> None:
        super().__init__(container)
        self._app = app
        self._open = False
        self._active_tab: Literal["suggestions", "comments"] = "suggestions"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # header
        head = QWidget(self)
        head_layout = QHBoxLayout(head)
        head_layout.setContentsMargins(10, 8, 6, 6)
        title = QLabel("Review", head)
        _style_pane_title(title)
        close_btn = QToolButton(head)
        close_btn.setText("\u00d7")
        close_btn.setToolTip("Close review pane")
        close_btn.setAccessibleName("Close review pane")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setFixedSize(26, 26)
        close_btn.setAutoRaise(True)
        close_btn.clicked.connect(lambda _=False: self._app.set_review_open(False))
        self._close_btn = close_btn
        head_layout.addWidget(title, 1)
        head_layout.addWidget(close_btn)
        layout.addWidget(head)
        self._div_top = _pane_divider(self, self._app.theme_name)
        layout.addWidget(self._div_top)

        # tabs
        tabs = QWidget(self)
        tabs.setObjectName("sw-review-tabs")
        tabs_layout = QHBoxLayout(tabs)
        tabs_layout.setContentsMargins(8, 2, 8, 2)
        tabs_layout.setSpacing(6)
        self.tab_sug = QToolButton(tabs)
        self.tab_sug.setObjectName("sw-review-tab-sug")
        self.tab_sug.setText("Suggestions")
        self.tab_sug.setCheckable(True)
        self.tab_sug.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tab_sug.clicked.connect(lambda _=False: self._select_tab("suggestions"))
        self.sug_pill = QLabel("0", tabs)
        self.sug_pill.setObjectName("sw-review-pill-sug")
        self.sug_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.tab_com = QToolButton(tabs)
        self.tab_com.setObjectName("sw-review-tab-com")
        self.tab_com.setText("Comments")
        self.tab_com.setCheckable(True)
        self.tab_com.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tab_com.clicked.connect(lambda _=False: self._select_tab("comments"))
        self.com_pill = QLabel("0", tabs)
        self.com_pill.setObjectName("sw-review-pill-com")
        self.com_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tabs_layout.addWidget(self.tab_sug)
        tabs_layout.addWidget(self.sug_pill)
        tabs_layout.addSpacing(6)
        tabs_layout.addWidget(self.tab_com)
        tabs_layout.addWidget(self.com_pill)
        tabs_layout.addStretch(1)
        layout.addWidget(tabs)
        self._div_tabs = _pane_divider(self, self._app.theme_name)
        layout.addWidget(self._div_tabs)
        self._review_limit = 80

        # body
        self.body = QWidget(self)
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(10, 10, 10, 10)
        self.body_layout.setSpacing(8)
        self.body_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        # The review body scrolls when its content overflows.
        layout.addWidget(_scroll_area(self.body, self), 1)

    def _select_tab(self, tab: Literal["suggestions", "comments"]) -> None:
        self._active_tab = tab
        self.build()

    def set_open(self, value: bool) -> None:
        self._open = value
        if value:
            self.build()

    def refresh_review(self) -> None:
        if self._open:
            self.build()

    def apply_theme(self, theme: ThemeName) -> None:
        if getattr(self, "_applying_theme", False):
            return
        self._applying_theme = True
        try:
            t = tokens_for(theme)
            div_pal = palette_with(theme, {QPalette.ColorRole.Window: t.border_subtle})
            for div in (getattr(self, "_div_top", None), getattr(self, "_div_tabs", None)):
                if div is not None:
                    div.setPalette(div_pal)
            if hasattr(self, "_close_btn"):
                self._close_btn.setStyleSheet(
                    f"QToolButton {{ color: {t.ink_secondary}; border-radius: 4px;"
                    " font-size: 16px; }"
                    f"QToolButton:hover {{ background: {t.surface_hover};"
                    f" color: {t.ink_primary}; }}"
                )
            self._style_tab_bar()
            if self._open:
                self.build()
        finally:
            self._applying_theme = False

    def _style_tab_bar(self) -> None:
        t = tokens_for(self._app.theme_name)
        for btn, pill, active in (
            (self.tab_sug, self.sug_pill, self._active_tab == "suggestions"),
            (self.tab_com, self.com_pill, self._active_tab == "comments"),
        ):
            bar_color = t.accent_fill if active else "transparent"
            ink_color = t.accent_text if active else t.ink_secondary
            weight = "700" if active else "500"
            btn.setStyleSheet(
                f"QToolButton {{ background: transparent; color: {ink_color}; "
                f"border: none; border-bottom: 2px solid {bar_color}; "
                f"padding: 6px 2px 5px 2px; font-size: 12px; font-weight: {weight}; }}"
                f"QToolButton:hover {{ color: {t.ink_primary}; }}"
            )
            pill_bg = t.accent_subtle if active else t.surface_subtle
            pill_fg = t.accent_text if active else t.ink_muted
            pill.setMinimumWidth(18)
            pill.setStyleSheet(
                f"QLabel {{ background: {pill_bg}; color: {pill_fg}; "
                f"border-radius: 8px; padding: 1px 6px; font-size: 10px; font-weight: 700; }}"
            )

    def build(self) -> None:
        review = self._app.runtime.review
        self.sug_pill.setText(str(len(review.suggestions)))
        self.com_pill.setText(str(open_thread_count(review)))
        self.tab_sug.setChecked(self._active_tab == "suggestions")
        self.tab_com.setChecked(self._active_tab == "comments")
        self._style_tab_bar()
        _clear(self.body_layout)
        if self._active_tab == "suggestions":
            self._render_suggestions(review)
        else:
            self._render_comments(review)
        _theme_pane_controls(self, self._app.theme_name)
        self._style_tab_bar()

    def _empty_state(self, icon: str, text: str) -> None:
        t = tokens_for(self._app.theme_name)
        box = QFrame(self.body)
        box.setObjectName("sw-review-empty")
        box.setStyleSheet(
            f"QFrame#sw-review-empty {{ background: {t.surface_subtle}; "
            f"border: 1px solid {t.border_subtle}; border-radius: 6px; }}"
        )
        box_layout = QVBoxLayout(box)
        box_layout.setContentsMargins(14, 18, 14, 18)
        box_layout.setSpacing(6)
        if icon:
            ico = QLabel(icon, box)
            ico.setAlignment(Qt.AlignmentFlag.AlignCenter)
            box_layout.addWidget(ico)
        message = QLabel(text, box)
        message.setWordWrap(True)
        message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        message.setStyleSheet(f"QLabel {{ color: {t.ink_secondary}; font-size: 12px; }}")
        box_layout.addWidget(message)
        self.body_layout.addWidget(box)

    def _button(self, cls: str, label: str, on_click: Callable[[], None]) -> QPushButton:
        button = QPushButton(label)
        t = tokens_for(self._app.theme_name)
        if "sw-btn-primary" in cls:
            qss = (
                f"QPushButton {{ background: {t.accent_fill}; color: {t.accent_ink}; "
                f"border: 1px solid {t.accent_fill}; border-radius: 4px; "
                "padding: 4px 10px; font-size: 11px; font-weight: 600; }"
                f"QPushButton:hover {{ background: {t.accent_hover_fill}; }}"
            )
        elif "sw-btn-reject" in cls:
            qss = (
                f"QPushButton {{ background: {t.surface_card}; color: {t.danger_ink}; "
                f"border: 1px solid {t.border_strong}; border-radius: 4px; "
                "padding: 3px 8px; font-size: 11px; font-weight: 600; }"
                f"QPushButton:hover {{ background: {t.danger_fill}; "
                f"border-color: {t.danger_ink}; }}"
            )
        elif "sw-btn-accept" in cls:
            qss = (
                f"QPushButton {{ background: {t.accent_subtle}; color: {t.accent_text}; "
                f"border: 1px solid {t.accent_fill}; border-radius: 4px; "
                "padding: 3px 8px; font-size: 11px; font-weight: 600; }"
                f"QPushButton:hover {{ background: {t.accent_fill}; color: {t.accent_ink}; }}"
            )
        else:
            qss = (
                f"QPushButton {{ background: {t.surface_card}; color: {t.ink_primary}; "
                f"border: 1px solid {t.border_strong}; border-radius: 4px; "
                "padding: 3px 8px; font-size: 11px; font-weight: 600; }"
                f"QPushButton:hover {{ background: {t.surface_hover}; }}"
            )
        button.setStyleSheet(qss)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda _=False: on_click())
        return button

    def _render_suggestions(self, review: ReviewLayer) -> None:
        if not review.suggestions:
            self._empty_state(
                "",
                "No suggestions yet. Switch the mode to Suggesting and edit, "
                "and your changes become tracked proposals here.",
            )
            return
        t = tokens_for(self._app.theme_name)
        bar = QWidget(self.body)
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(0, 0, 0, 0)
        bar_layout.setSpacing(6)
        bar_layout.addWidget(
            self._button("sw-btn sw-btn-accept sw-btn-sm", "\u2713 Accept all",
                         self._accept_all)
        )
        bar_layout.addWidget(
            self._button("sw-btn sw-btn-reject sw-btn-sm", "\u2717 Reject all",
                         self._reject_all)
        )
        bar_layout.addStretch(1)
        self.body_layout.addWidget(bar)
        for card in suggestion_cards(review, self._app.now_ms()):
            widget = _ClickWidget(
                self.body, partial(self._app.reveal_review, card.id)
            )
            widget.setObjectName("sw-review-sug-card")
            widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            accent = card.author_color or t.accent_fill
            widget.setProperty("--sw-author", accent)
            widget.setStyleSheet(
                f"QWidget#sw-review-sug-card {{ background: {t.surface_card}; "
                f"border: 1px solid {t.border_subtle}; border-left: 3px solid {accent}; "
                "border-radius: 6px; }"
            )
            top = QWidget(widget)
            top_layout = QVBoxLayout(top)
            top_layout.setContentsMargins(0, 0, 0, 0)
            top_layout.setSpacing(2)
            kind = QWidget(top)
            kind_layout = QHBoxLayout(kind)
            kind_layout.setContentsMargins(0, 0, 0, 0)
            kind_layout.setSpacing(6)
            verb_lbl = QLabel(card.verb, kind)
            verb_lbl.setStyleSheet(
                f"QLabel {{ color: {t.ink_primary}; font-size: 12px; font-weight: 600; }}"
            )
            kind_layout.addWidget(verb_lbl)
            kind_layout.addStretch(1)
            meta = QLabel(card.meta, top)
            meta.setWordWrap(True)
            meta.setStyleSheet(f"QLabel {{ color: {t.ink_muted}; font-size: 11px; }}")
            top_layout.addWidget(kind)
            top_layout.addWidget(meta)
            actions = QWidget(widget)
            actions_layout = QHBoxLayout(actions)
            actions_layout.setContentsMargins(0, 4, 0, 0)
            actions_layout.setSpacing(6)
            suggestion_id = card.id
            actions_layout.addWidget(
                self._button(
                    "sw-btn sw-btn-accept sw-btn-sm",
                    "\u2713 Accept",
                    partial(self._accept_one, suggestion_id),
                )
            )
            actions_layout.addWidget(
                self._button(
                    "sw-btn sw-btn-reject sw-btn-sm",
                    "\u2717 Reject",
                    partial(self._reject_one, suggestion_id),
                )
            )
            actions_layout.addStretch(1)
            widget_layout = QVBoxLayout(widget)
            widget_layout.setContentsMargins(10, 8, 10, 8)
            widget_layout.setSpacing(4)
            widget_layout.addWidget(top)
            widget_layout.addWidget(actions)
            self.body_layout.addWidget(widget)

    def _render_comments(self, review: ReviewLayer) -> None:
        t = tokens_for(self._app.theme_name)
        new_btn = self._button(
            "sw-btn sw-btn-primary sw-btn-sm",
            "+ Add comment",
            self._app.new_comment,
        )
        new_btn.setObjectName("sw-review-add-comment")
        new_btn.setMinimumHeight(30)
        new_btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.body_layout.addWidget(new_btn)
        if not review.threads:
            self._empty_state(
                "",
                "No comments yet. Select text in the document and click "
                "Add comment to start a discussion.",
            )
            return
        threads = review.threads
        visible_threads = threads[: self._review_limit]
        for thread in visible_threads:
            card = _ClickWidget(self.body, partial(self._app.reveal_review, thread.id))
            card.setObjectName("sw-review-thread-card")
            card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            stripe = (
                color_for_id(thread.comments[0].author.id)
                if thread.comments
                else t.accent_fill
            )
            if thread.status == "resolved":
                stripe = t.border_strong
            card_bg = t.surface_subtle if thread.status == "resolved" else t.surface_card
            card.setStyleSheet(
                f"QWidget#sw-review-thread-card {{ background: {card_bg}; "
                f"border: 1px solid {t.border_subtle}; border-left: 3px solid {stripe}; "
                "border-radius: 6px; }"
            )
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(10, 8, 10, 8)
            card_layout.setSpacing(6)
            for idx, comment in enumerate(thread.comments):
                if idx > 0:
                    sep = QFrame(card)
                    sep.setFrameShape(QFrame.Shape.HLine)
                    sep.setFixedHeight(1)
                    sep.setStyleSheet(f"background: {t.border_subtle}; border: none;")
                    card_layout.addWidget(sep)
                card_layout.addWidget(self._comment_row(comment))
            reply_holder: list[_ReplyBox] = []

            def ensure_reply_box(
                tr: CommentThread = thread,
                lay: QVBoxLayout = card_layout,
                holder: list[_ReplyBox] = reply_holder,
            ) -> _ReplyBox:
                if not holder:
                    rb = self._reply_box(tr)
                    lay.addWidget(rb.widget)
                    holder.append(rb)
                return holder[0]

            card_layout.addWidget(self._thread_actions(thread, ensure_reply_box))
            self.body_layout.addWidget(card)
        remaining = len(threads) - len(visible_threads)
        if remaining > 0:
            def _load_more() -> None:
                self._review_limit += 80
                self.build()

            self.body_layout.addWidget(
                self._button(
                    "sw-btn sw-btn-ghost sw-btn-sm",
                    f"Show more comments ({remaining} remaining)",
                    _load_more,
                )
            )

    def _comment_row(self, comment: Comment) -> QWidget:
        t = tokens_for(self._app.theme_name)
        row = QWidget(self.body)
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(8)
        avatar = QLabel(initials(comment.author), row)
        avatar.setFixedSize(24, 24)
        avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tint = color_for_id(comment.author.id)
        avatar.setStyleSheet(
            f"QLabel {{ background: {tint}; color: {_avatar_ink(tint)}; "
            "border-radius: 12px; font-size: 10px; font-weight: 700; }"
        )
        row_layout.addWidget(avatar, 0, Qt.AlignmentFlag.AlignTop)
        main = QWidget(row)
        main_layout = QVBoxLayout(main)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(2)
        who = QWidget(main)
        who_layout = QHBoxLayout(who)
        who_layout.setContentsMargins(0, 0, 0, 0)
        who_layout.setSpacing(6)
        name_lbl = QLabel(author_name(comment.author), who)
        name_lbl.setMinimumWidth(0)
        name_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        name_lbl.setStyleSheet(
            f"QLabel {{ color: {t.ink_primary}; font-size: 12px; font-weight: 600; }}"
        )
        when = QLabel(time_ago(comment.created_at, self._app.now_ms()), who)
        when.setStyleSheet(f"QLabel {{ color: {t.ink_muted}; font-size: 10px; }}")
        who_layout.addWidget(name_lbl, 1)
        who_layout.addWidget(when)
        body = QLabel(main)
        body.setWordWrap(True)
        body.setStyleSheet(f"QLabel {{ color: {t.ink_primary}; font-size: 12px; }}")
        segments = segment_comment_body(
            "".join(run.text for run in comment.body), comment.mentions or ()
        )
        body.setText("".join(seg.text for seg in segments))
        main_layout.addWidget(who)
        main_layout.addWidget(body)
        row_layout.addWidget(main, 1)
        return row

    def _reply_box(self, thread: CommentThread) -> _ReplyBox:
        from PySide6.QtWidgets import QPlainTextEdit

        t = tokens_for(self._app.theme_name)
        box = QWidget(self.body)
        box_layout = QVBoxLayout(box)
        box_layout.setContentsMargins(0, 4, 0, 0)
        box_layout.setSpacing(4)
        area = QPlainTextEdit(box)
        area.setPlaceholderText("Write a reply\u2026")
        area.setFixedHeight(56)
        area.setStyleSheet(
            f"QPlainTextEdit {{ background: {t.surface_subtle}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_strong}; border-radius: 4px; padding: 4px 6px; }}"
        )
        box_layout.addWidget(area)

        def send() -> None:
            value = area.toPlainText().strip()
            if not value:
                return
            self._app.reply_to_comment(thread.id, _comment_fragment(value), ())
            self._app.focus_editor()

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addStretch(1)
        send_btn = self._button("sw-btn sw-btn-primary sw-btn-sm", "Send", send)
        row.addWidget(send_btn)
        box_layout.addLayout(row)
        return _ReplyBox(widget=box, text=area)

    def _thread_actions(
        self, thread: CommentThread, ensure_reply_box: Callable[[], _ReplyBox]
    ) -> QWidget:
        t = tokens_for(self._app.theme_name)
        actions = QWidget(self.body)
        layout = QHBoxLayout(actions)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(6)
        if thread.status == "resolved":
            tag = QLabel("\u2713 Resolved", actions)
            tag.setStyleSheet(
                f"QLabel {{ background: {t.success_fill}; color: {t.success_ink}; "
                "border-radius: 4px; padding: 2px 6px; font-size: 10px; font-weight: 600; }"
            )
            layout.addWidget(tag)
            layout.addWidget(
                self._button(
                    "sw-btn sw-btn-ghost sw-btn-sm",
                    "Reopen",
                    partial(self._resolve, thread.id, False),
                )
            )
        else:
            def open_reply() -> None:
                rb = ensure_reply_box()
                rb.widget.show()
                rb.text.setFocus()

            layout.addWidget(
                self._button("sw-btn sw-btn-ghost sw-btn-sm", "Reply", open_reply)
            )
            layout.addWidget(
                self._button(
                    "sw-btn sw-btn-ghost sw-btn-sm",
                    "Resolve",
                    partial(self._resolve, thread.id, True),
                )
            )
            layout.addWidget(
                self._button(
                    "sw-btn sw-btn-reject sw-btn-sm",
                    "Delete",
                    partial(self._delete_thread, thread.id),
                )
            )
        if thread.status == "resolved":
            layout.addWidget(
                self._button(
                    "sw-btn sw-btn-reject sw-btn-sm",
                    "Delete",
                    partial(self._delete_thread, thread.id),
                )
            )
        layout.addStretch(1)
        return actions

    # acceptance / rejection

    def _accept_all(self) -> None:
        app = self._app
        app.runtime.commit_resolution(
            accept_all_suggestions(app.runtime.doc, app.runtime.review)
        )
        app.focus_editor()

    def _reject_all(self) -> None:
        app = self._app
        app.runtime.commit_resolution(
            reject_all_suggestions(app.runtime.doc, app.runtime.review)
        )
        app.focus_editor()

    def _accept_one(self, suggestion_id: str) -> None:
        app = self._app
        app.runtime.commit_resolution(
            accept_suggestion(app.runtime.doc, app.runtime.review, suggestion_id)
        )
        app.focus_editor()

    def _reject_one(self, suggestion_id: str) -> None:
        app = self._app
        app.runtime.commit_resolution(
            reject_suggestion(app.runtime.doc, app.runtime.review, suggestion_id)
        )
        app.focus_editor()

    def _resolve(self, thread_id: str, resolved: bool) -> None:
        self._app.runtime.resolve_thread(thread_id, resolved)
        self._app.focus_editor()

    def _delete_thread(self, thread_id: str) -> None:
        """Delete the whole thread - OOXML's Delete Comment (the review pane
        had no delete until now)."""
        self._app.runtime.remove_thread(thread_id)
        self._app.focus_editor()


# ===========================================================================
# 9. Inspector
# ===========================================================================


class InspectorPane(QWidget):
    """
    A breadcrumb scope trail heads the panel; below it the sections render
    outer→inner (Page → Table → Paragraph → Text) and each is a collapsible
    disclosure whose collapsed header keeps a live one-line value summary.
    """

    def __init__(self, app: EditorApp, container: QWidget) -> None:
        super().__init__(container)
        self._app = app
        self._open = False
        self._overrides: dict[str, bool] = load_overrides(
            preference_store().get_item(OVERRIDE_KEY)
        )
        self._tightest = "Page"
        self._sections: dict[str, QWidget] = {}
        self._object_format_host: QWidget | None = None
        self._last_rebuild_sig: Any = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        head = QWidget(self)
        head_layout = QHBoxLayout(head)
        head_layout.setContentsMargins(10, 4, 6, 3)  # compact top (user request)
        self.title = QLabel("Inspector", head)
        _style_pane_title(self.title)
        close_btn = QToolButton(head)
        set_control_icon(close_btn, ICONS["close"], 14, resize=False)
        close_btn.setFixedSize(26, 26)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setToolTip("Close inspector")
        close_btn.setAccessibleName("Close inspector")
        close_btn.setAutoRaise(True)
        close_btn.clicked.connect(lambda _=False: self._app.set_inspector_open(False))
        self._close_btn = close_btn
        head_layout.addWidget(self.title, 1)
        head_layout.addWidget(close_btn)
        root.addWidget(head)
        root.addWidget(_pane_divider(self, self._app.theme_name))

        self.body = QWidget(self)
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(0)
        self.body_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setWidget(self.body)
        from solidwriting.ui.mobile_sheet import install_touch_scroll, is_mobile_viewport
        from solidwriting.ui.native_theme import scrollbar_stylesheet

        sb_qss = scrollbar_stylesheet(self._app.theme_name)
        scroll.verticalScrollBar().setStyleSheet(sb_qss)
        scroll.horizontalScrollBar().setStyleSheet(sb_qss)
        if is_mobile_viewport(
            self._app.window.width() or 1200,
            self._app.window.height() or 800,
            self,
        ):
            install_touch_scroll(scroll, horizontal=False, vertical=True)
        self._scroll = scroll
        root.addWidget(scroll, 1)

    def set_open(self, value: bool) -> None:
        self._open = value
        if value:
            self.rebuild()

    def is_open(self) -> bool:
        return self._open

    def set_object_format_widget(self, widget: QWidget | None) -> None:
        """Embed or clear a Chart/Diagram/Shape format widget inside the Inspector pane."""
        if self._object_format_host is not None and self._object_format_host is not widget:
            if shiboken6.isValid(self._object_format_host):
                self.body_layout.removeWidget(self._object_format_host)
                self._object_format_host.hide()
            self._object_format_host = None
        if widget is not None:
            if hasattr(widget, "set_embedded_mode"):
                widget.set_embedded_mode(True)
            if widget.parent() is not self.body:
                widget.setParent(self.body)
            self._object_format_host = widget
            if self.body_layout.indexOf(widget) < 0:
                self.body_layout.addWidget(widget, 1)
            widget.show()
            if hasattr(widget, "current_section_title"):
                self.title.setText(widget.current_section_title())

    def apply_theme(self, theme: ThemeName) -> None:
        if getattr(self, "_applying_theme", False):
            return
        self._applying_theme = True
        try:
            host = self._object_format_host
            if host is not None and shiboken6.isValid(host) and hasattr(host, "apply_theme"):
                host.apply_theme(theme)
            if self._open:
                self.rebuild()
        finally:
            self._applying_theme = False

    def refresh_inspector(self) -> None:
        if not self._open:
            return
        focus = self.focusWidget()
        if isinstance(focus, (QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox)):
            return
        self.rebuild()

    def rebuild(self) -> None:
        app = self._app
        fmt = app.current_format()
        selection = app.runtime.selection
        scope = scope_of(fmt, selection is not None)
        sec = app.runtime.doc.section
        sel_key = (
            (
                selection.anchor.block_id,
                selection.anchor.offset,
                selection.focus.block_id,
                selection.focus.offset,
            )
            if selection is not None
            else None
        )
        page_key = (
            sec.page_width_px,
            sec.page_height_px,
            sec.margin_px,
        )
        sig = (
            scope,
            fmt,
            sel_key,
            app.selected_object_id(),
            getattr(app, "_selected_chart_element", None),
            id(app.runtime.doc),
            page_key,
            app.theme_name,
            tuple(sorted(self._overrides.items())),
        )
        has_content = bool(self._sections or self._object_format_host is not None)
        if sig == self._last_rebuild_sig and has_content:
            return
        self._last_rebuild_sig = sig
        self._tightest = tightest_section(scope, fmt)
        obj_label = self._selected_object_label(fmt)
        self.title.setText(obj_label if scope == "object" else "Inspector")
        # Detach any embedded FormatObjectPane BEFORE _clear() so deleteLater() never destroys it.
        preserved_host = self._object_format_host
        if preserved_host is not None and shiboken6.isValid(preserved_host):
            self.body_layout.removeWidget(preserved_host)
            preserved_host.hide()
        else:
            self._object_format_host = None
        _clear(self.body_layout)
        self._sections.clear()
        self.body_layout.setContentsMargins(8, 6, 8, 8)
        self.body_layout.setSpacing(6)
        self._build_breadcrumb(scope, fmt, selection)
        if scope == "object":
            builder = getattr(app, "_prepare_inspector_object_format_widget", None)
            obj_widget = builder() if callable(builder) else None
            if obj_widget is not None:
                self.set_object_format_widget(obj_widget)
                _theme_pane_controls(self, self._app.theme_name)
                return
            self._empty(
                "Use the object's floating toolbar or right-click menu to work "
                "with this selection."
            )
            return
        self._build_page_section()
        if scope == "table":
            self._build_table_section()
        if scope in ("text", "table"):
            self._build_paragraph_section(fmt)
            self._build_text_section(fmt)
        _theme_pane_controls(self, self._app.theme_name)

    def _empty(self, text: str) -> None:
        label = QLabel(text, self.body)
        label.setWordWrap(True)
        label.setContentsMargins(12, 12, 12, 12)
        t = tokens_for(self._app.theme_name)
        label.setPalette(
            palette_with(self._app.theme_name, {QPalette.ColorRole.WindowText: t.ink_muted})
        )
        self.body_layout.addWidget(label)

    def _build_breadcrumb(self, scope: str, fmt: CurrentFormat, selection: Any) -> None:
        from solidwriting.model.text import paragraphs_of as _paragraphs

        doc = self._app.runtime.doc
        focus = selection.focus if selection is not None else None
        para_block = (
            next((p for p in _paragraphs(doc) if p.id == focus.block_id), None)
            if focus is not None
            else None
        )
        crumbs: list[tuple[str, Callable[[], None] | None]] = []
        if scope == "object":
            crumbs.append((self._selected_object_label(fmt), None))
        else:
            crumbs.append(("Page", lambda: self._app.set_selection(None)))
            if scope == "table" and focus is not None:
                ctx = table_cell_context(doc, focus.block_id)
                if ctx is not None:
                    table, _bi, ri, ci = ctx
                    crumbs.append(("Table", partial(self._select_table, table)))
                    cell = table_cell(table, ri, ci)
                    crumbs.append(("Cell", partial(self._select_cell, cell)))
            if para_block is not None:
                crumbs.append(
                    ("Paragraph", partial(self._select_paragraph, para_block))
                )
            if focus is not None:
                pos = focus
                crumbs.append(
                    (
                        "Text",
                        partial(
                            self._app.set_selection, _collapsed_selection(pos)
                        ),
                    )
                )
        row = QWidget(self.body)
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(8, 6, 8, 6)
        row_layout.setSpacing(4)
        itok = tokens_for(self._app.theme_name)
        for i, (label, action) in enumerate(crumbs):
            if i > 0:
                sep = QLabel("\u203a", row)
                sep.setStyleSheet(f"color: {itok.ink_muted}; font-weight: 600;")
                row_layout.addWidget(sep)
            button = QToolButton(row)
            button.setText(label)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            is_last = i == len(crumbs) - 1
            bg = itok.accent_subtle if is_last else itok.surface_card
            fg = itok.accent_text if is_last else itok.ink_primary
            bd = itok.accent_fill if is_last else itok.border_subtle
            button.setStyleSheet(
                f"QToolButton {{ background: {bg}; color: {fg}; "
                f"border: 1px solid {bd}; border-radius: 3px; "
                f"padding: 2px 7px; font-size: 11px; font-weight: {600 if is_last else 500}; }}"
                f"QToolButton:hover {{ background: {itok.surface_hover}; "
                f"border-color: {itok.accent_fill if is_last else itok.border_strong}; }}"
            )
            if action is not None:
                button.clicked.connect(lambda _=False, fn=action: self._crumb(fn))
            row_layout.addWidget(button)
        row_layout.addStretch(1)
        self.body_layout.addWidget(row)

    def _selected_object_label(self, fmt: CurrentFormat) -> str:
        """Return the specific display label for the currently selected page object."""
        if getattr(fmt, "in_chart", False):
            return tl("Chart")
        if getattr(fmt, "in_diagram", False):
            return tl("Diagram")
        bid = self._app.selected_object_id()
        if bid:
            blk = get_block_by_id(self._app.runtime.doc, bid)
            if isinstance(blk, ShapeBlock):
                if blk.chart is not None:
                    return tl("Chart")
                if blk.diagram is not None:
                    return tl("Diagram")
                if blk.text is not None:
                    return tl("Text Box")
                return tl("Shape")
        return tl("Shape") if fmt.shape_selected else tl("Image")

    def _crumb(self, action: Callable[[], None]) -> None:
        action()
        self._app.focus_editor()

    @staticmethod
    def _runs_len(block: Any) -> int:
        return _runs_len(block)

    def _select_table(self, table: TableBlock) -> None:
        from solidwriting.model.position import DocPosition, DocSelection

        if not table.rows:
            return
        first_row = table.rows[0]
        first_cell = first_row.cells[0] if first_row.cells else None
        last_row = table.rows[-1]
        last_cell = last_row.cells[-1] if last_row.cells else None
        first = next(
            (b for b in (first_cell.blocks if first_cell else ()) if b.kind == "paragraph"),
            None,
        )
        last = next(
            (
                b
                for b in reversed(list(last_cell.blocks if last_cell else ()))
                if b.kind == "paragraph"
            ),
            None,
        )
        if first is None or last is None:
            return
        self._app.set_selection(
            DocSelection(
                anchor=DocPosition(block_id=first.id, offset=0),
                focus=DocPosition(block_id=last.id, offset=self._runs_len(last)),
            )
        )

    def _select_cell(self, cell: TableCell | None) -> None:
        from solidwriting.model.position import DocPosition, DocSelection

        if cell is None:
            return
        para = next(
            (b for b in cell.blocks if b.kind == "paragraph"),
            None,
        )
        if para is None:
            return
        pos = DocPosition(block_id=para.id, offset=0)
        self._app.set_selection(DocSelection(anchor=pos, focus=pos))

    def _select_paragraph(self, paragraph: Paragraph) -> None:
        from solidwriting.model.position import DocPosition, DocSelection

        length = self._runs_len(paragraph)
        self._app.set_selection(
            DocSelection(
                anchor=DocPosition(block_id=paragraph.id, offset=0),
                focus=DocPosition(block_id=paragraph.id, offset=length),
            )
        )

    # section / row builders

    def _section(self, name: str, summary: str) -> tuple[QWidget, QVBoxLayout | None]:
        expanded = is_expanded(name, self._overrides, self._tightest)
        section = QWidget(self.body)
        outer = QVBoxLayout(section)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        header = QToolButton(section)
        header.setCheckable(True)
        header.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        header.setCursor(Qt.CursorShape.PointingHandCursor)
        header.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        header.setMinimumWidth(0)
        header.setArrowType(
            Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow
        )
        header.setChecked(expanded)
        header.setText(f"{name}  {summary}")  # one tight header line
        htok = tokens_for(self._app.theme_name)
        header.setStyleSheet(
            f"QToolButton {{ background: {htok.surface_subtle}; color: {htok.ink_primary}; "
            f"border: none; border-bottom: 1px solid {htok.border_subtle}; border-radius: 0px; "
            "padding: 6px 8px; text-align: left; font-weight: 600; }"
            f"QToolButton:hover {{ background: {htok.surface_hover}; }}"
            f"QToolButton:checked {{ background: {htok.surface_subtle}; "
            f"color: {htok.ink_primary}; border-bottom: 2px solid {htok.accent_fill}; }}"
        )
        header.clicked.connect(lambda _=False, key=name: self._toggle_section(key))
        outer.addWidget(header)
        body = QWidget(section)
        body_layout = QVBoxLayout(body)
        # Compact stack (user request: "the inspector rows shouldn't spread
        # out over the height") - the old (8,4,8,8)/6 spaced every property row
        # across the pane.
        body_layout.setContentsMargins(8, 1, 8, 3)
        body_layout.setSpacing(2)
        outer.addWidget(body)
        self._sections[name] = section
        self.body_layout.addWidget(section)
        # Collapsed sections still get a body, but ``None`` for the layout so
        # section's label in the same case).
        return (body, body_layout) if expanded else (body, None)

    def _toggle_section(self, name: str) -> None:
        self._overrides = toggle_override(name, self._overrides, self._tightest)
        persist_overrides(preference_store(), self._overrides)
        self.rebuild()

    def _row(self, parent: QVBoxLayout, label: str | None, *controls: QWidget) -> None:
        row = QWidget(parent.parentWidget())
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(8, 1, 8, 1)
        row_layout.setSpacing(4)
        if label is not None:
            caption = QLabel(label, row)
            row_layout.addWidget(caption, 0)
        for control in controls:
            row_layout.addWidget(control, 1)
        parent.addWidget(row)

    def _toggles(
        self,
        defs: Sequence[tuple[str, str, bool, Callable[[], None]]],
    ) -> QWidget:
        wrap = QWidget()
        wrap_layout = QHBoxLayout(wrap)
        wrap_layout.setContentsMargins(0, 0, 0, 0)
        wrap_layout.setSpacing(4)
        itok = tokens_for(self._app.theme_name)
        for label, tip, on, click in defs:
            button = QToolButton(wrap)
            button.setText(label)
            button.setToolTip(tip)
            button.setCheckable(True)
            button.setMinimumSize(30, 28)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            button.setChecked(on)
            button.setStyleSheet(
                f"QToolButton {{ background: {itok.surface_card}; color: {itok.ink_primary}; "
                f"border: 1px solid {itok.border_strong}; border-radius: 4px; "
                "padding: 2px 6px; font-weight: 600; }"
                f"QToolButton:hover {{ background: {itok.surface_hover}; }}"
                f"QToolButton:checked {{ background: {itok.accent_subtle}; "
                f"color: {itok.accent_text}; border-color: {itok.accent_fill}; }}"
            )
            button.clicked.connect(partial(self._click_and_focus, fn=click))
            wrap_layout.addWidget(button)
        return wrap

    def _click_and_focus(self, fn: Callable[[], None], _checked: bool = False) -> None:
        fn()
        self._app.focus_editor()

    def _select(
        self,
        options: Sequence[tuple[str, str]],
        value: str,
        on_change: Callable[[str], None],
    ) -> QComboBox:
        combo = QComboBox()
        combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        combo.setMinimumContentsLength(6)
        combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        for option_value, label in options:
            combo.addItem(label, option_value)
        index = combo.findData(value)
        combo.setCurrentIndex(index if index >= 0 else 0)
        combo.currentIndexChanged.connect(
            partial(self._on_option_changed, combo, on_change)
        )
        return combo

    def _on_option_changed(
        self,
        combo: QComboBox,
        fn: Callable[[str], None],
        _index: int = 0,
    ) -> None:
        fn(str(combo.currentData()))
        self._app.focus_editor()

    def _number(
        self,
        value: float,
        minimum: float,
        maximum: float,
        step: float,
        on_commit: Callable[[float], None],
    ) -> QSpinBox | QDoubleSpinBox:
        if step >= 1:
            box: QSpinBox | QDoubleSpinBox = QSpinBox()
            box.setRange(int(minimum), int(maximum))
            box.setSingleStep(int(step))
            box.setValue(int(value))
        else:
            decimal = QDoubleSpinBox()
            decimal.setRange(minimum, maximum)
            decimal.setSingleStep(step)
            decimal.setDecimals(2)
            decimal.setValue(value)
            box = decimal
        box.valueChanged.connect(partial(self._on_number_changed, box, on_commit))
        return box

    def _on_number_changed(
        self,
        box: QSpinBox | QDoubleSpinBox,
        fn: Callable[[float], None],
        value: float | int = 0.0,
    ) -> None:
        del box
        fn(float(value))

    def _build_text_section(self, fmt: CurrentFormat) -> None:
        body, layout = self._section("Text", text_summary(fmt))
        if layout is None:
            return
        fonts = toolbar_fonts(
            ToolbarFontsConfig(
                disable_builtin=self._app.config.fonts.disable_builtin,
                fonts=self._app.config.fonts.fonts,
            )
        )
        options = [(entry.value, entry.label) for entry in fonts]
        wanted = (fmt.font_family or "").lower()
        value = next(
            (v for v, _label in options if v.lower() == wanted),
            options[0][0] if options else "",
        )
        self._row(
            layout,
            "Font",
            self._select(
                options, value, lambda v: self._app.set_char_style({"font_family": v})
            ),
        )
        self._row(
            layout,
            "Size (pt)",
            self._number(
                to_pt(fmt.font_size_px if fmt.font_size_px is not None else 16),
                6,
                72,
                1,
                lambda pt: self._app.set_char_style(
                    {"font_size_px": min(96, max(6, from_pt(pt)))}
                ),
            ),
        )
        self._row(
            layout,
            "Style",
            self._toggles(
                (
                    ("B", "Bold", fmt.bold, lambda: self._app.toggle_style("bold")),
                    ("I", "Italic", fmt.italic, lambda: self._app.toggle_style("italic")),
                    (
                        "U",
                        "Underline",
                        fmt.underline,
                        lambda: self._app.toggle_style("underline"),
                    ),
                    (
                        "S",
                        "Strikethrough",
                        fmt.strikethrough,
                        lambda: self._app.toggle_style("strikethrough"),
                    ),
                )
            ),
        )
        self._row(
            layout,
            "Caps",
            self._toggles(
                (
                    (
                        "AB",
                        "All caps",
                        fmt.caps,
                        lambda: self._app.set_char_style({"caps": not fmt.caps}),
                    ),
                    (
                        "Ab",
                        "Small caps",
                        fmt.small_caps,
                        lambda: self._app.set_char_style(
                            {"small_caps": not fmt.small_caps}
                        ),
                    ),
                )
            ),
        )

    def _build_paragraph_section(self, fmt: CurrentFormat) -> None:
        para_style = self._app.current_para_style()
        body, layout = self._section("Paragraph", paragraph_summary(fmt, para_style))
        if layout is None:
            return
        aligns: tuple[Literal["left", "center", "right", "justify"], ...] = (
            "left",
            "center",
            "right",
            "justify",
        )
        self._row(
            layout,
            "Align",
            self._toggles(
                tuple(
                    (
                        a[:1].upper(),
                        a[:1].upper() + a[1:],
                        fmt.align == a,
                        partial(self._app.align_text, a),
                    )
                    for a in aligns
                )
            ),
        )
        line_height = para_style.line_height if para_style is not None else 1
        self._row(
            layout,
            "Line",
            self._select(
                (
                    ("1", "Single"),
                    ("1.15", "1.15"),
                    ("1.5", "1.5"),
                    ("2", "Double"),
                ),
                str(line_height),
                self._set_line_height,
            ),
        )
        before = para_style.space_before_px if para_style is not None else 0
        after = para_style.space_after_px if para_style is not None else 0
        self._row(
            layout,
            "Before (pt)",
            self._number(to_pt(before), 0, 200, 1,
                         lambda pt: self._set_space("space_before_px", pt)),
        )
        self._row(
            layout,
            "After (pt)",
            self._number(to_pt(after), 0, 200, 1,
                         lambda pt: self._set_space("space_after_px", pt)),
        )

    def _set_line_height(self, raw: str) -> None:
        patch: dict[str, Any] = {"line_height": float(raw)}
        patch["line_rule"] = None
        patch["line_height_px"] = None
        self._app.runtime.dispatch(set_para_props(patch))

    def _set_space(self, field: str, pt: float) -> None:
        self._app.runtime.dispatch(set_para_props({field: from_pt(max(0, pt))}))

    def _page_geometry(self) -> SectionGeometry:
        return page_setup_at(self._app.runtime.state())

    def _apply_page(
        self,
        mut: Callable[[SectionGeometry], SectionGeometry],
        *,
        mirror: bool | None = None,
    ) -> None:
        base = self._page_geometry()
        self._app.runtime.dispatch(apply_page_setup(mut(base), mirror_margins=mirror))

    def _build_page_section(self) -> None:
        geo = self._page_geometry()
        body, layout = self._section("Page", page_summary(geo))
        if layout is None:
            return
        landscape = geo.page_width_px > geo.page_height_px
        size_name = page_size_name(geo)
        size_options: list[tuple[str, str]] = [
            (name, name) for name in PL_SIZES
        ] + [("Custom", "Custom")]

        def set_size(key: str) -> None:
            size = PL_SIZES.get(key)
            if size is None:
                return
            w, h = size
            self._apply_page(
                lambda g: replace(
                    g,
                    page_width_px=(h if landscape else w),
                    page_height_px=(w if landscape else h),
                )
            )

        self._row(layout, "Size", self._select(size_options, size_name, set_size))

        def set_orientation(target: bool) -> None:
            if landscape == target:
                return
            self._apply_page(
                lambda g: replace(
                    g, page_width_px=g.page_height_px, page_height_px=g.page_width_px
                )
            )

        self._row(
            layout,
            "Orient",
            self._toggles(
                (
                    ("Portrait", "Portrait", not landscape, lambda: set_orientation(False)),
                    ("Landscape", "Landscape", landscape, lambda: set_orientation(True)),
                )
            ),
        )

        def set_margins(key: str) -> None:
            margins = PL_MARGINS.get(key)
            if margins is None:
                return
            # The margin box and the document's mirror flag move together, in
            # one undo step.
            self._apply_page(
                lambda g: replace(g, margin_px=margins),
                mirror=(key == PL_MIRROR_MARGIN_PRESET),
            )

        mirror_on = self._app.runtime.state().doc.mirror_margins

        def preset_is_current(key: str) -> bool:
            preset = PL_MARGINS[key]
            if (key == PL_MIRROR_MARGIN_PRESET) != mirror_on:
                return False  # Mirrored only matches with mirror margins on
            return all(
                abs(getattr(geo.margin_px, edge) - getattr(preset, edge)) < 0.5
                for edge in ("top", "right", "bottom", "left")
            )

        def current_margin_preset() -> str:
            for key in PL_MARGINS:
                if preset_is_current(key):
                    return key
            return "Custom"

        margin_options: list[tuple[str, str]] = [
            (key, key)
            for key in PL_MARGINS
        ] + [("Custom", "Custom")]
        self._row(
            layout,
            "Margins",
            self._select(margin_options, current_margin_preset(), set_margins),
        )

        def set_edge(field: str) -> Callable[[float], None]:
            def apply_edge(v: float) -> None:
                px = round(v * PX_PER_INCH)

                def mut(g: SectionGeometry) -> SectionGeometry:
                    return replace(g, margin_px=_margin(g.margin_px, field, px))

                self._apply_page(mut)

            return apply_edge

        top_box = self._number(inch_round(geo.margin_px.top), 0, 6, 0.1, set_edge("top"))
        btm_box = self._number(inch_round(geo.margin_px.bottom), 0, 6, 0.1, set_edge("bottom"))
        lft_box = self._number(inch_round(geo.margin_px.left), 0, 6, 0.1, set_edge("left"))
        rgt_box = self._number(inch_round(geo.margin_px.right), 0, 6, 0.1, set_edge("right"))
        for spin in (top_box, btm_box, lft_box, rgt_box):
            spin.setMinimumWidth(72)
        self._row(layout, "Top / Btm", self._pair(top_box, btm_box))
        self._row(layout, "Left / Rt", self._pair(lft_box, rgt_box))

        col_count = geo.columns.count if geo.columns is not None else 1
        self._row(
            layout,
            "Columns",
            self._select(
                (("1", "1"), ("2", "2"), ("3", "3")),
                str(min(3, col_count)),
                self._set_columns,
            ),
        )

    def _set_columns(self, raw: str) -> None:
        def mut(g: SectionGeometry) -> SectionGeometry:
            n = int(raw)
            if n <= 1:
                return replace(g, columns=None)
            gap = g.columns.gap_px if g.columns is not None else 36.0
            sep = g.columns.sep if g.columns is not None else False
            return replace(
                g, columns=ColumnsSpec(count=n, gap_px=gap, sep=bool(sep))
            )

        self._apply_page(mut)

    def _pair(self, a: QWidget, b: QWidget) -> QWidget:
        wrap = QWidget()
        layout = QHBoxLayout(wrap)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(a, 1)
        layout.addWidget(b, 1)
        return wrap

    def _build_table_section(self) -> None:
        doc = self._app.runtime.doc
        selection = self._app.runtime.selection
        if selection is None:
            return
        ctx = table_cell_context(doc, selection.focus.block_id)
        if ctx is None:
            return
        table, _bi, ri, ci = ctx
        row = table.rows[ri] if ri < len(table.rows) else None
        cell = table_cell(table, ri, ci)
        row_count = len(table.rows)
        col_count = table_column_count(table)
        body, layout = self._section(
            "Table",
            table_summary(row_count, col_count, table_has_borders(table)),
        )
        if layout is None:
            return

        v_align = cell.v_align if cell is not None and cell.v_align else "top"
        v_aligns: tuple[Literal["top", "center", "bottom"], ...] = (
            "top",
            "center",
            "bottom",
        )

        def set_v_align(value: Literal["top", "center", "bottom"]) -> None:
            self._app.runtime.dispatch(
                set_cell_v_align_cmd(None if value == "top" else value)
            )

        self._row(
            layout,
            "Cell",
            self._toggles(
                tuple(
                    (
                        a[:1].upper() + a[1:],
                        f"Vertical align {a}",
                        v_align == a,
                        partial(set_v_align, a),
                    )
                    for a in v_aligns
                )
            ),
        )

        dir_raw = cell.text_direction if cell is not None else None
        direction = dir_raw if dir_raw in ("tbRl", "btLr") else "lrTb"
        text_directions: dict[
            str, Literal["lrTb", "tbRl", "btLr", "lrTbV", "tbRlV", "tbLrV"]
        ] = {"lrTb": "lrTb", "tbRl": "tbRl", "btLr": "btLr"}
        self._row(
            layout,
            "Direction",
            self._select(
                (
                    ("lrTb", "Horizontal"),
                    ("tbRl", "Rotate 90\u00b0"),
                    ("btLr", "Rotate 270\u00b0"),
                ),
                str(direction),
                lambda v: self._app.runtime.dispatch(
                    set_cell_text_direction_cmd(text_directions.get(v))
                ),
            ),
        )

        height = row.props.height if row is not None and row.props is not None else None

        def set_height_rule(rule: str) -> None:
            row_rule = _ROW_RULES.get(rule)
            if row_rule is None:
                self._app.runtime.dispatch(set_row_height_at_selection_cmd(None))
                return
            value = height.value if height is not None and height.value > 0 else 40.0
            self._app.runtime.dispatch(
                set_row_height_at_selection_cmd(RowHeight(value=value, rule=row_rule))
            )

        self._row(
            layout,
            "Row height",
            self._select(
                (("none", "Auto"), ("atLeast", "At least"), ("exact", "Exactly")),
                height.rule if height is not None else "none",
                set_height_rule,
            ),
        )
        if height is not None:
            height_rule: Literal["atLeast", "exact"] = height.rule

            def set_height_px(n: float) -> None:
                if n > 0:
                    self._app.runtime.dispatch(
                        set_row_height_at_selection_cmd(
                            RowHeight(value=n, rule=height_rule)
                        )
                    )

            self._row(
                layout,
                "Height (px)",
                self._number(round(height.value), 1, 2000, 1, set_height_px),
            )

        cant_split = bool(row.props.cant_split) if row is not None and row.props else False
        repeat_header = bool(row.props.repeat_header) if row is not None and row.props else False
        self._row(
            layout,
            "Row",
            self._toggles(
                (
                    (
                        "Keep",
                        "Keep row together (don't split across pages)",
                        cant_split,
                        lambda: self._app.runtime.dispatch(
                            set_row_props_cmd({"cant_split": not cant_split})
                        ),
                    ),
                    (
                        "Header",
                        "Repeat as header row on every page",
                        repeat_header,
                        lambda: self._app.runtime.dispatch(
                            set_row_props_cmd({"repeat_header": not repeat_header})
                        ),
                    ),
                )
            ),
        )

        pw = table.preferred_width
        unit = table_width_unit(table)
        self._row(
            layout,
            "Width",
            self._select(
                (("full", "Full width"), ("pct", "% of page"), ("in", "Inches")),
                unit,
                lambda v: self._set_table_width(v, pw),
            ),
        )
        if pw is not None and pw.type == "pct":
            def set_pct(n: float) -> None:
                self._app.runtime.dispatch(
                    set_table_preferred_width_at_selection_cmd(
                        TablePreferredWidth(type="pct", value=min(100, max(5, n)))
                    )
                )

            self._row(
                layout,
                "Width %",
                self._number(round(pw.value), 5, 100, 1, set_pct),
            )
        elif pw is not None and pw.type == "px":
            def set_inches(n: float) -> None:
                self._app.runtime.dispatch(
                    set_table_preferred_width_at_selection_cmd(
                        TablePreferredWidth(type="px", value=round(n * PX_PER_INCH))
                    )
                )

            self._row(
                layout,
                "Width (in)",
                self._number(inch_round(pw.value), 0.5, 20, 0.1, set_inches),
            )

        t_align = table.align or "left"
        aligns: tuple[Literal["left", "center", "right"], ...] = (
            "left",
            "center",
            "right",
        )

        def set_table_align(a: Literal["left", "center", "right"]) -> None:
            self._app.runtime.dispatch(set_table_align_at_selection_cmd(a))

        self._row(
            layout,
            "Align",
            self._toggles(
                tuple(
                    (
                        a[:1].upper(),
                        f"Table {a}",
                        t_align == a,
                        partial(set_table_align, a),
                    )
                    for a in aligns
                )
            ),
        )
        indent = table.indent_px or 0
        self._row(
            layout,
            "Indent (px)",
            self._number(
                round(indent),
                0,
                400,
                1,
                lambda n: self._app.runtime.dispatch(
                    set_table_props_at_selection_cmd(
                        TablePropsPatch(indent_px=n if n > 0 else None)
                    )
                ),
            ),
        )

    def _set_table_width(self, value: str, pw: Any) -> None:
        dispatch = self._app.runtime.dispatch
        if value == "full":
            dispatch(set_table_preferred_width_at_selection_cmd(None))
        elif value == "pct":
            current = float(pw.value) if pw is not None and pw.type == "pct" else 50.0
            dispatch(
                set_table_preferred_width_at_selection_cmd(
                    TablePreferredWidth(type="pct", value=current)
                )
            )
        else:
            current = (
                float(pw.value) if pw is not None and pw.type == "px" else PX_PER_INCH * 4
            )
            dispatch(
                set_table_preferred_width_at_selection_cmd(
                    TablePreferredWidth(type="px", value=current)
                )
            )


def _margin(margins: PageMargins, field: str, value: float) -> PageMargins:
    return replace(margins, **{field: value})


def _collapsed_selection(position: Any) -> Any:
    from solidwriting.model.position import DocSelection

    return DocSelection(anchor=position, focus=position)


# ===========================================================================
# 10. Builders (wired by solidwriting.ui.main_window)
# ===========================================================================


def build_navigator(app: EditorApp, container: QWidget) -> NavigatorPane:
    """Create the Navigator inside the outline dock's content widget.

    The container gets its own layout: without one the dock's size hint
    stayed degenerate (Qt opened the drawer at 100x30) and the pane floated
    unmanaged at its own size hint, clipped by the container.
    """
    pane = NavigatorPane(app, container)
    pane.setObjectName("sw-navigator-pane")
    _vbox(container).addWidget(pane, 1)
    pane.build()
    return pane


def build_review_pane(app: EditorApp, container: QWidget) -> ReviewPane:
    """Create the Review pane inside the review dock's content widget."""
    pane = ReviewPane(app, container)
    pane.setObjectName("sw-review-pane")
    _vbox(container).addWidget(pane, 1)
    return pane


def build_inspector_pane(app: EditorApp, container: QWidget) -> InspectorPane:
    """Create the Inspector inside the inspector dock's content widget."""
    pane = InspectorPane(app, container)
    pane.setObjectName("sw-inspector-pane")
    _vbox(container).addWidget(pane, 1)
    return pane
