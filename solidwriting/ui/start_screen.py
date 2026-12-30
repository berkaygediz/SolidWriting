# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""SolidWriting Start Screen: visual template cards, open file, and recent documents."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from time import monotonic
from typing import Final, Literal, cast

from PySide6.QtCore import (
    QEvent,
    QModelIndex,
    QPersistentModelIndex,
    QRectF,
    QSize,
    Qt,
    QTimer,
)
from PySide6.QtGui import (
    QColor,
    QEnterEvent,
    QFont,
    QFontMetrics,
    QIcon,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPalette,
    QPen,
    QPixmap,
    QResizeEvent,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QAbstractScrollArea,
    QAbstractSpinBox,
    QApplication,
    QBoxLayout,
    QButtonGroup,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from solidwriting.formats.builder import DocumentBuilder, PageSetup, PageSizeName
from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import Document
from solidwriting.ui.dialog_shell import DialogShellOptions, create_dialog_shell
from solidwriting.ui.i18n import tl
from solidwriting.ui.icons import ICONS
from solidwriting.ui.mobile_sheet import install_mobile_scroll_handlers
from solidwriting.ui.native_theme import (
    ThemeName,
    build_palette,
    palette_with,
    pin_text_ink_deep,
    scrollbar_stylesheet,
)
from solidwriting.ui.platform_profile import (
    PlatformProfile,
    resolve_platform_profile,
)
from solidwriting.ui.preference_store import preference_store
from solidwriting.ui.qt_canvas import QPainterPaintSurface
from solidwriting.ui.recent_list import push_recent, read_recent
from solidwriting.ui.renderer import PaintInputs, paint_page
from solidwriting.ui.responsive import classify_viewport
from solidwriting.ui.ribbon_chrome import _AutoSaveSwitch
from solidwriting.ui.ribbon_widgets import _svg_pixmap, refresh_icons_deep, set_control_icon
from solidwriting.ui.scroll_kinetics import (
    SWIPE_DRAG_THRESHOLD_PX,
    SWIPE_FLING_FRICTION,
    SWIPE_MAX_VELOCITY_PX_PER_MS,
    SWIPE_MIN_FLING_VELOCITY_PX_PER_MS,
    SWIPE_VELOCITY_IDLE_MS,
    SWIPE_VELOCITY_WINDOW_MS,
    WHEEL_SCROLL_DURATION_MS,
    KineticScrollController,
    SwipeGestureTracker,
    fling_distance,
    fling_duration_ms,
    fling_target,
)
from solidwriting.ui.settings_support import (
    DEFAULT_PAGE_SIZE,
    page_size_setup_name,
)
from solidwriting.ui.ui_tokens import (
    FONT_BODY,
    FONT_CAPTION,
    FONT_HEADING,
    FONT_TITLE,
    RADIUS_MD,
    RADIUS_SM,
    SPACE_LG,
    SPACE_MD,
    SPACE_SM,
    UiTokens,
    make_divider,
    style_primary_button,
    tokens_for,
)

__all__ = [
    "SWIPE_DRAG_THRESHOLD_PX",
    "SWIPE_FLING_FRICTION",
    "SWIPE_MAX_VELOCITY_PX_PER_MS",
    "SWIPE_MIN_FLING_VELOCITY_PX_PER_MS",
    "SWIPE_VELOCITY_IDLE_MS",
    "SWIPE_VELOCITY_WINDOW_MS",
    "WHEEL_SCROLL_DURATION_MS",
    "BackstageOptions",
    "BackstageView",
    "SwipeGestureTracker",
    "fling_distance",
    "fling_duration_ms",
    "fling_target",
    "DEFAULT_PAGE_SIZE_KEY",
    "PINNED_DOCS_KEY",
    "RECENT_DOCS_KEY",
    "STARTER_TEMPLATES",
    "STARTUP_PREF_KEY",
    "TEMPLATES_FOLDER_KEY",
    "StartScreenHandle",
    "StartScreenOptions",
    "StarterTemplate",
    "build_starter_document",
    "clear_recent_documents",
    "read_pinned_documents",
    "read_recent_documents",
    "record_recent_document",
    "remove_recent_document",
    "resolve_templates_folder",
    "scan_personal_templates",
    "show_start_screen",
    "toggle_pin_document",
]

RECENT_DOCS_KEY: Final[str] = "sw-recent-docs"
PINNED_DOCS_KEY: Final[str] = "sw-pinned-docs"
STARTUP_PREF_KEY: Final[str] = "sw-startup-screen"
DEFAULT_PAGE_SIZE_KEY: Final[str] = "sw-default-page-size"
TEMPLATES_FOLDER_KEY: Final[str] = "sw-templates-folder"
_PERSONAL_TEMPLATE_SUFFIXES: Final[tuple[str, ...]] = (".dotx", ".ott")
_MAX_RECENT_DOCS: Final[int] = 32


def _style_filter_input(
    edit: QLineEdit, theme: ThemeName, t: UiTokens | None = None
) -> None:
    """Give a search/filter field theme surfaces and a WCAG placeholder token."""
    tok = t or tokens_for(theme)
    edit.setStyleSheet(
        f"QLineEdit {{ background: {tok.surface_card}; color: {tok.ink_primary}; "
        f"placeholder-text-color: {tok.placeholder_ink}; "
        f"border: 1px solid {tok.border_strong}; border-radius: {RADIUS_SM}px; "
        f"padding: 4px 8px; }}"
    )
    edit.setPalette(
        palette_with(
            theme,
            {
                QPalette.ColorRole.Base: tok.surface_card,
                QPalette.ColorRole.Text: tok.ink_primary,
                QPalette.ColorRole.PlaceholderText: tok.placeholder_ink,
            },
        )
    )


class _ElidedLabel(QLabel):
    """Label that keeps its full text but paints an elided single line."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        metrics = QFontMetrics(self.font())
        return QSize(min(320, metrics.horizontalAdvance(self.text()) + 2), metrics.height() + 2)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        del event
        painter = QPainter(self)
        painter.setFont(self.font())
        painter.setPen(self.palette().color(QPalette.ColorRole.WindowText))
        text = self.fontMetrics().elidedText(
            self.text(), Qt.TextElideMode.ElideMiddle, max(0, self.width())
        )
        painter.drawText(
            self.rect(),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            text,
        )
        painter.end()


def _recent_format(raw: str) -> str:
    """Short file extension shown in the format chip."""
    name = _recent_name(raw)
    return Path(name).suffix.lstrip(".").upper() or "FILE"


def _recent_location(raw: str) -> str:
    """Human-friendly secondary line for a recent document row."""
    if raw.startswith("content://"):
        return tl("Device storage")
    path = Path(raw)
    parent = path.parent
    try:
        home = Path.home()
        if parent == home:
            return "~"
        relative = parent.relative_to(home)
        if len(relative.parts) <= 2:
            return f"~/{relative.as_posix()}" if relative.parts else "~"
        return f"…/{'/'.join(relative.parts[-2:])}"
    except ValueError:
        pass
    parts = [part for part in parent.parts if part not in (parent.anchor, "\\", "/")]
    if len(parts) > 2:
        return f"…{os.sep}{os.sep.join(parts[-2:])}"
    return str(parent)


def _recent_timestamp(raw: str) -> str:
    """Return a numeric DD-MM-YYYY modification timestamp for a recent row."""
    if raw.startswith("content://"):
        return ""
    try:
        modified = datetime.fromtimestamp(Path(raw).stat().st_mtime)
    except (OSError, OverflowError, ValueError):
        return ""
    return modified.strftime("%d-%m-%Y")


class _RowDelegate(QStyledItemDelegate):
    """Paint selection/background only for rows that carry a custom widget."""

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        view = self.parent()
        if isinstance(view, QAbstractItemView) and view.indexWidget(index) is not None:
            opt.text = ""
        style = opt.widget.style() if opt.widget is not None else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)


def _style_action_button(
    button: QPushButton,
    theme: ThemeName,
    *,
    primary: bool = False,
    danger: bool = False,
) -> None:
    """Give a Backstage button a visible face, hover and disabled state."""
    t = tokens_for(theme)
    if primary:
        hover = t.accent_hover_fill
        qss = (
            f"QPushButton {{ background: {t.accent_fill}; color: {t.accent_ink}; "
            f"border: 1px solid {t.accent_fill}; border-radius: {RADIUS_SM}px; "
            "padding: 6px 14px; font-weight: 600; }"
            f"QPushButton:hover {{ background: {hover}; border-color: {hover}; }}"
            f"QPushButton:pressed {{ background: {t.accent_fill}; }}"
            f"QPushButton:disabled {{ background: {t.accent_subtle}; "
            f"color: {t.ink_muted}; border-color: {t.border_subtle}; }}"
        )
    elif danger:
        qss = (
            f"QPushButton {{ background: {t.surface_card}; color: {t.danger_ink}; "
            f"border: 1px solid {t.border_strong}; border-radius: {RADIUS_SM}px; "
            "padding: 5px 12px; font-weight: 600; }"
            f"QPushButton:hover {{ background: {t.danger_fill}; "
            f"border-color: {t.danger_ink}; }}"
            f"QPushButton:disabled {{ background: {t.surface_subtle}; "
            f"color: {t.disabled_ink}; border-color: {t.border_subtle}; }}"
        )
    else:
        qss = (
            f"QPushButton {{ background: {t.surface_card}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_strong}; border-radius: {RADIUS_SM}px; "
            "padding: 5px 12px; font-weight: 600; }"
            f"QPushButton:hover {{ background: {t.surface_hover}; }}"
            f"QPushButton:pressed {{ background: {t.surface_hover}; }}"
            f"QPushButton:disabled {{ background: {t.surface_subtle}; "
            f"color: {t.disabled_ink}; border-color: {t.border_subtle}; }}"
        )
    button.setStyleSheet(qss)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setMinimumHeight(max(button.minimumHeight(), 30))


def _set_button_icon(button: QPushButton, icon_name: str, ink: str) -> None:
    """Set a small left-aligned icon drawn in the button's own ink colour."""
    icon = ICONS.get(icon_name)
    if not isinstance(icon, str):
        return
    pix = _svg_pixmap(icon, 14, ink=ink)
    if pix is not None:
        button.setIcon(pix)
        button.setIconSize(QSize(14, 14))


def _align_rail_button(button: QPushButton) -> None:
    """Center-align Backstage rail labels with one shared horizontal inset."""
    button.setStyleSheet(
        "QPushButton { text-align: center; padding-left: 10px; padding-right: 10px; }"
    )


def _style_list_widget(
    widget: QListWidget, theme: ThemeName, *, object_name: str
) -> None:
    """Theme a recent-document list with clear rows and selection colours."""
    t = tokens_for(theme)
    widget.setStyleSheet(
        f"QListWidget#{object_name} {{ background: {t.surface_card}; "
        f"color: {t.ink_primary}; border: 1px solid {t.border_subtle}; "
        f"border-radius: {RADIUS_SM}px; padding: 2px; outline: 0; }}"
        f"QListWidget#{object_name}::item {{ border-bottom: 1px solid {t.border_subtle}; }}"
        f"QListWidget#{object_name}::item:selected {{ background: {t.selection_fill}; "
        f"color: {t.ink_primary}; }}"
        f"QListWidget#{object_name}::item:hover {{ background: {t.surface_hover}; }}"
    )


def _make_pill(text: str, theme: ThemeName, *, strong: bool = False) -> QLabel:
    """Small uppercase chip used for formats and pinned state."""
    t = tokens_for(theme)
    pill = QLabel(text)
    pill.setObjectName("sw-file-format-pill" if not strong else "sw-file-pinned-pill")
    pill.setAutoFillBackground(True)
    pill.setMargin(3)
    pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
    background = t.accent_fill if strong else t.accent_subtle
    ink = t.accent_ink if strong else t.accent_text
    pill.setPalette(
        palette_with(
            theme,
            {
                QPalette.ColorRole.Window: background,
                QPalette.ColorRole.WindowText: ink,
            },
        )
    )
    font = pill.font()
    font.setPixelSize(FONT_CAPTION - 1)
    font.setWeight(QFont.Weight.DemiBold)
    pill.setFont(font)
    return pill


def _build_recent_row(
    raw: str,
    theme: ThemeName,
    *,
    pinned: bool = False,
    strong_name: bool = False,
) -> QWidget:
    """One recent-document row: name, chips, location line and timestamp."""
    t = tokens_for(theme)
    row = QWidget()
    row.setObjectName("sw-recent-row")
    row.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    row.setMinimumWidth(0)
    row.setToolTip(raw)
    layout = QVBoxLayout(row)
    layout.setContentsMargins(10, 6, 10, 6)
    layout.setSpacing(1)
    top = QHBoxLayout()
    top.setContentsMargins(0, 0, 0, 0)
    top.setSpacing(6)
    name = _ElidedLabel(_recent_name(raw), row)
    name_font = name.font()
    name_font.setPixelSize(FONT_BODY + 1)
    name_font.setWeight(QFont.Weight.DemiBold if strong_name or pinned else QFont.Weight.Medium)
    name.setFont(name_font)
    name.setToolTip(raw)
    name.setPalette(palette_with(theme, {QPalette.ColorRole.WindowText: t.ink_primary}))
    top.addWidget(name, 1)
    if pinned:
        top.addWidget(_make_pill("Pinned", theme, strong=True), 0)
    top.addWidget(_make_pill(_recent_format(raw), theme), 0)
    layout.addLayout(top)
    sub = QHBoxLayout()
    sub.setContentsMargins(0, 0, 0, 0)
    sub.setSpacing(6)
    location = _ElidedLabel(_recent_location(raw), row)
    loc_font = location.font()
    loc_font.setPixelSize(FONT_CAPTION)
    location.setFont(loc_font)
    location.setToolTip(raw)
    location.setPalette(palette_with(theme, {QPalette.ColorRole.WindowText: t.ink_muted}))
    sub.addWidget(location, 1)
    stamp_text = _recent_timestamp(raw)
    if stamp_text:
        stamp = QLabel(stamp_text, row)
        stamp.setObjectName("sw-file-timestamp")
        stamp.setToolTip(raw)
        stamp.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        stamp.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        stamp_font = stamp.font()
        stamp_font.setPixelSize(FONT_CAPTION)
        stamp.setFont(stamp_font)
        stamp.setPalette(palette_with(theme, {QPalette.ColorRole.WindowText: t.ink_muted}))
        sub.addWidget(stamp, 0)
    layout.addLayout(sub)
    row.setFixedHeight(52)
    return row


def _compact_rail_scrollbar_qss(theme: ThemeName) -> str:
    """Slim, high-contrast horizontal scrollbar for the mobile Backstage rail."""
    t = tokens_for(theme)
    return (
        f"QScrollBar:horizontal {{ background: {t.surface_subtle}; height: 8px; "
        "margin: 0px; border-radius: 4px; }"
        f"QScrollBar::handle:horizontal {{ background: {t.border_strong}; "
        "min-width: 28px; border-radius: 3px; margin: 1px 2px; }"
        f"QScrollBar::handle:horizontal:hover {{ background: {t.ink_muted}; }}"
        "QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal "
        "{ width: 0px; }"
        "QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal "
        "{ background: transparent; }"
    )


@dataclass(frozen=True, slots=True)
class StarterTemplate:
    id: str
    title: str
    description: str
    source: Literal["builtin", "personal"] = "builtin"
    path: Path | None = None


_T = StarterTemplate
STARTER_TEMPLATES: Final[tuple[StarterTemplate, ...]] = (
    _T("blank", "Blank Document", "Start from a clean page."),
    _T("letter", "Business Letter", "Sender, recipient, and formal body."),
    _T("report", "Structured Report", "Title, summary, sections, and table."),
    _T("notes", "Meeting Notes", "Agenda points and action items."),
    _T("essay", "Academic Essay", "Title, abstract, sections, and references."),
    _T("resume", "Resume / CV", "Header, summary, experience, and skills."),
    _T("invoice", "Service Invoice", "Billing header, line items, and totals."),
    _T("proposal", "Project Proposal", "Problem scope, plan, and deliverables."),
    _T("cover_letter", "Cover Letter", "Role pitch and structured highlights."),
    _T("syllabus", "Course Syllabus", "Schedule, grading policy, and objectives."),
    _T("handbook", "Team Handbook", "Policies, workflows, and standards."),
    _T("minutes", "Board Minutes", "Attendees, motions, votes, and tasks."),
    _T("press_release", "Press Release", "Headline, dateline, quote, and boilerplate."),
    _T("memo", "Executive Memo", "To/From header and decision summary."),
    _T("newsletter", "Monthly Newsletter", "Featured story, updates, and calendar."),
    _T("contract", "Service Agreement", "Parties, scope clauses, and signatures."),
    _T("research_paper", "Research Paper", "Abstract, methods, results table, refs."),
    _T("project_plan", "Project Charter", "Milestones table, risks, and owners."),
    _T("product_spec", "Product Spec", "Goals, requirements matrix, and UX notes."),
    _T("changelog", "Release Notes", "Version summary, fixes, and upgrades."),
    _T("sop", "Standard Procedure", "Purpose, prerequisites, and steps."),
    _T("checklist", "Launch Checklist", "Pre-flight readiness verification table."),
    _T("biography", "Speaker Bio", "Portrait intro, highlights, and contact."),
    _T("certificate", "Award Certificate", "Centered recipient recognition layout."),
    _T("agenda", "Workshop Agenda", "Timed sessions, speakers, and breaks."),
    _T("itinerary", "Travel Itinerary", "Daily schedule, flights, and stays."),
    _T("recipe_card", "Structured Recipe", "Prep metrics, ingredients, and steps."),
    _T("whitepaper", "Technical Whitepaper", "Thesis, architecture table, takeaways."),
    _T("briefing", "Policy Briefing", "Key takeaway, evidence, and options."),
    _T("portfolio", "Case Study", "Challenge, solution, metrics, and results."),
)

def resolve_templates_folder(raw: str | None = None) -> Path | None:
    """Resolve the configured personal templates folder to an absolute path."""
    value = preference_store().get_item(TEMPLATES_FOLDER_KEY) if raw is None else raw
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    expanded = os.path.expandvars(os.path.expanduser(text))
    try:
        path = Path(expanded)
        if not path.is_absolute():
            path = Path.home() / path
        return path.resolve()
    except (OSError, ValueError):
        return Path(expanded)


def scan_personal_templates(
    folder: Path | None,
) -> tuple[tuple[StarterTemplate, ...], str | None]:
    """List ``.dotx`` and ``.ott`` templates in ``folder`` with a clear error state."""
    if folder is None:
        return (), None
    try:
        if not folder.exists():
            return (), tl("not found") + f": {folder}"
        if not folder.is_dir():
            return (), tl("not a directory") + f": {folder}"
        entries = sorted(folder.iterdir(), key=lambda path: path.name.casefold())
    except OSError as exc:
        return (), tl("could not be read") + f": {folder} ({exc})"
    templates: list[StarterTemplate] = []
    used_ids: set[str] = set()
    for entry in entries:
        try:
            is_file = entry.is_file()
        except OSError:
            continue
        if not is_file or entry.suffix.lower() not in _PERSONAL_TEMPLATE_SUFFIXES:
            continue
        slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", entry.stem).strip("-_").casefold()
        base_id = f"personal-{slug or 'template'}"
        template_id = base_id
        suffix = 2
        while template_id in used_ids:
            template_id = f"{base_id}-{suffix}"
            suffix += 1
        used_ids.add(template_id)
        title = entry.stem.replace("_", " ").strip() or entry.name
        description = f"{entry.suffix.upper().lstrip('.')} · {tl('Personal template')}"
        try:
            path = entry.resolve()
        except OSError:
            path = entry
        templates.append(
            StarterTemplate(
                template_id,
                title,
                description,
                source="personal",
                path=path,
            )
        )
    return tuple(templates), None


# Swipe/kinetic scrolling tuning shared by the template strips, catalog and rails.
def _now_ms() -> float:
    """Monotonic millisecond clock used by the gesture tracker."""
    return monotonic() * 1000.0


class _KineticScrollController(KineticScrollController):
    """Kinetic scroll controller bound to the module clock used by tests."""

    def __init__(
        self,
        area: QAbstractScrollArea,
        *,
        horizontal: bool = True,
        vertical: bool = False,
    ) -> None:
        super().__init__(
            area,
            horizontal=horizontal,
            vertical=vertical,
            clock=lambda: _now_ms(),
        )
        area._sw_kinetic_scroller = self  # type: ignore[attr-defined]


def _write_json_list(key: str, items: list[str]) -> None:
    preference_store().set_item(key, json.dumps(items))


def _read_json_list(key: str) -> list[str]:
    raw = preference_store().get_item(key)
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return [x for x in parsed if isinstance(x, str) and x]


def _recent_key(path: str | Path) -> str:
    raw = str(path)
    if raw.startswith("content://"):
        return raw
    return str(Path(raw))


def _recent_name(raw: str) -> str:
    if raw.startswith("content://"):
        from urllib.parse import unquote, urlsplit

        decoded = unquote(urlsplit(raw).path).rstrip("/")
        name = decoded.rsplit("/", 1)[-1].strip() if decoded else ""
        return name or "document"
    return Path(raw).name


def _recent_label(raw: str, prefix: str = "") -> str:
    if raw.startswith("content://"):
        return f"{prefix}{_recent_name(raw)}"
    path = Path(raw)
    return f"{prefix}{path.name}   ({path.parent})"


def record_recent_document(path: str | Path) -> None:
    """Persist ``path`` at the top of the recent documents list."""
    if preference_store().get_item("sw-recent-enabled") == "off":
        return
    push_recent(RECENT_DOCS_KEY, _recent_key(path), _MAX_RECENT_DOCS)


def read_recent_documents() -> tuple[str, ...]:
    """Return the persisted recent document paths, pinned first then newest first."""
    if preference_store().get_item("sw-recent-enabled") == "off":
        return ()
    recents = list(read_recent(RECENT_DOCS_KEY, _MAX_RECENT_DOCS))
    pinned = _read_json_list(PINNED_DOCS_KEY)
    pinned_set = set(pinned)
    ordered = [p for p in pinned if p in recents or p]
    raw_limit = preference_store().get_item("sw-recent-count")
    limit = int(raw_limit) if raw_limit in {"8", "16", "32"} else 16
    remaining = [path for path in recents if path not in pinned_set]
    ordered.extend(remaining[:max(0, limit - len(ordered))])
    return tuple(ordered)


def read_pinned_documents() -> tuple[str, ...]:
    """Return pinned document paths in pin order."""
    return tuple(_read_json_list(PINNED_DOCS_KEY))


def toggle_pin_document(path: str | Path) -> bool:
    """Pin or unpin ``path`` in the Start Screen recent list. Returns new pinned state."""
    target = str(path)
    pinned = _read_json_list(PINNED_DOCS_KEY)
    if target in pinned:
        pinned = [p for p in pinned if p != target]
        _write_json_list(PINNED_DOCS_KEY, pinned)
        return False
    pinned.insert(0, target)
    _write_json_list(PINNED_DOCS_KEY, pinned[:_MAX_RECENT_DOCS])
    return True


def remove_recent_document(path: str | Path) -> None:
    """Remove ``path`` from both recent and pinned lists."""
    target = str(path)
    recents = [p for p in read_recent(RECENT_DOCS_KEY, _MAX_RECENT_DOCS) if p != target]
    _write_json_list(RECENT_DOCS_KEY, recents)
    pinned = [p for p in _read_json_list(PINNED_DOCS_KEY) if p != target]
    _write_json_list(PINNED_DOCS_KEY, pinned)


def clear_recent_documents() -> None:
    """Clear all unpinned recent document entries."""
    pinned = _read_json_list(PINNED_DOCS_KEY)
    _write_json_list(RECENT_DOCS_KEY, pinned)


def build_starter_document(template_id: str) -> Document:
    """Build a SolidWriting ``Document`` for the given built-in template id."""
    b = DocumentBuilder.create()
    page_pref = preference_store().get_item(DEFAULT_PAGE_SIZE_KEY) or DEFAULT_PAGE_SIZE
    page_name = page_size_setup_name(page_pref)
    if page_name is not None:
        b.page_setup(PageSetup(page_size=cast(PageSizeName, page_name)))
    if template_id == "letter":
        b.paragraph("Sender Name", style={"bold": True, "font_size_px": 16.0})
        b.paragraph("123 Business Road, City, Country")
        b.paragraph("Date: ")
        b.paragraph("")
        b.paragraph("Recipient Name\nOrganization")
        b.paragraph("Dear Recipient,", style={"bold": True})
        b.paragraph(
            "Thank you for your note. Please find the summary and next steps "
            "outlined below for your review."
        )
        b.paragraph("")
        b.paragraph("Sincerely,")
        b.paragraph("Your Name", style={"bold": True})
    elif template_id == "report":
        b.paragraph("Report Title", style={"bold": True, "font_size_px": 24.0})
        b.paragraph("Quarterly overview and findings", style={"italic": True})
        b.paragraph("Executive Summary", style={"bold": True, "font_size_px": 18.0})
        b.paragraph("Summarize key metrics, highlights, and strategic recommendations here.")
        b.paragraph("Details", style={"bold": True, "font_size_px": 18.0})
        b.paragraph("Add analysis, supporting data, and operational commentary.")
        b.table(
            [
                ["Metric", "Value", "Notes"],
                ["Throughput", "100%", "On target"],
                ["Quality", "99.4%", "Verified"],
            ]
        )
    elif template_id == "notes":
        b.paragraph("Meeting Notes", style={"bold": True, "font_size_px": 22.0})
        b.paragraph("Date:    Location:    Attendees: ")
        b.paragraph("Agenda", style={"bold": True, "font_size_px": 16.0})
        b.bullet_list(["Review milestones", "Confirm blockers & owners", "Timeline sign-off"])
        b.paragraph("Action Items", style={"bold": True, "font_size_px": 16.0})
        b.bullet_list(["Owner - Deliverable and target date", "Follow-up meeting confirmation"])
    elif template_id == "essay":
        b.paragraph(
            "Title of Academic Paper",
            style={"bold": True, "font_size_px": 22.0},
        ).align("center")
        b.paragraph(
            "Author Name, Institution",
            style={"italic": True},
        ).align("center")
        b.paragraph("Abstract", style={"bold": True, "font_size_px": 15.0})
        b.paragraph(
            "Provide a concise summary of the research question, methodology, "
            "findings, and conclusion."
        )
        b.paragraph("1. Introduction", style={"bold": True, "font_size_px": 16.0})
        b.paragraph(
            "Introduce the historical context, thesis statement, and structure of the essay."
        )
        b.paragraph("2. Analysis", style={"bold": True, "font_size_px": 16.0})
        b.paragraph("Present primary evidence, analysis methods, and comparative discussion.")
        b.paragraph("References", style={"bold": True, "font_size_px": 16.0})
        b.paragraph("Author, A. (Year). Title of referenced work. Academic Press.")
    elif template_id == "resume":
        b.paragraph("Full Name", style={"bold": True, "font_size_px": 24.0})
        b.paragraph("City, Country  |  email@example.com  |  +1 555 0100")
        b.paragraph("Summary", style={"bold": True, "font_size_px": 15.0})
        b.paragraph("Concise overview of technical experience, domain strengths, and focus areas.")
        b.paragraph("Experience", style={"bold": True, "font_size_px": 15.0})
        b.paragraph("Senior Role Title, Company (2023 - Present)", style={"bold": True})
        b.bullet_list(
            [
                "Led architecture and delivery with measurable reliability gains.",
                "Coordinated cross-functional engineering and quality workflows.",
            ]
        )
        b.paragraph("Education", style={"bold": True, "font_size_px": 15.0})
        b.paragraph("B.Sc. in Computer Science, University (Year)")
        b.paragraph("Skills", style={"bold": True, "font_size_px": 15.0})
        b.paragraph("Python, Architecture, Writing, Project Delivery, Analysis")
    elif template_id in {"invoice", "project_plan", "product_spec", "checklist", "whitepaper"}:
        _build_structured_table_template(b, template_id)
    elif template_id in {"cover_letter", "memo", "press_release", "contract"}:
        _build_correspondence_template(b, template_id)
    elif template_id in {
        "syllabus",
        "handbook",
        "minutes",
        "sop",
        "changelog",
        "agenda",
        "itinerary",
        "recipe_card",
    }:
        _build_list_schedule_template(b, template_id)
    elif template_id != "blank":
        _build_editorial_template(b, template_id)
    return b.build()


def _template_title(
    b: DocumentBuilder, text: str, size: float = 22.0, *, center: bool = False
) -> None:
    paragraph = b.paragraph(text, style={"bold": True, "font_size_px": size})
    if center:
        paragraph.align("center")


def _template_subtitle(b: DocumentBuilder, text: str, *, center: bool = False) -> None:
    paragraph = b.paragraph(text, style={"italic": True})
    if center:
        paragraph.align("center")


def _template_heading(b: DocumentBuilder, text: str, size: float = 15.0) -> None:
    b.paragraph(text, style={"bold": True, "font_size_px": size})


def _build_structured_table_template(b: DocumentBuilder, template_id: str) -> None:
    if template_id == "invoice":
        _template_title(b, "INVOICE #2026-001")
        _template_subtitle(
            b, "Bill To: Client Organization  |  Issued: 01.01.2026  |  Due: 30 Days"
        )
        _template_heading(b, "Overview")
        b.paragraph(
            "Thanks for your business. The itemized charges below reflect the agreed scope, "
            "rates, and delivery timeline for this engagement."
        )
        _template_heading(b, "Line Items")
        b.table(
            [
                ["Item", "Description", "Qty", "Rate", "Total"],
                ["Consulting Services", "Architecture workshop & review", "10", "$150", "$1,500"],
                ["Documentation Package", "Style guide and handover notes", "1", "$400", "$400"],
                ["Support Retainer", "Priority response for 30 days", "1", "$250", "$250"],
                ["", "", "", "Total Due", "$2,150"],
            ]
        )
        _template_heading(b, "Payment Terms")
        b.bullet_list(
            [
                "Payment is due within 30 days of the invoice date.",
                "Reference the invoice number on every transfer.",
                "Questions about this invoice: billing@example.com",
            ]
        )
        _template_heading(b, "Notes", 14.0)
        b.paragraph("Record the payment method, purchase order number, and any adjustments here.")
    elif template_id == "project_plan":
        _template_title(b, "Project Charter & Plan")
        _template_subtitle(b, "Owner: Project Lead  |  Sponsor: Operations  |  Status: Active")
        _template_heading(b, "Overview")
        b.paragraph(
            "Summarize the objective, the business case, and the boundaries of this delivery. "
            "Keep scope, timeline, and owners aligned in one shared reference."
        )
        _template_heading(b, "Phases & Deliverables")
        b.table(
            [
                ["Phase", "Deliverable", "Owner", "Target"],
                ["Phase 1", "Architecture Specification", "Engineering", "Week 2"],
                ["Phase 2", "Core Implementation", "Product Team", "Week 6"],
                ["Phase 3", "Verification & Rollout", "QA Lead", "Week 8"],
                ["Phase 4", "Handover & Retrospective", "Project Lead", "Week 10"],
            ]
        )
        _template_heading(b, "Risks & Dependencies")
        b.bullet_list(
            [
                "Dependency: review availability during design sign-off.",
                "Risk: scope requests arriving after Week 3 shift the rollout window.",
                "Mitigation: weekly checkpoint with the sponsor to confirm priorities.",
            ]
        )
        _template_heading(b, "Success Criteria", 14.0)
        b.bullet_list(
            [
                "All deliverables accepted by the named reviewers.",
                "Performance and quality targets verified with recorded evidence.",
                "Handover documentation complete and linked from this plan.",
            ]
        )
    elif template_id == "product_spec":
        _template_title(b, "Product Requirements Specification")
        _template_subtitle(b, "Author: Product Team  |  Version: 1.0  |  Status: Draft for Review")
        _template_heading(b, "Overview")
        b.paragraph(
            "Describe the problem being solved, the intended users, and the principles that "
            "guide the solution. This section sets the context for every requirement below."
        )
        _template_heading(b, "Functional Requirements")
        b.table(
            [
                ["Requirement", "Priority", "Acceptance Criteria"],
                ["Fast Local Opening", "P0", "Open standard files under 250 ms"],
                ["Cross-Platform Parity", "P1", "Consistent desktop and mobile layout"],
                ["Offline Editing", "P1", "Full editing available without network access"],
                ["Accessible Controls", "P1", "Keyboard paths and screen-reader labels"],
            ]
        )
        _template_heading(b, "Out of Scope")
        b.bullet_list(
            [
                "Real-time collaborative editing in this release.",
                "Advanced plugin ecosystem and third-party integrations.",
            ]
        )
        _template_heading(b, "Open Questions", 14.0)
        b.bullet_list(
            [
                "Confirm telemetry policy with the privacy reviewer.",
                "Validate migration path for existing user documents.",
            ]
        )
    elif template_id == "checklist":
        _template_title(b, "Release Readiness Checklist")
        _template_subtitle(b, "Verify every gate before production rollout.")
        _template_heading(b, "Overview")
        b.paragraph(
            "Use this checklist to confirm quality, packaging, and documentation readiness. "
            "Mark each gate only after the evidence is attached."
        )
        _template_heading(b, "Release Gates")
        b.table(
            [
                ["Check", "Category", "Owner", "Status"],
                ["Automated Test Suite", "Quality", "Engineering", "Pending"],
                ["Packaging & Signing", "Release", "Release Team", "Pending"],
                ["Documentation Review", "Docs", "Technical Writer", "Pending"],
                ["Security & Secret Scan", "Security", "Security Lead", "Pending"],
            ]
        )
        _template_heading(b, "Sign-off")
        b.bullet_list(
            [
                "QA lead confirms regression pass on supported platforms.",
                "Release manager verifies artifacts, notes, and version numbers.",
                "Project owner approves the go/no-go decision.",
            ]
        )
        _template_heading(b, "Notes", 14.0)
        b.paragraph("Add sign-off notes, known limitations, and follow-up issues below.")
    elif template_id == "whitepaper":
        _template_title(b, "Technical Whitepaper Title")
        _template_subtitle(b, "Architecture, performance benchmarks, and design guarantees.")
        _template_heading(b, "Abstract")
        b.paragraph(
            "Introduce the engineering problem, the proposed design, and the measured outcome. "
            "State clearly what was evaluated and under which conditions."
        )
        _template_heading(b, "Design Overview")
        b.table(
            [
                ["Component", "Design Choice", "Measured Impact"],
                ["Pagination Engine", "Deterministic pure Python", "Consistent cross-OS output"],
                ["Canvas Surface", "Tiled hardware viewport", "Smooth 60 FPS zoom & scroll"],
                ["Incremental Layout", "Dirty-range invalidation", "Sub-16 ms keystroke updates"],
            ]
        )
        _template_heading(b, "Architecture Notes")
        b.bullet_list(
            [
                "Model, layout, and rendering layers remain independently testable.",
                "Keyboard-first interaction paths stay responsive at every zoom level.",
                "Exporters reuse the same geometry as the on-screen canvas.",
            ]
        )
        _template_heading(b, "Conclusion", 14.0)
        b.paragraph(
            "Summarize the key finding and the next experiments or improvements planned."
        )


def _build_correspondence_template(b: DocumentBuilder, template_id: str) -> None:
    if template_id == "memo":
        _template_title(b, "INTERNAL MEMORANDUM", 20.0)
        b.paragraph(
            "TO: Leadership Team\nFROM: Operations\nDATE: Current Date\nSUBJECT: Key Proposal"
        )
        _template_heading(b, "Summary")
        b.paragraph(
            "State the core decision required and the recommended timeline in two or three "
            "sentences so readers understand the ask immediately."
        )
        _template_heading(b, "Context & Drivers")
        b.bullet_list(
            [
                "Current situation and why it matters now.",
                "Key data points supporting the proposal.",
                "Constraints or dependencies that shape the options.",
            ]
        )
        _template_heading(b, "Recommendation")
        b.paragraph(
            "Present the preferred option, expected impact, and the resources required to "
            "deliver it."
        )
        _template_heading(b, "Next Steps")
        b.bullet_list(
            [
                "Owner confirms scope and budget by the target date.",
                "Working group shares a detailed plan at the next review.",
                "Decision recorded in the quarterly action log.",
            ]
        )
    elif template_id == "press_release":
        b.paragraph("FOR IMMEDIATE RELEASE", style={"bold": True, "font_size_px": 12.0})
        _template_title(b, "Major Announcement Headline Here")
        _template_subtitle(b, "CITY - Date - Summarize the announcement in the opening paragraph.")
        b.paragraph(
            "Expand on the news in the second paragraph: who benefits, what changes, and why "
            "it matters to customers and partners."
        )
        b.paragraph(
            '"Quote highlighting customer value and mission." - Name, Title',
            style={"italic": True},
        )
        _template_heading(b, "Key Highlights")
        b.bullet_list(
            [
                "What is launching and when it becomes available.",
                "The customer problem it solves and the measurable benefit.",
                "Availability details and how to learn more.",
            ]
        )
        _template_heading(b, "About the Organization", 14.0)
        b.paragraph("Brief boilerplate description, history, and mission of the organization.")
        _template_heading(b, "Media Contact", 14.0)
        b.paragraph("Name, Title  |  press@example.com  |  +1 555 0100")
    elif template_id == "contract":
        _template_title(b, "SERVICE AGREEMENT", 20.0, center=True)
        b.paragraph(
            "This Agreement is entered into between Provider and Client. "
            "Both parties agree to the terms described in the sections below."
        )
        _template_heading(b, "1. Scope of Services")
        b.paragraph(
            "Define deliverables, acceptance milestones, and support terms. Attach statements "
            "of work or schedules where additional detail is required."
        )
        _template_heading(b, "2. Compensation & Term")
        b.paragraph(
            "Specify billing schedule, notice window, and renewal clauses. Include invoicing "
            "details and any expense reimbursement policy."
        )
        _template_heading(b, "3. Confidentiality")
        b.paragraph(
            "Both parties protect confidential information received during the engagement "
            "and return or destroy it at the end of the term."
        )
        _template_heading(b, "4. Termination")
        b.paragraph(
            "Either party may terminate with the notice period stated here. Work completed "
            "up to the termination date remains billable."
        )
        _template_heading(b, "Authorized Signatures", 14.0)
        b.paragraph("Provider: ___________________     Client: ___________________")
        b.paragraph("Date: _______________     Date: _______________")
    else:
        _template_title(b, "Applicant Name", 20.0)
        _template_subtitle(b, "123 Business Road, City  |  email@example.com  |  +1 555 0100")
        b.paragraph("Hiring Manager  |  Organization")
        b.paragraph("Re: Application for Target Role", style={"bold": True})
        b.paragraph("Dear Hiring Manager,", style={"bold": True})
        b.paragraph(
            "Introduce the role you are applying for and why your background matches the "
            "team's goals. Mention one relevant result up front."
        )
        b.paragraph(
            "Describe core experience, achievements, and motivation cleanly. Keep the letter "
            "to one page and connect each example to the role."
        )
        b.bullet_list(
            [
                "Key measurable accomplishment relevant to the role.",
                "Relevant technical expertise and collaboration style.",
                "Motivation for joining the organization and the team.",
            ]
        )
        b.paragraph(
            "Thank the reader for their time and confirm availability for an interview."
        )
        b.paragraph("Sincerely,\nApplicant Name")


def _build_list_schedule_template(b: DocumentBuilder, template_id: str) -> None:
    if template_id == "syllabus":
        _template_title(b, "Course Syllabus: CS 101")
        _template_subtitle(b, "Instructor, office hours, and grading weights.")
        _template_heading(b, "Course Overview")
        b.paragraph(
            "Describe the course goals, required materials, and expectations for preparation "
            "and collaboration."
        )
        _template_heading(b, "Learning Outcomes")
        b.bullet_list(
            [
                "Explain core concepts and apply them to practical problems.",
                "Build, test, and document a small end-to-end project.",
                "Communicate design decisions clearly in writing.",
            ]
        )
        _template_heading(b, "Weekly Schedule")
        b.table(
            [
                ["Week", "Topic", "Reading", "Deliverable"],
                ["Week 1", "Foundations", "Chapters 1-2", "Lab setup"],
                ["Week 2", "Abstractions", "Chapters 3-4", "Exercise 1"],
                ["Week 3", "Midterm Review", "Review notes", "Project proposal"],
                ["Week 4", "Applied Project", "Case studies", "Milestone demo"],
            ]
        )
        _template_heading(b, "Assessment")
        b.table(
            [
                ["Component", "Weight", "Due"],
                ["Attendance & Labs", "30%", "Weekly"],
                ["Projects", "40%", "Week 8"],
                ["Final Exam", "30%", "Finals Week"],
            ]
        )
        _template_heading(b, "Notes", 14.0)
        b.paragraph("Add office hours, late policy, and accessibility accommodation details.")
    elif template_id == "handbook":
        _template_title(b, "Engineering Team Handbook")
        _template_subtitle(b, "Standards for communication, code reviews, and reliability.")
        _template_heading(b, "Core Principles")
        b.bullet_list(
            [
                "Write clear specifications first.",
                "Verify every change with automated tests.",
                "Keep changes small, reviewable, and well documented.",
            ]
        )
        _template_heading(b, "Working Agreements")
        b.table(
            [
                ["Area", "Expectation"],
                ["Code Review", "Respond within one business day; leave actionable feedback"],
                ["Documentation", "Update docs in the same change as the behavior change"],
                ["Incidents", "Follow the response playbook and write a short postmortem"],
                ["Knowledge Sharing", "Record decisions and demos for the wider team"],
            ]
        )
        _template_heading(b, "Review & Release Flow")
        b.bullet_list(
            [
                "Open a pull request with context, screenshots, and test evidence.",
                "Address review comments and confirm all checks are green.",
                "Release with notes written for users, not only for contributors.",
            ]
        )
        _template_heading(b, "Onboarding Checklist", 14.0)
        b.bullet_list(
            [
                "Set up the development environment and run the test suite.",
                "Read the architecture overview and request a tour.",
                "Pair with a mentor on a small first contribution.",
            ]
        )
    elif template_id == "minutes":
        _template_title(b, "Board Meeting Minutes")
        _template_subtitle(b, "Date  |  Chair  |  Quorum Verified")
        b.paragraph(
            "Attendees: Board Chair, Secretary, Operations Lead, Finance Lead  |  "
            "Apologies: none"
        )
        _template_heading(b, "Motions & Resolutions")
        b.bullet_list(
            [
                "Approved prior meeting minutes.",
                "Adopted quarterly budget plan and reviewed variance report.",
                "Approved updated risk register and mitigation owners.",
            ]
        )
        _template_heading(b, "Action Items")
        b.table(
            [
                ["Owner", "Action", "Due"],
                ["Secretary", "Circulate signed packet to all members", "Next week"],
                ["Finance Lead", "Share revised cash-flow projection", "Week 2"],
                ["Operations Lead", "Confirm vendor renewal dates", "Week 3"],
            ]
        )
        _template_heading(b, "Next Meeting", 14.0)
        b.paragraph("Next meeting date, location, and proposed agenda topics go here.")
    elif template_id == "sop":
        _template_title(b, "Standard Operating Procedure")
        _template_subtitle(b, "Document ID: SOP-001  |  Owner: Operations  |  Version: 1.0")
        _template_heading(b, "Purpose & Scope")
        b.paragraph(
            "Explain why this procedure exists, when it applies, and which roles are "
            "responsible for executing each step."
        )
        _template_heading(b, "Prerequisites")
        b.bullet_list(
            [
                "Required tooling verified and access confirmed.",
                "Backup snapshot completed and stored in the approved location.",
                "Change window approved by the duty manager.",
            ]
        )
        _template_heading(b, "Execution Steps")
        b.numbered_list(
            [
                "Verify prerequisites and record the start time.",
                "Execute the workflow stage in the documented order.",
                "Run the validation checks and log completion metrics.",
                "Notify the responsible owner and attach the evidence.",
            ]
        )
        _template_heading(b, "Verification & Rollback", 14.0)
        b.paragraph(
            "List the checks proving success and the steps to restore the previous state if "
            "any check fails."
        )
    elif template_id == "changelog":
        _template_title(b, "Version 2026.12 Release Notes")
        _template_subtitle(b, "Summary of user-facing improvements and fixes.")
        _template_heading(b, "Highlights")
        b.bullet_list(
            [
                "Added: 30 starter templates with richer structure.",
                "Improved: Faster smooth ruler updates and cleaner menus.",
                "Fixed: Header and footer alignment across page sizes.",
            ]
        )
        _template_heading(b, "Changes by Area")
        b.table(
            [
                ["Area", "Change"],
                ["Templates", "New document layouts and polished previews"],
                ["Editor", "Responsive keyboard navigation and selection"],
                ["Export", "Consistent page geometry for PDF and DOCX"],
                ["Packaging", "Verified reproducible builds for desktop and mobile"],
            ]
        )
        _template_heading(b, "Fixes & Verification", 14.0)
        b.bullet_list(
            [
                "All automated checks pass on supported platforms.",
                "Reviewed by the documentation and quality leads.",
                "Known limitations documented in the release notes.",
            ]
        )
    elif template_id == "agenda":
        _template_title(b, "Workshop Agenda")
        _template_subtitle(b, "Half-day collaborative working session")
        _template_heading(b, "Session Schedule")
        b.table(
            [
                ["Time", "Segment", "Lead"],
                ["09:00", "Kickoff & goals", "Facilitator"],
                ["09:30", "Deep Dive Session", "Product Lead"],
                ["11:00", "Break", "-"],
                ["11:15", "Decisions & Wrap-up", "Facilitator"],
            ]
        )
        _template_heading(b, "Preparation")
        b.bullet_list(
            [
                "Bring the quarterly roadmap and current priorities.",
                "Pre-read shared notes and open questions.",
                "Confirm your decision owner before the session starts.",
            ]
        )
        _template_heading(b, "Expected Outcomes", 14.0)
        b.bullet_list(
            [
                "Agreed priorities for the next quarter.",
                "Named owners and dates for follow-up actions.",
                "Open risks captured in the shared tracker.",
            ]
        )
    elif template_id == "itinerary":
        _template_title(b, "Travel & Conference Itinerary")
        _template_subtitle(b, "Dates, transit details, and local schedule.")
        _template_heading(b, "Trip Summary")
        b.table(
            [
                ["Date", "Detail", "Reference"],
                ["Day 1", "Arrival & hotel check-in", "Reservation confirmed"],
                ["Day 2", "Conference sessions & meeting", "Badge pickup 08:30"],
                ["Day 3", "Return travel", "Flight 18:40"],
            ]
        )
        _template_heading(b, "Day 1 Schedule")
        b.bullet_list(
            [
                "08:30 - Arrival & Check-in",
                "11:00 - Briefing",
                "18:30 - Team Dinner",
            ]
        )
        _template_heading(b, "Confirmations & Contacts", 14.0)
        b.bullet_list(
            [
                "Hotel Confirmation: reservation confirmed for three nights.",
                "Local Transit Card ready at the front desk.",
                "Emergency contact and travel insurance details stored offline.",
            ]
        )
    else:
        _template_title(b, "Artisan Sourdough Loaf")
        _template_subtitle(b, "Prep: 25 mins  |  Bake: 40 mins  |  Yield: 1 Loaf")
        _template_heading(b, "Ingredients")
        b.table(
            [
                ["Quantity", "Ingredient"],
                ["450 g", "Bread flour"],
                ["330 g", "Warm water"],
                ["90 g", "Active sourdough starter"],
                ["9 g", "Fine sea salt"],
            ]
        )
        _template_heading(b, "Method")
        b.numbered_list(
            [
                "Mix flour, water, salt, and starter until no dry flour remains.",
                "Fold during bulk rise every 30 minutes for two hours.",
                "Shape and cold-proof overnight, then bake covered at 245 C.",
            ]
        )
        _template_heading(b, "Baking & Serving", 14.0)
        b.bullet_list(
            [
                "Bake covered for 20 minutes, then uncovered until deep golden.",
                "Cool on a wire rack for one hour before slicing.",
                "Store cut side down at room temperature for up to two days.",
            ]
        )


def _build_editorial_template(b: DocumentBuilder, template_id: str) -> None:
    if template_id == "certificate":
        b.paragraph(
            "CERTIFICATE OF ACHIEVEMENT", style={"bold": True, "font_size_px": 24.0}
        ).align("center")
        b.paragraph("This certificate is proudly presented to", style={"italic": True}).align(
            "center"
        )
        b.paragraph("Recipient Name", style={"bold": True, "font_size_px": 22.0}).align("center")
        b.paragraph("In recognition of outstanding dedication and excellence.").align("center")
        b.paragraph("Date  |  Authorized Signature").align("center")
        return
    if template_id == "proposal":
        _template_title(b, "Project Proposal")
        _template_subtitle(b, "Goals, phased timeline, budget, and expected impact.")
        _template_heading(b, "Executive Summary")
        b.paragraph(
            "Describe the opportunity, the proposed approach, and the outcome the client can "
            "expect. Keep this section short enough to stand alone."
        )
        _template_heading(b, "Scope & Deliverables")
        b.bullet_list(
            [
                "Discovery workshop and requirements summary.",
                "Phased implementation with review checkpoints.",
                "Documentation, handover, and post-launch support.",
            ]
        )
        _template_heading(b, "Timeline & Budget")
        b.table(
            [
                ["Phase", "Duration", "Investment"],
                ["Discovery", "2 weeks", "$3,000"],
                ["Implementation", "6 weeks", "$9,000"],
                ["Handover & Support", "2 weeks", "$2,000"],
            ]
        )
        _template_heading(b, "Next Steps", 14.0)
        b.bullet_list(
            [
                "Review this proposal and confirm the preferred start date.",
                "Schedule a kickoff session with the project stakeholders.",
                "Sign the statement of work to reserve the delivery window.",
            ]
        )
    elif template_id == "newsletter":
        _template_title(b, "Monthly Community Newsletter")
        _template_subtitle(b, "Highlights, upcoming events, and contributor spotlights.")
        _template_heading(b, "In This Issue")
        b.bullet_list(
            [
                "Feature story: what shipped this month.",
                "Community spotlight: contributors and user stories.",
                "Upcoming events and ways to get involved.",
            ]
        )
        _template_heading(b, "Feature Story")
        b.paragraph(
            "Lead with the most important update. Explain what changed, why it matters, and "
            "how readers can try it today."
        )
        _template_heading(b, "Community Spotlight")
        b.paragraph(
            "Thank the contributors who made this release possible and share a short quote "
            "or lesson learned from their work."
        )
        _template_heading(b, "Upcoming Dates")
        b.table(
            [
                ["Date", "Event", "Location"],
                ["Week 1", "Community Q&A", "Online"],
                ["Week 3", "Workshop: Getting Started", "Online"],
                ["Month End", "Release retrospective", "Team room"],
            ]
        )
    elif template_id == "research_paper":
        _template_title(b, "Empirical Study Title")
        _template_subtitle(b, "Abstract, methodology, evaluation results, and references.")
        _template_heading(b, "Abstract")
        b.paragraph(
            "Summarize the research question, the method, the main findings, and the "
            "conclusion in a single paragraph."
        )
        _template_heading(b, "1. Introduction")
        b.paragraph(
            "Introduce the problem, the gap in prior work, and the contribution of this study."
        )
        _template_heading(b, "2. Methodology")
        b.bullet_list(
            [
                "Participants or dataset: describe the sample and selection criteria.",
                "Procedure: detail the tasks, conditions, and controls.",
                "Measures: list the metrics and how they were calculated.",
            ]
        )
        _template_heading(b, "3. Results")
        b.table(
            [
                ["Condition", "Metric", "Result"],
                ["Baseline", "Accuracy", "82%"],
                ["Proposed", "Accuracy", "94%"],
                ["Proposed", "Time on task", "38 s"],
            ]
        )
        _template_heading(b, "4. Discussion")
        b.paragraph(
            "Interpret the results, compare them with prior work, and note the limitations "
            "that should guide future studies."
        )
        _template_heading(b, "References")
        b.paragraph("Author, A. (Year). Title of referenced work. Academic Press.")
    elif template_id == "biography":
        _template_title(b, "Executive & Speaker Biography")
        _template_subtitle(b, "Background, keynote topics, publications, and media contact.")
        _template_heading(b, "Background")
        b.paragraph(
            "Introduce the person's professional journey, current role, and the themes that "
            "define their work. Keep the tone factual and concise."
        )
        _template_heading(b, "Keynote Topics")
        b.bullet_list(
            [
                "Building reliable software for diverse devices and platforms.",
                "Leading small teams with clear documentation and priorities.",
                "Designing products that respect user time and privacy.",
            ]
        )
        _template_heading(b, "Selected Publications & Talks")
        b.bullet_list(
            [
                "Title of paper or article, Publication (Year).",
                "Title of talk, Conference or event (Year).",
            ]
        )
        _template_heading(b, "Media Contact", 14.0)
        b.paragraph("Name, Title  |  press@example.com  |  +1 555 0100")
    elif template_id == "briefing":
        _template_title(b, "Executive Policy Briefing")
        _template_subtitle(b, "Key recommendation, evidence summary, and trade-offs.")
        _template_heading(b, "Recommendation")
        b.paragraph(
            "State the recommended course of action in two sentences, followed by the "
            "decision window and the responsible owner."
        )
        _template_heading(b, "Evidence Summary")
        b.table(
            [
                ["Indicator", "Finding", "Confidence"],
                ["Adoption", "Rising quarter over quarter", "High"],
                ["Cost", "Within approved budget envelope", "Medium"],
                ["Risk", "Manageable with existing controls", "Medium"],
            ]
        )
        _template_heading(b, "Trade-offs")
        b.bullet_list(
            [
                "Short-term investment needed for long-term efficiency gains.",
                "Implementation requires coordinated effort across teams.",
                "Monitoring plan should be reviewed at the next milestone.",
            ]
        )
        _template_heading(b, "Next Steps", 14.0)
        b.bullet_list(
            [
                "Circulate the briefing to stakeholders for comment.",
                "Confirm the decision in the upcoming review meeting.",
                "Publish the implementation plan once approved.",
            ]
        )
    elif template_id == "portfolio":
        _template_title(b, "Client Case Study")
        _template_subtitle(b, "Challenge background, technical execution, and measurable results.")
        _template_heading(b, "The Challenge")
        b.paragraph(
            "Describe the client's starting situation, the constraints they faced, and the "
            "outcome they needed to achieve."
        )
        _template_heading(b, "Our Approach")
        b.bullet_list(
            [
                "Audited the existing workflow and identified bottlenecks.",
                "Designed and delivered a phased solution with review checkpoints.",
                "Measured results and documented handover for the client team.",
            ]
        )
        _template_heading(b, "Results")
        b.table(
            [
                ["Metric", "Before", "After"],
                ["Processing time", "4 days", "8 hours"],
                ["Manual steps", "12", "3"],
                ["Customer satisfaction", "78%", "96%"],
            ]
        )
        _template_heading(b, "Client Testimonial", 14.0)
        b.paragraph(
            '"The team delivered exactly what was scoped and made the transition effortless."'
        )
    else:
        title = template_id.replace("_", " ").title()
        _template_title(b, title)
        _template_subtitle(b, "Structured document layout.")
        _template_heading(b, "Key Section")
        b.paragraph(
            "Replace this text with your narrative, structured points, or data tables."
        )
        _template_heading(b, "Highlights")
        b.bullet_list(["Primary takeaway or goal", "Supporting metric or milestone"])


_TEMPLATE_THUMB_CACHE: dict[tuple[str, str], QImage] = {}
_PERSONAL_THUMB_CACHE: dict[tuple[str, int, str], QImage] = {}
_PENDING_THUMB_QUEUE: deque[tuple[str, StarterTemplate, _TemplateCard]] = deque()
_PENDING_THUMB_KEYS: set[int] = set()
_THUMB_TIMER_ACTIVE = False
_THUMB_CACHE_VERSION = "v2"


def _template_thumb_cache_dir() -> Path:
    """Return the writable persistent directory for template preview PNGs."""
    local = os.environ.get("LOCALAPPDATA")
    if local:
        base = Path(local) / "SolidWriting"
    else:
        xdg = os.environ.get("XDG_CACHE_HOME")
        base = Path(xdg) / "solidwriting" if xdg else Path.home() / ".cache" / "solidwriting"
    target = base / "template_thumbs"
    try:
        target.mkdir(parents=True, exist_ok=True)
        return target
    except OSError:
        fallback = Path(tempfile.gettempdir()) / "solidwriting_template_thumbs"
        try:
            fallback.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        return fallback


def _disk_thumb_path(template: StarterTemplate, page_pref: str) -> Path | None:
    """Compute a deterministic cache PNG path for a built-in or personal template."""
    if template.path is not None:
        try:
            mtime = template.path.stat().st_mtime_ns
        except OSError:
            return None
        digest = hashlib.sha256(
            f"{_THUMB_CACHE_VERSION}|personal|{template.path}|{mtime}|{page_pref}".encode()
        ).hexdigest()[:20]
        return _template_thumb_cache_dir() / f"p_{digest}.png"
    digest = hashlib.sha256(
        f"{_THUMB_CACHE_VERSION}|builtin|{template.id}|{page_pref}".encode()
    ).hexdigest()[:16]
    return _template_thumb_cache_dir() / f"b_{template.id}_{digest}.png"


def _load_disk_thumb(path: Path | None) -> QImage | None:
    if path is None or not path.is_file():
        return None
    img = QImage(str(path))
    if img.isNull():
        return None
    return img


def _save_disk_thumb(path: Path | None, image: QImage) -> None:
    if path is None or image.isNull():
        return
    try:
        tmp = path.with_suffix(".tmp.png")
        if image.save(str(tmp)):
            tmp.replace(path)
    except OSError:
        pass


def _paint_document_thumbnail(doc: Document) -> QImage:
    """Paint page 0 of ``doc`` into the shared template-card thumbnail size."""
    layout_doc = create_layout_engine().layout(doc)
    page = layout_doc.pages[0]
    target_w, target_h = 185, 240
    scale = min(
        target_w / max(page.width_px, 1.0),
        target_h / max(page.height_px, 1.0),
        1.0,
    )
    full_img = QImage(
        max(1, round(page.width_px * scale)),
        max(1, round(page.height_px * scale)),
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    full_img.fill(Qt.GlobalColor.white)
    surface = QPainterPaintSurface(full_img)
    try:
        paint_page(surface, page, PaintInputs(scale=scale))
    finally:
        surface.end()
    return full_img.scaled(
        target_w,
        target_h,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


def _peek_template_thumbnail(template: StarterTemplate) -> QImage | None:
    """Return a cached thumbnail from RAM or disk without rendering synchronously."""
    page_pref = preference_store().get_item(DEFAULT_PAGE_SIZE_KEY) or "letter"
    if template.path is not None:
        try:
            mtime = template.path.stat().st_mtime_ns
        except OSError:
            return _blank_template_thumbnail()
        key_p = (str(template.path), mtime, page_pref)
        cached = _PERSONAL_THUMB_CACHE.get(key_p)
        if cached is not None:
            return cached
        disk = _load_disk_thumb(_disk_thumb_path(template, page_pref))
        if disk is not None:
            _PERSONAL_THUMB_CACHE[key_p] = disk
            return disk
        return None
    key_b = (template.id, page_pref)
    cached = _TEMPLATE_THUMB_CACHE.get(key_b)
    if cached is not None:
        return cached
    disk = _load_disk_thumb(_disk_thumb_path(template, page_pref))
    if disk is not None:
        _TEMPLATE_THUMB_CACHE[key_b] = disk
        return disk
    return None


def clear_pending_template_thumbnails() -> None:
    """Drop queued thumbnail renders when the Start screen is hidden."""
    global _THUMB_TIMER_ACTIVE
    _PENDING_THUMB_QUEUE.clear()
    _PENDING_THUMB_KEYS.clear()
    _THUMB_TIMER_ACTIVE = False


def _drain_thumbnail_queue() -> None:
    """Render one queued uncached thumbnail per event-loop turn for smooth paint."""
    global _THUMB_TIMER_ACTIVE
    from shiboken6 import isValid as _is_valid

    while _PENDING_THUMB_QUEUE:
        _page_pref, tpl, card = _PENDING_THUMB_QUEUE.popleft()
        _PENDING_THUMB_KEYS.discard(id(card))
        if not _is_valid(card) or not card.isVisible():
            continue
        thumb = _template_thumbnail(tpl)
        if _is_valid(card) and card.isVisible():
            card._cached_thumb = thumb
            card.update()
        break
    if _PENDING_THUMB_QUEUE:
        QTimer.singleShot(0, _drain_thumbnail_queue)
    else:
        _THUMB_TIMER_ACTIVE = False


def _enqueue_template_thumbnail(template: StarterTemplate, card: _TemplateCard) -> None:
    """Schedule a lazy render for ``card`` once without blocking initial paint."""
    global _THUMB_TIMER_ACTIVE
    cid = id(card)
    if cid in _PENDING_THUMB_KEYS:
        return
    page_pref = preference_store().get_item(DEFAULT_PAGE_SIZE_KEY) or "letter"
    _PENDING_THUMB_KEYS.add(cid)
    _PENDING_THUMB_QUEUE.append((page_pref, template, card))
    if not _THUMB_TIMER_ACTIVE:
        _THUMB_TIMER_ACTIVE = True
        QTimer.singleShot(0, _drain_thumbnail_queue)


def _render_template_thumbnail(template_id: str) -> QImage:
    """Render page 0 of ``build_starter_document(template_id)`` with RAM + disk cache."""
    page_pref = preference_store().get_item(DEFAULT_PAGE_SIZE_KEY) or "letter"
    key = (template_id, page_pref)
    cached = _TEMPLATE_THUMB_CACHE.get(key)
    if cached is not None:
        return cached
    disk_path = _disk_thumb_path(StarterTemplate(template_id, "", ""), page_pref)
    disk = _load_disk_thumb(disk_path)
    if disk is not None:
        _TEMPLATE_THUMB_CACHE[key] = disk
        return disk
    from solidwriting.ui.main_window import _load_bundled_faces

    _load_bundled_faces()
    doc = build_starter_document(template_id)
    thumb = _paint_document_thumbnail(doc)
    _TEMPLATE_THUMB_CACHE[key] = thumb
    _save_disk_thumb(disk_path, thumb)
    return thumb


def _blank_template_thumbnail() -> QImage:
    thumb = QImage(185, 240, QImage.Format.Format_ARGB32_Premultiplied)
    thumb.fill(QColor("#ffffff"))
    return thumb


def _render_personal_template_thumbnail(path: Path) -> QImage:
    """Render page 0 of a personal template file with mtime-aware RAM + disk cache."""
    page_pref = preference_store().get_item(DEFAULT_PAGE_SIZE_KEY) or "letter"
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return _blank_template_thumbnail()
    key = (str(path), mtime, page_pref)
    cached = _PERSONAL_THUMB_CACHE.get(key)
    if cached is not None:
        return cached
    disk_path = _disk_thumb_path(
        StarterTemplate("personal", "", "", source="personal", path=path), page_pref
    )
    disk = _load_disk_thumb(disk_path)
    if disk is not None:
        _PERSONAL_THUMB_CACHE[key] = disk
        return disk
    from solidwriting.formats.document_input import load_document_bytes
    from solidwriting.ui.main_window import _load_bundled_faces

    _load_bundled_faces()
    try:
        result = load_document_bytes(path.read_bytes(), path.name)
    except Exception:  # noqa: BLE001 - unreadable template shows a blank page preview
        return _blank_template_thumbnail()
    if result.media:
        try:
            from solidwriting.ui.image_registry import register_image

            for medium in result.media:
                register_image(medium.src, medium.bytes)
        except Exception:  # noqa: BLE001 - media previews are best effort
            pass
    try:
        thumb = _paint_document_thumbnail(result.doc)
    except Exception:  # noqa: BLE001 - layout failures keep the card usable
        return _blank_template_thumbnail()
    _PERSONAL_THUMB_CACHE[key] = thumb
    _save_disk_thumb(disk_path, thumb)
    return thumb


def _template_thumbnail(template: StarterTemplate) -> QImage:
    """Return the preview image for a built-in or personal template."""
    if template.path is not None:
        return _render_personal_template_thumbnail(template.path)
    return _render_template_thumbnail(template.id)


def _app_icon_pixmap(size: int) -> QPixmap:
    from solidwriting.resources import icon_path

    icon_file = icon_path()
    if icon_file.exists():
        icon = QIcon(str(icon_file))
        pm = icon.pixmap(QSize(size, size))
        if not pm.isNull():
            return pm
    return QPixmap()


def _template_display_title(template: StarterTemplate) -> str:
    return tl(template.title) if template.source == "builtin" else template.title


def _template_display_description(template: StarterTemplate) -> str:
    return tl(template.description) if template.source == "builtin" else template.description


class _TemplateCard(QAbstractButton):
    """Visual starter-template card rendering the actual starter document's page 0."""

    def __init__(
        self, template: StarterTemplate, theme: ThemeName, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._tpl = template
        self._theme = theme
        self._hovered = False
        self._cached_thumb: QImage | None = None
        title = _template_display_title(template)
        desc = _template_display_description(template)
        self.setText(title)
        tip = f"{title}: {desc}"
        if template.path is not None:
            tip = f"{tip} ({template.path})"
        self.setToolTip(tip)
        self.setAccessibleName(f"{title}. {desc}")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(164, 168)

    def set_grid_mode(self, *, horizontal: bool = False) -> None:
        """Let the card fill its catalog column; wide rows use a compact layout."""
        self.setMinimumWidth(0)
        self.setMaximumWidth(16777215)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(100 if horizontal else 168)

    def enterEvent(self, event: QEnterEvent) -> None:  # noqa: N802 - Qt API
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt API
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        del event
        t = tokens_for(self._theme)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        r = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        bg = QColor(t.surface_hover if self._hovered else t.surface_card)
        border = QColor(t.border_strong if (self._hovered or self.hasFocus()) else t.border_subtle)
        p.setBrush(bg)
        p.setPen(QPen(border, 1.0))
        p.drawRoundedRect(r, RADIUS_SM, RADIUS_SM)

        thumb = self._cached_thumb
        if thumb is None:
            thumb = _peek_template_thumbnail(self._tpl)
            if thumb is not None:
                self._cached_thumb = thumb
            else:
                _enqueue_template_thumbnail(self._tpl, self)
                thumb = _blank_template_thumbnail()
        title_color = QColor(t.ink_primary)
        sub_color = QColor(t.ink_muted)
        title_font = QFont(self.font())
        title_font.setPixelSize(12)
        title_font.setWeight(QFont.Weight.DemiBold)
        sub_font = QFont(self.font())
        sub_font.setPixelSize(10)
        display_title = _template_display_title(self._tpl)
        display_desc = _template_display_description(self._tpl)
        if self.width() >= 260:
            page_w, page_h = 54.0, 74.0
            px = r.left() + 12.0
            py = r.top() + max(8.0, (r.height() - page_h) / 2.0)
            page_rect = QRectF(px, py, page_w, page_h)
            p.drawImage(page_rect, thumb)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(t.border_strong), 1.0))
            p.drawRect(page_rect)
            text_x = px + page_w + 14.0
            text_w = max(40.0, r.right() - text_x - 12.0)
            p.setFont(title_font)
            p.setPen(title_color)
            title = self.fontMetrics().elidedText(
                display_title, Qt.TextElideMode.ElideRight, int(text_w)
            )
            p.drawText(
                QRectF(text_x, r.top() + 14.0, text_w, 20.0),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                title,
            )
            p.setFont(sub_font)
            p.setPen(sub_color)
            p.drawText(
                QRectF(text_x, r.top() + 36.0, text_w, 46.0),
                Qt.AlignmentFlag.AlignLeft
                | Qt.AlignmentFlag.AlignTop
                | Qt.TextFlag.TextWordWrap,
                display_desc,
            )
            p.end()
            return

        page_w, page_h = 74.0, 96.0
        px = r.center().x() - page_w / 2.0
        py = r.top() + 10.0
        page_rect = QRectF(px, py, page_w, page_h)
        p.drawImage(page_rect, thumb)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(t.border_strong), 1.0))
        p.drawRect(page_rect)

        p.setFont(title_font)
        p.setPen(title_color)
        p.drawText(
            QRectF(r.left() + 6, py + page_h + 7, r.width() - 12, 18),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
            display_title,
        )
        p.setFont(sub_font)
        p.setPen(sub_color)
        p.drawText(
            QRectF(r.left() + 8, py + page_h + 25, r.width() - 16, 26),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
            display_desc,
        )
        p.end()


