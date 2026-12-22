# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Measure extreme-scale layout to completion without a free-memory guard.

The synthetic document scales the documented OASIS-derived ratio (about 25.2
blocks per page) to a target page count, 600,000 pages by default, and runs the
production progressive layout pass. The pass is allowed to spill into operating
system virtual memory (pagefile or swap); the report records elapsed time,
completed pages, peak working set and peak pagefile usage. Only numeric
measurements are emitted, so the result cannot carry machine identity metadata.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from solidwriting.model.document import (  # noqa: E402
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)

DEFAULT_TARGET_PAGES = 600_000
DEFAULT_BLOCKS_PER_PAGE = 25.2
DEFAULT_SLICE_MS = 50.0

_PARA_CHAR = CharStyle("Calibri", 14.0, False, False, False, False, "#111111")
_PARA_STYLE = ParaStyle("left", 1.15, 0.0, 2.0, 0.0, 0.0)
_SECTION = SectionProps(816.0, 1056.0, PageMargins(72.0, 72.0, 72.0, 72.0))
_PARA_TEXT = (
    "Scale paragraph with enough words to wrap across two lines on the page, "
    "keeping steady text flow for the extreme layout measurement harness."
)


def synthetic_scale_document(blocks: int) -> Document:
    """Build ``blocks`` deterministic, lightweight paragraphs for layout scaling."""
    if blocks < 1:
        raise ValueError("blocks must be positive")
    run = Run(_PARA_TEXT, _PARA_CHAR)
    return Document(
        section=_SECTION,
        blocks=tuple(
            Paragraph(id=f"scale_{index}", revision=0, runs=(run,), style=_PARA_STYLE)
            for index in range(blocks)
        ),
    )


def _windows_process_peaks() -> tuple[int, int] | None:
    import ctypes
    import ctypes.wintypes

    class _Counters(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.wintypes.DWORD),
            ("PageFaultCount", ctypes.wintypes.DWORD),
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
        ctypes.wintypes.HANDLE,
        ctypes.POINTER(_Counters),
        ctypes.wintypes.DWORD,
    ]
    info.restype = ctypes.wintypes.BOOL
    current = kernel32.GetCurrentProcess
    current.restype = ctypes.wintypes.HANDLE
    counters = _Counters()
    counters.cb = ctypes.sizeof(_Counters)
    if not info(current(), ctypes.byref(counters), counters.cb):
        return None
    return int(counters.PeakWorkingSetSize), int(counters.PeakPagefileUsage)


def process_peaks_mib() -> dict[str, float | None]:
    """High-water process working set and pagefile use in MiB."""
    if os.name == "nt":
        peaks = _windows_process_peaks()
        if peaks is None:
            return {"peak_working_set_mib": None, "peak_pagefile_mib": None}
        working, pagefile = peaks
        return {
            "peak_working_set_mib": round(working / 1048576, 1),
            "peak_pagefile_mib": round(pagefile / 1048576, 1),
        }
    try:
        fields: dict[str, int] = {}
        for line in Path("/proc/self/status").read_text(encoding="ascii").splitlines():
            if line.startswith(("VmHWM:", "VmPeak:")):
                key, value = line.split(":", 1)
                fields[key] = int(value.split()[0])
    except (OSError, ValueError):
        return {"peak_working_set_mib": None, "peak_pagefile_mib": None}
    working = fields.get("VmHWM")
    peak = fields.get("VmPeak")
    return {
        "peak_working_set_mib": round(working / 1024, 1) if working else None,
        "peak_pagefile_mib": round(peak / 1024, 1) if peak else None,
    }


def system_memory() -> dict[str, int | float | None]:
    """Numeric system memory snapshot, without machine identifiers."""
    if os.name == "nt":
        import ctypes
        import ctypes.wintypes

        class _MemoryStatus(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.wintypes.DWORD),
                ("dwMemoryLoad", ctypes.wintypes.DWORD),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        status = _MemoryStatus()
        status.dwLength = ctypes.sizeof(_MemoryStatus)
        if not kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return {}
        return {
            "memory_load_percent": int(status.dwMemoryLoad),
            "total_mb": round(int(status.ullTotalPhys) / 1048576),
            "available_mb": round(int(status.ullAvailPhys) / 1048576),
            "pagefile_total_mb": round(int(status.ullTotalPageFile) / 1048576),
            "pagefile_available_mb": round(int(status.ullAvailPageFile) / 1048576),
        }
    fields: dict[str, int] = {}
    try:
        for line in Path("/proc/meminfo").read_text(encoding="ascii").splitlines():
            if line.startswith(("MemTotal:", "MemAvailable:")):
                key, value = line.split(":", 1)
                fields[key] = int(value.split()[0])
    except (OSError, ValueError):
        return {}
    total = fields.get("MemTotal")
    available = fields.get("MemAvailable")
    if total is None or available is None:
        return {}
    return {
        "memory_load_percent": round((total - available) * 100 / total),
        "total_mb": round(total / 1024),
        "available_mb": round(available / 1024),
        "pagefile_total_mb": None,
        "pagefile_available_mb": None,
    }


