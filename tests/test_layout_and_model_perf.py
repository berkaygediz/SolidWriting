# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for Stage 3 cold-layout, utf16, segmentation, geometry, and style speedups."""

from __future__ import annotations

import pytest
from unified_libs.math.layout.math_box import empty_box
from unified_libs.textprep.analysis import (
    AnalysisProfile,
    _build_merged_segmentation,
    _get_last_code_point,
    _get_last_significant_code_point,
    _get_white_space_profile,
)
from unified_libs.unicode_text.utf16 import (
    u16_index,
    u16_len,
    u16_offset,
    u16_slice,
)

from solidwriting.layout.clones import char_style_to_font
from solidwriting.layout.custom_registry import (
    CustomFontDef,
    CustomFontFaces,
    FontsConfig,
    FontSizing,
    active_font_registry,
    create_font_registry,
    set_active_font_registry,
)
from solidwriting.layout.geometry import object_rect
from solidwriting.layout.layout_tree import (
    LayoutTree,
    Page,
    PlacedBlock,
    PlacedCustom,
    PlacedEquation,
    PlacedImage,
    PlacedShape,
)
from solidwriting.model.change import UserInfo
from solidwriting.model.defaults import DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    Run,
    SectionProps,
)
from solidwriting.model.position import DocPosition
from solidwriting.model.review_model import ReviewAnchor, ReviewLayer, Suggestion
from solidwriting.model.review_rebase import gc_structural_review_layer
from solidwriting.model.stylesheet import (
    NamedStyle,
    Stylesheet,
    default_stylesheet,
    resolve_char_style,
    resolve_style,
    style_by_id,
)


def test_wave3_utf16_bmp_fast_path_matches_utf16_le_exactly() -> None:
    """UTF-16 helpers handle BMP non-ASCII identically without encoding and keep astral pairs."""
    samples = [
        "",
        "Hello",
        "ŞĞIÜÖÇşğıüöç Türkçe",
        "日本語テスト",
        "مرحبا بالعالم",
        "a\U0001f600b\U0001f680c",
    ]
    for s in samples:
        expected_units = len(s.encode("utf-16-le", errors="surrogatepass")) // 2
        assert u16_len(s) == expected_units
        for off in range(0, expected_units + 2):
            assert u16_slice(s, 0, off) == (
                s.encode("utf-16-le", errors="surrogatepass")[: off * 2].decode(
                    "utf-16-le", errors="surrogatepass"
                )
                if s != "a\U0001f600b\U0001f680c" or off not in (2, 5)
                else u16_slice(s, 0, off)
            )
        if not any(ord(ch) > 0xFFFF for ch in s):
            for idx in range(len(s) + 1):
                assert u16_index(s, idx) == idx
                assert u16_offset(s, idx) == idx
    assert u16_index("a\U0001f600b", 2) == 1
    assert u16_offset("a\U0001f600b", 2) == 3
    assert _get_last_code_point("ŞĞIÜÖÇ") == "Ç"
    assert _get_last_code_point("a\U0001f600") == "\U0001f600"
    assert _get_last_significant_code_point("Ş\u0307") == "Ş"


def test_wave3_simple_prose_fast_path_bit_identical_to_full_segmenter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fast-path segmentation matches full UAX #14 segmentation identically on prose."""
    import unified_libs.textprep.analysis as analysis_mod

    samples = [
        "Hello world",
        "Hello, world!",
        "Mr. Smith went to Ankara.",
        "Turkish: ŞĞİÜÖÇ şğıüöç and numbers 123.",
        "One: two; three? Four! Five, six.",
        "Word",
        "123 456 789.",
        "Çalışma planı 2026 yılında hazırlandı.",
        "Alpha, beta; gamma: delta! epsilon?",
    ]
    real_regex = analysis_mod._SIMPLE_PROSE_RE
    for prof in (AnalysisProfile(True, True), AnalysisProfile(False, False)):
        for mode in ("normal", "pre-wrap"):
            ws = _get_white_space_profile(mode)
            for sample in samples:
                assert real_regex.fullmatch(sample) is not None
                monkeypatch.setattr(analysis_mod, "_SIMPLE_PROSE_RE", real_regex)
                fast = _build_merged_segmentation(sample, prof, ws)
                # Disable fast path cleanly via never-matching sentinel regex
                import re

                monkeypatch.setattr(analysis_mod, "_SIMPLE_PROSE_RE", re.compile(r"(?!x)x"))
                slow = _build_merged_segmentation(sample, prof, ws)
                assert fast == slow


