# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Settings children retain namespace bindings inherited from the part root."""

from xml.etree import ElementTree

from solidwriting.formats.docx.pipeline import parse_settings
from solidwriting.formats.docx.settings_xml import SettingsXmlOptions, settings_xml
from solidwriting.formats.docx.types import WarningSink

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_O = "urn:schemas-microsoft-com:office:office"
_V = "urn:schemas-microsoft-com:vml"


def test_settings_inherited_namespace_preservation_shape_defaults() -> None:
    xml = (
        f'<w:settings xmlns:w="{_W}" xmlns:o="{_O}" xmlns:v="{_V}">'
        '<w:shapeDefaults><o:shapedefaults v:ext="edit"/></w:shapeDefaults>'
        "</w:settings>"
    )
    warnings = WarningSink()
    captured = parse_settings(xml, warnings).settings_extra_xml
    assert len(captured) == 1
    assert not warnings.list
    emitted = settings_xml(SettingsXmlOptions(even_and_odd=False, settings_extra_xml=captured))
    root = ElementTree.fromstring(emitted)
    shape = root.find(f"{{{_W}}}shapeDefaults")
    assert shape is not None
    defaults = shape.find(f"{{{_O}}}shapedefaults")
    assert defaults is not None
    assert defaults.get(f"{{{_V}}}ext") == "edit"
    assert parse_settings(emitted).settings_extra_xml == captured


def test_settings_inherited_namespace_preservation_rejects_relationships() -> None:
    relationships = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    xml = (
        f'<w:settings xmlns:w="{_W}" xmlns:o="{_O}" xmlns:rel="{relationships}">'
        '<w:shapeDefaults><o:shapedefaults rel:id="rId1"/></w:shapeDefaults>'
        "</w:settings>"
    )
    warnings = WarningSink()
    assert parse_settings(xml, warnings).settings_extra_xml == ()
    assert any(w.code == "settings-dropped: w:shapeDefaults" for w in warnings.list)


def test_settings_inherited_namespace_preservation_keeps_inner_rebinding() -> None:
    xml = (
        f'<w:settings xmlns:w="{_W}" xmlns:o="{_O}">'
        '<w:shapeDefaults><o:outer><o:inner xmlns:o="urn:other"/></o:outer>'
        "</w:shapeDefaults></w:settings>"
    )
    captured = parse_settings(xml).settings_extra_xml
    emitted = settings_xml(SettingsXmlOptions(even_and_odd=False, settings_extra_xml=captured))
    root = ElementTree.fromstring(emitted)
    assert root.find(f".//{{{_O}}}outer/{{urn:other}}inner") is not None


def test_settings_inherited_namespace_preservation_rejects_unbound_prefix() -> None:
    xml = (
        f'<w:settings xmlns:w="{_W}"><w:shapeDefaults>'
        "<missing:item/></w:shapeDefaults></w:settings>"
    )
    warnings = WarningSink()
    assert parse_settings(xml, warnings).settings_extra_xml == ()
    assert any(
        w.code == "settings-unreadable-declaration: w:shapeDefaults" for w in warnings.list
    )
