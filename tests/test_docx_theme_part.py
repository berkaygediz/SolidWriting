# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Theme part round trip: the verbatim theme1.xml survives a save cycle.

OOXML's theme carries the colour scheme and font scheme behind every
w:asciiTheme/w:themeColor reference. SolidWriting resolves it at import time
for style resolution, but it never interprets the theme itself, so the raw
subtree is kept on the model and re-emitted as word/theme/theme1.xml on export.
A package without the part gains nothing.
"""

from __future__ import annotations

import io
import zipfile

from docx_fixture import RelSpec, make_docx, rels_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx

_BODY = "<w:p><w:r><w:t>a</w:t></w:r></w:p>"

_THEME = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="TestTheme">'
    "<a:themeElements>"
    '<a:clrScheme name="TestScheme">'
    '<a:accent1><a:srgbClr val="112233"/></a:accent1>'
    "</a:clrScheme>"
    '<a:fontScheme name="TestFonts">'
    '<a:majorFont><a:latin typeface="MajorFace"/></a:majorFont>'
    '<a:minorFont><a:latin typeface="MinorFace"/></a:minorFont>'
    "</a:fontScheme>"
    "</a:themeElements>"
    "</a:theme>\n"
)
_THEME_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme"
_THEME_CT = "application/vnd.openxmlformats-officedocument.theme+xml"


def _doc(body: str = _BODY, theme: str | None = _THEME) -> bytes:
    parts: dict[str, str] = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.'
            'wordprocessingml.document.main+xml"/>'
            + (
                f'<Override PartName="/word/theme/theme1.xml" ContentType="{_THEME_CT}"/>'
                if theme is not None
                else ""
            )
            + "</Types>"
        ),
        "word/document.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body>{body}</w:body></w:document>"
        ),
        "word/_rels/document.xml.rels": rels_xml(
            [RelSpec(id="rIdT1", type=_THEME_REL, target="theme/theme1.xml")]
        )
        if theme is not None
        else rels_xml([]),
    }
    if theme is not None:
        parts["word/theme/theme1.xml"] = theme
    return make_docx(parts)


def _read(data: bytes, name: str) -> str | None:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        try:
            return zf.read(name).decode("utf-8")
        except KeyError:
            return None


def test_theme_part_survives_the_round_trip() -> None:
    doc = run_import(_doc()).doc
    assert doc.theme_xml is not None
    assert 'name="TestTheme"' in doc.theme_xml
    out = write_docx(doc)
    xml = _read(out.bytes, "word/theme/theme1.xml")
    assert xml is not None
    assert 'typeface="MinorFace"' in xml  # the author's font scheme preserved verbatim
    assert 'val="112233"' in xml  # the author's colour scheme preserved verbatim
    ct = _read(out.bytes, "[Content_Types].xml")
    rels = _read(out.bytes, "word/_rels/document.xml.rels")
    assert ct is not None and _THEME_CT in ct
    assert rels is not None and _THEME_REL in rels


def test_absent_theme_part_stays_absent() -> None:
    doc = run_import(_doc(theme=None)).doc
    assert doc.theme_xml is None
    out = write_docx(doc)
    assert _read(out.bytes, "word/theme/theme1.xml") is None
    ct = _read(out.bytes, "[Content_Types].xml")
    assert ct is not None and _THEME_CT not in ct


def test_theme_payload_is_re_emitted_verbatim() -> None:
    odd = _THEME.replace("MajorFace", "OdDFaCe")
    doc = run_import(_doc(theme=odd)).doc
    out = write_docx(doc)
    xml = _read(out.bytes, "word/theme/theme1.xml")
    assert xml is not None
    assert "OdDFaCe" in xml  # content is not interpreted on the way through
