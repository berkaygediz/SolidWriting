# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Record one performance snapshot of a fixture through the real product path.

Baseline records under hold reproducible measurements from a checkout,
checkout, so a release records itself with this script instead of a hand-typed table. It
measures the four phases a user feels (open, paginate, export, copy/paste), prints a
markdown block ready to paste into a measurement report, and can write the same data as
JSON for tooling. The active performance summary is ``docs/PERFORMANCE.md``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from solidwriting.editor.commands import insert_block_fragment  # noqa: E402
from solidwriting.editor.runtime import EditorRuntime  # noqa: E402
from solidwriting.editor.state import EditorState  # noqa: E402
from solidwriting.formats.docx.pipeline import run_import  # noqa: E402
from solidwriting.formats.docx.types import RunImportOpts  # noqa: E402
from solidwriting.input.clipboard import clipboard_payload_for  # noqa: E402
from solidwriting.model.document import Document, Paragraph  # noqa: E402
from solidwriting.model.position import DocPosition, DocSelection  # noqa: E402
from solidwriting.model.text import text_of_block, text_of_runs  # noqa: E402

PHASES = ("import", "layout", "export", "copy")


@dataclass(slots=True)
class Sample:
    """One measured step: user-visible wall time plus stable process CPU."""

    name: str
    wall_s: float
    cpu_s: float
    peak_rss_mib: float
    detail: dict[str, Any] = field(default_factory=dict)


