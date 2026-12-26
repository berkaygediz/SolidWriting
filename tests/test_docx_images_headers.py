# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for DOCX images in headers."""

from __future__ import annotations

import io
import re
import zipfile

from docx_fixture import (
    CONTENT_TYPES_XML,
    PNG_1PX,
    REL_TYPES,
    RelSpec,
    document_xml,
    drawing_xml,
    footer_part_xml,
    header_part_xml,
    make_docx,
    rels_xml,
)

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import (
    FieldSpecPage,
    ImageAnchor,
    ImageBlock,
    Paragraph,
    TableBlock,
)


def para(b) -> Paragraph:
    assert b.kind == "paragraph"  # paragraph block
    assert isinstance(b, Paragraph)
    return b


def image(b) -> ImageBlock:
    assert b.kind == "image"  # image block
    assert isinstance(b, ImageBlock)
    return b


def text(p: Paragraph) -> str:
    return "".join(r.text for r in p.runs)


def codes(r) -> list[str]:
    return [w.code for w in r.warnings]


def docx_with_image(body: str, extra: dict | None = None) -> bytes:
    """
    (document.xml + rels + a PNG media part)."""
    parts: dict[str, str | bytes] = {
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document_xml(body),
        "word/_rels/document.xml.rels": rels_xml(
            [RelSpec(id="rId10", type=REL_TYPES.image, target="media/img.png")]
        ),
        "word/media/img.png": PNG_1PX,
    }
    parts.update(extra or {})
    return make_docx(parts)


# ---------------------------------------------------------------------------


def test_keeps_an_inline_drawing_with_surrounding_text() -> None:
    """Keep mixed text and an inline drawing in the same paragraph."""
    r = run_import(
        docx_with_image(
            '<w:p><w:r><w:t>before</w:t>'
            f'{drawing_xml("rId10", 914400, 457200)}'
            "<w:t>after</w:t></w:r></w:p>"
        )
    )
    assert len(r.doc.blocks) == 1
    p = para(r.doc.blocks[0])
    assert text(p) == "before\ufffcafter"
    images = [run.style.inline_image for run in p.runs if run.style.inline_image is not None]
    assert len(images) == 1
    img = images[0]
    assert img is not None
    assert re.match(r"sw-image:", img.src)
    assert img.width_px == 96  # 1 inch
    assert img.height_px == 48
    assert len(r.media_urls) == 1
    assert r.media_urls[0] == img.src


def test_maps_an_imageonly_paragraph_to_a_single_imageblock_no_stray_empties() -> None:
    r"""
    "maps an image-only paragraph to a single ImageBlock (no stray empties)"
    """
    r = run_import(
        docx_with_image(f"<w:p><w:r>{drawing_xml('rId10', 914400, 914400)}</w:r></w:p>")
    )
    assert len(r.doc.blocks) == 1
    image(r.doc.blocks[0])


def test_maps_unanchored_inline_image_to_block_wrap_semantics() -> None:
    r = run_import(
        docx_with_image(f"<w:p><w:r>{drawing_xml('rId10', 914400, 914400)}</w:r></w:p>")
    )

    img = image(r.doc.blocks[0])
    assert img.anchor is None
    assert img.wrap == "block"


def test_inherits_block_alignment_from_the_paragraph() -> None:
    r"""
    "inherits block alignment from the paragraph"
    """
    r = run_import(
        docx_with_image(
            '<w:p><w:pPr><w:jc w:val="center"/></w:pPr>'
            f"<w:r>{drawing_xml('rId10', 914400, 914400)}</w:r></w:p>"
        )
    )
    assert image(r.doc.blocks[0]).align == "center"


def test_demotes_overlapwrapped_anchored_images_into_the_text_flow_with_a_warning() -> None:
    r"""
    "demotes overlap-wrapped anchored images into the text flow with a warning"
    """
    r = run_import(
        docx_with_image(f"<w:p><w:r>{drawing_xml('rId10', 914400, 914400, True)}</w:r></w:p>")
    )
    img = image(r.doc.blocks[0])
    assert img.wrap is None  # block flow
    assert "images-anchored" in codes(r)


