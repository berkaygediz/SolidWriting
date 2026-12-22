# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Read and write the ``word/styles.xml`` part."""

from __future__ import annotations

from collections.abc import Mapping

from unified_libs.xml.write import WML_NS, XML_DECL, el

from solidwriting.formats.docx.style_props import (
    partial_p_pr_xml,
    partial_r_pr_xml,
    table_style_xml,
)
from solidwriting.model.stylesheet import Stylesheet, style_type
from solidwriting.model.table_styles import TableStyle

__all__ = ["styles_xml"]


def styles_xml(
    sheet: Stylesheet | None,
    table_styles: Mapping[str, TableStyle] | None = None,
) -> str:
    named = ""
    for s in (sheet.styles if sheet is not None else ()):
        is_char = style_type(s) == "character"
        attrs: dict[str, str] = {
            "w:type": "character" if is_char else "paragraph",
            "w:styleId": s.id,
        }
        if not is_char and sheet is not None and s.id == sheet.default_style_id:
            attrs["w:default"] = "1"
        body = (
            el("w:name", {"w:val": s.name})
            + (el("w:basedOn", {"w:val": s.based_on}) if s.based_on else "")
            # CT_Style order: next/link follow basedOn and precede qFormat.
            + (el("w:next", {"w:val": s.next_style}) if s.next_style else "")
            + (el("w:link", {"w:val": s.linked_style}) if s.linked_style else "")
            # CT_Style order: qFormat sits after the uiPriority/hidden flags and
            # before pPr/rPr.
            + (el("w:qFormat") if s.quick else "")
            + ("" if is_char else partial_p_pr_xml(s.para))
            + partial_r_pr_xml(s.char)
        )
        named += el("w:style", attrs, body)
    tables = "".join(table_style_xml(t) for t in table_styles.values()) if table_styles else ""
    # Document defaults captured verbatim at import time re-emit as the lowest-
    # priority layer, before any style definition (schema order: docDefaults is
    # the first child of w:styles); latentStyles, when captured, follows it
    # immediately (the second child of w:styles).
    defaults = sheet.doc_defaults_xml if sheet is not None and sheet.doc_defaults_xml else ""
    latent = sheet.latent_styles_xml if sheet is not None and sheet.latent_styles_xml else ""
    return XML_DECL + el("w:styles", WML_NS, defaults + latent + named + tables)
