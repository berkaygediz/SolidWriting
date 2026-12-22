# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for the extreme-scale layout measurement harness."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools import extreme_layout_measure as harness


def test_synthetic_scale_document_builds_requested_blocks() -> None:
    doc = harness.synthetic_scale_document(7)
    assert len(doc.blocks) == 7
    assert doc.blocks[0].id == "scale_0"
    assert doc.blocks[-1].id == "scale_6"
    with pytest.raises(ValueError):
        harness.synthetic_scale_document(0)


def test_parser_defaults_target_extreme_page_scale() -> None:
    args = harness.build_parser().parse_args([])
    assert args.target_pages == 600_000
    assert args.blocks is None
    assert args.slice_ms == harness.DEFAULT_SLICE_MS
    assert args.max_seconds == 0.0


def test_extreme_measure_completes_a_light_target(tmp_path: Path) -> None:
    output = tmp_path / "extreme.json"
    exit_code = harness.main(
        ["--blocks", "120", "--slice-ms", "5", "--output", str(output)]
    )
    assert exit_code == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["tool"] == "extreme_layout_measure"
    assert report["blocks"] == 120
    assert report["completed"] is True
    assert report["timed_out"] is False
    assert report["error"] is None
    assert report["pages"] is not None and report["pages"] >= 1
    assert report["layout_elapsed_s"] >= 0.0
    assert report["build_elapsed_s"] >= 0.0
    assert report["system_before"]
    assert report["system_after"]


def test_process_peaks_report_numeric_values() -> None:
    peaks = harness.process_peaks_mib()
    assert set(peaks) == {"peak_working_set_mib", "peak_pagefile_mib"}
    for value in peaks.values():
        assert value is None or value >= 0.0
    assert peaks["peak_working_set_mib"] is not None
