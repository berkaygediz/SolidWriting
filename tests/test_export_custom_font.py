# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for custom-font export parity.

Assertion mapping for it 1-3: ``customFontFileName(FAMILY, "Regular")`` →
``custom_font_file_name(FAMILY, "Regular")``; ``r.bytes.byteLength`` →
``len(r.bytes)``; ``resolveFont(family, bold, italic)`` →
``resolve_font(family, bold, italic)``.

No Qt; I/O = one bundled TTF read per test + in-memory PDF bytes."""

from __future__ import annotations

import math
from collections.abc import Iterator

import pytest

from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.pdf import font_resolver
from solidwriting.formats.pdf.font_resolver import (
    register_custom_font_bytes,
    resolve_font,
)
from solidwriting.formats.pdf.measure_context import PdfMeasureContext
from solidwriting.formats.pdf.pdf_document import PdfDocument
from solidwriting.layout.clones import char_style_to_font
from solidwriting.layout.custom_registry import (
    CustomFontDef,
    CustomFontFaceBytes,
    CustomFontFaces,
    FontsConfig,
    FontSizing,
    __reset_custom_fonts,
    create_font_registry,
    custom_font_file_name,
    default_font_registry,
    register_custom_fonts,
    set_active_font_registry,
)
from solidwriting.layout.metrics import FontMetrics, clear_metrics_cache, font_metrics
from solidwriting.model.document import CharStyle

FAMILY = "FakeBrand"
SIZING = FontSizing(ascent=0.95, descent=0.3)
DEF = CustomFontDef(
    family=FAMILY,
    faces=CustomFontFaces(
        regular="https://x/FakeBrand-Regular.ttf"
    ),
    sizing=SIZING,
)

CHAR_20 = CharStyle(
    font_family=FAMILY,
    font_size_px=20,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)

CHAR_16 = CharStyle(
    font_family=FAMILY,
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)

HOST_TEXT = "The quick brown fox"


def _host_width(text: str, font: str) -> float:
    """Host width."""
    ctx = PdfMeasureContext()
    ctx.font = font
    return ctx.measure_text(text).width


@pytest.fixture(scope="module", autouse=True)
def _before_all() -> None:
    install_measure_host()


@pytest.fixture
def regular_bytes() -> bytes:
    """
    Arimo face in ``beforeAll``): a real bundled TTF so the bytes are valid."""
    return (font_resolver.fonts_dir() / "Arimo-Regular.ttf").read_bytes()


@pytest.fixture(autouse=True)
def _custom_font_state(regular_bytes: bytes) -> Iterator[None]:
    """
    registerCustomFonts({ fonts: [def] })`` + ``registerCustomFontBytes([{
    family, style, bytes }])`` run per test, with the registry restored
    afterwards."""
    __reset_custom_fonts()
    register_custom_fonts(FontsConfig(fonts=(DEF,)))
    register_custom_font_bytes(
        (CustomFontFaceBytes(family=FAMILY, style="Regular", bytes=regular_bytes),)
    )
    clear_metrics_cache()
    yield
    __reset_custom_fonts()
    set_active_font_registry(default_font_registry())

    # synthetic keys are never cleared there); Python shares one process - drop
    # this suite's ``__custom__`` faces so they can't outlive the file.
    for key in [k for k in font_resolver._LOADED if k.startswith("__custom__")]:
        del font_resolver._LOADED[key]
    clear_metrics_cache()




def test_resolves_to_its_synthetic_file_and_embeds_without_substitution(
    regular_bytes: bytes,
) -> None:
    """
    "resolves to its synthetic file and embeds without substitution"
    """
    r = resolve_font(FAMILY, False, False)
    assert r.file == custom_font_file_name(FAMILY, "Regular")
    assert r.substituted is False
    assert len(r.bytes) == len(regular_bytes)


def test_falls_back_to_the_custom_regular_for_a_missing_bold_face_not_arimo() -> None:
    """
    "falls back to the custom Regular for a missing bold face (not Arimo)"
    """
    r = resolve_font(FAMILY, True, False)
    assert r.file == custom_font_file_name(FAMILY, "Regular")
    assert r.substituted is False


def test_a_registered_custom_family_with_no_loaded_bytes_resolves_to_arimo() -> None:
    """
    "a registered custom family with NO loaded bytes resolves to Arimo, marked substituted"
    """
    # Registered as a def (so cloneFamilyFor keeps it custom) but its bytes never
    # loaded - e.g. the required Regular face failed to fetch. resolveFont must NOT
    # emit Arimo bytes under a custom file name with substituted:false (a metadata
    # lie); it falls back honestly so a font-substituted warning can fire.
    register_custom_fonts(
        FontsConfig(
            fonts=(
                CustomFontDef(
                    family="GhostBrand",
                    faces=CustomFontFaces(regular="https://x/Ghost.ttf"),
                    sizing=FontSizing(ascent=0.9, descent=0.25),
                ),
            )
        )
    )
    r = resolve_font("GhostBrand", False, False)
    assert r.file == "Arimo-Regular.ttf"
    assert r.substituted is True


def test_resolve_font_answers_a_repeat_question_without_redoing_the_lookup() -> None:
    """A resolve is a dictionary answer, not a re-derivation, on the second ask.

    ``resolve_font`` runs once per painted string - 97,017 times on the OOXML
    part 3 export - yet the answer depends only on (family, bold, italic) and
    the active registry. Registering a face must drop the memo so a new face is
    never hidden behind an old answer.
    """
    first = resolve_font("Times New Roman", False, False)
    assert resolve_font("Times New Roman", False, False) is first

    # Bold and italic are separate keys, not the same answer.
    assert resolve_font("Times New Roman", True, False) is not first

    # A registry swap re-keys every entry: a custom family in the new registry
    # must not see the old registry's fallback answer.
    default = default_font_registry()
    set_active_font_registry(create_font_registry())
    try:
        assert resolve_font("Times New Roman", False, False) is not first
    finally:
        set_active_font_registry(default)


def test_registering_face_bytes_drops_the_memoised_fallback(regular_bytes: bytes) -> None:
    """A face that arrives after the first question must win over the memo.

    ``resolve_font`` caches its answer per family/style/registry, so registering
    the fetched bytes of a custom face has to drop the memo - otherwise the
    export would keep embedding the fallback it answered with a moment earlier.
    """
    family = "LateBrand"
    register_custom_fonts(
        FontsConfig(
            fonts=(
                CustomFontDef(
                    family=family,
                    faces=CustomFontFaces(regular="https://x/Late.ttf"),
                    sizing=FontSizing(ascent=0.9, descent=0.25),
                ),
            )
        )
    )
    before = resolve_font(family, False, False)
    assert before.file == "Arimo-Regular.ttf"
    assert before.substituted is True

    register_custom_font_bytes(
        (CustomFontFaceBytes(family=family, style="Regular", bytes=regular_bytes),)
    )
    after = resolve_font(family, False, False)
    assert after.file != "Arimo-Regular.ttf"
    assert after.substituted is False


def test_measure_host_agrees_with_pdf_width_of_string_for_the_custom_face() -> None:
    """
    "measure host agrees with the PDF width of the custom face"
    """
    resolved = resolve_font(FAMILY, False, False)
    pdf = PdfDocument()
    pdf.register_font(resolved.file, resolved.bytes)
    pdf.font(resolved.file).font_size(16)
    pdf_width = pdf.width_of_string(HOST_TEXT)

    font = char_style_to_font(CHAR_16)
    host_width = _host_width(HOST_TEXT, font)

    assert abs(host_width - pdf_width) < 0.5


def test_line_height_metrics_come_from_the_supplied_sizing() -> None:
    """
    "line-height metrics come from the supplied sizing"
    """
    font = char_style_to_font(CHAR_20)
    assert font_metrics(font) == FontMetrics(
        ascent=math.floor(SIZING.ascent * 20 + 0.5),  # floor(x + 0.5) == half-up rounding
        descent=math.floor(SIZING.descent * 20 + 0.5),
    )
