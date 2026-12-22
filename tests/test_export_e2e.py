# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""End-to-end export of a locally generated document.

The sample document exercises text, shapes, tables, pictures and equations, so
one self-contained round trip covers the real writer, the real PDF renderer and
the real reader. No external fixture and no Qt are involved.
"""

from __future__ import annotations

import re

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.export_pipeline import run_export
from solidwriting.model.sample_doc import sample_doc


def test_exports_the_sample_document_to_pdf_and_docx_and_reimports_the_docx() -> None:
    """Export the sample document to PDF and DOCX, then re-import the DOCX."""
    doc = sample_doc()
    assert len(doc.blocks) > 100

    pdf = run_export(doc, "pdf")
    assert pdf.bytes.startswith(b"%PDF")
    pages = len(re.findall(rb"/Type\s*/Page(?![s])", pdf.bytes))
    assert pages > 10

    docx = run_export(doc, "docx")
    assert docx.bytes.startswith(b"PK")

    reimported = run_import(docx.bytes).doc
    assert len(reimported.blocks) == len(doc.blocks)
