# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for multilingual hyphenation and DOCX hyphenation settings in layout."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.metrics import deterministic_context, set_measure_context
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    RunLang,
    SectionProps,
)
from tests.test_engine import CHAR, PARA


def _make_doc(
    text: str,
    *,
    content_width_px: float = 120.0,
    lang: str | None = "tr-TR",
    auto_hyphenation: bool = True,
    do_not_hyphenate_caps: bool = False,
    hyphenation_zone_px: float | None = None,
    consecutive_hyphen_limit: int | None = None,
) -> Document:
    margin = 20.0
    style: CharStyle = replace(
        CHAR,
        font_family="Arimo",
        font_size_px=14.0,
        lang=RunLang(val=lang) if lang is not None else None,
    )
    para_style: ParaStyle = PARA
    para = Paragraph(
        id="p1",
        runs=(Run(text=text, style=style),),
        style=para_style,
        revision=0,
    )
    return Document(
        blocks=(para,),
        section=SectionProps(
            page_width_px=content_width_px + 2 * margin,
            page_height_px=600.0,
            margin_px=PageMargins(top=margin, bottom=margin, left=margin, right=margin),
        ),
        auto_hyphenation=auto_hyphenation,
        do_not_hyphenate_caps=do_not_hyphenate_caps,
        hyphenation_zone_px=hyphenation_zone_px,
        consecutive_hyphen_limit=consecutive_hyphen_limit,
    )


def _layout_lines(
    text: str,
    *,
    content_width_px: float = 120.0,
    lang: str | None = "tr-TR",
    auto_hyphenation: bool = True,
    do_not_hyphenate_caps: bool = False,
    hyphenation_zone_px: float | None = None,
    consecutive_hyphen_limit: int | None = None,
) -> list[str]:
    set_measure_context(deterministic_context())
    doc = _make_doc(
        text,
        content_width_px=content_width_px,
        lang=lang,
        auto_hyphenation=auto_hyphenation,
        do_not_hyphenate_caps=do_not_hyphenate_caps,
        hyphenation_zone_px=hyphenation_zone_px,
        consecutive_hyphen_limit=consecutive_hyphen_limit,
    )
    engine = create_layout_engine()
    tree = engine.layout(doc)
    out: list[str] = []
    for page in tree.pages:
        for block in page.blocks:
            for line in block.lines:
                out.append("".join(f.text for f in line.fragments))
    return out


def test_turkish_auto_hyphenation_breaks_long_word_in_narrow_layout() -> None:
    text = "Bugün bilgisayarlarımızdaki öğrencilerimizle konuşuyoruz"
    lines_on = _layout_lines(text, content_width_px=135.0, lang="tr-TR", auto_hyphenation=True)
    lines_off = _layout_lines(text, content_width_px=135.0, lang="tr-TR", auto_hyphenation=False)
    assert any(line.endswith("-") for line in lines_on[:-1])
    assert not any(line.endswith("-") for line in lines_off[:-1])
    rejoined = "".join(
        line[:-1] if line.endswith("-") else f"{line} " for line in lines_on
    ).strip()
    assert "bilgisayarlarımızdaki" in rejoined


def test_turkish_auto_hyphenation_without_explicit_lang_uses_turkish_hint() -> None:
    text = "Kısa öğrencilerimizle değerlendirmelerimiz"
    lines = _layout_lines(text, content_width_px=125.0, lang=None, auto_hyphenation=True)
    assert any(line.endswith("-") for line in lines[:-1])


def test_do_not_hyphenate_caps_skips_uppercase_words_in_layout() -> None:
    text = "Test STANDARDIZATION done"
    lines_split = _layout_lines(
        text,
        content_width_px=115.0,
        lang="en-US",
        auto_hyphenation=True,
        do_not_hyphenate_caps=False,
    )
    lines_skip = _layout_lines(
        text,
        content_width_px=115.0,
        lang="en-US",
        auto_hyphenation=True,
        do_not_hyphenate_caps=True,
    )
    assert any(line.endswith("-") for line in lines_split[:-1])
    assert not any(line.endswith("-") for line in lines_skip[:-1])


def test_hyphenation_zone_suppresses_split_when_gap_fits_in_zone() -> None:
    text = "Bugün bilgisayarlarımızdaki notları okuyoruz"
    lines_tight = _layout_lines(
        text,
        content_width_px=165.0,
        lang="tr-TR",
        auto_hyphenation=True,
        hyphenation_zone_px=1.0,
    )
    lines_wide_zone = _layout_lines(
        text,
        content_width_px=165.0,
        lang="tr-TR",
        auto_hyphenation=True,
        hyphenation_zone_px=130.0,
    )
    assert any(line.endswith("-") for line in lines_tight[:-1])
    assert not any(line.endswith("-") for line in lines_wide_zone[:-1])


def test_consecutive_hyphen_limit_caps_back_to_back_hyphenated_lines() -> None:
    text = (
        "İlk bilgisayarlarımızdaki ikinci öğrencilerimizle "
        "üçüncü değerlendirmelerimiz dördüncü programlarımız"
    )
    lines_limited = _layout_lines(
        text,
        content_width_px=160.0,
        lang="tr-TR",
        auto_hyphenation=True,
        consecutive_hyphen_limit=1,
    )
    for prev, curr in zip(lines_limited, lines_limited[1:], strict=False):
        assert not (prev.endswith("-") and curr.endswith("-"))


def test_layout_engine_invalidates_cache_when_hyphenation_zone_changes() -> None:
    set_measure_context(deterministic_context())
    doc = _make_doc(
        "Bugün bilgisayarlarımızdaki notları okuyoruz",
        content_width_px=165.0,
        lang="tr-TR",
        auto_hyphenation=True,
        hyphenation_zone_px=1.0,
    )
    engine = create_layout_engine()
    tree1 = engine.layout(doc)
    lines1 = [
        "".join(f.text for f in ln.fragments)
        for pg in tree1.pages
        for blk in pg.blocks
        for ln in blk.lines
    ]
    tree2 = engine.layout(replace(doc, hyphenation_zone_px=130.0))
    lines2 = [
        "".join(f.text for f in ln.fragments)
        for pg in tree2.pages
        for blk in pg.blocks
        for ln in blk.lines
    ]
    assert any(line.endswith("-") for line in lines1[:-1])
    assert not any(line.endswith("-") for line in lines2[:-1])
