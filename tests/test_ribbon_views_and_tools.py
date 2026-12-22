# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Stage 3 regression tests: Paragraph Tools, Quick Tables, Citations, Document Compare,
Mail Merge, Accessibility Checker, Read Aloud, Developer Tree Inspector + Builder Export,
Read Mode Toolbar, Markdown Source View, KeyTips, Status Bar Switcher, TR/EN i18n, and
Window Geometry Persistence.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt

from solidwriting.editor.paragraph_tools import (
    CitationSource,
    compare_documents,
    convert_text_to_table_rows,
    delete_blank_paragraphs,
    export_builder_python_code,
    format_bibliography_entry,
    format_inline_citation,
    make_quick_table,
    remove_extra_spaces,
    remove_leading_spaces,
    sort_paragraphs,
)
from solidwriting.model.document import (
    CharStyle,
    Document,
    ImageBlock,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.ui.i18n import (
    WindowGeometryState,
    is_rtl_locale,
    load_window_geometry,
    save_window_geometry,
    set_active_locale,
    tl,
)
from solidwriting.ui.main_window import ViewOptions, mount_editor
from solidwriting.ui.phase3_dialogs import (
    MailMergeEngine,
    WatermarkConfig,
    audit_document_accessibility,
)

_CHAR = CharStyle(
    font_family="Calibri",
    font_size_px=15.0,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
_PARA = ParaStyle(
    align="left",
    line_height=1.15,
    space_before_px=0.0,
    space_after_px=6.0,
    indent_first_line_px=0.0,
    indent_left_px=0.0,
)
_SEC = SectionProps(
    page_width_px=816.0,
    page_height_px=1056.0,
    margin_px=PageMargins(top=72.0, right=72.0, bottom=72.0, left=72.0),
)


def _p(bid: str, text: str) -> Paragraph:
    return Paragraph(id=bid, revision=0, runs=(Run(text=text, style=_CHAR),), style=_PARA)


def test_phase3_paragraph_tools_quick_tables_citations_and_compare() -> None:
    doc = Document(
        section=_SEC,
        blocks=(
            _p("p1", "   Charlie   delta"),
            _p("p2", "   "),
            _p("p3", "Alpha  beta"),
            _p("p4", "Bravo"),
        ),
    )
    cleaned = delete_blank_paragraphs(doc)
    assert len(cleaned.blocks) == 3
    trimmed = remove_leading_spaces(cleaned)
    assert "".join(r.text for r in trimmed.blocks[0].runs) == "Charlie   delta"  # type: ignore[union-attr]
    collapsed = remove_extra_spaces(trimmed)
    assert "".join(r.text for r in collapsed.blocks[0].runs) == "Charlie delta"  # type: ignore[union-attr]
    sorted_doc = sort_paragraphs(collapsed)
    texts = ["".join(r.text for r in b.runs) for b in sorted_doc.blocks if isinstance(b, Paragraph)]
    assert texts == ["Alpha beta", "Bravo", "Charlie delta"]

    # Convert Text to Table & Quick Tables
    rows = convert_text_to_table_rows("Name\tScore\nAda\t99\nAlan\t98")
    assert rows == (("Name", "Score"), ("Ada", "99"), ("Alan", "98"))
    qt = make_quick_table("calendar")
    assert len(qt.rows) == 5 and len(qt.rows[0].cells) == 7
    assert qt.rows[0].props is not None and qt.rows[0].props.repeat_header is True

    # Citations & Bibliography across APA / MLA / Chicago / IEEE
    src = CitationSource(
        tag="knuth84",
        author="Donald Knuth",
        title="The TeXbook",
        year="1984",
        publisher="Addison-Wesley",
    )
    assert format_inline_citation(src, "APA") == "(Knuth, 1984)"
    assert format_inline_citation(src, "IEEE", index=3) == "[3]"
    assert "The TeXbook" in format_bibliography_entry(src, "MLA")
    assert "1984" in format_bibliography_entry(src, "Chicago")

    # Document Compare redline diff & Builder Python code export
    diff = compare_documents(collapsed, sorted_doc)
    assert any(d.kind != "equal" for d in diff)
    code = export_builder_python_code(sorted_doc)
    assert "DocumentBuilder" in code and "Alpha beta" in code


def test_phase3_i18n_tr_en_rtl_and_window_geometry_persistence(tmp_path: Path) -> None:
    set_active_locale("tr")
    assert tl("File") == "Dosya"
    assert tl("Read Mode") == "Okuma Modu"
    assert is_rtl_locale("tr") is False
    assert is_rtl_locale("ar") is True
    set_active_locale("en")
    assert tl("File") == "File"

    geo_file = tmp_path / "window_geo.json"
    save_window_geometry(
        geo_file, WindowGeometryState(x=120, y=90, width=1440, height=900, maximized=True)
    )
    loaded = load_window_geometry(geo_file)
    assert loaded == WindowGeometryState(x=120, y=90, width=1440, height=900, maximized=True)


def test_phase3_mail_merge_csv_cp1254_json_and_template_render() -> None:
    eng = MailMergeEngine()
    csv_tr = "Ad,Sehir\nÇağlar,İstanbul\nŞule,İzmir\n".encode("cp1254")
    assert eng.load_csv_bytes(csv_tr) == 2
    assert eng.render_template("Merhaba {{Ad}} ({{Sehir}})", 0) == "Merhaba Çağlar (İstanbul)"
    assert len(eng.render_all("Merhaba {{Ad}}")) == 2

    json_bytes = b'[{"Name":"Grace","Role":"Admiral"}]'
    assert eng.load_json_bytes(json_bytes) == 1
    assert eng.render_template("Hello {{Name}} - {{Role}}") == "Hello Grace - Admiral"


def test_phase3_accessibility_audit_and_editor_panes_views_keytips_status(
    qapp: Any, tmp_path: Path
) -> None:
    img = ImageBlock(
        id="im1", revision=0, src="sw-image:x", width_px=120.0, height_px=80.0, align="left"
    )
    doc = Document(
        section=_SEC,
        blocks=(
            _p("p1", "Beta paragraph (Smith, 2024)."),
            _p("p2", "   "),
            _p("p3", "Alpha paragraph."),
            img,
        ),
    )
    issues = audit_document_accessibility(doc)
    assert any(i.code == "missing-alt-text" and i.block_id == "im1" for i in issues)

    app = mount_editor(doc, view=ViewOptions(zoom=1.0))
    app.build_ribbon()
    try:
        app.window.resize(1280, 820)
        app.window.show()
        qapp.processEvents()

        # Recent fonts cap at 10 & deduplicate
        for idx in range(12):
            app.record_recent_font(f"Font{idx}")
        app.record_recent_font("Font5")
        rec = app.recent_fonts()
        assert len(rec) == 10 and rec[0] == "Font5"

        # Sticky Format Painter
        app.set_painter_sticky(True)
        assert app.painter_sticky is True

        # Watermark config
        wm = WatermarkConfig(text="CONFIDENTIAL", diagonal=True, opacity=0.3)
        app.set_watermark(wm)
        assert app._watermark_config == wm

        # Read Aloud bar (focus-safe)
        ra = app.open_read_aloud_bar()
        assert not ra.isHidden()
        assert ra.focusPolicy() == Qt.FocusPolicy.NoFocus
        ra.toggle_play()
        assert ra.is_playing is True

        # Accessibility Checker pane
        a11y = app.open_accessibility_checker()
        assert not a11y.isHidden()
        assert a11y._list.count() >= 1

        # Working Developer Document Tree Inspector + Builder Code export
        tree_pane = app.open_document_tree_inspector()
        assert not tree_pane.isHidden()
        assert tree_pane._tree.topLevelItemCount() == len(app.runtime.doc.blocks)
        assert "DocumentBuilder" in tree_pane.builder_code

        # Read Mode Toolbar toggle
        assert app.toggle_read_mode(True) is True
        assert app._reading_mode_bar is not None and not app._reading_mode_bar.isHidden()
        assert app.toggle_read_mode(False) is False

        # Live Markdown Source View
        md_ov = app.toggle_markdown_source(True)
        assert not md_ov.isHidden()
        assert "Beta paragraph" in md_ov.markdown_text
        app.toggle_markdown_source(False)

        # KeyTips overlay
        assert app.toggle_keytips(True) is True
        assert len(app._keytips_overlay._badges) >= 5
        assert app.toggle_keytips(False) is False

        # Status Bar count switcher
        assert "words" in app.set_status_count_mode("words")
        assert "with spaces" in app.set_status_count_mode("chars_with_spaces")
        assert "no spaces" in app.set_status_count_mode("chars_no_spaces")

        # Window geometry persistence
        geo_path = tmp_path / "app_geo.json"
        app.save_window_geometry_to(geo_path)
        assert app.restore_window_geometry_from(geo_path) is True
    finally:
        app.destroy()
