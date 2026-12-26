# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Read supported document formats without a GUI or image registry."""

from __future__ import annotations

import json
from pathlib import Path

from solidwriting.formats.docx.types import ImportResult, RunImportOpts


def load_document_bytes(
    data: bytes, name: str, *, password: str | None = None
) -> ImportResult:
    """Return the document, warnings and embedded media for a named payload."""
    suffix = Path(name).suffix.lower()
    if suffix in {".doc", ".docx", ".docm", ".dotx", ".odt", ".ott", ".fodt"}:
        from solidwriting.formats.docx.pipeline import run_import

        return run_import(
            data, None, RunImportOpts(collect_media_bytes=True, password=password)
        )
    if suffix == ".rtf":
        from solidwriting.formats.rtf import run_rtf_import

        document = run_rtf_import(data)
    elif suffix in {".md", ".markdown"}:
        from solidwriting.formats.markdown import run_markdown_import

        document = run_markdown_import(data)
    elif suffix in {".html", ".htm"}:
        from solidwriting.formats.html import run_html_import

        document = run_html_import(data)
    elif suffix == ".txt":
        from solidwriting.formats.builder import DocumentBuilder

        builder = DocumentBuilder.create()
        for line in data.decode("utf-8", errors="replace").splitlines() or [""]:
            builder.paragraph(line)
        document = builder.build()
    elif suffix == ".json":
        from solidwriting.model.persist_serialize import deserialize_document, from_json

        document = deserialize_document(from_json(json.loads(data)))
    else:
        raise ValueError(f"Unsupported document format: {suffix or '(no extension)'}")
    return ImportResult(doc=document, warnings=(), media_urls=(), media=())
