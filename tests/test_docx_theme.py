# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for theme1.xml decoding."""

from __future__ import annotations

import pytest

from solidwriting.formats.docx.theme import EMPTY_THEME, parse_theme_xml, theme_color, theme_font
from solidwriting.formats.docx.types import ImportError as DocxImportError

THEME_XML = (
    '<?xml version="1.0"?>\n'
    '<a:theme xmlns:a="urn">\n'
    "  <a:themeElements>\n"
    "    <a:fontScheme>\n"
    '      <a:majorFont><a:latin typeface="Calibri Light"/>'
    '<a:ea typeface="Yu Gothic Light"/>'
    '<a:cs typeface="Times New Roman"/></a:majorFont>\n'
    '      <a:minorFont><a:latin typeface="Calibri"/>'
    '<a:ea typeface="Yu Gothic"/><a:cs typeface="Arial"/></a:minorFont>\n'
    "    </a:fontScheme>\n"
    "    <a:clrScheme>\n"
    '      <a:dk1><a:sysClr val="windowText" lastClr="000000"/></a:dk1>\n'
    '      <a:lt1><a:sysClr val="window" lastClr="FFFFFF"/></a:lt1>\n'
    '      <a:dk2><a:srgbClr val="44546A"/></a:dk2>\n'
    '      <a:accent1><a:srgbClr val="4472C4"/></a:accent1>\n'
    '      <a:hlink><a:srgbClr val="0563C1"/></a:hlink>\n'
    "    </a:clrScheme>\n"
    "  </a:themeElements>\n"
    "</a:theme>"
)

# ---------------------------------------------------------------------------


def test_extracts_major_and_minor_latin_typefaces():
    """
    "extracts major and minor latin typefaces"
    """
    t = parse_theme_xml(THEME_XML)
    assert t.major_latin == "Calibri Light"
    assert t.minor_latin == "Calibri"


def test_extracts_east_asian_and_complex_script_typefaces():
    """
    "extracts the East-Asian (a:ea) and complex-script (a:cs) typefaces"
    """
    t = parse_theme_xml(THEME_XML)
    assert t.major_east_asia == "Yu Gothic Light"
    assert t.minor_east_asia == "Yu Gothic"
    assert t.major_complex_script == "Times New Roman"
    assert t.minor_complex_script == "Arial"


def test_extracts_sgbrc_lr_scheme_colors_by_slot_name():
    """
    "extracts srgbClr scheme colors by slot name"
    """
    t = parse_theme_xml(THEME_XML)
    assert t.colors.get("dk2") == "44546A"
    assert t.colors.get("accent1") == "4472C4"


def test_falls_back_to_sys_clr_last_clr_when_there_is_no_srgb_clr():
    """
    "falls back to sysClr lastClr when there is no srgbClr"
    """
    t = parse_theme_xml(THEME_XML)
    assert t.colors.get("dk1") == "000000"
    assert t.colors.get("lt1") == "FFFFFF"


def test_returns_an_empty_theme_when_theme_elements_is_missing():
    """
    "returns an empty theme when themeElements is missing"
    """
    t = parse_theme_xml('<a:theme xmlns:a="urn"></a:theme>')
    assert t.major_latin is None
    assert t.minor_latin is None
    assert len(t.colors) == 0


def test_ignores_an_empty_typeface():
    """
    "ignores an empty typeface=""
    """
    t = parse_theme_xml(
        '<a:theme xmlns:a="urn"><a:themeElements><a:fontScheme>'
        '<a:majorFont><a:latin typeface=""/></a:majorFont>'
        "</a:fontScheme></a:themeElements></a:theme>"
    )
    assert t.major_latin is None


def test_malformed_theme_xml_raises_malformed_xml_import_error():
    with pytest.raises(DocxImportError) as exc:
        parse_theme_xml("<a:theme>")
    assert exc.value.code == "MALFORMED_XML"
    assert str(exc.value).startswith("Failed to parse theme: ")


# ---------------------------------------------------------------------------
THEME = parse_theme_xml(THEME_XML)


def test_resolves_an_aliased_name_to_the_underlying_scheme_slot():
    """
    "resolves an aliased name to the underlying scheme slot"
    """
    # text1 -> dk1, background1 -> lt1, hyperlink -> hlink
    assert theme_color(THEME, "text1") == "000000"
    assert theme_color(THEME, "background1") == "FFFFFF"
    assert theme_color(THEME, "hyperlink") == "0563C1"


def test_resolves_a_direct_non_aliased_slot_name():
    """
    "resolves a direct (non-aliased) slot name"
    """
    assert theme_color(THEME, "accent1") == "4472C4"


def test_returns_absent_for_an_unknown_slot():
    """
    Returns absent for an unknown slot.
    """
    assert theme_color(THEME, "accent6") is None


# ---------------------------------------------------------------------------


def test_maps_major_hansi_ascii_slots_to_the_major_latin_typeface():
    """
    "maps major HAnsi/Ascii slots to the major latin typeface"
    """
    assert theme_font(THEME, "majorHAnsi") == "Calibri Light"
    assert theme_font(THEME, "majorAscii") == "Calibri Light"


def test_maps_minor_hansi_ascii_slots_to_the_minor_latin_typeface():
    """
    "maps minor HAnsi/Ascii slots to the minor latin typeface"
    """
    assert theme_font(THEME, "minorHAnsi") == "Calibri"


def test_maps_eastasia_and_bidi_slots_to_their_own_theme_faces():
    """
    "maps EastAsia / Bidi slots to their own (non-latin) theme faces"
    """
    assert theme_font(THEME, "majorEastAsia") == "Yu Gothic Light"
    assert theme_font(THEME, "minorEastAsia") == "Yu Gothic"
    assert theme_font(THEME, "majorBidi") == "Times New Roman"
    assert theme_font(THEME, "minorBidi") == "Arial"


def test_returns_absent_for_a_non_major_minor_slot():
    """
    Returns absent for a non major/minor slot.
    """
    assert theme_font(THEME, "somethingElse") is None


# ---------------------------------------------------------------------------


def test_is_an_empty_color_less_theme():
    """
    "is an empty, color-less theme"
    """
    assert EMPTY_THEME.major_latin is None
    assert len(EMPTY_THEME.colors) == 0