def peak_rss_bytes() -> int:
    """High-water resident set of this process, without a third-party package."""
    if os.name == "nt":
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

        # Declaring the signature matters: an untyped call passes the pseudo
        # handle as a signed int and the query silently fails with 0.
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
            return 0
        return int(counters.PeakWorkingSetSize)
    try:
        with open("/proc/self/status", encoding="ascii") as handle:
            for line in handle:
                if line.startswith("VmHWM:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        pass
    return 0


#: Above this memory load a snapshot is refused. Two records taken on machines
#: at very different pressure cannot be compared, and a number that has to be
#: explained away afterwards is worse than no number.
MAX_MEMORY_LOAD_PERCENT = 60


def machine_load() -> dict[str, Any]:
    """Memory pressure of the machine right now, so a snapshot can be trusted."""
    if os.name == "nt":
        import ctypes
        import ctypes.wintypes

        class _Memory(ctypes.Structure):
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
        probe = kernel32.GlobalMemoryStatusEx
        probe.argtypes = [ctypes.POINTER(_Memory)]
        probe.restype = ctypes.wintypes.BOOL
        status = _Memory()
        status.dwLength = ctypes.sizeof(_Memory)
        if probe(ctypes.byref(status)):
            return {
                "memory_load_percent": int(status.dwMemoryLoad),
                "total_mb": round(int(status.ullTotalPhys) / 1048576),
                "available_mb": round(int(status.ullAvailPhys) / 1048576),
            }
        return {}
    try:
        with open("/proc/meminfo", encoding="ascii") as handle:
            fields = {
                key: int(value.split()[0])
                for key, value in (
                    line.split(":", 1) for line in handle if ":" in line
                )
                if value.split()
            }
    except OSError:
        return {}
    total = fields.get("MemTotal")
    available = fields.get("MemAvailable")
    if total is None or available is None:
        return {}
    return {
        "memory_load_percent": round((total - available) * 100 / total),
        "total_mb": round(total / 1024),
        "available_mb": round(available / 1024),
    }


def load_problem(load: dict[str, Any]) -> str | None:
    """Why a snapshot taken under this load would not be comparable, if any."""
    used = load.get("memory_load_percent")
    if used is None or used <= MAX_MEMORY_LOAD_PERCENT:
        return None
    return (
        f"the machine is at {used}% memory load with "
        f"{load.get('available_mb')} MiB free, so a snapshot recorded now is not "
        f"comparable to one recorded on an idle machine. Close the other programs "
        f"and retry, or pass --force to record anyway."
    )


def sample(name: str, wall_s: float, cpu_s: float, **detail: Any) -> Sample:
    return Sample(
        name=name,
        wall_s=wall_s,
        cpu_s=cpu_s,
        peak_rss_mib=round(peak_rss_bytes() / 1048576, 1),
        detail=detail,
    )


def timed(name: str, work: Any, **detail: Any) -> tuple[Sample, Any]:
    wall = time.perf_counter()
    cpu = time.process_time()
    result = work()
    return (
        sample(name, time.perf_counter() - wall, time.process_time() - cpu, **detail),
        result,
    )


def _end_offset(block: Any) -> int:
    if isinstance(block, Paragraph):
        return len(text_of_runs(block.runs))
    return 0


def _select_all(doc: Document) -> DocSelection:
    first = doc.blocks[0]
    last = doc.blocks[-1]
    return DocSelection(
        anchor=DocPosition(first.id, 0),
        focus=DocPosition(last.id, _end_offset(last)),
    )


def _kinds(doc: Document) -> list[str]:
    return [block.kind for block in doc.blocks]


def _paragraph_texts(doc: Document) -> list[str]:
    return [
        text_of_block(doc, block.id)
        for block in doc.blocks
        if isinstance(block, Paragraph)
    ]


def measure_copy(doc: Document) -> list[Sample]:
    """Select-all copy, replace-all paste and the append (doubling) paste."""
    samples: list[Sample] = []
    selection = _select_all(doc)

    copy_sample, payload = timed(
        "copy",
        lambda: clipboard_payload_for(doc, selection.anchor, selection.focus),
    )
    if payload is None or payload.content is None or payload.content.blocks is None:
        copy_sample.detail["declined"] = True
        return [copy_sample]
    blocks = payload.content.blocks
    copy_sample.detail.update(
        blocks=len(blocks.blocks),
        html_chars=len(payload.html),
        text_chars=len(payload.text),
    )
    samples.append(copy_sample)

    runtime = EditorRuntime(doc)
    state = EditorState(doc=doc, selection=selection)
    replace_sample, transaction = timed(
        "paste-replace-all", lambda: insert_block_fragment(blocks)(state)
    )
    if transaction is None:
        replace_sample.detail["declined"] = True
        return [*samples, replace_sample]
    replace_sample.detail["ops"] = len(transaction.ops)
    samples.append(replace_sample)

    commit_sample, _ = timed("paste-commit", lambda: runtime.commit(transaction))
    pasted = runtime.state().doc
    commit_sample.detail.update(
        blocks=len(pasted.blocks),
        kinds_preserved=_kinds(pasted) == _kinds(doc),
        text_preserved=_paragraph_texts(pasted) == _paragraph_texts(doc),
    )
    samples.append(commit_sample)

    last = pasted.blocks[-1]
    caret = DocSelection(
        anchor=DocPosition(last.id, _end_offset(last)),
        focus=DocPosition(last.id, _end_offset(last)),
    )
    append_state = EditorState(doc=pasted, selection=caret)
    build_sample, append_txn = timed(
        "append-build", lambda: insert_block_fragment(blocks)(append_state)
    )
    if append_txn is None:
        build_sample.detail["declined"] = True
        return [*samples, build_sample]
    samples.append(build_sample)
    append_sample, doubled = timed(
        "append-commit", lambda: _apply_first(pasted, append_txn)
    )
    # The caret paragraph merges into the first pasted block only when that block
    # is a paragraph. A fragment that opens with an image keeps the caret
    # paragraph standalone, so the block count grows by the whole fragment.
    merge = -1 if isinstance(blocks.blocks[0], Paragraph) else 0
    append_sample.detail.update(
        blocks=len(doubled.blocks),
        expected=len(pasted.blocks) + len(blocks.blocks) + merge,
    )
    samples.append(append_sample)
    return samples


def _apply_first(doc: Document, transaction: Any) -> Document:
    from solidwriting.model.ops import SetDocumentOp

    op = transaction.ops[0]
    if not isinstance(op, SetDocumentOp):
        raise RuntimeError("the block paste is expected to be one SetDocumentOp")
    return op.doc


def measure_layout(doc: Document) -> tuple[Sample, Any]:
    from solidwriting.formats.export_measure_host import install_measure_host
    from solidwriting.formats.export_pipeline import _resolve_cjk
    from solidwriting.formats.pdf.measure_context import PdfMeasureContext
    from solidwriting.layout.custom_registry import (
        create_font_registry,
        set_active_font_registry,
    )
    from solidwriting.layout.engine import create_layout_engine
    from solidwriting.layout.metrics import swap_measure_context

    install_measure_host()
    registry = create_font_registry()
    set_active_font_registry(registry)
    engine = create_layout_engine(registry, _resolve_cjk(None))
    previous = swap_measure_context(PdfMeasureContext())
    try:
        layout_sample, tree = timed("layout", lambda: engine.layout(doc))
    finally:
        swap_measure_context(previous)
    layout_sample.detail["pages"] = len(tree.pages)
    return layout_sample, tree


def measure_export(doc: Document, media: dict[str, bytes]) -> Sample:
    from solidwriting.formats.export_pipeline import run_export

    export_sample, exported = timed(
        "export", lambda: run_export(doc, "pdf", media)
    )
    export_sample.detail["bytes"] = len(exported.bytes)
    return export_sample


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def format_markdown(
    label: str,
    fixture: Path,
    samples: list[Sample],
    fixture_sha: str,
    load: dict[str, Any] | None = None,
) -> str:
    lines = [
        f"### {label}",
        "",
        f"- fixture: `{fixture.as_posix()}`",
        f"- sha256: `{fixture_sha}`",
        f"- machine: {platform.system()} {platform.release()}, Python {platform.python_version()}",
        f"- recorded: {time.strftime('%Y-%m-%d %H:%M')}",
    ]
    if load:
        lines.append(
            f"- load at record: {load.get('memory_load_percent')}% memory, "
            f"{load.get('available_mb')} MiB free of {load.get('total_mb')} MiB"
        )
    lines.extend(
        [
            "",
            "| Phase | Wall | CPU | Peak RSS | Detail |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    for item in samples:
        detail = ", ".join(f"{key}={value}" for key, value in item.detail.items())
        lines.append(
            f"| {item.name} | {item.wall_s:.2f} s | {item.cpu_s:.2f} s | "
            f"{item.peak_rss_mib:.1f} MiB | {detail} |"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path, help="a local .docx fixture path")
    parser.add_argument("--label", default="unreleased", help="version name for the record")
    parser.add_argument(
        "--phases",
        default="import,layout,export,copy",
        help="comma-separated subset of import,layout,export,copy",
    )
    parser.add_argument("--json", type=Path, help="also write the raw numbers here")
    parser.add_argument(
        "--force",
        action="store_true",
        help="record even when the machine is loaded (the record marks the load)",
    )
    args = parser.parse_args(argv)

    wanted = [name.strip() for name in args.phases.split(",") if name.strip()]
    unknown = [name for name in wanted if name not in PHASES]
    if unknown:
        parser.error(f"unknown phase(s): {', '.join(unknown)}")

    fixture = args.fixture
    if not fixture.is_file():
        parser.error(f"no such fixture: {fixture}")

    load = machine_load()
    problem = load_problem(load)
    if problem is not None and not args.force:
        print(f"refusing to record: {problem}", file=sys.stderr)
        return 2

    data = fixture.read_bytes()
    samples: list[Sample] = []

    import_sample, imported = timed(
        "import",
        lambda: run_import(data, None, RunImportOpts(collect_media_bytes=True)),
    )
    import_sample.detail.update(
        blocks=len(imported.doc.blocks), media=len(imported.media)
    )
    samples.append(import_sample)

    doc = imported.doc
    if "layout" in wanted:
        layout_sample, _tree = measure_layout(doc)
        samples.append(layout_sample)
    if "export" in wanted:
        media = {item.src: item.bytes for item in imported.media}
        samples.append(measure_export(doc, media))
    if "copy" in wanted:
        samples.extend(measure_copy(doc))

    fixture_sha = sha256_of(fixture)
    print(format_markdown(args.label, fixture, samples, fixture_sha, load), flush=True)

    if args.json is not None:
        args.json.write_text(
            json.dumps(
                {
                    "label": args.label,
                    "fixture": fixture.as_posix(),
                    "sha256": fixture_sha,
                    "machine": {
                        "system": platform.system(),
                        "release": platform.release(),
                        "python": platform.python_version(),
                    },
                    "load": load,
                    "recorded": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "samples": [
                        {
                            "name": item.name,
                            "wall_s": round(item.wall_s, 3),
                            "cpu_s": round(item.cpu_s, 3),
                            "peak_rss_mib": item.peak_rss_mib,
                            "detail": item.detail,
                        }
                        for item in samples
                    ],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
