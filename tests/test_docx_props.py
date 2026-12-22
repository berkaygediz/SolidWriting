# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for run/paragraph property decoders."""

from __future__ import annotations

from solidwriting.formats.docx.props import _bag_sig, decode_para_props, decode_run_props
from solidwriting.formats.docx.types import (
    IRLang,
    IRParaListRef,
    IRParaProps,
    IRRawBorder,
    IRRunProps,
    IRTabStop,
    WarningSink,
)
from solidwriting.formats.docx.xml import XmlNode, parse_xml
from solidwriting.model.missing import MISSING


def _r_pr(inner: str) -> XmlNode:
    return parse_xml(f'<w:rPr xmlns:w="urn">{inner}</w:rPr>', "t")[0]


def _p_pr(inner: str) -> XmlNode:
    return parse_xml(f'<w:pPr xmlns:w="urn">{inner}</w:pPr>', "t")[0]


# ---------------------------------------------------------------------------


def test_decodes_a_bare_toggle_as_on():
    """
    "decodes a bare toggle as on"
    """
    assert decode_run_props(_r_pr("<w:b/>")).bold is True
    assert decode_run_props(_r_pr("<w:i/>")).italic is True
    assert decode_run_props(_r_pr("<w:strike/>")).strikethrough is True


def test_decodes_w_caps_and_w_smallcaps_toggles():
    """
    "decodes w:caps and w:smallCaps toggles"
    """
    assert decode_run_props(_r_pr("<w:caps/>")).caps is True
    assert decode_run_props(_r_pr("<w:smallCaps/>")).small_caps is True
    assert decode_run_props(_r_pr('<w:caps w:val="0"/>')).caps is False
    assert decode_run_props(_r_pr('<w:smallCaps w:val="false"/>')).small_caps is False


def test_decodes_a_toggle_turned_off_via_w_val_0_false():
    """
    "decodes a toggle turned off via w:val='0'/'false'"
    """
    assert decode_run_props(_r_pr('<w:b w:val="0"/>')).bold is False
    assert decode_run_props(_r_pr('<w:i w:val="false"/>')).italic is False


def test_treats_w_u_w_val_none_as_no_underline_anything_else_as_underline():
    """
    "treats w:u w:val='none' as no underline, anything else as underline"
    """
    assert decode_run_props(_r_pr('<w:u w:val="none"/>')).underline is False
    assert decode_run_props(_r_pr('<w:u w:val="single"/>')).underline is True


def test_captures_the_underline_line_style_but_not_a_plain_single():
    """
    "captures the underline line style (but not a plain 'single')"
    """
    assert decode_run_props(_r_pr('<w:u w:val="double"/>')).underline_style == "double"
    assert decode_run_props(_r_pr('<w:u w:val="wavyHeavy"/>')).underline_style == "wavyHeavy"
    assert decode_run_props(_r_pr('<w:u w:val="single"/>')).underline_style is None
    assert decode_run_props(_r_pr('<w:u w:val="none"/>')).underline_style is None


def test_captures_underline_color_and_theme_color():
    """
    "captures underline color and theme color"
    """
    p = decode_run_props(_r_pr('<w:u w:val="dash" w:color="FF0000" w:themeColor="accent1"/>'))
    assert p.underline_color == "FF0000"
    assert p.underline_color_theme == "accent1"


def test_captures_color_hex_and_theme_color():
    """
    "captures color hex and theme color"
    """
    p = decode_run_props(_r_pr('<w:color w:val="FF0000" w:themeColor="accent1"/>'))
    assert p.color == "FF0000"
    assert p.color_theme == "accent1"


def test_captures_font_size_in_half_points():
    """
    "captures font size in half-points"
    """
    assert decode_run_props(_r_pr('<w:sz w:val="24"/>')).size_half_points == 24


def test_captures_rfonts_ascii_and_asciitheme():
    """
    "captures rFonts ascii and asciiTheme"
    """
    p = decode_run_props(_r_pr('<w:rFonts w:ascii="Calibri" w:asciiTheme="minorHAnsi"/>'))
    assert p.font_ascii == "Calibri"
    assert p.font_theme_ascii == "minorHAnsi"


