# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Report compatibility flags that cannot be retained."""

from test_docx_settings_verbatim import _package

from solidwriting.formats.docx.pipeline import run_import


def test_compat_unmodeled_child_reports_loss() -> None:
    data = _package(
        '<w:compat><w:unknownCompatFlag/><w:compatSetting w:val="1"/></w:compat>'
    )
    codes = {warning.code for warning in run_import(data).warnings}
    assert "compat-setting-dropped: w:unknownCompatFlag" in codes
    assert "compat-setting-dropped: w:compatSetting" in codes


def test_compat_valid_settings_have_no_loss_warning() -> None:
    data = _package(
        '<w:compat><w:doNotUseHTMLParagraphAutoSpacing/>'
        '<w:compatSetting w:name="compatibilityMode" w:uri="urn:test" w:val="15"/>'
        "</w:compat>"
    )
    assert not any(
        warning.code.startswith("compat-setting-dropped:")
        for warning in run_import(data).warnings
    )
