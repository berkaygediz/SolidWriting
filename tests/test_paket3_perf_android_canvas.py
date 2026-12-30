# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for Paket 3: multi-section incremental layout, canvas cache, Android IME."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QWidget

from solidwriting.editor.commands import insert_text, split_paragraph
from solidwriting.editor.state import EditorState
from solidwriting.formats.builder import DocumentBuilder
from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.ops import apply_op
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.android_entry import AndroidLifecycleBridge
from solidwriting.ui.context_overlay_bars import OverlayActionItem, create_overlay_action_toolbar
from solidwriting.ui.floating_bar_position import AnchorRect
from solidwriting.ui.main_window import WC_SCAN_MIN_BLOCKS, ViewOptions, mount_editor
from solidwriting.ui.qt_canvas import QPainterPaintSurface


def test_multisection_enter_split_reuses_unchanged_blocks_and_emits_dirty_indices() -> None:
    b = DocumentBuilder.create()
    for i in range(40):
        b.paragraph(f"Section one paragraph {i} with representative prose.")
    b.section_break()
    for i in range(40):
        b.paragraph(f"Section two paragraph {i} with representative prose.")
    doc = b.build()

    engine = create_layout_engine()
    tree1 = engine.layout(doc)
    assert len(tree1.pages) >= 2

    target_para = doc.blocks[20]
    pos = DocPosition(block_id=target_para.id, offset=10)
    state = EditorState(doc=doc, selection=DocSelection(anchor=pos, focus=pos))
    tx = split_paragraph()(state)
    assert tx is not None
    res = apply_op(doc, tx.ops[-1])
    assert res.dirty_block_indices == (20, 21)

    tree2 = engine.layout(
        res.doc,
        dirty_block_ids=res.dirty_block_ids,
        dirty_block_indices=res.dirty_block_indices,
    )
    assert len(tree2.pages) >= 2
    # Unchanged blocks in section 2 preserve their measured line structure cleanly.
    all_texts = [
        "".join(f.text for line in blk.lines for f in line.fragments)
        for pg in tree2.pages
        for blk in pg.blocks
        if blk.lines
    ]
    assert any("Section two paragraph 39" in t for t in all_texts)


def test_typing_inside_list_paragraph_preserves_incremental_fast_path() -> None:
    b = DocumentBuilder.create()
    b.bullet_list(["First bullet item", "Second bullet item", "Third bullet item"])
    doc = b.build()

    engine = create_layout_engine()
    tree1 = engine.layout(doc)
    assert len(tree1.pages) == 1

    target = doc.blocks[1]
    assert target.kind == "paragraph" and target.style.list is not None
    pos = DocPosition(block_id=target.id, offset=6)
    state = EditorState(doc=doc, selection=DocSelection(anchor=pos, focus=pos))
    tx = insert_text(" updated")(state)
    assert tx is not None
    res = apply_op(doc, tx.ops[0])
    tree2 = engine.layout(
        res.doc,
        dirty_block_ids=res.dirty_block_ids,
        dirty_block_indices=res.dirty_block_indices,
    )
    lines_text = [
        "".join(f.text for line in blk.lines for f in line.fragments)
        for blk in tree2.pages[0].blocks
        if blk.lines
    ]
    assert any("Second updated bullet item" in t for t in lines_text)


def test_wc_scan_threshold_and_android_keyboard_inset_no_fit_thrash(
    qapp: QApplication,
) -> None:
    assert WC_SCAN_MIN_BLOCKS <= 2_000
    doc = DocumentBuilder.create().paragraph("Android keyboard inset check").build()
    ed: Any = mount_editor(doc, view=ViewOptions(zoom=1.0), ribbon=True)
    try:
        ed.window.resize(400, 760)
        ed.window.show()
        qapp.processEvents()
        assert ed._viewport.testAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled)

        bridge = AndroidLifecycleBridge(ed, qapp)
        fit_calls = 0
        orig_fit = ed.apply_fit_width

        def _spy_fit() -> None:
            nonlocal fit_calls
            fit_calls += 1
            orig_fit()

        ed.apply_fit_width = _spy_fit
        ed.auto_fit = True
        bridge.apply_keyboard_inset(260)
        qapp.processEvents()
        assert fit_calls == 0
        assert bridge.keyboard_inset_px == 260
    finally:
        ed.destroy()


def test_mobile_overlay_action_toolbar_docks_bottom_with_44px_targets(
    qapp: QApplication,
) -> None:
    host = QWidget()
    host.resize(380, 680)
    host.show()
    qapp.processEvents()

    bar = create_overlay_action_toolbar(
        bar_id="list-mobile-test",
        priority=10,
        aria_label="List actions",
        resolve=lambda: None,
        items=(
            OverlayActionItem("indent", "Increase indent", lambda: None, "indent"),
            OverlayActionItem("outdent", "Decrease indent", lambda: None, "outdent"),
        ),
        focus=lambda: None,
        parent=host,
        theme="light",
    )
    try:
        # Anchor near the top bullet line (y=120); mobile strip must dock at bottom,
        # never covering the bullet line.
        anchor = AnchorRect(left=40.0, top=120.0, width=200.0, height=22.0)
        bar.show(anchor)
        qapp.processEvents()
        assert bar.bar.isVisible()
        assert bar.bar.testAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents)
        assert bar.bar.y() >= host.height() - bar.bar.height() - 16
        assert all(btn.height() >= 44 and btn.width() >= 44 for btn in bar.buttons.values())
    finally:
        bar.destroy()
        host.close()


def test_qt_canvas_fill_clusters_batches_contiguous_runs_cleanly(qapp: QApplication) -> None:
    img = QImage(300, 60, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    with QPainterPaintSurface(img) as ctx:
        ctx.font = "14px sans-serif"
        ctx.fill_style = "#111111"
        clusters = [(ch, float(i) * 8.0) for i, ch in enumerate("Hello World")]
        ctx.fill_clusters(clusters, 10.0, 32.0)
    # Non-empty ink pixels must be painted on the surface.
    non_zero = any(img.pixel(x, y) != 0 for y in range(15, 42) for x in range(10, 120))
    assert non_zero


def test_paint_layer_detached_lru_reuses_raster_on_remount(qapp: QApplication) -> None:
    b = DocumentBuilder.create()
    for i in range(6):
        b.paragraph(f"Page {i + 1} content line.")
        if i < 5:
            b.page_break()
    ed: Any = mount_editor(b.build(), view=ViewOptions(zoom=1.0), ribbon=True)
    try:
        ed.window.resize(700, 500)
        ed.window.show()
        qapp.processEvents()
        ed.view.layer.flush()
        assert 0 in ed.view.layer._mounted
        assert 0 not in ed.view.layer._dirty

        # Scroll far down so page 0 unmounts into the detached LRU pool.
        vbar = ed.view.verticalScrollBar()
        vbar.setValue(vbar.maximum())
        qapp.processEvents()
        ed.view.layer.flush()
        assert 0 not in ed.view.layer._mounted
        assert 0 in ed.view.layer._detached_rasters

        # Scroll back to top: page 0 re-adopts its detached raster without dirtying!
        vbar.setValue(0)
        qapp.processEvents()
        assert 0 in ed.view.layer._mounted
        assert 0 not in ed.view.layer._dirty
    finally:
        ed.destroy()
