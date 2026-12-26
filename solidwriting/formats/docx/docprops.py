# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""``docProps/core.xml`` and ``docProps/app.xml`` - the package-level document properties OOXML
shows under File > Info > Properties.

Two different treatments on purpose, and both were missing before this module
(exported OOXML files lost their Title/Author/Company on every save):
"""

from __future__ import annotations

from typing import Final
from xml.etree import ElementTree

from unified_libs.xml.write import XML_DECL, el, escape_text

from solidwriting.formats.docx.xml import XmlNode, children, parse_xml, text_of
from solidwriting.model.document import DocProperties

__all__ = [
    "APP_CT",
    "CORE_CT",
    "core_properties_xml",
    "parse_doc_properties",
]

# [Content_Types].xml Override content types for the two parts.
CORE_CT: Final[str] = "application/vnd.openxmlformats-package.core-properties+xml"
APP_CT: Final[str] = "application/vnd.openxmlformats-officedocument.extended-properties+xml"

_CORE_ROOT: Final[str] = "coreProperties"
_APP_ROOT: Final[str] = "Properties"

# ``local child name`` -> ``DocProperties`` field. The table doubles as the
# writer's emit order (ECMA-376 CT_CoreProperties xsd:sequence), so reading and
# writing stay in lockstep.
_CORE_FIELDS: Final[tuple[tuple[str, str], ...]] = (
    ("title", "title"),
    ("subject", "subject"),
    ("creator", "creator"),
    ("keywords", "keywords"),
    ("description", "description"),
    ("lastModifiedBy", "last_modified_by"),
    ("revision", "revision"),
    ("created", "created"),
    ("modified", "modified"),
    ("category", "category"),
    ("contentStatus", "content_status"),
    ("version", "version"),
)

# dcterms:W3CDTF-typed fields carry an ``xsi:type`` OOXML validates.
_W3CDTF_FIELDS: Final[frozenset[str]] = frozenset({"created", "modified"})

_CORE_NS: Final[dict[str, str]] = {
    "xmlns:cp": "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
    "xmlns:dc": "http://purl.org/dc/elements/1.1/",
    "xmlns:dcterms": "http://purl.org/dc/terms/",
    "xmlns:dcmitype": "http://purl.org/dc/dcmitype/",
    "xmlns:xsi": "http://www.w3.org/2001/XMLSchema-instance",
}


def _local(name: str) -> str:
    """``dc:title`` / ``title`` -> ``title`` (prefix remapping is legal)."""
    return name.rsplit(":", 1)[-1]


def _root(nodes: list[XmlNode], local_name: str) -> XmlNode | None:
    for n in nodes:
        if _local(n.tagName) == local_name:
            return n
    return None


def parse_doc_properties(
    core_xml: str | None, app_xml: str | None, custom_xml: str | None = None
) -> DocProperties | None:
    """
    Both parts together; ``None`` when the package carries neither (so the
    model stays untouched and no part is written back).

    Malformed or unexpected XML reads as absent rather than raising - a
    property bag is never worth failing an import over.
    """
    kw: dict[str, str] = {}
    if core_xml is not None:
        core = _root(_safe(core_xml, "docProps/core.xml"), _CORE_ROOT)
        if core is not None:
            kw.update(_read_core(core))
    if app_xml is not None:
        app = _root(_safe(app_xml, "docProps/app.xml"), _APP_ROOT)
        if app is not None:
            # Raw echo - the root check above is the only validation.
            kw["app_xml"] = app_xml
    if custom_xml is not None and valid_custom_properties(custom_xml):
        kw["custom_xml"] = custom_xml
    if not kw:
        return None
    return DocProperties(**kw)


def valid_custom_properties(xml: str) -> bool:
    """Check the custom properties root and reject relationship-bearing XML."""
    if "<!DOCTYPE" in xml.upper():
        return False
    try:
        root = ElementTree.fromstring(xml)
    except (ElementTree.ParseError, ValueError):
        return False
    if root.tag != "{http://schemas.openxmlformats.org/officeDocument/2006/custom-properties}Properties":
        return False
    rel_ns = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
    strict_rel_ns = "{http://purl.oclc.org/ooxml/officeDocument/relationships}"
    return not any(
        name.startswith((rel_ns, strict_rel_ns))
        for node in root.iter()
        for name in node.attrib
    )


def _safe(text: str, part: str) -> list[XmlNode]:
    # A property bag is never worth failing an import over: unparsable XML
    # reads exactly like an absent part.
    try:
        return parse_xml(text, part)
    except Exception:
        return []


def _read_core(core: XmlNode) -> dict[str, str]:
    out: dict[str, str] = {}
    wanted = dict(_CORE_FIELDS)
    for child in children(core):
        field = wanted.get(_local(child.tagName))
        if field is None:
            continue
        value = text_of(child)
        # ``<dc:title/>`` and an empty element are "no value" - modelling ""
        # would emit a pointless empty element on the way back out.
        if value:
            out[field] = value
    return out


def core_properties_xml(props: DocProperties) -> str | None:
    """
    ``docProps/core.xml`` for the set fields, or ``None`` when none are -
    in which case the package must not grow a core part it never had.
    """
    parts: list[str] = []
    for tag, field in _CORE_FIELDS:
        value = getattr(props, field)
        if value is None:
            continue
        if field in _W3CDTF_FIELDS:
            parts.append(
                el(f"dcterms:{tag}", {"xsi:type": "dcterms:W3CDTF"}, escape_text(value))
            )
        else:
            prefix = "dc" if tag in ("title", "subject", "creator", "description") else "cp"
            parts.append(el(f"{prefix}:{tag}", None, escape_text(value)))
    if not parts:
        return None
    return XML_DECL + el("cp:coreProperties", _CORE_NS, "".join(parts))