def test_maps_squarewrapped_anchors_to_floating_images_wrap_square() -> None:
    r"""
    "maps square-wrapped anchors to floating images (wrap: square)"
    """
    anchor = (
        '<w:drawing><wp:anchor><wp:extent cx="914400" cy="457200"/>'
        '<wp:positionH relativeFrom="margin"><wp:align>right</wp:align></wp:positionH>'
        '<wp:wrapSquare wrapText="bothSides"/>'
        "<a:graphic><a:graphicData><pic:pic><pic:blipFill>"
        '<a:blip r:embed="rId10"/></pic:blipFill></pic:pic></a:graphicData></a:graphic>'
        "</wp:anchor></w:drawing>"
    )
    r = run_import(docx_with_image(f"<w:p><w:r>{anchor}<w:t>wrapped text</w:t></w:r></w:p>"))
    img = image(r.doc.blocks[0])
    assert img.wrap == "square"
    assert img.align == "right"
    assert "images-anchored" not in codes(r)  # faithful float, no warning


def test_maps_a_wrapnone_behinddoc_anchor_to_a_behindtext_background_image() -> None:
    r"""
    "maps a wrapNone behindDoc anchor to a behind-text background image (not block flow)"
    """
    # A full-page decorative background, as OOXML ships PARTY INVITATION.docx:
    # behindDoc + wrapNone + posOffset positioning. Must NOT become a flow block.
    anchor = (
        '<w:drawing><wp:anchor behindDoc="1">'
        '<wp:positionH relativeFrom="margin"><wp:posOffset>-933450</wp:posOffset></wp:positionH>'
        '<wp:positionV relativeFrom="paragraph">'
        "<wp:posOffset>-2266950</wp:posOffset></wp:positionV>"
        '<wp:extent cx="7772400" cy="10058400"/><wp:wrapNone/>'
        '<wp:docPr id="18" name="Picture 18"><a:extLst><a:ext>'
        '<adec:decorative val="1"/></a:ext></a:extLst></wp:docPr>'
        "<a:graphic><a:graphicData><pic:pic><pic:blipFill>"
        '<a:blip r:embed="rId10"/></pic:blipFill></pic:pic></a:graphicData></a:graphic>'
        "</wp:anchor></w:drawing>"
    )
    r = run_import(docx_with_image(f"<w:p><w:r>{anchor}</w:r></w:p>"))
    img = image(r.doc.blocks[0])
    assert img.wrap is None  # not a flow/float image
    assert img.anchor == ImageAnchor(
        behind=True,
        offset_x_px=-98,  # -933450 EMU / 9525
        offset_y_px=-238,  # -2266950 EMU / 9525
        rel_from_h="margin",
        rel_from_v="paragraph",
        decorative=True,
    )
    assert "images-anchored" not in codes(r)  # faithfully placed, no warning


def test_reuses_one_blob_url_when_the_same_media_part_is_referenced_twice() -> None:
    r"""
    "reuses one blob URL when the same media part is referenced twice"
    """
    r = run_import(
        docx_with_image(
            "<w:p><w:r>"
            f"{drawing_xml('rId10', 914400, 914400)}"
            f"{drawing_xml('rId10', 457200, 457200)}"
            "</w:r></w:p>"
        )
    )
    assert len(r.doc.blocks) == 2
    assert image(r.doc.blocks[0]).src == image(r.doc.blocks[1]).src
    assert len(r.media_urls) == 1


def test_unwraps_mcalternatecontent_how_word_actually_ships_drawings() -> None:
    r"""
    "unwraps mc:AlternateContent (how OOXML actually ships drawings)"
    """
    body = (
        "<w:p><w:r><mc:AlternateContent><mc:Choice Requires=\"wpg\">"
        f'{drawing_xml("rId10", 914400, 457200)}</mc:Choice>'
        "<mc:Fallback><w:pict><v:shape style=\"width:72pt;height:36pt\">"
        '<v:imagedata r:id="rId10"/></v:shape></w:pict></mc:Fallback>'
        "</mc:AlternateContent></w:r></w:p>"
    )
    r = run_import(docx_with_image(body))
    assert len(r.doc.blocks) == 1  # Choice used, Fallback NOT duplicated
    img = image(r.doc.blocks[0])
    assert img.width_px == 96
    assert len(r.media_urls) == 1


