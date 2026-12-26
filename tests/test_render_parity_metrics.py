# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for PDF visual and layout parity metrics."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pymupdf

_SCRIPT = Path(__file__).resolve().parent.parent / "tools" / "render_parity_metrics.py"
_SPEC = importlib.util.spec_from_file_location("render_parity_metrics", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
_MOD = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _MOD
_SPEC.loader.exec_module(_MOD)


def _make_pdf(lines: list[tuple[float, float, str]]) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    for x, y, text in lines:
        page.insert_text((x, y), text, fontsize=12)
    data = doc.tobytes()
    doc.close()
    return bytes(data)


def test_render_parity_metrics_identical_pdfs_report_perfect_scores() -> None:
    pdf = _make_pdf([(72.0, 100.0, "Alpha line one"), (72.0, 120.0, "Beta line two")])
    report = _MOD.compare_pdfs(pdf, pdf, dpi=150)
    assert report.page_delta == 0
    assert report.compared_pages == 1
    assert report.mean_pixel_diff_pct == 0.0
    assert report.mean_ssim == 1.0
    assert report.mean_delta_e == 0.0
    assert report.max_delta_e == 0.0
    assert report.mean_same_break_pct == 100.0
    assert report.median_abs_dy_px == 0.0
    assert report.page_start_same_pct == 100.0
    assert report.max_page_size_delta_pt == 0.0
    assert report.max_ink_margin_drift_px == 0.0
    assert report.mean_word_recall_pct == 100.0
    assert report.total_missing_words == 0
    assert report.total_corrupt_glyphs == 0
    assert report.max_font_size_delta_pt == 0.0


def test_render_parity_metrics_detects_shift_delta_e_and_writes_overlay(tmp_path: Path) -> None:
    ref_pdf = _make_pdf([(72.0, 100.0, "Alpha line one"), (72.0, 120.0, "Beta line two")])
    cand_pdf = _make_pdf([(72.0, 118.0, "Alpha line one"), (72.0, 138.0, "Beta line two")])
    report = _MOD.compare_pdfs(
        ref_pdf,
        cand_pdf,
        dpi=150,
        diff_dir=tmp_path,
        diff_prefix="shift",
    )
    assert report.page_delta == 0
    assert report.mean_pixel_diff_pct > 0.0
    assert report.mean_ssim < 1.0
    assert report.max_delta_e > 10.0
    assert report.mean_same_break_pct == 100.0
    assert report.median_abs_dy_px > 20.0
    assert report.max_ink_margin_drift_px > 20.0
    assert report.mean_word_recall_pct == 100.0
    assert report.pages[0].diff_png_path is not None
    assert Path(report.pages[0].diff_png_path).exists()


def test_render_parity_metrics_detects_missing_words_size_delta_and_samples_anchors() -> None:
    ref_pdf = _make_pdf([(72.0, 100.0, "Header title"), (72.0, 130.0, "Footer note")])
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)  # Letter instead of A4
    page.insert_text((72.0, 100.0), "Header title", fontsize=16)
    cand_pdf = bytes(doc.tobytes())
    doc.close()

    report = _MOD.compare_pdfs(ref_pdf, cand_pdf, dpi=150)
    assert report.max_page_size_delta_pt >= 15.0
    assert report.total_missing_words == 2
    assert report.mean_word_recall_pct == 50.0
    assert report.max_font_size_delta_pt >= 3.5
    assert _MOD.select_sample_page_indices(50, 10) == [0, 1, 2, 3, 4, 5, 6, 7, 25, 49]
