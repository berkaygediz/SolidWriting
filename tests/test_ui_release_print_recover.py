# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Release 2.1.0 regression coverage for Print and Recover backstage pages."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pymupdf
import pytest
from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import (
    QColor,
    QEventPoint,
    QImage,
    QPageLayout,
    QPageSize,
    QPainter,
    QPointingDevice,
    QTouchEvent,
    QWheelEvent,
)
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QApplication,
    QFileDialog,
    QMessageBox,
    QScrollArea,
    QStyle,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import Paragraph
from solidwriting.model.recovery import RecoveryStore
from solidwriting.ui import backstage_print as print_mod
from solidwriting.ui.backstage_print import (
    PrinterCapabilities,
    PrinterChoice,
    PrintPreview,
    _page_image,
    _print_job_sheets,
    _sheet_image,
    available_printer_choices,
)
from solidwriting.ui.backstage_recover import RecoverPage
from solidwriting.ui.mobile_sheet import finish_touch_scroll
from solidwriting.ui.native_theme import THEME_NAMES, contrast_ratio
from solidwriting.ui.renderer import (
    EMPTY_REVIEW_DECOS,
    ReviewDecoBox,
    ReviewDecorations,
)
from solidwriting.ui.scroll_kinetics import KineticScrollController
from solidwriting.ui.ui_tokens import tokens_for

_TOUCH_DEVICE: QPointingDevice | None = None


def _flush(app: Any, times: int = 4) -> None:
    for _ in range(times):
        app.processEvents()


def _touch_device() -> QPointingDevice:
    global _TOUCH_DEVICE
    if _TOUCH_DEVICE is None:
        _TOUCH_DEVICE = QPointingDevice(
            "sw-release-test",
            2,
            QPointingDevice.DeviceType.TouchScreen,
            QPointingDevice.PointerType.Finger,
            QPointingDevice.Capability.Position,
            10,
            3,
        )
    return _TOUCH_DEVICE


def _send_touch(
    widget: QWidget,
    kind: QEvent.Type,
    x: int,
    y: int,
    state: QEventPoint.State,
) -> bool:
    local = widget.mapFromGlobal(QPoint(x, y))
    point = QEventPoint(0, state, QPointF(local), QPointF(x, y))
    event = QTouchEvent(kind, _touch_device(), Qt.KeyboardModifier.NoModifier, [point])
    return bool(QApplication.sendEvent(widget, event))


