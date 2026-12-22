# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for DOCX round-trip: showcase artifact.

In a normal run this is just a cheap smoke test. When OOXML_OUT is set (the CI
`ooxml-validate` job), it also writes the .docx to that path for external inspection."""

from __future__ import annotations

import os
from pathlib import Path

from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.sample_doc import sample_doc

# ---------------------------------------------------------------------------


def test_exports_non_empty_bytes_and_writes_them_to_ooxml_out_for_external_sdk_validation() -> (
    None
):
    r"""
    "exports non-empty bytes (and writes them to OOXML_OUT for external SDK validation)"
    """
    data = write_docx(sample_doc()).bytes
    assert len(data) > 1000
    out = os.environ.get("OOXML_OUT")
    if out:
        Path(out).write_bytes(data)
