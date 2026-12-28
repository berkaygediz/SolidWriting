# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for lossless Chart & Diagram round-trip, editing, and Meshranium v2."""

from __future__ import annotations

import base64
import zipfile
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from unified_libs.ooxml.chart_writer import (
    build_embedded_chart_xlsx,
    parse_embedded_chart_xlsx,
    update_chart_spec_from_xlsx,
)
from unified_libs.ooxml.charts import ChartSeries, ChartSpec, parse_chart_xml
from unified_libs.ooxml.diagrams import DiagramNode, parse_diagram_data_xml

from solidwriting.editor.commands import (
    default_chart_spec,
    default_diagram_spec,
    insert_chart_cmd,
    insert_diagram_cmd,
    update_chart_cmd,
    update_diagram_cmd,
)
from solidwriting.editor.runtime import EditorRuntime
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.integrations.meshranium.handlers import (
    CAPABILITIES,
    dispatch_envelope,
)
from solidwriting.integrations.meshranium.policy import MeshraniumPolicy
from solidwriting.integrations.meshranium.protocol import MeshraniumEnvelope
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    Document,
    PageMargins,
    Paragraph,
    Run,
    SectionProps,
    ShapeBlock,
)
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.chart_data_dialog import (
    CHART_KINDS,
    DIAGRAM_LAYOUTS,
    chart_spec_from_table_grid,
    diagram_spec_from_outline,
    outline_from_diagram_spec,
    table_grid_from_chart_spec,
)


def _blank_doc() -> Document:
    para = Paragraph(
        id="p0",
        revision=0,
        runs=(Run(text="Intro", style=DEFAULT_CHAR_STYLE),),
        style=DEFAULT_PARA_STYLE,
    )
    section = SectionProps(
        page_width_px=816.0,
        page_height_px=1056.0,
        margin_px=PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0),
    )
    return Document(blocks=(para,), section=section)


@pytest.mark.parametrize("kind", [k for k, _ in CHART_KINDS])
def test_live_chart_insert_edit_undo_and_docx_roundtrip(kind: Any) -> None:
    rt = EditorRuntime(_blank_doc())
    rt.selection = DocSelection(anchor=DocPosition("p0", 5), focus=DocPosition("p0", 5))
    spec = default_chart_spec(kind)
    rt.dispatch(insert_chart_cmd(spec, block_id="chart_blk"))

    shapes = [b for b in rt.doc.blocks if isinstance(b, ShapeBlock)]
    assert len(shapes) == 1
    blk = shapes[0]
    assert blk.id == "chart_blk"
    assert blk.chart is not None
    assert blk.chart.xlsx_bytes is not None
    assert blk.group is not None and len(blk.group.children) > 0

    # Export to DOCX and verify native chart + embedded workbook parts.
    exported = write_docx(rt.doc)
    with zipfile.ZipFile(BytesIO(exported.bytes)) as zf:
        names = set(zf.namelist())
        assert "word/charts/chart1.xml" in names
        assert "word/charts/_rels/chart1.xml.rels" in names
        assert "word/embeddings/chart1.xlsx" in names
        ct_xml = zf.read("[Content_Types].xml").decode("utf-8")
        assert 'Extension="xlsx"' in ct_xml

    # Re-import and verify lossless payload + workbook data survival.
    reimported = run_import(exported.bytes)
    rt_shapes = [b for b in reimported.doc.blocks if isinstance(b, ShapeBlock)]
    assert len(rt_shapes) == 1
    rt_blk = rt_shapes[0]
    assert rt_blk.chart is not None and rt_blk.chart.xlsx_bytes is not None
    parsed_spec = parse_chart_xml(rt_blk.chart.chart_xml)
    assert parsed_spec is not None
    assert parsed_spec.kind == kind
    parsed_wb = parse_embedded_chart_xlsx(rt_blk.chart.xlsx_bytes)
    assert parsed_wb is not None
    if kind == "scatter":
        assert parsed_wb[0] == ("1", "2", "3", "4")
    else:
        assert parsed_wb[0] == spec.categories

    # Live edit + undo restores original title.
    updated_spec = replace(spec, title="Updated Revenue")
    rt.dispatch(update_chart_cmd("chart_blk", updated_spec))
    edited_blk = next(b for b in rt.doc.blocks if isinstance(b, ShapeBlock))
    assert edited_blk.chart is not None
    edited_parsed = parse_chart_xml(edited_blk.chart.chart_xml)
    assert edited_parsed is not None and edited_parsed.title == "Updated Revenue"

    rt.undo()
    undone_blk = next(b for b in rt.doc.blocks if isinstance(b, ShapeBlock))
    assert undone_blk.chart is not None
    undone_parsed = parse_chart_xml(undone_blk.chart.chart_xml)
    assert undone_parsed is not None and undone_parsed.title == spec.title