def _touch_drag(widget: QWidget, dx: int, dy: int, *, steps: int = 5) -> None:
    start = widget.mapToGlobal(
        QPoint(max(8, widget.width() // 2), max(8, widget.height() // 2))
    )
    _send_touch(
        widget, QEvent.Type.TouchBegin, start.x(), start.y(), QEventPoint.State.Pressed
    )
    for step in range(1, steps + 1):
        x = start.x() + round(dx * step / steps)
        y = start.y() + round(dy * step / steps)
        _send_touch(
            widget, QEvent.Type.TouchUpdate, x, y, QEventPoint.State.Updated
        )
    _send_touch(
        widget,
        QEvent.Type.TouchEnd,
        start.x() + dx,
        start.y() + dy,
        QEventPoint.State.Released,
    )


def _send_wheel(widget: QWidget, angle: QPoint) -> None:
    center = widget.mapToGlobal(QPoint(max(8, widget.width() // 2), 20))
    event = QWheelEvent(
        QPointF(widget.width() / 2, 20),
        QPointF(center),
        QPoint(0, 0),
        angle,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(widget, event)


def _yes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        QMessageBox,
        "question",
        staticmethod(lambda *_a, **_k: QMessageBox.StandardButton.Yes),
    )


def _page_list(*texts: str) -> tuple[Any, ...]:
    doc = doc_of(*texts)
    first, *rest = doc.blocks
    later = tuple(
        replace(block, style=replace(block.style, page_break_before=True))
        for block in rest
        if isinstance(block, Paragraph)
    )
    return create_layout_engine().layout(replace(doc, blocks=(first, *later))).pages


def _delegate_image(panel: PrintPreview, row: int = 0) -> QImage:
    index = panel._model.index(row)
    size = panel._delegate.sizeHint(QStyleOptionViewItem(), index)
    image = QImage(size, QImage.Format.Format_RGB32)
    image.fill(QColor("#000000"))
    painter = QPainter(image)
    option = QStyleOptionViewItem()
    option.rect = QRect(0, 0, size.width(), size.height())
    option.palette = panel._preview.palette()
    try:
        panel._delegate.paint(painter, option, index)
    finally:
        painter.end()
    return image


def _image_bytes(image: QImage) -> bytes:
    return bytes(image.constBits())


def _assert_no_horizontal_overflow(page: QWidget) -> None:
    for child in page.findChildren(QWidget):
        if not child.isVisibleTo(page) or child.width() <= 0 or child.height() <= 0:
            continue
        ancestor = child.parentWidget()
        inside_scroll = False
        while ancestor is not None and ancestor is not page:
            if isinstance(ancestor, QAbstractScrollArea):
                inside_scroll = True
                break
            ancestor = ancestor.parentWidget()
        if inside_scroll:
            continue
        pos = child.mapTo(page, QPoint(0, 0))
        assert pos.x() >= -1, (type(child).__name__, child.objectName(), pos.x())
        assert pos.x() + child.width() <= page.width() + 2, (
            type(child).__name__,
            child.objectName(),
            pos.x(),
            child.width(),
            page.width(),
        )


def test_print_preview_paper_contrast_and_card_geometry_all_themes(qapp: Any) -> None:
    pages = _page_list("First page", "Second page", "Third page")
    for theme in THEME_NAMES:
        tokens = tokens_for(theme)
        panel = PrintPreview(lambda: pages, lambda: True, theme=theme)
        panel.resize(900, 720)
        panel.show()
        _flush(qapp)
        try:
            assert panel._model.rowCount() == 3
            delegate = panel._delegate
            image = _delegate_image(panel)
            option_rect = QRect(0, 0, image.width(), image.height())
            image_rect = delegate.image_rect(option_rect, panel.sheet_size())
            label_rect = delegate.label_rect(option_rect)
            label_rect.moveLeft(image_rect.x())
            assert label_rect.bottom() < image_rect.top()
            assert image_rect.left() == label_rect.left()
            assert image.pixelColor(2, image.height() - 2).name() == tokens.surface_subtle
            assert image.pixelColor(image_rect.center()).name() == "#ffffff"
            gap_y = image_rect.top() - 2
            assert image.pixelColor(image_rect.center().x(), gap_y).name() == (
                tokens.surface_subtle
            )
            border = image.pixelColor(image_rect.left(), image_rect.center().y())
            assert border.name() != "#ffffff"
            if theme != "high_contrast":
                shadow = image.pixelColor(
                    image_rect.right() + 1, image_rect.center().y()
                )
                assert shadow.name() != tokens.surface_subtle
            assert (
                contrast_ratio(tokens.border_strong, tokens.surface_subtle) >= 3.0
            )
            sheet = _sheet_image(pages, 220, 284, 1, True)
            assert sheet.pixelColor(110, 142).name() == "#ffffff"
            dark_page = replace(pages[0], page_color_hex="#202020")
            assert _sheet_image([dark_page], 120, 156, 1, False).pixelColor(
                60, 78
            ).name() == "#ffffff"
            assert _sheet_image([dark_page], 120, 156, 1, True).pixelColor(
                60, 78
            ).name() == "#202020"
            assert panel._preview.palette().color(
                panel._preview.backgroundRole()
            ).name() == tokens.surface_subtle
        finally:
            panel.close()
            panel.deleteLater()
            _flush(qapp)


def test_print_preview_default_printer_refresh_and_capabilities(
    qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    pages = _page_list("First page", "Second page")
    pdf_choice = PrinterChoice(
        "Microsoft Print to PDF", "Microsoft Print to PDF (default)", True
    )
    office = PrinterChoice("Office LaserJet", "Office LaserJet", False)
    choices = [pdf_choice, office]

    def fake_choices() -> tuple[PrinterChoice, ...]:
        return tuple(choices)

    caps = {
        "Microsoft Print to PDF": PrinterCapabilities(
            duplex_modes=frozenset({QPrinter.DuplexMode.DuplexNone}),
            color_modes=frozenset(
                {QPrinter.ColorMode.Color, QPrinter.ColorMode.GrayScale}
            ),
            default_page_size=QPageSize(QPageSize.PageSizeId.A4),
            page_size_ids=frozenset(
                {
                    QPageSize.PageSizeId.Letter,
                    QPageSize.PageSizeId.A4,
                    QPageSize.PageSizeId.Legal,
                }
            ),
            properties_available=True,
        ),
        "Office LaserJet": PrinterCapabilities(
            duplex_modes=frozenset(
                {
                    QPrinter.DuplexMode.DuplexNone,
                    QPrinter.DuplexMode.DuplexLongSide,
                    QPrinter.DuplexMode.DuplexShortSide,
                }
            ),
            color_modes=frozenset({QPrinter.ColorMode.Color}),
            default_page_size=QPageSize(QPageSize.PageSizeId.Letter),
            page_size_ids=frozenset({QPageSize.PageSizeId.Letter}),
            properties_available=False,
        ),
    }
    monkeypatch.setattr(print_mod, "available_printer_choices", fake_choices)
    monkeypatch.setattr(
        print_mod, "probe_printer_capabilities", lambda name: caps.get(name)
    )
    panel = PrintPreview(lambda: pages, lambda: True, theme="light")
    panel.resize(900, 720)
    panel.show()
    _flush(qapp)
    try:
        assert panel.printer.currentText() == "Microsoft Print to PDF (default)"
        assert panel.printer.currentData() == "Microsoft Print to PDF"
        assert panel.submit.text() == "Print"
        assert panel.save_pdf_button.text() == "Save these pages as PDF"
        assert panel.properties_button.isEnabled() is True
        assert panel.refresh_printers_button.isEnabled() is True
        assert panel.duplex.itemText(0) == "One-sided"
        assert panel.duplex.itemText(1) == "Long edge"
        assert panel._duplex_model.item(1).isEnabled() is False
        assert panel._duplex_model.item(2).isEnabled() is False
        assert "one-sided" in panel.duplex.toolTip().lower()
        assert panel.grayscale.isEnabled() is True
        scale_texts = [
            panel.scale.itemText(i) for i in range(panel.scale.count())
        ]
        assert scale_texts[:2] == ["No scaling", "Fit to page"]
        assert "A4" in scale_texts and "A5" not in scale_texts

        office_index = panel.printer.findData("Office LaserJet")
        panel.printer.setCurrentIndex(office_index)
        _flush(qapp)
        assert panel._duplex_model.item(1).isEnabled() is True
        assert panel._duplex_model.item(2).isEnabled() is True
        assert panel.grayscale.isEnabled() is False
        assert panel.grayscale.isChecked() is False
        assert panel.properties_button.isEnabled() is False
        scale_texts = [
            panel.scale.itemText(i) for i in range(panel.scale.count())
        ]
        assert "Letter" in scale_texts and "A4" not in scale_texts

        choices.append(PrinterChoice("Second PDF", "Second PDF", False))
        monkeypatch.setattr(
            print_mod,
            "probe_printer_capabilities",
            lambda name: caps.get(name)
            if name in caps
            else PrinterCapabilities(
                duplex_modes=frozenset({QPrinter.DuplexMode.DuplexNone}),
                color_modes=frozenset({QPrinter.ColorMode.Color}),
                properties_available=False,
            ),
        )
        panel.refresh_printers_button.click()
        _flush(qapp)
        assert panel.printer.count() == 3
        assert panel.printer.currentData() == "Office LaserJet"

        choices[:] = [
            PrinterChoice("", "Save as PDF (default)", True, is_pdf_fallback=True)
        ]
        caps[""] = PrinterCapabilities(
            duplex_modes=frozenset({QPrinter.DuplexMode.DuplexNone}),
            color_modes=frozenset(
                {QPrinter.ColorMode.Color, QPrinter.ColorMode.GrayScale}
            ),
            properties_available=False,
        )
        panel.printer.setCurrentIndex(0)
        _flush(qapp)
        panel.refresh_printers_button.click()
        _flush(qapp)
        assert panel.printer.currentText() == "Save as PDF (default)"
        assert panel.submit.text() == "Save as PDF"
        assert panel.properties_button.isEnabled() is False
        assert panel._duplex_model.item(1).isEnabled() is False
        assert available_printer_choices()[0].label.endswith("(default)")
    finally:
        panel.close()
        panel.deleteLater()
        _flush(qapp)


def test_print_preview_controls_summary_and_page_modes(qapp: Any) -> None:
    pages = _page_list("One", "Two", "Three", "Four")
    panel = PrintPreview(
        lambda: pages,
        lambda: True,
        current_page=lambda: 2,
        selection_range=lambda: (3, 4),
        markup_decorations=lambda: EMPTY_REVIEW_DECOS,
        theme="dark",
    )
    panel.resize(900, 720)
    panel.show()
    _flush(qapp)
    try:
        assert panel.summary.text() == "4 of 4 pages will be printed"
        assert "4 pages" in panel.status.text()
        assert panel.collate.isEnabled() is False
        panel.copies.setValue(2)
        _flush(qapp)
        assert panel.collate.isEnabled() is True
        assert panel.summary.text().startswith("4 of 4 pages will be printed")
        assert "2 copies" in panel.summary.text()
        panel.copies.setValue(1)
        assert panel.collate.isEnabled() is False

        assert [panel.n_up.itemData(i) for i in range(panel.n_up.count())] == [
            1,
            2,
            4,
            6,
            9,
            16,
        ]
        panel.n_up.setCurrentIndex(panel.n_up.findData(2))
        _flush(qapp)
        assert panel._model.rowCount() == 2
        panel.n_up.setCurrentIndex(panel.n_up.findData(9))
        _flush(qapp)
        assert panel._model.rowCount() == 1
        panel.n_up.setCurrentIndex(panel.n_up.findData(1))
        _flush(qapp)

        assert panel.orientation.currentText() == "Auto"
        assert panel.sheet_size().height() > panel.sheet_size().width()
        panel.orientation.setCurrentIndex(panel.orientation.findData("landscape"))
        _flush(qapp)
        assert panel.sheet_size().width() > panel.sheet_size().height()
        panel.orientation.setCurrentIndex(panel.orientation.findData("portrait"))
        _flush(qapp)
        assert panel.sheet_size().height() > panel.sheet_size().width()
        panel.orientation.setCurrentIndex(panel.orientation.findData("auto"))
        _flush(qapp)

        assert panel.scale.currentText() == "No scaling"
        assert panel.scale_mode() == "none"
        a4_index = panel.scale.findData("paper:A4")
        letter_index = panel.scale.findData("paper:Letter")
        assert a4_index >= 0 and letter_index >= 0
        panel.scale.setCurrentIndex(a4_index)
        _flush(qapp)
        assert abs(panel._size_ratio - (842.0 / 595.0)) < 0.02
        panel.scale.setCurrentIndex(letter_index)
        _flush(qapp)
        assert abs(panel._size_ratio - (792.0 / 612.0)) < 0.02
        panel.scale.setCurrentIndex(panel.scale.findData("fit"))
        _flush(qapp)
        assert panel.scale_mode() == "fit"
        panel.scale.setCurrentIndex(0)
        _flush(qapp)

        panel.pages_mode.setCurrentIndex(panel.pages_mode.findData("current"))
        _flush(qapp)
        assert panel._model.rowCount() == 1
        assert panel.summary.text() == "1 of 4 pages will be printed"
        panel.pages_mode.setCurrentIndex(panel.pages_mode.findData("selection"))
        _flush(qapp)
        assert panel._model.rowCount() == 2
        assert panel.summary.text() == "2 of 4 pages will be printed"
        panel.range.setText("1, 3-4")
        _flush(qapp)
        assert panel.pages_mode.currentData() == "range"
        assert panel._model.rowCount() == 3
        assert panel.summary.text() == "3 of 4 pages will be printed"
        panel.range.setText("9")
        _flush(qapp)
        assert panel.submit.isEnabled() is False
        assert panel.save_pdf_button.isEnabled() is False
        assert panel.summary.text() == "No pages will be printed."
        panel.range.setText("1, 3-4")
        _flush(qapp)
        panel.parity.setCurrentIndex(panel.parity.findData("odd"))
        _flush(qapp)
        assert panel._model.rowCount() == 2
        assert panel.summary.text() == "2 of 4 pages will be printed"
        panel.parity.setCurrentIndex(panel.parity.findData("even"))
        _flush(qapp)
        assert panel._model.rowCount() == 1
        panel.parity.setCurrentIndex(panel.parity.findData("all"))
        _flush(qapp)

        assert panel.markup.isEnabled() is True
        panel.markup.setChecked(True)
        assert panel.markup_review() == EMPTY_REVIEW_DECOS
        panel.grayscale.setChecked(True)
        _flush(qapp)
        assert panel.grayscale_preview() is True
        panel.copies.setValue(1)
        panel.n_up.setCurrentIndex(panel.n_up.findData(1))
        _flush(qapp)
        panel.range.setText("1, 2")
        _flush(qapp)
        assert panel.summary.text() == "2 of 4 pages will be printed"
        assert panel.pages_mode.currentData() == "range"

        no_callbacks = PrintPreview(lambda: pages[:2], lambda: True, theme="light")
        no_callbacks.resize(900, 720)
        no_callbacks.show()
        _flush(qapp)
        try:
            assert no_callbacks.summary.text() == "2 of 2 pages will be printed"
            assert no_callbacks._pages_model.item(1).isEnabled() is False
            assert no_callbacks._pages_model.item(2).isEnabled() is False
            assert no_callbacks.markup.isEnabled() is False
            assert no_callbacks.range.isEnabled() is False
        finally:
            no_callbacks.close()
            no_callbacks.deleteLater()
            _flush(qapp)
    finally:
        panel.close()
        panel.deleteLater()
        _flush(qapp)


def test_print_preview_pdf_imposition_copies_collate_and_grayscale(
    qapp: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pages = list(_page_list("First page", "Second page"))
    pages[0] = replace(pages[0], page_color_hex="#ff0000")
    panel = PrintPreview(lambda: pages, lambda: True, theme="light")
    panel.resize(900, 720)
    panel.show()
    _flush(qapp)
    color_pdf = tmp_path / "color.pdf"
    gray_pdf = tmp_path / "gray.pdf"
    target = {"path": str(color_pdf)}
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        staticmethod(lambda *_a: (target["path"], "PDF")),
    )
    try:
        assert panel.summary.text() == "2 of 2 pages will be printed"
        panel.n_up.setCurrentIndex(panel.n_up.findData(2))
        panel.copies.setValue(2)
        _flush(qapp)
        panel.save_pdf_button.click()
        _flush(qapp)
        assert color_pdf.is_file()
        assert panel.status.text() == "Saved color.pdf."
        with pymupdf.open(color_pdf) as pdf:
            assert pdf.page_count == 2
            pix = pdf[0].get_pixmap()
            samples = pix.samples
            step = pix.n
            assert any(
                abs(samples[i] - samples[i + 1]) > 30
                for i in range(0, len(samples), step)
            )

        target["path"] = str(gray_pdf)
        panel.grayscale.setChecked(True)
        _flush(qapp)
        panel.save_pdf_button.click()
        _flush(qapp)
        assert gray_pdf.is_file()
        with pymupdf.open(gray_pdf) as pdf:
            assert pdf.page_count == 2
            for index in range(2):
                pix = pdf[index].get_pixmap()
                samples = pix.samples
                step = pix.n
                assert all(
                    abs(samples[i] - samples[i + 1]) <= 3
                    and abs(samples[i + 1] - samples[i + 2]) <= 3
                    for i in range(0, len(samples), step)
                )

        sheet_a = (pages[0],)
        sheet_b = (pages[1],)
        assert _print_job_sheets((sheet_a, sheet_b), 2, True) == (
            sheet_a,
            sheet_b,
            sheet_a,
            sheet_b,
        )
        assert _print_job_sheets((sheet_a, sheet_b), 2, False) == (
            sheet_a,
            sheet_a,
            sheet_b,
            sheet_b,
        )
        assert _print_job_sheets((sheet_a,), 1, True) == (sheet_a,)
    finally:
        panel.close()
        panel.deleteLater()
        _flush(qapp)


def test_print_preview_printer_options_and_markup_review(
    qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    pages = _page_list("First page", "Second page")

    class _FakePrinter:
        PrinterMode = QPrinter.PrinterMode
        DuplexMode = QPrinter.DuplexMode
        ColorMode = QPrinter.ColorMode

        def __init__(self, mode: Any) -> None:
            self.mode = mode
            self.calls: dict[str, Any] = {}

        def setPrinterName(self, name: str) -> None:  # noqa: N802
            self.calls["printer"] = name

        def isValid(self) -> bool:  # noqa: N802
            return True

        def setFullPage(self, full: bool) -> None:  # noqa: N802
            self.calls["full_page"] = full

        def setDocName(self, name: str) -> None:  # noqa: N802
            self.calls["doc"] = name

        def setCopyCount(self, count: int) -> None:  # noqa: N802
            self.calls["copies"] = count

        def setDuplex(self, mode: Any) -> None:  # noqa: N802
            self.calls["duplex"] = mode

        def setColorMode(self, mode: Any) -> None:  # noqa: N802
            self.calls["color"] = mode

        def setPageSize(self, size: Any) -> None:  # noqa: N802
            self.calls["page_size"] = size

        def setPageOrientation(self, orientation: Any) -> None:  # noqa: N802
            self.calls["orientation"] = orientation

    choice = PrinterChoice(
        "Microsoft Print to PDF", "Microsoft Print to PDF (default)", True
    )
    monkeypatch.setattr(print_mod, "available_printer_choices", lambda: (choice,))
    monkeypatch.setattr(
        print_mod,
        "probe_printer_capabilities",
        lambda _name: PrinterCapabilities(
            duplex_modes=frozenset(
                {
                    QPrinter.DuplexMode.DuplexNone,
                    QPrinter.DuplexMode.DuplexLongSide,
                    QPrinter.DuplexMode.DuplexShortSide,
                }
            ),
            color_modes=frozenset(
                {QPrinter.ColorMode.Color, QPrinter.ColorMode.GrayScale}
            ),
            default_page_size=QPageSize(QPageSize.PageSizeId.A4),
            page_size_ids=frozenset(
                {QPageSize.PageSizeId.Letter, QPageSize.PageSizeId.A4}
            ),
            properties_available=True,
        ),
    )
    monkeypatch.setattr(print_mod, "QPrinter", _FakePrinter)
    panel = PrintPreview(
        lambda: pages,
        lambda: True,
        document_title=lambda: "Wired title",
        markup_decorations=lambda: decos,
        theme="light",
    )
    decos = ReviewDecorations(
        comments=(
            ReviewDecoBox(
                page_index=0, x=96, y=96, width=400, height=240, color="#ff0000"
            ),
        )
    )
    panel.resize(900, 720)
    panel.show()
    _flush(qapp)
    try:
        panel.duplex.setCurrentIndex(
            panel.duplex.findData(QPrinter.DuplexMode.DuplexLongSide)
        )
        panel.grayscale.setChecked(True)
        panel.orientation.setCurrentIndex(panel.orientation.findData("landscape"))
        panel.scale.setCurrentIndex(panel.scale.findData("paper:Letter"))
        _flush(qapp)
        painted: list[tuple[Any, Any]] = []
        monkeypatch.setattr(
            panel, "_paint_sheets", lambda device, paper: painted.append((device, paper))
        )
        panel.print_document()
        _flush(qapp)
        assert len(painted) == 1
        printer, paper = painted[0]
        assert isinstance(printer, _FakePrinter)
        assert printer.calls["printer"] == "Microsoft Print to PDF"
        assert printer.calls["full_page"] is True
        assert printer.calls["doc"] == "Wired title"
        assert printer.calls["copies"] == 1
        assert printer.calls["duplex"] == QPrinter.DuplexMode.DuplexLongSide
        assert printer.calls["color"] == QPrinter.ColorMode.GrayScale
        assert printer.calls["page_size"].id() == QPageSize.PageSizeId.Letter
        assert printer.calls["orientation"] == QPageLayout.Orientation.Landscape
        assert paper.landscape is True
        assert panel.status.text() == "Sent to Microsoft Print to PDF."

        assert panel.markup.isEnabled() is True
        before = _image_bytes(_delegate_image(panel))
        panel.markup.setChecked(True)
        _flush(qapp)
        assert panel.markup_review() is decos
        after = _image_bytes(_delegate_image(panel))
        assert after != before
        with_review = _page_image(pages[0], 200, 258, True, review=decos)
        plain = _page_image(pages[0], 200, 258, True)
        assert _image_bytes(with_review) != _image_bytes(plain)
    finally:
        panel.close()
        panel.deleteLater()
        _flush(qapp)


def test_print_preview_mobile_stack_scroll_and_touch_targets(
    qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    pages = _page_list("One", "Two")
    choice = PrinterChoice(
        "Microsoft Print to PDF", "Microsoft Print to PDF (default)", True
    )
    monkeypatch.setattr(print_mod, "available_printer_choices", lambda: (choice,))
    monkeypatch.setattr(print_mod, "probe_printer_capabilities", lambda _n: None)
    host = QWidget()
    outer = QVBoxLayout(host)
    outer.setContentsMargins(0, 0, 0, 0)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    panel = PrintPreview(lambda: pages, lambda: True, theme="dark")
    scroll.setWidget(panel)
    outer.addWidget(scroll)
    host.resize(360, 640)
    host.show()
    _flush(qapp, 6)
    try:
        assert panel._root_layout.direction() == panel._root_layout.Direction.TopToBottom
        assert panel._form.rowWrapPolicy() == panel._form.RowWrapPolicy.WrapAllRows
        assert panel._preview.minimumHeight() >= 300
        assert scroll.verticalScrollBar().maximum() > 0
        assert panel.width() <= 362
        _assert_no_horizontal_overflow(panel)
        for button in (
            panel.refresh_printers_button,
            panel.properties_button,
            panel.submit,
            panel.save_pdf_button,
            panel.refresh_preview_button,
            panel.zoom_out_btn,
            panel.zoom_in_btn,
            panel.zoom_fit_btn,
        ):
            assert button.height() >= 44, button.objectName()
        for field in (
            panel.printer,
            panel.pages_mode,
            panel.range,
            panel.parity,
            panel.copies,
            panel.duplex,
            panel.orientation,
            panel.n_up,
            panel.scale,
            panel.zoom,
        ):
            assert field.height() >= 44, field.objectName()
        assert panel._scroller is not None
        panel.zoom.setValue(120)
        _flush(qapp)
        scroll_bar = panel._preview.verticalScrollBar()
        scroll_bar.setValue(0)
        _flush(qapp)
        _send_wheel(panel._preview.viewport(), QPoint(0, -120))
        panel.finish_scroll_animation()
        assert scroll_bar.value() > 0
    finally:
        host.close()
        host.deleteLater()
        _flush(qapp)


def test_print_and_recover_editor_wiring_exposes_callbacks_and_continue(
    build: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, qapp: Any
) -> None:
    monkeypatch.setenv("SOLIDWRITING_CONFIG_HOME", str(tmp_path))
    doc = doc_of("First page", "Second page", "Third page")
    first, *rest = doc.blocks
    later = tuple(
        replace(block, style=replace(block.style, page_break_before=True))
        for block in rest
        if isinstance(block, Paragraph)
    )
    editor = build(doc=replace(doc, blocks=(first, *later)))
    editor.window.show()
    editor.open_print_preview()
    panel = editor._backstage._stack.currentWidget()
    assert isinstance(panel, PrintPreview)
    _flush(qapp)
    assert panel.markup.isEnabled() is True
    assert panel._pages_model.item(1).isEnabled() is True
    panel.pages_mode.setCurrentIndex(panel.pages_mode.findData("current"))
    _flush(qapp)
    assert panel._model.rowCount() == 1
    assert panel.summary.text().startswith("1 of 3 pages will be printed")
    editor.close_start_screen()

    store: RecoveryStore = editor.recovery_session().store
    draft_id = "b" * 32
    store.save(draft_id, "Draft", doc_of("Recovery copy text"), {})
    editor.open_start_screen(page="recover")
    page = editor._backstage._stack.currentWidget()
    assert isinstance(page, RecoverPage)
    assert page.continue_button is not None
    page.continue_button.click()
    _flush(qapp)
    assert editor._start_screen is None

    editor.open_start_screen(page="recover")
    page = editor._backstage._stack.currentWidget()
    assert isinstance(page, RecoverPage)
    page.restore_button.click()
    _flush(qapp)
    assert editor.current_plain_text() == "Recovery copy text"
    assert editor._save_path is None
    assert "unsaved copy" in editor.flash_item.text().lower()


def test_recover_page_top_actions_copy_semantics_and_continue(
    qapp: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = RecoveryStore(tmp_path)
    for index in range(2):
        store.save(
            f"{index + 1:032x}",
            f"Draft {index + 1}",
            doc_of(f"Recovery preview text {index + 1}"),
            {},
        )
    restored: list[str] = []
    continued: list[bool] = []
    page = RecoverPage(
        store,
        restored.append,
        theme="light",
        continue_without_restoring=lambda: continued.append(True),
    )
    page.resize(900, 600)
    page.show()
    _flush(qapp)
    try:
        assert page.layout() is page._root_layout
        assert page._actions.parent() is page._card.layout()
        assert page._restore_note.text() == (
            "Restore opens an unsaved copy. Your original file stays unchanged."
        )
        assert page.list.count() == 2
        assert "Recovery preview text" in page.list.item(0).text()
        expected_id = store.drafts()[0].id
        list_y = page.list.mapTo(page, QPoint(0, 0)).y()
        for button in (page.restore_button, page.discard_button):
            assert button.mapTo(page, QPoint(0, 0)).y() < list_y
        assert page.continue_button is not None
        assert page.continue_button.mapTo(page, QPoint(0, 0)).y() < list_y
        assert page.restore_button.isEnabled() is True
        assert page.discard_button.isEnabled() is True
        page.restore_button.click()
        _flush(qapp)
        assert restored == [expected_id]
        page.continue_button.click()
        assert continued == [True]

        store.save("f" * 32, "Newest draft", doc_of("Fresh snippet"), {})
        page.refresh_button.click()
        _flush(qapp)
        assert page.list.count() == 3

        calls: list[tuple[Any, ...]] = []

        def answer_no(*args: Any, **_kwargs: Any) -> QMessageBox.StandardButton:
            calls.append(args)
            return QMessageBox.StandardButton.No

        monkeypatch.setattr(QMessageBox, "question", staticmethod(answer_no))
        before = len(store.drafts())
        page.discard_button.click()
        _flush(qapp)
        assert len(store.drafts()) == before
        assert calls
        assert "original files" in str(calls[0][2]).lower()
        assert "unaffected" in str(calls[0][2]).lower()
        assert calls[0][1] == "Delete Local Copy"

        _yes(monkeypatch)
        page.discard_button.click()
        _flush(qapp)
        assert len(store.drafts()) == before - 1
        assert page.list.count() == before - 1
    finally:
        page.close()
        page.deleteLater()
        _flush(qapp)


def test_recover_page_theme_row_tokens_hover_selection_and_scroll(
    qapp: Any, tmp_path: Path
) -> None:
    store = RecoveryStore(tmp_path)
    for index in range(8):
        store.save(
            f"{index + 1:032x}",
            f"Draft {index + 1}",
            doc_of(f"Preview snippet {index + 1}"),
            {},
        )
    page = RecoverPage(store, lambda _draft_id: None, theme="light")
    page.resize(760, 420)
    page.show()
    _flush(qapp)
    try:
        index = page.list.model().index(0, 0)
        drafts = store.drafts()
        assert index.data(Qt.ItemDataRole.UserRole + 2)
        assert index.data(Qt.ItemDataRole.UserRole + 3) == drafts[0].preview
        assert "Preview snippet" in drafts[0].preview
        for theme in THEME_NAMES:
            tokens = tokens_for(theme)
            page.apply_theme(theme)
            _flush(qapp)
            for flag, expected in (
                (QStyle.StateFlag.State_Selected, tokens.selection_fill),
                (QStyle.StateFlag.State_MouseOver, tokens.surface_hover),
                (QStyle.StateFlag.State_Enabled, tokens.surface_card),
            ):
                image = QImage(360, 68, QImage.Format.Format_RGB32)
                image.fill(QColor("#000000"))
                painter = QPainter(image)
                option = QStyleOptionViewItem()
                option.rect = QRect(0, 0, 360, 68)
                option.state = flag
                option.font = page.font()
                try:
                    page._draft_delegate.paint(
                        painter,
                        option,
                        page.list.model().index(0, 0),
                    )
                finally:
                    painter.end()
                assert image.pixelColor(180, 58).name() == expected, (
                    theme,
                    flag,
                )
        assert page._draft_delegate.sizeHint(
            QStyleOptionViewItem(), page.list.model().index(0, 0)
        ).height() >= 44
        assert isinstance(
            getattr(page.list, "_sw_kinetic_scroller", None),
            KineticScrollController,
        )
        bar = page.list.verticalScrollBar()
        assert bar.maximum() > bar.minimum()
        bar.setValue(0)
        _flush(qapp)
        _touch_drag(page.list.viewport(), 0, -90)
        finish_touch_scroll(page.list)
        assert bar.value() > 0
        bar.setValue(0)
        _flush(qapp)
        _send_wheel(page.list.viewport(), QPoint(0, -120))
        page.finish_scroll_animation()
        assert bar.value() > 0
    finally:
        page.close()
        page.deleteLater()
        _flush(qapp)


def test_recover_page_phone_touch_targets_and_no_horizontal_overflow(
    qapp: Any, tmp_path: Path
) -> None:
    store = RecoveryStore(tmp_path)
    for index in range(2):
        store.save(
            f"{index + 1:032x}",
            f"Draft {index + 1}",
            doc_of("Phone recovery preview " * 4),
            {},
        )
    for width, height in ((360, 640), (390, 844)):
        host = QWidget()
        layout = QVBoxLayout(host)
        layout.setContentsMargins(0, 0, 0, 0)
        page = RecoverPage(
            store,
            lambda _draft_id: None,
            theme="slate",
            continue_without_restoring=lambda: None,
        )
        layout.addWidget(page)
        host.resize(width, height)
        host.show()
        _flush(qapp)
        try:
            assert page._compact is True
            assert page._restore_note.height() <= 80
            assert page._restore_note.width() >= page.width() - 40
            _assert_no_horizontal_overflow(page)
            buttons = [
                page.restore_button,
                page.discard_button,
                page.refresh_button,
            ]
            if page.continue_button is not None:
                buttons.append(page.continue_button)
            for button in buttons:
                assert button.height() >= 44, button.objectName()
                pos = button.mapTo(page, QPoint(0, 0))
                assert 0 <= pos.x() and pos.x() + button.width() <= page.width() + 1
                assert pos.y() + button.height() <= height
            restore_y = page.restore_button.mapTo(page, QPoint(0, 0)).y()
            discard_y = page.discard_button.mapTo(page, QPoint(0, 0)).y()
            list_y = page.list.mapTo(page, QPoint(0, 0)).y()
            assert restore_y < discard_y < list_y
        finally:
            host.close()
            host.deleteLater()
            _flush(qapp)