def test_captures_the_complex_script_and_east_asian_rfonts_slots_themes():
    """
    "captures the complex-script and East-Asian rFonts slots (+ themes)"
    """
    p = decode_run_props(
        _r_pr(
            '<w:rFonts w:hAnsi="Calibri" w:cs="Arial" w:eastAsia="SimSun"'
            ' w:eastAsiaTheme="minorEastAsia"/>'
        )
    )
    assert p.font_h_ansi == "Calibri"
    assert p.font_cs == "Arial"
    assert p.font_east_asia == "SimSun"
    assert p.font_theme_east_asia == "minorEastAsia"


def test_captures_run_level_character_tracking_w_spacing():
    """
    "captures run-level character tracking (w:spacing)"
    """
    assert decode_run_props(_r_pr('<w:spacing w:val="40"/>')).letter_spacing_twips == 40
    assert decode_run_props(_r_pr('<w:spacing w:val="-20"/>')).letter_spacing_twips == -20


def test_captures_theme_tint_shade_alongside_the_theme_color():
    """
    "captures theme tint/shade alongside the theme color"
    """
    tinted = decode_run_props(_r_pr('<w:color w:themeColor="accent1" w:themeTint="99"/>'))
    assert tinted.color_theme == "accent1"
    assert tinted.color_theme_tint == "99"
    shaded = decode_run_props(_r_pr('<w:color w:themeColor="accent1" w:themeShade="80"/>'))
    assert shaded.color_theme_shade == "80"


def test_keeps_highlight_none_as_an_explicit_clear_and_a_real_highlight():
    """
    Keeps highlight='none' as an explicit clear (None) and a real highlight.
    """
    # "none" is a tri-state clear (overrides a char-style highlight), kept as None;
    # a real color is the name; absent stays None.
    assert decode_run_props(_r_pr('<w:highlight w:val="none"/>')).highlight is None
    assert decode_run_props(_r_pr('<w:highlight w:val="yellow"/>')).highlight == "yellow"
    assert decode_run_props(_r_pr("")).highlight is MISSING


def test_returns_an_empty_bag_for_empty_rpr():
    """
    "returns an empty bag for empty rPr"
    """
    assert decode_run_props(_r_pr("")) == IRRunProps()


def test_captures_the_rstyle_reference_and_vertalign():
    """
    "captures the rStyle reference and vertAlign"
    """
    p = decode_run_props(_r_pr('<w:rStyle w:val="Emphasis"/><w:vertAlign w:val="superscript"/>'))
    assert p.style_id == "Emphasis"
    assert p.vert_align == "superscript"


def test_decodes_double_strikethrough_w_dstrike_and_the_text_effect_toggles():
    """
    "decodes double strikethrough (w:dstrike) and the text-effect toggles"
    """
    p = decode_run_props(_r_pr("<w:dstrike/><w:outline/><w:shadow/><w:emboss/><w:imprint/>"))
    assert p.double_strikethrough is True
    assert p.outline is True
    assert p.shadow is True
    assert p.emboss is True
    assert p.imprint is True


def test_decodes_run_snap_to_grid_keeping_an_explicit_off_w_snaptogrid():
    """
    "decodes run snap-to-grid, keeping an explicit off (w:snapToGrid)"
    """
    assert decode_run_props(_r_pr("<w:snapToGrid/>")).snap_to_grid is True
    assert decode_run_props(_r_pr('<w:snapToGrid w:val="0"/>')).snap_to_grid is False
    assert decode_run_props(_r_pr("")).snap_to_grid is None


def test_decodes_the_proofing_language_keeping_only_present_attrs_w_lang():
    """
    "decodes the proofing language, keeping only present attrs (w:lang)"
    """
    full = decode_run_props(_r_pr('<w:lang w:val="fr-FR" w:eastAsia="ja-JP" w:bidi="ar-SA"/>'))
    assert full.lang == IRLang(val="fr-FR", east_asia="ja-JP", bidi="ar-SA")
    assert decode_run_props(_r_pr('<w:lang w:val="de-DE"/>')).lang == IRLang(val="de-DE")
    assert decode_run_props(_r_pr('<w:lang w:eastAsia="zh-CN"/>')).lang == IRLang(
        east_asia="zh-CN"
    )
    assert decode_run_props(_r_pr("")).lang is None
    # An empty w:lang (no attrs) contributes nothing.
    assert decode_run_props(_r_pr("<w:lang/>")).lang is None


