# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Resolve SVG extension names in the parser's prefix-preserving XML trees."""

from __future__ import annotations

from unified_libs.xml.model import XmlNode

SVG_NS = "http://schemas.microsoft.com/office/drawing/2016/SVG/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
SVG_EXTENSION_URI = "{96DAC541-7B7A-43D3-8B79-37D633B846F1}"
_MARKER = "{solidwriting-internal}svgBlip"
_EMBED = "{solidwriting-internal}embed"


def namespaces(attrs: dict[str, str], inherited: dict[str, str] | None = None) -> dict[str, str]:
    result = dict(inherited or {})
    for name, value in attrs.items():
        if name == "xmlns":
            result[""] = value
        elif name.startswith("xmlns:"):
            result[name[6:]] = value
    return result


def _expanded(name: str, bindings: dict[str, str], *, attribute: bool = False) -> tuple[str, str]:
    prefix, separator, local = name.partition(":")
    if separator:
        return bindings.get(prefix, ""), local
    return ("" if attribute else bindings.get("", "")), prefix


def normalize_svg_nodes(node: XmlNode, inherited: dict[str, str]) -> XmlNode:
    """Mark only SVG names and relationship attributes bound to the correct URI."""
    bindings = namespaces(node.attributes, inherited)
    tag = node.tagName
    attrs = node.attributes
    if _expanded(tag, bindings) == (SVG_NS, "svgBlip"):
        tag = _MARKER
        attrs = dict(attrs)
        for name, value in node.attributes.items():
            if _expanded(name, bindings, attribute=True) == (REL_NS, "embed"):
                attrs[_EMBED] = value
                break
    children = tuple(
        normalize_svg_nodes(child, bindings) if isinstance(child, XmlNode) else child
        for child in node.children
    )
    return XmlNode(tagName=tag, attributes=attrs, children=children)


def svg_embed(blip: XmlNode) -> str | None:
    """Find the standard SVG extension on a fallback blip."""
    for ext_list in blip.children:
        if not isinstance(ext_list, XmlNode) or ext_list.tagName != "a:extLst":
            continue
        for ext in ext_list.children:
            if not isinstance(ext, XmlNode) or ext.tagName != "a:ext":
                continue
            if ext.attributes.get("uri", "").upper() != SVG_EXTENSION_URI:
                continue
            for item in ext.children:
                if isinstance(item, XmlNode) and item.tagName == _MARKER:
                    return item.attributes.get(_EMBED, "")
    return None