class _TemplateSlider(QScrollArea):
    """Horizontal kinetic template strip with optional all-templates CTA."""

    def __init__(self, theme: ThemeName, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._compact = False
        self._row_cards: list[_TemplateCard] = []
        self.setObjectName("sw-start-tpl-slider")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFixedHeight(190)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._inner = QWidget(self)
        self._row = QHBoxLayout(self._inner)
        self._row.setContentsMargins(0, 2, 4, 2)
        self._row.setSpacing(10)
        self.setWidget(self._inner)
        self._scroller = _KineticScrollController(self, horizontal=True, vertical=False)
        self._empty_label: QLabel | None = None

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(460, max(1, self.height()))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(80, max(1, self.height()))

    def set_compact(self, compact: bool) -> None:
        """Hide the scrollbar and tighten the strip height for touch layouts."""
        self._compact = compact
        self.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            if compact
            else Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        height = 178 if compact else 190
        if self.height() != height:
            self.setFixedHeight(height)
        self.updateGeometry()

    @property
    def cards(self) -> tuple[_TemplateCard, ...]:
        """Cards currently mounted in the strip."""
        return tuple(self._row_cards)

    def set_templates(
        self,
        templates: Sequence[StarterTemplate],
        *,
        show_more_cta: bool,
        on_template: Callable[[StarterTemplate], None],
        on_more: Callable[[], None] | None = None,
        empty_text: str = "No templates match.",
    ) -> None:
        """Replace the strip contents while keeping kinetic wiring attached."""
        self._row_cards.clear()
        self._empty_label = None
        while self._row.count():
            item = self._row.takeAt(0)
            if item is None:
                break
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        t = tokens_for(self._theme)
        if not templates:
            empty = QLabel(empty_text, self._inner)
            empty.setObjectName("sw-start-template-empty")
            empty.setWordWrap(True)
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setFixedSize(164, 168)
            empty.setPalette(
                palette_with(self._theme, {QPalette.ColorRole.WindowText: t.ink_muted})
            )
            self._row.addWidget(empty)
            self._empty_label = empty
        for tpl in templates:
            card = _TemplateCard(tpl, self._theme, self._inner)
            card.setObjectName(f"sw-start-tpl-{tpl.id}")
            card.clicked.connect(lambda _c=False, item=tpl: on_template(item))
            self._row.addWidget(card)
            self._row_cards.append(card)
        if show_more_cta and on_more is not None:
            more_card = QPushButton(tl("All"), self._inner)
            more_card.setObjectName("sw-start-more-templates")
            more_card.setFixedSize(140, 168)
            more_card.setToolTip(
                tl("Browse all {count} templates").format(count=len(STARTER_TEMPLATES))
            )
            more_card.setAccessibleName(
                tl("Browse all {count} templates").format(count=len(STARTER_TEMPLATES))
            )
            more_card.setCursor(Qt.CursorShape.PointingHandCursor)
            more_card.setStyleSheet(
                f"QPushButton {{ background: {t.surface_subtle}; color: {t.ink_primary}; "
                f"border: 1px dashed {t.border_strong}; border-radius: {RADIUS_MD}px; "
                f"font-weight: 600; }}"
                f"QPushButton:hover {{ background: {t.surface_hover}; }}"
            )
            more_card.clicked.connect(lambda _c=False: on_more())
            self._row.addWidget(more_card)
        self._row.addStretch(1)
        self._inner.updateGeometry()
        self.horizontalScrollBar().setValue(0)
        self._scroller.watch_tree()
        self.updateGeometry()

    def finish_scroll_animation(self) -> None:
        """Jump the active kinetic/wheel animation to its end value."""
        self._scroller.finish_animation()


class _TemplateGridScroll(QScrollArea):
    """Horizontal single-section template catalog arranged in 2 or 3 rows.

    The grid is column-major so every card stays within the row cap while
    horizontal scroll, wheel and touch gestures reach the full catalog.
    """

    def __init__(
        self,
        theme: ThemeName,
        parent: QWidget | None = None,
        *,
        object_name: str = "sw-new-template-scroll",
        host_name: str = "sw-new-template-host",
    ) -> None:
        super().__init__(parent)
        self._theme = theme
        self._compact = False
        self._rows = 3
        self._card_width = 260
        self._all_cards: list[tuple[_TemplateCard, StarterTemplate]] = []
        self._visible_cards: list[_TemplateCard] = []
        self.catalog_key: tuple[tuple[str, str, str], ...] = ()
        self.setObjectName(object_name)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFixedHeight(342)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._inner = QWidget(self)
        self._inner.setObjectName(host_name)
        self._inner.setMinimumWidth(0)
        self._grid = QGridLayout(self._inner)
        self._grid.setContentsMargins(0, 2, 4, 2)
        self._grid.setHorizontalSpacing(10)
        self._grid.setVerticalSpacing(10)
        self.setWidget(self._inner)
        self._scroller = _KineticScrollController(self, horizontal=True, vertical=False)

    @property
    def cards(self) -> tuple[_TemplateCard, ...]:
        return tuple(card for card, _tpl in self._all_cards)

    @property
    def visible_cards(self) -> tuple[_TemplateCard, ...]:
        return tuple(self._visible_cards)

    @property
    def cards_with_templates(self) -> tuple[tuple[_TemplateCard, StarterTemplate], ...]:
        return tuple(self._all_cards)

    @property
    def visible_count(self) -> int:
        return len(self._visible_cards)

    def _clear(self) -> None:
        while self._grid.count():
            item = self._grid.takeAt(0)
            if item is not None:
                widget = item.widget()
                if widget is not None:
                    widget.setParent(None)
                    widget.deleteLater()
        self._all_cards.clear()
        self._visible_cards.clear()
        self.catalog_key = ()

    def set_templates(
        self,
        templates: Sequence[StarterTemplate],
        *,
        on_template: Callable[[StarterTemplate], None],
    ) -> None:
        """Build card widgets for one template section."""
        self._clear()
        for tpl in templates:
            card = _TemplateCard(tpl, self._theme, self._inner)
            card.setObjectName(f"sw-new-tpl-{tpl.id}")
            card.setProperty("template_source", tpl.source)
            card.clicked.connect(lambda _c=False, item=tpl: on_template(item))
            self._all_cards.append((card, tpl))
        self.catalog_key = tuple(
            (
                tpl.id,
                tpl.source,
                str(tpl.path) if tpl.path is not None else "",
            )
            for tpl in templates
        )
        self._visible_cards = [card for card, _tpl in self._all_cards]
        self._scroller.watch_tree()
        self.updateGeometry()

    def set_catalog(
        self,
        builtin: Sequence[StarterTemplate],
        personal: Sequence[StarterTemplate],
        *,
        on_template: Callable[[StarterTemplate], None],
    ) -> None:
        """Compatibility wrapper that populates this grid with combined templates."""
        self.set_templates((*builtin, *personal), on_template=on_template)

    def apply_filter(
        self,
        query: str,
        *,
        status_text: str = "",
        status_is_error: bool = False,
    ) -> int:
        """Show only cards matching ``query`` without recreating card widgets."""
        del status_text, status_is_error
        needle = query.strip().casefold()
        self._visible_cards.clear()
        for card, tpl in self._all_cards:
            haystack = (
                f"{tpl.title} {tpl.description} {tpl.id} "
                f"{tpl.path.name if tpl.path is not None else ''}"
            ).casefold()
            match = not needle or needle in haystack
            card.setVisible(match)
            if match:
                self._visible_cards.append(card)
        self._scroller.watch_tree()
        self.updateGeometry()
        return len(self._visible_cards)

    def reflow(self, *, rows: int, card_width: int, compact: bool) -> None:
        """Arrange visible cards column-major within ``rows`` and size the strip."""
        rows = max(2, min(3, int(rows)))
        card_width = max(210, int(card_width))
        self._rows = rows
        self._card_width = card_width
        changed_compact = self._compact != compact
        self._compact = compact
        if changed_compact:
            self.setHorizontalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff
                if compact
                else Qt.ScrollBarPolicy.ScrollBarAsNeeded
            )
        while self._grid.count():
            item = self._grid.takeAt(0)
            if item is not None:
                del item
        gap = 10
        count = len(self._visible_cards)
        cols = (count + rows - 1) // rows if count > 0 else 0
        self._grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        for col in range(cols + 2):
            self._grid.setColumnStretch(col, 0)
        for index, card in enumerate(self._visible_cards):
            card.set_grid_mode(horizontal=True)
            card.setFixedWidth(card_width)
            self._grid.addWidget(
                card,
                index % rows,
                index // rows,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
            )
        if cols > 0:
            self._grid.setColumnStretch(cols, 1)
        inner_width = cols * (card_width + gap) - gap if cols > 0 else 0
        inner_height = rows * 100 + (rows - 1) * gap + 4
        self._inner.setMinimumWidth(max(0, inner_width))
        self._inner.setFixedHeight(inner_height)
        bar_extra = 0 if compact else 16
        self.setFixedHeight(inner_height + bar_extra)
        self._grid.activate()
        self._inner.updateGeometry()
        self.updateGeometry()
        self._scroller.watch_tree()
        bar = self.horizontalScrollBar()
        bar.setValue(min(bar.value(), bar.maximum()))

    def finish_scroll_animation(self) -> None:
        """Jump the active kinetic/wheel animation to its end value."""
        self._scroller.finish_animation()


