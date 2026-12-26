# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Report missing families even when their fallback face is already registered."""

from test_export_pdf import doc_of, para

from solidwriting.formats.pdf.font_resolver import fonts_dir
from solidwriting.formats.pdf.render_pdf import run_pdf_export
from solidwriting.layout.custom_registry import (
    CustomFontDef,
    CustomFontFaceBytes,
    CustomFontFaces,
    CustomFontPayload,
    FontSizing,
    ResolvedFontsConfig,
)


def test_pdf_substitution_warns_after_shared_face_registered() -> None:
    doc = doc_of(
        para("Known font", {"font_family": "Arimo"}),
        para("Unknown font", {"font_family": "Missing Example Family"}),
    )
    result = run_pdf_export(doc)
    warning = next(w for w in result.warnings if w.code == "font-substituted")
    assert warning.detail == "Missing Example Family"
    assert warning.count == 1


def test_pdf_approximate_font_substitution_is_reported() -> None:
    result = run_pdf_export(doc_of(para("Text", {"font_family": "Verdana"})))
    warning = next(w for w in result.warnings if w.code == "font-approximate-substitution")
    assert warning.detail == "Verdana -> DejaVu Sans"


def test_pdf_custom_font_does_not_warn_approximate_substitution() -> None:
    definition = CustomFontDef("Verdana", CustomFontFaces("fake.ttf"), FontSizing(0.9, 0.2))
    payload = CustomFontPayload(
        ResolvedFontsConfig((), (definition,)),
        (
            CustomFontFaceBytes(
                "Verdana", "Regular", (fonts_dir() / "Arimo-Regular.ttf").read_bytes()
            ),
        ),
    )
    result = run_pdf_export(doc_of(para("Text", {"font_family": "Verdana"})), fonts=payload)
    assert all(w.code != "font-approximate-substitution" for w in result.warnings)