def measure_extreme(
    *,
    blocks: int,
    slice_ms: float = DEFAULT_SLICE_MS,
    max_seconds: float = 0.0,
) -> dict[str, Any]:
    """Lay out ``blocks`` paragraphs through the production progressive pass."""
    if blocks < 1:
        raise ValueError("blocks must be positive")
    if slice_ms <= 0:
        raise ValueError("slice_ms must be positive")
    if max_seconds < 0:
        raise ValueError("max_seconds must not be negative")

    from solidwriting.formats.export_measure_host import install_measure_host
    from solidwriting.formats.export_pipeline import _resolve_cjk
    from solidwriting.formats.pdf.measure_context import PdfMeasureContext
    from solidwriting.layout.custom_registry import (
        create_font_registry,
        set_active_font_registry,
    )
    from solidwriting.layout.engine import create_layout_engine
    from solidwriting.layout.metrics import swap_measure_context

    report: dict[str, Any] = {
        "tool": "extreme_layout_measure",
        "blocks": blocks,
        "slice_ms": slice_ms,
        "max_seconds": max_seconds,
        "completed": False,
        "timed_out": False,
        "error": None,
        "build_elapsed_s": 0.0,
        "layout_elapsed_s": 0.0,
        "slices": 0,
        "pages": None,
    }
    report["system_before"] = system_memory()
    build_start = time.perf_counter()
    doc = synthetic_scale_document(blocks)
    report["build_elapsed_s"] = round(time.perf_counter() - build_start, 3)

    install_measure_host()
    registry = create_font_registry()
    set_active_font_registry(registry)
    engine = create_layout_engine(registry, _resolve_cjk(None))
    previous = swap_measure_context(PdfMeasureContext())
    tree: Any = None
    slices = 0
    timed_out = False
    layout_start = time.perf_counter()
    try:
        stream = engine.layout_progressive(doc, slice_s=slice_ms / 1000.0)
        try:
            for item in stream:
                if item is None:
                    slices += 1
                    if max_seconds > 0 and time.perf_counter() - layout_start >= max_seconds:
                        timed_out = True
                        break
                    continue
                tree = item
        finally:
            stream.close()
    except Exception as exc:  # pragma: no cover - resource-limited failure path
        report["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        swap_measure_context(previous)
    report["layout_elapsed_s"] = round(time.perf_counter() - layout_start, 3)
    report["slices"] = slices
    report["timed_out"] = timed_out
    report["pages"] = len(tree.pages) if tree is not None else None
    report["completed"] = tree is not None and not timed_out and report["error"] is None
    report.update(process_peaks_mib())
    report["system_after"] = system_memory()
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--target-pages",
        type=int,
        default=DEFAULT_TARGET_PAGES,
        help=f"target page count (default {DEFAULT_TARGET_PAGES:,})",
    )
    parser.add_argument(
        "--blocks-per-page",
        type=float,
        default=DEFAULT_BLOCKS_PER_PAGE,
        help=f"blocks per page for the synthetic scale (default {DEFAULT_BLOCKS_PER_PAGE})",
    )
    parser.add_argument(
        "--blocks",
        type=int,
        default=None,
        help="explicit block count, overriding --target-pages",
    )
    parser.add_argument(
        "--slice-ms",
        type=float,
        default=DEFAULT_SLICE_MS,
        help=f"progressive slice budget in milliseconds (default {DEFAULT_SLICE_MS})",
    )
    parser.add_argument(
        "--max-seconds",
        type=float,
        default=0.0,
        help="optional wall-clock limit for the layout pass (0 means no limit)",
    )
    parser.add_argument("--output", type=Path, help="write the JSON report here")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.blocks is not None:
        blocks = args.blocks
    else:
        if args.target_pages < 1:
            parser.error("--target-pages must be positive")
        if args.blocks_per_page <= 0:
            parser.error("--blocks-per-page must be positive")
        blocks = round(args.target_pages * args.blocks_per_page)
    if blocks < 1:
        parser.error("--blocks must be positive")
    if args.slice_ms <= 0:
        parser.error("--slice-ms must be positive")
    if args.max_seconds < 0:
        parser.error("--max-seconds must not be negative")
    report = measure_extreme(
        blocks=blocks,
        slice_ms=args.slice_ms,
        max_seconds=args.max_seconds,
    )
    report["target_pages"] = args.target_pages if args.blocks is None else None
    report["blocks_per_page"] = args.blocks_per_page if args.blocks is None else None
    payload = json.dumps(report, indent=2, ensure_ascii=False)
    print(payload)
    if args.output is not None:
        args.output.write_text(payload + "\n", encoding="utf-8")
    if report["completed"]:
        return 0
    return 3 if report["timed_out"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