def test_decodes_signed_baseline_position_and_kerning_in_half_points():
    """
    "decodes signed baseline position and kerning in half-points"
    """
    assert decode_run_props(_r_pr('<w:position w:val="6"/>')).position_half_points == 6
    assert decode_run_props(_r_pr('<w:position w:val="-6"/>')).position_half_points == -6
    assert decode_run_props(_r_pr('<w:kern w:val="18"/>')).kerning_half_points == 18


def test_decodes_character_width_scaling_w_w_tolerating_a_trailing():
    """
    "decodes character width scaling (w:w), tolerating a trailing '%'"
    """
    assert decode_run_props(_r_pr('<w:w w:val="150"/>')).width_scale_pct == 150
    assert decode_run_props(_r_pr('<w:w w:val="66%"/>')).width_scale_pct == 66


def test_decodes_emphasis_marks_w_em_dropping_none():
    """
    "decodes emphasis marks (w:em), dropping 'none'"
    """
    assert decode_run_props(_r_pr('<w:em w:val="dot"/>')).emphasis_mark == "dot"
    assert decode_run_props(_r_pr('<w:em w:val="none"/>')).emphasis_mark is None


def test_decodes_a_run_border_w_bdr_and_fittext_width_w_fittext():
    """
    "decodes a run border (w:bdr) and fitText width (w:fitText)"
    """
    p = decode_run_props(
        _r_pr('<w:bdr w:val="dashed" w:sz="12" w:color="1A73E8"/><w:fitText w:val="900"/>')
    )
    assert p.run_border == IRRawBorder(val="dashed", size_eighth_pt=12, color="1A73E8")
    assert p.fit_text_twips == 900


# ---------------------------------------------------------------------------


def _decode(inner: str) -> tuple[IRParaProps, WarningSink]:
    warnings = WarningSink()
    props = decode_para_props(_p_pr(inner), warnings)
    return props, warnings


def test_maps_justification_aliases_to_model_alignment():
    """
    "maps justification aliases to model alignment"
    """
    assert _decode('<w:jc w:val="start"/>')[0].align == "left"
    assert _decode('<w:jc w:val="end"/>')[0].align == "right"
    assert _decode('<w:jc w:val="both"/>')[0].align == "justify"
    assert _decode('<w:jc w:val="distribute"/>')[0].align == "justify"
    assert _decode('<w:jc w:val="center"/>')[0].align == "center"


def test_ignores_an_unknown_jc_value():
    """
    "ignores an unknown jc value"
    """
    assert _decode('<w:jc w:val="bogus"/>')[0].align is None


def test_decodes_the_cjk_hyphenation_toggles_keeping_explicit_offs():
    """
    "decodes the CJK / hyphenation toggles, keeping explicit offs"
    """
    on = _decode(
        "<w:snapToGrid/><w:suppressAutoHyphens/><w:kinsoku/><w:overflowPunct/>"
    )[0]
    assert on.snap_to_grid is True
    assert on.suppress_auto_hyphens is True
    assert on.kinsoku is True
    assert on.overflow_punct is True
    off = _decode('<w:snapToGrid w:val="0"/><w:kinsoku w:val="0"/>')[0]
    assert off.snap_to_grid is False
    assert off.kinsoku is False
    absent = _decode("")[0]
    assert absent.snap_to_grid is None
    assert absent.suppress_auto_hyphens is None
    assert absent.kinsoku is None
    assert absent.overflow_punct is None


