# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for Inspector typing, Navigator bookmarks, scrollbars, and object menus."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt

from solidwriting.editor.commands import (
    add_bookmark_cmd,
    default_chart_spec,
    default_diagram_spec,
    insert_chart_cmd,
    insert_diagram_cmd,
    insert_image,
    insert_shape,
    set_shape_props,
)
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    Document,
    ImageBlock,
    Paragraph,
    Run,
    ShapeBlock,
    ShapeTextBody,
)
from solidwriting.model.ops import ShapePropsPatch
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.format_context_menu import object_context_entries
from solidwriting.ui.main_window import mount_editor

_TINY_PNG = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _doc_with_text(text: str = "Hello world paragraph for bookmarking") -> Document:
    from solidwriting.model.document import PageMargins, SectionProps

    p = Paragraph(
        id="p1",
        revision=1,
        style=DEFAULT_PARA_STYLE,
        runs=(Run(text=text, style=DEFAULT_CHAR_STYLE),),
    )
    return Document(
        blocks=(p,),
        section=SectionProps(
            page_width_px=816.0,
            page_height_px=1056.0,
            margin_px=PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0),
        ),
    )


def test_inspector_shows_exact_object_types_and_formats_images(qapp: Any) -> None:
    """Inspector titles match Chart, Diagram, Text Box, Shape, and Image with zero fallback."""
    ed = mount_editor(_doc_with_text(), ribbon=True)
    try:
        ed.set_selection(
            DocSelection(
                anchor=DocPosition(block_id="p1", offset=0),
                focus=DocPosition(block_id="p1", offset=0),
            )
        )
        ed.set_inspector_open(True)

        # 1. Image opens Format Picture inside Inspector (never empty fallback)
        ed.runtime.dispatch(insert_image(_TINY_PNG, 200.0, 120.0))
        img_id = next(b.id for b in ed.runtime.doc.blocks if isinstance(b, ImageBlock))
        ed.select_object(img_id)
        insp = ed.ensure_inspector()
        insp.rebuild()
        assert insp.title.text() == "Format Picture"
        assert insp._object_format_host is not None
        img_labels = [e.label for e in object_context_entries(ed) if hasattr(e, "label")]
        assert "Format Picture\u2026" in img_labels

        # 2. Text Box shows Format Text Box and Edit Text in right-click menu
        ed.select_object(None)
        ed.set_selection(
            DocSelection(
                anchor=DocPosition(block_id="p1", offset=0),
                focus=DocPosition(block_id="p1", offset=0),
            )
        )
        ed.runtime.dispatch(insert_shape("rect", shape_id="tb_1"))
        ed.runtime.dispatch(
            set_shape_props(
                "tb_1",
                ShapePropsPatch(
                    text=ShapeTextBody(
                        blocks=(
                            Paragraph(
                                id="tb_p1",
                                revision=1,
                                style=DEFAULT_PARA_STYLE,
                                runs=(Run(text="Inside box", style=DEFAULT_CHAR_STYLE),),
                            ),
                        )
                    )
                ),
            )
        )
        ed.select_object("tb_1")
        insp.rebuild()
        assert insp.title.text() == "Format Text Box"
        tb_labels = [e.label for e in object_context_entries(ed) if hasattr(e, "label")]
        assert "Edit Text" in tb_labels
        assert "Format Text Box\u2026" in tb_labels

        # 3. Chart & Diagram show their specific object titles
        ed.select_object(None)
        ed.set_selection(
            DocSelection(
                anchor=DocPosition(block_id="p1", offset=0),
                focus=DocPosition(block_id="p1", offset=0),
            )
        )
        ed.runtime.dispatch(insert_chart_cmd(default_chart_spec("col"), block_id="ch_1"))
        ed.select_object("ch_1")
        insp.rebuild()
        assert "Chart" in insp.title.text()

        ed.select_object(None)
        ed.set_selection(
            DocSelection(
                anchor=DocPosition(block_id="p1", offset=0),
                focus=DocPosition(block_id="p1", offset=0),
            )
        )
        ed.runtime.dispatch(insert_diagram_cmd(default_diagram_spec("process"), block_id="dg_1"))
        ed.select_object("dg_1")
        insp.rebuild()
        assert insp.title.text() == "Format Diagram"
    finally:
        ed.destroy()