@pytest.mark.parametrize("layout", [k for k, _ in DIAGRAM_LAYOUTS])
def test_live_diagram_insert_edit_undo_and_docx_roundtrip(layout: Any) -> None:
    rt = EditorRuntime(_blank_doc())
    rt.selection = DocSelection(anchor=DocPosition("p0", 5), focus=DocPosition("p0", 5))
    spec = default_diagram_spec(layout)
    rt.dispatch(insert_diagram_cmd(spec, block_id="sa_blk"))

    shapes = [b for b in rt.doc.blocks if isinstance(b, ShapeBlock)]
    assert len(shapes) == 1
    blk = shapes[0]
    assert blk.id == "sa_blk"
    assert blk.diagram is not None
    assert blk.diagram.data_xml and blk.diagram.drawing_xml
    assert blk.group is not None and len(blk.group.children) > 0

    exported = write_docx(rt.doc)
    with zipfile.ZipFile(BytesIO(exported.bytes)) as zf:
        names = set(zf.namelist())
        assert "word/diagrams/data1.xml" in names
        assert "word/diagrams/layout1.xml" in names
        assert "word/diagrams/quickStyle1.xml" in names
        assert "word/diagrams/colors1.xml" in names
        assert "word/diagrams/drawing1.xml" in names
        doc_rels = zf.read("word/_rels/document.xml.rels").decode("utf-8")
        assert "diagrams/drawing1.xml" in doc_rels

    reimported = run_import(exported.bytes)
    rt_shapes = [b for b in reimported.doc.blocks if isinstance(b, ShapeBlock)]
    assert len(rt_shapes) == 1
    rt_blk = rt_shapes[0]
    assert rt_blk.diagram is not None
    parsed_sa = parse_diagram_data_xml(rt_blk.diagram.data_xml)
    assert parsed_sa is not None
    assert [n.text for n in parsed_sa.nodes] == [n.text for n in spec.nodes]

    # Edit nodes + undo restores original count.
    new_spec = replace(
        spec,
        nodes=(*spec.nodes, DiagramNode(id="n99", text="Final Milestone")),
    )
    rt.dispatch(update_diagram_cmd("sa_blk", new_spec))
    edited = next(b for b in rt.doc.blocks if isinstance(b, ShapeBlock))
    assert edited.diagram is not None
    edited_sa = parse_diagram_data_xml(edited.diagram.data_xml)
    assert edited_sa is not None and len(edited_sa.nodes) == len(spec.nodes) + 1

    rt.undo()
    undone = next(b for b in rt.doc.blocks if isinstance(b, ShapeBlock))
    assert undone.diagram is not None
    undone_sa = parse_diagram_data_xml(undone.diagram.data_xml)
    assert undone_sa is not None and len(undone_sa.nodes) == len(spec.nodes)


