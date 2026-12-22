# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Synthetic Stage 6 interactive and engine performance benchmark suite."""

from __future__ import annotations

import os
import statistics
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.geometry import hit_test_cell
from solidwriting.layout.metrics import set_measure_context
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.ui.editor_panes import collect_entries
from solidwriting.ui.image_registry import (
    clear_images,
    register_image_bytes,
    resolve_image,
    resolve_image_scaled,
)
from solidwriting.ui.main_window import ViewOptions, mount_editor
from solidwriting.ui.qt_canvas import QtMeasureContext

_CHAR = CharStyle("Calibri", 14.0, False, False, False, False, "#111111")
_PARA = ParaStyle("left", 1.15, 0.0, 2.0, 0.0, 0.0)


def _sample_ms(fn: object, *, warmup: int = 3, samples: int = 20) -> tuple[float, float]:
    call = fn  # type: ignore[assignment]
    for _ in range(warmup):
        call()  # type: ignore[operator]
    times: list[float] = []
    for _ in range(samples):
        t0 = time.perf_counter_ns()
        call()  # type: ignore[operator]
        times.append((time.perf_counter_ns() - t0) / 1e6)
    times.sort()
    p95 = times[int(round(0.95 * (len(times) - 1)))]
    return statistics.median(times), p95


def _large_table_doc(rows: int = 1000, cols: int = 6) -> Document:
    table = TableBlock(
        id="t_bench",
        revision=0,
        rows=tuple(
            TableRow(
                cells=tuple(
                    TableCell(
                        id=f"c_{r}_{c}",
                        blocks=(
                            Paragraph(
                                id=f"tp_{r}_{c}",
                                revision=0,
                                runs=(Run(f"R{r}C{c}", _CHAR),),
                                style=_PARA,
                            ),
                        ),
                    )
                    for c in range(cols)
                )
            )
            for r in range(rows)
        ),
        col_fractions=tuple(1.0 / cols for _ in range(cols)),
    )
    return Document(
        section=SectionProps(816.0, 1056.0, PageMargins(72.0, 72.0, 72.0, 72.0)),
        blocks=(
            table,
            Paragraph(id="p_end", revision=0, runs=(Run("end", _CHAR),), style=_PARA),
        ),
    )


def _heading_doc(headings: int = 1000) -> Document:
    h_style = ParaStyle("left", 1.15, 4.0, 2.0, 0.0, 0.0, named_style="Heading 1")
    blocks = tuple(
        Paragraph(id=f"h_{i}", revision=0, runs=(Run(f"Section {i}", _CHAR),), style=h_style)
        for i in range(headings)
    )
    return Document(
        section=SectionProps(816.0, 1056.0, PageMargins(72.0, 72.0, 72.0, 72.0)),
        blocks=blocks,
    )


def main() -> None:
    app = QApplication.instance() or QApplication([])
    del app
    results: list[tuple[str, str]] = []

    # 1. Two-Stage Smooth Zoom Stage 1 frame time
    doc = Document(
        section=SectionProps(816.0, 1056.0, PageMargins(72.0, 72.0, 72.0, 72.0)),
        blocks=tuple(
            Paragraph(
                id=f"z_{i}",
                revision=0,
                runs=(Run(f"Zoom benchmark line {i}", _CHAR),),
                style=_PARA,
            )
            for i in range(120)
        ),
    )
    t_mount0 = time.perf_counter_ns()
    editor = mount_editor(doc, view=ViewOptions(zoom=1.0), ribbon=True)
    mount_first_ms = (time.perf_counter_ns() - t_mount0) / 1e6
    editor.window.resize(1200, 800)
    editor.window.show()
    try:
        editor._zoom_anim_base = 1.0
        zoom_step = 1.0
        def _zoom_frame() -> None:
            nonlocal zoom_step
            zoom_step = 1.25 if zoom_step < 1.1 else 1.05
            editor._on_smooth_zoom_step(zoom_step)

        z_med, z_p95 = _sample_ms(_zoom_frame, warmup=5, samples=40)
        results.append(
            ("Two-Stage Smooth Zoom Stage 1 frame", f"median={z_med:.3f} ms, p95={z_p95:.3f} ms")
        )
    finally:
        editor.destroy()

    # Warm second mount (after OS font cache warm-up)
    t_mount1 = time.perf_counter_ns()
    ed2 = mount_editor(doc, view=ViewOptions(zoom=1.0), ribbon=True)
    mount_warm_ms = (time.perf_counter_ns() - t_mount1) / 1e6
    ed2.destroy()
    results.append(
        (
            "Cold vs Warm EditorApp+Ribbon mount",
            f"first={mount_first_ms:.1f} ms, warm={mount_warm_ms:.1f} ms",
        )
    )

    # 2. 1,000-row / 6-col Table Layout & Spatial Cell Hit-Test
    set_measure_context(QtMeasureContext())
    tbl_doc = _large_table_doc(1000, 6)
    t0 = time.perf_counter_ns()
    tbl_tree = create_layout_engine().layout(tbl_doc)
    tbl_layout_ms = (time.perf_counter_ns() - t0) / 1e6
    target_page = len(tbl_tree.pages) // 2
    pg = tbl_tree.pages[target_page]
    pt_y = pg.height_px * 0.5
    ht_med, ht_p95 = _sample_ms(
        lambda: hit_test_cell(tbl_tree, target_page, 180.0, pt_y),
        warmup=5,
        samples=40,
    )
    results.append(
        ("1000x6 Table layout", f"{tbl_layout_ms:.1f} ms ({len(tbl_tree.pages)} pages)")
    )
    results.append(
        ("1000x6 Table spatial hit_test_cell", f"median={ht_med:.4f} ms, p95={ht_p95:.4f} ms")
    )

    # 3. 200-image decode + downscale LRU cache
    clear_images()
    srcs: list[str] = []
    for i in range(200):
        img = QImage(320, 240, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(QColor((i * 31) % 255, (i * 57) % 255, 180))
        qb = QBuffer()
        qb.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(qb, "PNG")
        data = bytes(qb.data().data())
        qb.close()
        srcs.append(register_image_bytes(data))
    t_cold0 = time.perf_counter_ns()
    for s in srcs:
        resolve_image(s)
        resolve_image_scaled(s, 96, 72)
    img_cold_ms = (time.perf_counter_ns() - t_cold0) / 1e6
    t_warm0 = time.perf_counter_ns()
    for s in srcs:
        resolve_image_scaled(s, 96, 72)
    img_warm_ms = (time.perf_counter_ns() - t_warm0) / 1e6
    results.append(
        (
            "200-image cold decode+scale vs LRU hit",
            f"cold={img_cold_ms:.2f} ms, warm={img_warm_ms:.2f} ms",
        )
    )
    clear_images()

    # 4. 1,000-heading document outline build
    h_doc = _heading_doc(1000)
    h_med, h_p95 = _sample_ms(lambda: collect_entries(h_doc), warmup=2, samples=15)
    results.append(
        ("1,000-heading Outline extraction", f"median={h_med:.2f} ms, p95={h_p95:.2f} ms")
    )

    print("| Benchmark | Measured Result |")
    print("| --- | --- |")
    for label, val in results:
        print(f"| {label} | {val} |")


if __name__ == "__main__":
    main()