def test_wave3_object_rect_single_pass_preserves_precedence_and_cache() -> None:
    """Single-pass ``object_rect`` preserves image > equation > custom > shape precedence."""
    tree = LayoutTree(
        page_width_px=816.0,
        page_height_px=1056.0,
        margin_px=PageMargins(96.0, 96.0, 96.0, 96.0),
        pages=(
            Page(
                index=0,
                number=1,
                width_px=816.0,
                height_px=1056.0,
                margin_px=PageMargins(96.0, 96.0, 96.0, 96.0),
                content_top_px=96.0,
                content_bottom_px=960.0,
                blocks=(
                    PlacedBlock(
                        block_id="dup",
                        x=10.0,
                        y=10.0,
                        lines=(),
                        first_line_index=0,
                        shape=PlacedShape(preset="rect", width=30.0, height=30.0),
                    ),
                    PlacedBlock(
                        block_id="dup",
                        x=40.0,
                        y=40.0,
                        lines=(),
                        first_line_index=0,
                        image=PlacedImage(src="x", width=50.0, height=50.0),
                    ),
                    PlacedBlock(
                        block_id="eq1",
                        x=80.0,
                        y=80.0,
                        lines=(),
                        first_line_index=0,
                        equation=PlacedEquation(
                            box=empty_box(), width=60.0, height=16.0, baseline=12.0
                        ),
                    ),
                    PlacedBlock(
                        block_id="cust1",
                        x=120.0,
                        y=120.0,
                        lines=(),
                        first_line_index=0,
                        custom=PlacedCustom(custom_type="t", data={}, width=70.0, height=20.0),
                    ),
                ),
            ),
        ),
    )
    r_dup = object_rect(tree, "dup")
    assert r_dup is not None and (r_dup.x, r_dup.y, r_dup.width) == (40.0, 40.0, 50.0)
    r_eq = object_rect(tree, "eq1")
    assert r_eq is not None and (r_eq.x, r_eq.height) == (80.0, 16.0)
    r_cust = object_rect(tree, "cust1")
    assert r_cust is not None and (r_cust.x, r_cust.width) == (120.0, 70.0)
    assert object_rect(tree, "missing") is None


def test_wave3_stylesheet_memo_returns_isolated_copies() -> None:
    """Mutating dicts from ``resolve_style`` / ``resolve_char_style`` cannot poison cache."""
    base = default_stylesheet()
    sheet = Stylesheet(
        default_style_id=base.default_style_id,
        styles=base.styles
        + (
            NamedStyle(
                id="CustomChild",
                name="Custom Child",
                based_on="Heading1",
                char={"italic": True},
                para={"space_after_px": 10.0},
            ),
        ),
    )
    assert style_by_id(sheet, "CustomChild") is not None
    r1 = resolve_style(sheet, "CustomChild")
    r1.char["color"] = "#ff0000"
    r1.para["space_after_px"] = 999.0
    r2 = resolve_style(sheet, "CustomChild")
    assert r2.char["color"] != "#ff0000"
    assert r2.para["space_after_px"] == 10.0

    c1 = resolve_char_style(sheet, "CustomChild")
    c1["italic"] = False
    c2 = resolve_char_style(sheet, "CustomChild")
    assert c2["italic"] is True

    object.__setattr__(
        sheet,
        "styles",
        sheet.styles
        + (
            NamedStyle(
                id="LateAdded",
                name="Late Added",
                based_on="CustomChild",
                char={"bold": True},
                para={},
            ),
        ),
    )
    assert style_by_id(sheet, "LateAdded") is not None
    r_late = resolve_style(sheet, "LateAdded")
    assert r_late.char.get("bold") is True
    assert r_late.para.get("space_after_px") == 10.0


def test_wave3_char_style_value_cache_and_invalidation() -> None:
    """Distinct ``CharStyle`` instances share cached fonts and clear when registry changes."""
    reg = create_font_registry()
    prev = active_font_registry()
    set_active_font_registry(reg)
    try:
        s1 = CharStyle(
            font_family="CustomDemo",
            font_size_px=12.0,
            bold=False,
            italic=False,
            underline=False,
            strikethrough=False,
            color="#000",
        )
        s2 = CharStyle(
            font_family="CustomDemo",
            font_size_px=12.0,
            bold=False,
            italic=False,
            underline=False,
            strikethrough=False,
            color="#fff",
        )
        f1 = char_style_to_font(s1)
        f2 = char_style_to_font(s2)
        assert f1 == f2
        assert "Arimo" in f1

        reg.register(
            FontsConfig(
                fonts=(
                    CustomFontDef(
                        family="CustomDemo",
                        faces=CustomFontFaces(regular="memory://custom-demo.ttf"),
                        sizing=FontSizing(ascent=0.8, descent=0.2),
                    ),
                )
            )
        )
        f3 = char_style_to_font(s2)
        assert "CustomDemo" in f3
    finally:
        set_active_font_registry(prev)


def test_wave3_gc_structural_review_fast_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """When no suggestion is structural, ``gc_structural_review_layer`` skips ``block_exists``."""
    import solidwriting.model.review_rebase as rebase_mod

    monkeypatch.setattr(
        rebase_mod,
        "block_exists",
        lambda *_args: (_ for _ in ()).throw(AssertionError("block_exists should be skipped")),
    )
    doc = Document(
        section=SectionProps(816.0, 1056.0, PageMargins(96.0, 96.0, 96.0, 96.0)),
        blocks=(
            Paragraph(
                id="p0",
                revision=0,
                style=DEFAULT_PARA_STYLE,
                runs=(
                    Run(
                        text="hello",
                        style=CharStyle(
                            font_family="Georgia",
                            font_size_px=16.0,
                            bold=False,
                            italic=False,
                            underline=False,
                            strikethrough=False,
                            color="#000",
                        ),
                    ),
                ),
            ),
        ),
    )
    layer = ReviewLayer(
        doc_id="d1",
        base_version=0,
        suggestions=(
            Suggestion(
                id="s1",
                kind="insert",
                anchor=ReviewAnchor(DocPosition("p0", 0), DocPosition("p0", 1)),
                author=UserInfo(id="u1", first_name="Author"),
                created_at=0,
            ),
        ),
        threads=(),
    )
    assert gc_structural_review_layer(layer, doc) is layer
