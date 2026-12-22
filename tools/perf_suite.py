# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Reproducible baseline suite for the release performance gate.

The suite measures the product paths named by the 1.0 plan with three repeats per case, a
memory-pressure guard and a JSON/Markdown report. ``--baseline`` compares a fresh run with an
earlier report and fails when a critical case slows down or grows in memory by more than ten
percent.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(__file__).resolve().parent
for path in (ROOT, TOOLS):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from perf_baseline import (  # noqa: E402
    MAX_MEMORY_LOAD_PERCENT,
    load_problem,
    machine_load,
    measure_copy,
    measure_layout,
    peak_rss_bytes,
    sha256_of,
)

from solidwriting.editor.commands import insert_text  # noqa: E402
from solidwriting.editor.runtime import EditorRuntime  # noqa: E402
from solidwriting.formats.docx.pipeline import RunImportOpts, run_import  # noqa: E402
from solidwriting.formats.export_pipeline import run_export  # noqa: E402
from solidwriting.model.document import (  # noqa: E402
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.persist_serialize import (  # noqa: E402
    SNAPSHOT_VERSION,
    SerializedDocument,
    from_json,
    to_json,
)
from solidwriting.model.position import DocPosition, DocSelection  # noqa: E402
from solidwriting.model.recovery import RecoveryStore  # noqa: E402
from solidwriting.model.text import text_of_runs  # noqa: E402

CHAR = CharStyle("Calibri", 14.0, False, False, False, False, "#111111")
PARA = ParaStyle("left", 1.15, 0.0, 2.0, 0.0, 0.0)
SECTION = SectionProps(816.0, 1056.0, PageMargins(72.0, 72.0, 72.0, 72.0))

#: Fixed-reference hardware interaction budgets in seconds. The report compares
#: medians against these values for the reference machine in
#: ``docs/PERFORMANCE.md``; pytest never enforces them or skips on CPU load.
REFERENCE_BUDGETS_S: dict[str, float] = {
    "paint_visible_frame": 0.016,
    "typing_burst_50": 2.0,
    "typing_burst_500": 1.0,
}
REFERENCE_SCOPE = "fixed reference hardware only"
REFERENCE_HARDWARE_NOTE = (
    "Report data for fixed reference hardware only; wall-clock budgets are "
    "never pytest assertions or CI gates"
)

#: Cases whose regression fails the performance gate.
CRITICAL_CASES = frozenset(
    {
        "cold_mount",
        "warm_mount",
        "idle_cpu",
        "idle_rss",
        "synthetic_10k_layout",
        "fixture_import",
        "fixture_layout",
        "typing",
        "scroll_zoom",
        "export_docx",
        "export_odt",
        "export_pdf",
        "autosave",
        "recovery",
        "copy_paste",
        "paint_visible_frame",
        "typing_burst_50",
        "typing_burst_500",
    }
)


@dataclass(slots=True)
class Measurement:
    """Repeated measurements of one case: wall seconds, CPU seconds, peak RSS."""

    name: str
    wall_s: list[float] = field(default_factory=list)
    cpu_s: list[float] = field(default_factory=list)
    peak_rss_mib: list[float] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)

    def add(self, wall: float, cpu: float, **detail: Any) -> None:
        self.wall_s.append(round(wall, 6))
        self.cpu_s.append(round(cpu, 6))
        self.peak_rss_mib.append(round(peak_rss_bytes() / 1048576, 2))
        self.details.update(detail)

    def summary(self) -> dict[str, Any]:
        def stats(values: list[float]) -> dict[str, float]:
            if not values:
                return {}
            return {
                "median": round(statistics.median(values), 6),
                "min": round(min(values), 6),
                "max": round(max(values), 6),
                "repeats": len(values),
            }

        return {
            "name": self.name,
            "wall_s": stats(self.wall_s),
            "cpu_s": stats(self.cpu_s),
            "peak_rss_mib": stats(self.peak_rss_mib),
            "detail": self.details,
        }


