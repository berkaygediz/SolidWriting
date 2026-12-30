# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Split-pane print controls and a virtualized preview of the output pages."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from math import ceil, hypot, sqrt
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

import shiboken6
from PySide6.QtCore import (
    QAbstractListModel,
    QEasingCurve,
    QEvent,
    QMarginsF,
    QModelIndex,
    QPersistentModelIndex,
    QRect,
    QRectF,
    QSize,
    QSizeF,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PySide6.QtGui import (
    QColor,
    QImage,
    QKeyEvent,
    QKeySequence,
    QNativeGestureEvent,
    QPageLayout,
    QPageSize,
    QPainter,
    QPalette,
    QPdfWriter,
    QPen,
    QShortcut,
    QStandardItem,
    QStandardItemModel,
    QTouchEvent,
    QWheelEvent,
)
from PySide6.QtPrintSupport import QPrinter, QPrinterInfo
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from solidwriting.layout.layout_tree import Page
from solidwriting.ui.i18n import tl
from solidwriting.ui.image_registry import resolve_image_scaled
from solidwriting.ui.layout_status import LayoutSnapshot
from solidwriting.ui.mobile_sheet import install_touch_scroll
from solidwriting.ui.native_theme import (
    ThemeName,
    build_palette,
    palette_with,
    pin_text_ink_deep,
    scrollbar_stylesheet,
)
from solidwriting.ui.qt_canvas import QPainterPaintSurface
from solidwriting.ui.renderer import (
    EMPTY_REVIEW_DECOS,
    PaintInputs,
    ReviewDecorations,
    paint_page,
)
from solidwriting.ui.theme import DEFAULT_THEME
from solidwriting.ui.ui_tokens import (
    BTN_H,
    RADIUS_SM,
    SPACE_XS,
    style_primary_button,
    tokens_for,
)

_TITLE_BAND_H = 26
_BOTTOM_PAD = 18
_SIDE_PAD = 16
_DEFAULT_RATIO = 1.294
_PAPER_THEME = replace(DEFAULT_THEME, screen_paper="#ffffff", screen_paper_ink=None)
_PAPER_SIZE_CHOICES: tuple[tuple[str, QPageSize.PageSizeId], ...] = (
    ("Letter", QPageSize.PageSizeId.Letter),
    ("A4", QPageSize.PageSizeId.A4),
    ("Legal", QPageSize.PageSizeId.Legal),
    ("A5", QPageSize.PageSizeId.A5),
)
_PAPER_SIZE_IDS: dict[str, QPageSize.PageSizeId] = dict(_PAPER_SIZE_CHOICES)
_PAGES_PER_SHEET_CHOICES: tuple[int, ...] = (1, 2, 4, 6, 9, 16)


def selected_pages(expression: str, count: int) -> tuple[int, ...]:
    """Parse one-based page ranges in the order they will be printed."""
    if not expression.strip():
        return tuple(range(count))
    pages: dict[int, None] = {}
    for term in expression.split(","):
        low, separator, high = term.strip().partition("-")
        try:
            start = int(low)
            end = int(high) if separator else start
        except ValueError as error:
            raise ValueError("Use page numbers or ranges such as 1, 3-5.") from error
        if not 1 <= start <= end <= count:
            raise ValueError(f"Enter a range between pages 1 and {count}.")
        pages.update(dict.fromkeys(range(start - 1, end)))
    return tuple(pages)


@dataclass(frozen=True, slots=True)
class PrinterChoice:
    """One entry in the printer picker."""

    name: str
    label: str
    is_default: bool = False
    is_pdf_fallback: bool = False


@dataclass(frozen=True, slots=True)
class PrinterCapabilities:
    """Native options a print backend reports for one printer."""

    duplex_modes: frozenset[QPrinter.DuplexMode]
    color_modes: frozenset[QPrinter.ColorMode]
    default_page_size: QPageSize | None = None
    page_size_ids: frozenset[QPageSize.PageSizeId] = frozenset()
    properties_available: bool = False


@dataclass(frozen=True, slots=True)
class _PaperInfo:
    """Resolved paper size, orientation and sheet aspect ratio."""

    page_size: QPageSize
    landscape: bool
    points: tuple[float, float]

    @property
    def ratio(self) -> float:
        return self.points[1] / max(1.0, self.points[0])


def available_printer_choices() -> tuple[PrinterChoice, ...]:
    """List installed printers, default first, or a PDF fallback with none."""
    try:
        default_name = QPrinterInfo.defaultPrinterName() or ""
        printers = list(QPrinterInfo.availablePrinters())
    except Exception:  # noqa: BLE001 - platform print backend unavailable
        default_name = ""
        printers = []
    choices: list[PrinterChoice] = []
    seen: set[str] = set()
    for info in printers:
        try:
            name = info.printerName()
            if not name or name in seen:
                continue
            is_default = bool(info.isDefault()) or name == default_name
        except Exception:  # noqa: BLE001 - skip one broken printer entry
            continue
        seen.add(name)
        label = f"{name} (default)" if is_default else name
        choices.append(PrinterChoice(name=name, label=label, is_default=is_default))
    if not choices:
        return (
            PrinterChoice(
                name="",
                label=tl("Save as PDF (default)"),
                is_default=True,
                is_pdf_fallback=True,
            ),
        )
    if not any(choice.is_default for choice in choices):
        first = choices[0]
        choices[0] = replace(first, label=f"{first.name} (default)", is_default=True)
    choices.sort(key=lambda choice: (not choice.is_default, choice.name.casefold()))
    return tuple(choices)


def probe_printer_capabilities(name: str) -> PrinterCapabilities | None:
    """Query duplex, color and paper capabilities for ``name`` safely."""
    app = QApplication.instance()
    if isinstance(app, QApplication) and app.platformName() == "offscreen":
        # The offscreen platform has no native print backend; callers fall
        # back to conservative one-sided/no-properties capabilities.
        return None
    if not name:
        return PrinterCapabilities(
            duplex_modes=frozenset({QPrinter.DuplexMode.DuplexNone}),
            color_modes=frozenset(
                {QPrinter.ColorMode.Color, QPrinter.ColorMode.GrayScale}
            ),
            default_page_size=None,
            page_size_ids=frozenset(),
            properties_available=False,
        )
    info: QPrinterInfo | None = None
    try:
        for candidate in QPrinterInfo.availablePrinters():
            if candidate.printerName() == name:
                info = candidate
                break
        if info is None:
            default = QPrinterInfo.defaultPrinter()
            if not default.isNull() and default.printerName() == name:
                info = default
    except Exception:  # noqa: BLE001 - platform backend cannot enumerate
        info = None
    if info is None:
        return None
    try:
        duplex = frozenset(info.supportedDuplexModes())
    except Exception:  # noqa: BLE001 - fall back to one-sided only
        duplex = frozenset({QPrinter.DuplexMode.DuplexNone})
    if not duplex:
        duplex = frozenset({QPrinter.DuplexMode.DuplexNone})
    try:
        colors = frozenset(info.supportedColorModes())
    except Exception:  # noqa: BLE001 - assume color only
        colors = frozenset({QPrinter.ColorMode.Color})
    if not colors:
        colors = frozenset({QPrinter.ColorMode.Color})
    default_size: QPageSize | None = None
    try:
        candidate_size = info.defaultPageSize()
        if candidate_size.isValid():
            default_size = candidate_size
    except Exception:  # noqa: BLE001 - no default paper reported
        default_size = None
    page_ids: set[QPageSize.PageSizeId] = set()
    try:
        for size in info.supportedPageSizes():
            size_id = size.id()
            if size_id != QPageSize.PageSizeId.Custom:
                page_ids.add(size_id)
    except Exception:  # noqa: BLE001 - paper list optional
        pass
    return PrinterCapabilities(
        duplex_modes=duplex,
        color_modes=colors,
        default_page_size=default_size,
        page_size_ids=frozenset(page_ids),
        properties_available=True,
    )


def _grid_shape(slots: int, *, landscape: bool = False) -> tuple[int, int]:
    """Columns and rows for an ``slots``-up imposition."""
    if slots <= 1:
        return 1, 1
    if slots == 2:
        return (2, 1) if landscape else (1, 2)
    if slots == 4:
        return 2, 2
    if slots == 6:
        return (3, 2) if landscape else (2, 3)
    if slots == 9:
        return 3, 3
    if slots == 16:
        return 4, 4
    columns = max(1, ceil(sqrt(slots)))
    return columns, max(1, ceil(slots / columns))


def _print_job_sheets(
    sheets: Sequence[tuple[Page, ...]], copies: int, collate: bool
) -> tuple[tuple[Page, ...], ...]:
    """Expand sheets for copies, honoring collated or uncollated order."""
    if copies <= 1:
        return tuple(sheets)
    if collate:
        return tuple(sheet for _copy in range(copies) for sheet in sheets)
    return tuple(sheet for sheet in sheets for _copy in range(copies))


def _page_image(
    page: Page,
    width: int,
    height: int,
    backgrounds: bool,
    *,
    review: ReviewDecorations = EMPTY_REVIEW_DECOS,
) -> QImage:
    safe_w = max(1, width)
    safe_h = max(1, height)
    scale = min(safe_w / page.width_px, safe_h / page.height_px)
    image = QImage(
        max(1, round(page.width_px * scale)),
        max(1, round(page.height_px * scale)),
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    image.fill(QColor("white"))
    surface = QPainterPaintSurface(image)
    try:
        paint_page(
            surface,
            page if backgrounds else replace(page, page_color_hex=None),
            PaintInputs(
                theme=_PAPER_THEME,
                scale=scale,
                image_resolver=lambda src: resolve_image_scaled(
                    src, max(1, round(width)), max(1, round(height))
                ),
                review=review,
            ),
        )
    finally:
        surface.end()
    return image


def _sheet_image(
    pages: Sequence[Page],
    width: int,
    height: int,
    slots: int,
    backgrounds: bool,
    *,
    review: ReviewDecorations = EMPTY_REVIEW_DECOS,
    grayscale: bool = False,
    scale_mode: str = "fit",
    paper_points: tuple[float, float] | None = None,
) -> QImage:
    safe_w = max(1, width)
    safe_h = max(1, height)
    sheet = QImage(safe_w, safe_h, QImage.Format.Format_RGB32)
    sheet.fill(QColor("white"))
    columns, rows = _grid_shape(slots, landscape=safe_w > safe_h)
    cell_width = max(1, safe_w // columns)
    cell_height = max(1, safe_h // rows)
    painter = QPainter(sheet)
    try:
        for index, page in enumerate(pages):
            cell = QRect(
                index % columns * cell_width,
                index // columns * cell_height,
                cell_width,
                cell_height,
            )
            fit_scale = min(cell_width / page.width_px, cell_height / page.height_px)
            final_scale = fit_scale
            if slots == 1 and scale_mode in ("none", "shrink") and paper_points:
                paper_w, paper_h = paper_points
                if paper_w > 0 and paper_h > 0:
                    natural_scale = min(
                        0.75 * safe_w / paper_w, 0.75 * safe_h / paper_h
                    )
                    if scale_mode == "none":
                        final_scale = natural_scale
                    else:
                        final_scale = min(fit_scale, natural_scale)
            target_w = max(1, round(page.width_px * final_scale))
            target_h = max(1, round(page.height_px * final_scale))
            image = _page_image(
                page, target_w, target_h, backgrounds, review=review
            )
            x = cell.x() + (cell.width() - image.width()) // 2
            y = cell.y() + (cell.height() - image.height()) // 2
            painter.save()
            painter.setClipRect(cell)
            painter.drawImage(x, y, image)
            painter.restore()
    finally:
        painter.end()
    if grayscale:
        sheet = sheet.convertToFormat(QImage.Format.Format_Grayscale8)
    return sheet


class _SheetList(QAbstractListModel):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.sheets: tuple[tuple[Page, ...], ...] = ()

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex | None = None) -> int:  # noqa: N802
        return 0 if parent is not None and parent.isValid() else len(self.sheets)

    def data(
        self, index: QModelIndex | QPersistentModelIndex, role: int = Qt.ItemDataRole.DisplayRole
    ) -> str | None:
        if index.isValid() and role == Qt.ItemDataRole.DisplayRole:
            return str(index.row() + 1)
        if index.isValid() and role == Qt.ItemDataRole.ToolTipRole:
            return f"Page {index.row() + 1}"
        return None

    def reset_sheets(self, sheets: tuple[tuple[Page, ...], ...]) -> None:
        self.beginResetModel()
        self.sheets = sheets
        self.endResetModel()


class _SheetDelegate(QStyledItemDelegate):
    def __init__(self, panel: PrintPreview, parent: QListView) -> None:
        super().__init__(parent)
        self.panel = panel
        self.cache: OrderedDict[tuple[object, ...], QImage] = OrderedDict()

    def sizeHint(  # noqa: N802
        self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex
    ) -> QSize:
        del option, index
        return self.panel.sheet_size() + QSize(2 * _SIDE_PAD, _TITLE_BAND_H + _BOTTOM_PAD)

    def label_rect(self, cell: QRect) -> QRect:
        """Cell-local rect of the concise page label above the paper."""
        return QRect(cell.x() + _SIDE_PAD, cell.y() + 4, 140, 18)

    def image_rect(self, cell: QRect, size: QSize) -> QRect:
        """Cell-local rect of the bounded paper sheet below the page label."""
        x = cell.x() + max(_SIDE_PAD, (cell.width() - size.width()) // 2)
        y = cell.y() + _TITLE_BAND_H
        return QRect(x, y, size.width(), size.height())

    def paint(
        self, painter: QPainter, option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        model = index.model()
        if not isinstance(model, _SheetList) or not index.isValid():
            return
        size = self.panel.sheet_size()
        row = index.row()
        theme = self.panel._theme
        t = tokens_for(theme)
        painter.save()
        painter.fillRect(option.rect, QColor(t.surface_subtle))
        key: tuple[object, ...] = (
            row,
            size.width(),
            size.height(),
            self.panel.pages_per_sheet(),
            self.panel.backgrounds(),
            self.panel.grayscale_preview(),
            self.panel.markup_enabled(),
            self.panel.scale_mode(),
            self.panel.preview_paper_points(),
        )
        image = self.cache.get(key)
        if image is None and self.panel._zoom_preview_active:
            # Stage 1 smooth zoom/pinch: scale an existing cached bitmap for this
            # sheet row instead of blocking the UI thread with synchronous raster.
            for cached_key, cached_img in reversed(self.cache.items()):
                if cached_key[0] == row and cached_key[3:] == key[3:]:
                    image = cached_img
                    break
        if image is None:
            image = _sheet_image(
                model.sheets[row],
                size.width(),
                size.height(),
                self.panel.pages_per_sheet(),
                self.panel.backgrounds(),
                review=self.panel.markup_review(),
                grayscale=self.panel.grayscale_preview(),
                scale_mode=self.panel.scale_mode(),
                paper_points=self.panel.preview_paper_points(),
            )
            self.cache[key] = image
            if len(self.cache) > 24:
                self.cache.popitem(last=False)
        elif key in self.cache:
            self.cache.move_to_end(key)
        image_rect = self.image_rect(option.rect, size)
        if theme != "high_contrast":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 52))
            painter.drawRoundedRect(QRectF(image_rect).translated(2.0, 3.0), 3.0, 3.0)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawImage(image_rect, image)
        border = QColor(t.border_subtle if theme == "high_contrast" else t.border_strong)
        painter.setPen(QPen(border, 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(QRectF(image_rect).adjusted(0.5, 0.5, -0.5, -0.5))

        label_rect = self.label_rect(option.rect)
        label_rect.moveLeft(image_rect.x())
        font = painter.font()
        font.setPixelSize(12)
        font.setWeight(font.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(t.ink_secondary))
        painter.drawText(
            label_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            tl("Page {number}").format(number=row + 1),
        )
        painter.restore()


def _style_zoom_button(button: QPushButton, theme: ThemeName) -> None:
    t = tokens_for(theme)
    button.setStyleSheet(
        f"QPushButton {{ background: {t.surface_card}; color: {t.ink_primary}; "
        f"border: 1px solid {t.border_strong}; border-radius: {RADIUS_SM}px; "
        "padding: 2px 8px; font-weight: 600; }"
        f"QPushButton:hover {{ background: {t.surface_hover}; }}"
        f"QPushButton:disabled {{ color: {t.disabled_ink}; "
        f"background: {t.surface_subtle}; border-color: {t.border_subtle}; }}"
    )


class PrintPreview(QWidget):
    def __init__(
        self,
        pages: Callable[[], Sequence[Page] | None],
        backgrounds: Callable[[], bool],
        *,
        layout_status: Callable[[], LayoutSnapshot] | None = None,
        current_page: Callable[[], int | None] | None = None,
        selection_range: Callable[[], tuple[int, int] | None] | None = None,
        document_title: Callable[[], str] | None = None,
        markup_decorations: Callable[[], ReviewDecorations] | None = None,
        theme: ThemeName = "light",
    ) -> None:
        super().__init__()
        self._get_pages = pages
        self._layout_status = layout_status
        self._current_page = current_page
        self._selection_range = selection_range
        self._document_title = document_title
        self._markup_decorations = markup_decorations
        self.backgrounds = backgrounds
        self._size_ratio = _DEFAULT_RATIO
        self._preview_paper_points: tuple[float, float] | None = None
        self._auto_fit = True
        self._setting_zoom = False
        self._status_error = False
        self._theme: ThemeName = "light"
        self._syncing_pages = False
        self._capabilities: PrinterCapabilities | None = None
        self._properties_dialog: Any = None
        self._selected_count = 0
        self._total_count = 0
        self._sheets_count = 0
        self._preview_ready = False
        self.setObjectName("sw-backstage-print")
        self.setAutoFillBackground(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumWidth(0)

        root = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(18)
        self._root_layout = root
        controls = QVBoxLayout()
        controls.setSpacing(10)
        self._controls_layout = controls
        title = QLabel(tl("Print"))
        self._title = title
        header = title.font()
        header.setPointSize(18)
        header.setBold(True)
        title.setFont(header)
        title.setWordWrap(True)
        title.setMinimumWidth(0)
        controls.addWidget(title)
        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
        self._form = form

        printer_row = QWidget(self)
        printer_row.setObjectName("sw-print-printer-row")
        printer_row.setMinimumWidth(0)
        printer_lay = QBoxLayout(QBoxLayout.Direction.TopToBottom, printer_row)
        printer_lay.setContentsMargins(0, 0, 0, 0)
        printer_lay.setSpacing(4)
        self.printer = QComboBox(printer_row)
        self.printer.setObjectName("sw-print-printer")
        self.printer.setAccessibleName(tl("Printer"))
        self.printer.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.printer.setMinimumContentsLength(10)
        self.printer.setMinimumWidth(0)
        self.printer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        printer_btns = QHBoxLayout()
        printer_btns.setContentsMargins(0, 0, 0, 0)
        printer_btns.setSpacing(6)
        self.refresh_printers_button = QPushButton(tl("Refresh"), printer_row)
        self.refresh_printers_button.setObjectName("sw-print-refresh-printers")
        self.refresh_printers_button.setAccessibleName(tl("Refresh printers"))
        self.refresh_printers_button.setToolTip(tl("Refresh the list of available printers."))
        self.refresh_printers_button.setMinimumWidth(0)
        self.refresh_printers_button.setMinimumHeight(28)
        self.refresh_printers_button.clicked.connect(lambda _c=False: self.refresh_printers())
        self.properties_button = QPushButton(tl("Properties..."), printer_row)
        self.properties_button.setObjectName("sw-print-properties")
        self.properties_button.setAccessibleName(tl("Printer properties"))
        self.properties_button.setToolTip(tl("Open the system printer properties and options."))
        self.properties_button.setMinimumWidth(0)
        self.properties_button.setMinimumHeight(28)
        self.properties_button.clicked.connect(lambda _c=False: self.open_printer_properties())
        printer_btns.addWidget(self.refresh_printers_button, 1)
        printer_btns.addWidget(self.properties_button, 1)
        printer_lay.addWidget(self.printer)
        printer_lay.addLayout(printer_btns)
        self._printer_row = printer_row
        self._printer_layout = printer_lay

        self.pages_mode = QComboBox(self)
        self.pages_mode.setObjectName("sw-print-pages-mode")
        self.pages_mode.setAccessibleName(tl("Page selection"))
        self.pages_mode.setMinimumWidth(0)
        self.pages_mode.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.pages_mode.setMinimumContentsLength(8)
        self._pages_model = QStandardItemModel(self.pages_mode)
        for label, key in (
            ("All pages", "all"),
            ("Current page", "current"),
            ("Selection", "selection"),
            ("Custom range", "range"),
        ):
            item = QStandardItem(tl(label))
            item.setData(key, Qt.ItemDataRole.UserRole)
            item.setEnabled(True)
            self._pages_model.appendRow(item)
        self.pages_mode.setModel(self._pages_model)
        self._page_mode_keys = ("all", "current", "selection", "range")

        self.range = QLineEdit(self)
        self.range.setObjectName("sw-print-range")
        self.range.setPlaceholderText(tl("All pages"))
        self.range.setClearButtonEnabled(True)
        self.range.setAccessibleName(tl("Pages and ranges"))
        self.range.setToolTip(tl("Custom range: page numbers or ranges such as 1, 3-5."))
        self.range.setMinimumWidth(0)

        self.parity = QComboBox(self)
        self.parity.setObjectName("sw-print-parity")
        self.parity.setAccessibleName(tl("Page parity"))
        self.parity.setMinimumWidth(0)
        for label, key in (
            ("All pages", "all"),
            ("Odd pages", "odd"),
            ("Even pages", "even"),
        ):
            self.parity.addItem(tl(label), key)
        self.parity.setToolTip(tl("Print all pages, or only odd or even numbered pages."))

        self.copies = QSpinBox(self)
        self.copies.setObjectName("sw-print-copies")
        self.copies.setRange(1, 99)
        self.copies.setValue(1)
        self.copies.setAccessibleName(tl("Copies"))
        self.copies.setToolTip(tl("Number of copies to print."))
        self.copies.setMinimumWidth(0)
        self.collate = QCheckBox(tl("Collate"), self)
        self.collate.setObjectName("sw-print-collate")
        self.collate.setAccessibleName(tl("Collate"))
        self.collate.setChecked(True)
        self.collate.setToolTip(tl("Print copies in page order (collated)."))
        copies_row = QWidget(self)
        copies_row.setObjectName("sw-print-copies-row")
        copies_row.setMinimumWidth(0)
        copies_lay = QHBoxLayout(copies_row)
        copies_lay.setContentsMargins(0, 0, 0, 0)
        copies_lay.setSpacing(8)
        copies_lay.addWidget(self.copies, 1)
        copies_lay.addWidget(self.collate, 0)

        self.duplex = QComboBox(self)
        self.duplex.setObjectName("sw-print-duplex")
        self.duplex.setAccessibleName(tl("Two-sided"))
        self.duplex.setMinimumWidth(0)
        self.duplex.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.duplex.setMinimumContentsLength(8)
        self._duplex_model = QStandardItemModel(self.duplex)
        self.duplex.setModel(self._duplex_model)

        self.orientation = QComboBox(self)
        self.orientation.setObjectName("sw-print-orientation")
        self.orientation.setAccessibleName(tl("Orientation"))
        self.orientation.setMinimumWidth(0)
        self.orientation.setToolTip(tl("Auto uses the document page orientation."))
        for label, key in (
            ("Auto", "auto"),
            ("Portrait", "portrait"),
            ("Landscape", "landscape"),
        ):
            self.orientation.addItem(tl(label), key)

        self.n_up = QComboBox(self)
        self.n_up.setObjectName("sw-print-pages-per-sheet")
        self.n_up.setAccessibleName(tl("Pages per sheet"))
        self.n_up.setToolTip(tl("Number of document pages printed on each sheet."))
        self.n_up.setMinimumWidth(0)
        for value in _PAGES_PER_SHEET_CHOICES:
            self.n_up.addItem(str(value), value)

        self.scale = QComboBox(self)
        self.scale.setObjectName("sw-print-scale")
        self.scale.setAccessibleName(tl("Scale to paper size"))
        self.scale.setToolTip(tl("Scale the document to fit a paper size or page."))
        self.scale.setMinimumWidth(0)
        self.scale.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.scale.setMinimumContentsLength(8)

        self.zoom = QSpinBox(self)
        self.zoom.setObjectName("sw-print-zoom")
        self.zoom.setRange(25, 150)
        self.zoom.setSingleStep(10)
        self.zoom.setValue(70)
        self.zoom.setSuffix("%")
        self.zoom.setAccessibleName(tl("Preview zoom"))
        self.zoom.setMinimumWidth(0)
        zoom_row = QWidget(self)
        zoom_row.setObjectName("sw-print-zoom-row")
        zoom_row.setMinimumWidth(0)
        zoom_lay = QHBoxLayout(zoom_row)
        zoom_lay.setContentsMargins(0, 0, 0, 0)
        zoom_lay.setSpacing(SPACE_XS)
        self.zoom_out_btn = QPushButton("\u2212", zoom_row)
        self.zoom_out_btn.setObjectName("sw-print-zoom-out")
        self.zoom_out_btn.setToolTip(tl("Zoom out (Ctrl+-)"))
        self.zoom_out_btn.setAccessibleName(tl("Zoom out"))
        self.zoom_out_btn.setFixedSize(30, 30)
        self.zoom_in_btn = QPushButton("+", zoom_row)
        self.zoom_in_btn.setObjectName("sw-print-zoom-in")
        self.zoom_in_btn.setToolTip(tl("Zoom in (Ctrl++)"))
        self.zoom_in_btn.setAccessibleName(tl("Zoom in"))
        self.zoom_in_btn.setFixedSize(30, 30)
        self.zoom_fit_btn = QPushButton(tl("Fit"), zoom_row)
        self.zoom_fit_btn.setObjectName("sw-print-zoom-fit")
        self.zoom_fit_btn.setToolTip(tl("Fit page to preview width"))
        self.zoom_fit_btn.setAccessibleName(tl("Fit to width"))
        self.zoom_fit_btn.setMinimumHeight(30)
        zoom_lay.addWidget(self.zoom_out_btn)
        zoom_lay.addWidget(self.zoom, 1)
        zoom_lay.addWidget(self.zoom_in_btn)
        zoom_lay.addWidget(self.zoom_fit_btn)
        self._zoom_buttons = (self.zoom_out_btn, self.zoom_in_btn, self.zoom_fit_btn)

        self.grayscale = QCheckBox(tl("Grayscale"), self)
        self.grayscale.setObjectName("sw-print-grayscale")
        self.grayscale.setAccessibleName(tl("Grayscale"))
        self.grayscale.setToolTip(tl("Print pages in grayscale."))
        self.markup = QCheckBox(tl("Print Markup"), self)
        self.markup.setObjectName("sw-print-markup")
        self.markup.setAccessibleName(tl("Print Markup"))
        self.markup.setToolTip(
            tl("Include tracked changes and comments in the printed output.")
        )
        options_row = QWidget(self)
        options_row.setObjectName("sw-print-options-row")
        options_row.setMinimumWidth(0)
        options_lay = QHBoxLayout(options_row)
        options_lay.setContentsMargins(0, 0, 0, 0)
        options_lay.setSpacing(12)
        options_lay.addWidget(self.grayscale)
        options_lay.addWidget(self.markup)
        options_lay.addStretch(1)
        self._options_layout = options_lay

        form.addRow(tl("Printer"), printer_row)
        form.addRow(tl("Pages"), self.pages_mode)
        form.addRow(tl("Copies"), copies_row)
        controls.addLayout(form)

        adv_toggle = QPushButton(tl("More print settings"), self)
        adv_toggle.setObjectName("sw-print-more-toggle")
        adv_toggle.setCheckable(True)
        adv_toggle.setChecked(False)
        adv_toggle.setMinimumHeight(30)
        adv_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self._adv_toggle = adv_toggle
        self._adv_box = QWidget(self)
        self._adv_box.setObjectName("sw-print-advanced")
        adv_form = QFormLayout(self._adv_box)
        adv_form.setContentsMargins(0, 4, 0, 0)
        adv_form.setHorizontalSpacing(12)
        adv_form.setVerticalSpacing(6)
        adv_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        adv_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
        self._adv_form = adv_form
        adv_form.addRow(tl("Range"), self.range)
        adv_form.addRow(tl("Parity"), self.parity)
        adv_form.addRow(tl("Two-sided"), self.duplex)
        adv_form.addRow(tl("Orientation"), self.orientation)
        adv_form.addRow(tl("Pages per sheet"), self.n_up)
        adv_form.addRow(tl("Scale to paper size"), self.scale)
        adv_form.addRow(tl("Zoom"), zoom_row)
        adv_form.addRow(options_row)
        self._user_expanded_adv = False
        self._is_stacked = False

        def _toggle_adv(checked: bool) -> None:
            self._user_expanded_adv = bool(checked)
            want_visible = bool(checked) or not self._is_stacked
            if self._adv_box.isVisible() == want_visible:
                return
            freeze = self.updatesEnabled()
            if freeze:
                self.setUpdatesEnabled(False)
            try:
                self._adv_box.setVisible(want_visible)
                lay = self.layout()
                if lay is not None:
                    lay.activate()
            finally:
                if freeze:
                    self.setUpdatesEnabled(True)
                    self.update()

        adv_toggle.toggled.connect(_toggle_adv)
        adv_toggle.setVisible(False)
        controls.addWidget(adv_toggle)
        controls.addWidget(self._adv_box)

        self.summary = QLabel(self)
        self.summary.setObjectName("sw-print-summary")
        self.summary.setWordWrap(True)
        self.summary.setMinimumWidth(0)
        self.summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        controls.addWidget(self.summary)
        self.status = QLabel(self)
        self.status.setObjectName("sw-print-status")
        self.status.setWordWrap(True)
        self.status.setMinimumWidth(0)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        controls.addWidget(self.status)
        self.submit = QPushButton(tl("Print"), self)
        self.submit.setObjectName("sw-print-submit")
        self.submit.setAccessibleName(tl("Print"))
        self.submit.setMinimumHeight(BTN_H + 2)
        self.submit.setMinimumWidth(0)
        self.submit.clicked.connect(self.print_document)
        controls.addWidget(self.submit)
        self.save_pdf_button = QPushButton(tl("Save these pages as PDF"), self)
        self.save_pdf_button.setObjectName("sw-print-save-pdf")
        self.save_pdf_button.setAccessibleName(tl("Save these pages as PDF"))
        self.save_pdf_button.setMinimumHeight(BTN_H + 2)
        self.save_pdf_button.setMinimumWidth(0)
        self.save_pdf_button.clicked.connect(self.save_as_pdf)
        controls.addWidget(self.save_pdf_button)
        self.refresh_preview_button = QPushButton(tl("Refresh preview"), self)
        self.refresh_preview_button.setObjectName("sw-print-refresh-preview")
        self.refresh_preview_button.setAccessibleName(tl("Refresh preview"))
        self.refresh_preview_button.setMinimumHeight(BTN_H)
        self.refresh_preview_button.setMinimumWidth(0)
        self.refresh_preview_button.clicked.connect(
            lambda _c=False: self.refresh_preview()
        )
        controls.addWidget(self.refresh_preview_button)
        controls.addStretch()
        controls_host = QWidget(self)
        controls_host.setObjectName("sw-print-controls")
        controls_host.setLayout(controls)
        controls_host.setMinimumWidth(0)
        controls_host.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred
        )
        controls_host.setMaximumWidth(420)
        self._controls_host = controls_host
        self._secondary_buttons = (
            self.refresh_printers_button,
            self.properties_button,
            self.save_pdf_button,
            self.refresh_preview_button,
            self.zoom_out_btn,
            self.zoom_in_btn,
            self.zoom_fit_btn,
            self._adv_toggle,
        )
        root.addWidget(controls_host)

        preview = QListView(self)
        preview.setObjectName("sw-print-sheet-preview")
        preview.setAutoFillBackground(True)
        preview.setUniformItemSizes(True)
        preview.setSelectionMode(QListView.SelectionMode.NoSelection)
        preview.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        preview.setHorizontalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        preview.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        preview.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        preview.setResizeMode(QListView.ResizeMode.Adjust)
        preview.setMinimumHeight(280)
        preview.setMinimumWidth(0)
        self._model = _SheetList(self)
        self._delegate = _SheetDelegate(self, preview)
        preview.setModel(self._model)
        preview.setItemDelegate(self._delegate)
        from solidwriting.ui.touch_input import PinchZoomTracker

        self._render_zoom: float = float(self.zoom.value())
        self._zoom_preview_active: bool = False
        self._zoom_anim: QVariantAnimation | None = None
        self._zoom_commit_timer = QTimer(self)
        self._zoom_commit_timer.setSingleShot(True)
        self._zoom_commit_timer.setInterval(90)
        self._zoom_commit_timer.timeout.connect(self._commit_crisp_zoom)
        self._pinch_tracker = PinchZoomTracker(
            min_zoom=float(self.zoom.minimum()),
            max_zoom=float(self.zoom.maximum()),
        )
        self._scroller = install_touch_scroll(preview, horizontal=True, vertical=True)
        preview.viewport().setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)
        preview.viewport().installEventFilter(self)
        self._preview = preview
        root.addWidget(preview, 1)

        self._populate_printers()
        self._sync_printer_capabilities()
        self._sync_submit_label()
        self._sync_range_enabled()
        self._on_copies_changed(self.copies.value())

        self.range.textChanged.connect(self._on_range_text_changed)
        self.pages_mode.currentIndexChanged.connect(self._on_pages_mode_changed)
        for signal in (
            self.parity.currentIndexChanged,
            self.n_up.currentIndexChanged,
            self.orientation.currentIndexChanged,
            self.scale.currentIndexChanged,
            self.duplex.currentIndexChanged,
            self.grayscale.toggled,
            self.markup.toggled,
        ):
            signal.connect(self.refresh_preview)
        self.copies.valueChanged.connect(self._on_copies_changed)
        self.printer.currentIndexChanged.connect(self._on_printer_changed)
        self.zoom.valueChanged.connect(self._on_zoom_spin_changed)
        self.zoom_out_btn.clicked.connect(lambda _c=False: self.zoom_out())
        self.zoom_in_btn.clicked.connect(lambda _c=False: self.zoom_in())
        self.zoom_fit_btn.clicked.connect(lambda _c=False: self.fit_to_width())
        shortcut = QShortcut(QKeySequence(Qt.Key.Key_Return), self)
        shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        shortcut.activated.connect(self.print_document)
        for sequence, handler in (
            (QKeySequence("Ctrl+="), self.zoom_in),
            (QKeySequence("Ctrl++"), self.zoom_in),
            (QKeySequence("Ctrl+-"), self.zoom_out),
            (QKeySequence("Ctrl+0"), self.reset_zoom),
        ):
            zoom_shortcut = QShortcut(sequence, self)
            zoom_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            zoom_shortcut.activated.connect(handler)
        for _combo in (
            self.printer,
            self.pages_mode,
            self.parity,
            self.duplex,
            self.orientation,
            self.n_up,
            self.scale,
        ):
            _view = _combo.view()
            if _view is not None:
                install_touch_scroll(_view, vertical=True, horizontal=False)
        self.apply_theme(theme)

    def _populate_printers(self, *, select: str | None = None) -> None:
        current = select
        if current is None and self.printer.count():
            current = self.printer.currentData()
        choices = available_printer_choices()
        self.printer.blockSignals(True)
        self.printer.clear()
        target_index = -1
        for index, choice in enumerate(choices):
            self.printer.addItem(choice.label, choice.name)
            if choice.is_default:
                self.printer.setItemData(
                    index, tl("System default printer"), Qt.ItemDataRole.ToolTipRole
                )
            if current is not None and choice.name == current:
                target_index = index
        if target_index < 0:
            for index, choice in enumerate(choices):
                if choice.is_default:
                    target_index = index
                    break
        self.printer.setCurrentIndex(max(0, target_index))
        self.printer.blockSignals(False)

    def refresh_printers(self) -> None:
        """Re-enumerate installed printers and refresh dependent controls."""
        self._populate_printers(select=self.printer.currentData())
        self._sync_printer_capabilities()
        self._sync_submit_label()
        self.refresh_preview()

    def _on_printer_changed(self, *_args: object) -> None:
        self._sync_printer_capabilities()
        self._sync_submit_label()
        self.refresh_preview()

    def _sync_printer_capabilities(self) -> None:
        name = self.printer.currentData() or ""
        caps = probe_printer_capabilities(name)
        self._capabilities = caps
        duplex_modes = (
            caps.duplex_modes
            if caps is not None
            else frozenset({QPrinter.DuplexMode.DuplexNone})
        )
        self._populate_duplex_modes(duplex_modes)
        color_modes = (
            caps.color_modes
            if caps is not None
            else frozenset({QPrinter.ColorMode.Color, QPrinter.ColorMode.GrayScale})
        )
        grayscale_supported = QPrinter.ColorMode.GrayScale in color_modes
        if not grayscale_supported:
            self.grayscale.blockSignals(True)
            self.grayscale.setChecked(False)
            self.grayscale.blockSignals(False)
        self.grayscale.setEnabled(grayscale_supported)
        self.grayscale.setToolTip(
            tl("Print pages in grayscale.")
            if grayscale_supported
            else tl("Grayscale printing is not supported by this printer.")
        )
        if caps is None:
            self.duplex.setToolTip(
                tl("Two-sided printing is not supported by this printer.")
            )
        elif len(duplex_modes) <= 1:
            self.duplex.setToolTip(tl("This printer supports one-sided printing only."))
        else:
            self.duplex.setToolTip(tl("Choose one-sided or two-sided printing."))
        self._populate_scale_choices(caps)
        properties_ok = bool(name and caps is not None and caps.properties_available)
        self.properties_button.setEnabled(properties_ok)
        self.properties_button.setToolTip(
            tl("Open the system printer properties and options.")
            if properties_ok
            else tl("Printer properties are not available for this printer.")
        )
        markup_available = self._markup_decorations is not None
        if not markup_available:
            self.markup.blockSignals(True)
            self.markup.setChecked(False)
            self.markup.blockSignals(False)
        self.markup.setEnabled(markup_available)
        self.markup.setToolTip(
            tl("Include tracked changes and comments in the printed output.")
            if markup_available
            else tl("Markup printing is not available.")
        )

    def _populate_duplex_modes(self, supported: frozenset[QPrinter.DuplexMode]) -> None:
        current = self.duplex.currentData() if self.duplex.count() else None
        self.duplex.blockSignals(True)
        self._duplex_model.clear()
        selected_index = 0
        modes = (
            ("One-sided", QPrinter.DuplexMode.DuplexNone),
            ("Long edge", QPrinter.DuplexMode.DuplexLongSide),
            ("Short edge", QPrinter.DuplexMode.DuplexShortSide),
        )
        for index, (label, mode) in enumerate(modes):
            item = QStandardItem(tl(label))
            item.setData(mode, Qt.ItemDataRole.UserRole)
            item.setEnabled(mode in supported)
            self._duplex_model.appendRow(item)
            if current is not None and mode == current and mode in supported:
                selected_index = index
        if current is None or current not in supported:
            selected_index = 0
        self.duplex.setCurrentIndex(selected_index)
        self.duplex.blockSignals(False)

    def _populate_scale_choices(self, caps: PrinterCapabilities | None = None) -> None:
        current = self.scale.currentData() if self.scale.count() else None
        self.scale.blockSignals(True)
        self.scale.clear()
        self.scale.addItem(tl("No scaling"), "none")
        self.scale.addItem(tl("Fit to page"), "fit")
        for label, size_id in _PAPER_SIZE_CHOICES:
            if caps is not None and caps.page_size_ids and size_id not in caps.page_size_ids:
                continue
            self.scale.addItem(tl(label), f"paper:{label}")
        if current is not None:
            found = self.scale.findData(current)
            self.scale.setCurrentIndex(found if found >= 0 else 0)
        else:
            self.scale.setCurrentIndex(0)
        self.scale.blockSignals(False)

    def _sync_submit_label(self) -> None:
        printer_name = self.printer.currentData()
        text = tl("Print") if printer_name else tl("Save as PDF")
        self.submit.setText(text)
        self.submit.setAccessibleName(text)

    def open_printer_properties(self) -> None:
        """Open the system printer options dialog for the selected printer."""
        name = self.printer.currentData()
        if (
            not name
            or self._capabilities is None
            or not self._capabilities.properties_available
        ):
            return
        try:
            from PySide6.QtPrintSupport import QPrintDialog

            printer = QPrinter(QPrinter.PrinterMode.HighResolution)
            printer.setPrinterName(name)
            if not printer.isValid():
                return
            dialog = QPrintDialog(printer, self)
        except Exception:  # noqa: BLE001 - native dialog unavailable
            self.properties_button.setEnabled(False)
            self.properties_button.setToolTip(
                tl("Printer properties are not available for this printer.")
            )
            return
        dialog.setWindowTitle(tl("Printer Properties"))

        def sync_from_printer() -> None:
            self._sync_controls_from_printer(printer)

        dialog.accepted.connect(sync_from_printer)
        dialog.finished.connect(lambda _result: setattr(self, "_properties_dialog", None))
        self._properties_dialog = dialog
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.show()

    def _sync_controls_from_printer(self, printer: QPrinter) -> None:
        self.copies.setValue(max(1, printer.copyCount()))
        duplex_index = self.duplex.findData(printer.duplex())
        if duplex_index >= 0:
            self.duplex.setCurrentIndex(duplex_index)
        if self.grayscale.isEnabled():
            self.grayscale.setChecked(
                printer.colorMode() == QPrinter.ColorMode.GrayScale
            )
        orientation = printer.pageLayout().orientation()
        key = (
            "landscape"
            if orientation == QPageLayout.Orientation.Landscape
            else "portrait"
        )
        index = self.orientation.findData(key)
        if index >= 0:
            self.orientation.setCurrentIndex(index)
        page_id = printer.pageLayout().pageSize().id()
        for index in range(self.scale.count()):
            data = self.scale.itemData(index)
            if (
                isinstance(data, str)
                and data.startswith("paper:")
                and _PAPER_SIZE_IDS.get(data.split(":", 1)[1]) == page_id
            ):
                self.scale.setCurrentIndex(index)
                break
        self.refresh_preview()

    def _on_copies_changed(self, value: int) -> None:
        self.collate.setEnabled(value > 1)
        if value > 1:
            self.collate.setToolTip(tl("Print copies in page order (collated)."))
        else:
            self.collate.setToolTip(
                tl("Collate is available when printing more than one copy.")
            )
        self._update_summary()

    def _update_summary(self) -> None:
        if not self._preview_ready:
            text = tl("Waiting for layout...")
        elif self._selected_count <= 0 or self._total_count <= 0:
            text = tl("No pages will be printed.")
        else:
            copies = self.copies.value()
            text = tl("{printed} of {total} pages will be printed").format(
                printed=self._selected_count, total=self._total_count
            )
            if copies > 1:
                copy_text = tl("{count} copies").format(count=copies)
                text = f"{text} \u00b7 {copy_text}"
        self.summary.setText(text)
        self._sync_summary_palette()

    def _sync_summary_palette(self) -> None:
        t = tokens_for(self._theme)
        self.summary.setPalette(
            palette_with(self._theme, {QPalette.ColorRole.WindowText: t.ink_primary})
        )

    def grayscale_preview(self) -> bool:
        return self.grayscale.isChecked()

    def markup_enabled(self) -> bool:
        return self.markup.isEnabled() and self.markup.isChecked()

    def markup_review(self) -> ReviewDecorations:
        if not self.markup_enabled() or self._markup_decorations is None:
            return EMPTY_REVIEW_DECOS
        try:
            decorations = self._markup_decorations()
        except Exception:  # noqa: BLE001 - markup overlay must never block print
            return EMPTY_REVIEW_DECOS
        if isinstance(decorations, ReviewDecorations):
            return decorations
        return EMPTY_REVIEW_DECOS

    def scale_mode(self) -> str:
        data = self.scale.currentData() if self.scale.count() else None
        if isinstance(data, str) and data:
            return data.split(":", 1)[0]
        return "none"

    def preview_paper_points(self) -> tuple[float, float] | None:
        return self._preview_paper_points

    def pages_per_sheet(self) -> int:
        return int(self.n_up.currentData())

    def sheet_size(self) -> QSize:
        z = (
            self._render_zoom
            if getattr(self, "_zoom_preview_active", False)
            else float(self.zoom.value())
        )
        width = max(90, round(5.4 * z))
        return QSize(width, max(1, round(width * self._size_ratio)))

    def _on_zoom_spin_changed(self, _value: int) -> None:
        if not self._setting_zoom:
            self._auto_fit = False
        self._render_zoom = float(self.zoom.value())
        self._on_zoom_changed()

    def _on_zoom_changed(self) -> None:
        self._zoom_preview_active = False
        self._delegate.cache.clear()
        self._preview.doItemsLayout()
        self._preview.viewport().update()

    def _commit_crisp_zoom(self) -> None:
        """Stage 2: commit crisp HiDPI preview sheets after smooth zoom or pinch settles."""
        self._zoom_commit_timer.stop()
        self._zoom_preview_active = False
        self._render_zoom = float(self.zoom.value())
        self._delegate.cache.clear()
        self._preview.doItemsLayout()
        self._preview.viewport().update()

    def finish_zoom_animation(self) -> None:
        """Complete any in-flight smooth zoom animation immediately."""
        if self._zoom_anim is not None:
            self._zoom_anim.stop()
            self._zoom_anim = None
        if self._zoom_preview_active or self._zoom_commit_timer.isActive():
            self._commit_crisp_zoom()

    def _apply_zoom(self, value: float, *, auto: bool = False, smooth: bool = False) -> None:
        clamped_f = max(float(self.zoom.minimum()), min(float(self.zoom.maximum()), float(value)))
        clamped = int(round(clamped_f))
        if (
            smooth
            and self.isVisible()
            and QApplication.platformName() != "offscreen"
            and abs(clamped_f - self._render_zoom) >= 0.5
        ):
            self._auto_fit = auto
            if self._zoom_anim is not None:
                self._zoom_anim.stop()
            start_z = self._render_zoom
            self._zoom_preview_active = True
            self._setting_zoom = True
            try:
                self.zoom.setValue(clamped)
            finally:
                self._setting_zoom = False
            anim = QVariantAnimation(self)
            anim.setStartValue(start_z)
            anim.setEndValue(clamped_f)
            anim.setDuration(140)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)

            def _step(val: object) -> None:
                self._render_zoom = float(val)  # type: ignore[arg-type]
                self._preview.doItemsLayout()
                self._preview.viewport().update()

            anim.valueChanged.connect(_step)
            anim.finished.connect(self._zoom_commit_timer.start)
            self._zoom_anim = anim
            anim.start()
            return
        if self._zoom_anim is not None:
            self._zoom_anim.stop()
            self._zoom_anim = None
        self._zoom_commit_timer.stop()
        self._zoom_preview_active = False
        self._render_zoom = float(clamped)
        self._setting_zoom = True
        try:
            self._auto_fit = auto
            self.zoom.setValue(clamped)
        finally:
            self._setting_zoom = False
        if self.zoom.value() == clamped:
            self._on_zoom_changed()

    def _apply_pinch_zoom(self, value: float) -> None:
        """Apply continuous two-finger pinch scaling without synchronous re-raster."""
        clamped_f = max(float(self.zoom.minimum()), min(float(self.zoom.maximum()), float(value)))
        clamped = int(round(clamped_f))
        if self._zoom_anim is not None:
            self._zoom_anim.stop()
            self._zoom_anim = None
        self._auto_fit = False
        self._zoom_preview_active = True
        self._render_zoom = clamped_f
        self._setting_zoom = True
        try:
            self.zoom.setValue(clamped)
        finally:
            self._setting_zoom = False
        self._preview.doItemsLayout()
        self._preview.viewport().update()
        self._zoom_commit_timer.start()

    def zoom_in(self) -> None:
        """Zoom the preview in by one step."""
        self._apply_zoom(self.zoom.value() + 10, smooth=True)

    def zoom_out(self) -> None:
        """Zoom the preview out by one step."""
        self._apply_zoom(self.zoom.value() - 10, smooth=True)

    def reset_zoom(self) -> None:
        """Return the preview to 100%."""
        self._apply_zoom(100, smooth=True)

    def zoom_by_factor(self, factor: float) -> None:
        """Apply a pinch-style multiplicative zoom change."""
        if factor <= 0:
            return
        self._apply_zoom(self._render_zoom * factor, smooth=True)

    def fit_to_width(self) -> None:
        """Fit the current page width inside the preview viewport."""
        viewport = self._preview.viewport()
        width = viewport.width() if viewport is not None and viewport.width() > 0 else 640
        available = width - 2 * _SIDE_PAD - 24
        value = max(25, min(150, round(available / 5.4)))
        self._apply_zoom(value, auto=True)

    def _fit_if_auto(self) -> None:
        if not shiboken6.isValid(self):
            return
        if self._auto_fit and self.isVisible():
            self.fit_to_width()

    def finish_scroll_animation(self) -> None:
        """Jump the preview's active smooth-scroll animation to its end."""
        if self._scroller is not None:
            self._scroller.finish_animation()

    def eventFilter(self, watched: object, event: QEvent) -> bool:  # noqa: N802 - Qt API
        if watched is self._preview.viewport():
            etype = event.type()
            if etype in (
                QEvent.Type.TouchBegin,
                QEvent.Type.TouchUpdate,
                QEvent.Type.TouchEnd,
                QEvent.Type.TouchCancel,
            ) and isinstance(event, QTouchEvent):
                pts = list(event.points())
                if len(pts) >= 2 and etype in (QEvent.Type.TouchBegin, QEvent.Type.TouchUpdate):
                    if self._scroller is not None:
                        self._scroller._cancel_gesture()

                    def _pt_xy(pt: Any) -> tuple[float, float]:
                        pos = pt.position()
                        if pos.x() != 0.0 or pos.y() != 0.0:
                            return float(pos.x()), float(pos.y())
                        scene = pt.scenePosition()
                        if scene.x() != 0.0 or scene.y() != 0.0:
                            return float(scene.x()), float(scene.y())
                        gpos = pt.globalPosition()
                        return float(gpos.x()), float(gpos.y())

                    x0, y0 = _pt_xy(pts[0])
                    x1, y1 = _pt_xy(pts[1])
                    dist = hypot(x1 - x0, y1 - y0)
                    if not self._pinch_tracker.active:
                        self._pinch_tracker.begin(self._render_zoom, dist)
                    else:
                        new_zoom = self._pinch_tracker.update(dist)
                        self._apply_pinch_zoom(new_zoom)
                    event.accept()
                    return True
                if self._pinch_tracker.active and (
                    etype in (QEvent.Type.TouchEnd, QEvent.Type.TouchCancel) or len(pts) < 2
                ):
                    self._pinch_tracker.end()
                    self._zoom_commit_timer.start()
                    event.accept()
                    return True
            if etype == QEvent.Type.Wheel and isinstance(event, QWheelEvent):
                if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                    delta = event.angleDelta().y()
                    if delta:
                        factor = 1.1 ** (delta / 120.0)
                        self._apply_zoom(self._render_zoom * factor, smooth=True)
                        event.accept()
                        return True
            elif etype == QEvent.Type.NativeGesture and isinstance(
                event, QNativeGestureEvent
            ):
                if event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
                    self._apply_pinch_zoom(self._render_zoom * (1.0 + event.value()))
                    event.accept()
                    return True
        return False

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt API
        mods = event.modifiers()
        if mods & Qt.KeyboardModifier.ControlModifier:
            key = event.key()
            if key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
                self.zoom_in()
                event.accept()
                return
            if key == Qt.Key.Key_Minus:
                self.zoom_out()
                event.accept()
                return
            if key == Qt.Key.Key_0:
                self.reset_zoom()
                event.accept()
                return
        super().keyPressEvent(event)

    def apply_theme(self, theme: ThemeName) -> None:
        self._theme = theme
        pal = build_palette(theme)
        self.setAutoFillBackground(True)
        self.setPalette(pal)
        self._controls_host.setPalette(pal)
        t = tokens_for(theme)
        for child in (
            self._printer_row,
            self.printer,
            self.refresh_printers_button,
            self.properties_button,
            self.pages_mode,
            self.range,
            self.parity,
            self.copies,
            self.collate,
            self.duplex,
            self.orientation,
            self.n_up,
            self.scale,
            self.zoom,
            self.grayscale,
            self.markup,
            self.status,
            self.summary,
            self.submit,
            self.save_pdf_button,
            self.refresh_preview_button,
        ):
            child.setPalette(pal)
        self._title.setPalette(
            palette_with(theme, {QPalette.ColorRole.WindowText: t.ink_primary})
        )
        for button in self._secondary_buttons:
            _style_zoom_button(button, theme)
        style_primary_button(self.submit, theme)
        self._sync_summary_palette()
        self._preview.setAutoFillBackground(True)
        preview_pal = palette_with(
            theme,
            {
                QPalette.ColorRole.Base: t.surface_subtle,
                QPalette.ColorRole.Window: t.surface_subtle,
            },
        )
        self._preview.setPalette(preview_pal)
        viewport = self._preview.viewport()
        if viewport is not None:
            viewport.setPalette(preview_pal)
            viewport.setAutoFillBackground(True)
        bar_qss = scrollbar_stylesheet(theme)
        self._preview.verticalScrollBar().setStyleSheet(bar_qss)
        self._preview.horizontalScrollBar().setStyleSheet(bar_qss)
        pin_text_ink_deep(self, theme=theme)
        self._sync_status_palette()
        self.refresh_preview()

    def _sync_status_palette(self) -> None:
        t = tokens_for(self._theme)
        self.status.setPalette(
            palette_with(
                self._theme,
                {
                    QPalette.ColorRole.WindowText: (
                        t.danger_ink if self._status_error else t.ink_muted
                    )
                },
            )
        )

    def _set_status(self, text: str, *, error: bool = False) -> None:
        self.status.setText(text)
        if error != self._status_error:
            self._status_error = error
            self._sync_status_palette()

    def _apply_responsive_layout(self) -> None:
        want_stack = self.width() > 0 and self.width() < 760
        target_dir = (
            QBoxLayout.Direction.TopToBottom if want_stack else QBoxLayout.Direction.LeftToRight
        )
        if self._root_layout.direction() != target_dir:
            self._root_layout.setDirection(target_dir)
        if want_stack != getattr(self, "_is_stacked", False):
            self._is_stacked = want_stack
            self._root_layout.removeWidget(self._controls_host)
            self._root_layout.removeWidget(self._preview)
            if want_stack:
                self._root_layout.addWidget(self._preview, 1)
                self._root_layout.addWidget(self._controls_host, 0)
            else:
                self._root_layout.addWidget(self._controls_host, 0)
                self._root_layout.addWidget(self._preview, 1)
            self._adv_toggle.setVisible(want_stack)
            self._adv_box.setVisible(not want_stack or self._user_expanded_adv)
        margins = (10, 8, 10, 8) if want_stack else (16, 12, 16, 12)
        self._root_layout.setContentsMargins(*margins)
        self._root_layout.setSpacing(8 if want_stack else 14)
        self._controls_layout.setSpacing(5 if want_stack else 6)
        self._controls_host.setMaximumWidth(16777215 if want_stack else 310)
        wrap_policy = (
            QFormLayout.RowWrapPolicy.WrapAllRows
            if want_stack
            else QFormLayout.RowWrapPolicy.DontWrapRows
        )
        self._form.setVerticalSpacing(5 if want_stack else 5)
        self._form.setRowWrapPolicy(wrap_policy)
        self._adv_form.setVerticalSpacing(5 if want_stack else 5)
        self._adv_form.setRowWrapPolicy(wrap_policy)
        self._printer_layout.setDirection(QBoxLayout.Direction.TopToBottom)
        for button in (self.refresh_printers_button, self.properties_button):
            button.setSizePolicy(
                QSizePolicy.Policy.Expanding
                if want_stack
                else QSizePolicy.Policy.Minimum,
                QSizePolicy.Policy.Fixed,
            )
        self._options_layout.setDirection(
            QBoxLayout.Direction.TopToBottom
            if want_stack
            else QBoxLayout.Direction.LeftToRight
        )
        self._preview.setMinimumHeight(300 if want_stack else 280)
        self._apply_touch_sizes(want_stack)

    def showEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        self._apply_responsive_layout()
        super().showEvent(event)  # type: ignore[arg-type]
        QTimer.singleShot(0, self._fit_if_auto)

    def resizeEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        self._apply_responsive_layout()
        super().resizeEvent(event)  # type: ignore[arg-type]
        QTimer.singleShot(0, self._fit_if_auto)

    def _apply_touch_sizes(self, compact: bool) -> None:
        for button in (
            self.refresh_printers_button,
            self.properties_button,
            self.submit,
            self.save_pdf_button,
            self.refresh_preview_button,
        ):
            button.setMinimumHeight(44 if compact else 28)
        self._adv_toggle.setMinimumHeight(44 if compact else 28)
        for button in (self.zoom_out_btn, self.zoom_in_btn):
            button.setFixedSize(44, 44) if compact else button.setFixedSize(26, 26)
        self.zoom_fit_btn.setMinimumHeight(44 if compact else 26)
        for checkbox in (self.collate, self.grayscale, self.markup):
            checkbox.setMinimumHeight(44 if compact else 0)
        for field in (
            self.printer,
            self.pages_mode,
            self.range,
            self.parity,
            self.copies,
            self.duplex,
            self.orientation,
            self.n_up,
            self.scale,
            self.zoom,
        ):
            field.setMinimumHeight(44 if compact else 0)

    def _snapshot(self) -> LayoutSnapshot | None:
        return self._layout_status() if self._layout_status is not None else None

    def _not_ready_text(self, snapshot: LayoutSnapshot | None) -> str:
        if snapshot is not None and snapshot.state == "abandoned":
            return "Layout paused. Print preview needs a complete layout."
        return "Preparing the document. The preview updates when layout finishes."

    def _safe_current_page(self) -> int | None:
        if self._current_page is None:
            return None
        try:
            value = self._current_page()
        except Exception:  # noqa: BLE001 - a stale selection cannot block print
            return None
        return value if isinstance(value, int) else None

    def _safe_selection_range(self) -> tuple[int, int] | None:
        if self._selection_range is None:
            return None
        try:
            value = self._selection_range()
        except Exception:  # noqa: BLE001 - a stale selection cannot block print
            return None
        if (
            isinstance(value, tuple)
            and len(value) == 2
            and isinstance(value[0], int)
            and isinstance(value[1], int)
        ):
            return (min(value[0], value[1]), max(value[0], value[1]))
        return None

    def _sync_page_modes(self, total: int) -> None:
        current = self._safe_current_page()
        selection = self._safe_selection_range()
        for row, key in enumerate(self._page_mode_keys):
            item = self._pages_model.item(row)
            if item is None:
                continue
            if key == "current":
                available = (
                    self._current_page is not None
                    and total > 0
                    and current is not None
                    and 1 <= current <= total
                )
                item.setEnabled(available)
                item.setData(
                    "" if available else tl("Current page is not available."),
                    Qt.ItemDataRole.ToolTipRole,
                )
            elif key == "selection":
                available = (
                    self._selection_range is not None
                    and total > 0
                    and selection is not None
                )
                item.setEnabled(available)
                item.setData(
                    "" if available else tl("No selection is available."),
                    Qt.ItemDataRole.ToolTipRole,
                )
            else:
                item.setEnabled(True)
                item.setData("", Qt.ItemDataRole.ToolTipRole)
        mode = self.pages_mode.currentData()
        if mode in ("current", "selection") and total > 0:
            row = self._page_mode_keys.index(str(mode))
            item = self._pages_model.item(row)
            if item is not None and not item.isEnabled():
                self.pages_mode.blockSignals(True)
                self.pages_mode.setCurrentIndex(0)
                self.pages_mode.blockSignals(False)
        self._sync_range_enabled()

    def _sync_range_enabled(self) -> None:
        mode = str(self.pages_mode.currentData() or "all")
        self.range.setEnabled(mode == "range")
        placeholders = {
            "all": tl("All pages"),
            "current": tl("Current page"),
            "selection": tl("Selected pages"),
            "range": tl("e.g. 1, 3-5"),
        }
        self.range.setPlaceholderText(placeholders.get(mode, tl("All pages")))

    def _on_pages_mode_changed(self, *_args: object) -> None:
        self._sync_range_enabled()
        self.refresh_preview()

    def _on_range_text_changed(self, text: str) -> None:
        if self._syncing_pages:
            return
        if text.strip() and self.pages_mode.currentData() != "range":
            index = self.pages_mode.findData("range")
            if index >= 0:
                self.pages_mode.blockSignals(True)
                self.pages_mode.setCurrentIndex(index)
                self.pages_mode.blockSignals(False)
                self._sync_range_enabled()
        self.refresh_preview()

    def _selected_indices(self, total: int) -> list[int]:
        mode = str(self.pages_mode.currentData() or "all")
        if total <= 0:
            return []
        if mode == "current":
            current = self._safe_current_page()
            if current is None or not 1 <= current <= total:
                raise ValueError(tl("Current page is not available."))
            picked = [current - 1]
        elif mode == "selection":
            selection = self._safe_selection_range()
            if selection is None:
                raise ValueError(tl("No selection is available."))
            start = max(1, selection[0])
            end = min(total, selection[1])
            if start > end:
                raise ValueError(tl("No selected pages are available."))
            picked = list(range(start - 1, end))
        elif mode == "range":
            picked = list(selected_pages(self.range.text(), total))
        else:
            picked = list(range(total))
        parity = self.parity.currentData()
        if parity == "odd":
            picked = [index for index in picked if (index + 1) % 2 == 1]
        elif parity == "even":
            picked = [index for index in picked if (index + 1) % 2 == 0]
        return picked

    def _resolve_paper(self, page: Page) -> _PaperInfo:
        data = self.scale.currentData() if self.scale.count() else "none"
        mode = data if isinstance(data, str) else "none"
        doc_w = page.width_px * 0.75
        doc_h = page.height_px * 0.75
        base_w, base_h = min(doc_w, doc_h), max(doc_w, doc_h)
        page_size: QPageSize
        if mode.startswith("paper:"):
            size_id = _PAPER_SIZE_IDS.get(mode.split(":", 1)[1])
        else:
            size_id = None
        if size_id is not None:
            page_size = QPageSize(size_id)
            size_points = page_size.sizePoints()
            base_w = float(size_points.width())
            base_h = float(size_points.height())
            if base_w > base_h:
                base_w, base_h = base_h, base_w
        elif (
            mode == "fit"
            and self._capabilities is not None
            and self._capabilities.default_page_size is not None
        ):
            page_size = self._capabilities.default_page_size
            size_points = page_size.sizePoints()
            fit_w = float(size_points.width())
            fit_h = float(size_points.height())
            base_w, base_h = min(fit_w, fit_h), max(fit_w, fit_h)
        else:
            page_size = QPageSize(QSizeF(base_w, base_h), QPageSize.Unit.Point)
        orientation = str(self.orientation.currentData() or "auto")
        if orientation == "portrait":
            landscape = False
        elif orientation == "landscape":
            landscape = True
        else:
            landscape = page.width_px > page.height_px
        points = (base_h, base_w) if landscape else (base_w, base_h)
        return _PaperInfo(page_size=page_size, landscape=landscape, points=points)

    def refresh_preview(self, *_args: object) -> None:
        self._sync_submit_label()
        snapshot = self._snapshot()
        pages = (
            self._get_pages()
            if snapshot is None or snapshot.state == "final"
            else None
        )
        self._delegate.cache.clear()
        if pages is None or (snapshot is not None and snapshot.state != "final"):
            self._preview_ready = False
            self._selected_count = 0
            self._total_count = 0
            self._sheets_count = 0
            self._preview_paper_points = None
            self._model.reset_sheets(())
            self._sync_page_modes(0)
            self._set_status(self._not_ready_text(snapshot))
            self._update_summary()
            self.submit.setEnabled(False)
            self.save_pdf_button.setEnabled(False)
            return
        total = len(pages)
        self._sync_page_modes(total)
        try:
            indices = self._selected_indices(total)
        except ValueError as error:
            self._preview_ready = True
            self._selected_count = 0
            self._total_count = total
            self._sheets_count = 0
            self._preview_paper_points = None
            self._model.reset_sheets(())
            self._set_status(str(error), error=True)
            self._update_summary()
            self.submit.setEnabled(False)
            self.save_pdf_button.setEnabled(False)
            return
        picked = tuple(pages[index] for index in indices)
        slots = self.pages_per_sheet()
        if picked:
            paper = self._resolve_paper(picked[0])
            self._size_ratio = paper.ratio
            self._preview_paper_points = paper.points
        else:
            self._preview_paper_points = None
            self._size_ratio = _DEFAULT_RATIO
        sheets = tuple(
            picked[start : start + slots] for start in range(0, len(picked), slots)
        )
        self._preview_ready = True
        self._selected_count = len(picked)
        self._total_count = total
        self._sheets_count = len(sheets)
        self._model.reset_sheets(sheets)
        if picked:
            self._set_status(f"{len(picked)} pages \u00b7 {len(sheets)} sheets")
        else:
            self._set_status(tl("No pages match the selected options."))
        self._update_summary()
        self.submit.setEnabled(bool(sheets))
        self.save_pdf_button.setEnabled(bool(sheets))

    def _prepare_job(self) -> tuple[_PaperInfo, tuple[tuple[Page, ...], ...]] | None:
        snapshot = self._snapshot()
        if snapshot is not None and snapshot.state != "final":
            self.refresh_preview()
            return None
        self.refresh_preview()
        snapshot = self._snapshot()
        if snapshot is not None and snapshot.state != "final":
            return None
        sheets = self._model.sheets
        if not sheets or not self.save_pdf_button.isEnabled():
            return None
        return self._resolve_paper(sheets[0][0]), sheets

    def _build_printer(self, paper: _PaperInfo) -> QPrinter:
        name = self.printer.currentData()
        if not name:
            raise OSError(tl("No printer is selected."))
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setPrinterName(str(name))
        if not printer.isValid():
            raise OSError(tl("The printer {name} is not available.").format(name=name))
        printer.setFullPage(True)
        title = ""
        if self._document_title is not None:
            try:
                title = self._document_title() or ""
            except Exception:  # noqa: BLE001 - title is optional
                title = ""
        printer.setDocName(title or "SolidWriting document")
        printer.setCopyCount(1)
        duplex = self.duplex.currentData()
        supported = (
            self._capabilities.duplex_modes
            if self._capabilities is not None
            else frozenset({QPrinter.DuplexMode.DuplexNone})
        )
        if isinstance(duplex, QPrinter.DuplexMode) and duplex in supported:
            printer.setDuplex(duplex)
        else:
            printer.setDuplex(QPrinter.DuplexMode.DuplexNone)
        if self.grayscale.isChecked() and self.grayscale.isEnabled():
            printer.setColorMode(QPrinter.ColorMode.GrayScale)
        else:
            printer.setColorMode(QPrinter.ColorMode.Color)
        printer.setPageSize(paper.page_size)
        printer.setPageOrientation(
            QPageLayout.Orientation.Landscape
            if paper.landscape
            else QPageLayout.Orientation.Portrait
        )
        return printer

    def print_document(self) -> None:
        prepared = self._prepare_job()
        if prepared is None:
            return
        paper, _sheets = prepared
        printer_name = self.printer.currentData()
        if not printer_name:
            self._save_pdf(paper)
            return
        try:
            printer = self._build_printer(paper)
            self._paint_sheets(printer, paper)
            self._set_status(f"Sent to {printer_name}.")
        except OSError as error:
            self._set_status(str(error), error=True)

    def save_as_pdf(self) -> None:
        """Save the selected pages as a PDF file."""
        prepared = self._prepare_job()
        if prepared is None:
            return
        self._save_pdf(prepared[0])

    def _save_pdf(self, paper: _PaperInfo) -> None:
        target: Path | None = None
        pending: Path | None = None
        try:
            filename, _selected = QFileDialog.getSaveFileName(
                self, tl("Save print output"), "document.pdf", "PDF document (*.pdf)"
            )
            if not filename:
                return
            target = Path(filename).with_suffix(".pdf")
            with NamedTemporaryFile(dir=target.parent, suffix=".pdf", delete=False) as handle:
                pending = Path(handle.name)
            writer = QPdfWriter(str(pending))
            writer.setPageMargins(QMarginsF())
            self._paint_sheets(writer, paper)
            del writer
            pending.replace(target)
            self._set_status(f"Saved {target.name}.")
        except OSError as error:
            self._set_status(str(error), error=True)
        finally:
            if pending is not None:
                pending.unlink(missing_ok=True)

    def _paint_sheets(self, device: QPrinter | QPdfWriter, paper: _PaperInfo) -> None:
        device.setResolution(200)
        device.setPageSize(paper.page_size)
        device.setPageOrientation(
            QPageLayout.Orientation.Landscape
            if paper.landscape
            else QPageLayout.Orientation.Portrait
        )
        area = device.pageLayout().fullRectPixels(device.resolution())
        review = self.markup_review()
        grayscale = self.grayscale.isChecked()
        scale_mode = self.scale_mode()
        painter = QPainter()
        if not painter.begin(device):
            raise OSError(tl("The printer could not start."))
        try:
            job = _print_job_sheets(
                self._model.sheets, self.copies.value(), self.collate.isChecked()
            )
            for index, sheet in enumerate(job):
                if index and not device.newPage():
                    raise OSError(tl("The printer could not start the next sheet."))
                image = _sheet_image(
                    sheet,
                    area.width(),
                    area.height(),
                    self.pages_per_sheet(),
                    self.backgrounds(),
                    review=review,
                    grayscale=grayscale,
                    scale_mode=scale_mode,
                    paper_points=paper.points,
                )
                painter.drawImage(QRectF(area), image)
        finally:
            painter.end()
