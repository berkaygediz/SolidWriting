# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Synthesize minimal-but-real.docx archives in memory. Real zips via stdlib ``zipfile``."""

from __future__ import annotations

import base64
import io
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

# ruff: noqa: E501 - verbatim XML fixture literals; one attribute per line.

CONTENT_TYPES_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" \
ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""


def document_xml(body: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )


def make_docx(parts: Mapping[str, str | bytes]) -> bytes:
    """
    Encode text as UTF-8; identical bytes to the fixture writer.
    """
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in parts.items():
            zf.writestr(name, content if isinstance(content, bytes) else content.encode("utf-8"))
    return buf.getvalue()


PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


def header_part_xml(content: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">{content}</w:hdr>"""


def footer_part_xml(content: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">{content}</w:ftr>"""


@dataclass(frozen=True, slots=True)
class RelTypes:
    """
    Attribute names keep the fixture keys verbatim; values are the relationship
    type URIs OOXML writes.
    """

    image: str
    header: str
    footer: str
    styles: str
    numbering: str
    hyperlink: str
    footnotes: str
    endnotes: str
    settings: str


REL_TYPES = RelTypes(
    image="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
    header="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header",
    footer="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer",
    styles="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles",
    numbering="http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering",
    hyperlink="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
    footnotes="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes",
    endnotes="http://schemas.openxmlformats.org/officeDocument/2006/relationships/endnotes",
    settings="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings",
)


@dataclass(frozen=True, slots=True)
class RelSpec:

    id: str
    type: str
    target: str
    external: bool = False


def rels_xml(rels: Sequence[RelSpec]) -> str:
    entries = "".join(
        f'<Relationship Id="{r.id}" Type="{r.type}" Target="{r.target}"'
        + (' TargetMode="External"' if r.external else "")
        + "/>"
        for r in rels
    )
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{entries}</Relationships>"""


def drawing_xml(
    rel_id: str,
    cx_emu: int,
    cy_emu: int,
    anchored: bool = False,
    blip_ref: str = "embed",
) -> str:
    """
    Minimal DrawingML inline/anchored image (namespaces left undeclared - the tolerant parser
    matches qualified names directly, same as OOXML output parsing).
    ``blip_ref`` selects r:embed (embedded bytes, default) or r:link ("Link to
    File" images whose bytes live outside the package, via a
    TargetMode="External" rel).
    """
    tag = "wp:anchor" if anchored else "wp:inline"
    blip_attr = "r:link" if blip_ref == "link" else "r:embed"
    return (
        f'<w:drawing><{tag}><wp:extent cx="{cx_emu}" cy="{cy_emu}"/>'
        f'<a:graphic><a:graphicData><pic:pic><pic:blipFill><a:blip {blip_attr}="{rel_id}"/>'
        f"</pic:blipFill></pic:pic></a:graphicData></a:graphic>"
        f"</{tag}></w:drawing>"
    )


def simple_docx(body: str) -> bytes:
    return make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(body),
        }
    )


def styles_part_xml(styles: str, doc_defaults: str = "") -> str:
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">{doc_defaults}{styles}</w:styles>"""


THEME_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="Office">
  <a:themeElements>
    <a:clrScheme name="Office">
      <a:dk1><a:sysClr val="windowText" lastClr="000000"/></a:dk1>
      <a:lt1><a:sysClr val="window" lastClr="FFFFFF"/></a:lt1>
      <a:dk2><a:srgbClr val="44546A"/></a:dk2>
      <a:lt2><a:srgbClr val="E7E6E6"/></a:lt2>
      <a:accent1><a:srgbClr val="4472C4"/></a:accent1>
      <a:accent2><a:srgbClr val="ED7D31"/></a:accent2>
      <a:hlink><a:srgbClr val="0563C1"/></a:hlink>
      <a:folHlink><a:srgbClr val="954F72"/></a:folHlink>
    </a:clrScheme>
    <a:fontScheme name="Office">
      <a:majorFont><a:latin typeface="Calibri Light"/></a:majorFont>
      <a:minorFont><a:latin typeface="Calibri"/></a:minorFont>
    </a:fontScheme>
  </a:themeElements>
</a:theme>"""


def styled_docx(body: str, styles_xml: str | None = None, theme_xml: str = THEME_XML) -> bytes:
    """
    Passing ``styles_xml`` adds the styles part and its rId1 relationship;
    the theme part (rId2) is always present.
    """
    parts: dict[str, str] = {
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document_xml(body),
    }
    rels: list[str] = []
    if styles_xml is not None:
        parts["word/styles.xml"] = styles_xml
        rels.append(
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
            'Target="styles.xml"/>'
        )
    parts["word/theme/theme1.xml"] = theme_xml
    rels.append(
        '<Relationship Id="rId2" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" '
        'Target="theme/theme1.xml"/>'
    )
    parts["word/_rels/document.xml.rels"] = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{"".join(rels)}</Relationships>"""
    return make_docx(parts)