def test_chart_data_grid_and_diagram_outline_helpers() -> None:
    base = default_chart_spec("col")
    headers, rows = table_grid_from_chart_spec(base)
    assert headers[0] == "Category"
    assert len(rows) == 4
    rows[0][0] = "Alpha"
    rows[0][1] = "9.5"
    updated = chart_spec_from_table_grid(
        base,
        title="Sales Summary",
        kind="line",
        legend_pos="r",
        show_data_labels=True,
        show_gridlines=False,
        headers=headers,
        rows=rows,
    )
    assert updated.kind == "line"
    assert updated.title == "Sales Summary"
    assert updated.legend_pos == "r"
    assert updated.categories[0] == "Alpha"
    assert updated.series[0].values[0] == pytest.approx(9.5)
    assert updated.show_data_labels is True
    assert updated.val_axis is not None and updated.val_axis.show_gridlines is False

    sa_base = default_diagram_spec("hierarchy")
    outline = outline_from_diagram_spec(sa_base)
    assert outline[0] == (0, "Lead")
    assert outline[1][0] == 1
    rebuilt = diagram_spec_from_outline("cycle", [(0, "Plan"), (0, "Build"), (0, "Measure")])
    assert rebuilt.layout == "cycle"
    assert [n.text for n in rebuilt.nodes] == ["Plan", "Build", "Measure"]


def test_meshranium_v2_apply_embedded_chart_update_roundtrip() -> None:
    assert "apply_embedded_chart_update" in CAPABILITIES
    assert "close_embedded_chart" in CAPABILITIES

    rt = EditorRuntime(_blank_doc())
    rt.selection = DocSelection(anchor=DocPosition("p0", 5), focus=DocPosition("p0", 5))
    base_spec = default_chart_spec("col")
    rt.dispatch(insert_chart_cmd(base_spec, block_id="live_c1"))

    edited_spec = ChartSpec(
        kind="col",
        title="Chart Title",
        categories=("Jan", "Feb", "Mar"),
        series=(ChartSeries(name="Units", values=(10.0, 25.0, 40.0)),),
    )
    new_xlsx = build_embedded_chart_xlsx(edited_spec)

    class _StubBridge:
        def open_document_from_meshranium(self, doc: Document, title: str) -> None:
            del doc, title

        def open_file_from_meshranium(self, path: Path) -> None:
            del path

        def current_plain_text(self) -> str:
            return ""

        def apply_embedded_chart_update(self, block_id: str, xlsx_bytes: bytes) -> bool:
            blk = next(
                (b for b in rt.doc.blocks if isinstance(b, ShapeBlock) and b.id == block_id),
                None,
            )
            if blk is None or blk.chart is None:
                return False
            cur = parse_chart_xml(blk.chart.chart_xml)
            if cur is None:
                return False
            nxt = update_chart_spec_from_xlsx(cur, xlsx_bytes)
            if nxt is None:
                return False
            rt.dispatch(update_chart_cmd(block_id, nxt, xlsx_bytes=xlsx_bytes))
            return True

        def close_embedded_chart(self, block_id: str) -> None:
            del block_id

    env = MeshraniumEnvelope(
        v=2,
        id="req-chart-1",
        origin="desktop",
        app="solidwriting",
        action="apply_embedded_chart_update",
        payload={
            "block_id": "live_c1",
            "xlsx_base64": base64.b64encode(new_xlsx).decode("ascii"),
        },
        source={"type": "desktop", "app": "solidsheets", "name": "SolidSheets"},
    )
    denied = dispatch_envelope(
        env, _StubBridge(), policy=MeshraniumPolicy(), source_app="solidsheets"
    )
    assert denied.status == "error" and denied.code == "permission_denied"

    policy = MeshraniumPolicy(allowed_apps={"solidsheets": True})
    resp = dispatch_envelope(
        env, _StubBridge(), policy=policy, source_app="solidsheets"
    )
    assert resp.status == "ok", f"{resp.code}: {resp.message}"
    assert resp.data["updated"] is True

    updated_blk = next(b for b in rt.doc.blocks if isinstance(b, ShapeBlock))
    assert updated_blk.chart is not None
    parsed = parse_chart_xml(updated_blk.chart.chart_xml)
    assert parsed is not None
    assert parsed.categories == ("Jan", "Feb", "Mar")
    assert parsed.series[0].values == (10.0, 25.0, 40.0)