def test_imports_legacy_vml_pictures_wpict_with_ptbased_sizing() -> None:
    r"""
    "imports legacy VML pictures (w:pict) with pt-based sizing"
    """
    body = (
        '<w:p><w:r><w:pict><v:shape style="width:72pt;height:36pt">'
        '<v:imagedata r:id="rId10"/></v:shape></w:pict></w:r></w:p>'
    )
    r = run_import(docx_with_image(body))
    img = image(r.doc.blocks[0])
    assert img.width_px == 96  # 72pt = 1in
    assert img.height_px == 48


def test_imports_an_inline_image_mixed_with_text_inside_a_table_cell() -> None:
    r"""
    "imports an inline image mixed with text inside a table cell"
    """
    body = (
        "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>x</w:t>"
        f'{drawing_xml("rId10", 914400, 457200)}'
        "</w:r></w:p></w:tc></w:tr></w:tbl>"
    )
    r = run_import(docx_with_image(body))
    tbl = r.doc.blocks[0]
    assert tbl.kind == "table"
    assert isinstance(tbl, TableBlock)
    cell_blocks = tbl.rows[0].cells[0].blocks
    assert len(cell_blocks) == 1
    paragraph = para(cell_blocks[0])
    assert text(paragraph) == "x\ufffc"
    inline = next(run for run in paragraph.runs if run.style.inline_image is not None)
    img = inline.style.inline_image
    assert img is not None
    assert re.match(r"sw-image:", img.src)
    assert img.width_px == 96
    assert img.src in r.media_urls


def test_skips_unsupported_formats_metafiles_with_a_warning() -> None:
    r"""
    "skips unsupported formats (metafiles) with a warning"
    """
    bytes_ = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(
                f"<w:p><w:r>{drawing_xml('rId10', 914400, 914400)}</w:r></w:p>"
            ),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec(id="rId10", type=REL_TYPES.image, target="media/img.emf")]
            ),
            "word/media/img.emf": PNG_1PX,
        }
    )
    r = run_import(bytes_)
    assert all(b.kind != "image" for b in r.doc.blocks) is True
    assert "media-unsupported" in codes(r)
    assert len(r.media_urls) == 0


def test_warns_when_a_drawing_has_no_image_reference() -> None:
    r"""
    "warns when a drawing has no image reference"
    """
    r = run_import(
        docx_with_image("<w:p><w:r><w:drawing><wp:inline/></w:drawing><w:t>t</w:t></w:r></w:p>")
    )
    assert text(para(r.doc.blocks[0])) == "t"
    assert "images-skipped" in codes(r)


# ---------------------------------------------------------------------------


def test_passes_https_linked_images_through_by_url_not_a_blob_not_revocable() -> None:
    r"""
    "passes http(s) linked images through by URL (not a blob, not revocable)"
    """
    bytes_ = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(
                f"<w:p><w:r>{drawing_xml('rId10', 914400, 914400)}</w:r></w:p>"
            ),
            "word/_rels/document.xml.rels": rels_xml(
                [
                    RelSpec(
                        id="rId10",
                        type=REL_TYPES.image,
                        target="https://example.com/pic.png",
                        external=True,
                    )
                ]
            ),
        }
    )
    r = run_import(bytes_)
    img = image(r.doc.blocks[0])
    assert img.src == "https://example.com/pic.png"
    # Portable handle for a linked image - survives serialize (which blanks src)
    # and drives export's r:link re-emission.
    assert img.external_src == "https://example.com/pic.png"
    assert len(r.media_urls) == 0  # nothing to revoke
    assert "media-external" in codes(r)


def test_resolves_ablip_rlink_link_to_file_the_markup_word_emits_for_linked_images() -> None:
    r"""
    "resolves a:blip r:link ('Link to File'), the markup OOXML emits for linked images"
    """
    bytes_ = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            # Real linked images reference the rel via r:link, not r:embed.
            "word/document.xml": document_xml(
                f"<w:p><w:r>{drawing_xml('rId10', 914400, 914400, False, 'link')}</w:r></w:p>"
            ),
            "word/_rels/document.xml.rels": rels_xml(
                [
                    RelSpec(
                        id="rId10",
                        type=REL_TYPES.image,
                        target="https://example.com/linked.jpg",
                        external=True,
                    )
                ]
            ),
        }
    )
    r = run_import(bytes_)
    img = image(r.doc.blocks[0])
    assert img.src == "https://example.com/linked.jpg"
    assert img.external_src == "https://example.com/linked.jpg"
    assert "images-skipped" not in codes(r)  # was dropped before r:link support


