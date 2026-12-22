# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
# ruff: noqa: E501 - embedded Node/JS probes keep one line per scenario.
"""Web edition UI parity, accessibility, theme token, renderer and shell tests."""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[1]
WEB_ROOT = REPO_ROOT / "solidwriting-web"
STAGE_SCRIPT = REPO_ROOT / "packaging" / "web" / "stage_pyodide.py"
FORBIDDEN_DEFERRED = (
    "mail merge",
    "mailings",
    "citations",
    "bibliography",
    "read aloud",
    "accessibility checker",
)


def _load_module(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _node() -> str:
    node = shutil.which("node")
    assert node is not None, "Node.js is required for web UI tests"
    return node


def _run_node(tmp_path: Path, name: str, script: str) -> dict[str, object]:
    script_path = tmp_path / f"{name}.js"
    script_path.write_text(script, encoding="utf-8")
    completed = subprocess.run(
        [_node(), str(script_path)],
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr + "\n" + completed.stdout
    return json.loads(completed.stdout.strip().splitlines()[-1])


def _sri(data: bytes) -> str:
    return "sha384-" + base64.b64encode(hashlib.sha384(data).digest()).decode("ascii")


class _ShellParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ids: set[str] = set()
        self.labels_for: set[str] = set()
        self.symbols: set[str] = set()
        self.uses: set[str] = set()
        self.buttons: list[dict[str, object]] = []
        self.fields: list[dict[str, object]] = []
        self.dialogs: list[dict[str, object]] = []
        self.tabs: list[dict[str, object]] = []
        self.tabpanels = 0
        self.tablists = 0
        self._button_stack: list[dict[str, object]] = []

    def handle_starttag(self, tag: str, attrs_list: list[tuple[str, str | None]]) -> None:
        attrs = {key: (value if value is not None else "") for key, value in attrs_list}
        if "id" in attrs and attrs["id"]:
            self.ids.add(attrs["id"])
        if tag == "label" and attrs.get("for"):
            self.labels_for.add(attrs["for"])
        if tag == "symbol" and attrs.get("id"):
            self.symbols.add(attrs["id"])
        if tag == "use":
            href = attrs.get("href", "")
            if href.startswith("#"):
                self.uses.add(href[1:])
        if tag == "button":
            frame: dict[str, object] = {"attrs": attrs, "text": []}
            self._button_stack.append(frame)
        if tag in ("input", "select", "textarea"):
            self.fields.append({"tag": tag, "attrs": attrs})
        role = attrs.get("role", "")
        if role == "dialog":
            self.dialogs.append(attrs)
        if role == "tab":
            self.tabs.append(attrs)
        if role == "tabpanel":
            self.tabpanels += 1
        if role == "tablist":
            self.tablists += 1

    def handle_data(self, data: str) -> None:
        for frame in self._button_stack:
            text = frame["text"]
            if isinstance(text, list):
                text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "button" and self._button_stack:
            frame = self._button_stack.pop()
            self.buttons.append(frame)


def _parse_shell() -> _ShellParser:
    parser = _ShellParser()
    parser.feed((WEB_ROOT / "index.html").read_text(encoding="utf-8"))
    return parser


def _css_theme_blocks() -> dict[str, dict[str, str]]:
    css = (WEB_ROOT / "src" / "styles.css").read_text(encoding="utf-8")
    blocks: dict[str, dict[str, str]] = {}
    for match in re.finditer(r'\[data-theme="([a-z_]+)"\]\s*\{([^}]*)\}', css):
        name = match.group(1)
        if name in blocks:
            continue
        variables: dict[str, str] = {}
        for var, value in re.findall(r"(--sw-[a-z0-9-]+)\s*:\s*([^;]+);", match.group(2)):
            variables[var.strip()] = value.strip()
        blocks[name] = variables
    return blocks


def test_web_ui_shell_sri_accessibility_and_theme_tokens() -> None:
    from solidwriting.ui.native_theme import contrast_ratio

    index_text = (WEB_ROOT / "index.html").read_text(encoding="utf-8")
    app_text = (WEB_ROOT / "src" / "app.js").read_text(encoding="utf-8")
    css_text = (WEB_ROOT / "src" / "styles.css").read_text(encoding="utf-8")
    templates_text = (WEB_ROOT / "src" / "templates.js").read_text(encoding="utf-8")

    assert "<style" not in index_text.lower()
    assert "style=" not in index_text.lower()
    assert not re.search(r"<script\b[^>]*>\s*[^<\s]", index_text, re.IGNORECASE)
    assert "cdn.jsdelivr.net" not in index_text
    assert "https://cdn" not in index_text

    for script in ("templates.js", "settings.js", "core.js", "renderer.js", "app.js"):
        assert re.search(
            rf'<script\b(?=[^>]*\bdefer\b)(?=[^>]*\bsrc="\./src/{re.escape(script)}")',
            index_text,
        )
    assert 'href="./src/styles.css"' in index_text

    for rel in (
        "src/styles.css",
        "src/templates.js",
        "src/settings.js",
        "src/core.js",
        "src/renderer.js",
        "src/app.js",
    ):
        digest = _sri((WEB_ROOT / rel).read_bytes())
        assert f'integrity="{digest}"' in index_text, f"stale or missing SRI for {rel}"

    combined = "\n".join(
        [
            index_text,
            app_text,
            templates_text,
            (WEB_ROOT / "src" / "core.js").read_text(encoding="utf-8"),
            (WEB_ROOT / "src" / "settings.js").read_text(encoding="utf-8"),
        ]
    ).lower()
    for phrase in FORBIDDEN_DEFERRED:
        assert phrase not in combined, f"deferred feature exposed: {phrase}"

    parser = _parse_shell()
    # Every button exposes an accessible name, and disabled buttons explain why.
    for frame in parser.buttons:
        attrs = frame["attrs"]
        assert isinstance(attrs, dict)
        text = re.sub(r"\s+", " ", "".join(frame["text"])).strip()  # type: ignore[arg-type]
        name = str(attrs.get("aria-label") or attrs.get("title") or text)
        assert name.strip(), f"button without accessible name: {attrs}"
        if "disabled" in attrs:
            assert str(attrs.get("title", "")).strip(), f"disabled button without reason: {attrs}"

    for field in parser.fields:
        attrs = field["attrs"]
        assert isinstance(attrs, dict)
        if "hidden" in attrs or attrs.get("type") == "hidden":
            continue
        field_id = str(attrs.get("id", ""))
        labelled = bool(
            attrs.get("aria-label")
            or attrs.get("aria-labelledby")
            or (field_id and field_id in parser.labels_for)
        )
        assert labelled, f"form control missing accessible label: {field}"

    assert len(parser.dialogs) >= 6
    for attrs in parser.dialogs:
        if attrs.get("aria-modal") == "true":
            assert attrs.get("aria-labelledby") or attrs.get("aria-label"), attrs
    for modal_id in ("startModal", "settingsModal", "aboutModal", "commandModal", "wordCountModal"):
        assert modal_id in parser.ids
    assert len(parser.tabs) >= 15
    assert parser.tabpanels >= 10
    assert parser.tablists >= 3

    assert not (parser.uses - parser.symbols), f"missing SVG symbols: {parser.uses - parser.symbols}"

    for required_text in (
        "Home",
        "Insert",
        "Draw",
        "Design",
        "Layout",
        "References",
        "Review",
        "View",
        "Help",
        "File",
        "Clipboard",
        "Font",
        "Paragraph",
        "Styles",
        "Editing",
        "Pages",
        "Tables",
        "Illustrations",
        "Workspace Theme",
        "Options",
        "Recover Drafts",
    ):
        assert required_text in index_text

    # All command buttons in the shell are wired to a registered command.
    html_commands = set(re.findall(r'data-command="([^"]+)"', index_text))
    registered = set(re.findall(r'registerCommand\("([^"]+)"', app_text))
    assert html_commands <= registered, sorted(html_commands - registered)
    assert not (registered - html_commands), sorted(registered - html_commands)

    # Every element id looked up in app.js exists in the shell.
    app_ids = set(re.findall(r'\$\("([^"]+)"\)', app_text))
    assert not (app_ids - parser.ids), sorted(app_ids - parser.ids)

    # The paused web edition keeps its own five-palette stylesheet until web work resumes;
    # desktop themes moved to the seven SolidWriting palettes independently.
    blocks = _css_theme_blocks()
    assert tuple(blocks.keys()) == (
        "light",
        "dark",
        "warm_paper",
        "slate",
        "high_contrast",
    )
    token_vars = (
        "--sw-window",
        "--sw-card",
        "--sw-subtle",
        "--sw-rail",
        "--sw-hover",
        "--sw-border",
        "--sw-border-strong",
        "--sw-ink",
        "--sw-ink-secondary",
        "--sw-ink-muted",
        "--sw-disabled-ink",
        "--sw-placeholder",
        "--sw-accent",
        "--sw-accent-hover",
        "--sw-accent-ink",
        "--sw-accent-disabled-ink",
        "--sw-accent-subtle",
        "--sw-accent-text",
        "--sw-focus-ring",
        "--sw-danger-ink",
        "--sw-danger-fill",
        "--sw-success-fill",
        "--sw-success-ink",
        "--sw-selection-fill",
        "--sw-selection-ink",
        "--sw-canvas",
    )
    for theme, block in blocks.items():
        missing = [var for var in token_vars if var not in block]
        assert not missing, (theme, missing)
        assert "--sw-page-selection" in block
        assert "--sw-page-caret" in block
        # Pairwise sanity checks for the key reading surfaces in CSS.
        for fg, bg, minimum in (
            ("--sw-ink", "--sw-window", 4.5),
            ("--sw-ink", "--sw-card", 4.5),
            ("--sw-ink", "--sw-rail", 4.5),
            ("--sw-accent-ink", "--sw-accent", 4.5),
            ("--sw-accent-text", "--sw-accent-subtle", 4.5),
            ("--sw-selection-ink", "--sw-selection-fill", 4.5),
            ("--sw-focus-ring", "--sw-card", 3.0),
        ):
            assert contrast_ratio(block[fg], block[bg]) >= minimum, (theme, fg, bg)

    # Responsive mobile layout contracts: bottom sheets, safe areas, 44px touch targets.
    assert "env(safe-area-inset-bottom)" in css_text
    assert "env(safe-area-inset-top)" in css_text
    assert "min-height: 44px" in css_text
    assert "@media (max-width: 720px)" in css_text
    assert "prefers-reduced-motion" in css_text
    assert "word-break" in css_text or "overflow-wrap: anywhere" in css_text


def test_web_ui_templates_core_and_settings_with_node(tmp_path: Path) -> None:
    bridge = _load_module("solidwriting_web_ui_bridge", WEB_ROOT / "bridge.py")
    bridge.new_document("blank")
    bridge.apply_edit("insert_text", "Hello WebAssembly alpha beta alpha")
    layout_probe = json.loads(bridge.get_layout_json())
    block_id = layout_probe["pages"][0]["blocks"][0]["block_id"]
    bridge.apply_edit(
        "set_selection", {"block_id": block_id, "offset": 0, "focus_offset": 5}
    )
    bridge.apply_edit("find", "alpha")
    bridge.apply_edit("set_highlight", "#fff59d")
    layout = json.loads(bridge.get_layout_json())
    layout_path = tmp_path / "layout.json"
    layout_path.write_text(json.dumps(layout), encoding="utf-8")

    script = f"""
const fs = require("fs");
const core = require({json.dumps(str(WEB_ROOT / "src" / "core.js"))});
const settings = require({json.dumps(str(WEB_ROOT / "src" / "settings.js"))});
const templates = require({json.dumps(str(WEB_ROOT / "src" / "templates.js"))});
const layout = JSON.parse(fs.readFileSync({json.dumps(str(layout_path))}, "utf8"));
const normalized = core.normalizeLayout(layout);
const found = normalized.find;
const storage = {{ data: {{}}, setItem(k, v) {{ this.data[k] = v; }}, getItem(k) {{ return this.data[k] || null; }} }};
const defaultsMotion = settings.defaultSettings(true);
const saved = settings.saveSettings(
  {{
    theme: "slate",
    animations: false,
    smoothZoom: false,
    caretBlink: true,
    caretGlide: false,
    autosave: false,
    showStatusBar: false,
    ribbonDensity: "compact",
  }},
  storage,
);
const loaded = settings.loadSettings(storage, false);
const corruptStorage = {{ getItem() {{ return "{{broken"; }}, setItem() {{}} }};
const corrupt = settings.loadSettings(corruptStorage, true);
const failingStorage = {{ setItem() {{ throw new Error("quota"); }}, getItem() {{ return null; }} }};
const failedSave = settings.saveSettings({{ theme: "light" }}, failingStorage);
const catalog = templates.TEMPLATES;
const invoiceMatches = templates.filterTemplates(catalog, "invoice");
const noMatches = templates.filterTemplates(catalog, "zzzz-no-match");
const preview = templates.homePreview(catalog, "");
const fromBackend = templates.normalizeCatalog([{{ id: "letter", title: "Business Letter" }}, "memo"]);
const hit = core.hitTestLayout(normalized, 0, 200, 110);
const out = {{
  stats: normalized.stats,
  document: normalized.document,
  capsActions: normalized.capabilities.actions,
  capsFormats: normalized.capabilities.formats,
  find: {{
    query: found.query,
    count: found.count,
    current: found.current,
    rects: found.rects.length,
    currentRects: found.currentRects.length,
  }},
  caret: normalized.caret,
  selectionRects: normalized.selectionRects,
  selectedText: core.selectedTextFromLayout(layout, normalized),
  hit: hit ? {{ blockId: hit.blockId, offset: hit.offset }} : null,
  zoomClamp: [core.clampZoomPct(-5), core.clampZoomPct(46), core.clampZoomPct(999)],
  defaultsMotion,
  defaultsStandard: settings.defaultSettings(false),
  saved,
  loaded,
  corrupt,
  failedSave,
  themeIds: settings.THEME_IDS,
  templateCount: catalog.length,
  invoiceMatches: invoiceMatches.map((t) => t.id),
  noMatches: noMatches.length,
  previewCount: preview.length,
  fromBackend: fromBackend.map((t) => [t.id, t.title, t.preview]),
}};
console.log(JSON.stringify(out));
"""
    result = _run_node(tmp_path, "core_probe", script)
    assert result["stats"] == {
        "words": 5,
        "chars": layout["stats"]["chars"],
        "pages": 1,
        "blocks": 1,
    }
    document = result["document"]
    assert isinstance(document, dict)
    assert document["title"] == "Untitled"
    assert document["filename"] == "Untitled.docx"
    assert document["dirty"] is True
    assert document["canUndo"] is True
    assert document["canRedo"] is False
    assert "set_caret_pointer" in result["capsActions"]  # type: ignore[operator]
    assert "move_caret" in result["capsActions"]  # type: ignore[operator]
    assert {"docm", "txt", "pdf", "docx"} <= set(result["capsFormats"])  # type: ignore[arg-type]
    find = result["find"]
    assert isinstance(find, dict)
    assert find["query"] == "alpha"
    assert find["count"] == 2
    assert find["current"] == 0
    assert find["rects"] == 2
    assert find["currentRects"] == 1
    caret = result["caret"]
    assert isinstance(caret, dict)
    assert caret["pageIndex"] == 0
    assert caret["height"] > 0
    selection_rects = result["selectionRects"]
    assert isinstance(selection_rects, list) and len(selection_rects) == 1
    assert result["selectedText"] == "Hello"
    hit = result["hit"]
    assert isinstance(hit, dict) and hit["blockId"] == block_id
    assert result["zoomClamp"] == [25, 46, 250]
    assert result["defaultsMotion"]["animations"] is False  # type: ignore[index]
    assert result["defaultsMotion"]["smoothZoom"] is False  # type: ignore[index]
    assert result["defaultsStandard"]["animations"] is True  # type: ignore[index]
    assert result["saved"] is True
    loaded = result["loaded"]
    assert isinstance(loaded, dict)
    assert loaded["theme"] == "slate"
    assert loaded["animations"] is False
    assert loaded["ribbonDensity"] == "compact"
    assert result["corrupt"]["theme"] == "light"
    assert result["corrupt"]["animations"] is False  # reduced motion default
    assert result["failedSave"] is False
    assert result["themeIds"] == ["light", "dark", "warm_paper", "slate", "high_contrast"]
    assert result["templateCount"] == 30
    assert result["invoiceMatches"] == ["invoice"]
    assert result["noMatches"] == 0
    assert result["previewCount"] == 15
    from_backend = result["fromBackend"]
    assert isinstance(from_backend, list)
    assert from_backend[0] == ["letter", "Business Letter", "letter"]
    assert from_backend[1][0] == "memo"

    # The JS fallback catalog mirrors the desktop 30 starter templates.
    start_text = (REPO_ROOT / "solidwriting" / "ui" / "start_screen.py").read_text(
        encoding="utf-8"
    )
    desktop = re.findall(
        r'^\s*_T\("([^"]+)",\s*"([^"]+)",\s*"([^"]+)"\),', start_text, re.MULTILINE
    )
    assert len(desktop) == 30
    templates_text = (WEB_ROOT / "src" / "templates.js").read_text(encoding="utf-8")
    compact_templates = re.sub(r"\s+", " ", templates_text)
    for tpl_id, title, description in desktop:
        assert (
            f'id: "{tpl_id}", title: "{title}", description: "{description}"'
            in compact_templates
        )


def test_web_ui_renderer_handles_all_blocks_overlays_and_data_urls_with_node(
    tmp_path: Path,
) -> None:
    layout = {
        "pages": [
            {
                "number": 1,
                "index": 0,
                "width": 600,
                "height": 800,
                "background": "#ffffff",
                "header": [
                    {
                        "kind": "paragraph",
                        "block_id": "h1",
                        "x": 50,
                        "y": 20,
                        "text": "Header",
                        "lines": [
                            {
                                "y": 0,
                                "height": 16,
                                "ascent": 12,
                                "descent": 4,
                                "fragments": [
                                    {
                                        "text": "Header",
                                        "x": 0,
                                        "width": 40,
                                        "style": {"font": "Arial", "size": 12, "color": "#111111"},
                                    }
                                ],
                            }
                        ],
                    }
                ],
                "footer": [
                    {
                        "kind": "paragraph",
                        "block_id": "f1",
                        "x": 50,
                        "y": 760,
                        "text": "Footer",
                        "lines": [
                            {
                                "y": 0,
                                "height": 16,
                                "ascent": 12,
                                "descent": 4,
                                "fragments": [
                                    {
                                        "text": "Footer",
                                        "x": 0,
                                        "width": 40,
                                        "style": {"font": "Arial", "size": 12, "color": "#111111"},
                                    }
                                ],
                            }
                        ],
                    }
                ],
                "blocks": [
                    {
                        "kind": "paragraph",
                        "block_id": "p1",
                        "x": 50,
                        "y": 60,
                        "text": "Hello world",
                        "lines": [
                            {
                                "y": 0,
                                "height": 20,
                                "ascent": 15,
                                "descent": 5,
                                "fragments": [
                                    {
                                        "text": "Hello",
                                        "x": 0,
                                        "width": 40,
                                        "style": {
                                            "font": "Arial",
                                            "size": 14,
                                            "bold": True,
                                            "color": "#111111",
                                            "highlight": "#ffee00",
                                            "letter_spacing": 1,
                                            "caps": True,
                                        },
                                        "rtl": False,
                                        "word_spacing": 2,
                                    },
                                    {
                                        "text": " ",
                                        "x": 40,
                                        "width": 5,
                                        "style": {"font": "Arial", "size": 14, "color": "#111111"},
                                    },
                                    {
                                        "text": "\ufffc",
                                        "x": 45,
                                        "width": 20,
                                        "inline_image": {
                                            "src": "sw-inline",
                                            "data_url": "data:image/png;base64,AAAA",
                                            "width": 20,
                                            "height": 20,
                                        },
                                    },
                                    {
                                        "text": "x",
                                        "x": 65,
                                        "width": 10,
                                        "equation": {
                                            "width": 10,
                                            "ascent": 10,
                                            "descent": 2,
                                            "glyphs": [
                                                {
                                                    "x": 0,
                                                    "y": 0,
                                                    "text": "x",
                                                    "size": 14,
                                                    "italic": True,
                                                    "bold": False,
                                                    "scaleX": 1,
                                                }
                                            ],
                                            "rules": [{"x": 0, "y": 0, "w": 10, "h": 1}],
                                            "color": "#111111",
                                        },
                                    },
                                    {
                                        "text": " world",
                                        "x": 75,
                                        "width": 50,
                                        "style": {
                                            "font": "Arial",
                                            "size": 14,
                                            "color": "#111111",
                                            "strike": True,
                                            "double_strike": True,
                                            "underline": True,
                                            "underline_style": "wave",
                                            "underline_color": "#111111",
                                            "underline_thickness": 1,
                                            "underline_offset": 0,
                                            "v_shift": 0,
                                            "width_scale": 1,
                                        },
                                    },
                                ],
                            }
                        ],
                    },
                    {
                        "kind": "image",
                        "block_id": "img-missing",
                        "x": 500,
                        "y": 60,
                        "width": 80,
                        "height": 40,
                        "src": "sw-missing",
                        "data_url": None,
                    },
                    {
                        "kind": "image",
                        "block_id": "img-data",
                        "x": 50,
                        "y": 120,
                        "width": 80,
                        "height": 40,
                        "src": "sw-data",
                        "data_url": "data:image/png;base64,BBBB",
                        "rotation": 12,
                        "crop": {"left": 0.1, "top": 0.1, "right": 0.1, "bottom": 0.1},
                    },
                    {
                        "kind": "shape",
                        "block_id": "shape-1",
                        "x": 50,
                        "y": 180,
                        "preset": "roundRect",
                        "width": 120,
                        "height": 50,
                        "rotation": 0,
                        "fill": "#ff0000",
                        "stroke": {"color": "#000000", "width": 1, "dash": [3, 3]},
                        "fill_image_src": "sw-fill",
                        "fill_image_url": "data:image/png;base64,CCCC",
                        "fill_image_stretch": True,
                        "children": [
                            {
                                "x": 5,
                                "y": 5,
                                "shape": {
                                    "preset": "ellipse",
                                    "width": 12,
                                    "height": 12,
                                    "fill": "#00ff00",
                                },
                            }
                        ],
                        "text": {
                            "offset_x": 4,
                            "offset_y": 4,
                            "overflow": False,
                            "blocks": [
                                {
                                    "kind": "paragraph",
                                    "block_id": "shape-p",
                                    "x": 0,
                                    "y": 0,
                                    "text": "Label",
                                    "lines": [
                                        {
                                            "y": 0,
                                            "height": 16,
                                            "ascent": 12,
                                            "descent": 4,
                                            "fragments": [
                                                {
                                                    "text": "Label",
                                                    "x": 0,
                                                    "width": 30,
                                                    "style": {
                                                        "font": "Arial",
                                                        "size": 12,
                                                        "color": "#000000",
                                                    },
                                                }
                                            ],
                                        }
                                    ],
                                }
                            ],
                        },
                    },
                    {
                        "kind": "shape",
                        "block_id": "shape-plain",
                        "x": 200,
                        "y": 180,
                        "preset": "triangle",
                        "width": 40,
                        "height": 40,
                        "rotation": 0,
                        "fill": "#ff0000",
                        "stroke": {"color": "#00ff00", "width": 2},
                    },
                    {
                        "kind": "table",
                        "block_id": "table-1",
                        "x": 50,
                        "y": 260,
                        "width": 200,
                        "height": 60,
                        "col_widths": [100, 100],
                        "rows": [
                            {
                                "y": 0,
                                "height": 30,
                                "cells": [
                                    {
                                        "x": 50,
                                        "y": 260,
                                        "width": 100,
                                        "height": 30,
                                        "shading": "#eef4ff",
                                        "borders": {
                                            "top": {"color": "#000000", "width": 1, "style": "single"},
                                            "bottom": {"color": "#000000", "width": 1, "style": "double"},
                                            "left": {"color": "#000000", "width": 1, "style": "dotted"},
                                            "right": {"color": "#000000", "width": 1, "style": "dashed"},
                                        },
                                        "content_clip": {
                                            "x": 50,
                                            "y": 260,
                                            "width": 100,
                                            "height": 30,
                                        },
                                        "blocks": [
                                            {
                                                "kind": "paragraph",
                                                "block_id": "cell-p",
                                                "x": 50,
                                                "y": 260,
                                                "text": "Cell",
                                                "lines": [
                                                    {
                                                        "y": 0,
                                                        "height": 16,
                                                        "ascent": 12,
                                                        "descent": 4,
                                                        "fragments": [
                                                            {
                                                                "text": "Cell",
                                                                "x": 0,
                                                                "width": 25,
                                                                "style": {
                                                                    "font": "Arial",
                                                                    "size": 12,
                                                                    "color": "#000000",
                                                                },
                                                            }
                                                        ],
                                                    }
                                                ],
                                            }
                                        ],
                                        "text": "Cell",
                                    }
                                ],
                            }
                        ],
                    },
                    {
                        "kind": "equation",
                        "block_id": "eq-1",
                        "x": 50,
                        "y": 340,
                        "width": 40,
                        "height": 20,
                        "baseline": 14,
                        "box": {
                            "width": 40,
                            "ascent": 14,
                            "descent": 4,
                            "glyphs": [
                                {
                                    "x": 0,
                                    "y": 0,
                                    "text": "E",
                                    "size": 16,
                                    "italic": False,
                                    "bold": True,
                                    "scaleX": 1.2,
                                }
                            ],
                            "rules": [{"x": 0, "y": 0, "w": 20, "h": 1}],
                        },
                    },
                    {
                        "kind": "custom",
                        "block_id": "custom-1",
                        "x": 50,
                        "y": 380,
                        "width": 120,
                        "height": 30,
                        "custom_type": "contentControl",
                    },
                    {
                        "kind": "future-block",
                        "block_id": "future-1",
                        "x": 50,
                        "y": 420,
                        "width": 120,
                        "height": 30,
                    },
                ],
            },
            {
                "number": 2,
                "index": 1,
                "width": 600,
                "height": 800,
                "background": "#fafafa",
                "blocks": [],
            },
        ],
        "images": {},
        "selection_rects": [{"page_index": 0, "x": 50, "y": 60, "width": 45, "height": 20}],
        "caret": {"page_index": 0, "x": 95, "y": 60, "height": 20},
        "find": {
            "query": "hello",
            "matches": 1,
            "active_index": 0,
            "items": [
                {"index": 0, "rects": [{"page_index": 0, "x": 50, "y": 60, "width": 40, "height": 20}]}
            ],
            "active": {
                "index": 0,
                "rects": [{"page_index": 0, "x": 50, "y": 60, "width": 40, "height": 20}],
            },
        },
    }
    layout_path = tmp_path / "render-layout.json"
    layout_path.write_text(json.dumps(layout), encoding="utf-8")
    script = f"""
const fs = require("fs");
const renderer = require({json.dumps(str(WEB_ROOT / "src" / "renderer.js"))});
const layout = JSON.parse(fs.readFileSync({json.dumps(str(layout_path))}, "utf8"));
function makeCtx(ops) {{
  const ctx = {{
    fillStyle: "", strokeStyle: "", lineWidth: 1, font: "", textBaseline: "alphabetic",
    textAlign: "left", direction: "ltr", letterSpacing: "0px",
    setTransform() {{}}, save() {{}}, restore() {{}}, translate() {{}}, rotate() {{}}, scale() {{}},
    beginPath() {{}}, closePath() {{}}, moveTo() {{}}, lineTo() {{}}, rect() {{}}, clip() {{}},
    ellipse() {{}}, bezierCurveTo() {{}}, roundRect() {{}}, setLineDash() {{}},
    measureText(t) {{ return {{ width: String(t).length * 7 }}; }},
    fillRect(...a) {{ ops.push({{ op: "fillRect", a, style: this.fillStyle }}); }},
    strokeRect(...a) {{ ops.push({{ op: "strokeRect", a, style: this.strokeStyle }}); }},
    fillText(t, x, y, m) {{
      ops.push({{ op: "fillText", text: String(t), x, y, font: this.font, style: this.fillStyle, max: m }});
    }},
    drawImage(...a) {{ ops.push({{ op: "drawImage", argc: a.length }}); }},
    fill() {{ ops.push({{ op: "fill", style: this.fillStyle }}); }},
    stroke() {{ ops.push({{ op: "stroke", style: this.strokeStyle }}); }},
  }};
  return ctx;
}}
function makeDoc() {{
  const contexts = [];
  const canvases = [];
  const doc = {{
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
  return {{ doc, contexts, canvases }};
}}
(async () => {{
  const loaderCalls = [];
  const loader = async (src, url) => {{
    loaderCalls.push([src, url]);
    return {{ naturalWidth: 20, naturalHeight: 10, width: 20, height: 10, src, url }};
  }};
  const first = makeDoc();
  const container = {{
    innerHTML: "",
    ownerDocument: first.doc,
    children: [],
    appendChild(c) {{
      this.children.push(c);
    }},
  }};
  const result = await renderer.renderLayoutToContainer(container, layout, {{
    zoom: 1, dpr: 1, document: first.doc, window: {{ devicePixelRatio: 1 }},
    imageLoader: loader,
    selectionColor: "rgba(1, 2, 3, 0.3)", caretColor: "#123456", findActiveColor: "rgba(4, 5, 6, 0.7)",
  }});
  const ops = first.contexts.flatMap((c) => c.ops);
  const second = makeDoc();
  const container2 = {{
    innerHTML: "",
    ownerDocument: second.doc,
    children: [],
    appendChild(c) {{
      this.children.push(c);
    }},
  }};
  await renderer.renderLayoutToContainer(container2, layout, {{
    zoom: 1, dpr: 1, document: second.doc, window: {{ devicePixelRatio: 1 }},
    imageLoader: loader, overlays: false,
    selectionColor: "rgba(1, 2, 3, 0.3)", caretColor: "#123456", findActiveColor: "rgba(4, 5, 6, 0.7)",
  }});
  const opsNoOverlay = second.contexts.flatMap((c) => c.ops);
  console.log(JSON.stringify({{
    pages: result.pages,
    canvasCount: first.canvases.length,
    canvasSizes: first.canvases.map((c) => [c.width, c.height, c.style.width, c.style.height]),
    loaderKeys: loaderCalls.map((x) => x[0]),
    textOps: ops.filter((o) => o.op === "fillText").map((o) => [o.text, o.font, o.style]),
    fillRects: ops.filter((o) => o.op === "fillRect").map((o) => [o.style, o.a]),
    fills: ops.filter((o) => o.op === "fill").map((o) => o.style),
    strokes: ops.filter((o) => o.op === "stroke").map((o) => o.style),
    drawImages: ops.filter((o) => o.op === "drawImage").length,
    overlaysOffSelection: opsNoOverlay.some((o) => o.op === "fillRect" && o.style === "rgba(1, 2, 3, 0.3)"),
    overlaysOffCaret: opsNoOverlay.some((o) => o.op === "fillRect" && o.style === "#123456"),
    overlaysOffFind: opsNoOverlay.some((o) => o.op === "fillRect" && o.style === "rgba(4, 5, 6, 0.7)"),
  }}));
}})().catch((err) => {{ console.error(err); process.exit(1); }});
"""
    result = _run_node(tmp_path, "renderer_probe", script)
    assert result["pages"] == 2
    assert result["canvasCount"] == 2
    assert result["canvasSizes"] == [[600, 800, "600px", "800px"], [600, 800, "600px", "800px"]]
    loader_keys = set(result["loaderKeys"])  # type: ignore[arg-type]
    assert {"sw-inline", "sw-data", "sw-fill"} <= loader_keys
    texts = result["textOps"]
    assert isinstance(texts, list)
    text_values = [item[0] for item in texts]
    fonts = [item[1] for item in texts]
    assert "HELLO" in text_values  # caps rendered upper-case
    assert any("Header" in t for t in text_values)
    assert any("Footer" in t for t in text_values)
    assert any("Label" in t for t in text_values)
    assert any("Cell" in t for t in text_values)
    assert any("E" == t for t in text_values)
    assert any("STIX Two Math" in f for f in fonts)
    fill_rects = result["fillRects"]
    assert isinstance(fill_rects, list)
    styles = [item[0] for item in fill_rects]
    assert "rgba(1, 2, 3, 0.3)" in styles
    assert "#123456" in styles
    assert "rgba(4, 5, 6, 0.7)" in styles
    assert any("250, 204, 21" in str(style) for style in styles)
    assert "#eef2f7" in styles  # missing image placeholder
    assert "#ffee00" in styles  # highlight fill
    assert result["drawImages"] >= 3
    fills = result["fills"]
    assert "#ff0000" in fills and "#00ff00" in fills
    assert result["overlaysOffSelection"] is False
    assert result["overlaysOffCaret"] is False
    assert result["overlaysOffFind"] is False


def test_web_ui_app_contract_stage_assets_and_mobile_controls() -> None:
    app_text = (WEB_ROOT / "src" / "app.js").read_text(encoding="utf-8")
    index_text = (WEB_ROOT / "index.html").read_text(encoding="utf-8")
    css_text = (WEB_ROOT / "src" / "styles.css").read_text(encoding="utf-8")
    for action in (
        "insert_text",
        "insert_paragraph",
        "delete_backward",
        "delete_forward",
        "set_caret_pointer",
        "move_caret",
        "select_all",
        "toggle_bold",
        "toggle_italic",
        "toggle_underline",
        "toggle_strike",
        "toggle_subscript",
        "toggle_superscript",
        "set_font_family",
        "set_font_size",
        "set_text_color",
        "set_highlight",
        "set_paragraph_style",
        "set_align",
        "set_line_spacing",
        "toggle_bullet_list",
        "toggle_numbered_list",
        "increase_indent",
        "decrease_indent",
        "insert_table",
        "insert_image",
        "insert_page_break",
        "undo",
        "redo",
        "find",
        "find_next",
        "find_previous",
        "replace",
        "replace_all",
        "copy_selection",
        "cut_selection",
        "paste_text",
        "paste_html",
        "set_title",
    ):
        assert f'"{action}"' in app_text, f"missing bridge action wiring: {action}"
    assert 'new Worker("worker.js", { type: "module" })' in app_text
    assert "requestAnimationFrame" in app_text
    assert "matchMedia" in app_text
    assert "navigator.clipboard" in app_text
    assert "showOpenFilePicker" in app_text and "showSaveFilePicker" in app_text
    assert "dragover" in app_text and "contextmenu" in app_text
    assert "setPointerCapture" in app_text
    assert "trapFocus" in app_text
    assert "prefers-reduced-motion" in app_text or "prefersReducedMotion" in app_text
    assert "localStorage" in app_text or "getStorage" in app_text
    assert "solidwriting-web-drafts-v1" in app_text
    assert "solidwriting-web-settings-v1" in (WEB_ROOT / "src" / "settings.js").read_text(
        encoding="utf-8"
    )
    assert "eval(" not in app_text
    assert "new Function" not in app_text
    assert "innerHTML" not in app_text
    assert "pdfCapability" in app_text
    assert "export-error" in app_text
    assert 'id="exportPdfBtn"' in index_text

    assert "data-export=\"docm\"" in index_text
    assert "data-export=\"txt\"" in index_text
    assert "data-export=\"pdf\"" in index_text

    # Mobile touch-target and dialog-sheet rules.
    assert ".modal.modal-settings" in css_text
    assert "height: 100dvh" in css_text
    assert "min-height: 44px" in css_text
    assert ".sheet-grip" in css_text
    assert "touch-action" in css_text
    assert "overflow-wrap: anywhere" in css_text

    stage = _load_module("solidwriting_web_ui_stage", STAGE_SCRIPT)
    src_files = {path.name for path in (WEB_ROOT / "src").iterdir() if path.is_file()}
    assert set(stage.SRC_FILES) == src_files
    injected = stage._inject_sri(index_text, WEB_ROOT)  # type: ignore[attr-defined]
    for rel in (
        "src/styles.css",
        "src/templates.js",
        "src/settings.js",
        "src/core.js",
        "src/renderer.js",
        "src/app.js",
    ):
        assert f'integrity="{_sri((WEB_ROOT / rel).read_bytes())}"' in injected
    headers = (WEB_ROOT / "_headers").read_text(encoding="utf-8")
    assert "script-src 'self' 'wasm-unsafe-eval'" in headers
    assert "style-src 'self'" in headers
    assert "'unsafe-inline'" not in headers


def test_web_ui_brand_open_drafts_parity_controls_and_print_contract() -> None:
    index_text = (WEB_ROOT / "index.html").read_text(encoding="utf-8")
    app_text = (WEB_ROOT / "src" / "app.js").read_text(encoding="utf-8")
    css_text = (WEB_ROOT / "src" / "styles.css").read_text(encoding="utf-8")
    settings_text = (WEB_ROOT / "src" / "settings.js").read_text(encoding="utf-8")

    # The real SolidWriting mark replaces the letter placeholder everywhere.
    assert '<img class="logo-mark" src="./icon.svg"' in index_text
    assert '<span class="logo-mark"' not in index_text
    assert (WEB_ROOT / "icon.svg").read_bytes() == (REPO_ROOT / "branding" / "icon.svg").read_bytes()

    # Open/Recover copy separates recent files from local autosaved drafts.
    for phrase in ("Recent files", "Autosaved drafts", "does not delete the file from your device", "never your file"):
        assert phrase in index_text, phrase
    for phrase in ("Remove from list", "Restore draft", "Discard draft", "File System Access"):
        assert phrase in app_text, phrase
    assert not re.search(r">\s*Delete\s*</button>", index_text)
    assert not re.search(r">\s*Restore\s*</button>", index_text)
    for element_id in (
        "homeRecentFilesList",
        "openRecentFilesList",
        "openRecentFilesCount",
        "openStorageNote",
        "openBrowserNote",
        "shapePicker",
        "equationModal",
        "symbolModal",
        "linkModal",
        "settingsSearch",
        "settingAutosaveDelay",
        "settingsStorageSummary",
    ):
        assert f'id="{element_id}"' in index_text, element_id

    # New browser-feasible ribbon actions are present in both shell and controller.
    for command_name in (
        "clear-formatting",
        "insert-shape",
        "insert-text-box",
        "insert-equation",
        "insert-symbol",
        "insert-link",
    ):
        assert f'data-command="{command_name}"' in index_text, command_name
        assert f'registerCommand("{command_name}"' in app_text, command_name
    for token in (
        "function applyTheme(",
        "function queueDocumentOperation(",
        "function sendEdit(",
        "mergePendingEdit",
        "isStaleLayoutResponse",
        "caretGlideVisual",
        "rememberRecentFile",
        "reopenRecentFile",
        "hasFileSystemAccess",
        "function filterSettings(",
        "function printDocument(",
        "window.print()",
        "function syncEquationHint(",
        "function renderSymbolGrid(",
        "function applyLink(",
        "function cancelCaretGlide(",
        "requestId: task.id",
    ):
        assert token in app_text, token
    assert 'print preview is not available' not in app_text.lower()
    assert "autosaveDelay" in settings_text
    assert "@media print" in css_text
    assert ".modal-backdrop.is-searching" in css_text
    assert "grid-template-columns: repeat(2, minmax(0, 1fr))" in css_text


def test_web_ui_edit_queue_stale_layout_and_caret_glide_with_node(tmp_path: Path) -> None:
    script = f"""
const core = require({json.dumps(str(WEB_ROOT / "src" / "core.js"))});
const settings = require({json.dumps(str(WEB_ROOT / "src" / "settings.js"))});
const queue = [];
const first = {{ kind: "edit", action: "insert_text", value: "a", options: {{ dirty: true }} }};
const second = {{ kind: "edit", action: "insert_text", value: "bc", options: {{ dirty: true }} }};
const mergedEmpty = core.mergePendingEdit(queue, first);
queue.push(first);
const mergedText = core.mergePendingEdit(queue, second);
const openQueue = [{{ kind: "open", type: "open" }}];
const mergedAcrossOpen = core.mergePendingEdit(openQueue, {{
  kind: "edit", action: "insert_text", value: "x", options: {{ dirty: true }},
}});
const pointerQueue = [];
const p1 = {{
  kind: "edit", action: "set_caret_pointer",
  value: {{ x: 1, extend: false, collapse: true }}, options: {{ dirty: false }},
}};
pointerQueue.push(p1);
const mergedPointer = core.mergePendingEdit(pointerQueue, {{
  kind: "edit", action: "set_caret_pointer",
  value: {{ x: 2, extend: false, collapse: true }}, options: {{ dirty: false }},
}});
const splitPointer = core.mergePendingEdit(pointerQueue, {{
  kind: "edit", action: "set_caret_pointer",
  value: {{ x: 3, extend: true, collapse: false }}, options: {{ dirty: false }},
}});
const from = {{ pageIndex: 0, x: 10, y: 20, height: 18, width: 2, zoom: 100 }};
const to = {{ pageIndex: 0, x: 110, y: 60, height: 22, width: 2, zoom: 100 }};
const mid = core.caretGlideVisual(from, to, 55, 110);
const early = core.caretGlideVisual(from, to, -20, 110);
const done = core.caretGlideVisual(from, to, 110, 110);
const over = core.caretGlideVisual(from, to, 999, 110);
const storage = {{ data: {{}}, setItem(k, v) {{ this.data[k] = v; }}, getItem(k) {{ return this.data[k] || null; }} }};
settings.saveSettings({{ theme: "dark", autosaveDelay: 99999 }}, storage);
const savedDelay = settings.loadSettings(storage, false).autosaveDelay;
settings.saveSettings({{ theme: "dark", autosaveDelay: 1 }}, storage);
const clampedDelay = settings.loadSettings(storage, false).autosaveDelay;
console.log(JSON.stringify({{
  mergedEmpty,
  mergedText,
  queueLength: queue.length,
  queueValue: queue[0].value,
  queueDirty: queue[0].options.dirty,
  mergedAcrossOpen,
  openQueueLength: openQueue.length,
  mergedPointer,
  pointerQueueLength: pointerQueue.length,
  pointerX: pointerQueue[0].value.x,
  splitPointer,
  staleOlder: core.isStaleLayoutResponse({{ requestId: 4 }}, 5, 5),
  staleWrongActive: core.isStaleLayoutResponse({{ requestId: 7 }}, 6, 5),
  staleCurrent: core.isStaleLayoutResponse({{ requestId: 6 }}, 6, 5),
  staleBootLayout: core.isStaleLayoutResponse({{}}, 6, 5),
  mid,
  early,
  done,
  over,
  savedDelay,
  clampedDelay,
  defaultDelay: settings.defaultSettings(false).autosaveDelay,
  docxNames: [
    core.docxSnapshotName("notes.txt"),
    core.docxSnapshotName("C:\\\\docs\\\\report.odt"),
    core.docxSnapshotName(""),
    core.docxSnapshotName("plan.docx"),
  ],
}}));
"""
    result = _run_node(tmp_path, "edit_queue_probe", script)
    assert result["mergedEmpty"] is False
    assert result["mergedText"] is True
    assert result["queueLength"] == 1
    assert result["queueValue"] == "abc"
    assert result["queueDirty"] is True
    assert result["mergedAcrossOpen"] is False
    assert result["openQueueLength"] == 1
    assert result["mergedPointer"] is True
    assert result["pointerQueueLength"] == 1
    assert result["pointerX"] == 2
    assert result["splitPointer"] is False
    assert result["staleOlder"] is True
    assert result["staleWrongActive"] is True
    assert result["staleCurrent"] is False
    assert result["staleBootLayout"] is False
    mid = result["mid"]
    assert isinstance(mid, dict)
    assert mid["done"] is False
    assert 10 < mid["x"] < 110 and 20 < mid["y"] < 60
    assert mid["height"] > 18
    early = result["early"]
    assert isinstance(early, dict)
    assert early["x"] == 10 and early["y"] == 20 and early["done"] is False
    done = result["done"]
    assert isinstance(done, dict)
    assert done == {
        "done": True,
        "pageIndex": 0,
        "x": 110,
        "y": 60,
        "height": 22,
        "width": 2,
        "zoom": 100,
    }
    assert result["over"] == done
    assert result["savedDelay"] == 10000
    assert result["clampedDelay"] == 300
    assert result["defaultDelay"] == 1100
    assert result["docxNames"] == ["notes.docx", "report.docx", "recovered.docx", "plan.docx"]
