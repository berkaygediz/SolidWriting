# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Legacy Word binary (``.doc``) import: dispatch and structural decoding.

The dispatch layer needs no sample files: the compound-file signature is sniffed before
``open_archive``, a non-Word OLE container surfaces as ``UNSUPPORTED_DOC``, and the docx paths
(``NOT_ZIP``, a PK zip) are proven untouched by the legacy branch.
"""

from __future__ import annotations

import struct
from collections.abc import Callable

from docx_fixture import make_docx

from solidwriting.formats.doc.fib import Fib
from solidwriting.formats.doc.field import FieldSpans, parse_fields
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import ImportError, ImportResult
from solidwriting.model.document import (
    Paragraph,
    ShapeBlock,
)

#: OLE2/CFB signature - the byte order run_import dispatches on.
_OLE = bytes((0xD0, 0xCF, 0x11, 0xE0, 0xA1, 0xB1, 0x1A, 0xE1))

def _err_code(fn: Callable[[], object]) -> str:
    try:
        fn()
    except ImportError as e:
        return e.code
    raise AssertionError("expected ImportError")


def test_non_word_compound_file_reports_unsupported_doc():
    """OLE magic but no readable FIB -> UNSUPPORTED_DOC, never ENCRYPTED."""
    # Right signature, corrupt body: the header's sector-size field is 0, so
    # the container reader rejects it long before any Word-format parsing.
    blob = _OLE + bytes(600)
    assert _err_code(lambda: run_import(blob)) == "UNSUPPORTED_DOC"


def test_non_zip_bytes_still_report_not_zip():
    """A plain non-zip payload keeps taking the docx path (NOT_ZIP)."""
    assert _err_code(lambda: run_import(bytes([1, 2, 3, 4, 5]))) == "NOT_ZIP"


def test_docx_path_is_untouched_by_the_doc_dispatch():
    """A real zip still reaches the full docx pipeline (regression pin)."""
    body = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body><w:p/></w:body></w:document>"
    )
    result = run_import(make_docx({"word/document.xml": body}))
    assert isinstance(result, ImportResult)
    assert len(result.doc.blocks) >= 1
    assert result.media == ()


def _one_field(body: str, result: str = "R") -> FieldSpans:
    """``parse_fields`` over a single field with a result zone."""
    text = f"\x13 {body} \x14 {result} \x15"
    return parse_fields(text, len(text))


def _band_text(band: object) -> str:
    """Joined paragraph text of one SectionProps band (``None`` -> "")."""
    if band is None:
        return ""
    return "".join(
        r.text
        for block in band  # type: ignore[union-attr]
        if isinstance(block, Paragraph)
        for r in block.runs
    )


def _shapes_of(blocks: object) -> list[ShapeBlock]:
    """Top-level ShapeBlocks of a block sequence."""
    return [b for b in blocks if isinstance(b, ShapeBlock)]  # type: ignore[union-attr]


def _shape_text(shape: ShapeBlock) -> str:
    """Joined paragraph text inside a shape's text body."""
    if shape.text is None:
        return ""
    return "".join(
        r.text
        for para in shape.text.blocks
        if isinstance(para, Paragraph)
        for r in para.runs
    )


def test_doc_default_char_style_uses_ftc0():
    """MS-DOC default CHP font is ftc=0 (font_names[0]), not Georgia."""
    from solidwriting.formats.doc.importer import _char_style, _doc_default_char_style

    style = _doc_default_char_style(("Times New Roman", "Arial"))
    assert style.font_family == "Times New Roman"
    assert _char_style((), ("Times New Roman", "Arial")).font_family == "Times New Roman"
    assert _doc_default_char_style(()).font_family == "Georgia, serif"


def test_doc_spa_decodes_anchor_positioning():
    """FSPA bx/by/fBelowText bits map to rel_from_h, rel_from_v, and below_text."""
    from solidwriting.formats.doc.txbx import read_spa

    # 1 FSPA entry: 2 CPs (8 bytes) + 26 bytes FSPA = 34 bytes
    cps = struct.pack("<2I", 10, 20)
    # lid=7, left=1440, top=720, right=4320, bottom=2160
    # byte 20: fHdr=0, bx=1 (page) << 1, by=2 (paragraph) << 3, wr=3 (none) << 5
    b20 = (1 << 1) | (2 << 3) | (3 << 5)
    # byte 21: fBelowText=1 << 5
    b21 = 1 << 5
    spa_bytes = struct.pack("<iiiiiBB4s", 7, 1440, 720, 4320, 2160, b20, b21, b"\x00" * 4)
    table = cps + spa_bytes
    blob = bytearray(60 * 8)
    struct.pack_into("<II", blob, 40 * 8, 0, len(table))
    fib = Fib(
        nFib=193,
        lid=0x409,
        f_encrypted=False,
        f_complex=False,
        table_stream="1Table",
        ccp_text=100,
        ccp_ftn=0,
        ccp_hdd=0,
        reserved3=0,
        ccp_atn=0,
        ccp_edn=0,
        ccp_txbx=0,
        ccp_hdr_txbx=0,
        _data=bytes(blob),
        _blob_off=0,
        _pairs=60,
    )
    anchors = read_spa(table, fib, 40)
    assert len(anchors) == 1
    assert anchors[0].rel_from_h == "page"
    assert anchors[0].rel_from_v == "paragraph"
    assert anchors[0].below_text is True
    assert anchors[0].wrap_square is False


def test_palatino_linotype_maps_to_caladea_clone():
    """Windows Palatino Linotype maps to the Caladea serif clone like Palatino."""
    from solidwriting.layout.clones import approximate_clone_for

    assert approximate_clone_for("Palatino Linotype") == "Caladea"