# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for Stage 2 image/shape UX, inspector, overlays, and UI hot paths."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest
from e2e_helpers import build as build
from e2e_helpers import doc_of, place_caret

import solidwriting.cli as sw_cli
import solidwriting.layout.geometry as sw_geometry
import solidwriting.ui.floating_toolbars as floating_toolbars
from solidwriting.editor.commands import (
    ShapePropsPatch,
    insert_image,
    insert_shape,
    locate_image,
    locate_shape,
    set_shape_props,
)
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.export_pipeline import run_export
from solidwriting.model.document import ImageAnchor, ImageBlock, ShapeBlock
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.image_registry import register_image, registered_images
from solidwriting.ui.main_window import HRulerGeom, VRulerGeom
from solidwriting.ui.object_inspector import FormatObjectInspector
from solidwriting.ui.object_position_overlays import LayoutOptionsFlyout, LiveDimensionHud
from solidwriting.ui.preference_store import (
    JsonPreferenceStore,
    preference_store,
    set_preference_store,
)


def _sample_png_bytes() -> bytes:
    import base64

    return base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAADklEQVR4nGP4z8DAwMAA"
        "AwAB/wL+q60AAAAASUVORK5CYII="
    )


def test_wave2_format_inspector_honest_controls_and_editing_finished(qapp: Any) -> None:
    """FormatObjectInspector disables wrong tabs, drops dead slider, uses × and editingFinished."""
    size_commits: list[tuple[float, float, float]] = []
    insp = FormatObjectInspector(
        on_apply_size=lambda w, h, r: size_commits.append((w, h, r))
    )
    try:
        assert not hasattr(insp, "_transp_slider")
        close_btn = insp.findChild(
            type(insp._lock_aspect).__mro__[1].__mro__[0], "inspector-close-btn"
        )
        assert close_btn is not None and close_btn.text() == "×"

        # Typing into spinbox without editingFinished must not spam commits
        insp.load_object(
            block_id="shp1",
            kind="shape",
            width_px=100.0,
            height_px=50.0,
            x_px=10.0,
            y_px=20.0,
        )
        assert insp._tabs.isTabEnabled(1) is True  # Fill && Line
        assert insp._tabs.isTabEnabled(2) is False  # Picture
        insp._w_spin.setValue(4.0)
        assert size_commits == []
        insp._w_spin.editingFinished.emit()
        assert len(size_commits) == 1

        # Switching to image disables Fill && Line and enables Picture
        insp._tabs.setCurrentIndex(1)
        insp.load_object(
            block_id="img1",
            kind="image",
            width_px=100.0,
            height_px=50.0,
            x_px=10.0,
            y_px=20.0,
        )
        assert insp._tabs.isTabEnabled(1) is False
        assert insp._tabs.isTabEnabled(2) is True
        assert insp._tabs.currentIndex() == 0
    finally:
        insp.close()