def test_chart_and_diagram_only_doc_allows_caret_placement_and_typing(qapp: Any) -> None:
    """Clicking or pressing Enter/Escape with a chart or diagram yields a live typing caret."""
    from e2e_helpers import mount_editor
    from PySide6.QtCore import QCoreApplication

    from solidwriting.editor.commands import insert_text
    from solidwriting.formats.docx._parser.charts import build_live_chart_shape_block
    from solidwriting.model.text import text_of_runs

    del qapp
    chart_only_doc = Document(
        blocks=(build_live_chart_shape_block(default_chart_spec("col"), 480.0, 288.0, "c_only"),),
        section=SectionProps(
            page_width_px=816.0,
            page_height_px=1056.0,
            margin_px=PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0),
        ),
    )
    editor = mount_editor(chart_only_doc, ribbon=True)
    try:
        # 1. Chart-only document: ensuring a caret paragraph seeds one so typing works.
        seeded = editor._ensure_caret_paragraph()
        assert seeded is not None
        editor.set_selection(DocSelection(anchor=seeded, focus=seeded))
        editor.runtime.dispatch(insert_text("Typed after chart"))
        paras = [b for b in editor.runtime.doc.blocks if isinstance(b, Paragraph)]
        assert len(paras) == 1
        assert text_of_runs(paras[0].runs) == "Typed after chart"

        # 2. Selecting the chart and pressing Enter/Escape drops a typing caret cleanly.
        editor.select_object("c_only")
        QCoreApplication.processEvents()
        assert editor.selected_object_id() == "c_only"
        assert editor._exit_object_to_caret(True) is True
        assert editor.selected_object_id() is None
        assert editor.runtime.selection is not None
        editor.runtime.dispatch(insert_text("Prefix "))
        paras2 = [b for b in editor.runtime.doc.blocks if isinstance(b, Paragraph)]
        assert any("Prefix " in text_of_runs(p.runs) for p in paras2)

        # 3. Escape on a selected object also restores a valid typing caret.
        editor.select_object("c_only")
        assert editor._exit_object_to_caret(False) is True
        assert editor.selected_object_id() is None
        assert editor.runtime.selection is not None
    finally:
        editor.destroy()
        editor.window.hide()


