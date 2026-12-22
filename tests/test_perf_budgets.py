# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Performance behavior checks: smooth zoom/caret, cache bounds, and incremental paste."""

from __future__ import annotations

from typing import Any

import pytest
from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from solidwriting.editor.commands import insert_block_fragment
from solidwriting.input.clipboard import BlockFragment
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
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.editor_panes import collect_entries
from solidwriting.ui.image_registry import (
    clear_images,
    register_image_bytes,
    resolve_image_scaled,
)
from solidwriting.ui.qt_canvas import QtMeasureContext
from solidwriting.ui.smooth_motion import CaretGlideTracker


def test_two_stage_smooth_zoom_preview_and_animation_effects_commit(
    build: Any,
) -> None:
    long_doc = doc_of("\n".join(f"Smooth zoom test paragraph {i}" for i in range(40)))
    editor = build(doc=long_doc)
    editor.window.resize(1000, 700)
    editor.window.show()
    qapp = QApplication.instance()
    assert qapp is not None
    qapp.processEvents()
    layer = editor.view.layer
    layer.flush()
    base_geometry = [layer.page_geometry(i) for i in range(len(editor.tree.pages))]
    base_images = {
        index: surface.image for index, surface in editor.view.surfaces.items()
    }
    assert base_images and all(image is not None for image in base_images.values())

    # Rapid accumulation enters Stage 1 preview cleanly without full relayout per frame.
    editor.set_smooth_zoom_enabled(True)
    editor.set_editor_setting("sw-animation-effects", "on")
    editor.animate_zoom_to(1.4, duration_ms=120)
    assert editor._zoom_anim_target == 1.4

    editor._zoom_anim_base = 1.0
    for step in range(25):
        value = 1.0 + (step % 10) * 0.04
        editor._on_smooth_zoom_step(value)
        assert editor.view.transform().m11() == pytest.approx(value)
        assert editor.view.layer.get_zoom() == pytest.approx(1.0)
        assert editor.view.layer.dirty_pages() == ()
        for index, geometry in enumerate(base_geometry):
            assert editor.view.layer.page_geometry(index) == pytest.approx(geometry)
        for index, image in base_images.items():
            assert editor.view.surfaces[index].image is image

    editor.finish_zoom_animation()
    assert editor.view.layer.get_zoom() == pytest.approx(1.4)
    assert editor.view.transform().m11() == pytest.approx(1.4)
    assert editor.view.layer.dirty_pages()
    editor.view.layer.flush()
    assert editor.view.layer.dirty_pages() == ()
    _left, _top, width, height = editor.view.layer.page_geometry(0)
    image0 = editor.view.surfaces[0].image
    assert image0 is not None
    assert (image0.width(), image0.height()) == (round(width * 1.4), round(height * 1.4))

    # Turning Smooth Zoom off directly falls back to synchronous commit,
    # independently of Animation Effects.
    editor.set_editor_setting("sw-animation-effects", "off")
    assert editor.smooth_zoom_enabled() is True
    editor.set_editor_setting("sw-smooth-zoom", "off")
    assert editor.smooth_zoom_enabled() is False
    editor.animate_zoom_to(1.8)
    assert abs(editor.view.layer.get_zoom() - 1.8) < 0.01
    assert editor.view.transform().m11() == pytest.approx(1.8)
    editor.view.layer.flush()
    _left, _top, width, height = editor.view.layer.page_geometry(0)
    image0 = editor.view.surfaces[0].image
    assert image0 is not None
    assert (image0.width(), image0.height()) == (round(width * 1.8), round(height * 1.8))
    editor.set_editor_setting("sw-smooth-zoom", "on")
    editor.set_editor_setting("sw-animation-effects", "on")


def test_smooth_caret_glide_tracker_and_preference_roundtrip(build: Any) -> None:
    editor = build(doc=doc_of("Caret glide test text"))
    assert editor.smooth_caret_enabled() is True
    editor.set_editor_setting("sw-smooth-caret", "on")
    assert editor.smooth_caret_enabled() is True

    tracker = CaretGlideTracker(duration_ms=80.0)
    assert tracker.set_target(10.0, 20.0, 18.0, now_ms=1000.0) is False
    assert tracker.set_target(110.0, 20.0, 18.0, now_ms=1000.0) is True
    mid = tracker.advance(now_ms=1040.0)
    assert mid is not None and 50.0 < mid[0] < 110.0
    end = tracker.advance(now_ms=1080.0)
    assert end == (110.0, 20.0, 18.0) and tracker.active is False

    editor.set_editor_setting("sw-smooth-caret", "off")
    assert editor.smooth_caret_enabled() is False


