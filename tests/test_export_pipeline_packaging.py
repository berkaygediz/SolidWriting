# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Packaging honesty for the export pipeline.

The core package declares no runtime dependencies; only the optional extras declared in
``pyproject.toml`` (``gui``, ``pdf``). Importing the export pipeline or exporting DOCX must
therefore not require the PDF renderer stack (``reportlab``/``fontTools``); the PDF branch
raises the typed :class:`solidwriting.formats.export_types.ExportFormatUnavailable` instead of
a raw ``ModuleNotFoundError`` when that stack is missing.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

_CHILD_DOC = """
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)

_SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
_CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
_PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def build_doc() -> Document:
    para = Paragraph(
        id="p0",
        revision=0,
        runs=(Run(text="hello world", style=_CHAR),),
        style=_PARA,
    )
    return Document(section=_SECTION, blocks=(para,))
"""

_PREAMBLE = """
import sys


class _Blocker:
    \"\"\"Raise ModuleNotFoundError for the PDF stack before anything imports it.\"\"\"

    def find_spec(self, fullname, path=None, target=None):
        top = fullname.split(".")[0]
        if top in ("reportlab", "fontTools"):
            raise ModuleNotFoundError(f"blocked for packaging test: {fullname}")
        return None


sys.meta_path.insert(0, _Blocker())
for name in list(sys.modules):
    if name.split(".")[0] in ("reportlab", "fontTools"):
        del sys.modules[name]
"""


def _run_child(body: str) -> subprocess.CompletedProcess[str]:
    script = _PREAMBLE + _CHILD_DOC + body
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        env=env,
        check=False,
        timeout=300,
    )


def test_export_pipeline_imports_without_pdf_stack() -> None:
    """import solidwriting.formats.export_pipeline must not load the PDF renderer."""
    result = _run_child(
        """
import solidwriting.formats.export_pipeline as ep
assert "reportlab" not in sys.modules, "reportlab was loaded eagerly"
assert "fontTools" not in sys.modules, "fontTools was loaded eagerly"
print("IMPORT_OK")
"""
    )
    assert result.returncode == 0, result.stderr
    assert "IMPORT_OK" in result.stdout


def test_pdf_export_without_pdf_stack_raises_typed_error() -> None:
    """A missing PDF stack surfaces as ExportFormatUnavailable, not ModuleNotFoundError."""
    result = _run_child(
        """
from solidwriting.formats.export_pipeline import run_export
from solidwriting.formats.export_types import ExportFormatUnavailable

try:
    run_export(build_doc(), "pdf")
except ExportFormatUnavailable as exc:
    print("PDF_UNAVAILABLE", exc.format)
else:
    print("PDF_UNEXPECTED_SUCCESS")
"""
    )
    assert result.returncode == 0, result.stderr
    assert "PDF_UNAVAILABLE pdf" in result.stdout


def test_docx_export_does_not_need_pdf_stack() -> None:
    """DOCX export with no live TOC works with the PDF stack blocked."""
    result = _run_child(
        """
from solidwriting.formats.export_pipeline import run_export

result = run_export(build_doc(), "docx")
assert isinstance(result.bytes, bytes) and len(result.bytes) > 32
print("DOCX_OK")
"""
    )
    assert result.returncode == 0, result.stderr
    assert "DOCX_OK" in result.stdout
