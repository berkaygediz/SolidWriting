# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""``w:mirrorMargins`` and ``w:pgMar/@w:gutter``: the two page-setup settings that
describe how a sheet's INSIDE edge is found.

* ``w:mirrorMargins`` (settings.xml) flips the inside/outside pair on even pages
  so a bound document has its binding edge on the same side of every sheet.
* ``w:pgMar/@w:gutter`` is the extra binding margin OOXML adds to that edge.

Both were measured as DROPPED before this round: neither reached the model and
neither came back out of the exporter. The layout side follows, because the
content box now has to be stamped per page SIDE rather than once per section."""

from __future__ import annotations

import io
import zipfile
from dataclasses import replace

from docx_fixture import CONTENT_TYPES_XML, document_xml, make_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)

# ---------------------------------------------------------------------------


def _settings(inner: str) -> str:
    return (
        '<?xml version="1.0"?><w:settings '
        'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"{inner}</w:settings>"
    )


def _package(settings_inner: str = "", pg_mar_extra: str = "") -> bytes:
    """A one-paragraph package whose body sectPr declares the geometry."""
    sect = (
        '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
        '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" '
        f'w:header="720" w:footer="720"{pg_mar_extra}/></w:sectPr>'
    )
    body = f"<w:p><w:r><w:t>hello</w:t></w:r></w:p>{sect}"
    return make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(body),
            "word/settings.xml": _settings(settings_inner),
        }
    )


def _part(data: bytes, name: str) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read(name).decode("utf-8")


# ---------------------------------------------------------------------------
# w:mirrorMargins - read


def test_reads_wmirror_margins_from_the_settings_part() -> None:
    r"""
    "reads w:mirrorMargins from the settings part"
    """
    doc = run_import(_package("<w:mirrorMargins/>")).doc
    assert doc.mirror_margins is True


def test_a_settings_part_without_wmirror_margins_leaves_the_flag_off() -> None:
    r"""
    "a settings part without w:mirrorMargins leaves the flag off"
    """
    assert run_import(_package()).doc.mirror_margins is False


# ---------------------------------------------------------------------------
# w:mirrorMargins - write


def test_export_re_emits_wmirror_margins_in_the_settings_part() -> None:
    r"""
    "export re-emits w:mirrorMargins in the settings part"
    """
    out = write_docx(run_import(_package("<w:mirrorMargins/>")).doc).bytes
    assert "<w:mirrorMargins" in _part(out, "word/settings.xml")


def test_export_leaves_wmirror_margins_off_for_an_unmirrored_document() -> None:
    r"""
    "export leaves w:mirrorMargins off for an unmirrored document"
    """
    out = write_docx(run_import(_package()).doc).bytes
    assert "<w:mirrorMargins" not in _part(out, "word/settings.xml")


def test_wmirror_margins_rides_before_the_default_tab_stop() -> None:
    r"""
    CT_Settings is an xsd:sequence - w:mirrorMargins(15) comes after
    w:displayBackgroundShape(7) and before w:defaultTabStop(39), or OOXML
    rejects the part.
    """
    doc = run_import(_package("<w:mirrorMargins/>")).doc
    settings = _part(
        write_docx(replace(doc, default_tab_stop_px=72.0)).bytes, "word/settings.xml"
    )
    assert settings.find("<w:mirrorMargins") < settings.find("<w:defaultTabStop")


def test_the_mirror_flag_survives_an_idempotent_round_trip() -> None:
    r"""
    "the mirror flag survives an idempotent round trip"
    """
    once = run_import(_package("<w:mirrorMargins/>")).doc
    twice = run_import(write_docx(once).bytes).doc
    assert (once.mirror_margins, twice.mirror_margins) == (True, True)


# ---------------------------------------------------------------------------
# w:gutter - read / write


def test_reads_the_binding_gutter_from_wpgmar() -> None:
    r"""
    "reads the binding gutter from w:pgMar"
    """
    # 360 twips is OOXML's 0.25in gutter -> 24px.
    doc = run_import(_package(pg_mar_extra=' w:gutter="360"')).doc
    assert doc.section.gutter_px == 24.0


def test_an_absent_gutter_reads_as_no_gutter() -> None:
    r"""
    "an absent gutter reads as no gutter"
    """
    assert run_import(_package()).doc.section.gutter_px == 0.0


def test_export_re_emits_the_binding_gutter() -> None:
    r"""
    "export re-emits the binding gutter"
    """
    out = write_docx(run_import(_package(pg_mar_extra=' w:gutter="360"')).doc).bytes
    assert 'w:gutter="360"' in _part(out, "word/document.xml")


def test_a_zero_gutter_stays_off_wpgmar() -> None:
    r"""
    OOXML's default is 0, so emitting ``w:gutter="0"`` would be noise the
    importer throws straight back out.
    """
    out = write_docx(run_import(_package()).doc).bytes
    assert "w:gutter" not in _part(out, "word/document.xml")


def test_the_gutter_round_trips_idempotently() -> None:
    r"""
    "the gutter round trips idempotently"
    """
    once = run_import(_package(pg_mar_extra=' w:gutter="360"')).doc
    twice = run_import(write_docx(once).bytes).doc
    assert (once.section.gutter_px, twice.section.gutter_px) == (24.0, 24.0)


def test_the_gutter_survives_a_mid_document_section_break() -> None:
    r"""
    A paragraph-level ``w:sectPr`` carries its own ``w:pgMar``; the gutter has
    to travel through the SectionPatch or a section break silently drops it.
    """
    inner_sect = (
        '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
        '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" '
        'w:header="720" w:footer="720" w:gutter="720"/></w:sectPr>'
    )
    body = (
        "<w:p><w:pPr>"
        + inner_sect
        + "</w:pPr><w:r><w:t>section one</w:t></w:r></w:p>"
        + "<w:p><w:r><w:t>section two</w:t></w:r></w:p>"
        + '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
        + '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" '
        + 'w:header="720" w:footer="720"/></w:sectPr>'
    )
    src = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(body),
            "word/settings.xml": _settings(""),
        }
    )
    doc = run_import(src).doc
    first = doc.blocks[0]
    assert isinstance(first, Paragraph)
    assert first.style.section_break is not None
    patch = first.style.section_break.props
    assert patch.gutter_px == 48.0  # 720 twips
    assert 'w:gutter="720"' in _part(write_docx(doc).bytes, "word/document.xml")


# ---------------------------------------------------------------------------
# Layout - the content box is stamped per page SIDE


_CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
_PARA = ParaStyle(
    align="left",
    line_height=1,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def _para(block_id: str) -> Paragraph:
    return Paragraph(
        id=block_id,
        revision=0,
        runs=(Run(text=f"text {block_id}", style=_CHAR),),
        style=_PARA,
    )


def _sheet_doc(*, mirror: bool, gutter: float = 0.0) -> Document:
    """An asymmetric 48/144-margin sheet, filled past a second page."""
    section = SectionProps(
        page_width_px=816.0,
        page_height_px=1056.0,
        margin_px=PageMargins(top=96.0, right=144.0, bottom=96.0, left=48.0),
        gutter_px=gutter,
    )
    return Document(
        section=section,
        blocks=tuple(_para(f"p{i}") for i in range(120)),
        mirror_margins=mirror,
    )


def test_mirror_margins_flip_the_content_box_on_even_pages() -> None:
    r"""
    Page 1 keeps the left edge as its inside; page 2 - the back of the sheet -
    moves the box to the right, exactly ``dx = right - left - gutter``.
    """
    pages = create_layout_engine().layout(_sheet_doc(mirror=True)).pages
    assert len(pages) >= 2
    odd, even = pages[0], pages[1]
    assert (odd.margin_px.left, odd.margin_px.right) == (48.0, 144.0)
    assert (even.margin_px.left, even.margin_px.right) == (144.0, 48.0)
    # Only the box's x moves - the measure is identical on both sides.
    assert odd.width_px - odd.margin_px.left - odd.margin_px.right == (
        even.width_px - even.margin_px.left - even.margin_px.right
    )


def test_a_placed_block_follows_the_mirrored_box() -> None:
    r"""
    "a placed block follows the mirrored box"
    """
    pages = create_layout_engine().layout(_sheet_doc(mirror=True)).pages
    assert len(pages) >= 2
    assert pages[0].blocks[0].x == 48.0
    assert pages[1].blocks[0].x == 144.0


def test_without_mirror_margins_every_page_keeps_the_same_box() -> None:
    r"""
    "without mirror margins every page keeps the same box"
    """
    pages = create_layout_engine().layout(_sheet_doc(mirror=False)).pages
    assert len(pages) >= 2
    for pg in pages[:3]:
        assert (pg.margin_px.left, pg.margin_px.right) == (48.0, 144.0)
        assert pg.blocks[0].x == 48.0


def test_the_gutter_widens_the_binding_side_of_an_unmirrored_page() -> None:
    r"""
    OOXML adds ``w:gutter`` to the left margin, so the box starts 24px further in.
    """
    pages = create_layout_engine().layout(
        _sheet_doc(mirror=False, gutter=24.0)
    ).pages
    assert pages[0].margin_px.left == 72.0
    assert pages[0].blocks[0].x == 72.0


def test_mirroring_carries_the_gutter_to_the_even_page_inside_edge() -> None:
    r"""
    On a mirrored back sheet the binding edge is the right one, so the gutter
    lands there instead - left becomes the plain outside margin.
    """
    pages = create_layout_engine().layout(
        _sheet_doc(mirror=True, gutter=24.0)
    ).pages
    assert len(pages) >= 2
    assert (pages[0].margin_px.left, pages[0].margin_px.right) == (72.0, 144.0)
    assert (pages[1].margin_px.left, pages[1].margin_px.right) == (144.0, 72.0)