def test_wave2_overlays_dark_radio_offscreen_hide_and_hud_cache(
    qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """LayoutOptionsFlyout hides off-screen and themes radios; LiveDimensionHud caches CSS."""
    from PySide6.QtWidgets import QWidget

    host = QWidget()
    host.resize(800, 600)
    flyout = LayoutOptionsFlyout(
        host,
        on_wrap_selected=lambda _m: None,
        on_fix_position_changed=lambda _f: None,
        on_see_more=lambda: None,
    )
    hud = LiveDimensionHud(host)
    try:
        flyout.apply_theme("dark")
        assert "QRadioButton::indicator" in flyout.popover.styleSheet()

        flyout.sync_and_place(200, 150, wrap_mode="square", fixed_position=False, theme_mode="dark")
        assert not flyout.isHidden()
        flyout.toggle_popover()
        assert not flyout.popover.isHidden()

        # Off-screen below viewport hides flyout + popover cleanly
        flyout.sync_and_place(200, 900, wrap_mode="square", fixed_position=False, theme_mode="dark")
        assert flyout.isHidden()
        assert flyout.popover.isHidden()

        style_calls = 0
        real_set_style = hud.setStyleSheet

        def counted_style(css: str) -> None:
            nonlocal style_calls
            style_calls += 1
            real_set_style(css)

        monkeypatch.setattr(hud, "setStyleSheet", counted_style)
        for idx in range(5):
            hud.show_hud(f"{idx} cm", 50 + idx, 50, snapped=False, theme_mode="dark")
        assert style_calls == 1
        hud.show_hud("6 cm", 56, 50, snapped=True, theme_mode="dark")
        assert style_calls == 2
    finally:
        host.close()


def test_wave2_rotated_object_handle_and_rotate_hit_test(build: Any, qapp: Any) -> None:
    """Rotated ObjectFrame handles and rotate circle hit-test at their rotated screen coords."""
    editor = build(ribbon=False)
    place_caret(editor, "p0", 0)
    editor.runtime.dispatch(insert_shape("rect", "rotshp"))
    editor.runtime.dispatch(
        set_shape_props(
            "rotshp",
            ShapePropsPatch(
                width_px=120.0,
                height_px=60.0,
                rotation=90.0,
                anchor=ImageAnchor(
                    behind=False,
                    rel_from_h="page",
                    rel_from_v="page",
                    offset_x_px=200.0,
                    offset_y_px=200.0,
                ),
            ),
        )
    )
    editor.select_object("rotshp")
    qapp.processEvents()

    frame_view = editor.object_frame_view
    frame_item = frame_view.frame_item
    frame_view.frame_transform(90.0)
    rot_pt = editor.view.mapFromScene(frame_item.mapToScene(frame_item.rotate_center()))
    assert frame_view.rotate_at(rot_pt.x(), rot_pt.y()) is True
    nw_pt = editor.view.mapFromScene(frame_item.mapToScene(frame_item.handle_center(0)))
    assert frame_view.handle_at(nw_pt.x(), nw_pt.y()) == "nw"
    # Verify rotation actually shifted the rotate handle away from unrotated position.
    page = frame_item.parentItem()
    assert page is not None
    unrot_pt = editor.view.mapFromScene(page.mapToScene(frame_item.rotate_center()))
    assert math.hypot(rot_pt.x() - unrot_pt.x(), rot_pt.y() - unrot_pt.y()) > 10.0


def test_wave2_undoable_alt_text_and_docx_roundtrip(build: Any, qapp: Any) -> None:
    """Alt text updates via undoable command on ImageBlock/ShapeBlock and round-trips DOCX descr.
    """
    editor = build(ribbon=False)
    place_caret(editor, "p0", 0)
    editor.runtime.dispatch(insert_shape("rect", "altshp"))
    import hashlib

    png = _sample_png_bytes()
    mid = hashlib.sha256(png).hexdigest()
    uri = f"sw-media:{mid}"
    register_image(uri, png)
    editor.runtime.dispatch(insert_image(uri, 40.0, 40.0, mid))
    img = next(b for b in editor.runtime.doc.blocks if isinstance(b, ImageBlock))

    editor.select_object("altshp")
    editor._inspector_apply_alt_text("Architecture diagram")
    shp_loc = locate_shape(editor.runtime.doc, "altshp")
    assert shp_loc is not None and shp_loc.block.alt_text == "Architecture diagram"

    editor.select_object(img.id)
    editor._inspector_apply_alt_text("Company logo")
    img_loc = locate_image(editor.runtime.doc, img.id)
    assert img_loc is not None and img_loc.image.alt_text == "Company logo"

    # Undo reverses image alt text cleanly
    editor.runtime.undo()
    img_loc2 = locate_image(editor.runtime.doc, img.id)
    assert img_loc2 is not None and img_loc2.image.alt_text is None
    editor.runtime.redo()

    # Export DOCX -> Import DOCX preserves wp:docPr/@descr on both
    exported = run_export(editor.runtime.doc, "docx", images=registered_images())
    reimported = run_import(exported.bytes).doc
    re_shapes = [b for b in reimported.blocks if isinstance(b, ShapeBlock)]
    re_imgs = [b for b in reimported.blocks if isinstance(b, ImageBlock)]
    assert any(s.alt_text == "Architecture diagram" for s in re_shapes)
    assert any(i.alt_text == "Company logo" for i in re_imgs)


def test_wave2_single_undo_duplicate_and_inspector_position_and_image_reorder(
    build: Any, qapp: Any
) -> None:
    """Duplicate & inspector position take one undo step; SelectionPane reorders images."""
    editor = build(ribbon=False)
    place_caret(editor, "p0", 0)
    import hashlib

    png = _sample_png_bytes()
    mid = hashlib.sha256(png).hexdigest()
    uri = f"sw-media:{mid}"
    register_image(uri, png)
    editor.runtime.dispatch(insert_image(uri, 50.0, 50.0, mid))
    img = next(b for b in editor.runtime.doc.blocks if isinstance(b, ImageBlock))

    before_count = len([b for b in editor.runtime.doc.blocks if isinstance(b, ImageBlock)])
    editor._duplicate_object_at(img.id, 180.0, 220.0)
    dup_id = editor.selected_object_id()
    assert dup_id is not None and dup_id != img.id
    after_imgs = [b for b in editor.runtime.doc.blocks if isinstance(b, ImageBlock)]
    assert len(after_imgs) == before_count + 1

    # One single undo removes the duplicated object completely
    editor.runtime.undo()
    assert len([b for b in editor.runtime.doc.blocks if isinstance(b, ImageBlock)]) == before_count

    # Inspector position commit applies wrap + coords in one undo step
    orig_loc = locate_image(editor.runtime.doc, img.id)
    assert orig_loc is not None
    orig_anchor = orig_loc.image.anchor
    orig_wrap = orig_loc.image.wrap
    editor.select_object(img.id)
    editor._inspector_apply_position(120.0, 140.0, "square", True)
    loc = locate_image(editor.runtime.doc, img.id)
    assert loc is not None and loc.image.anchor is not None
    assert loc.image.wrap == "square"
    assert loc.image.anchor.rel_from_v == "page"
    editor.runtime.undo()
    loc_undone = locate_image(editor.runtime.doc, img.id)
    assert loc_undone is not None
    assert loc_undone.image.anchor == orig_anchor
    assert loc_undone.image.wrap == orig_wrap

    # SelectionPane reorders images without throwing or no-oping
    pane = editor.open_selection_pane()
    editor.select_object(img.id)
    editor._reorder_object_from_pane(img.id, True)
    loc_z = locate_image(editor.runtime.doc, img.id)
    assert loc_z is not None and loc_z.image.anchor is not None
    assert loc_z.image.anchor.z is not None and loc_z.image.anchor.z > 0
    assert not pane.isHidden()


def test_wave2_selection_anchor_avoids_full_selection_rects_and_hotpath_guards(
    build: Any, qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """selection_anchor_rect skips selection_rects(); CaretGlide clears on scroll."""
    editor = build(doc=doc_of("first line", "middle line", "last line"), ribbon=False)
    editor.window.resize(900, 600)
    editor.window.show()
    qapp.processEvents()

    editor.set_selection(
        DocSelection(
            anchor=DocPosition("p0", 0),
            focus=DocPosition("p2", 4),
        )
    )

    def _forbidden_full_rects(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("selection_rects must not scan whole document for mini-toolbar anchor")

    monkeypatch.setattr(sw_geometry, "selection_rects", _forbidden_full_rects)
    anchor = floating_toolbars.selection_anchor_rect(editor)
    assert anchor is not None

    # CaretGlideOverlay clears cleanly on scroll
    editor._caret_glide.glide_to(40.0, 40.0, 18.0)
    editor._caret_glide.glide_to(90.0, 40.0, 18.0)
    assert editor._caret_glide.tracker.active is True
    editor._on_scroll(10)
    assert editor._caret_glide.tracker.active is False

    # HRuler & VRuler set_geom skip redundant update() calls on equal geometry
    h_updates = 0
    real_h_update = editor.ruler.update

    def counted_h_update(*args: Any) -> None:
        nonlocal h_updates
        h_updates += 1
        real_h_update(*args)

    monkeypatch.setattr(editor.ruler, "update", counted_h_update)
    hg = HRulerGeom(
        page_left=20.0,
        page_width=816.0,
        content_left=116.0,
        content_right=720.0,
        zoom=1.0,
    )
    editor.ruler.set_geom(hg)
    editor.ruler.set_geom(hg)
    assert h_updates == 1

    v_updates = 0
    real_v_update = editor.vruler.update

    def counted_v_update(*args: Any) -> None:
        nonlocal v_updates
        v_updates += 1
        real_v_update(*args)

    monkeypatch.setattr(editor.vruler, "update", counted_v_update)
    vg = VRulerGeom(
        page_top=20.0,
        page_height=1056.0,
        content_top=96.0,
        content_bottom=960.0,
        zoom=1.0,
    )
    editor.vruler.set_geom(vg)
    editor.vruler.set_geom(vg)
    assert v_updates == 1


def test_wave2_cli_mcp_respects_preference_toggle(tmp_path: Path) -> None:
    """``python -m solidwriting.cli mcp`` exits non-zero when sw-mcp-enabled == 'off'."""
    prev = preference_store()
    store = JsonPreferenceStore(tmp_path / "preferences.json")
    store.set_item("sw-mcp-enabled", "off")
    set_preference_store(store)
    try:
        code = sw_cli.main(["mcp"])
        assert code == 1
    finally:
        set_preference_store(prev)