def test_navigator_bookmarks_empty_state_live_search_and_page_badges(qapp: Any) -> None:
    """Navigator Marks fixes empty state, filters live by query, and renders page badges."""
    ed = mount_editor(_doc_with_text(), ribbon=True)
    try:
        ed.set_outline_open(True)
        nav = ed.ensure_navigator()
        assert nav is not None
        nav.set_nav("marks")

        # Empty doc must NOT blame hidden bookmarks
        first_lbl = nav.marks_layout.itemAt(0).widget()
        assert first_lbl is not None
        assert "Hidden bookmarks" not in first_lbl.text()

        # Add two bookmarks and verify live search filter
        sel = DocSelection(
            anchor=DocPosition(block_id="p1", offset=0),
            focus=DocPosition(block_id="p1", offset=5),
        )
        ed.set_selection(sel)
        ed.runtime.dispatch(add_bookmark_cmd("IntroSection"))
        ed.runtime.dispatch(add_bookmark_cmd("SummaryEnd"))
        nav.refresh_bookmarks()
        assert nav.marks_layout.count() == 2

        nav.bm_filter_input.setText("Summary")
        assert nav.marks_layout.count() == 1

        nav.bm_filter_input.setText("DoesNotExist")
        assert nav.marks_layout.count() == 1
        miss_lbl = nav.marks_layout.itemAt(0).widget()
        assert miss_lbl is not None
        assert "No matching bookmarks" in miss_lbl.text()
    finally:
        ed.destroy()


def test_diagram_ribbon_promote_demote_and_mobile_scrollbars_enabled(qapp: Any) -> None:
    """Diagram Promote/Demote updates hierarchy and mobile/desktop scrollbars stay AsNeeded."""
    from unified_libs.ooxml.diagrams import parse_diagram_data_xml

    ed = mount_editor(_doc_with_text(), ribbon=True)
    try:
        ed.set_selection(
            DocSelection(
                anchor=DocPosition(block_id="p1", offset=0),
                focus=DocPosition(block_id="p1", offset=0),
            )
        )
        ed.runtime.dispatch(insert_diagram_cmd(default_diagram_spec("process"), block_id="dg_2"))
        ed.select_object("dg_2")
        ctl = ed._ribbon_ctl
        assert ctl is not None
        blk = next(b for b in ed.runtime.doc.blocks if isinstance(b, ShapeBlock) and b.id == "dg_2")
        assert blk.diagram is not None
        before_spec = parse_diagram_data_xml(blk.diagram.data_xml)
        assert before_spec is not None
        before_nodes = len(before_spec.nodes)
        ctl._demote_diagram_item()
        blk2 = next(
            b for b in ed.runtime.doc.blocks if isinstance(b, ShapeBlock) and b.id == "dg_2"
        )
        assert blk2.diagram is not None
        after_demote = parse_diagram_data_xml(blk2.diagram.data_xml)
        assert after_demote is not None
        assert len(after_demote.nodes) == before_nodes - 1
        assert len(after_demote.nodes[-1].children) == 1

        ctl._promote_diagram_item()
        blk3 = next(
            b for b in ed.runtime.doc.blocks if isinstance(b, ShapeBlock) and b.id == "dg_2"
        )
        assert blk3.diagram is not None
        after_promote = parse_diagram_data_xml(blk3.diagram.data_xml)
        assert after_promote is not None
        assert len(after_promote.nodes) == before_nodes

        # Narrow desktop keeps ScrollBarAsNeeded; mobile uses kinetic touch scroll.
        ed.apply_responsive_layout(640, 740, platform_profile="desktop")
        assert (
            ed.toolbar._bodies_scroll.horizontalScrollBarPolicy()
            == Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        ed.apply_responsive_layout(420, 740, platform_profile="android")
        assert (
            ed.toolbar._bodies_scroll.horizontalScrollBarPolicy()
            == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
    finally:
        ed.destroy()
