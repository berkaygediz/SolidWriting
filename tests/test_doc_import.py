# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Legacy OOXML binary (``.doc``) import: dispatch and structural decoding.

The dispatch layer needs no sample files: the compound-file signature is sniffed before
``open_archive``, a non-Word OLE container surfaces as ``UNSUPPORTED_DOC``, and the docx paths
(``NOT_ZIP``, a PK zip) are proven untouched by the legacy branch.
"""

from __future__ import annotations

from collections.abc import Callable

from docx_fixture import make_docx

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
    # the container reader rejects it long before any OOXML-format parsing.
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


def test_palatino_linotype_maps_to_caladea_clone():
    """Palatino Linotype maps to the bundled Source Serif 4 serif clone like Palatino."""
    from solidwriting.layout.clones import approximate_clone_for

    assert approximate_clone_for("Palatino Linotype") == "Source Serif 4"


def test_doc_form_feed_splits_into_page_break_before_paragraph():
    """MS-DOC hard page breaks (\\x0c) strip the control char and set
    page_break_before=True on the following paragraph."""
    from types import SimpleNamespace

    from unified_libs.msdoc.piece import Piece

    from solidwriting.formats.doc.importer import (
        _assemble,
        _FcLookup,
        _Mint,
        _PieceLookup,
        _walk_marks,
    )

    text = "Page one\r\x0cPage two\rBefore\x0cAfter\r"
    pieces = _PieceLookup((Piece(0, len(text), 0, True),))
    papx = _FcLookup(())
    hidden = bytearray(len(text))
    marks = _walk_marks(text, pieces, papx, SimpleNamespace(ccp_text=len(text)), hidden)
    blocks = _assemble(
        text, pieces, marks, _FcLookup(()), papx, (), _Mint(), hidden, {}, (), (), None
    )
    paras = [b for b in blocks if isinstance(b, Paragraph)]
    texts = ["".join(r.text for r in p.runs) for p in paras]
    assert texts == ["Page one", "Page two", "Before", "After"]
    assert all("\x0c" not in t for t in texts)
    assert paras[0].style.page_break_before is None
    assert paras[1].style.page_break_before is True
    assert paras[2].style.page_break_before is None
    assert paras[3].style.page_break_before is True
