# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Catalog-driven verbatim capture for ``word/settings.xml``.

Unmodeled children are captured as their exact original bytes on import and
re-emitted in CT_Settings schema order (``SETTINGS_CATALOG``). Children that
are unknown to the catalog, carry an ``r``-namespace attribute, or whose
namespace binding would not survive re-emission are dropped with a warning.

This module absorbs the content of the former ``test_docx_settings_retention.py``
and ``test_docx_settings_view_privacy.py`` (both reduced to docstring pointers; file
deletion is outside this change's tooling), plus the design test plan in
``docs/SETTINGS_VERBATIM_DESIGN_2026-11-18.md`` (§8, items 1-10).
"""

from __future__ import annotations

import io
import zipfile
from io import BytesIO
from xml.etree import ElementTree

import pytest
from docx_fixture import CONTENT_TYPES_XML, document_xml, make_docx

from solidwriting.formats.docx.pipeline import parse_settings, run_import
from solidwriting.formats.docx.settings_xml import (
    SETTINGS_CATALOG,
    CompatSetting,
    SettingsXmlOptions,
    settings_xml,
)
from solidwriting.formats.docx.types import WarningSink
from solidwriting.formats.docx.write_docx import write_docx

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
_SL = "http://schemas.openxmlformats.org/schemaLibrary/2006/main"
_W15 = "http://schemas.microsoft.com/office/word/2012/wordml"


def _package(settings_inner: str = "") -> bytes:
    settings = (
        f'<w:settings xmlns:w="{_W}" xmlns:m="{_M}" xmlns:w15="{_W15}"'
        f' xmlns:r="{_R}" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'
        f' mc:Ignorable="w15">{settings_inner}</w:settings>'
    )
    return make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml("<w:p/><w:sectPr/>"),
            "word/settings.xml": settings,
        }
    )


def _part(data: bytes, name: str) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read(name).decode("utf-8")


def _part_bytes(data: bytes, name: str) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read(name)


def _settings_tags(data: bytes) -> list[str]:
    with zipfile.ZipFile(BytesIO(data)) as archive:
        root = ElementTree.fromstring(archive.read("word/settings.xml"))
    return [child.tag for child in root]


def _local(clark: str) -> str:
    return clark.split("}", 1)[1] if "}" in clark else clark


def test_settings_w15_docid_modeled_no_false_drop_warning() -> None:
    value = "00000000-0000-0000-0000-000000000009"
    result = run_import(_package(f'<w15:docId w15:val="{value}"/>'))
    assert result.doc.doc_id == value
    assert not any(w.code == "settings-dropped: w15:docId" for w in result.warnings)
    exported = write_docx(result.doc).bytes
    assert f"{{{_W15}}}docId" in _settings_tags(exported)
    assert run_import(exported).doc.doc_id == value


def test_settings_w15_docid_duplicate_reports_loss() -> None:
    first = "00000000-0000-0000-0000-000000000009"
    second = "00000000-0000-0000-0000-000000000010"
    result = run_import(
        _package(f'<w15:docId w15:val="{first}"/><w15:docId w15:val="{second}"/>')
    )
    assert result.doc.doc_id == first
    assert any(w.code == "settings-dropped: w15:docId" for w in result.warnings)


def test_settings_w15_docid_unrecognized_prefix_warns() -> None:
    result = run_import(
        _package(f'<alt:docId xmlns:alt="{_W15}" alt:val="some-id"/>')
    )
    assert result.doc.doc_id is None
    assert any(w.code == "settings-dropped: alt:docId" for w in result.warnings)


# ---------------------------------------------------------------------------
# Migrated from tests/test_docx_settings_retention.py (retained_settings API;
# now settings_extra_xml). Fixture note: the zoom child now declares its own
# xmlns:alternate binding - a binding that lives on the original settings root
# alone does not survive emission and is dropped with a warning.


def test_settings_safe_leaf_round_trip() -> None:
    settings = (
        f'<w:settings xmlns:w="{_W}" xmlns:alternate="{_W}">'
        f'<alternate:zoom xmlns:alternate="{_W}" alternate:val="fullPage" alternate:percent="75"/>'
        '<w:mirrorMargins/><w:proofState w:spelling="clean" w:grammar="dirty"/>'
        '<w:defaultTabStop w:val="900"/><w:evenAndOddHeaders/>'
        "</w:settings>"
    )
    data = make_docx({
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document_xml("<w:p/><w:sectPr/>"),
        "word/settings.xml": settings,
    })
    doc = run_import(data).doc
    exported = write_docx(doc).bytes
    with zipfile.ZipFile(BytesIO(exported)) as archive:
        root = ElementTree.fromstring(archive.read("word/settings.xml"))
    names = [child.tag for child in root]
    assert names.index(f"{{{_W}}}zoom") < names.index(f"{{{_W}}}mirrorMargins")
    assert names.index(f"{{{_W}}}mirrorMargins") < names.index(f"{{{_W}}}proofState")
    assert names.index(f"{{{_W}}}proofState") < names.index(f"{{{_W}}}defaultTabStop")
    assert root.find(f"{{{_W}}}zoom").attrib[f"{{{_W}}}percent"] == "75"
    assert root.find(f"{{{_W}}}proofState").attrib[f"{{{_W}}}grammar"] == "dirty"
    assert run_import(exported).doc.settings_extra_xml == doc.settings_extra_xml


def test_settings_unsafe_leaf_not_retained() -> None:
    """Children carrying an r:-namespace attribute are dropped, never emitted."""
    xml = (
        f'<w:settings xmlns:w="{_W}" xmlns:r="{_R}" xmlns:bad="urn:other">'
        '<w:zoom w:percent="50" r:id="rId1"/>'
        '<w:proofState w:spelling="clean"><w:child/></w:proofState>'
        '<bad:zoom bad:percent="100"/><w:attachedTemplate r:id="rId2"/>'
        "</w:settings>"
    )
    sink = WarningSink()
    captured = parse_settings(xml, sink).settings_extra_xml
    codes = [w.code for w in sink.list]
    # The r:-attributed leaves and the unknown tag are dropped...
    assert "settings-dropped: w:zoom" in codes
    assert "settings-dropped: w:attachedTemplate" in codes
    assert "settings-dropped: bad:zoom" in codes
    assert not any("w:zoom" in captured_fragment for captured_fragment in captured)
    assert not any("attachedTemplate" in captured_fragment for captured_fragment in captured)
    # ...while the catalog child with an element is kept verbatim (the narrow
    # safe-subset rule was replaced by catalog capture).
    assert any("proofState" in c for c in captured)
    duplicate = (
        f'<w:settings xmlns:w="{_W}">'
        '<w:zoom w:percent="50"/><w:zoom w:percent="75"/>'
        "</w:settings>"
    )
    assert parse_settings(duplicate).settings_extra_xml == ()


def test_settings_unknown_tag_is_dropped_with_warning() -> None:
    data = _package(
        '<w:totallyUnknownSetting w:val="1"/>'
        '<w:rsids><w:rsid w:val="00112233"/></w:rsids>'
    )
    result = run_import(data)
    assert any(w.code == "settings-dropped: w:totallyUnknownSetting" for w in result.warnings)
    exported = write_docx(result.doc).bytes
    names = _settings_tags(exported)
    assert not any(_local(name) == "totallyUnknownSetting" for name in names)
    assert any(_local(name) == "rsids" for name in names)


def test_settings_catalog_children_with_foreign_attributes_are_kept_verbatim() -> None:
    # Deliberate change: the narrow allowlist that rejected unknown-but-harmless
    # attributes is gone; catalog children round-trip verbatim whatever their
    # (non-r) attributes carry. The foreign binding is declared on the child
    # itself so it rides in the emitted bytes.
    xml = (
        f'<w:settings xmlns:w="{_W}" xmlns:foreign="urn:other">'
        '<w:view xmlns:foreign="urn:other" foreign:val="print"></w:view>'
        '<w:removePersonalInformation xmlns:foreign="urn:other" foreign:val="1">'
        "</w:removePersonalInformation>"
        '<w:removeDateAndTime w:unexpected="1"/>'
        "</w:settings>"
    )
    captured = parse_settings(xml).settings_extra_xml
    assert len(captured) == 3
    exported = settings_xml(SettingsXmlOptions(even_and_odd=False, settings_extra_xml=captured))
    assert '<w:view xmlns:foreign="urn:other" foreign:val="print"></w:view>' in exported
    assert (
        '<w:removePersonalInformation xmlns:foreign="urn:other" foreign:val="1">'
        "</w:removePersonalInformation>" in exported
    )
    assert 'w:unexpected="1"' in exported


def test_settings_catalog_children_with_elements_are_kept_verbatim() -> None:
    # Deliberate change: the narrow capture refused children; catalog capture
    # keeps the whole subtree as authored.
    xml = (
        f'<w:settings xmlns:w="{_W}">'
        "<w:view><w:child/></w:view>"
        "<w:removePersonalInformation><w:child/></w:removePersonalInformation>"
        "<w:removeDateAndTime><w:child/></w:removeDateAndTime>"
        "</w:settings>"
    )
    captured = parse_settings(xml).settings_extra_xml
    assert len(captured) == 3
    exported = settings_xml(SettingsXmlOptions(even_and_odd=False, settings_extra_xml=captured))
    assert exported.count("<w:child></w:child>") == 3


def test_settings_duplicate_children_are_dropped_with_warning() -> None:
    xml = (
        f'<w:settings xmlns:w="{_W}">'
        '<w:rsids><w:rsid w:val="001"/></w:rsids><w:rsids><w:rsid w:val="002"/></w:rsids>'
        "</w:settings>"
    )
    sink = WarningSink()
    captured = parse_settings(xml, sink).settings_extra_xml
    assert captured == ()
    assert any(w.code == "settings-dropped: w:rsids" for w in sink.list)


# ---------------------------------------------------------------------------
# Migrated from tests/test_docx_settings_view_privacy.py (retained_settings
# API; now settings_extra_xml). Fixture note: the aliased view/removeDateAndTime
# children declare xmlns:a themselves - a binding that lives on the settings
# root alone (or binds the prefix to a different URI than the writer root)
# cannot round-trip and is dropped with a warning.


def test_settings_view_privacy_leaf_roundtrip() -> None:
    settings = (
        f'<w:settings xmlns:w="{_W}">'
        f'<a:view xmlns:a="{_W}" a:val="print"/><w:zoom w:percent="75"/>'
        '<w:removePersonalInformation/>'
        f'<a:removeDateAndTime xmlns:a="{_W}" a:val="false"/>'
        '<w:displayBackgroundShape/><w:mirrorMargins/>'
        '<w:proofState w:spelling="clean"/></w:settings>'
    )
    data = make_docx({
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document_xml("<w:p/><w:sectPr/>"),
        "word/settings.xml": settings,
    })
    imported = run_import(data).doc
    exported = write_docx(imported).bytes
    with zipfile.ZipFile(BytesIO(exported)) as archive:
        root = ElementTree.fromstring(archive.read("word/settings.xml"))
    names = [child.tag for child in root]
    order = (
        "view", "zoom", "removePersonalInformation", "removeDateAndTime",
        "mirrorMargins", "proofState",
    )
    assert [names.index(f"{{{_W}}}{name}") for name in order] == sorted(
        names.index(f"{{{_W}}}{name}") for name in order
    )
    assert root.find(f"{{{_W}}}view").attrib[f"{{{_W}}}val"] == "print"
    assert root.find(f"{{{_W}}}removePersonalInformation").attrib == {}
    assert root.find(f"{{{_W}}}removeDateAndTime").attrib[f"{{{_W}}}val"] == "false"
    assert run_import(exported).doc.settings_extra_xml == imported.settings_extra_xml
    direct = ElementTree.fromstring(settings_xml(SettingsXmlOptions(
        even_and_odd=False,
        display_background_shape=True,
        settings_extra_xml=imported.settings_extra_xml,
    )))
    direct_names = [child.tag for child in direct]
    assert direct_names.index(f"{{{_W}}}removeDateAndTime") < direct_names.index(
        f"{{{_W}}}displayBackgroundShape"
    )


@pytest.mark.parametrize("name", ["view", "removePersonalInformation", "removeDateAndTime"])
@pytest.mark.parametrize("content", ['r:id="rId1"'])
def test_settings_view_privacy_rejects_r_namespace_attributes(name: str, content: str) -> None:
    xml = (
        f'<w:settings xmlns:w="{_W}" xmlns:r="{_R}">'
        f"<w:{name} {content}/></w:settings>"
    )
    sink = WarningSink()
    assert parse_settings(xml, sink).settings_extra_xml == ()
    assert any(w.code == f"settings-dropped: w:{name}" for w in sink.list)


@pytest.mark.parametrize("name", ["view", "removePersonalInformation", "removeDateAndTime"])
def test_settings_view_privacy_rejects_duplicates(name: str) -> None:
    xml = f'<w:settings xmlns:w="{_W}"><w:{name}/><w:{name}/></w:settings>'
    sink = WarningSink()
    assert parse_settings(xml, sink).settings_extra_xml == ()
    assert any(w.code == f"settings-dropped: w:{name}" for w in sink.list)


# ---------------------------------------------------------------------------
# Design test plan (docs/SETTINGS_VERBATIM_DESIGN_2026-11-18.md - §8, items 1-10)


def test_docx_settings_verbatim_catalog_rank_math() -> None:
    # 97 CT_Settings sequence members + the trailing w15:docId slot.
    assert len(SETTINGS_CATALOG) == 98
    expected_ranks = {
        "w:view": 1,
        "w:zoom": 2,
        "w:removePersonalInformation": 3,
        "w:removeDateAndTime": 4,
        "w:displayBackgroundShape": 6,
        "w:proofState": 22,
        "w:documentProtection": 34,
        "w:defaultTabStop": 38,
        "w:evenAndOddHeaders": 47,
        "w:updateFields": 76,
        "w:compat": 80,
        "m:mathPr": 83,
        "sl:schemaLibrary": 93,
        "w:listSeparator": 97,
    }
    for tag, index in expected_ranks.items():
        assert SETTINGS_CATALOG.index(tag) == index
    assert SETTINGS_CATALOG[-1] == "w:listSeparator"


def _full_catalog_host(tag: str) -> str:
    if tag == "w:compat":
        return (
            '<w:compat><w:compatSetting w:name="compatibilityMode" '
            'w:uri="urn:schemas-microsoft-com:office:word" w:val="15"/></w:compat>'
        )
    if tag == "w:defaultTabStop":
        return '<w:defaultTabStop w:val="900"/>'
    if tag == "w:documentProtection":
        return '<w:documentProtection w:edit="forms" w:enforcement="true"/>'
    if tag == "sl:schemaLibrary":
        return f'<sl:schemaLibrary xmlns:sl="{_SL}"/>'
    if tag == "w15:docId":
        return '<w15:docId w15:val="00000000-0000-0000-0000-000000000007"/>'
    return f"<{tag}/>"


# The importer does not decode the export-on-demand flags (displayBackgroundShape,
# embedTrueTypeFonts, updateFields are minted at export for a page colour, the
# Axis B font axis, and live-TOC refreshes); they are pinned in the direct-options
# emission test below instead.
_IMPORT_UNDECODED = frozenset(
    {"w:displayBackgroundShape", "w:embedTrueTypeFonts", "w:updateFields"}
)

# The four automatic-hyphenation children are MODELED (decoded into Document and
# re-emitted from it), so they never ride the verbatim capture. Their bare
# "<w:hyphenationZone/>" form carries no w:val and correctly re-emits nothing, so
# they are excluded from the catalog-order walk and pinned separately below.
_MODELED_HYPHENATION = frozenset(
    {
        "w:autoHyphenation",
        "w:consecutiveHyphenLimit",
        "w:hyphenationZone",
        "w:doNotHyphenateCaps",
    }
)


def test_docx_settings_verbatim_full_catalog_emission_order() -> None:
    hosted = [
        tag
        for tag in SETTINGS_CATALOG
        if tag not in _IMPORT_UNDECODED and tag not in _MODELED_HYPHENATION
    ]
    inner = "".join(_full_catalog_host(tag) for tag in reversed(hosted))
    result = run_import(_package(inner))
    exported = write_docx(result.doc).bytes
    order = [_local(name) for name in _settings_tags(exported)]
    expected = [
        tag.split(":", 1)[1]
        for tag in SETTINGS_CATALOG
        if tag not in _IMPORT_UNDECODED and tag not in _MODELED_HYPHENATION
    ]
    assert order == expected
    settings_part = _part(exported, "word/settings.xml")
    # Sanity: the modeled flags really did round trip through their modeled paths.
    assert "<w:evenAndOddHeaders/>" in settings_part
    assert "<w:mirrorMargins/>" in settings_part
    assert "<w:documentProtection" in settings_part
    assert 'w:val="900"' in settings_part


def test_docx_settings_verbatim_full_catalog_direct_options_order() -> None:
    fragments = tuple(
        f'<sl:schemaLibrary xmlns:sl="{_SL}"/>' if tag == "sl:schemaLibrary" else f"<{tag}/>"
        for tag in SETTINGS_CATALOG
        if tag not in (
            "w:displayBackgroundShape", "w:embedTrueTypeFonts", "w:mirrorMargins",
            "w:documentProtection", "w:defaultTabStop", "w:evenAndOddHeaders",
            "w:updateFields", "w:compat", "w15:docId",
            "w:autoHyphenation", "w:consecutiveHyphenLimit", "w:hyphenationZone",
            "w:doNotHyphenateCaps",
        )
    )
    xml = settings_xml(
        SettingsXmlOptions(
            even_and_odd=True,
            mirror_margins=True,
            display_background_shape=True,
            default_tab_stop_px=96.0,
            compat_settings=(
                CompatSetting(
                    name="compatibilityMode",
                    uri="urn:schemas-microsoft-com:office:word",
                    val="15",
                ),
            ),
            doc_id="00000000-0000-0000-0000-000000000001",
            document_protection_xml='<w:documentProtection w:edit="forms"/>',
            update_fields=True,
            embed_fonts=True,
            auto_hyphenation=True,
            hyphenation_zone_px=28.33,
            consecutive_hyphen_limit=2,
            do_not_hyphenate_caps=True,
            settings_extra_xml=fragments,
        )
    )
    order = [_local(child.tag) for child in ElementTree.fromstring(xml)]
    expected = [tag.split(":", 1)[1] for tag in SETTINGS_CATALOG]
    assert order == expected + ["docId"]


def test_docx_settings_verbatim_unknown_tag_dropped_with_warning() -> None:
    xml = f'<w:settings xmlns:w="{_W}"><w:totallyUnknownSetting/></w:settings>'
    sink = WarningSink()
    assert parse_settings(xml, sink).settings_extra_xml == ()
    assert [w.code for w in sink.list] == ["settings-dropped: w:totallyUnknownSetting"]


def test_docx_settings_verbatim_relationship_attribute_dropped_even_for_catalog_tags() -> None:
    xml = (
        f'<w:settings xmlns:w="{_W}" xmlns:r="{_R}">'
        '<w:rsids r:id="rId1"><w:rsid w:val="001"/></w:rsids>'
        '<w:mailMerge><w:mergeField r:id="rId7"/></w:mailMerge>'
        "</w:settings>"
    )
    sink = WarningSink()
    captured = parse_settings(xml, sink).settings_extra_xml
    assert captured == ()
    codes = [w.code for w in sink.list]
    assert "settings-dropped: w:rsids" in codes
    assert "settings-dropped: w:mailMerge" in codes


def test_docx_settings_verbatim_duplicate_catalog_tag_first_wins_with_warning() -> None:
    xml = (
        f'<w:settings xmlns:w="{_W}">'
        '<w:defaultTabStop w:val="900"/><w:defaultTabStop w:val="300"/>'
        "</w:settings>"
    )
    sink = WarningSink()
    parsed = parse_settings(xml, sink)
    assert any(w.code == "settings-dropped: w:defaultTabStop" for w in sink.list)
    # First occurrence wins for the modeled decode.
    assert parsed.default_tab_stop_px is not None
    exported = settings_xml(
        SettingsXmlOptions(even_and_odd=False, default_tab_stop_px=parsed.default_tab_stop_px)
    )
    assert '<w:defaultTabStop w:val="900"' in exported


def test_docx_settings_verbatim_duplicate_modeled_flag_warns_and_still_emits_once() -> None:
    xml = f'<w:settings xmlns:w="{_W}"><w:mirrorMargins/><w:mirrorMargins/></w:settings>'
    sink = WarningSink()
    parsed = parse_settings(xml, sink)
    assert parsed.mirror_margins is True
    assert any(w.code == "settings-dropped: w:mirrorMargins" for w in sink.list)
    exported = settings_xml(SettingsXmlOptions(even_and_odd=False, mirror_margins=True))
    assert exported.count("<w:mirrorMargins") == 1


def test_docx_settings_verbatim_doc_id_rides_trailing_after_list_separator() -> None:
    data = _package(
        '<w:listSeparator w:val=";"/>'
        '<w15:docId w15:val="00000000-0000-0000-0000-000000000009"/>'
    )
    exported = write_docx(run_import(data).doc).bytes
    names = _settings_tags(exported)
    assert names.index(f"{{{_W}}}listSeparator") < names.index(f"{{{_W15}}}docId")


def test_docx_settings_verbatim_math_pr_capture_and_emission() -> None:
    # Declared at the settings root; the writer root binds xmlns:m to the same
    # URI, so the capture round-trips.
    data = _package('<m:mathPr><m:mathFont m:val="Cambria Math"/></m:mathPr>')
    exported = write_docx(run_import(data).doc).bytes
    settings = _part(exported, "word/settings.xml")
    assert "<m:mathPr>" in settings
    assert "<m:mathFont m:val=\"Cambria Math\"></m:mathFont>" in settings
    # Carrying its own declaration works the same.
    data = _package(f'<m:mathPr xmlns:m="{_M}"><m:mathFont m:val="Cambria Math"/></m:mathPr>')
    exported = write_docx(run_import(data).doc).bytes
    assert "<m:mathPr" in _part(exported, "word/settings.xml")


def test_docx_settings_verbatim_capture_carries_own_xmlns_declarations() -> None:
    data = _package(
        f'<sl:schemaLibrary xmlns:sl="{_SL}"><sl:schema xmlUri="urn:example"/></sl:schemaLibrary>'
    )
    result = run_import(data)
    assert not any(
        w.code == "settings-unreadable-declaration: sl:schemaLibrary" for w in result.warnings
    )
    exported = write_docx(result.doc).bytes
    settings = _part(exported, "word/settings.xml")
    assert f'<sl:schemaLibrary xmlns:sl="{_SL}">' in settings
    assert '<sl:schema xmlUri="urn:example"></sl:schema>' in settings
    # The emitted part reparses cleanly.
    assert ElementTree.fromstring(settings) is not None


def test_docx_settings_verbatim_import_export_import_byte_equality() -> None:
    data = _package(
        '<w:docVars><w:docVar w:name="BuildHost" w:val="agent-01"/></w:docVars>'
        '<w:rsids><w:rsid w:val="0012345A"/><w:rsid w:val="0023BC"/></w:rsids>'
        '<m:mathPr><m:mathFont m:val="Cambria Math"/></m:mathPr>'
        '<w:characterSpacingControl w:val="doNotCompress"/>'
        '<w:proofState w:spelling="clean" w:grammar="dirty"/>'
        '<w:removePersonalInformation/>'
    )
    once = write_docx(run_import(data).doc).bytes
    twice = write_docx(run_import(once).doc).bytes
    assert _part_bytes(once, "word/settings.xml") == _part_bytes(twice, "word/settings.xml")


def test_docx_settings_verbatim_rsids_capture_and_re_emit() -> None:
    data = _package('<w:rsids><w:rsid w:val="00123456"/><w:rsid w:val="00ABCDEF"/></w:rsids>')
    exported = write_docx(run_import(data).doc).bytes
    settings = _part(exported, "word/settings.xml")
    assert '<w:rsid w:val="00123456"></w:rsid>' in settings
    assert '<w:rsid w:val="00ABCDEF"></w:rsid>' in settings


def test_docx_settings_verbatim_inherited_declarations_are_carried() -> None:
    sink = WarningSink()
    # Root-only declarations are carried onto the captured child.
    xml = f'<w:settings xmlns:w="{_W}" xmlns:sl="{_SL}"><sl:schemaLibrary/></w:settings>'
    assert parse_settings(xml, sink).settings_extra_xml != ()
    assert not sink.list
    # Aliased element names also retain their root-only binding.
    sink = WarningSink()
    xml = f'<w:settings xmlns:w="{_W}" xmlns:alt="{_M}"><alt:mathPr/></w:settings>'
    assert parse_settings(xml, sink).settings_extra_xml != ()
    assert not sink.list
    # A root-bound prefix that agrees with the writer root round-trips fine.
    sink = WarningSink()
    xml = f'<w:settings xmlns:w="{_W}" xmlns:m="{_M}"><m:mathPr/></w:settings>'
    assert parse_settings(xml, sink).settings_extra_xml != ()


def test_docx_settings_verbatim_comments_in_settings_xml_are_dropped() -> None:
    data = _package('<w:rsids><w:rsid w:val="007"/><!-- stray comment --></w:rsids>')
    exported = write_docx(run_import(data).doc).bytes
    settings = _part(exported, "word/settings.xml")
    assert "<!-- stray comment -->" not in settings
    assert '<w:rsid w:val="007"></w:rsid>' in settings


def test_docx_settings_verbatim_attached_template_kept_verbatim() -> None:
    # Design §10 - recommended keep: w:val is an opaque path, no relationship.
    data = _package('<w:attachedTemplate w:val="C:\\\\templates\\\\normal.dotm"/>')
    exported = write_docx(run_import(data).doc).bytes
    settings = _part(exported, "word/settings.xml")
    needle = '<w:attachedTemplate w:val="C:'
    assert needle in settings and "normal.dotm" in settings


def test_docx_settings_verbatim_attached_schema_dropped_sl_schema_library_kept() -> None:
    # w:attachedSchema with an r:id is Class C (dropped, no dangling reference);
    # a self-declared sl:schemaLibrary then emits as an inert element.
    data = _package(
        f'<w:attachedSchema r:id="rId5"/><sl:schemaLibrary xmlns:sl="{_SL}"/>'
    )
    result = run_import(data)
    assert any(w.code == "settings-dropped: w:attachedSchema" for w in result.warnings)
    exported = write_docx(result.doc).bytes
    settings = _part(exported, "word/settings.xml")
    assert "attachedSchema" not in settings
    assert "<sl:schemaLibrary" in settings


def test_docx_settings_verbatim_w14_doc_id_re_emits_as_w15_doc_id() -> None:
    # The decode shim accepts w14:docId and re-emits w15:docId; the capture walk
    # must not also drop it with a warning.
    w14 = "http://schemas.microsoft.com/office/word/2010/wordml"
    data = _package(
        f'<w14:docId xmlns:w14="{w14}" w14:val="00000000-0000-0000-0000-00000000000A"/>'
    )
    result = run_import(data)
    assert not any("w14:docId" in w.code for w in result.warnings)
    exported = write_docx(result.doc).bytes
    names = _settings_tags(exported)
    assert f"{{{_W15}}}docId" in names
