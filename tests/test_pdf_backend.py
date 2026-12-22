# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the ReportLab-only PDF document factory."""

from __future__ import annotations

import importlib
import importlib.util

import pytest

from solidwriting.formats.pdf.backend import create_document
from solidwriting.formats.pdf.pdf_document import PdfDocument


@pytest.fixture(autouse=True)
def clear_backend_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SW_PDF_BACKEND", raising=False)


def test_create_document_defaults_to_reportlab() -> None:
    document = create_document(compress=False)

    assert isinstance(document, PdfDocument)


def test_sw_pdf_backend_fpdf2_environment_variable_is_ignored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SW_PDF_BACKEND", "fpdf2")

    document = create_document(compress=False)

    assert isinstance(document, PdfDocument)


def test_unknown_sw_pdf_backend_environment_variable_is_ignored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SW_PDF_BACKEND", "weasyprint")

    document = create_document(compress=False)

    assert isinstance(document, PdfDocument)


def test_fpdf_document_module_is_removed() -> None:
    assert importlib.util.find_spec("solidwriting.formats.pdf.fpdf_document") is None


def test_package_exports_only_reportlab_document_factory() -> None:
    package = importlib.import_module("solidwriting.formats.pdf")

    assert callable(package.create_document)
    assert not hasattr(package, "PDF_BACKEND_ENV")
    assert not hasattr(package, "PdfBackendError")
    assert not hasattr(package, "selected_pdf_backend")
