# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Warnings identify note images that the paragraph-only model drops."""

import pytest
from docx_fixture import PNG_1PX
from test_docx_note_relationship_roundtrip import _source

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import RunImportOpts


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_note_image_import_warns_when_dropped(kind: str) -> None:
    imported = run_import(_source(kind, image=True), opts=RunImportOpts(collect_media_bytes=True))
    assert [media.bytes for media in imported.media] == [PNG_1PX]
    warnings = {warning.code: warning.message for warning in imported.warnings}
    assert f"{kind}-images" in warnings
    assert "Images" in warnings[f"{kind}-images"]
    assert f"{kind}-tables" not in warnings
