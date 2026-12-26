# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Bundled Noto fallback faces that get EMBEDDED in DOCX exports (Axis B).

The writer embeds the four script fallback faces (Arabic, Hebrew, Hangul, CJK) whenever a
run's text actually contains one of those scripts. Embedding makes the exported .docx render
the fallback glyphs on machines that do not have the faces installed; the bundled faces are
Regular-only.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Final

from solidwriting.model.document import Document
from solidwriting.model.text import text_of_runs
from solidwriting.resources import fonts_dir

FONTS_DIR: Final = fonts_dir()

ARABIC_FONT_FAMILY: Final = "Noto Sans Arabic"
HEBREW_FONT_FAMILY: Final = "Noto Sans Hebrew"
HANGUL_FONT_FAMILY: Final = "Noto Sans KR"
CJK_FONT_FAMILY: Final = "Noto Sans SC"

# Bundled fallback face file names inside the package (the same faces the PDF
# path embeds; see solidwriting/assets/fonts).
FONT_FILES: Final = {
    ARABIC_FONT_FAMILY: "NotoSansArabic-Regular.ttf",
    HEBREW_FONT_FAMILY: "NotoSansHebrew-Regular.ttf",
    HANGUL_FONT_FAMILY: "NotoSansKR-Regular.ttf",
    CJK_FONT_FAMILY: "NotoSansSC-Regular.ttf",
}

_FAMILY_BY_SCRIPT: Final = {
    "arabic": ARABIC_FONT_FAMILY,
    "hebrew": HEBREW_FONT_FAMILY,
    "hangul": HANGUL_FONT_FAMILY,
    "cjk": CJK_FONT_FAMILY,
}

_RANGES: tuple[tuple[str, tuple[tuple[int, int], ...]], ...] = (
    (
        "arabic",
        (
            (0x0600, 0x06FF),
            (0x0750, 0x077F),
            (0x0870, 0x089F),
            (0x08A0, 0x08FF),
            (0xFB50, 0xFDFF),
            (0xFE70, 0xFEFF),
        ),
    ),
    (
        "hebrew",
        (
            (0x0590, 0x05FF),
            (0xFB1D, 0xFB4F),
        ),
    ),
    (
        "hangul",
        (
            (0x1100, 0x11FF),
            (0x3130, 0x318F),
            (0xA960, 0xA97F),
            (0xAC00, 0xD7AF),
            (0xD7B0, 0xD7FF),
            (0xFFA0, 0xFFDC),
        ),
    ),
    (
        "cjk",
        (
            (0x3040, 0x309F),  # Hiragana
            (0x30A0, 0x30FF),  # Katakana
            (0x3400, 0x4DBF),  # CJK Unified Ext A
            (0x4E00, 0x9FFF),  # CJK Unified
            (0x20000, 0x2A6DF),
            (0x2A700, 0x2B73F),
            (0x2B740, 0x2B81F),
            (0x2B820, 0x2CEAF),
            (0xF900, 0xFAFF),  # CJK Compatibility Ideographs
        ),
    ),
)


def script_of_cp(cp: int) -> str | None:
    for name, ranges in _RANGES:
        for low, high in ranges:
            if low <= cp <= high:
                return name
    return None


def fallback_families_for_text(text: str) -> set[str]:
    out: set[str] = set()
    for ch in text:
        name = script_of_cp(ord(ch))
        if name is not None:
            out.add(_FAMILY_BY_SCRIPT[name])
    return out


def read_font_file(filename: str) -> bytes:
    """Read one of the bundled fallback faces from the package's fonts directory."""

    return (FONTS_DIR / filename).read_bytes()


def run_level_fallback_families(text: str) -> tuple[str | None, str | None]:
    """Pick the (complex-script, East-Asian) fallback families for a run's text.

    Arabic wins over Hebrew when both appear (same slot); Hangul wins over
    the unified CJK range. Either value is ``None`` when no cp of the
    relevant class appears. Used by the run serializer to fill EMPTY model
    slots only - callers must never override a model-set slot.
    """

    cs: str | None = None
    east_asia: str | None = None
    for ch in text:
        name = script_of_cp(ord(ch))
        if name == "arabic":
            cs = ARABIC_FONT_FAMILY
        elif name == "hebrew" and cs is None:
            cs = HEBREW_FONT_FAMILY
        elif name == "hangul":
            east_asia = HANGUL_FONT_FAMILY
        elif name == "cjk" and east_asia is None:
            east_asia = CJK_FONT_FAMILY
    return cs, east_asia


