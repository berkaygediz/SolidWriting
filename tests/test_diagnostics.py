# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Diagnostics: inert by default, JSONL when explicitly enabled."""

from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from solidwriting.diagnostics import Diagnostics
from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)


def _events(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _small_doc() -> Document:
    char = CharStyle(
        font_family="Georgia, serif",
        font_size_px=16,
        bold=False,
        italic=False,
        underline=False,
        strikethrough=False,
        color="#000000",
    )
    body = ParaStyle(
        align="left",
        line_height=1,
        space_before_px=0,
        space_after_px=0,
        indent_first_line_px=0,
        indent_left_px=0,
    )
    paragraph = Paragraph(
        id="diag-p1",
        revision=0,
        runs=(Run(text="hello diagnostics", style=char),),
        style=body,
    )
    section = SectionProps(
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
    )
    return Document(section=section, blocks=(paragraph,))


def test_disabled_diagnostics_is_a_no_op(tmp_path: Path) -> None:
    log = tmp_path / "off.log"
    diagnostics = Diagnostics(log, enabled=False, watchdog=False)
    diagnostics.begin_pass(SimpleNamespace(blocks=[1, 2, 3]))
    tick = diagnostics.begin_tick()
    diagnostics.progress(1, 3, 0)
    diagnostics.mark("ignored")
    diagnostics.end_tick(tick)
    diagnostics.end_pass("complete")
    diagnostics.summary()
    diagnostics.close()
    assert not log.exists()


def test_enabled_diagnostics_writes_pass_tick_phase_and_summary(
    tmp_path: Path,
) -> None:
    log = tmp_path / "diag.log"
    diagnostics = Diagnostics(
        log,
        enabled=True,
        watchdog=False,
        stack_timeout_s=0,
    )
    diagnostics._slow_tick_s = 0.0
    try:
        diagnostics.begin_pass(SimpleNamespace(blocks=[1, 2, 3]), kind="test")
        tick = diagnostics.begin_tick()
        diagnostics.phase("measure", blocks=3)
        diagnostics.progress(1, 3, 0)
        diagnostics.progress(1, 3, 0)  # duplicate bucket is throttled
        diagnostics.mark("marker", value=7)
        with diagnostics.timed("span", slow_ms=-1):
            pass
        diagnostics.end_tick(tick, outcome="ok")
        diagnostics.end_pass("complete", pages=2)
        diagnostics.summary()
    finally:
        diagnostics.close()

    events = _events(log)
    kinds = [event["kind"] for event in events]
    assert kinds.count("pass_begin") == 1
    assert kinds.count("pass_end") == 1
    assert kinds.count("tick") == 1
    assert kinds.count("phase") == 1
    assert kinds.count("progress") == 1
    assert kinds.count("marker") == 1
    assert kinds.count("span") == 1
    assert kinds.count("summary") >= 1
    assert all(event["pid"] == diagnostics._pid for event in events)
    assert all("ws_mb" in event and "cpu_s" in event for event in events)
    assert next(e for e in events if e["kind"] == "pass_begin")["blocks"] == 3
    pass_end = next(e for e in events if e["kind"] == "pass_end")
    assert pass_end["outcome"] == "complete"
    assert "peak_ws_mb" in pass_end and "peak_private_mb" in pass_end


def test_tick_started_before_begin_pass_is_still_timed(tmp_path: Path) -> None:
    log = tmp_path / "first-tick.log"
    diagnostics = Diagnostics(
        log,
        enabled=True,
        watchdog=False,
        stack_timeout_s=0,
    )
    diagnostics._slow_tick_s = 0.0
    try:
        tick = diagnostics.begin_tick()
        diagnostics.begin_pass(SimpleNamespace(blocks=[1]))
        diagnostics.end_tick(tick)
        diagnostics.end_pass("complete")
    finally:
        diagnostics.close()
    ticks = [event for event in _events(log) if event["kind"] == "tick"]
    assert len(ticks) == 1


def test_layout_pass_ends_complete_without_generator_exit_error(
    tmp_path: Path, monkeypatch: Any
) -> None:
    log = tmp_path / "layout.log"
    diagnostics = Diagnostics(
        log,
        enabled=True,
        watchdog=False,
        stack_timeout_s=0,
    )
    monkeypatch.setattr("solidwriting.layout.engine.diag", diagnostics)
    try:
        tree = create_layout_engine().layout(_small_doc())
        assert tree.pages
    finally:
        diagnostics.close()

    events = _events(log)
    ends = [event for event in events if event["kind"] == "pass_end"]
    assert ends
    assert ends[-1]["outcome"] == "complete"
    assert not [event for event in events if event["kind"] == "exception"]


def test_watchdog_records_a_stalled_main_thread(
    tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setenv("SW_DIAG_STALL_SECONDS", "0.5")
    log = tmp_path / "stall.log"
    diagnostics = Diagnostics(
        log,
        enabled=True,
        watchdog=True,
        stack_timeout_s=0,
    )
    try:
        diagnostics.begin_pass(SimpleNamespace(blocks=[1]))
        time.sleep(2.0)
        diagnostics.end_pass("complete")
    finally:
        diagnostics.close()

    stalls = [event for event in _events(log) if event["kind"] == "stall"]
    assert stalls
    assert stalls[0]["state"] == "stall_begin"
    assert stalls[0]["silent_s"] >= 0.5
    assert stalls[0]["stack"]


def test_exception_span_is_logged_and_reraised(tmp_path: Path) -> None:
    log = tmp_path / "exc.log"
    diagnostics = Diagnostics(
        log,
        enabled=True,
        watchdog=False,
        stack_timeout_s=0,
    )
    try:
        try:
            with diagnostics.timed("typing", slow_ms=100):
                raise RuntimeError("boom")
        except RuntimeError:
            pass
    finally:
        diagnostics.close()

    events = _events(log)
    assert any(
        event["kind"] == "exception"
        and event["label"] == "typing"
        and event["exception"] == "RuntimeError"
        for event in events
    )


def test_disabled_singleton_is_inert() -> None:
    from solidwriting import diagnostics as module

    previous = module.diag.enabled
    try:
        module.diag.enabled = False
        module.diag.begin_pass(SimpleNamespace(blocks=[1]))
        module.diag.mark("noop")
        module.diag.end_pass("complete")
    finally:
        module.diag.enabled = previous