def test_decodes_the_remaining_east_asian_ppr_toggles_keeping_explicit_offs():
    """
    "decodes the remaining East-Asian pPr toggles, keeping explicit offs"
    """
    on = _decode("<w:wordWrap/><w:topLinePunct/><w:autoSpaceDE/><w:autoSpaceDN/>")[0]
    assert on.word_wrap is True
    assert on.top_line_punct is True
    assert on.auto_space_de is True
    assert on.auto_space_dn is True
    off = _decode(
        '<w:wordWrap w:val="0"/><w:autoSpaceDE w:val="0"/><w:autoSpaceDN w:val="0"/>'
    )[0]
    assert off.word_wrap is False
    assert off.auto_space_de is False
    assert off.auto_space_dn is False
    absent = _decode("")[0]
    assert absent.word_wrap is None
    assert absent.top_line_punct is None
    assert absent.auto_space_de is None
    assert absent.auto_space_dn is None


def test_decodes_auto_line_spacing_to_a_multiplier():
    """
    "decodes auto line spacing to a multiplier"
    """
    assert _decode('<w:spacing w:line="360" w:lineRule="auto"/>')[0].line_height == 1.5


def test_defaults_absent_linerule_to_auto_multiplier():
    """
    "defaults absent lineRule to auto (multiplier)"
    """
    assert _decode('<w:spacing w:line="240"/>')[0].line_height == 1


def test_decodes_exact_line_spacing_as_fixed_twips_no_warning_no_multiplier():
    """
    "decodes exact line spacing as fixed twips (no warning, no multiplier)"
    """
    props, warnings = _decode('<w:spacing w:line="420" w:lineRule="exact"/>')
    assert props.line_height is None
    assert props.line_rule == "exact"
    assert props.line_exact_twips == 420
    assert warnings.list == []


def test_decodes_atleast_line_spacing_as_fixed_twips():
    """
    "decodes atLeast line spacing as fixed twips"
    """
    props, _ = _decode('<w:spacing w:line="360" w:lineRule="atLeast"/>')
    assert props.line_rule == "atLeast"
    assert props.line_exact_twips == 360


def test_ignores_a_zero_atleast_floor_no_op():
    """
    "ignores a zero atLeast floor (no-op)"
    """
    props, _ = _decode('<w:spacing w:line="0" w:lineRule="atLeast"/>')
    assert props.line_rule is None
    assert props.line_exact_twips is None


def test_captures_before_after_spacing_in_twips():
    """
    "captures before/after spacing in twips"
    """
    p = _decode('<w:spacing w:before="120" w:after="240"/>')[0]
    assert p.space_before_twips == 120
    assert p.space_after_twips == 240


def test_prefers_w_start_w_end_over_absent_w_left_w_right_for_indents():
    """
    "prefers w:start/w:end over absent w:left/w:right for indents"
    """
    p = _decode('<w:ind w:start="720" w:end="360"/>')[0]
    assert p.indent_left_twips == 720
    assert p.indent_right_twips == 360


def test_records_a_hanging_indent_as_a_negative_first_line_indent():
    """
    "records a hanging indent as a NEGATIVE first-line indent"
    """
    assert _decode('<w:ind w:hanging="360"/>')[0].indent_first_line_twips == -360


def test_prefers_firstline_over_hanging_when_both_are_present():
    """
    "prefers firstLine over hanging when both are present"
    """
    p = _decode('<w:ind w:firstLine="240" w:hanging="360"/>')[0]
    assert p.indent_first_line_twips == 240


def test_accepts_an_in_range_outline_level_and_rejects_out_of_range():
    """
    "accepts an in-range outline level and rejects out-of-range"
    """
    assert _decode('<w:outlineLvl w:val="0"/>')[0].outline_level == 0
    assert _decode('<w:outlineLvl w:val="8"/>')[0].outline_level == 8
    assert _decode('<w:outlineLvl w:val="9"/>')[0].outline_level is None
    assert _decode('<w:outlineLvl w:val="-1"/>')[0].outline_level is None


def test_maps_a_real_list_reference_to_numid_level():
    """
    "maps a real list reference to numId+level"
    """
    p = _decode('<w:numPr><w:numId w:val="3"/><w:ilvl w:val="2"/></w:numPr>')[0]
    assert p.list == IRParaListRef(num_id="3", level=2)