def _iter_block_text(blocks, acc: list[str]) -> None:
    for block in blocks:
        if getattr(block, "runs", None):
            acc.append(text_of_runs(block.runs))
            continue
        rows = getattr(block, "rows", None)
        if rows:
            for row in rows:
                for cell in row.cells:
                    _iter_block_text(cell.blocks, acc)
            continue


def _band_blocks(band: object) -> tuple[object, ...]:
    if isinstance(band, (list, tuple)):
        return tuple(band)
    blocks = getattr(band, "blocks", None)
    return tuple(blocks) if blocks else ()


def fallback_families_for_document(doc: Document) -> set[str]:
    """Bundled fallback families this document needs at least one face of."""

    texts: list[str] = []
    _iter_block_text(doc.blocks, texts)
    section = doc.section
    for band in (
        section.header,
        section.footer,
        section.header_first,
        section.footer_first,
        section.header_even,
        section.footer_even,
    ):
        if band:
            _iter_block_text(_band_blocks(band), texts)
    out: set[str] = set()
    for text in texts:
        out |= fallback_families_for_text(text)
    return out


@dataclass(frozen=True, slots=True)
class FontTableEntry:

    family: str
    panose1: str
    charset: int
    family_class: int
    pitch: int
    usb: tuple[int, int, int, int]
    csb: tuple[int, int]


_FALLBACK_ENTRY: FontTableEntry = FontTableEntry(
    family="", panose1="000000000000000000000000", charset=0,
    family_class=2, pitch=2, usb=(0, 0, 0, 0), csb=(0, 0),
)

_CHARSET_BY_SCRIPT: Final = {"arabic": 178, "hebrew": 177}


def collect_embedding(doc: Document):
    """Build the Axis B embedding parts for the fallback faces present in ``doc``.

    Returns ``None`` when the document text does not use any of the four
    scripts, so Latin-only documents get byte-identical output to before
    Axis B landed.
    """

    from solidwriting.formats.docx import font_embedding

    families = fallback_families_for_document(doc)
    if not families:
        return None
    faces: list[font_embedding.EmbeddedFace] = []
    for family in sorted(families):
        filename = FONT_FILES[family]
        data = read_font_file(filename)
        metrics = read_face_metrics(data, family)
        panose = metrics.panose1  # already a 20-hex-digit ST_LongHexNumber
        # w:usb0..3/w:csb0..1 are ST_LongHexNumber (max 8 hex digits).
        usb = [f"{v:08X}" for v in metrics.usb]
        csb = [f"{v:08X}" for v in metrics.csb]
        faces.append(
            font_embedding.EmbeddedFace(
                family_name=family,
                filename=filename,
                data=data,
                panose=panose,
                charset=metrics.charset,
                family_class=metrics.family_class,
                pitch=metrics.pitch,
                usb0=usb[0],
                usb1=usb[1],
                usb2=usb[2],
                usb3=usb[3],
                csb0=csb[0],
                csb1=csb[1],
            )
        )
    return font_embedding.build_embedding(tuple(faces))


def read_face_metrics(ttf_bytes: bytes, family: str) -> FontTableEntry:
    """Best-effort OS/2 metrics for the fontTable panose/signature.

    The panose/signature are informational for OOXML (font matching); on any
    parse failure a zeroed record is returned and embedding proceeds, because
    the embedded bytes themselves are what OOXML actually uses.
    """

    try:
        from fontTools.ttLib import TTFont  # type: ignore[import-untyped]

        tt = TTFont(io.BytesIO(ttf_bytes), lazy=True, recalcBBoxes=False)
        os2 = tt["OS/2"]
        pan = os2.panose
        values = (
            pan.bFamilyType,
            pan.bSerifStyle,
            pan.bWeight,
            pan.bProportion,
            pan.bContrast,
            pan.bStrokeVariation,
            pan.bArmStyle,
            pan.bLetterForm,
            pan.bMidline,
            pan.bXHeight,
        )
        panose1 = "".join(f"{v:02X}" for v in values)
        script = next(
            (s for s, fam in _FAMILY_BY_SCRIPT.items() if fam == family), "cjk"
        )
        return FontTableEntry(
            family=family,
            panose1=panose1,
            charset=_CHARSET_BY_SCRIPT.get(script, 0),
            family_class=2,
            pitch=2,
            usb=(
                os2.ulUnicodeRange1,
                os2.ulUnicodeRange2,
                os2.ulUnicodeRange3,
                os2.ulUnicodeRange4,
            ),
            csb=(os2.ulCodePageRange1, os2.ulCodePageRange2),
        )
    except Exception:
        return FontTableEntry(
            family=family, panose1=_FALLBACK_ENTRY.panose1, charset=0,
            family_class=2, pitch=2, usb=(0, 0, 0, 0), csb=(0, 0),
        )
