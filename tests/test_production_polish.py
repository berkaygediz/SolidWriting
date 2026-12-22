# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for the 1.0.0 production polish workstreams."""

from __future__ import annotations

import ast
import gc
import weakref
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPoint
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QAbstractButton, QPushButton, QScrollArea, QWidget

from solidwriting.editor.proofing import load_dictionary
from solidwriting.formats.builder import DocumentBuilder
from solidwriting.model.document import ImageBlock, TableBlock
from solidwriting.ui.backstage_about import AboutPage
from solidwriting.ui.locales import CATALOGS
from solidwriting.ui.main_window import PROGRESSIVE_LAYOUT_BLOCKS
from solidwriting.ui.meshranium_connect import DiagnosticsPanel, EditorBridge
from solidwriting.ui.native_theme import THEME_NAMES
from solidwriting.ui.object_frame import TOUCH_HANDLE_HIT_RADIUS_PX
from solidwriting.ui.platform_profile import ANDROID_PROFILE
from solidwriting.ui.toggle_switch import MaterialSwitch
from solidwriting.ui.ui_tokens import tokens_for
from tests.e2e_helpers import build, doc_of, place_caret

__all__ = ["build"]


def test_large_doc_swap_releases_memory_and_cancels_progressive_pass(
    build: Any, qapp: Any
) -> None:
    """Switching from a large document to a new blank doc cancels async state and frees it."""
    builder = DocumentBuilder.create()
    for i in range(PROGRESSIVE_LAYOUT_BLOCKS + 40):
        builder.paragraph(f"Large document line {i}")
    large_doc = builder.build()
    doc_ref = weakref.ref(large_doc)

    editor = build(doc=doc_of("initial"))
    editor.replace_document(large_doc)
    del large_doc
    qapp.processEvents()

    # Simulate an in-flight async reflow flag from the outgoing large document.
    editor._async_reflow = True
    editor._pass_start_pending = True
    editor._layout_complete = False
    editor._tree_partial = True

    editor.new_document()
    qapp.processEvents()
    gc.collect()

    assert editor._async_reflow is False
    assert editor._pass_start_pending is False
    assert editor._layout_complete is True
    assert editor._tree_partial is False
    assert editor._pending_final_tree is None
    assert len(editor.document.blocks) == 1
    assert len(editor.tree.pages) == 1
    assert doc_ref() is None


def test_mobile_swatch_buttons_match_sibling_font_buttons(build: Any, qapp: Any) -> None:
    """Highlight and font-color split buttons align flush with B/I/U/ab on mobile."""
    editor = build(doc=doc_of("swatch"))
    editor.set_platform_profile(ANDROID_PROFILE)
    editor.window.resize(390, 844)
    editor.window.show()
    editor.apply_responsive_layout(390, 844, platform_profile=ANDROID_PROFILE)
    editor.ribbon.show_tab("home")
    qapp.processEvents()

    panel = editor.ribbon._panels["home"]
    swatches = panel.findChildren(QAbstractButton, "rib-swatch")
    carets = panel.findChildren(QAbstractButton, "rib-swatch-caret")
    bold_btn = next(
        b for b in panel.findChildren(QAbstractButton) if b.text() == "B"
    )
    assert len(swatches) == 2
    assert len(carets) == 2
    ref_y = bold_btn.mapTo(editor.ribbon, bold_btn.rect().topLeft()).y()
    ref_h = bold_btn.height()
    for btn in (*swatches, *carets):
        assert btn.height() == ref_h == 44
        assert btn.mapTo(editor.ribbon, btn.rect().topLeft()).y() == ref_y


def test_mobile_ribbon_height_is_uniform_and_compact(build: Any, qapp: Any) -> None:
    """Every tab on a 390x844 phone shares a uniform total ribbon height <= 212px."""
    editor = build(doc=doc_of("ribbon"))
    editor.set_platform_profile(ANDROID_PROFILE)
    editor.window.resize(390, 844)
    editor.window.show()
    editor.apply_responsive_layout(390, 844, platform_profile=ANDROID_PROFILE)
    qapp.processEvents()

    heights: set[int] = set()
    for tab_id in editor.ribbon._panels:
        editor.ribbon.show_tab(tab_id)
        qapp.processEvents()
        heights.add(editor.ribbon.height())
    assert len(heights) == 1
    assert next(iter(heights)) <= 212


