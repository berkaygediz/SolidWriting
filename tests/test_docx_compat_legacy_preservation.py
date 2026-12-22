# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Preserve supported compatibility flags without claiming layout support."""

from test_docx_settings_verbatim import _package, _part

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx


def test_compat_legacy_flag_roundtrip() -> None:
    data = _package(
        '<w:compat><w:cachedColBalance w:val="off"/><w:usePrinterMetrics/>'
        '<w:doNotUseHTMLParagraphAutoSpacing w:val="0"/>'
        '<w:compatSetting w:name="compatibilityMode" w:uri="urn:test" w:val="15"/>'
        "</w:compat>"
    )
    first = run_import(data)
    assert first.doc.compat_legacy_flags == (
        ("cachedColBalance", "off"),
        ("usePrinterMetrics", None),
    )
    exported = write_docx(first.doc).bytes
    xml = _part(exported, "word/settings.xml")
    assert xml.index("w:usePrinterMetrics") < xml.index("w:doNotUseHTMLParagraphAutoSpacing")
    assert xml.index("w:doNotUseHTMLParagraphAutoSpacing") < xml.index("w:cachedColBalance")
    assert xml.index("w:cachedColBalance") < xml.index("w:compatSetting")
    second = run_import(exported)
    assert set(second.doc.compat_legacy_flags) == set(first.doc.compat_legacy_flags)
    assert second.doc.compat_do_not_use_html_paragraph_auto_spacing is False


def test_compat_legacy_malformed_warns() -> None:
    data = _package(
        '<w:compat><w:usePrinterMetrics w:val="invalid"/>'
        '<w:noLeading r:id="rId1"/><w:wpJustification><w:child/></w:wpJustification>'
        '<w:cachedColBalance/><w:cachedColBalance w:val="0"/></w:compat>'
    )
    result = run_import(data)
    codes = {warning.code for warning in result.warnings}
    assert result.doc.compat_legacy_flags == (("cachedColBalance", None),)
    for tag in ("usePrinterMetrics", "noLeading", "wpJustification", "cachedColBalance"):
        assert f"compat-setting-dropped: w:{tag}" in codes
