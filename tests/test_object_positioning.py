# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Stage 2 regression tests: Smart Alignment Guides, HUD, Layout Flyout, Anchor Glyph,
Glue Connectors, Drawing Canvas, Linked Text Boxes, Inspector, Selection Pane, and
Coordinate-Preserving Wrap Switching.
"""

from __future__ import annotations

from PySide6.QtCore import Qt

from solidwriting.editor.commands import (
    ShapePropsPatch,
    insert_shape,
    locate_shape,
    set_shape_props,
)
from solidwriting.layout.alignment_guides import (
    PageSnapTargets,
    _AxisCandidate,
    format_dimension_hud,
    lock_axis_delta,
    snap_move_rect,
    snap_resize_rect,
)
from solidwriting.layout.connectors import (
    DrawingCanvasMetrics,
    TextBoxLinkChain,
    expand_canvas_bounds,
    fit_canvas_bounds,
    nearest_connection_site,
    route_connector,
    scale_canvas_rects,
    shape_connection_sites,
)
from solidwriting.layout.geometry import Rect
from solidwriting.model.document import (
    CharStyle,
    Document,
    ImageAnchor,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    ShapeFillSolid,
)
from solidwriting.model.ids import fresh_id
from solidwriting.ui.main_window import ViewOptions, mount_editor


def test_phase2_smart_guides_center_margin_siblings_equal_spacing_and_alt_bypass() -> None:
    targets = PageSnapTargets(
        page_index=0,
        page_width=816.0,
        page_height=1056.0,
        v_targets=(
            _AxisCandidate(408.0, 0.0, 1056.0, "page_center"),
            _AxisCandidate(72.0, 0.0, 1056.0, "margin"),
            _AxisCandidate(744.0, 0.0, 1056.0, "margin"),
        ),
        h_targets=(
            _AxisCandidate(528.0, 0.0, 816.0, "page_center"),
            _AxisCandidate(72.0, 0.0, 816.0, "margin"),
        ),
        siblings=(
            Rect(page_index=0, x=100.0, y=200.0, width=80.0, height=60.0),
            Rect(page_index=0, x=220.0, y=200.0, width=80.0, height=60.0),
        ),
    )

    # 1. Page center snap (box center at 406 -> snaps to 408)
    r_center = snap_move_rect(
        Rect(page_index=0, x=356.0, y=100.0, width=100.0, height=50.0),
        targets,
        tolerance_px=5.0,
    )
    assert r_center.snapped_x is True
    assert abs((r_center.x + 50.0) - 408.0) < 1e-6
    assert any(g.kind == "page_center" and g.orientation == "v" for g in r_center.guides)

    # 2. Alt bypass suppresses all snapping and guides
    r_bypass = snap_move_rect(
        Rect(page_index=0, x=356.0, y=100.0, width=100.0, height=50.0),
        targets,
        tolerance_px=5.0,
        bypass=True,
    )
    assert r_bypass.snapped_x is False
    assert r_bypass.x == 356.0
    assert r_bypass.guides == ()

    # 3. Equal-spacing detection: gap between sibling 1 (100..180) and sibling 2 (220..300) is
    # 40px. Placing a 3rd box near x=342 (target 300+40=340) snaps to x=340 with an
    # EqualSpacingIndicator.
    r_eq = snap_move_rect(
        Rect(page_index=0, x=342.0, y=200.0, width=80.0, height=60.0),
        targets,
        tolerance_px=5.0,
    )
    assert r_eq.snapped_x is True
    assert abs(r_eq.x - 340.0) < 1e-6
    assert len(r_eq.spacing) == 1
    assert r_eq.spacing[0].orientation == "h"
    assert abs(r_eq.spacing[0].gap_px - 40.0) < 1e-6

    # 4. Resize edge snap to right margin (744)
    r_res = snap_resize_rect(
        Rect(page_index=0, x=540.0, y=100.0, width=201.0, height=60.0),
        "e",
        targets,
        tolerance_px=5.0,
    )
    assert r_res.snapped_x is True
    assert abs((r_res.x + r_res.width) - 744.0) < 1e-6

    # 5. Shift axis lock
    assert lock_axis_delta(30.0, 12.0, True) == (30.0, 0.0)
    assert lock_axis_delta(8.0, -25.0, True) == (0.0, -25.0)
    assert lock_axis_delta(8.0, -25.0, False) == (8.0, -25.0)


def test_phase2_dimension_hud_unit_formatting() -> None:
    assert format_dimension_hud(96.0, 192.0, 96.0, 48.0, unit="in", mode="move") == (
        "X: 1.00 in, Y: 2.00 in"
    )
    assert format_dimension_hud(0.0, 0.0, 96.0, 48.0, unit="in", mode="resize") == (
        "W: 1.00 in × H: 0.50 in"
    )
    assert format_dimension_hud(0.0, 0.0, 96.0, 48.0, unit="px", mode="resize") == (
        "W: 96 px × H: 48 px"
    )
    assert format_dimension_hud(0.0, 0.0, 0.0, 0.0, mode="rotate", angle_deg=45.0) == "45.0°"


def test_phase2_glue_connectors_drawing_canvas_and_linked_text_boxes() -> None:
    rect_a = Rect(page_index=0, x=100.0, y=100.0, width=100.0, height=60.0)
    rect_b = Rect(page_index=0, x=300.0, y=180.0, width=100.0, height=60.0)
    sites_a = shape_connection_sites("a", rect_a)
    assert len(sites_a) == 8
    east_a = next(s for s in sites_a if s.name == "e")
    assert (east_a.x, east_a.y) == (200.0, 130.0)

    snapped_site = nearest_connection_site(
        204.0, 132.0, {"a": rect_a, "b": rect_b}, snap_radius_px=12.0
    )
    assert snapped_site is not None
    assert snapped_site.shape_id == "a"
    assert snapped_site.name == "e"

    elbow = route_connector((200.0, 130.0), (300.0, 210.0), kind="elbow")
    assert len(elbow.points) == 4
    assert elbow.bbox.x == 200.0
    assert elbow.bbox.width == 100.0

    # Drawing Canvas Fit / Expand / Scale
    fitted = fit_canvas_bounds((rect_a, rect_b), padding_px=10.0)
    assert fitted is not None
    assert fitted.x == 90.0 and fitted.y == 90.0
    expanded = expand_canvas_bounds(fitted, delta_px=20.0)
    assert expanded.width > fitted.width
    scaled_c, scaled_m = scale_canvas_rects(
        DrawingCanvasMetrics(x=100.0, y=100.0, width=200.0, height=100.0),
        (rect_a,),
        1.5,
    )
    assert abs(scaled_c.width - 300.0) < 1e-6
    assert abs(scaled_m[0].width - 150.0) < 1e-6

    # Linked Text Boxes chain & cycle prevention
    chain = TextBoxLinkChain()
    assert chain.link("tb1", "tb2") is True
    assert chain.link("tb2", "tb3") is True
    assert chain.link("tb3", "tb1") is False  # cycle rejected
    assert chain.chain_from("tb1") == ("tb1", "tb2", "tb3")
    assert chain.break_link("tb2") is True
    assert chain.chain_from("tb1") == ("tb1", "tb2")


def _sample_doc() -> Document:
    return Document(
        blocks=(
            Paragraph(
                id="p1",
                revision=1,
                style=ParaStyle(
                    align="left",
                    line_height=1.15,
                    space_before_px=0.0,
                    space_after_px=8.0,
                    indent_first_line_px=0.0,
                    indent_left_px=0.0,
                ),
                runs=(
                    Run(
                        text="Hello Phase 2 visual object positioning.",
                        style=CharStyle(
                            font_family="Calibri",
                            font_size_px=14.67,
                            bold=False,
                            italic=False,
                            underline=False,
                            strikethrough=False,
                            color="#000000",
                        ),
                    ),
                ),
            ),
        ),
        section=SectionProps(
            page_width_px=816.0,
            page_height_px=1056.0,
            margin_px=PageMargins(top=72.0, right=72.0, bottom=72.0, left=72.0),
        ),
    )


def test_phase2_coordinate_preserving_wrap_switching_and_fixed_position(qapp) -> None:
    from solidwriting.model.position import DocPosition, DocSelection

    app = mount_editor(_sample_doc())
    try:
        p0 = DocPosition(block_id="p1", offset=0)
        app.runtime.selection = DocSelection(anchor=p0, focus=p0)
        sid = fresh_id()
        app.runtime.dispatch(insert_shape("rect", sid))
        app.runtime.dispatch(
            set_shape_props(
                sid,
                ShapePropsPatch(
                    wrap="square",
                    anchor=ImageAnchor(
                        behind=False,
                        rel_from_h="page",
                        rel_from_v="page",
                        offset_x_px=240.0,
                        offset_y_px=310.0,
                    ),
                ),
            )
        )
        app.select_object(sid)

        # Switching to behind -> inFront -> square MUST preserve (240, 310)!
        app.set_object_wrap_mode(sid, "behind")
        loc = locate_shape(app.runtime.doc, sid)
        assert loc is not None and loc.block.anchor is not None
        assert loc.block.anchor.behind is True
        assert abs(loc.block.anchor.offset_x_px - 240.0) < 1e-6
        assert abs(loc.block.anchor.offset_y_px - 310.0) < 1e-6

        app.set_object_wrap_mode(sid, "inFront")
        loc = locate_shape(app.runtime.doc, sid)
        assert loc is not None and loc.block.anchor is not None
        assert loc.block.anchor.behind is False
        assert abs(loc.block.anchor.offset_x_px - 240.0) < 1e-6
        assert abs(loc.block.anchor.offset_y_px - 310.0) < 1e-6

        # Toggle Move with text vs Fix position on page
        app.set_object_fixed_position(sid, False)
        loc = locate_shape(app.runtime.doc, sid)
        assert loc is not None and loc.block.anchor is not None
        assert loc.block.anchor.rel_from_v == "paragraph"
        app.set_object_fixed_position(sid, True)
        loc = locate_shape(app.runtime.doc, sid)
        assert loc is not None and loc.block.anchor is not None
        assert loc.block.anchor.rel_from_v == "page"
    finally:
        app.destroy()


def test_phase2_layout_flyout_anchor_glyph_inspector_selection_pane_and_tabs(qapp) -> None:
    app = mount_editor(_sample_doc(), view=ViewOptions(zoom=1.0))
    app.build_ribbon()
    try:
        app.window.resize(1280, 820)
        app.window.show()
        qapp.processEvents()

        sid = fresh_id()
        app.runtime.dispatch(insert_shape("roundRect", sid))
        app.runtime.dispatch(
            set_shape_props(
                sid,
                ShapePropsPatch(
                    wrap="square",
                    anchor=ImageAnchor(
                        behind=False,
                        rel_from_h="page",
                        rel_from_v="page",
                        offset_x_px=200.0,
                        offset_y_px=180.0,
                    ),
                ),
            )
        )
        app.select_object(sid)
        qapp.processEvents()

        # Layout Options Flyout visible and focus-safe
        assert not app._layout_flyout.isHidden()
        assert app._layout_flyout.focusPolicy() == Qt.FocusPolicy.NoFocus
        app._layout_flyout.toggle_popover()
        assert app._layout_flyout.is_popover_open is True
        assert not app._layout_flyout.popover.isHidden()
        assert len(app._layout_flyout._wrap_buttons) == 7

        # Paragraph Anchor Glyph visible for floating object
        assert app._anchor_overlay.isVisible() is True
        assert app._anchor_overlay.block_id == sid

        # Format Object Inspector opens and live-updates shape fill & rotation
        insp = app.open_format_object_inspector()
        assert not insp.isHidden()
        app._inspector_apply_fill("#22aa66")
        loc = locate_shape(app.runtime.doc, sid)
        assert loc is not None and isinstance(loc.block.fill, ShapeFillSolid)
        assert loc.block.fill.color == "#22aa66"

        # Selection Pane lists the shape
        pane = app.open_selection_pane()
        assert not pane.isHidden()
        assert pane._list.count() >= 1

        # Ctrl+Drag duplicate creates a 2nd shape at the dropped offset
        before_shapes = [b for b in app.runtime.doc.blocks if getattr(b, "kind", None) == "shape"]
        app._duplicate_object_at(sid, 360.0, 220.0)
        after_shapes = [b for b in app.runtime.doc.blocks if getattr(b, "kind", None) == "shape"]
        assert len(after_shapes) == len(before_shapes) + 1
        dup_id = app.selected_object_id()
        assert dup_id is not None and dup_id != sid
        dup_loc = locate_shape(app.runtime.doc, dup_id)
        assert dup_loc is not None and dup_loc.block.anchor is not None
        assert abs(dup_loc.block.anchor.offset_x_px - 360.0) < 1e-6
        assert abs(dup_loc.block.anchor.offset_y_px - 220.0) < 1e-6

        # Picture Format & Shape Format contextual tabs have expanded production controls
        ctl = app.ribbon_controller
        assert ctl is not None
        pic_panel = ctl.tabs_by_id["picture"].panel
        shp_panel = ctl.tabs_by_id["shape"].panel
        assert pic_panel.layout().count() >= 3  # Adjust, Arrange, Size groups
        assert shp_panel.layout().count() >= 3  # Shape Styles, Arrange, Size groups

        # Runtime Dark Mode propagation does not raise and updates overlays
        app.set_theme("dark")
        assert app._layout_flyout._theme_mode == "dark"
    finally:
        app.destroy()
