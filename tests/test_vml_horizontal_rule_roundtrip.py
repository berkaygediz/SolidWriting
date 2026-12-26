# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Verbatim round-trip of OOXML VML horizontal rules (o:hr).

OOXML's Insert > Horizontal Line emits a zero-width VML shape with ``o:hr="t"``
inside ``w:pict``. SolidWriting keeps that fragment verbatim on the model
(an atomic zero-width island run) and re-emits it unchanged on export. It is
NOT rendered by the layout engine and its geometry/color are not modeled; a
warning is emitted on import.
"""

import io
import zipfile

from docx_fixture import CONTENT_TYPES_XML, document_xml, make_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import Paragraph, ShapeBlock

_V = "urn:schemas-microsoft-com:vml"
_O = "urn:schemas-microsoft-com:office:office"


def _package(body: str) -> bytes:
    return make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(body),
        }
    )


def _document(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read("word/document.xml").decode("utf-8")


_BODY = (
    "<w:p><w:r><w:t>before</w:t></w:r></w:p>"
    '<w:p><w:r><w:pict>'
    f'<v:rect xmlns:v="{_V}" xmlns:o="{_O}" '
    'style="width:0;height:1.5pt" o:hr="t" o:hrstd="t" '
    'fillcolor="#a0a0a0" stroked="f"/>'
    "</w:pict></w:r></w:p>"
    "<w:p><w:r><w:t>after</w:t></w:r></w:p>"
)


def test_vml_horizontal_rule_import_maps_to_zero_text_island() -> None:
    result = run_import(_package(_BODY))
    paragraphs = [b for b in result.doc.blocks if isinstance(b, Paragraph)]
    islands = [
        run
        for block in paragraphs
        for run in block.runs
        if run.style.pict_xml is not None
    ]
    assert len(islands) == 1
    assert islands[0].text == ""
    # The island is not a wordprocessing shape block.
    assert not any(isinstance(b, ShapeBlock) for b in result.doc.blocks)


def test_vml_horizontal_rule_round_trips_verbatim() -> None:
    result = run_import(_package(_BODY))
    out = write_docx(result.doc).bytes
    document = _document(out)
    assert '<v:rect' in document
    assert 'o:hr="t"' in document
    assert 'fillcolor="#a0a0a0"' in document
    # Before/after text is retained around the rule.
    assert "before" in document
    assert "after" in document
    # The old shape path emitted wp:inline with a zero-width extent; the
    # verbatim island must not flow through it.
    assert '<wp:extent cx="0"' not in document


def test_vml_horizontal_rule_round_trip_import_preserves_island() -> None:
    first = run_import(_package(_BODY))
    once = write_docx(first.doc).bytes
    second = run_import(once)
    paragraphs = [b for b in second.doc.blocks if isinstance(b, Paragraph)]
    islands = [
        run
        for block in paragraphs
        for run in block.runs
        if run.style.pict_xml is not None
    ]
    assert len(islands) == 1


def test_vml_horizontal_rule_warning_is_emitted_on_import() -> None:
    result = run_import(_package(_BODY))
    assert "vml-horizontal-rule-unsupported" in {warning.code for warning in result.warnings}
