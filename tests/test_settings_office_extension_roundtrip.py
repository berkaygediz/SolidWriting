# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Preserve selected Office settings extensions without interpreting them."""

from xml.etree import ElementTree

import pytest
from test_docx_settings_verbatim import _package, _part

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx

_W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
_W15 = "http://schemas.microsoft.com/office/word/2012/wordml"


def test_settings_extension_roundtrip() -> None:
    data = _package(
        f'<w14:defaultImageDpi xmlns:w14="{_W14}" w14:val="220"/>'
        '<w15:chartTrackingRefBased w15:val="0"/>'
        '<w15:docId w15:val="12345678-1234-1234-1234-123456789ABC"/>'
    )
    imported = run_import(data)
    assert not any("defaultImageDpi" in w.code or "chartTrackingRefBased" in w.code
                   for w in imported.warnings)
    exported = write_docx(imported.doc).bytes
    root = ElementTree.fromstring(_part(exported, "word/settings.xml"))
    names = [child.tag for child in root]
    assert names.index(f"{{{_W14}}}defaultImageDpi") < names.index(
        f"{{{_W15}}}chartTrackingRefBased"
    ) < names.index(f"{{{_W15}}}docId")
    assert root.find(f"{{{_W14}}}defaultImageDpi").get(f"{{{_W14}}}val") == "220"
    assert root.find(f"{{{_W15}}}chartTrackingRefBased").get(f"{{{_W15}}}val") == "0"
    assert run_import(exported).doc.settings_extra_xml == imported.doc.settings_extra_xml


@pytest.mark.parametrize("tag", ["w14:defaultImageDpi", "w15:chartTrackingRefBased"])
def test_settings_extension_relationship_rejected(tag: str) -> None:
    data = _package(f'<{tag} xmlns:w14="{_W14}" r:id="rId1"/>')
    imported = run_import(data)
    assert any(w.code == f"settings-dropped: {tag}" for w in imported.warnings)
    assert not imported.doc.settings_extra_xml


def test_settings_distinct_office_document_identifiers_roundtrip() -> None:
    data = _package(
        f'<w14:docId xmlns:w14="{_W14}" w14:val="A1B2C3D4"/>'
        '<w15:docId w15:val="12345678-1234-1234-1234-123456789ABC"/>'
    )
    imported = run_import(data)
    assert imported.doc.doc_id == "12345678-1234-1234-1234-123456789ABC"
    exported = write_docx(imported.doc).bytes
    root = ElementTree.fromstring(_part(exported, "word/settings.xml"))
    assert root.find(f"{{{_W14}}}docId").get(f"{{{_W14}}}val") == "A1B2C3D4"
    assert root.find(f"{{{_W15}}}docId").get(f"{{{_W15}}}val") == imported.doc.doc_id
    assert run_import(exported).doc.settings_extra_xml == imported.doc.settings_extra_xml


def test_settings_legacy_document_identifier_is_preserved() -> None:
    data = _package(f'<w14:docId xmlns:w14="{_W14}" w14:val="A1B2C3D4"/>')
    imported = run_import(data)
    root = ElementTree.fromstring(_part(write_docx(imported.doc).bytes, "word/settings.xml"))
    assert root.find(f"{{{_W14}}}docId").get(f"{{{_W14}}}val") == "A1B2C3D4"