def test_mobile_table_grid_fits_phone_width_and_keeps_touch_cells(
    build: Any, qapp: Any
) -> None:
    """On a 390px phone the 10x8 table grid scrolls inside the viewport with 44px cells."""
    editor = build(doc=doc_of("table"))
    ctl = editor._ribbon_ctl
    assert ctl is not None
    editor.set_platform_profile(ANDROID_PROFILE)
    editor.window.resize(390, 844)
    editor.window.show()
    editor.apply_responsive_layout(390, 844, platform_profile=ANDROID_PROFILE)
    editor.ribbon.show_tab("insert")
    qapp.processEvents()

    anchor = next(n.widget for n in ctl.items_by_id.values() if n.title == "Insert table")
    ctl.table_grid_popover(anchor)
    qapp.processEvents()
    pop = ctl.active_pop
    assert pop is not None
    scroll = pop.findChild(QScrollArea, "sw-grid-scroll")
    assert scroll is not None
    assert scroll.width() <= 354
    cells = pop.findChildren(QPushButton, "cell")
    assert len(cells) == 80
    assert all(c.width() >= 44 and c.height() >= 44 for c in cells)
    ctl.close_pop()


def test_pick_image_dispatches_once_outside_and_inside_table(
    build: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    """Picking an image dispatches exactly one insert command matching caret context."""
    img_path = tmp_path / "dot.png"
    img = QImage(16, 16, QImage.Format.Format_ARGB32)
    img.fill(0xFF336699)
    assert img.save(str(img_path))

    editor = build(doc=doc_of("hello"))
    ctl = editor._ribbon_ctl
    assert ctl is not None
    place_caret(editor, "p0", 0)
    dispatched: list[Any] = []
    orig_dispatch = ctl._dispatch

    def spy_dispatch(cmd: Any) -> Any:
        dispatched.append(cmd)
        return orig_dispatch(cmd)

    monkeypatch.setattr(ctl, "_dispatch", spy_dispatch)
    monkeypatch.setattr(
        "solidwriting.ui.ribbon_tab_insert.QFileDialog.getOpenFileName",
        lambda *_args, **_kwargs: (str(img_path), "Images"),
    )

    ctl._pick_and_insert_image()
    assert len(dispatched) == 1
    assert any(isinstance(b, ImageBlock) for b in editor.document.blocks)

    ctl._insert_table(1, 1)
    table = next(b for b in editor.document.blocks if isinstance(b, TableBlock))
    cell_para = table.rows[0].cells[0].blocks[0]
    place_caret(editor, cell_para.id, 0)
    dispatched.clear()

    ctl._pick_and_insert_image()
    assert len(dispatched) == 1


def test_touch_tap_on_image_does_not_open_soft_keyboard(
    build: Any, monkeypatch: Any
) -> None:
    """Tapping a selected image keeps the soft keyboard closed so Picture Tools remain visible."""
    editor = build(doc=doc_of("photo"))
    shown = {"count": 0}
    monkeypatch.setattr(
        editor, "_show_soft_keyboard", lambda: shown.__setitem__("count", shown["count"] + 1)
    )

    def select_fake(*_args: Any, **_kwargs: Any) -> None:
        editor._selected_object = object()

    monkeypatch.setattr(editor, "mouse_event", select_fake)
    editor._on_touch_tap(QPoint(100, 100))
    assert shown["count"] == 0
    assert TOUCH_HANDLE_HIT_RADIUS_PX >= 22.0


def test_about_licenses_rows_are_compact(qapp: Any) -> None:
    """Licenses tab uses tight vertical margins and spacing between stacked rows."""
    page = AboutPage("light", on_back=lambda: None)
    rows = page.findChildren(QWidget, "sw-backstage-about-library-row")
    assert rows
    for row in rows:
        lay = row.layout()
        assert lay is not None
        margins = lay.contentsMargins()
        assert margins.top() <= 2 and margins.bottom() <= 2
        assert lay.spacing() == 0
    page.deleteLater()
    qapp.processEvents()


def test_proofing_language_exposes_all_13_locales_and_loads_dic(
    build: Any, tmp_path: Path
) -> None:
    """Proofing language offers all 13 shipped locales and resolves matching .dic files."""
    editor = build(doc=doc_of("proof"))
    ctl = editor._ribbon_ctl
    assert ctl is not None
    opts = ctl._settings_options()
    groups = {g.title: g for g in opts.groups}
    proof_row = next(r for r in groups["Proofing"].rows if r.id == "sw-proof-language")
    assert len(proof_row.options) == 13
    codes = {opt[0] for opt in proof_row.options}
    assert {"en_US", "tr_TR", "de_DE", "fr_FR", "es_ES", "ja_JP", "ko_KR", "zh_CN"} <= codes

    (tmp_path / "de_DE.dic").write_text("2\nHallo\nWelt\n", encoding="utf-8")
    words, found = load_dictionary(str(tmp_path), "de_DE", "")
    assert found is True
    assert {"hallo", "welt"} <= words


def test_meshranium_switch_uses_semantic_green_and_red_colors(
    build: Any, tmp_path: Path, qapp: Any
) -> None:
    """Meshranium switch is green when enabled+listening and red when enabled+not listening."""
    editor = build(doc=doc_of("mesh"))
    endpoint = str(tmp_path / "mesh.sock")
    bridge = EditorBridge(editor, editor, endpoint=endpoint)
    panel = DiagnosticsPanel(bridge, theme="light")
    try:
        switch = panel._toggle_btn
        assert isinstance(switch, MaterialSwitch)
        tok = tokens_for("light")

        bridge.enabled = False
        panel._pipe_status_changed(False, "Disabled")
        assert switch.on_color_hex() is None

        bridge.enabled = True
        panel._pipe_status_changed(True, "Listening")
        assert switch.on_color_hex() == tok.success_fill

        panel._pipe_status_changed(False, "Bind failed")
        assert switch.on_color_hex() == tok.danger_ink
    finally:
        panel.close()
        bridge.shutdown()
        editor.window.close()
        qapp.processEvents()


def test_all_seven_themes_render_and_locale_parity_holds(build: Any, qapp: Any) -> None:
    """All 7 themes switch cleanly across Home and Design tabs with 13-locale parity."""
    en_keys = set(CATALOGS["en"])
    assert len(CATALOGS) == 13
    for code, catalog in CATALOGS.items():
        assert set(catalog) == en_keys, f"Locale key mismatch in {code}"

    editor = build(doc=doc_of("themes"))
    editor.window.resize(1100, 720)
    editor.window.show()
    for theme in THEME_NAMES:
        editor.set_theme(theme)
        editor.ribbon.show_tab("home")
        qapp.processEvents()
        editor.ribbon.show_tab("design")
        qapp.processEvents()
        assert editor.theme_name == theme


def test_ui_qss_contains_no_literal_double_braces_and_parses_cleanly(
    build: Any, qapp: Any
) -> None:
    """Plain QSS string literals under solidwriting/ui never carry doubled braces."""
    from PySide6.QtCore import qInstallMessageHandler

    bad_literals: list[str] = []
    qss_tokens = (
        "QPushButton",
        "QLineEdit",
        "QToolButton",
        "QFrame",
        "QLabel",
        "QComboBox",
        "QWidget",
        "QCheckBox",
        "QListWidget",
        "QListView",
        "QScrollBar",
        "border",
        "padding",
        "background",
        "font-size",
        "color:",
    )
    for path in sorted(Path("solidwriting/ui").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if ("{{" in node.value or "}}" in node.value) and any(
                    tok in node.value for tok in qss_tokens
                ):
                    bad_literals.append(f"{path}:{node.lineno}: {node.value!r}")
    assert bad_literals == []

    warnings: list[str] = []

    def _handler(_mode: Any, _ctx: Any, message: str) -> None:
        if "Could not parse stylesheet" in message:
            warnings.append(message)

    previous = qInstallMessageHandler(_handler)
    try:
        editor = build(doc=doc_of("qss"))
        editor.window.resize(1100, 720)
        editor.window.show()
        qapp.processEvents()
        editor.ensure_navigator()
        editor.set_theme("dark")
        qapp.processEvents()
        editor.set_theme("light")
        qapp.processEvents()
    finally:
        qInstallMessageHandler(previous)
    assert warnings == []


def test_new_document_closes_start_screen(build: Any, qapp: Any) -> None:
    """Ctrl+N while the Start screen is open swaps in a blank doc and returns to the editor."""
    editor = build(doc=doc_of("initial"))
    editor.window.show()
    editor.open_start_screen(page="home")
    qapp.processEvents()
    assert editor.root_stack.currentWidget() is editor._backstage
    editor.new_document()
    qapp.processEvents()
    assert editor.root_stack.currentWidget() is editor.editor_shell
    assert editor.has_open_document() is True
    assert editor._start_screen is None
    assert len(editor.document.blocks) == 1


def test_switching_templates_repaints_the_page_surface(build: Any, qapp: Any) -> None:
    """A second template replaces the page bitmap instead of leaving the old one on screen."""
    from solidwriting.ui.start_screen import build_starter_document

    editor = build(doc=doc_of("initial"))
    editor.window.show()
    qapp.processEvents()
    editor.replace_document(build_starter_document("letter"))
    qapp.processEvents()
    editor.view.layer.flush()
    letter_image = editor.view.viewport().grab().toImage()
    editor.replace_document(build_starter_document("invoice"))
    qapp.processEvents()
    editor.view.layer.flush()
    invoice_image = editor.view.viewport().grab().toImage()
    assert not letter_image.isNull()
    assert not invoice_image.isNull()
    assert invoice_image != letter_image
    assert editor.view.layer.dirty_pages() == ()
