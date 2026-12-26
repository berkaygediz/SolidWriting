# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for DOCX round-trip: run effects.

No Qt, no I/O beyond in-memory zip write + re-import."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import (
    CellBorder,
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    RunLang,
    SectionProps,
)

CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#202124",
)
PARA = ParaStyle(
    align="left",
    line_height=1.5,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)
SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


def styled_run(text: str, **patch: object) -> Run:
    return Run(text=text, style=replace(CHAR, **patch))  # type: ignore[arg-type]


def round_trip(runs: tuple[Run, ...]) -> Paragraph:
    doc = Document(
        section=SECTION,
        blocks=(
            Paragraph(id="p1", revision=0, style=replace(PARA), runs=runs),
        ),
    )
    back = run_import(write_docx(doc).bytes).doc.blocks[0]
    assert isinstance(back, Paragraph)
    return back


def run_of(p: Paragraph, text: str) -> Run:
    r = next((r for r in p.runs if r.text == text), None)
    assert r is not None
    return r


# ---------------------------------------------------------------------------


def test_preserves_double_strikethrough_w_dstrike() -> None:
    r"""
    "preserves double strikethrough (w:dstrike)"
    """
    p = round_trip(
        (styled_run("dstrike", double_strikethrough=True), styled_run("plain"))
    )
    assert run_of(p, "dstrike").style.double_strikethrough is True
    assert run_of(p, "plain").style.double_strikethrough is None


def test_preserves_a_raised_and_a_lowered_baseline_position_w_position_signed() -> None:
    r"""
    "preserves a raised AND a lowered baseline position (w:position, signed)"
    """
    p = round_trip((styled_run("up", position_px=4), styled_run("down", position_px=-4)))
    assert run_of(p, "up").style.position_px == 4
    assert run_of(p, "down").style.position_px == -4


def test_preserves_the_kerning_threshold_w_kern() -> None:
    r"""
    "preserves the kerning threshold (w:kern)"
    """
    p = round_trip((styled_run("kern", kerning_min_px=12),))
    assert p.runs[0].style.kerning_min_px == 12


def test_preserves_character_width_scaling_w_w() -> None:
    r"""
    "preserves character width scaling (w:w)"
    """
    p = round_trip(
        (
            styled_run("wide", width_scale_pct=150),
            styled_run("narrow", width_scale_pct=66),
        )
    )
    assert run_of(p, "wide").style.width_scale_pct == 150
    assert run_of(p, "narrow").style.width_scale_pct == 66


def test_preserves_emphasis_marks_w_em() -> None:
    r"""
    "preserves emphasis marks (w:em)"
    """
    p = round_trip(
        (
            styled_run("dot", emphasis_mark="dot"),
            styled_run("circle", emphasis_mark="circle"),
            styled_run("underDot", emphasis_mark="underDot"),
        )
    )
    assert run_of(p, "dot").style.emphasis_mark == "dot"
    assert run_of(p, "circle").style.emphasis_mark == "circle"
    assert run_of(p, "underDot").style.emphasis_mark == "underDot"


def test_preserves_the_outline_shadow_emboss_imprint_text_effects() -> None:
    r"""
    "preserves the outline/shadow/emboss/imprint text effects"
    """
    p = round_trip(
        (
            styled_run("outline", outline=True),
            styled_run("shadow", shadow=True),
            styled_run("emboss", emboss=True),
            styled_run("imprint", imprint=True),
        )
    )
    assert run_of(p, "outline").style.outline is True
    assert run_of(p, "shadow").style.shadow is True
    assert run_of(p, "emboss").style.emboss is True
    assert run_of(p, "imprint").style.imprint is True


def test_preserves_an_explicit_snap_to_grid_off_w_snap_to_grid() -> None:
    r"""
    "preserves an explicit snap-to-grid OFF (w:snapToGrid)"
    """
    # OOXML's default is ON, so the meaningful override is the explicit `false`
    # (w:val="0"); a plain run must not gain the field.
    p = round_trip((styled_run("gridOff", snap_to_grid=False), styled_run("plain")))
    assert run_of(p, "gridOff").style.snap_to_grid is False
    assert run_of(p, "plain").style.snap_to_grid is None


def test_preserves_the_proofing_language_on_a_run_w_lang() -> None:
    r"""
    "preserves the proofing language on a run (w:lang)"
    """
    p = round_trip(
        (
            styled_run(
                "full",
                lang=RunLang(val="fr-FR", east_asia="ja-JP", bidi="ar-SA"),
            ),
            styled_run("valonly", lang=RunLang(val="de-DE")),
            styled_run("plain"),
        )
    )
    assert (
        run_of(p, "full").style.lang
        == RunLang(val="fr-FR", east_asia="ja-JP", bidi="ar-SA")
    )
    assert run_of(p, "valonly").style.lang == RunLang(val="de-DE")
    assert run_of(p, "plain").style.lang is None


def test_keeps_runs_with_different_languages_from_merging_w_lang() -> None:
    r"""
    "keeps runs with different languages from merging (w:lang)"
    """
    # Two otherwise-identical adjacent runs with distinct w:lang must survive as
    # separate runs (a plain run-merge would drop one language).
    p = round_trip(
        (
            styled_run("bonjour", lang=RunLang(val="fr-FR")),
            styled_run("hello", lang=RunLang(val="en-US")),
        )
    )
    assert [r.text for r in p.runs] == ["bonjour", "hello"]
    assert p.runs[0].style.lang == RunLang(val="fr-FR")
    assert p.runs[1].style.lang == RunLang(val="en-US")


def test_preserves_a_run_border_w_bdr_including_its_line_style() -> None:
    r"""
    "preserves a run border (w:bdr), including its line style"
    """
    p = round_trip(
        (
            styled_run(
                "bordered",
                run_border=CellBorder(
                    color="#1a73e8", width_px=1.5, style="dashed"
                ),
            ),
        )
    )
    b = p.runs[0].style.run_border
    assert b == CellBorder(color="#1a73e8", width_px=1.5, style="dashed")


def test_preserves_a_fit_text_target_width_w_fit_text() -> None:
    r"""
    "preserves a fitText target width (w:fitText)"
    """
    p = round_trip((styled_run("fit", fit_text_px=60),))
    assert p.runs[0].style.fit_text_px == 60


def test_keeps_a_plain_run_untouched_no_effect_fields_leak_in() -> None:
    r"""
    "keeps a plain run untouched (no effect fields leak in)"
    """
    p = round_trip((styled_run("plain"),))
    s = p.runs[0].style
    assert s.double_strikethrough is None
    assert s.position_px is None
    assert s.width_scale_pct is None
    assert s.emphasis_mark is None
    assert s.snap_to_grid is None
    assert s.lang is None
    assert s.run_border is None
    assert s.fit_text_px is None