def test_skips_linked_images_pointing_at_local_files() -> None:
    r"""
    "skips linked images pointing at local files"
    """
    bytes_ = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(
                f"<w:p><w:r>{drawing_xml('rId10', 914400, 914400)}<w:t>t</w:t></w:r></w:p>"
            ),
            "word/_rels/document.xml.rels": rels_xml(
                [
                    RelSpec(
                        id="rId10",
                        type=REL_TYPES.image,
                        target="file:///C:/photos/pic.png",
                        external=True,
                    )
                ]
            ),
        }
    )
    r = run_import(bytes_)
    assert all(b.kind != "image" for b in r.doc.blocks) is True
    assert "media-external-unreachable" in codes(r)


# ---------------------------------------------------------------------------


def sect(refs: str) -> str:
    return f'<w:sectPr>{refs}<w:pgSz w:w="12240" w:h="15840"/></w:sectPr>'


DEFAULT_BODY = "<w:p><w:r><w:t>body</w:t></w:r></w:p>"


def docx_with_header_footer(opts: dict) -> bytes:
    refs = ""
    if opts.get("header_xml") is not None:  # header XML is present
        ref_type = opts.get("header_ref_type") or "default"  # default when absent
        refs += f'<w:headerReference w:type="{ref_type}" r:id="rIdH"/>'
    if opts.get("footer_xml") is not None:
        refs += '<w:footerReference w:type="default" r:id="rIdF"/>'
    refs += opts.get("extra_refs") or ""  # empty when absent
    rels: list[RelSpec] = []
    if opts.get("header_xml") is not None:
        rels.append(RelSpec(id="rIdH", type=REL_TYPES.header, target="header1.xml"))
    if opts.get("footer_xml") is not None:
        rels.append(RelSpec(id="rIdF", type=REL_TYPES.footer, target="footer1.xml"))
    parts: dict[str, str | bytes] = {
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document_xml(
            f'{opts.get("body") or DEFAULT_BODY}{sect(refs)}'  # body defaults to DEFAULT_BODY
        ),
        "word/_rels/document.xml.rels": rels_xml(rels),
    }
    if opts.get("header_xml") is not None:
        parts["word/header1.xml"] = opts["header_xml"]
    if opts.get("footer_xml") is not None:
        parts["word/footer1.xml"] = opts["footer_xml"]
    parts.update(opts.get("extra") or {})
    return make_docx(parts)


def test_imports_and_reexports_a_bookmark_inside_a_header() -> None:
    r"""
    "imports and re-exports a bookmark inside a header"
    """
    r = run_import(
        docx_with_header_footer(
            {
                "header_xml": header_part_xml(
                    '<w:p><w:bookmarkStart w:id="7" w:name="hdrMark"/>'
                    "<w:r><w:t>top</w:t></w:r><w:bookmarkEnd w:id=\"7\"/></w:p>"
                ),
            }
        )
    )
    # imported: the bookmark resolves to the header band's paragraph
    bookmark = (r.doc.bookmarks or {}).get("hdrMark")
    assert bookmark is not None
    header = r.doc.section.header
    assert header is not None  # header!
    assert bookmark.start.block_id == para(header[0]).id
    # re-exported: the marker lands in the HEADER part, not just the body
    parts = write_docx(r.doc).bytes
    with zipfile.ZipFile(io.BytesIO(parts)) as zf:
        header_part = next(n for n in zf.namelist() if re.match(r"word/header\d+\.xml$", n))
        assert 'w:name="hdrMark"' in zf.read(header_part).decode("utf-8")


def test_imports_the_default_header_as_a_block_story() -> None:
    r"""
    "imports the default header as a block story"
    """
    r = run_import(
        docx_with_header_footer(
            {
                "header_xml": header_part_xml(
                    '<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>Confidential</w:t></w:r></w:p>'
                ),
            }
        )
    )
    assert r.doc.section.header is not None
    h = para(r.doc.section.header[0])
    assert text(h) == "Confidential"
    assert h.runs[0].style.bold is True


