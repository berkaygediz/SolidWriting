# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for highlight clears."""

from __future__ import annotations

import io
import zipfile

from docx_fixture import styled_docx, styles_part_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import Document, Paragraph, Run

# A CHARACTER style that carries a yellow highlight (like a "Marker" style).
STYLES = styles_part_xml(
    """<w:style w:type="character" w:styleId="HL">
     <w:name w:val="Marker"/>
     <w:rPr><w:highlight w:val="yellow"/></w:rPr>
   </w:style>"""
)


def r_style(extra: str, text: str) -> str:
    return f'<w:r><w:rPr><w:rStyle w:val="HL"/>{extra}</w:rPr><w:t>{text}</w:t></w:r>'


def import_runs(runs_xml: str) -> tuple[Run, ...]:
    d = run_import(styled_docx(f"<w:p>{runs_xml}</w:p>", STYLES)).doc
    p = d.blocks[0]
    assert p.kind == "paragraph"
    assert isinstance(p, Paragraph)
    return p.runs


def exported_xml(runs_xml: str) -> str:
    d: Document = run_import(styled_docx(f"<w:p>{runs_xml}</w:p>", STYLES)).doc
    with zipfile.ZipFile(io.BytesIO(write_docx(d).bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")

# ---------------------------------------------------------------------------


def test_inherits_the_character_styles_highlight_when_the_run_doesnt_clear_it_sanity() -> None:
    r"""
    "inherits the character style's highlight when the run doesn't clear it (sanity)"
    """
    runs = import_runs(r_style("", "marked"))
    assert runs[0].style.highlight_color is not None
    assert runs[0].style.highlight_cleared is None


def test_clears_the_inherited_highlight_on_an_explicit_wvalnone() -> None:
    r"""
    "clears the inherited highlight on an explicit w:val=none"
    """
    runs = import_runs(r_style('<w:highlight w:val="none"/>', "plain"))
    assert runs[0].style.highlight_color is None
    assert runs[0].style.highlight_cleared is True


# ---------------------------------------------------------------------------


def test_reemits_whighlight_wvalnone_for_a_cleared_run_under_a_highlighted_char_style() -> None:
    r"""
    "re-emits w:highlight w:val=none for a cleared run under a highlighted char style"
    """
    xml = exported_xml(r_style('<w:highlight w:val="none"/>', "plain"))
    assert '<w:highlight w:val="none"/>' in xml


def test_survives_import_export_import_the_clear_is_not_lost() -> None:
    r"""
    "survives import → export → import (the clear is not lost)"
    """
    cleared_runs = r_style('<w:highlight w:val="none"/>', "plain")
    a: Document = run_import(styled_docx(f"<w:p>{cleared_runs}</w:p>", STYLES)).doc
    b = run_import(write_docx(a).bytes).doc
    run = b.blocks[0]
    assert isinstance(run, Paragraph)
    assert run.runs[0].style.highlight_color is None  # did NOT re-inherit
    assert run.runs[0].style.highlight_cleared is True
