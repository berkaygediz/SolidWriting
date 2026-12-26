# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""XML node and attribute helpers for OpenDocument Text import."""

from __future__ import annotations

from collections.abc import Iterable, Iterator

from unified_libs.xml.model import XmlNode
from unified_libs.xml.reader import XmlError, parse_strict

from solidwriting.formats.docx.types import ImportError, WarningSink
from solidwriting.formats.odt._namespaces import _FO, _SVG

#: Legacy W3C namespace URIs emitted by older ODF generators for XSL-FO and SVG.
_NAMESPACE_ALIASES: dict[str, str] = {
    "http://www.w3.org/1999/XSL/Format": _FO,
    "http://www.w3.org/2000/svg": _SVG,
}


def _parse_xml(
    text: str, part: str, warnings: WarningSink | None = None
) -> list[XmlNode | str]:
    try:
        return parse_strict(text)
    except XmlError as exc:
        message = f"Malformed {part}: {exc}"
        if warnings is not None:
            warnings.add(f"odt-malformed-{part}", message)
        raise ImportError("MALFORMED_XML", message) from None


def _first_node(nodes: Iterable[XmlNode | str]) -> XmlNode | None:
    return next(
        (
            node
            for node in nodes
            if isinstance(node, XmlNode) and not node.tagName.startswith("?")
        ),
        None,
    )


def _local(name: str) -> str:
    return name.rsplit(":", 1)[-1]


def _namespaces(root: XmlNode) -> dict[str, str]:
    out: dict[str, str] = {}
    for name, value in root.attributes.items():
        canonical = _NAMESPACE_ALIASES.get(value, value)
        if name == "xmlns":
            out[""] = canonical
        elif name.startswith("xmlns:"):
            out[name.split(":", 1)[1]] = canonical
    return out


def _is(node: XmlNode | str, namespace: str, local: str, ns: dict[str, str]) -> bool:
    if not isinstance(node, XmlNode):
        return False
    prefix, sep, name = node.tagName.partition(":")
    return (ns.get(prefix if sep else "") == namespace) and (
        name if sep else prefix
    ) == local


def _in_namespace(node: XmlNode | str, namespace: str, ns: dict[str, str]) -> bool:
    if not isinstance(node, XmlNode):
        return False
    prefix, sep, _ = node.tagName.partition(":")
    return ns.get(prefix if sep else "") == namespace


def _attr(
    node: XmlNode,
    namespace: str,
    local: str,
    ns: dict[str, str],
) -> str | None:
    for name, value in node.attributes.items():
        prefix, sep, attr_name = name.partition(":")
        if (ns.get(prefix if sep else "") == namespace) and (
            attr_name if sep else prefix
        ) == local:
            return value
    return None


def _elements(nodes: Iterable[XmlNode | str]) -> Iterator[XmlNode]:
    return (node for node in nodes if isinstance(node, XmlNode))


def _find_child(
    node: XmlNode, namespace: str, local: str, ns: dict[str, str]
) -> XmlNode | None:
    return next(
        (
            child
            for child in _elements(node.children)
            if _is(child, namespace, local, ns)
        ),
        None,
    )


def _find_descendant(
    node: XmlNode, namespace: str, local: str, ns: dict[str, str]
) -> XmlNode | None:
    for child in _elements(node.children):
        if _is(child, namespace, local, ns):
            return child
        found = _find_descendant(child, namespace, local, ns)
        if found is not None:
            return found
    return None


def _descendants(
    node: XmlNode, namespace: str, local: str, ns: dict[str, str]
) -> Iterator[XmlNode]:
    for child in _elements(node.children):
        if _is(child, namespace, local, ns):
            yield child
        yield from _descendants(child, namespace, local, ns)


def _only_known_attributes(
    node: XmlNode, ns: dict[str, str], allowed: frozenset[str]
) -> bool:
    for name in node.attributes:
        prefix, sep, local = name.partition(":")
        namespace = ns.get(prefix if sep else "")
        key = f"{namespace}|{local if sep else prefix}"
        if namespace is None or key not in allowed:
            return False
    return True


def _int_attr(node: XmlNode, namespace: str, name: str, ns: dict[str, str]) -> int | None:
    value = _attr(node, namespace, name, ns)
    try:
        return None if value is None else int(value)
    except ValueError:
        return None
