# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Synthetic regression test for linked ("Link to File") http(s) images in PDF export."""

from solidwriting.formats.pdf.render_pdf import run_pdf_export
from solidwriting.model.document import Document, ImageBlock, PageMargins, SectionProps

_SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


def test_pdf_linked_http_image_warns_as_external_not_found() -> None:
    """
    Linked http(s) images are never downloaded (no network at export time), so
    they neither embed nor paint. Export must report them under the code the
    editor shell watches for ("image-external-unfetchable"), not as a generic
    unresolvable src.
    """
    image = ImageBlock(
        id="linked",
        revision=0,
        src="https://example.test/banner.png",
        width_px=40,
        height_px=40,
        align="left",
        external_src="https://example.test/banner.png",
    )
    result = run_pdf_export(Document(section=_SECTION, blocks=(image,)))
    warning = next(w for w in result.warnings if w.code == "image-external-unfetchable")
    assert warning.detail == "https://example.test/banner.png"
    assert warning.count == 1
    assert all(w.code != "image-not-found" for w in result.warnings)
    assert result.bytes.startswith(b"%PDF")


def test_pdf_linked_http_src_alone_is_reported_as_external() -> None:
    """A src that is itself an http(s) URL warns as external even without externalSrc."""
    image = ImageBlock(
        id="linked",
        revision=0,
        src="http://example.test/banner.png",
        width_px=40,
        height_px=40,
        align="left",
    )
    result = run_pdf_export(Document(section=_SECTION, blocks=(image,)))
    warning = next(w for w in result.warnings if w.code == "image-external-unfetchable")
    assert warning.detail == "http://example.test/banner.png"
    assert all(w.code != "image-not-found" for w in result.warnings)
    assert result.bytes.startswith(b"%PDF")