def test_scaled_image_cache_and_large_table_bisect_hit_test(qapp: Any) -> None:
    del qapp
    clear_images()
    try:
        img = QImage(400, 300, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(QColor("#2b6cb0"))
        qb = QBuffer()
        qb.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(qb, "PNG")
        data = bytes(qb.data().data())
        qb.close()
        src = register_image_bytes(data)
        first = resolve_image_scaled(src, 100, 80)
        assert (
            first is not None
            and first.image.width() <= 100
            and first.image.height() <= 80
        )
        second = resolve_image_scaled(src, 100, 80)
        assert second is first
    finally:
        clear_images()

    set_measure_context(QtMeasureContext())
    char = CharStyle("Calibri", 14.0, False, False, False, False, "#111111")
    para = ParaStyle("left", 1.15, 0.0, 2.0, 0.0, 0.0)
    rows = 400
    tbl = TableBlock(
        id="t_bisect",
        revision=0,
        rows=tuple(
            TableRow(
                cells=tuple(
                    TableCell(
                        id=f"c_{r}_{c}",
                        blocks=(
                            Paragraph(
                                id=f"p_{r}_{c}",
                                revision=0,
                                runs=(Run(f"{r},{c}", char),),
                                style=para,
                            ),
                        ),
                    )
                    for c in range(4)
                )
            )
            for r in range(rows)
        ),
        col_fractions=(0.25, 0.25, 0.25, 0.25),
    )
    doc = Document(
        section=SectionProps(816.0, 1056.0, PageMargins(72.0, 72.0, 72.0, 72.0)),
        blocks=(tbl, Paragraph(id="end", revision=0, runs=(Run("end", char),), style=para)),
    )
    tree = create_layout_engine().layout(doc)
    page0 = tree.pages[0]
    first_cell = page0.blocks[0].table.rows[2].cells[1]  # type: ignore[union-attr]
    hit = hit_test_cell(
        tree, 0, first_cell.x + 5.0, first_cell.y + 5.0
    )
    assert hit is not None
    assert hit.row == first_cell.origin_row and hit.col == first_cell.origin_col


def test_i3_incremental_paste_matches_fresh_layout_and_outline_scale() -> None:
    set_measure_context(QtMeasureContext())
    char = CharStyle("Calibri", 14.0, False, False, False, False, "#111111")
    h1 = ParaStyle("left", 1.15, 2.0, 2.0, 0.0, 0.0, named_style="Heading 1")
    para = ParaStyle("left", 1.15, 0.0, 2.0, 0.0, 0.0)
    base_blocks = tuple(
        Paragraph(
            id=f"h{i}",
            revision=0,
            runs=(Run(f"Heading {i}", char),),
            style=h1 if i % 4 == 0 else para,
        )
        for i in range(200)
    )
    doc = Document(
        section=SectionProps(816.0, 1056.0, PageMargins(72.0, 72.0, 72.0, 72.0)),
        blocks=base_blocks,
    )
    # 1,000-heading outline stays responsive.
    big_headings_doc = Document(
        section=doc.section,
        blocks=tuple(
            Paragraph(id=f"bh{i}", revision=0, runs=(Run(f"H {i}", char),), style=h1)
            for i in range(1000)
        ),
    )
    assert len(collect_entries(big_headings_doc)) == 1000

    # I3 equivalence check: splicing a pasted block equals a fresh scratch layout.
    from solidwriting.editor.runtime import EditorRuntime

    rt = EditorRuntime(doc)
    p0 = doc.blocks[0]
    rt.selection = DocSelection(
        anchor=DocPosition(p0.id, 0), focus=DocPosition(p0.id, 0)
    )
    pasted = Paragraph(id="paste_p", revision=0, runs=(Run("Pasted Heading", char),), style=h1)
    rt.dispatch(insert_block_fragment(BlockFragment(blocks=(pasted,))))
    eng_inc = create_layout_engine()
    _ = eng_inc.layout(doc)
    inc_tree = eng_inc.layout(rt.doc)
    fresh_tree = create_layout_engine().layout(rt.doc)
    assert len(inc_tree.pages) == len(fresh_tree.pages)
    assert [pg.blocks[0].block_id for pg in inc_tree.pages] == [
        pg.blocks[0].block_id for pg in fresh_tree.pages
    ]