def test_turns_complex_page_numpages_fields_into_live_page_pages_tokens() -> None:
    r"""
    "turns complex PAGE/NUMPAGES fields into live {page}/{pages} tokens"
    """
    footer = footer_part_xml(
        '<w:p><w:r><w:t xml:space="preserve">Page </w:t></w:r>'
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        "<w:r><w:instrText> PAGE </w:instrText></w:r>"
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        "<w:r><w:t>3</w:t></w:r>"  # stale cached result
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
        '<w:r><w:t xml:space="preserve"> of </w:t></w:r>'
        '<w:fldSimple w:instr=" NUMPAGES "><w:r><w:t>99</w:t></w:r></w:fldSimple></w:p>'
    )
    r = run_import(docx_with_header_footer({"footer_xml": footer}))
    footer_blocks = r.doc.section.footer
    assert footer_blocks is not None  # footer!
    assert text(para(footer_blocks[0])) == "Page {page} of {pages}"


def test_captures_a_body_page_field_as_a_page_field_object() -> None:
    r"""
    "captures a BODY PAGE field as a {page} field object (fixes the old cached-text behavior)"
    """
    body = (
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        "<w:r><w:instrText> PAGE </w:instrText></w:r>"
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        "<w:r><w:t>7</w:t></w:r>"
        '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
    )
    r = run_import(docx_with_header_footer({"body": body, "header_xml": header_part_xml("<w:p/>")}))
    p = para(r.doc.blocks[0])
    assert text(p) == "{page}"  # a live token, not the stale cached "7"
    run = next((rr for rr in p.runs if rr.text == "{page}"), None)
    fid = run.style.field_id if run else None  # optional style field id
    assert fid is not None
    assert (r.doc.fields or {})[fid].spec == FieldSpecPage()


def test_keeps_a_toc_entrys_pageref_cached_number_as_text_must_not_become_a_token() -> None:
    r"""
    "keeps a TOC entry's PAGEREF cached number as text (must NOT become a token)"
    """
    body = (
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        "<w:r><w:instrText> PAGEREF _Toc1 \\h </w:instrText></w:r>"
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        "<w:r><w:t>7</w:t></w:r>"
        '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
    )
    r = run_import(docx_with_header_footer({"body": body, "header_xml": header_part_xml("<w:p/>")}))
    assert text(para(r.doc.blocks[0])) == "7"  # PAGEREF is not a tokenized field


def test_resolves_header_images_through_the_header_parts_own_rels() -> None:
    r"""
    "resolves header images through the header part's own rels"
    """
    r = run_import(
        docx_with_header_footer(
            {
                "header_xml": header_part_xml(
                    f"<w:p><w:r>{drawing_xml('rId1', 914400, 457200)}</w:r></w:p>"
                ),
                "extra": {
                    "word/_rels/header1.xml.rels": rels_xml(
                        [RelSpec(id="rId1", type=REL_TYPES.image, target="media/logo.png")]
                    ),
                    "word/media/logo.png": PNG_1PX,
                },
            }
        )
    )
    header = r.doc.section.header
    assert header is not None  # header!
    img = image(header[0])
    assert re.match(r"sw-image:", img.src)
    assert img.src in r.media_urls


def test_maps_the_default_header_and_ignores_a_first_variant_without_wtitlepg() -> None:
    r"""
    "maps the default header and ignores a first variant without w:titlePg"
    """
    r = run_import(
        docx_with_header_footer(
            {
                "header_xml": header_part_xml("<w:p><w:r><w:t>default</w:t></w:r></w:p>"),
                "extra_refs": '<w:headerReference w:type="first" r:id="rIdH"/>',
            }
        )
    )
    header = r.doc.section.header
    assert header is not None  # header!
    assert text(para(header[0])) == "default"
    assert r.doc.section.header_first is None  # no titlePg → first not used
    assert "header-variants" not in codes(r)  # no header-variants code


def test_warns_when_a_referenced_header_part_is_missing() -> None:
    r"""
    "warns when a referenced header part is missing"
    """
    bytes_ = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(
                "<w:p/>" + sect('<w:headerReference w:type="default" r:id="rIdH"/>')
            ),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec(id="rIdH", type=REL_TYPES.header, target="header1.xml")]
            ),
        }
    )
    r = run_import(bytes_)
    assert r.doc.section.header is None
    assert "header-missing" in codes(r)


def test_omits_empty_header_stories() -> None:
    r"""
    "omits empty header stories"
    """
    r = run_import(docx_with_header_footer({"header_xml": header_part_xml("")}))
    assert r.doc.section.header is None