def current_rss_mib() -> float:
    """Resident set of the current process (not the high-water mark)."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        class _Counters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        info = kernel32.K32GetProcessMemoryInfo
        info.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_Counters),
            wintypes.DWORD,
        ]
        info.restype = wintypes.BOOL
        current = kernel32.GetCurrentProcess
        current.restype = wintypes.HANDLE
        counters = _Counters()
        counters.cb = ctypes.sizeof(_Counters)
        if info(current(), ctypes.byref(counters), counters.cb):
            return round(int(counters.WorkingSetSize) / 1048576, 2)
        return 0.0
    try:
        pages = int(Path("/proc/self/statm").read_text(encoding="ascii").split()[1])
        return round(pages * os.sysconf("SC_PAGE_SIZE") / 1048576, 2)
    except (OSError, ValueError, AttributeError):
        return 0.0


def environment_info() -> dict[str, Any]:
    """Machine, runtime and worktree identity so reports stay comparable."""
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain=v1", "-z"],
            cwd=ROOT,
            capture_output=True,
            check=False,
        ).stdout
    except OSError:
        commit = ""
        status = b""
    try:
        import PySide6

        pyside = PySide6.__version__
    except Exception:  # pragma: no cover - measured only with Qt installed
        pyside = "unavailable"
    return {
        "system": platform.system(),
        "release": platform.release(),
        "version": platform.version(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "cpu_count": os.cpu_count(),
        "python": platform.python_version(),
        "pyside6": pyside,
        "commit": commit,
        "worktree_sha256": hashlib.sha256(status).hexdigest(),
        "recorded": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "memory_load_percent": machine_load().get("memory_load_percent"),
    }


def synthetic_document(blocks: int = 10_000) -> Document:
    """A deterministic multi-page document with the requested block count."""
    return Document(
        section=SECTION,
        blocks=tuple(
            Paragraph(
                id=f"bench_{i}",
                revision=0,
                runs=(Run(f"Benchmark paragraph {i} with a short line of text.", CHAR),),
                style=PARA,
            )
            for i in range(blocks)
        ),
    )


_PAINT_CHAR = CharStyle(
    "Georgia, serif", 16.0, False, False, False, False, "#000000"
)
_PAINT_PARA = ParaStyle(
    align="left",
    line_height=1.0,
    space_before_px=0.0,
    space_after_px=0.0,
    indent_first_line_px=0.0,
    indent_left_px=0.0,
)
_PAINT_SECTION = SectionProps(
    816.0,
    1056.0,
    PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0),
)
_PAINT_SENTENCE = (
    "The quick brown fox jumps over the lazy dog while the printing press "
    "turns text into pixels, line after line, page after page. "
)


def paint_fixture_document(paragraphs: int = 1100) -> Document:
    """The deterministic 98+-page fixture used for the visible paint budget."""
    return Document(
        section=_PAINT_SECTION,
        blocks=tuple(
            Paragraph(
                id=f"paint_p{i}",
                revision=0,
                runs=(Run(text=_PAINT_SENTENCE * 2, style=_PAINT_CHAR),),
                style=_PAINT_PARA,
            )
            for i in range(paragraphs)
        ),
    )


def measure_visible_paint(repeats: int) -> Measurement:
    """Warm visible-set repaint frame time on the offscreen paint stack."""
    from PySide6.QtWidgets import QApplication

    from solidwriting.layout.engine import create_layout_engine
    from solidwriting.layout.metrics import swap_measure_context
    from solidwriting.ui.scene import PaintView

    _app = QApplication.instance() or QApplication([])
    del _app
    measurement = Measurement("paint_visible_frame")
    previous = swap_measure_context(None)
    view = PaintView()
    try:
        view.show()
        view.resize(1280, 860)
        tree = create_layout_engine().layout(paint_fixture_document())
        view.layer.set_tree(tree)
        view.layer.flush()
        for _ in range(5):
            view.layer.repaint_all_live()
            view.layer.flush()
        for _ in range(repeats):
            wall = time.perf_counter()
            cpu = time.process_time()
            view.layer.repaint_all_live()
            view.layer.flush()
            measurement.add(
                time.perf_counter() - wall,
                time.process_time() - cpu,
                pages=len(tree.pages),
                mounted=len(view.layer.mounted_pages()),
            )
    finally:
        view.layer.destroy()
        view.close()
        swap_measure_context(previous)
    return measurement


def _key_event_for_char(ch: str) -> Any:
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent

    key = ord(ch.upper()) if ch.isalpha() else ord(ch)
    vk = key if (0x41 <= key <= 0x5A or 0x30 <= key <= 0x39) else 0
    return QKeyEvent(
        QEvent.Type.KeyPress,
        key,
        Qt.KeyboardModifier.NoModifier,
        vk,
        vk,
        0,
        ch,
        False,
        1,
    )


def _type_burst(editor: Any, text: str) -> None:
    viewport = editor.view.viewport()
    for ch in text:
        editor.eventFilter(viewport, _key_event_for_char(ch))


def _burst_document(paragraphs: int | None) -> Document:
    if paragraphs is None:
        return Document(
            section=SECTION,
            blocks=(
                Paragraph(
                    id="p0",
                    revision=0,
                    runs=(Run("hello world", CHAR),),
                    style=PARA,
                ),
            ),
        )
    return Document(
        section=SECTION,
        blocks=tuple(
            Paragraph(
                id=f"p{i}",
                revision=0,
                runs=(
                    Run(
                        f"paragraph number {i} of a long chapter with enough words to wrap",
                        CHAR,
                    ),
                ),
                style=PARA,
            )
            for i in range(paragraphs)
        ),
    )


def _measure_typing_burst(
    name: str,
    *,
    repeats: int,
    paragraphs: int | None,
    initial_offset: int,
    text: str,
) -> Measurement:
    from PySide6.QtWidgets import QApplication

    from solidwriting.ui.main_window import ViewOptions, mount_editor

    _app = QApplication.instance() or QApplication([])
    del _app
    measurement = Measurement(name)
    for _ in range(repeats):
        editor = mount_editor(
            _burst_document(paragraphs),
            view=ViewOptions(zoom=1.0),
            ribbon=True,
            complete_layout=paragraphs is not None,
        )
        try:
            editor.set_selection(
                DocSelection(
                    anchor=DocPosition(block_id="p0", offset=initial_offset),
                    focus=DocPosition(block_id="p0", offset=initial_offset),
                )
            )
            wall = time.perf_counter()
            cpu = time.process_time()
            _type_burst(editor, text)
            wall_s = time.perf_counter() - wall
            cpu_s = time.process_time() - cpu
            first = editor.runtime.doc.blocks[0]
            got = text_of_runs(first.runs) if isinstance(first, Paragraph) else ""
            if paragraphs is None:
                expected = "hello world" + text
            else:
                expected = text + (
                    "paragraph number 0 of a long chapter with enough words to wrap"
                )
            if got != expected:
                raise RuntimeError(f"{name} produced unexpected text: {got!r}")
            measurement.add(
                wall_s,
                cpu_s,
                keystrokes=len(text),
                blocks=len(editor.runtime.doc.blocks),
                complete_layout=paragraphs is not None,
            )
        finally:
            editor.destroy()
            editor.window.hide()
    return measurement


def measure_reference_interactions(repeats: int) -> list[Measurement]:
    """Report-only interaction cases compared with fixed-reference budgets."""
    return [
        measure_visible_paint(repeats),
        _measure_typing_burst(
            "typing_burst_50",
            repeats=repeats,
            paragraphs=None,
            initial_offset=11,
            text="The quick brown fox jumps over the lazy dog, twice!",
        ),
        _measure_typing_burst(
            "typing_burst_500",
            repeats=repeats,
            paragraphs=500,
            initial_offset=0,
            text="Chapter opening: ",
        ),
    ]


def small_document(paragraphs: int = 120) -> Document:
    return synthetic_document(paragraphs)


def time_call(measurement: Measurement, work: Any, **detail: Any) -> Any:
    wall = time.perf_counter()
    cpu = time.process_time()
    result = work()
    measurement.add(time.perf_counter() - wall, time.process_time() - cpu, **detail)
    return result


def measure_layout_case(measurement: Measurement, doc: Document) -> None:
    wall = time.perf_counter()
    cpu = time.process_time()
    sample, tree = measure_layout(doc)
    measurement.add(
        time.perf_counter() - wall,
        time.process_time() - cpu,
        pages=len(tree.pages),
        engine_sample_wall_s=round(sample.wall_s, 6),
    )


def measure_typing(repeats: int) -> Measurement:
    measurement = Measurement("typing")
    for _ in range(repeats):
        doc = small_document(120)
        runtime = EditorRuntime(doc)
        state = runtime.state()
        selection = state.selection
        del selection
        wall = time.perf_counter()
        cpu = time.process_time()
        for _index in range(40):
            current = runtime.state()
            transaction = insert_text("x")(current)
            if transaction is not None:
                runtime.commit(transaction)
        measurement.add(time.perf_counter() - wall, time.process_time() - cpu, keystrokes=40)
    return measurement


def measure_export_case(
    measurement: Measurement,
    doc: Document,
    media: dict[str, bytes],
    fmt: str,
) -> None:
    wall = time.perf_counter()
    cpu = time.process_time()
    exported = run_export(doc, fmt, media)
    measurement.add(
        time.perf_counter() - wall,
        time.process_time() - cpu,
        bytes=len(exported.bytes),
        format=fmt,
    )


def measure_autosave(repeats: int, doc: Document) -> Measurement:
    measurement = Measurement("autosave")
    for _ in range(repeats):
        wall = time.perf_counter()
        cpu = time.process_time()
        payload = json.dumps(to_json(SerializedDocument(version=SNAPSHOT_VERSION, doc=doc)))
        restored = from_json(json.loads(payload)).doc
        measurement.add(
            time.perf_counter() - wall,
            time.process_time() - cpu,
            bytes=len(payload.encode("utf-8")),
            blocks=len(restored.blocks),
        )
    return measurement


def measure_recovery(repeats: int, doc: Document) -> Measurement:
    measurement = Measurement("recovery")
    for _ in range(repeats):
        with tempfile.TemporaryDirectory(prefix="sw-perf-recovery-") as temporary:
            store = RecoveryStore(Path(temporary))
            draft_id = "0" * 32
            wall = time.perf_counter()
            cpu = time.process_time()
            store.save(draft_id, "bench", doc, {})
            restored, _title, media = store.restore(draft_id)
            measurement.add(
                time.perf_counter() - wall,
                time.process_time() - cpu,
                blocks=len(restored.blocks),
                media=len(media),
            )
            store.discard(draft_id)
    return measurement


def measure_qt(repeats: int) -> tuple[list[Measurement], dict[str, Any]]:
    """Cold/warm mount, idle CPU/RSS, scroll/zoom frame cost via offscreen Qt."""
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtWidgets import QApplication

    from solidwriting.ui.main_window import ViewOptions, mount_editor

    results: list[Measurement] = []
    cold = Measurement("cold_mount")
    warm = Measurement("warm_mount")
    zoom = Measurement("scroll_zoom")
    idle_cpu = Measurement("idle_cpu")
    idle_rss = Measurement("idle_rss")
    doc = small_document(120)
    app = QApplication.instance() or QApplication([])
    del app
    for index in range(repeats):
        wall = time.perf_counter()
        cpu = time.process_time()
        editor = mount_editor(doc, view=ViewOptions(zoom=1.0), ribbon=True)
        cold.add(time.perf_counter() - wall, time.process_time() - cpu, mount_index=index)
        editor.window.resize(1200, 800)
        editor.window.show()
        QCoreApplication.processEvents()
        try:
            # Zoom and scroll emit layout/paint work; sample the synchronous part.
            wall = time.perf_counter()
            cpu = time.process_time()
            for _ in range(12):
                editor._on_smooth_zoom_step(1.05)
                QCoreApplication.processEvents()
            zoom.add(time.perf_counter() - wall, time.process_time() - cpu, steps=12)
            cpu_before = time.process_time()
            for _ in range(8):
                time.sleep(0.05)
                QCoreApplication.processEvents()
            idle_cpu.add(0.4, time.process_time() - cpu_before, window_s=0.4)
            idle_rss.add(0.0, 0.0, rss_mib=current_rss_mib())
        finally:
            editor.destroy()
        wall = time.perf_counter()
        cpu = time.process_time()
        editor = mount_editor(doc, view=ViewOptions(zoom=1.0), ribbon=True)
        warm.add(time.perf_counter() - wall, time.process_time() - cpu, mount_index=index)
        editor.destroy()
    results.extend((cold, warm, zoom, idle_cpu, idle_rss))
    details = {"qt_platform": os.environ.get("QT_QPA_PLATFORM", "")}
    return results, details


def run_suite(fixture: Path | None, repeats: int) -> list[Measurement]:
    measurements: list[Measurement] = []
    ten_k = Measurement("synthetic_10k_layout")
    for _ in range(repeats):
        doc = synthetic_document(10_000)
        measure_layout_case(ten_k, doc)
    measurements.append(ten_k)

    if fixture is not None:
        data = fixture.read_bytes()
        imported_holder: list[Document] = []
        media_holder: list[dict[str, bytes]] = []
        fixture_import = Measurement("fixture_import")
        fixture_layout = Measurement("fixture_layout")
        for _ in range(repeats):
            wall = time.perf_counter()
            cpu = time.process_time()
            imported = run_import(data, None, RunImportOpts(collect_media_bytes=True))
            fixture_import.add(
                time.perf_counter() - wall,
                time.process_time() - cpu,
                blocks=len(imported.doc.blocks),
                media=len(imported.media),
            )
            measure_layout_case(fixture_layout, imported.doc)
            if not imported_holder:
                imported_holder.append(imported.doc)
                media_holder.append({item.src: item.bytes for item in imported.media})
        measurements.extend((fixture_import, fixture_layout))
        export_doc = imported_holder[0]
        export_media = media_holder[0]
    else:
        export_doc = small_document(120)
        export_media = {}

    for fmt in ("docx", "odt", "pdf"):
        measurement = Measurement(f"export_{fmt}")
        for _ in range(repeats):
            measure_export_case(measurement, export_doc, export_media, fmt)
        measurements.append(measurement)

    measurements.append(measure_typing(repeats))
    measurements.append(measure_autosave(repeats, export_doc))
    measurements.append(measure_recovery(repeats, export_doc))

    for _ in range(repeats):
        copy = Measurement("copy_paste")
        for sample in measure_copy(export_doc):
            copy.add(sample.wall_s, sample.cpu_s, **sample.detail)
        measurements.append(copy)

    qt_measurements, _qt_details = measure_qt(repeats)
    measurements.extend(qt_measurements)
    measurements.extend(measure_reference_interactions(repeats))
    return measurements


def reference_budget_rows(measurements: list[Measurement]) -> list[dict[str, Any]]:
    """Compare report measurements with fixed-reference budgets (informational)."""
    by_name = {item.name: item for item in measurements}
    rows: list[dict[str, Any]] = []
    for name, budget_s in REFERENCE_BUDGETS_S.items():
        item = by_name.get(name)
        measured = (
            statistics.median(item.wall_s) if item is not None and item.wall_s else None
        )
        rows.append(
            {
                "case": name,
                "budget_s": budget_s,
                "measured_median_s": (
                    round(measured, 6) if measured is not None else None
                ),
                "within_budget": measured <= budget_s if measured is not None else None,
                "scope": REFERENCE_SCOPE,
            }
        )
    return rows


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Performance suite baseline",
        "",
        f"- fixture: `{report['fixture'] or '(none)'}`",
        f"- fixture sha256: `{report['fixture_sha256'] or '-'}`",
        f"- repeats: {report['repeats']}",
        f"- commit: `{report['environment']['commit'] or '-'}`",
        f"- worktree sha256: `{report['environment']['worktree_sha256']}`",
        f"- python: {report['environment']['python']}, "
        f"PySide6: {report['environment']['pyside6']}",
        f"- load at record: {report['load']}",
        "",
        "| Case | Wall median (s) | CPU median (s) | Peak RSS (MiB) | Repeats |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for item in report["measurements"]:
        wall = item["wall_s"].get("median", 0.0)
        cpu = item["cpu_s"].get("median", 0.0)
        rss = item["peak_rss_mib"].get("median", 0.0)
        repeats = item["wall_s"].get("repeats", 0)
        lines.append(f"| {item['name']} | {wall:.4f} | {cpu:.4f} | {rss:.2f} | {repeats} |")
    lines.extend(
        [
            "",
            "## Fixed-reference interaction budgets",
            "",
            f"{REFERENCE_HARDWARE_NOTE}.",
            "",
            "| Case | Budget (s) | Measured median (s) | Within budget | Scope |",
            "| --- | ---: | ---: | --- | --- |",
        ]
    )
    for row in report.get("reference_budgets", []):
        measured = row.get("measured_median_s")
        measured_text = f"{measured:.4f}" if measured is not None else "-"
        within = row.get("within_budget")
        within_text = "yes" if within is True else "no" if within is False else "-"
        lines.append(
            f"| {row['case']} | {row['budget_s']:.3f} | {measured_text} | "
            f"{within_text} | {row['scope']} |"
        )
    return "\n".join(lines) + "\n"


def compare_with_baseline(
    baseline: dict[str, Any],
    current: dict[str, Any],
    *,
    threshold: float = 0.10,
) -> list[str]:
    old = {item["name"]: item for item in baseline.get("measurements", [])}
    new = {item["name"]: item for item in current.get("measurements", [])}
    failures: list[str] = []
    for name in sorted(CRITICAL_CASES & old.keys() & new.keys()):
        old_item, new_item = old[name], new[name]
        for metric in ("wall_s", "peak_rss_mib"):
            before = old_item.get(metric, {}).get("median")
            after = new_item.get(metric, {}).get("median")
            if before is None or after is None:
                continue
            if before <= 0:
                if after > 0 and metric == "peak_rss_mib":
                    failures.append(f"{name}.{metric}: baseline was 0, now {after}")
                continue
            growth = (after - before) / before
            if growth > threshold:
                failures.append(
                    f"{name}.{metric}: {before:.6g} -> {after:.6g} (+{growth * 100:.1f}%)"
                )
    return failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=None, help="optional .docx fixture")
    parser.add_argument("--repeats", type=int, default=3, help="repeats per case (minimum 3)")
    parser.add_argument("--output", type=Path, help="write the JSON report here")
    parser.add_argument("--markdown", type=Path, help="write the Markdown summary here")
    parser.add_argument("--baseline", type=Path, help="compare against an earlier JSON report")
    parser.add_argument(
        "--check",
        action="store_true",
        help=(
            "compare against the baseline passed with --baseline "
            "(requires --baseline)"
        ),
    )
    parser.add_argument("--threshold", type=float, default=0.10, help="allowed slowdown ratio")
    parser.add_argument("--force", action="store_true", help="record despite memory pressure")
    args = parser.parse_args(argv)

    if args.repeats < 3:
        parser.error("--repeats must be at least 3")
    if args.check and args.baseline is None:
        parser.error("--check requires --baseline")
    if args.baseline is not None and not args.baseline.is_file():
        parser.error(f"no such baseline: {args.baseline}")
    if args.fixture is not None and not args.fixture.is_file():
        parser.error(f"no such fixture: {args.fixture}")
    load = machine_load()
    problem = load_problem(load)
    if problem is not None and not args.force:
        print(f"refusing to record: {problem}", file=sys.stderr)
        return 2

    measurements = run_suite(args.fixture, args.repeats)
    report: dict[str, Any] = {
        "suite": "perf_suite",
        "fixture": args.fixture.as_posix() if args.fixture else "",
        "fixture_sha256": sha256_of(args.fixture) if args.fixture else "",
        "repeats": args.repeats,
        "load": load,
        "memory_guard_percent": MAX_MEMORY_LOAD_PERCENT,
        "environment": environment_info(),
        "measurements": [item.summary() for item in measurements],
        "reference_hardware_note": REFERENCE_HARDWARE_NOTE,
        "reference_budgets": reference_budget_rows(measurements),
    }
    markdown = render_markdown(report)
    print(markdown, end="", flush=True)
    if args.output is not None:
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if args.markdown is not None:
        args.markdown.write_text(markdown, encoding="utf-8")

    if args.baseline is not None:
        baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
        failures = compare_with_baseline(baseline, report, threshold=args.threshold)
        if failures:
            print("\nPerformance gate failed:", file=sys.stderr)
            for failure in failures:
                print(f"  - {failure}", file=sys.stderr)
            return 1
        print("\nPerformance gate passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
