# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""A producer that never writes ``w:qFormat`` (LibreOffice) still gets Word's usual Quick Styles
gallery.

Three rules are pinned here, all from implementation:
"""

from __future__ import annotations

from docx_fixture import styled_docx, styles_part_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.stylesheet import (
    NamedStyle,
    Stylesheet,
    add_default_gallery,
    default_stylesheet,
)

# A LibreOffice-style part: its own names, no w:qFormat anywhere, and none of
# Word's built-in style definitions.
_LO_STYLES = (
    '<w:style w:type="paragraph" w:default="1" w:styleId="Standard">'
    '<w:name w:val="Standard"/><w:rPr><w:sz w:val="22"/></w:rPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="TextBody">'
    '<w:name w:val="Text Body"/><w:basedOn w:val="Standard"/>'
    '<w:pPr><w:spacing w:after="200"/></w:pPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="Heading1">'
    '<w:name w:val="Heading 1"/><w:basedOn w:val="Standard"/>'
    '<w:pPr><w:outlineLvl w:val="0"/></w:pPr></w:style>'
)

# Word's own part - it marks Normal quick.
_WORD_STYLES = (
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
    '<w:name w:val="Normal"/><w:qFormat/>'
    '<w:rPr><w:sz w:val="22"/></w:rPr></w:style>'
)

_BODY = '<w:p><w:r><w:t>hello</w:t></w:r></w:p>'


def _doc(styles_xml: str | None = _LO_STYLES):
    part = None if styles_xml is None else styles_part_xml(styles_xml)
    return run_import(styled_docx(_BODY, part)).doc


def _ids(doc) -> list[str]:
    return [s.id for s in (doc.stylesheet.styles if doc.stylesheet else ())]


def _quick_ids(doc) -> list[str]:
    return [s.id for s in (doc.stylesheet.styles if doc.stylesheet else ()) if s.quick]


# ---------------------------------------------------------------------------


def test_a_file_that_marks_no_style_quick_gains_the_default_gallery() -> None:
    ids = _ids(_doc())
    for want in ("Normal", "Title", "Subtitle", "Heading1", "Heading2", "Quote"):
        assert want in ids, f"{want} missing from {ids}"


def test_the_file_s_own_style_matching_a_builtin_is_marked_quick_not_duplicated() -> None:
    ids = _ids(_doc())
    assert ids.count("Heading1") == 1
    assert "Heading1" in _quick_ids(_doc())


def test_the_file_s_unrelated_styles_stay_unmarked() -> None:
    """Standard and Text Body match no built-in, so they join no gallery."""
    quick = _quick_ids(_doc())
    assert "Standard" not in quick
    assert "TextBody" not in quick


def test_a_file_that_marks_one_style_quick_is_left_alone() -> None:
    doc = _doc(_WORD_STYLES)
    assert _ids(doc) == ["Normal"]
    assert _quick_ids(doc) == ["Normal"]


def test_export_writes_wqformat_for_every_gallery_style() -> None:
    out = write_docx(_doc()).bytes
    import zipfile
    from io import BytesIO

    with zipfile.ZipFile(BytesIO(out)) as z:
        xml = z.read("word/styles.xml").decode("utf-8")
    # The file's own two unmatched styles stay unmarked; every gallery entry
    # carries the marker.
    assert xml.count("<w:qFormat/>") == len(_quick_ids(_doc()))
    assert xml.count("<w:qFormat/>") >= 7


def test_the_gallery_round_trips_idempotently() -> None:
    once = _doc()
    twice = run_import(write_docx(once).bytes).doc
    assert _ids(twice) == _ids(once)
    assert _quick_ids(twice) == _quick_ids(once)


def test_a_document_without_styles_xml_still_reports_no_stylesheet() -> None:
    assert _doc(None).stylesheet is None


def test_add_default_gallery_never_overwrites_an_existing_id_or_name() -> None:
    """A built-in matched by NAME only keeps the file's own props."""
    file_style = NamedStyle(
        id="AcmeTitle",
        name="Title",  # same display name as a built-in, different id
        char={"font_size_px": 40.0},
        para={},
    )
    sheet = Stylesheet(styles=(file_style,), default_style_id="AcmeTitle")
    out = add_default_gallery(sheet)
    ids = [s.id for s in out.styles]
    assert ids.count("AcmeTitle") == 1
    assert "Title" not in ids, "a style with that name already exists"
    kept = next(s for s in out.styles if s.id == "AcmeTitle")
    assert kept.char == {"font_size_px": 40.0}
    assert kept.quick is True


def test_add_default_gallery_marks_a_matched_builtin_quick() -> None:
    """Matching is by id first, then by name, case-insensitively."""
    sheet = Stylesheet(
        styles=(NamedStyle(id="H1", name="heading 1", char={}, para={}),),
        default_style_id="H1",
    )
    out = add_default_gallery(sheet)
    assert next(s for s in out.styles if s.id == "H1").quick is True


def test_the_guard_lives_at_the_import_seam_not_inside_add_default_gallery() -> None:
    """split: the helper is unconditional, the CALLER decides.

    ``build_stylesheet`` only calls it when no style in the file is quick -
    pinned here by the import path, and by the helper staying unconditional.
    """
    quick_one = NamedStyle(id="Normal", name="Normal", char={}, para={}, quick=True)
    only = NamedStyle(id="AcmeBody", name="Acme Body", char={}, para={})
    helper_out = add_default_gallery(
        Stylesheet(styles=(quick_one, only), default_style_id="Normal")
    )
    assert "Title" in [s.id for s in helper_out.styles], "the helper itself adds"

    part = styles_part_xml(
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
        '<w:name w:val="Normal"/><w:qFormat/>'
        '<w:rPr><w:sz w:val="22"/></w:rPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="AcmeBody">'
        '<w:name w:val="Acme Body"/><w:basedOn w:val="Normal"/></w:style>'
    )
    doc = run_import(styled_docx(_BODY, part)).doc
    assert _ids(doc) == ["Normal", "AcmeBody"], "the import seam does not call it"


def test_the_added_gallery_matches_the_editor_s_own_default_catalog() -> None:
    """Nothing is invented: the appended set IS make_default_stylesheet()."""
    catalog = {s.id for s in default_stylesheet().styles}
    doc = _doc()
    added = {i for i in _ids(doc) if i not in {"Standard", "TextBody", "Heading1"}}
    assert added == catalog - {"Heading1"}