def test_chart_and_diagram_edits_preserve_theme_colors_and_style() -> None:
    """Data/label edits on themed charts and diagrams never reset their palette."""
    from unified_libs.ooxml.chart_writer import ChartPayload
    from unified_libs.ooxml.diagrams import DiagramSpec

    from solidwriting.formats.docx._parser.charts import (
        build_live_chart_shape_block,
        build_live_diagram_shape_block,
        chart_spec_for_payload,
        diagram_spec_for_block,
    )
    from solidwriting.model.document import ShapeFillSolid

    themed_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"'
        ' xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
        ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<c:style val="102"/><c:chart><c:plotArea><c:barChart>'
        '<c:barDir val="col"/><c:grouping val="clustered"/><c:varyColors val="0"/>'
        '<c:ser><c:idx val="0"/><c:order val="0"/>'
        '<c:tx><c:strRef><c:f>Sheet1!$B$1</c:f>'
        '<c:strCache><c:ptCount val="1"/><c:pt idx="0"><c:v>Seri 1</c:v></c:pt></c:strCache>'
        "</c:strRef></c:tx>"
        '<c:spPr><a:solidFill><a:schemeClr val="accent1"/></a:solidFill></c:spPr>'
        '<c:cat><c:strRef><c:f>Sheet1!$A$2:$A$3</c:f>'
        '<c:strCache><c:ptCount val="2"/><c:pt idx="0"><c:v>A</c:v></c:pt>'
        '<c:pt idx="1"><c:v>B</c:v></c:pt></c:strCache></c:strRef></c:cat>'
        '<c:val><c:numRef><c:f>Sheet1!$B$2:$B$3</c:f>'
        '<c:numCache><c:formatCode>General</c:formatCode><c:ptCount val="2"/>'
        '<c:pt idx="0"><c:v>4.3</c:v></c:pt><c:pt idx="1"><c:v>2.5</c:v></c:pt>'
        "</c:numCache></c:numRef></c:val></c:ser>"
        '<c:gapWidth val="219"/><c:overlap val="-27"/>'
        '<c:axId val="1001"/><c:axId val="1002"/></c:barChart>'
        '<c:catAx><c:axId val="1001"/><c:scaling><c:orientation val="minMax"/></c:scaling>'
        '<c:delete val="0"/><c:axPos val="b"/><c:crossAx val="1002"/></c:catAx>'
        '<c:valAx><c:axId val="1002"/><c:scaling><c:orientation val="minMax"/></c:scaling>'
        '<c:delete val="0"/><c:axPos val="l"/><c:majorGridlines/>'
        '<c:crossAx val="1001"/></c:valAx>'
        '</c:plotArea><c:legend><c:legendPos val="b"/></c:legend></c:chart></c:chartSpace>'
    )
    payload = ChartPayload(
        chart_xml=themed_xml,
        theme_colors=(("accent1", "156082"), ("accent2", "E97132"), ("accent3", "196B24")),
    )
    spec = chart_spec_for_payload(payload)
    assert spec is not None
    assert spec.series[0].fill_color == "#156082"

    initial = replace(
        build_live_chart_shape_block(spec, 480.0, 288.0, "c_themed"),
        chart=payload,
    )
    edited_spec = replace(spec, show_data_labels=True, legend_pos="r")
    updated = build_live_chart_shape_block(
        edited_spec, 480.0, 288.0, "c_themed", existing=initial
    )
    assert updated.chart is not None
    assert updated.chart.theme_colors == payload.theme_colors
    assert 'schemeClr val="accent1"' in updated.chart.chart_xml
    assert 'gapWidth val="219"' in updated.chart.chart_xml
    reparsed = chart_spec_for_payload(updated.chart)
    assert reparsed is not None
    assert reparsed.series[0].fill_color == "#156082"
    assert reparsed.show_data_labels is True
    assert reparsed.legend_pos == "r"

    # Diagram: editing node text keeps imported petrol-blue palette (#156082).
    sa_spec = DiagramSpec(
        layout="list",
        nodes=(DiagramNode(id="n1", text="One"), DiagramNode(id="n2", text="Two")),
        palette=("#156082",),
    )
    sa_blk = build_live_diagram_shape_block(sa_spec, 480.0, 260.0, "sa_themed")
    loaded_sa = diagram_spec_for_block(sa_blk)
    assert loaded_sa is not None
    assert loaded_sa.palette == ("#156082",)
    sa_edited = build_live_diagram_shape_block(
        replace(loaded_sa, nodes=(*loaded_sa.nodes, DiagramNode(id="n3", text="Three"))),
        480.0,
        260.0,
        "sa_themed",
        existing=sa_blk,
    )
    assert sa_edited.group is not None
    fills = {
        ch.shape.fill.color.lower()
        for ch in sa_edited.group.children
        if isinstance(ch.shape.fill, ShapeFillSolid) and ch.shape.fill.color
    }
    assert "#156082" in fills
    assert "#4472c4" not in fills


def test_first_run_defaults_use_os_author_and_system_theme(monkeypatch: Any) -> None:
    """Fresh profiles never hardcode a developer name and default to OS system theme."""
    import getpass

    from solidwriting.__main__ import _preferred_theme_name
    from solidwriting.ui.settings_support import (
        DEFAULT_AUTHOR_FALLBACK,
        DEFAULT_AUTHOR_NAME,
        detect_default_author_name,
        resolve_author_name,
    )

    assert "Berkay Gediz" not in DEFAULT_AUTHOR_NAME
    monkeypatch.setattr(getpass, "getuser", lambda: "alice")
    assert detect_default_author_name() == "alice"
    assert resolve_author_name(None) == "alice"

    def _boom() -> str:
        raise OSError("unavailable")

    monkeypatch.setattr(getpass, "getuser", _boom)
    assert detect_default_author_name() == ""
    assert resolve_author_name(None) == DEFAULT_AUTHOR_FALLBACK
    assert resolve_author_name("Custom Author") == "Custom Author"
    assert _preferred_theme_name(None, None) in ("light", "dark")
