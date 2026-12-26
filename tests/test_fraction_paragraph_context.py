# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""OOXML-measured inline fraction sizing depends on paragraph content."""

import unicodedata
from dataclasses import replace
from io import BytesIO

import pymupdf
import pytest
from docx_fixture import CONTENT_TYPES_XML, make_docx
from test_engine import doc_of
from unified_libs.math.layout.layout_math import MathLayoutCtx, MathStyle, layout_math_node
from unified_libs.math.layout.math_font import create_math_font
from unified_libs.math.math_ast import MathFrac, MathIdent, MathScript

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.pdf.render_pdf import run_pdf_export
from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import Paragraph, Run


def _document(prefix: str) -> bytes:
    document = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
        f"<w:body><w:p>{prefix}<m:oMath><m:f><m:num><m:r><m:t>A</m:t></m:r></m:num>"
        "<m:den><m:r><m:t>B</m:t></m:r></m:den></m:f></m:oMath></w:p>"
        "<w:sectPr/></w:body></w:document>"
    )
    return make_docx({"[Content_Types].xml": CONTENT_TYPES_XML, "word/document.xml": document})


@pytest.mark.parametrize(
    ("prefix", "factor"),
    [
        ("", 1.0),
        ('<w:r><w:t xml:space="preserve"> </w:t></w:r>', 0.7),
        ("<w:r><w:tab/></w:r>", 0.7),
        ("<w:r><w:t>X</w:t></w:r>", 0.7),
    ],
)
def test_fraction_paragraph_context_controls_pdf_glyph_size(prefix: str, factor: float) -> None:
    doc = run_import(_document(prefix)).doc
    paragraph = next(b for b in doc.blocks if isinstance(b, Paragraph))
    math = next(r for r in paragraph.runs if r.style.equation is not None)
    pdf = run_pdf_export(doc, {}).bytes
    found = {}
    with pymupdf.open(stream=BytesIO(pdf), filetype="pdf") as result:
        for page in result:
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    for span in line["spans"]:
                        text = unicodedata.normalize("NFKC", span["text"])
                        if text in ("A", "B"):
                            found[text] = span["size"]
    assert set(found) == {"A", "B"}
    assert found["A"] == pytest.approx(math.style.font_size_px * 0.75 * factor, abs=0.1)
    assert found["B"] == pytest.approx(found["A"], abs=0.01)


def test_fraction_context_cache_matches_fresh_after_edit_and_undo() -> None:
    original = next(b for b in run_import(_document("")).doc.blocks if isinstance(b, Paragraph))
    math = original.runs[0]
    changed = replace(
        original, revision=original.revision + 1,
        runs=(Run(text="X", style=replace(math.style, equation=None)), math),
    )
    engine = create_layout_engine()
    first = engine.layout(doc_of(original))
    edited = engine.layout(doc_of(changed))
    fresh = create_layout_engine().layout(doc_of(changed))
    restored = replace(original, revision=changed.revision + 1)
    undone = engine.layout(doc_of(restored))
    assert edited.pages == fresh.pages
    assert undone.pages == first.pages


def test_fraction_context_nested_script_minimum() -> None:
    node = MathFrac(
        num=MathScript(base=MathIdent("x"), sub=MathIdent("y"), sup=None),
        den=MathIdent("z"),
    )
    box = layout_math_node(
        node,
        MathLayoutCtx(create_math_font("STIX Two Math"), MathStyle(40 / 3, False, False, True)),
    )
    sizes = {g.text: g.size_px for g in box.glyphs}
    assert sizes["𝑦"] == pytest.approx(8.0)
