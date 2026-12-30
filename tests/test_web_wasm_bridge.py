# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Stage 10 solidwriting-web wheel, bridge, renderer and self-host staging tests."""

from __future__ import annotations

import ast
import base64
import hashlib
import importlib.util
import io
import json
import shutil
import subprocess
import sys
import tarfile
import zipfile
from dataclasses import replace
from pathlib import Path
from types import ModuleType

import pytest

from solidwriting.editor.runtime import EditorRuntime
from solidwriting.formats.builder import DocumentBuilder
from solidwriting.formats.builder.story_builder import (
    EquationOptions,
    ImageData,
    ImageOptions,
    ShapeOptions,
)
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import (
    InlineImage,
    Run,
    ShapeFillSolid,
    ShapeStrokeSolid,
)
from tools.check_version import _has_forbidden_cdn_url

REPO_ROOT = Path(__file__).resolve().parents[1]
WEB_ROOT = REPO_ROOT / "solidwriting-web"
PACKAGING_WEB = REPO_ROOT / "packaging" / "web"
PNG_1X1 = (REPO_ROOT / "solidwriting" / "assets" / "icon.png").read_bytes()
LONG_TEXT = "wrapword paragraph content " * 16


def _load_module(name: str, file_path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, file_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_bridge() -> ModuleType:
    return _load_module("solidwriting_web_bridge_test_target", WEB_ROOT / "bridge.py")


def _load_stage() -> ModuleType:
    return _load_module("solidwriting_web_stage_test_target", PACKAGING_WEB / "stage_pyodide.py")


def _zip_bytes(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(entries):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, entries[name])
    return buffer.getvalue()


def _complex_docx_bytes() -> bytes:
    builder = DocumentBuilder.create()
    builder.paragraph(LONG_TEXT).align("center").font_size(16.0).end()
    image_src_builder = builder.image(
        ImageData(data=PNG_1X1, mime="image/png"),
        ImageOptions(width_px=120, height_px=80, align="center"),
    )
    builder.shape(
        "rect",
        ShapeOptions(
            width_px=140,
            height_px=60,
            fill=ShapeFillSolid("#ff0000"),
            stroke=ShapeStrokeSolid("#000000", 1.0),
            text=["Labeled shape"],
        ),
    )
    builder.equation(r"x^2 + \frac{a}{b}", EquationOptions(align="center"))
    builder.table([["Alpha cell", "Beta cell"], ["Gamma cell", "Delta cell"]])
    doc = builder.build()
    assert image_src_builder is builder
    image_srcs = [block.src for block in doc.blocks if getattr(block, "kind", "") == "image"]
    assert len(image_srcs) == 1
    images = {image_srcs[0]: PNG_1X1}
    result = write_docx(doc, images=images)
    return result.bytes if hasattr(result, "bytes") else bytes(result)


def _many_lines_docx_bytes() -> bytes:
    builder = DocumentBuilder.create()
    for line in range(70):
        builder.paragraph(f"Line {line:02d} unique footer marker {line:02d}.")
    result = write_docx(builder.build())
    return result.bytes if hasattr(result, "bytes") else bytes(result)


@pytest.fixture(scope="module")
def built_web_wheel(tmp_path_factory: pytest.TempPathFactory) -> tuple[ModuleType, Path]:
    build_wheel = _load_module("solidwriting_web_build_wheel_fixture", WEB_ROOT / "build_wheel.py")
    out_dir = tmp_path_factory.mktemp("web-wheel-fixture")
    return build_wheel, build_wheel.build_core_wheel(REPO_ROOT, out_dir)


def test_web_wheel_metadata_python312_exception_and_contents(
    built_web_wheel: tuple[ModuleType, Path],
) -> None:
    build_wheel, whl = built_web_wheel
    assert whl.is_file()
    assert whl.name == "solidwriting_web-2.5.0-py3-none-any.whl"
    assert build_wheel.PYODIDE_VERSION == "314.0.8"
    assert build_wheel.PYODIDE_PYTHON_VERSION == "3.14.2"
    assert build_wheel.MIN_PYTHON_VERSION == "3.14"

    with zipfile.ZipFile(whl, "r") as zf:
        names = set(zf.namelist())
        metadata = zf.read("solidwriting_web-2.5.0.dist-info/METADATA").decode("utf-8")
        assert "Name: solidwriting-web" in metadata
        assert "Version: 2.5.0" in metadata
        assert "Requires-Python: >=3.14" in metadata
        assert "Requires-Python: >=3.12" not in metadata
        assert "Provides-Extra: pdf" in metadata
        assert 'Requires-Dist: reportlab>=5.1.3; extra == "pdf"' in metadata
        assert 'Requires-Dist: fonttools>=4.69.1; extra == "pdf"' in metadata
        assert 'Requires-Dist: pillow>=13.0.0; extra == "pdf"' in metadata
        assert 'Requires-Dist: charset-normalizer>=3.5.3; extra == "pdf"' in metadata
        assert 'Requires-Dist: uharfbuzz>=0.57.0; extra == "pdf"' in metadata
        assert "License-Expression: Apache-2.0" in metadata
        for legal in (
            "LICENSE",
            "NOTICE",
            "THIRD_PARTY_NOTICES.md",
            "COPYING",
            "COPYING.LESSER",
            "LICENSE.PYTHON",
        ):
            assert f"License-File: solidwriting_web-2.5.0.dist-info/licenses/{legal}" in metadata
            assert f"solidwriting_web-2.5.0.dist-info/licenses/{legal}" in names
        assert "solidwriting/__init__.py" in names
        assert "solidwriting/resources.py" in names
        assert "solidwriting/diagnostics.py" in names
        assert any(n.startswith("solidwriting/model/") for n in names)
        assert any(n.startswith("solidwriting/layout/") for n in names)
        assert any(n.startswith("solidwriting/editor/") for n in names)
        assert any(n.startswith("solidwriting/formats/") for n in names)
        assert build_wheel.UNIFIED_LIBS_ROOT_PACKAGES == (
            "unicode_text",
            "xml",
            "cfb",
            "odttf",
            "ooxml_crypto",
            "table_formula",
            "hyphenation",
            "textprep",
            "math",
            "msdoc",
            "ooxml",
            "opc",
            "metafile",
            "svg",
        )
        for rel in build_wheel.REQUIRED_UNIFIED_LIBS_FILES:
            assert f"unified_libs/{rel}" in names
        assert "unified_libs/xml/nodes.py" in names
        assert "unified_libs/ooxml/wml/__init__.py" in names
        assert not any(n.startswith("solidwriting/libs/") for n in names)
        assert "solidwriting/assets/fonts/Arimo-Regular.ttf" in names
        assert "solidwriting/assets/fonts/Arimo-LICENSE.txt" in names
        assert not any(n.startswith("solidwriting/ui/") for n in names)
        assert not any(
            part in name.split("/") for name in names for part in ("tests", "benchmarks", "tools")
        )
        assert not any(
            name.endswith((".c", ".h", ".pyd", ".so", ".dll", ".dylib", ".o", ".a"))
            for name in names
        )
        # Every packaged Python module must parse as Python 3.14 (Pyodide runtime).
        for name in sorted(names):
            if name.endswith(".py"):
                ast.parse(zf.read(name).decode("utf-8"), filename=name, feature_version=(3, 14))


def test_web_wheel_builder_rejects_python314_incompatible_syntax_and_missing_imports(
    tmp_path: Path,
) -> None:
    build_wheel = _load_module(
        "solidwriting_web_build_wheel_validation", WEB_ROOT / "build_wheel.py"
    )
    bad_syntax = tmp_path / "broken.py"
    bad_syntax.write_text("def broken(:\n    pass\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="not valid Python 3.14 syntax"):
        build_wheel._check_python_compatibility_syntax(  # type: ignore[attr-defined]
            bad_syntax, "broken.py"
        )

    bad_import = tmp_path / "imports_missing.py"
    bad_import.write_text("from solidwriting.missing_module import value\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="missing imported solidwriting modules"):
        build_wheel._validate_solidwriting_imports(  # type: ignore[attr-defined]
            [(bad_import, "solidwriting/formats/imports_missing.py")]
        )

    good_bridge = WEB_ROOT / "bridge.py"
    build_wheel._check_python_compatibility_syntax(  # type: ignore[attr-defined]
        good_bridge, "solidwriting-web/bridge.py"
    )


def test_web_wheel_builder_rejects_incomplete_unified_libs(tmp_path: Path) -> None:
    build_wheel = _load_module(
        "solidwriting_web_build_wheel_unified_libs", WEB_ROOT / "build_wheel.py"
    )
    fake_repo = tmp_path / "repo"
    package_root = tmp_path / "unified-libs" / "src" / "unified_libs"
    package_root.mkdir(parents=True)
    (package_root / "__init__.py").write_text("", encoding="utf-8")
    with pytest.raises(RuntimeError, match="missing required files"):
        build_wheel.collect_unified_libs_files(fake_repo)


def test_web_wheel_builds_are_byte_deterministic(tmp_path: Path) -> None:
    build_wheel = _load_module(
        "solidwriting_web_build_wheel_determinism", WEB_ROOT / "build_wheel.py"
    )
    first = build_wheel.build_core_wheel(REPO_ROOT, tmp_path / "a")
    second = build_wheel.build_core_wheel(REPO_ROOT, tmp_path / "b")
    assert first.read_bytes() == second.read_bytes()


def test_web_bridge_open_edit_find_layout_and_rich_blocks() -> None:
    bridge = _load_bridge()
    init_layout = json.loads(bridge.get_layout_json())
    assert len(init_layout["pages"]) >= 1
    assert init_layout["stats"]["words"] > 0

    bridge.new_document("blank")
    edited = json.loads(bridge.apply_edit("insert_text", "Hello WebAssembly"))
    assert edited["pages"][0]["blocks"][0]["text"] == "Hello WebAssembly"
    found = json.loads(bridge.apply_edit("find", "WebAssembly"))
    assert found["find"]["matches"] == 1
    undone = json.loads(bridge.apply_edit("undo"))
    assert undone["pages"][0]["blocks"][0]["text"] == ""
    redone = json.loads(bridge.apply_edit("redo"))
    assert redone["pages"][0]["blocks"][0]["text"] == "Hello WebAssembly"
    aligned = json.loads(bridge.apply_edit("set_align", "center"))
    assert aligned["pages"][0]["blocks"][0]["align"] == "center"

    reopened = json.loads(bridge.open_bytes("complex.docx", _complex_docx_bytes()))
    assert reopened["stats"]["words"] > 10
    assert reopened["images"]
    all_blocks: list[dict[str, object]] = []

    def walk(blocks: list[dict[str, object]]) -> None:
        for block in blocks:
            all_blocks.append(block)
            if block.get("kind") == "table":
                for row in block.get("rows", []):
                    for cell in row.get("cells", []):
                        walk(cell.get("blocks", []))
            if block.get("kind") == "shape" and block.get("text"):
                walk(block["text"].get("blocks", []))

    for page in reopened["pages"]:
        walk(page["blocks"])
    kinds = {block["kind"] for block in all_blocks}
    assert {"paragraph", "image", "shape", "equation", "table"} <= kinds

    paragraph = next(
        block
        for block in all_blocks
        if block["kind"] == "paragraph" and "wrapword" in str(block.get("text", ""))
    )
    assert paragraph["align"] == "center"
    lines = paragraph["lines"]
    assert len(lines) > 1
    assert [line["y"] for line in lines] == sorted(line["y"] for line in lines)
    assert len({round(frag["x"], 2) for line in lines for frag in line["fragments"]}) > 1
    assert any(frag["width"] > 0 for line in lines for frag in line["fragments"])
    assert all("style" in frag for line in lines for frag in line["fragments"])

    image = next(block for block in all_blocks if block["kind"] == "image")
    assert isinstance(image["data_url"], str)
    assert image["data_url"].startswith("data:image/png;base64,")
    assert any(
        isinstance(url, str) and url.startswith("data:image/png;base64,")
        for url in reopened["images"].values()
    )

    shape = next(block for block in all_blocks if block["kind"] == "shape")
    assert shape["preset"] == "rect"
    assert shape["fill"] == "#ff0000"
    assert shape["stroke"]["color"] == "#000000"
    assert shape["text"]["blocks"]
    assert shape["width"] == 140 and shape["height"] == 60

    equation = next(block for block in all_blocks if block["kind"] == "equation")
    assert equation["box"]["glyphs"]
    assert equation["box"]["rules"]
    assert equation["box"]["glyphs"][0]["text"]

    table = next(block for block in all_blocks if block["kind"] == "table")
    assert table["rows"]
    flat_cells = [cell for row in table["rows"] for cell in row["cells"]]
    assert any("Alpha" in str(cell["text"]) for cell in flat_cells)
    assert all(cell["blocks"] for cell in flat_cells)
    assert all("borders" in cell and "content_clip" in cell for cell in flat_cells)

    # Inline images inside paragraph runs resolve to data URLs and enter the image map.
    base_doc = DocumentBuilder.create().paragraph("placeholder").build()
    paragraph_model = base_doc.blocks[0]
    assert hasattr(paragraph_model, "runs")
    inline_src = "data:image/png;base64," + base64.b64encode(PNG_1X1).decode("ascii")
    inline_style = replace(
        paragraph_model.runs[0].style,
        inline_image=InlineImage(src=inline_src, width_px=24.0, height_px=24.0),
    )
    inline_paragraph = replace(
        paragraph_model,
        runs=(Run(text="A\ufffcB", style=inline_style),),
    )
    inline_doc = replace(base_doc, blocks=(inline_paragraph,))
    bridge._RUNTIME = EditorRuntime(inline_doc)
    inline_layout = json.loads(bridge.get_layout_json())
    inline_fragments = [
        frag
        for line in inline_layout["pages"][0]["blocks"][0]["lines"]
        for frag in line["fragments"]
        if frag.get("inline_image")
    ]
    assert inline_fragments
    assert inline_fragments[0]["inline_image"]["data_url"] == inline_src
    assert inline_layout["images"][inline_src] == inline_src


def test_web_bridge_exports_preserve_images_and_real_pdf(tmp_path: Path) -> None:
    fitz = pytest.importorskip("fitz")
    bridge = _load_bridge()
    bridge.open_bytes("complex.docx", _complex_docx_bytes())

    docx_out = bridge.export_bytes("docx")
    with zipfile.ZipFile(io.BytesIO(docx_out)) as zf:
        assert any(name.startswith("word/media/") for name in zf.namelist())

    odt_out = bridge.export_bytes("odt")
    with zipfile.ZipFile(io.BytesIO(odt_out)) as zf:
        assert any("Pictures/" in name for name in zf.namelist())

    rtf_out = bridge.export_bytes("rtf")
    assert b"\\pict" in rtf_out
    markdown_out = bridge.export_bytes("md")
    assert b"data:image/png;base64," in markdown_out
    html_out = bridge.export_bytes("html")
    assert b"data:image/png;base64," in html_out

    pdf_out = bridge.export_bytes("pdf")
    assert pdf_out.startswith(b"%PDF-")
    pdf = fitz.open(stream=pdf_out, filetype="pdf")
    try:
        text = "".join(page.get_text() for page in pdf)
        assert "Alpha cell" in text
        assert "Gamma cell" in text
        assert "Labeled" in text or "shape" in text
        assert any(page.get_images() for page in pdf)
    finally:
        pdf.close()

    bridge.open_bytes("many.docx", _many_lines_docx_bytes())
    many_pdf = bridge.export_bytes("pdf")
    assert many_pdf.startswith(b"%PDF-")
    assert len(many_pdf) > 1000
    doc = fitz.open(stream=many_pdf, filetype="pdf")
    try:
        assert len(doc) >= 2
        all_text = "".join(page.get_text() for page in doc)
        assert "Line 00" in all_text
        assert "Line 45" in all_text
        assert "Line 69" in all_text
    finally:
        doc.close()


def test_web_bridge_pdf_missing_runtime_fails_honestly_without_truncated_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bridge = _load_bridge()
    assert not hasattr(bridge, "_minimal_pdf_bytes")
    assert hasattr(bridge, "PDFUnavailableError")
    assert hasattr(bridge, "WebExportError")

    monkeypatch.setattr(bridge, "_missing_pdf_modules", lambda: ["reportlab"])
    support = json.loads(bridge.pdf_support())
    assert support["available"] is False
    assert "reportlab" in support["reason"]
    with pytest.raises(bridge.PDFUnavailableError, match="unavailable"):
        bridge.export_bytes("pdf")

    monkeypatch.setattr(bridge, "_missing_pdf_modules", lambda: [])
    monkeypatch.setattr(bridge, "_fonts_available", lambda: True)

    def explode(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("simulated PDF engine failure")

    import solidwriting.formats.pdf as pdf_module

    monkeypatch.setattr(pdf_module, "run_pdf_export", explode)
    with pytest.raises(bridge.WebExportError, match="PDF export failed"):
        bridge.export_bytes("pdf")
    with pytest.raises(bridge.WebExportError, match="Unsupported web export format"):
        bridge.export_bytes("bogus")


def test_web_renderer_draws_wrapped_images_shapes_equations_tables_with_node(
    tmp_path: Path,
) -> None:
    node = shutil.which("node")
    assert node is not None, "Node.js is required for the real JS renderer regression test"
    bridge = _load_bridge()
    bridge.open_bytes("complex.docx", _complex_docx_bytes())
    layout = json.loads(bridge.apply_edit("find", "wrapword"))
    assert layout["find"]["query"] == "wrapword"
    assert layout["find"]["matches"] >= 1
    layout_path = tmp_path / "layout.json"
    layout_path.write_text(json.dumps(layout), encoding="utf-8")

    script_path = tmp_path / "renderer_probe.js"
    renderer_path = WEB_ROOT / "src" / "renderer.js"
    script = f"""
const fs = require("fs");
const renderer = require({json.dumps(str(renderer_path))});
const layout = JSON.parse(fs.readFileSync({json.dumps(str(layout_path))}, "utf8"));
function makeCtx(ops) {{
  const ctx = {{
    fillStyle: "", strokeStyle: "", lineWidth: 1, font: "", textBaseline: "alphabetic",
    textAlign: "left", direction: "ltr",
    setTransform() {{}},
    save() {{}}, restore() {{}}, translate() {{}}, rotate() {{}}, scale() {{}},
    beginPath() {{}}, closePath() {{}}, moveTo() {{}}, lineTo() {{}}, rect() {{}}, clip() {{}},
    ellipse() {{}}, bezierCurveTo() {{}}, roundRect() {{}},
    setLineDash() {{}},
    measureText(t) {{ return {{ width: String(t).length * 7 }}; }},
    fillRect(...a) {{ ops.push({{ op: "fillRect", a, style: this.fillStyle }}); }},
    strokeRect(...a) {{ ops.push({{ op: "strokeRect", a, style: this.strokeStyle }}); }},
    fillText(t, x, y, m) {{
      ops.push({{
        op: "fillText", text: String(t), x, y,
        font: this.font, style: this.fillStyle, max: m,
      }});
    }},
    drawImage(...a) {{ ops.push({{ op: "drawImage", argc: a.length }}); }},
    fill() {{ ops.push({{ op: "fill", style: this.fillStyle }}); }},
    stroke() {{ ops.push({{ op: "stroke", style: this.strokeStyle }}); }},
  }};
  return ctx;
}}
(async () => {{
  const contexts = [];
  const canvases = [];
  const documentStub = {{
    createElement(tag) {{
      const ops = [];
      const ctx = makeCtx(ops);
      const canvas = {{
        tagName: tag.toUpperCase(), style: {{}}, width: 0, height: 0, className: "",
        getContext() {{ return ctx; }},
      }};
      canvases.push(canvas);
      contexts.push({{ ops, canvas }});
      return canvas;
    }},
  }};
  const container = {{
    innerHTML: "", ownerDocument: documentStub, children: [],
    appendChild(c) {{ this.children.push(c); }},
  }};
  const result = await renderer.renderLayoutToContainer(container, layout, {{
    zoom: 1, dpr: 1, document: documentStub, window: {{ devicePixelRatio: 1 }},
    imageLoader: async (src, url) => ({{
      naturalWidth: 10, naturalHeight: 10, width: 10, height: 10, src, url,
    }}),
  }});
  const allOps = contexts.flatMap((c) => c.ops);
  const textOps = allOps.filter((o) => o.op === "fillText");
  const wrapWords = textOps.filter((o) => o.text.includes("wrapword"));
  const wrapY = [...new Set(wrapWords.map((o) => Math.round(o.y)))];
  const missingLayout = {{
    pages: [{{ number: 1, width: 612, height: 792, blocks: [
      {{
        kind: "image", block_id: "im", x: 10, y: 10, width: 80, height: 40,
        src: "sw-media:missing", data_url: null,
      }},
    ] }}],
    images: {{}},
    find: {{ query: "", matches: 0 }},
  }};
  const placeholderCtxs = [];
  const placeholderDoc = {{ createElement() {{
    const ops = [];
    const ctx = makeCtx(ops);
    return {{ style: {{}}, width: 0, height: 0, getContext() {{ return ctx; }}, ops }};
  }} }};
  const placeholderContainer = {{
    innerHTML: "", ownerDocument: placeholderDoc, children: [],
    appendChild(c) {{ this.children.push(c); }},
  }};
  const placeholderOptions = {{
    zoom: 1, dpr: 1, document: placeholderDoc,
    window: {{ devicePixelRatio: 1 }}, imageLoader: async () => null,
  }};
  await renderer.renderLayoutToContainer(placeholderContainer, missingLayout, placeholderOptions);
  placeholderCtxs.push(placeholderContainer.children[0].ops);
  const isShapeFill = (o) =>
    o.op === "fill" && String(o.style).toLowerCase() === "#ff0000";
  const isPlaceholder = (o) =>
    o.op === "fillRect" && String(o.style).toLowerCase() === "#eef2f7";
  console.log(JSON.stringify({{
    pages: result.pages,
    canvasCount: canvases.length,
    canvasSizes: canvases.map((c) => [c.width, c.height]),
    wrapY,
    textCount: textOps.length,
    hasImageDraw: allOps.some((o) => o.op === "drawImage"),
    hasShapeFill: allOps.some(isShapeFill),
    hasShapeText: textOps.some((o) => o.text.includes("Labeled")),
    hasMathFont: textOps.some((o) => o.font.includes("STIX Two Math")),
    hasTableCell: textOps.some((o) => o.text.includes("Alpha")),
    hasSearchHighlight: allOps.some((o) => String(o.style).includes("250, 204, 21")),
    hasPlaceholder: placeholderCtxs.flat().some(isPlaceholder),
  }}));
}})().catch((err) => {{ console.error(err); process.exit(1); }});
"""
    script_path.write_text(script, encoding="utf-8")
    completed = subprocess.run(
        [node, str(script_path)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    summary = json.loads(completed.stdout.strip().splitlines()[-1])
    assert summary["pages"] >= 1
    assert summary["canvasCount"] == summary["pages"]
    assert len(summary["wrapY"]) > 1
    assert summary["textCount"] > 0
    assert summary["hasImageDraw"] is True
    assert summary["hasShapeFill"] is True
    assert summary["hasShapeText"] is True
    assert summary["hasMathFont"] is True
    assert summary["hasTableCell"] is True
    assert summary["hasSearchHighlight"] is True
    assert summary["hasPlaceholder"] is True


def test_web_static_csp_sri_worker_manifest_and_pdf_ui_contract() -> None:
    index_text = (WEB_ROOT / "index.html").read_text(encoding="utf-8")
    worker_text = (WEB_ROOT / "worker.js").read_text(encoding="utf-8")
    renderer_text = (WEB_ROOT / "src" / "renderer.js").read_text(encoding="utf-8")
    app_text = (WEB_ROOT / "src" / "app.js").read_text(encoding="utf-8")
    bridge_text = (WEB_ROOT / "bridge.py").read_text(encoding="utf-8")
    headers = (WEB_ROOT / "_headers").read_text(encoding="utf-8")

    assert "showOpenFilePicker" in index_text or "showOpenFilePicker" in app_text
    assert "showSaveFilePicker" in app_text
    assert "dragover" in app_text and "contextmenu" in app_text
    assert "<style" not in index_text.lower()
    assert "style=" not in index_text.lower()
    assert "src/renderer.js" in index_text and "src/app.js" in index_text
    assert "src/styles.css" in index_text
    assert not any(
        _has_forbidden_cdn_url(text)
        for text in (index_text, worker_text, app_text, renderer_text)
    )

    # Source SRI hashes must match the checked-in shell assets.
    for rel in ("src/styles.css", "src/renderer.js", "src/app.js"):
        digest = base64.b64encode(hashlib.sha384((WEB_ROOT / rel).read_bytes()).digest()).decode(
            "ascii"
        )
        assert f'integrity="sha384-{digest}"' in index_text

    assert "Content-Security-Policy" in headers
    assert "default-src 'self'" in headers
    assert "script-src 'self' 'wasm-unsafe-eval'" in headers
    assert "style-src 'self'" in headers
    assert "'unsafe-inline'" not in headers
    assert "Strict-Transport-Security" in headers
    assert "object-src 'none'" in headers

    assert "ASSET_MANIFEST_SHA256" in worker_text
    assert "__ASSET_MANIFEST_SHA256__" in worker_text
    assert "fetchVerified" in worker_text
    assert "crypto.subtle.digest" in worker_text
    assert "asset-manifest.json" in worker_text
    assert "pdf_support()" in worker_text
    assert "export-error" in worker_text
    # Pyodide 314 requires a module worker and dynamic import of pyodide.mjs.
    assert 'new Worker("worker.js", { type: "module" })' in app_text
    assert "pyodide.mjs" in worker_text
    assert "importScripts" not in worker_text
    assert "deps=False" in worker_text
    assert 'EXPECTED_PYODIDE_VERSION = "314.0.8"' in worker_text
    # Worker must not use the CDN or eval-based Python hacks.
    assert "eval(" not in worker_text

    assert 'id="exportPdfBtn"' in index_text
    assert "disabled" in index_text
    assert "export-error" in app_text
    assert "pdfCapability" in app_text

    assert "_minimal_pdf_bytes" not in bridge_text
    assert "PDFUnavailableError" in bridge_text
    assert "run_pdf_export" in bridge_text
    assert "latin-1" not in bridge_text
    assert "lines" in renderer_text
    assert "drawMathBox" in renderer_text
    assert "traceShapePath" in renderer_text
    assert "drawTable" in renderer_text
    assert "devicePixelRatio" in renderer_text

    release_yml = (REPO_ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    deploy_job = release_yml.split("deploy-cloudflare-site:", 1)[1].split(
        "publish-github-release:", 1
    )[0]
    assert "packaging/web/stage_pyodide.py" in deploy_job
    assert "warning: self-hosted Pyodide" not in deploy_job
    assert "vendor/pyodide/pyodide.mjs" in deploy_job


def _synthetic_stage_inputs(stage: ModuleType, tmp_path: Path) -> dict[str, object]:
    png_gs = b"fontdata"
    lock_packages = {}
    for filename, sha in stage.PYODIDE_PACKAGE_FILES.items():
        name = filename.split("-", 1)[0]
        lock_packages[name] = {"file_name": filename, "sha256": sha}
    core_files = {}
    for name in stage.PYODIDE_CORE_FILES:
        if name == "pyodide-lock.json":
            core_files[name] = json.dumps(
                {
                    "info": {
                        "version": stage.PYODIDE_VERSION,
                        "python": stage.PYODIDE_PYTHON_VERSION,
                    },
                    "packages": lock_packages,
                }
            ).encode("utf-8")
        else:
            core_files[name] = f"core bytes for {name}".encode()
    package_wheels: dict[str, bytes] = {}
    package_hashes: dict[str, str] = {}
    for filename in stage.PYODIDE_PACKAGE_FILES:
        dist = filename.split("-", 1)[0].replace("-", "_")
        wheel_entries: dict[str, bytes] = {
            f"{dist}.dist-info/licenses/LICENSE": f"license for {filename}".encode(),
            f"{dist}.dist-info/METADATA": b"Metadata-Version: 2.1\n",
        }
        if filename.startswith("packaging-"):
            wheel_entries[f"{dist}.dist-info/licenses/LICENSE.APACHE"] = b"apache"
            wheel_entries[f"{dist}.dist-info/licenses/LICENSE.BSD"] = b"bsd"
        data = _zip_bytes(wheel_entries)
        package_wheels[filename] = data
        package_hashes[filename] = hashlib.sha256(data).hexdigest()
    pdf_wheels: dict[str, bytes] = {}
    pdf_specs: dict[str, dict[str, str]] = {}
    for filename, spec in stage.PDF_WHEELS.items():
        dist = filename.split("-", 1)[0].replace("-", "_")
        data = _zip_bytes(
            {
                f"{dist}.dist-info/licenses/LICENSE": f"license for {filename}".encode(),
                f"{dist}.dist-info/licenses/LICENSE.external": b"external notices",
                f"{dist}.dist-info/METADATA": b"Metadata-Version: 2.1\n",
            }
        )
        pdf_wheels[filename] = data
        pdf_specs[filename] = {
            "url": spec["url"],
            "sha256": hashlib.sha256(data).hexdigest(),
            "license_prefix": spec["license_prefix"],
        }
    version = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
    wheel_name = f"solidwriting_web-{version}-py3-none-any.whl"
    wheel_bytes = _zip_bytes(
        {
            f"solidwriting_web-{version}.dist-info/METADATA": (
                "Metadata-Version: 2.4\n"
                "Name: solidwriting-web\n"
                f"Version: {version}\n"
                "Requires-Python: >=3.14\n"
            ).encode(),
            "solidwriting/assets/fonts/Arimo-Regular.ttf": png_gs,
            "solidwriting/__init__.py": b"",
        }
    )
    return {
        "wheel_name": wheel_name,
        "wheel_bytes": wheel_bytes,
        "core_files": core_files,
        "package_wheels": package_wheels,
        "package_hashes": package_hashes,
        "pdf_wheels": pdf_wheels,
        "pdf_specs": pdf_specs,
        "pyodide_license": b"MPL license",
        "cpython_license": b"PSF license",
    }


def test_web_stage_pyodide_pins_failed_hashes_and_synthetic_site_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stage = _load_stage()
    assert stage.PYODIDE_VERSION == "314.0.8"
    assert stage.PYODIDE_PYTHON_VERSION == "3.14.2"
    assert len(stage.PYODIDE_CORE_SHA256) == 64
    assert "314.0.8/pyodide-core-314.0.8.tar.bz2" in stage.PYODIDE_CORE_URL
    for filename, spec in stage.PYODIDE_PACKAGE_FILES.items():
        assert filename.endswith(".whl") and len(spec) == 64
    assert len(stage.PDF_WHEELS) == 3
    for spec in stage.PDF_WHEELS.values():
        assert spec["url"].startswith("https://files.pythonhosted.org/")
        assert len(spec["sha256"]) == 64
    assert "314.0.8" in stage.PYODIDE_LICENSE["url"]
    assert "v3.14.2" in stage.CPYTHON_LICENSE["url"]

    # Verified cache and hash failure behavior with an injected fetcher.
    cache = tmp_path / "cache"
    payload = b"pinned bytes"
    good_hash = hashlib.sha256(payload).hexdigest()
    calls: list[str] = []

    def fetcher(url: str) -> bytes:
        calls.append(url)
        return payload

    url = "https://example.invalid/asset.bin"
    assert stage.fetch_verified(url, good_hash, cache, fetcher) == payload
    assert stage.fetch_verified(url, good_hash, cache, fetcher) == payload
    assert calls == [url]
    with pytest.raises(stage.StageError, match="SHA-256 mismatch"):
        stage.fetch_verified("https://example.invalid/bad.bin", "0" * 64, cache, fetcher)
    cached_file = next(cache.iterdir())
    cached_file.write_bytes(b"tampered")
    with pytest.raises(stage.StageError, match="cached asset hash mismatch"):
        stage.fetch_verified(url, good_hash, cache, fetcher)

    # External CDN assets are rejected by SRI injection.
    with pytest.raises(stage.StageError, match="external asset is forbidden"):
        stage._inject_sri('<script src="https://cdn.example/x.js"></script>', tmp_path)

    # Reject a wheel whose metadata was downgraded to an old Python pin (Pyodide mismatch).
    version = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
    bad_wheel = _zip_bytes(
        {
            f"solidwriting_web-{version}.dist-info/METADATA": (
                "Metadata-Version: 2.4\n"
                "Name: solidwriting-web\n"
                f"Version: {version}\n"
                "Requires-Python: >=3.12\n"
            ).encode(),
            "solidwriting/assets/fonts/Arimo-Regular.ttf": b"x",
        }
    )
    with pytest.raises(stage.StageError, match="Requires-Python"):
        stage._validate_web_wheel(
            f"solidwriting_web-{version}-py3-none-any.whl", bad_wheel, REPO_ROOT
        )

    inputs = _synthetic_stage_inputs(stage, tmp_path)
    monkeypatch.setattr(stage, "PYODIDE_PACKAGE_FILES", inputs["package_hashes"])
    monkeypatch.setattr(stage, "PDF_WHEELS", inputs["pdf_specs"])
    first_site = tmp_path / "site-a"
    second_site = tmp_path / "site-b"
    kwargs = {
        "wheel_name": inputs["wheel_name"],
        "wheel_bytes": inputs["wheel_bytes"],
        "core_files": inputs["core_files"],
        "package_wheels": inputs["package_wheels"],
        "pdf_wheels": inputs["pdf_wheels"],
        "pyodide_license": inputs["pyodide_license"],
        "cpython_license": inputs["cpython_license"],
    }
    summary = stage.stage_site_payload(REPO_ROOT, first_site, **kwargs)
    stage.stage_site_payload(REPO_ROOT, second_site, **kwargs)
    manifest_a = (first_site / "asset-manifest.json").read_bytes()
    manifest_b = (second_site / "asset-manifest.json").read_bytes()
    assert manifest_a == manifest_b
    manifest = json.loads(manifest_a.decode("utf-8"))
    assert manifest["pyodide"]["version"] == "314.0.8"
    assert manifest["pyodide"]["python"] == "3.14.2"
    assert manifest["wheel"] == f"dist/{inputs['wheel_name']}"
    assert len(manifest["pdf_wheels"]) == 3
    assert "worker.js" not in manifest["files"]
    assert "asset-manifest.json" not in manifest["files"]
    assert "bridge.py" in manifest["files"]
    assert "src/app.js" in manifest["files"]
    assert "vendor/pyodide/pyodide.mjs" in manifest["files"]
    assert "vendor/pyodide/pyodide.asm.mjs" in manifest["files"]
    assert "vendor/legal/REPORTLAB-LICENSE" in manifest["files"]
    assert summary["manifest_sha256"] == hashlib.sha256(manifest_a).hexdigest()
    staged_worker = (first_site / "worker.js").read_text(encoding="utf-8")
    assert "__ASSET_MANIFEST_SHA256__" not in staged_worker
    assert summary["manifest_sha256"] in staged_worker
    staged_index = (first_site / "index.html").read_text(encoding="utf-8")
    for rel in ("src/styles.css", "src/renderer.js", "src/app.js"):
        digest = base64.b64encode(hashlib.sha384((first_site / rel).read_bytes()).digest()).decode(
            "ascii"
        )
        assert f'integrity="sha384-{digest}"' in staged_index
    legal_files = {p.name for p in (first_site / "vendor" / "legal").iterdir()}
    assert {
        "PYODIDE-LICENSE",
        "CPYTHON-LICENSE",
        "MICROPIP-LICENSE",
        "PACKAGING-LICENSE.APACHE",
        "PACKAGING-LICENSE.BSD",
        "PILLOW-LICENSE",
        "CHARSET_NORMALIZER-LICENSE",
        "REPORTLAB-LICENSE",
        "FONTTOOLS-LICENSE",
        "FONTTOOLS-LICENSE.external",
        "THIRD_PARTY_WEB.md",
    } <= legal_files
    stage.verify_staged_manifest(first_site)
    # Deterministic file tree bytes.
    files_a = sorted(
        p.relative_to(first_site).as_posix() for p in first_site.rglob("*") if p.is_file()
    )
    files_b = sorted(
        p.relative_to(second_site).as_posix() for p in second_site.rglob("*") if p.is_file()
    )
    assert files_a == files_b
    for rel in files_a:
        assert (first_site / rel).read_bytes() == (second_site / rel).read_bytes()


def test_web_stage_pyodide_core_archive_reader_rejects_bad_hash(tmp_path: Path) -> None:
    stage = _load_stage()
    archive_path = tmp_path / "core.tar.bz2"
    with tarfile.open(archive_path, "w:bz2") as tar:
        data = b"{}"
        info = tarfile.TarInfo("pyodide/pyodide.js")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    with pytest.raises(stage.StageError, match="archive SHA-256 mismatch"):
        stage.read_pyodide_core_archive(archive_path.read_bytes())


def _layout_texts(layout: dict[str, object]) -> list[str]:
    """Body paragraph text in layout order (including table and shape blocks)."""
    out: list[str] = []

    def walk(blocks: list[dict[str, object]]) -> None:
        for block in blocks:
            if block.get("kind") == "paragraph":
                out.append(str(block.get("text", "")))
            elif block.get("kind") == "table":
                for row in block.get("rows", []):
                    for cell in row.get("cells", []):
                        walk(cell.get("blocks", []))
            elif block.get("kind") == "shape" and block.get("text"):
                walk(block["text"].get("blocks", []))

    for page in layout.get("pages", []):
        walk(page.get("blocks", []))
    return out


def _block_text(bridge: ModuleType, block_id: str) -> str:
    layout = json.loads(bridge.get_layout_json())
    for page in layout["pages"]:
        for block in page["blocks"]:
            if block.get("block_id") == block_id:
                return str(block.get("text", ""))
    return ""


def test_web_bridge_metadata_offsets_selection_caret_and_pointer() -> None:
    bridge = _load_bridge()
    layout = json.loads(bridge.get_layout_json())
    metadata = layout["metadata"]
    assert {
        "title",
        "filename",
        "format",
        "dirty",
        "can_undo",
        "can_redo",
        "stats",
        "capabilities",
        "styles",
    } <= set(metadata)
    assert metadata["capabilities"]["pdf"]["engine"] == "solidwriting.formats.pdf"
    assert {"pages", "words", "chars", "paragraphs", "lines"} <= set(layout["stats"])
    assert layout["stats"]["pages"] >= 1
    assert layout["selection"]["collapsed"] is True
    assert layout["caret"] is not None
    assert "x" in layout["caret"] and "page_index" in layout["caret"]

    created = json.loads(bridge.new_document("blank"))
    meta = created["metadata"]
    assert meta["filename"] == "Untitled.docx"
    assert meta["format"] == "docx"
    assert meta["dirty"] is False
    assert meta["can_undo"] is False and meta["can_redo"] is False
    assert any(style["id"] == "Heading3" for style in meta["styles"])

    edited = json.loads(bridge.apply_edit("insert_text", "Hello world"))
    assert edited["metadata"]["dirty"] is True
    assert edited["metadata"]["can_undo"] is True
    block = edited["pages"][0]["blocks"][0]
    block_id = block["block_id"]
    assert block["paragraph_id"] == block_id
    assert block["start_offset"] == 0 and block["end_offset"] == 11
    line = block["lines"][0]
    assert line["block_id"] == block_id
    assert line["start_offset"] == 0 and line["end_offset"] == 11
    assert line["baseline"] == line["y"] + line["ascent"]
    frag = line["fragments"][0]
    assert frag["block_id"] == block_id
    assert frag["start_offset"] == 0 and frag["end_offset"] == 11

    selected = json.loads(
        bridge.apply_edit(
            "set_selection",
            {
                "anchor": {"block_id": block_id, "offset": 0},
                "focus": {"block_id": block_id, "offset": 5},
            },
        )
    )
    selection = selected["selection"]
    assert selection["collapsed"] is False
    assert selection["text"] == "Hello"
    assert selection["anchor"]["offset"] == 0
    assert selection["focus"]["offset"] == 5
    assert selection["rects"] and selected["selection_rects"] == selection["rects"]
    assert {"page_index", "x", "y", "width", "height"} <= set(selection["rects"][0])
    assert selection["caret"] is not None
    assert selection["style"]["char"]["bold"] is False
    assert selection["style"]["paragraph"]["style_id"] == "Normal"

    clicked = json.loads(
        bridge.apply_edit(
            "set_caret_pointer",
            {
                "page_index": 0,
                "x": block["x"] + frag["x"] + frag["width"] / 2,
                "y": block["y"] + line["y"] + line["height"] / 2,
            },
        )
    )
    assert clicked["selection"]["collapsed"] is True
    assert clicked["selection"]["focus"]["block_id"] == block_id
    assert 0 < clicked["selection"]["focus"]["offset"] < 11
    hit = json.loads(
        bridge.hit_test_pointer(
            0,
            block["x"] + frag["x"] + frag["width"] / 2,
            block["y"] + line["y"] + line["height"] / 2,
        )
    )
    assert hit["position"]["block_id"] == block_id
    assert hit["caret"] is not None

    # Drag extension: anchor stays on the first click.
    start_clicks = json.loads(
        bridge.apply_edit(
            "set_caret_pointer",
            {
                "page_index": 0,
                "x": block["x"] + frag["x"] + 1,
                "y": block["y"] + line["y"] + line["height"] / 2,
            },
        )
    )
    assert start_clicks["selection"]["collapsed"] is True
    dragged = json.loads(
        bridge.apply_edit(
            "set_caret_pointer",
            {
                "page_index": 0,
                "x": block["x"] + frag["x"] + frag["width"] / 2,
                "y": block["y"] + line["y"] + line["height"] / 2,
                "extend": True,
            },
        )
    )
    assert dragged["selection"]["collapsed"] is False
    assert dragged["selection"]["rects"]
    assert dragged["selection"]["text"].startswith("H")

    selected_all = json.loads(bridge.apply_edit("select_all"))
    assert selected_all["selection"]["collapsed"] is False
    assert selected_all["selection"]["text"] == "Hello world"
    assert selected_all["selection"]["rects"]

    # camelCase position aliases and module-level overloads both resolve.
    camel = json.loads(
        bridge.apply_edit(
            "set_selection",
            {
                "anchorBlockId": block_id,
                "anchorOffset": 0,
                "focusBlockId": block_id,
                "focusOffset": 5,
            },
        )
    )
    assert camel["selection"]["text"] == "Hello"
    overload = json.loads(bridge.set_selection(block_id, 1, 4))
    assert overload["selection"]["text"] == "ell"
    assert json.loads(bridge.get_metadata_json())["filename"] == "Untitled.docx"


def test_web_bridge_pointer_accuracy_wrapped_tables_rtl_subsup_and_images() -> None:
    bridge = _load_bridge()
    wrapped = " ".join(f"word{i:02d}" for i in range(60))
    layout = json.loads(bridge.new_document("blank"))
    layout = json.loads(bridge.apply_edit("insert_text", wrapped))
    block = layout["pages"][0]["blocks"][0]
    block_id = block["block_id"]
    assert len(block["lines"]) >= 3
    for line in block["lines"]:
        assert line["start_offset"] <= line["end_offset"]
        assert line["start_offset"] == min(frag["start_offset"] for frag in line["fragments"])
        assert line["end_offset"] == max(frag["end_offset"] for frag in line["fragments"])
    line0 = block["lines"][0]
    line1 = block["lines"][1]
    frag0 = line0["fragments"][0]
    frag1 = line1["fragments"][0]

    start_hit = json.loads(
        bridge.apply_edit(
            "set_caret_pointer",
            {
                "page_index": 0,
                "x": block["x"] + frag0["x"] + 1,
                "y": block["y"] + line0["y"] + line0["height"] / 2,
            },
        )
    )
    assert start_hit["selection"]["focus"]["block_id"] == block_id
    assert start_hit["selection"]["focus"]["offset"] == 0
    line_hit = json.loads(
        bridge.apply_edit(
            "set_caret_pointer",
            {
                "page_index": 0,
                "x": block["x"] + frag1["x"] + frag1["width"] / 2,
                "y": block["y"] + line1["y"] + line1["height"] / 2,
            },
        )
    )
    assert line1["start_offset"] < line_hit["selection"]["focus"]["offset"] <= line1["end_offset"]

    # Table cells keep hit-testing pinned to the clicked cell paragraph.
    layout = json.loads(bridge.new_document("blank"))
    layout = json.loads(bridge.apply_edit("insert_text", "Before"))
    layout = json.loads(bridge.apply_edit("move_caret", "doc_end"))
    layout = json.loads(bridge.apply_edit("insert_table", {"rows": 2, "cols": 3}))
    table = next(block for block in layout["pages"][0]["blocks"] if block["kind"] == "table")
    cell = table["rows"][1]["cells"][2]
    cell_block = cell["blocks"][0]
    assert cell_block["kind"] == "paragraph"
    cell_hit = json.loads(
        bridge.apply_edit(
            "set_caret_pointer",
            {"page_index": 0, "x": cell["x"] + 6, "y": cell["y"] + 6},
        )
    )
    assert cell_hit["selection"]["focus"]["block_id"] == cell_block["block_id"]
    typed = json.loads(bridge.apply_edit("insert_text", "Cell text"))
    cell_after = typed["pages"][0]["blocks"][1]["rows"][1]["cells"][2]
    assert "Cell text" in cell_after["text"]

    # RTL line hit-testing maps visual left/right to logical end/start.
    rtl_layout = json.loads(bridge.new_document("blank"))
    rtl_layout = json.loads(bridge.apply_edit("insert_text", "مرحبا بالعالم"))
    rtl_layout = json.loads(bridge.apply_edit("set_direction", "rtl"))
    rtl_block = rtl_layout["pages"][0]["blocks"][0]
    rtl_line = rtl_block["lines"][0]
    rtl_frag = rtl_line["fragments"][0]
    assert rtl_line["fragments"][0]["rtl"] is True
    y_mid = rtl_block["y"] + rtl_line["y"] + rtl_line["height"] / 2
    right_hit = json.loads(
        bridge.apply_edit(
            "set_caret_pointer",
            {
                "page_index": 0,
                "x": rtl_block["x"] + rtl_frag["x"] + rtl_frag["width"] - 2,
                "y": y_mid,
            },
        )
    )
    left_hit = json.loads(
        bridge.apply_edit(
            "set_caret_pointer",
            {
                "page_index": 0,
                "x": rtl_block["x"] + rtl_frag["x"] + 2,
                "y": y_mid,
            },
        )
    )
    assert right_hit["selection"]["focus"]["offset"] == 0
    assert left_hit["selection"]["focus"]["offset"] == rtl_line["end_offset"]

    # Sub/superscript runs remain real positioned fragments with offsets.
    marked = json.loads(bridge.new_document("blank"))
    marked = json.loads(bridge.apply_edit("insert_text", "x2"))
    marked = json.loads(
        bridge.apply_edit(
            "set_selection",
            {
                "block_id": marked["pages"][0]["blocks"][0]["block_id"],
                "offset": 1,
                "focus_offset": 2,
            },
        )
    )
    marked = json.loads(bridge.apply_edit("toggle_superscript"))
    marked_fragments = [
        frag for line in marked["pages"][0]["blocks"][0]["lines"] for frag in line["fragments"]
    ]
    assert any(frag["style"]["vertical_align"] == "super" for frag in marked_fragments)
    sup_frag = next(frag for frag in marked_fragments if frag["style"]["vertical_align"] == "super")
    assert sup_frag["end_offset"] > sup_frag["start_offset"]
    assert sup_frag["style"]["size"] < 16.0

    # Inserted images carry data URLs and are reachable from layout/images map.
    img_layout = json.loads(bridge.new_document("blank"))
    img_layout = json.loads(bridge.apply_edit("insert_text", "Image:"))
    img_layout = json.loads(bridge.apply_edit("move_caret", "doc_end"))
    img_layout = json.loads(
        bridge.apply_edit(
            "insert_image",
            {
                "name": "pixel.png",
                "data_url": "data:image/png;base64," + base64.b64encode(PNG_1X1).decode("ascii"),
                "width": 24,
                "height": 24,
            },
        )
    )
    image_block = next(
        block for block in img_layout["pages"][0]["blocks"] if block["kind"] == "image"
    )
    assert image_block["data_url"].startswith("data:image/png;base64,")
    assert img_layout["images"][image_block["src"]] == image_block["data_url"]
    assert any(
        frag.get("inline_image") is None
        for page in img_layout["pages"]
        for block in page["blocks"]
        if block.get("kind") == "paragraph"
        for line in block.get("lines", [])
        for frag in line.get("fragments", [])
    )


def test_web_bridge_caret_movement_and_editing_operations() -> None:
    bridge = _load_bridge()
    bridge.new_document("blank")
    layout = json.loads(bridge.apply_edit("insert_text", "Hello world"))
    block_id = layout["pages"][0]["blocks"][0]["block_id"]
    layout = json.loads(bridge.apply_edit("move_caret", "doc_start"))
    assert layout["selection"]["focus"]["block_id"] == block_id
    assert layout["selection"]["focus"]["offset"] == 0
    layout = json.loads(bridge.apply_edit("move_caret", "right"))
    assert layout["selection"]["focus"]["offset"] == 1
    layout = json.loads(bridge.apply_edit("move_caret", "shift+right"))
    assert layout["selection"]["anchor"]["offset"] == 1
    assert layout["selection"]["focus"]["offset"] == 2
    assert layout["selection"]["text"] == "e"
    layout = json.loads(bridge.apply_edit("move_caret", "left"))
    assert layout["selection"]["collapsed"] is True
    assert layout["selection"]["focus"]["offset"] == 1
    layout = json.loads(bridge.apply_edit("move_caret", "end"))
    assert layout["selection"]["focus"]["offset"] == 11
    layout = json.loads(bridge.apply_edit("move_caret", "home"))
    assert layout["selection"]["focus"]["offset"] == 0
    layout = json.loads(bridge.apply_edit("move_caret", "doc_end"))
    assert layout["selection"]["focus"]["offset"] == 11
    layout = json.loads(bridge.apply_edit("move_caret", "page_up"))
    assert layout["selection"]["focus"]["offset"] == 0
    layout = json.loads(bridge.apply_edit("move_caret", {"direction": "page_down"}))
    assert layout["selection"]["focus"]["offset"] == 11

    # Enter splits at the caret; Backspace at the start of the new block merges.
    layout = json.loads(bridge.apply_edit("set_selection", {"block_id": block_id, "offset": 5}))
    layout = json.loads(bridge.apply_edit("insert_paragraph"))
    assert _layout_texts(layout) == ["Hello", " world"]
    second_id = layout["selection"]["focus"]["block_id"]
    assert second_id != block_id
    layout = json.loads(bridge.apply_edit("delete_backward"))
    assert _layout_texts(layout) == ["Hello world"]
    assert layout["selection"]["focus"]["block_id"] == block_id
    assert layout["selection"]["focus"]["offset"] == 5
    layout = json.loads(bridge.apply_edit("delete_forward"))
    assert _layout_texts(layout) == ["Helloworld"]
    layout = json.loads(bridge.apply_edit("undo"))
    assert _layout_texts(layout) == ["Hello world"]

    # Inserting over a range replaces the selection and is independently undoable.
    layout = json.loads(
        bridge.apply_edit("set_selection", {"block_id": block_id, "offset": 0, "focus_offset": 5})
    )
    layout = json.loads(bridge.apply_edit("insert_text", "Howdy"))
    assert _layout_texts(layout) == ["Howdy world"]
    assert layout["selection"]["collapsed"] is True
    assert layout["selection"]["focus"]["offset"] == 5
    layout = json.loads(bridge.apply_edit("undo"))
    assert _layout_texts(layout) == ["Hello world"]
    layout = json.loads(bridge.apply_edit("redo"))
    assert _layout_texts(layout) == ["Howdy world"]

    # Soft line break (\v) adds a wrapped line inside one paragraph.
    layout = json.loads(bridge.apply_edit("move_caret", "doc_end"))
    layout = json.loads(bridge.apply_edit("insert_line_break"))
    block = layout["pages"][0]["blocks"][0]
    assert len(block["lines"]) >= 2
    assert block["lines"][0]["line_break"] is True
    assert "\v" in block["text"]

    # Vertical arrows reuse goal_x across wrapped lines and extend selection.
    long_layout = json.loads(bridge.new_document("blank"))
    long_layout = json.loads(
        bridge.apply_edit("insert_text", " ".join(f"wrap{i:02d}" for i in range(50)))
    )
    long_block = long_layout["pages"][0]["blocks"][0]
    assert len(long_block["lines"]) >= 3
    long_layout = json.loads(
        bridge.apply_edit("set_selection", {"block_id": long_block["block_id"], "offset": 20})
    )
    down = json.loads(bridge.apply_edit("move_caret", "down"))
    assert down["selection"]["focus"]["offset"] > 20
    assert down["selection"]["goal_x"] is not None
    goal_x = down["selection"]["goal_x"]
    down2 = json.loads(bridge.apply_edit("move_caret", "down"))
    assert down2["selection"]["goal_x"] == goal_x
    up = json.loads(bridge.apply_edit("move_caret", "up"))
    assert up["selection"]["focus"]["offset"] == down["selection"]["focus"]["offset"]
    extended = json.loads(bridge.apply_edit("move_caret", {"direction": "down", "extend": True}))
    assert extended["selection"]["collapsed"] is False
    assert len(extended["selection"]["rects"]) >= 1
    assert extended["selection"]["text"]

    # Document-level PageDown crosses onto the next rendered page.
    many = json.loads(bridge.open_bytes("many.docx", _many_lines_docx_bytes()))
    assert len(many["pages"]) >= 2
    many = json.loads(bridge.apply_edit("move_caret", "doc_start"))
    page_down = json.loads(bridge.apply_edit("move_caret", "page_down"))
    assert page_down["caret"]["page_index"] >= 1
    assert (
        page_down["selection"]["focus"]["offset"] != many["selection"]["focus"]["offset"]
        or page_down["selection"]["focus"]["block_id"] != many["selection"]["focus"]["block_id"]
    )
    page_up = json.loads(bridge.apply_edit("move_caret", "page_up"))
    assert page_up["caret"]["page_index"] == 0
    page_ext = json.loads(
        bridge.apply_edit("move_caret", {"direction": "page_down", "extend": True})
    )
    assert page_ext["selection"]["collapsed"] is False
    assert len(page_ext["selection"]["rects"]) > 1


def test_web_bridge_rich_formatting_and_paragraph_commands() -> None:
    bridge = _load_bridge()
    layout = json.loads(bridge.new_document("blank"))
    layout = json.loads(bridge.apply_edit("insert_text", "Hello world"))
    block_id = layout["pages"][0]["blocks"][0]["block_id"]
    layout = json.loads(
        bridge.apply_edit("set_selection", {"block_id": block_id, "offset": 0, "focus_offset": 5})
    )
    for action in ("toggle_bold", "toggle_italic", "toggle_underline", "toggle_strike"):
        layout = json.loads(bridge.apply_edit(action))

    def style_at(offset: int) -> dict[str, object]:
        for line in layout["pages"][0]["blocks"][0]["lines"]:
            for frag in line["fragments"]:
                if frag["start_offset"] <= offset < frag["end_offset"]:
                    return frag["style"]
        raise AssertionError(f"no fragment at {offset}")

    style = style_at(0)
    assert style["bold"] and style["italic"] and style["underline"] and style["strike"]
    layout = json.loads(bridge.apply_edit("toggle_subscript"))
    assert style_at(0)["vertical_align"] == "sub"
    layout = json.loads(bridge.apply_edit("toggle_superscript"))
    assert style_at(0)["vertical_align"] == "super"
    layout = json.loads(bridge.apply_edit("set_font_family", "Arial"))
    layout = json.loads(bridge.apply_edit("set_font_size", 20))
    layout = json.loads(bridge.apply_edit("set_text_color", "#ff0000"))
    layout = json.loads(bridge.apply_edit("set_highlight", "#ffff00"))
    style = style_at(0)
    assert style["font"] == "Arial" and style["font_size_px"] == 20.0
    assert style["size"] == pytest.approx(20.0 * 0.65)
    assert style["color"] == "#ff0000" and style["highlight"] == "#ffff00"
    layout = json.loads(bridge.apply_edit("set_highlight", None))
    assert style_at(0)["highlight"] is None
    layout = json.loads(bridge.apply_edit("clear_formatting"))
    style = style_at(0)
    assert not style["bold"] and not style["italic"] and not style["underline"]
    assert style["vertical_align"] is None and style["highlight"] is None

    # Pending formatting at a collapsed caret applies to the next typed text.
    layout = json.loads(bridge.apply_edit("move_caret", "doc_end"))
    layout = json.loads(bridge.apply_edit("set_font_family", "Georgia"))
    layout = json.loads(bridge.apply_edit("set_font_size", 18))
    layout = json.loads(bridge.apply_edit("toggle_bold"))
    assert layout["selection"]["pending_style"]["bold"] is True
    layout = json.loads(bridge.apply_edit("insert_text", "!"))
    last_frag = layout["pages"][0]["blocks"][0]["lines"][-1]["fragments"][-1]
    assert last_frag["style"]["bold"] is True
    assert last_frag["style"]["size"] == 18.0

    # Paragraph styles, alignment, direction, spacing.
    layout = json.loads(
        bridge.apply_edit("set_selection", {"block_id": block_id, "offset": 0, "focus_offset": 5})
    )
    layout = json.loads(bridge.apply_edit("set_paragraph_style", "Heading 1"))
    assert layout["pages"][0]["blocks"][0]["named_style"] == "Heading1"
    assert layout["selection"]["style"]["paragraph"]["style_name"] == "Heading 1"
    layout = json.loads(bridge.apply_edit("set_paragraph_style", "Heading 3"))
    assert layout["pages"][0]["blocks"][0]["named_style"] == "Heading3"
    with pytest.raises(ValueError, match="Unknown paragraph style"):
        bridge.apply_edit("set_paragraph_style", "No Such Style")
    layout = json.loads(bridge.apply_edit("set_align", "right"))
    assert layout["pages"][0]["blocks"][0]["align"] == "right"
    layout = json.loads(bridge.apply_edit("set_direction", "rtl"))
    assert layout["pages"][0]["blocks"][0]["paragraph_style"]["direction"] == "rtl"
    layout = json.loads(bridge.apply_edit("set_line_spacing", 2.0))
    assert layout["pages"][0]["blocks"][0]["paragraph_style"]["line_height"] == 2.0
    layout = json.loads(bridge.apply_edit("set_line_spacing", {"px": 24, "rule": "exact"}))
    para_style = layout["pages"][0]["blocks"][0]["paragraph_style"]
    assert para_style["line_rule"] == "exact" and para_style["line_height_px"] == 24.0
    layout = json.loads(bridge.apply_edit("set_paragraph_spacing", {"before": 6, "after": 12}))
    para_style = layout["pages"][0]["blocks"][0]["paragraph_style"]
    assert para_style["space_before_px"] == 6.0
    assert para_style["space_after_px"] == 12.0

    # Lists, indents and page breaks.
    layout = json.loads(bridge.apply_edit("toggle_bullet_list"))
    block = layout["pages"][0]["blocks"][0]
    assert block["paragraph_style"]["list"]["list_id"] == "bullets"
    assert block["marker"] is not None and block["marker"]["text"] == "•"
    layout = json.loads(bridge.apply_edit("toggle_bullet_list"))
    assert layout["pages"][0]["blocks"][0]["paragraph_style"]["list"] is None
    assert layout["pages"][0]["blocks"][0]["marker"] is None
    layout = json.loads(bridge.apply_edit("toggle_numbered_list"))
    block = layout["pages"][0]["blocks"][0]
    assert block["paragraph_style"]["list"]["list_id"] == "numbers"
    assert block["marker"] is not None and block["marker"]["text"].endswith(".")
    layout = json.loads(bridge.apply_edit("increase_indent"))
    assert layout["pages"][0]["blocks"][0]["paragraph_style"]["indent_left_px"] == 36.0
    layout = json.loads(bridge.apply_edit("decrease_indent"))
    assert layout["pages"][0]["blocks"][0]["paragraph_style"]["indent_left_px"] == 0.0
    layout = json.loads(bridge.apply_edit("decrease_indent"))
    assert layout["pages"][0]["blocks"][0]["paragraph_style"]["indent_left_px"] == 0.0

    layout = json.loads(bridge.apply_edit("move_caret", "doc_end"))
    layout = json.loads(bridge.apply_edit("insert_page_break"))
    last_block = [b for b in layout["pages"][-1]["blocks"] if b["kind"] == "paragraph"][-1]
    assert last_block["paragraph_style"]["page_break_before"] is True

    with pytest.raises(bridge.WebEditError, match="Unknown edit action"):
        bridge.apply_edit("definitely_not_an_action", 1)


def test_web_bridge_tables_images_shapes_equations_and_exports(tmp_path: Path) -> None:
    bridge = _load_bridge()
    layout = json.loads(bridge.new_document("blank"))
    layout = json.loads(bridge.apply_edit("insert_text", "Intro"))
    layout = json.loads(bridge.apply_edit("move_caret", "doc_end"))
    layout = json.loads(bridge.apply_edit("insert_table", {"rows": 2, "cols": 3}))
    table = next(b for b in layout["pages"][0]["blocks"] if b["kind"] == "table")
    assert len(table["rows"]) == 2 and len(table["rows"][0]["cells"]) == 3
    assert all(cell["blocks"] for row in table["rows"] for cell in row["cells"])

    layout = json.loads(bridge.apply_edit("move_caret", "doc_end"))
    layout = json.loads(bridge.apply_edit("insert_shape", "ellipse"))
    shape = next(b for b in layout["pages"][0]["blocks"] if b["kind"] == "shape")
    assert shape["preset"] == "ellipse" and shape["width"] > 0 and shape["height"] > 0
    layout = json.loads(bridge.apply_edit("move_caret", "doc_end"))
    layout = json.loads(bridge.apply_edit("insert_equation", {"latex": "x^2+1"}))
    equation = next(b for b in layout["pages"][0]["blocks"] if b["kind"] == "equation")
    assert equation["box"]["glyphs"] and equation["box"]["rules"] is not None

    layout = json.loads(bridge.apply_edit("move_caret", "doc_end"))
    data_url = "data:image/png;base64," + base64.b64encode(PNG_1X1).decode("ascii")
    layout = json.loads(
        bridge.apply_edit(
            "insert_image",
            {"name": "pixel.png", "data_url": data_url, "width": 40, "height": 30},
        )
    )
    image = next(b for b in layout["pages"][0]["blocks"] if b["kind"] == "image")
    assert image["width"] == 40.0 and image["height"] == 30.0
    assert image["data_url"] == data_url
    assert layout["images"][image["src"]] == data_url

    # Bytes/JSON payload variants both work.
    layout = json.loads(bridge.apply_edit("move_caret", "doc_end"))
    layout = json.loads(
        bridge.apply_edit(
            "insert_image", {"name": "bytes.png", "bytes": list(PNG_1X1), "mime": "image/png"}
        )
    )
    image_blocks = [b for b in layout["pages"][0]["blocks"] if b["kind"] == "image"]
    assert len(image_blocks) >= 2
    with pytest.raises(bridge.WebEditError):
        bridge.apply_edit("insert_image", {"name": "missing.png"})
    with pytest.raises(bridge.WebEditError, match="Unknown shape preset"):
        bridge.apply_edit("insert_shape", "hexagon-from-mars")
    with pytest.raises(bridge.WebEditError, match="rows"):
        bridge.apply_edit("insert_table", {"rows": 0, "cols": 2})

    # Export preserves embedded images across formats, including docm/ott/fodt/txt.
    docx_out = bridge.export_bytes("docx")
    with zipfile.ZipFile(io.BytesIO(docx_out)) as zf:
        assert any(name.startswith("word/media/") for name in zf.namelist())
    doc_out = bridge.export_bytes("doc")
    assert doc_out == docx_out
    docm_out = bridge.export_bytes("docm")
    with zipfile.ZipFile(io.BytesIO(docm_out)) as zf:
        assert "macroEnabled" in zf.read("[Content_Types].xml").decode("utf-8")
        assert not any("vbaproject" in name.lower() for name in zf.namelist())
    odt_out = bridge.export_bytes("odt")
    with zipfile.ZipFile(io.BytesIO(odt_out)) as zf:
        assert any("Pictures/" in name for name in zf.namelist())
    ott_out = bridge.export_bytes("ott")
    with zipfile.ZipFile(io.BytesIO(ott_out)) as zf:
        assert any("Pictures/" in name for name in zf.namelist())
    fodt_out = bridge.export_bytes("fodt")
    assert b"<office:document" in fodt_out
    assert bridge.export_bytes("rtf").startswith(b"{\\rtf")
    md_out = bridge.export_bytes("markdown")
    assert md_out == bridge.export_bytes("md")
    assert b"data:image/png;base64," in md_out
    html_out = bridge.export_bytes("htm")
    assert html_out == bridge.export_bytes("html")
    assert b"data:image/png;base64," in html_out
    txt_out = bridge.export_bytes("text")
    assert txt_out == bridge.export_bytes("txt")
    assert b"Intro" in txt_out
    with pytest.raises(bridge.WebExportError, match="Unsupported web export format"):
        bridge.export_bytes("bogus")


def test_web_bridge_find_replace_options_rects_and_undo() -> None:
    bridge = _load_bridge()
    bridge.new_document("blank")
    bridge.apply_edit("insert_text", "Alpha beta alpha gamma alpha")
    layout = json.loads(bridge.apply_edit("find", {"query": "alpha"}))
    find = layout["find"]
    assert find["query"] == "alpha"
    assert find["matches"] == 3 and find["count"] == 3
    assert find["active_index"] == 0
    assert len(find["items"]) == 3
    assert all(item["rects"] for item in find["items"])
    assert all("block_id" in item and "start" in item and "end" in item for item in find["items"])
    assert layout["find"]["active"]["index"] == 0

    nxt = json.loads(bridge.apply_edit("find_next"))
    assert nxt["selection"]["text"].lower() == "alpha"
    assert nxt["find"]["active_index"] == 0
    nxt2 = json.loads(bridge.apply_edit("find_next"))
    assert nxt2["find"]["active_index"] == 1
    nxt2 = json.loads(bridge.apply_edit("find_next"))
    assert nxt2["find"]["active_index"] == 2
    wrapped_next = json.loads(bridge.apply_edit("find_next"))
    assert wrapped_next["find"]["active_index"] == 0
    prev = json.loads(bridge.apply_edit("find_previous"))
    assert prev["find"]["active_index"] == 2
    prev_rects = json.loads(bridge.apply_edit("find_previous"))["selection"]["rects"]
    assert prev_rects

    bridge.new_document("blank")
    bridge.apply_edit("insert_text", "Cat cat CAT concat")
    found = json.loads(bridge.apply_edit("find", {"query": "Cat", "case_sensitive": True}))
    assert found["find"]["matches"] == 1
    found_all = json.loads(bridge.apply_edit("find", {"query": "cat", "case_sensitive": False}))
    assert found_all["find"]["matches"] == 4
    word = json.loads(bridge.apply_edit("find", {"query": "cat", "whole_word": True}))
    assert word["find"]["matches"] == 3
    regex = json.loads(bridge.apply_edit("find", {"query": r"c[a-z]+", "regex": True}))
    assert regex["find"]["matches"] == 4
    with pytest.raises(ValueError, match="Invalid search pattern"):
        bridge.apply_edit("find", {"query": "(", "regex": True})

    bridge.new_document("blank")
    bridge.apply_edit("insert_text", "Cat cat CAT concat")
    replaced = json.loads(
        bridge.apply_edit(
            "replace_all",
            {"query": "Cat", "replace": "dog", "case_sensitive": True},
        )
    )
    assert _layout_texts(replaced) == ["dog cat CAT concat"]
    assert replaced["find"]["last_replace"]["mode"] == "replace_all"
    assert replaced["find"]["last_replace"]["count"] == 1
    undone = json.loads(bridge.apply_edit("undo"))
    assert _layout_texts(undone) == ["Cat cat CAT concat"]
    redone = json.loads(bridge.apply_edit("redo"))
    assert _layout_texts(redone) == ["dog cat CAT concat"]

    # Single replace replaces the active match or next match from the caret.
    bridge.new_document("blank")
    bridge.apply_edit("insert_text", "foo bar foo")
    bridge.apply_edit("find", "foo")
    single = json.loads(bridge.apply_edit("replace", {"replace": "baz"}))
    assert _layout_texts(single) == ["baz bar foo"]
    assert single["find"]["last_replace"]["count"] == 1
    assert single["find"]["matches"] == 1
    assert single["selection"]["collapsed"] is True

    # Replace-all across paragraphs is one undoable transaction.
    bridge.new_document("blank")
    bridge.apply_edit("paste_text", "foo\nfoo foo")
    assert _layout_texts(json.loads(bridge.get_layout_json())) == ["foo", "foo foo"]
    multi = json.loads(bridge.apply_edit("replace_all", {"query": "foo", "replace": "bar"}))
    assert _layout_texts(multi) == ["bar", "bar bar"]
    assert multi["find"]["matches"] == 0
    multi_undo = json.loads(bridge.apply_edit("undo"))
    assert _layout_texts(multi_undo) == ["foo", "foo foo"]


def test_web_bridge_clipboard_copy_cut_paste_and_rich_internal() -> None:
    bridge = _load_bridge()
    layout = json.loads(bridge.new_document("blank"))
    layout = json.loads(bridge.apply_edit("insert_text", "Hello world"))
    block_id = layout["pages"][0]["blocks"][0]["block_id"]
    bridge.apply_edit("set_selection", {"block_id": block_id, "offset": 0, "focus_offset": 5})
    assert bridge.selection_text() == "Hello"
    flavors = json.loads(bridge.copy_selection())
    assert flavors["text"] == "Hello"
    assert "Hello" in flavors["html"]
    assert flavors["token"]
    assert flavors["selection"]["text"] == "Hello"

    copied_action = json.loads(bridge.apply_edit("copy_selection"))
    assert copied_action["selection"]["text"] == "Hello"

    bridge.apply_edit("set_selection", {"block_id": block_id, "offset": 5})
    pasted = json.loads(bridge.apply_edit("paste_text", " there"))
    assert _layout_texts(pasted) == ["Hello there world"]
    with_handle = json.loads(bridge.apply_edit("paste_text", "!"))
    assert _layout_texts(with_handle) == ["Hello there! world"]

    # HTML paste preserves inline formatting.
    bridge.new_document("blank")
    bridge.apply_edit("insert_text", "Text: ")
    bridge.apply_edit("move_caret", "doc_end")
    html_layout = json.loads(bridge.apply_edit("paste_html", "<p><b>Bold</b> tail</p>"))
    frags = [
        frag for line in html_layout["pages"][0]["blocks"][0]["lines"] for frag in line["fragments"]
    ]
    assert any(frag["text"] == "Bold" and frag["style"]["bold"] for frag in frags)
    assert any("tail" in frag["text"] for frag in frags)

    # Rich internal clipboard round-trip preserves the bold run style.
    bridge.new_document("blank")
    bold_layout = json.loads(bridge.apply_edit("insert_text", "Hello"))
    bold_id = bold_layout["pages"][0]["blocks"][0]["block_id"]
    bridge.apply_edit("set_selection", {"block_id": bold_id, "offset": 0, "focus_offset": 1})
    bridge.apply_edit("toggle_bold")
    bridge.apply_edit("set_selection", {"block_id": bold_id, "offset": 0, "focus_offset": 5})
    rich = json.loads(bridge.copy_selection())
    assert rich["text"] == "Hello"
    bridge.new_document("blank")
    roundtrip = json.loads(bridge.apply_edit("paste", {"token": rich["token"]}))
    roundtrip_frags = [
        frag for line in roundtrip["pages"][0]["blocks"][0]["lines"] for frag in line["fragments"]
    ]
    assert any(frag["text"] == "H" and frag["style"]["bold"] for frag in roundtrip_frags)
    assert all(not frag["style"]["bold"] for frag in roundtrip_frags if "ello" in frag["text"])

    # Cut copies then deletes, and Undo restores the document.
    bridge.new_document("blank")
    bridge.apply_edit("insert_text", "Cut me")
    bridge.apply_edit("select_all")
    cut = json.loads(bridge.cut_selection())
    assert cut["text"] == "Cut me"
    after_cut = json.loads(bridge.get_layout_json())
    assert "".join(_layout_texts(after_cut)) == ""
    assert after_cut["metadata"]["dirty"] is True
    restored = json.loads(bridge.apply_edit("undo"))
    assert _layout_texts(restored) == ["Cut me"]

    # Empty/HTML fallback clipboard payload pastes cleanly.
    bridge.new_document("blank")
    fallback = json.loads(bridge.apply_edit("paste", {"html": "<p>From <i>HTML</i></p>"}))
    fallback_frags = [
        frag for line in fallback["pages"][0]["blocks"][0]["lines"] for frag in line["fragments"]
    ]
    assert any("From" in frag["text"] for frag in fallback_frags)
    assert any(frag["style"]["italic"] and "HTML" in frag["text"] for frag in fallback_frags)


def test_web_bridge_templates_styles_and_open_formats() -> None:
    bridge = _load_bridge()
    catalog = json.loads(bridge.templates_json())["templates"]
    assert len(catalog) == 30
    assert catalog[0]["id"] == "blank" and catalog[0]["title"] == "Blank Document"
    assert any(item["id"] == "report" and item["title"] == "Structured Report" for item in catalog)
    assert any(
        item["id"] == "contract" and item["title"] == "Service Agreement" for item in catalog
    )

    blank = json.loads(bridge.new_document("blank"))
    assert _layout_texts(blank) == [""]
    letter = json.loads(bridge.new_document("Business Letter"))
    assert _layout_texts(letter)[0] == "Sender Name"
    report = json.loads(bridge.new_document("Structured Report"))
    assert any(block["kind"] == "table" for block in report["pages"][0]["blocks"])
    agreement = json.loads(bridge.new_document("Service Agreement"))
    assert "SERVICE AGREEMENT" in _layout_texts(agreement)[0]
    for template in catalog:
        built = json.loads(bridge.new_document(template["title"]))
        assert built["pages"]
    with pytest.raises(bridge.WebEditError, match="Unknown template"):
        bridge.new_document("no-such-template")

    style_names = {s["id"] for s in blank["metadata"]["styles"]}
    assert {"Normal", "Title", "Heading1", "Heading2", "Heading3"} <= style_names
    styled = json.loads(bridge.apply_edit("insert_text", "Heading"))
    styled = json.loads(bridge.apply_edit("set_paragraph_style", "Heading 3"))
    assert styled["pages"][0]["blocks"][0]["named_style"] == "Heading3"
    assert styled["selection"]["style"]["paragraph"]["style_name"] == "Heading 3"

    # Open every format the pure-Python core supports and report format/title.
    base_builder = DocumentBuilder.create()
    base_builder.paragraph("Shared open text")
    base_builder.paragraph("Second line")
    base = base_builder.build()
    from dataclasses import replace as dataclass_replace

    from solidwriting.formats.docx.write_docx import write_docm
    from solidwriting.formats.html import export_html
    from solidwriting.formats.markdown import export_markdown
    from solidwriting.formats.odt import write_fodt, write_odt, write_ott
    from solidwriting.formats.rtf import export_rtf
    from solidwriting.model.document import DocProperties

    titled = dataclass_replace(base, properties=DocProperties(title="Imported Title"))
    samples: list[tuple[str, bytes, str]] = [
        ("sample.docx", write_docx(titled).bytes, "docx"),
        ("sample.docm", write_docm(base).bytes, "docm"),
        ("sample.odt", write_odt(base).bytes, "odt"),
        ("sample.ott", write_ott(base).bytes, "ott"),
        ("sample.fodt", write_fodt(base).bytes, "fodt"),
        ("sample.rtf", export_rtf(base), "rtf"),
        ("sample.md", export_markdown(base), "md"),
        ("sample.html", export_html(base), "html"),
        ("sample.txt", b"Plain loaded text\nSecond line", "txt"),
    ]
    for filename, payload, expected_format in samples:
        opened = json.loads(bridge.open_bytes(filename, payload))
        meta = opened["metadata"]
        assert meta["filename"] == filename
        assert meta["format"] == expected_format
        assert meta["dirty"] is False and meta["can_undo"] is False
        assert "Shared open text" in " ".join(
            _layout_texts(opened)
        ) or "Plain loaded text" in " ".join(_layout_texts(opened))
    titled_opened = json.loads(bridge.open_bytes("sample.docx", write_docx(titled).bytes))
    assert titled_opened["metadata"]["title"] == "Imported Title"
    # Extensionless bytes are sniffed as a .docx payload.
    sniffed = json.loads(bridge.open_bytes("upload", write_docx(base).bytes))
    assert sniffed["metadata"]["format"] == "docx"


def test_web_bridge_title_filename_export_aliases_and_worker_protocol() -> None:
    bridge = _load_bridge()
    layout = json.loads(bridge.new_document("blank"))
    assert layout["metadata"]["dirty"] is False
    layout = json.loads(bridge.apply_edit("insert_text", "Document body"))
    assert layout["metadata"]["dirty"] is True
    layout = json.loads(bridge.apply_edit("set_title", "Quarterly Plan"))
    assert layout["metadata"]["title"] == "Quarterly Plan"
    assert layout["metadata"]["dirty"] is True
    layout = json.loads(bridge.apply_edit("set_filename", "quarterly.odt"))
    assert layout["metadata"]["filename"] == "quarterly.odt"
    assert layout["metadata"]["format"] == "odt"
    exported = bridge.export_bytes("docx")
    assert exported.startswith(b"PK\x03\x04")
    saved = json.loads(bridge.get_layout_json())
    assert saved["metadata"]["dirty"] is False
    assert saved["metadata"]["title"] == "Quarterly Plan"
    bridge.apply_edit("insert_text", "!")
    assert json.loads(bridge.get_layout_json())["metadata"]["dirty"] is True
    bridge.mark_saved()
    assert json.loads(bridge.get_layout_json())["metadata"]["dirty"] is False
    bridge.apply_edit("mark_saved")

    caps = json.loads(bridge.capabilities_json())
    for action in (
        "insert_text",
        "set_selection",
        "set_caret_pointer",
        "move_caret",
        "select_all",
        "toggle_strike",
        "toggle_subscript",
        "toggle_superscript",
        "set_font_family",
        "set_font_size",
        "set_text_color",
        "set_highlight",
        "set_paragraph_style",
        "set_line_spacing",
        "toggle_bullet_list",
        "toggle_numbered_list",
        "increase_indent",
        "decrease_indent",
        "insert_table",
        "insert_image",
        "insert_page_break",
        "insert_shape",
        "insert_equation",
        "find_next",
        "find_previous",
        "replace",
        "replace_all",
        "copy_selection",
        "cut_selection",
        "paste_text",
    ):
        assert action in caps["actions"]
    active_block_id = json.loads(bridge.get_layout_json())["pages"][0]["blocks"][0]["block_id"]
    json_action = json.loads(
        bridge.apply_edit_json(
            "set_selection",
            json.dumps(
                {
                    "anchor": {"block_id": active_block_id, "offset": 0},
                    "focus": {"block_id": active_block_id, "offset": 2},
                }
            ),
        )
    )
    assert json_action["selection"]["collapsed"] is False
    assert json_action["selection"]["text"] == "Do"
    with pytest.raises(bridge.WebEditError, match="Unknown block id"):
        bridge.apply_edit_json(
            "set_selection",
            json.dumps({"block_id": "__missing_block__", "offset": 0}),
        )
    assert {"docm", "odt", "ott", "fodt", "rtf", "md", "html", "txt", "pdf"} <= set(
        caps["export_formats"]
    )
    assert caps["templates"] == 30
    # Worker protocol and self-hosted security contract stay intact.
    worker_text = (WEB_ROOT / "worker.js").read_text(encoding="utf-8")
    for token in (
        "apply_edit_json",
        "templates_json()",
        "capabilities_json()",
        "get_metadata_json()",
        "clipboard",
        "normalizeEditValue",
        "bytesToBase64",
        "fetchVerified",
        "crypto.subtle.digest",
        "ASSET_MANIFEST_SHA256",
        "pdf_support()",
        "export-error",
        'EXPECTED_PYODIDE_VERSION = "314.0.8"',
        "deps=False",
    ):
        assert token in worker_text
    assert "importScripts" not in worker_text
    assert "eval(" not in worker_text
    assert "https://cdn" not in worker_text
    node = shutil.which("node")
    if node is not None:
        completed = subprocess.run(
            [node, "--check", str(WEB_ROOT / "worker.js")],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert completed.returncode == 0, completed.stderr


def test_web_bridge_set_link_edit_actions_and_worker_queue_contract() -> None:
    bridge = _load_bridge()
    capabilities = json.loads(bridge.capabilities_json())
    for action in (
        "insert_line_break",
        "insert_shape",
        "insert_equation",
        "insert_symbol",
        "insert_text_box",
        "set_link",
        "clear_formatting",
        "set_paragraph_spacing",
        "change_list_level",
    ):
        assert action in capabilities["actions"]

    layout = json.loads(bridge.new_document("blank"))
    layout = json.loads(bridge.apply_edit("insert_text", "Example site"))
    block_id = layout["pages"][0]["blocks"][0]["block_id"]
    bridge.apply_edit("set_selection", {"block_id": block_id, "offset": 0, "focus_offset": 7})
    linked = json.loads(bridge.apply_edit("set_link", {"url": "https://example.com"}))
    link_styles = [
        fragment.get("style", {})
        for line in linked["pages"][0]["blocks"][0]["lines"]
        for fragment in line.get("fragments", [])
    ]
    assert any(style.get("link") == "https://example.com" for style in link_styles)

    with pytest.raises(bridge.WebEditError, match="Link URL"):
        bridge.apply_edit("set_link", {"url": "javascript:alert(1)"})

    bridge.apply_edit("set_selection", {"block_id": block_id, "offset": 0, "focus_offset": 7})
    unlinked = json.loads(bridge.apply_edit("set_link", {"remove": True}))
    unlinked_styles = [
        fragment.get("style", {})
        for line in unlinked["pages"][0]["blocks"][0]["lines"]
        for fragment in line.get("fragments", [])
    ]
    assert all(not style.get("link") for style in unlinked_styles)

    bridge.new_document("blank")
    with pytest.raises(bridge.WebEditError, match="Select text"):
        bridge.apply_edit("set_link", {"url": "https://example.com"})

    worker_text = (WEB_ROOT / "worker.js").read_text(encoding="utf-8")
    for token in (
        "let booted = false;",
        "let messageChain = Promise.resolve();",
        "function requestIdOf(msg)",
        "pendingMessages.splice(0)",
    ):
        assert token in worker_text, token
