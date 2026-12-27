# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Shared state and constants for OpenDocument Text import."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit

from unified_libs.math.math_ast import MathEquation
from unified_libs.ooxml.charts import ChartSpec

from solidwriting.formats.docx.types import MediaCollector, WarningSink
from solidwriting.formats.odt._namespaces import (
    _DRAW,
    _FO,
    _LOEXT,
    _STYLE,
    _SVG,
    _TEXT,
    _XLINK,
)
from solidwriting.model.document import NoteBlock, TabStop
from solidwriting.model.lists import ListDefinition

_NUMBER_RE = re.compile(r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*([a-zA-Z%]*)\s*$")
_MAX_REPEAT = 1024
_MAX_PICTURE_PART_BYTES = 32 * 1024 * 1024
_MAX_PICTURE_TOTAL_BYTES = 128 * 1024 * 1024
_MAX_PICTURE_PARTS = 2048
_MAX_MATH_OBJECT_PART_BYTES = 4 * 1024 * 1024
_MAX_MATH_OBJECT_TOTAL_BYTES = 64 * 1024 * 1024
_MAX_MATH_OBJECT_PARTS = 1024
_MATH_OBJECT_NAME_RE = re.compile(r"^Object [1-9][0-9]*$")
_PAGE_IMAGE_FRAME_PROPERTIES = frozenset(
    (
        f"{_DRAW}|name",
        f"{_DRAW}|style-name",
        f"{_DRAW}|z-index",
        f"{_TEXT}|anchor-type",
        f"{_TEXT}|anchor-page-number",
        f"{_SVG}|x",
        f"{_SVG}|y",
        f"{_SVG}|width",
        f"{_SVG}|height",
    )
)
_PAGE_IMAGE_PROPERTIES = frozenset(
    (
        f"{_XLINK}|href",
        f"{_XLINK}|type",
        f"{_XLINK}|show",
        f"{_XLINK}|actuate",
        f"{_DRAW}|mime-type",
        f"{_LOEXT}|mime-type",
    )
)
_PAGE_IMAGE_GRAPHIC_PROPERTIES = {
    f"{_STYLE}|horizontal-pos": "from-left",
    f"{_STYLE}|horizontal-rel": "page",
    f"{_STYLE}|vertical-pos": "from-top",
    f"{_STYLE}|vertical-rel": "page",
    f"{_STYLE}|wrap": "run-through",
}
_CHARACTER_IMAGE_GRAPHIC_PROPERTIES = {
    f"{_STYLE}|horizontal-pos": "from-left",
    f"{_STYLE}|horizontal-rel": "paragraph",
    f"{_STYLE}|vertical-pos": "from-top",
    f"{_STYLE}|vertical-rel": "paragraph",
    f"{_STYLE}|wrap": "run-through",
}
_CHARACTER_PAGE_IMAGE_GRAPHIC_PROPERTIES = {
    **_CHARACTER_IMAGE_GRAPHIC_PROPERTIES,
    f"{_STYLE}|vertical-rel": "page",
}
_CHARACTER_IMAGE_IGNORED_PROPERTIES = frozenset(
    f"{namespace}|{local}"
    for namespace, locals_ in (
        (
            _STYLE,
            (
                "run-through",
                "number-wrapped-paragraphs",
                "mirror",
                "flow-with-text",
                "wrap-contour",
                "background-transparency",
            ),
        ),
        (
            _FO,
            (
                "margin-left",
                "margin-right",
                "margin-top",
                "margin-bottom",
                "padding",
                "border",
                "clip",
                "background-color",
                "background-transparency",
                "wrap-option",
            ),
        ),
        (
            _DRAW,
            (
                "shadow-offset-x",
                "shadow-offset-y",
                "start-line-spacing-horizontal",
                "start-line-spacing-vertical",
                "end-line-spacing-horizontal",
                "end-line-spacing-vertical",
                "fill",
                "fill-color",
                "luminance",
                "contrast",
                "red",
                "green",
                "blue",
                "gamma",
                "color-inversion",
                "image-opacity",
                "color-mode",
            ),
        ),
        (
            _SVG,
            (
                "x",
                "y",
                "stroke-color",
            ),
        ),
        (_TEXT, ("anchor-type",)),
    )
    for local in locals_
)


@dataclass(frozen=True, slots=True)
class _Style:
    family: str
    parent: str | None
    text: dict[str, str]
    paragraph: dict[str, str]
    cell: dict[str, str] = field(default_factory=dict)
    graphic: dict[str, str] = field(default_factory=dict)
    row: dict[str, str] = field(default_factory=dict)
    column: dict[str, str] = field(default_factory=dict)
    table: dict[str, str] = field(default_factory=dict)
    master_page_name: str | None = None
    section_columns: tuple[int, float] | None = None
    tab_stops: tuple[TabStop, ...] | None = None


@dataclass(slots=True)
class _ImportState:
    styles: dict[tuple[str, str], _Style]
    defaults: dict[str, _Style]
    warnings: WarningSink
    media_collector: MediaCollector | None = None
    serial: int = 0
    pictures: dict[str, tuple[bytes, str]] = field(default_factory=dict)
    flat_pictures: dict[int, tuple[bytes, str]] = field(default_factory=dict)
    math_objects: dict[str, MathEquation] = field(default_factory=dict)
    chart_objects: dict[str, ChartSpec] = field(default_factory=dict)
    block_master_pages: dict[str, str] = field(default_factory=dict)
    has_continuous_section: bool = False
    flat_math_objects: dict[int, MathEquation] = field(default_factory=dict)
    list_styles: dict[str, ListDefinition | None] = field(default_factory=dict)
    font_faces: dict[str, str] = field(default_factory=dict)
    lists: dict[str, ListDefinition] = field(default_factory=dict)
    last_list_by_style: dict[str, str] = field(default_factory=dict)
    lists_by_xml_id: dict[str, str] = field(default_factory=dict)
    footnotes: dict[str, tuple[NoteBlock, ...]] = field(default_factory=dict)
    endnotes: dict[str, tuple[NoteBlock, ...]] = field(default_factory=dict)
    note_depth: int = 0
    cell_text_props: dict[str, str] | None = None

    def next_id(self, prefix: str) -> str:
        self.serial += 1
        return f"odt-{prefix}-{self.serial}"


def _safe_math_object_path(href: str) -> str | None:
    """Return the content part for a safe, package-local ODF object reference."""
    parsed = urlsplit(href)
    if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
        return None
    decoded = unquote(parsed.path)
    if not decoded or decoded.startswith("/") or "\\" in decoded or "\x00" in decoded:
        return None
    parts = decoded.split("/")
    if any(part == ".." for part in parts):
        return None
    normalized = tuple(part for part in parts if part not in ("", "."))
    if len(normalized) == 1 and _MATH_OBJECT_NAME_RE.fullmatch(normalized[0]):
        return f"{normalized[0]}/content.xml"
    if (
        len(normalized) == 2
        and _MATH_OBJECT_NAME_RE.fullmatch(normalized[0])
        and normalized[1] == "content.xml"
    ):
        return f"{normalized[0]}/content.xml"
    return None
