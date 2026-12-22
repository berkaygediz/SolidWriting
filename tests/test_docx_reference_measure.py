# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Unit tests for the safe isolated reference word-processor COM synthetic measurement harness."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from tools import docx_reference_measure as harness


def test_docx_reference_harness_fixture_set_covers_core_categories() -> None:
    fixtures = harness.docx_fixtures()
    assert set(fixtures) == {
        "typography",
        "table",
        "equation",
        "shape",
        "floating_image",
        "mid_section_bands",
    }
    assert len(harness.docx_fixture_images()) == 1


def test_docx_reference_harness_measure_records_routes_and_doc_binary(
    tmp_path: Path, monkeypatch
) -> None:
    def fake_word_com(
        input_path: Path, pdf_path: Path, *, doc_out_path: Path | None = None
    ) -> str:
        pdf_path.write_bytes(b"reference pdf")
        if doc_out_path is not None:
            doc_out_path.write_bytes(b"reference doc binary")
        return "16.0 (Build 17928)"

    monkeypatch.setattr(harness, "run_reference_com_export", fake_word_com)
    monkeypatch.setattr(
        harness,
        "run_export",
        lambda doc, fmt, **kwargs: SimpleNamespace(bytes=b"docx", warnings=()),
    )
    monkeypatch.setattr(
        harness,
        "run_import",
        lambda data, **kwargs: SimpleNamespace(doc=object(), media=(), warnings=()),
    )
    monkeypatch.setattr(
        harness,
        "run_pdf_export",
        lambda doc, images=None: SimpleNamespace(bytes=b"sw pdf", warnings=()),
    )
    monkeypatch.setattr(
        harness, "inspect_pdf", lambda data, markers: {"markers": list(markers)}
    )
    monkeypatch.setattr(
        harness,
        "compare_pdf_pixels",
        lambda sw, ref: {"dpi": 150, "status": "ok", "pages": []},
    )

    report_path = harness.measure(tmp_path / "out", include_doc_binary=True)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["reference_version"] == "16.0 (Build 17928)"
    assert set(report["fixtures"]) == set(harness.docx_fixtures())
    assert "doc_binary" in report["fixtures"]["typography"]
    assert "doc_binary" in report["fixtures"]["table"]
    assert "doc_binary" not in report["fixtures"]["equation"]