class _RecentList(QListWidget):
    """Recent-file list whose preferred height follows its minimum height.

    ``QListWidget.sizeHint`` is a fixed 192px; inside the scrollable Backstage
    page that inflated the page height and created a dead scroll gap on phone
    layouts. The layout stretch still lets the list fill extra viewport space.
    """

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        hint = super().sizeHint()
        height = self.minimumHeight() if self.minimumHeight() > 0 else hint.height()
        return QSize(hint.width(), height)


class _PageStack(QStackedWidget):
    """Stacked page host whose size hint tracks only the visible page.

    A QStackedWidget reports the largest page size hint even while a tall
    hidden page (the 30-template catalog on a phone) is not showing. Inside a
    widget-resizable QScrollArea that inflates every page to the tallest hidden
    page, leaving a huge dead scroll region on Home.
    """

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        current = self.currentWidget()
        if current is None:
            return super().sizeHint()
        hint = current.sizeHint()
        return QSize(hint.width(), hint.height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt API
        current = self.currentWidget()
        if current is None:
            return super().minimumSizeHint()
        hint = current.minimumSizeHint()
        return QSize(0, hint.height())

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt API
        current = self.currentWidget()
        if current is None:
            return False
        return current.hasHeightForWidth()

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt API
        current = self.currentWidget()
        if current is None:
            return super().heightForWidth(width)
        if current.hasHeightForWidth():
            return current.heightForWidth(width)
        return current.sizeHint().height()


@dataclass(frozen=True, slots=True, kw_only=True)
class StartScreenOptions:
    on_new_template: Callable[[str], object]
    on_open_file: Callable[[], object]
    on_open_recent: Callable[[str], object]
    recent_paths: tuple[str, ...] | None = None
    verify_recent_exists: bool = False
    on_open_template_file: Callable[[Path], bool] | None = None
    on_close: Callable[[], None] | None = None
    theme: ThemeName = "light"


@dataclass(frozen=True, slots=True)
class StartScreenHandle:
    dialog: QWidget
    close: Callable[[], None]


def show_start_screen(opts: StartScreenOptions) -> StartScreenHandle:
    """Open the SolidWriting Start Screen dialog."""
    theme = opts.theme
    shell = create_dialog_shell(
        DialogShellOptions(
            prefix="sw-start",
            title="Start - SolidWriting",
            width=720,
            on_close=opts.on_close,
            theme=theme,
        )
    )
    shell.body_layout.setContentsMargins(20, 16, 20, 12)
    shell.body_layout.setSpacing(12)
    t_modal = tokens_for(theme)

    # Top header: brand + primary Open button
    top_row = QHBoxLayout()
    top_row.setContentsMargins(0, 0, 0, 0)
    title_col = QVBoxLayout()
    title_col.setContentsMargins(0, 0, 0, 0)
    title_col.setSpacing(2)
    brand = QLabel("SolidWriting")
    brand_font = brand.font()
    brand_font.setPixelSize(20)
    brand_font.setWeight(QFont.Weight.Bold)
    brand.setFont(brand_font)
    subtitle = QLabel("Start from a template or open a file.")
    sub_font = subtitle.font()
    sub_font.setPixelSize(12)
    subtitle.setFont(sub_font)
    subtitle.setWordWrap(True)
    subtitle.setMinimumWidth(0)
    subtitle.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    subtitle.setPalette(
        palette_with(theme, {QPalette.ColorRole.WindowText: t_modal.ink_muted})
    )
    title_col.addWidget(brand)
    title_col.addWidget(subtitle)
    top_row.addLayout(title_col, 1)

    open_btn = QPushButton(tl("Open"))
    open_btn.setObjectName("sw-start-open")
    open_btn.setToolTip(tl("Open a document from this device"))
    open_btn.setAccessibleName(tl("Open document"))
    open_btn.setMinimumSize(112, 34)
    open_pix = _svg_pixmap(ICONS["open"], 14, ink=t_modal.ink_primary)
    if open_pix is not None:
        open_btn.setIcon(open_pix)
        open_btn.setIconSize(QSize(14, 14))
    _style_action_button(open_btn, theme)
    open_btn.setMinimumSize(112, 34)

    def _trigger_open() -> None:
        shell.close()
        opts.on_open_file()

    open_btn.clicked.connect(lambda _c=False: _trigger_open())
    top_row.addWidget(open_btn, 0, Qt.AlignmentFlag.AlignVCenter)
    shell.body_layout.addLayout(top_row)

    # Starter templates: searchable horizontal kinetic slider offering all 30.
    tpl_head = QHBoxLayout()
    tpl_head.setContentsMargins(0, 0, 0, 0)
    tpl_head.setSpacing(6)
    tpl_heading = QLabel("New document")
    th_font = tpl_heading.font()
    th_font.setPixelSize(13)
    th_font.setWeight(QFont.Weight.DemiBold)
    tpl_heading.setFont(th_font)
    tpl_head.addWidget(tpl_heading, 1)
    shell.body_layout.addLayout(tpl_head)

    tpl_filter = QLineEdit()
    tpl_filter.setObjectName("sw-start-tpl-filter")
    tpl_filter.setPlaceholderText("Search templates...")
    tpl_filter.setClearButtonEnabled(True)
    tpl_filter.setMinimumHeight(30)
    tpl_filter.setMinimumWidth(0)
    _style_filter_input(tpl_filter, theme, t_modal)
    shell.body_layout.addWidget(tpl_filter)

    personal_templates: tuple[StarterTemplate, ...] = ()
    personal_folder = resolve_templates_folder()
    personal_ok = personal_folder is not None and personal_folder.is_dir()
    if personal_folder is not None and personal_ok:
        personal_templates, _folder_error = scan_personal_templates(personal_folder)
    all_templates: tuple[StarterTemplate, ...] = (*STARTER_TEMPLATES, *personal_templates)

    def _trigger_template(tpl: StarterTemplate) -> None:
        if tpl.path is not None:
            opener = opts.on_open_template_file
            if opener is None or not tpl.path.is_file():
                return
            if opener(tpl.path):
                shell.close()
            return
        shell.close()
        opts.on_new_template(tpl.id)

    tpl_slider = _TemplateSlider(theme, shell.body)

    def _populate_templates(query: str = "") -> None:
        needle = query.strip().casefold()
        if needle:
            all_matches = tuple(
                tpl
                for tpl in all_templates
                if needle in f"{tpl.title} {tpl.description} {tpl.id}".casefold()
            )
            empty_text = f'No templates match "{query.strip()}".'
        else:
            all_matches = all_templates
            empty_text = ""
        tpl_slider.set_templates(
            all_matches,
            show_more_cta=False,
            on_template=_trigger_template,
            empty_text=empty_text,
        )

    tpl_filter.textChanged.connect(_populate_templates)
    shell.body_layout.addWidget(tpl_slider)
    _populate_templates("")

    # Recent documents header + filter + management controls
    rec_head = QHBoxLayout()
    rec_head.setContentsMargins(0, 4, 0, 0)
    rec_head.setSpacing(6)
    rec_heading = QLabel("Recent documents")
    rec_heading.setFont(th_font)
    rec_head.addWidget(rec_heading)
    filter_input = QLineEdit()
    filter_input.setObjectName("sw-start-filter")
    filter_input.setPlaceholderText("Search recent files...")
    filter_input.setMinimumWidth(90)
    filter_input.setMaximumWidth(260)
    filter_input.setMinimumHeight(28)
    filter_input.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    _style_filter_input(filter_input, theme, t_modal)
    rec_head.addWidget(filter_input, 1)
    shell.body_layout.addLayout(rec_head)

    rec_actions = QHBoxLayout()
    rec_actions.setContentsMargins(0, 0, 0, 0)
    rec_actions.setSpacing(6)
    pin_btn = QPushButton(tl("Pin"))
    pin_btn.setObjectName("sw-start-pin")
    pin_btn.setToolTip(tl("Pin or unpin the selected recent file"))
    pin_btn.setAccessibleName(tl("Pin or unpin selected recent file"))
    remove_btn = QPushButton(tl("Remove"))
    remove_btn.setObjectName("sw-start-remove")
    remove_btn.setToolTip(
        tl("Remove the selected file from recent documents. The file is not deleted.")
    )
    remove_btn.setAccessibleName(tl("Remove selected recent document"))
    clear_btn = QPushButton(tl("Clear"))
    clear_btn.setObjectName("sw-start-clear")
    clear_btn.setToolTip(tl("Clear unpinned recent documents. Files are not deleted."))
    clear_btn.setAccessibleName(tl("Clear unpinned recent documents"))
    for btn in (pin_btn, remove_btn, clear_btn):
        _style_action_button(btn, theme)
        btn.setMinimumHeight(30)
        btn.setMinimumWidth(0)
        rec_actions.addWidget(btn)
    rec_actions.addStretch(1)
    shell.body_layout.addLayout(rec_actions)

    recent_list = _RecentList()
    recent_list.setObjectName("sw-start-recent")
    recent_list.setMinimumHeight(140)
    recent_list.setMinimumWidth(0)
    recent_list.setFrameShape(QFrame.Shape.NoFrame)
    recent_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    recent_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    recent_list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
    _style_list_widget(recent_list, theme, object_name="sw-start-recent")
    recent_list.setItemDelegate(_RowDelegate(recent_list))
    shell.body_layout.addWidget(recent_list, 1)
    recent_scroller = _KineticScrollController(recent_list, horizontal=False, vertical=True)

    notice = QLabel("")
    notice.setObjectName("sw-start-notice")
    notice.setWordWrap(True)
    notice.setPalette(
        palette_with(theme, {QPalette.ColorRole.WindowText: t_modal.danger_ink})
    )
    notice.hide()
    shell.body_layout.addWidget(notice)

    # Keep mutable local state when explicit recent_paths are passed (e.g. tests).
    custom_recents: list[str] | None = (
        list(opts.recent_paths) if opts.recent_paths is not None else None
    )
    open_selected: QPushButton | None = None

    def _current_paths() -> list[str]:
        if custom_recents is not None:
            pinned = set(read_pinned_documents())
            return sorted(custom_recents, key=lambda p: (0 if p in pinned else 1))
        return list(read_recent_documents())

    def _selected_path() -> str | None:
        item = recent_list.currentItem()
        if item is None:
            return None
        raw = item.data(Qt.ItemDataRole.UserRole)
        return raw if isinstance(raw, str) and raw else None

    def _sync_actions() -> None:
        raw = _selected_path()
        has_selection = raw is not None
        pin_btn.setEnabled(has_selection)
        remove_btn.setEnabled(has_selection)
        if has_selection:
            pinned = set(read_pinned_documents())
            pin_btn.setText(tl("Unpin") if raw in pinned else tl("Pin"))
        else:
            pin_btn.setText(tl("Pin"))
        if open_selected is not None:
            open_selected.setEnabled(has_selection)

    def _populate_recents(query: str = "") -> None:
        recent_list.clear()
        all_paths = _current_paths()
        pinned = set(read_pinned_documents())
        q = query.strip().lower()
        matches = [
            p
            for p in all_paths
            if not q or q in p.lower() or q in _recent_name(p).lower()
        ]
        if not matches:
            empty_msg = (
                tl("No recent documents yet.") if not all_paths else tl("No matching files.")
            )
            empty = QListWidgetItem(empty_msg)
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            recent_list.addItem(empty)
            _sync_actions()
            return
        for raw_path in matches:
            prefix = "[Pinned] " if raw_path in pinned else ""
            item = QListWidgetItem(_recent_label(raw_path, prefix))
            item.setData(Qt.ItemDataRole.UserRole, raw_path)
            item.setToolTip(raw_path)
            recent_list.addItem(item)
            row = _build_recent_row(
                raw_path,
                theme,
                pinned=raw_path in pinned,
                strong_name=raw_path in pinned,
            )
            item.setSizeHint(QSize(0, 52))
            recent_list.setItemWidget(item, row)
        _sync_actions()
        recent_scroller.watch_tree()

    def _open_item(item: QListWidgetItem | None) -> None:
        if item is None:
            return
        raw = item.data(Qt.ItemDataRole.UserRole)
        if not (isinstance(raw, str) and raw):
            return
        if (
            opts.verify_recent_exists
            and not raw.startswith("content://")
            and not Path(raw).exists()
        ):
            notice.setText(f"File not found on disk: {_recent_name(raw)}")
            notice.show()
            return
        shell.close()
        opts.on_open_recent(raw)

    def _on_recent_clicked(item: QListWidgetItem | None) -> None:
        if item is not None and 0 < shell.dialog.width() < 560:
            _open_item(item)

    def _on_pin() -> None:
        raw = _selected_path()
        if raw is None:
            return
        toggle_pin_document(raw)
        _populate_recents(filter_input.text())

    def _on_remove() -> None:
        raw = _selected_path()
        if raw is None:
            return
        if custom_recents is not None:
            custom_recents[:] = [p for p in custom_recents if p != raw]
        remove_recent_document(raw)
        notice.hide()
        _populate_recents(filter_input.text())

    def _on_clear() -> None:
        if custom_recents is not None:
            pinned = set(read_pinned_documents())
            custom_recents[:] = [p for p in custom_recents if p in pinned]
        clear_recent_documents()
        notice.hide()
        _populate_recents(filter_input.text())

    def _open_selected_clicked() -> None:
        item = recent_list.currentItem()
        if item is not None:
            _open_item(item)

    pin_btn.clicked.connect(lambda _c=False: _on_pin())
    remove_btn.clicked.connect(lambda _c=False: _on_remove())
    clear_btn.clicked.connect(lambda _c=False: _on_clear())
    filter_input.textChanged.connect(_populate_recents)
    recent_list.currentItemChanged.connect(lambda *_: _sync_actions())
    recent_list.itemClicked.connect(_on_recent_clicked)
    recent_list.itemActivated.connect(_open_item)

    # Footer
    open_selected = QPushButton(tl("Open"))
    open_selected.setObjectName("sw-start-open-selected")
    open_selected.setToolTip(tl("Open the selected recent document"))
    open_selected.setAccessibleName(tl("Open selected recent document"))
    open_selected.setMinimumSize(124, 32)
    _style_action_button(open_selected, theme, primary=True)
    open_selected.clicked.connect(lambda _c=False: _open_selected_clicked())

    close_btn = QPushButton("Close")
    close_btn.setObjectName("sw-start-close")
    close_btn.setMinimumSize(84, 32)
    _style_action_button(close_btn, theme)
    close_btn.clicked.connect(shell.close)
    shell.foot_layout.addWidget(open_selected)
    shell.foot_layout.addStretch(1)
    shell.foot_layout.addWidget(close_btn)

    _populate_recents()
    _sync_actions()

    pin_text_ink_deep(shell.dialog, theme=theme)
    shell.show()
    narrow = shell.dialog.width() < 560
    tpl_slider.set_compact(narrow)
    if narrow:
        recent_list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    body_scroll = shell.dialog.findChild(QScrollArea, "sw-start-scroll")
    if body_scroll is not None:
        body_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        if not body_scroll.property("_swMobileTouchScroll"):
            _KineticScrollController(body_scroll, horizontal=False, vertical=True)
    return StartScreenHandle(dialog=shell.dialog, close=shell.close)

@dataclass(frozen=True, slots=True, kw_only=True)
class BackstageOptions:
    """Callbacks powering the in-window full-page Backstage experience."""

    on_back: Callable[[], None]
    on_new_template: Callable[[str], object]
    on_open_file: Callable[[], object]
    on_open_recent: Callable[[str], object]
    on_open_template_file: Callable[[Path], bool] | None = None
    on_export_docx: Callable[[], object] | None = None
    on_export_docm: Callable[[], object] | None = None
    on_export_odt: Callable[[], object] | None = None
    on_export_ott: Callable[[], object] | None = None
    on_export_fodt: Callable[[], object] | None = None
    on_export_rtf: Callable[[], object] | None = None
    on_export_md: Callable[[], object] | None = None
    on_export_html: Callable[[], object] | None = None
    on_export_txt: Callable[[], object] | None = None
    on_export_pdf: Callable[[], object] | None = None
    #: Escape hatch: one callback receiving a format key ("docx", "rtf", "md", ...).
    on_export_format: Callable[[str], object] | None = None
    on_open_settings: Callable[[], object] | None = None
    build_options_page: Callable[[], QWidget | None] | None = None
    build_print_page: Callable[[], QWidget] | None = None
    build_recover_page: Callable[[], QWidget] | None = None
    get_doc_info: Callable[[], dict[str, str]] | None = None
    get_autosave: Callable[[], bool] | None = None
    set_autosave: Callable[[bool], object] | None = None
    #: Optional document-open query; ``None`` keeps legacy document actions active.
    has_document: Callable[[], bool] | None = None
    on_save: Callable[[], object] | None = None
    on_save_as: Callable[[], object] | None = None
    on_close_document: Callable[[], object] | None = None
    on_export_diagnostics: Callable[[], object] | None = None
    theme: ThemeName = "light"
    platform_profile: PlatformProfile | None = None


class BackstageView(QWidget):
    """In-window full-page Backstage / Start Screen (Home, New, Open, Info, Export)."""

    def __init__(self, opts: BackstageOptions, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._opts = opts
        self._platform_profile = resolve_platform_profile(opts.platform_profile)
        self._theme: ThemeName = opts.theme
        self.setObjectName("sw-backstage")
        self.setAutoFillBackground(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumWidth(0)

        self._root_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self._root_layout.setContentsMargins(0, 0, 0, 0)
        self._root_layout.setSpacing(0)
        root = self._root_layout

        # Left vertical navigation rail (switches to top strip on narrow/phone viewports)
        self._rail = QFrame(self)
        self._rail.setObjectName("sw-backstage-rail")
        self._rail.setFixedWidth(216)
        self._rail.setAutoFillBackground(True)
        self._rail_layout = QBoxLayout(QBoxLayout.Direction.TopToBottom, self._rail)
        rail_lay = self._rail_layout
        rail_lay.setContentsMargins(SPACE_MD, SPACE_LG, SPACE_MD, SPACE_LG)
        rail_lay.setSpacing(6)
        self._compact_rail = False

        self._brand_row = QWidget(self._rail)
        self._brand_row.setObjectName("sw-backstage-brand")
        brand_lay = QHBoxLayout(self._brand_row)
        brand_lay.setContentsMargins(6, 0, 6, 4)
        brand_lay.setSpacing(8)
        brand_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._brand_lay = brand_lay
        self._brand_icon = QLabel(self._brand_row)
        self._brand_icon.setFixedSize(22, 22)
        pm = _app_icon_pixmap(22)
        if not pm.isNull():
            self._brand_icon.setPixmap(pm)
        brand_lay.addWidget(self._brand_icon)
        self._brand_title = QLabel("SolidWriting", self._brand_row)
        bf = self._brand_title.font()
        bf.setPixelSize(FONT_HEADING)
        bf.setWeight(QFont.Weight.DemiBold)
        self._brand_title.setFont(bf)
        brand_lay.addWidget(self._brand_title)
        rail_lay.addWidget(self._brand_row)

        self._back_btn = QPushButton("", self._rail)
        self._back_btn.setObjectName("sw-backstage-back")
        self._back_btn.setMinimumSize(36, 34)
        self._back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        _align_rail_button(self._back_btn)
        set_control_icon(self._back_btn, ICONS["undo"], 16)
        self._back_btn.clicked.connect(lambda _c=False: self._opts.on_back())
        rail_lay.addWidget(self._back_btn)
        rail_lay.addSpacing(SPACE_SM)

        self._page_builders: dict[str, Callable[[], QWidget]] = {}
        if opts.build_print_page is not None:
            self._page_builders["print"] = opts.build_print_page
        if opts.build_recover_page is not None:
            self._page_builders["recover"] = opts.build_recover_page
        self._live_pages: dict[str, QWidget] = {}
        self._nav_buttons: dict[str, QPushButton] = {}
        self._nav_keys: list[tuple[str, str]] = []
        self._action_keys: list[tuple[str, str]] = []
        entries: list[tuple[str, str, str]] = [
            ("page", "home", "Home"),
            ("page", "new", "New"),
            ("page", "open", "Open"),
            ("page", "info", "Info"),
        ]
        if "recover" in self._page_builders:
            entries.append(("page", "recover", "Recover"))
        entries.extend(
            (
                ("action", "save", "Save"),
                ("action", "save-as", "Save As"),
            )
        )
        if "print" in self._page_builders:
            entries.append(("page", "print", "Print"))
        entries.extend(
            (
                ("page", "export", "Export"),
                ("action", "close", "Close"),
            )
        )
        action_handlers: dict[str, Callable[[], None]] = {
            "save": self._trigger_save,
            "save-as": self._trigger_save_as,
            "close": self._trigger_close_document,
        }
        for kind, key, label in entries:
            btn = QPushButton(tl(label), self._rail)
            btn.setObjectName(f"sw-backstage-nav-{key}")
            btn.setCheckable(kind == "page")
            btn.setMinimumHeight(36)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            _align_rail_button(btn)
            if kind == "page":
                btn.clicked.connect(lambda _c=False, k=key: self.select_page(k))
                self._nav_keys.append((key, label))
            else:
                handler = action_handlers[key]
                btn.clicked.connect(lambda _c=False, fn=handler: fn())
                self._action_keys.append((key, label))
            rail_lay.addWidget(btn)
            self._nav_buttons[key] = btn

        rail_lay.addStretch(1)
        self._autosave_switch: _AutoSaveSwitch | None = None
        self._autosave_wrapper: QWidget | None = None
        if opts.get_autosave is not None and opts.set_autosave is not None:
            wrapper = QWidget(self._rail)
            wrapper.setObjectName("sw-backstage-autosave-align")
            wrapper_lay = QHBoxLayout(wrapper)
            wrapper_lay.setContentsMargins(0, 0, 0, 0)
            wrapper_lay.setSpacing(0)
            wrapper_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
            as_btn = _AutoSaveSwitch(self._theme, wrapper)
            as_btn.setObjectName("sw-qat-autosave")
            as_btn.setMinimumHeight(30)
            as_btn.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            as_btn.setToolTip(tl("Automatically save changes to the current file"))
            as_btn.setAccessibleName("AutoSave")
            as_btn.setChecked(bool(opts.get_autosave()))
            as_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            set_fn = opts.set_autosave
            as_btn.toggled.connect(lambda checked, fn=set_fn: fn(bool(checked)))
            wrapper_lay.addWidget(as_btn)
            self._autosave_switch = as_btn
            self._autosave_wrapper = wrapper
            rail_lay.addWidget(wrapper)
        self._settings_btn = QPushButton(tl("Options"), self._rail)
        self._settings_btn.setObjectName("sw-backstage-settings")
        self._settings_btn.setMinimumHeight(34)
        self._settings_btn.setCheckable(True)
        self._settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._settings_btn.setToolTip(tl("Open Settings"))
        _align_rail_button(self._settings_btn)
        self._settings_btn.clicked.connect(lambda _c=False: self._trigger_settings())
        rail_lay.addWidget(self._settings_btn)
        self._about_btn = QPushButton(tl("About"), self._rail)
        self._about_btn.setObjectName("sw-backstage-nav-about")
        self._about_btn.setMinimumHeight(34)
        self._about_btn.setCheckable(True)
        self._about_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._about_btn.setToolTip(tl("About SolidWriting"))
        self._about_btn.setAccessibleName(tl("About SolidWriting"))
        _align_rail_button(self._about_btn)
        self._about_btn.clicked.connect(lambda _c=False: self.select_page("about"))
        rail_lay.addWidget(self._about_btn)
        self._nav_buttons["about"] = self._about_btn

        self._rail_scroll = QScrollArea(self)
        self._rail_scroll.setWidgetResizable(True)
        self._rail_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._rail_scroll.setWidget(self._rail)
        self._rail_scroll.setFixedWidth(216)
        self._rail_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._rail_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._rail_scroller = _KineticScrollController(
            self._rail_scroll, horizontal=True, vertical=False
        )
        root.addWidget(self._rail_scroll)
        self._rail_div = make_divider(self._theme, horizontal=False, parent=self)
        root.addWidget(self._rail_div)

        # Right scrollable content stack
        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setMinimumWidth(0)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._stack = _PageStack(self._scroll)
        self._stack.setObjectName("sw-backstage-stack")
        self._stack.setMinimumWidth(0)
        self._stack.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._scroll.setWidget(self._stack)
        self._scroll_scroller = _KineticScrollController(
            self._scroll, horizontal=False, vertical=True
        )
        root.addWidget(self._scroll, 1)

        self._pages: dict[str, QWidget] = {}
        self._page_shells: list[QVBoxLayout] = []
        self._options_page: QWidget | None = None
        self._about_page: QWidget | None = None
        self._active_page = "home"
        self._recent_list: QListWidget | None = None
        self._recent_scroller: _KineticScrollController | None = None
        self._open_list: QListWidget | None = None
        self._open_list_scroller: _KineticScrollController | None = None
        self._open_empty: QWidget | None = None
        self._open_empty_title: QLabel | None = None
        self._open_empty_detail: QLabel | None = None
        self._open_notice: QLabel | None = None
        self._open_btn: QPushButton | None = None
        self._open_remove_btn: QPushButton | None = None
        self._open_clear_btn: QPushButton | None = None
        self._open_count_label: QLabel | None = None
        self._refresh_open_list: Callable[[], None] | None = None
        self._filter_input: QLineEdit | None = None
        self._open_filter: QLineEdit | None = None
        self._notice_label: QLabel | None = None
        self._open_sel_btn: QPushButton | None = None
        self._pin_btn: QPushButton | None = None
        self._remove_btn: QPushButton | None = None
        self._clear_btn: QPushButton | None = None
        self._mobile_home_back: QPushButton | None = None
        self._compact_page_backs: list[QPushButton] = []
        self._export_save_btn: QPushButton | None = None
        self._export_format_btns: dict[str, QPushButton] = {}
        self._export_desc_labels: dict[str, QLabel] = {}
        self._export_grid: QGridLayout | None = None
        self._export_grid_host: QWidget | None = None
        self._export_cards: list[QWidget] = []
        self._info_labels: dict[str, QLabel] = {}
        self._info_stat_rows: list[QWidget] = []
        self._info_stats_grid: QGridLayout | None = None
        self._info_stats_host: QWidget | None = None
        self._info_stat_columns = 0
        self._export_page_widget: QWidget | None = None
        self._export_columns = 0
        self._template_sliders: list[_TemplateSlider] = []
        self._home_tpl_slider: _TemplateSlider | None = None
        self._home_tpl_filter: QLineEdit | None = None
        self._new_tpl_filter: QLineEdit | None = None
        self._new_tpl_count: QLabel | None = None
        self._new_tpl_empty: QLabel | None = None
        self._new_tpl_strip: _TemplateGridScroll | None = None
        self._new_personal_strip: _TemplateGridScroll | None = None
        self._new_personal_count: QLabel | None = None
        self._new_personal_status: QLabel | None = None
        self._new_tpl_cards: list[tuple[_TemplateCard, StarterTemplate]] = []
        self._new_tools_layout: QBoxLayout | None = None
        self._new_browse_btn: QPushButton | None = None
        self._new_refresh_btn: QPushButton | None = None
        self._new_template_folder_label: QLabel | None = None
        self._personal_templates: tuple[StarterTemplate, ...] = ()
        self._personal_templates_folder: Path | None = None
        self._personal_templates_error: str | None = None
        self._template_filter_text = ""
        self._syncing_template_filters = False
        self.template_rows: int = 3
        self.template_columns: int = 3

        self._rebuild_pages()
        self.apply_theme(self._theme)
        self.select_page("home")

    def _trigger_settings(self) -> None:
        if self._opts.build_options_page is not None:
            if self._options_page is None:
                self._options_page = self._opts.build_options_page()
                if self._options_page is not None:
                    self._pages["options"] = self._options_page
                    self._stack.addWidget(self._options_page)
            if self._options_page is not None:
                self.select_page("options")
                return
        self._opts.on_back()
        if self._opts.on_open_settings is not None:
            self._opts.on_open_settings()

    def _document_available(self) -> bool:
        """Return whether the host reports an open document for document actions."""
        query = self._opts.has_document
        if query is None:
            return True
        try:
            return bool(query())
        except Exception:  # noqa: BLE001 - a broken host query disables document actions
            return False

    def _trigger_save(self) -> None:
        callback = self._opts.on_save
        if callback is None or not self._document_available():
            return
        self._opts.on_back()
        callback()

    def _trigger_save_as(self) -> None:
        callback = self._opts.on_save_as
        if callback is None or not self._document_available():
            return
        self._opts.on_back()
        callback()

    def _trigger_close_document(self) -> None:
        callback = self._opts.on_close_document
        if callback is None or not self._document_available():
            return
        self._opts.on_back()
        callback()

    def _sync_document_actions(self) -> None:
        """Enable document-only rail actions only when a document and callback exist."""
        available = self._document_available()
        for key in ("info", "print", "export"):
            button = self._nav_buttons.get(key)
            if button is not None:
                button.setEnabled(available)
        for key, callback in (
            ("save", self._opts.on_save),
            ("save-as", self._opts.on_save_as),
            ("close", self._opts.on_close_document),
        ):
            button = self._nav_buttons.get(key)
            if button is not None:
                button.setEnabled(available and callback is not None)

    def sync_document_state(self) -> None:
        """Refresh document-scoped actions after the host opens or closes a document."""
        self._sync_document_actions()
        if self._mobile_home_back is not None:
            self._mobile_home_back.setVisible(
                self._compact_rail and self._document_available()
            )
        self._style_nav_buttons()

    def _trigger_template(self, tpl: StarterTemplate) -> None:
        if tpl.path is not None:
            opener = self._opts.on_open_template_file
            if opener is None:
                return
            if not tpl.path.is_file():
                self._set_new_template_error(
                    tl("Template file not found: {name}").format(name=tpl.path.name)
                )
                return
            if opener(tpl.path):
                self._opts.on_back()
            else:
                self._set_new_template_error(
                    tl("Could not open template: {name}").format(name=tpl.path.name)
                )
            return
        self._opts.on_new_template(tpl.id)
        self._opts.on_back()

    def _load_personal_templates(self) -> None:
        """Resolve and scan the configured templates folder for personal templates."""
        folder = resolve_templates_folder()
        templates, error = scan_personal_templates(folder)
        self._personal_templates_folder = folder
        self._personal_templates = templates
        self._personal_templates_error = error

    def _set_new_template_error(self, message: str) -> None:
        if self._new_template_folder_label is not None:
            t = tokens_for(self._theme)
            self._new_template_folder_label.setText(message)
            self._new_template_folder_label.setPalette(
                palette_with(self._theme, {QPalette.ColorRole.WindowText: t.danger_ink})
            )

    def _trigger_open_file(self) -> None:
        self._opts.on_open_file()

    def _update_stack_size(self) -> None:
        """Invalidate the current page size so the scroll range follows it."""
        self._stack.updateGeometry()
        inner = self._scroll.widget()
        if inner is not None:
            inner.updateGeometry()
            inner_layout = inner.layout()
            if inner_layout is not None:
                inner_layout.activate()
        viewport = self._scroll.viewport()
        if viewport is not None:
            viewport.update()

    def _rebuild_pages(self) -> None:
        keep_about = (
            self._about_page is not None
            and getattr(self, "_active_page", "home") != "about"
            and bool(getattr(self, "_preserving_rail_scroll", False))
        )
        while self._stack.count():
            w = self._stack.widget(0)
            if w is not None:
                self._stack.removeWidget(w)
                if (
                    w is not self._options_page
                    and w not in self._live_pages.values()
                    and not (keep_about and w is self._about_page)
                ):
                    w.setParent(None)
                    w.deleteLater()
        self._pages.clear()
        self._page_shells.clear()
        if not keep_about:
            self._about_page = None
            self._about_theme_stale = False
        else:
            self._about_theme_stale = True
        self._template_sliders.clear()
        self._home_tpl_slider = None
        self._home_tpl_filter = None
        self._new_tpl_filter = None
        self._new_tpl_count = None
        self._new_tpl_empty = None
        self._new_tpl_strip = None
        self._new_personal_strip = None
        self._new_personal_count = None
        self._new_personal_status = None
        self._new_tpl_cards.clear()
        self._new_tools_layout = None
        self._new_browse_btn = None
        self._new_refresh_btn = None
        self._new_template_folder_label = None
        self._recent_list = None
        self._recent_scroller = None
        self._open_list = None
        self._open_list_scroller = None
        self._open_empty = None
        self._open_empty_title = None
        self._open_empty_detail = None
        self._open_notice = None
        self._open_btn = None
        self._open_remove_btn = None
        self._open_clear_btn = None
        self._open_count_label = None
        self._refresh_open_list = None
        self._filter_input = None
        self._open_filter = None
        self._notice_label = None
        self._open_sel_btn = None
        self._pin_btn = None
        self._remove_btn = None
        self._clear_btn = None
        self._mobile_home_back = None
        self._compact_page_backs.clear()
        self._export_format_btns.clear()
        self._export_desc_labels.clear()
        self._export_grid = None
        self._export_grid_host = None
        self._export_cards.clear()
        self._info_labels.clear()
        self._info_stat_rows.clear()
        self._info_stats_grid = None
        self._info_stats_host = None
        self._info_stat_columns = 0
        self._export_page_widget = None
        self._export_columns = 0
        self._load_personal_templates()

        for key, builder in (
            ("home", self._build_home_page),
            ("new", self._build_new_page),
            ("open", self._build_open_page),
            ("info", self._build_info_page),
            ("export", self._build_export_page),
        ):
            page = builder()
            self._pages[key] = page
            self._stack.addWidget(page)
        if keep_about and self._about_page is not None:
            self._pages["about"] = self._about_page
            self._stack.addWidget(self._about_page)
        else:
            about_page = self._build_about_page()
            self._pages["about"] = about_page
            self._stack.addWidget(about_page)
        if self._options_page is not None:
            self._pages["options"] = self._options_page
            self._stack.addWidget(self._options_page)
        for key, page in self._live_pages.items():
            self._pages[key] = page
            self._stack.addWidget(page)
        self._apply_backstage_columns(force=True)
        saved_rail_scroll = self._rail_scroll.horizontalScrollBar().value()
        self._sync_compact_rail()
        self._scroll_scroller.watch_tree()
        self._rail_scroller.watch_tree()
        self._update_stack_size()
        self._rail_scroller.finish_animation()
        if not getattr(self, "_preserving_rail_scroll", False):
            self._rail_scroll.horizontalScrollBar().setValue(0)
        else:
            rbar = self._rail_scroll.horizontalScrollBar()
            rbar.setValue(max(rbar.minimum(), min(rbar.maximum(), saved_rail_scroll)))

    def _page_shell(
        self, title: str, subtitle: str = "", *, mobile_back: bool = False
    ) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget(self._stack)
        page.setMinimumWidth(0)
        lay = QVBoxLayout(page)
        pad_x = 14 if (0 < self.width() < 560) else 28
        lay.setContentsMargins(pad_x, 18, pad_x, 18)
        lay.setSpacing(SPACE_MD)
        self._page_shells.append(lay)
        t = tokens_for(self._theme)

        h = QLabel(title, page)
        hf = h.font()
        hf.setPixelSize(FONT_TITLE + 4)
        hf.setWeight(QFont.Weight.Bold)
        h.setFont(hf)
        h.setWordWrap(True)
        lay.addWidget(h)

        if subtitle:
            sub = QLabel(subtitle, page)
            sf = sub.font()
            sf.setPixelSize(FONT_CAPTION + 1)
            sub.setFont(sf)
            sub.setWordWrap(True)
            sub.setMinimumWidth(0)
            sub.setSizePolicy(
                QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
            )
            sub.setPalette(palette_with(self._theme, {QPalette.ColorRole.WindowText: t.ink_muted}))
            lay.addWidget(sub)
        if mobile_back:
            back = QPushButton(tl("Back to Document"), page)
            back.setObjectName("sw-backstage-page-back")
            back.setMinimumHeight(32)
            back.setCursor(Qt.CursorShape.PointingHandCursor)
            set_control_icon(back, ICONS["undo"], 14)
            back.setStyleSheet(
                f"QPushButton {{ background: {t.surface_card}; color: {t.ink_primary}; "
                f"border: 1px solid {t.border_strong}; border-radius: {RADIUS_SM}px; "
                f"padding: 4px 10px; font-weight: 600; }}"
                f"QPushButton:hover {{ background: {t.surface_hover}; }}"
            )
            back.clicked.connect(lambda _c=False: self._opts.on_back())
            back.setVisible(self._compact_rail)
            self._compact_page_backs.append(back)
            lay.addWidget(back, 0, Qt.AlignmentFlag.AlignLeft)
        return page, lay

    def _all_templates(self) -> tuple[StarterTemplate, ...]:
        return (*STARTER_TEMPLATES, *self._personal_templates)

    def _filter_templates(
        self, templates: Sequence[StarterTemplate], query: str
    ) -> tuple[StarterTemplate, ...]:
        needle = query.strip().casefold()
        if not needle:
            return tuple(templates)
        return tuple(
            tpl
            for tpl in templates
            if needle
            in f"{tpl.title} {tpl.description} {tpl.id} "
            f"{tpl.path.name if tpl.path is not None else ''}".casefold()
        )

    def _on_about_tab_changed(self, _index: int) -> None:
        self._scroll.verticalScrollBar().setValue(0)
        self._update_stack_size()

    def select_about_tab(self, tab_key: str) -> None:
        """Open the About page and focus a specific tab (overview/shortcuts/guide/licenses)."""
        self.select_page("about")
        if self._about_page is not None and hasattr(self._about_page, "select_tab"):
            self._about_page.select_tab(tab_key)

    def _build_about_page(self) -> QWidget:
        from solidwriting.ui.backstage_about import AboutPage

        page = AboutPage(
            self._theme,
            on_back=lambda: self.select_page("home"),
            on_export_diagnostics=self._opts.on_export_diagnostics,
            on_tab_changed=self._on_about_tab_changed,
            compact=self._compact_rail,
        )
        self._about_page = page
        return page

    def _template_matches(self, query: str) -> tuple[StarterTemplate, ...]:
        if not self._template_filter_text.strip():
            return STARTER_TEMPLATES[:10] + self._personal_templates
        return self._filter_templates(self._all_templates(), query)

    def _set_template_filter(self, query: str, *, source: str) -> None:
        """Share one template query between the Home strip and New catalog."""
        if self._syncing_template_filters:
            return
        self._template_filter_text = query
        self._syncing_template_filters = True
        try:
            if (
                source != "home"
                and self._home_tpl_filter is not None
                and self._home_tpl_filter.text() != query
            ):
                self._home_tpl_filter.setText(query)
            if (
                source != "new"
                and self._new_tpl_filter is not None
                and self._new_tpl_filter.text() != query
            ):
                self._new_tpl_filter.setText(query)
        finally:
            self._syncing_template_filters = False
        self._refresh_home_templates()
        self._refresh_new_templates()
        self._update_stack_size()

    def _on_home_template_filter_changed(self, query: str) -> None:
        self._set_template_filter(query, source="home")

    def _on_new_template_filter_changed(self, query: str) -> None:
        self._set_template_filter(query, source="new")

    def _reload_personal_templates(self) -> None:
        """Rescan the templates folder and refresh both template galleries."""
        self._load_personal_templates()
        self._refresh_home_templates()
        self._refresh_new_templates()

    def _personal_status_text(self, query: str, personal_matches: Sequence[StarterTemplate]) -> str:
        if self._personal_templates_error:
            return self._personal_templates_error
        if self._personal_templates_folder is None:
            return tl("No templates folder configured.")
        if not self._personal_templates:
            return tl("No personal templates found.")
        if query and not personal_matches:
            return tl("No personal templates match.")
        return ""

    def _update_new_template_folder_label(self) -> None:
        label = self._new_template_folder_label
        if label is None:
            return
        t = tokens_for(self._theme)
        if self._personal_templates_error:
            text = (
                f"{tl('Templates folder')}: {self._personal_templates_error}"
            )
            color = t.danger_ink
        elif self._personal_templates_folder is None:
            text = (
                f"{tl('Templates folder')}: {tl('Not set')} - "
                f"{tl('Choose a folder in Options to add personal templates.')}"
            )
            color = t.ink_muted
        else:
            text = f"{tl('Templates folder')}: {self._personal_templates_folder}"
            color = t.ink_muted
        label.setText(text)
        label.setToolTip(str(self._personal_templates_folder or ""))
        label.setPalette(palette_with(self._theme, {QPalette.ColorRole.WindowText: color}))

    def _refresh_home_templates(self) -> None:
        slider = self._home_tpl_slider
        if slider is None:
            return
        query = self._template_filter_text.strip()
        if query:
            shown = self._filter_templates(self._all_templates(), query)
            empty_text = f'No templates match "{query}".'
        else:
            shown = (*STARTER_TEMPLATES[:10], *self._personal_templates)
            empty_text = ""
        slider.set_templates(
            shown,
            show_more_cta=len(STARTER_TEMPLATES) > 10,
            on_template=self._trigger_template,
            on_more=lambda: self.select_page("new"),
            empty_text=empty_text,
        )

    def _content_width_estimate(self) -> int:
        w = self.width() if self.width() > 0 else 1024
        rail = 0 if self._compact_rail else 217
        pad = 14 if self._compact_rail else 28
        return max(160, w - rail - 2 * pad)

    def _refresh_new_templates(self) -> None:
        strip = self._new_tpl_strip
        personal_strip = self._new_personal_strip
        if strip is None:
            return
        self._update_new_template_folder_label()
        query = self._template_filter_text.strip()
        builtin_matches = self._filter_templates(STARTER_TEMPLATES, query)
        personal_matches = self._filter_templates(self._personal_templates, query)
        visible_total = len(builtin_matches) + len(personal_matches)
        if self._new_tpl_count is not None:
            if query:
                self._new_tpl_count.setText(
                    f"{len(builtin_matches)} / {len(STARTER_TEMPLATES)}"
                )
            else:
                self._new_tpl_count.setText(f"{len(STARTER_TEMPLATES)}")
        if self._new_personal_count is not None:
            if query:
                self._new_personal_count.setText(
                    f"{len(personal_matches)} / {len(self._personal_templates)}"
                )
            else:
                self._new_personal_count.setText(f"{len(self._personal_templates)}")
        status = self._personal_status_text(query, personal_matches)
        is_error = self._personal_templates_error is not None
        t = tokens_for(self._theme)
        if self._new_personal_status is not None:
            self._new_personal_status.setText(status)
            self._new_personal_status.setPalette(
                palette_with(
                    self._theme,
                    {
                        QPalette.ColorRole.WindowText: (
                            t.danger_ink if is_error else t.ink_muted
                        )
                    },
                )
            )
            self._new_personal_status.setVisible(bool(status))
        if self._new_tpl_empty is not None:
            if visible_total == 0:
                self._new_tpl_empty.setText(
                    f'No templates match "{query}".'
                    if query
                    else tl("No templates available.")
                )
                self._new_tpl_empty.show()
            else:
                self._new_tpl_empty.hide()
        builtin_key = tuple(
            (tpl.id, tpl.source, str(tpl.path) if tpl.path is not None else "")
            for tpl in STARTER_TEMPLATES
        )
        if strip.catalog_key != builtin_key:
            strip.set_templates(STARTER_TEMPLATES, on_template=self._trigger_template)
        strip.apply_filter(query)
        strip.setVisible(len(builtin_matches) > 0)

        personal_cards: tuple[tuple[_TemplateCard, StarterTemplate], ...] = ()
        if personal_strip is not None:
            personal_key = tuple(
                (tpl.id, tpl.source, str(tpl.path) if tpl.path is not None else "")
                for tpl in self._personal_templates
            )
            if personal_strip.catalog_key != personal_key:
                personal_strip.set_templates(
                    self._personal_templates, on_template=self._trigger_template
                )
            personal_strip.apply_filter(query)
            personal_strip.setVisible(len(personal_matches) > 0)
            personal_cards = personal_strip.cards_with_templates
        self._new_tpl_cards = [*strip.cards_with_templates, *personal_cards]
        self._reflow_template_grid()

    def _reflow_template_grid(self) -> None:
        strip = self._new_tpl_strip
        if strip is None:
            return
        width = self.width() if self.width() > 0 else 1024
        rows = 2 if (self._compact_rail or width < 900) else 3
        self.template_rows = rows
        avail = self._content_width_estimate()
        card_width = max(210, min(260, avail - 16)) if avail < 560 else 260
        column_count = max(1, (strip.visible_count + rows - 1) // rows)
        self.template_columns = column_count
        strip.reflow(rows=rows, card_width=card_width, compact=self._compact_rail)
        if self._new_personal_strip is not None:
            self._new_personal_strip.reflow(
                rows=rows, card_width=card_width, compact=self._compact_rail
            )
        new_page = self._pages.get("new")
        if new_page is not None:
            new_page.updateGeometry()
            new_layout = new_page.layout()
            if new_layout is not None:
                new_layout.activate()
        self._update_stack_size()

    def _build_home_page(self) -> QWidget:
        hour = datetime.now().hour
        greeting_key = (
            "Good morning"
            if hour < 12
            else "Good afternoon"
            if hour < 18
            else "Good evening"
        )
        greeting = tl(greeting_key)
        page, lay = self._page_shell(greeting)

        t = tokens_for(self._theme)
        mobile_back = QPushButton(tl("Back to Document"), page)
        mobile_back.setObjectName("sw-backstage-mobile-back")
        mobile_back.setMinimumHeight(32)
        mobile_back.setCursor(Qt.CursorShape.PointingHandCursor)
        set_control_icon(mobile_back, ICONS["undo"], 14)
        mobile_back.setStyleSheet(
            f"QPushButton {{ background: {t.surface_card}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_strong}; border-radius: {RADIUS_SM}px; "
            f"padding: 4px 10px; font-weight: 600; }}"
            f"QPushButton:hover {{ background: {t.surface_hover}; }}"
        )
        mobile_back.clicked.connect(lambda _c=False: self._opts.on_back())
        mobile_back.setVisible(self._compact_rail and self._document_available())
        self._mobile_home_back = mobile_back
        lay.addWidget(mobile_back, 0, Qt.AlignmentFlag.AlignLeft)

        # Quick action header row: Templates heading + Open
        head_row = QHBoxLayout()
        head_row.setContentsMargins(0, 0, 0, 0)
        head_row.setSpacing(SPACE_SM)
        tpl_lbl = QLabel(tl("Templates"), page)
        tf = tpl_lbl.font()
        tf.setPixelSize(FONT_HEADING)
        tf.setWeight(QFont.Weight.DemiBold)
        tpl_lbl.setFont(tf)
        head_row.addWidget(tpl_lbl)
        head_row.addStretch(1)

        open_btn = QPushButton(tl("Open"), page)
        open_btn.setObjectName("sw-start-open")
        open_btn.setToolTip(tl("Open a document from this device"))
        open_btn.setAccessibleName(tl("Open document"))
        open_btn.setMinimumWidth(112)
        _style_action_button(open_btn, self._theme)
        open_icon = _svg_pixmap(ICONS["open"], 14, ink=t.ink_primary)
        if open_icon is not None:
            open_btn.setIcon(open_icon)
            open_btn.setIconSize(QSize(14, 14))
        open_btn.clicked.connect(lambda _c=False: self._trigger_open_file())
        head_row.addWidget(open_btn)
        lay.addLayout(head_row)

        # Template search + all-templates shortcut
        tpl_tools = QHBoxLayout()
        tpl_tools.setContentsMargins(0, 0, 0, 0)
        tpl_tools.setSpacing(SPACE_SM)
        tpl_filter = QLineEdit(page)
        tpl_filter.setObjectName("sw-start-tpl-filter")
        tpl_filter.setPlaceholderText(tl("Search templates..."))
        tpl_filter.setClearButtonEnabled(True)
        tpl_filter.setMinimumHeight(30)
        tpl_filter.setMinimumWidth(0)
        _style_filter_input(tpl_filter, self._theme, t)
        tpl_tools.addWidget(tpl_filter, 1)
        all_btn = QPushButton(tl("All"), page)
        all_btn.setObjectName("sw-start-all-templates")
        all_btn.setToolTip(
            tl("Browse all {count} templates").format(count=len(STARTER_TEMPLATES))
        )
        all_btn.setAccessibleName(
            tl("Browse all {count} templates").format(count=len(STARTER_TEMPLATES))
        )
        _style_action_button(all_btn, self._theme)
        all_btn.clicked.connect(lambda _c=False: self.select_page("new"))
        tpl_tools.addWidget(all_btn)
        lay.addLayout(tpl_tools)

        slider = _TemplateSlider(self._theme, page)
        self._template_sliders.append(slider)
        lay.addWidget(slider)
        self._home_tpl_slider = slider
        self._home_tpl_filter = tpl_filter
        tpl_filter.setText(self._template_filter_text)
        tpl_filter.textChanged.connect(self._on_home_template_filter_changed)
        self._refresh_home_templates()

        # Recent & Pinned Documents inside a subtle panel so the section reads
        # as its own surface in the light theme.
        panel = QFrame(page)
        panel.setObjectName("sw-start-recent-panel")
        panel.setMinimumWidth(0)
        panel.setStyleSheet(
            f"QFrame#sw-start-recent-panel {{ background: {t.surface_subtle}; "
            f"border: 1px solid {t.border_subtle}; border-radius: {RADIUS_SM}px; }}"
        )
        panel_lay = QVBoxLayout(panel)
        panel_lay.setContentsMargins(10, 10, 10, 10)
        panel_lay.setSpacing(8)

        rec_head = QHBoxLayout()
        rec_head.setContentsMargins(0, 0, 0, 0)
        rec_head.setSpacing(SPACE_SM)
        rec_lbl = QLabel(tl("Recent documents"), panel)
        rec_lbl.setFont(tf)
        rec_head.addWidget(rec_lbl)

        filter_in = QLineEdit(panel)
        filter_in.setObjectName("sw-start-filter")
        filter_in.setPlaceholderText(tl("Search recent files..."))
        filter_in.setMinimumWidth(90)
        filter_in.setMaximumWidth(260)
        filter_in.setMinimumHeight(28)
        filter_in.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        _style_filter_input(filter_in, self._theme, t)
        rec_head.addWidget(filter_in, 1)
        panel_lay.addLayout(rec_head)

        rec_actions = QHBoxLayout()
        rec_actions.setContentsMargins(0, 0, 0, 0)
        rec_actions.setSpacing(6)
        pin_btn = QPushButton(tl("Pin"), panel)
        pin_btn.setObjectName("sw-start-pin")
        pin_btn.setToolTip(tl("Pin or unpin the selected recent file"))
        pin_btn.setAccessibleName(tl("Pin or unpin selected recent file"))
        rem_btn = QPushButton(tl("Remove"), panel)
        rem_btn.setObjectName("sw-start-remove")
        rem_btn.setToolTip(
            tl("Remove the selected file from recent documents. The file is not deleted.")
        )
        rem_btn.setAccessibleName(tl("Remove selected recent document"))
        clr_btn = QPushButton(tl("Clear"), panel)
        clr_btn.setObjectName("sw-start-clear")
        clr_btn.setToolTip(tl("Clear unpinned recent documents. Files are not deleted."))
        clr_btn.setAccessibleName(tl("Clear unpinned recent documents"))
        open_sel = QPushButton(tl("Open"), panel)
        open_sel.setObjectName("sw-start-open-selected")
        open_sel.setToolTip(tl("Open the selected recent document"))
        open_sel.setAccessibleName(tl("Open selected recent document"))
        for b in (pin_btn, rem_btn, clr_btn):
            _style_action_button(b, self._theme)
            b.setMinimumHeight(30)
            b.setMinimumWidth(0)
        _style_action_button(open_sel, self._theme, primary=True)
        open_sel.setMinimumHeight(30)
        open_sel.setMinimumWidth(0)
        rec_actions.addWidget(pin_btn)
        rec_actions.addWidget(rem_btn)
        rec_actions.addWidget(clr_btn)
        rec_actions.addStretch(1)
        rec_actions.addWidget(open_sel)
        panel_lay.addLayout(rec_actions)

        recent_list = _RecentList(panel)
        recent_list.setObjectName("sw-start-recent")
        recent_list.setMinimumHeight(140)
        recent_list.setMinimumWidth(0)
        recent_list.setFrameShape(QFrame.Shape.NoFrame)
        recent_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        recent_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        _style_list_widget(recent_list, self._theme, object_name="sw-start-recent")
        recent_list.setItemDelegate(_RowDelegate(recent_list))
        panel_lay.addWidget(recent_list, 1)

        notice = QLabel("", panel)
        notice.setObjectName("sw-start-notice")
        notice.setWordWrap(True)
        notice.setMinimumWidth(0)
        notice.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        notice.setPalette(
            palette_with(
                self._theme,
                {QPalette.ColorRole.WindowText: tokens_for(self._theme).danger_ink},
            )
        )
        notice.hide()
        panel_lay.addWidget(notice)
        lay.addWidget(panel, 1)

        self._recent_list = recent_list
        self._recent_scroller = _KineticScrollController(
            recent_list, horizontal=False, vertical=True
        )
        self._filter_input = filter_in
        self._notice_label = notice
        self._open_sel_btn = open_sel
        self._pin_btn = pin_btn
        self._remove_btn = rem_btn
        self._clear_btn = clr_btn

        filter_in.textChanged.connect(self._populate_recents)
        pin_btn.clicked.connect(lambda _c=False: self._on_pin_selected())
        rem_btn.clicked.connect(lambda _c=False: self._on_remove_selected())
        clr_btn.clicked.connect(lambda _c=False: self._on_clear_recents())
        open_sel.clicked.connect(lambda _c=False: self._open_current_recent())
        recent_list.currentItemChanged.connect(lambda *_: self._sync_recent_actions())
        recent_list.itemClicked.connect(self._on_recent_item_clicked)
        recent_list.itemActivated.connect(self._open_recent_item)
        self._populate_recents()
        return page

    def _build_new_page(self) -> QWidget:
        page, lay = self._page_shell(tl("Templates"), mobile_back=True)
        t = tokens_for(self._theme)
        top = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        top.setSpacing(SPACE_SM)
        search = QLineEdit(page)
        search.setObjectName("sw-new-tpl-filter")
        search.setPlaceholderText(tl("Search templates..."))
        search.setClearButtonEnabled(True)
        search.setMinimumHeight(30)
        search.setMinimumWidth(0)
        _style_filter_input(search, self._theme, t)
        search.setText(self._template_filter_text)
        top.addWidget(search, 1)
        self._new_tools_layout = top
        self._new_browse_btn = None
        if self._opts.on_open_template_file is not None:
            browse = QPushButton(tl("Open template"), page)
            browse.setObjectName("sw-backstage-browse-template")
            browse.setToolTip(tl("Open a template file from this device"))
            browse.setAccessibleName(tl("Open template"))
            _style_action_button(browse, self._theme)
            browse.setMinimumHeight(32)
            browse.setMinimumWidth(0)
            browse.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            browse.clicked.connect(self._browse_template)
            top.addWidget(browse)
            self._new_browse_btn = browse
        refresh = QPushButton(tl("Refresh"), page)
        refresh.setObjectName("sw-new-template-refresh")
        refresh.setToolTip(tl("Reload personal templates from the templates folder"))
        refresh.setAccessibleName(tl("Refresh personal templates"))
        _style_action_button(refresh, self._theme)
        refresh.setMinimumHeight(32)
        refresh.setMinimumWidth(0)
        refresh.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        refresh.clicked.connect(lambda _c=False: self._reload_personal_templates())
        top.addWidget(refresh)
        self._new_refresh_btn = refresh
        lay.addLayout(top)

        folder_label = QLabel("", page)
        folder_label.setObjectName("sw-new-template-folder")
        folder_label.setWordWrap(True)
        folder_label.setMinimumWidth(0)
        folder_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lay.addWidget(folder_label)
        self._new_template_folder_label = folder_label

        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(0, 0, 0, 0)
        meta_row.setSpacing(6)
        builtin_lbl = QLabel(tl("Built-in templates"), page)
        builtin_lbl.setObjectName("sw-new-template-builtin-title")
        count_lbl = QLabel("", page)
        count_lbl.setObjectName("sw-new-template-count")
        count_font = count_lbl.font()
        count_font.setPixelSize(FONT_CAPTION)
        count_lbl.setFont(count_font)
        count_lbl.setPalette(
            palette_with(self._theme, {QPalette.ColorRole.WindowText: t.ink_muted})
        )
        bf = builtin_lbl.font()
        bf.setPixelSize(FONT_CAPTION + 1)
        bf.setWeight(QFont.Weight.DemiBold)
        builtin_lbl.setFont(bf)
        builtin_lbl.setPalette(
            palette_with(self._theme, {QPalette.ColorRole.WindowText: t.ink_primary})
        )
        meta_row.addWidget(builtin_lbl)
        meta_row.addWidget(count_lbl)
        meta_row.addStretch(1)
        lay.addLayout(meta_row)

        empty_lbl = QLabel("", page)
        empty_lbl.setObjectName("sw-new-template-empty")
        empty_lbl.setWordWrap(True)
        empty_lbl.setMinimumWidth(0)
        empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_lbl.setPalette(
            palette_with(self._theme, {QPalette.ColorRole.WindowText: t.ink_muted})
        )
        empty_lbl.hide()
        lay.addWidget(empty_lbl)

        strip = _TemplateGridScroll(self._theme, page)
        self._new_tpl_strip = strip
        lay.addWidget(strip)

        personal_row = QHBoxLayout()
        personal_row.setContentsMargins(0, SPACE_SM, 0, 0)
        personal_row.setSpacing(6)
        personal_lbl = QLabel(tl("My templates"), page)
        personal_lbl.setObjectName("sw-new-template-personal-title")
        pf = personal_lbl.font()
        pf.setPixelSize(FONT_CAPTION + 1)
        pf.setWeight(QFont.Weight.DemiBold)
        personal_lbl.setFont(pf)
        personal_lbl.setPalette(
            palette_with(self._theme, {QPalette.ColorRole.WindowText: t.ink_primary})
        )
        personal_count = QLabel("", page)
        personal_count.setObjectName("sw-new-personal-count")
        personal_count.setFont(count_font)
        personal_count.setPalette(
            palette_with(self._theme, {QPalette.ColorRole.WindowText: t.ink_muted})
        )
        personal_row.addWidget(personal_lbl)
        personal_row.addWidget(personal_count)
        personal_row.addStretch(1)
        lay.addLayout(personal_row)

        personal_status = QLabel("", page)
        personal_status.setObjectName("sw-new-template-personal-status")
        personal_status.setWordWrap(True)
        personal_status.setMinimumWidth(0)
        personal_status.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        psf = personal_status.font()
        psf.setPixelSize(FONT_CAPTION)
        personal_status.setFont(psf)
        lay.addWidget(personal_status)

        personal_strip = _TemplateGridScroll(
            self._theme,
            page,
            object_name="sw-new-personal-template-scroll",
            host_name="sw-new-personal-template-host",
        )
        self._new_personal_strip = personal_strip
        lay.addWidget(personal_strip)

        self._new_tpl_filter = search
        self._new_tpl_count = count_lbl
        self._new_personal_count = personal_count
        self._new_personal_status = personal_status
        self._new_tpl_empty = empty_lbl
        self._update_new_template_folder_label()
        search.textChanged.connect(self._on_new_template_filter_changed)
        self._refresh_new_templates()
        lay.addStretch(1)
        return page

    def _browse_template(self) -> None:
        from solidwriting.ui.android_entry import stage_content_uri

        open_template = self._opts.on_open_template_file
        if open_template is None:
            return
        folder = resolve_templates_folder()
        directory = str(folder) if folder is not None else ""
        path, _filter = QFileDialog.getOpenFileName(
            self, tl("Open Template"), directory, "Document templates (*.dotx *.ott)"
        )
        if path and open_template(stage_content_uri(path)):
            self._opts.on_back()

    def _build_open_page(self) -> QWidget:
        page, lay = self._page_shell(tl("Open Document"), mobile_back=True)
        t = tokens_for(self._theme)
        top = QHBoxLayout()
        top.setSpacing(SPACE_SM)
        browse = QPushButton(tl("Browse"), page)
        browse.setObjectName("sw-backstage-browse")
        browse.setToolTip(tl("Browse this device for a document"))
        browse.setAccessibleName(tl("Browse for a document"))
        browse.setMinimumWidth(120)
        browse.setMinimumHeight(32)
        _style_action_button(browse, self._theme, primary=True)
        _set_button_icon(browse, "open", t.accent_ink)
        browse.clicked.connect(lambda _c=False: self._trigger_open_file())
        top.addWidget(browse)

        open_filter = QLineEdit(page)
        open_filter.setObjectName("sw-backstage-open-filter")
        open_filter.setPlaceholderText(tl("Search recent files..."))
        open_filter.setClearButtonEnabled(True)
        open_filter.setMinimumHeight(30)
        open_filter.setMinimumWidth(0)
        _style_filter_input(open_filter, self._theme, t)
        self._open_filter = open_filter
        top.addWidget(open_filter, 1)
        lay.addLayout(top)

        panel = QFrame(page)
        panel.setObjectName("sw-backstage-open-panel")
        panel.setMinimumWidth(0)
        panel.setStyleSheet(
            f"QFrame#sw-backstage-open-panel {{ background: {t.surface_subtle}; "
            f"border: 1px solid {t.border_subtle}; border-radius: {RADIUS_SM}px; }}"
        )
        panel_lay = QVBoxLayout(panel)
        panel_lay.setContentsMargins(10, 10, 10, 10)
        panel_lay.setSpacing(8)

        open_head = QHBoxLayout()
        open_head.setContentsMargins(0, 0, 0, 0)
        open_head.setSpacing(6)
        count_lbl = QLabel("", panel)
        count_lbl.setObjectName("sw-backstage-open-count")
        count_font = count_lbl.font()
        count_font.setPixelSize(FONT_CAPTION + 1)
        count_lbl.setFont(count_font)
        count_lbl.setPalette(
            palette_with(self._theme, {QPalette.ColorRole.WindowText: t.ink_muted})
        )
        open_head.addWidget(count_lbl, 1)
        self._open_count_label = count_lbl

        open_remove_btn = QPushButton(tl("Remove"), panel)
        open_remove_btn.setObjectName("sw-backstage-open-remove")
        open_remove_btn.setToolTip(
            tl("Remove the selected file from recent documents. The file is not deleted.")
        )
        open_remove_btn.setAccessibleName(tl("Remove selected recent document"))
        open_clear_btn = QPushButton(tl("Clear"), panel)
        open_clear_btn.setObjectName("sw-backstage-open-clear")
        open_clear_btn.setToolTip(
            tl("Clear unpinned recent documents. Files are not deleted.")
        )
        open_clear_btn.setAccessibleName(tl("Clear unpinned recent documents"))
        for action_btn in (open_remove_btn, open_clear_btn):
            _style_action_button(action_btn, self._theme)
            action_btn.setMinimumHeight(30)
            action_btn.setMinimumWidth(0)
            open_head.addWidget(action_btn)
        panel_lay.addLayout(open_head)
        self._open_remove_btn = open_remove_btn
        self._open_clear_btn = open_clear_btn

        open_list = QListWidget(panel)
        open_list.setObjectName("sw-backstage-open-list")
        open_list.setMinimumHeight(200)
        open_list.setMinimumWidth(0)
        open_list.setFrameShape(QFrame.Shape.NoFrame)
        open_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        open_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        _style_list_widget(open_list, self._theme, object_name="sw-backstage-open-list")
        open_list.setItemDelegate(_RowDelegate(open_list))
        panel_lay.addWidget(open_list, 1)
        self._open_list = open_list
        self._open_list_scroller = _KineticScrollController(
            open_list, horizontal=False, vertical=True
        )

        empty = QFrame(panel)
        empty.setObjectName("sw-backstage-open-empty")
        empty.setMinimumWidth(0)
        empty.setStyleSheet(
            f"QFrame#sw-backstage-open-empty {{ background: {t.surface_card}; "
            f"border: 1px solid {t.border_subtle}; border-radius: {RADIUS_MD}px; }}"
        )
        empty_lay = QVBoxLayout(empty)
        empty_lay.setContentsMargins(20, 24, 20, 24)
        empty_lay.setSpacing(6)
        empty_title = QLabel(tl("No recent files"), empty)
        empty_title.setObjectName("sw-backstage-open-empty-title")
        empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_title.setWordWrap(True)
        empty_title.setMinimumWidth(0)
        et_font = empty_title.font()
        et_font.setPixelSize(FONT_HEADING + 1)
        et_font.setWeight(QFont.Weight.DemiBold)
        empty_title.setFont(et_font)
        empty_title.setPalette(
            palette_with(self._theme, {QPalette.ColorRole.WindowText: t.ink_primary})
        )
        empty_detail = QLabel(tl("Use Browse to open a document."), empty)
        empty_detail.setObjectName("sw-backstage-open-empty-detail")
        empty_detail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_detail.setWordWrap(True)
        empty_detail.setMinimumWidth(0)
        empty_detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        empty_detail.setPalette(
            palette_with(self._theme, {QPalette.ColorRole.WindowText: t.ink_muted})
        )
        empty_lay.addStretch(1)
        empty_lay.addWidget(empty_title)
        empty_lay.addWidget(empty_detail)
        empty_lay.addStretch(1)
        empty.hide()
        panel_lay.addWidget(empty, 1)
        self._open_empty = empty
        self._open_empty_title = empty_title
        self._open_empty_detail = empty_detail

        open_notice = QLabel("", panel)
        open_notice.setObjectName("sw-backstage-open-notice")
        open_notice.setWordWrap(True)
        open_notice.setMinimumWidth(0)
        open_notice.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        open_notice.setPalette(
            palette_with(self._theme, {QPalette.ColorRole.WindowText: t.danger_ink})
        )
        open_notice.hide()
        panel_lay.addWidget(open_notice)
        self._open_notice = open_notice
        lay.addWidget(panel, 1)

        open_row = QHBoxLayout()
        open_row.setContentsMargins(0, 0, 0, 0)
        open_btn = QPushButton(tl("Open"), page)
        open_btn.setObjectName("sw-backstage-open-selected")
        open_btn.setToolTip(tl("Open the selected file"))
        open_btn.setAccessibleName(tl("Open selected recent document"))
        open_btn.setMinimumSize(104, 32)
        _style_action_button(open_btn, self._theme, primary=True)
        open_btn.setEnabled(False)
        open_btn.clicked.connect(lambda _c=False: self._open_current_open())
        open_row.addStretch(1)
        open_row.addWidget(open_btn)
        lay.addLayout(open_row)
        self._open_btn = open_btn

        def _fill_open(query: str = "") -> None:
            open_list.clear()
            all_paths = list(read_recent_documents())
            pinned = set(read_pinned_documents())
            q = query.strip().lower()
            matches = [
                p
                for p in all_paths
                if not q or q in p.lower() or q in _recent_name(p).lower()
            ]
            if not matches:
                if self._open_empty is not None:
                    if not all_paths:
                        if self._open_empty_title is not None:
                            self._open_empty_title.setText(tl("No recent files yet"))
                        if self._open_empty_detail is not None:
                            self._open_empty_detail.setText(
                                tl("Use Browse to open a document.")
                            )
                    else:
                        if self._open_empty_title is not None:
                            self._open_empty_title.setText(tl("No matches"))
                        if self._open_empty_detail is not None:
                            self._open_empty_detail.setText(
                                tl('No recent file matches "{query}".').format(
                                    query=query.strip()
                                )
                            )
                    self._open_empty.show()
                open_list.hide()
                if self._open_count_label is not None:
                    self._open_count_label.setText(
                        tl("{count} recent files").format(count=len(all_paths))
                        if all_paths
                        else tl("No recent files")
                    )
                self._sync_open_actions()
                return
            if self._open_empty is not None:
                self._open_empty.hide()
            open_list.show()
            for raw in matches:
                pref = "[Pinned] " if raw in pinned else ""
                it = QListWidgetItem(f"{pref}{_recent_name(raw)}")
                it.setData(Qt.ItemDataRole.UserRole, raw)
                it.setToolTip(raw)
                open_list.addItem(it)
                row = _build_recent_row(
                    raw,
                    self._theme,
                    pinned=raw in pinned,
                    strong_name=raw in pinned,
                )
                it.setSizeHint(QSize(0, 52))
                open_list.setItemWidget(it, row)
            count = len(matches)
            if self._open_count_label is not None:
                total = len(all_paths)
                self._open_count_label.setText(
                    tl("{count} of {total} recent files").format(
                        count=count, total=total
                    )
                    if q
                    else tl("{count} recent files").format(count=total)
                )
            self._sync_open_actions()
            if self._open_list_scroller is not None:
                self._open_list_scroller.watch_tree()

        open_filter.textChanged.connect(_fill_open)
        open_remove_btn.clicked.connect(lambda _c=False: self._on_open_remove_selected())
        open_clear_btn.clicked.connect(lambda _c=False: self._on_open_clear_requests())
        open_list.currentItemChanged.connect(lambda *_: self._sync_open_actions())
        open_list.itemClicked.connect(self._on_recent_item_clicked)
        open_list.itemActivated.connect(self._open_recent_item)
        _fill_open()
        self._refresh_open_list = lambda: _fill_open(open_filter.text())
        return page

    def _build_info_page(self) -> QWidget:
        page, lay = self._page_shell(tl("Document Info"), mobile_back=True)
        t = tokens_for(self._theme)

        title_value = QLabel("-", page)
        title_value.setObjectName("sw-backstage-info-title")
        title_value.setWordWrap(True)
        title_value.setMinimumWidth(0)
        title_value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        title_value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        title_font = title_value.font()
        title_font.setPixelSize(FONT_TITLE)
        title_font.setWeight(QFont.Weight.Bold)
        title_value.setFont(title_font)
        title_value.setPalette(
            palette_with(self._theme, {QPalette.ColorRole.WindowText: t.ink_primary})
        )
        lay.addWidget(title_value)
        self._info_labels["title"] = title_value

        stats_panel = QFrame(page)
        stats_panel.setObjectName("sw-backstage-info-stats-panel")
        stats_panel.setMinimumWidth(0)
        stats_panel.setStyleSheet(
            f"QFrame#sw-backstage-info-stats-panel {{ background: {t.surface_card}; "
            f"border: 1px solid {t.border_subtle}; border-radius: {RADIUS_SM}px; }}"
        )
        stats_panel_lay = QVBoxLayout(stats_panel)
        stats_panel_lay.setContentsMargins(12, 8, 12, 10)
        stats_panel_lay.setSpacing(6)
        stats_title = QLabel(tl("Document statistics"), page)
        stats_title.setObjectName("sw-backstage-info-stats-title")
        stf = stats_title.font()
        stf.setPixelSize(FONT_HEADING)
        stf.setWeight(QFont.Weight.DemiBold)
        stats_title.setFont(stf)
        stats_title.setPalette(
            palette_with(self._theme, {QPalette.ColorRole.WindowText: t.ink_primary})
        )
        lay.addWidget(stats_title)
        stats_host = QWidget(stats_panel)
        stats_host.setMinimumWidth(0)
        stats_grid = QGridLayout(stats_host)
        stats_grid.setContentsMargins(0, 0, 0, 0)
        stats_grid.setHorizontalSpacing(16)
        stats_grid.setVerticalSpacing(6)
        stat_fields: tuple[tuple[str, str], ...] = (
            ("pages", "Pages"),
            ("words", "Words"),
            ("chars", "Characters"),
            ("chars_no_spaces", "Characters (no spaces)"),
            ("blocks", "Paragraphs & blocks"),
            ("tables", "Tables"),
            ("media", "Images & shapes"),
            ("styles", "Styles"),
        )
        for key, label in stat_fields:
            row = QWidget(stats_host)
            row.setObjectName("sw-backstage-info-row")
            row.setMinimumWidth(0)
            row.setMinimumHeight(22)
            row.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            row_lay = QHBoxLayout(row)
            row_lay.setContentsMargins(0, 2, 0, 2)
            row_lay.setSpacing(16)
            name = QLabel(tl(label), row)
            name.setMinimumWidth(148)
            name.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            name_font = name.font()
            name_font.setPixelSize(FONT_CAPTION + 1)
            name_font.setWeight(QFont.Weight.DemiBold)
            name.setFont(name_font)
            name.setPalette(
                palette_with(self._theme, {QPalette.ColorRole.WindowText: t.ink_muted})
            )
            value = QLabel("-", row)
            value.setObjectName(f"sw-backstage-info-{key}")
            value.setWordWrap(True)
            value.setMinimumWidth(0)
            value.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            value_font = value.font()
            value_font.setPixelSize(FONT_BODY)
            value.setFont(value_font)
            value.setPalette(
                palette_with(self._theme, {QPalette.ColorRole.WindowText: t.ink_primary})
            )
            row_lay.addWidget(name, 0)
            row_lay.addWidget(value, 1)
            self._info_labels[key] = value
            self._info_stat_rows.append(row)
        self._info_stats_grid = stats_grid
        self._info_stats_host = stats_host
        stats_panel_lay.addWidget(stats_host)
        lay.addWidget(stats_panel)

        section = QLabel(tl("File details"), page)
        sf = section.font()
        sf.setPixelSize(FONT_HEADING)
        sf.setWeight(QFont.Weight.DemiBold)
        section.setFont(sf)
        section.setPalette(
            palette_with(self._theme, {QPalette.ColorRole.WindowText: t.ink_primary})
        )
        section.setObjectName("sw-backstage-info-details-title")
        lay.addWidget(section)

        card = QFrame(page)
        card.setObjectName("sw-backstage-info-card")
        card.setMinimumWidth(0)
        card.setStyleSheet(
            f"QFrame#sw-backstage-info-card {{ background: {t.surface_card}; "
            f"border: 1px solid {t.border_subtle}; border-radius: {RADIUS_SM}px; }}"
        )
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(12, 8, 12, 10)
        card_lay.setSpacing(6)
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(6)
        detail_fields: tuple[tuple[str, str], ...] = (
            ("location", "Location"),
            ("format", "Format"),
            ("size", "Size"),
            ("page_setup", "Page size"),
            ("sections", "Sections"),
            ("language", "Language"),
            ("author", "Author"),
        )
        for row_idx, (key, label) in enumerate(detail_fields):
            k_lbl = QLabel(tl(label), card)
            k_lbl.setMinimumWidth(148)
            k_lbl.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            kf = k_lbl.font()
            kf.setPixelSize(FONT_CAPTION + 1)
            kf.setWeight(QFont.Weight.DemiBold)
            k_lbl.setFont(kf)
            k_lbl.setPalette(
                palette_with(self._theme, {QPalette.ColorRole.WindowText: t.ink_muted})
            )
            v_lbl = QLabel("-", card)
            v_lbl.setObjectName(f"sw-backstage-info-{key}")
            v_lbl.setWordWrap(True)
            v_lbl.setMinimumWidth(0)
            v_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            v_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            v_lbl.setPalette(
                palette_with(self._theme, {QPalette.ColorRole.WindowText: t.ink_primary})
            )
            grid.addWidget(k_lbl, row_idx, 0)
            grid.addWidget(v_lbl, row_idx, 1)
            self._info_labels[key] = v_lbl
        grid.setColumnStretch(1, 1)
        card_lay.addLayout(grid)
        lay.addWidget(card)
        lay.addStretch(1)
        self._reflow_info_stats()
        return page

    def _reflow_info_stats(self) -> None:
        grid = self._info_stats_grid
        if grid is None or not self._info_stat_rows:
            return
        columns = 1
        if columns == self._info_stat_columns and grid.count() == len(self._info_stat_rows):
            return
        self._info_stat_columns = columns
        for row in self._info_stat_rows:
            grid.removeWidget(row)
        for column in range(4):
            grid.setColumnStretch(column, 1 if column < columns else 0)
        for index, row in enumerate(self._info_stat_rows):
            grid.addWidget(row, index, 0)
        host = self._info_stats_host
        if host is not None:
            host.updateGeometry()

    def _build_export_page(self) -> QWidget:
        page, lay = self._page_shell(tl("Export Document"), mobile_back=True)
        t = tokens_for(self._theme)
        base_export = self._opts.on_export_format

        def _callback(
            key: str, explicit: Callable[[], object] | None
        ) -> Callable[[], object] | None:
            if explicit is not None:
                return explicit
            if key == "txt":
                # Plain text needs its own handler; the format exporter has no txt.
                return None
            if base_export is not None:
                exporter = base_export

                def _bound(k: str = key) -> object:
                    return exporter(k)

                return _bound
            return None

        raw_specs: tuple[tuple[str, str, str, Callable[[], object] | None], ...] = (
            (
                "docx",
                "OOXML document (.docx)",
                "Editable OOXML document for sharing and further editing.",
                self._opts.on_export_docx,
            ),
            (
                "docm",
                "OOXML macro-enabled (.docm)",
                "Macro-enabled OOXML package for workflows that require a .docm "
                "container; exported files strip macros.",
                self._opts.on_export_docm,
            ),
            (
                "odt",
                "OpenDocument Text (.odt)",
                "Editable OpenDocument text file for ODF-compatible editors.",
                self._opts.on_export_odt,
            ),
            (
                "ott",
                "OpenDocument Template (.ott)",
                "OpenDocument template with preset styles and page setup for new "
                "documents.",
                self._opts.on_export_ott,
            ),
            (
                "fodt",
                "Flat OpenDocument (.fodt)",
                "Single-file OpenDocument XML for tools and version control.",
                self._opts.on_export_fodt,
            ),
            (
                "rtf",
                "Rich Text Format (.rtf)",
                "Rich Text Format for older word processors and cross-application "
                "exchange.",
                self._opts.on_export_rtf,
            ),
            (
                "md",
                "Markdown (.md)",
                "Markdown text with lightweight formatting for notes, documentation "
                "and the web.",
                self._opts.on_export_md,
            ),
            (
                "html",
                "HTML (.html)",
                "Styled web page for viewing and sharing in a browser.",
                self._opts.on_export_html,
            ),
            (
                "txt",
                "Plain text (.txt)",
                "Unformatted plain text for simple readers, scripts and portable notes.",
                self._opts.on_export_txt,
            ),
            (
                "pdf",
                "PDF (.pdf)",
                "Fixed-layout PDF for printing, sharing and archiving.",
                self._opts.on_export_pdf,
            ),
        )
        specs = tuple(
            (key, tl(title), tl(desc), _callback(key, explicit))
            for key, title, desc, explicit in raw_specs
        )
        self._export_format_btns.clear()
        self._export_desc_labels.clear()
        self._export_cards.clear()
        fmt_group = QButtonGroup(page)
        fmt_group.setExclusive(True)
        callbacks: dict[str, Callable[[], object] | None] = {}
        selected_key: list[str] = ["docx"]

        def _update_card_styles() -> None:
            for key, btn in self._export_format_btns.items():
                checked = btn.isChecked()
                enabled = btn.isEnabled()
                if not enabled:
                    border, bg, ink = t.border_subtle, t.surface_subtle, t.disabled_ink
                    desc_ink = t.disabled_ink
                elif checked:
                    border, bg, ink = t.accent_fill, t.accent_subtle, t.accent_text
                    desc_ink = t.ink_secondary
                else:
                    border, bg, ink = t.border_strong, t.surface_card, t.ink_primary
                    desc_ink = t.ink_muted
                card = btn.parentWidget()
                if isinstance(card, QFrame):
                    card.setStyleSheet(
                        f"QFrame#{card.objectName()} {{ background: {bg}; "
                        f"border: {'2px' if checked and enabled else '1px'} solid {border}; "
                        f"border-radius: {RADIUS_SM}px; }}"
                    )
                btn.setStyleSheet(
                    f"QPushButton {{ background: transparent; color: {ink}; "
                    "text-align: left; border: none; padding: 0px; font-weight: 600; }"
                )
                desc_lbl = self._export_desc_labels.get(key)
                if desc_lbl is not None:
                    desc_lbl.setPalette(
                        palette_with(
                            self._theme,
                            {QPalette.ColorRole.WindowText: desc_ink},
                        )
                    )

        class _ExportRowCard(QFrame):
            def __init__(self, button: QPushButton, parent: QWidget | None = None) -> None:
                super().__init__(parent)
                self._button = button

            def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
                if event.button() == Qt.MouseButton.LeftButton and self._button.isEnabled():
                    self._button.click()
                    event.accept()
                    return
                super().mousePressEvent(event)

        for key, title, desc, cb in specs:
            callbacks[key] = cb
            btn = QPushButton(title)
            card = _ExportRowCard(btn, page)
            card.setObjectName(f"sw-backstage-export-card-{key}")
            card.setMinimumWidth(0)
            card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            card.setCursor(
                Qt.CursorShape.PointingHandCursor
                if cb is not None
                else Qt.CursorShape.ArrowCursor
            )
            card_lay = QBoxLayout(
                QBoxLayout.Direction.LeftToRight
                if self.width() >= 560 or self.width() == 0
                else QBoxLayout.Direction.TopToBottom,
                card,
            )
            card_lay.setContentsMargins(10, 5, 10, 5)
            card_lay.setSpacing(12)
            btn.setParent(card)
            btn.setObjectName(f"sw-backstage-export-format-{key}")
            btn.setMinimumWidth(0)
            btn.setMinimumHeight(24)
            btn.setSizePolicy(
                QSizePolicy.Policy.Preferred
                if self.width() >= 560 or self.width() == 0
                else QSizePolicy.Policy.Expanding,
                QSizePolicy.Policy.Fixed,
            )
            if self.width() >= 560 or self.width() == 0:
                btn.setFixedWidth(215)
            btn.setCheckable(True)
            btn.setEnabled(cb is not None)
            btn.setCursor(
                Qt.CursorShape.PointingHandCursor
                if cb is not None
                else Qt.CursorShape.ArrowCursor
            )
            fmt_group.addButton(btn)
            self._export_format_btns[key] = btn

            def _pick(_checked: bool = False, fmt_key: str = key) -> None:
                selected_key[0] = fmt_key
                _update_card_styles()

            btn.clicked.connect(_pick)
            dl = QLabel(
                desc if cb is not None else f"{desc} {tl('Not available in this build.')}",
                card,
            )
            dl.setObjectName(f"sw-backstage-export-desc-{key}")
            dl.setWordWrap(True)
            dl.setMinimumWidth(0)
            dl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            dl.setContentsMargins(0, 0, 0, 0)
            dl.setPalette(
                palette_with(self._theme, {QPalette.ColorRole.WindowText: t.ink_muted})
            )
            dl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            card_lay.addWidget(btn, 0, Qt.AlignmentFlag.AlignVCenter)
            card_lay.addWidget(dl, 1, Qt.AlignmentFlag.AlignVCenter)
            self._export_desc_labels[key] = dl
            self._export_cards.append(card)

        available = [key for key, cb in callbacks.items() if cb is not None]
        selected_key[0] = available[0] if available else "docx"
        for key, btn in self._export_format_btns.items():
            btn.setChecked(key == selected_key[0])

        grid_host = QWidget(page)
        grid_host.setMinimumWidth(0)
        grid = QGridLayout(grid_host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)
        self._export_grid = grid
        self._export_grid_host = grid_host
        self._export_page_widget = page
        lay.addWidget(grid_host)
        self._reflow_export_grid()

        _update_card_styles()
        save_row = QHBoxLayout()
        save_row.setContentsMargins(0, 8, 0, 0)
        save_row.setSpacing(8)
        if self._opts.build_print_page is not None:
            print_btn = QPushButton(tl("Print preview..."), page)
            print_btn.setObjectName("sw-backstage-export-print")
            print_btn.setMinimumHeight(36)
            _style_action_button(print_btn, self._theme)
            print_btn.clicked.connect(lambda _c=False: self.select_page("print"))
            save_row.addWidget(print_btn)
        save_row.addStretch(1)
        save_btn = QPushButton(tl("Export"), page)
        save_btn.setObjectName("sw-backstage-export-save")
        save_btn.setMinimumSize(132, 36)
        save_btn.setToolTip(tl("Save a copy in the selected format"))
        save_btn.setAccessibleName(tl("Export"))
        style_primary_button(save_btn, self._theme)
        save_btn.setEnabled(bool(available))

        def _trigger_save() -> None:
            fn = callbacks.get(selected_key[0])
            if fn is None:
                fn = next((c for c in callbacks.values() if c is not None), None)
            if fn is not None:
                self._opts.on_back()
                fn()

        save_btn.clicked.connect(lambda _c=False: _trigger_save())
        self._export_save_btn = save_btn
        save_row.addWidget(save_btn)
        lay.addLayout(save_row)
        lay.addStretch(1)
        return page

    def _reflow_export_grid(self) -> None:
        grid = self._export_grid
        host = self._export_grid_host
        if grid is None or host is None or not self._export_cards:
            return
        columns = 1
        wide = self.width() >= 560
        for card in self._export_cards:
            card_lay = card.layout()
            if isinstance(card_lay, QBoxLayout):
                target_dir = (
                    QBoxLayout.Direction.LeftToRight
                    if wide
                    else QBoxLayout.Direction.TopToBottom
                )
                if card_lay.direction() != target_dir:
                    card_lay.setDirection(target_dir)
                card_lay.setContentsMargins(10, 5 if wide else 6, 10, 5 if wide else 6)
                card_lay.setSpacing(12 if wide else 2)
                item0 = card_lay.itemAt(0)
                btn = item0.widget() if item0 is not None else None
                if isinstance(btn, QPushButton):
                    if wide:
                        btn.setFixedWidth(215)
                        btn.setSizePolicy(
                            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
                        )
                    else:
                        btn.setMinimumWidth(0)
                        btn.setMaximumWidth(16777215)
                        btn.setSizePolicy(
                            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
                        )
        same = (
            getattr(self, "_export_columns", 0) == columns
            and grid.count() == len(self._export_cards)
        )
        if same:
            return
        self._export_columns = columns
        for card in self._export_cards:
            grid.removeWidget(card)
        for column in range(4):
            grid.setColumnStretch(column, 1 if column < columns else 0)
        for index, card in enumerate(self._export_cards):
            grid.addWidget(card, index // columns, index % columns)
        host.updateGeometry()

    def _populate_recents(self, query: str = "") -> None:
        if self._recent_list is None:
            return
        self._recent_list.clear()
        all_paths = list(read_recent_documents())
        pinned = set(read_pinned_documents())
        q = query.strip().lower()
        matches = [
            p
            for p in all_paths
            if not q or q in p.lower() or q in _recent_name(p).lower()
        ]
        if not matches:
            msg = tl("No recent documents yet.") if not all_paths else tl("No matching files.")
            empty = QListWidgetItem(msg)
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            empty.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self._recent_list.addItem(empty)
            self._sync_recent_actions()
            if self._recent_scroller is not None:
                self._recent_scroller.watch_tree()
            return
        for raw in matches:
            name = _recent_name(raw)
            prefix = "[Pinned] " if raw in pinned else ""
            display_name = f"{prefix}{name}"
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, raw)
            item.setData(Qt.ItemDataRole.AccessibleTextRole, display_name)
            item.setToolTip(raw)
            self._recent_list.addItem(item)
            row = _build_recent_row(
                raw,
                self._theme,
                pinned=raw in pinned,
                strong_name=raw in pinned,
            )
            item.setSizeHint(QSize(0, 52))
            self._recent_list.setItemWidget(item, row)
        self._sync_recent_actions()
        if self._recent_scroller is not None:
            self._recent_scroller.watch_tree()

    def _sync_recent_actions(self) -> None:
        raw = self._selected_recent_path()
        has_selection = raw is not None
        if self._open_sel_btn is not None:
            self._open_sel_btn.setEnabled(has_selection)
        if self._remove_btn is not None:
            self._remove_btn.setEnabled(has_selection)
        if self._pin_btn is not None:
            self._pin_btn.setEnabled(has_selection)
            if has_selection:
                pinned = set(read_pinned_documents())
                self._pin_btn.setText(tl("Unpin") if raw in pinned else tl("Pin"))
            else:
                self._pin_btn.setText(tl("Pin"))

    def _selected_open_path(self) -> str | None:
        if self._open_list is None:
            return None
        item = self._open_list.currentItem()
        if item is None:
            return None
        raw = item.data(Qt.ItemDataRole.UserRole)
        return raw if isinstance(raw, str) and raw else None

    def _sync_open_actions(self) -> None:
        has_selection = self._selected_open_path() is not None
        if self._open_btn is not None:
            self._open_btn.setEnabled(has_selection)
        if self._open_remove_btn is not None:
            self._open_remove_btn.setEnabled(has_selection)
        if self._open_clear_btn is not None:
            self._open_clear_btn.setEnabled(True)

    def _hide_recent_notices(self) -> None:
        if self._notice_label is not None:
            self._notice_label.hide()
        if self._open_notice is not None:
            self._open_notice.hide()

    def _refresh_recent_lists(self) -> None:
        self._populate_recents(self._filter_input.text() if self._filter_input else "")
        if self._refresh_open_list is not None:
            self._refresh_open_list()

    def _on_open_remove_selected(self) -> None:
        raw = self._selected_open_path()
        if raw is None:
            return
        remove_recent_document(raw)
        self._hide_recent_notices()
        self._refresh_recent_lists()

    def _on_open_clear_requests(self) -> None:
        clear_recent_documents()
        self._hide_recent_notices()
        self._refresh_recent_lists()

    def _open_current_open(self) -> None:
        if self._open_list is None:
            return
        item = self._open_list.currentItem()
        if item is not None:
            self._open_recent_item(item)

    def _show_recent_notice(self, message: str) -> None:
        if self._notice_label is not None:
            self._notice_label.setText(message)
            self._notice_label.setVisible(self._active_page == "home")
        if self._open_notice is not None:
            self._open_notice.setText(message)
            self._open_notice.setVisible(self._active_page == "open")

    def _on_recent_item_clicked(self, item: QListWidgetItem | None) -> None:
        if item is not None and self._compact_rail:
            self._open_recent_item(item)

    def _selected_recent_path(self) -> str | None:
        if self._recent_list is None:
            return None
        item = self._recent_list.currentItem()
        if item is None:
            return None
        raw = item.data(Qt.ItemDataRole.UserRole)
        return raw if isinstance(raw, str) and raw else None

    def _on_pin_selected(self) -> None:
        raw = self._selected_recent_path()
        if raw is not None:
            toggle_pin_document(raw)
            self._populate_recents(self._filter_input.text() if self._filter_input else "")

    def _on_remove_selected(self) -> None:
        raw = self._selected_recent_path()
        if raw is not None:
            remove_recent_document(raw)
            self._hide_recent_notices()
            self._refresh_recent_lists()

    def _on_clear_recents(self) -> None:
        clear_recent_documents()
        self._hide_recent_notices()
        self._refresh_recent_lists()

    def _open_current_recent(self) -> None:
        if self._recent_list is None:
            return
        item = self._recent_list.currentItem()
        if item is not None:
            self._open_recent_item(item)

    def _open_recent_item(self, item: QListWidgetItem | None) -> None:
        if item is None:
            return
        raw = item.data(Qt.ItemDataRole.UserRole)
        if not (isinstance(raw, str) and raw):
            return
        name = _recent_name(raw)
        if not raw.startswith("content://") and not Path(raw).exists():
            self._show_recent_notice(f"{tl('File not found')}: {name}")
            return
        if self._notice_label is not None:
            self._notice_label.hide()
        if self._open_notice is not None:
            self._open_notice.hide()
        try:
            result = self._opts.on_open_recent(raw)
        except Exception as exc:  # noqa: BLE001 - show open failures on the page
            self._show_recent_notice(
                tl("Could not open {name}: {error}").format(name=name, error=exc)
            )
            return
        if result is False:
            self._show_recent_notice(tl("Could not open {name}.").format(name=name))
            return
        self._opts.on_back()

    def select_page(self, key: str) -> None:
        if (
            key == "options"
            and key not in self._pages
            and self._opts.build_options_page is not None
        ):
            if self._options_page is None:
                self._options_page = self._opts.build_options_page()
            if self._options_page is not None:
                self._pages["options"] = self._options_page
                self._stack.addWidget(self._options_page)
        if key not in self._pages and key in self._page_builders:
            page = self._page_builders[key]()
            apply_fn = getattr(page, "apply_theme", None)
            if callable(apply_fn):
                apply_fn(self._theme)
            self._live_pages[key] = self._pages[key] = page
            self._stack.addWidget(page)
        target = key if key in self._pages else "home"
        previous_page = self._active_page
        self._active_page = target
        if target == "new":
            self._load_personal_templates()
            self._refresh_new_templates()
            self._refresh_home_templates()
        if target == "about" and getattr(self, "_about_theme_stale", False):
            old_about = self._about_page
            if old_about is not None:
                self._stack.removeWidget(old_about)
                old_about.setParent(None)
                old_about.deleteLater()
            new_about = self._build_about_page()
            self._pages["about"] = new_about
            self._stack.addWidget(new_about)
            self._about_theme_stale = False
        self._stack.setCurrentWidget(self._pages[target])
        if target != previous_page:
            self._scroll.verticalScrollBar().setValue(0)
        self._update_stack_size()
        if target == "home":
            self._populate_recents(self._filter_input.text() if self._filter_input else "")
        elif target == "open":
            refresh_open = getattr(self, "_refresh_open_list", None)
            if callable(refresh_open):
                refresh_open()
        elif target == "info":
            self._refresh_info()
            self._reflow_info_stats()
        elif target == "export":
            self._reflow_export_grid()
        elif target == "about":
            self._reflow_info_stats()
        self._style_nav_buttons()
        if self._compact_rail and target != previous_page:
            self._rail_scroller.finish_animation()
            rail_bar = self._rail_scroll.horizontalScrollBar()
            rail_bar.setValue(0)
            target_control = self._nav_buttons.get(target)
            if target == "options":
                target_control = self._settings_btn
            elif target == "about":
                target_control = self._about_btn
            if target_control is not None and target != "home":
                self._rail_scroll.ensureWidgetVisible(target_control, 24, 0)
        self._settings_btn.setCheckable(True)
        self._settings_btn.setChecked(target == "options")
        self._about_btn.setChecked(target == "about")
        if target == "options":
            from solidwriting.ui.settings_window import SettingsWindow

            options_page = self._options_page
            if isinstance(options_page, SettingsWindow):
                options_page.refresh_values()
        elif target == "print":
            from solidwriting.ui.backstage_print import PrintPreview

            print_page = self._live_pages[target]
            if isinstance(print_page, PrintPreview):
                print_page.refresh_preview()
        elif target == "recover":
            from solidwriting.ui.backstage_recover import RecoverPage

            recover_page = self._live_pages[target]
            if isinstance(recover_page, RecoverPage):
                recover_page.refresh()
        install_mobile_scroll_handlers(self._pages[target])

    def _refresh_info(self) -> None:
        if self._opts.get_doc_info is None:
            return
        info = self._opts.get_doc_info()
        for k, lbl in self._info_labels.items():
            value = info.get(k, "-")
            if k in ("words", "chars", "chars_no_spaces"):
                for suffix in (" words", " chars"):
                    if value.endswith(suffix):
                        value = value[: -len(suffix)]
                        break
            lbl.setText(value)
            if k == "location":
                lbl.setToolTip(value)

    def on_layout_status_changed(self, snapshot: object = None) -> None:
        """Refresh the live Backstage pages when the layout state changes."""
        del snapshot
        if self._active_page == "info":
            self._refresh_info()
        elif self._active_page == "print":
            from solidwriting.ui.backstage_print import PrintPreview

            print_page = self._live_pages.get("print")
            if isinstance(print_page, PrintPreview):
                print_page.refresh_preview()

    def _style_nav_buttons(self) -> None:
        t = tokens_for(self._theme)
        rail_bg = t.surface_rail
        active_bg = t.accent_subtle
        idle_ink = t.ink_primary
        active_ink = t.accent_text
        page_tooltips = {
            "home": tl("Start screen and recent documents"),
            "new": tl("Create a document from a template"),
            "open": tl("Open a document from this device or recent files"),
            "info": tl("Show document statistics and file details"),
            "recover": tl("Recover unsaved drafts"),
            "print": tl("Open print preview"),
            "export": tl("Export a copy of the document"),
        }
        action_tooltips = {
            "save": tl("Save changes to the current document"),
            "save-as": tl("Save the current document under a new name or format"),
            "close": tl("Close the current document"),
        }
        action_accessible = {
            "save": tl("Save current document"),
            "save-as": tl("Save current document as"),
            "close": tl("Close current document"),
        }

        def _style_rail_button(
            btn: QPushButton,
            ground: str,
            ink: str,
            hover_bg: str,
            *,
            active: bool = False,
        ) -> None:
            btn.setAutoFillBackground(True)
            btn.setPalette(
                palette_with(
                    self._theme,
                    {
                        QPalette.ColorRole.Button: ground,
                        QPalette.ColorRole.Window: ground,
                        QPalette.ColorRole.ButtonText: ink,
                        QPalette.ColorRole.WindowText: ink,
                    },
                )
            )
            btn.setStyleSheet(
                f"QPushButton {{ background: {ground}; color: {ink}; text-align: center; "
                f"padding: 4px 10px; padding-left: 10px; padding-right: 10px; "
                f"border: 1px solid {t.accent_fill if active else t.border_subtle}; "
                f"border-radius: {RADIUS_SM}px; }}"
                f"QPushButton:hover {{ background: {hover_bg}; "
                f"border-color: {t.accent_fill if active else t.border_strong}; }}"
                f"QPushButton:disabled {{ background: {rail_bg}; color: {t.disabled_ink}; "
                f"border: 1px dashed {t.border_subtle}; }}"
            )
            f = btn.font()
            f.setWeight(QFont.Weight.DemiBold if active else QFont.Weight.Normal)
            btn.setFont(f)

        self._sync_document_actions()
        for key, label in self._nav_keys:
            btn = self._nav_buttons[key]
            btn.setText(tl(label))
            btn.setToolTip(page_tooltips.get(key, tl(label)))
            btn.setAccessibleName(tl(label))
            active = key == self._active_page
            btn.setChecked(active)
            ground = active_bg if active else t.surface_card
            ink = active_ink if active else idle_ink
            hover_bg = active_bg if active else t.surface_hover
            _style_rail_button(btn, ground, ink, hover_bg, active=active)

        for key, label in self._action_keys:
            btn = self._nav_buttons[key]
            btn.setText(tl(label))
            btn.setCheckable(False)
            btn.setToolTip(action_tooltips.get(key, tl(label)))
            btn.setAccessibleName(action_accessible.get(key, tl(label)))
            _style_rail_button(btn, t.surface_card, idle_ink, t.surface_hover)

        self._settings_btn.setText(tl("Options"))
        self._settings_btn.setToolTip(tl("Open Settings"))
        self._settings_btn.setAccessibleName(tl("Options"))
        self._about_btn.setText(tl("About"))
        self._about_btn.setToolTip(tl("About SolidWriting"))
        self._about_btn.setAccessibleName(tl("About SolidWriting"))
        self._back_btn.setText("")
        self._back_btn.setToolTip(tl("Return to the document"))
        self._back_btn.setAccessibleName(tl("Back to document"))
        self._about_btn.setChecked(self._active_page == "about")
        for rail_btn, is_active in (
            (self._back_btn, False),
            (self._settings_btn, self._active_page == "options"),
            (self._about_btn, self._active_page == "about"),
        ):
            ground = active_bg if is_active else t.surface_card
            ink = active_ink if is_active else idle_ink
            hover_bg = active_bg if is_active else t.surface_hover
            _style_rail_button(rail_btn, ground, ink, hover_bg, active=is_active)

    def apply_theme(self, theme: ThemeName) -> None:
        self._theme = theme
        t = tokens_for(theme)
        rail_bg = t.surface_rail
        saved_scroll = self._scroll.verticalScrollBar().value()
        saved_rail_scroll = self._rail_scroll.horizontalScrollBar().value()
        disable_updates = (
            not self.testAttribute(Qt.WidgetAttribute.WA_UpdatesDisabled)
            and self.updatesEnabled()
        )
        self._preserving_rail_scroll = True
        if disable_updates:
            self.setUpdatesEnabled(False)
        try:
            self.setPalette(build_palette(theme))
            self._rail.setPalette(palette_with(theme, {QPalette.ColorRole.Window: rail_bg}))
            self._rail_div.setPalette(
                palette_with(theme, {QPalette.ColorRole.Window: t.border_subtle})
            )
            self._rebuild_pages()
            self.select_page(self._active_page)
            from solidwriting.ui.settings_window import SettingsWindow

            if isinstance(self._options_page, SettingsWindow):
                self._options_page.apply_theme(theme)
            from solidwriting.ui.backstage_print import PrintPreview
            from solidwriting.ui.backstage_recover import RecoverPage

            for page in self._live_pages.values():
                if isinstance(page, PrintPreview):
                    page.apply_theme(theme)
                elif isinstance(page, RecoverPage):
                    page.apply_theme(theme)
            pin_text_ink_deep(self, theme=theme)
            refresh_icons_deep(self)
            back_pix = _svg_pixmap(ICONS["undo"], 16, ink=t.ink_primary)
            if back_pix is not None:
                self._back_btn.setIcon(back_pix)
                self._back_btn.setIconSize(QSize(16, 16))
            if self._autosave_switch is not None:
                self._autosave_switch.set_theme(theme)
            self._style_nav_buttons()
            sbar = self._scroll.verticalScrollBar()
            sbar.setValue(max(sbar.minimum(), min(sbar.maximum(), saved_scroll)))
            rbar = self._rail_scroll.horizontalScrollBar()
            rbar.setValue(max(rbar.minimum(), min(rbar.maximum(), saved_rail_scroll)))
            if self._compact_rail:
                active_ctrl = (
                    self._settings_btn
                    if self._active_page == "options"
                    else (
                        self._about_btn
                        if self._active_page == "about"
                        else self._nav_buttons.get(self._active_page)
                    )
                )
                if active_ctrl is not None and self._active_page != "home":
                    self._rail_scroll.ensureWidgetVisible(active_ctrl, 24, 0)
        finally:
            self._preserving_rail_scroll = False
            if disable_updates:
                self.setUpdatesEnabled(True)

    def retranslate(self) -> None:
        """Retranslate every Backstage page while keeping the active page and filters."""
        from solidwriting.ui.settings_window import SettingsWindow

        active = self._active_page
        home_query = self._filter_input.text() if self._filter_input is not None else ""
        open_query = self._open_filter.text() if self._open_filter is not None else ""
        scroll_value = self._scroll.verticalScrollBar().value()
        had_options = self._options_page is not None
        opt_search = ""
        opt_group = -1
        if isinstance(self._options_page, SettingsWindow):
            opt_search = self._options_page.search_input.text()
            opt_group = self._options_page._content.currentIndex()
        if self._options_page is not None:
            old = self._options_page
            self._stack.removeWidget(old)
            old.setParent(None)
            old.deleteLater()
            self._options_page = None
            self._pages.pop("options", None)
        self._rebuild_pages()
        if had_options and self._opts.build_options_page is not None:
            options_page = self._opts.build_options_page()
            if options_page is not None:
                self._options_page = options_page
                self._pages["options"] = options_page
                self._stack.addWidget(options_page)
                apply = getattr(options_page, "apply_theme", None)
                if callable(apply):
                    apply(self._theme)
                if isinstance(options_page, SettingsWindow):
                    if opt_search:
                        options_page.search_input.setText(opt_search)
                    if 0 <= opt_group < len(options_page._content_pages):
                        options_page._select_group(opt_group)
        if self._filter_input is not None:
            self._filter_input.setText(home_query)
        if self._open_filter is not None:
            self._open_filter.setText(open_query)
        self.select_page(active if active in self._pages else "home")
        self._scroll.verticalScrollBar().setValue(scroll_value)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt API
        key = event.key()
        if key in (Qt.Key.Key_Escape, Qt.Key.Key_Back):
            self._opts.on_back()
            event.accept()
            return
        mods = event.modifiers()
        if (
            self._active_page == "print"
            and mods & Qt.KeyboardModifier.ControlModifier
            and "print" in self._live_pages
        ):
            from solidwriting.ui.backstage_print import PrintPreview

            page = self._live_pages["print"]
            if isinstance(page, PrintPreview):
                if key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
                    page.zoom_in()
                    event.accept()
                    return
                if key == Qt.Key.Key_Minus:
                    page.zoom_out()
                    event.accept()
                    return
                if key == Qt.Key.Key_0:
                    page.reset_zoom()
                    event.accept()
                    return
        if (
            self._active_page == "print"
            and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            and not (
                mods
                & (
                    Qt.KeyboardModifier.ControlModifier
                    | Qt.KeyboardModifier.AltModifier
                    | Qt.KeyboardModifier.MetaModifier
                    | Qt.KeyboardModifier.ShiftModifier
                )
            )
        ):
            focus = QApplication.focusWidget()
            editing = isinstance(focus, (QLineEdit, QAbstractSpinBox, QComboBox))
            if not (editing and focus is not None and self.isAncestorOf(focus)):
                print_page = self._pages.get("print")
                if isinstance(print_page, QWidget):
                    submit = print_page.findChild(QPushButton, "sw-print-submit")
                    if submit is not None:
                        if submit.isEnabled():
                            submit.click()
                            event.accept()
                            return
                    else:
                        printer = getattr(print_page, "print_document", None)
                        if callable(printer):
                            printer()
                            event.accept()
                            return
        super().keyPressEvent(event)

    def set_platform_profile(self, profile: PlatformProfile | str) -> None:
        """Apply a platform profile to the backstage layout independently of width."""
        self._platform_profile = resolve_platform_profile(profile)
        self._apply_backstage_columns(force=True)
        self._sync_compact_rail()

    def _apply_backstage_columns(self, *, force: bool = False) -> None:
        del force
        self._reflow_template_grid()
        self._reflow_info_stats()
        self._reflow_export_grid()
        self._update_stack_size()

    def _sync_new_filter_layout(self, compact: bool) -> None:
        """Wrap the search, Open template and Refresh row on narrow phones."""
        layout = self._new_tools_layout
        if layout is None:
            return
        width = self.width()
        stack = compact and (width <= 0 or width < 600)
        layout.setDirection(
            QBoxLayout.Direction.TopToBottom if stack else QBoxLayout.Direction.LeftToRight
        )
        layout.setSpacing(SPACE_SM)
        for button in (self._new_browse_btn, self._new_refresh_btn):
            if button is not None:
                button.setSizePolicy(
                    QSizePolicy.Policy.Expanding if stack else QSizePolicy.Policy.Minimum,
                    QSizePolicy.Policy.Fixed,
                )

    def _sync_compact_rail(self) -> None:
        state = classify_viewport(
            self.width() or 1024,
            self.height() or 720,
            platform_profile=self._platform_profile,
        )
        want_compact = state.is_mobile_platform or state.viewport_class.startswith(
            ("phone_", "tablet_")
        )
        pad_x = 28
        for lay in self._page_shells:
            if want_compact:
                lay.setContentsMargins(14, 10, 14, 12)
                lay.setSpacing(SPACE_SM)
            else:
                lay.setContentsMargins(pad_x, 18, pad_x, 18)
                lay.setSpacing(SPACE_MD)
        self._sync_new_filter_layout(want_compact)
        sb_desktop = scrollbar_stylesheet(self._theme)
        self._rail_scroll.horizontalScrollBar().setStyleSheet(
            _compact_rail_scrollbar_qss(self._theme) if want_compact else sb_desktop
        )
        self._rail_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
            if want_compact
            else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        if self._recent_list is not None:
            self._recent_list.setMinimumHeight(96 if want_compact else 180)
            self._recent_list.setVerticalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAsNeeded
            )
            self._recent_list.verticalScrollBar().setStyleSheet(
                _compact_rail_scrollbar_qss(self._theme) if want_compact else sb_desktop
            )
        if self._open_list is not None:
            self._open_list.setVerticalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAsNeeded
            )
            self._open_list.verticalScrollBar().setStyleSheet(
                _compact_rail_scrollbar_qss(self._theme) if want_compact else sb_desktop
            )
        for slider in self._template_sliders:
            slider.set_compact(want_compact)
        self._scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self._scroll.verticalScrollBar().setStyleSheet(
            _compact_rail_scrollbar_qss(self._theme) if want_compact else sb_desktop
        )
        if self._open_sel_btn is not None:
            if self._open_sel_btn.text() != tl("Open"):
                self._open_sel_btn.setText(tl("Open"))
        touch_height = 44 if want_compact else 30
        for action_button in (
            self._pin_btn,
            self._remove_btn,
            self._clear_btn,
            self._open_sel_btn,
            self._open_remove_btn,
            self._open_clear_btn,
        ):
            if action_button is not None:
                action_button.setMinimumHeight(touch_height)
        if self._open_btn is not None:
            self._open_btn.setMinimumHeight(44 if want_compact else 32)
        if self._about_page is not None:
            set_compact = getattr(self._about_page, "set_compact", None)
            if callable(set_compact):
                set_compact(want_compact)
        if want_compact != self._compact_rail:
            self._compact_rail = want_compact
            self._brand_title.setVisible(not want_compact)
            self._back_btn.setVisible(True)
            self._brand_icon.setVisible(True)
            if self._mobile_home_back is not None:
                self._mobile_home_back.setVisible(
                    want_compact and self._document_available()
                )
            for back_btn in self._compact_page_backs:
                back_btn.setVisible(want_compact)
            for _key, nav_btn in self._nav_buttons.items():
                nav_btn.setVisible(True)
            self._brand_lay.setContentsMargins(
                6, 0, 4 if want_compact else 6, 0 if want_compact else 4
            )
            self._brand_lay.setAlignment(
                Qt.AlignmentFlag.AlignCenter if not want_compact else Qt.AlignmentFlag.AlignVCenter
            )
            if want_compact:
                self._root_layout.setDirection(QBoxLayout.Direction.TopToBottom)
                self._rail_layout.setDirection(QBoxLayout.Direction.LeftToRight)
                self._rail.setMinimumWidth(0)
                self._rail.setMaximumWidth(16777215)
                self._rail.setFixedHeight(46)
                self._rail_scroll.setMinimumWidth(0)
                self._rail_scroll.setMaximumWidth(16777215)
                self._rail_scroll.setFixedHeight(54)
                self._rail_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
                self._rail_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
                self._rail_layout.setContentsMargins(SPACE_SM, 3, SPACE_SM, 3)
                self._rail_div.setVisible(False)
            else:
                self._root_layout.setDirection(QBoxLayout.Direction.LeftToRight)
                self._rail_layout.setDirection(QBoxLayout.Direction.TopToBottom)
                self._rail.setMinimumHeight(0)
                self._rail.setMaximumHeight(16777215)
                self._rail.setFixedWidth(216)
                self._rail_scroll.setMinimumHeight(0)
                self._rail_scroll.setMaximumHeight(16777215)
                self._rail_scroll.setFixedWidth(216)
                self._rail_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
                self._rail_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
                self._rail_layout.setContentsMargins(SPACE_MD, SPACE_LG, SPACE_MD, SPACE_LG)
                self._rail_div.setVisible(True)
        self._update_stack_size()
        if want_compact and not getattr(self, "_preserving_rail_scroll", False):
            self._rail_scroller.finish_animation()
            self._rail_scroll.horizontalScrollBar().setValue(0)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        self._apply_backstage_columns()
        self._sync_compact_rail()
        self._reflow_template_grid()
        self._reflow_info_stats()
        self._reflow_export_grid()
        self._sync_document_actions()
        self._rail_scroller.finish_animation()
        self._rail_scroll.horizontalScrollBar().setValue(0)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt API
        self._apply_backstage_columns()
        self._sync_compact_rail()
        self._reflow_template_grid()
        self._reflow_info_stats()
        self._reflow_export_grid()
        super().resizeEvent(event)
