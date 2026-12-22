# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Disambiguate bundled font names before ReportLab registers their faces."""

from __future__ import annotations

import io
from pathlib import Path

from fontTools.ttLib import TTFont  # type: ignore[import-untyped]

# These bundled bold faces carry their regular counterpart's PostScript name.
# Restrict the repair to the known registration keys and expected original name.
_BOLD_NAMES = {
    "Arimo-Bold.ttf": ("Arimo-Regular", "Arimo-SolidWritingBold"),
    "Arimo-BoldItalic.ttf": ("Arimo-Italic", "Arimo-SolidWritingBoldItalic"),
    "Gelasio-Bold.ttf": ("Gelasio-Regular", "Gelasio-SolidWritingBold"),
    "Gelasio-BoldItalic.ttf": ("Gelasio-Italic", "Gelasio-SolidWritingBoldItalic"),
}


def reportlab_font_source(name: str, source: bytes | str) -> bytes | str:
    """Give affected bold subsets a distinct PostScript name without changing glyphs."""
    names = _BOLD_NAMES.get(name)
    if names is None:
        return source
    data = source if isinstance(source, bytes) else Path(source).read_bytes()
    font = TTFont(io.BytesIO(data))
    try:
        table = font["name"]
        if table.getDebugName(6) != names[0] or font["OS/2"].usWeightClass != 700:
            return source
        for record in table.names:
            if record.nameID == 6:
                record.string = names[1].encode(record.getEncoding())
        output = io.BytesIO()
        font.save(output)
        return output.getvalue()
    finally:
        font.close()
