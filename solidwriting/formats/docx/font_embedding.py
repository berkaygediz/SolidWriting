# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""DOCX font embedding (Axis B) — build the parts that Word needs to render
Arabic/Hebrew/Hangul/CJK text on a machine without the bundled faces.

Scope: ONLY the bundled fallback Regular faces (``Noto Sans Arabic``, ``Noto Sans Hebrew``,
``Noto Sans KR``, ``Noto Sans SC``), only when the document text actually uses those scripts,
only in the Regular style. The document's own clones (Arimo, Gelasio, ...) and custom fonts
are NOT embedded — that is a separate decision with its own licensing scope.
"""

from __future__ import annotations

from dataclasses import dataclass

from unified_libs.odttf import new_font_key, obfuscate_odttf

__all__ = [
    "EmbeddedFace",
    "EmbeddingParts",
    "build_embedding",
    "font_table_xml",
]

_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
_MC = 'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
_R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '

_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_ODTTF_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.obfuscatedFont"
ODTTF_CONTENT_TYPE = _ODTTF_CONTENT_TYPE

_XML_DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'


@dataclass(frozen=True, slots=True)
class EmbeddedFace:
    family_name: str
    filename: str
    data: bytes
    panose: str  # 20-hex-digit ST_LongHexNumber
    charset: int  # ST_TextCharset as a BYTE (written as hex)
    family_class: int  # ST_FontFamily
    pitch: int  # ST_PitchFamily
    usb0: str
    usb1: str
    usb2: str
    usb3: str
    csb0: str
    csb1: str
    font_key: str = ""  # w:fontKey GUID string incl. dashes; "" = generate


@dataclass(frozen=True, slots=True)
class EmbeddingParts:
    """The extra parts/relationships the writer must add for Axis B."""

    font_table_xml: str
    font_table_rels_xml: str
    odttf_parts: tuple[tuple[str, bytes], ...]
    font_table_rels: tuple[tuple[str, str], ...]  # relationship id -> part
    document_relationship_target: str
    odttf_extension: tuple[str, str]  # ("odttf", content type) for the Default


def _guid_nodashes(key: str) -> str:
    return key.replace("-", "")


def build_embedding(faces: tuple[EmbeddedFace, ...]) -> EmbeddingParts:
    """Render the odttf/fontTable parts for the chosen faces."""

    # Backfill a fresh fontKey for any face that shipped without one; the
    # caller is free to pre-assign keys (deterministic tests), but the writer
    # always needs a GUID.
    keys: list[str] = []
    parts: list[tuple[str, bytes]] = []
    rels: list[str] = []
    rel_map: list[tuple[str, str]] = []
    lines: list[str] = [_table_open()]
    for i, face in enumerate(faces, start=1):
        rid = f"rId{i}"
        key = face.font_key or new_font_key()
        keys.append(key)
        ntd = _guid_nodashes(key)
        part_name = f"word/fonts/{ntd}.odttf"
        usb = (face.usb0, face.usb1, face.usb2, face.usb3)
        csb = (face.csb0, face.csb1)
        lines.append(f'<w:font w:name="{face.family_name}">')
        lines.append(f'<w:panose1 w:val="{face.panose}"/>')
        lines.append(f'<w:charset w:val="{face.charset:02X}"/>')
        lines.append(f'<w:family w:val="{face.family_class:02X}"/>')
        lines.append(f'<w:pitch w:val="{face.pitch:02X}"/>')
        lines.append(
            f'<w:sig w:usb0="{usb[0]}" w:usb1="{usb[1]}" w:usb2="{usb[2]}" '
            f'w:usb3="{usb[3]}" w:csb0="{csb[0]}" w:csb1="{csb[1]}"/>'
        )
        lines.append(
            f'<w:embedRegular r:id="{rid}" w:fontKey="{{{key}}}" '
            f'w:subsetted="false"/>'
        )
        lines.append("</w:font>")
        rels.append(
            f'<Relationship Id="{rid}" '
            f'Type="{_REL}/font" '
            f'Target="fonts/{ntd}.odttf"/>'
        )
        rel_map.append((rid, part_name))
        parts.append((part_name, obfuscate_odttf(face.data, key)))
    lines.append("</w:fonts>")
    return EmbeddingParts(
        font_table_xml=_XML_DECL + "".join(lines),
        font_table_rels_xml=(
            _XML_DECL
            + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(rels)
            + "</Relationships>"
        ),
        odttf_parts=tuple(parts),
        font_table_rels=tuple(rel_map),
        document_relationship_target="fontTable.xml",
        odttf_extension=("odttf", _ODTTF_CONTENT_TYPE),
    )


def _table_open() -> str:
    return (
        f'<w:fonts {_W}{_MC}{_R}'
        'mc:Ignorable="w14" '
        'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml">'
    )


def font_table_xml(
    faces: tuple[EmbeddedFace, ...] | None = None,
) -> str:
    """Render just the fontTable part; convenience alias for tests/inspection."""
    if faces is None:
        return _XML_DECL + _table_open() + "</w:fonts>"
    return build_embedding(faces).font_table_xml
