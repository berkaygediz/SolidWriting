# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Parse ODF page layout, section settings, and spacing defaults."""

from __future__ import annotations

import re

from unified_libs.xml.model import XmlNode

from solidwriting.formats.odt._import_impl.styles import _length
from solidwriting.formats.odt._import_impl.xml_helpers import (
    _attr,
    _descendants,
    _find_child,
    _find_descendant,
    _namespaces,
)
from solidwriting.formats.odt._namespaces import _FO, _STYLE
from solidwriting.model.document import PageMargins, SectionProps


def _odt_additive_paragraph_spacing(settings_bytes: bytes | None) -> bool:
    """Return False when ODT settings.xml sets AddParaTableSpacing=false."""
    if not settings_bytes:
        return True
    try:
        text = settings_bytes.decode("utf-8", errors="ignore")
    except Exception:
        return True
    match = re.search(
        r'<[^>\s]*config-item\b[^>]*name="AddParaTableSpacing"[^>]*>([^<]+)<',
        text,
    )
    if match is not None and match.group(1).strip().lower() == "false":
        return False
    return True


_ODF_DEFAULT_A4_WIDTH_PX = 21.0 * 96.0 / 2.54
_ODF_DEFAULT_A4_HEIGHT_PX = 29.7 * 96.0 / 2.54
_ODF_DEFAULT_MARGIN_PX = 2.0 * 96.0 / 2.54


def _parse_page_section(
    root: XmlNode | None,
    *,
    master_page_name: str | None = None,
) -> SectionProps:
    width, height = 816.0, 1056.0
    margins = PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0)
    header_distance = footer_distance = None
    if root is None:
        return SectionProps(
            _ODF_DEFAULT_A4_WIDTH_PX,
            _ODF_DEFAULT_A4_HEIGHT_PX,
            PageMargins(
                top=_ODF_DEFAULT_MARGIN_PX,
                right=_ODF_DEFAULT_MARGIN_PX,
                bottom=_ODF_DEFAULT_MARGIN_PX,
                left=_ODF_DEFAULT_MARGIN_PX,
            ),
        )
    ns = _namespaces(root)
    layouts = {
        _attr(node, _STYLE, "name", ns): node
        for node in _descendants(root, _STYLE, "page-layout", ns)
        if _attr(node, _STYLE, "name", ns) is not None
    }
    if not layouts:
        return SectionProps(
            _ODF_DEFAULT_A4_WIDTH_PX,
            _ODF_DEFAULT_A4_HEIGHT_PX,
            PageMargins(
                top=_ODF_DEFAULT_MARGIN_PX,
                right=_ODF_DEFAULT_MARGIN_PX,
                bottom=_ODF_DEFAULT_MARGIN_PX,
                left=_ODF_DEFAULT_MARGIN_PX,
            ),
        )
    master: XmlNode | None = None
    if master_page_name:
        for mp in _descendants(root, _STYLE, "master-page", ns):
            if _attr(mp, _STYLE, "name", ns) == master_page_name:
                master = mp
                break
    if master is None:
        master = _find_descendant(root, _STYLE, "master-page", ns)
    layout_name = None if master is None else _attr(master, _STYLE, "page-layout-name", ns)
    layout = layouts.get(layout_name) or next(iter(layouts.values()), None)

    def band_properties(name: str) -> tuple[XmlNode | None, XmlNode | None]:
        layout_style = (
            None if layout is None else _find_child(layout, _STYLE, f"{name}-style", ns)
        )
        layout_props = (
            None
            if layout_style is None
            else _find_child(layout_style, _STYLE, "header-footer-properties", ns)
        )
        master_style = (
            None if master is None else _find_child(master, _STYLE, f"{name}-style", ns)
        )
        master_props = (
            None
            if master_style is None
            else _find_child(master_style, _STYLE, "header-footer-properties", ns)
        )
        return layout_props, layout_props if layout_props is not None else master_props

    header_layout_props, header_props = band_properties("header")
    footer_layout_props, footer_props = band_properties("footer")
    if header_props is not None:
        header_distance = _length(_attr(header_props, _FO, "margin-bottom", ns))
    if footer_props is not None:
        footer_distance = _length(_attr(footer_props, _FO, "margin-top", ns))
    if layout is not None:
        props = _find_child(layout, _STYLE, "page-layout-properties", ns)
        if props is not None:
            page_width = _length(_attr(props, _FO, "page-width", ns))
            page_height = _length(_attr(props, _FO, "page-height", ns))
            if page_width is not None:
                width = page_width
            if page_height is not None:
                height = page_height
            top = _length(_attr(props, _FO, "margin-top", ns))
            right = _length(_attr(props, _FO, "margin-right", ns))
            bottom = _length(_attr(props, _FO, "margin-bottom", ns))
            left = _length(_attr(props, _FO, "margin-left", ns))
            header_min_height = (
                None
                if header_layout_props is None
                else _length(_attr(header_layout_props, _FO, "min-height", ns))
            )
            footer_min_height = (
                None
                if footer_layout_props is None
                else _length(_attr(footer_layout_props, _FO, "min-height", ns))
            )
            margins = PageMargins(
                top=(
                    margins.top
                    if top is None
                    else top + (header_min_height or 0.0)
                ),
                right=margins.right if right is None else right,
                bottom=(
                    margins.bottom
                    if bottom is None
                    else bottom + (footer_min_height or 0.0)
                ),
                left=margins.left if left is None else left,
            )
            # Keep accepting early packages emitted by the initial subset
            # writer, which placed these properties below page-layout-properties.
            legacy_band_props = _find_descendant(
                layout, _STYLE, "header-footer-properties", ns
            )
            if legacy_band_props is not None:
                if header_distance is None:
                    header_distance = _length(
                        _attr(legacy_band_props, _FO, "margin-bottom", ns)
                    )
                if footer_distance is None:
                    footer_distance = _length(
                        _attr(legacy_band_props, _FO, "margin-top", ns)
                    )
    return SectionProps(
        page_width_px=width,
        page_height_px=height,
        margin_px=margins,
        header_distance_px=header_distance,
        footer_distance_px=footer_distance,
    )
