# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors

"""Regression tests for the performance suite gate logic."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest


def _load_perf_suite() -> ModuleType:
    path = Path(__file__).resolve().parents[1] / "tools" / "perf_suite.py"
    spec = importlib.util.spec_from_file_location("perf_suite_test_target", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_perf_gate_rejects_ten_percent_or_greater_slowdown() -> None:
    suite = _load_perf_suite()
    baseline = {
        "measurements": [
            {
                "name": "typing",
                "wall_s": {"median": 1.0},
                "peak_rss_mib": {"median": 100.0},
            }
        ]
    }
    current = {
        "measurements": [
            {
                "name": "typing",
                "wall_s": {"median": 1.11},
                "peak_rss_mib": {"median": 110.5},
            }
        ]
    }
    failures = suite.compare_with_baseline(baseline, current)
    assert len(failures) == 2
    assert "typing.wall_s" in failures[0]
    assert "typing.peak_rss_mib" in failures[1]


def test_perf_gate_ignores_non_critical_cases_and_small_noise() -> None:
    suite = _load_perf_suite()
    baseline = {
        "measurements": [
            {"name": "typing", "wall_s": {"median": 1.0}},
            {"name": "optional_probe", "wall_s": {"median": 1.0}},
        ]
    }
    current = {
        "measurements": [
            {"name": "typing", "wall_s": {"median": 1.05}},
            {"name": "optional_probe", "wall_s": {"median": 2.0}},
        ]
    }
    assert suite.compare_with_baseline(baseline, current) == []


def test_perf_suite_reports_reference_budgets_as_report_only() -> None:
    suite = _load_perf_suite()
    paint = suite.Measurement("paint_visible_frame")
    paint.add(0.010, 0.010)
    typing = suite.Measurement("typing_burst_50")
    typing.add(2.5, 2.4)
    rows = suite.reference_budget_rows([paint, typing])
    by_case = {row["case"]: row for row in rows}
    assert by_case["paint_visible_frame"]["budget_s"] == 0.016
    assert by_case["paint_visible_frame"]["within_budget"] is True
    assert by_case["typing_burst_50"]["budget_s"] == 2.0
    assert by_case["typing_burst_50"]["within_budget"] is False
    assert by_case["typing_burst_500"]["budget_s"] == 1.0
    assert by_case["typing_burst_500"]["measured_median_s"] is None
    assert all(row["scope"] == "fixed reference hardware only" for row in rows)
    report = {
        "fixture": "",
        "fixture_sha256": "",
        "repeats": 3,
        "environment": {
            "commit": "",
            "worktree_sha256": "",
            "python": "3",
            "pyside6": "test",
        },
        "load": {},
        "measurements": [paint.summary(), typing.summary()],
        "reference_budgets": rows,
    }
    markdown = suite.render_markdown(report)
    assert "Fixed-reference interaction budgets" in markdown
    assert "fixed reference hardware only" in markdown
    assert "never pytest assertions" in markdown
    assert "| paint_visible_frame | 0.016 |" in markdown
    assert "| typing_burst_50 | 2.000 | 2.5000 | no |" in markdown


def test_perf_suite_requires_three_repeats() -> None:
    suite = _load_perf_suite()
    with pytest.raises(SystemExit):
        suite.main(["--repeats", "2"])