def test_defaults_the_list_level_to_0_when_w_ilvl_is_absent():
    """
    "defaults the list level to 0 when w:ilvl is absent"
    """
    p = _decode("<w:numPr><w:numId w:val=\"3\"/></w:numPr>")[0]
    assert p.list == IRParaListRef(num_id="3", level=0)


def test_treats_numid_0_as_the_remove_numbering_sentinel_none():
    """
    Treats numId=0 as the remove-numbering sentinel (None).
    """
    assert _decode('<w:numPr><w:numId w:val="0"/></w:numPr>')[0].list is None


def test_decodes_keepnext_keeplines_pagebreakbefore_toggles():
    """
    "decodes keepNext / keepLines / pageBreakBefore toggles"
    """
    p = _decode("<w:keepNext/><w:keepLines/><w:pageBreakBefore/>")[0]
    assert p.keep_with_next is True
    assert p.keep_lines_together is True
    assert p.page_break_before is True


def test_decodes_w_contextualspacing_and_its_explicit_off():
    """
    "decodes w:contextualSpacing (and its explicit off)"
    """
    assert _decode("<w:contextualSpacing/>")[0].contextual_spacing is True
    assert _decode('<w:contextualSpacing w:val="0"/>')[0].contextual_spacing is False
    assert _decode("")[0].contextual_spacing is None


def test_collects_tab_stops_preserving_clear_but_dropping_bar():
    """
    "collects tab stops, preserving 'clear' but dropping 'bar'"
    """
    p = _decode(
        "<w:tabs>"
        '<w:tab w:val="left" w:pos="720"/>'
        '<w:tab w:val="clear" w:pos="1440"/>'
        '<w:tab w:val="bar" w:pos="2160"/>'
        '<w:tab w:val="right" w:pos="2880" w:leader="dot"/>'
        "</w:tabs>"
    )[0]
    # "clear" is kept as an explicit removal marker (round-trips); "bar" (a vertical
    # rule, not a tab stop) is still dropped.
    assert p.tab_stops == (
        IRTabStop(pos_twips=720, val="left"),
        IRTabStop(pos_twips=1440, val="clear"),
        IRTabStop(pos_twips=2880, val="right", leader="dot"),
    )


def test_decodes_mark_run_props_from_a_paragraph_mark_rpr():
    """
    "decodes mark run props from a paragraph-mark rPr"
    """
    p = _decode("<w:rPr><w:b/></w:rPr>")[0]
    assert p.mark_run_props == IRRunProps(bold=True)


def test_a_bag_signature_ignores_attribute_order_so_equal_bags_share_one_decode():
    """
    "a bag signature ignores attribute order, so equal bags share one decode"
    """
    # The signature sorts a child's attributes, so the same declaration written
    # in a different order is the same content and must hit the shared decode:
    # identity proves the memo answered instead of decoding twice.
    first = decode_run_props(
        _r_pr('<w:color w:themeColor="accent1" w:val="1F4E79"/>')
    )
    second = decode_run_props(
        _r_pr('<w:color w:val="1F4E79" w:themeColor="accent1"/>')
    )
    assert first is second
    # A different value is different content and decodes separately.
    third = decode_run_props(_r_pr('<w:color w:val="000000" w:themeColor="accent1"/>'))
    assert third is not first


def test_a_bag_signature_keeps_every_part_in_its_own_slot():
    """A delimiter byte inside a value cannot be read back as structure"""
    # The owned reader keeps control characters in attribute values, so a
    # signature that joined its parts with a delimiter could split a value and
    # read the tail as a tag, a key or a sibling. The flat signature stores each
    # part as its own tuple element, so the value stays whole.
    sig = _bag_sig(_r_pr('<w:u w:val="a\x03b"/>'))
    assert "a\x03b" in sig
    assert "a" not in sig
    assert "\x03b" not in sig
    # A tag name and a value spelling that name are different content.
    assert _bag_sig(_r_pr('<w:u w:val="w:i"/>')) != _bag_sig(_r_pr('<w:i w:val="w:i"/>'))
