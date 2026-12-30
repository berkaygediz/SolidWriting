# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Editor application shell.
PUBLIC SURFACE: ``toggle_ruler``, ``toggle_vruler``, ``set_outline_open``, ``show_tab``,
``open_find``, ``refresh_status``, ``set_zoom``, ``run_registered_command``, ``set_selection``,
``handle_key_press``, ``mouse_event``, ``insert_with_auto_correct``, ``destroy``.
BEHAVIOUR NOTES: Outline, inspector and review panes; Key routing; Click pacing;
Resize and widget state; Search; Rulers; Find bar; Context menu; Status bar; Objects and review;
Content controls; RuntimeSeams; seam_log.
"""


from __future__ import annotations

import gc
import hashlib
import json
import logging
import math
import os
import re
import shutil
import sys
import threading
import time
from collections.abc import Callable, Generator, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import chain, islice
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, Final, Literal, Protocol, cast, runtime_checkable
from urllib.parse import unquote, urlsplit
from urllib.request import url2pathname

import shiboken6
from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QMimeData,
    QObject,
    QPoint,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QUrl,
    QVariantAnimation,
    Signal,
    qVersion,
)
from PySide6.QtGui import (
    QAccessible,
    QAccessibleAnnouncementEvent,
    QActionGroup,
    QColor,
    QContextMenuEvent,
    QDesktopServices,
    QDropEvent,
    QFont,
    QGuiApplication,
    QIcon,
    QImage,
    QInputMethodEvent,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPalette,
    QPen,
    QPolygonF,
    QShortcut,
    QTransform,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractScrollArea,
    QApplication,
    QComboBox,
    QDialog,
    QDockWidget,
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QStackedWidget,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)
from unified_libs.math.layout.math_box import MathBox, MathCaretStop
from unified_libs.math.math_ast import MathEquation
from unified_libs.textprep.measurement import (
    clear_measurement_caches_if_oversized,
)
from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.diagnostics import diag
from solidwriting.editor.commands import (
    RelFromH,
    RelFromV,
    add_shape_text,
    anchor_image_at,
    anchor_shape_at,
    apply_named_style,
    apply_page_setup,
    bring_image_to_front,
    bring_shape_to_front,
    change_list_level,
    delete_backward,
    delete_forward,
    delete_image,
    delete_word_backward,
    delete_word_forward,
    edit_equation_cmd,
    edit_inline_equation_cmd,
    ensure_band_paragraph_cmd,
    find_sdt_ranges,
    find_table_by_id,
    fresh_block_id,
    insert_block_fragment,
    insert_fragment,
    insert_image,
    insert_shape,
    insert_table_row_cmd,
    insert_text,
    move_anchored_image,
    move_anchored_object_to_index,
    move_anchored_shape,
    move_table_block_cmd,
    page_setup_at,
    remove_band_if_empty_cmd,
    remove_block_object,
    replace_back_and_insert,
    resize_table_corner_cmd,
    sdt_at_position,
    send_image_to_back,
    send_shape_to_back,
    set_char_style,
    set_equation_scale_cmd,
    set_image_crop_cmd,
    set_image_props,
    set_para_props,
    set_row_height_cmd,
    set_sdt_content,
    set_shape_props,
    set_table_col_fractions_cmd,
    set_table_width_and_mode_cmd,
    set_table_width_mode_cmd,
    split_paragraph,
    table_at_selection,
    toggle_list,
)
from solidwriting.editor.commands import (
    _style_patch as _style_spread,
)
from solidwriting.editor.runtime import EditorRuntime, RuntimeSeams
from solidwriting.editor.state import EditMode, EditorState, Transaction
from solidwriting.input.band_hover_controller import (
    BandHoverDeps,
    create_band_hover_controller,
)
from solidwriting.input.clipboard import (
    ClipboardContent,
    ClipboardFlavors,
    UnsupportedClipboardContent,
    clipboard_payload_for,
    html_to_fragment,
    table_rect_to_clipboard,
    text_to_fragment,
)
from solidwriting.input.ime_proxy import (
    CompositionController,
    ImeProxyDeps,
    PastePayload,
    create_ime_proxy,
)
from solidwriting.input.keymap import (
    CommandBinding,
    EditorCommand,
    KeyEventLike,
    KeymapDeps,
    chord_matches,
    create_keymap_handler,
    key_matches,
    resolve_command_bindings,
)
from solidwriting.input.object_controller import (
    CropInsets,
    FramePointerEvent,
    ObjectFrame,
    ObjectFrameDeps,
    RotateKeyEvent,
    create_object_frame,
)
from solidwriting.input.selection_controller import (
    _RESIZE_MIN_PX,  # shared grip minimum: guide clamp and commit clamp agree
    MouseEventLike,
    PagePoint,
    SelectionControllerDeps,
    ViewportRect,
    clamp_outer_grid_width,  # outer-border drag: preview and commit share the clamp
    corner_drag_geometry,  # corner drag: preview and commit share the geometry
    create_selection_controller,
)
from solidwriting.layout.alignment_guides import (
    collect_page_snap_targets,
    format_dimension_hud,
    snap_move_rect,
)
from solidwriting.layout.clones import char_style_to_font
from solidwriting.layout.connectors import (
    ConnectorBinding,
    ConnectorKind,
    ConnectorRoute,
    DrawingCanvasMetrics,
    TextBoxLinkChain,
    expand_canvas_bounds,
    fit_canvas_bounds,
    route_connector,
    shape_connection_sites,
)
from solidwriting.layout.custom_registry import (
    CustomFontRegistry,
    FontStyleName,
    active_font_registry,
)
from solidwriting.layout.engine import DEFAULT_CELL_MARGIN, create_layout_engine
from solidwriting.layout.geometry import (
    BandScope,
    CaretRect,
    ColumnBoundaryHit,
    PageSelectionRects,
    Rect,
    RowBoundaryHit,
    ShapeScope,
    TableCornerHit,
    caret_rect_for_block,
    caret_rect_for_lines,
    clear_geometry_caches,
    compare_positions,
    hit_test_equation,
    inline_equation_at,
    list_selectable_objects,
    object_rect,
    warm_tree_index,
)
from solidwriting.layout.geometry import (
    caret_rect as geometry_caret_rect,
)
from solidwriting.layout.geometry import (
    selection_rects as geometry_selection_rects,
)
from solidwriting.layout.layout_tree import LayoutTree, LineBox, Page, PlacedBlock
from solidwriting.layout.metrics import (
    MeasureContext,
    current_measure_context,
    measure_text_width,
    swap_measure_context,
)
from solidwriting.layout.metrics import (
    _measure_context as _current_measure_context,
)
from solidwriting.layout.page_cache import (
    ENGINE_CACHE_TIERS,
    install_engine_cache,
    measure_environment,
    open_page_cache,
    read_engine_cache,
    release_document_caches,
    write_engine_cache,
    write_page_cache,
)
from solidwriting.layout.page_store import PAGE_STORE_MAX_PAGES, PageStore
from solidwriting.layout.prepare_cache import hidden_run_ranges
from solidwriting.model.change import UserInfo
from solidwriting.model.document import Block, Document, ImageCrop, Paragraph, RowHeight
from solidwriting.model.math_edit import (
    MathEditCursor,
    delete_math_text,
    insert_math_text,
)
from solidwriting.model.ops import (
    ImagePropsPatch,
    ShapePropsPatch,
    container_blocks,
    effective_fractions,
    locate_equation,
    locate_image,
    locate_shape,
)
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.review_model import Fragment, ReviewLayer
from solidwriting.model.sections import ResolvedSection, SectionProps
from solidwriting.model.shape_announce import (
    describe_shape_moved,
    describe_shape_rotated,
    describe_shape_selected,
    shape_accessible_name,
)
from solidwriting.model.stylesheet import default_stylesheet, style_by_id, style_type
from solidwriting.model.table_grid import GridRect
from solidwriting.model.text import (
    BandName,
    block_by_id,
    block_index_of,
    container_list_of,
    first_navigable_paragraph,
    is_in_cell,
    iter_paragraphs,
    locate_paragraph,
    paragraphs_of,
    style_at_runs,
    style_of_char_at,
    text_of_runs,
)
from solidwriting.model.units import PX_PER_INCH
from solidwriting.ui.band_hover_view import QtBandHoverView
from solidwriting.ui.busy_overlay import BusyProgressDialog
from solidwriting.ui.clipboard_adapter import (
    attach_content,
    read_clipboard_content,
    read_clipboard_fragment,
    read_clipboard_payload,
    write_clipboard_flavors,
)
from solidwriting.ui.config import EditorConfigInput, ResolvedConfig, resolve_config
from solidwriting.ui.current_format import CurrentFormat
from solidwriting.ui.decorations import (
    DecorationClick,
    DecorationGeometry,
    DecorationSpec,
    RangeDecoration,
    ResolvedDecorations,
    resolve_decorations,
)
from solidwriting.ui.i18n import tl
from solidwriting.ui.image_registry import (
    prune_images,
    register_image,
    registered_images,
)
from solidwriting.ui.ime_adapter import create_ime_adapter
from solidwriting.ui.key_adapter import qkey_to_key_event
from solidwriting.ui.layout_status import (
    LAYOUT_PAUSED_TEXT,
    LAYOUT_PREPARING_TEXT,
    PAGES_PREPARING_TEXT,
    LayoutSnapshot,
    LayoutSource,
    LayoutState,
    provisional_pages_text,
    warm_cache_footer_text,
)
from solidwriting.ui.link_hover_card import LinkHoverCard
from solidwriting.ui.mobile_sheet import (
    install_mobile_scroll_handlers,
    install_touch_scroll,
    is_mobile_viewport,
)
from solidwriting.ui.native_theme import (
    THEME_NAMES,
    ThemeName,
    apply_native_theme,
    build_palette,
    clear_rest_face,
    colors_for,
    install_hover_deep,
    is_dark_theme,
    palette_with,
    pin_text_ink,
    pin_text_ink_deep,
    resolve_theme_name,
    scrollbar_stylesheet,
    set_rest_face,
    theme_pick,
)
from solidwriting.ui.object_frame import CoSelectOverlay, QtObjectFrameView
from solidwriting.ui.object_inspector import (
    FormatObjectInspector,
    SelectionPane,
    SelectionPaneEntry,
)
from solidwriting.ui.object_position_overlays import (
    LayoutOptionsFlyout,
    LiveDimensionHud,
    ParagraphAnchorOverlayItem,
    SmartGuidesOverlayItem,
)
from solidwriting.ui.paint_layer import EMPTY_REVIEW_DECOS
from solidwriting.ui.platform_profile import (
    PlatformProfile,
    resolve_platform_profile,
)
from solidwriting.ui.qt_accessible import AccessibleDocumentSource, enable_accessibility
from solidwriting.ui.renderer import ColumnGuide, ReviewDecorations, RowGuide, TableMoveHandle
from solidwriting.ui.review_decorate import decorate
from solidwriting.ui.ribbon import CustomizeRibbon
from solidwriting.ui.ribbon_widgets import refresh_icons_deep
from solidwriting.ui.scene import PaintView
from solidwriting.ui.scroll_page_badge import ScrollPageBadge
from solidwriting.ui.sdt_popup import SdtPopup, SdtPopupDeps
from solidwriting.ui.shortcuts_cheatsheet import ShortcutsCheatsheetHandle
from solidwriting.ui.smooth_motion import CaretGlideOverlay
from solidwriting.ui.start_screen import (
    BackstageOptions,
    BackstageView,
    StartScreenHandle,
    build_starter_document,
    record_recent_document,
)
from solidwriting.ui.style_manager import StyleKind
from solidwriting.ui.surface_manager import (
    ManagedSurface,
    SurfaceHandle,
    handle_escape,
    open_surface,
)
from solidwriting.ui.system_menu import SystemMenuHandle, build_system_menu_bar
from solidwriting.ui.theme import (
    DEFAULT_THEME,
    RulerThemeResolved,
    canvas_theme_for,
)
from solidwriting.ui.touch_input import TouchViewportController
from solidwriting.ui.ui_tokens import tokens_for

if TYPE_CHECKING:  # pragma: no cover - typing only, never imported at runtime
    from solidwriting.formats.export_types import ExportFormat, ExportWarning
    from solidwriting.integrations.meshranium.protocol import MeshraniumEnvelope, MeshraniumResponse
    from solidwriting.ui.backstage_recover import RecoverySession
    from solidwriting.ui.editor_panes import InspectorPane, NavigatorPane, ReviewPane
    from solidwriting.ui.find_replace_dialog import FindReplaceDialog
    from solidwriting.ui.floating_toolbars import ContextToolbarManager
    from solidwriting.ui.live_mcp_bridge import LiveMcpQtBridge
    from solidwriting.ui.meshranium_connect import EditorBridge
    from solidwriting.ui.ribbon_commands import RibbonController

__all__ = [
    "CLICK_DETAIL_WINDOW_MS",
    "CLICK_DETAIL_SLOP_PX",
    "COMPACT_OFF",
    "COMPACT_ON",
    "COLLAPSE_OFF",
    "COLLAPSE_ON",
    "FIND_BAR_RIGHT_PX",
    "FIND_BAR_TOP_PX",
    "MARKER_COLOR",
    "RULER_BAND",
    "RULER_HALF_TICK_LEN",
    "RULER_TICK_LEN",
    "RULER_TICK_START",
    "ClickCounter",
    "EditorApp",
    "HRuler",
    "HRulerGeom",
    "LiveSearchBackend",
    "LoadProgress",
    "RibbonContext",
    "RibbonHost",
    "SearchBackend",
    "SearchResult",
    "ViewOptions",
    "VRuler",
    "VRulerGeom",
    "draw_h_ruler",
    "draw_v_ruler",
    "mount_editor",
    "null_search",
]

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

RULER_TICK_START: Final = 4
RULER_TICK_LEN: Final = 10
RULER_HALF_TICK_LEN: Final = 8

RULER_BAND: Final = 22

MARKER_COLOR: Final = "#5b6b8c"

COMPACT_ON: Final = 720
COMPACT_OFF: Final = 760
COLLAPSE_ON: Final = 1000
COLLAPSE_OFF: Final = 1120

#: time is ~500 ms; slop is the pointer travel the OS still counts as one).
CLICK_DETAIL_WINDOW_MS: Final = 500
CLICK_DETAIL_SLOP_PX: Final = 5.0

PANE_WIDTHS: Final[dict[str, tuple[int, int, int]]] = {
    "outline": (300, 200, 520),
    "inspector": (310, 210, 520),
    "review": (320, 210, 520),
    "markdown": (380, 260, 560),
    "a11y": (310, 240, 480),
}

#: What each header-mode entry actually does, so the three modes are
#: distinguishable without trial and error.
MODE_HINTS: Final[dict[str, str]] = {
    "edit": "Editing: changes are applied to the document",
    "suggest": "Suggesting: edits are recorded as tracked changes",
    "view": "Viewing: editing disabled",
}

IS_MAC: Final = sys.platform == "darwin"

_FONT_CACHE: dict[str, QFont] = {}

_PX_SIZE_RE: Final = re.compile(r"(\d+(?:\.\d+)?)px")

_log = logging.getLogger(__name__)

_STATUS_COUNT_MODES = (
    ("summary", "Summary"),
    ("words", "Words"),
    ("chars_with_spaces", "Characters (with spaces)"),
    ("chars_no_spaces", "Characters (no spaces)"),
)


def _paragraph_counts(paragraph: Paragraph) -> tuple[int, int, int, int]:
    text = text_of_runs(paragraph.runs)
    chars = u16_len(text)
    words = text.split()
    whitespace = len(text) - sum(map(len, words))
    return paragraph.revision, chars, len(words), chars - whitespace


def _round_away_from_zero(value: float) -> int:
    """Round a coordinate with halves away from zero.

    Python's built-in ``round`` is half-to-even, which would drift from the
    half-step positions used by rulers, guides and status readouts.
    """
    if value >= 0:
        return math.floor(value + 0.5)
    return math.ceil(value - 0.5)


def _is_content_uri(value: object) -> bool:
    return isinstance(value, str) and value.startswith("content://")


def _content_uri_target_name(uri: str) -> str:
    from solidwriting.ui.android_entry import content_uri_display_name

    return content_uri_display_name(uri)


def _target_suffix(target: Path | str) -> str:
    if _is_content_uri(target):
        return Path(_content_uri_target_name(str(target))).suffix.lower()
    return Path(target).suffix.lower()


def _target_name(target: Path | str) -> str:
    if _is_content_uri(target):
        return _content_uri_target_name(str(target))
    return Path(target).name


def _verify_written_file(path: Path, expected_size: int) -> int:
    """Return the on-disk size after proving the write is non-empty and complete."""
    try:
        actual = path.stat().st_size
    except OSError as exc:
        raise OSError(f"Cannot stat written file {path}: {exc}") from exc
    if actual <= 0:
        raise OSError(f"Write verification failed for {path}: wrote 0 bytes")
    if actual != expected_size:
        raise OSError(
            f"Write verification failed for {path}: expected {expected_size} bytes, found {actual}"
        )
    return actual


def _write_replace(path: Path, blob: bytes) -> None:
    """Replace ``path`` with ``blob`` only after the whole write succeeded.

    A plain ``write_bytes`` opens the existing file for
    writing, so a failure part-way through leaves a truncated file where a
    good one was. The bytes go to a sibling temp file first and
    ``os.replace`` (atomic on both platforms) swaps it in; a temp that never
    gets swapped is removed again. Empty and partially written outputs are
    rejected by stat validation before and after the swap.
    """
    if not blob:
        raise OSError(f"Refusing to write an empty file: {path}")
    tmp = path.with_name(f".{path.name}.part")
    try:
        tmp.write_bytes(blob)
        with open(tmp, "rb+") as handle:
            os.fsync(handle.fileno())
        _verify_written_file(tmp, len(blob))
        os.replace(tmp, path)
        _verify_written_file(path, len(blob))
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:  # a stuck temp must not mask the real failure
            pass
        raise


def _keep_previous_save(path: Path) -> None:
    if path.is_file():
        backup = path.with_suffix(path.suffix + ".bak")
        partial = backup.with_name(f".{backup.name}.part")
        try:
            shutil.copyfile(path, partial)
            partial.replace(backup)
        finally:
            partial.unlink(missing_ok=True)


def ruler_font(font_spec: str) -> QFont:
    cached = _FONT_CACHE.get(font_spec)
    if cached is not None:
        return cached
    font = QFont()
    match = _PX_SIZE_RE.search(font_spec)
    if match:
        font.setPixelSize(max(1, int(float(match.group(1)))))
    tail = font_spec[match.end() :] if match else font_spec
    for piece in tail.split(","):
        name = piece.strip().strip("\"'")
        if not name or name.startswith(("sans-", "serif", "monospace")):
            continue
        font.setFamily(name)
        break
    _FONT_CACHE[font_spec] = font
    return font


# ---------------------------------------------------------------------------
# Mount options
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class ViewOptions:

    ruler: bool = True
    vertical_ruler: bool = True
    grid: bool = False
    snap_to_grid: bool = False
    grid_spacing_px: float | None = None
    formatting_marks: bool = False
    outline: bool = True
    review_pane: bool = False
    toolbar: bool = True
    ribbon_collapsed: bool = False
    status_bar: bool = True
    zoom: float | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class LoadProgress:

    phase: str
    percent: int
    loaded: int
    total: int


# ---------------------------------------------------------------------------
# Search seam
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class SearchResult:

    index: int
    total: int


@dataclass(frozen=True, slots=True)
class _MathEditTarget:
    """A displayed equation box resolved from a page-local pointer."""

    block_id: str
    inline_offset: int | None
    equation: MathEquation
    box: MathBox
    page_index: int
    origin_x: float
    baseline_y: float


@dataclass(frozen=True, slots=True)
class _MathEditSession:
    """An equation-internal caret, independent from the document text caret."""

    block_id: str
    inline_offset: int | None
    cursor: MathEditCursor
    page_index: int


def _iter_placed_blocks(blocks: tuple[PlacedBlock, ...]) -> Iterator[PlacedBlock]:
    """Walk placed body blocks, including blocks nested in table cells."""
    for placed in blocks:
        yield placed
        if placed.table is not None:
            for row in placed.table.rows:
                for cell in row.cells:
                    yield from _iter_placed_blocks(cell.blocks)


class SearchBackend(Protocol):
    """The find bar's search surface.

    The bar calls ``search``/``search_nav``/``search_replace_current``/
    ``search_replace_all``/``search_clear``; the default backend is the
    implemented engine (:mod:`solidwriting.ui.search_engine`).
    """

    def search(
        self,
        query: str,
        *,
        match_case: bool,
        whole_word: bool,
        regex: bool = False,
    ) -> SearchResult:
        ...

    def search_nav(self, delta: int) -> SearchResult:
        ...

    def search_replace_current(self, text: str) -> SearchResult:
        ...

    def search_replace_all(self, text: str) -> int:
        ...

    def search_clear(self) -> None:
        ...

    def search_rects(self) -> Sequence[Rect]:
        """Page-local match highlights for the ``paint_search`` seam."""
        ...


@runtime_checkable
class LiveSearchBackend(Protocol):
    """The live re-search after a mutation.
    Deliberately kept OFF :class:`SearchBackend`: test doubles
    that subclass ``SearchBackend`` would INHERIT a concrete ``rerun``
    method, the seam's opt-in check would always succeed and the documented
    fallback would go dead. Opt in by defining ``rerun`` yourself -
    :class:`solidwriting.ui.search_engine.EditorSearch` does; ``_NullSearch`` does."""

    def rerun(self) -> None:
        """Recompute the matches and leave the match index, selection and counter alone."""
        ...


class _NullSearch:
    """Default backend: every query reports "no matches".
    ``search`` … ``search_rects`` are the six :class:`SearchBackend`
    members; ``rerun`` opts the stub into :class:`LiveSearchBackend` (a
    no-op - there are no matches to re-run)."""

    def search(
        self,
        query: str,
        *,
        match_case: bool,
        whole_word: bool,
        regex: bool = False,
    ) -> SearchResult:
        return SearchResult(index=0, total=0)

    def rerun(self) -> None:
        return None

    def search_nav(self, delta: int) -> SearchResult:
        return SearchResult(index=0, total=0)

    def search_replace_current(self, text: str) -> SearchResult:
        return SearchResult(index=0, total=0)

    def search_replace_all(self, text: str) -> int:
        return 0

    def search_clear(self) -> None:
        return None

    def search_rects(self) -> Sequence[Rect]:
        return ()


def null_search() -> SearchBackend:
    """The no-results :class:`SearchBackend` (an explicit ``search=`` stub).
    Not the mount default any more - ``EditorApp.__init__`` builds the
implemented engine when no backend is injected."""
    return _NullSearch()


# ---------------------------------------------------------------------------
# Ribbon context
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class RibbonContext:

    get_document: Callable[[], Document]
    get_selection: Callable[[], DocSelection | None]
    insert_text: Callable[[str], None]
    get_mode: Callable[[], EditMode]
    set_mode: Callable[[EditMode], bool]
    run_command: Callable[[str], bool]
    emit: Callable[[str, Any], None]
    register_cleanup: Callable[[Callable[[], None]], None]


# ---------------------------------------------------------------------------
# Ruler painting
# ---------------------------------------------------------------------------


_RULER_UNIT_KEY: Final[str] = "sw-ruler-unit"


def _ruler_unit_px(unit: str) -> tuple[float, int]:
    """Major tick spacing in px (at zoom 1.0) and label step for ``unit``."""
    if unit == "cm":
        return (PX_PER_INCH / 2.54, 1)
    if unit == "mm":
        return (PX_PER_INCH / 2.54, 10)
    if unit == "pt":
        return (PX_PER_INCH, 72)
    return (PX_PER_INCH, 1)


def _current_ruler_unit() -> str:
    from solidwriting.ui.preference_store import preference_store

    raw = preference_store().get_item(_RULER_UNIT_KEY)
    return raw if raw in ("in", "cm", "mm", "pt") else "cm"


_SMOOTH_SCROLL_KEY: Final = "sw-smooth-scroll"
#: Exponential glide time constant for wheel scrolling and the largest frame
#: delta one tick may integrate (a stalled tick catches up without a jump).
_SMOOTH_SCROLL_TAU_MS: Final = 58.0
_SMOOTH_SCROLL_MAX_DT_MS: Final = 48.0


def _smooth_scroll_step(rem: float, alpha: float) -> tuple[int, float]:
    """One frame of an eased wheel scroll.

    Returns ``(whole_pixels, remaining)``; the remaining distance shrinks by
    the pixels actually applied so integer scrollbar positions never drift
    away from the wheel delta. ``alpha`` is the elapsed-time decay fraction.
    """
    if rem == 0.0:
        return 0, 0.0
    magnitude = abs(rem)
    if magnitude <= 1.0:
        pixels = math.floor(magnitude + 0.5)
        if pixels == 0:
            return 0, 0.0
        return int(math.copysign(pixels, rem)), 0.0
    pixels = max(1, math.floor(magnitude * alpha + 0.5))
    if pixels >= magnitude:
        pixels = math.floor(magnitude + 0.5)
        if pixels == 0:
            return 0, 0.0
        return int(math.copysign(pixels, rem)), 0.0
    move = int(math.copysign(pixels, rem))
    return move, rem - move


_TAB_ALIGN_CYCLE: Final[tuple[Literal["left", "center", "right", "decimal"], ...]] = (
    "left",
    "center",
    "right",
    "decimal",
)
_TAB_ALIGN_LABELS: Final[dict[str, str]] = {
    "left": "Left",
    "center": "Center",
    "right": "Right",
    "decimal": "Decimal",
}


def _format_ruler_value(px: float, unit: str | None = None) -> str:
    """Format a pixel distance in the active ruler measurement unit."""
    u = unit or _current_ruler_unit()
    if u == "cm":
        return f"{px * 2.54 / PX_PER_INCH:.2f} cm"
    if u == "mm":
        return f"{px * 25.4 / PX_PER_INCH:.1f} mm"
    if u == "pt":
        return f"{px * 72.0 / PX_PER_INCH:.1f} pt"
    return f"{px / PX_PER_INCH:.2f} in"


def _draw_tab_glyph(
    painter: QPainter, x: float, bottom_y: float, align: str, color: QColor
) -> None:
    """Draw a crisp ruler tab-stop glyph (left/center/right/decimal)."""
    painter.save()
    painter.setPen(QPen(color, 1.5))
    painter.drawLine(QPointF(x, bottom_y - 6.0), QPointF(x, bottom_y))
    if align == "right":
        painter.drawLine(QPointF(x - 4.5, bottom_y), QPointF(x, bottom_y))
    elif align == "center":
        painter.drawLine(QPointF(x - 3.5, bottom_y), QPointF(x + 3.5, bottom_y))
    elif align == "decimal":
        painter.drawLine(QPointF(x - 3.5, bottom_y), QPointF(x + 3.5, bottom_y))
        painter.setBrush(color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(x + 3.0, bottom_y - 4.5), 1.3, 1.3)
    else:
        painter.drawLine(QPointF(x, bottom_y), QPointF(x + 4.5, bottom_y))
    painter.restore()


class RulerCornerTabSelector(QWidget):
    """Top-left ruler corner button cycling active tab-stop alignment."""

    def __init__(
        self,
        ruler: RulerThemeResolved,
        *,
        interactive: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._ruler = ruler
        self._interactive = interactive
        self._align_idx = 0
        self.setObjectName("sw-ruler-corner")
        self.setFixedWidth(RULER_BAND)
        self.setFixedHeight(RULER_BAND)
        if interactive:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sync_tooltip()

    @property
    def active_align(self) -> Literal["left", "center", "right", "decimal"]:
        return _TAB_ALIGN_CYCLE[self._align_idx]

    def set_align(self, align: Literal["left", "center", "right", "decimal"]) -> None:
        if align in _TAB_ALIGN_CYCLE:
            self._align_idx = _TAB_ALIGN_CYCLE.index(align)
            self._sync_tooltip()
            self.update()

    def cycle_align(self) -> Literal["left", "center", "right", "decimal"]:
        self._align_idx = (self._align_idx + 1) % len(_TAB_ALIGN_CYCLE)
        self._sync_tooltip()
        self.update()
        return self.active_align

    def set_ruler_theme(self, ruler: RulerThemeResolved) -> None:
        if ruler is self._ruler:
            return
        self._ruler = ruler
        self.update()

    def _sync_tooltip(self) -> None:
        name = _TAB_ALIGN_LABELS[self.active_align]
        self.setAccessibleName(f"Tab alignment: {name}")
        self.setToolTip(f"Tab alignment: {name} (click to cycle)")

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self._interactive and event.button() == Qt.MouseButton.LeftButton:
            self.cycle_align()
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(self._ruler.bg))
        painter.setPen(QPen(QColor(self._ruler.line), 1.0))
        box = QRectF(3.5, 3.5, self.width() - 7.0, self.height() - 7.0)
        painter.setBrush(QColor(self._ruler.content))
        painter.drawRoundedRect(box, 2.0, 2.0)
        _draw_tab_glyph(
            painter,
            float(self.width()) / 2.0,
            float(self.height()) / 2.0 + 3.5,
            self.active_align,
            QColor(self._ruler.label),
        )
        painter.setPen(QPen(QColor(self._ruler.line), 1.0))
        painter.drawLine(
            QPointF(0.0, float(self.height()) - 0.5),
            QPointF(float(self.width()), float(self.height()) - 0.5),
        )
        painter.drawLine(
            QPointF(float(self.width()) - 0.5, 0.0),
            QPointF(float(self.width()) - 0.5, float(self.height())),
        )
        painter.end()
        super().paintEvent(event)


def draw_h_ruler(
    painter: QPainter,
    *,
    width: int,
    height: int,
    page_left: float,
    page_width: float,
    content_left: float,
    content_right: float,
    zoom: float,
    ruler: RulerThemeResolved,
    unit: str = "in",
) -> None:
    """
    Paints the page band (margins greyed, content white), then the unit ticks
    + numerals measured from the content-left edge, then half-unit ticks.
    Colors and the label font come from ``config.theme.ruler``.
    """
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(ruler.bg))
    painter.drawRect(QRectF(float(page_left), 4.0, float(page_width), height - 8.0))
    painter.setBrush(QColor(ruler.content))
    painter.drawRect(
        QRectF(float(content_left), 4.0, float(content_right - content_left), height - 8.0)
    )

    major_px, label_mult = _ruler_unit_px(unit)
    step = major_px * zoom
    tick_top = RULER_TICK_START
    tick_bot = RULER_TICK_LEN
    half_tick_bot = RULER_HALF_TICK_LEN
    num_y = float(height - 4)
    line_pen = QPen(QColor(ruler.line))
    line_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    label_pen = QPen(QColor(ruler.label))
    painter.setFont(ruler_font(ruler.font))
    metrics = painter.fontMetrics()
    i = 1
    while content_left + i * step < content_right - 2:
        x = _round_away_from_zero(content_left + i * step) + 0.5
        painter.setPen(line_pen)
        painter.drawLine(QPointF(x, tick_top), QPointF(x, tick_bot))
        label = str(i * label_mult)
        painter.setPen(label_pen)
        painter.drawText(QPointF(x - metrics.horizontalAdvance(label) / 2.0, num_y), label)
        hx = _round_away_from_zero(content_left + (i - 0.5) * step) + 0.5
        painter.setPen(line_pen)
        painter.drawLine(QPointF(hx, tick_top), QPointF(hx, half_tick_bot))
        i += 1
    painter.restore()


def draw_v_ruler(
    painter: QPainter,
    *,
    width: int,
    height: int,
    page_top: float,
    page_height: float,
    content_top: float,
    content_bottom: float,
    zoom: float,
    ruler: RulerThemeResolved,
    unit: str = "in",
) -> None:
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(ruler.bg))
    painter.drawRect(QRectF(4.0, float(page_top), width - 8.0, float(page_height)))
    painter.setBrush(QColor(ruler.content))
    painter.drawRect(
        QRectF(4.0, float(content_top), width - 8.0, float(content_bottom - content_top))
    )

    major_px, label_mult = _ruler_unit_px(unit)
    step = major_px * zoom
    tick_left = RULER_TICK_START
    tick_right = RULER_TICK_LEN
    half_tick_right = RULER_HALF_TICK_LEN
    num_x = float(width - 4)
    line_pen = QPen(QColor(ruler.line))
    line_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    label_pen = QPen(QColor(ruler.label))
    painter.setFont(ruler_font(ruler.font))
    metrics = painter.fontMetrics()
    i = 1
    while content_top + i * step < content_bottom - 2:
        y = _round_away_from_zero(content_top + i * step) + 0.5
        painter.setPen(line_pen)
        painter.drawLine(QPointF(tick_left, y), QPointF(tick_right, y))
        label = str(i * label_mult)
        painter.setPen(label_pen)
        num_at = QPointF(
            num_x - metrics.horizontalAdvance(label),
            y + (metrics.ascent() - metrics.descent()) / 2.0,
        )
        painter.drawText(num_at, label)
        hy = _round_away_from_zero(content_top + (i - 0.5) * step) + 0.5
        painter.setPen(line_pen)
        painter.drawLine(QPointF(tick_left, hy), QPointF(half_tick_right, hy))
        i += 1
    painter.restore()


# ---------------------------------------------------------------------------
# Ruler widgets
# ---------------------------------------------------------------------------


def _draw_ruler_subdivisions(
    painter: QPainter,
    *,
    start: float,
    end: float,
    zoom: float,
    vertical: bool,
    ruler: RulerThemeResolved,
    unit: str = "in",
) -> None:
    """Draw quarter-unit marks only when they remain visually distinct."""
    major_px, _ = _ruler_unit_px(unit)
    step = major_px * zoom / 4.0
    min_step = 8.5 if unit in ("cm", "mm") else 12.0
    if step < min_step:
        return
    clip_end = painter.device().height() if vertical else painter.device().width()
    first = max(1, math.ceil(-start / step))
    last = math.floor((min(end, float(clip_end)) - start - 2) / step)
    pen = QPen(QColor(ruler.line))
    pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    painter.save()
    painter.setPen(pen)
    for i in range(first, last + 1):
        if i % 2 == 0:
            continue  # half and whole inches are drawn by the main scale
        position = _round_away_from_zero(start + i * step) + 0.5
        if vertical:
            painter.drawLine(QPointF(4.0, position), QPointF(6.0, position))
        else:
            painter.drawLine(QPointF(position, 4.0), QPointF(position, 6.0))
    painter.restore()


def _draw_ruler_margin_ticks(
    painter: QPainter,
    *,
    page_left: float,
    page_width: float,
    content_left: float,
    content_right: float,
    zoom: float,
    unit: str,
    ruler: RulerThemeResolved,
) -> None:
    """Draw outward tick graduations inside the left and right margin bands."""
    major_px, _ = _ruler_unit_px(unit)
    step = major_px * zoom
    if step < 12.0:
        return
    pen = QPen(QColor(ruler.line))
    pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    painter.save()
    painter.setPen(pen)
    half = step / 2.0
    mi = 1
    while content_left - mi * half > page_left + 2.0:
        mx = _round_away_from_zero(content_left - mi * half) + 0.5
        painter.drawLine(
            QPointF(mx, RULER_TICK_START),
            QPointF(mx, RULER_TICK_LEN if mi % 2 == 0 else RULER_HALF_TICK_LEN),
        )
        mi += 1
    ri = 1
    page_right = page_left + page_width
    while content_right + ri * half < page_right - 2.0:
        mx = _round_away_from_zero(content_right + ri * half) + 0.5
        painter.drawLine(
            QPointF(mx, RULER_TICK_START),
            QPointF(mx, RULER_TICK_LEN if ri % 2 == 0 else RULER_HALF_TICK_LEN),
        )
        ri += 1
    painter.restore()


@dataclass(frozen=True, slots=True, kw_only=True)
class HRulerGeom:

    page_left: float
    page_width: float
    content_left: float
    content_right: float
    zoom: float
    para_id: str | None = None
    indent_left: float = 0.0
    indent_first: float = 0.0
    indent_right: float = 0.0
    tab_stops: tuple[tuple[float, str], ...] = ()
    table_col_edges: tuple[float, ...] = ()
    markers_visible: bool = False


class _RulerGuideOverlay(QWidget):
    """Click-through viewport overlay drawing a 1px dashed guide during ruler drags."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self._x: float | None = None
        self._y: float | None = None
        self._color = QColor("#2b579a")
        self.hide()

    def show_vertical(self, x: float, color: str = "#2b579a") -> None:
        p = self.parentWidget()
        if p is not None:
            self.setGeometry(p.rect())
        self._x = x
        self._y = None
        self._color = QColor(color)
        self.show()
        self.raise_()
        self.update()

    def show_horizontal(self, y: float, color: str = "#2b579a") -> None:
        p = self.parentWidget()
        if p is not None:
            self.setGeometry(p.rect())
        self._x = None
        self._y = y
        self._color = QColor(color)
        self.show()
        self.raise_()
        self.update()

    def clear(self) -> None:
        self._x = None
        self._y = None
        self.hide()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        del event
        if self._x is None and self._y is None:
            return
        painter = QPainter(self)
        pen = QPen(self._color, 1.0, Qt.PenStyle.DashLine)
        painter.setPen(pen)
        if self._x is not None:
            painter.drawLine(QPointF(self._x, 0.0), QPointF(self._x, float(self.height())))
        if self._y is not None:
            painter.drawLine(QPointF(0.0, self._y), QPointF(float(self.width()), self._y))
        painter.end()


@dataclass(frozen=True, slots=True, kw_only=True)
class VRulerGeom:

    page_top: float
    page_height: float
    content_top: float
    content_bottom: float
    zoom: float
    top_px: float = 0.0
    bottom_px: float = 0.0


class HRuler(QWidget):
    """``draw`` is :func:`draw_h_ruler`; the ``ruler-left``/``ruler-first``
    markers become polygons drawn in the paint pass and hit-tested in
    ``mousePressEvent``. Drag state and pointer-move/release handling live in
    the widget; the commit callback applies paragraph properties."""

    MIN_CONTENT_PX: Final = 48

    def __init__(
        self,
        ruler: RulerThemeResolved,
        *,
        interactive: bool,
        on_commit: Callable[[Literal["left", "first", "right"], float], None],
        on_tabs_commit: Callable[[tuple[tuple[float, str], ...]], None] | None = None,
        on_margin_dblclick: Callable[[], None] | None = None,
        on_tabs_dblclick: Callable[[int | None], None] | None = None,
        on_hanging_commit: Callable[[float, float], None] | None = None,
        on_margin_commit: Callable[[Literal["left", "right"], float], None] | None = None,
        on_guide_move: Callable[[float | None], None] | None = None,
        on_unit_change: Callable[[str], object] | None = None,
        get_tab_align: Callable[[], Literal["left", "center", "right", "decimal"]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._ruler = ruler
        self._interactive = interactive
        self._on_commit = on_commit
        self._on_tabs_commit = on_tabs_commit
        self._on_margin_dblclick = on_margin_dblclick
        self._on_tabs_dblclick = on_tabs_dblclick
        self._on_hanging_commit = on_hanging_commit
        self._on_margin_commit = on_margin_commit
        self._on_guide_move = on_guide_move
        self._on_unit_change = on_unit_change
        self._get_tab_align = get_tab_align
        self._geom: HRulerGeom | None = None
        self._drag: (
            Literal["left", "first", "hanging", "right", "margin_left", "margin_right"] | None
        ) = None
        self._drag_tab_idx: int | None = None
        self._drag_tab_pos: float | None = None
        self._drag_tab_drop = False
        self._drag_li = 0.0
        self._drag_fi = 0.0
        self._drag_ri = 0.0
        self._drag_margin_left: float | None = None
        self._drag_margin_right: float | None = None
        self.setFixedHeight(RULER_BAND)
        self.setMouseTracking(True)
        self.setAccessibleName("Horizontal ruler")
        self.setToolTip(
            "Drag markers for indents or margins, click to add a tab stop, "
            "or double-click margins for Page Setup."
        )

    def set_ruler_theme(self, ruler: RulerThemeResolved) -> None:
        if ruler is self._ruler:
            return
        self._ruler = ruler
        self.update()

    @property
    def geom(self) -> HRulerGeom | None:
        """The geometry last captured for ruler painting (None means nothing to draw)."""
        return self._geom

    @property
    def dragging(
        self,
    ) -> Literal["left", "first", "hanging", "right", "margin_left", "margin_right"] | None:
        """Which marker is mid-drag (None outside a drag)."""
        return self._drag

    def set_geom(self, geom: HRulerGeom | None) -> None:
        if geom == self._geom and self._drag is None:
            return
        self._geom = geom
        self._drag = None
        self._drag_margin_left = None
        self._drag_margin_right = None
        self.update()

    def _effective_content_edges(self) -> tuple[float, float] | None:
        geom = self._geom
        if geom is None:
            return None
        cl = (
            geom.page_left + self._drag_margin_left * geom.zoom
            if self._drag == "margin_left" and self._drag_margin_left is not None
            else geom.content_left
        )
        cr = (
            geom.page_left + geom.page_width - self._drag_margin_right * geom.zoom
            if self._drag == "margin_right" and self._drag_margin_right is not None
            else geom.content_right
        )
        return (cl, cr)

    def right_marker_center(self) -> float | None:
        """Centre x for the right-indent marker (None when hidden)."""
        geom = self._geom
        if geom is None or not geom.markers_visible:
            return None
        ri = self._drag_ri if self._drag == "right" else geom.indent_right
        edges = self._effective_content_edges()
        cr = edges[1] if edges is not None else geom.content_right
        return cr - ri * geom.zoom

    def marker_centers(self) -> tuple[float, float] | None:
        """Marker centre x for ``ruler-left`` and ``ruler-first`` (None when hidden)."""
        geom = self._geom
        if geom is None or not geom.markers_visible:
            return None
        li, fi = (
            (self._drag_li, self._drag_fi)
            if self._drag in ("left", "first", "hanging")
            else (geom.indent_left, geom.indent_first)
        )
        edges = self._effective_content_edges()
        cl = edges[0] if edges is not None else geom.content_left
        return (
            cl + li * geom.zoom,
            cl + (li + fi) * geom.zoom,
        )

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(self._ruler.bg))
        geom = self._geom
        if geom is not None:
            edges = self._effective_content_edges()
            cl = edges[0] if edges is not None else geom.content_left
            cr = edges[1] if edges is not None else geom.content_right
            unit = _current_ruler_unit()
            draw_h_ruler(
                painter,
                width=self.width(),
                height=self.height(),
                page_left=geom.page_left,
                page_width=geom.page_width,
                content_left=cl,
                content_right=cr,
                zoom=geom.zoom,
                ruler=self._ruler,
                unit=unit,
            )
            _draw_ruler_subdivisions(
                painter,
                start=cl,
                end=cr,
                zoom=geom.zoom,
                vertical=False,
                ruler=self._ruler,
                unit=unit,
            )
            _draw_ruler_margin_ticks(
                painter,
                page_left=geom.page_left,
                page_width=geom.page_width,
                content_left=cl,
                content_right=cr,
                zoom=geom.zoom,
                unit=unit,
                ruler=self._ruler,
            )
        painter.setPen(QPen(QColor(self._ruler.line), 1.0))
        painter.drawLine(
            QPointF(0.0, float(self.height()) - 0.5),
            QPointF(float(self.width()), float(self.height()) - 0.5),
        )
        centers = self.marker_centers()
        if centers is not None:
            left_x, first_x = centers
            height = float(self.height())
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor(self._ruler.content), 0.8))
            painter.setBrush(QColor(MARKER_COLOR))
            # Top downward triangle: first-line indent.
            painter.drawPolygon(
                QPolygonF(
                    [
                        QPointF(first_x - 4.5, 1.0),
                        QPointF(first_x + 4.5, 1.0),
                        QPointF(first_x, 7.5),
                    ]
                )
            )
            # Middle upward triangle: hanging indent.
            painter.drawPolygon(
                QPolygonF(
                    [
                        QPointF(left_x - 4.5, height - 6.0),
                        QPointF(left_x + 4.5, height - 6.0),
                        QPointF(left_x, height - 12.0),
                    ]
                )
            )
            # Bottom rectangle base: left indent block (moves both together).
            painter.drawRect(QRectF(left_x - 4.5, height - 5.5, 9.0, 4.5))
            right_x = self.right_marker_center()
            if right_x is not None:
                painter.drawPolygon(
                    QPolygonF(
                        [
                            QPointF(right_x - 4.5, height - 1.0),
                            QPointF(right_x + 4.5, height - 1.0),
                            QPointF(right_x, height - 7.5),
                        ]
                    )
                )
            if geom is not None and geom.tab_stops:
                tab_color = QColor(self._ruler.label)
                for idx, (pos_px, align) in enumerate(geom.tab_stops):
                    if self._drag_tab_idx == idx:
                        if self._drag_tab_drop:
                            continue
                        if self._drag_tab_pos is not None:
                            pos_px = self._drag_tab_pos
                    tx = geom.content_left + pos_px * geom.zoom
                    if tx < geom.content_left or tx > geom.content_right:
                        continue
                    _draw_tab_glyph(painter, tx, height - 2.0, align, tab_color)
            if geom is not None and geom.table_col_edges:
                grip_pen = QPen(QColor(self._ruler.label), 1.0)
                painter.setPen(grip_pen)
                painter.setBrush(QColor(self._ruler.bg))
                for edge_px in geom.table_col_edges:
                    gx = geom.content_left + edge_px * geom.zoom
                    if geom.content_left + 2.0 < gx < geom.content_right - 2.0:
                        painter.drawRect(QRectF(gx - 3.0, 5.0, 6.0, height - 10.0))
        painter.end()
        super().paintEvent(event)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:  # noqa: N802 - Qt API
        if not self._interactive:
            return
        from PySide6.QtWidgets import QMenu

        menu = QMenu(self)
        units_menu = menu.addMenu("Ruler Units")
        cur_unit = _current_ruler_unit()
        for code, label in (
            ("in", "Inches (in)"),
            ("cm", "Centimeters (cm)"),
            ("mm", "Millimeters (mm)"),
            ("pt", "Points (pt)"),
        ):
            act = units_menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(cur_unit == code)
            if self._on_unit_change is not None:
                act.triggered.connect(lambda _c=False, u=code: self._on_unit_change(u))
        menu.addSeparator()
        if self._on_tabs_dblclick is not None:
            act_tabs = menu.addAction("Tabs...")
            act_tabs.triggered.connect(lambda _c=False: self._on_tabs_dblclick(None))
        if self._on_margin_dblclick is not None:
            act_ps = menu.addAction("Page Setup...")
            act_ps.triggered.connect(lambda _c=False: self._on_margin_dblclick())
        pin_text_ink_deep(menu)
        menu.popup(event.globalPos())
        event.accept()

    def _hit_marker(
        self, x: float, y: float
    ) -> Literal["left", "first", "hanging", "right"] | None:
        centers = self.marker_centers()
        if centers is None:
            return None
        hit_left = abs(x - centers[0]) <= 5.5 and y >= 10.0
        hit_first = abs(x - centers[1]) <= 5.5 and y < 10.5
        if hit_left and hit_first:
            return "first" if y < 10.0 else "hanging"
        if hit_first:
            return "first"
        if hit_left:
            return "hanging" if y < 17.5 else "left"
        right_x = self.right_marker_center()
        if right_x is not None and abs(x - right_x) <= 5.5 and y >= 10.0:
            return "right"
        return None

    def _hit_margin_edge(self, x: float) -> Literal["margin_left", "margin_right"] | None:
        geom = self._geom
        if geom is None or self._on_margin_commit is None:
            return None
        # Outside edge of the content band so indent handles keep priority.
        if geom.content_left - 10.0 <= x <= geom.content_left - 2.0:
            return "margin_left"
        if geom.content_right + 2.0 <= x <= geom.content_right + 10.0:
            return "margin_right"
        if not geom.markers_visible:
            if abs(x - geom.content_left) <= 5.0:
                return "margin_left"
            if abs(x - geom.content_right) <= 5.0:
                return "margin_right"
        return None

    def _hit_tab_stop(self, x: float) -> int | None:
        geom = self._geom
        if geom is None or not geom.markers_visible or not geom.tab_stops:
            return None
        for idx, (pos_px, _align) in enumerate(geom.tab_stops):
            tx = geom.content_left + pos_px * geom.zoom
            if abs(x - tx) <= 6.0:
                return idx
        return None

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if self._interactive:
            geom = self._geom
            x = event.position().x()
            if geom is not None:
                if (x < geom.content_left or x > geom.content_right) and (
                    self._on_margin_dblclick is not None
                ):
                    self._on_margin_dblclick()
                    event.accept()
                    return
                if (
                    geom.content_left <= x <= geom.content_right
                    and self._on_tabs_dblclick is not None
                ):
                    hit_tab = self._hit_tab_stop(x)
                    self._on_tabs_dblclick(hit_tab)
                    event.accept()
                    return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if not self._interactive or event.button() != Qt.MouseButton.LeftButton:
            event.ignore()
            return
        geom = self._geom
        if geom is None:
            event.ignore()
            return
        x = event.position().x()
        y = event.position().y()
        which = self._hit_marker(x, y)
        if which is not None:
            self._drag = which
            self._drag_li = geom.indent_left
            self._drag_fi = geom.indent_first
            self._drag_ri = geom.indent_right
            self.grabMouse()
            event.accept()
            return
        margin_hit = self._hit_margin_edge(x)
        if margin_hit is not None:
            self._drag = margin_hit
            self._drag_margin_left = max(0.0, (geom.content_left - geom.page_left) / geom.zoom)
            self._drag_margin_right = max(
                0.0, (geom.page_left + geom.page_width - geom.content_right) / geom.zoom
            )
            self.grabMouse()
            event.accept()
            return
        if self._on_tabs_commit is not None and geom.markers_visible:
            hit_tab = self._hit_tab_stop(x)
            if hit_tab is not None:
                self._drag_tab_idx = hit_tab
                self._drag_tab_pos = geom.tab_stops[hit_tab][0]
                self._drag_tab_drop = False
                self.grabMouse()
                event.accept()
                return
            if geom.content_left + 8.0 < x < geom.content_right - 8.0:
                px = round(((x - geom.content_left) / geom.zoom) / 6.0) * 6.0
                if px > 0.0:
                    align = self._get_tab_align() if self._get_tab_align is not None else "left"
                    updated = tuple(
                        sorted([*geom.tab_stops, (float(px), align)], key=lambda t: t[0])
                    )
                    self._on_tabs_commit(updated)
                    event.accept()
                    return
        event.ignore()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        geom = self._geom
        if self._drag_tab_idx is not None and geom is not None:
            x = event.position().x()
            y = event.position().y()
            self._drag_tab_drop = y > self.height() + 10.0 or y < -10.0
            px = max(0.0, (x - geom.content_left) / geom.zoom)
            max_px = max(0.0, (geom.content_right - geom.content_left) / geom.zoom)
            self._drag_tab_pos = min(max_px, round(px / 6.0) * 6.0)
            align = geom.tab_stops[self._drag_tab_idx][1]
            tip = (
                "Drop to remove tab stop"
                if self._drag_tab_drop
                else f"Tab stop ({_TAB_ALIGN_LABELS.get(align, align)}): "
                f"{_format_ruler_value(self._drag_tab_pos)}"
            )
            QToolTip.showText(event.globalPosition().toPoint(), tip, self)
            if self._on_guide_move is not None:
                gx = (
                    None
                    if self._drag_tab_drop
                    else geom.content_left + self._drag_tab_pos * geom.zoom
                )
                self._on_guide_move(gx)
            self.update()
            event.accept()
            return
        if self._drag is None or geom is None:
            if self._interactive and (
                self._hit_marker(event.position().x(), event.position().y()) is not None
                or self._hit_margin_edge(event.position().x()) is not None
                or self._hit_tab_stop(event.position().x()) is not None
            ):
                self.setCursor(Qt.CursorShape.SizeHorCursor)
            else:
                self.unsetCursor()
            event.ignore()
            return
        tip = ""
        if self._drag == "margin_left":
            page_w_doc = geom.page_width / geom.zoom
            right_doc = max(
                0.0, (geom.page_left + geom.page_width - geom.content_right) / geom.zoom
            )
            max_left = max(0.0, page_w_doc - right_doc - self.MIN_CONTENT_PX)
            raw = (event.position().x() - geom.page_left) / geom.zoom
            self._drag_margin_left = min(max(0.0, raw), max_left)
            tip = f"Left margin: {_format_ruler_value(self._drag_margin_left)}"
        elif self._drag == "margin_right":
            page_w_doc = geom.page_width / geom.zoom
            left_doc = max(0.0, (geom.content_left - geom.page_left) / geom.zoom)
            max_right = max(0.0, page_w_doc - left_doc - self.MIN_CONTENT_PX)
            raw = (geom.page_left + geom.page_width - event.position().x()) / geom.zoom
            self._drag_margin_right = min(max(0.0, raw), max_right)
            tip = f"Right margin: {_format_ruler_value(self._drag_margin_right)}"
        elif self._drag == "right":
            px = max(0.0, (geom.content_right - event.position().x()) / geom.zoom)
            self._drag_ri = px
            tip = f"Right indent: {_format_ruler_value(px)}"
        else:
            px = max(0.0, (event.position().x() - geom.content_left) / geom.zoom)
            if self._drag == "left":
                self._drag_li = px
                self._drag_fi = geom.indent_first
                tip = f"Left indent: {_format_ruler_value(px)}"
            elif self._drag == "hanging":
                first_abs = geom.indent_left + geom.indent_first
                self._drag_li = px
                self._drag_fi = first_abs - px
                tip = f"Hanging indent: {_format_ruler_value(px)}"
            else:
                # first line sits at left-indent + first-line-indent.
                self._drag_fi = px - self._drag_li
                tip = f"First line indent: {_format_ruler_value(px)}"
        if tip:
            QToolTip.showText(event.globalPosition().toPoint(), tip, self)
        if self._on_guide_move is not None:
            self._on_guide_move(event.position().x())
        self.update()
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        QToolTip.hideText()
        if self._on_guide_move is not None:
            self._on_guide_move(None)
        if self._drag_tab_idx is not None:
            geom = self._geom
            idx = self._drag_tab_idx
            new_pos = self._drag_tab_pos
            drop = self._drag_tab_drop
            self._drag_tab_idx = None
            self._drag_tab_pos = None
            self._drag_tab_drop = False
            self.releaseMouse()
            if geom is not None and self._on_tabs_commit is not None:
                stops = list(geom.tab_stops)
                if 0 <= idx < len(stops):
                    if drop:
                        stops.pop(idx)
                    elif new_pos is not None:
                        stops[idx] = (float(new_pos), stops[idx][1])
                    stops.sort(key=lambda t: t[0])
                    self._on_tabs_commit(tuple(stops))
            self.update()
            event.accept()
            return
        if self._drag is None:
            event.ignore()
            return
        which = self._drag
        self._drag = None
        self.releaseMouse()
        if which == "margin_left" and self._drag_margin_left is not None:
            val = self._drag_margin_left
            self._drag_margin_left = None
            if self._on_margin_commit is not None:
                self._on_margin_commit("left", val)
        elif which == "margin_right" and self._drag_margin_right is not None:
            val = self._drag_margin_right
            self._drag_margin_right = None
            if self._on_margin_commit is not None:
                self._on_margin_commit("right", val)
        elif which == "hanging":
            if self._on_hanging_commit is not None:
                self._on_hanging_commit(self._drag_li, self._drag_fi)
            else:
                self._on_commit("left", self._drag_li)
        elif which in ("left", "first", "right"):
            value = (
                self._drag_li
                if which == "left"
                else (self._drag_ri if which == "right" else self._drag_fi)
            )
            self._on_commit(which, value)
        self.update()
        event.accept()


class VRuler(QWidget):
    """Mirror of :class:`HRuler` down the left edge, with draggable top/bottom
    margin handles committing ``apply_page_setup``."""

    MIN_CONTENT_PX: Final = 48

    def __init__(
        self,
        ruler: RulerThemeResolved,
        *,
        interactive: bool,
        on_commit: Callable[[Literal["top", "bottom"], float], None],
        on_guide_move: Callable[[float | None], None] | None = None,
        on_unit_change: Callable[[str], object] | None = None,
        on_margin_dblclick: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._ruler = ruler
        self._interactive = interactive
        self._on_commit = on_commit
        self._on_guide_move = on_guide_move
        self._on_unit_change = on_unit_change
        self._on_margin_dblclick = on_margin_dblclick
        self._geom: VRulerGeom | None = None
        self._drag: Literal["top", "bottom"] | None = None
        self._drag_top = 0.0
        self._drag_bottom = 0.0
        self.setFixedWidth(RULER_BAND)
        self.setAccessibleName("Vertical ruler")
        self.setToolTip("Drag the markers to adjust the top and bottom page margins.")

    def set_ruler_theme(self, ruler: RulerThemeResolved) -> None:
        if ruler is self._ruler:
            return
        self._ruler = ruler
        self.update()

    @property
    def geom(self) -> VRulerGeom | None:
        """The geometry last captured for vertical ruler painting."""
        return self._geom

    @property
    def dragging(self) -> Literal["top", "bottom"] | None:
        """Which margin handle is mid-drag (None outside a drag)."""
        return self._drag

    def set_geom(self, geom: VRulerGeom | None) -> None:
        if geom == self._geom and self._drag is None:
            return
        self._geom = geom
        self._drag = None
        self.update()

    def marker_centers(self) -> tuple[float, float]:
        """Marker centre y for ``vruler-top`` and ``vruler-bottom``.
        Returns huge sentinels while no page is visible."""
        geom = self._geom
        if geom is None:
            return (math.inf, math.inf)
        top, bottom = (
            (self._drag_top, self._drag_bottom) if self._drag else (geom.top_px, geom.bottom_px)
        )
        page_bottom = geom.page_top + geom.page_height
        return (
            geom.page_top + top * geom.zoom,
            page_bottom - bottom * geom.zoom,
        )

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(self._ruler.bg))
        geom = self._geom
        if geom is not None:
            unit = _current_ruler_unit()
            draw_v_ruler(
                painter,
                width=self.width(),
                height=self.height(),
                page_top=geom.page_top,
                page_height=geom.page_height,
                content_top=geom.content_top,
                content_bottom=geom.content_bottom,
                zoom=geom.zoom,
                ruler=self._ruler,
                unit=unit,
            )
            _draw_ruler_subdivisions(
                painter,
                start=geom.content_top,
                end=geom.content_bottom,
                zoom=geom.zoom,
                vertical=True,
                ruler=self._ruler,
                unit=unit,
            )
        painter.setPen(QPen(QColor(self._ruler.line), 1.0))
        painter.drawLine(
            QPointF(float(self.width()) - 0.5, 0.0),
            QPointF(float(self.width()) - 0.5, float(self.height())),
        )
        if geom is not None:
            top_y, bottom_y = self.marker_centers()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor(self._ruler.content), 0.8))
            painter.setBrush(QColor(MARKER_COLOR))
            # .vruler-marker (left:0, border-left 7) = right triangle
            # 10px tall, tip at x = 7.
            painter.drawPolygon(
                QPolygonF(
                    [
                        QPointF(0.0, top_y - 5.0),
                        QPointF(0.0, top_y + 5.0),
                        QPointF(7.0, top_y),
                    ]
                )
            )
            painter.drawPolygon(
                QPolygonF(
                    [
                        QPointF(0.0, bottom_y - 5.0),
                        QPointF(0.0, bottom_y + 5.0),
                        QPointF(7.0, bottom_y),
                    ]
                )
            )
        painter.end()
        super().paintEvent(event)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:  # noqa: N802 - Qt API
        if not self._interactive:
            return
        from PySide6.QtWidgets import QMenu

        menu = QMenu(self)
        units_menu = menu.addMenu("Ruler Units")
        cur_unit = _current_ruler_unit()
        for code, label in (
            ("in", "Inches (in)"),
            ("cm", "Centimeters (cm)"),
            ("mm", "Millimeters (mm)"),
            ("pt", "Points (pt)"),
        ):
            act = units_menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(cur_unit == code)
            if self._on_unit_change is not None:
                act.triggered.connect(lambda _c=False, u=code: self._on_unit_change(u))
        if self._on_margin_dblclick is not None:
            menu.addSeparator()
            act_ps = menu.addAction("Page Setup...")
            act_ps.triggered.connect(lambda _c=False: self._on_margin_dblclick())
        pin_text_ink_deep(menu)
        menu.popup(event.globalPos())
        event.accept()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        geom = self._geom
        if not self._interactive or geom is None or event.button() != Qt.MouseButton.LeftButton:
            event.ignore()
            return
        y = event.position().y()
        top_y, bottom_y = self.marker_centers()
        which: Literal["top", "bottom"] | None = None
        if abs(y - top_y) <= 5.0:
            which = "top"
        elif abs(y - bottom_y) <= 5.0:
            which = "bottom"
        if which is None:
            event.ignore()
            return
        self._drag = which
        self._drag_top = geom.top_px
        self._drag_bottom = geom.bottom_px
        self.grabMouse()
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        geom = self._geom
        if self._drag is None or geom is None:
            event.ignore()
            return
        page_h_doc = geom.page_height / geom.zoom
        y = event.position().y()
        if self._drag == "top":
            max_top = page_h_doc - self._drag_bottom - self.MIN_CONTENT_PX
            self._drag_top = max(0.0, min(max_top, (y - geom.page_top) / geom.zoom))
            tip = f"Top margin: {_format_ruler_value(self._drag_top)}"
        else:
            page_bottom = geom.page_top + geom.page_height
            max_bottom = page_h_doc - self._drag_top - self.MIN_CONTENT_PX
            self._drag_bottom = max(0.0, min(max_bottom, (page_bottom - y) / geom.zoom))
            tip = f"Bottom margin: {_format_ruler_value(self._drag_bottom)}"
        QToolTip.showText(event.globalPosition().toPoint(), tip, self)
        if self._on_guide_move is not None:
            self._on_guide_move(y)
        self.update()
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        QToolTip.hideText()
        if self._on_guide_move is not None:
            self._on_guide_move(None)
        if self._drag is None:
            event.ignore()
            return
        which = self._drag
        value = self._drag_top if which == "top" else self._drag_bottom
        self._drag = None
        self.releaseMouse()
        self._on_commit(which, value)
        self.update()
        event.accept()


# ---------------------------------------------------------------------------
# Click pacing
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class ClickCounter:
    """Host-side click detail.

    Successive clicks inside roughly 500 ms and a few pixels count as detail
    2, 3, ...; the selection controller reads that count for
    word/paragraph/triple selection.
    """

    _last_ms: int = 0
    _last_x: float = math.inf
    _last_y: float = math.inf
    _count: int = 0

    def next(self, x: float, y: float, now_ms: int) -> int:
        """Advance the counter for a press at ``(x, y)``; return its detail."""
        close = (
            self._count > 0
            and now_ms - self._last_ms <= CLICK_DETAIL_WINDOW_MS
            and abs(x - self._last_x) <= CLICK_DETAIL_SLOP_PX
            and abs(y - self._last_y) <= CLICK_DETAIL_SLOP_PX
        )
        self._count = self._count + 1 if close else 1
        self._last_ms = now_ms
        self._last_x = x
        self._last_y = y
        return self._count

    @property
    def current(self) -> int:
        return self._count

    def reset(self) -> None:
        """Forget the last press (used when the window regains focus)."""
        self._count = 0
        self._last_ms = 0
        self._last_x = math.inf
        self._last_y = math.inf

    def arm_double_click(self, x: float, y: float, now_ms: int) -> None:
        """Seed one prior press so the next press at the same point has detail 2."""
        self._count = 1
        self._last_ms = now_ms
        self._last_x = x
        self._last_y = y


# ---------------------------------------------------------------------------
# Ribbon mount
# ---------------------------------------------------------------------------


class _TabScrollResizeFilter(QObject):
    """Trigger tab-overflow recalculation whenever the tab strip viewport resizes."""

    def __init__(self, on_resize: Callable[[], None], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._on_resize = on_resize

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        del obj
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self._on_resize()
        return False


class _RibbonTabButton(QToolButton):
    """Ribbon strip tab button drawing a crisp bottom accent underline when active."""

    def __init__(self, theme: ThemeName = "light", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme: ThemeName = theme
        self._suppress_bar = False
        self.setAutoRaise(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_theme(self, theme: ThemeName) -> None:
        self._theme = theme
        self.update()

    def set_suppress_bar(self, suppress: bool) -> None:
        if self._suppress_bar != suppress:
            self._suppress_bar = suppress
            self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        base = super().sizeHint()
        bold_font = QFont(self.font())
        bold_font.setBold(True)
        from PySide6.QtGui import QFontMetrics as _QFM

        fm = _QFM(bold_font)
        text_w = fm.horizontalAdvance(self.text()) + 22
        return QSize(max(base.width(), text_w), max(base.height(), 30))

    def enterEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        tok = tokens_for(self._theme)
        dark = is_dark_theme(self._theme)
        accent_bar = QColor(colors_for(self._theme).accent if dark else tok.accent_fill)
        accent_ink = QColor(tok.accent_text if dark else tok.accent_fill)
        is_ctx = bool(self.property("rib-tab-ctx"))
        is_file = bool(self.property("file"))
        rect = self.rect()

        if self.isChecked():
            fill_hex = theme_pick(_TAB_ACTIVE_FILL, self._theme)
            painter.fillRect(rect.adjusted(1, 2, -1, 0), QColor(fill_hex))
            painter.setPen(QPen(QColor(tok.border_subtle), 1.0))
            painter.drawLine(rect.left() + 1, rect.top() + 2, rect.right() - 1, rect.top() + 2)
            painter.drawLine(rect.left() + 1, rect.top() + 2, rect.left() + 1, rect.bottom())
            painter.drawLine(rect.right() - 1, rect.top() + 2, rect.right() - 1, rect.bottom())
            font = QFont(self.font())
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(accent_ink)
            painter.drawText(
                rect.adjusted(0, 1, 0, -2),
                int(Qt.AlignmentFlag.AlignCenter),
                self.text(),
            )
            if not self._suppress_bar:
                bar_h = 3.0
                painter.fillRect(
                    QRectF(
                        4.0,
                        max(0.0, self.height() - bar_h),
                        max(4.0, self.width() - 8.0),
                        bar_h,
                    ),
                    accent_bar,
                )
        else:
            if self.underMouse():
                painter.fillRect(rect.adjusted(2, 3, -2, -2), QColor(tok.surface_hover))
            elif is_file:
                tint = QColor(tok.accent_subtle)
                tint.setAlpha(140 if dark else 110)
                painter.fillRect(rect.adjusted(2, 3, -2, -2), tint)
            font = QFont(self.font())
            font.setBold(is_ctx or is_file)
            painter.setFont(font)
            painter.setPen(accent_ink if (is_ctx or is_file) else QColor(tok.ink_primary))
            painter.drawText(
                rect.adjusted(0, 1, 0, -1),
                int(Qt.AlignmentFlag.AlignCenter),
                self.text(),
            )

        if self.hasFocus():
            focus_pen = QPen(accent_bar, 1.0, Qt.PenStyle.DotLine)
            painter.setPen(focus_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect.adjusted(2, 3, -3, -3))


class _TitleElidedLabel(QLabel):
    """One-line document title label that ellipsizes on narrow mobile bars."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setToolTip(text)
        self.setText(text)

    def setText(self, text: str) -> None:  # noqa: N802 - Qt API
        super().setText(text)
        self.setToolTip(text)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        del event
        painter = QPainter(self)
        elided = self.fontMetrics().elidedText(
            self.text(), Qt.TextElideMode.ElideRight, max(0, self.contentsRect().width())
        )
        painter.setPen(self.palette().color(QPalette.ColorRole.WindowText))
        painter.setFont(self.font())
        painter.drawText(self.contentsRect(), int(self.alignment()), elided)
        painter.end()


class RibbonHost(QWidget):
    """The toolbar chrome: identity row, tab strip and tab panels.

    ``group``/``btn``/``select`` fill a tab, and ``add_tab`` returns the panel
    they build into.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        platform_profile: PlatformProfile | str | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("sw-toolbar")
        self.setMinimumWidth(0)
        self._theme: ThemeName = "light"
        self._collapse_anim: QVariantAnimation | None = None
        self._tab_fade_anim: QVariantAnimation | None = None
        self._tab_bar_anim: QVariantAnimation | None = None
        self._tab_bar_x: float = 0.0
        self._tab_bar_w: float = 0.0
        self._body_target_h: int = 0
        self._anim_effects_enabled = lambda: True
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.setAlignment(Qt.AlignmentFlag.AlignTop)

        from solidwriting.ui.i18n import tl

        self._platform_profile = resolve_platform_profile(platform_profile)
        self._title_bar = QWidget(self)
        self._title_bar.setObjectName("sw-title-bar")
        self._title_bar.setMinimumWidth(0)
        self._title_bar.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._title_bar.setFixedHeight(22)
        self._title_bar.setAutoFillBackground(True)
        self._title_layout = QHBoxLayout(self._title_bar)
        self._title_layout.setContentsMargins(10, 1, 10, 1)
        self._title_layout.setSpacing(6)
        self.mobile_home_btn = QToolButton(self._title_bar)
        self.mobile_home_btn.setObjectName("sw-mobile-home")
        self.mobile_home_btn.setToolTip("Start Screen (Home)")
        self.mobile_home_btn.setAccessibleName("Start Screen")
        self.mobile_home_btn.setAutoRaise(True)
        self.mobile_home_btn.setFixedSize(36, 36)
        self.mobile_home_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.mobile_home_btn.setStyleSheet(
            "QToolButton#sw-mobile-home { background: transparent; border: none; "
            "padding: 2px; border-radius: 6px; }"
        )
        from solidwriting.resources import icon_path as _mh_icon_path

        _mh_file = _mh_icon_path()
        if _mh_file.exists():
            _mh_pm = QIcon(str(_mh_file)).pixmap(QSize(24, 24))
            if not _mh_pm.isNull():
                self.mobile_home_btn.setIcon(QIcon(_mh_pm))
                self.mobile_home_btn.setIconSize(QSize(24, 24))
        self.mobile_home_btn.setVisible(False)
        self._title_layout.addWidget(self.mobile_home_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        self.title_status_label = _TitleElidedLabel(
            f"Untitled - {tl('Saved')}", self._title_bar
        )
        self.title_status_label.setObjectName("sw-doc-title-status")
        self.title_status_label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.title_status_label.setMinimumWidth(0)
        self.title_status_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        tlf = self.title_status_label.font()
        tlf.setPixelSize(12)
        self.title_status_label.setFont(tlf)
        self._title_layout.addWidget(self.title_status_label, 1)
        self.mobile_commands_btn = QToolButton(self._title_bar)
        self.mobile_commands_btn.setObjectName("sw-mobile-commands")
        self.mobile_commands_btn.setToolTip("More commands (Ctrl+K)")
        self.mobile_commands_btn.setAccessibleName("Commands")
        self.mobile_commands_btn.setAutoRaise(True)
        self.mobile_commands_btn.setFixedSize(36, 36)
        self.mobile_commands_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.mobile_commands_btn.setStyleSheet(
            "QToolButton#sw-mobile-commands { background: transparent; border: none; "
            "padding: 4px; border-radius: 6px; }"
        )
        from solidwriting.ui.icons import ICONS as _CMD_ICONS
        from solidwriting.ui.ribbon_chrome import set_control_icon as _set_cmd_icon

        _set_cmd_icon(self.mobile_commands_btn, _CMD_ICONS["devtools"], 18)
        self.mobile_commands_btn.setVisible(False)
        self._title_layout.addWidget(
            self.mobile_commands_btn, 0, Qt.AlignmentFlag.AlignVCenter
        )
        # Mobile-native alternatives to desktop window chrome.  Hidden on
        # desktop so native window controls/shortcuts remain untouched.
        self.mobile_back_btn = self._mobile_action_button(
            "sw-mobile-back",
            "Back",
            "Back / Close",
            "Back to the previous layer or close the document window",
        )
        self.mobile_focus_btn = self._mobile_action_button(
            "sw-mobile-focus",
            "Focus",
            "Focus / Fullscreen",
            "Toggle Focus / fullscreen editing mode",
        )
        self.mobile_documents_btn = self._mobile_action_button(
            "sw-mobile-documents",
            "Docs",
            "Documents and tabs",
            "Open documents and tabs switcher",
        )
        self.mobile_background_btn = self._mobile_action_button(
            "sw-mobile-background",
            "Min",
            "Minimize / background",
            "Minimize the shell or background the app (Home/Recents on Android)",
        )
        self.mobile_minimize_btn = self.mobile_background_btn
        for button in (
            self.mobile_back_btn,
            self.mobile_focus_btn,
            self.mobile_documents_btn,
            self.mobile_background_btn,
        ):
            self._title_layout.addWidget(button)
        self.mobile_focus_btn.setCheckable(True)
        outer.addWidget(self._title_bar)
        self.set_platform_profile(self._platform_profile)

        self._top_strip = QWidget(self)
        self._top_strip.setObjectName("sw-top-strip")
        self._top_strip.setMinimumWidth(0)
        self._top_strip.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        top_layout = QHBoxLayout(self._top_strip)
        top_layout.setContentsMargins(12, 2, 8, 1)
        top_layout.setSpacing(4)
        self._top_layout = top_layout

        self.title_search = QLineEdit(self._top_strip)
        self.title_search.setObjectName("sw-title-search")
        self.title_search.hide()

        self._tabs_bar = QWidget(self._top_strip)
        self._tabs_bar.setObjectName("rib-tabs")
        self._tabs_bar.setMinimumWidth(0)
        self._tabs_bar.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        tabs_layout = QHBoxLayout(self._tabs_bar)
        tabs_layout.setContentsMargins(0, 0, 0, 0)
        tabs_layout.setSpacing(2)
        self._tabs_layout = tabs_layout
        self.home_btn = QToolButton(self._tabs_bar)
        self.home_btn.setObjectName("sw-home-btn")
        self.home_btn.setToolTip("Start Screen (Home)")
        self.home_btn.setAccessibleName("Start Screen")
        self.home_btn.setAutoRaise(True)
        self.home_btn.setFixedSize(28, 28)
        self.home_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        from solidwriting.resources import icon_path as _sw_icon_path

        _icon_file = _sw_icon_path()
        if _icon_file.exists():
            _pm = QIcon(str(_icon_file)).pixmap(QSize(20, 20))
            if not _pm.isNull():
                self.home_btn.setIcon(QIcon(_pm))
                self.home_btn.setIconSize(QSize(20, 20))
        else:
            from solidwriting.ui.icons import ICONS as _RIB_ICONS
            from solidwriting.ui.ribbon_chrome import set_control_icon as _set_btn_icon

            _set_btn_icon(self.home_btn, _RIB_ICONS["home"], 15)
        tabs_layout.addWidget(self.home_btn, 0)
        self._qat_slot = QWidget(self._tabs_bar)
        self._qat_slot.setObjectName("sw-qat-slot")
        self._qat_layout = QHBoxLayout(self._qat_slot)
        self._qat_layout.setContentsMargins(0, 0, 2, 0)
        self._qat_layout.setSpacing(2)
        tabs_layout.addWidget(self._qat_slot, 0)
        self._tab_scroll = QScrollArea(self._tabs_bar)
        self._tab_scroll.setObjectName("rib-tab-scroll")
        self._tab_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._tab_scroll.setWidgetResizable(True)
        self._tab_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._tab_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._tab_scroll.setMinimumWidth(0)
        self._tab_scroll.setFixedHeight(30)
        self._tab_scroll.setAutoFillBackground(False)
        self._tab_scroll.viewport().setAutoFillBackground(False)
        self._tab_scroll_inner = QWidget()
        self._tab_scroll_inner.setObjectName("rib-tab-scroll-inner")
        self._tab_scroll_inner.setAutoFillBackground(False)
        self._tab_row = QHBoxLayout(self._tab_scroll_inner)
        self._tab_row.setContentsMargins(0, 0, 0, 0)
        self._tab_row.setSpacing(2)
        self._tab_row.addStretch(1)
        self._tab_scroll.setWidget(self._tab_scroll_inner)
        self._tab_indicator = QWidget(self._tab_scroll_inner)
        self._tab_indicator.setObjectName("rib-tab-indicator")
        self._tab_indicator.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._tab_indicator.setAutoFillBackground(True)
        self._tab_indicator.hide()
        self._tab_indicator_start = QRectF()
        self._tab_indicator_end = QRectF()
        self._tab_indicator_target: QToolButton | None = None
        from solidwriting.ui.smooth_motion import DisplayClockAnimation

        self._tab_indicator_anim = DisplayClockAnimation(
            self, target=self, easing="out_cubic"
        )
        self._tab_indicator_anim.setStartValue(0.0)
        self._tab_indicator_anim.setEndValue(1.0)
        self._tab_indicator_anim.setDuration(150)
        self._tab_indicator_anim.valueChanged.connect(self._on_tab_indicator_tick)
        self._tab_indicator_anim.finished.connect(self._on_tab_indicator_done)
        self._tab_fade_panel: QWidget | None = None
        install_touch_scroll(self._tab_scroll, horizontal=True, vertical=False)
        tabs_layout.addWidget(self._tab_scroll, 1)
        top_layout.addWidget(self._tabs_bar, 1)

        self._ident_row = QWidget(self._top_strip)
        self._ident_row.setObjectName("sw-ident-row")
        ident_layout = QHBoxLayout(self._ident_row)
        ident_layout.setContentsMargins(4, 0, 0, 2)
        ident_layout.setSpacing(4)
        self._ident_layout = ident_layout
        self._header_review = QWidget(self._ident_row)
        self._header_review.setObjectName("sw-header-review")
        self.header_layout = QHBoxLayout(self._header_review)
        self.header_layout.setContentsMargins(0, 0, 0, 0)
        self.header_layout.setSpacing(4)
        ident_layout.addStretch(1)
        ident_layout.addWidget(self._header_review)
        self.compact_actions_btn = QToolButton(self._ident_row)
        self.compact_actions_btn.setObjectName("sw-compact-actions")
        self.compact_actions_btn.setText("\u22ee")
        self.compact_actions_btn.setToolTip("More actions")
        self.compact_actions_btn.setAccessibleName("More actions")
        self.compact_actions_btn.setAutoRaise(True)
        self.compact_actions_btn.setFixedSize(28, 26)
        self.compact_actions_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.compact_actions_btn.setPopupMode(
            QToolButton.ToolButtonPopupMode.InstantPopup
        )
        self._compact_menu = QMenu(self.compact_actions_btn)
        self.compact_actions_btn.setMenu(self._compact_menu)
        self.compact_actions_btn.setVisible(False)
        ident_layout.addWidget(self.compact_actions_btn)
        top_layout.addWidget(self._ident_row, 0)
        outer.addWidget(self._top_strip)

        # The ribbon bodies are hosted in a real QScrollArea: the
        # panels' combined minimum width (sum of the group hints, ~1388px) used
        # to propagate through the layout into the window's minimum track
        # width, so at 150% DPI ``showMaximized`` exceeded the screen
        # (``QWindowsWindow::setGeometry: Unable to set geometry … mintrack=…``).
        # A scroll area's own minimum is frame + scrollbar, so the content may
        # grow past the viewport and the window may shrink below the ribbon's
        self._bodies = QWidget()
        self._bodies.setObjectName("rib-bodies")
        self._body_layout = QHBoxLayout(self._bodies)
        self._body_layout.setContentsMargins(0, 0, 0, 0)
        self._body_layout.setSpacing(0)
        self._bodies_scroll = QScrollArea(self)
        self._bodies_scroll.setObjectName("rib-bodies-scroll")
        self._bodies_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._bodies_scroll.setWidgetResizable(True)
        self._bodies_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self._bodies_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self._bodies_scroll.setAlignment(
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft
        )
        self._bodies_scroll.setMinimumHeight(0)
        self._bodies_scroll.setMaximumHeight(114)
        self._bodies_scroll.setWidget(self._bodies)
        install_touch_scroll(self._bodies_scroll, horizontal=True, vertical=True)
        outer.addWidget(self._bodies_scroll, 0)

        self._buttons: dict[str, QToolButton] = {}
        self._panels: dict[str, QWidget] = {}
        self._order: list[str] = []
        self._current: str | None = None
        # The strip tabs rest on their own face (see ``_paint_tab_faces``),
        # which needs a theme to name the open tab's tone with. The shell
        # pushes its real one in right after construction.
        self._on_show: Callable[[str], None] | None = None
        self._on_tab_strip_resize: Callable[[], None] | None = None
        self._narrow_clip_width: int | None = None
        self._tab_scroll.viewport().installEventFilter(
            _TabScrollResizeFilter(self._handle_tab_strip_resize, self._tab_scroll)
        )
        # - the toolbar's collapsed state is an explicit
        # flag, not a read of the body's visibility (the chrome preset can hide
        # the body while the ribbon is "expanded").
        self._collapsed = False
        self._chrome_minimal = False
        self._mobile_body_scroll = False
        self._on_collapse: Callable[[bool], None] | None = None
        self.set_collapsed(False)

    def _mobile_action_button(
        self,
        object_name: str,
        text: str,
        accessible_name: str,
        tooltip: str,
    ) -> QToolButton:
        """Build a touch-sized mobile shell button inside the title strip."""
        button = QToolButton(self._title_bar)
        button.setObjectName(object_name)
        button.setText(text)
        button.setToolTip(tooltip)
        button.setAccessibleName(accessible_name)
        button.setAutoRaise(True)
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setMinimumWidth(44)
        button.setFixedHeight(44)
        action_font = button.font()
        action_font.setPixelSize(12)
        button.setFont(action_font)
        self._style_mobile_action_button(button, self._theme)
        button.setVisible(False)
        return button

    def _style_mobile_action_button(
        self, button: QToolButton, theme: ThemeName
    ) -> None:
        tok = tokens_for(theme)
        button.setPalette(
            palette_with(
                theme,
                {
                    QPalette.ColorRole.Window: tok.surface_subtle,
                    QPalette.ColorRole.WindowText: tok.ink_primary,
                    QPalette.ColorRole.Button: tok.surface_subtle,
                    QPalette.ColorRole.ButtonText: tok.ink_primary,
                    QPalette.ColorRole.Text: tok.ink_primary,
                },
            )
        )

    def _style_mobile_action_buttons(self, theme: ThemeName) -> None:
        for button in (
            self.mobile_back_btn,
            self.mobile_focus_btn,
            self.mobile_documents_btn,
            self.mobile_background_btn,
        ):
            self._style_mobile_action_button(button, theme)

    def set_platform_profile(self, profile: PlatformProfile | str) -> None:
        """Show mobile-native chrome controls only on mobile/touch shells."""
        self._platform_profile = resolve_platform_profile(profile)
        mobile = self._platform_profile.is_mobile
        if mobile:
            self._title_layout.setContentsMargins(4, 2, 4, 2)
            self._title_layout.setSpacing(4)
            self._title_bar.setFixedHeight(44)
        else:
            self._title_layout.setContentsMargins(10, 1, 10, 1)
            self._title_layout.setSpacing(6)
            self._title_bar.setFixedHeight(22)
        self._style_mobile_action_buttons(self._theme)
        for button in (
            self.mobile_back_btn,
            self.mobile_documents_btn,
            self.mobile_background_btn,
            self.mobile_focus_btn,
        ):
            button.setVisible(False)
        if hasattr(self, "mobile_home_btn"):
            self.mobile_home_btn.setVisible(mobile)
        if hasattr(self, "mobile_commands_btn"):
            self.mobile_commands_btn.setVisible(mobile)
        if hasattr(self, "title_status_label"):
            self.title_status_label.setAlignment(
                (Qt.AlignmentFlag.AlignCenter if mobile else Qt.AlignmentFlag.AlignLeft)
                | Qt.AlignmentFlag.AlignVCenter
            )
        if hasattr(self, "compact_actions_btn") and hasattr(self, "_ident_layout"):
            if mobile:
                if self.compact_actions_btn.parentWidget() is not self._title_bar:
                    self._ident_layout.removeWidget(self.compact_actions_btn)
                    self._title_layout.addWidget(
                        self.compact_actions_btn, 0, Qt.AlignmentFlag.AlignVCenter
                    )
                self.compact_actions_btn.setFixedSize(36, 36)
                self.compact_actions_btn.setStyleSheet(
                    "QToolButton#sw-compact-actions { background: transparent; border: none; "
                    "padding: 2px; border-radius: 6px; font-size: 18px; }"
                    "QToolButton#sw-compact-actions::menu-indicator { image: none; width: 0px; }"
                )
            else:
                if self.compact_actions_btn.parentWidget() is not self._ident_row:
                    self._title_layout.removeWidget(self.compact_actions_btn)
                    self._ident_layout.addWidget(self.compact_actions_btn)
                self.compact_actions_btn.setFixedSize(28, 26)
                self.compact_actions_btn.setStyleSheet("")
        if hasattr(self, "home_btn"):
            self.home_btn.setVisible(not mobile)
        self._title_bar.setVisible(mobile)
        if hasattr(self, "_tab_scroll"):
            tab_height = 44 if mobile else 30
            self._tab_scroll.setFixedHeight(tab_height)
            self._tab_scroll_inner.setMinimumHeight(tab_height if mobile else 0)
            if hasattr(self, "_top_strip"):
                self._top_strip.setFixedHeight(tab_height + 4)
            for button in self._buttons.values():
                button.setMinimumHeight(tab_height if mobile else 0)
                bf = button.font()
                bf.setPixelSize(14 if mobile else 13)
                button.setFont(bf)
            overflow = self._tabs_bar.findChild(QToolButton, "rib-tab-overflow")
            if overflow is not None:
                if mobile:
                    overflow.setFixedSize(44, 44)
                else:
                    overflow.setMinimumSize(0, 0)
                    overflow.setMaximumSize(16777215, 16777215)

    # header

    @property
    def header_review(self) -> QWidget:
        """The host of the mode select and pane buttons."""
        return self._header_review

    @property
    def qat_slot(self) -> QWidget:
        return self._qat_slot

    def qat_layout(self) -> QHBoxLayout:
        return self._qat_layout

    @property
    def ident_row(self) -> QWidget:
        return self._ident_row

    def ident_layout(self) -> QHBoxLayout:
        """Child layout for the identity row: a stretch followed by the header
        review button."""
        return self._ident_layout

    def tabs_bar(self) -> QWidget:
        return self._tabs_bar

    def set_compact_actions(self, items: list[tuple[str, Callable[[], object] | None]]) -> None:
        """Populate the narrow-width overflow actions menu."""
        self._compact_menu.clear()
        for label, callback in items:
            action = self._compact_menu.addAction(label)
            if callback is not None:
                action.triggered.connect(
                    lambda _checked=False, fn=callback: fn()
                )

    def tabs_layout(self) -> QHBoxLayout:
        """Layout for the tabs bar (the overflow menu button appends into it)."""
        return self._tabs_layout

    def tab_scroll(self) -> QWidget:
        return self._tab_scroll

    def tab_scroll_layout(self) -> QHBoxLayout:
        """Layout for the scrolling tab row, sized from its content width."""
        return self._tab_row

    # tabs

    @property
    def active_tab(self) -> str | None:
        """The visible panel id."""
        return self._current

    def tabs(self) -> tuple[str, ...]:
        """Every tab id, in registration order."""
        return tuple(self._order)

    def panel(self, tab_id: str) -> QWidget | None:
        """The tab's panel container that groups are appended to."""
        return self._panels.get(tab_id)

    def button(self, tab_id: str) -> QToolButton | None:
        """The tab's ``.rib-tab`` button."""
        return self._buttons.get(tab_id)

    def set_on_show(self, callback: Callable[[str], None] | None) -> None:
        """Hook fired after ``show_tab``."""
        self._on_show = callback

    def set_on_tab_strip_resize(self, callback: Callable[[], None] | None) -> None:
        self._on_tab_strip_resize = callback

    def _handle_tab_strip_resize(self) -> None:
        if self._on_tab_strip_resize is not None:
            self._on_tab_strip_resize()

    def _pin_tab_ink(self, button: QToolButton) -> None:
        """Explicitly pin the label ink of a strip tab button.

        Thin alias for :func:`solidwriting.ui.native_theme.pin_text_ink`, which
        carries the reasoning (QWindows11Style derives a white label from an
        inheriting palette) and the guard that leaves a control that named its
        own ink alone. Kept as its own method because the strip tabs are built
        before anything else and re-pinned from :meth:`apply_theme`.
        """
        pin_text_ink(button)

    def set_theme(self, theme: ThemeName) -> None:
        self._theme = theme
        tok = tokens_for(theme)
        self._title_bar.setPalette(
            palette_with(
                theme,
                {
                    QPalette.ColorRole.Window: tok.surface_subtle,
                    QPalette.ColorRole.WindowText: tok.ink_primary,
                },
            )
        )
        self.title_status_label.setPalette(
            palette_with(theme, {QPalette.ColorRole.WindowText: tok.ink_muted})
        )
        self._style_mobile_action_buttons(theme)
        if hasattr(self, "mobile_commands_btn"):
            from solidwriting.ui.icons import ICONS as _CMD_ICONS
            from solidwriting.ui.ribbon_chrome import set_control_icon as _set_cmd_icon

            _set_cmd_icon(self.mobile_commands_btn, _CMD_ICONS["devtools"], 18)
        if hasattr(self, "compact_actions_btn"):
            self.compact_actions_btn.setPalette(
                palette_with(
                    theme,
                    {
                        QPalette.ColorRole.WindowText: tok.ink_primary,
                        QPalette.ColorRole.ButtonText: tok.ink_primary,
                    },
                )
            )
        self.title_search.setPalette(
            palette_with(
                theme,
                {
                    QPalette.ColorRole.Base: tok.surface_card,
                    QPalette.ColorRole.Text: tok.ink_primary,
                    QPalette.ColorRole.PlaceholderText: tok.ink_muted,
                },
            )
        )
        autosave_btn = self._qat_slot.findChild(QAbstractButton, "sw-qat-autosave")
        if autosave_btn is not None and hasattr(autosave_btn, "set_theme"):
            autosave_btn.set_theme(theme)
        for button in self._buttons.values():
            if isinstance(button, _RibbonTabButton):
                button.set_theme(theme)
            self._pin_tab_ink(button)
        bar_qss = scrollbar_stylesheet(theme)
        self._bodies_scroll.horizontalScrollBar().setStyleSheet(bar_qss)
        self._bodies_scroll.verticalScrollBar().setStyleSheet(bar_qss)
        for lbl in self._bodies.findChildren(QLabel, "rib-label"):
            lbl.setPalette(palette_with(theme, {QPalette.ColorRole.WindowText: tok.ink_muted}))
        self._paint_tab_faces()

    def _paint_tab_faces(self) -> None:
        """Give the open tab a face of its own so the strip reads as tabs.

        Measured (``probe_tabs.py``): the strip, every tab face and the ribbon
        body were ONE flat colour and the checked tab was byte-identical to the
        idle ones - nothing said "tab". ``probe_tab_roles.py`` then painted each
        role green on the real buttons and found ``QPalette::Button`` is the
        ONLY role that fills a tab face, in both states, while ``Highlight`` is
        ignored outright. So the open tab names ``Button`` (via
        :func:`solidwriting.ui.native_theme.set_rest_face`) and every closed one
        gives the name back, which leaves it resting on the strip and lets a
        later theme switch re-read the strip rather than repeat a stale tone.
        """
        for button in self._buttons.values():
            if button.isChecked():
                set_rest_face(button, QColor(theme_pick(_TAB_ACTIVE_FILL, self._theme)))
            else:
                clear_rest_face(button)
            button.update()

    def add_tab(self, tab_id: str, label: str, *, file_tab: bool = False) -> QWidget:
        """
        Creates the strip button and the panel, appends both, and returns the
        panel so the caller can fill it.
        """
        if tab_id in self._panels:
            return self._panels[tab_id]
        button = _RibbonTabButton(self._theme, self._tab_scroll_inner)
        button.setText(label)
        bf = button.font()
        bf.setPixelSize(14 if self._platform_profile.is_mobile else 13)
        button.setFont(bf)
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        button.setCheckable(True)
        button.clicked.connect(lambda _checked=False, tid=tab_id: self.show_tab(tid))
        button.setObjectName("rib-tab")
        button.setProperty("file", bool(file_tab))
        self._pin_tab_ink(button)
        count = self._tab_row.count()
        last = self._tab_row.itemAt(count - 1) if count else None
        if last is not None and last.widget() is None:
            self._tab_row.insertWidget(count - 1, button)  # before the filler
        else:
            self._tab_row.addWidget(button)
        panel = QWidget(self._bodies)
        panel.setObjectName("rib-panel")
        self._body_layout.addWidget(panel)
        self._buttons[tab_id] = button
        self._panels[tab_id] = panel
        self._order.append(tab_id)
        panel.setVisible(False)
        self._paint_tab_faces()
        return panel

    def fit_narrow_tabs(self, width: int | None) -> None:
        """Fit tabs onto narrow desktop strips while mobile strips scroll instead."""
        mobile = self._platform_profile.is_mobile
        narrow = width is not None and width < 720
        clip = narrow and not mobile
        self._narrow_clip_width = width if clip else None
        self._title_bar.setVisible(mobile)
        self.compact_actions_btn.setVisible(narrow)
        tab_height = 44 if mobile else 30
        if self._tab_scroll.height() != tab_height:
            self._tab_scroll.setFixedHeight(tab_height)
        if hasattr(self, "_top_strip") and self._top_strip.height() != tab_height + 4:
            self._top_strip.setFixedHeight(tab_height + 4)
        inner_min_h = tab_height if mobile else 0
        if self._tab_scroll_inner.minimumHeight() != inner_min_h:
            self._tab_scroll_inner.setMinimumHeight(inner_min_h)
        if mobile:
            for button in self._buttons.values():
                if button.minimumHeight() != tab_height:
                    button.setMinimumHeight(tab_height)
            overflow = self._tabs_bar.findChild(QToolButton, "rib-tab-overflow")
            if overflow is not None and overflow.width() != 44:
                overflow.setFixedSize(44, 44)
        if narrow:
            self._header_review.setProperty("narrow_clipped", True)
            self._header_review.setVisible(False)
        else:
            if bool(self._header_review.property("narrow_clipped")):
                self._header_review.setProperty("narrow_clipped", False)
            self._header_review.setVisible(True)
        if not narrow:
            for button in self._buttons.values():
                if bool(button.property("narrow_pinned_min")):
                    button.setMinimumWidth(0)
                    button.setProperty("narrow_pinned_min", False)
                if bool(button.property("narrow_clipped")):
                    button.setProperty("narrow_clipped", False)
                    if not bool(button.property("rib-tab-ctx")):
                        button.setVisible(True)
            return

        ident_w = self._ident_row.sizeHint().width() if not self._ident_row.isHidden() else 0
        top_margins = self._top_layout.contentsMargins()
        reserved = ident_w + top_margins.left() + top_margins.right()
        reserved += self._top_layout.spacing()
        tab_spacing = self._tabs_layout.spacing()
        for index in range(self._tabs_layout.count()):
            item = self._tabs_layout.itemAt(index)
            widget = item.widget() if item is not None else None
            if widget is None or widget is self._tab_scroll:
                continue
            width = max(widget.width(), widget.sizeHint().width())
            reserved += width + tab_spacing
        clip_width = self._narrow_clip_width or 0
        budget = max(80, clip_width - reserved) if clip else 0

        def _tab_width(btn: QToolButton) -> int:
            pad = 28 if mobile else 20
            return max(
                btn.sizeHint().width(),
                btn.fontMetrics().horizontalAdvance(btn.text()) + pad,
            )

        if not clip:
            for tid in self._order:
                tab_button = self._buttons.get(tid)
                if tab_button is None:
                    continue
                if bool(tab_button.property("rib-tab-ctx")) and tab_button.isHidden():
                    continue
                tab_button.setProperty("narrow_clipped", False)
                tab_button.setVisible(True)
                tab_button.setMinimumWidth(_tab_width(tab_button))
                tab_button.setProperty("narrow_pinned_min", True)
            return

        active_id = self._current or (self._order[0] if self._order else None)
        used = 0
        if active_id and active_id in self._buttons:
            active_btn = self._buttons[active_id]
            active_min = min(_tab_width(active_btn), budget)
            active_btn.setProperty("narrow_clipped", False)
            active_btn.setVisible(True)
            active_btn.setMinimumWidth(active_min)
            active_btn.setProperty("narrow_pinned_min", True)
            used = active_min + 4
        for tid in self._order:
            if tid == active_id or tid not in self._buttons:
                continue
            button = self._buttons[tid]
            if button.isHidden() and not bool(button.property("narrow_clipped")):
                continue
            tab_w = _tab_width(button)
            if used + tab_w + 4 <= budget:
                button.setProperty("narrow_clipped", False)
                button.setVisible(True)
                button.setMinimumWidth(tab_w)
                button.setProperty("narrow_pinned_min", True)
                used += tab_w + 4
            else:
                button.setProperty("narrow_clipped", True)
                button.setVisible(False)
                button.setMinimumWidth(0)
                button.setProperty("narrow_pinned_min", False)

    def show_tab(self, tab_id: str, *, user_initiated: bool = True) -> None:
        prev_tab = self._current
        prev_btn = self._buttons.get(prev_tab) if prev_tab is not None else None
        start_rect = prev_btn.geometry() if prev_btn is not None and prev_btn.isVisible() else None
        for tid, button in self._buttons.items():
            button.setProperty("active", tid == tab_id)
            button.setChecked(tid == tab_id)
        for tid, panel in self._panels.items():
            panel.setProperty("active", tid == tab_id)
            panel.setVisible(tid == tab_id)
        self._current = tab_id if tab_id in self._panels else None
        if self._narrow_clip_width is not None:
            self.fit_narrow_tabs(self._narrow_clip_width)
        if tab_id in self._buttons:
            self._tab_scroll.ensureWidgetVisible(self._buttons[tab_id], 12, 0)
        self._paint_tab_faces()
        self._pin_body_height()
        # Only explicit user tab clicks re-expand a collapsed ribbon.
        if user_initiated:
            self.set_collapsed(False)
        new_btn = self._buttons.get(tab_id)
        if (
            prev_tab is not None
            and prev_tab != tab_id
            and start_rect is not None
            and new_btn is not None
            and self.isVisible()
            and self._anim_effects_enabled()
            and QApplication.platformName() != "offscreen"
        ):
            self._animate_tab_indicator(start_rect, new_btn)
        if (
            prev_tab is not None
            and prev_tab != tab_id
            and tab_id in self._panels
            and self.isVisible()
            and self._anim_effects_enabled()
            and QApplication.platformName() != "offscreen"
        ):
            self._animate_tab_content(self._panels[tab_id])
        if self._on_show is not None:
            self._on_show(tab_id)

    def _on_tab_indicator_tick(self, val: object) -> None:
        p = float(val) if isinstance(val, (int, float)) else 1.0
        s = self._tab_indicator_start
        e = self._tab_indicator_end
        cx = round(s.x() + (e.x() - s.x()) * p)
        cy = round(s.y() + (e.y() - s.y()) * p)
        cw = max(4, round(s.width() + (e.width() - s.width()) * p))
        ch = max(2, round(s.height() + (e.height() - s.height()) * p))
        self._tab_indicator.setGeometry(cx, cy, cw, ch)

    def _on_tab_indicator_done(self) -> None:
        self._tab_indicator.hide()
        btn = self._tab_indicator_target
        self._tab_indicator_target = None
        if isinstance(btn, _RibbonTabButton):
            btn.set_suppress_bar(False)

    def _animate_tab_indicator(self, start_rect: QRectF | Any, target_btn: QToolButton) -> None:
        """Slide the single reusable bottom accent underline smoothly between ribbon tabs."""
        was_running = self._tab_indicator_anim.is_running
        mid_geo = (
            self._tab_indicator.geometry()
            if (was_running and self._tab_indicator.isVisible())
            else None
        )
        if was_running:
            self._tab_indicator_anim.stop()
        for btn in self._buttons.values():
            if isinstance(btn, _RibbonTabButton):
                btn.set_suppress_bar(False)
        end_rect = target_btn.geometry()
        if end_rect.width() <= 0 or (mid_geo is None and start_rect == end_rect):
            self._tab_indicator.hide()
            self._tab_indicator_target = None
            return
        tok = tokens_for(self._theme)
        accent_hex = (
            colors_for(self._theme).accent if is_dark_theme(self._theme) else tok.accent_fill
        )
        bar_h = 3
        self._tab_indicator.setStyleSheet(f"background: {accent_hex}; border: none;")
        if isinstance(target_btn, _RibbonTabButton):
            target_btn.set_suppress_bar(True)
        y = max(0, end_rect.bottom() - bar_h + 1)
        if mid_geo is not None and mid_geo.width() > 0:
            self._tab_indicator_start = QRectF(mid_geo)
        else:
            self._tab_indicator_start = QRectF(
                float(start_rect.x() + 4),
                float(y),
                float(max(4, start_rect.width() - 8)),
                float(bar_h),
            )
        self._tab_indicator_end = QRectF(
            float(end_rect.x() + 4),
            float(y),
            float(max(4, end_rect.width() - 8)),
            float(bar_h),
        )
        self._tab_indicator_target = target_btn
        self._tab_indicator.setGeometry(self._tab_indicator_start.toRect())
        self._tab_indicator.raise_()
        self._tab_indicator.show()
        self._tab_indicator_anim.start()

    def _animate_tab_content(self, panel: QWidget) -> None:
        """Keep ribbon tab content crisp at 100% opacity while the tab bar indicator glides."""
        if self._tab_fade_anim is not None:
            self._tab_fade_anim.stop()
            self._tab_fade_anim = None
        prev_panel = getattr(self, "_tab_fade_panel", None)
        if prev_panel is not None:
            prev_panel.setGraphicsEffect(cast(Any, None))
            self._tab_fade_panel = None
        if panel.graphicsEffect() is not None:
            panel.setGraphicsEffect(cast(Any, None))

    def _pin_body_height(self) -> None:
        """Keep a uniform fixed ribbon body height across all desktop and mobile tabs."""
        max_want = max((p.sizeHint().height() for p in self._panels.values()), default=0)
        want = max(84, max_want) if max_want > 0 else 0
        target = want + (2 if self._mobile_body_scroll else 12) if want > 0 else 0
        self._body_target_h = target
        if self._collapse_anim is None and not self._collapsed:
            self._bodies_scroll.setFixedHeight(target)
        self._bodies_scroll.updateGeometry()
        self.updateGeometry()

    def set_mobile_body_scroll(self, enabled: bool) -> None:
        """Use scrollbar-free touch scrolling on mobile without dead vertical overflow."""
        self._bodies_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            if enabled
            else Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self._bodies_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        if enabled == self._mobile_body_scroll:
            return
        self._mobile_body_scroll = enabled
        self._pin_body_height()

    def remove_tab(self, tab_id: str) -> None:
        if tab_id not in self._order:
            return
        self._order.remove(tab_id)
        button = self._buttons.pop(tab_id, None)
        panel = self._panels.pop(tab_id, None)
        if self._current == tab_id:
            self._current = None
        if button is not None:
            self._tab_row.removeWidget(button)
            button.setParent(None)
            button.deleteLater()
        if panel is not None:
            self._body_layout.removeWidget(panel)
            panel.setParent(None)
            panel.deleteLater()

    def move_tab(self, tab_id: str, index: int) -> None:
        """``index`` is the target position in the order with ``tab_id`` already
        removed - the caller resolved it through"""
        if tab_id not in self._order:
            return
        order = [t for t in self._order if t != tab_id]
        at = max(0, min(index, len(order)))
        order.insert(at, tab_id)
        self._order[:] = order
        button = self._buttons.get(tab_id)
        if button is None:  # pragma: no cover - _order and _buttons stay in step
            return
        self._tab_row.removeWidget(button)
        self._tab_row.insertWidget(at, button)

    # collapse

    @property
    def collapsed(self) -> bool:
        """Whether the ribbon is collapsed (the tab strip stays).
        explicit flag set by ``setCollapsed`` - not the body's visibility,
        which the minimal chrome preset hides independently."""
        return self._collapsed

    def set_collapsed(self, collapsed: bool) -> None:
        """Collapse or expand the ribbon body smoothly when animations are enabled."""
        was_collapsed = self._collapsed
        self._collapsed = collapsed
        if self._collapse_anim is not None:
            self._collapse_anim.stop()
            self._collapse_anim = None
        should_anim = (
            was_collapsed != collapsed
            and not self._chrome_minimal
            and self.isVisible()
            and self._anim_effects_enabled()
            and QApplication.platformName() != "offscreen"
            and self._body_target_h > 0
        )
        if should_anim:
            target_h = self._body_target_h if not collapsed else 0
            start_h = (
                self._bodies_scroll.height()
                if self._bodies_scroll.isVisible()
                else (0 if not collapsed else self._body_target_h)
            )
            if self._body_target_h > 0:
                self._bodies.setFixedHeight(self._body_target_h)
            if not collapsed:
                self._bodies_scroll.setFixedHeight(max(0, start_h))
                self._bodies_scroll.setVisible(True)
            anim = QVariantAnimation(self)
            anim.setStartValue(int(start_h))
            anim.setEndValue(int(target_h))
            anim.setDuration(155)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            anim.valueChanged.connect(
                lambda v: self._bodies_scroll.setFixedHeight(max(0, int(v)))
            )

            def _finish_collapse(hide: bool = collapsed) -> None:
                self._collapse_anim = None
                freeze = self.updatesEnabled()
                if freeze:
                    self.setUpdatesEnabled(False)
                try:
                    if hide:
                        self._bodies_scroll.setVisible(False)
                        self._bodies_scroll.setFixedHeight(0)
                    else:
                        self._bodies_scroll.setFixedHeight(self._body_target_h)
                    self._bodies.setMinimumHeight(0)
                    self._bodies.setMaximumHeight(16777215)
                    self.updateGeometry()
                    lay = self.layout()
                    if lay is not None:
                        lay.activate()
                finally:
                    if freeze:
                        self.setUpdatesEnabled(True)
                        self.update()

            anim.finished.connect(_finish_collapse)
            self._collapse_anim = anim
            anim.start()
        else:
            self._bodies.setMinimumHeight(0)
            self._bodies.setMaximumHeight(16777215)
            if not collapsed and self._body_target_h > 0:
                self._bodies_scroll.setFixedHeight(self._body_target_h)
            self._bodies_scroll.setVisible(not collapsed and not self._chrome_minimal)
            self.updateGeometry()
        if self._on_collapse is not None:
            self._on_collapse(collapsed)

    def set_on_collapse(self, callback: Callable[[bool], None] | None) -> None:
        """Hook fired after every ``set_collapsed``."""
        self._on_collapse = callback

    def set_chrome_minimal(self, minimal: bool) -> None:
        self._chrome_minimal = minimal
        self._tabs_bar.setVisible(not minimal)
        self._tab_scroll.setVisible(not minimal)
        self._bodies_scroll.setVisible(not minimal and not self._collapsed)
        self._top_layout.setStretchFactor(self._tabs_bar, 0 if minimal else 1)
        self._top_layout.setStretchFactor(self._ident_row, 1 if minimal else 0)


# ---------------------------------------------------------------------------
# Find bar
# ---------------------------------------------------------------------------

#: Top offset of the find bar inside the shell. The graphics view's top edge
#: is the floor of :meth:`FindBar._anchor_top`, so the pill never rides above
#: the document surface.
FIND_BAR_TOP_PX: Final = 46
FIND_BAR_RIGHT_PX: Final = 24

#: bar is ``height: 24px``. Qt 6 ignores a QSS ``height`` on ``QLineEdit`` and
#: ``QToolButton``, so the same literal is also applied programmatically (the
#: sheet keeps it for the record; the widget's fixed height is what renders).
_CONTROL_HEIGHT_PX: Final = 28

#: at all) and a tag-to-Qt mapping would turn ``button`` into a rule that also
#: hits the ribbon's ``QToolButton``s.
#: are set programmatically on the widgets (24px heights, 26px/40px minimum
#: widths, 13px font, the 6px input padding). The declarations with NO palette
#: equivalent - the ``#dadce0`` hairlines, the 8px/4px border radii - retire
#: with the design: the pill's edge becomes its ``QGraphicsDropShadowEffect``
#: and the controls take their native Qt frames.

_PILL_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_card for theme in THEME_NAMES
}

#: sheet, which paints white; the dark blob overrides with ``#1e1f22``).
_INPUT_FILL: Final[dict[ThemeName, str]] = {theme: colors_for(theme).base for theme in THEME_NAMES}

_BUTTON_TEXT: Final[dict[ThemeName, str]] = {
    theme: colors_for(theme).button_text for theme in THEME_NAMES
}

_COUNTER_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_muted for theme in THEME_NAMES
}

#: ``#2c3340``/``#3d6ba5``/``#7cb0ff`` - the checked option button.
_OPT_ACTIVE_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_subtle for theme in THEME_NAMES
}
_OPT_ACTIVE_EDGE: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).focus_ring for theme in THEME_NAMES
}
_OPT_ACTIVE_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_text for theme in THEME_NAMES
}

#: The open strip tab's face - the app palette's own ``Highlight`` (light
#: ``#cfe3fb`` / dark ``#2a3f5f``), applied where Qt refuses to read it.
#: Measured (``probe_tabs.py``): the strip, every tab face and the ribbon body
#: were ONE flat colour and the checked tab was byte-identical to the idle
#: ones, so nothing read as a tab. ``probe_tab_roles.py`` then painted each
#: role green on the real buttons and found ``QPalette::Button`` is the only
#: role that fills a tab face - in BOTH states - while ``Highlight`` is
#: ignored outright. Naming ``Button`` on the open tab's own palette is the
#: same resolve-mask nudge :func:`pin_text_ink` uses for the label, and it
#: lands a 48/28/4 (Light) and 4/23/51 (Dark) step off the strip.
_TAB_ACTIVE_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_subtle for theme in THEME_NAMES
}

#: fonts are pixel-exact through ``QFont.setPixelSize`` (the format bar does
#: the same).
_FIND_FONT_PX: Final = 13

_OPT_MIN_WIDTH_PX: Final = 26

_INPUT_MARGIN_PX: Final = 6


def _find_bar_palette(theme: ThemeName) -> QPalette:
    """The pill's own palette - the find-bar sheet in role form.

    ``Window`` paints the frame (``setAutoFillBackground``), ``Base`` the two
    line edits (``QLineEdit`` reads Base/Text), ``ButtonText`` the tool button
    ink; the counter swaps in its own ``WindowText`` (see :meth:`FindBar.__init__`).
    """
    return palette_with(
        theme,
        {
            QPalette.ColorRole.Window: _PILL_FILL[theme],
            QPalette.ColorRole.Base: _INPUT_FILL[theme],
            QPalette.ColorRole.AlternateBase: _INPUT_FILL[theme],
            QPalette.ColorRole.Button: _PILL_FILL[theme],
            QPalette.ColorRole.ButtonText: _BUTTON_TEXT[theme],
        },
    )


def _opt_palette(theme: ThemeName, *, active: bool) -> QPalette:
    """One bar button: rest ink, or the checked ``paint()`` accent.
    ``active`` mirrors the ``aria-pressed`` state; the checked colours land on
    ``Highlight``/``HighlightedText`` (Qt's checked-state roles) as well as on
    the face roles, and the border colour rides ``Light``/``Mid``/
    ``Dark`` so the native frame can pick it up."""
    ground = _OPT_ACTIVE_FILL[theme] if active else _PILL_FILL[theme]
    edge = _OPT_ACTIVE_EDGE[theme] if active else _PILL_FILL[theme]
    text = _OPT_ACTIVE_TEXT[theme] if active else _BUTTON_TEXT[theme]
    roles: dict[QPalette.ColorRole, str] = {
        QPalette.ColorRole.Window: ground,
        QPalette.ColorRole.Button: ground,
        QPalette.ColorRole.WindowText: text,
        QPalette.ColorRole.ButtonText: text,
        QPalette.ColorRole.Light: edge,
        QPalette.ColorRole.Mid: edge,
        QPalette.ColorRole.Dark: edge,
    }
    if active:
        roles[QPalette.ColorRole.Highlight] = ground
        roles[QPalette.ColorRole.HighlightedText] = text
    return palette_with(theme, roles)


class _FindSurfaceEl:
    """``SurfaceEl`` adapter: the find bar as a managed overlay."""

    def __init__(self, bar: FindBar) -> None:
        self._bar = bar
        self._z = 0

    def set_z_index(self, z_index: int) -> None:
        self._z = z_index
        if shiboken6.isValid(self._bar):
            self._bar.raise_()

    @property
    def z_index(self) -> int:
        """Last z-index the surface manager assigned (for assertions)."""
        return self._z

    def is_connected(self) -> bool:
        """False once the bar was torn down."""
        return shiboken6.isValid(self._bar) and not getattr(self._bar, "is_destroyed", False)


def announce_politely(obj: QObject, message: str) -> QAccessibleAnnouncementEvent | None:
    """Announce a message to screen readers with polite politeness.
    The find bar's match counter is the shell's one live region: a change to
    its text is SPEAKABLE state, not a repaint. Qt has no live-region concept,
    so the equivalent is an announcement accessibility event with *polite*
    politeness (queued after whatever the screen reader is saying). Empty
    messages are dropped - a cleared live region says nothing - and ``None``
    is returned so a caller/test can see that nothing was dispatched."""
    if not message:
        return None
    event = QAccessibleAnnouncementEvent(obj, message)
    event.setPoliteness(QAccessible.AnnouncementPoliteness.Polite)
    QAccessible.updateAccessibility(event)
    return event


class _ClickableStatusLabel(QLabel):
    """Status-bar QLabel that runs a callback when clicked."""

    def __init__(
        self,
        text: str,
        parent: QWidget | None = None,
        *,
        on_click: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(text, parent)
        self._on_click = on_click
        if on_click is not None:
            self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton and self._on_click is not None:
            self._on_click()
            event.accept()
            return
        super().mousePressEvent(event)


class FindBar(QFrame):
    """A match counter, ``Aa``/``W`` toggles, ‹/› navigation,
    Replace + All, close, Enter/Shift+Enter, and overlay-surface registration.
    The engine behind ``editor.search`` talks to a :class:`SearchBackend`."""

    def __init__(
        self,
        backend: SearchBackend,
        *,
        readonly: bool,
        on_close: Callable[[], None],
        on_query: Callable[[str], None] | None = None,
        parent: QWidget | None = None,
        anchor: QWidget | None = None,
        theme: ThemeName = "light",
    ) -> None:
        super().__init__(parent)
        self._theme = theme
        # The panel carries the find-bar object name; widget code reads it.
        self.setObjectName("sw-find-bar")
        # - the pill paints from its OWN palette instead of the inactive
        # find-bar sheet: autoFillBackground fills the frame from
        # QPalette.Window (the ``#fff``/``#26282c`` pill), the drop shadow
        # below draws its edge, and the 13px control font rides inheritance.
        self.setAutoFillBackground(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setPalette(_find_bar_palette(theme))
        pill_font = self.font()
        pill_font.setPixelSize(_FIND_FONT_PX)  # 13 px face
        self.setFont(pill_font)
        # A soft drop shadow separates the floating card from the page.
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(8)
        shadow.setOffset(0, 2)
        shadow.setColor(QColor(0, 0, 0, 46))
        self.setGraphicsEffect(shadow)
        self._backend = backend
        self._readonly = readonly
        self._on_close = on_close
        self._on_query = on_query if on_query is not None else (lambda _q: None)
        self._match_case = False
        self._whole_word = False
        self._regex = False
        self._open = False
        self.is_destroyed = False
        self._plain_buttons: list[QToolButton] = []
        self._icon_buttons: list[tuple[QToolButton, str]] = []
        self._surface: SurfaceHandle | None = None
        self.el = _FindSurfaceEl(self)
        # The widget the bar's top edge is pinned below (the shell's
        self._anchor = anchor

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 8)
        outer.setSpacing(6)

        layout = QHBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        outer.addLayout(layout)

        self.find_input = QLineEdit(self)
        self.find_input.setPlaceholderText("Find in document")
        self.find_input.setAccessibleName("Find")
        self.find_input.setMinimumWidth(110)
        self.find_input.setMaximumWidth(210)
        self.find_input.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.find_input.setFixedHeight(_CONTROL_HEIGHT_PX)
        self.find_input.setTextMargins(_INPUT_MARGIN_PX, 0, _INPUT_MARGIN_PX, 0)
        layout.addWidget(self.find_input, 1)
        self.find_input.installEventFilter(self)

        self.match_case_btn = self._opt_button(layout, "Aa", "Match case", lambda: self._match_case)
        self.whole_word_btn = self._opt_button(
            layout, "W", "Match whole word only", lambda: self._whole_word
        )
        self.regex_btn = self._opt_button(
            layout, ".*", "Use regular expressions", lambda: self._regex
        )

        self.counter = QLabel("", self)
        self.counter.setAccessibleName("Match count")
        self.counter.setObjectName("sw-find-counter")
        self.counter.setPalette(
            palette_with(theme, {QPalette.ColorRole.WindowText: _COUNTER_TEXT[theme]})
        )
        self.counter.setMinimumWidth(40)
        self.counter.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.counter.setFixedHeight(_CONTROL_HEIGHT_PX)
        layout.addWidget(self.counter)

        layout.addWidget(
            self._icon_button(
                "chevronUp",
                "Previous (Shift+Enter)",
                lambda: self.show_result(self._backend.search_nav(-1)),
            )
        )
        layout.addWidget(
            self._icon_button(
                "chevronDown",
                "Next (Enter)",
                lambda: self.show_result(self._backend.search_nav(1)),
            )
        )

        self.replace_input: QLineEdit | None = None
        self._replace_row: QWidget | None = None
        self._replace_toggle: QToolButton | None = None
        if not readonly:
            self._replace_toggle = self._icon_button(
                "replace", "Toggle replace row", self._toggle_replace_row
            )
            self._replace_toggle.setCheckable(True)
            self._replace_toggle.setChecked(True)
            layout.addWidget(self._replace_toggle)

            rep_row = QWidget(self)
            rep_row.setObjectName("sw-find-replace-row")
            rep_lay = QHBoxLayout(rep_row)
            rep_lay.setContentsMargins(0, 0, 0, 0)
            rep_lay.setSpacing(4)

            self.replace_input = QLineEdit(rep_row)
            self.replace_input.setPlaceholderText("Replace with")
            self.replace_input.setAccessibleName("Replace")
            self.replace_input.setMinimumWidth(110)
            self.replace_input.setMaximumWidth(210)
            self.replace_input.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
            )
            self.replace_input.setFixedHeight(_CONTROL_HEIGHT_PX)
            self.replace_input.setTextMargins(_INPUT_MARGIN_PX, 0, _INPUT_MARGIN_PX, 0)
            self.replace_input.installEventFilter(self)
            rep_lay.addWidget(self.replace_input, 1)
            rep_lay.addWidget(
                self._button(
                    rep_lay,
                    "Replace",
                    "Replace current",
                    lambda: self.show_result(
                        self._backend.search_replace_current(self.replace_text)
                    ),
                )
            )
            rep_lay.addWidget(self._button(rep_lay, "All", "Replace all", self._replace_all))
            rep_lay.addStretch(1)
            outer.addWidget(rep_row)
            self._replace_row = rep_row
        layout.addWidget(
            self._icon_button("close", "Close (Esc)", self._surface_close)
        )
        self._apply_child_styles(theme)

        self.find_input.textChanged.connect(lambda _text: self.re_search())
        # The bar is pinned to the shell window, so it re-fits whenever that
        # window is resized.
        if parent is not None:
            parent.installEventFilter(self)
        # And whenever the anchor moves: the ribbon collapsing to the minimal
        # chrome slides the whole graphics view up.
        if anchor is not None and anchor is not parent:
            anchor.installEventFilter(self)
        self._reposition()
        self.hide()

    # --- construction helpers ------------------------------------------------

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        del event
        tok = tokens_for(self._theme)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setBrush(QColor(_PILL_FILL[self._theme]))
        painter.setPen(QPen(QColor(tok.border_strong), 1.0))
        painter.drawRoundedRect(rect, 8.0, 8.0)
        painter.end()

    def _icon_button(
        self, icon_key: str, title: str, on_click: Callable[[], None]
    ) -> QToolButton:
        from solidwriting.ui.icons import ICONS as _FB_ICONS
        from solidwriting.ui.ribbon_widgets import _svg_pixmap

        button = QToolButton(self)
        button.setToolTip(title)
        button.setAccessibleName(title)
        button.setFixedSize(_CONTROL_HEIGHT_PX, _CONTROL_HEIGHT_PX)
        button.setAutoRaise(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setPalette(_opt_palette(self._theme, active=False))
        pix = _svg_pixmap(_FB_ICONS[icon_key], 14, ink=_BUTTON_TEXT[self._theme])
        if pix is not None:
            button.setIcon(QIcon(pix))
            button.setIconSize(QSize(14, 14))
        self._plain_buttons.append(button)
        self._icon_buttons.append((button, icon_key))
        button.clicked.connect(lambda _checked=False: on_click())
        return button

    def _apply_child_styles(self, theme: ThemeName) -> None:
        tok = tokens_for(theme)
        inp_qss = (
            f"QLineEdit {{ background: {_INPUT_FILL[theme]}; color: {tok.ink_primary}; "
            f"border: 1px solid {tok.border_strong}; border-radius: 5px; padding: 0 4px; "
            f"selection-background-color: {tok.selection_fill}; "
            f"selection-color: {tok.selection_ink}; }}"
            f"QLineEdit:focus {{ border: 1.5px solid {tok.focus_ring}; }}"
        )
        self.find_input.setStyleSheet(inp_qss)
        if self.replace_input is not None:
            self.replace_input.setStyleSheet(inp_qss)
        btn_qss = (
            "QToolButton { background: transparent; border: 1px solid transparent; "
            "border-radius: 5px; padding: 0 4px; }"
            f"QToolButton:hover {{ background: {tok.surface_hover}; "
            f"border-color: {tok.border_subtle}; }}"
            f"QToolButton:checked {{ background: {_OPT_ACTIVE_FILL[theme]}; "
            f"border-color: {_OPT_ACTIVE_EDGE[theme]}; color: {_OPT_ACTIVE_TEXT[theme]}; }}"
        )
        for btn in self._plain_buttons:
            btn.setStyleSheet(btn_qss)
        for btn in (self.match_case_btn, self.whole_word_btn, self.regex_btn):
            btn.setStyleSheet(btn_qss)
        text_btn_qss = (
            f"QToolButton {{ background: {tok.surface_subtle}; color: {tok.ink_primary}; "
            f"border: 1px solid {tok.border_strong}; border-radius: 5px; padding: 0 8px; "
            "font-weight: 500; }"
            f"QToolButton:hover {{ background: {tok.surface_hover}; }}"
        )
        for btn in self._plain_buttons:
            if btn.text() in ("Replace", "All"):
                btn.setStyleSheet(text_btn_qss)

    def _button(
        self, layout: QHBoxLayout, label: str, title: str, on_click: Callable[[], None]
    ) -> QToolButton:
        button = QToolButton(self)
        button.setText(label)
        button.setToolTip(title)
        button.setAccessibleName(title)
        button.setFixedHeight(_CONTROL_HEIGHT_PX)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAutoRaise(True)
        button.setAutoFillBackground(True)
        button.setPalette(_opt_palette(self._theme, active=False))
        self._plain_buttons.append(button)
        button.clicked.connect(lambda _checked=False: on_click())
        return button

    def _opt_button(
        self, layout: QHBoxLayout, label: str, title: str, get: Callable[[], bool]
    ) -> QToolButton:
        button = QToolButton(self)
        button.setText(label)
        button.setToolTip(title)
        button.setAccessibleName(title)
        button.setCheckable(True)
        button.setChecked(get())
        # The toggle publishes ``aria-pressed``; DemiBold carries the design.
        button.setObjectName("sw-find-opt")
        font = button.font()
        font.setWeight(QFont.Weight.DemiBold)  # the design's ``font-weight: 600``
        button.setFont(font)
        button.setMinimumWidth(_OPT_MIN_WIDTH_PX)  # 26 px minimum
        button.setFixedHeight(_CONTROL_HEIGHT_PX)
        button.setAutoRaise(True)
        button.setAutoFillBackground(True)
        self._paint_opt(button)
        button.clicked.connect(lambda _checked=False: self._toggle_opt(title))
        layout.addWidget(button)
        return button

    def _paint_opt(self, button: QToolButton) -> None:
        button.setProperty("aria-pressed", "true" if button.isChecked() else "false")
        button.setPalette(_opt_palette(self._theme, active=button.isChecked()))
        button.update()

    def apply_theme(self, theme: ThemeName) -> None:
        """Re-paint the pill for a live theme switch.

        Widgets that set a palette of their own (the counter, the buttons)
        stop inheriting, so each one is re-painted here; the outer frame uses
        its own palette and paintEvent border."""
        from solidwriting.ui.icons import ICONS as _FB_ICONS
        from solidwriting.ui.ribbon_widgets import _svg_pixmap

        self._theme = theme
        self.setPalette(_find_bar_palette(theme))
        self.counter.setPalette(
            palette_with(theme, {QPalette.ColorRole.WindowText: _COUNTER_TEXT[theme]})
        )
        self._paint_opt(self.match_case_btn)
        self._paint_opt(self.whole_word_btn)
        self._paint_opt(self.regex_btn)
        for button in self._plain_buttons:
            button.setPalette(_opt_palette(theme, active=False))
        for button, icon_key in self._icon_buttons:
            pix = _svg_pixmap(_FB_ICONS[icon_key], 14, ink=_BUTTON_TEXT[theme])
            if pix is not None:
                button.setIcon(QIcon(pix))
        self._apply_child_styles(theme)
        self.update()

    def _toggle_opt(self, title: str) -> None:
        if title == "Match case":
            self._match_case = not self._match_case
            self.match_case_btn.setChecked(self._match_case)
            self._paint_opt(self.match_case_btn)
        elif title == "Use regular expressions":
            self._regex = not self._regex
            self.regex_btn.setChecked(self._regex)
            self._paint_opt(self.regex_btn)
        else:
            self._whole_word = not self._whole_word
            self.whole_word_btn.setChecked(self._whole_word)
            self._paint_opt(self.whole_word_btn)
        self.re_search()
        # - the option button gives the keystrokes back to the query.
        self.find_input.setFocus()

    # --- state ---------------------------------------------------------------

    @property
    def is_open(self) -> bool:
        return self._open

    @property
    def match_case(self) -> bool:
        """The ``Aa`` toggle."""
        return self._match_case

    @property
    def whole_word(self) -> bool:
        """The ``W`` toggle."""
        return self._whole_word

    @property
    def regex(self) -> bool:
        """The ``.*`` toggle (editor extension - OOXML's "Use wildcards")."""
        return self._regex

    @property
    def query(self) -> str:
        """The find input's text."""
        return self.find_input.text()

    @property
    def replace_text(self) -> str:
        """The replace input's text ("" when readonly, where it has no field)."""
        return "" if self.replace_input is None else self.replace_input.text()

    # behaviour

    def show_result(self, result: SearchResult) -> None:
        if result.total > 0:
            text = f"{result.index}/{result.total}"
        elif self.query:
            text = "No matches"
        else:
            text = ""
        self._set_counter(text)

    def _set_counter(self, text: str) -> None:
        """Swap the counter text and announce a real change."""
        previous = self.counter.text()
        self.counter.setText(text)
        if text != previous:
            announce_politely(self.counter, text)

    def re_search(self) -> None:
        self._on_query(self.query)  # Refresh results for the current query.
        if self.query:
            self.show_result(
                self._backend.search(
                    self.query,
                    match_case=self._match_case,
                    whole_word=self._whole_word,
                    regex=self._regex,
                )
            )
        else:
            self.show_result(SearchResult(index=0, total=0))

    def _replace_all(self) -> None:
        replaced = self._backend.search_replace_all(self.replace_text)
        self.re_search()
        # - the counter gains a " (n replaced)" suffix.
        self._set_counter(f"{self.counter.text()} ({replaced} replaced)")

    def _navigate(self, shift: bool) -> None:
        self.show_result(self._backend.search_nav(-1 if shift else 1))
        self.find_input.setFocus()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if not self._filter_key(event):
            event.accept()  # consume the event so the editor never sees it

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt name
        """Route Enter/Escape on the two inputs and keep the bar pinned.

        A ``QLineEdit`` consumes its own keystrokes, so the filter is the
        stand-in for a bar-level key listener. Qt also delivers a
        ``ShortcutOverride`` ahead of every ``KeyPress`` it synthesizes, so
        only the ``KeyPress`` runs the action - the override merely claims the
        key (otherwise one Enter would navigate twice). The bar is a child
        widget, not a fixed-position layer, so it has to follow the anchor on
        resize and move; the top edge also follows the graphics view, so a
        chrome change that slides the view (ribbon -> minimal) drags the bar
        along.
        """
        if obj is self._anchor:
            if event.type() in (QEvent.Type.Resize, QEvent.Type.Move):
                self._reposition()
            return False
        if obj is self.parent() and event.type() == QEvent.Type.Resize:
            self._reposition()
            return False
        if obj in (self.find_input, self.replace_input) and event.type() in (
            QEvent.Type.KeyPress,
            QEvent.Type.ShortcutOverride,
        ):
            key_event = cast(QKeyEvent, event)
            if event.type() == QEvent.Type.ShortcutOverride:
                return key_event.key() in (
                    Qt.Key.Key_Return,
                    Qt.Key.Key_Enter,
                    Qt.Key.Key_Escape,
                )
            return self._filter_key(key_event)
        return False

    def _filter_key(self, event: QKeyEvent) -> bool:
        """Handle one find-bar keystroke; True when it was consumed."""
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._navigate(bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            event.accept()
            return True
        if event.key() == Qt.Key.Key_Escape and handle_escape():
            event.accept()
            return True
        return False

    def _anchor_top(self, host: QWidget) -> int:
        """The bar's top edge: never above the graphics view's top.

        The bar sits a fixed distance below the ribbon, measured inside the
        shell window. The anchor's top edge (mapped into the shell window)
        becomes the floor, so the bar never rides above the document surface.
        """
        anchor = self._anchor
        if anchor is None or not shiboken6.isValid(anchor):
            return FIND_BAR_TOP_PX
        return max(FIND_BAR_TOP_PX, anchor.mapTo(host, QPoint(0, 0)).y())

    def _toggle_replace_row(self) -> None:
        if self._replace_row is None:
            return
        vis = not self._replace_row.isVisible()
        self._replace_row.setVisible(vis)
        if self._replace_toggle is not None:
            self._replace_toggle.setChecked(vis)
        self._reposition()

    def _reposition(self) -> None:
        host = self.parentWidget()
        if host is None:
            return
        anchor = self._anchor
        right_edge = host.width()
        left_floor = FIND_BAR_RIGHT_PX
        if anchor is not None and shiboken6.isValid(anchor) and anchor.isVisible():
            anchor_tl = anchor.mapTo(host, QPoint(0, 0))
            left_floor = max(FIND_BAR_RIGHT_PX, anchor_tl.x() + FIND_BAR_RIGHT_PX)
            right_edge = min(host.width(), anchor_tl.x() + anchor.width())
        max_w = max(260, right_edge - left_floor - FIND_BAR_RIGHT_PX)
        self.setMaximumWidth(max_w)
        layout = self.layout()
        if layout is not None:
            layout.activate()
        self.adjustSize()
        self.move(
            max(left_floor, right_edge - self.width() - FIND_BAR_RIGHT_PX),
            self._anchor_top(host),
        )
        self.raise_()

    def open(self) -> None:
        was_open = self._open
        self._open = True
        self.show()
        self._reposition()  # a fresh open re-pins to the corner
        self.find_input.selectAll()
        self.find_input.setFocus()
        self.re_search()
        if not was_open:
            self._surface = open_surface(
                ManagedSurface(el=self.el, close=self._surface_close, kind="overlay")
            )

    def _surface_close(self) -> None:
        """``ManagedSurface.close`` (typed ``Callable[[], None]``)."""
        self.close()

    def close(self) -> bool:
        self._open = False
        self.hide()
        self._backend.search_clear()
        self._on_query("")  # Clear backend state and notify an empty query.
        if self._surface is not None:
            self._surface.release()
            self._surface = None
        self._on_close()
        return True

    def teardown(self) -> None:
        self.close()
        # Qt side of filter removal: the shell window's
        # resize filter must not outlive the bar (destroy() runs this first).
        # The anchor's filter is dropped with it for the same reason.
        host = self.parentWidget()
        if host is not None:
            host.removeEventFilter(self)
        anchor = self._anchor
        if anchor is not None and shiboken6.isValid(anchor):
            anchor.removeEventFilter(self)
        self.is_destroyed = True


# ---------------------------------------------------------------------------
# The app
# ---------------------------------------------------------------------------


class _ViewContainer:

    def __init__(self, app: EditorApp) -> None:
        self._app = app
        self._cursor = "text"
        self._title = ""
        # Hover href seam: get_title/set_title carry the controller's
        # link-hover value ONLY - the document title lives in _title and
        # windowTitle, never overwritten by hovering a link.
        self._hover_href = ""

    def viewport_rect(self) -> ViewportRect:
        view = self._app.view
        return ViewportRect(top=0.0, bottom=float(view.viewport().height()))

    def scroll_by(self, dy: float) -> None:
        self._app.view.scroll_by(0.0, dy)

    def set_cursor(self, cursor: str) -> None:
        self._cursor = cursor
        shapes = {
            "pointer": Qt.CursorShape.PointingHandCursor,
            # glyph); there is no plain CopyCursor in the enum.
            "copy": Qt.CursorShape.DragCopyCursor,
            # Table grip hover (controller col-resize/row-resize): without
            # these the default below fell back to the I-beam and wiped the
            # SizeHor/SizeVer the guide callback had just armed.
            "col-resize": Qt.CursorShape.SizeHorCursor,
            "row-resize": Qt.CursorShape.SizeVerCursor,
            # Table move handle hover: OOXML's four-way arrow over the
            # corner icon - same wipe, so the name needs its own shape.
            "move": Qt.CursorShape.SizeAllCursor,
            # Bottom-corner diagonal resize: Qt spells the two diagonals
            # SizeBDiag ("\", the bottom-right corner) and SizeFDiag ("/",
            "nwse-resize": Qt.CursorShape.SizeBDiagCursor,
            "nesw-resize": Qt.CursorShape.SizeFDiagCursor,
        }
        self._app.view.viewport().setCursor(
            shapes.get(cursor, Qt.CursorShape.IBeamCursor)
        )

    def get_title(self) -> str:
        """Controller hover seam: the last href, NOT the document title."""
        return self._hover_href

    def set_title(self, title: str) -> None:
        """Controller hover seam: park the href and show the hover card.

        The URL never reaches the window title or the viewport tooltip; it only
        feeds :class:`solidwriting.ui.link_hover_card` through the app seam,
        so the title stays the document's own.
        """
        self._hover_href = title
        self._app._set_link_hover(title or None)

    def clear_hover(self) -> None:
        """Leave/click/wheel: drop the hover seam so a re-hover re-arms."""
        if self._hover_href:
            self._hover_href = ""
            self._app._set_link_hover(None)

    def set_doc_title(self, title: str) -> None:
        """Document title: _title + OS window title."""
        self._title = title
        self._app.window.setWindowTitle(f"{title} - SolidWriting" if title else "SolidWriting")

    def get_doc_title(self) -> str:
        return self._title

    def is_painter_armed(self) -> bool:
        return self._app.painter_armed


#: PROGRESSIVE LAYOUT - how many leading blocks the first (window-shaping)
#: layout pass lays out when ``mount_editor(..., complete_layout=False)``.
#: A pass over this prefix costs ~0.17s (measured, schema sample: 12 pages) against the
#: ~6s a cold full pass needs, so the shell can be SHOWN immediately and the
#: rest laid out on an idle timer. Small documents (``len(doc.blocks) <= K``)
#: are never truncated - they take the byte-identical synchronous path.
PROGRESSIVE_LAYOUT_BLOCKS = 400

#: Above this block count the whole-tree geometry index costs seconds to
#: build (976ms at 100k blocks, ~16s extrapolated at 1.7M / 64k pages) and
#: is itself hundreds of MB. Body caret queries resolve against the block's
#: own page instead, so warming the full index only buys latency for small
#: documents.
GEOMETRY_WARM_MAX_BLOCKS = 100_000

#: How long after mount the progressive completion pass is postponed, so the
#: prefix tree gets at least a few real paint frames before the remaining blocks
#: are laid out. Measured cost: pure added latency, ~150ms on an ~11s open. Kept
#: short (one-two frames) so an instant-open doc never waits on dead time.
PROGRESSIVE_FIRST_PAINT_DELAY_MS = 16

#: Outline rebuild debounce: the keystroke pane runner would re-walk every
#: block through ``collect_entries`` (~18k checks = ~23ms on the 707-page
#: schema sample) on each keystroke. Rate-limited to one walk per window (first
#: keystroke arms the timer, later ones re-use it) so a typing burst pays
#: one rebuild per window instead of one per key. The sync ``refresh_outline``
#: API is unchanged.
OUTLINE_REFRESH_DEBOUNCE_MS = 250
#: Keystroke-path word-count quiet period: the status bar's full-document
#: walk waits this long after the last key (trailing timer) so it never
#: lands between a keystroke and its frame.
WC_QUIET_MS = 200

#: A cold open of a huge document would run the full word/character walk in
#: one status refresh: 2.9s at 904k paragraphs. Above this block count the cold
#: count is streamed over event-loop ticks instead; small documents and edit
#: read-backs keep the synchronous path. Blocks are a cheap lower bound that
#: avoids materializing the paragraph index before the first tick.
WC_SCAN_MIN_BLOCKS = 2_000
#: Paragraphs counted per tick. At ~3µs/paragraph (text extraction + regex) a
#: chunk costs ~6ms, small enough to paint between chunks.
WC_SCAN_CHUNK = 2_000
#: Gap between count chunks. A zero-delay chain runs every chunk before Qt
#: paints, which turns the whole 904k-paragraph scan into one long freeze.
WC_SCAN_TICK_MS = 5

#: Whole-document copy at 904k paragraphs costs ~3.8s of pure serialization
#: (paragraph index + fragment + HTML + 78M chars of plain text). Above this
#: block count :meth:`EditorApp.copy` builds the flavors on a daemon thread so
#: the window keeps painting and typing; small documents stay synchronous so
#: the clipboard is populated before ``copy()`` returns (tests and the ribbon
#: read it back immediately).
COPY_ASYNC_MIN_BLOCKS = 20_000
#: How often the UI thread checks whether the background copy finished. Cheap
#: (an Event.is_set()) and short enough that the clipboard lands imperceptibly
#: after the serialization.
COPY_POLL_MS = 15

#: Post-edit cache re-persist debounce (trailing): an edit changes the
#: fingerprint, and NOTHING else in the session would ever rewrite the page
#: store / engine caches for it (the synchronous relayout this timer hangs
#: off never reaches _finish_progressive_refreshes, the only other writer).
#: The last key of a burst therefore arms one pair of daemon writes instead
#: of one pair per key, and destroy() flushes a pending timer so closing
#: within the window still leaves the edited document warm for the next open.
CACHE_PERSIST_DEBOUNCE_MS = 2000
#: Above this block count the page store / engine cache are NOT rewritten.
#: Their writers pickle the whole model on daemon threads; measured at 100k
#: blocks the page-store write held the GIL for 11.9s and blocked the event
#: loop while the reader was typing. The caches are an opening
#: optimisation only, so a large document simply opens cold instead of paying
#: that stall on every post-edit persist.
CACHE_PERSIST_MAX_BLOCKS = 20_000

#: Above this block count a DOCX save streams to a temp file on a daemon
#: worker instead of building the whole `word/document.xml` string and the
#: zip in memory on the UI thread. Measured on the 18,615-block schema sample
#: document: 15.9s in memory, with a 423MB XML string at the user's 64k-page
#: scale. Small documents keep the synchronous path so Ctrl+S still reports
#: the written bytes before the shortcut returns.
ASYNC_SAVE_MIN_BLOCKS = 10_000

#: First-observed ``context.font`` per measure-context type (see
#: :meth:`EditorApp._page_cache_environment`). ``font`` is the context's
#: MUTABLE current-font property - the layout writes the font of the block it
#: is measuring into it - so reading it live would bake "the last font the
#: previous layout happened to touch" into the fingerprint and make every
#: remount inside the same process MISS. Sampling it once per context type
#: keeps the initial sample stable across mounts in this process while a
#: context-type change still produces a different environment.
_MEASURE_FACES_SAMPLE: dict[str, str] = {}
_BUNDLED_FONT_MANIFEST: tuple[Path, tuple[tuple[str, str], ...]] | None = None


def _font_source_fingerprint(source: str, fonts_directory: Path) -> str | None:
    """Hash a custom face only when its local bytes can be read safely.

    Remote URLs and missing paths are deliberately unresolved: a URL string or
    registry generation cannot prove which bytes were used on another run.
    """
    try:
        candidate = Path(source)
        if candidate.is_file():
            path = candidate
        else:
            parsed = urlsplit(source)
            if parsed.scheme.lower() == "file":
                path_text = url2pathname(unquote(parsed.path))
                if parsed.netloc:
                    path_text = f"//{parsed.netloc}{path_text}"
                path = Path(path_text)
            elif not parsed.scheme and not candidate.is_absolute():
                bundled_candidate = fonts_directory / candidate
                if bundled_candidate.is_file():
                    path = bundled_candidate
                else:
                    return None
            else:
                return None
        if not path.is_file():
            return None
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except (OSError, ValueError):
        return None


def _bundled_font_manifest(fonts_directory: Path) -> tuple[tuple[str, str], ...]:
    """Return the process-cached digest of immutable bundled font assets.

    A new process reads and hashes every packaged face once. Custom or
    overwritten resolver faces are tracked separately from this manifest.
    """
    global _BUNDLED_FONT_MANIFEST
    root = fonts_directory.resolve()
    cached = _BUNDLED_FONT_MANIFEST
    if cached is not None and cached[0] == root:
        return cached[1]
    manifest = tuple(
        (path.name, hashlib.sha256(path.read_bytes()).hexdigest())
        for path in sorted(
            path for path in root.iterdir()
            if path.is_file() and path.suffix.lower() in {".ttf", ".otf", ".ttc"}
        )
    )
    _BUNDLED_FONT_MANIFEST = (root, manifest)
    return manifest


#: Wall-clock slice for one tick of the resumable completion pass: each tick
#: runs the engine until this budget expires, then returns to the Qt event loop
#: so the UI repaints. Small enough to feel live, large enough that the timer
#: overhead is negligible against a multi-second full layout.
PROGRESSIVE_SLICE_SECONDS = 0.02
#: Throttle for painting the engine's PARTIAL tree during an interleave pass
#: (virtual pagination). set_tree's dims_changed path rebuilds placeholders and
#: refreshes every page (O(pages)), so it must not run on every slice tick -
#: ~150ms keeps the page areas visibly growing without flooding the paint layer.
PROGRESSIVE_PARTIAL_SECONDS = 0.15
#: Quiet time before a cancelled-but-stale pass is restarted. A keystroke that
#: lands while a pass is running makes that pass produce trees nobody may
#: install (every partial is gated on the doc identity), so it is cancelled at
#: the next tick and the restart is debounced by this much: a burst pushes the
#: start back with every key and pays ONE pass on the final document instead of
#: a dead pass (~1.3s at 64k pages) plus a live one.
PROGRESSIVE_QUIET_MS = 90
#: Minimum measured blocks before the scroll EXTENT estimate is trusted. The
#: estimate extrapolates ``pages * total / measured``; on the very first ticks
#: a single measured block would report pages==measured and blow the extent up
#: to the whole block count (a multi-million-px scene). A few dozen blocks give
#: a sane density; below that the extent simply stays unset (scene = the
#: materialized prefix) for the fraction of a second it takes to get there.
PROGRESSIVE_EXTENT_MIN_BLOCKS = 64
#: Yield to interaction: while the user has typed or moved the mouse within
#: this window, a progressive tick re-arms with PROGRESSIVE_YIELD_DELAY_MS
#: instead of immediately, so keystrokes and paint get the event loop during a
#: cold open. Full speed resumes as soon as the input goes quiet.
PROGRESSIVE_YIELD_INPUT_MS = 0.15
PROGRESSIVE_YIELD_DELAY_MS = 0.05
#: a chain of zero-delay ticks can monopolize the event loop. Qt
#: keeps firing ``singleShot(0)`` callbacks before repainting, so a 64k-page
#: in-place pass ran 165 slices back to back - measured as a 2.2s
#: ``processEvents`` block, exactly the window in which a second keystroke
#: waits. After this much continuous stepping, re-arm with a small NON-zero
#: delay: the event loop returns, input and paint run, and the pass continues
#: a few milliseconds later. The budget keeps throughput high while bounding
#: how long the UI can be starved.
PROGRESSIVE_CHAIN_BUDGET_SECONDS = 0.03
PROGRESSIVE_CHAIN_YIELD_SECONDS = 0.005
#: Liveness watchdog: a live pass with no scheduled tick and no running tick is
#: a stopped chain. The watchdog re-arms it instead of leaving the footer stuck
#: on "measuring" forever (the 152k-page report). The interval is deliberately
#: short: a healthy chain always has either a tick in flight or a timer armed.
PROGRESSIVE_WATCHDOG_INTERVAL_MS = 500
PROGRESSIVE_WATCHDOG_STALL_SECONDS = 1.5
#: A tick that raises is logged and retried with a short exponential backoff.
#: The cap prevents a deterministic layout bug from spinning forever; after it
#: the footer says the layout is paused instead of pretending to measure.
PROGRESSIVE_MAX_RECOVERY_ATTEMPTS = 4
PROGRESSIVE_RECOVERY_BACKOFF_MS = 250
#: A bulk edit (one paste batch) must not coalesce behind the old snapshot.
#: Typing bursts are many single-op edits and keep the cheap coalesced path;
#: a paste is one batch with hundreds or thousands of ops and must cancel and
#: restart immediately so the footer/tree describe the document on screen.
PROGRESSIVE_BULK_RESTART_OPS = 64
#: Quiet window before a cold-pass edit restarts the sliced completion pass.
#: Each keystroke during a cold open re-lays the edited prefix out
#: synchronously (so the letter appears), but restarting the whole pass on
#: every key reset the frontier and the page counter from zero each time -
#: measured as "the whole document re-renders on every keystroke, with the
#: view pinned to the collapsing prefix" on the 707-page schema document.
#: One restart after the typing goes quiet keeps the counter honest and lets
#: a pending far-jump intent land as the frontier regrows.
PROGRESSIVE_COLD_RESTART_MS = 300
#: How many leading pages a WARM (cache-hit) mount rebuilds from the page
#: store up front. The rest of the tree is placeholder pages carrying the
#: store's exact geometry; scrolling materializes them on demand (~1ms per
#: page, see _materialize_page). Measured on the 707-page schema document:
#: reading all 707 pages cost 2762ms of the 4305ms hit remount while 20 pages
#: cost 82ms - the mount keeps the whole visual tree instant and pays the
#: remainder lazily, on the pages the reader actually reaches.
PAGE_CACHE_MOUNT_WINDOW = 20
#: Above this block count a full gen2 walk costs more than it can ever reclaim. The walk is
#: linear in TRACKED OBJECTS, not blocks: the 192k-block (14k-page) schema document holds
#: 4.55M tracked objects and ``gc.collect(2)`` measured 927-931ms while freeing ZERO of them -
#: every cycle it visits is still reachable from the live page tree. Dropping the ENTIRE tree
#: plus the engine's flow artifacts (exactly what a completed reflow leaves behind) took the
#: object count 4.55M -> 2.34M by refcounting alone, and the following gen2 walk freed 0 again
#: for another 483ms: the layout records are acyclic. A 259k-page document holds ~90M objects,
#: so the same call is an ~18s UI freeze, and :meth:`EditorApp._gc_idle_collect` runs it on
GC_DEEP_MAX_BLOCKS = 20_000


#: Human labels for the docx import's four progress phases. The importer still
#: reports only phase boundaries, so the open dialog stays indeterminate; the
#: elapsed seconds are what prove the worker is alive.
_OPEN_STAGE_LABELS = {
    "unzip": "reading package",
    "styles": "reading styles",
    "parse": "parsing document",
    "map": "building document",
}


def _paragraph_in_block(block: Block, *, forward: bool) -> Paragraph | None:
    """The first/last paragraph a top-level block contributes to a copy.

    A paragraph is itself; a table contributes its cells' paragraphs (one
    level deep, exactly ``paragraphs_of``); images, shapes and equations carry
    no text of their own.
    """
    if block.kind == "paragraph":
        return block
    if block.kind != "table":
        return None
    rows = block.rows if forward else tuple(reversed(block.rows))
    for row in rows:
        cells = row.cells if forward else tuple(reversed(row.cells))
        for cell in cells:
            inner_blocks = cell.blocks if forward else tuple(reversed(cell.blocks))
            for inner in inner_blocks:
                found = _paragraph_in_block(inner, forward=forward)
                if found is not None:
                    return found
    return None


def _snap_copy_endpoint(
    document: Document, pos: DocPosition, *, forward: bool
) -> DocPosition | None:
    """Pull one whole-block selection endpoint onto a paragraph.
    images and shapes included, but ``extract_fragment`` walks the PARAGRAPH
    list. A leading logo therefore made Ctrl+C raise ``IndexError`` and leave
    the clipboard alone. The endpoint snaps to the nearest paragraph at or
    after (before) that block; a paragraph endpoint keeps its exact offset."""
    blocks = document.blocks
    start = next((i for i, block in enumerate(blocks) if block.id == pos.block_id), None)
    if start is None:
        return None
    order = range(start, len(blocks)) if forward else range(start, -1, -1)
    for i in order:
        found = _paragraph_in_block(blocks[i], forward=forward)
        if found is None:
            continue
        if i == start and found.id == pos.block_id:
            return pos
        offset = 0 if forward else u16_len(text_of_runs(found.runs))
        return DocPosition(block_id=found.id, offset=offset)
    return None


def _copy_block_order(
    document: Document, frm: DocPosition, to: DocPosition
) -> int | None:
    """-1 when ``frm`` precedes ``to`` in the document, 1 when after.

    ``None`` when either id is not a top-level block (a table-cell paragraph,
    say): the caller then falls back to the layout comparison. One pass over
    the block tuple costs ~40ms on 904k blocks and replaces a whole-tree
    geometry merge (measured 12.4s at 64k pages) just to learn which end of a
    Select-All range is the anchor.
    """
    if frm.block_id == to.block_id:
        return -1 if frm.offset <= to.offset else 1
    i = j = -1
    for k, block in enumerate(document.blocks):
        if block.id == frm.block_id:
            i = k
        elif block.id == to.block_id:
            j = k
        if i >= 0 and j >= 0:
            break
    if i < 0 or j < 0:
        return None
    return -1 if i < j else 1


def _copy_range(
    document: Document, frm: DocPosition, to: DocPosition
) -> tuple[DocPosition, DocPosition] | None:
    """Order a selection's endpoints and snap them onto paragraphs."""
    order = _copy_block_order(document, frm, to)
    if order is None:
        # Not a top-level block (a table-cell paragraph): paragraph order is
        # the copy's own order, and the index is O(1) once warm.
        a = block_index_of(document, frm.block_id)
        b = block_index_of(document, to.block_id)
        if a < 0 or b < 0:
            return None
        order = -1 if (a, frm.offset) <= (b, to.offset) else 1
    if order > 0:
        frm, to = to, frm
    return _snap_copy_range(document, frm, to)


def _snap_copy_range(
    document: Document, frm: DocPosition, to: DocPosition
) -> tuple[DocPosition, DocPosition] | None:
    """The paragraph range a whole-block selection copies as."""
    if (
        block_index_of(document, frm.block_id) >= 0
        and block_index_of(document, to.block_id) >= 0
    ):
        # The common case: both endpoints already sit in a paragraph, so the
        # exact offsets stand and no block walk is needed.
        return (frm, to)
    start = _snap_copy_endpoint(document, frm, forward=True)
    end = _snap_copy_endpoint(document, to, forward=False)
    if start is None or end is None:
        return None
    return (start, end)


class EditorApp(QObject):
    """The mounted editor shell: chrome, rulers, listeners and the 23 seams.
    Built by :func:`mount_editor`; holds everything ``mount_editor``"""

    #: Worker -> UI handoff for the streaming DOCX save. The payload is
    #: ``(ok, target, bytes_written, warnings, error)``; emitting from the
    #: daemon thread queues it onto the editor's event loop, so the worker
    #: never touches a widget.
    _save_finished = Signal(object)

    #: Worker -> UI handoff for a background document open. The payload is
    #: ``(generation, ok, result, path, error)``. The importer is pure Python
    #: and never touches Qt, so the daemon thread only reads bytes and maps
    #: the document; media registration and the tree swap happen here.
    _open_finished = Signal(object)

    #: Worker -> UI handoff for background PDF export:
    #: ``(ok, name, byte_count, warnings, error)``.
    _pdf_export_finished = Signal(object)

    #: Emitted on layout state transitions with the read-only snapshot.
    layout_status_changed = Signal(object)

    def __init__(
        self,
        doc: Document,
        *,
        view: ViewOptions | None = None,
        readonly: bool = False,
        config: ResolvedConfig | None = None,
        commands: tuple[EditorCommand, ...] = (),
        search: SearchBackend | None = None,
        allowed_modes: Sequence[EditMode] | None = None,
        window: QMainWindow | None = None,
        theme_name: ThemeName = "light",
        on_ready: Callable[[RibbonContext], None] | None = None,
        on_event: Callable[[str, Any], None] | None = None,
        on_load_progress: Callable[[LoadProgress], None] | None = None,
        parent: QObject | None = None,
        complete_layout: bool = True,
        platform_profile: PlatformProfile | str | None = None,
    ) -> None:
        super().__init__(parent)
        theme_name = resolve_theme_name(theme_name)
        self._document_open = True
        self._applying_language = False
        self._language_unsubscribe: Callable[[], None] | None = None
        from solidwriting.ui.i18n import add_language_listener

        self._language_unsubscribe = add_language_listener(self._on_active_locale_changed)
        self.platform_profile: PlatformProfile = resolve_platform_profile(platform_profile)
        opts = view if view is not None else ViewOptions()
        #: PROGRESSIVE LAYOUT - ``False`` shapes the window from a BLOCK PREFIX
        #: (:data:`PROGRESSIVE_LAYOUT_BLOCKS`) and finishes the full pass on an
        #: idle timer, so a big document paints in ~0.2s instead of blocking
        #: ``__init__`` for seconds. ``True`` (the default, and what every test
        #: and the sweep exercise) is byte-for-byte today's behaviour.
        self._layout_complete = complete_layout or len(doc.blocks) <= PROGRESSIVE_LAYOUT_BLOCKS
        #: Origin of the current tree/pass for :meth:`layout_snapshot`.
        self._layout_source: LayoutSource = "cold"
        #: Monotonic document revision would invalidate stale layout results.
        self._layout_doc_revision = 0
        #: Why the recovery chain abandoned layout, when it did.
        self._layout_abandon_reason: str | None = None
        #: True once the initial tree came from the persisted page store rather
        #: than a layout pass. While set, the background pass that follows runs
        #: ONLY to warm the engine caches (so the first keystroke does not pay a
        #: cold layout): its footer countdown would describe work the reader can
        #: already see, and re-publishing partial pages would repaint identical
        #: content - so both are skipped until it hands over its final tree.
        self._cache_tree_installed = False
        #: The open page store behind a WINDOWED cache mount (see
        #: _tree_from_page_cache): kept so scrolling can materialize the
        #: placeholder pages on demand. None on a cold mount (no store);
        #: closed and cleared by _close_page_store whenever the tree on
        #: screen stops describing the stored document (an edit, a document
        #: replace, the installed final tree, destroy).
        self._page_store: PageStore | None = None
        self._page_filled: set[int] = set()
        #: last page a body block resolved to, reused as a hint by
        #: caret_rect_for_block. A typing pass republishes its partial tree on
        #: every slice and each republish re-resolved the caret by scanning all
        #: 64k pages (~50ms x 156 = the whole 9.5s progressive tail). The hint
        #: is validated against the new tree and a miss falls back to the scan.
        self._caret_page_hint: tuple[str, int] | None = None
        #: The last caret rect committed to the paint layer. The Enter preview
        #: starts the new tail one line below it (the split always moves the
        #: tail to a new line, whether the break was mid-line or at the end).
        self._last_caret_rect: CaretRect | None = None
        #: Caret rect held back from the paint layer while the glide overlay
        #: interpolates toward it; restored when the glide ends or is cancelled.
        self._caret_glide_target: CaretRect | None = None
        #: Set by an edit's relayout and consumed by the following
        #: refresh_selection_visuals: the model selection is ahead of the tree
        #: on screen, so the caret is resolved from the freshly broken model
        #: paragraph instead of the stale tree. Cleared when the real tree
        #: installs.
        self._caret_preview_pending = False
        #: Set by an edit pass: the next caret visual update snaps to the
        #: glyph boundary instead of gliding, so fast typing never trails the
        #: freshly painted character.
        self._caret_snap_pending = False
        self._key_is_auto_repeat = False
        self._pane_target_widths: dict[str, int] = {}
        self._last_ruler_page: int | None = None
        #: ``(head_id, tail_id)`` of the split that started the pending preview,
        #: kept across the typing keys that follow it until the new tree lands.
        #: None for a non-split edit (a click during a typing pass must not
        #: fake an Enter tail).
        self._caret_split: tuple[str, str] | None = None
        #: The honest tree a one-page text preview was derived from. The preview
        #: tree is handed to the paint layer only while the layer still shows
        #: this source (a partial publish or the full install wins).
        self._text_preview_source: LayoutTree | None = None
        #: One-page transient tree carrying the edited paragraph's new lines, so
        #: the text paints with the optimistic caret instead of one pass later.
        self._text_preview_tree: LayoutTree | None = None
        #: ``("typing"|"split", ...)`` key of the preview - repeated selection
        #: refreshes for one edit must not rebuild the tree.
        self._text_preview_key: tuple[object, ...] | None = None
        #: start of the current continuous progressive-tick chain.
        #: _rearm_progressive_step uses it to insert a non-zero yield after
        #: PROGRESSIVE_CHAIN_BUDGET_SECONDS so input/paint cannot be starved
        #: by an endless singleShot(0) chain (2.2s measured at 64k pages).
        self._progressive_chain_start = 0.0
        #: fingerprint environment for that store (measure context, Qt build,
        #: device pixel ratio and face bytes) - captured before it is read.
        #: Writers revalidate it on the UI thread and skip if inputs changed.
        self._cache_env = ""
        self._cache_registry: CustomFontRegistry | None = None
        self._cache_registry_state: int | None = None
        # Unresolvable custom font sources cannot safely share a persistent
        # cache, even when their URL and registry generation are unchanged.
        # This per-editor salt keeps those cache names local to this mount.
        self._cache_environment_nonce = os.urandom(16).hex()
        self._cache_environment_reusable = True
        #: Worker unpickling this document's persisted engine caches (line
        #: table + band caches, ~2.7s for 707 pages). It never touches the
        #: engine - only a plain attribute - so it can overlap the mount and
        #: the UI thread merely joins it before the first relayout that needs
        #: them; without it the first keystroke pays a cold measure pass again.
        self._engine_cache_load: threading.Thread | None = None
        #: The lock makes document-generation changes atomic with publication.
        self._engine_cache_lock = threading.Lock()
        self._engine_cache_generation = 0
        #: Generation, original document and tiers; consumed once on install.
        self._engine_cache_tiers: tuple[int, Document, dict[str, Any]] | None = None
        #: True when the payload came from disk: the file already matches this
        #: document, so there is nothing to gain by rewriting it afterwards.
        self._engine_cache_from_disk = False
        #: Trailing debounce for the post-edit cache re-persist (built lazily -
        #: an editor that never edits never pays for the timer).
        self._persist_timer: QTimer | None = None
        #: True once the progressive pass handed over its FINAL tree (the
        #: engine's load_progress is already None by then because the pass was
        #: closed, but the footer must keep gliding forward to the final count
        #: instead of falling back to the bare "… pages" placeholder).
        self._progressive_final = False
        #: FINAL TREE WAITING FOR ITS INSTALL TURN. The step hands the tree
        #: over here instead of assigning ``self.tree`` immediately: the paint
        #: layer still holds the previous tree until ``_install_progressive_tree``
        #: runs, so a scroll tick in that window would pair the NEW page count
        #: with the OLD page geometry and print a stale "Page X of Y" (the
        #: 259k footer sat 581 pages behind until a click refreshed it).
        #: Both trees swap in the same turn.
        self._pending_final_tree: LayoutTree | None = None
        #: ASYNC REFLOW (write-freeze fix) - True while a post-completion edit
        #: on a large document re-flows in the BACKGROUND with the OLD tree left
        #: on screen. During it the step suppresses partial publishes (they
        #: would swap the scene to a short prefix and collapse the view); only
        #: the completed tree is installed. Cleared on install.
        self._async_reflow = False
        self._paste_reveal: tuple[DocPosition, int, int] | None = None
        #: INSTALL-CHAIN GAP - True from the final-tree handoff (before its
        #: install turn) until _finish_progressive_refreshes lands. In that gap
        #: the flags that decide a keystroke's routing (_layout_complete and
        #: _async_reflow) are BOTH False while the tree on screen is already
        #: the full one: without this marker a keystroke in that window
        #: computed cold_pass=True and re-installed the 400-block PREFIX
        #: tree (11 pages for schema sample), which the stale finisher then sealed as
        #: "complete" - the user saw "Page 11 of 11" and a 3-4s reflow.
        self._install_chain_pending = False
        #: COLD-PASS RESTART DEBOUNCE - armed (and re-armed) by every keystroke
        #: that lands while a cold pass is suspended; fires once after the
        #: quiet window to start the sliced pass on the edited document. A
        #: single-shot instance, so re-arming replaces the pending shot and a
        #: typing burst produces exactly ONE restart.
        self._cold_restart_timer = QTimer(self)
        self._cold_restart_timer.setSingleShot(True)
        self._cold_restart_timer.timeout.connect(self._cold_restart_pass)
        #: The progressive tick chain is a SINGLE cancellable QTimer, not a
        #: trail of ``QTimer.singleShot(0)`` callbacks. An abandoned callback
        #: could still fire after a cancel and step a closed pass; a timer can
        #: be stopped at the cancellation point. The generation token is a
        #: second guard for a callback already queued in the event loop.
        self._progressive_timer = QTimer(self)
        self._progressive_timer.setSingleShot(True)
        self._progressive_timer.timeout.connect(self._on_progressive_timeout)
        #: Deferred pass creation is cancellable too.
        self._progressive_start_timer = QTimer(self)
        self._progressive_start_timer.setSingleShot(True)
        self._progressive_start_timer.timeout.connect(self._start_progressive_pass)
        #: Watchdog: if the pass is live but neither a tick nor a scheduled
        #: tick exists for PROGRESSIVE_WATCHDOG_STALL_SECONDS, re-arm it. This
        #: is the recovery path for a tick that returned without scheduling
        #: its successor (the silent 30-40 minute stall).
        self._progressive_watchdog_timer = QTimer(self)
        self._progressive_watchdog_timer.setInterval(
            PROGRESSIVE_WATCHDOG_INTERVAL_MS
        )
        self._progressive_watchdog_timer.timeout.connect(
            self._check_progressive_liveness
        )
        #: Retry a pass whose tick raised, with a short backoff.
        self._progressive_retry_timer = QTimer(self)
        self._progressive_retry_timer.setSingleShot(True)
        self._progressive_retry_timer.timeout.connect(self._retry_progressive_pass)
        self._progressive_generation = 0
        self._progressive_tick_active = False
        self._progressive_last_tick_at = 0.0
        self._progressive_failures = 0
        self._progressive_failed = False
        #: last time a partial interleave tree was handed to the paint layer
        #: (throttled by PROGRESSIVE_PARTIAL_SECONDS; 0.0 allows the first one
        #: immediately, since perf_counter() is far larger than the throttle).
        self._last_partial_tree = 0.0
        #: Extent refresh walks the published pages; bound it independently of
        #: partial-tree publication, and allow the first update of every pass.
        self._last_extent_estimate: float | None = None
        #: True while the tree on screen may still be incomplete
        #: (prefix mount, growing paste, or a page-local re-flow preview). The
        #: footer uses this to choose the progress form instead of the
        #: "Page X of Y" form, so the two never alternate during scrolling.
        self._tree_partial = False
        #: True when the live pass was started by a structural edit
        #: (paste / shape / table / equation insertion). Those passes still
        #: need the progress form while their pages grow; an in-place typing
        #: pass keeps the stable "Page X of Y" form.
        self._pass_structural = False
        #: COLD-PASS SCROLL INTENT - the user's last scroll target while the
        #: progressive pass still owns the scene. A partial tree trims the
        #: boxes (and the scene shrinks with it), which silently clamps a far
        #: jump back to the top; this keeps the request so it can be re-applied
        #: as pages materialize. Cleared when the pass installs the final tree
        #: or when scrolling happens with nothing left to hold.
        self._scroll_intent: float | None = None
        #: True while ``_hold_scroll_at_frontier`` is moving the bar itself -
        #: the resulting valueChanged is ours, not new user intent.
        self._scroll_programmatic = False
        #: E13a: input staleness for the deep-GC gate - collect(2) runs only
        #: after 10s without keys/mouse, once per idle episode.
        self._last_input_at = time.perf_counter()
        self._gc_deep_done = True  # no idle episode yet
        # E13a-v2: every gc.collect(1) (per keystroke) ages gen2 by +1, and
        # auto gen1 collections do too - with the default threshold2=10 that
        # arms a 300-670ms gen2 collection inside the next heavy operation
        # (measured: 377ms inside one Enter's flow). Raise it past any
        # realistic input burst; _gc_idle_collect's collect(2) resets the
        # counter every idle episode, so cyclic garbage is still reclaimed.
        gc.set_threshold(2000, 10, 4096)
        self._gc_timer = QTimer(self)
        self._gc_timer.setInterval(15000)
        self._gc_timer.timeout.connect(self._gc_idle_collect)
        self._gc_timer.start()
        #: the readiness triple (:2963-2970) fires exactly once - on the
        #: progressive path it is deferred until the full pass lands.
        self._ready_fired = False
        #: PROGRESSIVE LAYOUT (option b) - the resumable engine pass that
        #: finishes the document AFTER the first paint. ``None`` while idle; a
        #: suspended generator while :meth:`_progressive_step` is draining it.
        #: It MUST be ``close()``d before another layout starts (the engine
        #: raises otherwise), which :meth:`_cancel_progressive_pass` does.
        self._layout_pass: Generator[LayoutTree | None] | None = None
        #: the ``runtime.doc`` snapshot the in-flight pass is laying
        #: out. Typing during a live background reflow does NOT restart the
        #: pass (see :meth:`_seam_relayout`'s coalesced early return), so the
        #: pass can finish against a superseded doc - the final tree is then
        #: dropped and one fresh pass starts (stale check in
        #: :meth:`_progressive_step`) instead of paying a cancel+restart on
        #: every keystroke. ``None`` while no pass is in flight.
        self._pass_doc: Document | None = None
        #: the ORIGINAL gc thresholds saved when the first
        #: progressive pass suppressed them; the app takes the gen1+gen2
        #: payment as idle debt (:meth:`_defer_pass_gc`) so keystrokes and
        #: completion turns never pay the multi-second full-document walk.
        #: ``None`` when nothing is owed; thresholds stay suppressed until it
        #: is paid at idle (or in ``destroy()``).
        self._pending_pass_gc: tuple[int, int, int] | None = None
        #: dirty block hints accumulated between pass starts. Typing
        #: during a live reflow coalesces into the next pass instead of
        #: restarting it, so the hint must survive that window; the
        #: engine then re-measures just the edited blocks instead of sweeping
        #: every block for its key/identity.
        self._pending_dirty_ids: set[str] = set()
        self._pending_dirty_indices: set[int] = set()
        #: True when a structural edit happened since the last pass
        #: started. The hint fast path may only adopt the prior layout when
        #: every edit since then was an in-place paragraph swap; the next pass
        #: therefore starts without hints (one full scan) and clears this.
        self._dirty_hints_structural = False
        #: The section list the last pass resolved, with the blocks tuple and
        #: ``SectionProps`` object it belongs to. ``resolve_sections`` walks
        #: every block (435ms of the 904,851-block document, paid inside the
        #: pass prologue on EVERY keystroke); a pass may reuse this list when
        #: it can prove the break paragraphs did not move - see
        #: :meth:`_sections_hint`.
        self._sections_cache: (
            tuple[tuple[Block, ...], SectionProps, tuple[ResolvedSection, ...]] | None
        ) = None
        # a pass is created on the next event-loop turn, not inside
        # the keystroke. The first slice costs 510-809ms at 100k blocks (the
        # warm adoption restores the prefix and flows the edited window), and
        # paying it inside the key was the remaining 1-2s the user felt. The
        # turn also sees the burst's final document, so no pass is wasted on
        # a snapshot that went stale before its first slice.
        self._pass_start_pending = False
        #: keystroke fan-out coalescer - one pending pane rebuild (outline /
        #: bookmarks / inspector) across a burst of mutations. See
        #: :meth:`_defer_pane_refreshes`.
        self._pane_refresh_pending = False
        #: seam status coalescer - one pending status/ruler/minimal refresh
        #: across a keystroke's notify + selection-change pair (both would
        #: rebuild the same views back-to-back on the critical path). See
        #: :meth:`_defer_seam_refreshes`.
        self._seam_refresh_pending = False
        #: outline-only debounce (see ``OUTLINE_REFRESH_DEBOUNCE_MS``) -
        #: the pane runner schedules the outline walk on a trailing timer
        #: instead of running it inline every keystroke.
        self._outline_refresh_pending = False
        #: current-format snapshot memo shared with
        #: :func:`solidwriting.ui.ribbon_widgets.current_format` (four probe
        #: sites per keystroke; the tuple holds STRONG refs to every input so
        #: identity comparison cannot miss a change). ``None`` until first use.
        self._fmt_memo: tuple[Any, ...] | None = None
        self.view_options = opts
        #: :meth:`build_ribbon` (``mount_editor(..., ribbon=True)``).
        self._ribbon_ctl: RibbonController | None = None
        self._meshranium_bridge: EditorBridge | None = None
        self._automation_bridge: EditorBridge | None = None
        self._live_mcp_bridge: LiveMcpQtBridge | None = None
        self._recovery: RecoverySession | None = None
        self._clean_doc: Document = doc
        self._clean_review: ReviewLayer | None = None
        self._doc_dirty: bool = False
        self._autosave_enabled: bool = self.setting_value("sw-autosave", "off") == "on"
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.setInterval(2000)
        self._autosave_timer.timeout.connect(self._on_autosave_timeout)
        #: target Ctrl+S writes back to (OOXML's Open → Save): set by
        #: :meth:`open_docx` and by a successful ``.docx`` :meth:`export_as`
        #: dialog, cleared by :meth:`new_document`. A ``str`` holds an Android
        #: ``content://`` URI; ``Path`` holds a local file. ``None`` ⇒ every save
        #: prompts.
        self._save_path: Path | str | None = None
        self._save_format: ExportFormat | None = None
        self._save_error_box: QMessageBox | None = None
        #: Streaming DOCX save worker (large documents). ``None`` while idle.
        #: The worker writes ``_save_temp_path`` and renames it over
        #: ``_save_target_path``; the UI only polls the temp file's size for
        #: progress and applies the result on the queued signal.
        self._save_worker: threading.Thread | None = None
        self._save_temp_path: Path | None = None
        self._save_target_path: Path | None = None
        self._saving_document: Document | None = None
        self._saving_review: ReviewLayer | None = None
        self._save_name = ""
        self._save_progress_timer: QTimer | None = None
        self._save_finished.connect(self._on_save_finished)
        #: Background docx import (large files). The worker reads and maps the
        #: document; the UI thread only polls phase/elapsed text and applies the
        #: result through the queued ``_open_finished`` signal.
        self._open_worker: threading.Thread | None = None
        self._open_progress_timer: QTimer | None = None
        self._open_progress_dialog: BusyProgressDialog | None = None
        self._open_generation = 0
        self._open_path: Path | None = None
        self._open_source_target: Path | str | None = None
        self._open_name = ""
        self._open_stage = "reading"
        self._open_pct = 0.0
        self._open_started_at = 0.0
        self._open_last_elapsed = -1
        self._open_finished.connect(self._on_open_finished)
        self._pdf_worker: threading.Thread | None = None
        self._pdf_progress_timer: QTimer | None = None
        self._pdf_progress_dialog: BusyProgressDialog | None = None
        self._pdf_export_name = ""
        self._pdf_started_at = 0.0
        self._pdf_last_elapsed = -1
        self._pdf_export_finished.connect(self._on_pdf_export_finished)
        self.layout_status_changed.connect(self._on_layout_status_changed)
        #: 5577, ``if (!readonly)``), built at the END of ``__init__`` so the
        #: seams below can already be wired to it.
        self._context_toolbars: ContextToolbarManager | None = None
        self.customize_ribbon: CustomizeRibbon | None = None
        self.ribbon_collapsed_pref: bool = opts.ribbon_collapsed
        self.show_status_bar: bool = opts.status_bar
        self._page_layout_pref: Literal["single", "multiple"] = "single"
        self._pre_multipage_zoom: float | None = None
        self._pre_phone_zoom: float | None = None
        self._auto_multipage_from_zoom: bool = False
        self._pane_anims: dict[str, Any] = {}
        self._pane_animating: bool = False
        #: Navigator rail exists; ``toggle_bookmarks`` no-ops without it.
        self._nav_show: Callable[[str], None] | None = None
        self._navigator: NavigatorPane | None = None
        self._inspector_body: InspectorPane | None = None
        self._review_body: ReviewPane | None = None
        self.readonly = readonly  # frozen mount flag (not the live mode)
        self.config = config if config is not None else resolve_config(EditorConfigInput())
        self.theme_name = theme_name
        # A dark session must start on the dark pasteboard the runtime switch
        # lands on, so mounting dark and toggling dark agree. A caller that
        # pinned its own canvas config keeps it; only the untouched default
        # follows the chrome here (see set_theme, which joins the two knobs).
        canvas_theme = self.config.theme
        if theme_name != "light" and canvas_theme is DEFAULT_THEME:
            canvas_theme = canvas_theme_for(theme_name)
        self._search: SearchBackend = search if search is not None else self._default_search()
        self._on_ready = on_ready
        self._on_event = on_event
        self._on_load_progress = on_load_progress
        #: Every seam binding appends its name here (tests + host diagnostics).
        self.seam_log: list[str] = []
        self.commands: dict[str, EditorCommand] = {}
        self.bindings: tuple[CommandBinding, ...] = ()
        self.decoration_specs: tuple[DecorationSpec, ...] = ()
        self.review_decorations: ReviewDecorations = EMPTY_REVIEW_DECOS
        self.painter_armed: bool = False
        #: captured style waiting for the next mouse-up gesture).
        self._painter_style: tuple[dict[str, Any], dict[str, Any], bool] | None = None
        self.auto_fit = False
        self.applying_fit = False
        self.auto_collapsed_outline = False
        #: True while :meth:`_set_pane_open` drives ``setVisible`` - the dock's
        #: ``visibilityChanged`` then reports a *programmatic* hide, not the
        self._pane_syncing = False
        self._pane_sized: set[str] = set()
        self._cleanups: list[Callable[[], None]] = []
        self._ribbon_ctx: RibbonContext | None = None
        self._torn_down = False
        self._reported_conflicts: set[tuple[str, str, str]] = set()
        self._reported_duplicates: set[str] = set()
        self._clicks = ClickCounter()
        self._dragging = False
        self._equation_click_active = False
        self._math_edit_session: _MathEditSession | None = None
        self._math_click_active = False
        #: Last viewport-local pointer position seen by :meth:`_route_mouse`.
        #: Qt delivers ``QEvent.Type.Leave`` as a bare ``QEvent`` with NO
        #: without coordinates either - so the exit point falls back to this
        #: (the ``leave`` MouseEventLike fields only; ``on_hover_leave()``
        #: takes no argument).
        self._last_mouse: tuple[float, float] = (0.0, 0.0)
        #: Lazily-created link hover card - ``None`` until first hover.
        self._link_card: LinkHoverCard | None = None

        # chrome
        app = QApplication.instance()
        if isinstance(app, QApplication) and not app.applicationDisplayName():
            app.setApplicationDisplayName("SolidWriting")
        self._owns_window: bool = window is None
        self.window = window if window is not None else QMainWindow()
        self.window.setMinimumWidth(360)
        self.window.setProperty("sw_theme", theme_name)
        if self._owns_window:
            self.window.resize(800, 600)
        self.root = QWidget()
        self.root.setObjectName("solidwriting-root")
        self.root.setMinimumWidth(0)
        root_outer = QVBoxLayout(self.root)
        root_outer.setContentsMargins(0, 0, 0, 0)
        root_outer.setSpacing(0)
        self.root_stack = QStackedWidget(self.root)
        self.root_stack.setObjectName("sw-root-stack")
        self.root_stack.setMinimumWidth(0)
        root_outer.addWidget(self.root_stack, 1)

        self.editor_shell = QWidget(self.root_stack)
        self.editor_shell.setObjectName("sw-editor-shell")
        root_layout = QVBoxLayout(self.editor_shell)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        self.root_stack.addWidget(self.editor_shell)
        self._backstage: BackstageView | None = None
        self._backstage_surface: SurfaceHandle | None = None
        self._focus_view = False
        self._focus_saved_panes: tuple[bool, bool, bool] = (False, False, False)

        self.toolbar = RibbonHost(self.editor_shell, platform_profile=self.platform_profile)
        self.toolbar._anim_effects_enabled = (
            lambda: self.setting_value("sw-animation-effects", "on") != "off"
        )
        self.toolbar.set_theme(theme_name)
        self.mobile_back_button = self.toolbar.mobile_back_btn
        self.mobile_focus_button = self.toolbar.mobile_focus_btn
        self.mobile_documents_button = self.toolbar.mobile_documents_btn
        self.mobile_background_button = self.toolbar.mobile_background_btn
        self.toolbar.mobile_back_btn.clicked.connect(
            lambda _checked=False: self.mobile_back_action()
        )
        self.toolbar.mobile_focus_btn.clicked.connect(
            lambda _checked=False: self.mobile_toggle_focus_fullscreen()
        )
        self.toolbar.mobile_documents_btn.clicked.connect(
            lambda _checked=False: self.mobile_open_documents_drawer()
        )
        self.toolbar.mobile_background_btn.clicked.connect(
            lambda _checked=False: self.mobile_background_or_minimize()
        )
        self.workarea = QWidget(self.editor_shell)
        self.workarea.setObjectName("sw-workarea")
        workarea_layout = QHBoxLayout(self.workarea)
        workarea_layout.setContentsMargins(0, 0, 0, 0)
        workarea_layout.setSpacing(0)

        self.editorpane = QWidget(self.workarea)
        self.editorpane.setObjectName("sw-editorpane")
        pane_layout = QVBoxLayout(self.editorpane)
        pane_layout.setContentsMargins(0, 0, 0, 0)
        pane_layout.setSpacing(0)

        self.ruler_row = QWidget(self.editorpane)
        self.ruler_row.setObjectName("sw-ruler-row")
        row_layout = QHBoxLayout(self.ruler_row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(0)
        ruler_theme = canvas_theme.ruler
        self.ruler_corner = RulerCornerTabSelector(
            ruler_theme,
            interactive=not readonly,
            parent=self.ruler_row,
        )
        row_layout.addWidget(self.ruler_corner)
        self.ruler = HRuler(
            ruler_theme,
            interactive=not readonly,
            on_commit=self._commit_indent,
            on_hanging_commit=self._commit_hanging_indent,
            on_margin_commit=self._commit_h_margin,
            on_tabs_commit=self._commit_tab_stops,
            on_guide_move=self._update_h_ruler_guide,
            on_unit_change=self.set_ruler_unit,
            get_tab_align=lambda: self.ruler_corner.active_align,
            on_margin_dblclick=lambda: (
                self._ribbon_ctl.open_page_layout() if self._ribbon_ctl is not None else None
            ),
            on_tabs_dblclick=self._open_tabs_at,
        )
        self.ruler.setObjectName("sw-ruler")
        row_layout.addWidget(self.ruler, 1)
        self.ruler_row.setFixedHeight(RULER_BAND)

        self.main_row = QWidget(self.editorpane)
        self.main_row.setObjectName("sw-main-row")
        main_layout = QHBoxLayout(self.main_row)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        self.vruler = VRuler(
            ruler_theme,
            interactive=not readonly,
            on_commit=self._commit_margin,
            on_guide_move=self._update_v_ruler_guide,
            on_unit_change=self.set_ruler_unit,
            on_margin_dblclick=lambda: (
                self._ribbon_ctl.open_page_layout() if self._ribbon_ctl is not None else None
            ),
        )
        self.vruler.setObjectName("sw-vruler")
        main_layout.addWidget(self.vruler)
        self.view = PaintView(canvas_theme)
        # Windowed cache mounts fill placeholder pages on demand while
        # scrolling; cold mounts have no store and answer None (no-op).
        self.view.page_provider = self._materialize_page
        self.view.setObjectName("sw-app")
        self._ruler_guide = _RulerGuideOverlay(self.view.viewport())
        self._scroll_page_badge: ScrollPageBadge | None = ScrollPageBadge(
            self.view.viewport(), theme_name
        )
        self._scrollbar_dragging = False
        scrub_bar = self.view.verticalScrollBar()
        scrub_bar.sliderPressed.connect(self._on_scrollbar_slider_pressed)
        scrub_bar.sliderMoved.connect(self._on_scrollbar_slider_moved)
        scrub_bar.sliderReleased.connect(self._hide_scroll_page_badge)
        scrub_bar.valueChanged.connect(self._on_scrollbar_value_changed)
        main_layout.addWidget(self.view, 1)
        # Story mode otherwise looks like an unlabeled dashed line on the page.
        # Keep its controls in the editor pane, outside the document canvas.
        self.band_edit_bar = QWidget(self.editorpane)
        self.band_edit_bar.setObjectName("sw-band-edit-bar")
        self.band_edit_bar.setAutoFillBackground(True)
        band_layout = QHBoxLayout(self.band_edit_bar)
        band_layout.setContentsMargins(10, 5, 10, 5)
        band_layout.setSpacing(10)
        self.band_edit_label = QLabel(self.band_edit_bar)
        band_font = self.band_edit_label.font()
        band_font.setBold(True)
        self.band_edit_label.setFont(band_font)
        band_layout.addWidget(self.band_edit_label)
        band_layout.addStretch(1)
        self.band_edit_switch = QToolButton(self.band_edit_bar)
        self.band_edit_switch.setObjectName("sw-band-edit-switch")
        self.band_edit_switch.setCursor(Qt.CursorShape.PointingHandCursor)
        self.band_edit_switch.setText("Switch Header / Footer")
        self.band_edit_switch.setToolTip("Switch between Header and Footer")
        self.band_edit_switch.clicked.connect(self._switch_band_story)
        band_layout.addWidget(self.band_edit_switch)
        self.band_edit_close = QToolButton(self.band_edit_bar)
        self.band_edit_close.setObjectName("sw-band-edit-close")
        self.band_edit_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.band_edit_close.setText("Close Header && Footer")
        self.band_edit_close.setAccessibleName("Close header and footer")
        self.band_edit_close.setToolTip("Close header and footer and return to the document")
        self.band_edit_close.clicked.connect(self.exit_band_story)
        band_layout.addWidget(self.band_edit_close)
        self._apply_band_edit_bar_theme(theme_name)
        self.band_edit_bar.hide()
        pane_layout.addWidget(self.band_edit_bar)
        pane_layout.addWidget(self.ruler_row)
        pane_layout.addWidget(self.main_row, 1)
        # Keep drawers in the work area: docks on the outer window also
        # consume the ribbon and status bar's horizontal space.
        self.pane_window = QMainWindow(self.workarea)
        self.pane_window.setWindowFlags(Qt.WindowType.Widget)
        self.pane_window.setCentralWidget(self.editorpane)
        workarea_layout.addWidget(self.pane_window, 1)

        self.statusbar = QWidget(self.editor_shell)
        self.statusbar.setObjectName("sw-statusbar")
        self.statusbar.setMinimumWidth(0)
        self.statusbar.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        status_layout = QHBoxLayout(self.statusbar)
        status_layout.setContentsMargins(8, 2, 8, 2)
        status_layout.setSpacing(16)
        self.page_item = _ClickableStatusLabel(
            "", self.statusbar, on_click=self.open_go_to_dialog
        )
        self.page_item.setObjectName("sb-item")
        self.page_item.setToolTip("Click to jump to a page (Ctrl+G)")
        self.word_item = _ClickableStatusLabel(
            "", self.statusbar, on_click=self.open_word_count_dialog
        )
        self.word_item.setObjectName("sb-item")
        self.word_item.setToolTip("Click for document statistics. Right-click to choose a count.")
        self.word_item.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.word_item.customContextMenuRequested.connect(self._open_status_count_menu)
        # transient message slot (flash_status), hidden until used.
        self.flash_item = QLabel("", self.statusbar)
        self.flash_item.setObjectName("sb-flash")
        self.flash_item.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.flash_item.setVisible(False)
        self._flash_timer = QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.timeout.connect(self._clear_flash)
        self._smooth_scroll_rem_x = 0.0
        self._smooth_scroll_rem_y = 0.0
        self._smooth_scroll_last_ms = 0.0
        self._smooth_scroll_timer = QTimer(self)
        self._smooth_scroll_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._smooth_scroll_timer.setInterval(8)
        self._smooth_scroll_timer.timeout.connect(self._tick_smooth_scroll)
        self._scroll_ui_timer = QTimer(self)
        self._scroll_ui_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._scroll_ui_timer.setSingleShot(True)
        self._scroll_ui_timer.setInterval(16)
        self._scroll_ui_timer.timeout.connect(self._flush_scroll_ui)
        # Whole-document copy at 64k pages: the flavors are serialized on a
        # daemon thread and this poll puts them on the clipboard from the UI
        # thread (see copy/_poll_async_copy).
        self._copy_timer = QTimer(self)
        self._copy_timer.setSingleShot(True)
        self._copy_timer.timeout.connect(self._poll_async_copy)
        self._copy_thread: threading.Thread | None = None
        self._copy_done: threading.Event | None = None
        self._copy_result: QMimeData | None = None
        self._copy_content: ClipboardContent | None = None
        self._copy_unsupported = False
        # The serializer may finish on its daemon while destroy() is clearing
        # the pending result. Protect the QObject's move/ownership handoff so a
        # MIME object is either retained on the UI thread or discarded on the
        # worker that created it.
        self._copy_lock = threading.Lock()
        status_layout.addWidget(self.page_item)
        status_layout.addWidget(self.word_item)
        status_layout.addWidget(self.flash_item)
        def on_unit_click() -> None:
            self.cycle_ruler_unit()

        self.unit_item = _ClickableStatusLabel(
            _current_ruler_unit(), self.statusbar, on_click=on_unit_click
        )
        self.unit_item.setObjectName("sb-unit")
        self.unit_item.setToolTip("Click to switch ruler unit (cm / in / mm / pt)")
        status_layout.addWidget(self.unit_item)
        status_layout.addStretch(1)
        self.print_layout_btn = self._status_toggle_button("Print", "Single Page Print Layout")
        self.print_layout_btn.setObjectName("sb-print-layout")
        self.print_layout_btn.setCheckable(True)
        self.print_layout_btn.setChecked(True)
        self.print_layout_btn.clicked.connect(lambda _c=False: self.set_page_layout_mode("single"))
        status_layout.addWidget(self.print_layout_btn)
        self.multi_page_btn = self._status_toggle_button("2-Page", "Side-by-Side Multiple Pages")
        self.multi_page_btn.setObjectName("sb-multi-page")
        self.multi_page_btn.setCheckable(True)
        self.multi_page_btn.clicked.connect(lambda _c=False: self.apply_multiple_pages_zoom())
        status_layout.addWidget(self.multi_page_btn)
        self.focus_view_btn = self._status_toggle_button("Focus", "Toggle Focus / Reading View")
        self.focus_view_btn.setObjectName("sb-focus")
        self.focus_view_btn.setCheckable(True)
        self.focus_view_btn.clicked.connect(lambda _c=False: self.toggle_focus_view())
        status_layout.addWidget(self.focus_view_btn)
        self.zoom_out_btn = self._status_button("−", "Zoom out")
        self.zoom_slider = QSlider(Qt.Orientation.Horizontal, self.statusbar)
        self.zoom_slider.setFixedWidth(96)
        self.zoom_slider.setRange(25, 300)
        self.zoom_slider.setSingleStep(10)
        self.zoom_slider.setTickPosition(QSlider.TickPosition.NoTicks)
        self.zoom_slider.valueChanged.connect(self._on_zoom_slider)
        self.zoom_label = _ClickableStatusLabel(
            "", self.statusbar, on_click=lambda: self.apply_zoom_request(1.0)
        )
        self.zoom_label.setObjectName("sb-zoom")
        self.zoom_label.setToolTip("Click to reset zoom to 100%")
        status_layout.addWidget(self.zoom_out_btn)
        status_layout.addWidget(self.zoom_slider)
        self.zoom_in_btn = self._status_button("+", "Zoom in")
        status_layout.addWidget(self.zoom_in_btn)
        status_layout.addWidget(self.zoom_label)

        root_layout.addWidget(self.toolbar)
        root_layout.addWidget(self.workarea, 1)
        root_layout.addWidget(self.statusbar)

        self.window.setCentralWidget(self.root)
        # - the global window sheet is inactive: the shell paints
        # from the QPalette instead. The application-wide default covers every
        # widget without a palette of its own; the window additionally gets an
        # explicit copy so two shells mounted side by side (the e2e suites do
        # it) never repaint each other through the shared application.
        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.setApplicationName("SolidWriting")
            app.setApplicationDisplayName("SolidWriting")
            apply_native_theme(app, theme_name)
        self.window.setPalette(build_palette(theme_name))
        # - recolor the page gutter + the two ruler troughs
        # document space, not chrome, so the canvas background keeps its own
        # Window role on the three widgets that show it.
        gutter = palette_with(
            theme_name, {QPalette.ColorRole.Window: canvas_theme.canvas_background}
        )
        self.view.setPalette(gutter)
        self.ruler.setAutoFillBackground(True)  # the trough the band paint leaves
        self.ruler.setPalette(gutter)
        self.vruler.setAutoFillBackground(True)
        self.vruler.setPalette(gutter)
        self._apply_scrollbar_theme(theme_name)

        self.outline = self._dock("outline", "Outline", Qt.DockWidgetArea.LeftDockWidgetArea)
        self.inspector = self._dock(
            "inspector", "Inspector", Qt.DockWidgetArea.RightDockWidgetArea
        )
        self.review = self._dock("review", "Review", Qt.DockWidgetArea.RightDockWidgetArea)
        self.markdown_dock = self._dock(
            "markdown", "Markdown Source", Qt.DockWidgetArea.RightDockWidgetArea
        )
        self.a11y_dock = self._dock(
            "a11y", "Accessibility Checker", Qt.DockWidgetArea.RightDockWidgetArea
        )
        self.pane_window.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.outline)
        self.pane_window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.inspector)
        self.pane_window.addDockWidget(
            Qt.DockWidgetArea.RightDockWidgetArea, self.review, Qt.Orientation.Horizontal
        )
        self.pane_window.addDockWidget(
            Qt.DockWidgetArea.RightDockWidgetArea, self.markdown_dock, Qt.Orientation.Horizontal
        )
        self.pane_window.addDockWidget(
            Qt.DockWidgetArea.RightDockWidgetArea, self.a11y_dock, Qt.Orientation.Horizontal
        )
        # closable dock's close button is this shell's equivalent of it.
        # (PySide6 6.x QDockWidget has no closeRequested signal - only
        # visibilityChanged - so hiding the dock is the equivalent trigger.)
        self.outline.visibilityChanged.connect(self._on_outline_visibility_changed)

        # header controls
        header_layout = self.toolbar.header_layout
        self.mode_select = QComboBox(self.toolbar.header_review)
        # Stay out of Qt's focus chain so a click on the mode combo
        # never takes the keyboard from the view (same rule as a ribbon button).
        self.mode_select.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.mode_select.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mode_select.setObjectName("sw-mode-select")
        self.mode_select.setToolTip("Editing mode")
        for value, label in (("edit", "Editing"), ("suggest", "Suggesting"), ("view", "Viewing")):
            if allowed_modes is not None and value not in allowed_modes:
                continue
            self.mode_select.addItem(label, value)
        self.mode_select.currentIndexChanged.connect(self._on_mode_selected)
        header_layout.addWidget(self.mode_select)
        self.inspector_btn = self._header_button("Inspector")
        self.inspector_btn.setToolTip("Show or hide the Inspector pane")
        self.inspector_btn.setAccessibleName("Inspector pane")
        self.review_btn = self._header_button("Comments")
        self.review_btn.setToolTip("Show or hide the Review pane (comments and suggestions)")
        self.review_btn.setAccessibleName("Review pane")
        from solidwriting.ui.i18n import tl as _tl

        self.header_export_btn = QPushButton(_tl("Export"), self.toolbar.header_review)
        self.header_export_btn.setObjectName("sw-header-export")
        self.header_export_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.header_export_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.header_export_btn.setToolTip("Export or share this document")
        self.header_export_btn.setAccessibleName("Export document")
        self._apply_header_export_theme(self.theme_name)
        self.header_export_btn.setFixedHeight(24)
        self.header_export_btn.clicked.connect(
            lambda _checked=False: self.open_start_screen(page="export")
        )
        header_layout.addWidget(self.header_export_btn)
        self.toolbar.set_compact_actions(
            [
                ("Focus Mode", self.mobile_toggle_focus_fullscreen),
                ("Export...", lambda: self.open_start_screen(page="export")),
                ("Document Info...", lambda: self.open_start_screen(page="info")),
                ("Print...", self.open_print_preview),
                ("Read Mode", lambda: self.toggle_read_mode(True)),
                ("Inspector", lambda: self._toggle_pane("inspector")),
                ("Comments", lambda: self._toggle_pane("comments")),
            ]
        )
        self.toolbar.title_search.returnPressed.connect(self._open_title_search)

        self.find_bar = FindBar(
            self._search,
            readonly=readonly,
            on_close=self._on_find_closed,
            on_query=self._set_search_query,
            parent=self.window,
            anchor=self.view,  # below the graphics view's top
            theme=self.theme_name,  # the themed pill
        )

        # The object-selection frame
        #: resize/rotate frame). ``None`` = no object selected.
        self._selected_object: str | None = None
        # Shape id whose text box is being edited; caret geometry scopes
        # through ``_shape_scope()``.
        self._active_shape_text: str | None = None
        #: dashed outlines); only shapes participate, and a plain selection
        self._co_selected: list[str] = []
        #: Crop origin of the live preview, and whether that preview was written.
        self._crop_origin: ImageCrop | None = None
        self._crop_previewed = False
        #: The zoom the frame + co-select overlays were last re-pinned at
        #:.
        self._overlay_zoom: float = self.view.zoom
        #: Incremental word/char tally for the status bar: paragraph id ->
        #: (revision, chars, words, non-space chars).
        self._wc_cache: dict[str, tuple[int, int, int, int]] = {}
        # Doc-identity memo for the totals: the paragraph loop above walks every
        # paragraph (~19k dict ops on a 700-page doc), but a scroll tick calls
        # refresh_status with an UNCHANGED document - reuse the last totals as
        # long as the doc identity is the same (copy-on-write: any mutation
        # builds a new Document, and every other cache in the codebase keys the
        # same way).
        self._wc_doc: object | None = None
        self._wc_totals: tuple[int, int] | None = None
        self._wc_chars_no_spaces = 0
        #: The document ``_wc_cache``/``_wc_totals`` describe EXACTLY. Cleared
        #: as soon as an edit the journal cannot account for slips in, so a
        #: later delta can never be applied to totals that skipped a batch.
        self._wc_exact_doc: object | None = None
        #: Block count at the last walk: a keystroke that moves it (Enter,
        #: select-all typing) refreshes the counter synchronously - see
        #: ``_seam_notify_change``.
        self._wc_block_count: int = -1
        #: Trailing timer for the keystroke-path walk: re-armed by every
        #: throttled refresh, so the tally runs WC_QUIET_MS after the LAST
        #: key of a burst and never inside one.
        self._wc_timer = QTimer(self)
        self._wc_timer.setSingleShot(True)
        self._wc_timer.setInterval(WC_QUIET_MS)
        self._wc_timer.timeout.connect(self._wc_timer_fire)
        #: Cold-open chunked word count. The first status refresh of a huge
        #: document leaves the text as an ellipsis; once layout completes the
        #: scan below advances WC_SCAN_CHUNK paragraphs per event-loop turn.
        self._wc_scan_doc: object | None = None
        #: The newest document the in-flight walk's delta ledger accounts for.
        #: Ordinary typing bumps this instead of restarting the walk; the tick
        #: that finishes reconciles the walked paragraphs with the ledger.
        self._wc_scan_live_doc: object | None = None
        #: Paragraph ids edited while the walk is in flight (validated against
        #: the finished cache before their deltas are applied).
        self._wc_scan_ledger: set[str] = set()
        self._wc_scan_iter: Iterator[Paragraph] | None = None
        self._wc_scan_index = 0
        self._wc_scan_cache: dict[str, tuple[int, int, int, int]] = {}
        self._wc_scan_chars = 0
        self._wc_scan_words = 0
        self._wc_scan_chars_no_spaces = 0
        #: One single-shot timer owns the scan chain. A bare QTimer.singleShot
        #: cannot be cancelled, so an old callback could start a second chain
        #: after a document swap; stopping this timer in _cancel_wc_scan keeps
        #: exactly one chain alive.
        self._wc_scan_timer = QTimer(self)
        self._wc_scan_timer.setSingleShot(True)
        self._wc_scan_timer.setInterval(WC_SCAN_TICK_MS)
        self._wc_scan_timer.timeout.connect(self._wc_scan_tick)
        #: True only while ``handle_key_press`` runs (the two KeyPress
        #: branches of ``eventFilter``) - gates the sync status walk.
        self._in_key = False
        # The Qt view behind ``solidwriting.input.object_controller`` (the blue frame, its
        # 8 handles, the rotate circle, the ghost + the angle badge), plus the
        # the page boxes through ``page_host`` - nothing here is scene-owned
        # until a selection raises a frame.
        self.object_frame_view = QtObjectFrameView(self.view)
        self.co_select_overlay = CoSelectOverlay(self.view)
        self.object_frame: ObjectFrame = create_object_frame(
            ObjectFrameDeps(
                get_page_element=self.object_frame_view.page_host,
                get_zoom=lambda: self.view.zoom,
                on_resize_commit=self._on_object_resize_commit,
                on_resize_commit_offset=self._on_object_resize_commit_offset,
                on_rotate_commit=self._on_object_rotate_commit,
                on_crop_preview=self._on_object_crop_preview,
                schedule_frame=self._schedule_frame,
                cancel_frame=self._cancel_frame,
            ),
            self.object_frame_view,
        )
        # Stage 2 visual positioning overlays (Smart Alignment Guides, Live HUD,
        # On-Canvas Layout Options Flyout, Paragraph Anchor Glyph, Inspector & Selection Pane).
        self._show_alignment_guides = self.setting_value("sw-smart-guides", "on") == "on"
        self._auto_correct_enabled = self.setting_value("sw-autocorrect", "on") == "on"
        self._mini_toolbar_on_selection = (
            self.setting_value("sw-mini-toolbar-selection", "off") == "on"
        )
        self._proofing_specs: tuple[DecorationSpec, ...] = ()
        self._proofing_dictionary: tuple[frozenset[str], bool] | None = None
        self._proofing_spelling = self.setting_value("sw-proof-spell", "off") == "on"
        self._proofing_grammar = self.setting_value("sw-proof-grammar", "off") == "on"
        self._proofing_timer = QTimer(self)
        self._proofing_timer.setSingleShot(True)
        self._proofing_timer.setInterval(250)
        self._proofing_timer.timeout.connect(self._refresh_proofing)
        self._smart_guides_overlay = SmartGuidesOverlayItem(lambda: self.view.zoom)
        self._dimension_hud = LiveDimensionHud(self.view.viewport())
        self._anchor_overlay = ParagraphAnchorOverlayItem(lambda: self.view.zoom)
        self._anchor_drag: tuple[str, float, float] | None = None
        self._layout_flyout = LayoutOptionsFlyout(
            self.view.viewport(),
            on_wrap_selected=self._on_flyout_wrap_selected,
            on_fix_position_changed=self._on_flyout_fix_position,
            on_see_more=lambda: (self.open_format_object_inspector(), None)[1],
        )
        self._object_inspector: FormatObjectInspector | None = None
        self._selection_pane: SelectionPane | None = None
        self._connector_bindings: dict[str, ConnectorBinding] = {}
        self._textbox_links = TextBoxLinkChain()
        self._object_alt_texts: dict[str, str] = {}
        self._hidden_objects: set[str] = set()
        # Stage 3 shell state: Recent Fonts, Watermark, Read Aloud, Accessibility,
        # Document Tree Inspector, Mail Merge, Read Mode, Markdown Source, KeyTips,
        # Status Bar count mode, and Sticky Format Painter.
        self._recent_fonts: list[str] = []
        self._watermark_config: Any = None
        self._watermark_dialog: Any = None
        self._citation_dialog: Any = None
        self._read_aloud_bar: Any = None
        self._a11y_pane: Any = None
        self._tree_inspector_pane: Any = None
        self._reading_mode_bar: Any = None
        self._markdown_overlay: Any = None
        self._markdown_source_doc: Document | None = None
        self._markdown_source_text = ""
        self._keytips_overlay: Any = None
        self._mail_merge_engine: Any = None
        self._status_count_mode: str | None = None
        saved_count_mode = self.setting_value("sw-status-count-mode", "summary")
        if any(saved_count_mode == key for key, _ in _STATUS_COUNT_MODES):
            self._status_count_mode = None if saved_count_mode == "summary" else saved_count_mode
        self._read_mode_active: bool = False
        self._pre_read_mode: EditMode | None = None
        self._read_mode_paper_color: str = "None"
        self._painter_sticky: bool = False
        self._citation_sources: list[Any] = []
        self._citation_style: str = "APA"

        # The header/footer band hover affordance (dashed outline +
        # "Header"/"Footer" corner label + Edit button). The controller is
        # the Qt-free input editor; QtBandHoverView is its viewport-child host.
        self._band_hover_view = QtBandHoverView(self.view)
        self._band_hover = create_band_hover_controller(
            BandHoverDeps(
                get_page_element=self.object_frame_view.page_host,
                get_zoom=lambda: self.view.zoom,
                on_edit=lambda band, _page_index: self.enter_band_story(band),
            ),
            self._band_hover_view,
        )
        self._band_hover_view.bind_controller(self._band_hover)
        # Scroll parks the overlay: its position is viewport-derived, and the
        # controller's dedupe key has no scroll term (a scrollbar drag without
        # a mouse move would pin the old geometry).
        self.view.verticalScrollBar().valueChanged.connect(
            lambda _value: self._band_hover.hide()
        )
        self.view.horizontalScrollBar().valueChanged.connect(
            lambda _value: self._band_hover.hide()
        )

        # --- model + engine + runtime ----------------------------------------
        self.engine = create_layout_engine()
        # the app owns gc policy for progressive passes - the engine
        # hands its gen1+gen2 payment here as idle debt instead of running
        # collect(1)+collect(2) inside the keystroke that cancels a live pass
        # or inside the completion turn (measured 3344ms / 2853-4390ms at
        # 100k blocks). See _defer_pass_gc.
        self.engine.gc_defer_payment = self._defer_pass_gc
        # PROGRESSIVE LAYOUT - with complete_layout=False the first pass runs on a BLOCK
        # PREFIX so a big document is paintable in ~0.17s instead of stalling __init__; the
        # full pass then re-runs on an idle timer. PERSISTENT PAGE STORE - a big document
        # whose pages were laid out in an earlier session is REBUILT from that store instead
        # of laid out again, so the whole document (not only the prefix) is on screen in what
        # the prefix pass would cost: measured on a 707-page schema document, 822ms from open
        # against a 7.202s cold layout, byte for byte equal. The fingerprint covers block ids
        # and revisions, section geometry and the measure environment, so anything that could
        self._cache_registry = active_font_registry()
        self._cache_registry_state = self._cache_registry.font_state
        self._cache_env = self._page_cache_environment()
        # PERSISTENT ENGINE CACHES - the page store puts the finished PAGES on
        # screen, but a keystroke still needs the engine's line caches or it
        # re-measures every paragraph (measured: cold first keystroke 33.5s
        # against 1.6s with the caches in place, byte-identical either way).
        # Read them off the UI thread now; only a big (progressive) document
        # can have them, and the worker hands the payload over via a plain
        # attribute, so nothing races with the pass started below.
        if not self._layout_complete:
            # The read itself is DEFERRED to the first event-loop turn
            # (_start_engine_cache_read): unpickling ~9.5MB holds the GIL for
            # ~2.7s, which would otherwise land inside this mount (measured
            # 5.8s with the read in-line against 3.6s deferred). The first
            # keystroke joins the worker, so even a typist faster than the
            # read still pays less than a cold measure pass.
            QTimer.singleShot(0, self._start_engine_cache_read)
        cached = (
            self._tree_from_page_cache(doc) if not self._layout_complete else None
        )
        initial_tree: LayoutTree
        if cached is not None:
            initial_tree, store = cached
            self._cache_tree_installed = True
            self._layout_source = "cache"
            # Windowed mount: the store stays OPEN so scrolling can
            # materialize the placeholder pages on demand (_materialize_page).
            self._page_store = store
        else:
            layout_doc = (
                doc
                if self._layout_complete
                else replace(doc, blocks=tuple(doc.blocks[:PROGRESSIVE_LAYOUT_BLOCKS]))
            )
            initial_tree = self.engine.layout(layout_doc)
            if not self._layout_complete:
                # The seed prefix describes a truncated document.
                # Its flow artifacts must not turn the full pass into a warm
                # one - that would skip the measure/flow interleave that fills
                # pages while measure runs. Measure caches stay (id+revision).
                self.engine.drop_flow_cache()
        self.tree: LayoutTree = initial_tree
        #: The lazily built selection rects the paint layer asks for page
        #: by page; rebuilt when the tree or the selection identity changes.
        self._sel_rects_source: PageSelectionRects | None = None
        # a prefix mount shows only the first 400 blocks; the cached
        # and complete mounts are whole trees. The footer reads this instead of
        # guessing from _layout_complete (which is False for both).
        self._tree_partial = cached is None and not self._layout_complete
        self.view.layer.set_tree(self.tree)
        self.view.layer.set_watermark(doc.watermark)
        # a warm/cached mount installs the full tree right here; warm
        # its geometry index on the first event-loop turn so the first key does
        # not pay the whole-tree merge (976ms at 100k blocks, 330ms on schema sample).
        QTimer.singleShot(0, self._warm_geometry_index)
        mode: EditMode = "view" if readonly else "edit"
        self.runtime = EditorRuntime(
            doc,
            mode=mode,
            allowed_modes=allowed_modes,
            seams=self._build_seams(),
        )
        self._clean_review = self.runtime.review
        # - a seeded review overlay paints once at startup.
        # The runtime's own call ran inside its __init__ (before the bind
        # above), so the seeded case is completed here -.
        if self.runtime.review.suggestions or self.runtime.review.threads:
            self._seam_refresh_review_decorations()
        self.sync_mode()  # Keep the mode selector in sync with the runtime.

        self.view.setAccessibleName("Document editor")

        # - the QAccessible mirror of the canvas (plan
        # shell through callables, so it only needs the runtime to EXIST here;
        # it must be installed before anything queries this view (Qt caches one
        # interface per QObject for the object's lifetime).
        enable_accessibility(
            self.view,
            AccessibleDocumentSource(
                tree=lambda: self.tree,
                document=lambda: self.runtime.doc,
                selection=lambda: self.runtime.selection,
                editable=lambda: not self.readonly,
                page_geometry=self.view.layer.page_geometry,
                set_caret=self._a11y_set_caret,
            ),
        )

        # input wiring
        self._container = _ViewContainer(self)
        self.refresh_title_status()
        # - the control popup + the container's
        # ``mousedown`` close.
        self._sdt_popup = SdtPopup(
            SdtPopupDeps(
                container=self.view.viewport(),
                caret_to_container=self.view.layer.caret_to_container,
                scroll_offset=self.view.scroll_offset,
                get_doc=lambda: self.runtime.doc,
                get_tree=lambda: self.tree,
                dispatch=self.runtime.dispatch,
                focus_proxy=self.view.setFocus,
                theme=self.theme_name,
                get_theme=lambda: self.theme_name,
                get_scope=self._scope_for,
                get_zoom=lambda: float(self.view.zoom),
            )
        )
        # (Header & Footer): the header/footer band the caret is
        # currently inside. ``SelectionControllerDeps.get_story`` / ``set_story``
        # drive the story-mode half of ``input/selection_controller.py``; the
        # app only ever stores this and repaints.
        self._story: BandScope | None = None
        # The bands THIS session seeded and may still own: a double-click in an
        # empty margin (or the ribbon's own first click) creates one, and only
        # what was created here is ever taken back on close. Bands the document
        # already carried are never in this set, so closing can't delete a
        # header the file arrived with.
        self._band_created_here: set[str] = set()
        self.selection = create_selection_controller(self._selection_deps())
        self.keymap = create_keymap_handler(
            KeymapDeps(
                dispatch=self.runtime.dispatch,
                undo=self.runtime.undo,
                redo=self.runtime.redo,
                toggle_style=self.runtime.toggle_style,
            )
        )
        self.composition = CompositionController(
            commit=self.runtime.commit,
            dispatch=self.runtime.dispatch,
            delete_backward=delete_backward,
            insert_text=insert_text,
        )
        self.proxy = create_ime_proxy(
            ImeProxyDeps(
                on_insert_text=self.insert_with_auto_correct,
                on_delete_backward=self._on_delete_backward,
                on_delete_forward=self._on_delete_forward,
                on_delete_word_backward=self._on_delete_word_backward,
                on_delete_word_forward=self._on_delete_word_forward,
                on_split_paragraph=self._on_split_paragraph,
                on_paste=self._on_paste,  # - html → fragment
                # CompositionController (never the proxy again, or they'd loop).
                on_composition_start=lambda: self.composition.start(
                    lambda: self.runtime.selection
                ),
                on_composition_update=lambda data: self.composition.update(
                    self.runtime.doc, data
                ),
                on_composition_end=lambda data: self.composition.end(data),
                readonly=readonly,
            )
        )
        self.ime = create_ime_adapter(self.proxy)
        self.view.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.view.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, True)
        self.view.ime_enabled_provider = self._ime_enabled
        self.view.ime_cursor_rect_provider = self._ime_cursor_rect
        self.view.ime_state_provider = self._ime_state
        self._viewport = self.view.viewport()
        self._viewport.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._viewport.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, True)
        self._viewport.setMouseTracking(True)
        self._viewport.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)
        self._touch_controller = TouchViewportController(
            self.view,
            get_zoom=lambda: self.view.zoom,
            on_zoom=self.set_zoom,
            on_long_press=self._open_touch_context_menu,
            on_tap=self._on_touch_tap,
            on_double_tap=self._on_touch_double_tap,
            on_handle_drag=self._on_touch_handle_drag,
            on_object_drag_begin=self._on_touch_object_drag_begin,
            on_object_drag_move=self._on_touch_object_drag_move,
            on_object_drag_end=self._on_touch_object_drag_end,
        )
        self._sdt_design_mode: bool = False
        self._sdt_exited_key: tuple[str, int, str] | None = None
        self._caret_glide = CaretGlideOverlay(
            self._viewport, color=self.view.theme.caret
        )
        self._caret_glide.glide_finished.connect(self._on_caret_glide_finished)
        self.view.layer.set_caret_blink_enabled(
            self.setting_value("sw-caret-blink", "on") != "off"
        )
        self.view.installEventFilter(self)
        self._viewport.installEventFilter(self)
        self.root.installEventFilter(self)
        # never written, and the only drop source that carries REAL bytes is
        # Qt's ``text/uri-list``). The shell window accepts drops so a file
        # dragged over ANY child (ribbon, status bar, the canvas) walks up to
        # one widget that both accepts and filters; the filter runs before the
        # receiver's own handler, so a child that would otherwise swallow the
        # drag never sees it first.
        self._drop_targets: tuple[QWidget, ...] = (
            self.window,
            self.root,
            self.view,
            self._viewport,
        )
        self.window.setAcceptDrops(True)
        self.window.installEventFilter(self)
        # - scrolling re-reads the ruler
        # geometry and the visible page (the canvas repaints itself).
        self.view.verticalScrollBar().valueChanged.connect(self._on_scroll)
        self.view.horizontalScrollBar().valueChanged.connect(self._on_scroll)
        # Second listener for the same signal: the cold-pass scroll intent
        # (slot order matters - _on_scroll runs first, then the hold sees the
        # post-refresh state).
        self.view.verticalScrollBar().valueChanged.connect(self._on_scroll_intent)
        self._shortcut_f = QShortcut(QKeySequence("Ctrl+F"), self.window)
        self._shortcut_f.setContext(Qt.ShortcutContext.WindowShortcut)
        self._shortcut_f.activated.connect(self.open_find)
        # The native Find and Replace dialog (Ctrl+H, OOXML's own chord),
        # created on first open - an editor extension beside Ctrl+F's pill.
        self._fr_dialog: FindReplaceDialog | None = None
        self._shortcut_h = QShortcut(QKeySequence("Ctrl+H"), self.window)
        self._shortcut_h.setContext(Qt.ShortcutContext.WindowShortcut)
        self._shortcut_h.activated.connect(self.open_find_replace)
        self._shortcut_g = QShortcut(QKeySequence("Ctrl+G"), self.window)
        self._shortcut_g.setContext(Qt.ShortcutContext.WindowShortcut)
        self._shortcut_g.activated.connect(self.open_go_to_dialog)
        # The standard application chords live in this scope: Ctrl+S,
        # Ctrl+O, Ctrl+Shift+S, Ctrl+P and Ctrl+N. They share the parent and
        # WindowShortcut context of Ctrl+F above, so a chord fires from any
        # widget inside the shell even when no ribbon was built.
        # The Ctrl+/ shortcuts sheet (ui/shortcuts_cheatsheet): modeless,
        # single-instance; the host-side on_close clears this handle.
        self._shortcuts_sheet: ShortcutsCheatsheetHandle | None = None
        self._start_screen: StartScreenHandle | None = None
        self._zoom_anim: Any = None
        self._zoom_anim_target: float | None = None
        self._zoom_anim_base: float = 1.0
        self._zoom_anim_current: float | None = None
        self._zoom_anim_anchor: tuple[float, float] | None = None
        self._zoom_anim_anchor_local: tuple[int, float, float] | None = None
        self._zoom_anim_scene_rect: QRectF | None = None
        self._zoom_settle_timer = QTimer(self)
        self._zoom_settle_timer.setSingleShot(True)
        self._zoom_settle_timer.setInterval(90)
        self._zoom_settle_timer.timeout.connect(self._commit_smooth_zoom_stage2)
        self._touch_sim: bool = self.setting_value("sw-touch-sim", "0") in {"1", "on"}
        if hasattr(self, "_touch_controller"):
            self._touch_controller.state.enabled = self._touch_sim
        self.responsive_state: Any = None
        self.toolbar.home_btn.clicked.connect(lambda _c=False: self.open_start_screen(page="home"))
        if hasattr(self.toolbar, "mobile_home_btn"):
            self.toolbar.mobile_home_btn.clicked.connect(
                lambda _c=False: self.open_start_screen(page="home")
            )
        if hasattr(self.toolbar, "mobile_commands_btn"):
            self.toolbar.mobile_commands_btn.clicked.connect(
                lambda _c=False: (
                    self._ribbon_ctl._open_palette()
                    if self._ribbon_ctl is not None
                    else None
                )
            )
        self.system_menu: SystemMenuHandle = build_system_menu_bar(self)
        if sys.platform != "darwin" and self.menubar_always_visible():
            mb = self.window.menuBar()
            if mb is not None:
                mb.setVisible(True)
        self._apply_author_to_runtime(self.get_author_name())
        self._app_shortcuts: dict[str, QShortcut] = {}
        for sequence, slot in (
            ("Ctrl+O", self.open_docx),
            ("Ctrl+S", self.save_docx),
            ("Ctrl+Shift+S", self.save_docx_as),
            ("Ctrl+P", self.print_document),
            ("Ctrl+N", self.new_document),
            # OOXML's second file/find keys: each fires the same
            # flow as the chord it parallels, so they ride this list and the
            # Ctrl+F find bar rides its own attribute below.
            ("Ctrl+Alt+F2", self.open_docx),
            ("Alt+Shift+F2", self.save_docx),
            ("Alt+F2", self.save_docx_as),
            ("Ctrl+Alt+I", self.print_document),
            ("Shift+F4", self.open_find),
            # OOXML's Strikethrough chord: ``Ctrl+Shift+X`` toggles the
            # character's strike.
            ("Ctrl+Shift+X", lambda: self.toggle_style("strikethrough")),
            # The Ctrl+/ keyboard-shortcut sheet - the chord its own
            # Application group already documents (ui/shortcuts_cheatsheet).
            ("Ctrl+/", self.open_shortcuts_cheatsheet),
        ):
            shortcut = QShortcut(QKeySequence(sequence), self.window)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(slot)
            self._app_shortcuts[sequence] = shortcut
        # The status-bar zoom chords (OOXML's Ctrl+Plus / Ctrl+Minus): each one
        # steps by the same ``behavior.zoom_step`` as the − / + buttons.s.
        for key, slot in (
            ("Ctrl++", lambda: self._zoom_click("+")),
            ("Ctrl+-", lambda: self._zoom_click("−")),
        ):
            zoom_chord = QShortcut(QKeySequence(key), self.window)
            zoom_chord.setContext(Qt.ShortcutContext.WindowShortcut)
            zoom_chord.activated.connect(slot)
            self._app_shortcuts[key] = zoom_chord

        # Ctrl+H (the native Find and Replace) joins the same map.
        self._app_shortcuts["Ctrl+H"] = self._shortcut_h

        # initial view state
        spacing = (
            opts.grid_spacing_px
            if opts.grid_spacing_px is not None
            else self.config.behavior.grid_spacing_px
        )
        self.view.layer.set_grid_spacing(spacing)
        self.view.layer.set_show_grid(opts.grid)
        self.view.layer.set_snap_to_grid(opts.snap_to_grid)
        self.view.layer.set_show_formatting_marks(opts.formatting_marks)

        self.show_h_ruler = not readonly and opts.ruler
        self.show_v_ruler = not readonly and opts.vertical_ruler
        self._apply_ruler_visibility()
        self.show_toolbar = not readonly and opts.toolbar
        self.toolbar.setVisible(self.show_toolbar)
        self.statusbar.setVisible(opts.status_bar)

        # OPTION B - the drawer body (entry walk + row build over the whole
        # document) measured ~1.4s of a 707-page hit mount, all of it between
        # ``__init__`` and the first frame. The dock STATE is written right
        # here (window geometry and the resize/collapse logic read it), but the
        # BODY waits for the next idle turn; every later open - user click,
        # menu, test - still goes through the synchronous ``set_outline_open``.
        self._set_pane_open(self.outline, opts.outline)
        if opts.outline:
            QTimer.singleShot(0, self._open_outline_deferred)
        self._set_pane_open(self.inspector, False)
        self.set_review_open(opts.review_pane)

        if opts.zoom is not None:
            self.view.layer.set_zoom(opts.zoom)
        else:
            # Charter feedback #1: open at 100% like OOXML (not fit-width).
            # fit-width stays available as an explicit command.
            self.view.layer.set_zoom(1.0)

        if hasattr(self, "_caret_glide"):
            self._clear_caret_glide(restore=False)
        self.refresh_ruler()
        self.refresh_vruler()
        self._resync_selected_object_overlays(scroll_only=True)
        if self._layout_complete:
            # The full-document word count is a whole-doc scan (~260ms on a
            # 707-page file). A progressive mount hasn't laid the body out yet,
            # so the count would be wrong anyway and pure cost before first
            # paint; _finish_progressive_refreshes re-runs status on completion.
            self.refresh_status(cold_open=True)
        else:
            # Seed the page readout without running the word walk: cold mounts
            # show provisional progress and warm cached mounts show their full
            # cached count with a refreshing marker.
            self.page_item.setText(self._footer_text(len(self.tree.pages)))
        if opts.ribbon_collapsed:
            self.toolbar.set_collapsed(True)

        # Ribbon context and custom commands
        self._ribbon_ctx = self.ribbon_context()
        for command in commands:
            self.register_command(command)
        self._resolve_bindings()

        # Contextual floating toolbars. The ribbon context must already exist;
        # readonly mode never builds one, so ``refresh_context_toolbars`` does
        # nothing.
        from solidwriting.ui.floating_toolbars import register_context_toolbars

        self._context_toolbars = register_context_toolbars(self)

        # responsive reflow
        # Responsive thresholds are WINDOW-level: the central
        # root shrinks by the outline dock's width when the pane opens, so
        # feeding root.width() here built a feedback loop (open -> root 930 <
        # COLLAPSE_ON -> close -> 1200 >= COLLAPSE_OFF -> open -> ...).
        self._apply_platform_chrome()
        self.apply_responsive(float(self.window.width() or COMPACT_OFF))

        # ready
        # PROGRESSIVE LAYOUT - "ready" keeps meaning "the document is COMPLETELY
        # laid out". The synchronous path (default, and what every test and the
        # progressive mount defers it to _finish_progressive_layout, which runs
        # after the first paint so the prefix tree is actually visible.
        if self._layout_complete:
            self._fire_ready()
        else:
            QTimer.singleShot(
                PROGRESSIVE_FIRST_PAINT_DELAY_MS, self._finish_progressive_layout
            )

    # ------------------------------------------------------------------
    # small chrome helpers
    # ------------------------------------------------------------------

    def show_window(self, width: int = 1440, height: int = 900) -> None:
        """Show the shell and hand the keyboard to the canvas (no first click).

        ``__main__`` calls this after mounting: a fresh window otherwise opens
        with focus nowhere, and the first keystroke does nothing until the user
        clicks the document area.
        """
        if self.platform_profile.is_mobile:
            self._set_narrow_chrome_policy(True)
            app = QApplication.instance()
            screen = app.primaryScreen() if isinstance(app, QApplication) else None
            if screen is not None:
                avail = screen.availableGeometry()
                if avail.width() > 0 and avail.height() > 0:
                    self.window.resize(avail.width(), avail.height())
            self.window.show()
        else:
            self.window.resize(width, height)
            self.window.show()
            self._clamp_window_to_screen(width, height)
        self.view.setFocus()

    def _clamp_window_to_screen(self, width: int, height: int) -> None:
        """Keep the window frame inside the active screen's available area."""
        app = QApplication.instance()
        screen = app.primaryScreen() if isinstance(app, QApplication) else None
        if screen is None:
            return
        avail = screen.availableGeometry()
        if avail.width() <= 0 or avail.height() <= 0:
            return
        frame = self.window.frameGeometry()
        extra_w = max(0, frame.width() - self.window.width())
        extra_h = max(0, frame.height() - self.window.height())
        target_w = max(1, min(width, avail.width() - extra_w))
        target_h = max(1, min(height, avail.height() - extra_h))
        if self.window.width() != target_w or self.window.height() != target_h:
            self.window.resize(target_w, target_h)
        x = avail.x() + max(0, (avail.width() - target_w - extra_w) // 2)
        y = avail.y() + max(0, (avail.height() - target_h - extra_h) // 2)
        self.window.move(x, y)
        frame = self.window.frameGeometry()
        if frame.left() < avail.left():
            self.window.move(self.window.x() + avail.left() - frame.left(), self.window.y())
        if frame.top() < avail.top():
            self.window.move(self.window.x(), self.window.y() + avail.top() - frame.top())
        frame = self.window.frameGeometry()
        if frame.right() > avail.right():
            self.window.move(self.window.x() + avail.right() - frame.right(), self.window.y())
        if frame.bottom() > avail.bottom():
            self.window.move(self.window.x(), self.window.y() + avail.bottom() - frame.bottom())

    def maybe_show_first_run_notice(self) -> Any:
        """Show the non-blocking first-run information card when unseen."""
        from solidwriting.ui.first_run_notice import maybe_show_first_run_notice

        dialog = maybe_show_first_run_notice(self.window)
        self._first_run_dialog = dialog
        return dialog

    def export_diagnostics(self, paths: list[Any] | None = None) -> Any:
        """Open the preview dialog for redacted local diagnostics export."""
        from solidwriting.ui.diagnostics_dialog import open_diagnostics_preview_dialog

        dialog = open_diagnostics_preview_dialog(self.window, paths=paths)
        self._diagnostics_dialog = dialog
        dialog.show()
        return dialog

    def _status_toggle_button(self, label: str, title: str) -> QToolButton:
        button = QToolButton(self.statusbar)
        button.setText(label)
        button.setToolTip(title)
        button.setAccessibleName(title)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return button

    def _status_button(self, label: str, title: str) -> QToolButton:
        button = QToolButton(self.statusbar)
        button.setText(label)
        button.setToolTip(title)
        button.setAccessibleName(title)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.clicked.connect(
            lambda _checked=False, step_label=label: self._zoom_click(step_label)
        )
        return button

    def _zoom_click(self, label: str) -> None:
        step = self.config.behavior.zoom_step
        base = (
            self._zoom_anim_target
            if self._zoom_anim_target is not None
            else self.view.layer.get_zoom()
        )
        self.apply_zoom_request(base / step if label == "−" else base * step)

    def _on_zoom_slider(self, pct: int) -> None:
        """The status-bar slider maps its 50-300 percent range onto the zoom."""
        self.apply_zoom_request(pct / 100.0)

    def _header_button(self, label: str) -> QToolButton:
        button = QToolButton(self.toolbar.header_review)
        button.setText(label)
        button.setAccessibleName(label)
        button.setObjectName("sw-header-btn")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.clicked.connect(
            lambda _checked=False, name=label: self._toggle_pane(name.lower())
        )
        self.toolbar.header_layout.addWidget(button)
        return button

    def _on_find_closed(self) -> None:
        self.view.setFocus()

    def _no_focus_chrome(self) -> None:
        """Keep every ribbon combo and its popup out of Qt's focus chain.

        The font, size, style and mode combos are the only chrome that would
        otherwise take the keyboard away from the PaintView on a click: a
        QComboBox with the default policy moves focus off the view, so the NEXT
        keystroke lands in the combo and is swallowed instead of typing into the
        document. The popup's own QListView takes focus the same way, so it is
        stripped too. Every ribbon button already drops itself from the focus
        chain with ``setFocusPolicy(NoFocus)``; removing the combos and their
        popups from the focus chain gives them the same keyboard behavior.
        """
        for combo in self._focus_combos():
            combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            popup = combo.view()
            if popup is not None:
                popup.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            for edit in combo.findChildren(QLineEdit):
                edit.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                edit.installEventFilter(self)
            # The popup is Qt-parented to the combo, so a click that lands on an
            # item releases on the combo itself: installing the filter here lets
            # the MouseButtonRelease branch hand the keyboard back to the view.
            combo.installEventFilter(self)

    def _focus_combos(self) -> list[QComboBox]:
        """The ribbon's font/size/style/mode combos - the only chrome that would
        otherwise take Qt keyboard focus away from the PaintView on a click.

        A QComboBox with the default policy moves focus off the view, and the
        NEXT keystroke goes to the chrome and is swallowed. The ribbon keeps
        these out of the focus chain instead of handing focus back afterwards.

        No visibility filter: this runs from ``build_ribbon`` before the window
        is shown, when nothing is visible yet, so filtering on ``isVisible``
        would silently skip every combo and leave the popups focusable.
        """
        return list(self.toolbar.findChildren(QComboBox))

    def _set_search_query(self, query: str) -> None:
        self.runtime.search_query = query or None

    def _toggle_pane(self, name: str) -> None:
        if name == "inspector":
            self.set_inspector_open(self.inspector.isHidden())
        else:
            self.set_review_open(self.review.isHidden())

    def _dock(
        self, token: str, title: str, area: Qt.DockWidgetArea
    ) -> QDockWidget:
        dock = QDockWidget(title, self.pane_window)
        dock.setObjectName(f"sw-{token}-dock")
        container = QWidget(dock)
        container.setObjectName(f"sw-{token}")
        dock.setWidget(container)
        # The pane content is built later and can carry a very wide size hint
        # (an outline of long headings reaches ~1900px). With no stylesheet to
        # pin the width, that hint would drag the dock to its maximum. Tell the
        # dock to IGNORE the container's size hint so the clamp below governs
        # the width and a manual drag still lands inside it.
        container.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        dock.setTitleBarWidget(QWidget(dock))  # the panes own their headers
        dock.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetMovable
        )
        # width is applied on first open by ``_size_pane_once``.
        _default_w, min_w, max_w = PANE_WIDTHS[token]
        dock.setMinimumWidth(min_w)
        dock.setMaximumWidth(max_w)
        dock.setVisible(False)
        return dock

    def _size_pane_once(self, dock: QDockWidget) -> None:
        token = dock.objectName().removeprefix("sw-").removesuffix("-dock")
        spec = PANE_WIDTHS.get(token)
        if spec is None or token in self._pane_sized:
            return
        self._pane_sized.add(token)
        self.pane_window.resizeDocks([dock], [spec[0]], Qt.Orientation.Horizontal)

    def _dock_inner_pane(self, dock: QDockWidget) -> QWidget | None:
        container = dock.widget()
        if container is None:
            return None
        lay = container.layout()
        if lay is not None and lay.count() > 0:
            item = lay.itemAt(0)
            if item is not None and item.widget() is not None:
                return item.widget()
        return getattr(container, "body", None)

    def _unpin_dock(self, dock: QDockWidget, token: str) -> None:
        container = dock.widget()
        if container is not None and shiboken6.isValid(container):
            lay = container.layout()
            if lay is not None:
                lay.setSizeConstraint(QLayout.SizeConstraint.SetDefaultConstraint)
            container.setMinimumWidth(0)
            container.setMaximumWidth(16777215)
        inner = self._dock_inner_pane(dock)
        if inner is not None and shiboken6.isValid(inner):
            inner.setMinimumWidth(0)
            inner.setMaximumWidth(16777215)
        spec = PANE_WIDTHS.get(token)
        if spec is not None and shiboken6.isValid(dock):
            dock.setMinimumWidth(spec[1])
            dock.setMaximumWidth(spec[2])

    def _set_pane_open(
        self, dock: QDockWidget, open_: bool, *, immediate: bool = False
    ) -> None:
        from solidwriting.ui.smooth_motion import DisplayClockAnimation

        token = dock.objectName().removeprefix("sw-").removesuffix("-dock")
        prev_anim = self._pane_anims.pop(token, None)
        was_animating = prev_anim is not None
        if prev_anim is not None:
            prev_anim.stop()
        was_open = dock.isVisible()
        spec_opt = PANE_WIDTHS.get(token)
        # Preserve genuine manual splitter resizes when closing from a settled
        # open state, NEVER overwriting with mid-animation or shrinking widths.
        if not open_ and was_open and not was_animating and spec_opt is not None:
            cur_target = self._pane_target_widths.get(token, spec_opt[0])
            actual_w = dock.width()
            if actual_w >= spec_opt[1] and abs(actual_w - cur_target) >= 6:
                self._pane_target_widths[token] = min(spec_opt[2], actual_w)

        target_w = (
            max(spec_opt[1], min(spec_opt[2], self._pane_target_widths.get(token, spec_opt[0])))
            if spec_opt is not None
            else 280
        )
        if spec_opt is not None:
            self._pane_target_widths[token] = target_w

        def _finalize_open_state() -> None:
            self._pane_animating = False
            self._pane_syncing = True
            try:
                self._unpin_dock(dock, token)
                dock.setVisible(bool(open_))
                if open_ and spec_opt is not None:
                    self._pane_sized.add(token)
                    self.pane_window.resizeDocks([dock], [target_w], Qt.Orientation.Horizontal)
                elif open_:
                    self._size_pane_once(dock)
                self.view.layer.refresh_layout()
                self.refresh_ruler()
                self.refresh_vruler()
                self._resync_selected_object_overlays()
                if self.auto_fit:
                    self.apply_fit_width()
                    if not open_:
                        QTimer.singleShot(0, self._safe_fit_width)
            finally:
                self._pane_syncing = False

        dock.setProperty("open", bool(open_))
        inner = dock.widget()
        if inner is not None:
            inner.setProperty("open", bool(open_))

        can_animate = (
            not immediate
            and spec_opt is not None
            and self.setting_value("sw-animations", "on") != "off"
            and QApplication.platformName() != "offscreen"
            and self.window.isVisible()
            and was_open != bool(open_)
        )
        if not can_animate:
            _finalize_open_state()
            return

        # Clip-reveal slide at the display's native refresh rate (60-1000 Hz):
        # pin the inner pane to its settled width so children never reflow or
        # squash while the outer dock sweeps smoothly from start_w to end_w.
        start_w = max(1, dock.width()) if was_open else 1
        end_w = target_w if open_ else 0
        clip_w = max(target_w, start_w)
        inner_pane = self._dock_inner_pane(dock)
        self._pane_animating = True
        self._pane_syncing = True
        try:
            if inner is not None and shiboken6.isValid(inner):
                lay = inner.layout()
                if lay is not None:
                    lay.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
                inner.setMinimumWidth(0)
                inner.setMaximumWidth(16777215)
            if inner_pane is not None and shiboken6.isValid(inner_pane):
                inner_pane.setMinimumWidth(clip_w)
                inner_pane.setMaximumWidth(clip_w)
            dock.setMinimumWidth(start_w)
            dock.setMaximumWidth(start_w)
            if open_:
                dock.setVisible(True)
            self.pane_window.resizeDocks([dock], [start_w], Qt.Orientation.Horizontal)
        finally:
            self._pane_syncing = False

        last_w = start_w
        anim = DisplayClockAnimation(self.window, target=self.window, easing="out_quart")
        anim.setStartValue(float(start_w))
        anim.setEndValue(float(end_w))
        anim.setDuration(210 if open_ else 175)

        def _step(val: float) -> None:
            nonlocal last_w
            if not shiboken6.isValid(dock):
                return
            w = max(1 if open_ else 0, int(round(val)))
            if w == last_w:
                return
            last_w = w
            clamped_w = max(1, w)
            dock.setMinimumWidth(clamped_w)
            dock.setMaximumWidth(clamped_w)
            self.pane_window.resizeDocks([dock], [clamped_w], Qt.Orientation.Horizontal)

        def _done() -> None:
            self._pane_anims.pop(token, None)
            if not shiboken6.isValid(dock):
                self._pane_animating = False
                return
            _finalize_open_state()

        anim.valueChanged.connect(_step)
        anim.finished.connect(_done)
        self._pane_anims[token] = anim
        anim.start(defer_first_frame=bool(open_))

    # ------------------------------------------------------------------
    # public chrome verbs
    # ------------------------------------------------------------------

    @property
    def document(self) -> Document:
        """The live document."""
        return self.runtime.doc

    def _release_document_caches(self) -> None:
        """Drop references to the outgoing model and its layout/measure caches.

        Called on document replacement and teardown. Process-global tree/page
        caches keep strong references by identity, so leaving them populated
        retained a large outgoing document (tree, line boxes, merged index and
        raster-adjacent state) after the replacement document was on screen.
        """
        tree = getattr(self, "tree", None)
        old_pages = len(tree.pages) if tree is not None else 0
        old_doc = getattr(getattr(self, "runtime", None), "doc", None)
        old_blocks = len(old_doc.blocks) if isinstance(old_doc, Document) else 0
        self._cancel_wc_scan()
        self._wc_timer.stop()
        self._wc_cache = {}
        self._wc_doc = None
        self._wc_totals = None
        self._wc_chars_no_spaces = 0
        self._wc_exact_doc = None
        self._wc_block_count = -1
        self._pass_doc = None
        self._sections_cache = None
        self._sel_rects_source = None
        self._fmt_memo = None
        self._last_caret_rect = None
        self._caret_page_hint = None
        self._text_preview_source = None
        self._text_preview_tree = None
        self._text_preview_key = None
        self._caret_split = None
        self._pending_dirty_ids.clear()
        self._pending_dirty_indices.clear()
        self._pending_final_tree = None
        self._proofing_specs = ()
        persist_timer = getattr(self, "_persist_timer", None)
        if persist_timer is not None:
            persist_timer.stop()
        cold_timer = getattr(self, "_cold_restart_timer", None)
        if cold_timer is not None:
            cold_timer.stop()
        search = getattr(self, "_search", None)
        if search is not None:
            search.search_clear()
        undo_stack = getattr(self, "_meshranium_undo_stack", None)
        if isinstance(undo_stack, list):
            undo_stack.clear()
        view = getattr(self, "view", None)
        layer = getattr(view, "layer", None) if view is not None else None
        if layer is not None and hasattr(layer, "release_document_caches"):
            layer.release_document_caches()
        navigator = getattr(self, "_navigator", None)
        if navigator is not None:
            # NavigatorPane memoizes the document it last built its outline
            # for even while its drawer is closed; release that reference.
            if hasattr(navigator, "_entries_doc"):
                navigator._entries_doc = None
            if hasattr(navigator, "_entries"):
                navigator._entries = []
        clear_geometry_caches()
        from solidwriting.ui.qt_canvas import clear_qt_measurement_caches

        clear_qt_measurement_caches()
        pdf_ctx = _PDF_MEASURE_CTX
        if pdf_ctx is not None:
            widths = getattr(pdf_ctx, "_widths", None)
            if isinstance(widths, dict):
                widths.clear()
        if old_pages > 32 or old_blocks > 256:
            # A document beyond a handful of pages owns process-global text
            # analysis/line caches keyed by its strings; release them together
            # with the document instead of letting them linger beside the new
            # one. Small replacements keep their warm caches.
            from unified_libs.textprep import layout_core

            layout_core.clear_cache(preserve_prepared=False)
        else:
            clear_measurement_caches_if_oversized()

    def replace_document(self, doc: Document) -> None:
        if getattr(self, "_read_mode_active", False):
            self.toggle_read_mode(False)
        self._document_open = True
        # Cancel any in-flight progressive pass and reset async reflow flags
        # before swapping documents. Switching from a large document to a small
        # or blank document must not leave the old pass, timers, or async_reflow
        # armed and make _seam_relayout return early without laying out the new
        # document.
        self._cancel_progressive_pass()
        self._cold_restart_timer.stop()
        if self._persist_timer is not None:
            self._persist_timer.stop()
        self._layout_complete = True
        self._progressive_final = False
        self._pending_final_tree = None
        self._async_reflow = False
        self._tree_partial = False
        self._install_chain_pending = False
        self._pass_start_pending = False
        self._dirty_hints_structural = False
        self._cache_tree_installed = False
        # - engine.reset BEFORE the swap (the id-collision reason above)
        # 's editor.destroy is the teardown block that follows here.
        old_document = self.runtime.doc
        old_tree = getattr(self, "tree", None)
        old_blocks = len(old_document.blocks) if isinstance(old_document, Document) else 0
        old_pages = len(old_tree.pages) if old_tree is not None else 0
        if self._recovery is not None:
            self._recovery.reset_document(doc)
        if old_document is not doc:
            release_document_caches(old_document, environment=self._cache_env)
        self._release_document_caches()
        self._clean_doc = doc
        self._clean_review = None
        self._doc_dirty = False
        self._autosave_timer.stop()
        with self._engine_cache_lock:
            self._engine_cache_generation += 1
            self._engine_cache_load = None
            self._engine_cache_tiers = None
            self._engine_cache_from_disk = False
        self.engine.reset()
        # The incoming document invalidates any open windowed-mount store
        # (its pages describe the OUTGOING document) - both branches below
        # replace the tree, so fills end now.
        self._close_page_store()
        self._drop_text_preview()
        if self.object_frame.is_cropping():
            self._exit_crop_mode(False)  # the crop session belongs to the OLD doc
        self.runtime.replace_document(doc)
        self._clean_review = self.runtime.review
        if self._recovery is not None:
            self._recovery.reset_review(self.runtime.review)
        self._proofing_specs = ()
        # Media bytes and decoded QImages belong to the outgoing document;
        # keep only sources the incoming document still references.
        if registered_images():
            from solidwriting.formats.export_images import collect_image_srcs

            prune_images(collect_image_srcs(doc))
        if len(doc.blocks) > PROGRESSIVE_LAYOUT_BLOCKS:
            # PROGRESSIVE REPLACE - the same contract as a progressive mount,
            # applied to File/Open + drag-drop (schema sample: a sync swap froze the
            # shell for ~43s). The first PROGRESSIVE_LAYOUT_BLOCKS blocks lay
            # out synchronously (~0.17s) so the window paints immediately;
            # _finish_progressive_layout then resumes the full pass in ~20ms
            # slices off the event loop. Small docs (every test, the sweep)
            # stay on the synchronous seam - the tree is complete when this
            # returns. An edit during the pass falls back to the sync path
            # exactly like a progressive mount does.
            self._layout_complete = False
            self._progressive_final = False
            self._pending_final_tree = None
            self._async_reflow = False
            # a File/Open can land while a previous doc's install
            # chain is mid-flight: the incoming document starts a fresh
            # progressive run, so the old gap marker must not survive into it.
            self._install_chain_pending = False
            # a deferred pass start from the outgoing document must
            # not fire against the incoming one (the callback also guards, but
            # clearing here keeps the routing state truthful).
            self._pass_start_pending = False
            # dirty hints describe the OUTGOING document's blocks.
            self._pending_dirty_ids.clear()
            self._pending_dirty_indices.clear()
            self._dirty_hints_structural = False
            # The incoming document is laid out from a prefix; nothing here has
            # consulted the page store for it, so the tree on screen is NOT the
            # store's and the warm-pass shortcuts must not apply to it.
            self._cache_tree_installed = False
            self._layout_doc_revision += 1
            self._layout_source = "cold"
            self._layout_abandon_reason = None
            self._progressive_failed = False
            # Persisted ENGINE caches belong to the outgoing document: drop
            # them (a reader still holding that payload discards it, see the
            # identity check) and start one for the incoming document - on
            # the next event-loop turn, so the replace itself stays free of
            # the read's GIL hold (see _start_engine_cache_read).
            QTimer.singleShot(0, self._start_engine_cache_read)
            self.tree = self.engine.layout(
                replace(doc, blocks=tuple(doc.blocks[:PROGRESSIVE_LAYOUT_BLOCKS]))
            )
            # same seed-prefix rule as the mount - the full pass must
            # interleave measure and flow, not adopt a truncated prior pass.
            self.engine.drop_flow_cache()
            self._tree_partial = True
            self._pass_structural = False
            self.view.layer.set_tree(self.tree)
            self.view.layer.set_watermark(doc.watermark)
            QTimer.singleShot(
                PROGRESSIVE_FIRST_PAINT_DELAY_MS, self._finish_progressive_layout
            )
        else:
            self._seam_relayout(doc)  # the editor's tree plus the paint tree

        # Release outgoing large document graphs and restore GC thresholds
        # so RSS drops right away when leaving a large file for a smaller one.
        del old_document
        del old_tree
        pending_gc = self._pending_pass_gc
        if pending_gc is not None:
            gc.set_threshold(*pending_gc)
            self._pending_pass_gc = None
        if (old_blocks >= 500 or old_pages >= 20) and self._gc_deep_is_affordable():
            gc.collect()
            self._gc_deep_done = True

        # --- what a fresh mount has that this shell still carries ------------
        self._selected_object = None
        self._co_selected = []
        self.object_frame.hide()
        self.refresh_multi_select_overlay()
        self._clear_caret_glide(restore=False)
        self._seam_refresh_selection_visuals(self.runtime.state())  # rects + caret off
        self.view.layer.set_search_rects(())  # the find bar's old matches die here
        self.decoration_specs = ()  # a fresh editor loses set_decorations
        self._seam_refresh_decorations()
        self._seam_refresh_review_decorations()  # empty review ⇒ empty overlay
        self.schedule_context_toolbars()  # the floating bars follow the new doc
        self._sync_object_overlays()
        QTimer.singleShot(0, self._position_chart_and_diagram_overlays)
        # - the outgoing document's in-place save target dies with it
        # (``open_docx`` re-sets it for the incoming file right after this).
        self._save_path = None
        self._save_format = None

        self.refresh_outline()
        self.refresh_status(cold_open=True)
        self._emit_layout_status()
        self.refresh_ruler()
        self.refresh_vruler()
        self._resync_selected_object_overlays(scroll_only=True)

    def set_doc_title(self, name: str) -> None:
        """The opened file's name becomes the document title."""
        title = re.sub(r"\.[^.]+$", "", name).strip() or name
        self._container.set_doc_title(title)
        self.refresh_title_status()

    def _apply_band_edit_bar_theme(self, theme: ThemeName) -> None:
        from solidwriting.ui.ui_tokens import tokens_for

        resolved = resolve_theme_name(theme)
        tok = tokens_for(resolved)
        self.band_edit_bar.setPalette(build_palette(resolved))
        self.band_edit_bar.setStyleSheet(
            f"QWidget#sw-band-edit-bar {{ background: {tok.surface_window}; "
            f"color: {tok.ink_primary}; border-bottom: 1px solid {tok.border_strong}; }}"
            f"QWidget#sw-band-edit-bar QLabel {{ color: {tok.ink_primary}; "
            "background: transparent; }"
            f"QToolButton#sw-band-edit-switch {{ background: {tok.surface_card}; "
            f"color: {tok.ink_primary}; border: 1px solid {tok.border_strong}; "
            "border-radius: 5px; padding: 4px 10px; font-weight: 500; }"
            f"QToolButton#sw-band-edit-switch:hover {{ background: {tok.surface_hover}; "
            f"border-color: {tok.accent_fill}; }}"
            f"QToolButton#sw-band-edit-close {{ background: {tok.accent_fill}; "
            f"color: {tok.accent_ink}; border: 1px solid {tok.accent_fill}; "
            "border-radius: 5px; padding: 4px 12px; font-weight: 600; }"
            f"QToolButton#sw-band-edit-close:hover {{ background: {tok.accent_hover_fill}; "
            f"border-color: {tok.accent_hover_fill}; }}"
        )
        pin_text_ink_deep(self.band_edit_bar, theme=resolved)

    def _apply_header_export_theme(self, theme: ThemeName) -> None:
        from solidwriting.ui.ui_tokens import tokens_for

        resolved = resolve_theme_name(theme)
        tok = tokens_for(resolved)
        self.header_export_btn.setStyleSheet(
            f"QPushButton#sw-header-export {{ background: {tok.surface_subtle}; "
            f"color: {tok.ink_primary}; border: 1px solid {tok.border_strong}; "
            "border-radius: 5px; padding: 2px 10px; font-weight: 600; }"
            f"QPushButton#sw-header-export:hover {{ background: {tok.surface_hover}; "
            f"border-color: {tok.accent_fill}; }}"
            f"QPushButton#sw-header-export:pressed {{ background: {tok.accent_subtle}; "
            f"color: {tok.accent_text}; border-color: {tok.accent_fill}; }}"
        )
        mode_qss = (
            f"QComboBox#sw-mode-select {{ background: {tok.surface_card}; "
            f"color: {tok.ink_primary}; border: 1px solid {tok.border_subtle}; "
            "border-radius: 5px; padding: 2px 10px; min-height: 22px; font-weight: 500; }"
            f"QComboBox#sw-mode-select:hover {{ background: {tok.surface_hover}; "
            f"border-color: {tok.border_strong}; }}"
            f"QComboBox#sw-mode-select QAbstractItemView {{ background: {tok.surface_card}; "
            f"color: {tok.ink_primary}; border: 1px solid {tok.border_strong}; "
            f"selection-background-color: {tok.accent_subtle}; "
            f"selection-color: {tok.accent_text}; }}"
        )
        self.mode_select.setStyleSheet(mode_qss)
        hdr_btn_qss = (
            f"QToolButton#sw-header-btn {{ background: {tok.surface_subtle}; "
            f"color: {tok.ink_primary}; border: 1px solid {tok.border_subtle}; "
            "border-radius: 5px; padding: 2px 9px; font-weight: 500; }"
            f"QToolButton#sw-header-btn:hover {{ background: {tok.surface_hover}; "
            f"border-color: {tok.border_strong}; }}"
            f"QToolButton#sw-header-btn:pressed {{ background: {tok.accent_subtle}; "
            f"color: {tok.accent_text}; border-color: {tok.accent_fill}; }}"
        )
        for hbtn in (self.inspector_btn, self.review_btn):
            hbtn.setStyleSheet(hdr_btn_qss)

    def has_open_document(self) -> bool:
        """Whether the shell currently has an open document to display or save."""
        return bool(getattr(self, "_document_open", True))

    def refresh_title_status(self) -> None:
        from solidwriting.ui.i18n import tl

        if not self.has_open_document():
            self.toolbar.title_status_label.setText("SolidWriting")
            self.window.setWindowTitle("SolidWriting")
            return
        title = (self.active_document_title() or "").strip() or tl("Untitled")
        self.toolbar.title_status_label.setText(
            f"{title} - {self.document_save_status_text()}"
        )
        self.window.setWindowTitle(f"{title} - SolidWriting")

    def _open_title_search(self) -> None:
        ctl = self._ribbon_ctl
        if ctl is None:
            return
        query = self.toolbar.title_search.text().strip()
        ctl._open_palette(query)

    def doc_base_name(self) -> str:
        title = self._container.get_doc_title()
        return re.sub(r'[\\/:*?"<>|]+', "_", title).strip() or "document"

    # ------------------------------------------------------------------
    # Link hover card (replaces the old title/tooltip mashup)
    # ------------------------------------------------------------------

    def _set_link_hover(self, href: str | None) -> None:
        """Show/refresh/hide the anchored link card (``None`` = leave).

        The card is created lazily on the first hover and lives on the view
        viewport; ``_last_mouse`` already tracks the pointer for us.
        """
        if self._torn_down:
            return
        if href is None:
            if self._link_card is not None:
                self._link_card.clear()
            return
        if self._link_card is None:
            self._link_card = LinkHoverCard(self.view.viewport())
        x, y = self._last_mouse
        self._link_card.set_link(href, x, y)

    # ------------------------------------------------------------------
    # View row at all; the underlying toggles are all implemented and shared)
    # ------------------------------------------------------------------

    def set_theme(self, theme: ThemeName) -> None:
        """Apply a Light/Dark choice to the whole running shell live.

        The application and window palettes move through
        :func:`solidwriting.ui.native_theme.apply_native_theme` and
        :func:`solidwriting.ui.native_theme.build_palette`, which restyles the whole subtree -
        ribbon, status bar, docks, header and work area at once. The two widget groups built
        at mount for the theme's own sake follow too: the find bar
        (:meth:`FindBar.apply_theme`) and the page-gutter troughs. The paint view repaints
        """
        theme = resolve_theme_name(theme)
        if theme == self.theme_name:
            return
        self.theme_name = theme
        # - the palettes replace the two window sheets.
        app = QApplication.instance()
        if isinstance(app, QApplication):
            apply_native_theme(app, theme)
        self.window.setPalette(build_palette(theme))
        canvas = canvas_theme_for(theme)
        gutter = palette_with(theme, {QPalette.ColorRole.Window: canvas.canvas_background})
        self.view.setPalette(gutter)
        self.ruler.setPalette(gutter)
        self.vruler.setPalette(gutter)
        popup = getattr(self, "_meshranium_consent_popup", None)
        if popup is not None and shiboken6.isValid(popup):
            popup.apply_theme(theme)
        self.view.set_theme(canvas)
        self._apply_screen_paper()
        self._apply_high_contrast()
        if hasattr(self, "_caret_glide"):
            self._caret_glide.set_color(self.view.theme.caret)
        rib = getattr(self, "_ribbon_ctl", None)
        fsel = getattr(rib, "_font_select", None)
        if fsel is not None and hasattr(fsel, "apply_theme"):
            tok_f = tokens_for(theme)
            fsel.apply_theme(
                bg=tok_f.surface_card,
                fg=tok_f.ink_primary,
                muted=tok_f.ink_muted,
                border=tok_f.border_subtle,
                sel_bg=tok_f.accent_subtle,
                sel_fg=tok_f.ink_primary,
                scroll_track=tok_f.surface_subtle,
                scroll_thumb=tok_f.border_strong,
            )
        if self._backstage is not None:
            self._backstage.apply_theme(theme)
        self.ruler_corner.set_ruler_theme(canvas.ruler)
        self.ruler.set_ruler_theme(canvas.ruler)
        self.vruler.set_ruler_theme(canvas.ruler)
        self.find_bar.apply_theme(theme)  # the themed pill
        if hasattr(self, "_caret_glide"):
            self._caret_glide.set_color(tokens_for(theme).accent_fill)
        flyout = getattr(self, "_layout_flyout", None)
        if flyout is not None:
            flyout.apply_theme(theme)
        hud = getattr(self, "_dimension_hud", None)
        if hud is not None:
            hud.apply_theme(theme)
        insp = getattr(self, "_object_inspector", None)
        if insp is not None:
            insp.apply_theme(theme)
        pane = getattr(self, "_selection_pane", None)
        if pane is not None:
            pane.apply_theme(theme)
        self.toolbar.set_theme(theme)  # the open tab's face moves with it
        self._apply_band_edit_bar_theme(theme)
        self._apply_header_export_theme(theme)
        self.header_export_btn.setFixedHeight(24)
        self._apply_scrollbar_theme(theme)
        # A control the pointer is sitting on holds the PREVIOUS theme's hover
        # ground, so unwind it after the strips are re-themed and before the
        # label ink is re-pinned.
        install_hover_deep(self.window, theme)
        # A pinned control stopped inheriting, so every one of them is moved
        # to the fresh app palette here - otherwise the switch would repaint
        # the chrome but leave the buttons on the theme they were mounted with.
        pin_text_ink_deep(self.window)
        # The same defect, icon half: a QIcon keeps the stroke colour baked
        # into its pixmap, so a magnifier drawn for Light stays dark on the
        # Dark face. Every icon drawn through ``set_control_icon`` knows its
        # source markup and is redrawn from the fresh palette.
        refresh_icons_deep(self.window)
        # The same defect, sheet half: a swatch's colour is baked into the
        # label's OWN stylesheet
        # so no palette pass above can move it. The gallery is asked directly,
        # which re-sheets rather than rebuilds - the cards are data about the
        # document, and only the ground they sit on changed.
        if self._ribbon_ctl is not None:
            self._ribbon_ctl.retheme_style_gallery()
            if hasattr(self._ribbon_ctl, "retheme_controls"):
                self._ribbon_ctl.retheme_controls(theme)
            if hasattr(self._ribbon_ctl, "sync_collapse_icon"):
                self._ribbon_ctl.sync_collapse_icon()
        self.window.setProperty("sw_theme", theme)
        from solidwriting.ui.editor_panes import _theme_pane_controls

        for pane in (self._navigator, self._inspector_body, self._review_body):
            if pane is not None:
                if hasattr(pane, "apply_theme"):
                    pane.apply_theme(theme)
                _theme_pane_controls(pane, theme)
        for ov_attr in (
            "_chart_floating_toolbar",
            "_chart_inline_data",
            "_diagram_text_pane",
            "_diagram_toggle_handle",
            "_format_object_pane",
            "_fr_dialog",
            "_read_aloud_bar",
            "_a11y_pane",
            "_tree_inspector_pane",
            "_markdown_overlay",
            "_reading_mode_bar",
        ):
            ov = getattr(self, ov_attr, None)
            if ov is not None and shiboken6.isValid(ov) and hasattr(ov, "apply_theme"):
                ov.apply_theme(theme)
        mgr = getattr(self, "_context_toolbars", None)
        if mgr is not None and hasattr(mgr, "set_theme"):
            mgr.set_theme(theme)
        self._position_chart_and_diagram_overlays()

    def set_ruler_visible(self, on: bool) -> bool:
        if self.show_h_ruler == bool(on):
            return self.show_h_ruler
        return self.toggle_ruler()

    def set_vruler_visible(self, on: bool) -> bool:
        if self.show_v_ruler == bool(on):
            return self.show_v_ruler
        return self.toggle_vruler()

    def set_formatting_marks(self, on: bool) -> bool:
        self.view.layer.set_show_formatting_marks(bool(on))
        return bool(on)

    # ------------------------------------------------------------------
    # - the storage flows (/)
    # ------------------------------------------------------------------
    # The storage flows live on the shell, where the window-level Ctrl+S
    # listener closes over them. File ▸ Open and the Ctrl+O chord use the
    # same bound method, and they exist even when no ribbon was built
    # (``mount_editor(ribbon=False)``).

    def open_docx(self) -> None:
        """Open a OOXML, OpenDocument, RTF, Markdown, or text file through the native file picker.
        """
        from solidwriting.ui.android_entry import stage_content_uri

        path, _ = QFileDialog.getOpenFileName(
            self.window,
            "Open",
            "",
            (
                "Documents (*.docx *.docm *.doc *.odt);;"
                "OOXML documents (*.docx *.docm *.doc);;"
                "OpenDocument Text (*.odt);;All files (*)"
            ),
        )
        if not path:  # dismissed - nothing happens
            return
        try:
            staged = stage_content_uri(path)
        except Exception as exc:  # noqa: BLE001
            self.flash_status(f'Could not open "{path}": {exc}')
            return
        self.open_docx_path_async(
            staged, source_target=path if _is_content_uri(path) else staged
        )

    @staticmethod
    def _can_retry_with_password(error: BaseException) -> bool:
        """Return True when ``error`` indicates a password-decryptable OOXML/ODT file."""
        code = getattr(error, "code", None)
        if code not in {"ENCRYPTED", "INVALID_PASSWORD"}:
            return False
        from unified_libs.ooxml_crypto import (
            EncryptedDocumentError,
            EncryptionIntegrityError,
            UnsupportedEncryptionError,
        )

        cause = getattr(error, "__cause__", None)
        if isinstance(cause, (UnsupportedEncryptionError, EncryptionIntegrityError)):
            return False
        return isinstance(cause, EncryptedDocumentError)

    def prompt_document_password(self, name: str, *, retry: bool = False) -> str | None:
        """Ask the user for the password to decrypt ``name``."""
        from PySide6.QtWidgets import QInputDialog, QLineEdit

        prompt = (
            f'Incorrect password. Enter the password to open "{name}":'
            if retry
            else f'"{name}" is password-protected. Enter the password to open it:'
        )
        password, ok = QInputDialog.getText(
            self.window,
            "Password required",
            prompt,
            QLineEdit.EchoMode.Password,
        )
        return password if ok else None

    def open_docx_path(self, path: str | Path, *, password: str | None = None) -> bool:
        from solidwriting.ui.android_entry import stage_content_uri

        name = Path(str(path)).name
        try:
            staged = stage_content_uri(path)
            name = staged.name
            data = staged.read_bytes()
            current_password = password
            while True:
                try:
                    if staged.suffix.lower() in {".docx", ".docm"}:
                        from solidwriting.formats.docx.pipeline import run_import
                        from solidwriting.formats.docx.types import RunImportOpts

                        result: Any = run_import(
                            data,
                            None,
                            RunImportOpts(collect_media_bytes=True, password=current_password),
                        )
                    else:
                        from solidwriting.formats.document_input import load_document_bytes

                        result = load_document_bytes(
                            data, staged.name, password=current_password
                        )
                    break
                except Exception as exc:  # noqa: BLE001
                    if not self._can_retry_with_password(exc):
                        raise
                    retry = getattr(exc, "code", None) == "INVALID_PASSWORD"
                    entered = self.prompt_document_password(name, retry=retry)
                    if entered is None:
                        raise
                    current_password = entered
            self._install_import_result(
                result, staged, save_target=path if _is_content_uri(path) else staged
            )
        except Exception as exc:  # noqa: BLE001
            self.flash_status(f'Could not open "{name}": {exc}')
            return False
        return True

    def meshranium_bridge(self) -> EditorBridge:
        """Create the editor-owned bridge when integration or diagnostics need it."""
        from solidwriting.integrations.meshranium.policy import (
            MeshraniumConsentStore,
            MeshraniumPolicy,
        )
        from solidwriting.ui.meshranium_connect import EditorBridge

        if self._meshranium_bridge is None:
            policy = MeshraniumPolicy.from_json(self.setting_value("sw-meshranium-permissions", ""))
            policy.consent_store = MeshraniumConsentStore()
            bridge = EditorBridge(self, self, policy=policy)
            self._meshranium_bridge = bridge
            if policy.load_warning:
                self.flash_status(policy.load_warning)
            bridge.allow_lan_peers = self.setting_value("sw-meshranium-lan", "off") == "on"
            bridge.event_received.connect(self._on_meshranium_action)
            bridge.set_enabled(self.setting_value("sw-meshranium-enabled", "off") == "on")
        return self._meshranium_bridge

    def save_meshranium_permissions(self, serialized: str) -> None:
        self.set_editor_setting("sw-meshranium-permissions", serialized)

    def _on_meshranium_action(self, action: str, status: str) -> None:
        if action != "ping":
            self.flash_status(f"Meshranium Connect: {action.replace('_', ' ')} ({status})")

    def set_automation_enabled(self, enabled: bool) -> None:
        from solidwriting.integrations.local_automation import (
            AUTOMATION_APP,
            AUTOMATION_ENDPOINT,
        )
        from solidwriting.integrations.meshranium.policy import MeshraniumPolicy
        from solidwriting.ui.meshranium_connect import EditorBridge

        if self._automation_bridge is None:
            if not enabled:
                return
            policy = MeshraniumPolicy()
            policy.set_app_allowed(AUTOMATION_APP, True)
            self._automation_bridge = EditorBridge(
                self,
                self,
                endpoint=AUTOMATION_ENDPOINT,
                handler=self._automation_request,
                policy=policy,
                token_scope="automation",
                transport_source_app=AUTOMATION_APP,
            )
        self._automation_bridge.set_enabled(enabled)

    def live_mcp_bridge(self, *, endpoint: str | None = None) -> LiveMcpQtBridge:
        """Create the Live MCP bridge when desktop services or tests need it."""
        from solidwriting.integrations.live_ipc import LIVE_MCP_ENDPOINT
        from solidwriting.ui.live_mcp_bridge import LiveMcpQtBridge

        if self._live_mcp_bridge is None:
            raw_roots = self.setting_value("sw-mcp-allowed-roots", "")
            stripped = raw_roots.strip()
            roots: list[str] = []
            if stripped.startswith("["):
                try:
                    parsed = json.loads(stripped)
                except ValueError:
                    parsed = []
                if isinstance(parsed, list) and all(isinstance(item, str) for item in parsed):
                    roots = [item.strip() for item in parsed if item.strip()]
            else:
                roots = [line.strip() for line in stripped.splitlines() if line.strip()]
            self._live_mcp_bridge = LiveMcpQtBridge(
                self,
                self,
                endpoint=endpoint or LIVE_MCP_ENDPOINT,
                allowed_roots=roots,
            )
        return self._live_mcp_bridge

    def set_live_mcp_enabled(self, enabled: bool) -> None:
        if self._live_mcp_bridge is None and not enabled:
            return
        self.live_mcp_bridge().set_enabled(enabled)

    def is_document_dirty(self) -> bool:
        return self._doc_dirty

    def is_autosave_enabled(self) -> bool:
        return self._autosave_enabled

    def document_save_status_text(self) -> str:
        from solidwriting.ui.i18n import tl

        return tl("Unsaved" if self._doc_dirty else "Saved")

    def set_autosave_enabled(self, enabled: bool, *, persist: bool = True) -> bool:
        self._autosave_enabled = bool(enabled)
        if persist:
            from solidwriting.ui.preference_store import preference_store

            preference_store().set_item("sw-autosave", "on" if self._autosave_enabled else "off")
        self._sync_autosave_toggle()
        if not self._autosave_enabled:
            self._autosave_timer.stop()
        elif self._doc_dirty:
            self._schedule_autosave_if_ready()
        return self._autosave_enabled

    def _sync_autosave_toggle(self) -> None:
        ctl = self._ribbon_ctl
        btn = getattr(ctl, "_qat_autosave", None) if ctl is not None else None
        bs_btn = getattr(self._backstage, "_autosave_switch", None) if self._backstage else None
        for sw in (btn, bs_btn):
            if sw is not None and sw.isChecked() != self._autosave_enabled:
                sw.blockSignals(True)
                sw.setChecked(self._autosave_enabled)
                sw.blockSignals(False)

    def _schedule_autosave_if_ready(self) -> None:
        if (
            self._torn_down
            or not self._autosave_enabled
            or not self._doc_dirty
            or self.readonly
            or self.runtime.mode != "edit"
            or self._in_place_save_format() is None
        ):
            return
        self._autosave_timer.start()

    def _on_autosave_timeout(self) -> None:
        fmt = self._in_place_save_format()
        if (
            self._torn_down
            or not self._autosave_enabled
            or not self._doc_dirty
            or self.readonly
            or self.runtime.mode != "edit"
            or self._save_path is None
            or fmt is None
        ):
            return
        self._save_bytes_to(self._save_path, fmt, in_place=True)

    def _mark_document_clean(
        self, doc: Document, review: ReviewLayer | None = None
    ) -> None:
        self._clean_doc = doc
        self._clean_review = self.runtime.review if review is None else review
        self._doc_dirty = False
        self._autosave_timer.stop()
        self.refresh_title_status()

    @staticmethod
    def _review_persisted_in_format(
        fmt: ExportFormat, review: ReviewLayer
    ) -> bool:
        if not (getattr(review, "suggestions", ()) or getattr(review, "threads", ())):
            return True
        if fmt in ("docx", "docm"):
            return all(
                suggestion.kind in ("insert", "delete")
                for suggestion in getattr(review, "suggestions", ())
            )
        return False

    def _automation_request(self, envelope: MeshraniumEnvelope) -> MeshraniumResponse:
        from solidwriting.cli import document_stats, inspect_document
        from solidwriting.integrations.local_automation import AUTOMATION_APP
        from solidwriting.integrations.meshranium.protocol import (
            PROTOCOL_VERSION,
            MeshraniumResponse,
        )

        handlers: dict[str, Callable[[Document], dict[str, Any]]] = {
            "ping": lambda _doc: {"ok": True, "title": self.active_document_title()},
            "stats": document_stats,
            "inspect": inspect_document,
        }
        handler = handlers.get(envelope.action)
        if envelope.app != AUTOMATION_APP or envelope.v != PROTOCOL_VERSION or handler is None:
            return MeshraniumResponse(id=envelope.id, status="error", code="invalid_message")
        return MeshraniumResponse(id=envelope.id, status="ok", data=handler(self.runtime.doc))

    def active_document_title(self) -> str:
        return self._container.get_doc_title()

    def active_document_stats(self) -> dict[str, Any]:
        from solidwriting.cli import document_stats

        stats = dict(document_stats(self.runtime.doc))
        stats["dirty"] = self._doc_dirty
        return stats

    def current_plain_text(self) -> str:
        return "\n".join(text_of_runs(p.runs) for p in iter_paragraphs(self.runtime.doc))

    def local_summary_endpoint(self) -> str:
        return self.setting_value("sw-meshranium-summary-url", "")

    def open_document_from_meshranium(self, doc: Document, title: str) -> None:
        self._push_meshranium_undo()
        self.close_start_screen()
        self.replace_document(doc)
        self.set_doc_title(title)
        self.window.raise_()
        self.window.activateWindow()

    def open_new_document_from_meshranium(self, doc: Document, title: str) -> None:
        self._push_meshranium_undo()
        self.close_start_screen()
        self.replace_document(doc)
        self.set_doc_title(title)
        self.window.raise_()
        self.window.activateWindow()

    def apply_embedded_chart_update(self, block_id: str, xlsx_bytes: bytes) -> bool:
        """Apply live edited chart workbook bytes back onto a chart block."""
        from unified_libs.ooxml.chart_writer import update_chart_spec_from_xlsx

        from solidwriting.editor.commands import update_chart_cmd
        from solidwriting.formats.docx._parser.charts import chart_spec_for_payload
        from solidwriting.model.document import ShapeBlock
        from solidwriting.model.query import get_block_by_id

        blk = get_block_by_id(self.runtime.doc, block_id)
        if not isinstance(blk, ShapeBlock) or blk.chart is None:
            return False
        spec = chart_spec_for_payload(blk.chart)
        if spec is None:
            return False
        updated_spec = update_chart_spec_from_xlsx(spec, xlsx_bytes)
        if updated_spec is None:
            return False
        self.runtime.dispatch(
            update_chart_cmd(block_id, updated_spec, xlsx_bytes=xlsx_bytes)
        )
        return True

    def close_embedded_chart(self, block_id: str) -> None:
        """Acknowledge that an external chart workbook editing session closed."""
        del block_id

    def append_document_from_meshranium(self, doc: Document, _title: str = "") -> int:
        from solidwriting.editor.commands import tr
        from solidwriting.model.ops import SetDocumentOp

        self._push_meshranium_undo()
        self.close_start_screen()
        existing = self.runtime.doc.blocks
        has_content = any(
            not isinstance(b, Paragraph) or bool(text_of_runs(b.runs).strip())
            for b in existing
        )
        new_blocks = (*existing, *doc.blocks) if has_content else tuple(doc.blocks)
        new_doc = replace(self.runtime.doc, blocks=new_blocks)
        self.runtime.commit(tr([SetDocumentOp(doc=new_doc)], self.runtime.selection, "command"))
        return len(doc.blocks)

    def _push_meshranium_undo(self) -> None:
        stack = getattr(self, "_meshranium_undo_stack", None)
        if stack is None:
            stack = []
            self._meshranium_undo_stack = stack
        stack.append((self.runtime.doc, self.active_document_title()))
        if len(stack) > 10:
            del stack[:-10]

    def undo_meshranium_last(self) -> bool:
        stack = getattr(self, "_meshranium_undo_stack", None)
        if not stack:
            return False
        prev_doc, prev_title = stack.pop()
        self.replace_document(prev_doc)
        self.set_doc_title(prev_title)
        self.flash_status("Reverted last Meshranium import.")
        return True

    def ensure_meshranium_consent_popup(self) -> Any:
        from solidwriting.ui.meshranium_consent_popup import MeshraniumConsentPopup

        popup = getattr(self, "_meshranium_consent_popup", None)
        if popup is None or not shiboken6.isValid(popup):
            popup = MeshraniumConsentPopup(self.window, theme=self.theme_name)
            self._meshranium_consent_popup = popup
        return popup

    def queue_meshranium_consent(self, staged: Any) -> None:
        from solidwriting.ui.meshranium_consent_popup import MeshraniumConsentProposal

        popup = self.ensure_meshranium_consent_popup()
        targets = (
            ("new_document", "New Document"),
            ("append_end", "Append to Current Document"),
            ("current_document", "Replace Active Document"),
        )

        def _on_apply(target: str) -> str:
            from solidwriting.integrations.meshranium.handlers import apply_staged_preview

            title = str(getattr(staged, "title", "Meshranium Import"))
            token = str(getattr(staged, "preview_token", ""))
            source_app = str(getattr(staged, "source_app", ""))
            if not token:
                return "Could not apply: the preview token is missing."
            response = apply_staged_preview(
                token,
                self,
                target=target,
                source_app=source_app,
            )
            if response.status != "ok":
                message = response.message or response.code or "error"
                return f"Could not apply: {message}"
            data = response.data
            if target == "append_end":
                count = int(data.get("inserted_blocks", 0) or 0)
                return f"Appended {count} block(s) to current document."
            applied_title = str(data.get("title", title))
            if target == "current_document":
                return f"Loaded '{applied_title}' into current document."
            return f"Opened '{applied_title}' as document."

        proposal = MeshraniumConsentProposal(
            preview_token=str(getattr(staged, "preview_token", "")),
            source_app=str(getattr(staged, "source_app", "meshranium")),
            action=str(getattr(staged, "action", "import")),
            title=str(getattr(staged, "title", "Meshranium Import")),
            preview_text=str(getattr(staged, "preview_text", "")),
            targets=targets,
            default_target="new_document",
            on_apply=_on_apply,
            on_undo=self.undo_meshranium_last,
        )
        sb = getattr(self, "statusbar", None)
        clearance = (sb.height() + 10) if (sb is not None and not sb.isHidden()) else 14
        popup.present(proposal)
        popup.reposition(bottom_clearance=clearance)

    def insert_content_from_meshranium(
        self,
        *,
        text: str | None = None,
        markdown: str | None = None,
        table: Any = None,
    ) -> int:
        from solidwriting.editor.commands import insert_block_fragment, tr
        from solidwriting.formats.builder import DocumentBuilder
        from solidwriting.input.clipboard import BlockFragment
        from solidwriting.model.ops import SetDocumentOp

        blocks: list[Any] = []
        if markdown and markdown.strip():
            from solidwriting.formats.markdown import run_markdown_import

            blocks.extend(run_markdown_import(markdown.encode("utf-8")).blocks)
        if table is not None:
            tb = DocumentBuilder.create()
            matrix: list[list[str]] = []
            if isinstance(table, dict):
                hdrs = table.get("headers")
                if isinstance(hdrs, list) and hdrs:
                    matrix.append([str(c) for c in hdrs])
                rows = table.get("rows")
                if isinstance(rows, list):
                    for r in rows:
                        if isinstance(r, (list, tuple)):
                            matrix.append([str(c) for c in r])
            elif isinstance(table, list):
                matrix = [
                    [str(c) for c in r] for r in table if isinstance(r, (list, tuple))
                ]
            if matrix:
                tb.table(matrix)
                blocks.extend(tb.build().blocks)
        if not blocks and text:
            if self.runtime.mode == "edit" and self.runtime.selection is not None:
                self.close_start_screen()
                self.runtime.dispatch(insert_text(text))
                self.focus_editor()
                return 1
            pb = DocumentBuilder.create()
            for line in text.splitlines() or [text]:
                pb.paragraph(line)
            blocks.extend(pb.build().blocks)

        if not blocks:
            return 0

        if self.runtime.mode == "edit" and self.runtime.selection is not None:
            self.close_start_screen()
            self.runtime.dispatch(insert_block_fragment(BlockFragment(blocks=tuple(blocks))))
            self.focus_editor()
            return len(blocks)

        existing = self.runtime.doc.blocks
        has_content = any(
            not isinstance(b, Paragraph) or bool(text_of_runs(b.runs).strip())
            for b in existing
        )
        new_blocks = (*existing, *blocks) if has_content else tuple(blocks)
        new_doc = replace(self.runtime.doc, blocks=new_blocks)
        self.close_start_screen()
        self.runtime.commit(tr([SetDocumentOp(doc=new_doc)], self.runtime.selection, "command"))
        return len(blocks)

    def fill_template_from_meshranium(self, values: dict[str, str]) -> dict[str, Any]:
        from solidwriting.editor.commands import tr
        from solidwriting.model.document import (
            CharStyle,
            Paragraph,
            Run,
            TableBlock,
            TableCell,
        )
        from solidwriting.model.ops import SetDocumentOp

        default_cs = CharStyle(
            font_family="Calibri",
            font_size_px=14.6667,
            bold=False,
            italic=False,
            underline=False,
            strikethrough=False,
            color="#000000",
        )
        replaced_keys: set[str] = set()
        replacement_count = 0

        def replace_para(para: Paragraph) -> Paragraph:
            nonlocal replacement_count
            full = text_of_runs(para.runs)
            updated = full
            for key, val in values.items():
                token = f"{{{{{key}}}}}"
                hits = updated.count(token)
                if hits:
                    updated = updated.replace(token, val)
                    replaced_keys.add(key)
                    replacement_count += hits
            if updated == full:
                return para
            base_style = para.runs[0].style if para.runs else default_cs
            return replace(para, runs=(Run(text=updated, style=base_style),))

        def replace_cell(cell: TableCell) -> TableCell:
            new_blocks: list[Any] = []
            for blk in cell.blocks:
                if isinstance(blk, Paragraph):
                    new_blocks.append(replace_para(blk))
                else:
                    new_blocks.append(blk)
            return replace(cell, blocks=tuple(new_blocks))

        new_doc_blocks: list[Any] = []
        for blk in self.runtime.doc.blocks:
            if isinstance(blk, Paragraph):
                new_doc_blocks.append(replace_para(blk))
            elif isinstance(blk, TableBlock):
                new_rows = []
                for row in blk.rows:
                    new_cells = tuple(replace_cell(c) for c in row.cells)
                    new_rows.append(replace(row, cells=new_cells))
                new_doc_blocks.append(replace(blk, rows=tuple(new_rows)))
            else:
                new_doc_blocks.append(blk)

        if replacement_count > 0:
            new_doc = replace(self.runtime.doc, blocks=tuple(new_doc_blocks))
            self.close_start_screen()
            self.runtime.commit(tr([SetDocumentOp(doc=new_doc)], self.runtime.selection, "command"))

        missing = [k for k in values if k not in replaced_keys]
        return {"replaced": replacement_count, "missing_keys": missing}

    def apply_review_from_meshranium(
        self,
        *,
        comments: list[dict[str, Any]],
        suggestions: list[dict[str, Any]],
    ) -> dict[str, int]:
        import time

        from solidwriting.editor.commands import tr
        from solidwriting.model.change import UserInfo
        from solidwriting.model.document import CharStyle, Paragraph, Run
        from solidwriting.model.ids import fresh_id
        from solidwriting.model.ops import SetDocumentOp
        from solidwriting.model.position import DocPosition
        from solidwriting.model.review_model import Comment, CommentThread, ReviewAnchor
        from solidwriting.model.review_ops import AddThreadOp

        default_cs = CharStyle(
            font_family="Calibri",
            font_size_px=14.6667,
            bold=False,
            italic=False,
            underline=False,
            strikethrough=False,
            color="#000000",
        )
        suggestions_applied = 0
        if suggestions:
            new_blocks: list[Any] = []
            for blk in self.runtime.doc.blocks:
                if isinstance(blk, Paragraph):
                    txt = text_of_runs(blk.runs)
                    updated = txt
                    for sug in suggestions:
                        if not isinstance(sug, dict):
                            continue
                        find_s = str(sug.get("find") or "")
                        repl_s = str(sug.get("replace") or "")
                        if find_s and find_s in updated:
                            suggestions_applied += updated.count(find_s)
                            updated = updated.replace(find_s, repl_s)
                    if updated != txt:
                        style = blk.runs[0].style if blk.runs else default_cs
                        new_blocks.append(replace(blk, runs=(Run(text=updated, style=style),)))
                        continue
                new_blocks.append(blk)
            if suggestions_applied > 0:
                new_doc = replace(self.runtime.doc, blocks=tuple(new_blocks))
                self.runtime.commit(
                    tr([SetDocumentOp(doc=new_doc)], self.runtime.selection, "command")
                )

        comments_added = 0
        thread_ops: list[AddThreadOp] = []
        para_blocks = [b for b in self.runtime.doc.blocks if isinstance(b, Paragraph)]
        if para_blocks:
            now_ms = int(time.time() * 1000)
            for item in comments:
                if not isinstance(item, dict):
                    continue
                body_text = str(item.get("text") or item.get("comment") or "").strip()
                if not body_text:
                    continue
                idx = int(item.get("block_index", 0) or 0)
                idx = max(0, min(idx, len(para_blocks) - 1))
                target_p = para_blocks[idx]
                p_len = len(text_of_runs(target_p.runs))
                author_name = str(item.get("author") or "Meshranium Reviewer").strip()
                parts = author_name.split(None, 1)
                first = parts[0] if parts else author_name
                last = parts[1] if len(parts) > 1 else None
                author = UserInfo(
                    id=author_name.lower().replace(" ", "_"),
                    first_name=first,
                    last_name=last,
                )
                comment = Comment(
                    id=fresh_id(),
                    author=author,
                    body=(Run(text=body_text, style=default_cs),),
                    created_at=now_ms,
                )
                thread = CommentThread(
                    id=fresh_id(),
                    anchor=ReviewAnchor(
                        start=DocPosition(block_id=target_p.id, offset=0),
                        end=DocPosition(block_id=target_p.id, offset=p_len),
                    ),
                    status="open",
                    comments=(comment,),
                )
                thread_ops.append(AddThreadOp(t=thread))
                comments_added += 1
        if thread_ops:
            self.runtime.record_review_only(thread_ops)
        return {"comments_added": comments_added, "suggestions_applied": suggestions_applied}

    def insert_word_from_meshranium(self, doc: Document, title: str) -> None:
        paragraphs = iter_paragraphs(doc)
        next(paragraphs, None)  # the note's cover title
        text = "\n".join(text_of_runs(p.runs) for p in paragraphs)
        if self.runtime.mode == "edit" and self.runtime.selection is not None and text:
            self.close_start_screen()
            self.runtime.dispatch(insert_text(text))
            self.focus_editor()
        else:
            self.open_document_from_meshranium(doc, title)

    def confirm_meshranium_file(self, name: str) -> bool:
        if self.setting_value("sw-meshranium-confirm-files", "on") == "off":
            return True
        choice = QMessageBox.question(
            self.window, "Meshranium Connect", f"Open {name} from Meshranium Connect?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return choice == QMessageBox.StandardButton.Yes

    def open_file_from_meshranium(self, path: Path) -> None:
        if path.suffix.lower() in {".doc", ".docx", ".odt", ".ott"}:
            self.close_start_screen()
            if not self.open_docx_path_async(path):
                raise ValueError("The editor could not open this file.")
        else:
            self.open_bytes_from_meshranium(path.name, path.read_bytes())

    def open_bytes_from_meshranium(self, name: str, data: bytes) -> None:
        from hashlib import sha256

        from solidwriting.formats.document_input import load_document_bytes

        if Path(name).suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".bmp"}:
            if self.runtime.mode != "edit":
                raise ValueError("Switch to Editing to insert an image.")
            image = QImage.fromData(data)
            if image.isNull():
                raise ValueError("The received image is invalid.")
            media_id = sha256(data).hexdigest()
            src = f"sw-media:{media_id}"
            register_image(src, data)
            self.close_start_screen()
            self.runtime.dispatch(insert_image(src, image.width(), image.height(), media_id))
            return
        result = load_document_bytes(data, name)
        for medium in result.media:
            register_image(medium.src, medium.bytes)
        self.open_document_from_meshranium(result.doc, name)

    def open_docx_path_async(
        self,
        path: str | Path,
        *,
        source_target: Path | str | None = None,
        password: str | None = None,
    ) -> bool:
        """Import ``path`` on a daemon worker and apply it on the UI thread.

        The importer is pure Python (no Qt), so the worker can read the bytes
        and map the document without touching a widget. Phase notices arrive
        through :meth:`_open_progress`; completion arrives through the queued
        ``_open_finished`` signal. The dialog is indeterminate because the
        importer reports only phase boundaries, but its elapsed seconds show
        the worker is alive. Returns False when another open is already in
        flight or the shell is torn down.
        """
        if self._torn_down:
            return False
        from solidwriting.ui.android_entry import stage_content_uri

        try:
            target = stage_content_uri(path)
        except Exception as exc:  # noqa: BLE001
            self.flash_status(f'Could not open "{path}": {exc}')
            return False
        if self._open_worker is not None:
            self.flash_status(
                f'Could not open "{target.name}": an open is already in progress.'
            )
            return False
        self._open_generation += 1
        generation = self._open_generation
        self._open_path = target
        self._open_source_target = (
            source_target
            if source_target is not None
            else (path if _is_content_uri(path) else target)
        )
        self._open_name = target.name
        self._open_stage = "reading"
        self._open_pct = 0.0
        self._open_started_at = time.perf_counter()
        self._open_last_elapsed = -1
        dialog = BusyProgressDialog(
            self.window,
            title=tl("Open document"),
            subtitle=tl("Opening {name}...").format(name=target.name),
            theme=self.theme_name,
        )
        dialog.set_stage_text(tl("Reading file"))
        dialog.show()
        self._open_progress_dialog = dialog
        worker = threading.Thread(
            target=self._run_open_import,
            args=(target, generation, password),
            daemon=True,
            name="docx-open",
        )
        self._open_worker = worker
        timer = QTimer(self)
        timer.setInterval(250)
        timer.timeout.connect(self._poll_open_progress)
        timer.start()
        self._open_progress_timer = timer
        worker.start()
        self.flash_status(tl("Opening {name}...").format(name=target.name))
        return True

    def _run_open_import(
        self, path: Path, generation: int, password: str | None = None
    ) -> None:
        """Worker half of :meth:`open_docx_path_async` - no Qt, no widgets."""
        payload: tuple[int, bool, Any, Path, Exception | None]
        try:
            data = path.read_bytes()
            if path.suffix.lower() in {".docx", ".docm"}:
                from solidwriting.formats.docx.pipeline import run_import
                from solidwriting.formats.docx.types import RunImportOpts

                result: Any = run_import(
                    data,
                    self._open_progress,
                    RunImportOpts(collect_media_bytes=True, password=password),
                )
            else:
                from solidwriting.formats.document_input import load_document_bytes

                result = load_document_bytes(data, path.name, password=password)
            payload = (generation, True, result, path, None)
        except Exception as exc:  # noqa: BLE001 - reported on the UI thread
            payload = (generation, False, None, path, exc)
        self._open_finished.emit(payload)

    def _open_progress(self, phase: str, pct: float) -> None:
        """Importer phase callback (worker thread): plain attribute writes."""
        self._open_stage = phase
        self._open_pct = pct

    def _poll_open_progress(self) -> None:
        """Refresh the open dialog's phase/elapsed text from the UI thread."""
        if self._torn_down or self._open_worker is None:
            return
        elapsed = int(time.perf_counter() - self._open_started_at)
        if elapsed == self._open_last_elapsed:
            return
        self._open_last_elapsed = elapsed
        stage_raw = _OPEN_STAGE_LABELS.get(self._open_stage, self._open_stage)
        stage_map = {
            "reading": tl("Reading file"),
            "parsing": tl("Parsing document"),
            "layout": tl("Preparing layout"),
        }
        stage = stage_map.get(self._open_stage, tl(stage_raw))
        subtitle = tl("Opening {name}...").format(name=self._open_name)
        dialog = self._open_progress_dialog
        if dialog is not None:
            dialog.setLabelText(subtitle)
            dialog.set_stage_text(f"{stage} ({elapsed}s)")
        self.flash_status(f"{subtitle} {stage} ({elapsed}s)")

    def _stop_open_progress(self) -> None:
        self._stop_pdf_progress()
        timer = self._open_progress_timer
        if timer is not None:
            timer.stop()
            timer.deleteLater()
            self._open_progress_timer = None
        dialog = self._open_progress_dialog
        if dialog is not None:
            dialog.close()
            dialog.deleteLater()
            self._open_progress_dialog = None

    def _on_open_finished(self, payload: object) -> None:
        """Apply a background import's result on the UI thread."""
        self._open_worker = None
        if self._torn_down:
            return
        self._stop_open_progress()
        generation, ok, result, path, error = cast(
            "tuple[int, bool, Any, Path, Exception | None]",
            payload,
        )
        self._open_path = None
        if generation != self._open_generation:
            return
        source_target = self._open_source_target
        self._open_source_target = None
        if not ok:
            if error is not None and self._can_retry_with_password(error):
                retry = getattr(error, "code", None) == "INVALID_PASSWORD"
                entered = self.prompt_document_password(path.name, retry=retry)
                if entered is not None:
                    self.open_docx_path_async(
                        path, source_target=source_target, password=entered
                    )
                    return
            self.flash_status(f'Could not open "{path.name}": {error}')
            return
        try:
            self._install_import_result(result, path, save_target=source_target)
        except Exception as exc:  # noqa: BLE001
            self.flash_status(f'Could not open "{path.name}": {exc}')

    def _install_import_result(
        self,
        result: Any,
        path: Path,
        *,
        save_target: Path | str | None = None,
    ) -> None:
        """Register media, swap the document and report, on the UI thread."""
        target: Path | str = save_target if save_target is not None else path
        if _is_content_uri(target):
            uri_name = _target_name(target)
            name = uri_name if "." in uri_name else path.name
        else:
            name = path.name
        for medium in result.media:  # 's media store, seeded first
            register_image(medium.src, medium.bytes)
        self.replace_document(result.doc)
        self.set_doc_title(name)
        record_recent_document(target)
        target_suffix = _target_suffix(target) or path.suffix.lower()
        if target_suffix in {".docx", ".docm", ".odt", ".ott"}:
            self._save_path = target
            self._save_format = (
                "odt"
                if target_suffix == ".odt"
                else "ott"
                if target_suffix == ".ott"
                else "docm"
                if target_suffix == ".docm"
                else "docx"
            )
        else:
            self._save_path = None
            self._save_format = None
        notes = len(result.warnings)
        suffix = f", {notes} import note{'' if notes == 1 else 's'}" if notes else ""
        message = f"Opened {name} ({len(result.doc.blocks)} blocks{suffix})."
        toc_changed = int(getattr(result, "toc_changed", 0) or 0)
        if toc_changed:
            noun = "entry" if toc_changed == 1 else "entries"
            message += f" Table of contents refreshed ({toc_changed} {noun})."
        if self._save_path is None:
            message += " Save as DOCX to preserve the original; macros are not preserved."
        visible_warning = next(
            (
                warning.message
                for warning in result.warnings
                if warning.code in (
                    "doc-table-merge-unsupported",
                    "doc-table-merge-uncertain",
                    "footnote-images",
                    "endnote-images",
                    "docm-macros-stripped",
                )
            ),
            None,
        )
        if visible_warning is not None:
            self.flash_status(f"{visible_warning} {message}", ms=12000)
        else:
            self.flash_status(message)
        backstage = getattr(self, "_backstage", None)
        if backstage is not None:
            backstage.sync_document_state()
            root_stack = getattr(self, "root_stack", None)
            if root_stack is not None and root_stack.currentWidget() is backstage:
                self.close_start_screen()
        QTimer.singleShot(0, lambda d=result.doc: self._maybe_reveal_bookmarks_navigator(d))

    def _maybe_reveal_bookmarks_navigator(self, doc: Document) -> None:
        """Smoothly slide-open the left Navigator on Marks when a document has user bookmarks."""
        if self._torn_down:
            return
        if bool(getattr(self.platform_profile, "is_mobile", False)):
            return
        if self.window.width() > 0 and self.window.width() < 860:
            return
        bms = getattr(doc, "bookmarks", None) or ()
        has_user_bookmarks = any(not str(name).startswith("_") for name in bms)
        if not has_user_bookmarks:
            return
        self.set_outline_open(True)
        if self._nav_show is not None:
            self._nav_show("marks")

    # ------------------------------------------------------------------
    # Drag-and-drop document open
    # ------------------------------------------------------------------

    @staticmethod
    def drop_docx_path(mime: QMimeData) -> Path | None:
        """Return a local supported document behind ``text/uri-list``.

        Qt hands a dragged file as a list of ``QUrl`` values; the same payload
        also carries ``text/plain`` (the path as a string) and, for a file
        dragged from an HTML view, ``text/html`` (an ``<a href>`` wrapper).
        Reading either of those and feeding it to the paste path would replace
        the file's bytes with whatever the HTML flavor described.
        ``QMimeData.urls()`` + ``QUrl.toLocalFile()`` is the one authoritative
        source, so this reads only it: the first local, on-disk OOXML or ODT
        document in the list, or ``None``.
        """
        for url in mime.urls():
            if not url.isLocalFile():
                continue
            path = Path(url.toLocalFile())
            if (
                path.suffix.lower() in {".docx", ".docm", ".doc", ".odt", ".ott"}
                and path.is_file()
            ):
                return path
        return None

    def _route_drop(self, event: QDropEvent) -> bool:
        path = self.drop_docx_path(event.mimeData())
        if path is None:
            return False
        event.acceptProposedAction()
        if event.type() == QEvent.Type.Drop:
            self.open_docx_path_async(path)
        return True

    def _export_bytes(self, fmt: ExportFormat) -> tuple[bytes, tuple[ExportWarning, ...]]:
        """Export the live document with pending review preserved per format.

        DOCX and DOCM receive native tracked changes/comments; other formats
        receive explicit review warnings instead of silently rejecting pending work.
        """
        from solidwriting.formats.export_pipeline import run_export
        from solidwriting.layout.custom_registry import CustomFontPayload
        from solidwriting.layout.engine import LayoutEngineOptions
        cfg = self.config
        prepared = EditorApp._prepare_export_document(self)
        images = registered_images()
        if fmt == "pdf":
            from solidwriting.ui.pdf_image_compat import pdf_compatible_images

            images = pdf_compatible_images(prepared, images)
        result = run_export(
            prepared,
            fmt,
            images=images,
            fonts=CustomFontPayload(defs=cfg.fonts, faces=()),
            cjk=LayoutEngineOptions(
                cjk_locale=cfg.cjk.locale,
                cjk_fallback=cfg.cjk.fallback_font,
                arabic_fallback=cfg.cjk.arabic_fallback_font,
                hangul_fallback=cfg.cjk.hangul_fallback_font,
                hebrew_fallback=cfg.cjk.hebrew_fallback_font,
            ),
            review=self.runtime.review,
        )
        return result.bytes, result.warnings

    def _prepare_export_document(self) -> Document:
        doc = self.runtime.doc
        props = doc.properties
        if props is None:
            return doc
        if EditorApp.setting_value("sw-remove-personal-info", "off") == "on":
            props = replace(props, creator=None, last_modified_by=None)
        if EditorApp.setting_value("sw-remove-save-timestamps", "off") == "on":
            props = replace(props, created=None, modified=None)
        return doc if props is doc.properties else replace(doc, properties=props)

    @staticmethod
    def _resolve_save_format_for_suffix(
        fmt: ExportFormat, suffix: str
    ) -> ExportFormat | None:
        """Resolve a requested format against a chosen filename suffix.

        ``None`` means the filename targets a format the editor must not
        overwrite (legacy ``.doc``, or a non-document export aimed at
        ``.docm``). A ``.docm`` destination maps document exports to ``docm``.
        """
        key = suffix.lower()
        if key == ".doc":
            return None
        if key == ".docm":
            return "docm" if fmt in ("docx", "docm") else None
        return fmt

    @staticmethod
    def _export_warning_suffix(
        warnings: Sequence[ExportWarning], fmt: ExportFormat
    ) -> str:
        if fmt != "docm":
            return ""
        warning = next(
            (w for w in warnings if w.code == "docm-macros-stripped"), None
        )
        if warning is None:
            return ""
        detail = warning.detail or (
            "VBA macros are not supported and were stripped; "
            "macros are not preserved."
        )
        return f" {detail}"

    def _emit_export_notice(
        self, warnings: Sequence[ExportWarning], fmt: ExportFormat
    ) -> None:
        blocked = next(
            (w for w in warnings if w.code == "image-external-unfetchable"), None
        )
        if blocked is None:
            if fmt == "docm":
                macro_warning = next(
                    (w for w in warnings if w.code == "docm-macros-stripped"), None
                )
                others = [w for w in warnings if w.code != "docm-macros-stripped"]
                if macro_warning is not None or others:
                    parts: list[str] = []
                    if macro_warning is not None:
                        parts.append(
                            macro_warning.detail
                            or "VBA macros are not supported and were stripped; "
                            "macros are not preserved."
                        )
                    if others:
                        count = sum(warning.count for warning in others)
                        details = "; ".join(
                            dict.fromkeys(
                                warning.detail or warning.code
                                for warning in others[:3]
                            )
                        )
                        parts.append(
                            f"{count} other document feature"
                            f"{'' if count == 1 else 's'} simplified or omitted: {details}"
                        )
                    self.emit_event(
                        "notice",
                        {"message": " ".join(parts), "kind": "warning"},
                    )
                return
            if fmt in {"odt", "ott", "rtf", "markdown", "md", "html"} and warnings:
                count = sum(warning.count for warning in warnings)
                details = "; ".join(
                    dict.fromkeys(
                        warning.detail or warning.code for warning in warnings[:3]
                    )
                )
                self.emit_event(
                    "notice",
                    {
                        "message": (
                            f"{fmt.upper()} export simplified or omitted "
                            f"{count} document feature"
                            f"{'' if count == 1 else 's'}: {details}"
                        ),
                        "kind": "warning",
                    },
                )
            return
        count = blocked.count
        self.emit_event(
            "notice",
            {
                "message": (
                    f"{count} linked image{'' if count == 1 else 's'} couldn't be "
                    f"embedded in the {fmt.upper()}: the image host didn't allow "
                    "this program to read them, so they appear as gray boxes. "
                    "They still show in the editor."
                ),
                "kind": "warning",
            },
        )

    def export_as(self, fmt: ExportFormat) -> bool:
        """Export through a native save dialog.

        The default name is ``<base>.<format>`` and the bytes come from
        :meth:`_export_bytes`. An embedder's ``runtime.on_save`` hook receives
        the bytes through :meth:`emit_event`; with no host wired, the file is
        the handoff. Returns True when bytes were written, False when the
        dialog was dismissed. Successful DOCX, DOCM and ODT writes become
        :attr:`_save_path`, so Ctrl+S retargets; PDF exports leave the target
        alone.
        """
        from solidwriting.formats.export_types import EXPORT_FORMAT_EXTENSIONS

        default_name = f"{self.doc_base_name()}.{fmt}"
        filters = {
            "pdf": "PDF (*.pdf)",
            "docx": "OOXML document (*.docx)",
            "docm": "OOXML macro-enabled document (*.docm)",
            "odt": "OpenDocument Text (*.odt)",
            "ott": "OpenDocument Text Template (*.ott)",
            "fodt": "OpenDocument Flat XML (*.fodt)",
            "rtf": "Rich Text Format (*.rtf)",
            "markdown": "Markdown (*.md *.markdown)",
            "md": "Markdown (*.md *.markdown)",
            "html": "HTML document (*.html *.htm)",
        }
        path, _ = QFileDialog.getSaveFileName(
            self.window,
            f"Save as {fmt.upper()}",
            default_name,
            filters[fmt],
        )
        if not path:
            return False
        if path.startswith("content://"):
            resolved_fmt = self._resolve_save_format_for_suffix(
                fmt, _target_suffix(path)
            )
            if resolved_fmt is None:
                self.flash_status(
                    "Choose a different filename to preserve the original document."
                )
                return False
            if resolved_fmt == "pdf" and self.window.isVisible():
                return self._start_async_pdf_export(path, is_uri=True)
            return self._save_bytes_to(path, resolved_fmt)
        target = Path(path)
        resolved_fmt = self._resolve_save_format_for_suffix(fmt, target.suffix)
        if resolved_fmt is None:
            self.flash_status(
                "Choose a different filename to preserve the original document."
            )
            return False
        fmt = resolved_fmt
        allowed = EXPORT_FORMAT_EXTENSIONS.get(fmt, (f".{fmt}",))
        if target.suffix.lower() not in allowed:
            target = target.with_suffix(allowed[0])
        if fmt == "pdf" and self.window.isVisible():
            return self._start_async_pdf_export(target, is_uri=False)
        return self._save_bytes_to(target, fmt)

    def _start_async_pdf_export(self, target: Path | str, *, is_uri: bool) -> bool:
        """Run PDF generation and file write on a daemon thread without freezing the UI."""
        from solidwriting.layout.custom_registry import CustomFontPayload
        from solidwriting.layout.engine import LayoutEngineOptions
        from solidwriting.ui.pdf_image_compat import pdf_compatible_images

        if self._pdf_worker is not None and self._pdf_worker.is_alive():
            self.flash_status(tl("Exporting PDF"))
            return False

        raw = str(target)
        name = _target_name(raw) if is_uri else Path(target).name
        cfg = self.config
        prepared = EditorApp._prepare_export_document(self)
        images = pdf_compatible_images(prepared, registered_images())
        fonts = CustomFontPayload(defs=cfg.fonts, faces=())
        cjk = LayoutEngineOptions(
            cjk_locale=cfg.cjk.locale,
            cjk_fallback=cfg.cjk.fallback_font,
            arabic_fallback=cfg.cjk.arabic_fallback_font,
            hangul_fallback=cfg.cjk.hangul_fallback_font,
            hebrew_fallback=cfg.cjk.hebrew_fallback_font,
        )
        review = self.runtime.review

        self._stop_pdf_progress()
        self._pdf_export_name = name
        self._pdf_started_at = time.perf_counter()
        self._pdf_last_elapsed = -1
        dialog = BusyProgressDialog(
            self.window,
            title=tl("Exporting PDF"),
            subtitle=tl("Exporting {name}...").format(name=name),
            theme=self.theme_name,
        )
        dialog.set_stage_text(tl("Preparing layout"))
        dialog.show()
        self._pdf_progress_dialog = dialog

        timer = QTimer(self)
        timer.setInterval(250)
        timer.timeout.connect(self._poll_pdf_progress)
        timer.start()
        self._pdf_progress_timer = timer

        worker = threading.Thread(
            target=self._run_async_pdf_export,
            args=(prepared, target, is_uri, name, images, fonts, cjk, review),
            daemon=True,
            name="pdf-export",
        )
        self._pdf_worker = worker
        worker.start()
        self.flash_status(tl("Exporting {name}...").format(name=name))
        return True

    def _run_async_pdf_export(
        self,
        prepared: Document,
        target: Path | str,
        is_uri: bool,
        name: str,
        images: dict[str, bytes],
        fonts: Any,
        cjk: Any,
        review: ReviewLayer | None,
    ) -> None:
        from solidwriting.formats.export_pipeline import run_export
        from solidwriting.ui.android_entry import write_path_or_content_uri

        try:
            result = run_export(
                prepared,
                "pdf",
                images=images,
                fonts=fonts,
                cjk=cjk,
                review=review,
            )
            blob = result.bytes
            if not blob:
                raise OSError("PDF export produced 0 bytes")
            if is_uri:
                write_path_or_content_uri(str(target), blob)
            else:
                _write_replace(Path(target), blob)
            payload: tuple[bool, str, int, tuple[ExportWarning, ...], Exception | None] = (
                True,
                name,
                len(blob),
                result.warnings,
                None,
            )
        except Exception as exc:  # noqa: BLE001
            payload = (False, name, 0, (), exc)
        self._pdf_export_finished.emit(payload)

    def _poll_pdf_progress(self) -> None:
        if self._torn_down or self._pdf_worker is None:
            return
        elapsed = int(time.perf_counter() - self._pdf_started_at)
        if elapsed == self._pdf_last_elapsed:
            return
        self._pdf_last_elapsed = elapsed
        stage = tl("Writing PDF") if elapsed >= 1 else tl("Preparing layout")
        dialog = self._pdf_progress_dialog
        if dialog is not None:
            dialog.set_stage_text(f"{stage} ({elapsed}s)")

    def _stop_pdf_progress(self) -> None:
        timer = self._pdf_progress_timer
        if timer is not None:
            timer.stop()
            timer.deleteLater()
            self._pdf_progress_timer = None
        dialog = self._pdf_progress_dialog
        if dialog is not None:
            dialog.close()
            dialog.deleteLater()
            self._pdf_progress_dialog = None

    def _on_pdf_export_finished(self, payload: object) -> None:
        self._pdf_worker = None
        if self._torn_down:
            return
        self._stop_pdf_progress()
        ok, name, size, warnings, error = cast(
            "tuple[bool, str, int, tuple[ExportWarning, ...], Exception | None]",
            payload,
        )
        if not ok or error is not None:
            self._report_save_error(f'Could not export "{name}": {error}', error)
            return
        self._emit_export_notice(warnings, "pdf")
        self.flash_status(
            f"Exported {name} ({size} bytes)."
            f"{EditorApp._export_warning_suffix(warnings, 'pdf')}"
        )

    def _report_save_error(
        self,
        message: str,
        exc: BaseException | None = None,
        *,
        title: str = "Could not save document",
    ) -> None:
        """Log a save/export failure and surface it visibly on desktop and phone.

        The status-bar flash alone is clipped to zero width on narrow phone
        layouts, which made failed exports look silent. The non-blocking
        critical message box is window-modal and visible on every platform;
        the flash keeps existing desktop status-bar expectations.
        """
        if exc is not None:
            _log.error("%s: %s", message, exc, exc_info=exc)
        else:
            _log.error(message)
        self.flash_status(message, ms=12000)
        self.emit_event("notice", {"message": message, "kind": "error"})
        old = self._save_error_box
        if old is not None:
            try:
                old.close()
                old.deleteLater()
            except RuntimeError:
                pass
        box = QMessageBox(self.window)
        box.setIcon(QMessageBox.Icon.Critical)
        box.setWindowTitle(title)
        box.setText(message)
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self._save_error_box = box
        box.open()

    def _save_bytes_to(
        self, path: Path | str, fmt: ExportFormat, *, in_place: bool = False
    ) -> bool:
        """Write ``fmt`` bytes to ``path`` or an Android ``content://`` URI."""
        from solidwriting.ui.android_entry import write_path_or_content_uri

        raw = str(path)
        is_uri = raw.startswith("content://")
        suffix = _target_suffix(raw) if is_uri else Path(raw).suffix.lower()
        resolved_fmt = self._resolve_save_format_for_suffix(fmt, suffix)
        if resolved_fmt is None:
            self.flash_status(
                "Choose a different filename to preserve the original document."
            )
            return False
        fmt = resolved_fmt
        if not is_uri:
            if fmt == "docx" and suffix != ".docx":
                self.flash_status(
                    "Choose a .docx filename; the original format cannot be saved."
                )
                return False
            if fmt == "docm" and suffix != ".docm":
                self.flash_status(
                    "Choose a .docm filename; the original format cannot be saved."
                )
                return False
        if is_uri:
            name = _target_name(raw)
            if in_place and len(self.runtime.doc.blocks) > 500:
                if getattr(self, "_uri_save_in_flight", False):
                    self.flash_status(f'Save already in progress for "{name}".')
                    return False
                self._uri_save_in_flight = True
                saving_doc = self.runtime.doc
                saving_review = self.runtime.review

                def _bg_uri_save() -> None:
                    err: Exception | None = None
                    blob_bytes = b""
                    warns: Any = ()
                    try:
                        blob_bytes, warns = self._export_bytes(fmt)
                        if not blob_bytes:
                            raise OSError(f"{fmt.upper()} export produced 0 bytes")
                        write_path_or_content_uri(raw, blob_bytes)
                    except Exception as exc:  # noqa: BLE001
                        err = exc

                    def _finish_uri_save() -> None:
                        self._uri_save_in_flight = False
                        if self._torn_down:
                            return
                        if err is not None:
                            self._report_save_error(
                                f"Could not export document: {err}", err
                            )
                            return
                        self._emit_export_notice(warns, fmt)
                        if fmt in {"docx", "docm", "odt", "ott"}:
                            self._save_path = raw
                            self._save_format = fmt
                            if EditorApp._review_persisted_in_format(fmt, saving_review):
                                self._mark_document_clean(saving_doc, saving_review)
                                if self._recovery is not None:
                                    self._recovery.mark_saved(saving_doc, saving_review)
                        self.flash_status(
                            f"Saved document ({len(blob_bytes)} bytes)."
                            f"{EditorApp._export_warning_suffix(warns, fmt)}"
                        )

                    QTimer.singleShot(0, self.window, _finish_uri_save)

                threading.Thread(
                    target=_bg_uri_save,
                    daemon=True,
                    name="uri-save",
                ).start()
                self.flash_status(f"Saving {name}…")
                return True
            try:
                blob, warnings = self._export_bytes(fmt)
                if not blob:
                    raise OSError(f"{fmt.upper()} export produced 0 bytes")
                write_path_or_content_uri(raw, blob)
            except Exception as exc:  # noqa: BLE001
                self._report_save_error(f"Could not export document: {exc}", exc)
                return False
            self._emit_export_notice(warnings, fmt)
            if fmt in {"docx", "docm", "odt", "ott"}:
                self._save_path = raw
                self._save_format = fmt
                if not in_place:
                    self.set_doc_title(name)
                saved_review = self.runtime.review
                if EditorApp._review_persisted_in_format(fmt, saved_review):
                    self._mark_document_clean(self.runtime.doc, saved_review)
                    if self._recovery is not None:
                        self._recovery.mark_saved(self.runtime.doc, saved_review)
            action = "Saved" if in_place else "Exported"
            self.flash_status(
                f"{action} document ({len(blob)} bytes)."
                f"{EditorApp._export_warning_suffix(warnings, fmt)}"
            )
            return True

        file_path = Path(path)
        if fmt in {"docx", "docm"} and self._should_stream_save():
            return self._start_stream_save(file_path, fmt)
        name = file_path.name
        try:
            blob, warnings = self._export_bytes(fmt)
            if not blob:
                raise OSError(f"{fmt.upper()} export produced 0 bytes")
            if (
                fmt in {"docx", "docm", "odt", "ott"}
                and self.setting_value("sw-save-backup", "off") == "on"
            ):
                _keep_previous_save(file_path)
            _write_replace(file_path, blob)
        except Exception as exc:  # noqa: BLE001
            self._report_save_error(f'Could not export "{name}": {exc}', exc)
            return False
        if fmt in {"docx", "docm", "odt", "ott"}:
            self._save_path = file_path  # - Save As retargets Ctrl+S
            self._save_format = fmt
            saved_review = self.runtime.review
            if EditorApp._review_persisted_in_format(fmt, saved_review):
                self._mark_document_clean(self.runtime.doc, saved_review)
                if self._recovery is not None:
                    self._recovery.mark_saved(self.runtime.doc, saved_review)
        self._emit_export_notice(warnings, fmt)
        action = "Saved" if in_place else "Exported"
        self.flash_status(
            f"{action} {name} ({len(blob)} bytes)."
            f"{EditorApp._export_warning_suffix(warnings, fmt)}"
        )
        return True

    def _should_stream_save(self) -> bool:
        """True when a DOCX or DOCM save is big enough to move off the UI thread."""
        return len(self.runtime.doc.blocks) >= ASYNC_SAVE_MIN_BLOCKS

    def _start_stream_save(self, path: Path, fmt: ExportFormat = "docx") -> bool:
        """Save ``path`` through the streaming writer on a daemon worker.

        The UI thread only bakes the review snapshot and copies the export
        inputs; the 423MB XML string and the in-memory zip of the old path
        never exist. The worker writes a sibling temp file and renames it over
        the target, so a crash or a failed export leaves the previous file
        intact. Progress is the temp file's growing size, polled on the UI
        thread; completion arrives through the queued ``_save_finished``
        signal because a worker must never touch a widget.
        """
        if self._torn_down:
            return False
        # A finished worker clears itself only when its queued signal is
        # delivered. Keep the slot occupied until then so a rapid second save
        # cannot overwrite the first worker's temp/target bookkeeping.
        if self._save_worker is not None:
            self.flash_status(f'Could not save "{path.name}": a save is already in progress.')
            return False
        from solidwriting.layout.custom_registry import CustomFontPayload
        from solidwriting.layout.engine import LayoutEngineOptions
        cfg = self.config
        baked = self._prepare_export_document()
        images = dict(registered_images())
        fonts = CustomFontPayload(defs=cfg.fonts, faces=())
        cjk = LayoutEngineOptions(
            cjk_locale=cfg.cjk.locale,
            cjk_fallback=cfg.cjk.fallback_font,
            arabic_fallback=cfg.cjk.arabic_fallback_font,
            hangul_fallback=cfg.cjk.hangul_fallback_font,
            hebrew_fallback=cfg.cjk.hebrew_fallback_font,
        )
        temp = path.with_name(f".{path.name}.part")
        try:
            temp.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass
        self._save_temp_path = temp
        self._save_target_path = path
        self._saving_document = self.runtime.doc
        self._saving_review = self.runtime.review
        self._save_name = path.name
        worker = threading.Thread(
            target=self._run_stream_save,
            args=(
                baked,
                temp,
                path,
                images,
                fonts,
                cjk,
                self.tree if self._layout_complete else None,
                self.setting_value("sw-save-backup", "off") == "on",
                self.runtime.review,
                fmt,
            ),
            daemon=True,
            name="docx-save",
        )
        self._save_worker = worker
        timer = QTimer(self)
        timer.setInterval(250)
        timer.timeout.connect(self._poll_save_progress)
        timer.start()
        self._save_progress_timer = timer
        worker.start()
        self.flash_status(f"Saving {path.name}…")
        return True

    def _run_stream_save(
        self,
        doc: Document,
        temp: Path,
        target: Path,
        images: dict[str, bytes],
        fonts: Any,
        cjk: Any,
        tree: Any,
        backup_enabled: bool = False,
        review: ReviewLayer | None = None,
        fmt: ExportFormat = "docx",
    ) -> None:
        """Worker half of :meth:`_start_stream_save` - no Qt, no engine state."""
        from solidwriting.formats.export_pipeline import (
            has_toc_entries,
            page_of_block_map,
            run_export_to_path,
        )

        payload: tuple[bool, Path, int, tuple[ExportWarning, ...], Exception | None]
        try:
            # Reuse the installed tree's TOC page numbers when the pass is
            # complete. Without this, a live-TOC document pays a second full
            # layout inside the save worker (measured ~38s on schema sample).
            toc_pages = (
                page_of_block_map(tree)
                if tree is not None and has_toc_entries(doc)
                else None
            )
            result = run_export_to_path(
                doc,
                fmt,
                temp,
                images=images,
                fonts=fonts,
                cjk=cjk,
                toc_pages=toc_pages,
                review=review,
            )
            expected = int(result.bytes_written)
            if expected <= 0:
                raise OSError(f"{fmt.upper()} export wrote 0 bytes to {temp}")
            temp_size = temp.stat().st_size
            if temp_size <= 0 or temp_size != expected:
                raise OSError(
                    f"Write verification failed for {temp}: "
                    f"expected {expected} bytes, found {temp_size}"
                )
            if backup_enabled:
                _keep_previous_save(target)
            os.replace(temp, target)
            final_size = target.stat().st_size
            if final_size <= 0 or final_size != expected:
                raise OSError(
                    f"Write verification failed for {target}: "
                    f"expected {expected} bytes, found {final_size}"
                )
            payload = (True, target, final_size, result.warnings, None)
        except Exception as exc:  # noqa: BLE001 - reported on the UI thread
            try:
                temp.unlink()
            except OSError:
                pass
            payload = (False, target, 0, (), exc)
        self._save_finished.emit(payload)

    def _poll_save_progress(self) -> None:
        """Show the streaming save's growing temp-file size."""
        worker = self._save_worker
        temp = self._save_temp_path
        if worker is None or not worker.is_alive() or temp is None:
            return
        try:
            size = temp.stat().st_size
        except OSError:
            return
        self.flash_status(f"Saving {self._save_name} ({size / 1048576.0:.1f} MB)...")

    def _stop_save_progress(self) -> None:
        timer = self._save_progress_timer
        if timer is not None:
            timer.stop()
            timer.deleteLater()
            self._save_progress_timer = None

    def _on_save_finished(self, payload: object) -> None:
        """Apply a worker save's result on the UI thread."""
        self._stop_save_progress()
        self._save_worker = None
        self._save_temp_path = None
        self._save_target_path = None
        saved_doc, self._saving_document = self._saving_document, None
        saved_review, self._saving_review = self._saving_review, None
        ok, target, bytes_written, warnings, error = cast(
            "tuple[bool, Path, int, tuple[ExportWarning, ...], Exception | None]",
            payload,
        )
        if self._torn_down:
            return
        name = target.name
        if not ok:
            self._report_save_error(f'Could not save "{name}": {error}', error)
            return
        self._save_path = target  # - a completed save retargets Ctrl+S
        fmt: ExportFormat = "docm" if target.suffix.lower() == ".docm" else "docx"
        self._save_format = fmt
        review_snapshot = (
            saved_review if saved_review is not None else self.runtime.review
        )
        if (
            saved_doc is not None
            and self.runtime.doc is saved_doc
            and self.runtime.review is review_snapshot
            and EditorApp._review_persisted_in_format(fmt, review_snapshot)
        ):
            self._mark_document_clean(saved_doc, review_snapshot)
            if self._recovery is not None:
                self._recovery.mark_saved(saved_doc, review_snapshot)
        record_recent_document(target)
        self._emit_export_notice(warnings, fmt)
        self.flash_status(
            f"Saved {name} ({bytes_written} bytes)."
            f"{EditorApp._export_warning_suffix(warnings, fmt)}"
        )

    def _in_place_save_format(self) -> ExportFormat | None:
        target = self._save_path
        if target is None:
            return None
        suffix = _target_suffix(target)
        if suffix == ".odt":
            return "odt"
        if suffix == ".ott":
            return "ott"
        if suffix == ".docx":
            return "docx"
        if suffix == ".docm":
            return "docm"
        if _is_content_uri(target):
            if self._save_format == "odt":
                return "odt"
            if self._save_format == "ott":
                return "ott"
            if self._save_format == "docx":
                return "docx"
            if self._save_format == "docm":
                return "docm"
        return None

    def save_docx(self) -> bool:
        target = self._save_path
        fmt = self._in_place_save_format()
        if target is None or fmt is None:
            from solidwriting.ui.settings_support import SAVE_FORMAT_OPTIONS

            allowed = tuple(value for value, _label in SAVE_FORMAT_OPTIONS)
            preferred = self.setting_value("sw-default-save-format", "docx")
            if preferred not in allowed:
                preferred = "docx"
            return self.export_as(cast(Any, preferred))
        return self._save_bytes_to(target, fmt, in_place=True)

    def save_docx_as(self) -> None:
        """Save as DOCX, DOCM, ODT, PDF, RTF, Markdown or HTML through one dialog.

        Successful DOCX, DOCM and ODT saves retarget :attr:`_save_path` through
        :meth:`_save_bytes_to`; other exports leave the current target unchanged.
        """
        from solidwriting.formats.export_types import (
            EXPORT_FORMAT_EXTENSIONS,
            export_format_for_suffix,
        )
        from solidwriting.ui.prefs import read_pref
        from solidwriting.ui.settings_support import SAVE_FORMAT_OPTIONS

        allowed = tuple(value for value, _label in SAVE_FORMAT_OPTIONS)
        preferred = read_pref("sw-default-save-format", allowed) or "docx"
        filters: dict[str, str] = {
            "docx": "OOXML document (*.docx)",
            "docm": "OOXML macro-enabled document (*.docm)",
            "odt": "OpenDocument Text (*.odt)",
            "pdf": "PDF document (*.pdf)",
            "ott": "OpenDocument Text Template (*.ott)",
            "fodt": "OpenDocument Flat XML (*.fodt)",
            "rtf": "Rich Text Format (*.rtf)",
            "markdown": "Markdown (*.md *.markdown)",
            "html": "HTML document (*.html *.htm)",
        }
        if preferred not in filters:
            preferred = "docx"
        default = f"{self.doc_base_name()}.{preferred}"
        path, selected = QFileDialog.getSaveFileName(
            self.window,
            "Save As",
            default,
            ";;".join((filters[preferred], *(v for k, v in filters.items() if k != preferred))),
        )
        if not path:
            return
        label = selected or ""
        if "PDF" in label:
            fmt: ExportFormat = "pdf"
        elif "OpenDocument Text Template" in label or "(*.ott)" in label:
            fmt = "ott"
        elif "OpenDocument Flat" in label:
            fmt = "fodt"
        elif "OpenDocument" in label:
            fmt = "odt"
        elif "macro-enabled" in label.lower() or "(*.docm)" in label.lower():
            fmt = "docm"
        elif "OOXML document" in label:
            fmt = "docx"
        elif "Rich Text" in label:
            fmt = "rtf"
        elif "Markdown" in label:
            fmt = "markdown"
        elif "HTML" in label:
            fmt = "html"
        else:
            fmt = "odt" if preferred == "odt" else "docx"
        if path.startswith("content://"):
            uri_suffix = _target_suffix(path)
            if uri_suffix == ".doc" or (
                uri_suffix == ".docm" and fmt not in ("docx", "docm")
            ):
                self.flash_status(
                    "Choose a different filename to preserve the original document."
                )
                return
            if not label:
                inferred = export_format_for_suffix(uri_suffix) if uri_suffix else None
                if inferred is not None:
                    fmt = inferred
            if uri_suffix == ".docm":
                fmt = "docm"
            self._save_bytes_to(path, fmt)
            return
        target = Path(path)
        suffix = target.suffix.lower()
        if suffix == ".doc" or (suffix == ".docm" and fmt not in ("docx", "docm")):
            self.flash_status(
                "Choose a different filename to preserve the original document."
            )
            return
        if not label:
            inferred = export_format_for_suffix(target.suffix)
            if inferred is not None:
                fmt = inferred
        if suffix == ".docm":
            fmt = "docm"
        allowed = EXPORT_FORMAT_EXTENSIONS.get(fmt, (f".{fmt}",))
        if target.suffix.lower() not in allowed:
            target = target.with_suffix(allowed[0])
        self._save_bytes_to(target, fmt)

    def print_document(self) -> None:
        """Ctrl+P - OOXML's Print chord.
The print pipeline IS the PDF export - a real
        :func:`solidwriting.formats.export_pipeline.run_export` run behind the same save
        dialog - so the chord routes there instead of pretending to a
        ``QPrintDialog`` the document model has nothing to feed. The reference
        implementation has no print surface at all (``Ctrl+P`` appears nowhere
        in its source)."""
        self.export_as("pdf")

    def open_print_preview(self) -> None:
        self.open_start_screen(page="print")

    def _build_print_page(self) -> QWidget:
        from solidwriting.ui.backstage_print import PrintPreview

        return PrintPreview(
            self._print_pages,
            lambda: self.setting_value("sw-print-backgrounds", "on") == "on",
            layout_status=self.layout_snapshot,
            current_page=self._print_current_page,
            selection_range=self._print_selection_range,
            document_title=self.active_document_title,
            markup_decorations=lambda: self.review_decorations,
            theme=self.theme_name,
        )

    def _print_pages(self) -> Sequence[Page] | None:
        snapshot = self.layout_snapshot()
        if snapshot.state != "final":
            return None
        if self.setting_value("sw-print-update-fields", "off") == "on":
            from solidwriting.formats.export_pipeline import resolve_page_refs

            updated = resolve_page_refs(self.runtime.doc, self.tree)
            if updated is not None:
                return create_layout_engine().layout(updated).pages
        return self.tree.pages

    def _print_current_page(self) -> int | None:
        """Return the 1-based page carrying the caret for the Current page option."""
        if self.layout_snapshot().state != "final":
            return None
        total = len(self.tree.pages)
        if total == 0:
            return None
        selection = self.runtime.selection
        if selection is None:
            return 1
        try:
            rect = self._caret_of(selection.focus, materialize=False)
        except Exception:  # noqa: BLE001 - fall back to the last known page
            rect = None
        if rect is not None and 0 <= rect.page_index < total:
            return rect.page_index + 1
        hint = getattr(self, "_current_page_index", None)
        if isinstance(hint, int) and 0 <= hint < total:
            return hint + 1
        return 1

    def _print_selection_range(self) -> tuple[int, int] | None:
        """Return the inclusive 1-based page range touched by the selection."""
        if self.layout_snapshot().state != "final":
            return None
        selection = self.runtime.selection
        if selection is None or selection.is_collapsed:
            return None
        total = len(self.tree.pages)
        if total == 0:
            return None
        scope = self._scope_for(selection.anchor) or self._scope_for(selection.focus)
        try:
            rects = geometry_selection_rects(self.tree, selection, scope)
        except Exception:  # noqa: BLE001 - stale selection resolves to no range
            return None
        pages = [rect.page_index for rect in rects if 0 <= rect.page_index < total]
        if not pages:
            return None
        return min(pages) + 1, max(pages) + 1

    def recovery_session(self) -> RecoverySession:
        from solidwriting.model.recovery import RecoveryStore
        from solidwriting.ui.backstage_recover import RecoverySession
        from solidwriting.ui.preference_store import preference_directory

        if self._recovery is None:
            self._recovery = RecoverySession(
                RecoveryStore(preference_directory() / "recovery"),
                lambda: self.runtime.doc,
                self.active_document_title,
                registered_images,
                self,
                review=lambda: self.runtime.review,
            )
            self._recovery.set_enabled(
                not self.readonly and self.setting_value("sw-autorecovery", "on") == "on"
            )
            self._recovery.set_clean_state(self._clean_doc, self._clean_review)
        return self._recovery

    def save_recovery_snapshot(self) -> Path | None:
        """Synchronously persist the current document as an encrypted recovery draft."""
        return self.recovery_session().capture_now()

    def _build_recover_page(self) -> QWidget:
        from solidwriting.ui.backstage_recover import RecoverPage

        return RecoverPage(
            self.recovery_session().store,
            self.restore_recovery_draft,
            theme=self.theme_name,
            continue_without_restoring=self.close_start_screen,
        )

    def restore_recovery_draft(self, draft_id: str) -> None:
        recovery = self.recovery_session()
        document, title, media, review = recovery.store.restore_with_review(draft_id)
        for src, blob in media.items():
            register_image(src, blob)
        self.replace_document(document)
        if review is not None:
            self._clean_review = review
            self.runtime.seed_review(review)
            recovery.reset_review(review)
        self.set_doc_title(title)
        self.close_start_screen()
        self.flash_status(f"Opened {title} as an unsaved copy.")

    def new_document(self) -> None:
        """Ctrl+N - a blank document.
        OOXML's New goes through the same swap ``File ▸ Open`` uses
        (:meth:`replace_document` - fresh undo history, cleared selection/
        search/crop state, and the old :attr:`_save_path` dies with the old
        ``solidwriting.formats.builder.DocumentBuilder.create().build()`` ``run_solidwriting.py``
        mounts with no argument."""
        from solidwriting.formats.builder import DocumentBuilder

        self.replace_document(DocumentBuilder.create().build())
        self.set_doc_title("Untitled document")
        self.flash_status("New blank document.")
        if self._backstage is not None and self.root_stack.currentWidget() is self._backstage:
            self.close_start_screen()

    def _open_tabs_at(self, idx: int | None = None) -> None:
        self.open_tabs_dialog(select_index=idx)

    def open_tabs_dialog(self, *, select_index: int | None = None) -> Any:
        """Open the native Tabs dialog for the paragraph under the caret."""
        if self.readonly:
            return None
        from solidwriting.editor.commands import set_tab_stops_cmd
        from solidwriting.ui.tabs_dialog import TabsDialogOptions, show_tabs_dialog

        para = self._caret_paragraph()
        initial = tuple(para.style.tab_stops or ()) if para is not None else ()
        unit = cast(Literal["in", "cm", "mm", "pt"], _current_ruler_unit())

        def _apply(stops: tuple[Any, ...]) -> None:
            self.runtime.dispatch(set_tab_stops_cmd(replace_stops=stops))
            self.refresh_ruler()
            self.focus_editor()

        return show_tabs_dialog(
            TabsDialogOptions(
                initial_stops=initial,
                on_apply=_apply,
                unit=unit,
                select_index=select_index,
                theme=self.theme_name,
            )
        )

    def _update_h_ruler_guide(self, x: float | None) -> None:
        if x is None:
            self._ruler_guide.clear()
        else:
            accent = colors_for(self.theme_name).accent
            self._ruler_guide.show_vertical(x, accent)

    def _update_v_ruler_guide(self, y: float | None) -> None:
        if y is None:
            self._ruler_guide.clear()
        else:
            accent = colors_for(self.theme_name).accent
            self._ruler_guide.show_horizontal(y, accent)

    def _switch_band_story(self) -> None:
        story = self.band_story()
        if story is None:
            return
        next_band: Literal["header", "footer"] = (
            "footer" if story.band == "header" else "header"
        )
        self.enter_band_story(next_band)

    def open_create_style_from_selection(self) -> Any:
        """Prompt for a style name and create a style from the current selection."""
        if self.readonly:
            return None
        from solidwriting.editor.commands import create_style_from_selection
        from solidwriting.ui.input_dialog import InputDialogOptions, show_input_dialog

        def _submit(name: str) -> None:
            cleaned = name.strip()
            if not cleaned:
                return
            self.runtime.dispatch(create_style_from_selection(cleaned))
            if self._ribbon_ctl is not None:
                self._ribbon_ctl.sync_toolbar()
            self.flash_status(f"Created style '{cleaned}'.")
            self.focus_editor()

        return show_input_dialog(
            InputDialogOptions(
                title="Create Style from Selection",
                label="Style name",
                placeholder="e.g. Callout Heading",
                ok_label="Create",
                validate=lambda s: None if s.strip() else "Enter a style name.",
                on_submit=_submit,
                theme=self.theme_name,
            )
        )

    def toggle_focus_view(self) -> bool:
        """Toggle distraction-free Focus / Reading View (hides ribbon & side panes)."""
        self._focus_view = not self._focus_view
        self.focus_view_btn.setChecked(self._focus_view)
        mobile = self.platform_profile.is_mobile
        if self._focus_view:
            self._focus_saved_panes = (
                self.outline_open(),
                not self.inspector.isHidden(),
                not self.review.isHidden(),
            )
            if mobile:
                # Keep the mobile shell bar (and its exit/focus control)
                # visible so focus mode can never trap a touch user.
                self.toolbar._top_strip.setVisible(False)
                self.toolbar.set_collapsed(True)
                self.toolbar._title_bar.setVisible(True)
            else:
                self.toolbar.hide()
            self.set_outline_open(False)
            self.set_inspector_open(False)
            self.set_review_open(False)
            self.flash_status("Focus View enabled. Click Focus again to restore toolbars.")
        else:
            if not self.readonly:
                if mobile:
                    self.toolbar._top_strip.setVisible(True)
                    self.toolbar.show()
                    self._apply_platform_chrome()
                    self.apply_responsive_layout(self.window.width(), self.window.height())
                else:
                    self.toolbar.show()
            nav_was, insp_was, rev_was = self._focus_saved_panes
            if nav_was:
                self.set_outline_open(True)
            if insp_was:
                self.set_inspector_open(True)
            if rev_was:
                self.set_review_open(True)
            self.flash_status("Exited Focus View.")
        self.toolbar.mobile_focus_btn.setChecked(self._focus_view)
        self.focus_editor()
        return self._focus_view

    def open_go_to_dialog(self) -> Any:
        """Open the Go To dialog (Page / Heading / Bookmark / Table)."""
        from solidwriting.model.position import DocPosition, DocSelection
        from solidwriting.ui.go_to_dialog import GoToDialogOptions, show_go_to_dialog

        doc = self.runtime.doc
        snapshot = self.layout_snapshot()
        final_pages = (
            snapshot.final_page_count
            if snapshot.state == "final" and snapshot.final_page_count is not None
            else None
        )

        headings: list[tuple[str, str]] = []
        tables: list[tuple[str, str]] = []
        table_idx = 0
        for blk in doc.blocks:
            if blk.kind == "paragraph":
                sid = blk.style.named_style or ""
                if sid.lower().startswith("heading"):
                    txt = "".join(r.text for r in blk.runs).strip() or "(empty heading)"
                    headings.append((blk.id, f"{sid}: {txt[:60]}"))
            elif blk.kind == "table":
                table_idx += 1
                rows_n = len(blk.rows)
                cols_n = len(blk.rows[0].cells) if blk.rows else 0
                tables.append((blk.id, f"Table {table_idx} ({rows_n}x{cols_n})"))

        bookmarks = tuple((bname, bname) for bname in (doc.bookmarks or {}))

        def _go_page(page_num: int) -> None:
            snap = self.layout_snapshot()
            if snap.state != "final" or snap.final_page_count is None:
                return
            total_pages = max(1, snap.final_page_count)
            idx = max(0, min(total_pages - 1, page_num - 1))
            if idx < self.view.layer.page_box_count():
                _left, top, _w, _h = self.view.layer.page_geometry(idx)
                zoom = self.view.layer.get_zoom()
                self.view.verticalScrollBar().setValue(round(top * zoom))
                self.refresh_status()
                self.focus_editor()

        def _go_block(block_id: str) -> None:
            for blk in self.runtime.doc.blocks:
                if blk.id == block_id:
                    target_id = block_id
                    if blk.kind == "table" and blk.rows and blk.rows[0].cells:
                        first_b = blk.rows[0].cells[0].blocks[0]
                        target_id = first_b.id
                    pos = DocPosition(block_id=target_id, offset=0)
                    self.set_selection(DocSelection(anchor=pos, focus=pos))
                    self.focus_editor()
                    return

        def _go_bookmark(name: str) -> None:
            self.reveal_bookmark(name)
            self.focus_editor()

        current_page = (
            max(1, min(final_pages, getattr(self, "_current_page_index", 0) + 1))
            if final_pages is not None
            else 1
        )
        handle: Any = None
        unsubscribe: Callable[[], None] | None = None

        def _sync_layout(snap: LayoutSnapshot) -> None:
            if handle is None:
                return
            if snap.state == "final" and snap.final_page_count is not None:
                total_pages = snap.final_page_count
                handle.set_page_count(
                    total_pages,
                    max(
                        1,
                        min(
                            total_pages,
                            getattr(self, "_current_page_index", 0) + 1,
                        ),
                    ),
                    pages_are_final=True,
                )
            else:
                handle.set_page_count(None, pages_are_final=False)

        def _on_close() -> None:
            nonlocal unsubscribe
            if unsubscribe is not None:
                unsubscribe()
                unsubscribe = None

        handle = show_go_to_dialog(
            GoToDialogOptions(
                page_count=final_pages,
                pages_are_final=final_pages is not None,
                current_page=current_page,
                headings=tuple(headings),
                bookmarks=bookmarks,
                tables=tuple(tables),
                on_go_page=_go_page,
                on_go_heading=_go_block,
                on_go_bookmark=_go_bookmark,
                on_go_table=_go_block,
                on_close=_on_close,
                theme=self.theme_name,
            )
        )
        unsubscribe = self._subscribe_layout_status(_sync_layout)
        return handle

    def _word_count_document_stats(
        self, doc: Document, snapshot: LayoutSnapshot
    ) -> Any:
        from solidwriting.ui.word_count_dialog import WordCountStats

        is_final = snapshot.state == "final" and snapshot.final_page_count is not None
        tables = sum(1 for b in doc.blocks if b.kind == "table")
        paras = 0
        words = 0
        chars_with = 0
        chars_no = 0
        for blk in doc.blocks:
            if blk.kind == "paragraph":
                paras += 1
                txt = "".join(r.text for r in blk.runs)
                words += len(txt.split())
                chars_with += len(txt)
                chars_no += sum(1 for ch in txt if not ch.isspace())
            elif blk.kind == "table":
                for row in blk.rows:
                    for cell in row.cells:
                        for cb in cell.blocks:
                            if cb.kind == "paragraph":
                                paras += 1
                                txt = "".join(r.text for r in cb.runs)
                                words += len(txt.split())
                                chars_with += len(txt)
                                chars_no += sum(1 for ch in txt if not ch.isspace())
        total_lines = 0
        if is_final:
            total_lines = sum(
                len(pb.lines)
                for pg in self.tree.pages
                for pb in pg.blocks
                if hasattr(pb, "lines") and pb.lines
            )
        pages = snapshot.final_page_count if is_final else None
        return WordCountStats(
            pages=pages,
            words=words,
            chars_no_spaces=chars_no,
            chars_with_spaces=chars_with,
            paragraphs=paras,
            lines=max(paras, total_lines) if is_final else 0,
            tables=tables,
            pages_are_final=is_final,
            lines_are_final=is_final,
        )

    def open_word_count_dialog(self) -> Any:
        """Open the native Word Count & Statistics dialog (Document + Selection)."""
        from solidwriting.ui.word_count_dialog import (
            WordCountDialogOptions,
            WordCountStats,
            show_word_count_dialog,
        )

        doc_stats = self._word_count_document_stats(self.runtime.doc, self.layout_snapshot())
        sel_stats: WordCountStats | None = None
        sel = self.runtime.selection
        if sel is not None and sel.anchor != sel.focus:
            sel_txt = self.selected_plain_text() if hasattr(self, "selected_plain_text") else ""
            if sel_txt:
                sel_paras = max(1, sel_txt.count("\n") + 1)
                sel_stats = WordCountStats(
                    pages=1,
                    words=len(sel_txt.split()),
                    chars_no_spaces=sum(1 for ch in sel_txt if not ch.isspace()),
                    chars_with_spaces=len(sel_txt),
                    paragraphs=sel_paras,
                    lines=sel_paras,
                    tables=0,
                )
        handle: Any = None
        unsubscribe: Callable[[], None] | None = None

        def _sync_layout(snap: LayoutSnapshot) -> None:
            if handle is None:
                return
            stats = self._word_count_document_stats(self.runtime.doc, snap)
            handle.update_document(stats)

        def _on_close() -> None:
            nonlocal unsubscribe
            if unsubscribe is not None:
                unsubscribe()
                unsubscribe = None

        handle = show_word_count_dialog(
            WordCountDialogOptions(
                document=doc_stats,
                selection=sel_stats,
                on_close=_on_close,
                theme=self.theme_name,
            )
        )
        unsubscribe = self._subscribe_layout_status(_sync_layout)
        return handle

    def open_paste_special_dialog(self) -> Any:
        """Open the native Paste Special dialog (Formatted vs Unformatted Plain Text)."""
        from solidwriting.ui.paste_special_dialog import (
            PasteSpecialDialogOptions,
            show_paste_special_dialog,
        )

        def _do_paste(mode: Literal["formatted", "plain"]) -> None:
            if self.readonly or self.runtime.mode != "edit" or self._sdt_blocks_edit():
                return
            if mode == "plain":
                self.paste_plain_text()
            else:
                self.paste()
            self.focus_editor()

        return show_paste_special_dialog(
            PasteSpecialDialogOptions(on_paste=_do_paste, theme=self.theme_name)
        )

    def paste_plain_text(self) -> bool:
        """Paste clipboard text without formatting (splits multi-line text cleanly)."""
        if self.readonly or self.runtime.mode != "edit" or self._sdt_blocks_edit():
            return False
        self._finish_async_copy(wait=True)
        clip = QApplication.clipboard()
        plain = clip.text() if clip is not None else ""
        if not plain:
            return False
        self._paste_text(plain)
        return True

    def open_date_time_dialog(self) -> Any:
        """Open the native Date & Time dialog (insert static text or live DATE field)."""
        from solidwriting.editor.commands import insert_field_cmd
        from solidwriting.model.document import FieldSpecDate
        from solidwriting.ui.date_time_dialog import (
            DateTimeDialogOptions,
            show_date_time_dialog,
        )

        def _do_insert(rendered: str, ooxml_fmt: str, update_auto: bool) -> None:
            if update_auto:
                self.runtime.dispatch(insert_field_cmd(FieldSpecDate(format=ooxml_fmt)))
            else:
                self.runtime.dispatch(insert_text(rendered))
            self.focus_editor()

        return show_date_time_dialog(
            DateTimeDialogOptions(on_insert=_do_insert, theme=self.theme_name)
        )

    def open_bookmarks_dialog(self) -> Any:
        """Open the native Bookmarks dialog (Add / Go To / Delete)."""
        from solidwriting.editor.commands import add_bookmark_cmd, remove_bookmark_cmd
        from solidwriting.ui.bookmarks_dialog import (
            BookmarksDialogOptions,
            show_bookmarks_dialog,
        )

        names = tuple((self.runtime.doc.bookmarks or {}).keys())

        def _add(name: str) -> None:
            self.runtime.dispatch(add_bookmark_cmd(name))
            self.refresh_bookmarks()

        def _goto(name: str) -> None:
            self.reveal_bookmark(name)
            self.focus_editor()

        def _delete(name: str) -> None:
            self.runtime.dispatch(remove_bookmark_cmd(name))
            self.refresh_bookmarks()

        return show_bookmarks_dialog(
            BookmarksDialogOptions(
                bookmarks=names,
                on_add=_add,
                on_go_to=_goto,
                on_delete=_delete,
                theme=self.theme_name,
            )
        )

    def apply_hyphenation_settings(
        self,
        *,
        auto_hyphenation: bool,
        do_not_hyphenate_caps: bool = False,
        hyphenation_zone_px: float | None = None,
        consecutive_hyphen_limit: int | None = None,
    ) -> None:
        """Update document-wide hyphenation settings and relayout."""
        updated = replace(
            self.runtime.doc,
            auto_hyphenation=bool(auto_hyphenation),
            do_not_hyphenate_caps=bool(do_not_hyphenate_caps),
            hyphenation_zone_px=hyphenation_zone_px,
            consecutive_hyphen_limit=consecutive_hyphen_limit,
        )
        self.replace_document(updated)
        self.flash_status(
            "Automatic hyphenation enabled."
            if auto_hyphenation
            else "Automatic hyphenation disabled."
        )

    def open_hyphenation_dialog(self) -> Any:
        """Open the native Hyphenation dialog for document-wide hyphenation settings."""
        from solidwriting.ui.hyphenation_dialog import (
            HyphenationDialogOptions,
            show_hyphenation_dialog,
        )

        doc = self.runtime.doc

        def _apply(
            auto: bool,
            skip_caps: bool,
            zone_px: float | None,
            limit: int | None,
        ) -> None:
            self.apply_hyphenation_settings(
                auto_hyphenation=auto,
                do_not_hyphenate_caps=skip_caps,
                hyphenation_zone_px=zone_px,
                consecutive_hyphen_limit=limit,
            )
            self.focus_editor()

        return show_hyphenation_dialog(
            HyphenationDialogOptions(
                auto_hyphenation=doc.auto_hyphenation is True,
                do_not_hyphenate_caps=doc.do_not_hyphenate_caps is True,
                hyphenation_zone_px=doc.hyphenation_zone_px,
                consecutive_hyphen_limit=doc.consecutive_hyphen_limit,
                on_apply=_apply,
                theme=self.theme_name,
            )
        )

    def save_protected_document(
        self,
        path: str | Path,
        password: str,
        *,
        fmt: ExportFormat | None = None,
    ) -> bool:
        """Export and atomically save the current document encrypted with ``password``."""
        if not password:
            self.flash_status("Password cannot be empty.")
            return False
        from tempfile import NamedTemporaryFile

        from unified_libs.ooxml_crypto import encrypt_odt, encrypt_ooxml_agile

        from solidwriting.formats.export_pipeline import run_export
        from solidwriting.formats.export_types import export_format_for_suffix

        target = Path(path)
        chosen = fmt or export_format_for_suffix(target.suffix) or "docx"
        if chosen not in ("docx", "docm", "odt", "ott"):
            self.flash_status(
                "Password protection is supported for DOCX, DOCM, ODT, and OTT files."
            )
            return False
        images = registered_images()
        exported = run_export(self.runtime.doc, chosen, images=images)
        if chosen in ("docx", "docm"):
            payload = encrypt_ooxml_agile(exported.bytes, password)
        else:
            payload = encrypt_odt(exported.bytes, password)
        tmp: Path | None = None
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=target.parent, suffix=".part", delete=False) as handle:
                tmp = Path(handle.name)
                handle.write(payload)
            tmp.replace(target)
            tmp = None
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
        self.flash_status(f'Saved password-protected "{target.name}".')
        return True

    def compare_documents(
        self,
        other_path: str | Path | None = None,
        *,
        password: str | None = None,
    ) -> Any:
        """Compare the active document against another file and preview Track Changes."""
        from solidwriting.formats.document_input import load_document_bytes
        from solidwriting.model.diff import build_tracked_changes_document, diff_documents
        from solidwriting.ui.compare_dialog import CompareDialogOptions, show_compare_dialog

        if other_path is None:
            chosen, _ = QFileDialog.getOpenFileName(
                self.window,
                "Compare With Document",
                "",
                "Documents (*.docx *.docm *.odt *.ott *.fodt *.doc *.rtf *.md *.html *.txt)",
            )
            if not chosen:
                return None
            target = Path(chosen)
        else:
            target = Path(other_path)

        raw_bytes = target.read_bytes()
        current_password = password
        loaded: Any = None
        while True:
            try:
                loaded = load_document_bytes(
                    raw_bytes, target.name, password=current_password
                )
                break
            except Exception as exc:  # noqa: BLE001
                if self._can_retry_with_password(exc):
                    entered = self.prompt_document_password(
                        target.name, retry=current_password is not None
                    )
                    if entered is None:
                        self.flash_status(
                            f'Comparison with "{target.name}" cancelled (password required).'
                        )
                        return None
                    current_password = entered
                    continue
                self.flash_status(f'Could not compare "{target.name}": {exc}')
                return None

        base_doc = self.runtime.doc
        diff = diff_documents(base_doc, loaded.doc)

        def _open_tracked() -> None:
            tracked_doc, review_layer = build_tracked_changes_document(base_doc, loaded.doc)
            self.replace_document(tracked_doc)
            self.runtime.review = review_layer
            self.refresh_review()
            self.set_review_open(True)
            self.flash_status(f'Opened comparison with "{target.name}" as Track Changes.')

        def _save_tracked() -> None:
            from solidwriting.formats.export_pipeline import run_export

            suggested = f"{self.doc_base_name()}_compared.docx"
            out_path, _ = QFileDialog.getSaveFileName(
                self.window,
                "Save Track Changes DOCX",
                suggested,
                "OOXML document (*.docx)",
            )
            if not out_path:
                return
            tracked_doc, _review = build_tracked_changes_document(base_doc, loaded.doc)
            images = {
                **registered_images(),
                **{m.src: m.bytes for m in (getattr(loaded, "media", ()) or ())},
            }
            exported = run_export(tracked_doc, "docx", images=images)
            Path(out_path).write_bytes(exported.bytes)
            self.flash_status(f'Saved Track Changes comparison to "{Path(out_path).name}".')

        return show_compare_dialog(
            CompareDialogOptions(
                base_label=self.doc_base_name(),
                revised_label=target.name,
                diff=diff,
                on_open_tracked=_open_tracked,
                on_save_tracked=_save_tracked,
                theme=self.theme_name,
            )
        )

    def open_columns_dialog(self) -> Any:
        """Open the native Columns dialog (1/2/3 presets + custom count & spacing)."""
        from solidwriting.editor.commands import apply_page_setup
        from solidwriting.model.document import ColumnsSpec
        from solidwriting.ui.columns_dialog import ColumnsDialogOptions, show_columns_dialog

        cur = page_setup_at(self.runtime.state())
        cols = cur.columns
        init_count = cols.count if cols is not None else 1
        init_space = cols.gap_px if cols is not None else 48.0

        def _apply(count: int, gap_px: float) -> None:
            spec = None if count <= 1 else ColumnsSpec(count=count, gap_px=gap_px)
            self.runtime.dispatch(apply_page_setup(replace(cur, columns=spec)))
            self.focus_editor()

        return show_columns_dialog(
            ColumnsDialogOptions(
                initial_count=init_count,
                initial_spacing_px=init_space,
                on_apply=_apply,
                theme=self.theme_name,
            )
        )

    def _backstage_doc_info(self) -> dict[str, str]:
        doc = self.runtime.doc
        tables = sum(1 for b in doc.blocks if b.kind == "table")
        media = sum(1 for b in doc.blocks if b.kind in ("image", "shape"))
        plain_text = self.current_plain_text()
        chars_all = len(plain_text)
        chars_nosp = len("".join(plain_text.split()))
        words_cnt = len(plain_text.split())
        path = self._save_path
        path_is_uri = _is_content_uri(path)
        loc = str(path) if path is not None else "Unsaved draft"
        suffix = _target_suffix(path) if path is not None else ""
        if suffix:
            fmt = suffix.upper().lstrip(".")
        elif path_is_uri and self._save_format in {"docx", "docm", "odt"}:
            fmt = self._save_format.upper()
        else:
            fmt = "DOCX (in memory)"
        size_txt = "-"
        if path is not None:
            try:
                if path_is_uri:
                    from solidwriting.ui.android_entry import content_uri_size

                    sz = content_uri_size(path)
                else:
                    local = Path(path)
                    sz = local.stat().st_size if local.is_file() else 0
            except OSError:
                sz = 0
            if sz > 0:
                size_txt = f"{sz / 1024:.1f} KB" if sz >= 1024 else f"{sz} B"
        sec = doc.section
        w_in = round(sec.page_width_px / 96.0, 2)
        h_in = round(sec.page_height_px / 96.0, 2)
        margins = (
            f"L {round(sec.margin_px.left / 96.0, 2)}\" · "
            f"R {round(sec.margin_px.right / 96.0, 2)}\""
        )
        sec_cnt = 1 + sum(1 for b in doc.blocks if b.kind == "section_break")
        style_cnt = len(doc.stylesheet.styles) if doc.stylesheet is not None else 0
        has_hdr = bool(sec.header)
        has_ftr = bool(sec.footer)
        snapshot = self.layout_snapshot()
        if snapshot.state == "final" and snapshot.final_page_count is not None:
            pages_text = str(snapshot.final_page_count)
        elif snapshot.state == "abandoned":
            pages_text = LAYOUT_PAUSED_TEXT
        else:
            pages_text = PAGES_PREPARING_TEXT
        return {
            "title": self.window.windowTitle() or "Untitled document",
            "location": loc,
            "format": fmt,
            "size": size_txt,
            "pages": pages_text,
            "words": f"{words_cnt} word{'' if words_cnt == 1 else 's'}",
            "chars": f"{chars_all} chars",
            "chars_no_spaces": f"{chars_nosp} chars",
            "blocks": str(len(doc.blocks)),
            "tables": str(tables),
            "media": str(media),
            "styles": str(style_cnt),
            "page_setup": f"{w_in}\" x {h_in}\" ({margins})",
            "sections": (
                f"{sec_cnt} section(s), "
                f"Header {'yes' if has_hdr else 'empty'}, "
                f"Footer {'yes' if has_ftr else 'empty'}"
            ),
            "language": self.setting_value("sw-proof-language", "en_US"),
            "author": self.get_author_name() or "Anonymous",
        }

    def enter_no_document_state(self) -> None:
        """Show the shell without an open document or page area."""
        if getattr(self, "_read_mode_active", False):
            self.toggle_read_mode(False)
        self._document_open = False
        self._save_path = None
        self._save_format = None
        self._doc_dirty = False
        self._autosave_timer.stop()
        self._container.set_doc_title("")
        self.refresh_title_status()
        if self._backstage is not None:
            self._backstage.sync_document_state()

    def close_document(self) -> None:
        """Close the current document, keeping the app open on Start."""
        from solidwriting.formats.builder import DocumentBuilder

        self.replace_document(DocumentBuilder.create().build())
        self.enter_no_document_state()
        self.open_start_screen(page="home")

    def close_start_screen(self) -> None:
        """Return from the in-window Backstage view back to the document editor."""
        from solidwriting.ui.start_screen import clear_pending_template_thumbnails

        clear_pending_template_thumbnails()
        if not self.has_open_document():
            if self._backstage is not None:
                self._backstage.select_page("home")
            return
        if self._backstage_surface is not None:
            surf = self._backstage_surface
            self._backstage_surface = None
            surf.release()
        self.root_stack.setCurrentWidget(self.editor_shell)
        self._start_screen = None
        self.root.setProperty("mobile-drawer-open", False)
        self.focus_editor()

    def open_start_screen(self, *, page: str = "home") -> StartScreenHandle:
        """Open the in-window Backstage Start Screen inside the main window."""
        if self._backstage is None:

            def on_template(template_id: str) -> None:
                from solidwriting.ui.start_screen import STARTER_TEMPLATES

                self.replace_document(build_starter_document(template_id))
                title_map = {t.id: t.title for t in STARTER_TEMPLATES}
                title_map["blank"] = "Untitled document"
                title_map["resume"] = "Resume"
                chosen_title = title_map.get(template_id, "Untitled document")
                self.set_doc_title(chosen_title)
                self.flash_status(f"Created {chosen_title}.")

            self._backstage = BackstageView(
                BackstageOptions(
                    on_back=self.close_start_screen,
                    has_document=self.has_open_document,
                    on_save=self.save_docx,
                    on_save_as=self.save_docx_as,
                    on_close_document=self.close_document,
                    on_export_diagnostics=self.export_diagnostics,
                    on_new_template=on_template,
                    on_open_file=self.open_docx,
                    on_open_recent=lambda p: self.open_docx_path_async(p),
                    on_open_template_file=self.open_template_copy,
                    on_export_docx=lambda: self.export_as("docx"),
                    on_export_odt=lambda: self.export_as("odt"),
                    on_export_pdf=lambda: self.export_as("pdf"),
                    on_export_format=lambda fmt: self.export_as(cast(Any, fmt)),
                    on_open_settings=lambda: (
                        self._ribbon_ctl.open_settings() if self._ribbon_ctl is not None else None
                    ),
                    build_options_page=lambda: (
                        self._ribbon_ctl.create_backstage_options()
                        if self._ribbon_ctl is not None else None
                    ),
                    build_print_page=self._build_print_page,
                    build_recover_page=self._build_recover_page,
                    get_doc_info=self._backstage_doc_info,
                    get_autosave=self.is_autosave_enabled,
                    set_autosave=lambda on: self.set_autosave_enabled(on),
                    theme=self.theme_name,
                    platform_profile=self.platform_profile,
                ),
                self.root_stack,
            )
            self.root_stack.addWidget(self._backstage)

        self._backstage.select_page(page)
        self.root_stack.setCurrentWidget(self._backstage)
        self._backstage.setFocus()
        if self._backstage_surface is None:
            self._backstage_surface = open_surface(
                ManagedSurface(
                    el=_FindSurfaceEl(cast(Any, self._backstage)),
                    close=self.close_start_screen,
                    kind="overlay",
                )
            )
        handle = StartScreenHandle(dialog=self._backstage, close=self.close_start_screen)
        self._start_screen = handle
        return handle

    def open_template_copy(self, path: Path) -> bool:
        """Create a new unsaved document from an external template."""
        from solidwriting.formats.document_input import load_document_bytes

        if path.suffix.lower() not in {".dotx", ".ott"}:
            return False
        try:
            result = load_document_bytes(path.read_bytes(), path.name)
        except Exception as error:  # noqa: BLE001 - show import failures in the shell
            QMessageBox.warning(self.window, "Open Template", str(error))
            return False
        for medium in result.media:
            register_image(medium.src, medium.bytes)
        self.replace_document(result.doc)
        self.set_doc_title(path.name)
        self.flash_status(f"Created a new document from {path.name}.")
        return True

    def _apply_author_to_runtime(self, name: str) -> None:
        """Apply a review author display name without writing a preference."""
        from solidwriting.model.change import UserInfo
        from solidwriting.ui.settings_support import resolve_author_name

        cleaned = resolve_author_name(name)
        parts = cleaned.split(None, 1)
        first = parts[0]
        last = parts[1] if len(parts) > 1 else ""
        self.runtime.set_user(UserInfo(id="local-user", first_name=first, last_name=last))

    def get_author_name(self) -> str:
        """Return the saved author display name for comments and suggestions."""
        from solidwriting.ui.preference_store import preference_store
        from solidwriting.ui.settings_support import resolve_author_name

        saved = preference_store().get_item("sw-author-name")
        if saved is not None and saved.strip():
            return saved.strip()
        user = self.runtime._review_author()
        full = f"{user.first_name} {user.last_name}".strip()
        if full and full != "Anonymous":
            return full
        return resolve_author_name(None)

    def set_author_name(self, name: str) -> str:
        """Persist the author display name and apply it to the active runtime."""
        from solidwriting.ui.preference_store import preference_store
        from solidwriting.ui.settings_support import resolve_author_name

        cleaned = name.strip()
        preference_store().set_item("sw-author-name", cleaned)
        effective = resolve_author_name(cleaned)
        self._apply_author_to_runtime(effective)
        return effective

    def menubar_always_visible(self) -> bool:
        """Whether the Windows/Linux top menu bar is pinned visible."""
        from solidwriting.ui.preference_store import preference_store

        return preference_store().get_item("sw-menubar-always") == "1"

    def set_menubar_always_visible(self, always: bool) -> bool:
        """Persist menu bar visibility preference and apply it immediately."""
        from solidwriting.ui.preference_store import preference_store

        preference_store().set_item("sw-menubar-always", "1" if always else "0")
        if sys.platform != "darwin":
            mb = self.window.menuBar()
            if mb is not None:
                mb.setVisible(always)
        return always

    @property
    def ribbon(self) -> RibbonHost:
        """The ribbon mount."""
        return self.toolbar

    def ribbon_context(self) -> RibbonContext:
        """Build the ribbon context handed to commands."""
        return RibbonContext(
            get_document=lambda: self.runtime.doc,
            get_selection=lambda: self.runtime.selection,
            insert_text=self.insert_text,
            get_mode=lambda: self.runtime.mode,
            set_mode=self.runtime.set_mode,
            run_command=self.run_registered_command,
            emit=self.emit_event,
            register_cleanup=self.register_cleanup,
        )

    def emit_event(self, name: str, payload: Any) -> None:
        if self._on_event is not None:
            self._on_event(name, payload)

    def _open_external_url(self, href: str) -> None:
        """Open a link through the embedder hook, or directly.

        Only ``http``, ``https`` and ``mailto`` URLs are accepted. Control
        characters and executable/data/file schemes are rejected before the
        URL reaches Qt, the embedder hook, or the operating system.
        """
        if not isinstance(href, str):
            return
        if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in href):
            return
        raw = href.strip()
        if not raw:
            return
        url = QUrl(raw)
        scheme = url.scheme().lower()
        if not url.isValid() or scheme not in {"http", "https", "mailto"}:
            return
        if scheme in {"http", "https"} and not url.host():
            return
        if self._on_event is not None:
            self.emit_event("openUrl", raw)
            return
        QDesktopServices.openUrl(url)

    def register_cleanup(self, target: Callable[[], None]) -> None:
        self._cleanups.append(target)

    def build_ribbon(self) -> None:
        if self._ribbon_ctl is not None:
            return
        # the ribbon mounts on demand.
        from solidwriting.ui.ribbon_commands import build_ribbon

        self._ribbon_ctl = build_ribbon(self, self.customize_ribbon)
        self.toolbar.set_theme(self.theme_name)
        self.apply_interface_language(self.setting_value("sw-interface-language", "en"))
        # The font/size/style/mode combos must stay out of Qt's focus
        # chain, or a click on them takes the keyboard from the view and the
        # next keystroke is swallowed. The ribbon is built on demand, so the
        # policy is applied right here, once, on the live chrome.
        self._no_focus_chrome()

    def register_command(self, command: EditorCommand) -> bool:
        """The binding table is re-resolved on every accepted registration. Reported conflicts
        are deduped so re-resolving never repeats a warning."""
        if command.id in self.commands:
            print(f'[solidwriting] commands: duplicate command id "{command.id}" ignored')
            return False
        self.commands[command.id] = command
        self._resolve_bindings()
        return True

    def _resolve_bindings(self) -> None:
        if not self.commands:
            self.bindings = ()
            return
        result = resolve_command_bindings(tuple(self.commands.values()), IS_MAC)
        for conflict in result.conflicts:
            key = (conflict.raw, conflict.command_id, conflict.held_by)
            if key in self._reported_conflicts:
                continue
            self._reported_conflicts.add(key)
            print(
                f'[solidwriting] commands: keybinding "{conflict.raw}" for '
                f'"{conflict.command_id}" is already bound to "{conflict.held_by}" (ignored)'
            )
        for command_id in result.duplicate_ids:
            if command_id in self._reported_duplicates:
                continue
            self._reported_duplicates.add(command_id)
            print(f'[solidwriting] commands: duplicate command id "{command_id}" ignored')
        self.bindings = result.bindings

    def run_registered_command(self, command_id: str) -> bool:
        command = self.commands.get(command_id)
        if command is None or self._ctx is None:
            return False
        try:
            command.run(self._ctx)
        except Exception as err:  # noqa: BLE001
            print(f'[solidwriting] command "{command_id}" run() threw', err)
        return True

    @property
    def _ctx(self) -> RibbonContext | None:
        """The context built at mount."""
        return self._ribbon_ctx

    def set_outline_open(self, open_: bool) -> None:
        if open_:
            nav = self.ensure_navigator()
            if nav is not None:
                nav.set_open(True)
        self._set_pane_open(self.outline, open_)
        if not open_ and self._navigator is not None:
            self._navigator.set_open(False)

    def _open_outline_deferred(self) -> None:
        """The idle-turn half of the mount's outline open (option B).

        Mount schedules this instead of building the drawer inline, because
        the entry walk plus row build costs ~1.4s on a 707-page document - time
        that must not sit between ``__init__`` and the first frame. It replays
        what the inline build did, in the same order: the body AND its entry
        walk run unconditionally (so a later auto-reopen is a signature hit
        instead of paying the walk inside a resize turn), then the pane follows
        the dock as it stands NOW - an auto-collapse can close the drawer
        during ``__init__`` before this turn runs, and the inline mount left
        the same warm-body-behind-a-closed-dock result.
        """
        if self._torn_down:
            return
        nav = self.ensure_navigator()
        if nav is None:
            return
        nav.set_open(True)
        if not self.outline_open():
            nav.set_open(False)

    def toggle_outline(self) -> None:
        self.set_outline_open(not self.outline_open())
        self.auto_collapsed_outline = False  # a manual toggle cancels the auto-reopen

    def toggle_bookmarks(self) -> None:
        """Toggle the Navigator drawer on the Marks (bookmarks) tab."""
        if (
            self.outline_open()
            and self._navigator is not None
            and self._navigator._nav == "marks"
        ):
            self.set_outline_open(False)
            self.auto_collapsed_outline = False
            return
        self.set_outline_open(True)
        if self._nav_show is not None:
            self._nav_show("marks")

    def _on_outline_close_requested(self) -> None:
        self.set_outline_open(False)
        self.auto_collapsed_outline = False

    def _on_outline_visibility_changed(self, visible: bool) -> None:
        """Qt stand-in for the drawer's close button.
        ``visibilityChanged(False)`` fires when the user closes the dock (or
        when the pane is hidden programmatically - ``_set_pane_open`` is
        idempotent, so the recursion bottoms out immediately)."""
        if not visible and not self._pane_syncing:
            self._on_outline_close_requested()

    def outline_open(self) -> bool:
        """
        ``isHidden`` (the explicit hide flag) rather than ``isVisible``: the
        dock's state must read correctly even while the main window itself is
        not on screen.
        """
        return not self.outline.isHidden()

    def set_inspector_open(self, open_: bool) -> None:
        if open_:
            body = self.ensure_inspector()
            if body is not None:
                body.set_open(True)
            if not self.review.isHidden():
                self._set_pane_open(self.review, False, immediate=True)
                if self._review_body is not None:
                    self._review_body.set_open(False)
        self._set_pane_open(self.inspector, open_)
        if not open_ and self._inspector_body is not None:
            self._inspector_body.set_open(False)
        QTimer.singleShot(0, self._resync_selected_object_overlays)
        QTimer.singleShot(0, self._position_chart_and_diagram_overlays)

    def set_review_open(self, open_: bool) -> None:
        if open_:
            body = self.ensure_review()
            if body is not None:
                body.set_open(True)
            if not self.inspector.isHidden():
                self._set_pane_open(self.inspector, False, immediate=True)
                if self._inspector_body is not None:
                    self._inspector_body.set_open(False)
        self._set_pane_open(self.review, open_)
        if not open_ and self._review_body is not None:
            self._review_body.set_open(False)

    # ------------------------------------------------------------------
    # pane bodies + their refreshers
    # ------------------------------------------------------------------

    def ensure_navigator(self) -> NavigatorPane | None:
        if self._navigator is None:
            container = self.outline.widget()
            if container is None:
                return None
            from solidwriting.ui.editor_panes import build_navigator

            self._navigator = build_navigator(self, container)
            if self.platform_profile.is_mobile:
                install_mobile_scroll_handlers(container)
            self._nav_show = self._navigator.set_nav  # navigator panel switcher
            install_hover_deep(container, self.theme_name)
            pin_text_ink_deep(container, theme=self.theme_name)
            refresh_icons_deep(container)
        return self._navigator

    def ensure_inspector(self) -> InspectorPane | None:
        if self._inspector_body is None:
            container = self.inspector.widget()
            if container is None:
                return None
            from solidwriting.ui.editor_panes import build_inspector_pane

            self._inspector_body = build_inspector_pane(self, container)
            if self.platform_profile.is_mobile:
                install_mobile_scroll_handlers(container)
            install_hover_deep(container, self.theme_name)
            pin_text_ink_deep(container, theme=self.theme_name)
            refresh_icons_deep(container)
        return self._inspector_body

    def ensure_review(self) -> ReviewPane | None:
        if self._review_body is None:
            container = self.review.widget()
            if container is None:
                return None
            from solidwriting.ui.editor_panes import build_review_pane

            self._review_body = build_review_pane(self, container)
            if self.platform_profile.is_mobile:
                install_mobile_scroll_handlers(container)
            install_hover_deep(container, self.theme_name)
            pin_text_ink_deep(container, theme=self.theme_name)
            refresh_icons_deep(container)
        return self._review_body

    def refresh_outline(self) -> None:
        if self._navigator is not None:
            self._navigator.refresh_outline()

    def refresh_bookmarks(self) -> None:
        if self._navigator is not None:
            self._navigator.refresh_bookmarks()

    def refresh_inspector(self) -> None:
        if self._inspector_body is not None:
            self._inspector_body.refresh_inspector()

    def _defer_pane_refreshes(self) -> None:
        """Coalesce the navigator/inspector rebuilds to the next event-loop turn.

        The keystroke fan-out (:meth:`_seam_notify_change`) would rebuild the
        outline tree (~54ms on a 707-page doc), bookmarks and inspector inline
        on every mutation - pure view-only panes nobody reads back inside the
        same call. A singleShot(0) coalescer keeps their data one event-loop
        turn fresh while the keystroke path drops that cost; the pending flag
        collapses a burst of mutations into one rebuild.
        """
        if self._pane_refresh_pending:
            return
        self._pane_refresh_pending = True
        QTimer.singleShot(0, self._run_pane_refreshes)

    def _run_pane_refreshes(self) -> None:
        if self._torn_down:
            return
        self._pane_refresh_pending = False
        # Outline: debounced (its walk is the expensive one); bookmarks and
        # inspector rebuilds stay immediate - they are O(bookmarks) cheap.
        self._defer_outline_refresh()
        self.refresh_bookmarks()
        self.refresh_inspector()
        self._sync_live_object_overlays_from_doc()

    def _sync_live_object_overlays_from_doc(self) -> None:
        """Keep open Diagram Text Pane & Chart Inline Data synced after Undo/Redo."""
        diag_pane = getattr(self, "_diagram_text_pane", None)
        diag_bid = getattr(self, "_diagram_text_pane_open_for", None)
        if (
            diag_pane is not None
            and shiboken6.isValid(diag_pane)
            and not diag_pane.isHidden()
            and diag_bid is not None
            and not diag_pane.is_editing()
        ):
            loc = locate_shape(self.runtime.doc, diag_bid)
            if loc is None or loc.block.diagram is None:
                diag_pane.hide()
                self._diagram_text_pane_open_for: str | None = None
            else:
                from solidwriting.formats.docx._parser.charts import diagram_spec_for_block

                spec = diagram_spec_for_block(loc.block)
                if spec is not None and spec != diag_pane._spec:
                    diag_pane.load_diagram(diag_bid, spec)

        chart_sheet = getattr(self, "_chart_inline_data", None)
        chart_bid = getattr(self, "_chart_inline_data_open_for", None)
        if (
            chart_sheet is not None
            and shiboken6.isValid(chart_sheet)
            and not chart_sheet.isHidden()
            and chart_bid is not None
            and not chart_sheet.is_editing()
        ):
            loc_c = locate_shape(self.runtime.doc, chart_bid)
            if loc_c is None or loc_c.block.chart is None:
                chart_sheet.hide()
                self._chart_inline_data_open_for: str | None = None
            else:
                cspec = self._chart_spec_for_block(chart_bid)
                if cspec is not None and cspec != chart_sheet._spec:
                    chart_sheet.load_chart(chart_bid, cspec)

    def _defer_outline_refresh(self) -> None:
        """Rate-limit the outline walk to one per ``OUTLINE_REFRESH_DEBOUNCE_MS`` window.

        ``QTimer.singleShot`` cannot be cancelled, so the first keystroke of a
        window arms the walk and later keystrokes re-use that same timer
        (pending flag) instead of stacking more: a typing burst pays one
        ``collect_entries`` walk per window rather than one per keystroke.
        Direct ``refresh_outline`` callers (tests, pane open) still run
        synchronously.
        """
        if self._outline_refresh_pending:
            return
        self._outline_refresh_pending = True
        QTimer.singleShot(OUTLINE_REFRESH_DEBOUNCE_MS, self._run_outline_refresh)

    def _run_outline_refresh(self) -> None:
        if self._torn_down:
            return
        self._outline_refresh_pending = False
        self.refresh_outline()

    def _defer_seam_refreshes(self) -> None:
        """Coalesce the keystroke path's status/ruler rebuilds.

        ``_seam_notify_change`` and ``_seam_on_selection_change`` fire back to
        back on every keystroke; each rebuilt ``refresh_status`` /
        ``refresh_ruler`` / ``refresh_vruler`` / ``refresh_minimal`` inline on
        the critical path (refresh_ruler ran 3x per key, refresh_minimal 2x).
        One singleShot(0) rebuild serves both triggers a turn later -
        keystrokes never read these back, and the sync ``refresh_*`` APIs
        stay unchanged for tests/direct callers. (``sync_toolbar`` is NOT
        here: the enable inventory is read back inline by callers.)
        """
        if self._seam_refresh_pending:
            return
        self._seam_refresh_pending = True
        QTimer.singleShot(
            0,
            lambda: self._run_seam_refreshes(throttle_wc=True, cold_open=True),
        )

    def _run_seam_refreshes(
        self, *, throttle_wc: bool = False, cold_open: bool = False
    ) -> None:
        if self._torn_down:
            return
        self._seam_refresh_pending = False
        self.refresh_status(throttle_wc=throttle_wc, cold_open=cold_open)
        self.refresh_ruler()
        self.refresh_vruler()
        self._resync_selected_object_overlays(scroll_only=True)
        self.refresh_minimal()

    def refresh_review(self) -> None:
        if self._review_body is not None:
            self._review_body.refresh_review()

    def show_review_comments(self) -> None:
        """Open the review pane ON ITS COMMENTS TAB.

        A freshly added comment would land behind the pane's default
        Suggestions tab, so the panel looked like it never opened (user
        report: "when I add a comment the comment window doesn't show") - the new
        thread is now where the pane looks.
        """
        self.set_review_open(True)
        if self._review_body is not None:
            self._review_body._select_tab("comments")
        self.refresh_review()

    def refresh_minimal(self) -> None:
        """No-ops while the ribbon is unbuilt."""
        if self._ribbon_ctl is not None:
            self._ribbon_ctl.refresh_minimal()

    # ------------------------------------------------------------------
    # contextual floating toolbars
    # ------------------------------------------------------------------

    def refresh_context_toolbars(self) -> None:
        if self._context_toolbars is not None:
            self._context_toolbars.refresh()

    def schedule_context_toolbars(self) -> None:
        mini = getattr(self, "_mini_toolbar", None)
        if (
            mini is not None
            and shiboken6.isValid(mini)
            and not mini.isHidden()
            and QApplication.activePopupWidget() is None
        ):
            mini.hide()
        mgr = getattr(self, "_context_toolbars", None)
        if mgr is not None:
            mgr.schedule_refresh()

    # view toggles

    def toggle_ruler(self) -> bool:
        if self.readonly:
            return False
        hidden = self.ruler_row.property("hidden") is not True
        self.ruler_row.setProperty("hidden", bool(hidden))
        self.ruler.setProperty("hidden", bool(hidden))
        self.show_h_ruler = not hidden
        self.ruler_row.setVisible(self.show_h_ruler)
        self.ruler.setVisible(self.show_h_ruler)
        if not hidden:
            self.refresh_ruler()
        return not hidden

    def toggle_vruler(self) -> bool:
        if self.readonly:
            return False
        hidden = self.vruler.property("hidden") is not True
        self.vruler.setProperty("hidden", bool(hidden))
        self.ruler_corner.setProperty("hidden", bool(hidden))
        self.show_v_ruler = not hidden
        self.vruler.setVisible(self.show_v_ruler)
        self.ruler_corner.setVisible(self.show_v_ruler)
        self.refresh_ruler()  # the horizontal ruler shifts with the corner
        if not hidden:
            self.refresh_vruler()
        return not hidden

    def toggle_grid(self) -> bool:
        return self.set_grid(not self.view.layer.get_show_grid())

    def toggle_snap(self) -> bool:
        return self.set_snap_to_grid(not self.view.layer.get_snap_to_grid())

    def set_grid(self, on: bool) -> bool:
        """``editor.set_show_grid(on)``."""
        self.view.layer.set_show_grid(on)
        return on

    def set_snap_to_grid(self, on: bool) -> bool:
        """``editor.set_snap_to_grid(on)``."""
        self.view.layer.set_snap_to_grid(on)
        return on

    def set_grid_spacing(self, spacing_px: float) -> None:
        self.view.layer.set_grid_spacing(spacing_px)

    def toggle_formatting_marks(self) -> bool:
        on = not self.view.layer.get_show_formatting_marks()
        self.view.layer.set_show_formatting_marks(on)
        return on

    def _apply_ruler_visibility(self) -> None:
        state = getattr(self, "responsive_state", None)
        show_h = self.show_h_ruler and (True if state is None else bool(state.show_hruler))
        show_v = self.show_v_ruler and (True if state is None else bool(state.show_vruler))
        self.ruler_row.setProperty("hidden", not show_h)
        self.ruler.setProperty("hidden", not show_h)
        self.vruler.setProperty("hidden", not show_v)
        self.ruler_corner.setProperty("hidden", not show_v)
        self.ruler_row.setVisible(show_h)
        self.ruler.setVisible(show_h)
        self.vruler.setVisible(show_v)
        self.ruler_corner.setVisible(show_v)

    # ruler refresh

    def _page_client_box(self, page_index: int) -> tuple[float, float, float, float] | None:
        """Scene page box → viewport (client) box, in display px.
        returns the markers to "hidden" when the placeholder is gone. The paint layer's box list is
        that
        placeholder set, so an index the layer has no box for (not laid out
        yet, or dropped by ``PaintLayer.destroy``) is ``None`` here rather
        than an IndexError out of a queued post-teardown frame."""
        if not (0 <= page_index < len(self.tree.pages)):
            return None
        if page_index >= self.view.layer.page_box_count():
            return None
        left, top, width, height = self.view.layer.page_geometry(page_index)
        zoom = (
            self._zoom_anim_current
            if self._zoom_anim_current is not None
            else self.view.layer.get_zoom()
        )
        vtx = self.view.viewportTransform()
        p0 = vtx.map(QPointF(left, top))
        return (
            float(p0.x()),
            float(p0.y()),
            width * zoom,
            height * zoom,
        )

    def refresh_ruler(self) -> None:
        if self.ruler.property("hidden") is not True:
            page_count = len(self.tree.pages)
            caret_page = getattr(self.view.layer, "_caret_page", None)
            if not (isinstance(caret_page, int) and 0 <= caret_page < page_count):
                last_rect = getattr(self, "_last_caret_rect", None)
                if last_rect is not None and 0 <= last_rect.page_index < page_count:
                    caret_page = last_rect.page_index
                elif (
                    self._caret_page_hint is not None
                    and 0 <= self._caret_page_hint[1] < page_count
                ):
                    caret_page = self._caret_page_hint[1]
            if isinstance(caret_page, int) and 0 <= caret_page < page_count:
                active_page = caret_page
            elif page_count > 0:
                active_page = max(0, min(page_count - 1, self._visible_page(page_count) - 1))
            else:
                active_page = 0
            self._last_ruler_page = active_page
            box = self._page_client_box(active_page)
            if box is None:
                self.ruler.set_geom(None)
                return
            page_left, _page_top, page_width, _page_h = box
            zoom = (
                self._zoom_anim_current
                if self._zoom_anim_current is not None
                else self.view.layer.get_zoom()
            )
            margins = self.runtime.doc.section.margin_px
            content_left = page_left + margins.left * zoom
            content_right = page_left + page_width - margins.right * zoom
            para = self._caret_paragraph()
            if para is None:
                self.ruler.set_geom(
                    HRulerGeom(
                        page_left=page_left,
                        page_width=page_width,
                        content_left=content_left,
                        content_right=content_right,
                        zoom=zoom,
                    )
                )
                return
            col_edges: list[float] = []
            tbl = table_at_selection(self.runtime.state())
            if tbl is not None and tbl.rows:
                fracs = tbl.col_fractions
                if not fracs:
                    n_cols = len(tbl.rows[0].cells)
                    if n_cols > 1:
                        fracs = tuple(1.0 / n_cols for _ in range(n_cols))
                if fracs and len(fracs) > 1:
                    content_w = max(1.0, (content_right - content_left) / zoom)
                    total_w = sum(fracs)
                    acc = 0.0
                    for cw in fracs[:-1]:
                        acc += (cw / total_w) * content_w if total_w > 0 else 0.0
                        col_edges.append(acc)
            self.ruler.set_geom(
                HRulerGeom(
                    page_left=page_left,
                    page_width=page_width,
                    content_left=content_left,
                    content_right=content_right,
                    zoom=zoom,
                    para_id=para.id,
                    indent_left=para.style.indent_left_px or 0.0,
                    indent_first=para.style.indent_first_line_px or 0.0,
                    indent_right=para.style.indent_right_px or 0.0,
                    tab_stops=tuple(
                        (ts.pos_px, str(ts.align or "left"))
                        for ts in (para.style.tab_stops or ())
                    ),
                    table_col_edges=tuple(col_edges),
                    markers_visible=True,
                )
            )
        else:
            self.ruler.set_geom(None)

    def refresh_vruler(self) -> None:
        if self.vruler.property("hidden") is True:
            self.vruler.set_geom(None)
            return
        zoom = (
            self._zoom_anim_current
            if self._zoom_anim_current is not None
            else self.view.layer.get_zoom()
        )
        _scroll_x, scroll_y = self.view.scroll_offset()
        page_count = len(self.tree.pages)
        target: int | None = None
        caret_page = getattr(self.view.layer, "_caret_page", None)
        if not (isinstance(caret_page, int) and 0 <= caret_page < page_count):
            last_rect = getattr(self, "_last_caret_rect", None)
            if last_rect is not None and 0 <= last_rect.page_index < page_count:
                caret_page = last_rect.page_index
        if isinstance(caret_page, int) and 0 <= caret_page < page_count:
            cbox = self._page_client_box(caret_page)
            vp_h = self.view.viewport().height() if self.view.viewport() is not None else 0
            if cbox is not None and (cbox[1] + cbox[3] > 0) and (vp_h <= 0 or cbox[1] < vp_h):
                target = caret_page
        if target is None:
            target = self.view.layer.first_page_after(scroll_y / zoom)
        if target is None:
            self.vruler.set_geom(None)
            return
        box = self._page_client_box(target)
        if box is None:
            self.vruler.set_geom(None)
            return
        _left, page_top, _width, page_height = box
        margins = self.runtime.doc.section.margin_px
        content_top = page_top + margins.top * zoom
        content_bottom = page_top + page_height - margins.bottom * zoom
        self.vruler.set_geom(
            VRulerGeom(
                page_top=page_top,
                page_height=page_height,
                content_top=content_top,
                content_bottom=content_bottom,
                zoom=zoom,
                top_px=margins.top,
                bottom_px=margins.bottom,
            )
        )

    def _edited_paragraph(self, block_id: str) -> Paragraph | None:
        """The paragraph at ``block_id``, preferring the last edit's own object.

        A split introduces a new id, so the paragraph index cannot be inherited
        from the pre-edit document; looking it up through ``block_by_id`` would
        rebuild the whole id map (905k entries at 64k pages) inside the key
        that follows the split. The runtime publishes the replacement objects
        for exactly this window, before the new tree lands.
        """
        new_paragraphs = self.runtime.last_edit_new_paragraphs
        if new_paragraphs is not None:
            paragraph = new_paragraphs.get(block_id)
            if isinstance(paragraph, Paragraph):
                return paragraph
        block = block_by_id(self.runtime.doc, block_id)
        return block if isinstance(block, Paragraph) else None

    def _caret_paragraph(self) -> Paragraph | None:
        selection = self.runtime.selection
        if selection is None:
            return None
        # The ruler refreshes right after a split, before the new tree exists:
        # resolve through the edit map or this lookup rebuilds the whole
        # paragraph index (905k entries at 64k pages) for one split id.
        return self._edited_paragraph(selection.focus.block_id)

    def _apply_scrollbar_theme(self, theme: ThemeName) -> None:
        """Keep canvas and ribbon scrollbars clearly visible in both themes."""
        large_handle = bool(getattr(self.platform_profile, "is_mobile", False))
        self._scrollbar_large_handle = large_handle
        canvas_qss = scrollbar_stylesheet(theme, large_handle=large_handle)
        for sb in (
            self.view.verticalScrollBar(),
            self.view.horizontalScrollBar(),
        ):
            if sb is not None:
                sb.setStyleSheet(canvas_qss)
        toolbar = getattr(self, "toolbar", None)
        if toolbar is not None:
            body_sb = toolbar._bodies_scroll.horizontalScrollBar()
            if body_sb is not None:
                body_sb.setStyleSheet(scrollbar_stylesheet(theme))
        pane_sb_qss = scrollbar_stylesheet(theme, large_handle=large_handle)
        for dock_attr in ("outline", "review", "inspector"):
            dock = getattr(self, dock_attr, None)
            if dock is None or not shiboken6.isValid(dock):
                continue
            for area in dock.findChildren(QAbstractScrollArea):
                for sbar in (area.verticalScrollBar(), area.horizontalScrollBar()):
                    if sbar is not None:
                        sbar.setStyleSheet(pane_sb_qss)
        badge = getattr(self, "_scroll_page_badge", None)
        if badge is not None:
            badge.apply_theme(theme)
            if getattr(self, "_scrollbar_dragging", False):
                self._refresh_scroll_page_badge()

    def _refresh_scroll_page_badge(self) -> None:
        badge = getattr(self, "_scroll_page_badge", None)
        if badge is None:
            return
        badge.show_beside(
            self._footer_text(),
            self.view.verticalScrollBar(),
            self.view.viewport(),
        )

    def _on_scrollbar_slider_pressed(self) -> None:
        self._scrollbar_dragging = True
        self._refresh_scroll_page_badge()

    def _on_scrollbar_slider_moved(self, _value: int) -> None:
        if getattr(self, "_scrollbar_dragging", False):
            self._refresh_scroll_page_badge()

    def _on_scrollbar_value_changed(self, _value: int) -> None:
        if getattr(self, "_scrollbar_dragging", False):
            self._refresh_scroll_page_badge()

    def _hide_scroll_page_badge(self) -> None:
        self._scrollbar_dragging = False
        badge = getattr(self, "_scroll_page_badge", None)
        if badge is not None:
            badge.hide()

    def _commit_indent(self, which: Literal["left", "first", "right"], value: float) -> None:
        if self.readonly:
            return
        if which == "left":
            patch = {"indent_left_px": _round_away_from_zero(value)}
        elif which == "right":
            patch = {"indent_right_px": _round_away_from_zero(value)}
        else:
            patch = {"indent_first_line_px": _round_away_from_zero(value)}
        self.runtime.dispatch(set_para_props(patch))

    def _commit_hanging_indent(self, left_px: float, first_line_px: float) -> None:
        if self.readonly:
            return
        self.runtime.dispatch(
            set_para_props(
                {
                    "indent_left_px": _round_away_from_zero(left_px),
                    "indent_first_line_px": _round_away_from_zero(first_line_px),
                }
            )
        )

    def _commit_h_margin(self, which: Literal["left", "right"], value: float) -> None:
        if self.readonly:
            return
        base = page_setup_at(self.runtime.state())
        margins = base.margin_px
        updated = (
            replace(margins, left=_round_away_from_zero(value))
            if which == "left"
            else replace(margins, right=_round_away_from_zero(value))
        )
        self.runtime.dispatch(apply_page_setup(replace(base, margin_px=updated)))

    def smooth_scroll_enabled(self) -> bool:
        from solidwriting.ui.preference_store import preference_store

        raw = preference_store().get_item(_SMOOTH_SCROLL_KEY)
        return raw not in {"0", "off"}

    def set_smooth_scroll(self, enabled: bool) -> bool:
        from solidwriting.ui.preference_store import preference_store

        preference_store().set_item(_SMOOTH_SCROLL_KEY, "1" if enabled else "0")
        if not enabled:
            self._smooth_scroll_rem_x = 0.0
            self._smooth_scroll_rem_y = 0.0
            self._smooth_scroll_last_ms = 0.0
            self._smooth_scroll_timer.stop()
        return enabled

    def _tick_smooth_scroll(self, now_ms: float | None = None) -> None:
        if self._torn_down:
            self._smooth_scroll_rem_x = 0.0
            self._smooth_scroll_rem_y = 0.0
            self._smooth_scroll_last_ms = 0.0
            self._smooth_scroll_timer.stop()
            return
        dx = self._smooth_scroll_rem_x
        dy = self._smooth_scroll_rem_y
        if dx == 0.0 and dy == 0.0:
            self._smooth_scroll_last_ms = 0.0
            self._smooth_scroll_timer.stop()
            return
        t_now = time.monotonic() * 1000.0 if now_ms is None else float(now_ms)
        last = self._smooth_scroll_last_ms
        dt = 16.0 if last <= 0.0 else max(
            1.0, min(_SMOOTH_SCROLL_MAX_DT_MS, t_now - last)
        )
        self._smooth_scroll_last_ms = t_now
        alpha = 1.0 - math.exp(-dt / _SMOOTH_SCROLL_TAU_MS)
        step_x, self._smooth_scroll_rem_x = _smooth_scroll_step(dx, alpha)
        step_y, self._smooth_scroll_rem_y = _smooth_scroll_step(dy, alpha)
        if step_y:
            vsb = self.view.verticalScrollBar()
            vsb.setValue(vsb.value() + step_y)
        if step_x:
            hsb = self.view.horizontalScrollBar()
            hsb.setValue(hsb.value() + step_x)
        if self._smooth_scroll_rem_x == 0.0 and self._smooth_scroll_rem_y == 0.0:
            self._smooth_scroll_last_ms = 0.0
            self._smooth_scroll_timer.stop()

    def _handle_wheel_event(self, event: QWheelEvent) -> bool:
        """Handle cursor-anchored Ctrl+Wheel zoom, 1:1 touchpad, and smooth mouse wheel."""
        mods = event.modifiers()
        ctrl_zoom = bool(
            mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier)
        )
        if ctrl_zoom:
            angle_y = event.angleDelta().y()
            pixel_y = event.pixelDelta().y()
            delta = float(angle_y) if angle_y else float(pixel_y) * 2.0
            if delta == 0.0:
                return False
            factor = 1.1 ** (delta / 120.0)
            base_zoom = (
                self._zoom_anim_target
                if self._zoom_anim_target is not None
                else self.view.layer.get_zoom()
            )
            pos = event.position()
            self.apply_zoom_request(
                base_zoom * factor, anchor_viewport=(pos.x(), pos.y())
            )
            event.accept()
            return True
        pixel = event.pixelDelta()
        if not pixel.isNull():
            # Precision trackpad: direct 1:1 pixel scrolling without added inertia lag.
            vsb = self.view.verticalScrollBar()
            hsb = self.view.horizontalScrollBar()
            if pixel.y():
                vsb.setValue(vsb.value() - pixel.y())
            if pixel.x():
                hsb.setValue(hsb.value() - pixel.x())
            event.accept()
            return True
        angle = event.angleDelta()
        if angle.isNull():
            return False
        # One standard wheel notch (120) scrolls ~108 display px smoothly.
        speed = self.setting_value("sw-scroll-speed", "normal")
        px_per_notch = {"slow": 64.0, "normal": 108.0, "fast": 168.0}.get(speed, 108.0)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        if not self.smooth_scroll_enabled():
            vsb = self.view.verticalScrollBar()
            hsb = self.view.horizontalScrollBar()
            if shift and angle.y() and not angle.x():
                hsb.setValue(hsb.value() - round((angle.y() / 120.0) * px_per_notch))
            else:
                if angle.y():
                    vsb.setValue(vsb.value() - round((angle.y() / 120.0) * px_per_notch))
                if angle.x():
                    hsb.setValue(hsb.value() - round((angle.x() / 120.0) * px_per_notch))
            event.accept()
            return True
        if shift and angle.y() and not angle.x():
            self._smooth_scroll_rem_x += (-angle.y() / 120.0) * px_per_notch
        else:
            if angle.y():
                self._smooth_scroll_rem_y += (-angle.y() / 120.0) * px_per_notch
            if angle.x():
                self._smooth_scroll_rem_x += (-angle.x() / 120.0) * px_per_notch
        if not self._smooth_scroll_timer.isActive():
            from solidwriting.ui.smooth_motion import display_frame_interval_ms

            self._smooth_scroll_timer.setInterval(display_frame_interval_ms(self.window))
            self._smooth_scroll_last_ms = time.monotonic() * 1000.0
            if self._smooth_scroll_rem_x != 0.0 or self._smooth_scroll_rem_y != 0.0:
                self._smooth_scroll_timer.start()
                # Apply the opening frame on the next event-loop turn so a
                # plain wheel scroll is visible immediately without jumping
                # inside the input event itself.
                QTimer.singleShot(0, self._tick_smooth_scroll)
        event.accept()
        return True

    def _commit_tab_stops(self, stops: tuple[tuple[float, str], ...]) -> None:
        if self.readonly:
            return
        from solidwriting.model.document import TabStop

        tab_stops = tuple(
            TabStop(
                pos_px=float(pos),
                align=cast(Literal["left", "center", "right", "decimal"], align),
            )
            for pos, align in stops
        )
        self.runtime.dispatch(set_para_props({"tab_stops": tab_stops}))

    def set_ruler_unit(self, unit: str) -> str:
        """Persist the ruler measurement unit (``in``, ``cm``, ``mm``, ``pt``) and repaint."""
        from solidwriting.ui.preference_store import preference_store

        chosen = unit if unit in ("in", "cm", "mm", "pt") else "cm"
        preference_store().set_item(_RULER_UNIT_KEY, chosen)
        if hasattr(self, "unit_item") and self.unit_item.text() != chosen:
            self.unit_item.setText(chosen)
        self.ruler.update()
        self.vruler.update()
        return chosen

    def cycle_ruler_unit(self) -> str:
        """Cycle active ruler scale through cm -> in -> mm -> pt."""
        order = ("cm", "in", "mm", "pt")
        cur = _current_ruler_unit()
        nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "cm"
        return self.set_ruler_unit(nxt)

    def _commit_margin(self, which: Literal["top", "bottom"], value: float) -> None:
        if self.readonly:
            return
        base = page_setup_at(self.runtime.state())
        margins = base.margin_px
        updated = (
            replace(margins, top=_round_away_from_zero(value))
            if which == "top"
            else replace(margins, bottom=_round_away_from_zero(value))
        )
        self.runtime.dispatch(apply_page_setup(replace(base, margin_px=updated)))

    # status bar

    def _open_status_count_menu(self, point: QPoint) -> None:
        menu = QMenu(self.word_item)
        modes = QActionGroup(menu)
        current = self._status_count_mode or "summary"
        for mode, label in _STATUS_COUNT_MODES:
            action = menu.addAction(label)
            modes.addAction(action)
            action.setCheckable(True)
            action.setChecked(mode == current)
            action.setData(mode)
        modes.triggered.connect(
            lambda action: self.set_editor_setting(
                "sw-status-count-mode", str(action.data())
            )
        )
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(self.word_item.mapToGlobal(point))

    def flash_status(self, text: str, *, ms: int = 4000) -> None:
        """Show ``text`` in the status bar for ``ms``.
        The transient slot the Insert-tab break commands report through: the
        message replaces any one still on screen and clears itself, so
        :meth:`refresh_status` never has to know about
        it - it writes ``page_item``/``word_item`` only."""
        self.flash_item.setText(text)
        self.flash_item.setVisible(True)
        self._flash_timer.start(max(0, ms))

    def _clear_flash(self) -> None:
        """The single-shot timer's callback - hide + empty the message slot."""
        self.flash_item.setText("")
        self.flash_item.setVisible(False)

    def _wc_cache_is_from_another_document(self, doc: Document) -> bool:
        """True when ``_wc_cache`` holds paragraph ids from a previous file.

        A newly opened document shares no ids with the old one, so the first
        paragraph is a sufficient probe. Only the opening eight blocks are
        walked (a title table can hide the first paragraph) and a cache built
        from THIS document - or an empty cache - answers False.
        """
        if not self._wc_cache:
            return False
        for block in islice(doc.blocks, 8):
            if isinstance(block, Paragraph):
                return block.id not in self._wc_cache
        return False

    def layout_snapshot(self) -> LayoutSnapshot:
        """Read-only O(1) snapshot of the layout state and page-count truth."""
        engine = getattr(self, "engine", None)
        raw_progress = engine.load_progress if engine is not None else None
        progress: tuple[int, int, int] | None = (
            raw_progress if isinstance(raw_progress, tuple) else None
        )
        tree = getattr(self, "tree", None)
        pages_materialized = len(tree.pages) if tree is not None else 0
        state: LayoutState
        final_page_count: int | None
        reason: str | None
        if (
            self._layout_complete
            and not self._async_reflow
            and not self._install_chain_pending
            and not self._progressive_failed
            and not self._tree_partial
            and not self._pass_structural
            and not self._torn_down
        ):
            state = "final"
            final_page_count = pages_materialized
            progress = None
            reason = None
        elif self._progressive_failed or (self._torn_down and not self._layout_complete):
            state = "abandoned"
            final_page_count = None
            reason = self._layout_abandon_reason or (
                "cancelled" if self._torn_down else "error"
            )
        else:
            state = "laying_out"
            final_page_count = None
            reason = None
        source: LayoutSource
        if self._cache_tree_installed:
            source = "cache"
        elif self._async_reflow:
            source = "reflow"
        else:
            source = self._layout_source
        return LayoutSnapshot(
            state=state,
            final_page_count=final_page_count,
            pages_materialized=pages_materialized,
            progress=progress,
            layout_generation=self._progressive_generation,
            doc_revision=self._layout_doc_revision,
            source=source,
            reason=reason,
        )

    def _emit_layout_status(self) -> None:
        if self._torn_down:
            return
        self.layout_status_changed.emit(self.layout_snapshot())

    def _on_layout_status_changed(self, snapshot: object = None) -> None:
        if self._torn_down:
            return
        snap = snapshot if isinstance(snapshot, LayoutSnapshot) else self.layout_snapshot()
        backstage = getattr(self, "_backstage", None)
        if backstage is not None:
            backstage.on_layout_status_changed(snap)
        navigator = getattr(self, "_navigator", None)
        if navigator is not None:
            navigator.on_layout_status_changed(snap)

    def _subscribe_layout_status(
        self, callback: Callable[[LayoutSnapshot], None]
    ) -> Callable[[], None]:
        self.layout_status_changed.connect(callback)

        def _unsubscribe() -> None:
            try:
                self.layout_status_changed.disconnect(callback)
            except (RuntimeError, TypeError):
                pass

        return _unsubscribe

    def refresh_status(
        self, *, throttle_wc: bool = False, cold_open: bool = False
    ) -> None:
        page_count = len(self.tree.pages)
        doc = self.runtime.doc
        if self._wc_scan_doc is not None and doc is not self._wc_scan_live_doc:
            # A mutation that never reached the edit journal: the walk's delta
            # ledger cannot vouch for this document, so restart it.
            self._cancel_wc_scan()
        if (
            self._wc_exact_doc is not None
            and doc is not self._wc_exact_doc
            and self._wc_cache_is_from_another_document(doc)
        ):
            # A different file was opened: the cache and its totals describe
            # the previous document, so drop them before deciding anything.
            # (A doc the cache already describes - a scan that just landed,
            # say - skips the probe entirely.)
            self._wc_cache = {}
            self._wc_totals = None
            self._wc_doc = None
            self._wc_exact_doc = None
            self._wc_block_count = -1
        chars: int | None = None
        words: int | None = None
        if doc is self._wc_doc and self._wc_totals is not None:
            # Unchanged document (scroll ticks, repeated refreshes): the loop
            # below would rebuild the same 19k-entry dict for nothing.
            chars, words = self._wc_totals
        elif self._wc_scan_doc is not None:
            # The chunked reconcile is still running (it survives ordinary
            # typing through its delta ledger). Show the last COMPLETE totals
            # instead of an ellipsis - they are only a burst behind and the
            # footer not blanks on every keystroke.
            if self._wc_totals is not None:
                chars, words = self._wc_totals
        elif throttle_wc and self._wc_totals is not None:
            # Keystroke path (WC_QUIET_MS): show the previous totals now and
            # re-arm the trailing timer - the ~19k-entry walk waits for a
            # quiet moment instead of sitting between a key and its frame
            # (measured ~7ms of every keystroke's processEvents on schema sample).
            chars, words = self._wc_totals
            self._wc_timer.start()
        elif len(doc.blocks) > WC_SCAN_MIN_BLOCKS:
            # A 904k-paragraph cold walk costs ~2.9s, and a 259k-page paste
            # would be far worse. Every huge document takes the chunked path,
            # not just the cold-open one: a bulk paste (throttle_wc=False) and
            # a keystroke before the first totals exist would fall through to
            # the full synchronous walk and freeze for 10-20s. Wait for the
            # first install tick, then count in WC_SCAN_CHUNK pieces so paint
            # and input keep running; the footer page count is updated below
            # immediately either way.
            if self._layout_complete:
                self._start_wc_scan(doc)
            if self._wc_totals is not None:
                # Reconcile, not a first count: keep the previous totals on
                # screen until the chunked walk lands the new ones.
                chars, words = self._wc_totals
            # else: layout is still running - do not steal CPU from it; the
            # completion tick starts the scan.
        else:
            paragraphs = paragraphs_of(doc)
            chars = 0
            words = 0
            chars_no_spaces = 0
            # Incremental tally: an unchanged paragraph (same revision)
            # reuses its cached counts, so a keystroke not re-runs the
            # word regex over every paragraph of a large document. A fresh
            # dict is built each pass so paragraphs deleted meanwhile drop
            # out.
            prev_wc = self._wc_cache
            next_wc: dict[str, tuple[int, int, int, int]] = {}
            for paragraph in paragraphs:
                cached = prev_wc.get(paragraph.id)
                if cached is None or cached[0] != paragraph.revision:
                    cached = _paragraph_counts(paragraph)
                chars += cached[1]
                words += cached[2]
                chars_no_spaces += cached[3]
                next_wc[paragraph.id] = cached
            self._wc_cache = next_wc
            self._wc_doc = doc
            self._wc_exact_doc = doc
            self._wc_totals = (chars, words)
            self._wc_chars_no_spaces = chars_no_spaces
            self._wc_block_count = len(doc.blocks)
        if words is None or chars is None:
            word_text = "…"
        else:
            word_text = self.formatted_status_count()
        if self.word_item.text() != word_text:
            self.word_item.setText(word_text)
        zoom = self.view.layer.get_zoom()
        pct = _round_away_from_zero(zoom * 100)
        target_slider = min(300, max(25, pct))
        if self.zoom_slider.value() != target_slider:
            self.zoom_slider.blockSignals(True)
            self.zoom_slider.setValue(target_slider)
            self.zoom_slider.blockSignals(False)
        zoom_text = f"{pct}%"
        if self.zoom_label.text() != zoom_text:
            self.zoom_label.setText(zoom_text)
        active_unit = _current_ruler_unit()
        if hasattr(self, "unit_item") and self.unit_item.text() != active_unit:
            self.unit_item.setText(active_unit)
        is_multi = self.view.layer.get_page_layout_mode() == "multiple"
        if hasattr(self, "print_layout_btn"):
            self.print_layout_btn.setChecked(not is_multi)
        if hasattr(self, "multi_page_btn"):
            self.multi_page_btn.setChecked(is_multi)
        footer = self._footer_text(page_count)
        if footer != self.page_item.text():
            self.page_item.setText(footer)
            diag.mark(
                "footer",
                text=footer,
                pages=len(self.tree.pages),
                source="refresh_status",
            )

    def _cancel_wc_scan(self) -> None:
        """Drop a pending cold word-count scan (document replaced/torn down)."""
        self._wc_scan_timer.stop()
        self._wc_scan_doc = None
        self._wc_scan_live_doc = None
        self._wc_scan_ledger = set()
        self._wc_scan_iter = None
        self._wc_scan_index = 0
        self._wc_scan_cache = {}
        self._wc_scan_chars = 0
        self._wc_scan_words = 0
        self._wc_scan_chars_no_spaces = 0

    def _start_wc_scan(
        self, doc: Document, paragraphs: Iterable[Paragraph] | None = None
    ) -> None:
        """Begin counting a huge cold document across event-loop ticks."""
        if self._wc_scan_doc is doc:
            return
        self._wc_scan_doc = doc
        self._wc_scan_live_doc = doc
        self._wc_scan_ledger = set()
        self._wc_scan_iter = iter(paragraphs) if paragraphs is not None else iter_paragraphs(doc)
        self._wc_scan_index = 0
        self._wc_scan_cache = {}
        self._wc_scan_chars = 0
        self._wc_scan_words = 0
        self._wc_scan_chars_no_spaces = 0
        # The last COMPLETE totals stay visible (and keep their document
        # identity) while the reconcile walks: refresh_status shows them via
        # the scan-in-flight branch, so the footer not blanks to "…" on
        # every structural edit. The identity is only swapped by the tick that
        # finishes the walk, which also refreshes the label.
        # Ordinary typing compares the block count against this field to decide
        # whether it must refresh synchronously. Keep it current so a keystroke
        # during the scan defers to the trailing timer instead of starting a
        # second full walk over the same huge document.
        self._wc_block_count = len(doc.blocks)
        self._wc_scan_timer.start(WC_SCAN_TICK_MS)

    def _wc_scan_tick(self) -> None:
        """Count the next WC_SCAN_CHUNK paragraphs, then yield to the event loop."""
        if self._torn_down:
            return
        doc = self._wc_scan_doc
        if doc is None:
            return
        if self._layout_pass is not None or self._async_reflow:
            # Never take the event loop from a reflow the user is watching: a
            # 2,000-paragraph chunk is a ~10ms slice, and the 5ms tick made the
            # cold count saturate the loop for its whole 11s walk. Typing on a
            # 64k-page document right after opening would stretch one key's
            # settle to ~20s because the scan restarted into the same loop
            # (measured 437 ticks / 873k findall inside a single keystroke).
            # Skipping costs nothing: the scan resumes the moment the layout
            # goes idle.
            self._wc_scan_timer.start(WC_SCAN_TICK_MS)
            return
        scan_iter = self._wc_scan_iter
        if scan_iter is None:
            return
        batch = list(islice(scan_iter, WC_SCAN_CHUNK))
        prev_wc = self._wc_cache
        cache = self._wc_scan_cache
        chars = self._wc_scan_chars
        words = self._wc_scan_words
        chars_no_spaces = self._wc_scan_chars_no_spaces
        for paragraph in batch:
            cached = prev_wc.get(paragraph.id)
            if cached is None or cached[0] != paragraph.revision:
                cached = _paragraph_counts(paragraph)
            chars += cached[1]
            words += cached[2]
            chars_no_spaces += cached[3]
            cache[paragraph.id] = cached
        self._wc_scan_index += len(batch)
        self._wc_scan_chars = chars
        self._wc_scan_words = words
        self._wc_scan_chars_no_spaces = chars_no_spaces
        if len(batch) == WC_SCAN_CHUNK:
            self._wc_scan_timer.start(WC_SCAN_TICK_MS)
            return
        live = self.runtime.doc
        if live is not self._wc_scan_live_doc:
            # A mutation that never reached the journal: the ledger cannot
            # account for it, so publish nothing and recount from scratch.
            self._cancel_wc_scan()
            self.refresh_status()
            return
        # The walk sees the snapshot it started from; ordinary typing during it
        # only recorded paragraph ids. Fold those paragraphs' CURRENT counts in
        # (subtracting the snapshot entry) so the totals describe the document
        # on screen, not the one the walk began on.
        stale: str | None = None
        for block_id in self._wc_scan_ledger:
            cached = cache.get(block_id)
            current_block = block_by_id(live, block_id)
            if cached is None or not isinstance(current_block, Paragraph):
                stale = block_id
                break
            if cached[0] == current_block.revision:
                continue  # edited back to the walked revision - no delta
            counts = _paragraph_counts(current_block)
            chars += counts[1] - cached[1]
            words += counts[2] - cached[2]
            chars_no_spaces += counts[3] - cached[3]
            cache[block_id] = counts
        self._wc_cache = cache
        self._wc_doc = None if stale is not None else live
        self._wc_exact_doc = None if stale is not None else live
        self._wc_totals = (chars, words)
        self._wc_chars_no_spaces = chars_no_spaces
        self._wc_block_count = len(live.blocks)
        self._cancel_wc_scan()
        self.refresh_status()

    def _wc_timer_fire(self) -> None:
        """WC_QUIET_MS after the keystroke that armed it: run the deferred walk."""
        if self._torn_down:
            return
        # A huge document is counted in chunks here too: the trailing timer is
        # already off the keystroke path, but a synchronous 2.9s walk would
        # still freeze the first frame after the burst.
        self.refresh_status(cold_open=True)

    def _note_wc_edit(self) -> None:
        """Fold the last edit batch into the cached word/char totals.

        ``Runtime.run_ops`` journals the ids whose text changed, so a keystroke
        costs O(edited paragraphs) instead of a fresh walk over all 904k
        paragraphs of a 64k-page document. The batch is validated in FULL
        before anything is mutated: one unknown or uncounted id abandons the
        delta and clears ``_wc_exact_doc`` so the next refresh reconciles from
        scratch - a stale tally is never published.
        """
        doc = self.runtime.doc
        if self._wc_scan_doc is not None:
            if doc is self._wc_scan_live_doc:
                return  # already recorded (a duplicate notify for this doc)
            if (
                self.runtime.last_edit_structural
                or len(doc.blocks) != self._wc_block_count
            ):
                # Split/merge/delete (or a block rebuilt outside the top
                # level): the walk's snapshot cannot be reconciled paragraph
                # by paragraph, so restart it for the new shape.
                self._cancel_wc_scan()
                self._wc_exact_doc = None
                return
            dirty = self.runtime.last_edit_dirty_ids
            if dirty:
                # The finishing tick folds these paragraphs' counts into the
                # walked totals, so typing never restarts the walk.
                self._wc_scan_ledger.update(dirty)
            self._wc_scan_live_doc = doc
            self._wc_exact_doc = None
            return
        if (
            self._wc_totals is None
            or doc is self._wc_doc
            or self._wc_exact_doc is None
        ):
            return
        if len(doc.blocks) != self._wc_block_count:
            # Split/merge/delete: the cached id->count map not lines up
            # with the document. Keep the old totals on screen and recount.
            self._wc_exact_doc = None
            return
        dirty_ids = self.runtime.last_edit_dirty_ids
        if dirty_ids is None:
            if self.runtime.last_edit_structural:
                # The batch rebuilt the document shape, so any text change it
                # made is not addressable by id here.
                self._wc_exact_doc = None
                return
            # No paragraph text changed (a style-only batch): the tally is
            # still exact, only its document identity is new.
            self._wc_doc = doc
            self._wc_exact_doc = doc
            return
        cache = self._wc_cache
        pending: list[tuple[str, tuple[int, int, int, int]]] = []
        delta_chars = 0
        delta_words = 0
        delta_chars_no_spaces = 0
        for block_id in dirty_ids:
            cached = cache.get(block_id)
            paragraph = block_by_id(doc, block_id)
            if cached is None or not isinstance(paragraph, Paragraph):
                # A table id or an uncounted block cannot be expressed as a
                # paragraph delta; let the next full walk reconcile.
                self._wc_exact_doc = None
                return
            counts = _paragraph_counts(paragraph)
            delta_chars += counts[1] - cached[1]
            delta_words += counts[2] - cached[2]
            delta_chars_no_spaces += counts[3] - cached[3]
            pending.append((block_id, counts))
        chars, words = self._wc_totals
        self._wc_totals = (chars + delta_chars, words + delta_words)
        self._wc_chars_no_spaces += delta_chars_no_spaces
        for block_id, entry in pending:
            cache[block_id] = entry
        self._wc_doc = doc
        self._wc_exact_doc = doc
        self._wc_block_count = len(doc.blocks)

    def _visible_page(self, page_count: int) -> int:
        height = float(self.view.viewport().height())
        ref_line = height * 0.3
        lo = 0
        hi = page_count  # candidate range [lo, hi)
        while lo < hi:
            mid = (lo + hi) // 2
            box = self._page_client_box(mid)
            if box is None:
                # No box for mid (paint layer has no entry yet - it truncates
                # the tail): candidates live below it.
                hi = mid
                continue
            if box[1] <= ref_line:
                lo = mid + 1
            else:
                hi = mid
        # still reports page 1 (and an empty doc keeps its "Page 1 of 0").
        return min(max(lo, 1), max(1, page_count))

    def _resolve_zoom_anchor(
        self, anchor_viewport: tuple[float, float] | None
    ) -> tuple[float, float]:
        """Resolve a zoom anchor to viewport coordinates; default is the center."""
        if anchor_viewport is not None:
            return (float(anchor_viewport[0]), float(anchor_viewport[1]))
        viewport = self.view.viewport()
        return (max(0.0, viewport.width() / 2.0), max(0.0, viewport.height() / 2.0))

    def _capture_zoom_anchor_local(
        self, anchor_viewport: tuple[float, float]
    ) -> tuple[int, float, float] | None:
        """Capture the page-local point under a viewport anchor."""
        ax, ay = anchor_viewport
        page = self.view.layer.client_to_page(ax, ay)
        if page is None:
            return None
        inv_result = self.view.viewportTransform().inverted()
        inv = inv_result[0]
        if not inv_result[1]:
            return None
        scene_point = inv.map(QPointF(ax, ay))
        try:
            left, top, _width, _height = self.view.layer.page_geometry(page.page_index)
        except (IndexError, KeyError):
            return None
        return (
            page.page_index,
            float(scene_point.x() - left),
            float(scene_point.y() - top),
        )

    def _virtual_zoom_page_geometry(
        self, page_index: int, zoom: float
    ) -> tuple[float, float]:
        """Predict the committed page-left and scene-width at ``zoom``.

        Only math is performed here: the live layout tree, rasters and dirty
        state stay untouched during a zoom preview.
        """
        layer = self.view.layer
        count = layer.page_box_count()
        if count <= 0:
            return (0.0, 0.0)
        if page_index < 0 or page_index >= count:
            page_index = 0
        container_w = max(1.0, float(self.view.viewport().width()))
        safe_zoom = max(1e-6, float(zoom))
        left_of_page = container_w / safe_zoom
        gap = layer.gap
        page_w = layer.page_geometry(page_index)[2]
        if layer.get_page_layout_mode() == "multiple" and count >= 2:
            p0_w = layer.page_geometry(0)[2]
            denom = p0_w + gap
            fit_cols = int((left_of_page - gap) // denom) if denom > 0 else 0
            if fit_cols >= 2:
                cols = min(4, fit_cols)
            elif container_w >= 640:
                cols = 2
            else:
                cols = 1
            row_start = (page_index // cols) * cols
            row_end = min(count, row_start + cols)
            row_w = 0.0
            for index in range(row_start, row_end):
                row_w += layer.page_geometry(index)[2]
            row_w += max(0, row_end - row_start - 1) * gap
            row_left = max(gap, (left_of_page - row_w) / 2.0)
            page_left = row_left
            for index in range(row_start, page_index):
                page_left += layer.page_geometry(index)[2] + gap
            return (page_left, max(left_of_page, row_left + row_w + gap))
        if page_w > left_of_page:
            return (0.0, page_w)
        left = (left_of_page - page_w) / 2.0
        return (left, max(left_of_page, left + page_w))

    def _set_zoom_preview_alignment(self, preview: bool) -> None:
        alignment = (
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop
            if preview
            else Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
        )
        if self.view.alignment() != alignment:
            self.view.setAlignment(alignment)

    def _preview_zoom_to_anchor(
        self,
        anchor_viewport: tuple[float, float],
        anchor_local: tuple[int, float, float],
        zoom: float,
    ) -> None:
        """Pin a transform-only zoom preview to the committed-layout anchor.

        The live page geometry and rasters stay untouched. Instead the view
        transform, scrollbars, alignment and temporary scene width reproduce
        the committed layout's mapping at the current preview zoom, so the
        page neither drifts left while zooming out nor jumps at commit.
        """
        page_index, local_x, local_y = anchor_local
        layer = self.view.layer
        if not (0 <= page_index < layer.page_box_count()):
            return
        if self._zoom_anim_scene_rect is None:
            self._zoom_anim_scene_rect = QRectF(self.view.sceneRect())
        saved = self._zoom_anim_scene_rect
        base_left, base_top, _width, _height = layer.page_geometry(page_index)
        virtual_left, virtual_width = self._virtual_zoom_page_geometry(
            page_index, zoom
        )
        ax, ay = anchor_viewport
        viewport_w = max(1.0, float(self.view.viewport().width()))
        virtual_h = zoom * (virtual_left + local_x) - ax
        virtual_max_h = max(0.0, virtual_width * zoom - viewport_w)
        virtual_h = min(max(0.0, virtual_h), virtual_max_h)
        extra = virtual_h + zoom * (base_left - virtual_left)
        safe_zoom = max(1e-6, zoom)
        hsb = self.view.horizontalScrollBar()
        if extra >= 0.0:
            self._set_zoom_preview_alignment(False)
            scene_w = (viewport_w + extra) / safe_zoom + 2.0 / safe_zoom
            self.view.setSceneRect(
                QRectF(saved.x(), saved.y(), scene_w, saved.height())
            )
            hsb.setValue(int(round(extra)))
        else:
            self._set_zoom_preview_alignment(True)
            scene_w = max(0.001, (viewport_w + 2.0 * extra) / safe_zoom)
            self.view.setSceneRect(
                QRectF(saved.x(), saved.y(), scene_w, saved.height())
            )
            hsb.setValue(0)
        preview_v = zoom * (base_top + local_y) - ay
        self.view.verticalScrollBar().setValue(int(round(max(0.0, preview_v))))

    def _pin_committed_zoom_anchor(
        self,
        anchor_viewport: tuple[float, float],
        anchor_local: tuple[int, float, float],
    ) -> None:
        """Place the captured page-local anchor under the viewport anchor."""
        page_index, local_x, local_y = anchor_local
        layer = self.view.layer
        if not (0 <= page_index < layer.page_box_count()):
            return
        left, top, _width, _height = layer.page_geometry(page_index)
        scene_x = left + local_x
        scene_y = top + local_y
        ax, ay = anchor_viewport
        hsb = self.view.horizontalScrollBar()
        vsb = self.view.verticalScrollBar()
        previous_programmatic = self._scroll_programmatic
        self._scroll_programmatic = True
        try:
            for _ in range(2):
                point = self.view.viewportTransform().map(QPointF(scene_x, scene_y))
                dx = float(point.x()) - ax
                dy = float(point.y()) - ay
                if abs(dx) < 0.25 and abs(dy) < 0.25:
                    break
                hsb.setValue(int(round(hsb.value() + dx)))
                vsb.setValue(int(round(vsb.value() + dy)))
        finally:
            self._scroll_programmatic = previous_programmatic

    def set_zoom(
        self, zoom: float, *, anchor_viewport: tuple[float, float] | None = None
    ) -> None:
        anchor = self._resolve_zoom_anchor(anchor_viewport)
        anchor_local = self._capture_zoom_anchor_local(anchor)
        if self._zoom_settle_timer.isActive():
            self._zoom_settle_timer.stop()
        anim = self._zoom_anim
        self._zoom_anim = None
        if anim is not None:
            anim.stop()
        self._zoom_anim_target = None
        self._zoom_anim_current = None
        self._zoom_anim_anchor = None
        self._zoom_anim_anchor_local = None
        saved_scene_rect = self._zoom_anim_scene_rect
        self._zoom_anim_scene_rect = None
        if saved_scene_rect is not None:
            self.view.setSceneRect(saved_scene_rect)
        self._set_zoom_preview_alignment(False)
        if not self.applying_fit:
            self.auto_fit = False  # a manual zoom exits fit-width mode
        layer = self.view.layer
        old_mode = layer.get_page_layout_mode()
        layer.set_mount_refresh_suspended(True)
        try:
            self.applying_fit = True
            try:
                layer.set_zoom(zoom)
            finally:
                self.applying_fit = False
            new_zoom = layer.get_zoom()
            transform = self.view.transform()
            if (
                abs(transform.m11() - new_zoom) > 1e-4
                or abs(transform.m22() - new_zoom) > 1e-4
            ):
                self.view.setTransform(QTransform.fromScale(new_zoom, new_zoom))
            if anchor_local is not None:
                self._pin_committed_zoom_anchor(anchor, anchor_local)
        finally:
            layer.set_mount_refresh_suspended(False)
        layer.refresh_mounts()
        self.view.viewport().update()
        self._on_zoom_change(new_zoom)
        if self.view.layer.get_page_layout_mode() != old_mode:
            if anchor_local is not None:
                self._pin_committed_zoom_anchor(anchor, anchor_local)
            self.refresh_ruler()
            self.refresh_vruler()
            self._resync_selected_object_overlays(scroll_only=True)

    def _on_zoom_change(self, zoom: float) -> None:
        if hasattr(self, "_caret_glide"):
            self._clear_caret_glide(restore=True)
        page_count = len(self.tree.pages)
        win_w = self.window.width()
        cur_mode = self.view.layer.get_page_layout_mode()
        if (
            zoom <= 0.65
            and page_count >= 2
            and win_w >= 900
            and cur_mode == "single"
            and self._page_layout_pref == "single"
        ):
            self._auto_multipage_from_zoom = True
            self.view.layer.set_page_layout_mode("multiple")
        elif zoom >= 0.90 and self._auto_multipage_from_zoom:
            self._auto_multipage_from_zoom = False
            self.view.layer.set_page_layout_mode(self._page_layout_pref)
        if self._ribbon_ctl is not None:
            self._ribbon_ctl.sync_zoom(zoom)  # - ``sync_zoom(z)``
            self._ribbon_ctl.sync_view_toggles()
        self.refresh_status(
            cold_open=not self._layout_complete or self._wc_scan_doc is not None
        )
        self.refresh_ruler()
        self.refresh_vruler()
        self._resync_selected_object_overlays(scroll_only=True)
        self.refresh_context_toolbars()  # Keep context toolbars in sync.
        if zoom != self._overlay_zoom:
            self._overlay_zoom = zoom
            self.refresh_object_frame()
            self.refresh_multi_select_overlay()

    # fit-to-width + responsive

    def fit_width_zoom(self) -> float:
        page_width = self.runtime.doc.section.page_width_px
        avail = float(self.view.viewport().width()) - 40
        if page_width <= 0 or avail <= 0:
            return self.view.layer.get_zoom()
        return max(0.3, min(1.0, avail / page_width))

    def apply_fit_width(self) -> None:
        self._cancel_zoom_animation(commit=False)
        target = self.fit_width_zoom()
        if abs(target - self.view.layer.get_zoom()) < 0.005:
            return
        self.applying_fit = True
        self.view.layer.set_zoom(target)
        self.applying_fit = False
        self.view.viewport().update()
        self._on_zoom_change(self.view.layer.get_zoom())

    def apply_fit_width_interactive(self) -> None:
        """Fit page width from a user command, smoothly when effects are on."""
        target = self.fit_width_zoom()
        if abs(target - self.view.layer.get_zoom()) < 0.005:
            return
        self.apply_zoom_request(target, duration_ms=140)

    def set_page_layout_mode(
        self, mode: Literal["single", "multiple"], *, restore_zoom: bool = True
    ) -> Literal["single", "multiple"]:
        """Switch between vertical single-page and side-by-side multi-page view."""
        chosen: Literal["single", "multiple"] = "multiple" if mode == "multiple" else "single"
        self._auto_multipage_from_zoom = False
        self._page_layout_pref = chosen
        effective: Literal["single", "multiple"] = (
            "single" if self.window.width() < 640 else chosen
        )
        self.view.layer.set_page_layout_mode(effective)
        if chosen == "single" and restore_zoom and self._pre_multipage_zoom is not None:
            target = self._pre_multipage_zoom
            self._pre_multipage_zoom = None
            if abs(target - self.view.layer.get_zoom()) >= 0.01:
                if self.window.isVisible() and self.smooth_zoom_enabled():
                    self.animate_zoom_to(target, duration_ms=140)
                else:
                    self.set_zoom(target)
        if self._ribbon_ctl is not None:
            self._ribbon_ctl.sync_view_toggles()
        self.refresh_status()
        self.refresh_ruler()
        self.refresh_vruler()
        return effective

    def apply_multiple_pages_zoom(self) -> None:
        """Enable side-by-side layout and smoothly fit two pages when needed."""
        if self._page_layout_pref != "multiple":
            self._pre_multipage_zoom = self.view.layer.get_zoom()
        page_w = self.runtime.doc.section.page_width_px
        gap = self.view.layer.gap
        avail = max(320.0, float(self.view.viewport().width()) - 48.0)
        cur_zoom = self.view.layer.get_zoom()
        target: float | None = None
        if page_w > 0 and self.window.width() >= 640:
            needed = 2.0 * page_w * cur_zoom + 3.0 * gap * cur_zoom
            if needed > avail:
                cand = max(0.25, min(1.0, avail / (2.0 * page_w + 3.0 * gap)))
                if abs(cand - cur_zoom) >= 0.01:
                    target = cand
        self.set_page_layout_mode("multiple", restore_zoom=False)
        if target is not None:
            if self.window.isVisible() and self.smooth_zoom_enabled():
                self.animate_zoom_to(target, duration_ms=140)
            else:
                self.set_zoom(target)

    def smooth_zoom_enabled(self) -> bool:
        from solidwriting.ui.preference_store import preference_store

        prefs = preference_store()
        return prefs.get_item("sw-smooth-zoom") not in {"0", "off"}

    def smooth_caret_enabled(self) -> bool:
        from solidwriting.ui.preference_store import preference_store

        prefs = preference_store()
        return prefs.get_item("sw-smooth-caret") not in {"0", "off"}

    def set_smooth_caret_enabled(self, enabled: bool) -> None:
        from solidwriting.ui.preference_store import preference_store

        preference_store().set_item("sw-smooth-caret", "on" if enabled else "off")
        if hasattr(self, "_caret_glide"):
            if self.smooth_caret_enabled():
                self._prime_caret_glide()
            else:
                self._clear_caret_glide(restore=True)

    def _prime_caret_glide(self, rect: CaretRect | None = None) -> None:
        """Seed the glide tracker with the visible caret so the next move animates."""
        if not hasattr(self, "_caret_glide") or self._caret_glide.tracker.active:
            return
        if rect is None:
            rect = self._last_caret_rect
        if rect is None:
            return
        vp_xy = self._page_to_viewport_xy(rect.page_index, rect.x, rect.y)
        if vp_xy is None:
            return
        self._caret_glide.clear()
        self._caret_glide.tracker.set_target(
            vp_xy[0], vp_xy[1], rect.height * self.view.layer.get_zoom()
        )

    def _clear_caret_glide(self, *, restore: bool = True) -> None:
        """Cancel the glide overlay; optionally show the held-back caret again."""
        if hasattr(self, "_caret_glide"):
            self._caret_glide.clear()
        pending = getattr(self, "_caret_glide_target", None)
        self._caret_glide_target = None
        if getattr(self, "_torn_down", False):
            return
        if restore:
            if pending is not None:
                self.view.layer.set_caret(pending)
            if self.smooth_caret_enabled():
                # Seed the tracker at whatever caret the user can actually see
                # so the next navigation move glides instead of snapping.
                self._prime_caret_glide(pending)

    def _on_caret_glide_finished(self) -> None:
        pending = self._caret_glide_target
        self._caret_glide_target = None
        if pending is not None and not getattr(self, "_torn_down", False):
            self.view.layer.set_caret(pending)

    def set_smooth_zoom_enabled(self, enabled: bool) -> None:
        from solidwriting.ui.preference_store import preference_store

        preference_store().set_item("sw-smooth-zoom", "1" if enabled else "0")

    def _on_smooth_zoom_step(self, value: float) -> None:
        vz = float(value)
        if self._zoom_anim_anchor is None:
            self._zoom_anim_anchor = self._resolve_zoom_anchor(None)
        if self._zoom_anim_anchor_local is None:
            self._zoom_anim_anchor_local = self._capture_zoom_anchor_local(
                self._zoom_anim_anchor
            )
        self._zoom_anim_current = vz
        layer = self.view.layer
        # PaintView scene coordinates are unscaled document px; transform() is the zoom scale.
        self._scroll_programmatic = True
        layer.set_mount_refresh_suspended(True)
        try:
            self.view.setTransform(QTransform.fromScale(vz, vz))
            if self._zoom_anim_anchor_local is not None:
                self._preview_zoom_to_anchor(
                    self._zoom_anim_anchor, self._zoom_anim_anchor_local, vz
                )
        finally:
            self._scroll_programmatic = False
            layer.set_mount_refresh_suspended(False)
        layer.refresh_mounts()
        self.view.viewport().update()
        self.zoom_label.setText(f"{round(vz * 100)}%")
        self.refresh_ruler()
        self.refresh_vruler()

    def _cancel_zoom_animation(self, *, commit: bool = True) -> None:
        """Stop an active zoom transition, committing its target when requested."""
        active = (
            self._zoom_anim is not None
            or self._zoom_settle_timer.isActive()
            or self._zoom_anim_target is not None
            or self._zoom_anim_current is not None
        )
        if not active:
            return
        if commit:
            self._commit_smooth_zoom_stage2()
            return
        self._zoom_settle_timer.stop()
        anim = self._zoom_anim
        self._zoom_anim = None
        if anim is not None:
            anim.stop()
        self._zoom_anim_target = None
        self._zoom_anim_current = None
        self._zoom_anim_anchor = None
        self._zoom_anim_anchor_local = None
        saved_scene_rect = self._zoom_anim_scene_rect
        self._zoom_anim_scene_rect = None
        if saved_scene_rect is not None:
            self.view.setSceneRect(saved_scene_rect)
        self._set_zoom_preview_alignment(False)
        z = self.view.layer.get_zoom()
        self.view.setTransform(QTransform.fromScale(z, z))

    def _commit_smooth_zoom_stage2(self) -> None:
        """Stage 2: commit one crisp HiDPI re-rasterization and clear animation state."""
        self._zoom_settle_timer.stop()
        anim = self._zoom_anim
        self._zoom_anim = None
        if anim is not None:
            anim.stop()
        target = self._zoom_anim_target
        anchor = self._zoom_anim_anchor
        self._zoom_anim_target = None
        self._zoom_anim_current = None
        self._zoom_anim_anchor = None
        self._zoom_anim_anchor_local = None
        if target is not None:
            self.set_zoom(target, anchor_viewport=anchor)
        else:
            saved_scene_rect = self._zoom_anim_scene_rect
            self._zoom_anim_scene_rect = None
            if saved_scene_rect is not None:
                self.view.setSceneRect(saved_scene_rect)
            self._set_zoom_preview_alignment(False)
            z = self.view.layer.get_zoom()
            self.view.setTransform(QTransform.fromScale(z, z))

    def finish_zoom_animation(self) -> None:
        """Flush any active Two-Stage Smooth Zoom animation immediately to Stage 2."""
        if (
            self._zoom_anim is not None
            or self._zoom_settle_timer.isActive()
            or self._zoom_anim_target is not None
            or self._zoom_anim_current is not None
        ):
            self._commit_smooth_zoom_stage2()

    def apply_zoom_request(
        self,
        target: float,
        *,
        anchor_viewport: tuple[float, float] | None = None,
        duration_ms: int = 180,
    ) -> None:
        """Apply a user-facing zoom change, animating only when enabled and visible."""
        clamped = max(0.25, min(4.0, float(target)))
        if self.window.isVisible() and self.smooth_zoom_enabled():
            self.animate_zoom_to(
                clamped, anchor_viewport=anchor_viewport, duration_ms=duration_ms
            )
        else:
            self.set_zoom(clamped, anchor_viewport=anchor_viewport)

    def animate_zoom_to(
        self,
        target: float,
        *,
        anchor_viewport: tuple[float, float] | None = None,
        duration_ms: int = 180,
    ) -> None:
        """Two-stage 60 FPS smooth zoom: Stage 1 view transform -> Stage 2 HiDPI commit."""
        clamped = max(0.25, min(4.0, float(target)))
        current = (
            self._zoom_anim_current
            if self._zoom_anim_current is not None
            else self.view.layer.get_zoom()
        )
        if not self.smooth_zoom_enabled() or abs(clamped - current) < 0.005 or duration_ms <= 0:
            self.set_zoom(clamped, anchor_viewport=anchor_viewport)
            return
        if hasattr(self, "_caret_glide"):
            self._clear_caret_glide(restore=True)
        anchor = self._resolve_zoom_anchor(anchor_viewport)
        in_preview = (
            self._zoom_anim is not None or self._zoom_anim_scene_rect is not None
        )
        anchor_local: tuple[int, float, float] | None
        if in_preview and self._zoom_anim_anchor_local is not None:
            anchor = self._zoom_anim_anchor or anchor
            anchor_local = self._zoom_anim_anchor_local
        else:
            anchor_local = self._capture_zoom_anchor_local(anchor)
        self._zoom_settle_timer.stop()
        old = self._zoom_anim
        self._zoom_anim = None
        if old is not None:
            old.stop()
        self._zoom_anim_base = self.view.layer.get_zoom()
        if self._zoom_anim_scene_rect is None:
            self._zoom_anim_scene_rect = QRectF(self.view.sceneRect())
        self._zoom_anim_target = clamped
        self._zoom_anim_anchor = anchor
        self._zoom_anim_anchor_local = anchor_local
        from solidwriting.ui.smooth_motion import DisplayClockAnimation

        anim = DisplayClockAnimation(self, target=self.window, easing="out_cubic")
        anim.setStartValue(current)
        anim.setEndValue(clamped)
        anim.setDuration(duration_ms)
        anim.valueChanged.connect(lambda v: self._on_smooth_zoom_step(float(v)))
        anim.finished.connect(self._commit_smooth_zoom_stage2)
        self._zoom_anim = anim
        anim.start()

    def set_touch_simulation(self, enabled: bool) -> None:
        from solidwriting.ui.preference_store import preference_store

        self._touch_sim = bool(enabled)
        if hasattr(self, "_touch_controller"):
            self._touch_controller.state.enabled = self._touch_sim
            self._sync_touch_selection_handles(self.runtime.selection)
        preference_store().set_item("sw-touch-sim", "1" if self._touch_sim else "0")
        self.apply_responsive(float(self.window.width() or COMPACT_OFF))

    def touch_simulation_enabled(self) -> bool:
        from solidwriting.ui.preference_store import preference_store

        return self._touch_sim or preference_store().get_item("sw-touch-sim") in {"1", "on"}

    def apply_responsive(self, width: float) -> None:
        """
        Multi-orientation responsive layout (phone portrait/landscape, tablet
        portrait/landscape, desktop narrow/standard/ultrawide), touch targets,
        outline auto-collapse, fit-width upkeep and tab-strip overflow.
        """
        from solidwriting.ui.responsive import classify_viewport

        height = float(self.window.height() or 860)
        rstate = classify_viewport(
            width,
            height,
            touch_sim=self.touch_simulation_enabled(),
            platform_profile=self.platform_profile,
        )
        self.responsive_state = rstate
        self.root.setProperty("viewport-class", rstate.viewport_class)
        self.root.setProperty("touch-mode", rstate.touch_mode)
        self.root.setProperty("mobile-shell", rstate.is_mobile_platform)
        self.toolbar.home_btn.setFixedSize(
            max(28, rstate.min_hit_px - 8) if rstate.touch_mode else 28,
            max(26, rstate.header_height_px - 4),
        )
        compact = self.toolbar.property("compact") is True
        if not compact and width < COMPACT_ON:
            self.toolbar.setProperty("compact", True)
        elif compact and width >= COMPACT_OFF:
            self.toolbar.setProperty("compact", False)
        if width < COLLAPSE_ON and self.outline_open() and not self.auto_collapsed_outline:
            self.auto_collapsed_outline = True
            self.set_outline_open(False)
        elif width >= COLLAPSE_OFF and self.auto_collapsed_outline:
            self.auto_collapsed_outline = False
            self.set_outline_open(True)
        # On phone/tablet viewports keep at most one side pane open so the writing
        # canvas never collapses to zero width.
        if (
            rstate.max_open_side_panes <= 1
            and not self.inspector.isHidden()
            and not self.review.isHidden()
        ):
            self.set_review_open(False)
        if self.auto_fit:
            self.apply_fit_width()
        self.refresh_overflow()  # - the tab-strip ``⋯`` indicator
        self.refresh_context_toolbars()

    def refresh_overflow(self) -> None:
        if self._ribbon_ctl is not None:
            self._ribbon_ctl.refresh_overflow()

    # mode

    def _on_mode_selected(self, index: int) -> None:
        mode = self.mode_select.itemData(index)
        if not isinstance(mode, str):
            return
        previous = self.runtime.mode
        if not self.runtime.set_mode(cast(EditMode, mode)):
            self.sync_mode()  # rejected → revert
        elif self.runtime.mode != previous:
            # say what the switch changed ( only re-selects
            # the combo): "Viewing - editing disabled" in the status slot.
            self.flash_status(MODE_HINTS.get(self.runtime.mode, ""))
        self.view.setFocus()  # Return keyboard focus to the editor.

    def sync_mode(self) -> None:
        """``"Editing mode"``, so the control gave no clue which mode was live."""
        index = self.mode_select.findData(self.runtime.mode)
        if index >= 0 and index != self.mode_select.currentIndex():
            self.mode_select.blockSignals(True)
            self.mode_select.setCurrentIndex(index)
            self.mode_select.blockSignals(False)
        self.mode_select.setToolTip(MODE_HINTS.get(self.runtime.mode, "Editing mode"))
        # - mirror the mode.
        if self._ribbon_ctl is not None:
            self._ribbon_ctl.sync_review_modes()

    # find bar

    def open_find(self) -> None:
        self.find_bar.open()

    def close_find(self) -> None:
        self.find_bar.close()

    def open_find_replace(self) -> None:
        """Open the native Find and Replace dialog (Ctrl+H, editor extension).
        The dialog drives the same search engine as the pill; opening it
        closes the pill so one query surface owns the engine state."""
        from solidwriting.ui.find_replace_dialog import FindReplaceDialog

        self.close_find()
        if self._fr_dialog is None:
            self._fr_dialog = FindReplaceDialog(self, parent=self.window)
        self._fr_dialog.show()
        self._fr_dialog.raise_()
        self._fr_dialog.activateWindow()

    # --- shortcuts & about tabs (Ctrl+/) ---------------------------------

    def open_about_tab(self, tab_key: str = "overview") -> StartScreenHandle:
        """Open the in-window Backstage About page focused on ``tab_key``."""
        handle = self.open_start_screen(page="about")
        if self._backstage is not None:
            self._backstage.select_about_tab(tab_key)
        return handle

    def open_shortcuts_cheatsheet(self) -> None:
        """Open Keyboard Shortcuts inside the Backstage About -> Shortcuts tab."""
        self.open_about_tab("shortcuts")

    def _shortcuts_sheet_closed(self) -> None:
        self._shortcuts_sheet = None

    def open_about_guide_dialog(
        self, *, initial_tab: Literal["about", "guide", "mcp"] = "guide"
    ) -> Any:
        """Open User Guide, CLI/MCP, About, Libraries, License, and Ecosystem."""
        import json as _json
        import platform

        from PySide6 import __version__ as pyside_ver
        from PySide6.QtCore import QSize, qVersion
        from PySide6.QtGui import QIcon
        from PySide6.QtWidgets import (
            QFrame,
            QHeaderView,
            QPlainTextEdit,
            QTableWidget,
            QTableWidgetItem,
            QTabWidget,
            QTextBrowser,
        )

        from solidwriting.integrations.live_ipc import LIVE_MCP_ENDPOINT
        from solidwriting.integrations.mcp_server import mcp_tool_catalog
        from solidwriting.ui.backstage_about import THIRD_PARTY_LIBRARIES, legal_text
        from solidwriting.ui.dialog_shell import DialogShellOptions, create_dialog_shell
        from solidwriting.ui.ui_tokens import (
            RADIUS_MD,
            RADIUS_SM,
            style_primary_button,
            tokens_for,
        )

        theme = self.theme_name
        t = tokens_for(theme)
        handle = create_dialog_shell(
            DialogShellOptions(
                prefix="about",
                title="User Guide & About",
                width=720,
                min_width=300,
                height=580,
                theme=theme,
            )
        )
        from solidwriting.ui.dialog_shell import dialog_viewport_size

        about_vw, about_vh = dialog_viewport_size(handle.dialog)
        about_mobile = is_mobile_viewport(about_vw, about_vh, handle.dialog)
        tab_qss = (
            f"QTabWidget#sw-about-tabs::pane {{ border: 1px solid {t.border_subtle}; "
            f"border-radius: {RADIUS_MD}px; background: {t.surface_card}; }}"
            f"QTabWidget#sw-about-tabs > QTabBar::tab {{ background: {t.surface_subtle}; "
            f"color: {t.ink_secondary}; border: 1px solid {t.border_subtle}; "
            f"border-bottom: none; border-top-left-radius: {RADIUS_SM}px; "
            f"border-top-right-radius: {RADIUS_SM}px; padding: 6px 12px; margin-right: 3px; }}"
            f"QTabWidget#sw-about-tabs > QTabBar::tab:selected {{ background: {t.surface_card}; "
            f"color: {t.ink_primary}; font-weight: 600; "
            f"border-bottom: 2px solid {t.accent_fill}; }}"
            f"QTabWidget#sw-about-tabs > QTabBar::tab:hover {{ background: {t.surface_hover}; }}"
        )
        surface_qss = (
            f"background: {t.surface_card}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_subtle}; border-radius: {RADIUS_SM}px; padding: 6px;"
        )
        table_qss = (
            f"QTableWidget {{ background: {t.surface_card}; color: {t.ink_primary}; "
            f"alternate-background-color: {t.surface_subtle}; "
            f"gridline-color: {t.border_subtle}; border: 1px solid {t.border_subtle}; "
            f"border-radius: {RADIUS_SM}px; }}"
            f"QTableWidget::item {{ padding: 4px 6px; }}"
            f"QTableWidget::item:selected {{ background: {t.accent_subtle}; "
            f"color: {t.accent_text}; }}"
            f"QHeaderView::section {{ background: {t.surface_subtle}; color: {t.ink_secondary}; "
            f"border: none; border-bottom: 1px solid {t.border_strong}; "
            f"padding: 5px 6px; font-weight: 600; }}"
        )
        sec_btn_qss = (
            f"QPushButton {{ background: {t.surface_subtle}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_strong}; border-radius: {RADIUS_SM}px; "
            f"padding: 5px 12px; min-height: 28px; }}"
            f"QPushButton:hover {{ background: {t.surface_hover}; }}"
        )

        header_card = QFrame(handle.body)
        header_card.setObjectName("sw-about-card")
        header_card.setFrameShape(QFrame.Shape.NoFrame)
        header_card.setStyleSheet(
            f"QFrame#sw-about-card {{ background: {t.surface_card}; "
            f"border: 1px solid {t.border_subtle}; border-radius: {RADIUS_MD}px; }}"
        )
        hc_outer = QHBoxLayout(header_card)
        hc_outer.setContentsMargins(14, 10, 14, 10)
        hc_outer.setSpacing(12)
        icon_lbl = QLabel(header_card)
        icon_lbl.setFixedSize(36, 36)
        from solidwriting.resources import icon_path

        icon_file = icon_path()
        if icon_file.is_file():
            pm = QIcon(str(icon_file)).pixmap(QSize(36, 36))
            if not pm.isNull():
                icon_lbl.setPixmap(pm)
        hc_outer.addWidget(icon_lbl)
        hc_lay = QVBoxLayout()
        hc_lay.setSpacing(2)
        hc_title = QLabel("SolidWriting", header_card)
        hc_font = hc_title.font()
        hc_font.setPixelSize(16)
        hc_font.setBold(True)
        hc_title.setFont(hc_font)
        hc_title.setStyleSheet(f"color: {t.ink_primary}; border: none; background: transparent;")
        hc_desc = QLabel(
            "DOCX and ODT word processor for desktop and mobile.",
            header_card,
        )
        hc_desc.setWordWrap(True)
        hc_desc.setStyleSheet(f"color: {t.ink_muted}; border: none; background: transparent;")
        hc_copy = QLabel("Copyright 2026 Berkay Gediz and SolidWriting contributors", header_card)
        hc_copy.setObjectName("sw-about-copyright")
        hc_copy.setWordWrap(True)
        hc_copy.setMinimumWidth(0)
        hc_copy.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        hc_copy.setStyleSheet(
            f"color: {t.ink_muted}; border: none; background: transparent; font-size: 11px;"
        )
        hc_lay.addWidget(hc_title)
        hc_lay.addWidget(hc_desc)
        hc_lay.addWidget(hc_copy)
        hc_outer.addLayout(hc_lay, 1)
        handle.body_layout.addWidget(header_card)

        tabs = QTabWidget(handle.body)
        tabs.setObjectName("sw-about-tabs")
        tabs.setDocumentMode(True)
        tabs.setStyleSheet(tab_qss)

        guide_html = (
            f"<div style='color:{t.ink_primary}; line-height:1.45;'>"
            "<h3 style='margin-top:4px;'>Quick Start</h3>"
            "<ul>"
            "<li>Press <code>Ctrl+G</code> or click the page number to jump to a "
            "page. <code>Ctrl+K</code> opens commands; <code>Ctrl+/</code> shows "
            "shortcuts.</li>"
            "<li>Use the Home ribbon for styles and formatting. Design controls page "
            "color, borders, and spacing.</li>"
            "<li>Hover the top or bottom page margin and choose Edit, or "
            "double-click it to edit headers and footers.</li>"
            "<li>Switch between Editing, Suggesting, and Viewing on the top strip. "
            "Comments and Inspector open beside the page.</li>"
            "<li>Pick Light, Dark, Warm Paper, Slate, or High Contrast in Options. "
            "Press <code>Alt</code> for the menu bar.</li>"
            "</ul>"
            "</div>"
        )
        guide_panel = QWidget(tabs)
        guide_lay = QVBoxLayout(guide_panel)
        guide_lay.setContentsMargins(10, 10, 10, 10)
        guide_lay.setSpacing(8)
        guide_view = QTextBrowser(guide_panel)
        guide_view.setObjectName("sw-about-guide")
        guide_view.setOpenExternalLinks(False)
        guide_view.setStyleSheet(surface_qss)
        guide_view.setHtml(guide_html)
        copy_guide_btn = QPushButton("Copy User Guide", guide_panel)
        copy_guide_btn.setObjectName("sw-about-copy-guide")
        copy_guide_btn.setStyleSheet(sec_btn_qss)
        copy_guide_btn.clicked.connect(
            lambda: (
                QApplication.clipboard().setText(guide_view.toPlainText())  # type: ignore[union-attr]
                if QApplication.clipboard() is not None
                else None
            )
        )
        guide_lay.addWidget(guide_view, 1)
        guide_lay.addWidget(copy_guide_btn, 0, Qt.AlignmentFlag.AlignRight)
        tabs.addTab(guide_panel, "User Guide")

        sys_panel = QWidget(tabs)
        sys_lay = QVBoxLayout(sys_panel)
        sys_lay.setContentsMargins(10, 10, 10, 10)
        sys_lay.setSpacing(8)
        sys_info = (
            "SolidWriting Desktop & Mobile\n"
            f"Python {platform.python_version()} ({platform.architecture()[0]})\n"
            f"PySide6 {pyside_ver} / Qt {qVersion()}\n"
            f"OS: {platform.platform()}\n"
            f"Active theme: {theme}\n"
            "Formats: DOCX, DOCM, DOC, ODT, OTT, FODT, RTF, Markdown, HTML, PDF export\n"
            "Bridge: Meshranium Local Named-Pipe / Socket IPC\n"
            f"Live MCP endpoint: {LIVE_MCP_ENDPOINT}"
        )
        diag_box = QPlainTextEdit(sys_info, sys_panel)
        diag_box.setObjectName("sw-about-diag")
        diag_box.setReadOnly(True)
        diag_box.setStyleSheet(surface_qss)
        copy_btn = QPushButton("Copy System Info", sys_panel)
        copy_btn.setObjectName("sw-about-copy-sysinfo")
        copy_btn.setStyleSheet(sec_btn_qss)
        copy_btn.clicked.connect(
            lambda: (
                QApplication.clipboard().setText(sys_info)  # type: ignore[union-attr]
                if QApplication.clipboard() is not None
                else None
            )
        )
        export_diag_btn = QPushButton("Export Diagnostics...", sys_panel)
        export_diag_btn.setObjectName("sw-about-export-diagnostics")
        export_diag_btn.setStyleSheet(sec_btn_qss)
        export_diag_btn.clicked.connect(lambda: self.export_diagnostics())
        sys_btn_row = QWidget(sys_panel)
        sys_btn_lay = QHBoxLayout(sys_btn_row)
        sys_btn_lay.setContentsMargins(0, 0, 0, 0)
        sys_btn_lay.addWidget(export_diag_btn)
        sys_btn_lay.addStretch(1)
        sys_btn_lay.addWidget(copy_btn)
        sys_lay.addWidget(diag_box, 1)
        sys_lay.addWidget(sys_btn_row, 0)
        tabs.addTab(sys_panel, "About && System")

        catalog = mcp_tool_catalog()
        mcp_panel = QWidget(tabs)
        mcp_lay = QVBoxLayout(mcp_panel)
        mcp_lay.setContentsMargins(10, 10, 10, 10)
        mcp_lay.setSpacing(8)
        mcp_note = QLabel(
            f"Endpoint: {LIVE_MCP_ENDPOINT}   |   "
            f"Tools: {len(catalog)} (File / Batch + Live Window)",
            mcp_panel,
        )
        mcp_note.setWordWrap(True)
        mcp_note.setStyleSheet(f"color: {t.ink_muted}; background: transparent;")
        mcp_lay.addWidget(mcp_note)
        mcp_table = QTableWidget(len(catalog), 3, mcp_panel)
        mcp_table.setObjectName("sw-about-mcp-table")
        mcp_table.setAlternatingRowColors(True)
        mcp_table.verticalHeader().setVisible(False)
        mcp_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        mcp_table.setHorizontalHeaderLabels(["Tool", "Scope", "Description"])
        mcp_table.setStyleSheet(table_qss)
        for row_i, (tool_name, tool_desc) in enumerate(catalog):
            scope = "Live Window" if tool_name.startswith("live_") else "File / Batch"
            mcp_table.setItem(row_i, 0, QTableWidgetItem(tool_name))
            mcp_table.setItem(row_i, 1, QTableWidgetItem(scope))
            mcp_table.setItem(row_i, 2, QTableWidgetItem(tool_desc))
        hdr = mcp_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        mcp_cfg = _json.dumps(
            {
                "mcpServers": {
                    "solidwriting": {
                        "command": "python",
                        "args": ["-m", "solidwriting.cli", "mcp"],
                    }
                }
            },
            indent=2,
        )
        mcp_box = QPlainTextEdit(mcp_cfg, mcp_panel)
        mcp_box.setObjectName("sw-about-mcp-cfg")
        mcp_box.setReadOnly(True)
        mcp_box.setMaximumHeight(92)
        mcp_box.setStyleSheet(surface_qss)
        copy_mcp_btn = QPushButton("Copy MCP Config", mcp_panel)
        copy_mcp_btn.setObjectName("sw-about-copy-mcp")
        copy_mcp_btn.setStyleSheet(sec_btn_qss)
        copy_mcp_btn.clicked.connect(
            lambda: (
                QApplication.clipboard().setText(mcp_cfg)  # type: ignore[union-attr]
                if QApplication.clipboard() is not None
                else None
            )
        )
        mcp_lay.addWidget(mcp_table, 1)
        mcp_lay.addWidget(mcp_box)
        mcp_lay.addWidget(copy_mcp_btn, 0, Qt.AlignmentFlag.AlignRight)
        tabs.addTab(mcp_panel, "CLI && MCP")

        from solidwriting.ui.backstage_about import FIRST_PARTY_LIBRARIES

        libs = (*FIRST_PARTY_LIBRARIES, *THIRD_PARTY_LIBRARIES)
        libs_table = QTableWidget(len(libs), 3, tabs)
        libs_table.setObjectName("sw-about-libs-table")
        libs_table.setAlternatingRowColors(True)
        libs_table.verticalHeader().setVisible(False)
        libs_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        libs_table.setHorizontalHeaderLabels(["Library", "License", "Role"])
        libs_table.setStyleSheet(table_qss)
        libs_table.setWordWrap(True)
        libs_table.setTextElideMode(Qt.TextElideMode.ElideNone)
        for row_i, (lib_name, lic_name, role_desc) in enumerate(libs):
            libs_table.setItem(row_i, 0, QTableWidgetItem(lib_name))
            libs_table.setItem(row_i, 1, QTableWidgetItem(lic_name))
            libs_table.setItem(row_i, 2, QTableWidgetItem(role_desc))
        lib_hdr = libs_table.horizontalHeader()
        lib_hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        lib_hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        lib_hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        lib_hdr.setStretchLastSection(True)
        libs_table.setColumnWidth(0, 190)
        libs_table.resizeRowsToContents()
        tabs.addTab(libs_table, "Libraries")

        lic_text = legal_text()
        lic_view = QPlainTextEdit(lic_text, tabs)
        lic_view.setObjectName("sw-about-lic")
        lic_view.setReadOnly(True)
        lic_view.setStyleSheet(surface_qss)
        tabs.addTab(lic_view, "License")

        eco_view = QTextBrowser(tabs)
        eco_view.setObjectName("sw-about-eco")
        eco_view.setOpenExternalLinks(False)
        eco_view.setStyleSheet(surface_qss)
        eco_view.setHtml(
            f"<div style='color:{t.ink_primary}; line-height:1.45;'>"
            "<h3 style='margin-top:4px;'>Meshranium Ecosystem</h3>"
            "<ul>"
            "<li><b>SolidWriting:</b> Native DOCX/ODT/PDF word processor with "
            "deterministic pagination.</li>"
            "<li><b>Meshranium Connect:</b> Cross-device hub linking desktop apps, "
            "mobile companion, and browser extensions.</li>"
            "<li><b>uKick, uSozluk, LocalModerationLemmy:</b> Browser extensions "
            "routed over Native Messaging and Meshranium IPC.</li>"
            "</ul>"
            "</div>"
        )
        tabs.addTab(eco_view, "Ecosystem")

        tab_index = {"guide": 0, "about": 1, "mcp": 2}.get(initial_tab, 0)
        tabs.setCurrentIndex(tab_index)
        if about_mobile:
            tabs.tabBar().hide()
            tab_strip = QScrollArea(handle.body)
            tab_strip.setObjectName("sw-about-tab-strip")
            tab_strip.setFrameShape(QFrame.Shape.NoFrame)
            tab_strip.setWidgetResizable(True)
            tab_strip.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            tab_strip.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            tab_strip.setStyleSheet(scrollbar_stylesheet(theme))
            tab_strip.setFixedHeight(60)
            tab_host = QWidget(tab_strip)
            tab_host.setObjectName("sw-about-tab-host")
            tab_host_lay = QHBoxLayout(tab_host)
            tab_host_lay.setContentsMargins(0, 0, 0, 0)
            tab_host_lay.setSpacing(4)
            about_tab_qss = (
                f"QPushButton {{ background: {t.surface_subtle}; color: {t.ink_secondary}; "
                f"border: 1px solid {t.border_subtle}; border-radius: {RADIUS_SM}px; "
                f"padding: 6px 12px; font-weight: 600; }}"
                f"QPushButton:checked {{ background: {t.surface_card}; color: {t.ink_primary}; "
                f"border-bottom: 2px solid {t.accent_fill}; }}"
                f"QPushButton:hover {{ background: {t.surface_hover}; }}"
            )
            tab_buttons: list[QPushButton] = []
            for index in range(tabs.count()):
                tab_button = QPushButton(tabs.tabText(index), tab_host)
                tab_button.setObjectName("sw-about-tab-btn")
                tab_button.setCheckable(True)
                tab_button.setAutoExclusive(True)
                tab_button.setMinimumHeight(44)
                tab_button.setMinimumWidth(
                    max(56, tab_button.sizeHint().width() + 8)
                )
                tab_button.setStyleSheet(about_tab_qss)
                tab_button.clicked.connect(
                    lambda _checked=False, idx=index: tabs.setCurrentIndex(idx)
                )
                tab_host_lay.addWidget(tab_button)
                tab_buttons.append(tab_button)
            tab_host_lay.addStretch(1)
            tab_strip.setWidget(tab_host)
            install_touch_scroll(tab_strip, horizontal=True, vertical=False)

            def _sync_about_tab_buttons(index: int) -> None:
                for btn_index, tab_button in enumerate(tab_buttons):
                    tab_button.setChecked(btn_index == index)
                if 0 <= index < len(tab_buttons):
                    tab_strip.ensureWidgetVisible(tab_buttons[index], 16, 0)

            tabs.currentChanged.connect(_sync_about_tab_buttons)
            handle.body_layout.addWidget(tab_strip)
            _sync_about_tab_buttons(tab_index)
        handle.body_layout.addWidget(tabs, 1)
        if about_mobile:
            install_mobile_scroll_handlers(handle.dialog)
        close_btn = QPushButton("Close", handle.foot)
        style_primary_button(close_btn, theme)
        close_btn.clicked.connect(handle.close)
        handle.foot_layout.addWidget(close_btn)
        handle.show()
        return handle

    # --- selection ---------------------

    def set_selection(self, next_selection: DocSelection | None) -> None:
        if next_selection is not None and next_selection.is_collapsed:
            expanded = self._expand_placeholder(next_selection)
            if expanded is not None:
                next_selection = expanded
        self.runtime.selection = next_selection
        self.runtime.cell_selection = None
        self.runtime.pending_style = None
        self._seam_refresh_selection_visuals(self.runtime.state())
        self._seam_mirror_sync(self.runtime.state())
        self._seam_notify_change()
        self._seam_on_selection_change(next_selection)

    def _expand_placeholder(self, selection: DocSelection) -> DocSelection | None:
        focus = selection.focus
        # Most documents carry no SDT props at all. Checking that first keeps
        # the startup caret from paying sdt_at_position's table-cell fallback,
        # which builds the full location index across every block (measured
        # ~3.2s on a 904k-block document). With no props the old code always
        # returned None here, so this is behaviour-neutral.
        sdts = self.runtime.doc.sdts
        if not sdts:
            return None
        sdt_id = sdt_at_position(self.runtime.doc, focus)
        props = sdts.get(sdt_id) if sdt_id is not None else None
        if sdt_id is None or props is None or not props.placeholder:
            return None
        for range_ in find_sdt_ranges(self.runtime.doc, sdt_id):
            if (
                range_.block_id == focus.block_id
                and range_.start < focus.offset < range_.end
                and range_.end > range_.start
            ):
                return DocSelection(
                    anchor=DocPosition(block_id=range_.block_id, offset=range_.start),
                    focus=DocPosition(block_id=range_.block_id, offset=range_.end),
                )
        return None

    # --- typing ---------------

    def insert_text(self, text: str) -> None:
        with diag.timed(
            "typing",
            slow_ms=100,
            chars=len(text),
            blocks=len(self.runtime.doc.blocks),
        ):
            self.runtime.dispatch(insert_text(text))

    def insert_with_auto_correct(self, data: str) -> None:
        with diag.timed(
            "typing",
            slow_ms=100,
            chars=len(data),
            blocks=len(self.runtime.doc.blocks),
        ):
            self._insert_with_auto_correct_impl(data)

    def _insert_plain_outside_sdt(self, text: str) -> None:
        """Insert plain text outside any adjacent inline content control."""
        sel = self.runtime.selection
        if sel is None or not sel.is_collapsed:
            self.runtime.dispatch(insert_text(text))
            return
        from unified_libs.unicode_text.utf16 import u16_len

        from solidwriting.model.defaults import DEFAULT_CHAR_STYLE
        from solidwriting.model.ops import InsertTextOp
        from solidwriting.model.position import DocPosition, DocSelection
        from solidwriting.model.text import block_by_id, style_at_runs

        block = block_by_id(self.runtime.doc, sel.focus.block_id)
        inherited = style_at_runs(block.runs, sel.focus.offset) if block is not None else None
        base = inherited if inherited is not None else DEFAULT_CHAR_STYLE
        clean_color = DEFAULT_CHAR_STYLE.color if base.color == "#808080" else base.color
        clean_style = replace(
            base,
            sdt_path=None,
            color=clean_color,
            link=None,
            footnote_ref=None,
        )
        end_pos = DocPosition(
            block_id=sel.focus.block_id,
            offset=sel.focus.offset + u16_len(text),
        )
        self.runtime.commit(
            Transaction(
                ops=[InsertTextOp(at=sel.focus, text=text, style=clean_style)],
                selection_after=DocSelection(anchor=end_pos, focus=end_pos),
                origin="typing",
            )
        )

    def _sdt_right_edge_at_caret(self) -> tuple[str | None, Any]:
        """Return ``(sdt_id, props)`` if collapsed caret sits at the right edge of an SDT."""
        sel = self.runtime.selection
        if sel is None or not sel.is_collapsed or not self.runtime.doc.sdts:
            return (None, None)
        from solidwriting.editor.commands import sdt_boundary_at_position

        before_sdt, after_sdt = sdt_boundary_at_position(self.runtime.doc, sel.focus)
        if before_sdt is not None and after_sdt != before_sdt:
            return (before_sdt, self.runtime.doc.sdts.get(before_sdt))
        return (None, None)

    def toggle_sdt_design_mode(self, enabled: bool | None = None) -> bool:
        """Toggle Design Mode highlighting for all content controls."""
        target = (not self._sdt_design_mode) if enabled is None else bool(enabled)
        self._sdt_design_mode = target
        self._seam_refresh_selection_visuals(self.runtime.state())
        self.flash_status(
            "Content control Design Mode on." if target else "Content control Design Mode off."
        )
        return target

    def _insert_with_auto_correct_impl(self, data: str) -> None:
        """Insert text through the typographic AutoCorrect table.

        Quotes, dashes and symbols are all handled here; the markdown input
        rules live in ``solidwriting.input``. This module's IME wiring calls
        this method through ``on_insert_text``.
        """
        sel = self.runtime.selection
        if sel is not None and sel.is_collapsed and self.runtime.doc.sdts:
            exited = self._sdt_exited_key
            if (
                exited is not None
                and exited[0] == sel.focus.block_id
                and exited[1] == sel.focus.offset
            ):
                self._sdt_exited_key = None
                self._insert_plain_outside_sdt(data)
                return
            self._sdt_exited_key = None
            right_id, right_props = self._sdt_right_edge_at_caret()
            if (
                right_id is not None
                and right_props is not None
                and right_props.type in ("checkbox", "dropDown")
            ):
                # Caret sits immediately AFTER a checkbox or dropdown: typing
                # (including Space!) writes normal text outside the control.
                self._insert_plain_outside_sdt(data)
                return
        sdt_id = self._sdt_at_caret()
        if sdt_id is not None:
            sdts = self.runtime.doc.sdts
            props = sdts.get(sdt_id) if sdts is not None else None
            if props is not None:
                if props.type == "checkbox" and not props.lock_content and data == " ":
                    from solidwriting.editor.commands import toggle_sdt_checkbox

                    self.runtime.dispatch(toggle_sdt_checkbox(sdt_id))
                    return
                # Not text-editable: locked content, pure dropdowns, checkboxes.
                if props.lock_content or props.type in ("dropDown", "checkbox"):
                    return
                if props.placeholder:
                    # First keystroke replaces the gray prompt with content.
                    self.runtime.dispatch(set_sdt_content(sdt_id, data))
                    if props.temporary:
                        from solidwriting.editor.commands import remove_content_control

                        self.runtime.dispatch(
                            remove_content_control(sdt_id, delete_contents=False)
                        )
                    return
                if props.temporary:
                    self.runtime.dispatch(insert_text(data))
                    from solidwriting.editor.commands import remove_content_control

                    self.runtime.dispatch(
                        remove_content_control(sdt_id, delete_contents=False)
                    )
                    return
        if not self._auto_correct_enabled:
            self.runtime.dispatch(insert_text(data))
            return
        selection = self.runtime.selection
        if (
            len(data) == 1
            and selection is not None
            and selection.is_collapsed
            and data in ('"', "'", "-", ")")
        ):
            block = self._edited_paragraph(selection.focus.block_id)
            prev = (
                text_of_runs(block.runs)[: selection.focus.offset]
                if block is not None
                else ""
            )
            if data in ('"', "'"):
                before = prev[-1:] if prev else ""
                open_quote = before == "" or bool(re.search(r"[\s([{‘“—-]", before))
                if data == '"':
                    self.runtime.dispatch(insert_text("“" if open_quote else "”"))
                else:
                    self.runtime.dispatch(insert_text("‘" if open_quote else "’"))
                return
            if data == "-" and prev.endswith("-") and not prev.endswith("--"):
                self.runtime.dispatch(replace_back_and_insert(1, "—"))
                return
            if data == ")":
                if re.search(r"\(c$", prev, re.IGNORECASE):
                    self.runtime.dispatch(replace_back_and_insert(2, "©"))
                    return
                if re.search(r"\(r$", prev, re.IGNORECASE):
                    self.runtime.dispatch(replace_back_and_insert(2, "®"))
                    return
                if re.search(r"\(tm$", prev, re.IGNORECASE):
                    self.runtime.dispatch(replace_back_and_insert(3, "™"))
                    return
        # Markdown-style input rules on a space at the paragraph start.
        if data == " " and sdt_id is None and selection is not None and selection.is_collapsed:
            block = self._edited_paragraph(selection.focus.block_id)
            if block is not None:
                prev = text_of_runs(block.runs)[: selection.focus.offset]
                sheet = self.runtime.doc.stylesheet or default_stylesheet()
                heading = re.match(r"^(#{1,6})$", prev)
                heading_style = (
                    style_by_id(sheet, f"Heading{len(heading.group(1))}") if heading else None
                )
                if (
                    heading is not None
                    and heading_style is not None
                    and style_type(heading_style) == "paragraph"
                ):
                    style_id = f"Heading{len(heading.group(1))}"
                    self.runtime.dispatch(replace_back_and_insert(len(prev), ""))
                    self.runtime.dispatch(apply_named_style(style_id))
                    return
                if prev in ("-", "*"):
                    self.runtime.dispatch(replace_back_and_insert(len(prev), ""))
                    self.runtime.dispatch(toggle_list("bullet"))
                    return
                if re.match(r"^\d+[.)]$", prev):
                    self.runtime.dispatch(replace_back_and_insert(len(prev), ""))
                    self.runtime.dispatch(toggle_list("decimal"))
                    return
        self.runtime.dispatch(insert_text(data))

    def _sdt_at_caret(self) -> str | None:
        focus = self.runtime.selection.focus if self.runtime.selection else None
        return sdt_at_position(self.runtime.doc, focus) if focus is not None else None

    def _sdt_blocks_edit(self, *, direction: str = "any") -> bool:
        """
        True when the caret sits in a control whose content must not be edited:
        ``lockContent`` or a pure ``dropDown`` / ``checkbox``.
        Allows deleting an unlocked checkbox from its boundary and splitting
        outside a checkbox/dropdown's right edge.
        """
        sel = self.runtime.selection
        sdts = self.runtime.doc.sdts
        if not sdts:
            return False
        if sel is not None and sel.is_collapsed:
            from solidwriting.editor.commands import sdt_boundary_at_position

            before_sdt, after_sdt = sdt_boundary_at_position(self.runtime.doc, sel.focus)
            if direction == "backward" and before_sdt is not None and after_sdt != before_sdt:
                bprops = sdts.get(before_sdt)
                if bprops is not None and bprops.type == "checkbox" and not bprops.lock_control:
                    return False
            if direction == "forward" and after_sdt is not None and before_sdt != after_sdt:
                aprops = sdts.get(after_sdt)
                if aprops is not None and aprops.type == "checkbox" and not aprops.lock_control:
                    return False
            if direction == "split" and before_sdt is not None and after_sdt != before_sdt:
                bprops = sdts.get(before_sdt)
                if bprops is not None and bprops.type in ("checkbox", "dropDown"):
                    return False
        sdt_id = self._sdt_at_caret()
        if sdt_id is None:
            return False
        props = sdts.get(sdt_id)
        return props is not None and (
            props.lock_content or props.type in ("dropDown", "checkbox")
        )

    def _on_delete_backward(self) -> None:
        if self._sdt_blocks_edit(direction="backward"):
            return
        self.runtime.dispatch(delete_backward())

    def _on_delete_word_backward(self) -> None:
        if self._sdt_blocks_edit(direction="backward"):
            return
        self._caret_snap_pending = True
        self.runtime.dispatch(delete_word_backward())

    def _on_delete_forward(self) -> None:
        """
        The Delete key's forward path lands here;
        pre-fix it was wired to ``lambda: None``, so Delete silently did nothing
        in a real session - the ``deleteForward`` command exists but nothing
        dispatched it.
        """
        if self._sdt_blocks_edit(direction="forward"):
            return
        self.runtime.dispatch(delete_forward())

    def _on_delete_word_forward(self) -> None:
        if self._sdt_blocks_edit(direction="forward"):
            return
        self._caret_snap_pending = True
        self.runtime.dispatch(delete_word_forward())

    def _on_split_paragraph(self) -> None:
        if self._sdt_blocks_edit(direction="split"):
            return
        sdt_id = self._sdt_at_caret()
        if sdt_id is not None:
            sdts = self.runtime.doc.sdts
            props = sdts.get(sdt_id) if sdts is not None else None
            if props is not None and props.type == "plainText" and not props.multi_line:
                return
        self.runtime.dispatch(split_paragraph())

    # --- decorations --

    def set_decoration_specs(self, specs: Sequence[DecorationSpec]) -> None:
        self.decoration_specs = tuple(specs)
        self._seam_refresh_decorations()

    def clear_decorations(self) -> None:
        self.set_decoration_specs(())

    def invalidate_decorations(self) -> None:
        """Re-resolves the CURRENT specs against the current layout and repaints -
        the call for an embedder that mutated a spec object in place. The spec list itself is
        untouched."""
        self._seam_refresh_decorations()

    def _dispatch_decoration_click(self, client_x: float, client_y: float) -> bool:
        """Fires the ``on_click`` of the interactive decoration at this client
        point; ``True`` means one handled the click and caret placement is
        skipped (``selection_controller.on_mouse_down`` gates on it). A
        ``catch (err) { console.error(...) }`` then ``return true``."""
        spec_index = self.view.layer.decoration_at(client_x, client_y)
        if spec_index is None:
            return False
        spec: DecorationSpec | None = None
        if 0 <= spec_index < len(self.decoration_specs):
            spec = self.decoration_specs[spec_index]
        if spec is None or spec.on_click is None:
            return False
        try:
            spec.on_click(DecorationClick(client_x=client_x, client_y=client_y))
        except Exception as err:  # catch (err): console.error - then still true
            _log.error("[solidwriting] decoration on_click threw", exc_info=err)
        return True

    # --- input listeners -------------

    def handle_key_press(self, event: QKeyEvent) -> bool:
        if event.type() == QEvent.Type.ShortcutOverride:
            return False
        if (
            self._math_edit_session is not None
            and self._handle_math_key_press(event)
        ):
            return True
        record = qkey_to_key_event(event)
        if record.key.lower() == "escape":
            if self._read_mode_active:
                self.toggle_read_mode(False)
                record.prevent_default()
                return True
            # The window-level Escape first hides the floating bar.
            if self._context_toolbars is not None:
                self._context_toolbars.hide_active()
            if self._escape_surface():
                return True
            # Two object gestures pre-empt the selection controller's object
            # deselect: leaving crop mode keeps the image selected, and Escape
            # cancels an in-flight rotate drag without committing. Qt has one
            # dispatch, so run them first and consume the key when one acts.
            # Returning True here stops the event before lower-priority
            # listeners see it.
            if self.object_frame.is_cropping():
                self._exit_crop_mode(True)
                record.prevent_default()
                return True
            rotate_ev = RotateKeyEvent(key=record.key)
            self.object_frame.on_rotate_key(rotate_ev)
            if rotate_ev.stopped:
                record.prevent_default()
                return True
        self.selection.on_key_down(record)  # listener order #1
        self.keymap(record)  # listener order #2
        if not record.prevented_default:
            for binding in self.bindings:
                if chord_matches(binding.chord, record, IS_MAC):
                    record.prevent_default()
                    self.run_registered_command(binding.command_id)
                    break
        if not record.prevented_default and self._clipboard_chord(record):
            # ``keydown``: Qt delivers no clipboard key events, so the three
            # chords land here (they never reach the text path - no text).
            record.prevent_default()
        if not record.prevented_default:
            self._input_for_key(event)
        return record.prevented_default

    def _handle_math_key_press(self, event: QKeyEvent) -> bool:
        """Route supported keys to the active equation-internal caret."""
        session = self._math_edit_session
        if session is None:
            return False
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self._end_math_edit_mode()
            return True
        modifiers = event.modifiers()
        if modifiers & (
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier
        ):
            # Undo/redo and other application chords keep their ordinary route.
            return False
        if key in (
            Qt.Key.Key_Left,
            Qt.Key.Key_Right,
            Qt.Key.Key_Up,
            Qt.Key.Key_Down,
        ):
            self._move_math_caret(key)
            return True
        if key == Qt.Key.Key_Backspace:
            self._delete_math_character(backward=True)
            return True
        if key == Qt.Key.Key_Delete:
            self._delete_math_character(backward=False)
            return True
        if modifiers & Qt.KeyboardModifier.AltModifier:
            return False
        text = event.text()
        if text and all(char.isprintable() for char in text):
            self._insert_math_text(text)
            return True
        return False

    def _math_target_at(self, point: PagePoint) -> _MathEditTarget | None:
        """Resolve a display or inline equation and its current placed box."""
        if (
            not point.inside
            or point.page_index < 0
            or point.page_index >= len(self.tree.pages)
        ):
            return None
        hit = hit_test_equation(
            self.tree, point.page_index, point.x, point.y
        )
        if hit is not None:
            location = locate_equation(self.runtime.doc, hit.block_id)
            if location is not None:
                placed = next(
                    (
                        block
                        for block in _iter_placed_blocks(
                            self.tree.pages[point.page_index].blocks
                        )
                        if block.block_id == hit.block_id
                        and block.equation is not None
                    ),
                    None,
                )
                if placed is not None and placed.equation is not None:
                    return _MathEditTarget(
                        block_id=hit.block_id,
                        inline_offset=None,
                        equation=location.block.equation,
                        box=placed.equation.box,
                        page_index=point.page_index,
                        origin_x=placed.x,
                        baseline_y=placed.y + placed.equation.baseline,
                    )

        inline = inline_equation_at(
            self.tree, point.page_index, point.x, point.y
        )
        if inline is None:
            return None
        paragraph = block_by_id(self.runtime.doc, inline.block_id)
        style = (
            style_of_char_at(paragraph.runs, inline.start)
            if paragraph is not None
            else None
        )
        if style is None or style.equation is None:
            return None
        for placed in _iter_placed_blocks(self.tree.pages[point.page_index].blocks):
            if placed.block_id != inline.block_id:
                continue
            for line in placed.lines:
                for fragment in line.fragments:
                    if (
                        fragment.start_offset == inline.start
                        and fragment.equation is not None
                    ):
                        return _MathEditTarget(
                            block_id=inline.block_id,
                            inline_offset=inline.start,
                            equation=style.equation,
                            box=fragment.equation,
                            page_index=point.page_index,
                            origin_x=placed.x + fragment.x,
                            baseline_y=placed.y + line.y + line.ascent,
                        )
        return None

    def _math_target_for_session(
        self, session: _MathEditSession
    ) -> _MathEditTarget | None:
        """Resolve a session against the live tree, preferring its last page."""
        page_count = len(self.tree.pages)
        if page_count == 0:
            return None
        hint = min(max(session.page_index, 0), page_count - 1)
        pages = chain(
            (hint,), (index for index in range(page_count) if index != hint)
        )
        if session.inline_offset is None:
            location = locate_equation(self.runtime.doc, session.block_id)
            if location is None:
                return None
            equation = location.block.equation
            for page_index in pages:
                placed = next(
                    (
                        block
                        for block in _iter_placed_blocks(
                            self.tree.pages[page_index].blocks
                        )
                        if block.block_id == session.block_id
                        and block.equation is not None
                    ),
                    None,
                )
                if placed is not None and placed.equation is not None:
                    return _MathEditTarget(
                        block_id=session.block_id,
                        inline_offset=None,
                        equation=equation,
                        box=placed.equation.box,
                        page_index=page_index,
                        origin_x=placed.x,
                        baseline_y=placed.y + placed.equation.baseline,
                    )
            return None

        paragraph = block_by_id(self.runtime.doc, session.block_id)
        if paragraph is None:
            return None
        style = style_of_char_at(paragraph.runs, session.inline_offset)
        if style is None or style.equation is None:
            return None
        for page_index in pages:
            for placed in _iter_placed_blocks(self.tree.pages[page_index].blocks):
                if placed.block_id != session.block_id:
                    continue
                for line in placed.lines:
                    for fragment in line.fragments:
                        if (
                            fragment.start_offset == session.inline_offset
                            and fragment.equation is not None
                        ):
                            return _MathEditTarget(
                                block_id=session.block_id,
                                inline_offset=session.inline_offset,
                                equation=style.equation,
                                box=fragment.equation,
                                page_index=page_index,
                                origin_x=placed.x + fragment.x,
                                baseline_y=placed.y + line.y + line.ascent,
                            )
        return None

    @staticmethod
    def _math_stop_for_cursor(
        box: MathBox, cursor: MathEditCursor
    ) -> MathCaretStop | None:
        if not box.caret_stops:
            return None
        exact = next(
            (
                stop
                for stop in box.caret_stops
                if stop.path == cursor.path and stop.offset == cursor.offset
            ),
            None,
        )
        if exact is not None:
            return exact
        def path_distance(path: tuple[int, ...]) -> int:
            common = 0
            for left, right in zip(path, cursor.path, strict=False):
                if left != right:
                    break
                common += 1
            return len(path) + len(cursor.path) - 2 * common

        return min(
            box.caret_stops,
            key=lambda stop: (
                0 if stop.path == cursor.path else 1,
                abs(stop.offset - cursor.offset)
                if stop.path == cursor.path
                else path_distance(stop.path),
                stop.path,
                stop.offset,
            ),
        )

    def _refresh_math_caret(self) -> None:
        """Paint the active math position with the existing page caret overlay."""
        session = self._math_edit_session
        if session is None:
            return
        target = self._math_target_for_session(session)
        if target is None:
            self.view.layer.set_caret(None)
            return
        self._math_edit_session = replace(session, page_index=target.page_index)
        stop = self._math_stop_for_cursor(target.box, session.cursor)
        if stop is None:
            self.view.layer.set_caret(None)
            return
        height = max(1.0, stop.ascent + stop.descent)
        self.view.layer.set_selection_rects(())
        rect = CaretRect(
            page_index=target.page_index,
            x=target.origin_x + stop.x,
            y=target.baseline_y + stop.y - stop.ascent,
            height=height,
        )
        self.view.layer.set_caret(rect)
        self._last_caret_rect = rect

    def _move_math_caret(self, key: int) -> None:
        session = self._math_edit_session
        if session is None:
            return
        target = self._math_target_for_session(session)
        if target is None or not target.box.caret_stops:
            return
        stops = tuple(
            sorted(
                target.box.caret_stops,
                key=lambda stop: (stop.path, stop.offset),
            )
        )
        current = self._math_stop_for_cursor(target.box, session.cursor)
        if current is None:
            return
        index = next(
            (
                i
                for i, stop in enumerate(stops)
                if stop.path == current.path and stop.offset == current.offset
            ),
            0,
        )
        if key == Qt.Key.Key_Left:
            next_index = max(0, index - 1)
            next_stop = stops[next_index]
        elif key == Qt.Key.Key_Right:
            next_index = min(len(stops) - 1, index + 1)
            next_stop = stops[next_index]
        else:
            direction = -1 if key == Qt.Key.Key_Up else 1
            candidates = [
                stop
                for stop in stops
                if (stop.y - current.y) * direction > 0.5
            ]
            next_stop = (
                min(
                    candidates,
                    key=lambda stop: (
                        abs(stop.x - current.x),
                        abs(stop.y - current.y),
                        stop.path,
                        stop.offset,
                    ),
                )
                if candidates
                else current
            )
        self._math_edit_session = replace(
            session,
            cursor=MathEditCursor(next_stop.path, next_stop.offset),
            page_index=target.page_index,
        )
        self._refresh_math_caret()

    def _insert_math_text(self, text: str) -> None:
        session = self._math_edit_session
        if session is None:
            return
        target = self._math_target_for_session(session)
        if target is None:
            return
        result = insert_math_text(
            target.equation, session.cursor, text
        )
        if result is None:
            return
        self._math_edit_session = replace(session, cursor=result.cursor)
        command = (
            edit_equation_cmd(session.block_id, result.equation)
            if session.inline_offset is None
            else edit_inline_equation_cmd(
                session.block_id, session.inline_offset, result.equation
            )
        )
        self.runtime.dispatch(command)

    def _delete_math_character(self, *, backward: bool) -> None:
        session = self._math_edit_session
        if session is None:
            return
        target = self._math_target_for_session(session)
        if target is None:
            return
        result = delete_math_text(
            target.equation, session.cursor, backward=backward
        )
        if result is None:
            return
        self._math_edit_session = replace(session, cursor=result.cursor)
        command = (
            edit_equation_cmd(session.block_id, result.equation)
            if session.inline_offset is None
            else edit_inline_equation_cmd(
                session.block_id, session.inline_offset, result.equation
            )
        )
        self.runtime.dispatch(command)

    def _end_math_edit_mode(self) -> None:
        self._math_edit_session = None
        self._math_click_active = False
        self._seam_refresh_selection_visuals(self.runtime.state())

    def _clipboard_chord(self, record: KeyEventLike) -> bool:
        """Ctrl/Cmd+C/X/V and the OOXML Insert-key pair -> copy / cut / paste.
        ``Ctrl+Insert`` copies and ``Shift+Insert`` pastes. The Insert branch
        is keyed on ``insert``, a named key, so it is layout-independent and
        needs no ctrl/meta gate; the C/X/V branch keeps its ctrl/meta XOR and
        still rejects Shift/Alt (those belong to the host, or OOXML's
        Ctrl+Shift+C copy formatting), never to the plain clipboard trio."""
        insert_pair = record.ctrl_key or record.meta_key or record.shift_key
        if key_matches("insert", record) and insert_pair:
            if record.shift_key:
                self.paste()
            else:
                self.copy()
            return True
        if not (record.ctrl_key or record.meta_key):
            return False
        if record.shift_key and not record.alt_key and key_matches("v", record):
            self.paste_plain_text()
            return True
        if record.alt_key and not record.shift_key and key_matches("v", record):
            self.open_paste_special_dialog()
            return True
        if record.shift_key or record.alt_key:
            return False
        if key_matches("c", record):
            self.copy()
            return True
        if key_matches("x", record):
            self._cut_from_chord()
            return True
        if key_matches("v", record):
            self.paste()
            return True
        return False

    def _escape_surface(self) -> bool:
        return handle_escape()

    def _input_for_key(self, event: QKeyEvent) -> None:
        """Only when ``keydown`` was not prevented and the editor is editable."""
        if self.readonly:
            return
        key = event.key()
        modifiers = event.modifiers()
        ctrl = bool(
            modifiers
            & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier)
        )
        alt = bool(modifiers & Qt.KeyboardModifier.AltModifier)
        input_type: str | None = None
        data: str | None = None
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            input_type = (
                "soft_break"
                if modifiers & Qt.KeyboardModifier.ShiftModifier
                else "split_paragraph"
            )
        elif key == Qt.Key.Key_Backspace:
            input_type = "delete_word_backward" if (ctrl or alt) else "delete_backward"
        elif key == Qt.Key.Key_Delete:
            input_type = "delete_word_forward" if (ctrl or alt) else "delete_forward"
        elif key == Qt.Key.Key_Escape:
            sdt_id = self._sdt_at_caret()
            if sdt_id is not None and self.runtime.doc.sdts:
                ranges = find_sdt_ranges(self.runtime.doc, sdt_id)
                if ranges:
                    last = ranges[-1]
                    exit_pos = DocPosition(block_id=last.block_id, offset=last.end)
                    self.set_selection(DocSelection(anchor=exit_pos, focus=exit_pos))
                    self._sdt_exited_key = (last.block_id, last.end, sdt_id)
            return
        elif not ctrl and not alt:
            text = event.text()
            if text and not any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
                input_type = "insert_text"
                data = text
        if input_type is not None:
            if self.ime.composing:
                self.ime.cancel()
            self.proxy.handle_input(input_type, data=data)

    def mouse_event(
        self,
        kind: Literal["down", "move", "up", "hover", "leave"],
        x: float,
        y: float,
        *,
        now_ms: int | None = None,
        shift: bool = False,
        ctrl: bool = False,
        alt: bool = False,
        meta: bool = False,
        button: int = 0,
    ) -> MouseEventLike:
        """Build the ``MouseEventLike`` a Qt mouse event becomes.
        ``kind == "down"`` advances the click count, ``"up"`` reports the paired
        press's count, and ``"move"``/``"hover"``/``"leave"`` report 0. Before
        this pacing, every hover/release inflated the count, so an ordinary
        click after a hover arrived as ``detail >= 3`` and the controller took
        the triple-click (select-paragraph) branch instead of arming the drag.
        ``target_classes`` stays empty.
        LEFT button, not Qt's ``MouseButton.LeftButton == 1``."""
        now = now_ms if now_ms is not None else _now_ms()
        if kind == "down":
            detail = self._clicks.next(x, y, now)
        elif kind == "up":
            detail = self._clicks.current
        else:
            detail = 0
        event = MouseEventLike(
            client_x=float(x),
            client_y=float(y),
            button=button,
            detail=detail,
            shift_key=shift,
            ctrl_key=ctrl,
            meta_key=meta,
            alt_key=alt,
        )
        if kind == "down":
            self.selection.on_mouse_down(event)
        elif kind == "move":
            self.selection.on_mouse_move(event)
        elif kind == "up":
            self.selection.on_mouse_up()
            if self.painter_armed:
                self._apply_format_painter()
        elif kind == "hover":
            self.selection.on_hover_move(event)
        else:
            self.selection.on_hover_leave()
        return event

    # ------------------------------------------------------------------
    # event filter (the canvas event block)
    # ------------------------------------------------------------------

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt name
        """Route viewport key/mouse/IME events + root resizes.
        ``destroy`` uninstalls the filters and raises :attr:`_torn_down`; the
        flag is belt-and-braces for events already queued against a widget
        Qt has deleted (offscreen teardown raises ``RuntimeError`` otherwise)."""
        if self._torn_down:
            return False
        etype = event.type()
        if (
            sys.platform != "darwin"
            and etype == QEvent.Type.KeyRelease
        ):
            ke = cast(QKeyEvent, event)
            alt_only = ke.modifiers() in (
                Qt.KeyboardModifier.NoModifier,
                Qt.KeyboardModifier.AltModifier,
            )
            if ke.key() == Qt.Key.Key_Alt and alt_only:
                if self.setting_value("sw-keytips-on-alt", "off") == "on":
                    self.toggle_keytips()
                    return True
                if not self.menubar_always_visible():
                    mb = self.window.menuBar()
                    if mb is not None:
                        mb.setVisible(not mb.isVisible())
                        return False
        if etype == QEvent.Type.Wheel:
            # Scrolling away from the link parks its card (the controller
            # never gets a leave for a wheel, so the seam state would stick).
            self._container.clear_hover()
            # Same for the band affordance (viewport-derived position).
            self._hide_band_hover()
        if etype in (
            QEvent.Type.DragEnter,
            QEvent.Type.DragMove,
            QEvent.Type.Drop,
        ) and obj in self._drop_targets:
            return self._route_drop(cast(QDropEvent, event))
        if etype == QEvent.Type.MouseButtonRelease:
            released = cast(QMouseEvent, event).position().toPoint()
            is_mobile = bool(
                getattr(self, "platform_profile", None) is not None
                and self.platform_profile.is_mobile
            )
            if isinstance(obj, QLineEdit):
                parent_combo = obj.parentWidget()
                if (
                    isinstance(parent_combo, QComboBox)
                    and is_mobile
                    and parent_combo.isEnabled()
                    and obj.rect().contains(released)
                ):
                    def _toggle_edit_combo(cb: QComboBox = parent_combo) -> None:
                        if not shiboken6.isValid(cb) or not cb.isEnabled():
                            return
                        popup = cb.view()
                        if popup is not None and popup.isVisible():
                            cb.hidePopup()
                        else:
                            cb.showPopup()

                    QTimer.singleShot(0, _toggle_edit_combo)
                    return True
            if not is_mobile and isinstance(obj, QComboBox):
                for combo in self._focus_combos():
                    if combo is not obj or not combo.isVisible():
                        continue
                    if combo.rect().contains(released):
                        QTimer.singleShot(0, self.view.setFocus)
                        break
        if obj is self.root:
            if etype == QEvent.Type.Resize:
                # Root Resize is the trigger, but measure the WINDOW: the
                # central root loses the outline dock's width when the pane
                # opens, and reacting to that shrank width toggles the pane
                # again (self-oscillation while scrolling/resizing).
                self.apply_responsive(float(self.window.width()))
                self.apply_responsive_layout(self.window.width(), self.window.height())
                self._reposition_side_overlays()
                return False
            return False
        if etype == QEvent.Type.ContextMenu and obj in (self._viewport, self.view):
            # The context-menu builder is implemented in
            # ``solidwriting.ui.format_context_menu``; show it here and consume
            # the event. When the group is gated off the click falls through to
            # Qt, since nothing else handles it.
            return self._on_document_context_menu(cast(QContextMenuEvent, event))
        if obj is self._viewport:
            if etype == QEvent.Type.Resize:
                if getattr(self, "_in_keyboard_inset_resize", False):
                    self.view.layer.refresh_mounts()
                    self._position_reading_mode_bar()
                    return False
                if not self._pane_animating:
                    self.view.layer.refresh_layout()
                    self.refresh_ruler()
                    self.refresh_vruler()
                    self._resync_selected_object_overlays()
                    if self.auto_fit:
                        self.apply_fit_width()
                self._position_reading_mode_bar()
                return False
            if etype == QEvent.Type.KeyPress:
                self._last_input_at = time.perf_counter()
                self._gc_deep_done = False
                self._in_key = True
                try:
                    out = self.handle_key_press(cast(QKeyEvent, event))
                finally:
                    self._in_key = False
                # E13a: reset the gen0/gen1 counters after every keystroke so
                # a gen2 collection (measured 300-670ms) can never ARM inside
                # the next one - the periodic typing/Enter hitches. Conditional
                # form - only collect when gen1 is actually armed
                # (an auto-gen1 would fire anyway); while a deferred pass
                # payment is pending the thresholds are suppressed, gen1 can
                # never reach them, and the walk is skipped entirely.
                self._gc_after_key()
                return out
            if etype == QEvent.Type.InputMethod:
                event.accept()
                self.ime.handle(cast(QInputMethodEvent, event))
                im = QGuiApplication.inputMethod()
                if im is not None:
                    im.update(Qt.InputMethodQuery.ImQueryInput)
                return True
            if etype == QEvent.Type.Wheel:
                self._last_input_at = time.perf_counter()
                self._gc_deep_done = False
                return self._handle_wheel_event(cast(QWheelEvent, event))
            if etype in (
                QEvent.Type.TouchBegin,
                QEvent.Type.TouchUpdate,
                QEvent.Type.TouchEnd,
                QEvent.Type.TouchCancel,
            ):
                self._last_input_at = time.perf_counter()
                return self._touch_controller.handle_event(event)
            if etype == QEvent.Type.FocusOut:
                self._dragging = False
                self.selection.cancel_drag()
                return False
            if etype in (
                QEvent.Type.MouseButtonPress,
                QEvent.Type.MouseMove,
                QEvent.Type.MouseButtonRelease,
                QEvent.Type.MouseButtonDblClick,
                QEvent.Type.Leave,
            ):
                self._last_input_at = time.perf_counter()
                self._gc_deep_done = False
                return self._route_mouse(event)
        if obj is self.view:
            # Qt keeps keyboard focus on the QGraphicsView itself - both right
            # after mount and after a REAL click (verified: focus stays on the
            # (the canvas container) for keys+IME, so the key/IME half must
            # route here too; otherwise focus never coincides with the
            # viewport branch above and typing/IME/clipboard keys silently do
            # nothing (real-session bug: "I can't type with my keyboard"). Mouse
            # events still arrive on the viewport child, so they stay there.
            if etype == QEvent.Type.KeyPress:
                self._last_input_at = time.perf_counter()
                self._gc_deep_done = False
                self._in_key = True
                key_ev = cast(QKeyEvent, event)
                self._key_is_auto_repeat = bool(
                    key_ev.isAutoRepeat()
                    or (
                        key_ev.key() in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete)
                        and bool(
                            key_ev.modifiers()
                            & (
                                Qt.KeyboardModifier.ControlModifier
                                | Qt.KeyboardModifier.AltModifier
                            )
                        )
                    )
                )
                try:
                    out = self.handle_key_press(key_ev)
                finally:
                    self._in_key = False
                    self._key_is_auto_repeat = False
                self._gc_after_key()  # E13a - see the viewport branch above
                return out
            if etype == QEvent.Type.InputMethod:
                event.accept()
                self.ime.handle(cast(QInputMethodEvent, event))
                im = QGuiApplication.inputMethod()
                if im is not None:
                    im.update(Qt.InputMethodQuery.ImQueryInput)
                return True
            if etype == QEvent.Type.FocusOut:
                self._dragging = False
                self.selection.cancel_drag()
                return False
            if etype == QEvent.Type.Wheel:
                self._last_input_at = time.perf_counter()
                self._gc_deep_done = False
                return self._handle_wheel_event(cast(QWheelEvent, event))
        return False

    def _gc_after_key(self) -> None:
        """E13a (conditional form): pre-pay gen1 only when it is armed.

        collect(1) runs when gen1's count has reached its threshold - the
        point where an automatic gen1 would fire inside the NEXT keystroke's
        flow anyway. Below the threshold the walk is pure cost (measured
        82-329ms at 100k blocks per key) with nothing to reclaim; while a
        deferred pass payment is pending the threshold is 2**31-1, the
        count can never reach it, and no gc runs inside typing at all.
        """
        if gc.get_count()[1] >= gc.get_threshold()[1]:
            gc.collect(1)

    def _defer_pass_gc(self, thresholds: tuple[int, int, int]) -> None:
        """Accept a finished pass's gc payment as idle debt.

        Called by the engine's ``layout_progressive`` finally instead of the
        inline ``collect(1)+collect(2)+set_threshold``. First-wins: the FIRST
        pass saves the real app thresholds; while debt is owed the thresholds
        remain suppressed (gen0 still frees churn, gen1/gen2 cannot fire), and
        later passes see the suppressed pair and skip re-saving it. The debt is
        paid by :meth:`_gc_idle_collect` after 10s without input, so neither a
        canceling keystroke nor the completion turn carries any gc.
        """
        if self._pending_pass_gc is None:
            self._pending_pass_gc = thresholds

    def _gc_idle_collect(self) -> None:
        """E13a: run the deep GC only while the user is away.

        gen2 collections cost 300-670ms and were landing INSIDE keystrokes (measured: a 377ms
        gen2 inside one Enter's flow phase, a 612ms key as a result). Per-keystroke
        ``gc.collect(1)`` keeps the gen1 counter reset so gen2 never arms during typing; this
        timer reclaims cyclic garbage once per idle episode (10s without input), never while
        the user is working.
        """
        if time.perf_counter() - self._last_input_at <= 10.0:
            return
        pending = self._pending_pass_gc
        if pending is not None:
            if not self._gc_deep_is_affordable():
                return
            # Fresh counters before the restore: nothing fires at the moment
            # the thresholds come back, and the gen2 counter starts clear so
            # the next typing stretch runs on the normal schedule.
            gc.collect(1)
            gc.collect(2)
            gc.set_threshold(*pending)
            self._pending_pass_gc = None
            self._gc_deep_done = True
            return
        if not self._gc_deep_done:
            self._gc_deep_done = True
            if self._gc_deep_is_affordable():
                gc.collect(2)

    def _gc_deep_is_affordable(self) -> bool:
        """Whether a full gen2 walk fits this document's tracked-object count."""
        doc = getattr(self.runtime, "doc", None)
        return doc is None or len(doc.blocks) <= GC_DEEP_MAX_BLOCKS

    def _route_mouse(self, event: QEvent) -> bool:
        """Route a mouse event to the selection or object controller.

        Qt modifiers are carried through so shift+click extends the selection
        instead of re-anchoring it. A press that lands on a handle or the
        rotate circle starts the controller's own drag (pointer capture)
        and is consumed; a move/up for an armed capture is routed to the
        controller instead of the selection controller.
        """
        etype = event.type()
        if etype == QEvent.Type.Leave:
            x, y = self._last_mouse
            hover_view = getattr(self, "_band_hover_view", None)
            if (
                hover_view is not None
                and hover_view.isVisible()
                and hover_view._button.underMouse()
            ):
                return False
            if self.object_frame_view.active_capture is None:
                self._dragging = False
                self.selection.cancel_drag()
            self.object_frame_view.apply_cursor(None)
            self.mouse_event("leave", x, y)
            self._container.clear_hover()
            self._hide_band_hover()
            return False
        mouse = cast(QMouseEvent, event)
        x, y = float(mouse.position().x()), float(mouse.position().y())
        self._last_mouse = (x, y)
        # Carry every modifier through the routing paths. Dropping them here
        # made shift+click re-anchor instead of extending the selection.
        mods = mouse.modifiers()
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        alt = bool(mods & Qt.KeyboardModifier.AltModifier)
        meta = bool(mods & Qt.KeyboardModifier.MetaModifier)
        capture = self.object_frame_view.active_capture
        if etype == QEvent.Type.MouseMove:
            if self._anchor_drag is not None:
                return True
            if self._math_click_active:
                if mouse.buttons() & Qt.MouseButton.LeftButton:
                    return True
                self._math_click_active = False
            if capture is not None:
                self._route_captured_move(capture, x, y, shift)
                return True
            if self._equation_click_active:
                if mouse.buttons() & Qt.MouseButton.LeftButton:
                    return True
                self._equation_click_active = False
            left_down = bool(mouse.buttons() & Qt.MouseButton.LeftButton)
            if self._dragging and not left_down:
                self._dragging = False
                self.selection.cancel_drag()
            kind: Literal["move", "hover"] = (
                "move" if (self._dragging and left_down) else "hover"
            )
            built = self.mouse_event(kind, x, y, shift=shift, ctrl=ctrl, alt=alt, meta=meta)
            if kind == "move":
                self._dragging = True
            else:
                # Hover: the frame's own cursor affordance (grab / resize arrows).
                self.object_frame_view.apply_cursor(
                    self.object_frame_view.cursor_at(x, y)
                )
                # The band affordance follows the same hover stream.
                self._update_band_hover(x, y)
            return built.prevented_default
        if etype in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            if mouse.button() != Qt.MouseButton.LeftButton:
                return False
            if (etype == QEvent.Type.MouseButtonPress and not self.readonly
                    and self.runtime.mode == "edit"):
                point = self._client_to_page(x, y)
                anchor = self._anchor_overlay
                parent = anchor.parentItem()
                host = (
                    self.object_frame_view.page_host(point.page_index)
                    if point is not None else None
                )
                if (point is not None and point.inside and anchor.block_id is not None
                        and parent is getattr(host, "page_item", None)
                        and anchor.hit_test_page(point.x, point.y)):
                    self._anchor_drag = (anchor.block_id, x, y)
                    self._viewport.setCursor(Qt.CursorShape.ClosedHandCursor)
                    return True
            if etype == QEvent.Type.MouseButtonPress:
                self._equation_click_active = False
                if self._math_edit_session is not None:
                    self._end_math_edit_mode()
            self._dragging = True
            # A click parks the link card the hover armed.
            self._container.clear_hover()
            # And the band affordance (it must not swallow the click).
            self._hide_band_hover()
            # Handles FIRST: the resize/rotate circle sits above the object, and
            handle = self.object_frame_view.handle_at(x, y)
            if handle is not None:
                self.object_frame.on_handle_down(
                    self._frame_pointer_event(x, y, shift, handle)
                )
                return True
            if self.object_frame_view.rotate_at(x, y):
                self.object_frame.on_rotate_handle_down(
                    self._frame_pointer_event(x, y, shift)
                )
                return True
            if etype == QEvent.Type.MouseButtonDblClick and not self.readonly:
                point = self._client_to_page(x, y)
                target = self._math_target_at(point) if point is not None else None
                if (
                    point is not None
                    and target is not None
                    and target.box.caret_stops
                ):
                    self._clicks.next(x, y, _now_ms())
                    local_x = point.x - target.origin_x
                    local_y = point.y - target.baseline_y
                    stop = min(
                        target.box.caret_stops,
                        key=lambda item: (
                            (item.x - local_x) ** 2 + (item.y - local_y) ** 2,
                            item.path,
                            item.offset,
                        ),
                    )
                    self._math_edit_session = _MathEditSession(
                        block_id=target.block_id,
                        inline_offset=target.inline_offset,
                        cursor=MathEditCursor(stop.path, stop.offset),
                        page_index=target.page_index,
                    )
                    self._math_click_active = True
                    self._refresh_math_caret()
                    return True
                if self.runtime.mode == "edit" and self._ribbon_ctl is not None:
                    from solidwriting.ui.equation_target import equation_edit_at

                    if point is not None:
                        edit = equation_edit_at(self.tree, self.runtime.doc, point)
                        if edit is not None:
                            self._ribbon_ctl.open_equation_editor(edit=edit)
                            self._equation_click_active = True
                            return True
            if self._math_click_active:
                return True
            built = self.mouse_event("down", x, y, shift=shift, ctrl=ctrl, alt=alt, meta=meta)
            return built.prevented_default
        if etype == QEvent.Type.MouseButtonRelease:
            self._dragging = False
            if self._anchor_drag is not None:
                block_id, start_x, start_y = self._anchor_drag
                self._anchor_drag = None
                self._viewport.unsetCursor()
                if ((x - start_x) ** 2 + (y - start_y) ** 2 >= 16.0
                        and not self.readonly and self.runtime.mode == "edit"):
                    point = self._client_to_page(x, y)
                    if point is not None and point.inside:
                        target_paragraph = self._nearest_paragraph_id_for_y(
                            point.page_index, point.y
                        )
                        if target_paragraph is not None:
                            self.reanchor_object_to_paragraph(block_id, target_paragraph)
                return True
            if self._equation_click_active or self._math_click_active:
                self._equation_click_active = False
                self._math_click_active = False
                return True
            if capture is not None:
                self._route_captured_up(capture, x, y, shift)
                return True
            built = self.mouse_event(
                "up", x, y, button=0, shift=shift, ctrl=ctrl, alt=alt, meta=meta
            )
            touch = getattr(self, "_touch_controller", None)
            if (
                touch is not None
                and touch.state.enabled
                and self._selected_object is None
                and self._ime_enabled()
            ):
                self._show_soft_keyboard()
            return built.prevented_default
        return False

    def _route_captured_move(self, target: str, x: float, y: float, shift: bool) -> None:
        """With a capture armed, ``move`` goes to the frame controller."""
        if target == "rotate":
            self.object_frame.on_rotate_move(self._frame_pointer_event(x, y, shift))
        elif target.startswith("handle:"):
            self.object_frame.on_handle_move(
                self._frame_pointer_event(x, y, shift, target[len("handle:") :])
            )

    def _route_captured_up(self, target: str, x: float, y: float, shift: bool) -> None:
        """The captured release commits (or ends) the frame's own drag."""
        if target == "rotate":
            self.object_frame.on_rotate_up(self._frame_pointer_event(x, y, shift))
        elif target.startswith("handle:"):
            self.object_frame.on_handle_up(
                self._frame_pointer_event(x, y, shift, target[len("handle:") :])
            )
        else:
            # A capture this host does not route (the crop overlay's) - drop the
            # token so the next press is a normal one again.
            self.object_frame_view.release_pointer(target, 0)

    def _ime_enabled(self) -> bool:
        return (
            not self._torn_down
            and not self.readonly
            and self.runtime.mode == "edit"
            and getattr(self, "_start_screen", None) is None
            and getattr(self, "_backstage_surface", None) is None
        )

    def _ime_cursor_rect(self) -> QRectF | None:
        sel = self.runtime.selection
        if sel is None:
            return None
        rect = self._seam_caret_rect(sel.focus)
        if rect is None:
            return None
        xy = self._page_to_viewport_xy(rect.page_index, rect.x, rect.y)
        if xy is None:
            return None
        zoom = max(0.25, float(self.view.layer.get_zoom()))
        return QRectF(xy[0], xy[1], 2.0, max(14.0, rect.height * zoom))

    def _ime_state(self) -> tuple[str, int, int] | None:
        sel = self.runtime.selection
        if sel is None:
            return None
        block = block_by_id(self.runtime.doc, sel.focus.block_id)
        if block is None or not hasattr(block, "runs"):
            return ("", 0, 0)
        text = text_of_runs(block.runs)
        max_pos = len(text)
        cursor_pos = max(0, min(max_pos, int(sel.focus.offset)))
        if sel.anchor.block_id == sel.focus.block_id:
            anchor_pos = max(0, min(max_pos, int(sel.anchor.offset)))
        else:
            anchor_pos = cursor_pos
        return (text, cursor_pos, anchor_pos)

    def _show_soft_keyboard(self) -> None:
        if not self._ime_enabled():
            return
        self.view.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, True)
        self.view.setFocus(Qt.FocusReason.MouseFocusReason)
        im = QGuiApplication.inputMethod()
        if im is not None:
            im.update(Qt.InputMethodQuery.ImQueryAll)
            im.show()

    def _touch_click_at(
        self, x: float, y: float, *, detail: int, now_ms: int | None = None
    ) -> None:
        now = now_ms if now_ms is not None else _now_ms()
        if detail >= 2:
            self._clicks.arm_double_click(x, y, now)
        else:
            self._clicks.reset()
        self.mouse_event("down", x, y, now_ms=now)
        self.mouse_event("up", x, y, now_ms=now)

    def _on_touch_object_drag_begin(self, pos: QPoint) -> bool:
        """Mobile touch priority gate: route handles, rotate, selected object body,
        and table grips BEFORE kinetic page scrolling."""
        if self.readonly or self.runtime.mode != "edit":
            return False
        x, y = float(pos.x()), float(pos.y())
        # 1. Active object resize handles (generous touch radius via handle_at + neighbors)
        handle = self.object_frame_view.handle_at(x, y)
        if handle is None:
            for dx, dy in ((-10, 0), (10, 0), (0, -10), (0, 10), (-8, -8), (8, 8)):
                handle = self.object_frame_view.handle_at(x + dx, y + dy)
                if handle is not None:
                    break
        if handle is not None:
            self.object_frame.on_handle_down(self._frame_pointer_event(x, y, False, handle))
            return True
        # 2. Rotation handle
        if self.object_frame_view.rotate_at(x, y) or any(
            self.object_frame_view.rotate_at(x + dx, y + dy)
            for dx, dy in ((-10, 0), (10, 0), (0, -10), (0, 10))
        ):
            self.object_frame.on_rotate_handle_down(self._frame_pointer_event(x, y, False))
            return True
        # 3. Selected object body drag (shape / image / chart / diagram / textbox)
        sel_id = self._selected_object
        point = self._client_to_page(x, y)
        if sel_id is not None and point is not None and point.inside:
            rect = object_rect(self.tree, sel_id)
            if (
                rect is not None
                and point.page_index == rect.page_index
                and rect.x <= point.x <= rect.x + rect.width
                and rect.y <= point.y <= rect.y + rect.height
            ):
                self._dragging = True
                self.mouse_event("down", x, y, now_ms=_now_ms())
                return True
        # 4. Table move or column/row border resize grip
        if point is not None and point.inside:
            prev_cur = getattr(self._container, "_cursor", None)
            self.mouse_event("hover", x, y, now_ms=_now_ms())
            cur = getattr(self._container, "_cursor", None)
            if cur in ("col-resize", "row-resize", "move"):
                self._dragging = True
                self.mouse_event("down", x, y, now_ms=_now_ms())
                return True
            if cur != prev_cur and prev_cur is not None:
                self._container.set_cursor(prev_cur)
        return False

    def _on_touch_object_drag_move(self, pos: QPoint) -> None:
        x, y = float(pos.x()), float(pos.y())
        capture = self.object_frame_view.active_capture
        if capture is not None:
            self._route_captured_move(capture, x, y, False)
            return
        self.mouse_event("move", x, y, now_ms=_now_ms())

    def _on_touch_object_drag_end(self, pos: QPoint) -> None:
        x, y = float(pos.x()), float(pos.y())
        capture = self.object_frame_view.active_capture
        if capture is not None:
            self._route_captured_up(capture, x, y, False)
            return
        self._dragging = False
        self.mouse_event("up", x, y, now_ms=_now_ms())

    def _on_touch_tap(self, pos: QPoint) -> None:
        x, y = float(pos.x()), float(pos.y())
        now_ms = _now_ms()
        self.mouse_event("down", x, y, now_ms=now_ms)
        self.mouse_event("up", x, y, now_ms=now_ms)
        self._sync_touch_selection_handles(self.runtime.selection)
        if self._selected_object is None:
            self._show_soft_keyboard()

    def _on_touch_double_tap(self, pos: QPoint) -> None:
        self._touch_click_at(float(pos.x()), float(pos.y()), detail=2)
        self._sync_touch_selection_handles(self.runtime.selection)
        self._show_soft_keyboard()

    def _on_touch_handle_drag(self, which: Literal["start", "end"], vp_pos: QPoint) -> None:
        sel = self.runtime.selection
        if sel is None:
            return
        x, y = float(vp_pos.x()), float(vp_pos.y())
        now_ms = _now_ms()
        if which == "end":
            self.mouse_event("down", x, y, now_ms=now_ms, shift=True)
            self.mouse_event("up", x, y, now_ms=now_ms, shift=True)
        else:
            orig_focus = sel.focus
            self.runtime.selection = DocSelection(anchor=orig_focus, focus=sel.anchor)
            self.mouse_event("down", x, y, now_ms=now_ms, shift=True)
            self.mouse_event("up", x, y, now_ms=now_ms, shift=True)
            updated = self.runtime.selection
            if updated is not None:
                self.set_selection(DocSelection(anchor=updated.focus, focus=orig_focus))
        self._sync_touch_selection_handles(self.runtime.selection)

    def _open_touch_context_menu(self, pos: QPoint) -> None:
        from solidwriting.editor.commands import table_at_selection
        from solidwriting.layout.geometry import hit_test, hit_test_cell
        from solidwriting.ui.format_context_menu import open_format_context_menu

        x, y = float(pos.x()), float(pos.y())
        sel = self.runtime.selection
        point = self._client_to_page(x, y)
        in_table = (
            point is not None
            and point.inside
            and 0 <= point.page_index < len(self.tree.pages)
            and hit_test_cell(self.tree, point.page_index, point.x, point.y) is not None
        )
        if in_table and point is not None:
            if table_at_selection(self.runtime.state()) is None:
                target_pos = hit_test(self.tree, point.page_index, point.x, point.y)
                if target_pos is not None:
                    self.set_selection(
                        DocSelection(anchor=target_pos, focus=target_pos)
                    )
                self._sync_touch_selection_handles(self.runtime.selection)
            elif sel is None or sel.is_collapsed:
                self._touch_click_at(x, y, detail=2)
                self._sync_touch_selection_handles(self.runtime.selection)
        elif sel is None or sel.is_collapsed:
            self._touch_click_at(x, y, detail=2)
            self._sync_touch_selection_handles(self.runtime.selection)
        gpos = self._viewport.mapToGlobal(pos)
        open_format_context_menu(self, gpos.x(), gpos.y(), theme=self.theme_name)

    def _sync_touch_selection_handles(self, selection: DocSelection | None) -> None:
        ctrl = getattr(self, "_touch_controller", None)
        if ctrl is None:
            return
        if selection is None or selection.is_collapsed or not ctrl.state.enabled:
            ctrl.sync_selection_handles(None, None, visible=False)
            return
        r0 = self._seam_caret_rect(selection.anchor)
        r1 = self._seam_caret_rect(selection.focus)
        if r0 is None or r1 is None:
            ctrl.sync_selection_handles(None, None, visible=False)
            return
        p0 = self._page_to_viewport_xy(r0.page_index, r0.x, r0.y + r0.height)
        p1 = self._page_to_viewport_xy(r1.page_index, r1.x, r1.y + r1.height)
        ctrl.sync_selection_handles(p0, p1, visible=(p0 is not None and p1 is not None))

    def _on_document_context_menu(self, event: QContextMenuEvent) -> bool:
        from solidwriting.ui.format_context_menu import open_format_context_menu

        handle = open_format_context_menu(
            self,
            event.globalPos().x(),
            event.globalPos().y(),
            theme=self.theme_name,
        )
        if handle is None:
            return False
        event.accept()
        return True

    # ------------------------------------------------------------------
    # the 23 runtime seams
    # ------------------------------------------------------------------

    def _note_seam(self, name: str) -> None:
        self.seam_log.append(name)

    def _build_seams(self) -> RuntimeSeams:
        """Bind all 23 ``RuntimeSeams`` fields."""
        return RuntimeSeams(
            relayout=self._seam_relayout,
            refresh_selection_visuals=self._seam_refresh_selection_visuals,
            refresh_object_frame=self.refresh_object_frame,
            refresh_multi_select_overlay=self.refresh_multi_select_overlay,
            run_search=self._seam_run_search,
            paint_search=self._seam_paint_search,
            caret_rect=self._seam_caret_rect,
            ensure_visible=self._seam_ensure_visible,
            paint_remote_carets=self._seam_paint_remote_carets,
            refresh_review_decorations=self._seam_refresh_review_decorations,
            refresh_decorations=self._seam_refresh_decorations,
            mirror_sync=self._seam_mirror_sync,
            notify_change=self._seam_notify_change,
            on_selection_change=self._seam_on_selection_change,
            notify_review_changed=self._seam_notify_review_changed,
            on_review_op_recorded=self._seam_noop("on_review_op_recorded"),
            now=self._seam_now,
            exit_crop_session=self._seam_exit_crop_session,
            hide_comment_ui=self._seam_noop("hide_comment_ui"),
            update_comment_affordance=self._seam_noop("update_comment_affordance"),
            on_mode_changed=self._seam_on_mode_changed,
            ordered_selection_range=self._seam_ordered_selection_range,
            announce=self._seam_noop("announce"),
        )

    def _seam_noop(self, name: str) -> Callable[..., None]:
        """A recorded no-op binding (noted in the seam table)."""

        def seam(*_args: Any, **_kwargs: Any) -> None:
            self._note_seam(name)

        return seam

    def _seam_relayout(self, doc: Document) -> None:
        self._note_seam("relayout")
        self._layout_doc_revision += 1
        self.view.layer.set_watermark(doc.watermark)
        self._paste_reveal = None
        self._pending_final_tree = None
        # The selection this edit produced is installed AFTER this seam runs
        # (EditorRuntime.after_mutation), so arm the optimistic caret here: the
        # following refresh resolves the new offset against the model paragraph
        # rather than the tree that still shows the pre-edit text.
        self._caret_preview_pending = True
        self._caret_snap_pending = bool(
            self._key_is_auto_repeat
            or not self.smooth_caret_enabled()
            or (
                self.runtime.last_edit_structural
                and self.runtime.last_edit_op_count >= 2
            )
        )
        if self.runtime.last_edit_split is not None:
            self._caret_split = self.runtime.last_edit_split
        elif self.runtime.last_edit_structural:
            # A paste/delete/merge also moves blocks, but it did not leave a
            # head+tail pair the old scene can anchor (and any earlier split is
            # now part of a shape the old tree not describes).
            self._caret_split = None
        diag.mark(
            "relayout",
            blocks=len(doc.blocks),
            structural=self.runtime.last_edit_structural,
            async_reflow=self._async_reflow,
            layout_complete=self._layout_complete,
            tree_partial=self._tree_partial,
        )
        # remember which blocks this edit replaced. The engine gets
        # them as an adoption hint when the next pass starts, so it can
        # re-measure just those blocks instead of sweeping every block for its
        # key/identity. The early return below (live reflow) keeps accumulating
        # for the coalesced restart; a structural/no-hint batch clears the set
        # (its index math is not trustworthy - the engine then falls back
        # to the full scan).
        dirty_ids = self.runtime.last_edit_dirty_ids
        dirty_indices = self.runtime.last_edit_dirty_indices
        if dirty_ids:
            self._pending_dirty_ids.update(dirty_ids)
        if dirty_indices:
            self._pending_dirty_indices.update(dirty_indices)
        if not dirty_ids and not dirty_indices:
            self._pending_dirty_ids.clear()
            self._pending_dirty_indices.clear()
        if self.runtime.last_edit_structural:
            # A structural op since the last pass makes even a later text-op
            # hint unsafe (the prior layout's index mapping predates it): the
            # next pass runs the full verify sweep, then hints resume.
            self._dirty_hints_structural = True
        # A paste is one bulk batch, not a typing burst. Coalescing it behind
        # the old pass leaves the old page total on screen for as long as that
        # pass runs (the 259k report: 129,570 pages until a key was pressed,
        # then 194,663). Restart on the current document now.
        bulk_edit = (
            getattr(self.runtime, "last_edit_op_count", 0)
            >= PROGRESSIVE_BULK_RESTART_OPS
        )
        if bulk_edit:
            diag.mark(
                "bulk_restart",
                ops=getattr(self.runtime, "last_edit_op_count", 0),
                blocks=len(doc.blocks),
            )
            # Consume the batch marker: a later relayout that did not come
            # from run_ops (a transient drag frame) must not keep treating the
            # same paste as a fresh bulk edit and cancel every pass.
            self.runtime.last_edit_op_count = 0
        # COALESCED REFLOW: a background reflow is already in
        # flight. Cancelling it and starting a fresh pass on EVERY keystroke
        # paid the engine's gc finally + a new prologue inside each key
        # (measured at 100k blocks: 3344ms cancel, of which 3128ms was the
        # full-document collect(2), plus 621-1186ms for the restart's first
        # slice). The edit has already landed in runtime.doc; the in-flight
        # pass notices it went stale when its final tree arrives
        # (_progressive_step) and restarts ONCE per completion - a typing
        # burst costs only the edit itself, and the tree catches up when the
        # burst ends. Flags/store are already in the async shape here (the
        # first async key set them), so nothing else needs re-arming.
        if (
            not bulk_edit
            and self._async_reflow
            and (self._layout_pass is not None or self._pass_start_pending)
        ):
            # On-demand fills for a still-open warm store end like everywhere
            # else (no-op when the first async key already closed it).
            self._close_page_store()
            # The typed character will not reach the screen until the
            # debounced pass publishes, but the MODEL already moved the
            # caret. A same-length text edit still resolves against the old
            # tree here (cheap with the page hint); a structural edit's new
            # block id is absent from it, so _preview_caret owns that case and
            # this sync would only paint the pre-split block.
            if not self._dirty_hints_structural:
                self._sync_caret_to_tree()
            if self._pass_start_pending:
                # The live pass went stale (or was replaced) while this burst
                # runs: push the debounced start back with every key so the
                # burst is laid out ONCE, on its final document.
                self._progressive_start_timer.start(PROGRESSIVE_QUIET_MS)
            return
        # An edit supersedes a pending progressive completion: the full tree now
        # exists, so the deferred timer degrades to a readiness-only no-op.
        # The suspended pass must go first - the engine forbids two concurrent
        # layout passes, and this edit is going to start a new one.
        # ``_install_chain_pending`` rides along in the routing. During
        # the install gap (after the tree swap, before the finisher flips
        # ``_layout_complete``) both normal flags are False while the FULL tree
        # is already on screen: a keystroke there would compute cold_pass=True
        # and re-install the 400-block prefix ("Page 11 of 11" + a poisoned
        # store write). The marker routes such a keystroke to the async branch.
        cold_pass = (
            not self._layout_complete
            and not self._cache_tree_installed
            and not self._async_reflow
            and not self._install_chain_pending
        )
        # A cold pass can already have published pages the reader is editing.
        # Replacing those pages with the initial block prefix pulls a distant
        # viewport backwards. Keep the published tree while reflow catches up.
        preserve_cold_view = (
            cold_pass and len(self.tree.pages) > 1
            and self.view.verticalScrollBar().value() > 0
            and self.runtime.selection is not None
            and all(
                block.id != self.runtime.selection.focus.block_id
                for block in doc.blocks[:PROGRESSIVE_LAYOUT_BLOCKS]
            )
        )
        self._cancel_progressive_pass()
        # The tree on screen is about to stop being the stored document's, so
        # on-demand page fills end here (no-op on a cold mount - no store).
        self._close_page_store()
        if cold_pass and not preserve_cold_view and len(doc.blocks) > PROGRESSIVE_LAYOUT_BLOCKS:
            # FIRST-EVER-OPEN EDIT (measured: a keystroke froze the window for
            # 35.55s on the 18615-block schema document, because the old path
            # ran the FULL sync layout right inside the keystroke). Lay the
            # edited prefix out synchronously - the interrupted pass's
            # in-memory line caches keep that cost near the prefix - and let
            # the sliced pass restart AFTER THE TYPING GOES QUIET (one restart
            # per burst instead of one per key: measured on the 707-page
            # document, a per-key restart reset the frontier and the page
            # counter from zero on every keystroke). NOT _defer_cache_persist:
            # the tree is a prefix again, and the restarted pass's completion
            # hook writes the real pair.
            self._cache_tree_installed = False
            self._engine_cache_from_disk = False
            # The prefix swap shrinks the scene (measured: the materialized
            # frontier fell to the prefix on the first keystroke past the
            # mount), and the clamp that follows must stay INTERNAL - without
            # this frame it reached _on_scroll_intent as fake user input,
            # overwrote the reader's far-jump target with the collapsed value,
            # and the view could never ride back to where they were.
            bar = self.view.verticalScrollBar()
            value_before = bar.value()
            bar.blockSignals(True)
            try:
                with diag.timed(
                    "prefix_sync_layout",
                    slow_ms=50,
                    blocks=PROGRESSIVE_LAYOUT_BLOCKS,
                ):
                    self.tree = self.engine.layout(
                        replace(
                            doc,
                            blocks=tuple(doc.blocks[:PROGRESSIVE_LAYOUT_BLOCKS]),
                        )
                    )
                # the prefix pass is a truncated document; drop its
                # flow artifacts so the restarted full pass interleaves
                # measure/flow again instead of adopting a partial prior pass.
                self.engine.drop_flow_cache()
                self.view.layer.set_tree(self.tree)
            finally:
                bar.blockSignals(False)
            # the scene is the 400-block prefix again; the footer must
            # use the progress form until the full tree lands, or it would
            # report a page count the document does not have.
            self._tree_partial = True
            if bar.value() != value_before:
                self._on_scroll(bar.value())
            self._hold_scroll_at_frontier()
            self._cold_restart_timer.start(PROGRESSIVE_COLD_RESTART_MS)
            return
        # the async branch also catches (a) a keystroke in the install
        # gap (marker True) and (b) a keystroke during a warm cache-hit mount
        # (``_cache_tree_installed`` True): both have a usable tree on screen,
        # so re-flowing in the background beats both the cold prefix swap and
        # the full sync freeze the old else-path produced.
        if (
            self._layout_complete
            or self._async_reflow
            or self._install_chain_pending
            or self._cache_tree_installed
            or preserve_cold_view
        ) and (len(doc.blocks) > PROGRESSIVE_LAYOUT_BLOCKS):
            # POST-COMPLETION EDIT on a large document (the WRITE freeze):
            # measured 4.02s / 6.98s per keystroke and 2.50s for a header/footer
            # change on the 300k-block doc, because the old path below ran the
            # FULL sync layout right inside the keystroke. Re-flow in the
            # BACKGROUND instead: keep the OLD tree on screen (no view collapse,
            # no freeze), start a sliced pass on the edited doc, and let it
            # install the completed tree - which is byte-identical to what the
            # sync path produced (same engine code path, zero pagination drift).
            # The step suppresses partial publishes while _async_reflow is set
            # so the scene never swaps to a short prefix.
            self._async_reflow = True
            self._cache_tree_installed = False
            self._engine_cache_from_disk = False
            self._layout_source = "reflow"
            self._layout_abandon_reason = None
            # Warm the line caches so the background re-flow only re-measures
            # the edited block (flow is still O(N) but stays in the background).
            self._install_engine_cache()
            # Do NOT keep _layout_complete True here: the EDITED document has
            # no completed tree yet, so the flag honestly reads incomplete while
            # the background pass runs (the OLD tree is simply still on screen).
            # _finish_progressive_layout checks the flag, so it must be False
            # for the pass to start. Readiness was already emitted for the
            # original doc and is guarded, so it is not re-fired.
            self._layout_complete = False
            self._finish_progressive_layout()
            self._emit_layout_status()
            return
        self._layout_complete = True
        self._progressive_failures = 0
        self._progressive_failed = False
        self._layout_abandon_reason = None
        self._layout_source = "reflow"
        self._tree_partial = False
        self._pass_structural = False
        self._progressive_final = False
        self._progressive_watchdog_timer.stop()
        # Sync path (small doc, or a doc that shrank below the threshold mid-
        # reflow): no background pass is involved, so clear any async-reflow
        # latch so a later pass is not mistakenly treated as a background one.
        self._async_reflow = False
        # A shrank-below-threshold doc can land here with the install-gap
        # marker still set: the chain is over (this path completed the tree
        # synchronously), so close it or every later keystroke would route
        # async on a small document.
        self._install_chain_pending = False
        # The tree on screen is now THIS pass's output: the store's pages and
        # the on-disk engine payload describe the PREVIOUS document, and their
        # skip-guards would refuse to write the edited state - clear them
        # before anything below consults them.
        self._cache_tree_installed = False
        self._engine_cache_from_disk = False
        # Adopt the persisted line caches first (they were read while the
        # window opened); the relayout below then re-flows one document
        # against warm caches instead of re-measuring every paragraph.
        self._install_engine_cache()
        self.tree = self.engine.layout(doc)
        self.view.layer.set_tree(self.tree)
        self._refresh_math_caret()
        # Nothing on this path reaches _finish_progressive_refreshes (the pass
        # above was synchronous), so this debounced re-persist is what makes
        # the EDITED document warm for its next open.
        self._defer_cache_persist()
        self._emit_layout_status()

    def _cancel_progressive_pass(self) -> None:
        """Close a suspended progressive layout pass, if one is in flight.

        The engine's ``layout_progressive`` holds process-global font state and
        the cache ``_touched`` sets while it is suspended, so a generator that
        is abandoned (an edit arrived, or the window is closing) has to be
        ``close()``d rather than dropped - otherwise the next ``layout()`` call
        raises "a layout pass is already in flight".
        """
        had_pass = self._layout_pass is not None
        # Invalidate any callback already queued in the event loop BEFORE the
        # generator is closed: a stale tick must never step a new pass.
        self._progressive_generation += 1
        self._progressive_timer.stop()
        self._progressive_start_timer.stop()
        self._progressive_retry_timer.stop()
        self._progressive_watchdog_timer.stop()
        pass_ = self._layout_pass
        self._layout_pass = None
        if pass_ is not None:
            try:
                pass_.close()
            except BaseException as exc:
                # The pass must still be marked closed: leaving the reference
                # alive after a failed close is exactly the silent stuck state
                # this recovery path exists to prevent.
                diag.exception("pass_close", exc)
        if had_pass or self._pass_start_pending:
            diag.mark(
                "pass_cancel",
                had_pass=had_pass,
                pending=self._pass_start_pending,
                layout_complete=self._layout_complete,
                tree_partial=self._tree_partial,
            )
        # a pass scheduled for the next turn is cancelled the same
        # way - the pending callback guards on this flag and no-ops.
        self._pass_start_pending = False
        self._progressive_chain_start = 0.0

    def _fire_ready(self) -> None:
        """The readiness triple, emitted exactly once."""
        if self._ready_fired:
            return
        self._ready_fired = True
        # Startup caret (user complaint: no caret in the writing area on
        # launch). Deferred one tick so show_window's geometry and the first
        # paint are in before ensure_visible runs; the callback re-checks
        # selection, so a click that wins the race is left alone.
        QTimer.singleShot(0, self._seed_initial_caret)
        if self._on_load_progress is not None:
            self._on_load_progress(
                LoadProgress(phase="ready", percent=1, loaded=0, total=0)
            )
        ribbon = self._ribbon_ctx  # narrowed: both callers run after the context is built
        if self._on_ready is not None and ribbon is not None:
            self._on_ready(ribbon)
        self.emit_event("ready", None)

    def _seed_initial_caret(self) -> None:
        """Put the startup caret on the first paragraph (deferred from ready).

        A fresh window opens selection-less; without this the writing area has no caret until
        the first click. Runs one event-loop tick after ready, when the window is shown - and
        no-ops if the user got there first or the shell is already gone.
        """
        if self._torn_down or self.runtime.selection is not None:
            return
        first = first_navigable_paragraph(self.runtime.doc)
        if first is not None:
            view = self.view
            viewport = view.viewport()
            view_h = abs(
                view.mapToScene(viewport.rect().bottomLeft()).y()
                - view.mapToScene(viewport.rect().topLeft()).y()
            )
            reveal = view.verticalScrollBar().value() <= view_h
            self._jump_to_block(first.id, reveal=reveal, known=first)
            self.view.setFocus()

    def _page_cache_environment(self) -> str:
        """Describe everything OUTSIDE the document that can move a line break.

        A persisted page store may only be reused while the metrics that produced its geometry
        are still the ones installed: the font-backed context and the deterministic shim break
        paragraphs differently, and so do Qt builds, device pixel ratios, font definitions and
        font bytes. An unresolvable custom source gets a per-editor salt, so its persisted
        entries cannot be reused by a later mount.
        """
        context = current_measure_context()
        context_type = f"{type(context).__module__}.{type(context).__qualname__}"
        faces = _MEASURE_FACES_SAMPLE.get(context_type)
        if faces is None:
            faces = str(getattr(context, "font", "") or "")
            _MEASURE_FACES_SAMPLE[context_type] = faces

        from solidwriting.formats.pdf import font_resolver
        from solidwriting.layout.custom_registry import normalize_family

        registry = active_font_registry()
        cacheable = True
        try:
            fonts_directory = font_resolver.fonts_dir()
            resolver_face_digests = dict(font_resolver.loaded_face_digests(registry))
            bundled_manifest = _bundled_font_manifest(fonts_directory)
            if not bundled_manifest:
                cacheable = False
            bundled_faces = tuple(
                (
                    name,
                    disk_digest,
                    resolver_face_digests.get(name, disk_digest),
                )
                for name, disk_digest in bundled_manifest
            )
        except (OSError, ValueError):
            fonts_directory = Path()
            resolver_face_digests = {}
            bundled_faces = ()
            cacheable = False

        custom_definitions: list[dict[str, Any]] = []
        custom_face_bytes: list[tuple[str, str | None]] = []
        for definition in sorted(
            registry.all(),
            key=lambda item: (normalize_family(item.family), item.family),
        ):
            face_sources: list[tuple[str, str, str | None]] = []
            faces_by_style: tuple[tuple[FontStyleName, str | None], ...] = (
                ("Regular", definition.faces.regular),
                ("Bold", definition.faces.bold),
                ("Italic", definition.faces.italic),
                ("BoldItalic", definition.faces.bold_italic),
            )
            for style, source in faces_by_style:
                source_digest: str | None = None
                if source:
                    source_digest = _font_source_fingerprint(source, fonts_directory)
                    face_sources.append((style, source, source_digest))
                    if source_digest is None:
                        cacheable = False
                face_name = f"{normalize_family(definition.family)}-{style}.ttf"
                loaded_digest = resolver_face_digests.get(face_name)
                if loaded_digest is not None or source_digest is not None:
                    custom_face_bytes.append((
                        face_name,
                        loaded_digest if loaded_digest is not None else source_digest,
                    ))
            custom_definitions.append({
                "family": definition.family,
                "normalized_family": normalize_family(definition.family),
                "faces": {
                    "regular": definition.faces.regular,
                    "bold": definition.faces.bold,
                    "italic": definition.faces.italic,
                    "bold_italic": definition.faces.bold_italic,
                },
                "face_sources": face_sources,
                "sizing": (definition.sizing.ascent, definition.sizing.descent),
                "label": definition.label,
            })
        layout_options = {
            "version": 1,
            "cjk_fallback": getattr(self.engine, "_cjk_fallback", None),
            "cjk_locale": getattr(self.engine, "_cjk_locale", None),
            "arabic_fallback": getattr(self.engine, "_arabic_fallback", None),
            "hangul_fallback": getattr(self.engine, "_hangul_fallback", None),
            "hebrew_fallback": getattr(self.engine, "_hebrew_fallback", None),
        }
        identity = {
            "context_font": faces,
            "bundled_faces": bundled_faces,
            "custom_definitions": custom_definitions,
            "custom_face_bytes": tuple(custom_face_bytes),
            "layout_options": layout_options,
        }
        encoded_identity = json.dumps(
            identity, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ).encode("utf-8")
        faces_fingerprint = hashlib.sha256(encoded_identity).hexdigest()
        self._cache_environment_reusable = cacheable
        if not cacheable:
            faces_fingerprint += f":no-reuse={self._cache_environment_nonce}"
        return measure_environment(
            context_type,
            qt_version=qVersion(),
            device_pixel_ratio=float(self.view.devicePixelRatioF()),
            faces=f"font-state-v2:{faces_fingerprint}",
        )

    def _tree_from_page_cache(
        self, doc: Document
    ) -> tuple[LayoutTree, PageStore] | None:
        """Rebuild a WINDOWED tree from a persisted page store, or None (MISS).

        Only the first :data:`PAGE_CACHE_MOUNT_WINDOW` pages are read up front; every later
        page is a placeholder carrying the store's exact geometry, materialized on demand
        while scrolling (see :meth:`_materialize_page`). Measured on the 707-page schema
        document: reading 707 pages cost 2762ms of the 4305ms hit remount, while 20 pages cost
        82ms - the rest arrives at ~1ms per page, on the pages the reader actually reaches.
        """
        store = open_page_cache(doc, environment=self._cache_env)
        if store is None:
            return None
        try:
            window = min(PAGE_CACHE_MOUNT_WINDOW, store.count)
            head = store.read_range(0, window)
            sentinel = store.page(store.count - 1) if store.count > 0 else None
        except Exception:
            store.close()
            return None
        resolved = [page for page in head if page is not None]
        if sentinel is None or len(resolved) != len(head):
            store.close()
            return None
        pages: list[Page] = resolved
        for index in range(window, store.count):
            # The index carries section-specific geometry and displayed page
            # numbers. Reading it avoids opening every page record just to
            # build correct placeholders for the tail.
            placeholder = store.placeholder_page(index)
            if placeholder is None:
                store.close()
                return None
            pages.append(placeholder)
        return (
            LayoutTree(
                pages=tuple(pages),
                page_width_px=doc.section.page_width_px,
                page_height_px=doc.section.page_height_px,
                margin_px=doc.section.margin_px,
            ),
            store,
        )

    def _materialize_page(self, index: int) -> Page | None:
        """Fill a windowed-mount placeholder on demand (scroll time).

        Reads page ``index`` from the still-open store and adopts it into the
        tree the paint layer is painting from, so every later comparison and
        paint sees the real blocks. No-op (None) once the page is filled, on a
        cold mount (no store), or past the tree end. Interior corruption
        degrades to that ONE page staying blank: the store is closed so no
        further page serves a partial truth, and the next full tree replaces
        everything.
        """
        store = self._page_store
        if store is None or index < 0 or index >= len(self.tree.pages):
            return None
        if index in self._page_filled:
            return self.tree.pages[index]
        page = store.page(index)
        if page is None:
            self._close_page_store()
            return None
        self._page_filled.add(index)
        pages = list(self.tree.pages)
        pages[index] = page
        self.tree = replace(self.tree, pages=tuple(pages))
        return page

    def _close_page_store(self) -> None:
        """Release the windowed mount's store (edit / replace / install / teardown).

        The tree on screen is about to stop describing the stored document,
        so on-demand fills must end: pages never materialized stay as
        placeholders until the next full tree arrives.
        """
        if self._page_store is not None:
            self._page_store.close()
            self._page_store = None
        self._page_filled.clear()
        self.view.layer.clear_fills()

    def _start_engine_cache_read(self) -> None:
        """Kick off the background read of the CURRENT document's engine caches.

        Runs on the first event-loop turn after a mount or a document replace
        rather than inside them: unpickling ~9.5MB holds the GIL for ~2.7s,
        which measured as +2.1s of mount (5.8s against 3.6s) when it ran
        inline. Deferring moves that hold into an idle turn - the reader sees
        the document first, and the first keystroke joins whatever is left of
        the read instead of paying a cold measure pass. The document is taken
        from the runtime here (not captured earlier) so a replace that already
        swapped it hands the incoming document over.
        """
        if self._torn_down:
            return
        if self._engine_cache_load is not None and self._engine_cache_load.is_alive():
            return  # a previous read is still in flight; its payload stands
        if self._validated_cache_environment() is None:
            return
        with self._engine_cache_lock:
            self._engine_cache_load = threading.Thread(
                target=self._load_engine_cache,
                args=(self.runtime.doc, self._engine_cache_generation),
                daemon=True,
                name="engine-cache-read",
            )
        self._engine_cache_load.start()

    def _load_engine_cache(self, doc: Document, generation: int) -> None:
        """Read the persisted engine caches for ``doc`` (worker thread).

        Nothing here touches the engine or Qt - only a plain attribute - so
        the read can safely overlap UI work; the current-thread check drops a
        payload when a newer read (a document replace) superseded this one.
        """
        if self._torn_down or self._engine_cache_load is not threading.current_thread():
            return
        tiers = read_engine_cache(doc, environment=self._cache_env)
        with self._engine_cache_lock:
            if (
                self._torn_down
                or self._engine_cache_load is not threading.current_thread()
                or self._engine_cache_generation != generation
            ):
                return
            self._engine_cache_tiers = (generation, doc, tiers) if tiers is not None else None

    def _install_engine_cache(self) -> None:
        """Adopt the persisted engine caches before the first relayout.

        A relayout on a cold engine re-measures every paragraph (measured on a
        707-page schema document: 33.5s cold against 1.6s with the caches in
        place, both byte-identical). The worker is joined here rather than at
        mount so opening stays exactly as fast as it is today - typically it
        has finished long before the first keystroke, and the worst case is the
        2.7s read instead of a full measure pass. Consuming the payload leaves
        ``None`` behind, so every later keystroke skips straight past.
        """
        worker = self._engine_cache_load
        if worker is not None:
            # Join BEFORE clearing the slot: the worker re-checks the slot
            # after its read to drop a superseded payload, so clearing first
            # would make it discard exactly the result this call is waiting
            # for (a fast typist would then pay a cold measure pass again).
            worker.join()
            if self._engine_cache_load is worker:
                self._engine_cache_load = None
        with self._engine_cache_lock:
            payload = self._engine_cache_tiers
            self._engine_cache_tiers = None
            generation = self._engine_cache_generation
        if payload is None or payload[0] != generation:
            return
        if self._validated_cache_environment() is None:
            return
        _, original_doc, tiers = payload
        self._engine_cache_from_disk = self.runtime.doc is original_doc
        install_engine_cache(self.engine, tiers)

    def _validated_cache_environment(self) -> str | None:
        """Return the mount environment only while this shell still matches it.

        Called on the UI thread immediately before spawning either cache
        writer. A live registry mutation can re-layout the document after
        mount; in that case this shell conservatively leaves persistence to
        the next mount instead of labeling the new tree with the old key.
        """
        registry = active_font_registry()
        if not self._cache_environment_reusable:
            return None
        if (
            registry is not self._cache_registry
            or registry.font_state != self._cache_registry_state
        ):
            return None
        if self._page_cache_environment() != self._cache_env:
            return None
        return self._cache_env

    def _persist_engine_cache(self, *, environment: str | None = None) -> None:
        """Persist the now-warm engine caches off the UI thread (best effort).

        ~9.5MB / ~1.9s of serialising must not land in an event-loop turn, and
        a payload that is already on disk (loaded on this mount) needs no
        rewrite - the fingerprint guarantees it matches this exact document.
        """
        if self._torn_down or self._engine_cache_from_disk:
            return
        if environment is None:
            environment = self._validated_cache_environment()
        if environment is None:
            return
        if len(self.runtime.doc.blocks) > CACHE_PERSIST_MAX_BLOCKS:
            return
        if len(self.tree.pages) > PAGE_STORE_MAX_PAGES:
            # A document whose pages overflow the page-store bound must not
            # leave a large engine-cache snapshot behind on the LRU either.
            return
        # Snapshot the tiers HERE, on the UI thread: the dump runs for ~1.9s
        # and a keystroke's prune mutates the live dicts mid-dump, which would
        # abort the write and leave this session without an engine cache at
        # all. The copies are membership snapshots - entries themselves are
        # immutable (the engine replaces or deletes them, never edits them).
        snapshot = SimpleNamespace(
            **{name: dict(getattr(self.engine, name)) for name in ENGINE_CACHE_TIERS}
        )
        threading.Thread(
            target=write_engine_cache,
            kwargs={
                "doc": self.runtime.doc,
                "environment": environment,
                "engine": snapshot,
            },
            daemon=True,
            name="engine-cache-write",
        ).start()

    def _defer_cache_persist(self) -> None:
        """Arm the post-edit cache re-persist (trailing debounce).

        ``QTimer.start`` restarts an already-armed timer, so a typing burst
        pays ONE pair of daemon writes after the last key instead of one pair
        per key (~478ms page store + ~1.9s engine caches at 707 pages, both
        off the UI thread either way).
        """
        if self._persist_timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._run_cache_persist)
            self._persist_timer = timer
        self._persist_timer.start(CACHE_PERSIST_DEBOUNCE_MS)

    def _run_cache_persist(self) -> None:
        """Write both caches for the document as it is NOW (timer or flush)."""
        if self._torn_down:
            return
        if self.engine.load_progress is not None:
            # A progressive pass is suspended (a document replace landed inside
            # another burst's debounce window): ``self.tree`` holds only that
            # document's PREFIX, and pairing those partial pages with the full
            # model's fingerprint would leave a store the completeness check
            # must reject on the next open. The pass's own completion hook
            # writes the real pair, so skipping here loses nothing.
            return
        environment = self._validated_cache_environment()
        if environment is None:
            return
        self._persist_page_cache(environment=environment)
        self._persist_engine_cache(environment=environment)

    def _flush_cache_persist_if_pending(self) -> None:
        """Start a pending debounced write immediately (destroy's last chance).

        The timer dies with the window and nothing else would ever write the
        edited state, so a close inside the debounce window must start the
        writes NOW. They run on daemon threads that captured their own
        references to doc/pages/engine, so teardown cannot disturb them and
        this never waits - ``destroy`` stays non-blocking.
        """
        timer = self._persist_timer
        if timer is None or not timer.isActive():
            return
        timer.stop()
        self._run_cache_persist()

    def _persist_page_cache(self, *, environment: str | None = None) -> None:
        """Store the finished pages off the UI thread (best effort).

        Writing is pure pickling of immutable page records - no Qt, no engine -
        but it costs ~478ms for 707 pages, which must not land in an event-loop
        turn. A daemon thread keeps the editor responsive while the store is
        written, and a store that cannot be written is simply one that misses
        next time.
        """
        pages = self.tree.pages
        if self._torn_down or not pages:
            return
        if len(pages) > PAGE_STORE_MAX_PAGES:
            return
        if environment is None:
            environment = self._validated_cache_environment()
        if environment is None:
            return
        if len(self.runtime.doc.blocks) > CACHE_PERSIST_MAX_BLOCKS:
            # A whole-model pickle at this size holds the GIL for seconds to
            # minutes and stalls typing; the store is optional, so skip it.
            return
        if self._cache_tree_installed:
            # The store already holds exactly these pages - rewriting it would
            # pay for bytes that are already on disk.
            return
        threading.Thread(
            target=write_page_cache,
            kwargs={
                "doc": self.runtime.doc,
                "environment": environment,
                "pages": pages,
            },
            daemon=True,
            name="page-store-write",
        ).start()

    def _progressive_rearm_delay(self) -> float:
        """Seconds to wait before the next tick: yield while the user is active.

        0.0 when the last keystroke/mouse event is older than
        ``PROGRESSIVE_YIELD_INPUT_MS`` (full speed); the short delay while it
        is recent gives the event loop to input handling and paint during an
        interaction burst.
        """
        if time.perf_counter() - self._last_input_at < PROGRESSIVE_YIELD_INPUT_MS:
            return PROGRESSIVE_YIELD_DELAY_MS
        if self._smooth_scroll_timer.isActive() or getattr(self, "_scrollbar_dragging", False):
            return PROGRESSIVE_YIELD_DELAY_MS
        touch = getattr(self, "_touch_controller", None)
        if touch is not None and (touch.scroller.is_coasting or touch._moved):
            return PROGRESSIVE_YIELD_DELAY_MS
        return 0.0

    def _rearm_progressive_step(self) -> None:
        """Schedule the next slice, yielding after a bounded continuous chain.

        ``singleShot(0)`` re-arms run BEFORE the next paint, so a
        64k-page in-place pass executed 165 slices in one ``processEvents``
        call (2.2s) and any keystroke typed during that window waited for the
        whole chain. The first slices still run at full speed; once this chain
        has owned the loop for ``PROGRESSIVE_CHAIN_BUDGET_SECONDS`` the re-arm
        uses a small non-zero delay, which lets the event loop deliver input
        and paint before the pass resumes.
        """
        delay = self._progressive_rearm_delay()
        now = time.perf_counter()
        if self._progressive_chain_start <= 0.0:
            self._progressive_chain_start = now
        elif now - self._progressive_chain_start >= PROGRESSIVE_CHAIN_BUDGET_SECONDS:
            delay = max(delay, PROGRESSIVE_CHAIN_YIELD_SECONDS)
            self._progressive_chain_start = now
        if self._torn_down:
            return
        diag.rearm(delay, pass_pending=self._pass_start_pending)
        # One cancellable timer: re-arming replaces the pending shot instead of
        # leaving an orphan singleShot behind (the old chain could keep two
        # callbacks alive after a cancel/restart).
        self._progressive_timer.stop()
        self._progressive_timer.start(max(0, int(delay * 1000)))

    def _on_progressive_timeout(self) -> None:
        """QTimer entry point, guarded against a stale queued timeout.

        A timeout event already queued when the timer is stopped and re-armed
        must not step the NEW pass in addition to its own first tick. A
        single-shot timer is inactive before its timeout is delivered, so an
        active timer at entry can only mean this is an older queued event.
        """
        if self._progressive_timer.isActive():
            diag.mark("stale_timer")
            return
        # Call without the optional generation argument: probes and existing
        # integrations monkeypatch ``_progressive_step(self)``, and the
        # isActive guard above already rejects a queued older timeout.
        self._progressive_step()

    def _check_progressive_liveness(self) -> None:
        """Re-arm a live pass whose tick chain stopped without an error."""
        if self._torn_down or self._layout_complete or self._layout_pass is None:
            self._progressive_watchdog_timer.stop()
            return
        if self._progressive_tick_active or self._progressive_timer.isActive():
            return
        silent = time.perf_counter() - self._progressive_last_tick_at
        if silent < PROGRESSIVE_WATCHDOG_STALL_SECONDS:
            return
        diag.mark(
            "watchdog_rearm",
            silent_s=round(silent, 3),
            failures=self._progressive_failures,
        )
        self._progressive_chain_start = 0.0
        self._rearm_progressive_step()

    def _retry_progressive_pass(self) -> None:
        """Start a fresh pass after a failed tick, unless the editor moved on."""
        if self._torn_down or self._layout_complete:
            return
        if self._layout_pass is not None:
            return
        if self._progressive_failures > PROGRESSIVE_MAX_RECOVERY_ATTEMPTS:
            return
        self._finish_progressive_layout()

    def _handle_progressive_failure(self, exc: BaseException) -> None:
        """Log a failed tick, close its generator, and schedule a retry.

        The previous handler wrote the exception down and re-raised it, which left the Qt slot
        with no successor tick: the pass stayed suspended, the footer stayed
        on "measuring", and only a later edit (cancel + restart) recovered it.
        The current handler keeps the error visible in the log but puts a bounded recovery chain
        back on the event loop.
        """
        self._progressive_failures += 1
        diag.mark(
            "pass_failure",
            failures=self._progressive_failures,
            error=type(exc).__name__,
        )
        try:
            self._cancel_progressive_pass()
        except BaseException as close_exc:
            diag.exception("pass_close", close_exc)
        if self._torn_down or self._layout_complete:
            return
        if self._progressive_failures <= PROGRESSIVE_MAX_RECOVERY_ATTEMPTS:
            delay = PROGRESSIVE_RECOVERY_BACKOFF_MS * (
                2 ** (self._progressive_failures - 1)
            )
            diag.mark(
                "pass_recover",
                failures=self._progressive_failures,
                delay_ms=delay,
            )
            self._progressive_retry_timer.start(delay)
            return
        diag.mark(
            "pass_abandon",
            failures=self._progressive_failures,
        )
        # A visibly paused layout is honest; the old silent chain looked like
        # an infinite measurement. A later edit clears the flag and retries.
        self._progressive_failed = True
        self._layout_abandon_reason = "memory" if isinstance(exc, MemoryError) else "error"
        self.refresh_status(cold_open=True)
        self._emit_layout_status()

    def _cold_restart_pass(self) -> None:
        """Quiet-window callback: start the pass a cold-pass edit suspended.

        Skips when a pass is already running (``replace_document``'s
        first-paint kick may have started one meanwhile - two step chains
        would race the same generator) or when the window is gone/complete.
        """
        if self._torn_down or self._layout_complete or self._layout_pass is not None:
            return
        self._finish_progressive_layout()

    #: How many blocks after the edit a structural batch may touch before the
    #: shifted section proof gives up and lets the pass scan (see below).
    _SECTION_HINT_TAIL_MAX: Final[int] = 4096

    @staticmethod
    def _identity_prefix(old: Sequence[Block], new: Sequence[Block]) -> int:
        """How many leading blocks are the SAME objects in both tuples.

        A same-length edit may preserve an unchanged suffix at the same
        indices. Individual identity matches are therefore not monotone, so
        every block before the first mismatch must be checked.
        """
        for index, (before, after) in enumerate(zip(old, new, strict=False)):
            if before is not after:
                return index
        return min(len(old), len(new))

    def _shifted_sections(
        self,
        blocks: Sequence[Block],
        live: Sequence[Block],
        resolved: tuple[ResolvedSection, ...],
    ) -> tuple[ResolvedSection, ...] | None:
        """The cached section list re-anchored after a structural edit.

        A split, merge or paste shifts every block index after the edit, so
        the cached start/end positions not describe the live document.
        The list itself survives when every cached break sits exactly where
        the shift puts it and the edited tail introduces no new one: blocks
        before the identity prefix are the same objects, so their breaks are
        untouched, and the tail is verified directly.

        The tail is bounded: a batch that rewrote the rest of the document
        falls back to the pass's own scan instead of paying a second walk.
        """
        k = self._identity_prefix(blocks, live)
        if len(live) - k > self._SECTION_HINT_TAIL_MAX:
            return None
        delta = len(live) - len(blocks)
        expected: dict[int, object] = {}
        for sec in resolved[:-1]:
            if not 0 <= sec.end_block < len(blocks):
                return None
            old_block = blocks[sec.end_block]
            if not isinstance(old_block, Paragraph):
                return None
            pos = sec.end_block + (delta if sec.end_block >= k else 0)
            if pos < 0 or pos >= len(live):
                return None
            block = live[pos]
            if not isinstance(block, Paragraph):
                return None
            if block.style.section_break != old_block.style.section_break:
                return None
            expected[pos] = block.style.section_break
        for pos in range(k, len(live)):
            block = live[pos]
            if (
                isinstance(block, Paragraph)
                and block.style.section_break is not None
                and pos not in expected
            ):
                return None
        if not delta:
            return resolved
        out: list[ResolvedSection] = []
        start = 0
        last = len(resolved) - 1
        for sec in resolved:
            if sec.index == last:
                # The trailing body section has no break block: it simply
                # extends to the end of the (possibly grown) document.
                end = len(live) - 1
            else:
                end = sec.end_block + (delta if sec.end_block >= k else 0)
            out.append(
                ResolvedSection(
                    index=sec.index,
                    props=sec.props,
                    start_block=start,
                    end_block=end,
                    break_type=sec.break_type,
                )
            )
            start = end + 1
        # The trailing body section always ends on the last block; a batch
        # that swallowed it cannot be described by the shift above.
        if out[-1].end_block != len(live) - 1:
            return None
        return tuple(out)

    def _sections_hint(
        self, doc: Document, dirty_indices: Iterable[int]
    ) -> tuple[ResolvedSection, ...] | None:
        """The last pass's section list, when this pass provably keeps it.

        ``resolve_sections`` is an O(blocks) walk (435ms of the 904,851-block document) paid
        inside the pass prologue - before the first partial publish, i.e. on every keystroke.
        Its result depends only on ``doc.section`` and the ``section_break`` of every
        top-level paragraph, so a pass that changed none of those reuses the list the previous
        pass resolved:
        """
        cached = self._sections_cache
        if cached is None:
            return None
        blocks, section, resolved = cached
        if section is not doc.section:
            return None
        live = doc.blocks
        if blocks is live:
            return resolved
        if len(blocks) != len(live):
            return self._shifted_sections(blocks, live, resolved)
        seen = False
        for i in dirty_indices:
            seen = True
            if i < 0 or i >= len(live):
                return None
            old, new = blocks[i], live[i]
            if old is new:
                continue
            if not isinstance(old, Paragraph) or not isinstance(new, Paragraph):
                return None
            if old.style.section_break != new.style.section_break:
                return None
        if seen:
            return resolved
        # No index to vouch for the swap: the journal could not say which
        # blocks moved, so the shifted proof decides (or the pass scans).
        return self._shifted_sections(blocks, live, resolved)

    def _pass_sections_hint(
        self, hinted: bool
    ) -> tuple[ResolvedSection, ...] | None:
        """The section list to hand the next pass (see :meth:`_sections_hint`).

        A structural batch keeps no trustworthy indices, so it passes none and
        lets the shifted proof decide - but it must still TRY the hint: the
        whole point is avoiding the O(blocks) scan after an Enter split. The
        old gate skipped ``_sections_hint`` whenever index math was untrusted,
        which left the shifted proof unreachable on every structural pass.
        """
        return self._sections_hint(
            self.runtime.doc,
            self._pending_dirty_indices if hinted else (),
        )

    def _start_progressive_pass(self) -> None:
        """Create the deferred pass on the current document and run its first slice.

        the pass would be created (and its first 20ms slice run)
        INSIDE the keystroke - measured at 510-809ms on 100k blocks because the
        warm adoption restores the prefix artifacts before the first yield.
        Deferring one event-loop turn keeps every key at model + fan-out cost;
        the turn also picks up the burst's FINAL document and dirty hints, so
        no pass is ever started on a snapshot the burst already replaced.
        """
        if self._torn_down or self._layout_complete:
            self._pass_start_pending = False
            return
        if self._layout_pass is not None:
            if self._pass_doc is self.runtime.doc:
                return
            # A stale pass is still suspended: a typing burst never went quiet
            # long enough for the debounced start to replace it (see
            # _progressive_step_impl). The input is quiet NOW, so close the
            # dead pass and lay out the document the burst actually produced.
            self._cancel_progressive_pass()
        self._pass_start_pending = False
        # A new pass is a new generation: any tick queued for the previous pass
        # becomes a no-op. The watchdog starts with the first tick and stops on
        # cancel/complete.
        self._progressive_generation += 1
        self._progressive_timer.stop()
        self._progressive_start_timer.stop()
        self._progressive_retry_timer.stop()
        self._progressive_failed = False
        self._layout_abandon_reason = None
        self._progressive_last_tick_at = time.perf_counter()
        self._progressive_chain_start = 0.0
        self._last_extent_estimate = None
        hints_ok = not self._dirty_hints_structural
        # Reuse the section list the previous pass resolved when this edit
        # provably left every break paragraph in place (see _sections_hint).
        # A structural batch keeps no indices, so it passes none and the
        # shifted proof decides (or the pass pays its own scan).
        sections_hint = self._pass_sections_hint(hints_ok)
        # structural passes (paste / shape / table / equation) still
        # need the progress form while pages grow; an in-place typing pass
        # keeps the stable "Page X of Y" footer.
        self._pass_structural = not hints_ok
        diag.mark(
            "pass_request",
            blocks=len(self.runtime.doc.blocks),
            hints_ok=hints_ok,
            structural=self._pass_structural,
            dirty_ids=len(self._pending_dirty_ids),
            dirty_indices=len(self._pending_dirty_indices),
        )
        try:
            self._layout_pass = self.engine.layout_progressive(
                self.runtime.doc,
                slice_s=PROGRESSIVE_SLICE_SECONDS,
                dirty_block_ids=(
                    tuple(self._pending_dirty_ids) if hints_ok else None
                ),
                dirty_block_indices=(
                    tuple(sorted(self._pending_dirty_indices)) if hints_ok else None
                ),
                sections=sections_hint,
            )
        except BaseException as exc:
            # Generator creation is normally lazy, but a prologue change or a
            # bad hint must not become another silent stopped chain.
            diag.exception("pass_start", exc)
            self._handle_progressive_failure(exc)
            return
        # The hint is consumed by this pass; edits that land while it runs
        # re-accumulate through _seam_relayout for the next one.
        self._pending_dirty_ids.clear()
        self._pending_dirty_indices.clear()
        self._dirty_hints_structural = False
        # remember which doc snapshot this pass lays out - a keystroke
        # during a live reflow not restarts it (see _seam_relayout), so
        # the completion must detect staleness.
        self._pass_doc = self.runtime.doc
        if not self._progressive_watchdog_timer.isActive():
            self._progressive_watchdog_timer.start()
        self._emit_layout_status()
        # No generation argument: probes/integrations monkeypatch the public
        # one-argument step; stale timers are rejected by _on_progressive_timeout.
        self._progressive_step()

    def _finish_progressive_layout(self) -> None:
        """Complete a progressive mount WITHOUT freezing the UI.

        The prefix pass already laid out the first :data:`PROGRESSIVE_LAYOUT_BLOCKS`
        blocks synchronously, so the window is painted and interactive. This
        kicks off the remaining work as a RESUMABLE engine pass: each tick runs
        for one slice (see ``LayoutSlice``, ~20ms), returns to the event loop so
        the UI repaints, and only the final tree is installed. The tree itself
        is produced by the same code path as the synchronous ``layout()``, so
        the result is byte-identical to today's; only the wall-clock shape
        changes (many short slices instead of one blocking call).
        """
        if self._torn_down:
            # ``destroy()`` does not cancel a pending singleShot, and its teardown
            # already destroyed the paint layer - a late completion must no-op
            # rather than set_tree() on a dead layer.
            return
        if self._layout_complete:
            # an edit already produced the full tree - readiness may still be owed.
            self._fire_ready()
            return
        if self._layout_pass is None:
            # create the pass one turn later, on the quiet burst's
            # final document (see _start_progressive_pass). A pending start is
            # enough to keep the coalescing early return armed.
            if not self._pass_start_pending:
                self._pass_start_pending = True
                self._progressive_start_timer.start(0)
        else:
            # A pass is already live (the gap/async re-entry): step it here.
            # Stop a pending tick so the direct call cannot run a second slice
            # for the same generation.
            self._progressive_timer.stop()
            self._progressive_step()
            return
        if self.runtime.selection is None:
            # Startup caret EARLY on a cold pass: the prefix is painted, so a
            # writing caret can appear within the first tick instead of at the
            # end (~20s on the 707-page schema document). Idempotent with
            # _fire_ready's own seed (no-ops once a selection exists) and
            # reveal-gated, so a navigated view is never stolen.
            QTimer.singleShot(0, self._seed_initial_caret)

    def _footer_text(self, page_count: int | None = None) -> str:
        """The one footer decision shared by every caller (scroll, key, tick).

        The readout follows the layout snapshot, not the raw tree length:
        only the ``final`` state shows ``Page X of Y``. A warm cached tree is
        already complete, so it shows its validated count with a refreshing
        marker instead of the cache-warming pass's progress count. During an
        async reflow the old complete tree on screen keeps its honest readout;
        cold partial trees use an explicitly provisional status.
        """
        from solidwriting.ui.i18n import tl

        if page_count is None:
            page_count = len(self.tree.pages)
        snapshot = self.layout_snapshot()
        if snapshot.state == "final":
            total = (
                snapshot.final_page_count
                if snapshot.final_page_count is not None
                else page_count
            )
            return tl("Page {current} of {total}").format(
                current=self._visible_page(total), total=total
            )
        if snapshot.state == "abandoned":
            return LAYOUT_PAUSED_TEXT
        if snapshot.source == "cache" and self._cache_tree_installed:
            return warm_cache_footer_text(self._visible_page(page_count), page_count)
        if self._selected_object is not None:
            self.refresh_object_frame()
            self._position_chart_and_diagram_overlays()
        if self._async_reflow:
            return tl("Page {current} of {total}").format(
                current=self._visible_page(page_count), total=page_count
            )
        if self._pass_structural or self._tree_partial:
            return self._load_footer_text()
        # The final tree may already be installed while the last refresh turns
        # run; keep the readout provisional until the snapshot becomes final so
        # no consumer sees a definitive page total early.
        return self._load_footer_text()

    def _sync_caret_to_tree(self) -> None:
        """Re-resolve the caret after a partial tree replaced the scene.

        the paint layer keeps the last CaretRect across ``set_tree``;
        without re-resolving it the caret stays at its PRE-EDIT position
        (clamped to the stale line end) while the typed character is already
        on the new tree - the "caret sits before the character" report.
        """
        selection = self.runtime.selection
        if selection is not None and selection.is_collapsed:
            layer_tree = getattr(self.view.layer, "_tree", None)
            # Only the split's new tail can be absent from every collected
            # page while the pass is still filling the edited page. A paste's
            # endpoint may land many pages away, so it keeps the unbounded
            # resolution (and its one full scan when the block is outside the
            # partial tree).
            split = self._caret_split
            bounded = split is not None and split[1] == selection.focus.block_id
            rect = self._caret_of(selection.focus, layer_tree, bounded=bounded)
            # A cold partial may not contain the caret's open page yet; keep
            # the previous bar rather than blinking it off for one frame.
            if rect is not None:
                self._last_caret_rect = rect
                if hasattr(self, "_caret_glide") and self.smooth_caret_enabled():
                    vp_xy = self._page_to_viewport_xy(rect.page_index, rect.x, rect.y)
                    if vp_xy is not None:
                        started = self._caret_glide.glide_to(
                            vp_xy[0],
                            vp_xy[1],
                            rect.height * self.view.layer.get_zoom(),
                        )
                        if started:
                            self._caret_glide_target = rect
                            self.view.layer.set_caret(None)
                        else:
                            self._caret_glide_target = None
                            self.view.layer.set_caret(rect)
                    else:
                        self._clear_caret_glide(restore=False)
                        self.view.layer.set_caret(rect)
                        self._prime_caret_glide()
                else:
                    self._clear_caret_glide(restore=False)
                    self.view.layer.set_caret(rect)

    def _load_footer_text(self) -> str:
        """Status-bar text for an in-flight layout pass.

        Progress is labelled provisional and never presented as a final
        page count. The measure percent describes blocks, not pages.
        """
        snapshot = self.layout_snapshot()
        if snapshot.state == "abandoned":
            return LAYOUT_PAUSED_TEXT
        if snapshot.state == "final":
            from solidwriting.ui.i18n import tl

            total = (
                snapshot.final_page_count
                if snapshot.final_page_count is not None
                else len(self.tree.pages)
            )
            return tl("Page {current} of {total}").format(
                current=self._visible_page(total), total=total
            )
        if snapshot.source == "cache" and self._cache_tree_installed:
            pages = len(self.tree.pages)
            return warm_cache_footer_text(self._visible_page(pages), pages)
        if snapshot.progress is not None:
            done, total, pages = snapshot.progress
            if pages > 0:
                return provisional_pages_text(snapshot.pages_materialized)
            if total > 0:
                if done <= 0:
                    return f"{LAYOUT_PREPARING_TEXT} measuring"
                return (
                    f"{LAYOUT_PREPARING_TEXT} measuring "
                    f"{min(100, 100 * done // total)}%"
                )
        return provisional_pages_text(len(self.tree.pages))

    def _progressive_step(self, generation: int | None = None) -> None:
        """Run one progressive slice under a generation and liveness guard.

        A tick that raises would escape the Qt slot with no successor: the
        pass stayed suspended on ``_layout_pass`` and the footer stayed on
        "measuring". The handler logs the exception and hands control to
        :meth:`_handle_progressive_failure`, which closes the old pass and
        schedules a bounded retry. A queued tick from an older generation is a
        no-op, so cancel/restart cannot race a stale callback.
        """
        if (
            generation is not None
            and generation != self._progressive_generation
        ):
            diag.mark(
                "stale_tick",
                generation=generation,
                current=self._progressive_generation,
            )
            return
        if self._progressive_tick_active:
            diag.mark("overlap_tick", generation=generation)
            return
        engine = getattr(self, "engine", None)
        tick = diag.begin_tick(
            progress=engine.load_progress if engine is not None else None
        )
        self._progressive_tick_active = True
        self._progressive_last_tick_at = time.perf_counter()
        outcome = "ok"
        try:
            self._progressive_step_impl()
        except (KeyboardInterrupt, SystemExit):
            raise
        except BaseException as exc:
            outcome = type(exc).__name__
            diag.exception("progressive_step", exc)
            self._handle_progressive_failure(exc)
        finally:
            self._progressive_tick_active = False
            self._progressive_last_tick_at = time.perf_counter()
            tree = getattr(self, "tree", None)
            diag.end_tick(
                tick,
                outcome=outcome,
                pages=len(tree.pages) if tree is not None else 0,
                layout_complete=self._layout_complete,
                tree_partial=self._tree_partial,
                pass_live=self._layout_pass is not None,
                pass_pending=self._pass_start_pending,
                progress=engine.load_progress if engine is not None else None,
            )

    def _progressive_step_impl(self) -> None:
        """Run one slice of the suspended full-layout pass, then yield to Qt."""
        if self._torn_down:
            self._cancel_progressive_pass()
            return
        step = self._layout_pass
        if step is None:  # an edit superseded the pass between ticks
            if not self._ready_fired:
                self._fire_ready()
            return
        if self._pass_doc is not self.runtime.doc:
            # The doc changed after this pass started (keystrokes during the
            # reflow - _seam_relayout coalesces those instead of restarting).
            # Nothing this pass produces can be installed: every partial is
            # gated on `_pass_doc is self.runtime.doc` and its final tree is
            # dropped below. Running it anyway burns the remaining ~1.3s at
            # 64k pages before the burst's real pass can start - the "text
            # only shows up once I stop typing" report.
            # Do NOT step it and do NOT cancel it here: cancelling inside a
            # burst would close and restart a pass per key. It stays suspended
            # while the writer types, and the debounced start replaces it once
            # the input goes quiet for PROGRESSIVE_QUIET_MS.
            self._pass_start_pending = True
            self._progressive_start_timer.start(PROGRESSIVE_QUIET_MS)
            return
        try:
            item = next(step)
        except StopIteration:
            self._cancel_progressive_pass()
            if not self._ready_fired:
                self._fire_ready()
            return
        # The prologue resolves the section list exactly once, before the first
        # yield; remember it (with the exact blocks tuple and section props it
        # describes) so the NEXT pass can skip the O(blocks) scan when its edit
        # left every break paragraph alone.
        if self._pass_doc is not None:
            sections = getattr(self.engine, "last_sections", None)
            if sections is not None and (
                self._sections_cache is None
                or self._sections_cache[0] is not self._pass_doc.blocks
            ):
                self._sections_cache = (
                    self._pass_doc.blocks,
                    self._pass_doc.section,
                    sections,
                )
        if item is not None:
            if self._pass_doc is not self.runtime.doc:
                # STALE PASS: this pass laid out a doc snapshot from
                # before a later edit (keystrokes during a live reflow do not
                # restart it - see _seam_relayout's coalesced early return).
                # Installing the tree would erase the typed characters, so the
                # tree is dropped, the reflow stays armed (flags already read
                # async=True / complete=False, so the footer keeps the honest
                # "Page X of Y") and ONE fresh pass starts on the current doc -
                # once per completion instead of a cancel+restart per key.
                # The close hands its gc payment to the deferred hook, so this
                # turn stays cheap.
                self._cancel_progressive_pass()
                self._finish_progressive_layout()
                return
            # The final tree. Install it across TICKS: measured on schema sample, doing
            # everything in one turn stalled the event loop for 542ms, of which
            # refresh_status alone was 262ms - so the refreshes are split over
            # two singleShot(0) turns and readiness closes the chain. Closing
            # the pass explicitly (rather than dropping the reference) runs the
            # engine's finally NOW: gc thresholds restored, _pass_running
            # released, before any edit can interleave. set_tree gets its own
            # turn: the close tick (final collect(1) ~213ms + the last
            # _freeze_page remainder ~48ms) plus set_tree measured 312ms
            # together; split, neither turn exceeds ~260ms.
            self._progressive_failures = 0
            self._progressive_failed = False
            self._layout_abandon_reason = None
            self._cancel_progressive_pass()
            # Hand the tree to the install turn instead of assigning
            # ``self.tree`` now: until that turn the paint layer still paints
            # the OLD tree, and a scroll in between would read the new page
            # count against the old boxes (the 259k stale current-page report).
            self._pending_final_tree = item
            self._progressive_final = True
            # Arm the gap marker HERE too: a keystroke before the install turn
            # must route to the async branch, never the cold prefix branch.
            self._install_chain_pending = True
            generation = self._progressive_generation
            QTimer.singleShot(
                0,
                lambda: self._install_progressive_tree()
                if generation == self._progressive_generation else None,
            )
            return
        if self._cache_tree_installed:
            # The pages on screen came from the store and are already the whole
            # document; this pass is running only to warm the engine caches.
            # The footer would count down work the reader can see finished, and
            # re-publishing partial trees would repaint content that is already
            # correct - so the tick does nothing except stay scheduled.
            self._rearm_progressive_step()
            return
        if self._selected_object is not None:
            self.refresh_object_frame()
            self._position_chart_and_diagram_overlays()
        if self._async_reflow:
            # BACKGROUND REFLOW: the OLD tree stays on screen (a
            # post-completion edit on a large doc). A partial publish may only
            # REPLACE the scene when it does not shrink it: the engine's warm
            # path publishes its tree as soon as the flow tail is final (before
            # the post-flow passes), and the cold interleave path publishes as
            # pages fill (paste). Publishing either one lets the edited page
            # and the typed character reach the screen immediately; a partial
            # with fewer pages than the screen tree (a middle edit whose tail
            # is still re-flowing) is held back so the viewport never collapses.
            # A partial from a superseded pass (the doc changed under it) must
            # not replace the scene: it carries the pre-edit text. The stale
            # final-item check discards that pass and starts a fresh one.
            partial = self.engine.pending_tree
            if (
                partial is not None
                and self._may_publish_partial(partial)
                and len(partial.pages) >= self.view.layer.page_box_count()
            ):
                # Compare against the actually painted tree, including any
                # earlier partial, so no intermediate publication collapses
                # the scene and clamps a distant viewport.
                now = time.perf_counter()
                if now - self._last_partial_tree < PROGRESSIVE_PARTIAL_SECONDS:
                    self._rearm_progressive_step()
                    return
                self._last_partial_tree = now
                bar = self.view.verticalScrollBar()
                value_before = bar.value()
                bar.blockSignals(True)
                try:
                    self.tree = partial
                    self.view.layer.set_tree(partial)
                finally:
                    bar.blockSignals(False)
                self._tree_partial = self._tree_partial or self._pass_structural
                # The typed character is on this tree now; re-resolve the
                # caret against it so it sits AFTER the character, not at the
                # stale line end.
                self._sync_caret_to_tree()
                if bar.value() != value_before:
                    self._on_scroll(bar.value())
                self._hold_scroll_at_frontier()
            # The footer stays at "Page X of Y" during a typing burst: a pass counter that
            # restarts from zero on every keystroke reads as "the whole document re-renders on
            # each key" (user report), while this reflow is background work the reader never
            # has to watch. once the burst stops (paste / pause), surface the pass progress
            # instead of leaving a frozen "Page 1 of 1" for the whole reflow (measured 45s on
            # a 707-page paste). Typing bursts (<1s since the last input) stay silent, so the
            # counter never restarts under the writer's eyes (the progress contract). the
            # progress form is selected by the PASS KIND, not by a timer. A structural pass
            footer = self._footer_text()
            if footer != self.page_item.text():
                self.page_item.setText(footer)
                diag.mark(
                    "footer",
                    text=footer,
                    pages=len(self.tree.pages),
                    source="progressive_async",
                )
            self._rearm_progressive_step()
            return
        # Keep the footer breathing while the pass measures/flows (cheap: the
        # text is compared first, and load_progress changes at slice pace).
        footer = self._footer_text()
        if footer != self.page_item.text():
            self.page_item.setText(footer)
            diag.mark(
                "footer",
                text=footer,
                pages=len(self.tree.pages),
                source="progressive",
            )
        # Scroll extent for a WINDOWED open: while only part of the document is materialized,
        # hand the paint layer the ESTIMATED total page count so the scrollbar spans the whole
        # document instead of stopping at the laid-out prefix.
        # load_progress=(measured,total,pages) → est_total = ceil(pages * total / measured)
        # once flow has begun. The guard skips the FIRST ticks, where a single measured block
        # would extrapolate pages==blocks (an absurd whole-document extent); a few dozen
        # blocks give a sane density to extrapolate from. The estimate converges on the true
        # count as the flow runs (measured on schema sample: 438 → 708 vs a real 707) and is
        bar = self.view.verticalScrollBar()
        value_before = bar.value()
        bar.blockSignals(True)
        try:
            progress = self.engine.load_progress
            if progress is not None:
                done, total, pages = progress
                if pages > 0 and total > done >= PROGRESSIVE_EXTENT_MIN_BLOCKS:
                    self._update_progressive_estimate(
                        (pages * total + done - 1) // done
                    )
            # Virtual pagination: while the interleave is running, hand the
            # paint layer whatever partial tree the engine has published so
            # the page areas fill in during measure instead of only after it.
            # Throttled, because set_tree's dims_changed path rebuilds every
            # page's placeholders (O(pages)) - PROGRESSIVE_PARTIAL_SECONDS caps
            # that.
            partial = self.engine.pending_tree
            if partial is not None and self._may_publish_partial(partial):
                # Non-shrink: the engine publishes only CLOSED pages (the open
                # page is still filling), so early partials can be shorter than
                # the prefix tree already on screen. Keep the prefix until the
                # pass has closed at least as many pages; a shorter tree would
                # collapse the scene (and the scrollbar) under the reader.
                # ``pages_built`` in load_progress includes the open page, one
                # more than the published tree's closed pages.
                now = time.perf_counter()
                if now - self._last_partial_tree >= PROGRESSIVE_PARTIAL_SECONDS:
                    self._last_partial_tree = now
                    self.tree = partial
                    self.view.layer.set_tree(partial)
                    self._tree_partial = True
                    self._sync_caret_to_tree()
        finally:
            bar.blockSignals(False)
        if bar.value() != value_before:
            # The blocked clamp suppressed the ruler refresh; replay it.
            self._on_scroll(bar.value())
        self._hold_scroll_at_frontier()
        self._rearm_progressive_step()

    def _may_publish_partial(self, partial: LayoutTree | None) -> bool:
        """Monotonic partial-tree gate for the pass that owns the current doc."""
        return (
            partial is not None
            and self._pass_doc is self.runtime.doc
            and len(partial.pages) >= len(self.tree.pages)
        )

    def _update_progressive_estimate(self, pages: int) -> None:
        """Rate-limit cold extent reshapes without deferring the final install."""
        now = time.perf_counter()
        last = self._last_extent_estimate
        if last is not None and now - last < PROGRESSIVE_PARTIAL_SECONDS:
            return
        self.view.layer.set_page_estimate(pages)
        self._last_extent_estimate = now

    def _install_progressive_tree(self) -> None:
        """Install tick: hand the completed tree to the paint layer."""
        if self._torn_down:
            return
        tree = self._pending_final_tree
        if tree is None:
            if self._pass_start_pending or self._layout_pass is not None:
                return
            tree = self.tree
        self._pending_final_tree = None
        diag.mark(
            "tree_install_begin",
            pages=len(tree.pages),
            blocks=len(self.runtime.doc.blocks),
            async_reflow=self._async_reflow,
            tree_partial=self._tree_partial,
        )
        # from here until the finisher lands the routing flags are
        # both False while the full tree is already on screen. Arm the gap
        # marker FIRST so a keystroke in this window routes to the async
        # branch (keep the tree, reflow in background) instead of the cold
        # branch (swap in the 400-block prefix tree).
        self._install_chain_pending = True
        # the full tree is now the scene; the footer switches back to
        # the stable "Page X of Y" form from this moment (the structural pass
        # that produced it is over).
        self._tree_partial = False
        self._pass_structural = False
        # The full tree is in: the extent hint is stale (and if it over-
        # estimated it would pad the scene past the real last page). Same
        # blockSignals reasoning as _progressive_step - the trim here is a
        # synchronous internal reshape, not user input.
        bar = self.view.verticalScrollBar()
        value_before = bar.value()
        reveal_async_caret = False
        if self._async_reflow and self.runtime.selection is not None:
            old_caret = self._seam_caret_rect(self.runtime.selection.focus)
            if old_caret is not None:
                old_point = self.view.layer.caret_to_container(cast(CaretRect, old_caret))
                if old_point is not None:
                    viewport_point = self.view.mapFromScene(QPointF(*old_point))
                    reveal_async_caret = self.view.viewport().rect().contains(viewport_point)
            pending = self._paste_reveal
            if pending is not None:
                position, vertical, horizontal = pending
                if (
                    self.runtime.selection.focus == position
                    and bar.value() == vertical
                    and self.view.horizontalScrollBar().value() == horizontal
                ):
                    reveal_async_caret = True
        self._paste_reveal = None
        bar.blockSignals(True)
        try:
            # Same turn: the footer's page count (``self.tree``) and the paint
            # layer's page geometry can never describe two different trees.
            self.tree = tree
            # The real tree now carries the edited blocks; a preview must not
            # override it for a later selection.
            self._caret_preview_pending = False
            self._caret_split = None
            self._drop_text_preview()
            self.view.layer.set_tree(tree, extent_pages=None)
            self._refresh_math_caret()
        finally:
            bar.blockSignals(False)
        if bar.value() != value_before:
            self._on_scroll(bar.value())
        # The full tree is in - every page real. The store behind any windowed
        # fills it replaced is stale: release it and drop the adopted pages
        # so painting reads the installed tree alone.
        self._close_page_store()
        if self._selected_object is not None:
            self.refresh_object_frame()
            self._position_chart_and_diagram_overlays()
        if self._async_reflow:
            # The background re-flow's tree just replaced the old one. The
            # delta is tiny for a keystroke but pages after the edit shift, so
            # re-anchor the view to the caret - the reader lands on their edit at
            # its NEW position rather than a stale offset.
            self._async_reflow = False
            sel = self.runtime.selection
            caret_pos = sel.focus if sel is not None else None
            if reveal_async_caret and caret_pos is not None:
                rect = self._seam_caret_rect(caret_pos)
                if rect is not None:
                    self._seam_ensure_visible(rect)
        # Complete the pending request against the REAL scene: an intent
        # aimed past the true end (into what the estimate promised) lands ON
        # the end, a mid-document one lands exactly, a backward one stays.
        if self._scroll_intent is not None:
            target = min(self._scroll_intent, self._scroll_park_max())
            self._scroll_programmatic = True
            try:
                bar.setValue(int(round(target)))
            finally:
                self._scroll_programmatic = False
            self._scroll_intent = None
        # the first caret query after an install would build the
        # whole-tree geometry index inside the first keystroke (measured 976ms
        # at 100k blocks / 330ms on schema sample, then 5ms per key). Warm it on the
        # next event-loop turn instead, so the writer's first key is cheap.
        diag.mark(
            "tree_install_end",
            pages=len(self.tree.pages),
            scroll_intent=self._scroll_intent,
        )
        QTimer.singleShot(0, self._warm_geometry_index)
        QTimer.singleShot(0, self._refresh_progressive_tree)

    def _warm_geometry_index(self) -> None:
        """Build the installed tree's body index before the first key needs it."""
        if self._torn_down:
            return
        if len(self.runtime.doc.blocks) > GEOMETRY_WARM_MAX_BLOCKS:
            # at 1.7M blocks the full merge costs ~16s and hundreds
            # of MB. The caret resolves against its own page instead, so
            # warming this index would only freeze the first paint.
            return
        with diag.timed(
            "warm_geometry_index",
            slow_ms=100,
            blocks=len(self.runtime.doc.blocks),
        ):
            warm_tree_index(self.tree)

    def _refresh_progressive_tree(self) -> None:
        """Post-install refresh, tick 1: the expensive one on its own."""
        if self._torn_down:
            return
        # Measured on schema sample: refresh_status = 262ms vs ~0.2ms for the rest, so
        # it gets a turn of its own (vruler keeps its place ahead of it).
        self.refresh_vruler()
        with diag.timed(
            "refresh_status",
            slow_ms=50,
            blocks=len(self.runtime.doc.blocks),
            pages=len(self.tree.pages),
        ):
            self.refresh_status(cold_open=True)
        QTimer.singleShot(0, self._finish_progressive_refreshes)

    def _finish_progressive_refreshes(self) -> None:
        """Post-install refresh, tick 2: cheap refreshes, then readiness.

        ``_layout_complete`` flips here - together with ``_fire_ready`` in the
        same synchronous turn - so observers (the deferred completion timer,
        the shell test's pump) can never see the flag set without readiness.
        """
        if self._torn_down:
            return
        if self._layout_pass is not None or self._pass_start_pending:
            # SUPERSEDED CHAIN. A keystroke landed in the install gap
            # and started or queued a fresh pass. This stale finisher must NOT flip
            # ``_layout_complete`` (it would mark the prefix/old tree as
            # complete) and must NOT persist (it would write the wrong pages
            # under the edited document's fingerprint). Refresh the footer so
            # the honest readout reasserts, then stand down. A cold huge doc
            # still counts in chunks: this finisher is already off the install
            # chain, so it must not run the 2.9s synchronous walk either.
            self.refresh_status(cold_open=True)
            return
        self.refresh_ruler()
        self.refresh_outline()
        self._seam_refresh_review_decorations()
        if self._selected_object is not None:
            self.refresh_object_frame()
            self._position_chart_and_diagram_overlays()
        # Persist BEFORE readiness flips: an observer that tears the editor
        # down on "ready" must not be able to kill the write, which runs on its
        # own daemon thread (see _persist_page_cache).
        environment = self._validated_cache_environment()
        if environment is not None:
            self._persist_page_cache(environment=environment)
            # Same reasoning, second file: the warm pass just finished, so the
            # engine's line caches now hold the whole document - the next session
            # would otherwise pay the 33.5s cold measure again on its first edit.
            self._persist_engine_cache(environment=environment)
        self._layout_complete = True
        self._progressive_failures = 0
        self._progressive_failed = False
        self._layout_abandon_reason = None
        self._progressive_watchdog_timer.stop()
        # the install chain is closed; a later keystroke routes off
        # the flags alone again.
        self._install_chain_pending = False
        # The final readout replaces the provisional progress text.
        self.refresh_status(cold_open=True)
        self._emit_layout_status()
        self._fire_ready()

    def _seam_refresh_selection_visuals(self, state: EditorState) -> None:
        self._note_seam("refresh_selection_visuals")
        layer = self.view.layer
        selection = state.selection
        snap_caret = self._caret_snap_pending
        self._caret_snap_pending = False
        self._key_is_auto_repeat = False
        if self._math_edit_session is not None:
            layer.set_selection_rects(())
            self._sel_rects_source = None
            self._clear_caret_glide(restore=False)
            self._refresh_math_caret()
            self._defer_seam_refreshes()
            return
        if state.cell_selection is not None:
            # A rectangular cell selection paints cells and hides the caret.
            layer.set_selection_rects(())
            self._sel_rects_source = None
            self._clear_caret_glide(restore=False)
            layer.set_caret(None)
            self._sync_touch_selection_handles(None)
            self._last_caret_rect = None
            return
        if selection is None:
            layer.set_selection_rects(())
            self._sel_rects_source = None
            self._clear_caret_glide(restore=False)
            layer.set_caret(None)
            self._sync_touch_selection_handles(None)
            self._last_caret_rect = None
            return
        if selection.is_collapsed:
            self._sync_touch_selection_handles(None)
            layer.set_selection_rects(())
            self._sel_rects_source = None
            rect = self._preview_caret(selection.focus)
            if rect is None:
                rect = self._preview_fallback_caret(selection.focus)
            if rect is None and self._caret_preview_pending:
                # A deferred pass has not published the edited block yet; keep
                # the previous bar rather than blinking the caret off. Only for
                # the block that edit touched (or the split's new tail): a
                # click elsewhere while the pass is pending must not leave the
                # bar at the old location.
                hint = self._caret_page_hint
                split = self._caret_split
                if (hint is not None and hint[0] == selection.focus.block_id) or (
                    split is not None and split[1] == selection.focus.block_id
                ):
                    rect = self._last_caret_rect
            if rect is None:
                self._clear_caret_glide(restore=False)
                layer.set_caret(None)
            else:
                self._last_caret_rect = rect
                if (
                    hasattr(self, "_caret_glide")
                    and self.smooth_caret_enabled()
                    and not snap_caret
                ):
                    vp_xy = self._page_to_viewport_xy(rect.page_index, rect.x, rect.y)
                    if vp_xy is not None:
                        started = self._caret_glide.glide_to(
                            vp_xy[0],
                            vp_xy[1],
                            rect.height * self.view.layer.get_zoom(),
                        )
                        if started:
                            # Hide the target caret while the overlay glides;
                            # it is restored when the glide settles or cancels.
                            self._caret_glide_target = rect
                            layer.set_caret(None)
                        else:
                            self._caret_glide_target = None
                            layer.set_caret(rect)
                    else:
                        self._clear_caret_glide(restore=False)
                        layer.set_caret(rect)
                        if hasattr(self, "_caret_glide") and self.smooth_caret_enabled():
                            self._prime_caret_glide()
                else:
                    self._clear_caret_glide(restore=False)
                    layer.set_caret(rect)
                    if hasattr(self, "_caret_glide") and self.smooth_caret_enabled():
                        # Seed the glide tracker at the newly placed caret so
                        # the next navigation move glides from what is visible.
                        self._prime_caret_glide()
        else:
            self._clear_caret_glide(restore=False)
            # Hand the painter a per-page callback instead of every rect.
            # A select-all over 64k pages would build tens of millions of
            # rects here (measured 5.1s of frozen UI); the viewport paints a
            # page or two, so the endpoint resolution below is the only work
            # the select itself pays.
            source = PageSelectionRects(self.tree, selection, self._scope_for(selection.focus))
            self._sel_rects_source = source
            layer.set_selection_provider(self._selection_rects_page, source.pages())
            layer.set_caret(None)  # OOXML hides the caret while a range is selected
            # There is no committed bar to start an Enter preview from: the
            # range collapses at an endpoint the old tree did not paint.
            self._last_caret_rect = None
            self._sync_touch_selection_handles(selection)
        # Indent markers follow the caret through the seam coalescer (defer),
        # not inline: notify/on_selection_change fire this seam back-to-back
        # with the deferred refresh_ruler, so the sync call was a second full
        # ruler rebuild per keystroke (~8.5ms on a 707-page doc). The flag
        # re-arms the coalescer if this seam ever runs on its own.
        # Update rulers immediately whenever the caret jumps to another page
        # (e.g., clicking from page 2 to page 3 in 2-page layout); keep same-page
        # typing deferred for keystroke latency.
        caret_rect_now = self._last_caret_rect
        if (
            self._last_ruler_page is not None
            and caret_rect_now is not None
            and caret_rect_now.page_index != self._last_ruler_page
        ):
            self.refresh_ruler()
            self.refresh_vruler()
        self._refresh_sdt_adornments(self.runtime.state())
        self._defer_seam_refreshes()

    def _selection_rects_page(self, tree: LayoutTree, page_index: int) -> tuple[Rect, ...]:
        """Lazy selection rects for ONE page (see ``PageSelectionRects``)."""
        sel = self.runtime.selection
        if sel is None or sel.is_collapsed:
            return ()
        source = self._sel_rects_source
        if source is None or source.tree is not tree or source.selection is not sel:
            # The tree was replaced under a live selection (an async install):
            # rebuild the endpoints against what is actually on screen.
            source = PageSelectionRects(tree, sel, self._scope_for(sel.focus))
            self._sel_rects_source = source
        return source.rects(page_index)

    def _seam_run_search(self) -> None:
        self._note_seam("run_search")
        if not self.find_bar.is_open:
            return
        if isinstance(self._search, LiveSearchBackend):
            self._search.rerun()
        else:
            self.find_bar.re_search()

    def _default_search(self) -> SearchBackend:
        """The search engine used when no ``search=`` is injected.

        The import is function-level because that module imports this one for
        :class:`SearchBackend`; the dependencies below are lambdas so nothing
        is read before the shell is built.
        """
        from solidwriting.ui.search_engine import SearchDeps, create_search_backend

        return create_search_backend(
            SearchDeps(
                document=lambda: self.runtime.doc,
                tree=lambda: self.tree,
                get_selection=lambda: self.runtime.selection,
                set_selection=self.set_selection,
                dispatch=lambda cmd: self.runtime.dispatch(cmd),
                # the paint layer speaks CaretRect at this edge.
                ensure_visible=lambda rect: self.view.layer.ensure_visible(
                    cast(CaretRect, rect)
                ),
                paint_rects=lambda rects: self.view.layer.set_search_rects(rects),
            )
        )

    def _seam_paint_search(self) -> None:
        self._note_seam("paint_search")
        self.view.layer.set_search_rects(tuple(self._search.search_rects()))

    def _seam_caret_rect(self, pos: DocPosition) -> Rect | None:
        self._note_seam("caret_rect")
        preview = self._preview_caret(pos)
        if preview is not None:
            return cast(Rect | None, preview)
        return cast(Rect | None, self._preview_fallback_caret(pos))

    def _preview_fallback_caret(self, pos: DocPosition) -> CaretRect | None:
        """Avoid searching the old full layout for a pending split's new tail."""
        split = self._caret_split
        if (
            self._caret_preview_pending
            and not self._layout_complete
            and split is not None
            and split[1] == pos.block_id
            and self._scope_for(pos) is None
        ):
            # A partial tree may already contain the tail near the old caret;
            # on a miss, wait for the new tree rather than scan every old page
            # or materialize unrelated cached pages on the input path.
            return self._caret_of(pos, bounded=True, materialize=False)
        return self._caret_of(pos)

    @staticmethod
    def _find_tree_block(
        tree: LayoutTree, block_id: str, hint: int | None
    ) -> tuple[int, Page, PlacedBlock] | None:
        """Find one body block near ``hint`` without scanning 64k pages.

        The caret's own page is the only page an edit can affect visibly, so
        the hint plus its immediate neighbours cover a split/merge that moved
        the block across a page edge. A miss falls back to the normal caret
        resolution instead of paying an O(pages) walk on the key path.
        """
        if hint is None:
            return None
        pages = tree.pages
        order = (hint, hint + 1, hint - 1, hint + 2, hint - 2)
        for index in order:
            if not 0 <= index < len(pages):
                continue
            page = pages[index]
            for pb in page.blocks:
                if pb.block_id == block_id:
                    return index, page, pb
        return None

    def _preview_caret(self, pos: DocPosition) -> CaretRect | None:
        """Resolve a just-edited caret from the model, before the tree.

        A deferred reflow keeps the OLD tree on screen. Resolving the new
        selection against it makes an Enter caret fall back to the pre-split
        block (the new id is absent) and a typed character clamp to the old
        line end - the bar visibly comes from behind. Re-breaking only the
        edited plain paragraph against its old page origin gives the bar the
        new line immediately. A band has its own narrower, snapshot-checked
        preview; ambiguous layouts fall back to the authoritative tree.
        """
        if not self._caret_preview_pending or self._layout_complete:
            return None
        scope = self._scope_for(pos)
        if isinstance(scope, BandScope):
            return self._preview_band_caret(pos, scope)
        if scope is not None:
            return None
        block = self._edited_paragraph(pos.block_id)
        if block is None or block.style.list is not None:
            return None
        dirty = self.runtime.last_edit_dirty_ids
        if (
            not self._dirty_hints_structural
            and dirty is not None
            and pos.block_id not in dirty
        ):
            # A text pass is pending but the selection moved to a block that
            # edit did not touch: the tree still describes that block exactly.
            return None
        hint = None if self._caret_page_hint is None else self._caret_page_hint[1]
        anchor = self._find_tree_block(self.tree, pos.block_id, hint)
        typing = anchor is not None
        head_id: str | None = None
        if anchor is None:
            # Enter split: the caret now names the NEW tail block, which the
            # old tree cannot contain. The split pair records the head that
            # kept its id; the caret page hint only supplies the page to search
            # (its block id can be stale after an earlier split installed).
            # Only a recorded split may take this path: a click elsewhere while
            # a typing pass is pending must keep the tree authoritative, and
            # the split pair is exact where the old adjacency check was a
            # heuristic.
            if not self._dirty_hints_structural:
                return None
            split = self._caret_split
            if split is None or split[1] != pos.block_id:
                return None
            head_id = split[0]
            anchor = self._find_tree_block(self.tree, head_id, hint)
            if anchor is None:
                return None
        page_index, page, pb = anchor
        if page.column_separators_x:
            return None  # column width is ambiguous without the layout width
        if any(
            block_pb.image is not None or block_pb.shape is not None
            for block_pb in page.blocks
        ):
            # A square-wrap image/shape narrows the lines beside it; the model
            # paragraph breaker only knows the full content width.
            return None
        if typing and pb.first_line_index != 0:
            # The block continues from an earlier page: the old chunk's line
            # index may have shifted, so the fallback tree stays authoritative.
            return None
        width = page.width_px - page.margin_px.left - page.margin_px.right
        width -= float(block.style.indent_left_px)
        width -= float(block.style.indent_right_px or 0.0)
        if width <= 0:
            return None
        lines = self.engine.preview_lines(block, width)
        if not lines:
            return None
        text_len = sum(u16_len(run.text) for run in block.runs)
        if typing:
            rect = caret_rect_for_lines(
                pos,
                page_index=page_index,
                origin_x=pb.x,
                origin_y=pb.y,
                lines=lines,
                text_len=text_len,
                hidden_ranges=hidden_run_ranges(block.runs),
                block_id=block.id,
            )
            if rect is None or rect.y + rect.height > page.content_bottom_px:
                # The new text pushed the caret past this page; only the real
                # pass knows which page it lands on.
                return None
            self._offer_text_preview(
                page_index, page, pb, block, lines, text_len, width
            )
            return rect
        last = self._last_caret_rect
        if last is None or last.page_index != page_index:
            return None
        origin_y = last.y + last.height
        head_block: Paragraph | None = None
        if head_id is not None:
            head_block = self._edited_paragraph(head_id)
        if head_block is not None and not any(run.text for run in head_block.runs):
            # Splitting at offset zero leaves an empty head. Its line uses the
            # engine's empty-paragraph metrics (often shorter than the old
            # text line), so the old caret bottom is not the tail's true origin.
            # Only use this local calculation when the inter-paragraph flow is
            # unambiguous; spacing/keep/page-break rules stay with real layout.
            if (
                head_block.style.space_before_px == 0
                and head_block.style.space_after_px == 0
                and head_block.style.page_break_before is not True
                and head_block.style.column_break_before is not True
                and block.style.space_before_px == 0
                and block.style.keep_with_next is not True
                and block.style.keep_lines_together is not True
                and block.style.page_break_before is not True
                and block.style.column_break_before is not True
            ):
                head_width = page.width_px - page.margin_px.left - page.margin_px.right
                head_width -= float(head_block.style.indent_left_px)
                head_width -= float(head_block.style.indent_right_px or 0.0)
                head_lines = self.engine.preview_lines(head_block, head_width)
                if len(head_lines) == 1:
                    origin_y = (
                        pb.y + head_lines[0].y + head_lines[0].height
                    )
        if origin_y + lines[0].height > page.content_bottom_px:
            return None  # the tail landed on a page the old scene cannot show
        if head_block is not None:
            self._offer_split_text_preview(
                page_index,
                page,
                pb,
                head_block,
                block,
                lines,
                text_len,
                origin_y,
            )
        return caret_rect_for_lines(
            pos,
            page_index=page_index,
            origin_x=pb.x,
            origin_y=origin_y,
            lines=lines,
            text_len=text_len,
            hidden_ranges=hidden_run_ranges(block.runs),
            block_id=block.id,
        )

    def _preview_band_caret(self, pos: DocPosition, scope: BandScope) -> CaretRect | None:
        """Preview an unchanged-height band paragraph against its exact old layout.

        A band can affect every page's body box. Only the edited page is painted
        optimistically, and only when a matching completed flow snapshot proves
        the old story and section; all other cases wait for the real pass.
        """
        layer = self.view.layer
        layer_tree = getattr(layer, "_tree", None)
        if (
            self.tree.dims_rev is None
            or layer_tree is None
            or layer_tree.dims_rev is None
            or (layer_tree is not self.tree and layer_tree is not self._text_preview_tree)
            or scope.page_index in getattr(layer, "_filled", ())
            or not 0 <= scope.page_index < len(self.tree.pages)
        ):
            return None
        flow = getattr(getattr(self.engine, "_flow_cache", None), "artifacts", None)
        if (
            flow is None
            or flow.frozen is not self.tree.pages
            or flow.page_sections[scope.page_index] is not flow.doc_section
        ):
            return None
        page = self.tree.pages[scope.page_index]
        if getattr(page, f"{scope.band}_source") != scope.band:
            return None
        old_blocks = getattr(flow.doc_section, scope.band) or ()
        new_blocks = getattr(self.runtime.doc.section, scope.band) or ()
        if len(old_blocks) != len(new_blocks):
            return None
        original_band = getattr(flow.doc_section, scope.band)
        if replace(self.runtime.doc.section, **{scope.band: original_band}) != flow.doc_section:
            return None
        edited: Paragraph | None = None
        for old, new in zip(old_blocks, new_blocks, strict=True):
            if old.id == pos.block_id:
                if (
                    not isinstance(old, Paragraph)
                    or not isinstance(new, Paragraph)
                    or old.id != new.id
                    or old.style != new.style
                    or old.field_id is not None
                    or new.field_id is not None
                    or any("{" in run.text for run in (*old.runs, *new.runs))
                ):
                    return None
                edited = new
            elif old is not new:
                return None
        if edited is None:
            return None
        placed = getattr(page, scope.band) or ()
        pb = next((item for item in placed if item.block_id == pos.block_id), None)
        if pb is None or not pb.lines or pb.first_line_index != 0:
            return None
        width = page.width_px - page.margin_px.left - page.margin_px.right
        if width <= 0:
            return None
        lines = self.engine.preview_lines(edited, width)
        if len(lines) != len(pb.lines) or any(
            old.y != new.y or old.height != new.height
            for old, new in zip(pb.lines, lines, strict=True)
        ):
            return None
        text_len = sum(u16_len(run.text) for run in edited.runs)
        hidden = hidden_run_ranges(edited.runs)
        rect = caret_rect_for_lines(
            pos, page_index=scope.page_index, origin_x=pb.x, origin_y=pb.y,
            lines=lines, text_len=text_len, hidden_ranges=hidden, block_id=edited.id,
        )
        if rect is None:
            return None
        key = ("band", scope.band, scope.page_index, edited.id, edited.revision, text_len)
        if not (
            self._text_preview_source is self.tree
            and self._text_preview_key == key
            and self._text_preview_tree is layer_tree
        ):
            preview_pb = replace(pb, lines=tuple(lines), text_len=text_len, hidden_ranges=hidden)
            preview_page = replace(
                page, **{scope.band: tuple(preview_pb if item is pb else item for item in placed)}
            )
            pages = list(self.tree.pages)
            pages[scope.page_index] = preview_page
            preview_tree = replace(self.tree, pages=tuple(pages))
            self._text_preview_source = self.tree
            self._text_preview_tree = preview_tree
            self._text_preview_key = key
            layer.set_tree(preview_tree)
        return rect

    def _offer_text_preview(
        self,
        page_index: int,
        page: Page,
        pb: PlacedBlock,
        block: Paragraph,
        lines: Sequence[LineBox],
        text_len: int,
        width: float,
    ) -> None:
        """Paint the edited paragraph's new text before the real tree installs.

        The caret preview already re-breaks the paragraph from the model; this publishes those
        lines as a one-page tree so the letters appear with the bar instead of one deferred
        pass later. It applies when the re-break keeps the exact line geometry (same count,
        same y/height) or grows the block by whole new lines: in the growth case every
        following block on the page is shifted by the same delta and must still fit above the
        page's content bottom. The editor's ``tree`` is never replaced - selection,
        """
        layer = self.view.layer
        layer_tree = getattr(layer, "_tree", None)
        if layer_tree is None:
            return
        if self.tree.dims_rev is None or layer_tree.dims_rev is None:
            # PaintLayer.set_tree falls back to a per-page dimension scan when
            # either digest is unknown; 64k pages must not pay that per key.
            return
        if layer_tree is not self.tree and layer_tree is not self._text_preview_tree:
            # A partial publish (or a windowed fill) owns the layer now.
            return
        if page_index in getattr(layer, "_filled", ()):
            # A windowed adopted page is authoritative for this index.
            return
        old_lines = pb.lines
        if not old_lines or len(lines) < len(old_lines):
            return
        if pb.marker is not None or pb.toc is not None:
            return
        growth = len(lines) > len(old_lines)
        if growth and (
            pb.first_line_index != 0
            or pb.para_decor is not None
            or pb.image is not None
            or pb.table is not None
            or pb.equation is not None
            or pb.custom is not None
            or pb.shape is not None
        ):
            return
        for old, new in zip(old_lines, lines, strict=False):
            if old.y != new.y or old.height != new.height:
                return
        delta = 0.0
        if growth:
            delta = (lines[-1].y + lines[-1].height) - (
                old_lines[-1].y + old_lines[-1].height
            )
            if delta <= 0:
                return
            if pb.y + lines[-1].y + lines[-1].height > page.content_bottom_px:
                return  # the edited block itself not fits on this page
            following = False
            for block_pb in page.blocks:
                if block_pb is pb:
                    following = True
                    continue
                if not following:
                    continue
                if (
                    block_pb.first_line_index != 0
                    or block_pb.marker is not None
                    or block_pb.toc is not None
                    or block_pb.para_decor is not None
                    or block_pb.image is not None
                    or block_pb.table is not None
                    or block_pb.equation is not None
                    or block_pb.custom is not None
                    or block_pb.shape is not None
                    or not block_pb.lines
                ):
                    # A complex chunk cannot be shifted without reflowing it.
                    return
                bottom = (
                    block_pb.y
                    + block_pb.lines[-1].y
                    + block_pb.lines[-1].height
                    + delta
                )
                if bottom > page.content_bottom_px:
                    # The growth would push a later block onto the next page;
                    # only the real pass knows that new pagination.
                    return
        key = (
            "typing",
            block.id,
            block.revision,
            text_len,
            len(lines),
            width,
            delta,
        )
        if (
            self._text_preview_source is self.tree
            and self._text_preview_key == key
            and self._text_preview_tree is layer_tree
        ):
            return
        preview_pb = replace(
            pb, lines=tuple(lines), text_len=text_len, hidden_ranges=hidden_run_ranges(block.runs)
        )
        if growth:
            preview_blocks: list[PlacedBlock] = []
            following = False
            for block_pb in page.blocks:
                if block_pb is pb:
                    following = True
                    preview_blocks.append(preview_pb)
                elif following:
                    preview_blocks.append(replace(block_pb, y=block_pb.y + delta))
                else:
                    preview_blocks.append(block_pb)
            preview_page = replace(page, blocks=tuple(preview_blocks))
        else:
            preview_page = replace(
                page,
                blocks=tuple(preview_pb if b is pb else b for b in page.blocks),
            )
        pages = list(self.tree.pages)
        pages[page_index] = preview_page
        preview_tree = replace(self.tree, pages=tuple(pages))
        self._text_preview_source = self.tree
        self._text_preview_tree = preview_tree
        self._text_preview_key = key
        layer.set_tree(preview_tree)

    def _offer_split_text_preview(
        self,
        page_index: int,
        page: Page,
        pb: PlacedBlock,
        head_block: Paragraph,
        tail_block: Paragraph,
        tail_lines: Sequence[LineBox],
        tail_text_len: int,
        origin_y: float,
    ) -> None:
        """Paint an Enter split's two paragraphs before the real pass installs.

        The typing preview replaces one block's lines in place. A split instead
        turns one painted block into a head and a new tail, so this preview only
        takes the case the old page can absorb without moving anything: the head
        is the page's LAST block, its new lines keep the old prefix geometry, and
        the tail fits below the old caret line. The head's old suffix lines are
        dropped and the tail is appended in their place; every earlier block and
        the page damage stay exact. All other splits fall back to the caret-only
        preview and the real pass.
        """
        layer = self.view.layer
        layer_tree = getattr(layer, "_tree", None)
        if layer_tree is None:
            return
        if self.tree.dims_rev is None or layer_tree.dims_rev is None:
            # PaintLayer.set_tree would scan every page for dimensions; 64k
            # pages must not pay that on the key path.
            return
        if layer_tree is not self.tree and layer_tree is not self._text_preview_tree:
            # A partial publish (or a windowed fill) owns the layer now.
            return
        if page_index in getattr(layer, "_filled", ()):
            return
        if not page.blocks or page.blocks[-1] is not pb:
            # A following block would have to move: let the real pass do it.
            return
        if pb.marker is not None or pb.toc is not None or pb.para_decor is not None:
            return
        if pb.first_line_index != 0:
            return
        if pb.image is not None or pb.shape is not None:
            return
        if not tail_lines:
            return
        if tail_block.style.indent_left_px != head_block.style.indent_left_px:
            return
        content_width = page.width_px - page.margin_px.left - page.margin_px.right
        head_width = content_width
        head_width -= float(head_block.style.indent_left_px)
        head_width -= float(head_block.style.indent_right_px or 0.0)
        tail_width = content_width
        tail_width -= float(tail_block.style.indent_left_px)
        tail_width -= float(tail_block.style.indent_right_px or 0.0)
        if head_width <= 0 or tail_width <= 0:
            return
        head_lines = self.engine.preview_lines(head_block, head_width)
        if not head_lines or len(head_lines) > len(pb.lines):
            return
        empty_head = not any(run.text for run in head_block.runs)
        if empty_head:
            # An empty head replaces the entire old paragraph, so the old
            # line geometry is irrelevant. Its single freshly measured line
            # and the tail origin are checked exactly below.
            if len(head_lines) != 1:
                return
        else:
            for old, new in zip(pb.lines, head_lines, strict=False):
                if old.y != new.y or old.height != new.height:
                    return
        head_bottom = pb.y + head_lines[-1].y + head_lines[-1].height
        if abs(head_bottom - origin_y) > 0.5:
            # The head's new last line and the caret line disagree; without an
            # exact seam the two previews would overlap or leave a gap.
            return
        tail_bottom = origin_y + tail_lines[-1].y + tail_lines[-1].height
        if tail_bottom > page.content_bottom_px:
            return  # the tail landed below this page; only the real pass knows
        head_text_len = sum(u16_len(run.text) for run in head_block.runs)
        key = (
            "split",
            head_block.id,
            head_block.revision,
            head_text_len,
            len(head_lines),
            head_width,
            tail_block.id,
            tail_block.revision,
            tail_text_len,
            len(tail_lines),
            tail_width,
        )
        if (
            self._text_preview_source is self.tree
            and self._text_preview_key == key
            and self._text_preview_tree is layer_tree
        ):
            return
        preview_head = replace(
            pb,
            lines=tuple(head_lines),
            text_len=head_text_len,
            hidden_ranges=hidden_run_ranges(head_block.runs),
        )
        preview_tail = PlacedBlock(
            block_id=tail_block.id,
            x=pb.x,
            y=origin_y,
            first_line_index=0,
            lines=tuple(tail_lines),
            text_len=tail_text_len,
            hidden_ranges=hidden_run_ranges(tail_block.runs),
        )
        preview_page = replace(
            page,
            blocks=tuple(
                preview_head if block_pb is pb else block_pb
                for block_pb in page.blocks
            )
            + (preview_tail,),
        )
        pages = list(self.tree.pages)
        pages[page_index] = preview_page
        preview_tree = replace(self.tree, pages=tuple(pages))
        self._text_preview_source = self.tree
        self._text_preview_tree = preview_tree
        self._text_preview_key = key
        layer.set_tree(preview_tree)

    def _drop_text_preview(self) -> None:
        """Forget the transient text preview reference (the tree is unchanged)."""
        self._text_preview_source = None
        self._text_preview_tree = None
        self._text_preview_key = None

    def _caret_of(
        self,
        pos: DocPosition,
        tree: LayoutTree | None = None,
        *,
        bounded: bool = False,
        materialize: bool = True,
    ) -> CaretRect | None:
        scope = self._scope_for(pos)
        # resolve against the tree that is actually on screen. The
        # partial-publish path calls this while ``self.tree`` is still the
        # OLD complete tree (it is replaced only at install); resolving
        # against ``self.tree`` put the caret at its pre-edit line end, one
        # character BEFORE the typed char (measured 8.95px behind at 100k
        # blocks). ``tree`` is the layer's current tree in that call.
        target = self.tree if tree is None else tree
        # reuse the last caret page even when the block id changed.
        # An Up/Down move lands on the same or an adjacent page, and
        # caret_rect_for_block validates the hint at (0,-1,1,-2,2) before it
        # trusts it, so a stale page can only cost the fallback scan, never a
        # wrong caret. A click far away misses and pays that scan once.
        hint = None if self._caret_page_hint is None else self._caret_page_hint[1]
        if scope is None:
            # the body caret only needs the block's own page. A
            # complete 64k-page tree would build the whole-tree merge here
            # (~16s at 1.7M blocks); page-local lookup is exact for a body
            # block and already used by the partial-publish path.
            rect = caret_rect_for_block(target, pos, hint, bounded=bounded)
        else:
            rect = geometry_caret_rect(target, pos, scope)
        if rect is None and scope is None and materialize and self._page_store is not None:
            # Windowed cache mount: the block's page may still be a
            # placeholder (no placed blocks to resolve against), which would
            # make a jump to it silently stay put. Fill pages until the
            # block's own appears, then re-resolve - the read is ~1ms per
            # page and this path only runs for a block NOT in the window.
            self._materialize_block_page(pos.block_id)
            # The fill REPLACES self.tree; ``target`` still names the old tree
            # (windowed mount path), so re-resolve against the live one.
            rect = (
                caret_rect_for_block(self.tree, pos, hint, bounded=bounded)
                if scope is None
                else geometry_caret_rect(self.tree, pos, scope)
            )
        if rect is not None:
            self._caret_page_hint = (pos.block_id, rect.page_index)
        return rect

    def _materialize_block_page(self, block_id: str) -> None:
        """Fill windowed placeholders until the page carrying ``block_id`` is real.

        Scans in page order: a filled page already searched clean in
        :meth:`_caret_of`, so only placeholders are read (~1ms each). A body
        block that exists in the doc is on some stored page, so the walk is
        bounded by the pages above it; band blocks never reach here (their
        caret rects resolve with a scope, which this does not touch).
        """
        if self._page_store is None or block_by_id(self.runtime.doc, block_id) is None:
            return
        for index, page in enumerate(self.tree.pages):
            if page.blocks:
                continue
            filled = self._materialize_page(index)
            if filled is not None and any(
                b.block_id == block_id for b in filled.blocks
            ):
                return

    def _scope_for(self, pos: DocPosition) -> BandScope | ShapeScope | None:
        """Resolve the layout scope for ``pos`` (active TextBox/Shape or header/footer band)."""
        if self._active_shape_text is not None:
            loc = locate_shape(self.runtime.doc, self._active_shape_text)
            if loc is not None and loc.block.text is not None:
                shape_ids = {b.id for b in loc.block.text.blocks}
                if pos.block_id in shape_ids:
                    return self._shape_scope()
        story = self._story
        if story is None:
            return None
        ids = {b.id for b in container_blocks(self.runtime.doc, story.band)}
        return story if pos.block_id in ids else None

    def _a11y_set_caret(self, block_id: str, offset: int) -> None:
        position = DocPosition(block_id=block_id, offset=offset)
        self.set_selection(DocSelection(anchor=position, focus=position))

    def _seam_ensure_visible(self, rect: Rect) -> None:
        self._note_seam("ensure_visible")
        self.view.layer.ensure_visible(cast(CaretRect, rect))

    def _seam_paint_remote_carets(self) -> None:
        """
        No collaborator channel exists yet, so the honest target is the paint
        layer's own (empty) remote-caret set.
        """
        self._note_seam("paint_remote_carets")
        self.view.layer.set_remote_carets(())

    def _seam_mirror_sync(self, state: EditorState) -> None:
        """
        The mirror drawer is not wired yet, so this records the call and
        stops; collaboration adds the document-mirror half.
        """
        self._note_seam("mirror_sync")

    def _seam_now(self) -> int:
        self._note_seam("now")
        return _now_ms()

    def _seam_refresh_review_decorations(self) -> None:
        self._note_seam("refresh_review_decorations")
        runtime = getattr(self, "runtime", None)
        if runtime is None:  # pre-bind firing from EditorRuntime.__init__
            return
        self.review_decorations = decorate(runtime.review, self.tree, None)
        self.view.layer.set_review_decorations(self.review_decorations)

    def _seam_refresh_decorations(self) -> None:
        self._note_seam("refresh_decorations")
        geo = DecorationGeometry(
            selection_rects=cast(
                Callable[[LayoutTree, DocSelection, Any], Sequence[Rect]],
                geometry_selection_rects,
            ),
            caret_rect=cast(
                Callable[[LayoutTree, DocPosition, Any], CaretRect | None],
                geometry_caret_rect,
            ),
        )
        resolved: ResolvedDecorations = resolve_decorations(
            (*self.decoration_specs, *self._proofing_specs), self.tree, None, geo
        )
        self.view.layer.set_decorations(resolved)

    def _refresh_proofing(self) -> None:
        from solidwriting.editor.proofing import load_dictionary, proofing_issues

        selection = self.runtime.selection
        paragraph = (
            self._edited_paragraph(selection.focus.block_id) if selection is not None else None
        )
        marks: list[DecorationSpec] = []
        if paragraph is not None and (self._proofing_spelling or self._proofing_grammar):
            if self._proofing_dictionary is None:
                self._proofing_dictionary = load_dictionary(
                    self.setting_value("sw-dictionaries-folder", ""),
                    self.setting_value("sw-proof-language", "en_US"),
                    self.setting_value("sw-dictionary-words", ""),
                )
            dictionary, available = self._proofing_dictionary
            issues = proofing_issues(
                text_of_runs(paragraph.runs)[:16_000], dictionary,
                spelling=available and self._proofing_spelling,
                grammar=self._proofing_grammar,
                ignore_uppercase=self.setting_value("sw-proof-ignore-uppercase", "on") == "on",
            )
            for issue in issues[:100]:
                marks.append(RangeDecoration(
                    type="underline",
                    range=DocSelection(
                        anchor=DocPosition(block_id=paragraph.id, offset=issue.start),
                        focus=DocPosition(block_id=paragraph.id, offset=issue.end),
                    ),
                    color="#d64545" if issue.kind == "spelling" else "#3977cb",
                ))
        resolved = tuple(marks)
        if resolved != self._proofing_specs:
            self._proofing_specs = resolved
            self._seam_refresh_decorations()

    def notify_change(self) -> None:
        """``set_char_style``'s caret path re-notifies the ribbon
        through this alias (``mirror.announce`` itself is deferred); it
        runs the same seam the runtime drives."""
        self._seam_notify_change()

    def _seam_notify_change(self) -> None:
        """Complete the fan-out: ``refresh_outline``/``refresh_bookmarks``/
        ``refresh_inspector``/``refresh_context_toolbars`` join the earlier
        members. The dev-only panel refresher has no host, so it stays out."""
        self._note_seam("notify_change")
        if self._proofing_spelling or self._proofing_grammar:
            self._proofing_timer.start()
        # ribbon enable predicates stay inline: the enable inventory is read
        # back within the same call by dispatch-style callers (the ribbon
        # sweep asserts it without running an event-loop turn). The rest is
        # deferred + coalesced (see _defer_seam_refreshes) - on_selection_
        # change runs right after this seam and rebuilt the same views a
        # second time inline per keystroke (refresh_ruler 3x/key,
        # refresh_minimal 2x/key on a 707-page doc).
        doc = self.runtime.doc
        was_dirty = self._doc_dirty
        review_dirty = (
            self._clean_review is not None
            and self.runtime.review is not self._clean_review
        )
        self._doc_dirty = doc is not self._clean_doc or review_dirty
        if was_dirty != self._doc_dirty:
            self.refresh_title_status()
        if self._doc_dirty:
            self._schedule_autosave_if_ready()
        self._note_wc_edit()
        if doc is not self._wc_doc or not self._in_key:
            # The status walk stays SYNCHRONOUS for edits outside a keystroke
            # (replace-all / ribbon callers read the counter right after this
            # seam). During a keystroke the delta above already made the label
            # exact, so the deferred refresh (see _defer_seam_refreshes) paints
            # it a turn later and the counter not sits between a key and
            # its frame. During a cold install (or an in-flight cold scan) even
            # this sync path chunks the huge count instead of blocking the
            # first paint.
            self.refresh_status(
                cold_open=not self._layout_complete or self._wc_scan_doc is not None
            )
        # Update rulers immediately whenever the caret jumps to another page
        # (e.g., clicking from page 2 to page 3 in 2-page layout); keep same-page
        # typing deferred for keystroke latency.
        caret_rect_now = self._last_caret_rect
        if (
            self._last_ruler_page is not None
            and caret_rect_now is not None
            and caret_rect_now.page_index != self._last_ruler_page
        ):
            self.refresh_ruler()
            self.refresh_vruler()
        self._defer_seam_refreshes()
        if self._ribbon_ctl is not None:
            self._ribbon_ctl.sync_toolbar()  
        # View-only panes: deferred + coalesced (see _defer_pane_refreshes) -
        # the inline rebuilds were ~100ms of the keystroke fan-out on a large
        # document and nothing reads them back within the same call.
        self._defer_pane_refreshes()
        # Deferred and coalesced, not the synchronous refresh: after_mutation
        # runs on_selection_change right after this seam (which schedules the
        # same refresh), so the direct call was a second full pick+reposition
        # per keystroke (~40ms on large docs).
        self.schedule_context_toolbars()

    def _seam_on_selection_change(self, selection: DocSelection | None) -> None:
        self._note_seam("on_selection_change")
        if self._proofing_spelling or self._proofing_grammar:
            self._proofing_timer.start()
        if self._paste_reveal is not None and (
            selection is None
            or not selection.is_collapsed
            or selection.focus != self._paste_reveal[0]
        ):
            self._paste_reveal = None
        # ruler/vruler/status/minimal share the notify seam's coalescer (see
        # _defer_seam_refreshes) - this seam would rebuild them inline too,
        # back-to-back with notify_change on every keystroke.
        # Update rulers immediately whenever the caret jumps to another page
        # (e.g., clicking from page 2 to page 3 in 2-page layout); keep same-page
        # typing deferred for keystroke latency.
        caret_rect_now = self._last_caret_rect
        if (
            self._last_ruler_page is not None
            and caret_rect_now is not None
            and caret_rect_now.page_index != self._last_ruler_page
        ):
            self.refresh_ruler()
            self.refresh_vruler()
        self._defer_seam_refreshes()
        self.schedule_context_toolbars()  
        self._defer_pane_refreshes()  # inspector (coalesced, view-only)
        if not self._torn_down and self.view.hasFocus():
            im = QGuiApplication.inputMethod()
            if im is not None:
                im.update(Qt.InputMethodQuery.ImQueryInput)
        if self._mini_toolbar_on_selection and selection is not None and not selection.is_collapsed:
            self._show_selection_toolbar(selection)

    def _show_selection_toolbar(self, selection: DocSelection) -> None:
        from solidwriting.ui.mini_toolbar import show_mini_toolbar

        if self.runtime.mode != "edit" or QApplication.activePopupWidget() is not None:
            return
        caret = cast(CaretRect | None, self._seam_caret_rect(selection.focus))
        if caret is None:
            return
        point = self._page_to_viewport_xy(caret.page_index, caret.x, caret.y)
        if point is None:
            return
        x, y = point
        viewport = self.view.viewport()
        local = QPoint(round(x), round(y))
        if viewport.rect().contains(local):
            global_point = viewport.mapToGlobal(local)
            show_mini_toolbar(self, global_point.x(), global_point.y(), theme=self.theme_name)

    def _seam_notify_review_changed(self, review: ReviewLayer) -> None:
        self._note_seam("notify_review_changed")
        self.emit_event("reviewChanged", review)
        self.refresh_review()  # Keep review overlays in sync.
        was_dirty = self._doc_dirty
        review_dirty = (
            self._clean_review is not None and review is not self._clean_review
        )
        self._doc_dirty = self._doc_dirty or review_dirty
        if was_dirty != self._doc_dirty:
            self.refresh_title_status()
        if self._doc_dirty:
            self._schedule_autosave_if_ready()

    def _seam_on_mode_changed(self, mode: EditMode) -> None:
        self._note_seam("on_mode_changed")
        self.sync_mode()
        self.emit_event("modeChanged", mode)

    def _seam_ordered_selection_range(
        self, selection: DocSelection
    ) -> tuple[DocPosition, DocPosition] | None:
        self._note_seam("ordered_selection_range")
        if selection.is_collapsed:
            return None
        cmp = compare_positions(self.tree, selection.anchor, selection.focus, None)
        if cmp <= 0:
            return (selection.anchor, selection.focus)
        return (selection.focus, selection.anchor)

    # ------------------------------------------------------------------
    # clipboard
    # ------------------------------------------------------------------

    def clipboard_payload(self) -> ClipboardFlavors | None:
        """
        A rectangular cell selection serializes as an HTML table plus
        tab-separated text; a selected object serializes as a whole-block
        payload; otherwise the ordered text range of the story's paragraphs.
        ``None`` when there is nothing to put on the clipboard.
        """
        cell = self.runtime.cell_selection
        if cell is not None:
            found = find_table_by_id(self.runtime.doc, cell.table_id)
            if found is None:
                return None
            return table_rect_to_clipboard(
                found.table,
                GridRect(
                    r0=cell.anchor.row,
                    c0=cell.anchor.col,
                    r1=cell.focus.row,
                    c1=cell.focus.col,
                ),
            )
        if self.has_selected_object():
            from solidwriting.input.clipboard import BlockFragment, ClipboardContent

            doc = self.runtime.doc
            selected_ids = list(self.all_selected_object_ids())
            obj_blocks: list[Block] = []
            alt_parts: list[str] = []
            for oid in selected_ids:
                img_loc = locate_image(doc, oid)
                if img_loc is not None:
                    obj_blocks.append(img_loc.image)
                    if img_loc.image.alt_text:
                        alt_parts.append(img_loc.image.alt_text)
                    continue
                shp_loc = locate_shape(doc, oid)
                if shp_loc is not None:
                    obj_blocks.append(shp_loc.block)
                    if shp_loc.block.alt_text:
                        alt_parts.append(shp_loc.block.alt_text)
            if obj_blocks:
                return ClipboardFlavors(
                    html="",
                    text="\n".join(alt_parts),
                    content=ClipboardContent(
                        blocks=BlockFragment(blocks=tuple(obj_blocks)),
                        fragment=None,
                    ),
                )
        selection = self.runtime.selection
        if selection is None or selection.is_collapsed:
            return None
        document = self.runtime.doc
        snapped = _copy_range(document, selection.anchor, selection.focus)
        if snapped is None:
            return None
        return clipboard_payload_for(document, snapped[0], snapped[1])

    def copy(self) -> bool:
        """Put the selection on the clipboard.
        ~3.8s of serialization on the UI thread, freezing every frame in
        between. Above ``COPY_ASYNC_MIN_BLOCKS`` the flavors are built on a
        daemon thread and the UI thread only writes them to the clipboard
        (:meth:`_poll_async_copy`). Small documents keep the exact synchronous
        contract."""
        if self._start_async_copy():
            return True
        return self._write_clipboard()

    def _start_async_copy(self) -> bool:
        """Serialize the selection off the UI thread. ``False`` = do it here."""
        if self._copy_thread is not None:
            # Re-issued before the previous serialization landed: wait for it
            # so the newest selection is the one written last.
            self._finish_async_copy(wait=True)
        if self.runtime.cell_selection is not None:
            return False  # a table rect is small; keep the exact sync path
        doc = self.runtime.doc
        if len(doc.blocks) < COPY_ASYNC_MIN_BLOCKS:
            return False
        selection = self.runtime.selection
        if selection is None or selection.is_collapsed:
            return False
        # The worker orders and snaps the range itself: doing it here would
        # put a doc-order pass (or, worse, the whole-tree geometry merge the
        # old `_seam_ordered_selection_range` paid) back on the UI thread.
        frm, to = selection.anchor, selection.focus
        done = threading.Event()
        self._copy_done = done
        self._copy_result = None
        self._copy_content = None
        self._copy_unsupported = False
        gui_thread = self.thread()

        def work() -> None:
            mime: QMimeData | None = None
            try:
                snapped = _copy_range(doc, frm, to)
                if snapped is not None:
                    payload = clipboard_payload_for(doc, snapped[0], snapped[1])
                else:
                    payload = None
                if payload is not None:
                    # QMimeData's setters copy the huge strings. Keep that
                    # work off the UI thread, then move the ordinary populated
                    # QObject to the GUI thread before QClipboard takes it.
                    # The block payload token is added at write time, on the
                    # GUI thread (:meth:`_finish_async_copy`).
                    mime = QMimeData()
                    mime.setHtml(payload.html)
                    mime.setText(payload.text)
                    with self._copy_lock:
                        if not self._torn_down:
                            mime.moveToThread(gui_thread)
                            self._copy_result = mime
                            self._copy_content = payload.content
                            # The editor now owns the moved wrapper; if teardown
                            # already started, leave it worker-affine instead.
                            mime = None
            except UnsupportedClipboardContent:
                with self._copy_lock:
                    if not self._torn_down:
                        self._copy_unsupported = True
            except Exception:  # noqa: BLE001 - a copy must never kill the app
                _log.exception("clipboard serialization failed")
            finally:
                done.set()

        thread = threading.Thread(target=work, name="sw-copy", daemon=True)
        self._copy_thread = thread
        thread.start()
        self.flash_status("Copying…", ms=60_000)
        self._copy_timer.start(COPY_POLL_MS)
        return True

    def _poll_async_copy(self) -> None:
        done = self._copy_done
        if done is None or self._copy_thread is None:
            return
        if not done.is_set():
            self._copy_timer.start(COPY_POLL_MS)
            return
        self._finish_async_copy()

    def _finish_async_copy(self, *, wait: bool = False) -> None:
        """Write a finished background copy to the clipboard (UI thread).

        ``wait`` blocks until the serializer is done - paste/cut need the
        clipboard populated before they read it, and a re-issued copy needs
        the previous write ordered before its own.
        """
        done = self._copy_done
        if done is None or self._copy_thread is None:
            return
        if wait:
            done.wait()
        self._copy_timer.stop()
        with self._copy_lock:
            self._copy_thread = None
            mime = self._copy_result
            content = self._copy_content
            unsupported = self._copy_unsupported
            self._copy_done = None
            self._copy_result = None
            self._copy_content = None
            self._copy_unsupported = False
        if self._torn_down:
            return
        if mime is None:
            if unsupported:
                # Only reached if a future flavor refuses serialization; an
                # inline image now travels in the block payload instead.
                self.flash_status("This selection cannot be copied.", ms=3000)
            else:
                self._clear_flash()
            return
        if content is not None:
            attach_content(mime, content)
        QApplication.clipboard().setMimeData(mime)
        self.flash_status("Copied", ms=1200)

    def _write_clipboard(self) -> bool:
        """Put the selection flavors on the system clipboard.

        ``False`` when nothing could be set.
        """
        try:
            payload = self.clipboard_payload()
        except UnsupportedClipboardContent:
            # Nothing was written, so a cut or copy reports failure and leaves
            # the document alone. Inline images not land here: they ride
            # in the in-process block payload with only the HTML flavor dropped.
            self.flash_status("This selection cannot be copied.", ms=3000)
            return False
        if payload is None:
            return False
        write_clipboard_flavors(QApplication.clipboard(), payload)
        return True

    def cut(self) -> bool:
        """Cut selected object, table cells, or text after writing to the clipboard."""
        if self.has_selected_object():
            self._write_clipboard()
            self.delete_selected_object()
            return True
        self._finish_async_copy(wait=True)
        if not self._write_clipboard():
            return False
        if self.runtime.cell_selection is not None:
            from solidwriting.editor.commands import clear_cell_contents_cmd

            self.runtime.dispatch(clear_cell_contents_cmd())
            return True
        self.runtime.dispatch(delete_backward())
        return True

    def _cut_from_chord(self) -> bool:
        return self.cut()

    def paste(self) -> bool:
        if self._sdt_blocks_edit():
            return False
        self._paste_reveal = None
        selection = self.runtime.selection
        visible = False
        if selection is not None:
            rect = self._seam_caret_rect(selection.focus)
            if rect is not None:
                point = self.view.layer.caret_to_container(cast(CaretRect, rect))
                if point is not None:
                    visible = self.view.viewport().rect().contains(
                        self.view.mapFromScene(QPointF(*point))
                    )
        result = self._paste_from_clipboard()
        if result and visible and self._async_reflow and self.runtime.selection is not None:
            self._paste_reveal = (
                self.runtime.selection.focus,
                self.view.verticalScrollBar().value(),
                self.view.horizontalScrollBar().value(),
            )
        return result

    def _paste_from_clipboard(self) -> bool:
        self._finish_async_copy(wait=True)
        clipboard = QApplication.clipboard()
        content = read_clipboard_content(clipboard)
        if content is not None:
            # A copy made by this process carries whole blocks. Splicing them
            # keeps tables, images, shapes and equations and is one document
            # edit; the paragraph fragment is only the fallback for the shapes
            # the splice declines (bookmarks, footnote markers, a table cell).
            if content.blocks is not None:
                trn = insert_block_fragment(content.blocks)(self.runtime.state())
                if trn is not None:
                    self.runtime.commit(trn)
                    return True
            if content.fragment is not None:
                with diag.timed(
                    "paste_fragment",
                    slow_ms=100,
                    blocks=len(self.runtime.doc.blocks),
                ):
                    self.runtime.dispatch(insert_fragment(content.fragment))
                return True
        fragment = read_clipboard_fragment(clipboard)
        if fragment is not None:
            with diag.timed(
                "paste_fragment",
                slow_ms=100,
                blocks=len(self.runtime.doc.blocks),
            ):
                self.runtime.dispatch(insert_fragment(fragment))
            return True
        payload = read_clipboard_payload(clipboard)
        if payload.text:
            self._paste_text(payload.text)
            return True
        # Paste external clipboard image (screenshots, browser copy-image, etc.)
        mime = clipboard.mimeData() if clipboard is not None else None
        if mime is not None and mime.hasImage():
            qimg = clipboard.image()
            if not qimg.isNull():
                from PySide6.QtCore import QBuffer, QIODevice

                buf = QBuffer()
                if buf.open(QIODevice.OpenModeFlag.WriteOnly) and qimg.save(buf, b"PNG"):
                    png_bytes = bytes(buf.data().data())
                    self._paste_image_bytes(
                        png_bytes,
                        "image/png",
                        float(qimg.width()),
                        float(qimg.height()),
                    )
                    return True
        return False

    def _paste_image_bytes(
        self, raw: bytes, mime_type: str, nat_w: float, nat_h: float
    ) -> None:
        """Register pasted clipboard image bytes and insert an ImageBlock at caret."""
        from hashlib import sha256

        from solidwriting.editor.commands import insert_image

        del mime_type
        w = max(24.0, min(520.0, nat_w))
        h = max(24.0, nat_h * (w / max(1.0, nat_w)))
        media_id = sha256(raw).hexdigest()
        src = f"sw-media:{media_id}"
        register_image(src, raw)
        self.runtime.dispatch(insert_image(src, w, h, media_id))

    def _on_paste(self, payload: PastePayload) -> None:
        if payload.html:
            fragment = html_to_fragment(payload.html)
            if fragment is not None:
                with diag.timed(
                    "paste_fragment",
                    slow_ms=100,
                    blocks=len(self.runtime.doc.blocks),
                ):
                    self.runtime.dispatch(insert_fragment(fragment))
                return
        if not payload.text:
            return
        self._paste_text(payload.text)

    def _paste_text(self, text: str) -> None:
        with diag.timed(
            "paste_text",
            slow_ms=100,
            chars=len(text),
            blocks=len(self.runtime.doc.blocks),
        ):
            self._paste_text_impl(text)

    def _paste_text_impl(self, text: str) -> None:
        """
        Plain-text paste. Multi-line text becomes a fragment and is spliced by a
        single dispatch (one transaction, one relayout, one undo step) - the old
        per-line dispatch loop relaid out the whole document once per line,
        which froze the app on a paste of thousands of lines.
        """
        fragment = text_to_fragment(text)
        if fragment.inline:
            self.runtime.dispatch(insert_text(fragment.blocks[0].runs[0].text, "paste"))
            return
        sel = self.runtime.selection
        if sel is not None and is_in_cell(self.runtime.doc, sel.focus.block_id):
            # Multi-paragraph paste inside a cell needs the op chain (splits).
            parts = text.split("\n")
            self.runtime.dispatch(insert_text(parts[0], "paste"))
            for part in parts[1:]:
                self.runtime.dispatch(split_paragraph())
                if part:
                    self.runtime.dispatch(insert_text(part, "paste"))
            return
        self.runtime.dispatch(insert_fragment(fragment))

    def _on_delete_selection(self) -> None:
        self.runtime.dispatch(delete_backward())

    def _tab_in_table(self, backward: bool) -> bool:
        """
        Lists win first: Tab with a collapsed caret at offset 0 of a list
        paragraph demotes/promotes the list level (``changeListLevel``) - the
        missing half that made multilevel lists "stay at the first depth".
        Otherwise the caret walks the flat cell order of its table: Shift+Tab
        in the first cell stays put (OOXML), Tab in the last cell appends a row
        below and moves into it, and the target cell's whole content ends up
        selected.
        """
        selection = self.runtime.selection
        if selection is None:
            return False
        # Lists win: Tab at the START of a list paragraph changes its level.
        if selection.is_collapsed and selection.focus.offset == 0:
            blk = block_by_id(self.runtime.doc, selection.focus.block_id)
            if blk is not None and blk.kind == "paragraph" and blk.style.list is not None:
                self.runtime.dispatch(change_list_level(-1 if backward else 1))
                return True
        loc = locate_paragraph(self.runtime.doc, selection.focus.block_id)
        if loc is None or loc.kind != "cell":
            return False
        table = container_list_of(self.runtime.doc, loc.where)[loc.bi]
        if table.kind != "table":
            return False  # casts blindly; the union narrows here instead
        flat: list[tuple[int, int]] = []
        for ri, row in enumerate(table.rows):
            for ci in range(len(row.cells)):
                flat.append((ri, ci))
        pos = next(
            (i for i, (ri, ci) in enumerate(flat) if ri == loc.ri and ci == loc.ci),
            -1,  # absent (cannot happen: the caret is in a real cell)
        )
        target = pos + (-1 if backward else 1)
        if target < 0:
            return True  # Shift+Tab in the first cell: stay (OOXML)
        if target >= len(flat):
            # Tab in the last cell appends a row and moves into it (OOXML behavior).
            self.runtime.dispatch(insert_table_row_cmd("below"))
            return True
        cell = table.rows[flat[target][0]].cells[flat[target][1]]
        paras = [cast(Paragraph, b) for b in cell.blocks if b.kind == "paragraph"]
        if not paras:
            return True  # image-only cell: consume Tab, nowhere to caret
        first, last = paras[0], paras[-1]
        # OOXML selects the target cell's content.
        self.set_selection(
            DocSelection(
                anchor=DocPosition(block_id=first.id, offset=0),
                focus=DocPosition(
                    block_id=last.id,
                    offset=u16_len(text_of_runs(last.runs)),
                ),
            )
        )
        return True

    # ------------------------------------------------------------------
    # format painter
    # ------------------------------------------------------------------

    def cancel_format_painter(self) -> None:
        self._painter_style = None
        self.painter_armed = False
        if self._torn_down:
            return
        self._container.set_cursor("text")

    def arm_format_painter(self, sticky: bool) -> None:
        """Capture the run style at the caret plus the paragraph's props for the next
        mouse-up gesture. Pressing the button again disarms."""
        if self.readonly:
            return  # view-only: the painter would only ever apply no-op edits
        if self.painter_armed:
            self.cancel_format_painter()
            return
        selection = self.runtime.selection
        if selection is None:
            return
        block = block_by_id(self.runtime.doc, selection.focus.block_id)
        char = (
            style_at_runs(block.runs, selection.focus.offset) if block is not None else None
        )
        if block is None or char is None:
            return
        para = _style_spread(block.style)
        para.pop("named_style", None)
        para.pop("list", None)
        self._painter_style = (_style_spread(char), para, sticky)
        self.painter_armed = True
        self._container.set_cursor("copy")
        # Arming runs in the toolbar button's click (after its mouseup), so the
        # next mouse-up IS the user's apply gesture - no skip needed.

    def _apply_format_painter(self) -> None:
        """Apply the captured format once.

        A non-empty selection gets both character and paragraph properties; a
        bare click gets paragraph properties only, as OOXML does. A non-sticky
        painter disarms after one use.
        """
        captured = self._painter_style
        if captured is None or self.runtime.selection is None:
            return
        char, para, sticky = captured
        # Read the live selection after the mouse-up landed.
        if not self.runtime.selection.is_collapsed:
            self.runtime.dispatch(set_char_style(char))
        self.runtime.dispatch(set_para_props(para))
        if not sticky:
            self.cancel_format_painter()

    # ------------------------------------------------------------------
    # object selection: frame, multi-select, nudge, crop, delete
    # ------------------------------------------------------------------

    def _frame_pointer_event(
        self, x: float, y: float, shift: bool, handle: str | None = None
    ) -> FramePointerEvent:
        return FramePointerEvent(
            client_x=x, client_y=y, shift_key=shift, pointer_id=0, handle=handle
        )

    def _seam_exit_crop_session(self) -> None:
        self._note_seam("exit_crop_session")
        if self.object_frame.is_cropping():
            self._exit_crop_mode(True)

    def _content_width(self) -> float:
        section = self.runtime.doc.section
        return section.page_width_px - section.margin_px.left - section.margin_px.right

    def refresh_object_frame(self) -> None:
        """
        No selection (or a selection whose rect vanished in a relayout) hides
        the frame; a live crop session re-pins its overlay instead; images,
        equations and shapes each raise the frame with their own ``maxWidth``,
        anchor edge, ghost bitmap and rotation, and any other selectable block
        gets the plain non-resizable box (``resizable=false``).
        """
        self._note_seam("refresh_object_frame")
        selected = self._selected_object
        if selected is None:
            if self.object_frame.is_cropping():
                self._exit_crop_mode(False)  # selection gone - drop crop, no commit
            self.object_frame.hide()
            self._hide_object_position_overlays()
            return
        rect = object_rect(self.tree, selected)
        if rect is None:
            if self.object_frame.is_cropping():
                self._exit_crop_mode(False)
            self._selected_object = None
            self.object_frame.hide()
            self._hide_object_position_overlays()
            return
        if self.object_frame.is_cropping():
            self.object_frame.refresh_crop(rect)
            return
        doc = self.runtime.doc
        # locate_image (not doc.blocks) so in-cell images resolve too.
        img_loc = locate_image(doc, selected)
        if img_loc is not None:
            img = img_loc.image
            max_width = doc.section.page_width_px if img.anchor else self._content_width()
            # In-flow objects re-align on resize, so the frame holds the edge
            # their ``align`` keeps fixed; anchored ones are offset-positioned
            # and keep their left edge.
            self.object_frame.show(
                rect,
                max_width,
                img.src,
                "left" if img.anchor else img.align,
                True,
                True,
                img.rotation or 0,
            )
            self.object_frame.set_accessible_name(None)  # shape-scoped naming only
            self._sync_object_position_overlays(selected, rect)
            return
        eq_loc = locate_equation(doc, selected)
        if eq_loc is not None:
            eq = eq_loc.block
            self.object_frame.show(
                rect,
                self._content_width(),
                None,
                eq.align or "center",
                True,
            )
            self.object_frame.set_accessible_name(None)
            return
        shp_loc = locate_shape(doc, selected)
        if shp_loc is not None:
            shp = shp_loc.block
            max_width = doc.section.page_width_px if shp.anchor else self._content_width()
            self.object_frame.show(
                rect,
                max_width,
                None,
                "left" if shp.anchor else shp.align,
                True,
                True,
                shp.rotation or 0,
            )
            # The frame carries the shape's accessible name so it is a named
            # node in the a11y tree, not an anonymous box.
            self.object_frame.set_accessible_name(shape_accessible_name(shp))
            self._sync_object_position_overlays(selected, rect)
            return
        # Any other selectable object is selectable but NOT resizable.
        self.object_frame.show(rect, self._content_width(), None, "left", False)
        self.object_frame.set_accessible_name(None)

    def refresh_multi_select_overlay(self) -> None:
        """Every pooled outline is hidden first, then one is re-shown per
        co-selected shape."""
        self._note_seam("refresh_multi_select_overlay")
        overlay = self.co_select_overlay
        overlay.hide_all()
        for index, block_id in enumerate(self._co_selected):
            rect = object_rect(self.tree, block_id)
            if rect is None:
                continue
            overlay.place(index, rect, self.object_frame_view.page_host(rect.page_index))

    def set_primary_object(self, block_id: str | None) -> None:
        """
        The shared core of ``select_object`` and the F5 toggle: it never
        touches the co-selected set. Selecting an object clears the text
        selection (matching OOXML, where object and text selection are
        exclusive), and both directions refresh, because deselecting has to
        tear the chrome down too.
        """
        # View-only: never raise the frame; clearing (None) still runs so a
        # stale frame can be torn down.
        if self.readonly and block_id is not None:
            return
        if self.object_frame.is_cropping() and block_id != self._selected_object:
            self._exit_crop_mode(True)  # changing the selection commits any crop
        if block_id == self._selected_object:
            if block_id is not None:
                self.refresh_object_frame()
            return
        # Selecting a (different) object leaves any text-box editing session
        # (selecting another object clears the active text-box session).
        if block_id != self._active_shape_text:
            self._active_shape_text = None
        self._selected_object = block_id
        if block_id is not None:
            # object selection replaces the text selection
            self.runtime.selection = None
        self._seam_refresh_selection_visuals(self.runtime.state())
        self.refresh_object_frame()
        # Speak the newly-selected shape (label + text) - shapes are
        # canvas-painted and otherwise announce nothing.
        if block_id is not None:
            shp_loc = locate_shape(self.runtime.doc, block_id)
            if shp_loc is not None:
                announce_politely(self.view, describe_shape_selected(shp_loc.block))
        self.notify_change()  # object selection drives the floating toolbar

    # shape text box session

    def _shape_has_text(self, block_id: str) -> bool:
        """Only a top-level shape's text box is editable; a cell-nested one has no
        caret-geometry scope."""
        loc = locate_shape(self.runtime.doc, block_id)
        return (
            loc is not None
            and loc.kind == "top"
            and loc.block.text is not None
            and len(loc.block.text.blocks) > 0
        )

    def _enter_shape_text(self, block_id: str, pos: DocPosition) -> bool:
        """Leave object mode, mark the text box active before setting the selection
        (so caret geometry scopes through the box), place the caret and focus
        the canvas proxy."""
        if self.runtime.mode == "view":
            return False  # editing-only
        if not self._shape_has_text(block_id):
            return False
        self.select_object(None)  # also clears any prior text-box session
        self._active_shape_text = block_id  # BEFORE set_selection
        self.set_selection(DocSelection(anchor=pos, focus=pos))
        rect = object_rect(self.tree, block_id)
        frame_view = getattr(self, "object_frame_view", None)
        frame = getattr(self, "object_frame", None)
        if rect is not None and frame_view is not None and frame is not None:
            loc = locate_shape(self.runtime.doc, block_id)
            rot = float(loc.block.rotation or 0.0) if loc is not None else 0.0
            frame_view.set_editing(True)
            frame.show(rect, max(rect.width, 600.0), "left", rot, False)
        self.view.viewport().setFocus()
        return True

    def _exit_shape_text(self, to_object: bool) -> None:
        """Leave shape text editing. Escape (``to_object``) returns to selecting the
        shape; a click-away just ends the session so the next body caret lands
        normally."""
        shape_id = self._active_shape_text
        if shape_id is None:
            return
        self._active_shape_text = None
        frame_view = getattr(self, "object_frame_view", None)
        frame = getattr(self, "object_frame", None)
        if frame_view is not None:
            frame_view.set_editing(False)
        if frame is not None:
            frame.hide()
        if to_object:
            self.set_selection(None)
            self.select_object(shape_id)
        else:
            self._seam_refresh_selection_visuals(self.runtime.state())

    def _enter_selected_shape_text(self) -> bool:
        """Enter text editing on the selected shape."""
        selected = self._selected_object
        if selected is None:
            return False
        loc = locate_shape(self.runtime.doc, selected)
        first = (
            loc.block.text.blocks[0]
            if loc is not None
            and loc.kind == "top"
            and loc.block.text is not None
            and loc.block.text.blocks
            else None
        )
        if first is None:
            return False
        return self._enter_shape_text(selected, DocPosition(block_id=first.id, offset=0))

    def _start_shape_text(self, block_id: str) -> bool:
        if self.runtime.mode == "view":
            return False
        loc = locate_shape(self.runtime.doc, block_id)
        if loc is None or loc.kind != "top":
            return False
        if loc.block.chart is not None:
            self.select_object(block_id)
            if self._ribbon_ctl is not None:
                self._ribbon_ctl._open_chart_data_dialog()
            return True
        if loc.block.diagram is not None:
            self.select_object(block_id)
            if self._ribbon_ctl is not None:
                self._ribbon_ctl._open_diagram_text_pane()
            return True
        existing = (
            loc.block.text.blocks[0]
            if loc.block.text is not None and loc.block.text.blocks
            else None
        )
        if existing is not None:
            return self._enter_shape_text(
                block_id, DocPosition(block_id=existing.id, offset=0)
            )
        para_id = fresh_block_id()
        self.runtime.dispatch(add_shape_text(block_id, para_id))
        return self._enter_shape_text(
            block_id, DocPosition(block_id=para_id, offset=0)
        )

    def _shape_scope(self) -> ShapeScope | None:
        """Geometry scope for the active shape text box, or ``None`` when inactive."""
        sid = self._active_shape_text
        if sid is None:
            return None
        page_index = 0
        for page in self.tree.pages:
            if any(
                b.block_id == sid and getattr(b, "shape", None) is not None
                for b in page.blocks
            ):
                page_index = page.index
                break
        return ShapeScope(shape=sid, page_index=page_index)

    def _shape_text_paragraphs(self, block_id: str) -> tuple[Paragraph, ...]:
        """Return the shape's body paragraphs."""
        loc = locate_shape(self.runtime.doc, block_id)
        if loc is None or loc.kind != "top" or loc.block.text is None:
            return ()
        return tuple(loc.block.text.blocks)

    def select_object(self, block_id: str | None) -> None:
        """Select one object as the primary selection, collapsing any multi-select."""
        if self._co_selected:
            self._co_selected = []
            self.refresh_multi_select_overlay()
        self.set_primary_object(block_id)
        self.schedule_context_toolbars()
        self._sync_object_overlays()

    def all_selected_object_ids(self) -> list[str]:
        if self._selected_object is not None:
            return [*self._co_selected, self._selected_object]
        return list(self._co_selected)

    def selected_shape_ids(self) -> list[str]:
        doc = self.runtime.doc
        return [i for i in self.all_selected_object_ids() if locate_shape(doc, i)]

    def can_group_selection(self) -> bool:
        return len(self.selected_shape_ids()) >= 2

    def selected_is_group(self) -> bool:
        selected = self._selected_object
        if selected is None:
            return False
        shp_loc = locate_shape(self.runtime.doc, selected)
        return shp_loc is not None and shp_loc.block.group is not None

    def selected_is_image(self) -> bool:
        return self._selected_object is not None and locate_image(
            self.runtime.doc, self._selected_object
        ) is not None

    def _refresh_sdt_adornments(self, state: EditorState) -> None:
        """Paint bounding boxes and title tabs for active Content Controls on the canvas."""
        from solidwriting.editor.commands import sdt_stack_at_position
        from solidwriting.layout.geometry import selection_rects
        from solidwriting.ui.paint_layer import AdornLayer
        from solidwriting.ui.sdt_inspector import SDT_TYPE_LABEL

        doc = state.doc
        sel = state.selection
        if not doc.sdts or sel is None:
            self.view.layer.set_sdt_adornment(None)
            return
        stack = sdt_stack_at_position(doc, sel.focus)
        if not stack:
            self.view.layer.set_sdt_adornment(None)
            return
        scope = self._scope_for(sel.focus)
        layers: list[AdornLayer] = []
        for sdt_id in stack:
            props = doc.sdts.get(sdt_id)
            if props is None:
                continue
            ranges = find_sdt_ranges(doc, sdt_id)
            rects: list[Rect] = []
            for rng in ranges:
                s_pos = DocPosition(block_id=rng.block_id, offset=rng.start)
                e_pos = DocPosition(block_id=rng.block_id, offset=rng.end)
                rects.extend(
                    selection_rects(
                        self.tree, DocSelection(anchor=s_pos, focus=e_pos), scope
                    )
                )
            if rects:
                label = props.alias or SDT_TYPE_LABEL.get(props.type, "Control")
                layers.append(AdornLayer(rects=tuple(rects), label=label))
        self.view.layer.set_sdt_adornment(tuple(layers) if layers else None)

    def selected_is_shape(self) -> bool:
        if self._selected_object is not None:
            return locate_shape(self.runtime.doc, self._selected_object) is not None
        if self._active_shape_text is not None:
            return locate_shape(self.runtime.doc, self._active_shape_text) is not None
        return False

    def has_selected_object(self) -> bool:
        return self._selected_object is not None

    def selected_object_id(self) -> str | None:
        return self._selected_object

    def toggle_object_selection(self, block_id: str) -> None:
        """Toggle a shape in or out of the multi-select (Shift/Ctrl-click).

        A non-shape falls back to a plain single selection. The most recently
        toggled shape becomes primary so it keeps the resize and rotate frame.
        """
        doc = self.runtime.doc
        if locate_shape(doc, block_id) is None:
            self.select_object(block_id)
            return
        selected = set(self.all_selected_object_ids())
        if block_id in selected:
            if block_id == self._selected_object:
                # Deselect it; promote the LAST co-selected shape, if any.
                promote = self._co_selected[-1] if self._co_selected else None
                self._co_selected = [
                    i for i in self._co_selected if i != promote
                ]
                self.set_primary_object(promote)
            else:
                self._co_selected = [i for i in self._co_selected if i != block_id]
        else:
            # Add it as the new primary; demote the current primary into the set.
            if self._selected_object is not None and locate_shape(
                doc, self._selected_object
            ):
                self._co_selected = [*self._co_selected, self._selected_object]
            self.set_primary_object(block_id)
        self.refresh_multi_select_overlay()
        self.notify_change()

    def delete_selected_object(self) -> None:
        """
        F5 multi-select EVERY selected shape is deleted, not just the primary."""
        if self._selected_object is None:
            return
        # Snapshot the full selection before clearing it (self.select_object clears both).
        ids = self.all_selected_object_ids()
        self.select_object(None)
        for block_id in ids:
            self.runtime.dispatch(
                delete_image(block_id)
                if locate_image(self.runtime.doc, block_id) is not None
                else remove_block_object(block_id)
            )

    def cycle_object_focus(self, backward: bool) -> bool:
        """
        Wraps through every selectable object in document order; from nothing
        selected, forward starts at the first and backward at the last. The
        target is scrolled into view. ``False`` only for a read-only shell or
        a document with no objects (so the caller lets the key through).
        """
        if self.readonly:
            return False
        ids = list_selectable_objects(self.tree)
        if not ids:
            return False
        current = self._selected_object
        cur = ids.index(current) if current is not None and current in ids else -1
        if cur < 0:
            nxt = len(ids) - 1 if backward else 0
        else:
            nxt = (cur + (-1 if backward else 1)) % len(ids)
        block_id = ids[nxt]
        self.select_object(block_id)
        rect = object_rect(self.tree, block_id)
        if rect is not None:
            self.view.layer.ensure_visible(
                CaretRect(
                    page_index=rect.page_index,
                    x=rect.x,
                    y=rect.y,
                    height=rect.height,
                ),
                "center",
            )
        return True

    def nudge_selected_object(self, dx_px: float, dy_px: float) -> bool:
        """ANCHORED image or shape by ``dx``/``dy``, clamped to the paper. The object may sit
        anywhere on the design - including in the margin, which is where OOXML parks a floating
        picture - but it may never hang off an edge: both axes clamp to ``[0, page - size]``.
        Y is freer than X in one respect only, which is that running past the bottom means
        "the same spot on the next page" and re-sequences the block there. The clamp is
        applied to the LANDING and only then converted into the anchor's own offset space, so
        it holds whatever the anchor is framed on - the page, the margin, or the anchor
        paragraph's flow line. Returns True when the selection is a nudgeable anchored object
        """
        if self.readonly or self._selected_object is None:
            return False
        block_id = self._selected_object
        shp_loc = locate_shape(self.runtime.doc, block_id)
        img_loc = locate_image(self.runtime.doc, block_id) if shp_loc is None else None
        obj = (
            shp_loc.block
            if shp_loc is not None
            else (img_loc.image if img_loc is not None else None)
        )
        if obj is None or obj.anchor is None:
            # only anchored objects move (the move commands no-op otherwise)
            return False
        rect = object_rect(self.tree, block_id)
        if rect is None:
            return False
        pages = self.tree.pages
        page = pages[rect.page_index] if 0 <= rect.page_index < len(pages) else None
        section = self.runtime.doc.section
        page_h = page.height_px if page is not None else section.page_height_px

        # X stays on its page - the paper is only so wide. Y is allowed to run
        # past the bottom, because a drop one page down means "the same spot on
        # the NEXT page": the anchor's offset is measured from its own page, so
        # a clamp to the current page height is what would pin the object.
        moved_x = rect.x + dx_px
        moved_y = rect.y + dy_px
        if moved_x == rect.x and moved_y == rect.y:
            return True  # pinned at the edge - consumed, no move
        anchor = obj.anchor
        # Where the anchor's own frame ORIGIN sits on the page: the flow line
        # for a paragraph-framed object (exactly what the engine adds the
        # offset to), the page corner for a page-framed one, the margin edge
        # for a margin-framed one. Backing it out of the laid-out rect is what
        # lets one rule cover every relative-origin mode instead of special-casing two.
        flow_x = rect.x - anchor.offset_x_px
        flow_y = rect.y - anchor.offset_y_px
        target, page_y = self._page_and_offset(rect.page_index, moved_y, page_h)
        # Bound the LANDING against the TARGET page's own paper - no overhang
        # past either edge. This also covers the same-page case, so an upward
        # nudge cannot park the object in the void above the design.
        landing = pages[target] if 0 <= target < len(pages) else None
        landing_w = landing.width_px if landing is not None else section.page_width_px
        landing_h = landing.height_px if landing is not None else section.page_height_px
        page_x = max(0.0, min(landing_w - rect.width, moved_x))
        page_y = max(0.0, min(landing_h - rect.height, page_y))
        # The landing is in PAGE coordinates while the anchor stores an offset
        # from its own frame, so subtract that frame to get back to storage.
        if target == rect.page_index:
            # Same page, so the block stays exactly where it is in the body.
            # When the anchor used align/valign keywords, convert cleanly to
            # page coordinates so clearing align/valign never jumps the object.
            rel_from_same: tuple[RelFromH, RelFromV] | None = None
            if anchor.align is not None or anchor.valign is not None:
                nx, ny = page_x, page_y
                rel_from_same = ("page", "page")
            else:
                nx = page_x - flow_x
                ny = page_y - flow_y
            move = move_anchored_shape if shp_loc is not None else move_anchored_image
            self.runtime.dispatch(
                move(block_id, nx, ny, "command", rel_from=rel_from_same)
            )
            if shp_loc is not None:
                announce_politely(self.view, describe_shape_moved(shp_loc.block, nx, ny))
            return True
        # Crossing a page. A page-framed anchor already stores the landing as
        # its offset, so it simply goes. A flow-framed one would be re-placed
        # at flow+offset somewhere nobody chose (measured: a fresh image nudged
        # 5000px down stayed put, and the same move through the drag path
        # landed 4160px past the bottom of the page it moved to), so the drop
        # lifts it to a page frame AT the landing - which is what OOXML does to
        # an object dropped on another page. A lifted anchor takes the LANDING
        # itself as its offset; a page-framed one takes the same number minus a
        # frame origin that is the page corner, i.e. the same value.
        lift = anchor.rel_from_v in ("paragraph", "line")
        nx = page_x if lift else page_x - flow_x
        ny = page_y if lift else page_y - flow_y
        self.runtime.dispatch(
            move_anchored_object_to_index(
                block_id,
                self._document_index_for_page(target, block_id),
                nx,
                ny,
                "command",
                rel_from=((anchor.rel_from_h, "page") if lift else None),
            )
        )
        if shp_loc is not None:
            announce_politely(self.view, describe_shape_moved(shp_loc.block, nx, ny))
        return True

    def _page_and_offset(
        self, current_page: int, absolute_y: float, page_h: float
    ) -> tuple[int, float]:
        """Which page a drop landing at ``absolute_y`` (measured from the object's OWN page, so
        it may sit above it or past the bottom) means, and the page-relative offset that puts
        it back at the same spot on that page.

        Without this an anchored object can never leave its page: the engine measures
        ``offset_y_px`` from the page its block is reached on, so a larger offset only draws
        the object off the paper (measured: 2200 on a 1056px page still lands on the same
        page, 1144px past the edge).
        """
        if page_h <= 0 or not self.tree.pages:
            return current_page, absolute_y
        # Pages in different sections need not have equal heights. Walk the
        # actual paper spans in either direction, leaving excess at the first
        # or last page for the caller's existing landing clamp.
        pages = self.tree.pages
        target = current_page
        offset = absolute_y
        while offset < 0 and target > 0:
            target -= 1
            offset += pages[target].height_px
        while target < len(pages) - 1 and offset >= pages[target].height_px:
            offset -= pages[target].height_px
            target += 1
        return target, offset

    def _document_index_for_page(self, page_index: int, block_id: str) -> int:
        """
        The document slot an object must occupy to lay out on ``page_index``.

        A block's page is decided purely by document order - the engine appends
        it to whatever page is current when the block is reached - so "put it
        on page N" means "put it ahead of the first block that already lands on
        page N". The index is counted among the OTHER blocks, matching
        ``DocumentEditor.move_block``.
        """
        doc = self.runtime.doc
        page_of: dict[str, int] = {}
        for pg in self.tree.pages:
            if pg.index > page_index:
                break
            for pb in pg.blocks:
                page_of.setdefault(pb.block_id, pg.index)
        others = [b for b in doc.blocks if b.id != block_id]
        for i, block in enumerate(others):
            if page_of.get(block.id, 0) >= page_index:
                # AFTER that block, not before it: the engine appends the
                # object to whatever page is current when the block is
                # reached, and the flow only arrives on page N at the block
                # that STARTS page N. Siding ahead of it lands the object on
                # page N-1 (measured).
                return i + 1
        return len(others)

    def lift_inline_object(self, block_id: str, x_px: float, y_px: float) -> None:
        """
        Seed an anchor for an in-flow image or shape at the on-page spot
        the drag grabbed it (page-absolute offsets), so the rest of the drag
        moves a floating object and nothing jumps."""
        doc = self.runtime.doc
        if locate_image(doc, block_id) is not None:
            self.runtime.dispatch(anchor_image_at(block_id, x_px, y_px))
        elif locate_shape(doc, block_id) is not None:
            self.runtime.dispatch(anchor_shape_at(block_id, x_px, y_px))

    def apply_object_move(
        self, block_id: str, x: float, y: float, transient: bool
    ) -> None:
        """
        F2: the committed drop is clamped to the page so a shape can never be
        dragged fully off-page; the live preview drags freely. The anchor
        origin is derived from the CURRENT laid-out rect minus its current
        offset, so any ``relativeFrom`` frame works - the clamp is applied to
        the page-space landing and only then converted back into the anchor's
        own offset space.
        """
        ox, oy = x, y
        doc = self.runtime.doc
        shp_loc = locate_shape(doc, block_id)
        shp = shp_loc.block if shp_loc is not None else None
        to_index: int | None = None
        rel_from: tuple[RelFromH, RelFromV] | None = None
        if not transient:
            if shp is not None:
                anchor = shp.anchor
            else:
                img_loc = locate_image(doc, block_id)
                anchor = img_loc.image.anchor if img_loc is not None else None
            rect = object_rect(self.tree, block_id)
            pages = self.tree.pages
            page = (
                pages[rect.page_index]
                if rect is not None and 0 <= rect.page_index < len(pages)
                else None
            )
            if anchor is not None and rect is not None and page is not None:
                # ``x``/``y`` arrive in the ANCHOR'S offset space - the drag
                # controller adds the page-space pointer delta to the object's
                # current offsets - so adding the frame origin back gives the
                # page-space landing the pointer actually asked for.
                flow_x = rect.x - anchor.offset_x_px
                flow_y = rect.y - anchor.offset_y_px
                target, page_y = self._page_and_offset(
                    rect.page_index, flow_y + y, page.height_px
                )
                # The PAPER is the boundary (see ``nudge_selected_object``): no
                # overhang past either edge, an object may sit in the margin
                # but never hang off the design. Bounding the LANDING also
                # covers the same-page case, so a drag cannot park the
                # object off the bottom of its own sheet.
                landing_page = pages[target]
                page_x = max(0.0, min(landing_page.width_px - rect.width, flow_x + x))
                page_y = max(0.0, min(landing_page.height_px - rect.height, page_y))
                if anchor.align is not None or anchor.valign is not None:
                    # Keywords (align="center" / valign="top") override offsets in
                    # layout; convert cleanly to page-relative offsets on drag drop.
                    ox, oy = page_x, page_y
                    rel_from = ("page", "page")
                else:
                    ox = page_x - flow_x
                    oy = page_y - flow_y
                if target != rect.page_index:
                    to_index = self._document_index_for_page(target, block_id)
                    if anchor.rel_from_v in ("paragraph", "line") and rel_from is None:
                        rel_from = (anchor.rel_from_h, "page")
                        ox, oy = page_x, page_y
        if to_index is not None:
            self.runtime.dispatch(
                move_anchored_object_to_index(
                    block_id, to_index, ox, oy, "command", rel_from=rel_from
                )
            )
        else:
            move = move_anchored_shape if shp is not None else move_anchored_image
            self.runtime.dispatch(
                move(
                    block_id,
                    ox,
                    oy,
                    "transient" if transient else "command",
                    rel_from=rel_from,
                )
            )
        # Announce once on the move COMMIT (never on a transient preview),
        # only for an anchored shape, and always the CLAMPED final position.
        if not transient and shp is not None and shp.anchor is not None:
            announce_politely(self.view, describe_shape_moved(shp, ox, oy))
        if not transient and shp is not None:
            self._resync_connected_shapes(block_id)
        if not transient:
            self._position_chart_and_diagram_overlays()

    # --- object move PREVIEW (overlay-only; the model changes only on drop) --
    # A drag would dispatch a transient move per mousemove (each a full
    # relayout + page raster), so the pointer outran the model and the object
    # smeared. Now the drag paints a ghost in the ObjectFrame overlay and the
    # commit above runs exactly once on release.

    def _begin_object_move_preview(self, block_id: str) -> None:
        """Arm the move ghost at the object's current laid-out rect."""
        flyout = getattr(self, "_layout_flyout", None)
        if flyout is not None:
            flyout.hide_all()
        for ov_attr in (
            "_chart_floating_toolbar",
            "_diagram_toggle_handle",
            "_object_detail_overlay",
        ):
            ov = getattr(self, ov_attr, None)
            if ov is not None and shiboken6.isValid(ov):
                ov.hide()
        rect = object_rect(self.tree, block_id)
        if rect is not None:
            self.object_frame.begin_move(rect)

    def _preview_object_move(self, block_id: str, x: float, y: float) -> None:
        """Paint the ghost at the clamp-free landing for a drag to (x, y).

        ``x``/``y`` arrive in the anchor's offset space (the drag controller
        adds the page-space pointer delta to the object's current offsets), so
        adding the frame origin back gives the page-space landing the pointer
        asked for - same-page preview remains free of the commit clamp. When a
        drag crosses a page, its preview follows onto that page and is clamped
        to the destination paper; the source object remains in the model until
        release while the overlay covers its old footprint.
        """
        doc = self.runtime.doc
        shp_loc = locate_shape(doc, block_id)
        if shp_loc is not None:
            anchor = shp_loc.block.anchor
        else:
            img_loc = locate_image(doc, block_id)
            anchor = img_loc.image.anchor if img_loc is not None else None
        rect = object_rect(self.tree, block_id)
        pages = self.tree.pages
        page = (
            pages[rect.page_index]
            if rect is not None and 0 <= rect.page_index < len(pages)
            else None
        )
        if anchor is None or rect is None or page is None:
            return
        flow_x = rect.x - anchor.offset_x_px
        flow_y = rect.y - anchor.offset_y_px
        target, page_y = self._page_and_offset(
            rect.page_index, flow_y + y, page.height_px
        )
        landing_x = flow_x + x
        if target != rect.page_index:
            # The preview belongs to the destination surface, whose page size
            # may differ from the source section's. Keep it on that paper.
            target_page = pages[target]
            landing_x = max(0.0, min(target_page.width_px - rect.width, landing_x))
            page_y = max(0.0, min(target_page.height_px - rect.height, page_y))
        self.object_frame.move_preview(
            Rect(
                page_index=target,
                x=landing_x,
                y=page_y,
                width=rect.width,
                height=rect.height,
            )
        )

    def _end_object_move_preview(self) -> None:
        """Retire the move ghost, smart guides, and live dimension HUD."""
        self.object_frame.end_move()
        guides = getattr(self, "_smart_guides_overlay", None)
        if guides is not None:
            guides.clear_guides()
        hud = getattr(self, "_dimension_hud", None)
        if hud is not None:
            hud.hide()

    def _active_ruler_unit(self) -> str:
        raw = getattr(self, "_ruler_unit", "cm")
        return str(raw) if raw else "cm"

    def _page_to_viewport_xy(
        self, page_index: int, x_px: float, y_px: float
    ) -> tuple[float, float] | None:
        if page_index < 0:
            return None
        try:
            left, top, _pw, _ph = self.view.layer.page_geometry(page_index)
        except (IndexError, KeyError):
            return None
        p = self.view.viewportTransform().map(QPointF(left + x_px, top + y_px))
        return (float(p.x()), float(p.y()))

    def _snap_object_move(
        self, block_id: str, offset_x: float, offset_y: float, bypass: bool
    ) -> tuple[float, float]:
        """Apply Smart Alignment Guides and update the live Move HUD."""
        doc = self.runtime.doc
        shp_loc = locate_shape(doc, block_id)
        if shp_loc is not None:
            anchor = shp_loc.block.anchor
        else:
            img_loc = locate_image(doc, block_id)
            anchor = img_loc.image.anchor if img_loc is not None else None
        rect = object_rect(self.tree, block_id)
        if anchor is None or rect is None:
            return offset_x, offset_y
        flow_x = rect.x - anchor.offset_x_px
        flow_y = rect.y - anchor.offset_y_px
        cand_x = flow_x + offset_x
        cand_y = flow_y + offset_y
        sec = doc.section
        mar = sec.margin_px
        cols = sec.columns
        guides_enabled = bool(getattr(self, "_show_alignment_guides", True)) and not bypass
        sel = self.runtime.selection
        active_para = sel.focus.block_id if sel is not None else None
        targets = collect_page_snap_targets(
            self.tree,
            rect.page_index,
            exclude_id=block_id,
            margin_left=float(mar.left),
            margin_right=float(mar.right),
            margin_top=float(mar.top),
            margin_bottom=float(mar.bottom),
            columns=max(1, int(cols.count)) if cols is not None else 1,
            column_gap_px=float(cols.gap_px) if cols is not None else 36.0,
            active_paragraph_id=active_para,
        )
        snapped = snap_move_rect(
            Rect(
                page_index=rect.page_index,
                x=cand_x,
                y=cand_y,
                width=rect.width,
                height=rect.height,
            ),
            targets,
            tolerance_px=5.0 / max(self.view.zoom, 0.25),
            bypass=not guides_enabled,
        )
        out_x = snapped.x - flow_x
        out_y = snapped.y - flow_y
        guides_item = getattr(self, "_smart_guides_overlay", None)
        if guides_item is not None:
            host = self.object_frame_view.page_host(rect.page_index)
            page_item = getattr(host, "page_item", None) if host is not None else None
            guides_item.set_guides(
                page_item,
                targets.page_width,
                targets.page_height,
                snapped.guides,
                snapped.spacing,
            )
        hud = getattr(self, "_dimension_hud", None)
        if hud is not None:
            text = format_dimension_hud(
                snapped.x,
                snapped.y,
                snapped.width,
                snapped.height,
                unit=self._active_ruler_unit(),
                mode="move",
            )
            client_pt = self._page_to_viewport_xy(
                rect.page_index, snapped.x + snapped.width + 10.0, snapped.y
            )
            if client_pt is not None:
                hud.show_hud(
                    text,
                    int(client_pt[0]),
                    int(client_pt[1]),
                    snapped=snapped.snapped_x or snapped.snapped_y,
                    theme_mode=self.theme_name,
                )
        return out_x, out_y

    def _duplicate_object_at(self, block_id: str, offset_x: float, offset_y: float) -> None:
        """Duplicate the dragged Image or Shape at the dropped offset (Ctrl/Cmd+Drag)."""
        from dataclasses import replace as _dc_replace

        from solidwriting.editor.commands import insert_block_at_caret
        from solidwriting.model.document import ImageAnchor
        from solidwriting.model.ids import fresh_id

        doc = self.runtime.doc
        if self.runtime.selection is None:
            first_para = next(
                (b.id for b in doc.blocks if isinstance(b, Paragraph)), None
            )
            if first_para is not None:
                p0 = DocPosition(block_id=first_para, offset=0)
                self.runtime.selection = DocSelection(anchor=p0, focus=p0)
        shp_loc = locate_shape(doc, block_id)
        if shp_loc is not None:
            src = shp_loc.block
            new_id = fresh_id()
            new_anchor = (
                _dc_replace(src.anchor, offset_x_px=offset_x, offset_y_px=offset_y)
                if src.anchor is not None
                else ImageAnchor(
                    behind=False,
                    rel_from_h="page",
                    rel_from_v="page",
                    offset_x_px=offset_x,
                    offset_y_px=offset_y,
                )
            )
            cloned_shape = _dc_replace(src, id=new_id, revision=0, anchor=new_anchor)

            def _dup_shape_cmd(state: EditorState) -> Transaction | None:
                return insert_block_at_caret(state, lambda: cloned_shape)

            self.runtime.dispatch(_dup_shape_cmd)
            if locate_shape(self.runtime.doc, new_id) is not None:
                self.select_object(new_id)
            return
        img_loc = locate_image(doc, block_id)
        if img_loc is not None:
            src_img = img_loc.image
            new_id = fresh_id()
            new_anchor = (
                _dc_replace(src_img.anchor, offset_x_px=offset_x, offset_y_px=offset_y)
                if src_img.anchor is not None
                else ImageAnchor(
                    behind=False,
                    rel_from_h="page",
                    rel_from_v="page",
                    offset_x_px=offset_x,
                    offset_y_px=offset_y,
                )
            )
            cloned_img = _dc_replace(src_img, id=new_id, revision=0, anchor=new_anchor)

            def _dup_image_cmd(state: EditorState) -> Transaction | None:
                return insert_block_at_caret(state, lambda: cloned_img)

            self.runtime.dispatch(_dup_image_cmd)
            if locate_image(self.runtime.doc, new_id) is not None:
                self.select_object(new_id)

    def _hide_object_position_overlays(self) -> None:
        flyout = getattr(self, "_layout_flyout", None)
        if flyout is not None:
            flyout.hide_all()
        anchor_item = getattr(self, "_anchor_overlay", None)
        if anchor_item is not None:
            anchor_item.hide_anchor()
        guides = getattr(self, "_smart_guides_overlay", None)
        if guides is not None:
            guides.clear_guides()
        hud = getattr(self, "_dimension_hud", None)
        if hud is not None:
            hud.hide()

    def _current_wrap_mode_for(self, block_id: str) -> tuple[str, bool]:
        """Return ``(wrap_mode_id, fixed_on_page)`` for an Image or Shape."""
        doc = self.runtime.doc
        shp_loc = locate_shape(doc, block_id)
        obj: Any = shp_loc.block if shp_loc is not None else None
        if obj is None:
            img_loc = locate_image(doc, block_id)
            obj = img_loc.image if img_loc is not None else None
        if obj is None:
            return "square", False
        anchor = getattr(obj, "anchor", None)
        wrap = getattr(obj, "wrap", None)
        wrap_xml = str(getattr(obj, "wrap_xml", "") or "")
        fixed = bool(anchor is not None and anchor.rel_from_v == "page")
        if anchor is None and wrap == "block":
            return "inline", False
        if anchor is not None and anchor.behind:
            return "behind", fixed
        if "wrapTight" in wrap_xml:
            return "tight", fixed
        if "wrapThrough" in wrap_xml:
            return "through", fixed
        if "wrapTopAndBottom" in wrap_xml:
            return "topBottom", fixed
        if "wrapNone" in wrap_xml or (anchor is not None and wrap == "block"):
            return "inFront", fixed
        return ("square" if wrap == "square" or anchor is not None else "inline"), fixed

    def _sync_object_position_overlays(
        self, block_id: str, rect: Rect, *, scroll_only: bool = False
    ) -> None:
        """Keep Layout Options flyout, Paragraph Anchor glyph, and Inspector synced."""
        wrap_mode, fixed_pos = self._current_wrap_mode_for(block_id)
        loc_shp = locate_shape(self.runtime.doc, block_id)
        is_chart = loc_shp is not None and loc_shp.block.chart is not None
        flyout = getattr(self, "_layout_flyout", None)
        if flyout is not None:
            if is_chart:
                flyout.hide_all()
            else:
                top_right = self._page_to_viewport_xy(
                    rect.page_index, rect.x + rect.width, rect.y
                )
                if top_right is not None:
                    flyout.sync_and_place(
                        int(top_right[0]),
                        int(top_right[1]),
                        wrap_mode=wrap_mode,
                        fixed_position=fixed_pos,
                        theme_mode=self.theme_name,
                    )
        self._position_chart_and_diagram_overlays()
        if scroll_only:
            return
        # Paragraph anchor glyph in left margin for floating objects
        anchor_item = getattr(self, "_anchor_overlay", None)
        if anchor_item is not None:
            doc = self.runtime.doc
            shp_loc = locate_shape(doc, block_id)
            img_loc = locate_image(doc, block_id) if shp_loc is None else None
            obj: Any = (
                shp_loc.block
                if shp_loc is not None
                else (img_loc.image if img_loc is not None else None)
            )
            if obj is not None and getattr(obj, "anchor", None) is not None:
                obj_index = next((i for i, b in enumerate(doc.blocks) if b.id == block_id), -1)
                para_id = next(
                    (b.id for b in reversed(doc.blocks[:obj_index]) if isinstance(b, Paragraph)),
                    None,
                ) if obj_index >= 0 else None
                page_index, anchor_y = rect.page_index, rect.y
                if para_id is not None:
                    for index, page in enumerate(self.tree.pages):
                        paragraph = next((b for b in page.blocks if b.block_id == para_id), None)
                        if paragraph is not None:
                            page_index, anchor_y = index, paragraph.y
                            break
                host = self.object_frame_view.page_host(page_index)
                page_item = getattr(host, "page_item", None) if host is not None else None
                margin_x = max(18.0, float(doc.section.margin_px.left) * 0.45)
                anchor_item.show_anchor(page_item, margin_x, anchor_y + 8.0, block_id, para_id)
            else:
                anchor_item.hide_anchor()
        # Keep open Inspector & Selection Pane synced
        insp = getattr(self, "_object_inspector", None)
        if insp is not None and insp.isVisible():
            self._populate_object_inspector(block_id)
        pane = getattr(self, "_selection_pane", None)
        if pane is not None and pane.isVisible():
            self._refresh_selection_pane()

    def _nearest_paragraph_id_for_y(self, page_index: int, y_px: float) -> str | None:
        pages = self.tree.pages
        if not (0 <= page_index < len(pages)):
            return None
        best_id: str | None = None
        best_dist = float("inf")
        paragraph_ids = {b.id for b in self.runtime.doc.blocks if isinstance(b, Paragraph)}
        for pb in pages[page_index].blocks:
            if pb.block_id not in paragraph_ids:
                continue
            d = abs(pb.y - y_px)
            if d < best_dist:
                best_dist = d
                best_id = pb.block_id
        return best_id

    def _on_flyout_wrap_selected(self, mode: str) -> None:
        if self._selected_object is not None:
            self.set_object_wrap_mode(self._selected_object, mode)

    def _on_flyout_fix_position(self, fixed: bool) -> None:
        if self._selected_object is not None:
            self.set_object_fixed_position(self._selected_object, fixed)

    def set_object_wrap_mode(self, block_id: str, mode: str) -> None:
        """Switch an Image or Shape's wrap mode while preserving its exact visual (X, Y)."""
        from dataclasses import replace as _dc_replace

        from solidwriting.model.document import ImageAnchor

        doc = self.runtime.doc
        shp_loc = locate_shape(doc, block_id)
        img_loc = locate_image(doc, block_id) if shp_loc is None else None
        if shp_loc is None and img_loc is None:
            return
        obj: Any = shp_loc.block if shp_loc is not None else img_loc.image  # type: ignore[union-attr]
        is_shape = shp_loc is not None
        rect = object_rect(self.tree, block_id)
        existing_anchor: ImageAnchor | None = obj.anchor

        if mode in ("inline", "block"):
            if is_shape:
                self.runtime.dispatch(
                    set_shape_props(
                        block_id,
                        ShapePropsPatch(wrap="block", align=obj.align, anchor=None),
                    )
                )
            else:
                self.runtime.dispatch(
                    set_image_props(
                        block_id,
                        ImagePropsPatch(wrap="block", align=obj.align, anchor=None),
                    )
                )
            return

        # Floating wrap mode: preserve existing anchor coordinates or seed from visual rect!
        if existing_anchor is not None:
            base_anchor = existing_anchor
        else:
            ax = rect.x if rect is not None else float(doc.section.margin_px.left)
            ay = rect.y if rect is not None else float(doc.section.margin_px.top)
            base_anchor = ImageAnchor(
                behind=False,
                rel_from_h="page",
                rel_from_v="page",
                offset_x_px=ax,
                offset_y_px=ay,
            )

        behind = mode == "behind"
        wrap_val: Any = "block" if mode in ("behind", "inFront", "topBottom") else "square"
        new_anchor = _dc_replace(base_anchor, behind=behind)
        if is_shape:
            self.runtime.dispatch(
                set_shape_props(
                    block_id,
                    ShapePropsPatch(wrap=wrap_val, align=obj.align, anchor=new_anchor),
                )
            )
        else:
            self.runtime.dispatch(
                set_image_props(
                    block_id,
                    ImagePropsPatch(wrap=wrap_val, align=obj.align, anchor=new_anchor),
                )
            )

    def set_object_fixed_position(self, block_id: str, fixed: bool) -> None:
        """Toggle ``Move with text`` (paragraph) vs ``Fix position on page`` (page)."""
        from dataclasses import replace as _dc_replace

        doc = self.runtime.doc
        shp_loc = locate_shape(doc, block_id)
        img_loc = locate_image(doc, block_id) if shp_loc is None else None
        if shp_loc is None and img_loc is None:
            return
        obj: Any = shp_loc.block if shp_loc is not None else img_loc.image  # type: ignore[union-attr]
        rect = object_rect(self.tree, block_id)
        if obj.anchor is None:
            self.set_object_wrap_mode(block_id, "square")
            return
        target_rel_v: Any = "page" if fixed else "paragraph"
        if obj.anchor.rel_from_v == target_rel_v:
            return
        if fixed:
            new_off_y = rect.y if rect is not None else obj.anchor.offset_y_px
        else:
            # Preserve exact visual Y when switching to paragraph-relative vertical framing.
            para_y = float(doc.section.margin_px.top)
            obj_idx = next((i for i, b in enumerate(doc.blocks) if b.id == block_id), -1)
            prev_para_blk = (
                next(
                    (b for b in reversed(doc.blocks[:obj_idx]) if isinstance(b, Paragraph)),
                    None,
                )
                if obj_idx >= 0
                else None
            )
            if prev_para_blk is not None and rect is not None:
                pg = (
                    self.tree.pages[rect.page_index]
                    if 0 <= rect.page_index < len(self.tree.pages)
                    else None
                )
                if pg is not None:
                    pb = next((b for b in pg.blocks if b.block_id == prev_para_blk.id), None)
                    if pb is not None:
                        lines_h = sum(float(ln.height) for ln in pb.lines)
                        para_y = float(pb.y) + lines_h + float(prev_para_blk.style.space_after_px)
            new_off_y = (rect.y - para_y) if rect is not None else obj.anchor.offset_y_px
        new_anchor = _dc_replace(
            obj.anchor,
            rel_from_v=target_rel_v,
            offset_x_px=rect.x if fixed and rect is not None else obj.anchor.offset_x_px,
            offset_y_px=new_off_y,
            valign=None,
        )
        if shp_loc is not None:
            self.runtime.dispatch(set_shape_props(block_id, ShapePropsPatch(anchor=new_anchor)))
        else:
            self.runtime.dispatch(set_image_props(block_id, ImagePropsPatch(anchor=new_anchor)))

    def reanchor_object_to_paragraph(self, block_id: str, paragraph_id: str) -> bool:
        """Re-anchor a floating object to ``paragraph_id`` in document order."""
        doc = self.runtime.doc
        if self.readonly or self.runtime.mode != "edit":
            return False
        target_idx = next(
            (i for i, b in enumerate(doc.blocks)
             if b.id == paragraph_id and isinstance(b, Paragraph)), None
        )
        from_idx = next((i for i, b in enumerate(doc.blocks) if b.id == block_id), None)
        if target_idx is None or from_idx is None:
            return False
        shp_loc = locate_shape(doc, block_id)
        img_loc = locate_image(doc, block_id) if shp_loc is None else None
        obj: Any = (
            shp_loc.block
            if shp_loc is not None
            else (img_loc.image if img_loc is not None else None)
        )
        if obj is None or obj.anchor is None:
            return False
        destination = target_idx + (0 if from_idx < target_idx else 1)
        if destination == from_idx:
            return False
        self.runtime.dispatch(
            move_anchored_object_to_index(
                block_id,
                destination,
                obj.anchor.offset_x_px,
                obj.anchor.offset_y_px,
                "command",
            )
        )
        return True

    def place_object_at_grid_position(
        self, block_id: str, h_slot: str, v_slot: str
    ) -> None:
        """Place selected Image/Shape onto one of OOXML's 9 page grid positions."""
        from solidwriting.model.document import ImageAnchor

        rect = object_rect(self.tree, block_id)
        if rect is None:
            return
        sec = self.runtime.doc.section
        mar = sec.margin_px
        ml, mr = float(mar.left), float(mar.right)
        mt, mb = float(mar.top), float(mar.bottom)
        pw, ph = float(sec.page_width_px), float(sec.page_height_px)
        content_w = max(1.0, pw - ml - mr)
        content_h = max(1.0, ph - mt - mb)
        if h_slot == "left":
            nx = ml
        elif h_slot == "center":
            nx = ml + (content_w - rect.width) / 2.0
        else:
            nx = max(ml, pw - mr - rect.width)
        if v_slot == "top":
            ny = mt
        elif v_slot == "middle":
            ny = mt + (content_h - rect.height) / 2.0
        else:
            ny = max(mt, ph - mb - rect.height)
        new_anchor = ImageAnchor(
            behind=False,
            rel_from_h="page",
            rel_from_v="page",
            offset_x_px=nx,
            offset_y_px=ny,
        )
        if locate_shape(self.runtime.doc, block_id) is not None:
            self.runtime.dispatch(
                set_shape_props(block_id, ShapePropsPatch(wrap="square", anchor=new_anchor))
            )
        elif locate_image(self.runtime.doc, block_id) is not None:
            self.runtime.dispatch(
                set_image_props(block_id, ImagePropsPatch(wrap="square", anchor=new_anchor))
            )

    def align_selected_object(self, edge: str, *, relative_to: str = "margin") -> None:
        """Align the selected floating object to Page or Margin edge/center."""
        from solidwriting.model.document import ImageAnchor

        bid = self._selected_object
        if bid is None:
            return
        rect = object_rect(self.tree, bid)
        if rect is None:
            return
        sec = self.runtime.doc.section
        mar = sec.margin_px
        pw, ph = float(sec.page_width_px), float(sec.page_height_px)
        left = 0.0 if relative_to == "page" else float(mar.left)
        right = pw if relative_to == "page" else pw - float(mar.right)
        top = 0.0 if relative_to == "page" else float(mar.top)
        bottom = ph if relative_to == "page" else ph - float(mar.bottom)
        nx, ny = rect.x, rect.y
        if edge == "left":
            nx = left
        elif edge == "center":
            nx = left + (right - left - rect.width) / 2.0
        elif edge == "right":
            nx = max(left, right - rect.width)
        elif edge == "top":
            ny = top
        elif edge == "middle":
            ny = top + (bottom - top - rect.height) / 2.0
        elif edge == "bottom":
            ny = max(top, bottom - rect.height)
        new_anchor = ImageAnchor(
            behind=False,
            rel_from_h="page",
            rel_from_v="page",
            offset_x_px=nx,
            offset_y_px=ny,
        )
        if locate_shape(self.runtime.doc, bid) is not None:
            self.runtime.dispatch(set_shape_props(bid, ShapePropsPatch(anchor=new_anchor)))
        elif locate_image(self.runtime.doc, bid) is not None:
            self.runtime.dispatch(set_image_props(bid, ImagePropsPatch(anchor=new_anchor)))

    def rotate_selected_object(self, delta_or_angle: float, *, absolute: bool = False) -> None:
        """Rotate the selected Image or Shape by ``delta_or_angle`` degrees."""
        bid = self._selected_object
        if bid is None:
            return
        doc = self.runtime.doc
        shp_loc = locate_shape(doc, bid)
        if shp_loc is not None:
            cur = float(shp_loc.block.rotation or 0.0)
            target = (delta_or_angle if absolute else cur + delta_or_angle) % 360.0
            self.runtime.dispatch(set_shape_props(bid, ShapePropsPatch(rotation=target)))
            return
        img_loc = locate_image(doc, bid)
        if img_loc is not None:
            cur = float(img_loc.image.rotation or 0.0)
            target = (delta_or_angle if absolute else cur + delta_or_angle) % 360.0
            self.runtime.dispatch(set_image_props(bid, ImagePropsPatch(rotation=target)))

    def open_format_object_inspector(self) -> FormatObjectInspector:
        """Open (or focus) the live Format Picture / Format Shape side inspector."""
        if self._object_inspector is None:
            self._object_inspector = FormatObjectInspector(
                self.window,
                on_apply_size=self._inspector_apply_size,
                on_apply_position=self._inspector_apply_position,
                on_apply_fill=self._inspector_apply_fill,
                on_apply_outline=self._inspector_apply_outline,
                on_apply_crop=self._inspector_apply_crop,
                on_apply_alt_text=self._inspector_apply_alt_text,
            )
            self._object_inspector.setWindowFlag(Qt.WindowType.Tool, False)
            self._object_inspector.apply_theme(self.theme_name)
        pane = getattr(self, "_selection_pane", None)
        if pane is not None and not pane.isHidden():
            pane.hide()
        if self._selected_object is not None:
            self._populate_object_inspector(self._selected_object)
        # Position neatly along the right edge of the window
        self._object_inspector.show()
        self._reposition_side_overlays()
        self._object_inspector.raise_()
        return self._object_inspector

    def _populate_object_inspector(self, block_id: str) -> None:
        from solidwriting.model.document import ShapeFillSolid, ShapeStrokeSolid

        insp = self._object_inspector
        if insp is None:
            return
        doc = self.runtime.doc
        rect = object_rect(self.tree, block_id)
        wrap_mode, fixed_pos = self._current_wrap_mode_for(block_id)
        shp_loc = locate_shape(doc, block_id)
        if shp_loc is not None:
            shp = shp_loc.block
            fill_hex = (
                shp.fill.color if isinstance(shp.fill, ShapeFillSolid) else ""
            )
            outline_hex = (
                shp.stroke.color if isinstance(shp.stroke, ShapeStrokeSolid) else ""
            )
            outline_w = (
                float(shp.stroke.width_pt)
                if isinstance(shp.stroke, ShapeStrokeSolid)
                else 1.5
            )
            dash = (
                str(shp.stroke.dash or "solid")
                if isinstance(shp.stroke, ShapeStrokeSolid)
                else "solid"
            )
            insp.load_object(
                block_id=block_id,
                kind="shape",
                width_px=float(shp.width_px),
                height_px=float(shp.height_px),
                x_px=rect.x if rect is not None else 0.0,
                y_px=rect.y if rect is not None else 0.0,
                rotation_deg=float(shp.rotation or 0.0),
                wrap_mode=wrap_mode,
                fixed_position=fixed_pos,
                fill_hex=fill_hex,
                outline_hex=outline_hex,
                outline_width_pt=outline_w,
                dash=dash,
                alt_text=shp.alt_text or self._object_alt_texts.get(block_id, ""),
                unit=self._active_ruler_unit(),
            )
            return
        img_loc = locate_image(doc, block_id)
        if img_loc is not None:
            img = img_loc.image
            crop = (
                (img.crop.left, img.crop.top, img.crop.right, img.crop.bottom)
                if img.crop is not None
                else (0.0, 0.0, 0.0, 0.0)
            )
            insp.load_object(
                block_id=block_id,
                kind="image",
                width_px=float(img.width_px),
                height_px=float(img.height_px),
                x_px=rect.x if rect is not None else 0.0,
                y_px=rect.y if rect is not None else 0.0,
                rotation_deg=float(img.rotation or 0.0),
                wrap_mode=wrap_mode,
                fixed_position=fixed_pos,
                crop=crop,
                alt_text=img.alt_text or self._object_alt_texts.get(block_id, ""),
                unit=self._active_ruler_unit(),
            )

    def _inspector_apply_size(self, w_px: float, h_px: float, rot_deg: float) -> None:
        bid = self._selected_object
        if bid is None:
            return
        if locate_shape(self.runtime.doc, bid) is not None:
            self.runtime.dispatch(
                set_shape_props(
                    bid,
                    ShapePropsPatch(
                        width_px=max(8.0, w_px),
                        height_px=max(8.0, h_px),
                        rotation=rot_deg % 360.0,
                    ),
                )
            )
        elif locate_image(self.runtime.doc, bid) is not None:
            self.runtime.dispatch(
                set_image_props(
                    bid,
                    ImagePropsPatch(
                        width_px=max(8.0, w_px),
                        height_px=max(8.0, h_px),
                        rotation=rot_deg % 360.0,
                    ),
                )
            )

    def _inspector_apply_position(
        self, x_px: float, y_px: float, wrap_mode: str, fixed: bool
    ) -> None:
        from solidwriting.model.document import ImageAnchor

        bid = self._selected_object
        if bid is None:
            return
        doc = self.runtime.doc
        shp_loc = locate_shape(doc, bid)
        img_loc = locate_image(doc, bid) if shp_loc is None else None
        if shp_loc is None and img_loc is None:
            return
        obj: Any = shp_loc.block if shp_loc is not None else img_loc.image  # type: ignore[union-attr]
        if wrap_mode in ("inline", "block"):
            if shp_loc is not None:
                self.runtime.dispatch(
                    set_shape_props(
                        bid, ShapePropsPatch(wrap="block", align=obj.align, anchor=None)
                    )
                )
            else:
                self.runtime.dispatch(
                    set_image_props(
                        bid, ImagePropsPatch(wrap="block", align=obj.align, anchor=None)
                    )
                )
            return
        behind = wrap_mode == "behind"
        wrap_val: Any = "block" if wrap_mode in ("behind", "inFront", "topBottom") else "square"
        new_anchor = ImageAnchor(
            behind=behind,
            rel_from_h="page",
            rel_from_v="page" if fixed else "paragraph",
            offset_x_px=x_px,
            offset_y_px=y_px,
        )
        if shp_loc is not None:
            self.runtime.dispatch(
                set_shape_props(
                    bid,
                    ShapePropsPatch(wrap=wrap_val, align=obj.align, anchor=new_anchor),
                )
            )
        else:
            self.runtime.dispatch(
                set_image_props(
                    bid,
                    ImagePropsPatch(wrap=wrap_val, align=obj.align, anchor=new_anchor),
                )
            )

    def _inspector_apply_fill(self, color: str | None) -> None:
        from solidwriting.model.document import ShapeFillNone, ShapeFillSolid

        bid = self._selected_object
        if bid is None or locate_shape(self.runtime.doc, bid) is None:
            return
        fill: Any = ShapeFillNone() if not color else ShapeFillSolid(color=color)
        self.runtime.dispatch(set_shape_props(bid, ShapePropsPatch(fill=fill)))

    def _inspector_apply_outline(
        self, color: str | None, width_pt: float, dash: str
    ) -> None:
        from solidwriting.model.document import ShapeStrokeNone, ShapeStrokeSolid

        bid = self._selected_object
        if bid is None or locate_shape(self.runtime.doc, bid) is None:
            return
        stroke: Any = (
            ShapeStrokeNone()
            if not color
            else ShapeStrokeSolid(color=color, width_pt=width_pt, dash=cast(Any, dash))
        )
        self.runtime.dispatch(set_shape_props(bid, ShapePropsPatch(stroke=stroke)))

    def _inspector_apply_crop(
        self, left: float, top: float, right: float, bottom: float
    ) -> None:
        from solidwriting.model.document import ImageCrop

        bid = self._selected_object
        if bid is None or locate_image(self.runtime.doc, bid) is None:
            return
        if max(left, top, right, bottom) < 1e-4:
            self.runtime.dispatch(set_image_props(bid, ImagePropsPatch(crop=None)))
        else:
            self.runtime.dispatch(
                set_image_props(
                    bid,
                    ImagePropsPatch(
                        crop=ImageCrop(left=left, top=top, right=right, bottom=bottom)
                    ),
                )
            )

    def _inspector_apply_alt_text(self, text: str) -> None:
        bid = self._selected_object
        if bid is None:
            return
        cleaned = text.strip() or None
        if locate_shape(self.runtime.doc, bid) is not None:
            self.runtime.dispatch(
                set_shape_props(bid, ShapePropsPatch(alt_text=cleaned))
            )
        elif locate_image(self.runtime.doc, bid) is not None:
            self.runtime.dispatch(
                set_image_props(bid, ImagePropsPatch(alt_text=cleaned))
            )

    def open_selection_pane(self) -> SelectionPane:
        """Open (or refresh) the Selection Pane listing all document objects."""
        if self._selection_pane is None:
            self._selection_pane = SelectionPane(
                self.window,
                on_select=lambda bid: self.select_object(bid),
                on_toggle_visibility=self._toggle_object_visibility,
                on_reorder=self._reorder_object_from_pane,
            )
            self._selection_pane.apply_theme(self.theme_name)
        insp = getattr(self, "_object_inspector", None)
        if insp is not None and not insp.isHidden():
            insp.hide()
        self._refresh_selection_pane()
        self._selection_pane.show()
        self._reposition_side_overlays()
        self._selection_pane.raise_()
        return self._selection_pane

    def _refresh_selection_pane(self) -> None:
        pane = self._selection_pane
        if pane is None:
            return
        entries: list[SelectionPaneEntry] = []
        pic_idx = 0
        shp_idx = 0
        for pg in self.tree.pages:
            for pb in pg.blocks:
                if pb.image is not None:
                    pic_idx += 1
                    entries.append(
                        SelectionPaneEntry(
                            block_id=pb.block_id,
                            kind="image",
                            name=f"Picture {pic_idx}",
                            page_index=pg.index,
                            visible=pb.block_id not in self._hidden_objects,
                        )
                    )
                elif pb.shape is not None:
                    shp_idx += 1
                    entries.append(
                        SelectionPaneEntry(
                            block_id=pb.block_id,
                            kind="shape",
                            name=f"Shape {shp_idx}",
                            page_index=pg.index,
                            visible=pb.block_id not in self._hidden_objects,
                        )
                    )
        pane.set_entries(entries, self._selected_object)

    def _toggle_object_visibility(self, block_id: str, visible: bool) -> None:
        if visible:
            self._hidden_objects.discard(block_id)
        else:
            self._hidden_objects.add(block_id)

    def _reorder_object_from_pane(self, block_id: str, front: bool) -> None:
        if locate_shape(self.runtime.doc, block_id) is not None:
            self.runtime.dispatch(
                bring_shape_to_front(block_id) if front else send_shape_to_back(block_id)
            )
            self._refresh_selection_pane()
        elif locate_image(self.runtime.doc, block_id) is not None:
            self.runtime.dispatch(
                bring_image_to_front(block_id) if front else send_image_to_back(block_id)
            )
            self._refresh_selection_pane()

    # --- Stage 2.8: Connectors, Drawing Canvas & Linked Text Boxes ----------

    @staticmethod
    def _route_to_shape_geometry(
        route: ConnectorRoute, kind: ConnectorKind
    ) -> Any:
        from solidwriting.model.document import (
            PathCubicBezierTo,
            PathLineTo,
            PathMoveTo,
            ShapeGeometry,
            ShapePath,
        )

        bx, by = route.bbox.x, route.bbox.y
        bw = max(2.0, route.bbox.width)
        bh = max(2.0, route.bbox.height)

        def norm(pt: tuple[float, float]) -> tuple[float, float]:
            return ((pt[0] - bx) / bw, (pt[1] - by) / bh)

        pts = route.points
        if not pts:
            return ShapeGeometry(preset="line")
        p0 = norm(pts[0])
        segs: list[Any] = [PathMoveTo(x=p0[0], y=p0[1])]
        if kind == "curved" and len(pts) == 4:
            c1, c2, p3 = norm(pts[1]), norm(pts[2]), norm(pts[3])
            segs.append(
                PathCubicBezierTo(x1=c1[0], y1=c1[1], x2=c2[0], y2=c2[1], x=p3[0], y=p3[1])
            )
        else:
            for pt in pts[1:]:
                np = norm(pt)
                segs.append(PathLineTo(x=np[0], y=np[1]))
        return ShapeGeometry(preset="line", custom=ShapePath(segments=tuple(segs)))

    def connect_shapes(
        self,
        start_shape_id: str,
        end_shape_id: str,
        *,
        kind: ConnectorKind = "straight",
        start_site: int = 1,
        end_site: int = 3,
    ) -> str | None:
        """Create a routed floating connector ShapeBlock glued to two shapes."""
        from solidwriting.model.document import ImageAnchor, ShapeStrokeSolid
        from solidwriting.model.ids import fresh_id

        if not start_shape_id or not end_shape_id or start_shape_id == end_shape_id:
            return None
        r_start = object_rect(self.tree, start_shape_id)
        r_end = object_rect(self.tree, end_shape_id)
        if r_start is None or r_end is None:
            return None
        sites_a = shape_connection_sites(start_shape_id, r_start)
        sites_b = shape_connection_sites(end_shape_id, r_end)
        sa = sites_a[start_site % len(sites_a)]
        sb = sites_b[end_site % len(sites_b)]
        route = route_connector(
            (sa.x, sa.y), (sb.x, sb.y), kind=kind, page_index=r_start.page_index
        )
        self._ensure_paragraph_selection()
        if self.runtime.selection is None:
            return None
        conn_id = fresh_id()
        binding = ConnectorBinding(
            connector_id=conn_id,
            kind=kind,
            start_shape_id=start_shape_id,
            start_site=sa.site_index,
            end_shape_id=end_shape_id,
            end_site=sb.site_index,
        )
        anchor = ImageAnchor(
            behind=False,
            rel_from_h="page",
            rel_from_v="page",
            offset_x_px=route.bbox.x,
            offset_y_px=route.bbox.y,
        )
        geom = self._route_to_shape_geometry(route, kind)
        self.runtime.dispatch(insert_shape("line", conn_id))
        if locate_shape(self.runtime.doc, conn_id) is None:
            return None
        self.runtime.dispatch(
            set_shape_props(
                conn_id,
                ShapePropsPatch(
                    width_px=route.bbox.width,
                    height_px=route.bbox.height,
                    geometry=geom,
                    stroke=ShapeStrokeSolid(color="#202124", width_pt=1.5),
                    anchor=anchor,
                ),
            )
        )
        self._connector_bindings[conn_id] = binding
        return conn_id

    def _resync_connected_shapes(self, moved_shape_id: str) -> None:
        """Re-route every glued connector whose bound shape moved or resized."""
        from dataclasses import replace as _dc_replace

        from solidwriting.model.document import ImageAnchor

        for conn_id, binding in list(self._connector_bindings.items()):
            if moved_shape_id not in (binding.start_shape_id, binding.end_shape_id):
                continue
            conn_loc = locate_shape(self.runtime.doc, conn_id)
            if conn_loc is None or not binding.start_shape_id or not binding.end_shape_id:
                continue
            r_start = object_rect(self.tree, binding.start_shape_id)
            r_end = object_rect(self.tree, binding.end_shape_id)
            if r_start is None or r_end is None:
                continue
            sites_a = shape_connection_sites(binding.start_shape_id, r_start)
            sites_b = shape_connection_sites(binding.end_shape_id, r_end)
            sa = sites_a[binding.start_site % len(sites_a)]
            sb = sites_b[binding.end_site % len(sites_b)]
            route = route_connector(
                (sa.x, sa.y),
                (sb.x, sb.y),
                kind=binding.kind,
                page_index=r_start.page_index,
            )
            base_anchor = conn_loc.block.anchor
            new_anchor = (
                _dc_replace(
                    base_anchor,
                    rel_from_h="page",
                    rel_from_v="page",
                    offset_x_px=route.bbox.x,
                    offset_y_px=route.bbox.y,
                )
                if base_anchor is not None
                else ImageAnchor(
                    behind=False,
                    rel_from_h="page",
                    rel_from_v="page",
                    offset_x_px=route.bbox.x,
                    offset_y_px=route.bbox.y,
                )
            )
            geom = self._route_to_shape_geometry(route, binding.kind)
            self.runtime.dispatch(
                set_shape_props(
                    conn_id,
                    ShapePropsPatch(
                        width_px=route.bbox.width,
                        height_px=route.bbox.height,
                        geometry=geom,
                        anchor=new_anchor,
                    ),
                )
            )

    def fit_drawing_canvas(
        self, canvas_shape_id: str, member_shape_ids: Sequence[str], *, padding_px: float = 12.0
    ) -> bool:
        """Fit a floating Drawing Canvas shape tightly around its member shapes."""
        from dataclasses import replace as _dc_replace

        from solidwriting.model.document import ImageAnchor

        canvas_loc = locate_shape(self.runtime.doc, canvas_shape_id)
        if canvas_loc is None:
            return False
        rects = tuple(
            r
            for sid in member_shape_ids
            if sid != canvas_shape_id and (r := object_rect(self.tree, sid)) is not None
        )
        metrics = fit_canvas_bounds(rects, padding_px=padding_px)
        if metrics is None:
            return False
        base_anchor = canvas_loc.block.anchor
        new_anchor = (
            _dc_replace(
                base_anchor,
                rel_from_h="page",
                rel_from_v="page",
                offset_x_px=metrics.x,
                offset_y_px=metrics.y,
            )
            if base_anchor is not None
            else ImageAnchor(
                behind=True,
                rel_from_h="page",
                rel_from_v="page",
                offset_x_px=metrics.x,
                offset_y_px=metrics.y,
            )
        )
        self.runtime.dispatch(
            set_shape_props(
                canvas_shape_id,
                ShapePropsPatch(
                    width_px=metrics.width,
                    height_px=metrics.height,
                    anchor=new_anchor,
                ),
            )
        )
        return True

    def expand_drawing_canvas(self, canvas_shape_id: str, *, delta_px: float = 24.0) -> bool:
        """Expand a Drawing Canvas shape outward uniformly by ``delta_px``."""
        from dataclasses import replace as _dc_replace

        from solidwriting.model.document import ImageAnchor

        canvas_loc = locate_shape(self.runtime.doc, canvas_shape_id)
        rect = object_rect(self.tree, canvas_shape_id)
        if canvas_loc is None or rect is None:
            return False
        expanded = expand_canvas_bounds(
            DrawingCanvasMetrics(x=rect.x, y=rect.y, width=rect.width, height=rect.height),
            delta_px=delta_px,
        )
        base_anchor = canvas_loc.block.anchor
        new_anchor = (
            _dc_replace(
                base_anchor,
                rel_from_h="page",
                rel_from_v="page",
                offset_x_px=expanded.x,
                offset_y_px=expanded.y,
            )
            if base_anchor is not None
            else ImageAnchor(
                behind=True,
                rel_from_h="page",
                rel_from_v="page",
                offset_x_px=expanded.x,
                offset_y_px=expanded.y,
            )
        )
        self.runtime.dispatch(
            set_shape_props(
                canvas_shape_id,
                ShapePropsPatch(
                    width_px=expanded.width,
                    height_px=expanded.height,
                    anchor=new_anchor,
                ),
            )
        )
        return True

    def link_text_boxes(self, source_id: str, target_id: str) -> bool:
        """Link two existing text-box shapes into an overflow chain without cycles."""
        if (
            locate_shape(self.runtime.doc, source_id) is None
            or locate_shape(self.runtime.doc, target_id) is None
        ):
            return False
        return self._textbox_links.link(source_id, target_id)

    def unlink_text_box(self, source_id: str) -> bool:
        """Break any outgoing overflow link from ``source_id``."""
        return self._textbox_links.break_link(source_id)

    # --- Stage 3: Production Ribbon, Views, Tools, KeyTips & i18n -------------

    def record_recent_font(self, family: str) -> None:
        """Pin ``family`` at the front of the recently used fonts list (max 10)."""
        fam = family.strip()
        if not fam:
            return
        cur = [f for f in self._recent_fonts if f.casefold() != fam.casefold()]
        self._recent_fonts = [fam, *cur][:10]

    def recent_fonts(self) -> tuple[str, ...]:
        return tuple(self._recent_fonts)

    def set_painter_sticky(self, sticky: bool) -> None:
        """Enable or disable double-click sticky Format Painter mode."""
        self._painter_sticky = bool(sticky)

    @property
    def painter_sticky(self) -> bool:
        return self._painter_sticky

    def apply_paragraph_cleanup(self, action: str) -> bool:
        """Apply a document-wide paragraph cleanup command in Editing mode."""
        from solidwriting.editor.paragraph_tools import paragraph_cleanup_transaction

        if self.runtime.mode != "edit":
            return False
        transaction = paragraph_cleanup_transaction(self.runtime.state(), action)
        if transaction is None:
            return False
        self.runtime.commit(transaction)
        self.focus_editor()
        return True

    def set_watermark(self, config: Any) -> None:
        """Set or clear the active document watermark as one undoable edit."""
        from solidwriting.editor.commands import tr
        from solidwriting.model.document import Watermark
        from solidwriting.model.ops import SetDocumentOp

        self._watermark_config = config
        wm: Watermark | None = None
        if config is not None:
            raw_text = str(getattr(config, "text", "") or "").strip()
            if raw_text:
                font = str(getattr(config, "font", "Calibri") or "Calibri")
                color = str(
                    getattr(config, "color", getattr(config, "color_hex", "#C0C0C0"))
                    or "#C0C0C0"
                )
                diagonal = bool(getattr(config, "diagonal", True))
                opacity = getattr(config, "opacity", None)
                semitransparent = (
                    bool(float(opacity) < 1.0)
                    if opacity is not None
                    else bool(getattr(config, "semitransparent", True))
                )
                wm = Watermark(
                    text=raw_text,
                    font=font,
                    color_hex=color,
                    diagonal=diagonal,
                    semitransparent=semitransparent,
                )

        def _apply(state: EditorState) -> Transaction | None:
            if state.doc.watermark == wm:
                return None
            return tr(
                [SetDocumentOp(doc=replace(state.doc, watermark=wm))],
                state.selection,
                "command",
            )

        self.runtime.dispatch(_apply)
        self.view.layer.set_watermark(self.runtime.doc.watermark)

    def open_watermark_dialog(self) -> Any:
        from solidwriting.ui.phase3_dialogs import WatermarkConfig, WatermarkDialog

        initial = self._watermark_config
        doc_wm = self.runtime.doc.watermark
        if initial is None and doc_wm is not None:
            initial = WatermarkConfig(
                text=doc_wm.text,
                diagonal=doc_wm.diagonal,
                opacity=0.25 if doc_wm.semitransparent else 1.0,
                color=doc_wm.color_hex,
            )
        dlg = WatermarkDialog(self.window, initial=initial)

        def _apply_watermark() -> None:
            if dlg.result() == dlg.DialogCode.Accepted:
                self.set_watermark(None if dlg.removed else dlg.result_config)

        def _clear_watermark_dialog() -> None:
            if self._watermark_dialog is dlg:
                self._watermark_dialog = None

        dlg.accepted.connect(_apply_watermark)
        dlg.finished.connect(_clear_watermark_dialog)
        self._watermark_dialog = dlg
        dlg.setModal(False)
        dlg.show()
        return self._watermark_config

    @staticmethod
    def _read_aloud_segments(doc: Any) -> list[tuple[str, int, int, str]]:
        """Split non-empty document paragraphs into ``(block_id, start, end, text)`` sentences."""
        segs: list[tuple[str, int, int, str]] = []
        for blk in doc.blocks:
            if not isinstance(blk, Paragraph):
                continue
            full = "".join(r.text for r in blk.runs)
            if not full.strip():
                continue
            pos = 0
            for match in re.finditer(r"(?<=[.!?…])\s+", full):
                end = match.start()
                piece = full[pos:end].strip()
                if piece:
                    segs.append((blk.id, u16_len(full[:pos]), u16_len(full[:end]), piece))
                pos = match.end()
            tail = full[pos:].strip()
            if tail:
                segs.append((blk.id, u16_len(full[:pos]), u16_len(full), tail))
        return segs

    def _position_read_aloud_bar(self) -> None:
        """Keep the Read Aloud playback bar centered and touch-sized in the viewport."""
        bar = getattr(self, "_read_aloud_bar", None)
        if bar is None or not shiboken6.isValid(bar) or bar.isHidden():
            return
        vp = self.view.viewport()
        vw = max(240, vp.width())
        vh = max(200, vp.height())
        mobile = bool(
            self.platform_profile.is_mobile or is_mobile_viewport(vw, vh, self.window)
        )
        bar.set_compact(mobile)
        if mobile:
            bar.setFixedWidth(max(220, vw - 16))
            bar.adjustSize()
            bh = bar.sizeHint().height()
            bar.resize(max(220, vw - 16), bh)
            bar.move(8, 8)
        else:
            bar.setMinimumWidth(0)
            bar.setMaximumWidth(min(680, max(360, vw - 24)))
            bar.adjustSize()
            bar.move(max(8, (vw - bar.width()) // 2), 12)
        bar.raise_()

    def open_read_aloud_bar(self) -> Any:
        """Show the focus-safe Read Aloud viewport playback bar."""
        from solidwriting.ui.phase3_dialogs import ReadAloudBar

        if self._read_aloud_bar is None:
            self._ra_idx = 0

            def _progress() -> tuple[int, int]:
                segs = self._read_aloud_segments(self.runtime.doc)
                if not segs:
                    return (0, 0)
                return (max(0, min(len(segs) - 1, self._ra_idx)), len(segs))

            def _step(delta: int) -> str:
                segs = self._read_aloud_segments(self.runtime.doc)
                if not segs:
                    return ""
                if delta == 0:
                    sel = self.runtime.selection
                    if sel is not None:
                        focus = sel.focus
                        for idx, (bid, start_u16, end_u16, _txt) in enumerate(segs):
                            if bid == focus.block_id and start_u16 <= focus.offset <= end_u16:
                                self._ra_idx = idx
                                break
                self._ra_idx = max(0, min(len(segs) - 1, self._ra_idx + delta))
                bid, start_u16, end_u16, text = segs[self._ra_idx]
                self.set_selection(
                    DocSelection(
                        anchor=DocPosition(bid, start_u16),
                        focus=DocPosition(bid, end_u16),
                    )
                )
                caret_rect = self._caret_of(DocPosition(bid, start_u16))
                if caret_rect is not None:
                    self.view.layer.ensure_visible(caret_rect, "center")
                self.view.viewport().update()
                return text

            self._read_aloud_bar = ReadAloudBar(
                self.view.viewport(),
                on_step=_step,
                progress_fn=_progress,
            )
            self._apply_read_aloud_preferences()
        self._read_aloud_bar.apply_theme(self.theme_name)
        self._read_aloud_bar.show()
        self._position_read_aloud_bar()
        return self._read_aloud_bar

    def _mount_dock_tool_pane(
        self, dock: QDockWidget, pane: QWidget, open_: bool
    ) -> None:
        """Dock ``pane`` inside ``dock`` on desktop, or float as overlay on mobile/tablet."""
        pane_mode = getattr(getattr(self, "responsive_state", None), "side_pane_mode", "docked")
        if pane_mode == "docked":
            container = dock.widget()
            if container is not None:
                lay = container.layout()
                if lay is None:
                    lay = QVBoxLayout(container)
                    lay.setContentsMargins(0, 0, 0, 0)
                    lay.setSpacing(0)
                if pane.parentWidget() is not container:
                    pane.setParent(container)
                    lay.addWidget(pane)
            if open_:
                pane.show()
                self._set_pane_open(dock, True)
            else:
                pane.hide()
                self._set_pane_open(dock, False)
        else:
            if dock.isVisible():
                self._set_pane_open(dock, False)
            if pane.parentWidget() is not self.window:
                pane.setParent(self.window)
            if open_:
                pane.show()
                pane.raise_()
                self._reposition_side_overlays()
            else:
                pane.hide()

    def open_accessibility_checker(self) -> Any:
        """Audit the active document and show the Accessibility Checker pane."""
        from solidwriting.ui.phase3_dialogs import (
            AccessibilityCheckerPane,
            audit_document_accessibility,
        )

        if self._a11y_pane is None:
            self._a11y_pane = AccessibilityCheckerPane(
                self.window,
                on_jump=lambda bid: self._jump_to_block(bid),
                on_close=lambda: self._mount_dock_tool_pane(
                    self.a11y_dock, self._a11y_pane, False
                ),
            )
        issues = audit_document_accessibility(
            self.runtime.doc, alt_texts=self._object_alt_texts
        )
        self._a11y_pane.apply_theme(self.theme_name)
        self._a11y_pane.load_issues(issues)
        self._mount_dock_tool_pane(self.a11y_dock, self._a11y_pane, True)
        return self._a11y_pane

    def open_document_tree_inspector(self) -> Any:
        """Open the live Developer Document Tree Inspector & Builder Code pane."""
        from solidwriting.ui.phase3_dialogs import DocumentTreeInspectorPane

        if self._tree_inspector_pane is None:
            self._tree_inspector_pane = DocumentTreeInspectorPane(
                self.window, on_select_block=lambda bid: self._jump_to_block(bid)
            )
        self._tree_inspector_pane.apply_theme(self.theme_name)
        self._tree_inspector_pane.load_document(self.runtime.doc)
        w = max(300, min(360, self.window.width() // 3))
        h = max(340, self.window.height() - 120)
        self._tree_inspector_pane.setGeometry(
            max(0, self.window.width() - w - 8), 96, w, h
        )
        self._tree_inspector_pane.show()
        self._tree_inspector_pane.raise_()
        self._reposition_side_overlays()
        return self._tree_inspector_pane

    def export_document_builder_code(self, target_path: str | Path | None = None) -> str:
        """Generate a standalone Python builder script for the current document."""
        pane = self.open_document_tree_inspector()
        code = pane.builder_code()
        if target_path is not None:
            Path(target_path).write_text(code, encoding="utf-8")
            self.window.statusBar().showMessage(
                f"Exported builder script to {Path(target_path).name}", 3000
            )
            return code
        path_str, _ = QFileDialog.getSaveFileName(
            self.window,
            "Export Python Builder Script",
            "document_builder.py",
            "Python Files (*.py);;All Files (*)",
        )
        if path_str:
            Path(path_str).write_text(code, encoding="utf-8")
            self.window.statusBar().showMessage(
                f"Exported builder script to {Path(path_str).name}", 3000
            )
        return code

    def _chart_spec_for_block(self, block_id: str) -> Any:
        from solidwriting.formats.docx._parser.charts import chart_spec_for_payload

        loc = locate_shape(self.runtime.doc, block_id)
        if loc is None or loc.block.chart is None:
            return None
        return chart_spec_for_payload(loc.block.chart)

    def _chart_sub_element_rect_vp(
        self,
        obj_r: Rect,
        section: str,
        spec: Any,
    ) -> Any:
        from PySide6.QtCore import QRectF

        tl = self._page_to_viewport_xy(obj_r.page_index, obj_r.x, obj_r.y)
        br = self._page_to_viewport_xy(
            obj_r.page_index, obj_r.x + obj_r.width, obj_r.y + obj_r.height
        )
        if tl is None or br is None:
            return None
        x0, y0 = float(tl[0]), float(tl[1])
        w = max(1.0, float(br[0]) - x0)
        h = max(1.0, float(br[1]) - y0)
        if section == "plot_area":
            return QRectF(x0 + w * 0.07, y0 + h * 0.16, w * 0.89, h * 0.66)
        if section == "title":
            return QRectF(x0 + w * 0.25, y0 + h * 0.03, w * 0.50, h * 0.12)
        if section == "legend":
            leg = getattr(spec, "legend_pos", "b")
            if leg == "t":
                return QRectF(x0 + w * 0.22, y0 + h * 0.12, w * 0.56, h * 0.10)
            if leg == "r":
                return QRectF(x0 + w * 0.78, y0 + h * 0.25, w * 0.20, h * 0.45)
            if leg == "l":
                return QRectF(x0 + w * 0.02, y0 + h * 0.25, w * 0.20, h * 0.45)
            return QRectF(x0 + w * 0.22, y0 + h * 0.86, w * 0.56, h * 0.11)
        if section == "axis":
            return QRectF(x0 + w * 0.02, y0 + h * 0.16, w * 0.08, h * 0.66)
        if section == "series":
            return QRectF(x0 + w * 0.12, y0 + h * 0.24, w * 0.78, h * 0.56)
        return None

    def select_chart_sub_element(self, section: str = "chart_area") -> None:
        """Select a sub-element inside the active chart and sync overlay + Inspector."""
        self._selected_chart_element = section
        self._position_chart_and_diagram_overlays()
        insp = getattr(self, "_inspector_body", None)
        if insp is not None and insp.is_open():
            self.open_format_object_pane(self._selected_object, section)

    def select_diagram_node(self, index: int | None) -> None:
        """Highlight an individual node inside the active diagram."""
        self._selected_diagram_node = index
        self._position_chart_and_diagram_overlays()
        pane = getattr(self, "_diagram_text_pane", None)
        if pane is not None and index is not None and shiboken6.isValid(pane):
            pane.select_node(index)

    def _position_chart_and_diagram_overlays(self) -> None:
        """Keep viewport-hosted chart/diagram overlays glued to their document objects."""
        from PySide6.QtCore import QRectF

        from solidwriting.model.document import ShapeBlock, ShapeFillSolid
        from solidwriting.model.text import text_of_runs
        from solidwriting.ui.chart_overlay import ObjectDetailOverlay
        from solidwriting.ui.i18n import tl

        if not shiboken6.isValid(self.view):
            return
        vp = self.view.viewport()
        if vp is None or not hasattr(vp, "width"):
            return
        vp_w = max(120, vp.width())
        vp_h = max(120, vp.height())

        # 1. Edit-only [Text]/[Metin] placeholders for visible diagrams + sub-element frame.
        # Cache diagram block list per document object identity so scrolling
        # non-diagram documents avoids scanning all doc.blocks on every frame.
        doc = self.runtime.doc
        cached_doc_id = getattr(self, "_diagram_overlay_doc_id", None)
        if cached_doc_id != id(doc):
            self._diagram_overlay_doc_id = id(doc)
            self._diagram_overlay_blocks = tuple(
                blk
                for blk in doc.blocks
                if isinstance(blk, ShapeBlock) and blk.diagram is not None and blk.group is not None
            )
        placeholders: list[tuple[QRectF, str, str]] = []
        placeholder_txt = tl("[Text]") or "[Text]"
        for blk in self._diagram_overlay_blocks:
            assert blk.group is not None
            r_diag = object_rect(self.tree, blk.id)
            if r_diag is None:
                continue
            ext_x = max(1.0, float(blk.group.child_extent_x_px))
            ext_y = max(1.0, float(blk.group.child_extent_y_px))
            off_x = float(blk.group.child_offset_x_px)
            off_y = float(blk.group.child_offset_y_px)
            for ch in blk.group.children:
                if ch.shape.width_px < 24.0 or ch.shape.height_px < 18.0:
                    continue
                preset_name = (ch.shape.geometry.preset or "").lower()
                if "arrow" in preset_name or "connector" in preset_name or preset_name == "line":
                    continue
                if not isinstance(ch.shape.fill, ShapeFillSolid):
                    continue
                has_txt = False
                if ch.shape.text is not None:
                    for tb in ch.shape.text.blocks:
                        if isinstance(tb, Paragraph) and text_of_runs(tb.runs).strip():
                            has_txt = True
                            break
                if has_txt:
                    continue
                px0 = r_diag.x + ((ch.x_px - off_x) / ext_x) * r_diag.width
                py0 = r_diag.y + ((ch.y_px - off_y) / ext_y) * r_diag.height
                px1 = px0 + (ch.shape.width_px / ext_x) * r_diag.width
                py1 = py0 + (ch.shape.height_px / ext_y) * r_diag.height
                tl_pt = self._page_to_viewport_xy(r_diag.page_index, px0, py0)
                br_pt = self._page_to_viewport_xy(r_diag.page_index, px1, py1)
                if tl_pt is not None and br_pt is not None:
                    rect_vp = QRectF(
                        float(tl_pt[0]),
                        float(tl_pt[1]),
                        max(1.0, float(br_pt[0]) - float(tl_pt[0])),
                        max(1.0, float(br_pt[1]) - float(tl_pt[1])),
                    )
                    placeholders.append((rect_vp, placeholder_txt, "#ffffff"))

        bid = self._selected_object
        loc = locate_shape(self.runtime.doc, bid) if bid is not None else None
        obj_r = object_rect(self.tree, bid) if bid is not None else None
        is_chart = loc is not None and loc.block.chart is not None
        is_diagram = loc is not None and loc.block.diagram is not None

        sub_rect: QRectF | None = None
        sub_dashed = False
        sub_rotate = False
        if is_chart and bid is not None and obj_r is not None:
            sec = getattr(self, "_selected_chart_element", "chart_area")
            if sec and sec != "chart_area":
                sub_rect = self._chart_sub_element_rect_vp(
                    obj_r, sec, self._chart_spec_for_block(bid)
                )
        elif is_diagram and loc is not None and loc.block.group is not None and obj_r is not None:
            node_idx = getattr(self, "_selected_diagram_node", None)
            solid_kids = [
                ch
                for ch in loc.block.group.children
                if isinstance(ch.shape.fill, ShapeFillSolid)
                and ch.shape.width_px >= 24.0
                and ch.shape.height_px >= 18.0
            ]
            if node_idx is not None and 0 <= node_idx < len(solid_kids):
                ch = solid_kids[node_idx]
                ext_x = max(1.0, float(loc.block.group.child_extent_x_px))
                ext_y = max(1.0, float(loc.block.group.child_extent_y_px))
                off_x = float(loc.block.group.child_offset_x_px)
                off_y = float(loc.block.group.child_offset_y_px)
                px0 = obj_r.x + ((ch.x_px - off_x) / ext_x) * obj_r.width
                py0 = obj_r.y + ((ch.y_px - off_y) / ext_y) * obj_r.height
                px1 = px0 + (ch.shape.width_px / ext_x) * obj_r.width
                py1 = py0 + (ch.shape.height_px / ext_y) * obj_r.height
                tl_pt = self._page_to_viewport_xy(obj_r.page_index, px0, py0)
                br_pt = self._page_to_viewport_xy(obj_r.page_index, px1, py1)
                if tl_pt is not None and br_pt is not None:
                    sub_rect = QRectF(
                        float(tl_pt[0]),
                        float(tl_pt[1]),
                        max(1.0, float(br_pt[0]) - float(tl_pt[0])),
                        max(1.0, float(br_pt[1]) - float(tl_pt[1])),
                    )
                    sub_dashed = True
                    sub_rotate = True

        detail_ov = getattr(self, "_object_detail_overlay", None)
        if detail_ov is None and (placeholders or sub_rect is not None):
            detail_ov = ObjectDetailOverlay(vp)
            self._object_detail_overlay = detail_ov
        if detail_ov is not None and shiboken6.isValid(detail_ov):
            detail_ov.set_state(
                placeholders=placeholders,
                sub_rect=sub_rect,
                sub_dashed=sub_dashed,
                sub_rotate=sub_rotate,
                accent=tokens_for(self.theme_name).accent_fill,
            )

        # Compute whether any part of the selected chart/diagram intersects the viewport.
        obj_in_view = False
        if obj_r is not None:
            tl_obj = self._page_to_viewport_xy(obj_r.page_index, obj_r.x, obj_r.y)
            br_obj = self._page_to_viewport_xy(
                obj_r.page_index, obj_r.x + obj_r.width, obj_r.y + obj_r.height
            )
            if tl_obj is not None and br_obj is not None:
                ox0, oy0 = float(tl_obj[0]), float(tl_obj[1])
                ox1, oy1 = float(br_obj[0]), float(br_obj[1])
                obj_in_view = ox1 > 0.0 and ox0 < float(vp_w) and oy1 > 0.0 and oy0 < float(vp_h)

        # 2. Reposition Chart icon floating toolbar inside viewport beside top-right.
        mobile_vp = vp_w < 600 or self.platform_profile.is_mobile
        bar = getattr(self, "_chart_floating_toolbar", None)
        if bar is not None and shiboken6.isValid(bar):
            if is_chart and obj_r is not None and obj_in_view:
                bar.apply_touch_metrics(mobile_vp)
                tr_pt = self._page_to_viewport_xy(
                    obj_r.page_index, obj_r.x + obj_r.width, obj_r.y
                )
                if tr_pt is not None:
                    ax = max(6, min(vp_w - bar.width() - 6, int(tr_pt[0]) + 8))
                    ay = max(6, min(vp_h - bar.height() - 6, int(tr_pt[1])))
                    bar.move(ax, ay)
                    bar.show()
                    bar.raise_()
                else:
                    bar.hide()
            else:
                bar.hide()
                active_pop = getattr(self, "_active_chart_pop", None)
                if active_pop is not None and shiboken6.isValid(active_pop):
                    active_pop.hide()

        # 3. Reposition inline chart mini-spreadsheet right beneath chart (bottom sheet on mobile).
        inline_sheet = getattr(self, "_chart_inline_data", None)
        sheet_open_for = getattr(self, "_chart_inline_data_open_for", None)
        sheet_wanted = bool(
            inline_sheet is not None
            and shiboken6.isValid(inline_sheet)
            and (
                (sheet_open_for is not None and sheet_open_for == bid)
                or (sheet_open_for is None and not inline_sheet.isHidden())
            )
        )
        if inline_sheet is not None and shiboken6.isValid(inline_sheet):
            if sheet_wanted and is_chart and obj_r is not None and obj_in_view:
                inline_sheet.apply_touch_metrics(mobile_vp)
                if mobile_vp:
                    sh_w = max(220, vp_w - 16)
                    sh_h = max(180, min(320, vp_h // 2))
                    inline_sheet.setGeometry(8, max(8, vp_h - sh_h - 8), sh_w, sh_h)
                    inline_sheet.show()
                    inline_sheet.raise_()
                else:
                    bl_pt = self._page_to_viewport_xy(
                        obj_r.page_index, obj_r.x, obj_r.y + obj_r.height
                    )
                    br_pt = self._page_to_viewport_xy(
                        obj_r.page_index, obj_r.x + obj_r.width, obj_r.y + obj_r.height
                    )
                    if bl_pt is not None and br_pt is not None:
                        chart_w = max(360, min(vp_w - 16, int(round(br_pt[0] - bl_pt[0]))))
                        sh_h = max(168, inline_sheet.height())
                        sx = max(8, min(vp_w - chart_w - 8, int(round(bl_pt[0]))))
                        sy = max(8, min(vp_h - sh_h - 8, int(round(bl_pt[1])) + 10))
                        inline_sheet.setGeometry(sx, sy, chart_w, sh_h)
                        inline_sheet.show()
                        inline_sheet.raise_()
                    else:
                        inline_sheet.hide()
            else:
                inline_sheet.hide()
                if not is_chart or (sheet_open_for is not None and sheet_open_for != bid):
                    self._chart_inline_data_open_for = None

        # 4. Reposition Diagram chevron handle, under-Layout Data button & Diagram Text Pane.
        handle = getattr(self, "_diagram_toggle_handle", None)
        diag_data_btn = getattr(self, "_diagram_under_layout_btn", None)
        diag_pane = getattr(self, "_diagram_text_pane", None)
        diag_open_for = getattr(self, "_diagram_text_pane_open_for", None)
        diag_wanted = bool(
            diag_pane is not None
            and shiboken6.isValid(diag_pane)
            and (
                (diag_open_for is not None and diag_open_for == bid)
                or (diag_open_for is None and not diag_pane.isHidden())
            )
        )
        if is_diagram and obj_r is not None and obj_in_view:
            ml_pt = self._page_to_viewport_xy(
                obj_r.page_index, obj_r.x, obj_r.y + obj_r.height / 2.0
            )
            tl_pt = self._page_to_viewport_xy(obj_r.page_index, obj_r.x, obj_r.y)
            tr_pt = self._page_to_viewport_xy(
                obj_r.page_index, obj_r.x + obj_r.width, obj_r.y
            )
            if handle is not None and shiboken6.isValid(handle) and ml_pt is not None:
                handle.apply_touch_metrics(mobile_vp)
                hx = max(4, min(vp_w - handle.width() - 4, int(ml_pt[0]) - handle.width() - 4))
                hy = max(6, min(vp_h - handle.height() - 6, int(ml_pt[1]) - handle.height() // 2))
                handle.move(hx, hy)
                handle.set_expanded(diag_wanted)
                handle.show()
                handle.raise_()
            if diag_data_btn is not None and shiboken6.isValid(diag_data_btn):
                sz = 44 if mobile_vp else 26
                diag_data_btn.setFixedSize(sz, sz)
                flyout = getattr(self, "_layout_flyout", None)
                if flyout is not None and not flyout.isHidden():
                    bx = flyout.x()
                    by = flyout.y() + flyout.height() + 4
                elif tr_pt is not None:
                    bx = int(tr_pt[0]) + 6
                    by = int(tr_pt[1]) + sz + 6
                else:
                    bx, by = -100, -100
                if bx >= 0 and by >= 0:
                    bx = max(4, min(vp_w - sz - 4, bx))
                    by = max(4, min(vp_h - sz - 4, by))
                    diag_data_btn.move(bx, by)
                    diag_data_btn.show()
                    diag_data_btn.raise_()
                else:
                    diag_data_btn.hide()
            if diag_pane is not None and shiboken6.isValid(diag_pane):
                diag_pane.apply_touch_metrics(mobile_vp)
                if diag_wanted and tl_pt is not None:
                    if mobile_vp:
                        dw = max(220, vp_w - 16)
                        dh = max(200, min(320, vp_h // 2))
                        diag_pane.setGeometry(8, max(8, vp_h - dh - 8), dw, dh)
                    else:
                        dh = max(235, min(360, vp_h - 32))
                        avail_left = int(tl_pt[0]) - 24
                        dw = max(185, min(250, avail_left - 6)) if avail_left >= 190 else 200
                        dx = max(6, min(vp_w - dw - 6, int(tl_pt[0]) - dw - 22))
                        dy = max(6, min(vp_h - dh - 6, int(tl_pt[1])))
                        diag_pane.setGeometry(dx, dy, dw, dh)
                    diag_pane.show()
                    diag_pane.raise_()
                    if handle is not None and shiboken6.isValid(handle):
                        handle.raise_()
                else:
                    diag_pane.hide()
        else:
            if handle is not None and shiboken6.isValid(handle):
                handle.hide()
            if diag_data_btn is not None and shiboken6.isValid(diag_data_btn):
                diag_data_btn.hide()
            if diag_pane is not None and shiboken6.isValid(diag_pane):
                diag_pane.hide()
            if not is_diagram or (diag_open_for is not None and diag_open_for != bid):
                self._diagram_text_pane_open_for = None

    def _sync_object_overlays(self) -> None:
        """Show/hide floating Chart buttons, Diagram handle/Text Pane, and Inspector."""
        from solidwriting.ui.chart_overlay import (
            ChartElementsPopover,
            ChartFiltersPopover,
            ChartFloatingToolbar,
            ChartLayoutPopover,
            ChartStyleColorPopover,
        )
        from solidwriting.ui.diagram_overlay import DiagramToggleHandle

        bid = self._selected_object
        loc = locate_shape(self.runtime.doc, bid) if bid is not None else None
        is_chart = loc is not None and loc.block.chart is not None
        is_diagram = loc is not None and loc.block.diagram is not None
        vp = self.view.viewport()

        if not is_chart:
            self._selected_chart_element = "chart_area"
        if not is_diagram:
            self._selected_diagram_node = None

        bar = getattr(self, "_chart_floating_toolbar", None)
        if is_chart and bid is not None:
            flyout = getattr(self, "_layout_flyout", None)
            if flyout is not None:
                flyout.hide_all()
            if bar is None:
                def _on_layout(anchor: Any) -> None:
                    cur_bid = self._selected_object
                    if not cur_bid:
                        return

                    def _apply_wrap(mode: str) -> None:
                        if mode in ("block", "square"):
                            self.runtime.dispatch(
                                set_shape_props(
                                    cur_bid, ShapePropsPatch(wrap=mode, anchor=None)  # type: ignore[arg-type]
                                )
                            )
                        else:
                            from solidwriting.editor.commands import set_shape_layer

                            self.runtime.dispatch(
                                set_shape_layer(cur_bid, mode == "behind")
                            )

                    pop_layout: Any = ChartLayoutPopover(
                        self.theme_name,
                        on_wrap=_apply_wrap,
                        on_more=lambda: self.open_format_object_pane(cur_bid, "chart_area"),
                        parent=self.window,
                    )
                    self._active_chart_pop: Any = pop_layout
                    pop_layout.show_beside(anchor)

                def _on_elements(anchor: Any) -> None:
                    cur_bid = self._selected_object
                    spec = self._chart_spec_for_block(cur_bid) if cur_bid else None
                    if not cur_bid or spec is None:
                        return
                    from solidwriting.editor.commands import update_chart_cmd

                    pop = ChartElementsPopover(
                        spec,
                        self.theme_name,
                        on_change=lambda sp: self.runtime.dispatch(update_chart_cmd(cur_bid, sp)),
                        parent=self.window,
                    )
                    self._active_chart_pop = pop
                    pop.show_beside(anchor)

                def _on_styles(anchor: Any) -> None:
                    cur_bid = self._selected_object
                    spec = self._chart_spec_for_block(cur_bid) if cur_bid else None
                    if not cur_bid or spec is None:
                        return
                    from solidwriting.editor.commands import update_chart_cmd

                    pop = ChartStyleColorPopover(
                        spec,
                        self.theme_name,
                        on_change=lambda sp: self.runtime.dispatch(update_chart_cmd(cur_bid, sp)),
                        parent=self.window,
                    )
                    self._active_chart_pop = pop
                    pop.show_beside(anchor)

                def _on_filters(anchor: Any) -> None:
                    cur_bid = self._selected_object
                    spec = self._chart_spec_for_block(cur_bid) if cur_bid else None
                    if not cur_bid or spec is None:
                        return
                    from solidwriting.editor.commands import update_chart_cmd

                    pop = ChartFiltersPopover(
                        spec,
                        self.theme_name,
                        on_apply=lambda sp: self.runtime.dispatch(update_chart_cmd(cur_bid, sp)),
                        on_select_data=lambda: self.open_chart_inline_data_editor(cur_bid),
                        parent=self.window,
                    )
                    self._active_chart_pop = pop
                    pop.show_beside(anchor)

                bar = ChartFloatingToolbar(
                    vp,
                    on_layout=_on_layout,
                    on_elements=_on_elements,
                    on_styles=_on_styles,
                    on_filters=_on_filters,
                    on_edit_data=lambda _b: self.open_chart_inline_data_editor(
                        self._selected_object
                    ),
                )
                self._chart_floating_toolbar = bar
            bar.apply_theme(self.theme_name)
        elif bar is not None:
            bar.hide()

        handle = getattr(self, "_diagram_toggle_handle", None)
        diag_data_btn = getattr(self, "_diagram_under_layout_btn", None)
        if is_diagram and bid is not None:
            if handle is None:
                handle = DiagramToggleHandle(
                    vp,
                    on_toggle=lambda: self.toggle_diagram_text_pane(self._selected_object),
                )
                self._diagram_toggle_handle = handle
            handle.apply_theme(self.theme_name)
            if diag_data_btn is None:
                from solidwriting.ui.ribbon_widgets import set_control_icon

                diag_data_btn = QToolButton(vp)
                diag_data_btn.setObjectName("sw-diagram-layout-data-btn")
                diag_data_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                diag_data_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                diag_data_btn.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)
                diag_data_btn.setToolTip("Open / Close Diagram Text Pane")
                diag_data_btn.setAccessibleName("Open / Close Diagram Text Pane")
                diag_data_btn.setFixedSize(26, 26)
                diag_data_btn.clicked.connect(
                    lambda _c=False: self.toggle_diagram_text_pane(self._selected_object)
                )
                self._diagram_under_layout_btn = diag_data_btn
            tok_d = tokens_for(self.theme_name)
            diag_data_btn.setStyleSheet(
                f"QToolButton {{ background: {tok_d.surface_card}; color: {tok_d.ink_primary}; "
                f"border: 1px solid {tok_d.border_strong}; border-radius: 5px; padding: 0px; }}"
                f"QToolButton:hover {{ background: {tok_d.surface_hover}; "
                f"border-color: {tok_d.accent_fill}; }}"
            )
            from solidwriting.ui.icons import ICONS
            from solidwriting.ui.ribbon_widgets import set_control_icon

            set_control_icon(diag_data_btn, ICONS["outline"], 15, ink=tok_d.ink_primary)
        else:
            if handle is not None:
                handle.hide()
            if diag_data_btn is not None:
                diag_data_btn.hide()

        self._position_chart_and_diagram_overlays()

        insp = getattr(self, "_inspector_body", None)
        if insp is not None and insp.is_open():
            insp.rebuild()

    def _prepare_inspector_object_format_widget(self) -> Any:
        """Create or refresh FormatObjectPane for native embedding inside InspectorPane."""
        from solidwriting.editor.commands import update_chart_cmd
        from solidwriting.ui.format_object_pane import FormatObjectPane

        bid = self._selected_object
        if not bid:
            return None
        loc = locate_shape(self.runtime.doc, bid)
        img_loc = locate_image(self.runtime.doc, bid) if loc is None else None
        if loc is None and img_loc is None:
            return None
        inspector = self._inspector_body
        parent_w: QWidget = inspector.body if inspector is not None else self.window
        pane = getattr(self, "_format_object_pane", None)
        if pane is None or not shiboken6.isValid(pane):
            def _on_resize(target_id: str, w_px: float, h_px: float) -> None:
                if locate_image(self.runtime.doc, target_id) is not None:
                    self.runtime.dispatch(
                        set_image_props(
                            target_id, ImagePropsPatch(width_px=w_px, height_px=h_px)
                        )
                    )
                else:
                    self.runtime.dispatch(
                        set_shape_props(
                            target_id, ShapePropsPatch(width_px=w_px, height_px=h_px)
                        )
                    )

            def _on_alt(target_id: str, txt: str) -> None:
                self._object_alt_texts[target_id] = txt
                if locate_image(self.runtime.doc, target_id) is not None:
                    self.runtime.dispatch(
                        set_image_props(target_id, ImagePropsPatch(alt_text=txt))
                    )
                elif locate_shape(self.runtime.doc, target_id) is not None:
                    self.runtime.dispatch(
                        set_shape_props(target_id, ShapePropsPatch(alt_text=txt))
                    )

            def _on_fill_stroke(
                target_id: str, fill: str | None, stroke: str | None
            ) -> None:
                if locate_shape(self.runtime.doc, target_id) is None:
                    return
                from solidwriting.model.document import (
                    ShapeFillNone,
                    ShapeFillSolid,
                    ShapeStrokeNone,
                    ShapeStrokeSolid,
                )

                self.runtime.dispatch(
                    set_shape_props(
                        target_id,
                        ShapePropsPatch(
                            fill=ShapeFillSolid(color=fill) if fill else ShapeFillNone(),
                            stroke=(
                                ShapeStrokeSolid(color=stroke, width_pt=1.0)
                                if stroke
                                else ShapeStrokeNone()
                            ),
                        ),
                    )
                )

            def _on_effects(target_id: str, shadow: bool, glow: bool, soft: bool) -> None:
                from solidwriting.model.document import (
                    ShapeStroke,
                    ShapeStrokeNone,
                    ShapeStrokeSolid,
                )
                from solidwriting.model.ops import ShapePropsPatch

                if not hasattr(self, "_object_effects"):
                    self._object_effects: dict[str, tuple[bool, bool, bool]] = {}
                self._object_effects[target_id] = (shadow, glow, soft)
                stroke: ShapeStroke
                if glow:
                    stroke = ShapeStrokeSolid(color="#3b82f6", width_pt=2.5)
                elif shadow:
                    stroke = ShapeStrokeSolid(color="#334155", width_pt=1.75)
                elif soft:
                    stroke = ShapeStrokeSolid(color="#94a3b8", width_pt=0.75)
                else:
                    stroke = ShapeStrokeNone()
                self.runtime.dispatch(set_shape_props(target_id, ShapePropsPatch(stroke=stroke)))

            pane = FormatObjectPane(
                parent_w,
                on_update_chart=lambda tid, sp: self.runtime.dispatch(update_chart_cmd(tid, sp)),
                on_resize_object=_on_resize,
                on_set_alt_text=_on_alt,
                on_set_fill_stroke=_on_fill_stroke,
                on_set_effects=_on_effects,
                on_section_changed=self.select_chart_sub_element,
            )
            pane.set_embedded_mode(True)
            self._format_object_pane = pane
        pane.apply_theme(self.theme_name)
        if img_loc is not None:
            img = img_loc.image
            pane.load_object(
                bid,
                section="image",
                chart_spec=None,
                width_px=float(img.width_px or 240.0),
                height_px=float(img.height_px or 180.0),
                alt_text=self._object_alt_texts.get(bid, img.alt_text or ""),
                fill_color=None,
                stroke_color=None,
            )
            return pane
        assert loc is not None
        is_chart = loc.block.chart is not None
        if is_chart:
            section = getattr(self, "_selected_chart_element", "chart_area")
        elif loc.block.diagram is not None:
            section = "diagram"
        elif loc.block.text is not None:
            section = "textbox"
        else:
            section = "shape"
        spec = self._chart_spec_for_block(bid) if is_chart else None
        pane.load_object(
            bid,
            section=section,  # type: ignore[arg-type]
            chart_spec=spec,
            width_px=loc.block.width_px,
            height_px=loc.block.height_px,
            alt_text=self._object_alt_texts.get(bid, loc.block.alt_text or ""),
            fill_color=getattr(loc.block.fill, "color", None),
            stroke_color=getattr(loc.block.stroke, "color", None),
        )
        return pane

    def open_format_object_pane(
        self,
        block_id: str | None = None,
        section: str = "chart_area",
    ) -> Any:
        """Open the right-hand Inspector focused on the Format Object section."""
        bid = block_id or self._selected_object
        if not bid:
            return None
        loc = locate_shape(self.runtime.doc, bid)
        img_loc = locate_image(self.runtime.doc, bid) if loc is None else None
        if loc is None and img_loc is None:
            return None
        if loc is not None and loc.block.chart is not None:
            self._selected_chart_element = section
        self.set_inspector_open(True)
        inspector = self.ensure_inspector()
        pane = self._prepare_inspector_object_format_widget()
        if inspector is not None and pane is not None:
            inspector.set_object_format_widget(pane)
            inspector.rebuild()
        self._position_chart_and_diagram_overlays()
        return pane

    def open_chart_inline_data_editor(self, block_id: str | None = None) -> Any:
        """Open the compact floating mini-spreadsheet right beneath the selected chart."""
        from solidwriting.editor.commands import update_chart_cmd
        from solidwriting.ui.chart_overlay import ChartInlineDataOverlay

        bid = block_id or self._selected_object
        if not bid:
            return None
        spec = self._chart_spec_for_block(bid)
        if spec is None:
            return None
        sheet = getattr(self, "_chart_inline_data", None)
        if sheet is None or not shiboken6.isValid(sheet):
            def _on_sheet_close() -> None:
                self._chart_inline_data_open_for = None

            sheet = ChartInlineDataOverlay(
                self.view.viewport(),
                on_update_chart=lambda tid, sp: self.runtime.dispatch(update_chart_cmd(tid, sp)),
                on_open_in_solidsheets=self.open_chart_in_solidsheets,
                on_close=_on_sheet_close,
            )
            self._chart_inline_data = sheet
        self._chart_inline_data_open_for = bid
        sheet.apply_theme(self.theme_name)
        sheet.load_chart(bid, spec)
        sheet.show()
        self._position_chart_and_diagram_overlays()
        return sheet

    def toggle_diagram_text_pane(self, block_id: str | None = None) -> Any:
        """Toggle the floating live Diagram Text Pane ('Type your text here')."""
        from solidwriting.editor.commands import default_diagram_spec, update_diagram_cmd
        from solidwriting.formats.docx._parser.charts import diagram_spec_for_block
        from solidwriting.ui.diagram_overlay import DiagramTextPaneOverlay

        bid = block_id or self._selected_object
        if not bid:
            return None
        loc = locate_shape(self.runtime.doc, bid)
        if loc is None or loc.block.diagram is None:
            return None
        pane = getattr(self, "_diagram_text_pane", None)
        if pane is None or not shiboken6.isValid(pane):
            def _on_diag_close() -> None:
                self._diagram_text_pane_open_for = None
                h = getattr(self, "_diagram_toggle_handle", None)
                if h is not None and shiboken6.isValid(h):
                    h.set_expanded(False)

            pane = DiagramTextPaneOverlay(
                self.view.viewport(),
                on_update_diagram=lambda tid, sp: self.runtime.dispatch(
                    update_diagram_cmd(tid, sp)
                ),
                on_select_node=self.select_diagram_node,
                on_close=_on_diag_close,
            )
            self._diagram_text_pane = pane
        if pane.isVisible() and getattr(pane, "_block_id", None) == bid:
            self._diagram_text_pane_open_for = None
            pane.hide()
            self._position_chart_and_diagram_overlays()
            return pane
        spec = diagram_spec_for_block(loc.block) or default_diagram_spec("process")
        self._diagram_text_pane_open_for = bid
        pane.apply_theme(self.theme_name)
        pane.load_diagram(bid, spec)
        pane.show()
        self._selected_diagram_node = 0
        self._position_chart_and_diagram_overlays()
        return pane

    def open_chart_data_editor(self, block_id: str | None = None) -> None:
        from solidwriting.editor.commands import update_chart_cmd
        from solidwriting.ui.chart_data_dialog import ChartDataDialog

        bid = block_id or self._selected_object
        if not bid:
            return
        spec = self._chart_spec_for_block(bid)
        if spec is None:
            return
        dlg = ChartDataDialog(
            spec,
            self.window,
            on_open_in_solidsheets=lambda: self.open_chart_in_solidsheets(bid),
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.runtime.dispatch(update_chart_cmd(bid, dlg.result_spec()))

    def open_chart_in_solidsheets(self, block_id: str | None = None) -> None:
        from unified_libs.ooxml.chart_writer import build_embedded_chart_xlsx

        from solidwriting.integrations.meshranium.client import (
            send_edit_embedded_chart_or_launch,
        )

        bid = block_id or self._selected_object
        if not bid:
            return
        loc = locate_shape(self.runtime.doc, bid)
        if loc is None or loc.block.chart is None:
            return
        xlsx = loc.block.chart.xlsx_bytes
        if not xlsx:
            spec = self._chart_spec_for_block(bid)
            if spec is not None:
                xlsx = build_embedded_chart_xlsx(spec)
        if not xlsx:
            return
        resp = send_edit_embedded_chart_or_launch(
            block_id=bid,
            xlsx_bytes=xlsx,
            title=loc.block.alt_text or "Chart Data",
        )
        if resp is not None and resp.status == "ok":
            self.flash_status("Opened chart data in SolidSheets.")
            return
        self.flash_status(
            "SolidSheets is not running — opened the inline Chart Data sheet instead."
        )
        self.open_chart_inline_data_editor(bid)

    def toggle_chart_data_labels(self, block_id: str | None = None) -> None:
        from solidwriting.editor.commands import update_chart_cmd

        bid = block_id or self._selected_object
        if not bid:
            return
        spec = self._chart_spec_for_block(bid)
        if spec is not None:
            self.runtime.dispatch(
                update_chart_cmd(bid, replace(spec, show_data_labels=not spec.show_data_labels))
            )

    def open_diagram_editor(self, block_id: str | None = None) -> None:
        from solidwriting.editor.commands import default_diagram_spec, update_diagram_cmd
        from solidwriting.formats.docx._parser.charts import diagram_spec_for_block
        from solidwriting.ui.chart_data_dialog import DiagramEditorDialog

        bid = block_id or self._selected_object
        if not bid:
            return
        loc = locate_shape(self.runtime.doc, bid)
        if loc is None or loc.block.diagram is None:
            return
        spec = diagram_spec_for_block(loc.block) or default_diagram_spec("process")
        dlg = DiagramEditorDialog(spec, self.window)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.runtime.dispatch(update_diagram_cmd(bid, dlg.result_spec()))

    def add_diagram_shape(self, block_id: str | None = None) -> None:
        from unified_libs.ooxml.diagrams import DiagramNode

        from solidwriting.editor.commands import default_diagram_spec, update_diagram_cmd
        from solidwriting.formats.docx._parser.charts import diagram_spec_for_block

        bid = block_id or self._selected_object
        if not bid:
            return
        loc = locate_shape(self.runtime.doc, bid)
        if loc is None or loc.block.diagram is None:
            return
        spec = diagram_spec_for_block(loc.block) or default_diagram_spec("process")
        nxt = len(spec.nodes) + 1
        self.runtime.dispatch(
            update_diagram_cmd(
                bid,
                replace(spec, nodes=(*spec.nodes, DiagramNode(id=f"n{nxt}", text=f"Item {nxt}"))),
            )
        )

    def reset_diagram_graphic(self, block_id: str | None = None) -> None:
        from unified_libs.ooxml.diagrams import DEFAULT_DIAGRAM_PALETTE

        from solidwriting.editor.commands import default_diagram_spec, update_diagram_cmd
        from solidwriting.formats.docx._parser.charts import diagram_spec_for_block

        bid = block_id or self._selected_object
        if not bid:
            return
        loc = locate_shape(self.runtime.doc, bid)
        if loc is None or loc.block.diagram is None:
            return
        spec = diagram_spec_for_block(loc.block) or default_diagram_spec("process")
        self.runtime.dispatch(
            update_diagram_cmd(bid, replace(spec, palette=DEFAULT_DIAGRAM_PALETTE))
        )

    def export_builder_code(self) -> str:
        from solidwriting.editor.paragraph_tools import export_builder_python_code

        return export_builder_python_code(self.runtime.doc)

    def open_mail_merge_dialog(self, *, show_modal: bool = True) -> Any:
        from solidwriting.ui.phase3_dialogs import MailMergeDialog, MailMergeEngine

        if self._mail_merge_engine is None:
            self._mail_merge_engine = MailMergeEngine()
        sample = "\n".join(
            "".join(r.text for r in b.runs)
            for b in self.runtime.doc.blocks
            if isinstance(b, Paragraph)
        )
        dlg = MailMergeDialog(
            self.window,
            engine=self._mail_merge_engine,
            sample_template=sample,
            on_insert_field=lambda token: self.runtime.dispatch(insert_text(token)),
        )
        if show_modal:
            dlg.setModal(False)
            dlg.show()
        return dlg

    def insert_quick_table(self, preset_key: str = "tabular_list") -> bool:
        """Insert a populated Quick Table preset at the caret as one undoable edit."""
        from solidwriting.editor.commands import insert_block_fragment
        from solidwriting.editor.paragraph_tools import make_quick_table
        from solidwriting.input.clipboard import BlockFragment

        if self.runtime.mode != "edit" or self.runtime.selection is None:
            return False
        table = make_quick_table(preset_key)
        before_doc = self.runtime.doc
        self.runtime.dispatch(insert_block_fragment(BlockFragment(blocks=(table,))))
        changed = self.runtime.doc is not before_doc
        if changed:
            self.focus_editor()
        return changed

    def convert_selection_to_table(self, delimiter: str = "\t") -> bool:
        """Convert selected text (or current paragraph) into a populated Table block."""
        from solidwriting.editor.commands import insert_block_fragment
        from solidwriting.editor.paragraph_tools import (
            convert_text_to_table_rows,
            rows_to_table_block,
        )
        from solidwriting.input.clipboard import BlockFragment
        from solidwriting.model.text import text_of_runs

        if self.runtime.mode != "edit" or self.runtime.selection is None:
            return False
        sel = self.runtime.selection
        payload = self.clipboard_payload()
        text = payload.text if payload is not None else ""
        if not text and sel.is_collapsed:
            blk = block_by_id(self.runtime.doc, sel.focus.block_id)
            if isinstance(blk, Paragraph):
                para_text = text_of_runs(blk.runs)
                if para_text.strip():
                    text = para_text
                    self.runtime.selection = DocSelection(
                        anchor=DocPosition(blk.id, 0),
                        focus=DocPosition(blk.id, u16_len(para_text)),
                    )
        if not text.strip():
            return False
        rows = convert_text_to_table_rows(text, delimiter=delimiter)
        table = rows_to_table_block(rows, header_row=False)
        before_doc = self.runtime.doc
        self.runtime.dispatch(insert_block_fragment(BlockFragment(blocks=(table,))))
        changed = self.runtime.doc is not before_doc
        if changed:
            self.focus_editor()
        return changed

    def add_citation_source(self, source: Any) -> None:
        """Register or update a bibliographic CitationSource by tag."""
        tag = getattr(source, "tag", "")
        self._citation_sources = [s for s in self._citation_sources if getattr(s, "tag", "") != tag]
        self._citation_sources.append(source)

    def _append_empty_paragraph(self, at_index: int | None = None) -> DocPosition:
        """Insert a fresh empty body paragraph and return its start position."""
        from solidwriting.editor.commands import tr
        from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
        from solidwriting.model.document import Run
        from solidwriting.model.ops import InsertBlockOp

        pid = fresh_block_id()
        para = Paragraph(
            id=pid,
            revision=0,
            runs=(Run(text="", style=DEFAULT_CHAR_STYLE),),
            style=DEFAULT_PARA_STYLE,
        )
        blocks = self.runtime.doc.blocks
        idx = len(blocks) if at_index is None else max(0, min(at_index, len(blocks)))
        pos = DocPosition(pid, 0)
        self.runtime.commit(
            tr(
                [InsertBlockOp(index=idx, block=para)],
                DocSelection(anchor=pos, focus=pos),
                "command",
            )
        )
        return pos

    def _ensure_paragraph_selection(self) -> None:
        if self.runtime.selection is not None:
            return
        from solidwriting.model.text import text_of_runs

        for blk in self.runtime.doc.blocks:
            if isinstance(blk, Paragraph):
                pos = DocPosition(blk.id, u16_len(text_of_runs(blk.runs)))
                self.runtime.selection = DocSelection(anchor=pos, focus=pos)
                return
        if not self.readonly and self.runtime.mode == "edit":
            pos = self._append_empty_paragraph()
            self.runtime.selection = DocSelection(anchor=pos, focus=pos)

    def _ensure_caret_paragraph(self) -> DocPosition | None:
        """Return a valid paragraph caret position, seeding one for object-only docs."""
        if self.readonly or self.runtime.mode != "edit":
            return None
        from solidwriting.model.text import text_of_runs

        for blk in reversed(self.runtime.doc.blocks):
            if isinstance(blk, Paragraph):
                return DocPosition(blk.id, u16_len(text_of_runs(blk.runs)))
        return self._append_empty_paragraph()

    def _exit_object_to_caret(self, insert_after_if_needed: bool) -> bool:
        """Deselect the active object and place a typing caret beside or after it."""
        selected = self._selected_object
        if selected is None:
            return False
        from solidwriting.model.text import text_of_runs

        blocks = self.runtime.doc.blocks
        obj_idx = next((i for i, b in enumerate(blocks) if b.id == selected), None)
        self.select_object(None)
        if self.readonly or self.runtime.mode != "edit":
            return True
        pos: DocPosition | None = None
        if obj_idx is not None:
            if obj_idx + 1 < len(blocks) and isinstance(blocks[obj_idx + 1], Paragraph):
                pos = DocPosition(blocks[obj_idx + 1].id, 0)
            elif insert_after_if_needed:
                pos = self._append_empty_paragraph(obj_idx + 1)
            elif obj_idx > 0 and isinstance(blocks[obj_idx - 1], Paragraph):
                prev_para = blocks[obj_idx - 1]
                assert isinstance(prev_para, Paragraph)
                pos = DocPosition(prev_para.id, u16_len(text_of_runs(prev_para.runs)))
        if pos is None:
            pos = self._ensure_caret_paragraph()
        if pos is not None:
            self.set_selection(DocSelection(anchor=pos, focus=pos))
            self.view.viewport().setFocus()
        return True

    def insert_citation(self, source: Any, style: str | None = None) -> str:
        """Register a citation source and insert its formatted inline citation at caret."""
        from solidwriting.editor.paragraph_tools import format_inline_citation

        self._ensure_paragraph_selection()
        self.add_citation_source(source)
        active_style = cast(Any, style or self._citation_style)
        idx = len(self._citation_sources)
        token = format_inline_citation(source, active_style, index=idx)
        self.runtime.dispatch(insert_text(token))
        self.focus_editor()
        return token

    def insert_bibliography(self, style: str | None = None) -> int:
        """Insert formatted bibliography entries for all registered citation sources."""
        from solidwriting.editor.paragraph_tools import format_bibliography_entry

        if not self._citation_sources:
            self.flash_status("Add at least one citation before inserting a bibliography.")
            return 0
        self._ensure_paragraph_selection()
        active_style = cast(Any, style or self._citation_style)
        entries = [
            format_bibliography_entry(src, active_style, index=i + 1)
            for i, src in enumerate(self._citation_sources)
        ]
        block_text = "Bibliography\n" + "\n".join(entries)
        self.runtime.dispatch(insert_text(block_text))
        self.focus_editor()
        return len(entries)

    def set_citation_style(self, style: str) -> str:
        """Select active bibliography/citation style (APA, MLA, Chicago, IEEE)."""
        chosen = style if style in ("APA", "MLA", "Chicago", "IEEE") else "APA"
        self._citation_style = chosen
        self.flash_status(f"Citation style: {chosen}")
        return chosen

    def open_insert_citation_dialog(self) -> Any:
        """Open a non-blocking citation dialog and insert the source on accept."""
        from PySide6.QtWidgets import (
            QComboBox,
            QDialogButtonBox,
            QFormLayout,
            QLineEdit,
            QVBoxLayout,
        )

        from solidwriting.editor.paragraph_tools import CitationSource
        from solidwriting.ui.mobile_sheet import AdaptiveDialog
        from solidwriting.ui.responsive import clamp_dialog_size

        dlg = AdaptiveDialog(self.window)
        dlg.setWindowTitle("Insert Citation")
        dlg.setAutoFillBackground(True)
        dlg.setPalette(build_palette(self.theme_name))
        lay = QVBoxLayout(dlg)
        form = QFormLayout()
        style_box = QComboBox(dlg)
        style_box.addItems(["APA", "MLA", "Chicago", "IEEE"])
        style_box.setCurrentText(self._citation_style)
        author_in = QLineEdit(dlg)
        author_in.setPlaceholderText("e.g. Lovelace, A.")
        title_in = QLineEdit(dlg)
        title_in.setPlaceholderText("e.g. Notes on the Analytical Engine")
        year_in = QLineEdit(dlg)
        year_in.setPlaceholderText("e.g. 1843")
        pub_in = QLineEdit(dlg)
        form.addRow("Style:", style_box)
        form.addRow("Author:", author_in)
        form.addRow("Title:", title_in)
        form.addRow("Year:", year_in)
        form.addRow("Publisher:", pub_in)
        lay.addLayout(form)
        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            dlg,
        )
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        lay.addWidget(btns)
        cw, ch = clamp_dialog_size(
            380,
            260,
            max(260, self.window.width()),
            max(220, self.window.height()),
        )
        dlg.resize(cw, ch)
        dlg.configure_mobile_sheet(
            prefix="sw-citation",
            title="Insert Citation",
            theme=self.theme_name,
            on_dismiss=dlg.reject,
            desired_width=cw,
            desired_height=ch,
            root_layout=lay,
        )

        def _apply_citation() -> None:
            if dlg.result() != dlg.DialogCode.Accepted:
                return
            self._citation_style = style_box.currentText()
            src = CitationSource(
                tag=f"src-{len(self._citation_sources) + 1}",
                author=author_in.text().strip() or "Author",
                title=title_in.text().strip() or "Untitled",
                year=year_in.text().strip() or "n.d.",
                publisher=pub_in.text().strip(),
            )
            self.insert_citation(src, self._citation_style)

        def _clear_citation_dialog() -> None:
            if self._citation_dialog is dlg:
                self._citation_dialog = None

        dlg.accepted.connect(_apply_citation)
        dlg.finished.connect(_clear_citation_dialog)
        self._citation_dialog = dlg
        pin_text_ink_deep(dlg, theme=self.theme_name)
        dlg.setModal(False)
        dlg.show()
        return dlg

    def toggle_read_mode(self, enabled: bool | None = None) -> bool:
        """Toggle Read Mode: lock to view-only, hide Ribbon, show Reading Mode bar."""
        from solidwriting.ui.phase3_dialogs import ReadingModeToolbar

        target = (not self._read_mode_active) if enabled is None else bool(enabled)
        self._read_mode_active = target
        if target:
            if self._pre_read_mode is None:
                self._pre_read_mode = self.runtime.mode
            self.runtime.set_mode("view")
            if self.platform_profile.is_mobile:
                self.toolbar._title_bar.setVisible(True)
                self.toolbar._top_strip.setVisible(False)
                self.toolbar.set_collapsed(True)
            else:
                self.toolbar.setVisible(False)
            if self._reading_mode_bar is None:
                self._reading_mode_bar = ReadingModeToolbar(
                    self.view.viewport(),
                    on_paper_color=self._apply_read_mode_paper,
                    on_zoom_scale=lambda z: self.set_zoom(z),
                    on_exit=lambda: (self.toggle_read_mode(False), None)[1],
                )
            self._reading_mode_bar.apply_theme(self.theme_name)
            self._apply_screen_paper()
            self._position_reading_mode_bar()
            self._reading_mode_bar.show()
            self._reading_mode_bar.raise_()
        else:
            if self._reading_mode_bar is not None:
                self._reading_mode_bar.hide()
                self._reading_mode_bar.reset_paper_choice()
            self._read_mode_paper_color = "None"
            prev = self._pre_read_mode or "edit"
            self._pre_read_mode = None
            if not self.readonly:
                self.runtime.set_mode(prev)
            self._apply_screen_paper()
            self.apply_responsive_layout(self.window.width(), self.window.height())
        return self._read_mode_active

    def _apply_read_mode_paper(self, name: str) -> None:
        self._read_mode_paper_color = name
        self._apply_screen_paper()

    def _position_reading_mode_bar(self) -> None:
        bar = getattr(self, "_reading_mode_bar", None)
        if bar is None or not shiboken6.isValid(bar):
            return
        vp = self.view.viewport()
        width = max(240, vp.width() if vp.width() > 0 else self.window.width())
        bar.set_compact(width < 560)
        bar.setGeometry(0, 0, width, bar.preferred_height())
        if not bar.isHidden():
            bar.raise_()

    def toggle_markdown_source(self, enabled: bool | None = None) -> Any:
        """Toggle the live Markdown Source editor panel."""
        from solidwriting.formats.markdown import export_markdown
        from solidwriting.ui.phase3_dialogs import MarkdownSourceOverlay

        if self._markdown_overlay is None:
            self._markdown_overlay = MarkdownSourceOverlay(
                self.window,
                on_apply_markdown=self._apply_markdown_source,
                on_close=lambda: self.toggle_markdown_source(False),
            )
        is_open = (
            not self.markdown_dock.isHidden()
            if self._markdown_overlay.parentWidget() is self.markdown_dock.widget()
            else not self._markdown_overlay.isHidden()
        )
        show_now = (not is_open) if enabled is None else bool(enabled)
        if show_now:
            md_raw = export_markdown(self.runtime.doc)
            md_text = (
                md_raw.decode("utf-8", errors="replace")
                if isinstance(md_raw, bytes)
                else str(md_raw)
            )
            self._markdown_overlay.apply_theme(self.theme_name)
            self._markdown_overlay.set_markdown(md_text)
            self._markdown_source_doc = self.runtime.doc
            self._markdown_source_text = md_text
            self._mount_dock_tool_pane(self.markdown_dock, self._markdown_overlay, True)
        else:
            self._mount_dock_tool_pane(self.markdown_dock, self._markdown_overlay, False)
        return self._markdown_overlay

    def _apply_markdown_source(self, source: str) -> None:
        """Apply a source edit as one undoable document transaction."""
        from solidwriting.editor.commands import tr
        from solidwriting.formats.markdown import run_markdown_import
        from solidwriting.model.ops import SetDocumentOp

        if self.runtime.mode != "edit":
            self.flash_status("Switch to Editing to apply Markdown source.")
            return
        if self.runtime.doc is not self._markdown_source_doc:
            self.flash_status("The document changed. Reopen Markdown Source before applying.")
            return
        if source == self._markdown_source_text:
            self.flash_status("Markdown source is unchanged.")
            return
        doc = self.runtime.doc
        if (self.runtime.review.threads or self.runtime.review.suggestions
                or doc.comments or doc.revisions):
            self.flash_status("Resolve comments and tracked changes before applying Markdown.")
            return
        decision = QMessageBox.question(
            self.window,
            "Apply Markdown Source",
            "Applying Markdown replaces the document body and may remove formatting, "
            "objects, notes, and other content that Markdown does not represent. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if decision != QMessageBox.StandardButton.Yes:
            return
        if self.runtime.doc is not doc or self.runtime.mode != "edit":
            self.flash_status("The document or editing mode changed. Reopen Markdown Source.")
            return
        if self.runtime.review.threads or self.runtime.review.suggestions:
            self.flash_status("Resolve comments and tracked changes before applying Markdown.")
            return
        parsed = run_markdown_import(source.encode("utf-8"))
        original = self.runtime.doc
        updated = replace(
            original,
            blocks=parsed.blocks,
            bookmarks=None,
            fields=None,
            sdts=None,
            footnotes=None,
            endnotes=None,
            toc_instruction=None,
            toc_anchor_block_id=None,
        )
        self.runtime.commit(tr([SetDocumentOp(doc=updated)], None, "command"))
        self._markdown_source_doc = self.runtime.doc
        self._markdown_source_text = source
        self.flash_status("Markdown source applied. Undo restores the previous document.")

    def toggle_keytips(self, visible: bool | None = None) -> bool:
        """Toggle Alt KeyTips badge overlays on visible Ribbon tab buttons."""
        from solidwriting.ui.phase3_dialogs import KeyTipsOverlay

        if self._keytips_overlay is None:
            self._keytips_overlay = KeyTipsOverlay(self.window)
        show_now = self._keytips_overlay.isHidden() if visible is None else bool(visible)
        if show_now and self._ribbon_ctl is not None:
            tab_btns = {
                tid: tab.button for tid, tab in self._ribbon_ctl.tabs_by_id.items()
            }
            self._keytips_overlay.show_for_tabs(tab_btns)
            return True
        self._keytips_overlay.hide_keytips()
        return False

    def set_status_count_mode(self, mode: str) -> str:
        """Switch Status Bar live count between ``summary``, ``words``,
        ``chars_with_spaces``, and ``chars_no_spaces``; return the formatted label."""
        if any(mode == key for key, _ in _STATUS_COUNT_MODES):
            self._status_count_mode = None if mode == "summary" else mode
            self.refresh_status()
        return self.word_item.text()

    def formatted_status_count(self) -> str:
        from solidwriting.ui.i18n import tl

        if self._wc_totals is None:
            return "\u2026"
        chars, words = self._wc_totals
        if self._status_count_mode == "chars_with_spaces":
            return tl("{chars} characters (with spaces)").format(chars=chars)
        if self._status_count_mode == "chars_no_spaces":
            return tl("{chars} characters (no spaces)").format(
                chars=self._wc_chars_no_spaces
            )
        if self._status_count_mode == "words":
            return (
                tl("{words} word").format(words=words)
                if words == 1
                else tl("{words} words").format(words=words)
            )
        word_part = (
            tl("{words} word").format(words=words)
            if words == 1
            else tl("{words} words").format(words=words)
        )
        char_part = (
            tl("{chars} character").format(chars=chars)
            if chars == 1
            else tl("{chars} characters").format(chars=chars)
        )
        return f"{word_part} · {char_part}"

    @staticmethod
    def setting_value(key: str, default: str) -> str:
        from solidwriting.ui.preference_store import preference_store

        value = preference_store().get_item(key)
        return default if value is None else value

    def apply_saved_view_preferences(self) -> None:
        """Restore application-level display settings at desktop startup."""
        from solidwriting.ui.prefs import read_pref

        for key, apply in (
            ("view.horizontal-ruler", self.set_ruler_visible),
            ("view.vertical-ruler", self.set_vruler_visible),
            ("view.gridlines", self.set_grid),
            ("view.snap-to-grid", self.set_snap_to_grid),
            ("view.formatting-marks", self.set_formatting_marks),
        ):
            value = read_pref(key, ("on", "off"))
            if value is not None:
                apply(value == "on")
        if self._ribbon_ctl is not None:
            self._ribbon_ctl.sync_view_toggles()
        self._apply_ui_scale()
        self._apply_screen_paper()
        self._apply_high_contrast()
        self.view.layer.set_caret_blink_enabled(self.setting_value("sw-caret-blink", "on") != "off")
        if hasattr(self, "_caret_glide") and self.smooth_caret_enabled():
            self._prime_caret_glide()

    def _start_desktop_services(self) -> None:
        """Apply saved options and start the standalone editor's optional services."""
        self.apply_saved_view_preferences()
        self._apply_author_to_runtime(self.get_author_name())
        if self.setting_value("sw-meshranium-enabled", "off") == "on":
            self.meshranium_bridge()
        if not self.readonly and self.setting_value("sw-autorecovery", "on") != "off":
            self.recovery_session()
        if self.setting_value("sw-automation-enabled", "off") == "on":
            self.set_automation_enabled(True)
        if self.setting_value("sw-mcp-enabled", "off") == "on":
            self.set_live_mcp_enabled(True)
        application = QApplication.instance()
        if application is not None:
            application.aboutToQuit.connect(self.destroy)

    def _apply_ui_scale(self) -> None:
        from solidwriting.ui.settings_support import UI_SCALE_DEFAULT, normalize_ui_scale

        scale = normalize_ui_scale(self.setting_value("sw-ui-scale", UI_SCALE_DEFAULT))
        app = QApplication.instance()
        if isinstance(app, QApplication):
            font = QFont(app.font())
            factor = int(scale) / 100
            if font.pointSizeF() > 0:
                font.setPointSizeF(max(1.0, font.pointSizeF() * factor))
            elif font.pixelSize() > 0:
                font.setPixelSize(max(1, round(font.pixelSize() * factor)))
            self.window.setFont(font)

    def _apply_screen_paper(self) -> None:
        current = self.view.layer.theme
        dark = self.setting_value("sw-dark-paper", "off") == "on"
        paper = self.setting_value("sw-screen-paper", "#fff")
        if not QColor(paper).isValid():
            paper = "#fff"
        ink: str | None = None
        if dark:
            paper = "#25262a"
            ink = "#f5f5f5"
        if getattr(self, "_read_mode_active", False):
            read_paper = getattr(self, "_read_mode_paper_color", "None")
            if read_paper == "Sepia":
                paper = "#f4ecd8"
                ink = "#3a2f1b"
            elif read_paper == "Inverse":
                paper = "#1c1c1e"
                ink = "#f5f5f5"
        self.view.set_theme(replace(
            current,
            screen_paper=paper,
            screen_paper_ink=ink,
        ))

    def _apply_high_contrast(self) -> None:
        """Apply the active theme palette; high contrast is a theme, not a flag.

        The legacy ``sw-high-contrast`` preference is intentionally ignored:
        a stale value must never repaint Light or Dark palettes.
        """
        self.window.setPalette(build_palette(self.theme_name))

    def set_editor_setting(self, key: str, value: str) -> None:
        """Persist a preference and apply its live editor effect."""
        from solidwriting.ui.preference_store import preference_store

        preference_store().set_item(key, value)
        if key == "sw-autocorrect":
            self._auto_correct_enabled = value == "on"
        elif key == "sw-smart-guides":
            self._show_alignment_guides = value == "on"
            if not self._show_alignment_guides:
                self._smart_guides_overlay.clear_guides()
        elif key == "sw-interface-language":
            self.apply_interface_language(value)
        elif key == "sw-status-count-mode":
            self.set_status_count_mode(value)
        elif key == "sw-ui-scale":
            self._apply_ui_scale()
        elif key == "sw-mobile-density":
            self.apply_responsive_layout(self.window.width(), self.window.height())
        elif key in {"sw-screen-paper", "sw-dark-paper"}:
            self._apply_screen_paper()
        elif key == "sw-caret-blink":
            self.view.layer.set_caret_blink_enabled(value == "on")
        elif key == "sw-smooth-caret":
            if self.smooth_caret_enabled():
                self._prime_caret_glide()
            else:
                self._clear_caret_glide(restore=True)
        elif key == "sw-author-initials":
            self.refresh_review()
        elif key == "sw-mini-toolbar-selection":
            self._mini_toolbar_on_selection = value == "on"
            self.schedule_context_toolbars()
        elif key == "sw-animation-effects":
            # Independent setting: only controls UI/pane animations, not zoom/caret glide.
            pass
        elif key == "sw-smooth-zoom":
            if value in {"0", "off"}:
                self._cancel_zoom_animation(commit=True)
        elif key in {
            "sw-proof-spell", "sw-proof-grammar", "sw-proof-ignore-uppercase",
            "sw-proof-language", "sw-dictionaries-folder", "sw-dictionary-words",
        }:
            self._proofing_spelling = self.setting_value("sw-proof-spell", "off") == "on"
            self._proofing_grammar = self.setting_value("sw-proof-grammar", "off") == "on"
            self._proofing_dictionary = None
            self._proofing_timer.start()
        elif key in ("sw-read-aloud-speed", "sw-read-aloud-skip-citations"):
            self._apply_read_aloud_preferences()
        elif key == "sw-meshranium-enabled":
            self.meshranium_bridge().set_enabled(value == "on")
            if value != "on":
                from solidwriting.integrations.meshranium.relay import disable_relay_session

                disable_relay_session()
        elif key == "sw-meshranium-lan":
            self.meshranium_bridge().allow_lan_peers = value == "on"
        elif key == "sw-autorecovery":
            self.recovery_session().set_enabled(not self.readonly and value == "on")
        elif key == "sw-automation-enabled":
            self.set_automation_enabled(value == "on")
        elif key == "sw-mcp-enabled":
            self.set_live_mcp_enabled(value == "on")
        elif key == "sw-autosave":
            self.set_autosave_enabled(value == "on", persist=False)

    def mobile_density_setting(self) -> str:
        from solidwriting.ui.responsive import MOBILE_DENSITY_KEY, normalize_mobile_density

        return normalize_mobile_density(self.setting_value(MOBILE_DENSITY_KEY, "auto"))

    def _on_active_locale_changed(self, locale: str) -> None:
        if self._torn_down or self._applying_language:
            return
        self.apply_interface_language(locale)

    def apply_interface_language(self, language: str) -> None:
        """Refresh open shells and labels from the interface language catalog."""
        from solidwriting.ui.i18n import is_rtl_locale, set_active_locale, tl

        if self._applying_language:
            set_active_locale(language)
            return
        self._applying_language = True
        try:
            active = set_active_locale(language)
            direction = (
                Qt.LayoutDirection.RightToLeft if is_rtl_locale(active)
                else Qt.LayoutDirection.LeftToRight
            )
            self.window.setLayoutDirection(direction)
            if self._ribbon_ctl is not None:
                for tab in self._ribbon_ctl.tabs_by_id.values():
                    label = tl(tab.label, lang=active)
                    tab.button.setText(label)
                    tab.button.setAccessibleName(label)
                autosave_btn = getattr(self._ribbon_ctl, "_qat_autosave", None)
                if autosave_btn is not None:
                    autosave_btn.setText(tl("AutoSave", lang=active))
                    autosave_btn.updateGeometry()
                retranslate = getattr(self._ribbon_ctl, "retranslate", None)
                if callable(retranslate):
                    retranslate()
            bs_autosave = (
                getattr(self._backstage, "_autosave_switch", None)
                if self._backstage is not None
                else None
            )
            if bs_autosave is not None:
                bs_autosave.setText(tl("AutoSave", lang=active))
                bs_autosave.updateGeometry()
            if self._backstage is not None:
                self._backstage.retranslate()
            self.toolbar.title_search.setPlaceholderText(
                tl("Search commands and help...", lang=active)
            )
            self.header_export_btn.setText(tl("Export", lang=active))
            sys_menu = getattr(self, "system_menu", None)
            if sys_menu is not None:
                retranslate_menu = getattr(sys_menu, "retranslate", None)
                if callable(retranslate_menu):
                    retranslate_menu()
            bodies = getattr(getattr(self, "toolbar", None), "_bodies", None)
            if bodies is not None:
                for widget in (
                    *bodies.findChildren(QAbstractButton),
                    *bodies.findChildren(QLabel),
                ):
                    if widget.objectName() == "style-card":
                        continue
                    current_text = widget.text()
                    stored_key = widget.property("_sw_i18n_key")
                    if not isinstance(stored_key, str) or not stored_key:
                        if not current_text or current_text.strip().isdigit():
                            continue
                        widget.setProperty("_sw_i18n_key", current_text)
                        stored_key = current_text
                    translated = tl(stored_key, lang=active)
                    if translated == stored_key and "\n" in stored_key:
                        flat = stored_key.replace("\n", " ")
                        flat_tl = tl(flat, lang=active)
                        if flat_tl != flat:
                            if "\n" in flat_tl:
                                translated = flat_tl
                            elif " " in flat_tl:
                                parts = flat_tl.split(" ")
                                mid = max(1, len(parts) // 2)
                                translated = (
                                    " ".join(parts[:mid]) + "\n" + " ".join(parts[mid:])
                                )
                            else:
                                translated = flat_tl
                    if translated != current_text:
                        widget.setText(translated)
            self.refresh_title_status()
        finally:
            self._applying_language = False

    def _apply_read_aloud_preferences(self) -> None:
        if self._read_aloud_bar is not None:
            self._read_aloud_bar.set_preferences(
                self.setting_value("sw-read-aloud-speed", "1.0x"),
                self.setting_value("sw-read-aloud-skip-citations", "on") == "on",
            )

    def save_window_geometry_to(self, path: Path) -> None:
        from solidwriting.ui.i18n import WindowGeometryState, save_window_geometry

        geo = self.window.geometry()
        save_window_geometry(
            path,
            WindowGeometryState(
                x=geo.x(),
                y=geo.y(),
                width=geo.width(),
                height=geo.height(),
                maximized=self.window.isMaximized(),
            ),
        )

    def restore_window_geometry_from(self, path: Path) -> bool:
        from solidwriting.ui.i18n import load_window_geometry

        state = load_window_geometry(path)
        if state is None:
            return False
        self.window.setGeometry(state.x, state.y, state.width, state.height)
        if state.maximized:
            self.window.showMaximized()
        return True

    # --- Stage 4: 9-Profile Multi-Orientation Responsive & Touch Mode ---------

    def _apply_platform_chrome(self) -> None:
        """Reflect the platform profile on root properties and mobile shell chrome."""
        profile = self.platform_profile
        mobile = profile.is_mobile
        self.root.setProperty("platform", profile.platform)
        self.root.setProperty("shell", profile.shell)
        self.root.setProperty("mobile-shell", mobile)
        self.window.setProperty("mobile-shell", mobile)
        toolbar = getattr(self, "toolbar", None)
        if toolbar is not None:
            toolbar.set_platform_profile(profile)
            toolbar.mobile_focus_btn.setChecked(self._focus_view)
            from solidwriting.ui.mobile_sheet import configure_mobile_combo_popup

            for combo in self._focus_combos():
                configure_mobile_combo_popup(combo, mobile=mobile)
            if hasattr(self, "mode_select"):
                configure_mobile_combo_popup(self.mode_select, mobile=mobile)
            ribbon_ctl = getattr(self, "_ribbon_ctl", None)
            pal_btn = getattr(ribbon_ctl, "_ribbon_palette_button", None)
            if pal_btn is not None:
                pal_btn.setVisible(not mobile)

    def set_platform_profile(self, profile: PlatformProfile | str) -> PlatformProfile:
        """Switch the platform environment explicitly (hosts and deterministic tests)."""
        self.platform_profile = resolve_platform_profile(profile)
        if self._backstage is not None:
            self._backstage.set_platform_profile(self.platform_profile)
        self._apply_platform_chrome()
        self.apply_responsive(float(self.window.width() or COMPACT_OFF))
        self.apply_responsive_layout(self.window.width(), self.window.height())
        return self.platform_profile

    def _topmost_visible_dialog(self) -> QDialog | None:
        """Return the newest visible dialog owned above the editor, if any."""
        for widget in reversed(QApplication.topLevelWidgets()):
            if (
                isinstance(widget, QDialog)
                and widget is not self.window
                and widget.isVisible()
                and not bool(widget.property("_sw_destroyed"))
            ):
                return widget
        return None

    def _mobile_history_back_layer(self) -> str:
        """Dismiss the topmost mobile UI layer, returning ``"root"`` at the end.

        Dialogs and bottom sheets win over panes, Focus mode, Read Mode and
        Backstage so Android's system Back behaves like an in-app history pop.
        """
        popup = QApplication.activePopupWidget()
        if popup is not None and popup.isVisible():
            popup.close()
            return "dialog"
        modal = QApplication.activeModalWidget()
        if modal is not None:
            modal.close()
            return "dialog"
        dialog = self._topmost_visible_dialog()
        if dialog is not None:
            dialog.close()
            return "dialog"
        if not self.inspector.isHidden():
            self.set_inspector_open(False)
            return "drawer"
        if not self.review.isHidden():
            self.set_review_open(False)
            return "drawer"
        if self.outline_open():
            self.set_outline_open(False)
            return "drawer"
        if self._focus_view:
            self.toggle_focus_view()
            return "focus"
        if getattr(self, "_read_mode_active", False):
            self.toggle_read_mode(False)
            return "read_mode"
        if (
            self._start_screen is not None
            or self._backstage_surface is not None
            or (
                self._backstage is not None
                and self.root_stack.currentWidget() is self._backstage
            )
        ):
            self.close_start_screen()
            return "backstage"
        return "root"

    def mobile_back_action(self) -> str:
        """Clear mobile back/close action replacing desktop window close.

        Dismisses the topmost mobile layer (dialog/sheet -> drawer -> Focus
        mode -> Read Mode -> Backstage) and closes the window at the root.
        The desktop window frame and shortcuts are unchanged.
        """
        layer = self._mobile_history_back_layer()
        if layer != "root":
            return layer
        self.window.close()
        return "close"

    def mobile_toggle_focus_fullscreen(self) -> bool:
        """Mobile alternative to desktop maximize: toggle Focus/fullscreen mode."""
        self.toggle_focus_view()
        self.toolbar.mobile_focus_btn.setChecked(self._focus_view)
        return self._focus_view

    def mobile_open_documents_drawer(self) -> Any:
        """Open the in-window documents/tabs switcher drawer (Backstage)."""
        handle = self.open_start_screen(page="home")
        self.root.setProperty("mobile-drawer-open", True)
        return handle

    def mobile_background_or_minimize(self) -> str:
        """Mobile alternative to desktop minimize.

        On a real Android runtime this asks the live activity to move its task
        to the background (``moveTaskToBack``) without finishing it or losing
        unsaved state; Qt's lifecycle bridge snapshots recovery on pause.
        Desktop shells keep native ``showMinimized`` behavior, and a desktop
        host previewing the mobile profile keeps the minimize fallback.
        """
        if self.platform_profile.is_native_mobile:
            from solidwriting.ui import android_entry

            bridge = getattr(self, "_android_bridge", None)
            mover = getattr(bridge, "move_task_to_background", None)
            moved = bool(
                mover()
                if callable(mover)
                else android_entry.move_android_task_to_background()
            )
            if moved:
                self.flash_status(
                    "Backgrounded. Use Home/Recents to return; your draft is autosaved."
                )
                return "background"
            if android_entry.is_android_environment():
                self.flash_status("Could not move the app to the background.")
                return "background_failed"
            # Non-Android host previewing the mobile profile keeps the
            # desktop minimize fallback so tests/previews have a restore path.
            self.window.showMinimized()
            self.flash_status(
                "Backgrounded. Use Home/Recents to return; your draft is autosaved."
            )
            return "background"
        self.window.showMinimized()
        self.flash_status("Minimized. Use the app switcher to return.")
        return "minimized"

    def _set_narrow_chrome_policy(self, narrow: bool) -> None:
        h_pol = QSizePolicy.Policy.Ignored if narrow else QSizePolicy.Policy.Preferred
        toolbar = getattr(self, "toolbar", None)
        if toolbar is not None:
            toolbar.setSizePolicy(h_pol, QSizePolicy.Policy.Preferred)

    def apply_responsive_layout(
        self,
        width: int,
        height: int,
        *,
        touch_sim: bool | None = None,
        platform_profile: PlatformProfile | str | None = None,
    ) -> Any:
        """Reflow Ribbon, Rulers, Status Bar, and Side Panes for viewport dimensions.

        Viewport dimensions choose layout density/columns; platform identity and
        touch controls come from ``platform_profile`` (default: the mounted
        environment) so desktop resize never becomes mobile.
        """
        from solidwriting.ui.responsive import classify_viewport

        if platform_profile is not None:
            self.platform_profile = resolve_platform_profile(platform_profile)
        if touch_sim is not None:
            self._touch_sim = bool(touch_sim)
        mobile = self.platform_profile.is_mobile
        self._apply_platform_chrome()
        narrow = width < 720
        self._set_narrow_chrome_policy(narrow or mobile)
        state = classify_viewport(
            width,
            height,
            touch_sim=bool(self._touch_sim),
            platform_profile=self.platform_profile,
            mobile_density=self.mobile_density_setting(),
        )
        self.responsive_state = state
        self.platform_profile = state.platform_profile
        self.root.setProperty("viewport-class", state.viewport_class)
        self.root.setProperty("touch-mode", state.touch_mode)
        self.root.setProperty("mobile-shell", state.is_mobile_platform)
        self.root.setProperty("mobile-density", state.effective_mobile_density)
        if hasattr(self, "_touch_controller"):
            self._touch_controller.state.enabled = bool(state.touch_mode)
            self._sync_touch_selection_handles(self.runtime.selection)

        # Ultra-slim phone landscape hides full ribbon/status chrome so the
        # canvas keeps most of the short vertical screen height.  A short
        # desktop window collapses its ribbon for density, but keeps desktop
        # ribbon/status/window features and never adopts mobile chrome.
        is_ultra_slim = state.ribbon_mode == "ultra_slim"
        desktop_short_landscape = (
            not mobile and state.profile_9.startswith("phone_landscape")
        )
        compact_short = is_ultra_slim or desktop_short_landscape
        content_visible = not self._read_mode_active and not self._focus_view
        toolbar = getattr(self, "toolbar", None)
        if toolbar is not None:
            toolbar.fit_narrow_tabs(width if (narrow or is_ultra_slim) else None)
            if mobile:
                toolbar.set_mobile_body_scroll(True)
            else:
                toolbar.set_mobile_body_scroll(False)
                toolbar._bodies_scroll.setHorizontalScrollBarPolicy(
                    Qt.ScrollBarPolicy.ScrollBarAsNeeded
                )
                toolbar._bodies_scroll.setVerticalScrollBarPolicy(
                    Qt.ScrollBarPolicy.ScrollBarAlwaysOff
                )
            toolbar._top_strip.setVisible(content_visible)
            if not content_visible:
                toolbar.set_collapsed(True)
            elif compact_short:
                toolbar.set_collapsed(True)
            else:
                toolbar.set_collapsed(self.ribbon_collapsed_pref)
            if mobile:
                # The mobile shell bar stays visible in every mode; focus/read
                # modes collapse ribbon content instead of removing controls.
                toolbar._title_bar.setVisible(True)
                toolbar.setVisible(True)
            else:
                show_rib = (
                    self.show_toolbar
                    and content_visible
                )
                toolbar.setVisible(show_rib)
            ribbon_ctl = getattr(self, "_ribbon_ctl", None)
            if ribbon_ctl is not None:
                ribbon_ctl.refresh_overflow()
        statusbar = getattr(self, "statusbar", None)
        if statusbar is not None:
            statusbar.setVisible(self.show_status_bar and not is_ultra_slim)
        # Auto-hide rulers on narrow/short phone profiles; restore on tablet/desktop
        if getattr(self, "ruler_row", None) is not None:
            self.ruler_row.setVisible(self.show_h_ruler and state.show_hruler)
        if getattr(self, "vruler", None) is not None:
            self.vruler.setVisible(self.show_v_ruler and state.show_vruler)
        if getattr(self, "ruler_corner", None) is not None:
            self.ruler_corner.setVisible(self.show_v_ruler and state.show_vruler)
        if toolbar is not None:
            toolbar.updateGeometry()
        root_lay = self.root.layout()
        if root_lay is not None:
            root_lay.activate()
        if getattr(self, "zoom_slider", None) is not None:
            show_zoom_slider = (not state.status_bar_compact) and (
                not state.is_mobile_platform or width >= 900
            )
            self.zoom_slider.setVisible(show_zoom_slider)
        for btn_attr in (
            "unit_item",
            "print_layout_btn",
            "multi_page_btn",
            "focus_view_btn",
            "zoom_out_btn",
            "zoom_in_btn",
        ):
            btn = getattr(self, btn_attr, None)
            if btn is not None:
                btn.setVisible(not state.status_bar_compact)
        effective_layout: Literal["single", "multiple"] = (
            "single"
            if width < 640
            else ("multiple" if self._auto_multipage_from_zoom else self._page_layout_pref)
        )
        if self.view.layer.get_page_layout_mode() != effective_layout:
            self.view.layer.set_page_layout_mode(effective_layout)
            if self._ribbon_ctl is not None:
                self._ribbon_ctl.sync_view_toggles()
            self.refresh_status()
        if self.auto_fit:
            self.apply_fit_width()
            QTimer.singleShot(0, self._safe_fit_width)
        elif width < 720:
            first_enter = self._pre_phone_zoom is None
            if first_enter:
                self._pre_phone_zoom = self.view.layer.get_zoom()
            self.apply_fit_width()
            if first_enter:
                self.view.verticalScrollBar().setValue(0)
        elif self._pre_phone_zoom is not None and width >= 900:
            target = self._pre_phone_zoom
            self._pre_phone_zoom = None
            self.set_zoom(target)
        if hasattr(self, "view") and hasattr(self, "toolbar"):
            large_now = bool(self.platform_profile.is_mobile)
            if getattr(self, "_scrollbar_large_handle", None) != large_now:
                self._apply_scrollbar_theme(self.theme_name)
        self._reposition_side_overlays()
        return state

    def _safe_fit_width(self) -> None:
        if not self._torn_down and self.auto_fit:
            self.apply_fit_width()

    def _resync_selected_object_overlays(self, *, scroll_only: bool = False) -> None:
        """Keep LayoutOptionsFlyout, Chart/SmartArt overlays & placeholders synced on scroll."""
        if scroll_only:
            active_pop = getattr(self, "_active_chart_pop", None)
            if active_pop is not None and shiboken6.isValid(active_pop):
                active_pop.hide()
        sel_obj = getattr(self, "_selected_object", None)
        if sel_obj is None:
            if getattr(self, "_diagram_overlay_blocks", ()):
                self._position_chart_and_diagram_overlays()
            return
        rect = object_rect(self.tree, sel_obj)
        if rect is not None:
            self._sync_object_position_overlays(sel_obj, rect, scroll_only=scroll_only)

    def _reposition_side_overlays(self) -> None:
        """Reflow open Stage 2/3 overlay panes per active ``side_pane_mode``."""
        win_w = max(240, self.window.width())
        win_h = max(240, self.window.height())
        pane_mode = getattr(getattr(self, "responsive_state", None), "side_pane_mode", "docked")
        for attr, dock_attr in (
            ("_a11y_pane", "a11y_dock"),
            ("_markdown_overlay", "markdown_dock"),
        ):
            pane = getattr(self, attr, None)
            dock = getattr(self, dock_attr, None)
            if pane is None or dock is None or not shiboken6.isValid(pane):
                continue
            dock_open = not dock.isHidden()
            pane_open = not pane.isHidden()
            if not (dock_open or pane_open):
                continue
            if pane_mode == "docked":
                if pane.parentWidget() is not dock.widget():
                    self._mount_dock_tool_pane(dock, pane, True)
            else:
                if dock.isVisible():
                    self._set_pane_open(dock, False)
                if pane.parentWidget() is not self.window:
                    pane.setParent(self.window)
                    pane.show()
                    pane.raise_()
        for attr, min_w, max_w in (
            ("_object_inspector", 280, 320),
            ("_selection_pane", 250, 300),
            ("_a11y_pane", 260, 320),
            ("_tree_inspector_pane", 300, 360),
            ("_markdown_overlay", 320, 460),
        ):
            pane = getattr(self, attr, None)
            if (
                pane is not None
                and shiboken6.isValid(pane)
                and not pane.isHidden()
                and pane.parentWidget() is self.window
            ):
                if pane_mode == "bottom_sheet":
                    h = max(180, min(win_h - 80, int(win_h * 0.45)))
                    pane.setGeometry(0, max(0, win_h - h), win_w, h)
                elif pane_mode == "drawer":
                    w = min(max_w, max(240, int(win_w * 0.85)))
                    pane.setGeometry(max(0, win_w - w), 0, w, win_h)
                else:
                    w = min(win_w, max(min_w, min(max_w, win_w // 3)))
                    h = max(240, win_h - 120)
                    pane.setGeometry(max(0, win_w - w - 8), 96, w, h)
        self._position_read_aloud_bar()
        if self.platform_profile.is_mobile:
            for attr in (
                "_object_inspector",
                "_selection_pane",
                "_a11y_pane",
                "_tree_inspector_pane",
                "_markdown_overlay",
                "outline",
                "review",
                "inspector",
                "_navigator",
                "_inspector_body",
                "_review_body",
            ):
                widget = getattr(self, attr, None)
                if isinstance(widget, QWidget) and shiboken6.isValid(widget):
                    install_mobile_scroll_handlers(widget)
        rm = getattr(self, "_reading_mode_bar", None)
        consent = getattr(self, "_meshranium_consent_popup", None)
        if consent is not None and shiboken6.isValid(consent) and not consent.isHidden():
            sb = getattr(self, "statusbar", None)
            clearance = (sb.height() + 10) if (sb is not None and not sb.isHidden()) else 14
            consent.reposition(bottom_clearance=clearance)
        if rm is not None and shiboken6.isValid(rm) and not rm.isHidden():
            self._position_reading_mode_bar()

    # the ObjectFrameDeps commits

    def _on_object_resize_commit_offset(
        self, width: float, height: float, dx: float, dy: float
    ) -> None:
        """Commit a resize drag and shift floating anchors when left/top handles move."""
        selected = self._selected_object
        self._on_object_resize_commit(width, height)
        if selected is None or (abs(dx) < 0.5 and abs(dy) < 0.5):
            return
        doc = self.runtime.doc
        shp = locate_shape(doc, selected)
        if shp is not None and shp.block.anchor is not None:
            anc = shp.block.anchor
            self.runtime.dispatch(
                anchor_shape_at(selected, anc.offset_x_px + dx, anc.offset_y_px + dy)
            )
            self._resync_connected_shapes(selected)
            return
        img = locate_image(doc, selected)
        if img is not None and img.image.anchor is not None:
            anc = img.image.anchor
            self.runtime.dispatch(
                anchor_image_at(selected, anc.offset_x_px + dx, anc.offset_y_px + dy)
            )

    def _on_object_resize_commit(self, width: float, height: float) -> None:
        """
        The whole drag previews in the overlay, so the model is untouched
        until here. Equations scale uniformly (the drag's target box becomes a
        ratio against the CURRENT, already-scaled rect, favouring whichever
        axis moved further); shapes and images take the raw width/height.
        """
        selected = self._selected_object
        if selected is None:
            return
        doc = self.runtime.doc
        eq_loc = locate_equation(doc, selected)
        if eq_loc is not None:
            rect = object_rect(self.tree, selected)
            if rect is None or rect.width <= 0 or rect.height <= 0:
                return
            ratio = (
                width / rect.width
                if abs(width - rect.width) >= abs(height - rect.height)
                else height / rect.height
            )
            scale = eq_loc.block.scale if eq_loc.block.scale is not None else 1.0
            self.runtime.dispatch(set_equation_scale_cmd(selected, scale * ratio))
            return
        if locate_shape(doc, selected) is not None:
            self.runtime.dispatch(
                set_shape_props(selected, ShapePropsPatch(width_px=width, height_px=height))
            )
            self._resync_connected_shapes(selected)
            return
        self.runtime.dispatch(
            set_image_props(
                selected, ImagePropsPatch(width_px=width, height_px=height)
            )
        )

    def _on_object_rotate_commit(self, deg: float) -> None:
        """Commit a rotation drag as one model op; a zero angle clears the field.

        Shapes and images only.
        """
        selected = self._selected_object
        if selected is None:
            return
        rotation = None if deg == 0 else deg
        doc = self.runtime.doc
        shp_loc = locate_shape(doc, selected)
        if shp_loc is not None:
            self.runtime.dispatch(
                set_shape_props(selected, ShapePropsPatch(rotation=rotation))
            )
            announce_politely(self.view, describe_shape_rotated(shp_loc.block, deg))
            return
        if locate_image(doc, selected) is not None:
            self.runtime.dispatch(
                set_image_props(selected, ImagePropsPatch(rotation=rotation))
            )

    def _on_object_crop_preview(self, crop: CropInsets) -> None:
        """Record a crop handle release as a transient op outside undo.

        ``_exit_crop_mode`` rolls it back and commits once.
        """
        selected = self._selected_object
        if selected is None:
            return
        self._crop_previewed = True
        self.runtime.dispatch(
            set_image_crop_cmd(
                selected,
                ImageCrop(
                    left=crop.left, top=crop.top, right=crop.right, bottom=crop.bottom
                ),
                "transient",
            )
        )

    # crop mode

    def enter_crop_mode(self, image_id: str) -> None:
        """Enter crop mode for an image; the image context menu's Crop row calls it.

        The object frame keeps the crop overlay alive while the session runs.
        """
        if self.runtime.mode == "view":
            return  # editing-only; gate on the LIVE mode, not frozen readonly
        self.select_object(image_id)
        rect = object_rect(self.tree, image_id)
        img_loc = locate_image(self.runtime.doc, image_id)
        if rect is None or img_loc is None:
            return
        img = img_loc.image
        self._crop_origin = img.crop  # the session baseline to revert to
        self._crop_previewed = False
        self.object_frame.begin_crop(
            rect,
            img.src,
            None
            if img.crop is None
            else CropInsets(
                left=img.crop.left,
                top=img.crop.top,
                right=img.crop.right,
                bottom=img.crop.bottom,
            ),
        )
        self.notify_change()  # refresh the context-menu "Crop" state

    def toggle_crop_mode(self) -> None:
        """Toggle crop mode from the ribbon's Crop button for the selected image.

        Escape, Enter and a click outside end the session the same way.
        """
        if self.object_frame.is_cropping():
            self._exit_crop_mode(True)
            return
        obj = self.selected_object_id()
        if obj is not None:
            self.enter_crop_mode(obj)

    @staticmethod
    def _as_crop(insets: CropInsets | None) -> ImageCrop | None:
        """Convert frame-overlay crop insets to the document image crop record."""
        if insets is None:
            return None
        return ImageCrop(
            left=insets.left, top=insets.top, right=insets.right, bottom=insets.bottom
        )

    @staticmethod
    def _crop_eq(a: ImageCrop | None, b: ImageCrop | None) -> bool:
        if a is None or b is None:
            return a is None and b is None
        return a.left == b.left and a.top == b.top and a.right == b.right and a.bottom == b.bottom

    def _exit_crop_mode(self, commit: bool) -> None:
        """Leave crop mode, rolling any transient preview back to the session baseline.

        The committed op or the cancel is then the only entry on the undo stack.
        """
        if not self.object_frame.is_cropping():
            return
        block_id = self._selected_object
        next_crop = self._as_crop(self.object_frame.end_crop())  # hides the overlay
        previewed = self._crop_previewed
        self._crop_previewed = False
        origin = self._crop_origin
        if previewed and block_id is not None:
            self.runtime.dispatch(
                set_image_crop_cmd(block_id, origin, "transient")
            )
        if commit and block_id is not None and not self._crop_eq(origin, next_crop):
            self.runtime.dispatch(set_image_crop_cmd(block_id, next_crop))
        else:
            self.refresh_object_frame()  # no net change → repaint the frame ourselves

    # ------------------------------------------------------------------
    # selection-controller deps
    # ------------------------------------------------------------------

    def band_story(self) -> BandScope | None:
        """
        The header/footer band story under the caret, or None while editing the
        body. Drives the ribbon's Header & Footer group and the controller's
        story-mode guards.
        """
        return self._story

    def set_band_story(self, story: BandScope | None) -> None:
        """Enter or leave story mode. ``SelectionController`` calls this and then keeps driving
        the caret itself (double-click inside a band enters, double-click outside or Esc
        leaves); this side only stores the state, repaints and reports it.

        Leaving a band also decides whether the band survives. A band created here and still
        blank is taken away again on the way out - OOXML's own close, and closing the header ->
        ``strip_headers`` - so double-clicking a margin open and straight back out leaves no
        empty header behind. Switching bands is not leaving: the new story arrives non-None,
        """
        if self._story == story:
            return
        leaving = self._story
        self._story = story
        if story is not None:
            self.band_edit_label.setText(f"Editing {story.band}")
        self.band_edit_bar.setVisible(story is not None)
        self._hide_band_hover()
        self.view.layer.set_band_edit_mode(story.band if story else None)
        if story is None and leaving is not None:
            self._drop_band_we_seeded(leaving.band)
        if story is None:
            self.flash_status("Editing the body")
        else:
            self.flash_status(f"Editing the {story.band}")
        ribbon = getattr(self, "_ribbon_ctl", None)
        if ribbon is not None and getattr(ribbon, "_built", False):
            ribbon.sync_toolbar()

    def ensure_band_for_input(self, band: BandName, page_index: int) -> None:
        """
        Give a double-clicked margin band the paragraph it is missing, and
        remember that this session is the one that made it.

        The controller runs this BEFORE ``set_band_story``, so the caret it
        scopes on the next line lands in a real block instead of silently
        going nowhere. ``page_index`` is accepted for the dep's shape (and
        because which section slot a click belongs to is a per-page question)
        but the seed itself writes the document's own band, which every page
        of that section shows - ``create_hf`` puts its part in the
        first section for exactly that reason.
        """
        del page_index
        if container_blocks(self.runtime.doc, band):
            return
        self.runtime.dispatch(ensure_band_paragraph_cmd(band))
        # ``dispatch`` reports nothing - it returns None whether it applied or
        # refused - so the seed is proven by the document, not the return.
        if container_blocks(self.runtime.doc, band):
            self._band_created_here.add(band)

    def _drop_band_we_seeded(self, band: BandName) -> None:
        """Undo the seed when the band is left exactly as it was created.

        Only a band this session added is ever a candidate, so a header the document already
        had - even a blank one - survives closing. Content added meanwhile makes
        ``remove_band_if_empty_cmd`` refuse, which is the other half of the guarantee: leaving
        a band you typed in never takes the typing with it.
        """
        if band not in self._band_created_here:
            return
        self.runtime.dispatch(remove_band_if_empty_cmd(band))

    def pin_caret_in_band(self, scope: BandScope, block_id: str) -> None:
        """
        Put the caret in a band block and scroll it into view.

        ``_caret_of`` hardcodes the geometry scope to the body (it calls
        ``geometry_caret_rect(tree, pos, None)``), so a band story must pass
        its own scope here or the caret rect comes back from the wrong story.
        """
        position = DocPosition(block_id=block_id, offset=0)
        self.set_selection(DocSelection(anchor=position, focus=position))
        caret = geometry_caret_rect(self.tree, position, scope)
        if caret is not None:
            self.view.layer.ensure_visible(caret)
        self.focus_editor()

    def enter_band_story(self, band: Literal["header", "footer"]) -> None:
        # Seed through the same path a double-click uses, so a band created
        # from the ribbon is remembered too and closing can remove it again
        # (``ensure_band_for_input`` records the new header/footer part id).
        self.ensure_band_for_input(band, 0)
        blocks = container_blocks(self.runtime.doc, band)
        if not blocks:
            return
        # ``BandScope.band`` is ``Literal["header", "footer"]`` - the input
        # layer only story-edits the two DEFAULT margin bands, so the first/even
        # variants are seeded by ``set_band_variant_enabled`` but are not yet
        # caret-editable. Narrow to what the scope really accepts rather than
        # widening it here without measuring the geometry path.
        scope = BandScope(band=band, page_index=0)
        self.set_band_story(scope)
        self.pin_caret_in_band(scope, blocks[0].id)

    def exit_band_story(self) -> None:
        """
        Leave story mode and put the caret back in the first body block.
        """
        self.set_band_story(None)
        blocks = container_blocks(self.runtime.doc, "body")
        if blocks:
            position = DocPosition(block_id=blocks[0].id, offset=0)
            self.set_selection(DocSelection(anchor=position, focus=position))
            self.focus_editor()

    def _selection_deps(self) -> SelectionControllerDeps:
        def tree() -> LayoutTree:
            return self.tree

        return SelectionControllerDeps(
            container=self._container,
            get_tree=tree,
            get_doc=lambda: self.runtime.doc,
            get_selection=lambda: self.runtime.selection,
            set_selection=self.set_selection,
            get_cell_selection=lambda: self.runtime.cell_selection,
            set_cell_selection=self._set_cell_selection,
            client_to_page=self._client_to_page,
            get_grid_spacing=self.view.layer.get_grid_spacing,
            is_snap_to_grid=self.view.layer.get_snap_to_grid,
            focus_proxy=self.view.setFocus,
            on_delete_selection=self._on_delete_selection,  
            get_story=self.band_story,
            set_story=self.set_band_story,
            ensure_band=self.ensure_band_for_input,
            decoration_at=self.view.layer.decoration_at,
            on_decoration_click=self._dispatch_decoration_click,  
            select_object=self.select_object,
            toggle_object_selection=self.toggle_object_selection,
            has_selected_object=self.has_selected_object,
            cycle_object_focus=self.cycle_object_focus,
            nudge_selected_object=self.nudge_selected_object,
            delete_selected_object=self.delete_selected_object,
            # The grip SESSION (live guide + release commit) lives in the
            # controller (input/selection_controller _BoundaryDrag); the
            # guide paints on the paint layer, the commit dispatches below.
            # The guide callbacks double as the grip CURSOR: hover/drag arms
            # SizeHor/SizeVer, the release/hover-clear guide(None) resets to
            # the arrow - start_column_drag just pre-arms it at press time.
            start_column_drag=lambda _hit, _ev: self._set_grip_cursor(True),
            set_column_guide=lambda _guide: self._set_grip_guide(_guide, True),
            start_row_drag=lambda _hit, _ev: self._set_grip_cursor(False),
            set_row_guide=lambda _guide: self._set_grip_guide(_guide, False),
            end_column_drag=self._end_column_drag,
            end_row_drag=self._end_row_drag,
            table_col_mins=self._table_col_mins,
            # The corner move handle mirrors the grip seams: the handle
            # callback paints the icon AND owns its cursor (SizeAll while it is
            # shown, the arrow when it clears), the release resequences below.
            set_table_move_handle=self._set_table_move_handle,
            end_table_move=self._end_table_move,
            end_table_corner=self._end_table_corner,
            apply_object_move=self.apply_object_move,
            lift_inline_object=self.lift_inline_object,
            begin_object_move_preview=self._begin_object_move_preview,
            preview_object_move=self._preview_object_move,
            end_object_move_preview=self._end_object_move_preview,
            snap_object_move=self._snap_object_move,
            duplicate_object_at=self._duplicate_object_at,
            ensure_caret_paragraph=self._ensure_caret_paragraph,
            exit_object_to_caret=self._exit_object_to_caret,
            on_tab=self._tab_in_table,
            jump_to_block=self._jump_to_block,
            on_anchor_jump=lambda _target, _block_id: None,
            on_sdt_press=self._sdt_popup.handle_press,  # inline control press
            get_active_shape_text=lambda: self._active_shape_text,
            get_shape_scope=self._shape_scope,
            get_shape_text_paragraphs=self._shape_text_paragraphs,
            shape_text_rect=lambda _sid: object_rect(self.tree, _sid),
            shape_has_text=self._shape_has_text,
            enter_shape_text=self._enter_shape_text,
            exit_shape_text=self._exit_shape_text,
            enter_selected_shape_text=self._enter_selected_shape_text,
            start_shape_text=self._start_shape_text,
            open_url=self._open_external_url,
            schedule_frame=self._schedule_frame,
            cancel_frame=self._cancel_frame,
        )

    def _set_cell_selection(self, selection: Any) -> None:
        self.runtime.cell_selection = selection
        self.schedule_context_toolbars()

    # ---- table grip resize (the interactive column/row boundary drag) ----

    def _set_grip_cursor(self, horizontal: bool) -> None:
        """Show the resize cursor while a table boundary grip is armed.

        OOXML swaps the pointer to a double-headed arrow over a table boundary
        (horizontal for a column edge, vertical for a row edge); hover arms it
        through ``start_column_drag``/``start_row_drag`` at press time and the
        guide callbacks keep it for the whole gesture.
        """
        shape = (
            Qt.CursorShape.SizeHorCursor if horizontal else Qt.CursorShape.SizeVerCursor
        )
        self.view.viewport().setCursor(shape)

    def _set_grip_guide(
        self, guide: ColumnGuide | RowGuide | None, horizontal: bool
    ) -> None:
        """Paint the live grip guide and keep the pointer in sync.

        ``guide is not None`` (hover over a grip, or an active drag) arms the
        matching resize cursor; ``guide is None`` (boundary cleared, release,
        hover leave) resets it to the arrow - one seam owns both effects.
        """
        if horizontal:
            self.view.layer.set_column_guide(guide)  # type: ignore[arg-type]
        else:
            self.view.layer.set_row_guide(guide)  # type: ignore[arg-type]
        if guide is not None:
            self._set_grip_cursor(horizontal)
        else:
            self.view.viewport().setCursor(Qt.CursorShape.ArrowCursor)

    def _set_table_move_handle(self, handle: TableMoveHandle | None) -> None:
        """Paint the table move handle and keep the pointer in sync.

        ``handle is not None`` (hover over a table, an active move, or a corner
        drag) arms the pointer the handle NAMES - ``"move"`` for the corner
        icon, ``"nwse-resize"``/``"nesw-resize"`` for the bottom-corner
        diagonals - through the same cursor table the plain hover uses, so one
        seam owns both effects, exactly like ``_set_grip_guide`` does for the
        resize grips. ``None`` (corner left, release, hover leave) resets it to
        the arrow.
        """
        self.view.layer.set_table_move_handle(handle)
        if handle is not None:
            self._container.set_cursor(handle.cursor)
        else:
            self.view.viewport().setCursor(Qt.CursorShape.ArrowCursor)

    def _table_col_mins(self, table_id: str) -> tuple[float, ...]:
        """Content floor per column: each cell's longest word plus cell padding.

        The interior grip clamps against this so a text column can never be
        squeezed below what its longest unbreakable word needs (OOXML's autofit
        solve stops at the same floor - engine ``_autofit_col_min_max``); the
        word is measured with the run's own font through the seam. Returns
        ``()`` when the table is gone and the bare grip floor applies.
        """
        found = find_table_by_id(self.runtime.doc, table_id)
        if found is None:
            return ()
        t = found.table
        ncols = len(effective_fractions(t))
        mins = [0.0] * ncols
        for row in t.rows:
            col = 0
            for cell in row.cells:
                span = max(1, cell.col_span if cell.col_span is not None else 1)
                mgn = cell.margin if cell.margin is not None else DEFAULT_CELL_MARGIN
                widest = 0.0
                for b in cell.blocks:
                    if not isinstance(b, Paragraph):
                        continue
                    for run in b.runs:
                        for word in run.text.split():
                            w = measure_text_width(word, char_style_to_font(run.style))
                            if w > widest:
                                widest = w
                if widest > 0.0 and col < ncols:
                    floor = widest + mgn.left + mgn.right
                    if floor > mins[col]:
                        mins[col] = floor
                col += span
        return tuple(mins)

    def _end_column_drag(self, hit: ColumnBoundaryHit, x: float) -> None:
        """Column-grip release: move the boundary the pointer let go on.

        OOXML's INTERIOR-boundary resize moves the shared edge; the two columns bordering it
        change, the table's total width does NOT (``sum(col_widths)`` stays the grid width, so
        the rendered table keeps its extent). Under ``w:bidiVisual`` the grid paints mirrored,
        so a rightward drag SHRINKS the model column left of the boundary - hence the sign
        flip (the same flip the hover docstring in geometry.py documents). An autofit table
        freezes to ``fixed`` mode in the SAME transaction so one undo reverts both
        """
        widths = list(hit.col_widths)
        if not widths:
            return
        grid = sum(widths)
        if grid <= 0:
            return
        if hit.outer is not None:
            # ``"start"`` (the left border) commits nothing: the handle shipped as the
            # table's CORNER handle (``_end_table_move``), so no resize may
            # start from the left edge - and the hit-test never produces it.
            if hit.outer == "end":
                self._end_outer_column_drag(hit, x, widths, grid)
            return
        ci = hit.boundary_index
        if ci < 0 or ci + 1 >= len(widths):
            return
        slack = min(_RESIZE_MIN_PX, grid / 2.0)
        delta = (hit.x - x) if hit.bidi_visual else (x - hit.x)
        left = max(slack, min(grid - slack, widths[ci] + delta))
        # Content floor (preview clamps identically, so guide == commit):
        # neither neighbour shrinks below its cells' longest word + padding,
        # and when those floors already fill the grid the boundary stays put.
        mins = self._table_col_mins(hit.table_id)
        if len(mins) == len(widths):
            lo = max(slack, mins[ci])
            hi = grid - max(slack, mins[ci + 1])
            if lo <= hi:
                left = max(lo, min(hi, left))
            else:
                left = widths[ci]
        # The column BORDERING the boundary absorbs the delta (the same
        # "touching column absorbs" contract as the outer grip), so the TOTAL
        # is conserved exactly. The old ``widths[ci + 1] = grid - left``
        # reassigned only ONE neighbour: on a 3-column table the third column
        # was left untouched, inflating the sum (fractions not totalled
        # 1) and the fixed table then rendered WIDER than authored - the
        # charter table ran off the right page edge on every interior shrink.
        widths[ci + 1] += widths[ci] - left
        widths[ci] = left
        fractions = tuple(w / grid for w in widths)
        # Defensive: an interior resize never CHANGES the total, so the table
        # cannot reach any further past the page edge than the layout already
        # put it (an authored px width may legitimately overflow the CONTENT
        # box - engine resolve_table_width) - no clamp can move anything here.
        found = find_table_by_id(self.runtime.doc, hit.table_id)
        mode = found.table.width_mode if found is not None else None
        if mode in ("autofitContents", "autofitWindow"):
            self.runtime.dispatch(
                set_table_width_mode_cmd(
                    hit.table_id, "fixed", freeze_fractions=fractions
                )
            )
        else:
            self.runtime.dispatch(
                set_table_col_fractions_cmd(hit.table_id, fractions)
            )

    def _end_outer_column_drag(
        self, hit: ColumnBoundaryHit, x: float, widths: list[float], grid: float
    ) -> None:
        """Outer-border release: resize the WHOLE table (OOXML's right-table-edge drag).

        The grid is anchored at the table's left edge and mirrors inside itself under
        ``w:bidiVisual`` (engine ``_place_table``), so the dragged RIGHT border always moves
        in the direction of the pointer - no sign flip, the flip belongs to interior
        boundaries where the border stays put and the MODEL columns around it swap. The column
        touching the border absorbs the delta (the LAST model column in LTR, the FIRST under
        bidiVisual), which keeps every other column exactly where it paints on screen.
        """
        section = self.runtime.doc.section
        edge = hit.table_x + clamp_outer_grid_width(
            hit.table_x,
            widths,
            x,
            hit.bidi_visual,
            section.page_width_px - hit.table_x,
        )
        new_grid = edge - hit.table_x
        grow = new_grid - grid
        if abs(grow) <= 1e-9:
            return  # clamped back onto the start position: nothing to undo
        # The column TOUCHING the dragged border absorbs the delta: the last
        # model column in LTR, the first under w:bidiVisual - so every other
        # column keeps its exact position on screen.
        touching = 0 if hit.bidi_visual else len(widths) - 1
        widths[touching] += grow
        fractions = tuple(w / new_grid for w in widths)
        found = find_table_by_id(self.runtime.doc, hit.table_id)
        mode = found.table.width_mode if found is not None else None
        self.runtime.dispatch(
            set_table_width_and_mode_cmd(
                hit.table_id,
                "fixed" if mode in ("autofitContents", "autofitWindow") else None,
                fractions,
                new_grid,
            )
        )

    def _end_row_drag(self, hit: RowBoundaryHit, y: float) -> None:
        """Row-grip release: set THAT row's height to the dragged edge (a row
        drag sizes one row, unlike columns which redistribute - the hit-test
        docstring). The rendered height is ``edge − row_top``; the new height
        keeps the existing ``atLeast``/``exact`` rule (absent trHeight reads as
        ``atLeast``, OOXML's implicit rule) and stops at the page bottom -
        ``page_limit = page_height − row_top`` (a row may fill the rest of the
        paper, never run off it - the same page ceiling the column drag
        applies, mirrored on the vertical axis)."""
        found = find_table_by_id(self.runtime.doc, hit.table_id)
        if found is None or hit.row_index >= len(found.table.rows):
            return
        row = found.table.rows[hit.row_index]
        current = hit.y - hit.row_top
        value = max(_RESIZE_MIN_PX, current + (y - hit.y))
        page_limit = self.runtime.doc.section.page_height_px - hit.row_top
        value = min(value, max(_RESIZE_MIN_PX, page_limit))
        rule: Literal["atLeast", "exact"] = "atLeast"
        if row.props is not None and row.props.height is not None:
            rule = row.props.height.rule
        self.runtime.dispatch(
            set_row_height_cmd(
                hit.table_id, hit.row_index, RowHeight(value=value, rule=rule)
            )
        )

    # ---- table move handle (OOXML's top-left corner icon) -------------------

    @staticmethod
    def _placed_block_extent(block: PlacedBlock) -> tuple[float, float]:
        """``(top, bottom)`` of a top-level placed block, in page coordinates.

        A table carries its own box; a text block is the span of its lines;
        every other kind (image / equation / custom / shape) is atomic and
        measures its own box. An empty block collapses to a point - its TOP
        still orders it correctly against the pointer.
        """
        if block.table is not None:
            return (block.y, block.table.y + block.table.height)
        if block.lines:
            return (block.y, block.y + max(ln.y + ln.height for ln in block.lines))
        for payload in (block.image, block.equation, block.custom, block.shape):
            if payload is not None:
                return (block.y, block.y + payload.height)
        return (block.y, block.y)

    def _table_drop_index(self, table_id: str, page_index: int, y: float) -> int | None:
        """Where a table dropped at page-y ``y`` belongs in ``doc.blocks``.

        Returns the destination index measured among the OTHER blocks (the command removes the
        table first, exactly like ``move_anchored_object_to_index``), or ``None`` when the
        document not holds the table.
        """
        doc = self.runtime.doc
        from_index = next((i for i, b in enumerate(doc.blocks) if b.id == table_id), -1)
        if from_index == -1:
            return None
        doc_index = {b.id: i for i, b in enumerate(doc.blocks)}
        page_base: dict[int, float] = {}
        base = 0.0
        for pg in self.tree.pages:
            page_base[pg.index] = base
            base += pg.height_px
        drop_y = page_base.get(page_index, 0.0) + y
        entries: list[tuple[int, float]] = []
        seen: set[str] = set()
        for pg in self.tree.pages:
            pb = page_base.get(pg.index, 0.0)
            for b in pg.blocks:
                if b.block_id == table_id:
                    continue  # the moved table is never its own target
                if b.block_id in seen:
                    continue  # a table chunk repeated on a later page counts once
                seen.add(b.block_id)
                di = doc_index.get(b.block_id)
                if di is None:
                    continue
                top, bottom = self._placed_block_extent(b)
                entries.append((di, pb + (top + bottom) / 2.0))
        entries.sort()
        target = None
        for di, center in entries:
            if center <= drop_y:
                target = di
        if target is None:
            return 0  # above every block: land first
        # Read in the list the command builds (the table already removed), so
        # dropping AFTER a block that sits below the table still lands right
        # behind it instead of one slot short.
        return target - (1 if target > from_index else 0) + 1

    def _end_table_move(self, table_id: str, page_index: int, y: float) -> None:
        """Corner-handle release: move the table to the slot the pointer let go
        on - one undoable reorder (OOXML repositions a table by dropping it
        between two blocks; here that is Remove + Insert, the same pair an
        anchored object's cross-page drop uses)."""
        to_index = self._table_drop_index(table_id, page_index, y)
        if to_index is None:
            return
        self.runtime.dispatch(move_table_block_cmd(table_id, to_index))

    def _end_table_corner(
        self,
        hit: TableCornerHit,
        start_x: float,
        start_y: float,
        x: float,
        y: float,
    ) -> None:
        """Bottom-corner release: commit the diagonal resize the live ghost previewed - ONE
        undoable transaction (OOXML resizes a table's whole box from a corner in a single step,
        so the grid and the row heights must share one Ctrl+Z).

        The geometry comes from the SAME ``corner_drag_geometry`` the preview ran (page sides
        + content floor included), so the drop cannot land where the ghost then refused to go.
        The section's page box is the commit-time truth (the preview read it off the tree;
        sections may resize pages mid-doc, and the paper edge is what the clamp honours). A
        """
        section = self.runtime.doc.section
        col_mins = self._table_col_mins(hit.table_id)
        geo = corner_drag_geometry(
            hit,
            start_x,
            start_y,
            x,
            y,
            section.page_width_px,
            section.page_height_px,
            col_mins,
        )
        old_grid = sum(hit.col_widths)
        old_height = hit.table_height
        grid_changed = abs(geo.grid - old_grid) > 1e-9
        height_changed = abs(geo.height - old_height) > 1e-9
        if not grid_changed and not height_changed:
            return  # clamped back onto the start position: nothing to undo
        fractions: tuple[float, ...] | None = None
        preferred: float | None = None
        mode: Literal["fixed", "autofitContents", "autofitWindow"] | None = None
        if grid_changed and old_grid > 0:
            # The drag scales the grid ORANALLY (every column keeps its
            # fraction), so the FRACTIONS are just the pre-drag ones - the
            # same numbers the preview's col_lines land on.
            fractions = tuple(w / old_grid for w in hit.col_widths)
            # ...and the new total is written as the preferred px width so the
            # resize sticks instead of snapping back to the content span on the
            # next layout (resolve_table_width's pref contract).
            preferred = geo.grid
            found = find_table_by_id(self.runtime.doc, hit.table_id)
            mode = (
                "fixed"
                if found is not None
                and found.table.width_mode in ("autofitContents", "autofitWindow")
                else None
            )
        row_heights: list[tuple[int, RowHeight]] = []
        if height_changed:
            # One SetRowHeightOp per placed row, scaled by one ratio and keeping
            # each row's existing atLeast/exact rule (the same preserve the
            # single-row grip commit does).
            found = find_table_by_id(self.runtime.doc, hit.table_id)
            for ri, new_h in zip(hit.row_indices, geo.row_heights, strict=True):
                rule: Literal["atLeast", "exact"] = "atLeast"
                if found is not None and 0 <= ri < len(found.table.rows):
                    row = found.table.rows[ri]
                    if row.props is not None and row.props.height is not None:
                        rule = row.props.height.rule
                row_heights.append((ri, RowHeight(value=new_h, rule=rule)))
        cmd = resize_table_corner_cmd(
            hit.table_id, fractions, preferred, mode, tuple(row_heights) or None
        )
        if cmd is not None:
            self.runtime.dispatch(cmd)

    def _client_to_page(self, x: float, y: float) -> PagePoint | None:
        """Convert client coordinates to a ``solidwriting.input.PagePoint``.

        The Qt paint layer's own PagePoint is a distinct dataclass, so the
        matching page-local point is rebuilt in the model's input type.
        """
        hit = self.view.layer.client_to_page(x, y)
        if hit is None:
            return None
        return PagePoint(page_index=hit.page_index, x=hit.x, y=hit.y, inside=hit.inside)

    def _update_band_hover(self, x: float, y: float) -> None:
        """Keep the header/footer hover Edit chip hidden; margins open on double-click."""
        del x, y
        self._hide_band_hover()

    def _hide_band_hover(self) -> None:
        """Park the band affordance (leave / click / wheel / scroll / story)."""
        self._band_hover.hide()
        self.view.layer.set_hovered_band(None)

    def _jump_to_block(
        self,
        block_id: str,
        *,
        reveal: bool = True,
        known: Paragraph | None = None,
    ) -> None:
        """Caret on the block; ``reveal=False`` places it without scrolling.

        TOC/navigator jumps always reveal (that is the whole point of the
        jump); the startup caret seed passes False from a navigated view -
        see ``_seed_initial_caret``. ``known`` lets the caller hand over a
        paragraph it already resolved; the startup seed uses it so the first
        caret does not build the full 904k-entry paragraph index just to
        validate an object it already holds.
        """
        if known is None or known.id != block_id:
            if block_by_id(self.runtime.doc, block_id) is None:
                return
        position = DocPosition(block_id=block_id, offset=0)
        self.set_selection(DocSelection(anchor=position, focus=position))
        caret = self._caret_of(position)
        if reveal and caret is not None:
            self.view.layer.ensure_visible(caret)

    def reveal_block(self, block_id: str) -> None:
        """
        Same behavior as the TOC jump: put the caret on the block and bring
        it into view (this is the adapter ``showOrganizePages`` calls).
        """
        self._jump_to_block(block_id)

    # ------------------------------------------------------------------
    # EditorHandle verbs the panes and contextual toolbars call

    # ------------------------------------------------------------------

    @property
    def ribbon_controller(self) -> RibbonController | None:
        """
        Read-only view of the controller created by :meth:`build_ribbon`;
        panes fall back to their own dialog when no ribbon was mounted.
        """
        return self._ribbon_ctl

    def focus_editor(self) -> None:
        self.view.setFocus()

    def now_ms(self) -> int:
        return _now_ms()

    def current_format(self) -> CurrentFormat:
        from solidwriting.ui.ribbon_commands import current_format

        return current_format(self)

    def current_para_style(self) -> Any:
        from solidwriting.ui.ribbon_commands import current_para_style

        return current_para_style(self)

    def toggle_style(self, key: str) -> None:
        self.runtime.toggle_style(key)

    def set_char_style(self, patch: Mapping[str, Any]) -> None:
        from solidwriting.editor.commands import set_char_style as set_char_style_cmd

        selection = self.runtime.selection
        if selection is not None and not selection.is_collapsed:
            self.runtime.dispatch(set_char_style_cmd(patch))
            return
        if selection is None:
            return
        pending: dict[str, Any] = dict(self.runtime.pending_style or {})
        pending.update(patch)
        self.runtime.pending_style = pending
        self._note_seam("announce")
        self.notify_change()

    def align_text(self, align: Literal["left", "center", "right", "justify"]) -> None:
        from solidwriting.editor.commands import set_alignment

        self.runtime.dispatch(set_alignment(align))

    def block_page(self, block_id: str) -> int | None:
        caret = self._caret_of(DocPosition(block_id=block_id, offset=0))
        return caret.page_index + 1 if caret is not None else None

    def reveal_bookmark(self, name: str) -> None:
        bookmarks = self.runtime.doc.bookmarks or {}
        bookmark = bookmarks.get(name)
        if bookmark is None:
            return
        if block_by_id(self.runtime.doc, bookmark.start.block_id) is None:
            return
        caret = self._caret_of(bookmark.start)
        if caret is None:
            return  # anchored in hidden/unplaced content - nothing to show
        self.set_selection(DocSelection(anchor=bookmark.start, focus=bookmark.end))
        self.view.layer.ensure_visible(caret, "center")

    # ------------------------------------------------------------------
    # Hyperlink + note handle verbs
    # ------------------------------------------------------------------

    def link_at_caret(self) -> str | None:
        """
        at the caret (focus position), or None. Drives the ribbon link button's
        pressed state, the context menu's hyperlink group, and the edit dialog's
        prefill.
        """
        from solidwriting.editor.commands import link_at_position

        selection = self.runtime.selection
        if selection is None:
            return None
        return link_at_position(self.runtime.doc, selection.focus)

    def note_at_caret(self) -> Any:
        """Return the note whose superscript marker sits at the caret, or ``None``.

        Drives the context menu's note group (Go to note, Delete note).
        """
        from solidwriting.editor.commands import note_at_position

        selection = self.runtime.selection
        if selection is None:
            return None
        return note_at_position(self.runtime.doc, selection.focus)

    def go_to_note(self, kind: str, note_id: str) -> None:
        """Reveal a note by dropping the caret into its first block.

        Note bodies are real indexed page blocks, so this is the same
        set-selection and ensure-visible sequence as revealing a block.
        """
        registry = self.runtime.doc.footnotes if kind == "footnote" else self.runtime.doc.endnotes
        story = (registry or {}).get(note_id)
        if not story:
            return
        first = next((block for block in story if isinstance(block, Paragraph)), None)
        if first is None:
            return
        position = DocPosition(block_id=first.id, offset=0)
        self.set_selection(DocSelection(anchor=position, focus=position))
        caret = self._caret_of(position)
        if caret is not None:
            self.view.layer.ensure_visible(caret, "center")

    def open_link_dialog(self, url: str = "") -> None:
        """Open the link dialog, prefilled with ``url`` (empty means insert).

        Routes through the ribbon controller's dialog, anchored on the canvas
        view.
        """
        ctl = self._ribbon_ctl
        if ctl is None:
            return
        ctl.link_dialog(self.view, url)

    # ------------------------------------------------------------------
    # Context-menu front doors
    # Each routes through the ribbon controller, exactly as
    # ``open_link_dialog`` does, so a headless mount (no ribbon) no-ops.
    # ------------------------------------------------------------------

    def open_style_manager(
        self, sel: tuple[StyleKind, str] | None = None
    ) -> None:
        """Open the style manager seeded to ``sel``. ``sel`` names any ``StyleKind`` -
        the table context menu seeds ``("table", …)`` for its Manage Table
        Styles… row (the manager's kind list carries "table")."""
        ctl = self._ribbon_ctl
        if ctl is None:
            return
        ctl.open_style_manager(sel)

    def new_comment(self) -> None:
        """Open the New Comment composer on the selection."""
        ctl = self._ribbon_ctl
        if ctl is None:
            return
        ctl.new_comment()

    def open_field_constructor(self, initial=None) -> None:
        """Open the Insert/Edit field modal."""
        ctl = self._ribbon_ctl
        if ctl is None:
            return
        ctl.open_field_constructor(initial)

    def open_toc_properties(self) -> None:
        """Open the Table of Contents options dialog."""
        ctl = self._ribbon_ctl
        if ctl is None:
            return
        ctl.open_toc_properties()

    def update_field_at_caret(self) -> None:
        """OOXML's F9 on the caret's field."""
        ctl = self._ribbon_ctl
        if ctl is None:
            return
        ctl.update_field_at_caret()

    def reveal_review(self, review_id: str) -> None:
        review = self.runtime.review
        anchor = next(
            (s.anchor for s in review.suggestions if s.id == review_id),
            None,
        )
        if anchor is None:
            anchor = next((t.anchor for t in review.threads if t.id == review_id), None)
        if anchor is None:
            return
        if block_by_id(self.runtime.doc, anchor.start.block_id) is None:
            return
        caret = self._caret_of(anchor.start)
        if caret is None:
            return  # anchored in unplaced content
        self.set_selection(DocSelection(anchor=anchor.start, focus=anchor.end))
        self.view.layer.ensure_visible(caret, "center")

    def reply_to_comment(
        self, thread_id: str, body: Fragment, mentions: Sequence[UserInfo] = ()
    ) -> None:
        self.runtime.reply_to_comment(thread_id, body, tuple(mentions))

    def _schedule_frame(self, callback: Callable[[], None]) -> object:
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(callback)
        timer.timeout.connect(timer.deleteLater)
        timer.start(0)
        return timer

    def _cancel_frame(self, token: object) -> None:
        if isinstance(token, QTimer):
            token.stop()
            token.deleteLater()

    def _flush_scroll_ui(self) -> None:
        if self._torn_down:
            return
        self.refresh_ruler()
        self.refresh_vruler()
        self._resync_selected_object_overlays(scroll_only=True)
        self.refresh_status(
            throttle_wc=True,
            cold_open=not self._layout_complete or self._wc_scan_doc is not None,
        )
        self.schedule_context_toolbars()

    def _on_scroll(self, _value: int) -> None:
        """Only the ruler geometry and the visible-page readout move; the canvas
        re-renders itself from the scene. Coalesces heavy ruler/status updates
        while smooth scrolling or animating a side pane."""
        if self._paste_reveal is not None:
            _, vertical, horizontal = self._paste_reveal
            if (
                self.view.verticalScrollBar().value() != vertical
                or self.view.horizontalScrollBar().value() != horizontal
            ):
                self._paste_reveal = None
        if self._zoom_anim_target is not None or self._zoom_anim_current is not None:
            # Zoom preview frames reposition scrollbars on purpose. The zoom
            # step refreshes the rulers itself and the final commit runs the
            # full _on_zoom_change refresh once, so skip this per-frame fan-out.
            return
        if hasattr(self, "_caret_glide") and self._caret_glide.tracker.active:
            self._clear_caret_glide(restore=True)
        touch = getattr(self, "_touch_controller", None)
        coasting = touch is not None and (touch.scroller.is_coasting or touch._moved)
        if (
            self._pane_animating
            or self._smooth_scroll_timer.isActive()
            or getattr(self, "_scrollbar_dragging", False)
            or coasting
        ):
            if not self._scroll_ui_timer.isActive():
                self._scroll_ui_timer.start()
            return
        self._flush_scroll_ui()

    def _on_scroll_intent(self, value: int) -> None:
        """Record a user scroll while the cold pass still owns the scene.

        Two failure modes this exists for (measured on a 707-page schema
        document): a far jump taken BEFORE the first partial publish gets
        clamped back to the top when the one-page partial tree shrinks the
        scene, and a jump taken once the extent estimate has stretched the
        scene lands the viewport in the un-boxed tail - blank. The hold below
        parks at the materialized frontier instead and re-applies this target
        as pages arrive, so the jump completes rather than disappearing.
        """
        if self._scroll_programmatic:
            return
        if self._layout_complete:
            # Warm document: ordinary scrolling, no frontier to respect.
            self._scroll_intent = None
            return
        bar = self.view.verticalScrollBar()
        # Thumb pinned to the bottom means "the END" (matching OOXML), not the
        # estimate-era pixel value: during the pass the maximum keeps moving
        # as the estimate refines, so a concrete value would land the jump
        # at an arbitrary mid-document spot. infinity rides along as the
        # frontier grows and install clamps it to the REAL end; any other
        # scroll keeps its exact target.
        self._scroll_intent = (
            math.inf if value >= bar.maximum() - 1 else float(value)
        )
        self._hold_scroll_at_frontier()

    def _scroll_park_max(self) -> float:
        """Maximum scrollbar value keeping the viewport on materialized content."""
        view = self.view
        bar = view.verticalScrollBar()
        frontier = view.viewportTransform().map(QPointF(0, view.layer.covered_bottom())).y()
        target = bar.value() + frontier - view.viewport().height()
        return max(float(bar.minimum()), min(float(bar.maximum()), target))

    def _hold_scroll_at_frontier(self) -> None:
        """Keep the viewport on materialized content during a cold pass.

        Parks past-frontier positions back at the frontier (content always on
        screen, never a void), and once the frontier grows past a pending
        intent, completes it. Both moves are idempotent, so calling this after
        every partial publish is safe; a ``blockSignals`` frame around the
        paint updates means any clamp WE cause never reaches this path as
        fake user intent.
        """
        if self._torn_down or self._layout_complete:
            return
        bar = self.view.verticalScrollBar()
        park_max = self._scroll_park_max()
        value = float(bar.value())
        if value > park_max + 0.5:
            target = park_max  # parked (or about to be) in the void: pull back
        elif (
            self._scroll_intent is not None
            and self._scroll_intent <= park_max
            and value < self._scroll_intent - 0.5
        ):
            target = self._scroll_intent  # frontier reached the request: land it
        else:
            return
        self._scroll_programmatic = True
        try:
            bar.setValue(int(round(target)))
        finally:
            self._scroll_programmatic = False

    # ------------------------------------------------------------------
    # teardown
    # ------------------------------------------------------------------

    def destroy(self) -> None:
        """
        Idempotent: a host (or a test fixture) may call it twice.
        """
        if self._torn_down:
            return
        if self._language_unsubscribe is not None:
            self._language_unsubscribe()
            self._language_unsubscribe = None
        if self._meshranium_bridge is not None:
            self._meshranium_bridge.shutdown()
        android_bridge = getattr(self, "_android_bridge", None)
        if android_bridge is not None:
            android_bridge.shutdown()
        if self._automation_bridge is not None:
            self._automation_bridge.shutdown()
        if self._live_mcp_bridge is not None:
            self._live_mcp_bridge.shutdown()
        if self._recovery is not None:
            self._recovery.shutdown()
        self._autosave_timer.stop()
        self._flash_timer.stop()
        self._proofing_timer.stop()
        self._gc_timer.stop()
        self._wc_timer.stop()
        self._wc_scan_timer.stop()
        self._smooth_scroll_timer.stop()
        self._scroll_ui_timer.stop()
        for anim in list(self._pane_anims.values()):
            anim.stop()
        self._pane_anims.clear()
        self._stop_save_progress()
        # A debounced post-edit re-persist armed by the last keystroke would
        # die with the window: start it NOW (non-blocking - the writes run on
        # daemon threads). Must precede _torn_down so the persist guards let
        # it through.
        self._flush_cache_persist_if_pending()
        self._torn_down = True
        if not self._layout_complete:
            self._layout_abandon_reason = "cancelled"
        self.window.setProperty("_sw_destroyed", True)
        if self._owns_window:
            self.window.hide()
        # A background open must not touch the shell after teardown. The daemon
        # worker keeps reading, but its queued result is ignored by generation.
        self._open_generation += 1
        self._open_worker = None
        self._stop_open_progress()
        if self._link_card is not None:
            self._link_card.clear()  # no orphan tooltip window
        badge = getattr(self, "_scroll_page_badge", None)
        if badge is not None:
            badge.hide()
            badge.deleteLater()
            self._scroll_page_badge = None
        if self._backstage_surface is not None:
            surf = self._backstage_surface
            self._backstage_surface = None
            surf.release()
        if self._read_aloud_bar is not None:
            self._read_aloud_bar.stop_speech()
        if hasattr(self, "_touch_controller"):
            self._touch_controller.shutdown()
        if hasattr(self, "_caret_glide"):
            self._caret_glide.shutdown()
            self._caret_glide_target = None
        self._band_hover.destroy()  # detach the band overlay and its listeners
        # The suspended full-layout pass (option b) holds engine state; a
        # generator that outlives its window would raise on the next layout().
        self._cancel_progressive_pass()
        self._pending_final_tree = None
        with self._engine_cache_lock:
            self._engine_cache_generation += 1
            self._engine_cache_load = None
            self._engine_cache_tiers = None
            self._engine_cache_from_disk = False
        self._release_document_caches()
        reset = getattr(self.engine, "reset", None)
        if callable(reset):
            reset()
        undo_stack = getattr(self, "_meshranium_undo_stack", None)
        if isinstance(undo_stack, list):
            undo_stack.clear()
        # pay any deferred pass gc debt NOW (the cancel above may
        # have just added its own). Suppressed thresholds must never outlive
        # the window - a test fixture that reuses the process would inherit
        # gen1/gen2 turned off for every later test.
        pending = self._pending_pass_gc
        if pending is not None:
            if self._gc_deep_is_affordable():
                gc.collect(1)
                gc.collect(2)
            # The THRESHOLDS are what must be restored (a reused process must
            # never inherit the suppression); the walks themselves reclaim
            # nothing on a steady heap and would hang a huge window's close.
            gc.set_threshold(*pending)
            self._pending_pass_gc = None
        # A pending debounced cold-pass restart must not outlive the window.
        self._cold_restart_timer.stop()
        self._smooth_scroll_timer.stop()
        self._smooth_scroll_rem_x = 0.0
        self._smooth_scroll_rem_y = 0.0
        self._smooth_scroll_last_ms = 0.0
        self._zoom_settle_timer.stop()
        if self._zoom_anim is not None:
            self._zoom_anim.stop()
        # A background copy must not land on the clipboard after the window is
        # gone: the daemon serializer finishes on its own and its result is
        # dropped here (a poll firing on a dead shell would be a no-op anyway).
        self._copy_timer.stop()
        with self._copy_lock:
            self._copy_thread = None
            self._copy_done = None
            self._copy_result = None
            self._copy_content = None
            self._copy_unsupported = False
        # A windowed cache mount leaves its page store open for on-demand
        # fills; teardown must close it (and drop the layer's adopted pages).
        self._close_page_store()
        self._drop_text_preview()
        self._sdt_popup.close()  
        self.cancel_format_painter()  # - ``painter`` teardown
        for cleanup in list(self._cleanups):
            cleanup()
        self._cleanups.clear()
        # Drop the transient context toolbars and their timer.
        if self._context_toolbars is not None:
            self._context_toolbars.destroy()
            self._context_toolbars = None
        self.find_bar.teardown()
        self._shortcut_f.setEnabled(False)
        if self.ruler.dragging is not None:
            self.ruler.releaseMouse()
        if self.vruler.dragging is not None:
            self.vruler.releaseMouse()
        # The frame controller owns the overlay through the protocol
        # (``ObjectFrame.destroy`` → ``view.dispose``); it must go BEFORE the
        # paint layer, whose scene hosts the items it detaches.
        self.object_frame.destroy()
        self.co_select_overlay.dispose()
        # Qt side of the filter removal: the filters must not
        # outlive the widgets they observe.
        self.view.removeEventFilter(self)
        self._viewport.removeEventFilter(self)
        self.root.removeEventFilter(self)
        # - the shell window stopped accepting drops with the shell gone.
        self.window.removeEventFilter(self)
        self.window.setAcceptDrops(False)
        self.view.layer.destroy()
        self.window.takeCentralWidget()
        self.root.deleteLater()
        if self._owns_window:
            self.window.deleteLater()
        # always owns its canvas) - the deterministic shim comes back once the
        # last live editor is gone.
        _restore_editor_measure_context()


def _now_ms() -> int:
    """``now`` runtime seam when a host doesn't inject its own."""
    return int(time.time() * 1000)


# ---------------------------------------------------------------------------
# Canonical clone-font substitutions
# ---------------------------------------------------------------------------

#: Clone tokens that no face in the Qt font database carries. The bundled clone TTFs are never
#: added to the database, so :func:`QFont` falls back to the generic default face for them and
#: every advance width comes out too narrow (the wrapped text runs long, pages get short). Map
#: each token onto the metric-compatible original OOXML renders. ``insertSubstitution`` applies
#: only as a FALLBACK, so a document that names the real face still gets it, and the canvas
#: font strings stay byte-identical (the recorded goldens pin those strings). Every pair is
#: admitted on measurement alone: measured over the corpus: ``Cousine`` alone takes the schema
#: sample 687 -> 741 pages against OOXML's 735 and leaves every other file unchanged, and
_CANONICAL_FONT_SUBSTITUTIONS: Final[tuple[tuple[str, str], ...]] = (
    ("Cousine", "Courier New"),
    ("TimesNewRoman", "Times New Roman"),
    # The bundled fallback faces register the family names inside their TTF
    # metadata (with spaces). Old documents and config files carry the
    # no-space tokens; Qt would fuzzy-match those to an unrelated face.
    ("NotoSansSC", "Noto Sans SC"),
    ("NotoSansArabic", "Noto Sans Arabic"),
    ("NotoSansHebrew", "Noto Sans Hebrew"),
    ("StixTwoMath", "STIX Two Math"),
)


def _install_font_substitutions() -> None:
    """Install the clone-token aliases.

    Must run at import time: :class:`QFont` memoises family resolution, so an
    alias installed after any canvas font was built would change nothing.
    """
    for token, canonical in _CANONICAL_FONT_SUBSTITUTIONS:
        QFont.insertSubstitution(token, canonical)


_install_font_substitutions()


#: Whether the bundled Arimo faces reached Qt's font database (retried on
#: mount when import ran before any QGuiApplication existed).
_BUNDLED_FACES_LOADED = False


def _load_bundled_faces() -> None:
    """Load the bundled faces into Qt's font database.

    No OS font carries the clone families (``Arimo``, ``Gelasio``, ``Caladea``,
    ``Carlito``, ``Cousine``, ``TimesNewRoman``, the CJK/Arabic/Hebrew/math
    fallbacks), so canvas paint fell back to a DIFFERENT, narrower face than
    the wrap metrics - e.g. Gelasio resolving to Tahoma measured 182px where
    The real Gelasio face measured 273px, a 1.5x text stretch that
    shifted every glyph as text grew (the letter-tremble complaint) and made
    letter widths look wrong. Qt memoises family resolution, so this has to
    happen before the first canvas font is built; called at import and retried
    from :func:`_install_editor_measure_context`.
    """
    global _BUNDLED_FACES_LOADED
    if _BUNDLED_FACES_LOADED:
        return
    if QApplication.instance() is None:
        # addApplicationFont dereferences the GUI app's font database; without
        # one it crashes at C level (access violation - the exception never
        # reaches Python). Import before any QApplication will retry on mount.
        return
    from PySide6.QtGui import QFontDatabase

    from solidwriting.resources import fonts_dir

    try:
        directory = fonts_dir()
        loaded = True
        for path in sorted(directory.glob("*.ttf")):
            loaded = QFontDatabase.addApplicationFont(str(path)) != -1 and loaded
        _BUNDLED_FACES_LOADED = loaded
    except Exception:  # font IO/Qt hiccup - mount will retry
        _BUNDLED_FACES_LOADED = False


_load_bundled_faces()


# ---------------------------------------------------------------------------
# Host measure context
# ---------------------------------------------------------------------------

#: The font-backed context live mounts seat, created on first install so
#: importing this module does not pull in the optional PDF stack. Kept as a
#: module global so :func:`_restore_editor_measure_context` can recognise its
#: own pin (the object only caches the current font spec, like the Qt
#: singleton did).
_PDF_MEASURE_CTX: MeasureContext | None = None


def _pdf_measure_context() -> MeasureContext:
    """Lazily create the font-backed context used by live mounts."""
    global _PDF_MEASURE_CTX
    if _PDF_MEASURE_CTX is None:
        from solidwriting.formats.pdf.measure_context import PdfMeasureContext

        _PDF_MEASURE_CTX = PdfMeasureContext()
    return _PDF_MEASURE_CTX

#: Live :func:`mount_editor` calls - they share the one font-only
#: :func:`_PDF_MEASURE_CTX`, so the seam stays seated while ANY editor is up.
_MEASURE_DEPTH = 0
#: What was injected before the first live mount (``None`` = the deterministic
#: shim), put back when the last editor tears down.
_MEASURE_PREV: MeasureContext | None = None


def _install_editor_measure_context() -> None:
    """Measure layout through the font-backed :class:`PdfMeasureContext`.

    OOXML lays glyphs out on ceil-ed integer-pixel advances (see
    ``solidwriting.formats.pdf.measure_context.word_advance``), which the
    font-backed context reproduces - the editor then wraps on OOXML's line
    breaks (schema sample: 734 pages / 30731 lines against OOXML's 735 / 30638)
    instead of Qt's hint-rounded, Tahoma-substituted fallback metrics. The
    deterministic shim's ``chars x size x 0.5`` widths would still disagree
    with the painted glyphs; the paint face itself is brought in line
    by :func:`_load_bundled_faces`.
    """
    _load_bundled_faces()
    global _MEASURE_DEPTH, _MEASURE_PREV
    if _MEASURE_DEPTH == 0:
        _MEASURE_PREV = swap_measure_context(_pdf_measure_context())
    _MEASURE_DEPTH += 1


def _restore_editor_measure_context() -> None:
    """Undo :func:`_install_editor_measure_context` - the pre-mount context comes
    back only when the LAST live editor tears down, and only if the seam is
    still ours (a host/test that re-seated it keeps its own pin)."""
    global _MEASURE_DEPTH
    if _MEASURE_DEPTH == 0:
        return
    _MEASURE_DEPTH -= 1
    if _MEASURE_DEPTH == 0 and _current_measure_context() is _PDF_MEASURE_CTX:
        swap_measure_context(_MEASURE_PREV)


def mount_editor(
    doc: Document,
    *,
    view: ViewOptions | None = None,
    readonly: bool = False,
    config: ResolvedConfig | None = None,
    commands: tuple[EditorCommand, ...] = (),
    search: SearchBackend | None = None,
    allowed_modes: Sequence[EditMode] | None = None,
    window: QMainWindow | None = None,
    theme_name: ThemeName = "light",
    on_ready: Callable[[RibbonContext], None] | None = None,
    on_event: Callable[[str, Any], None] | None = None,
    on_load_progress: Callable[[LoadProgress], None] | None = None,
    ribbon: bool = False,
    customize_ribbon: CustomizeRibbon | None = None,
    complete_layout: bool = False,
    desktop_services: bool = False,
    platform_profile: PlatformProfile | str | None = None,
) -> EditorApp:
    from solidwriting.diagnostics import install_crash_hooks

    install_crash_hooks()
    _install_editor_measure_context()
    try:
        app = EditorApp(
            doc,
            view=view,
            readonly=readonly,
            config=config,
            commands=commands,
            search=search,
            allowed_modes=allowed_modes,
            window=window,
            theme_name=theme_name,
            on_ready=on_ready,
            on_event=on_event,
            on_load_progress=on_load_progress,
            complete_layout=complete_layout,
            platform_profile=platform_profile,
        )
    except BaseException:
        _restore_editor_measure_context()  # a failed mount must not leave the seam seated
        raise
    app.customize_ribbon = customize_ribbon
    if ribbon:
        app.build_ribbon()
    # Watch every native control for the pointer, so Enter can name the
    # ``Button`` role the style needs to paint a face you can actually see.
    install_hover_deep(app.window, theme_name)
    # The shell is built; freeze the label ink of every native control that
    # would otherwise let QWindows11Style derive a white label on Light.
    pin_text_ink_deep(app.window)
    # And record every icon's source markup, so a live theme switch has
    # something to redraw (``QIcon`` keeps the stroke colour as a raster).
    refresh_icons_deep(app.window)
    if desktop_services:
        app._start_desktop_services()
    return app
