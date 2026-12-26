# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Package document properties (``docProps/core.xml`` / ``docProps/app.xml``).

Both directions are covered: the importer is exercised against a hand-written
package (with prefix-remapped and malformed variants), and the exporter is
pinned to write the parts ONLY when the model carries them, so a
property-less document still produces the exact part list it did before.

No Qt, no I/O beyond in-memory zip read/write through :mod:`zipfile`."""

from __future__ import annotations

import io
import zipfile

from docx_fixture import CONTENT_TYPES_XML, document_xml, make_docx

from solidwriting.formats.docx.docprops import core_properties_xml, parse_doc_properties
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import (
    CharStyle,
    DocProperties,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
CHAR = CharStyle(
    font_family="Calibri",
    font_size_px=11,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.5,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)

# OOXML's conventional prefixes.
CORE_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties
  xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
  xmlns:dc="http://purl.org/dc/elements/1.1/"
  xmlns:dcterms="http://purl.org/dc/terms/"
  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <dc:title>Deneme</dc:title>
  <dc:subject>Kalite</dc:subject>
  <dc:creator>Yazar</dc:creator>
  <cp:keywords>docx; round-trip</cp:keywords>
  <dc:description>A&amp;bul &lt;test&gt;</dc:description>
  <cp:lastModifiedBy>Duzenleyen</cp:lastModifiedBy>
  <cp:revision>7</cp:revision>
  <dcterms:created xsi:type="dcterms:W3CDTF">2024-05-01T10:20:30Z</dcterms:created>
  <dcterms:modified xsi:type="dcterms:W3CDTF">2025-01-02T03:04:05Z</dcterms:modified>
  <cp:category>Rapor</cp:category>
  <cp:contentStatus>Final</cp:contentStatus>
  <cp:version>1.4</cp:version>
</cp:coreProperties>"""

APP_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" \
xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">
  <Template>Normal.dotm</Template>
  <Pages>3</Pages>
  <Words>420</Words>
  <Application>Microsoft Office Word</Application>
  <Company>Acme A.S.</Company>
  <AppVersion>16.0000</AppVersion>
</Properties>"""


def para(text: str = "gövde") -> Paragraph:
    return Paragraph(id="p1", revision=0, runs=(Run(text=text, style=CHAR),), style=PARA)


def doc(props: DocProperties | None = None) -> Document:
    return Document(section=SECTION, blocks=(para(),), properties=props)


def parts_of(data: bytes) -> set[str]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return set(zf.namelist())


def read_part(data: bytes, name: str) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return zf.read(name).decode("utf-8")


def hand_written(core: str | None = None, app: str | None = None) -> bytes:
    """Minimal real package carrying the property parts (root rels included)."""
    parts: dict[str, str | bytes] = {
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document_xml("<w:p/>"),
    }
    if core is not None:
        parts["docProps/core.xml"] = core
    if app is not None:
        parts["docProps/app.xml"] = app
    return make_docx(parts)


# --- read (the importer is the source of truth) ------------------------------


def test_reads_every_typed_core_property_from_a_hand_written_package() -> None:
    d = run_import(hand_written(core=CORE_XML)).doc
    assert d.properties == DocProperties(
        title="Deneme",
        subject="Kalite",
        creator="Yazar",
        keywords="docx; round-trip",
        description="A&bul <test>",
        last_modified_by="Duzenleyen",
        revision="7",
        created="2024-05-01T10:20:30Z",
        modified="2025-01-02T03:04:05Z",
        category="Rapor",
        content_status="Final",
        version="1.4",
    )


def test_reads_core_properties_when_the_producer_remaps_the_prefixes() -> None:
    """OOXML makes prefixes remappable, so matching on ``dc:`` alone would drop them."""
    remapped = (
        '<ns0:coreProperties xmlns:ns0="http://schemas.openxmlformats.org/package/2006/'
        'metadata/core-properties" xmlns:ns1="http://purl.org/dc/elements/1.1/">'
        "<ns1:title>Basliksiz</ns1:title>"
        "<ns1:creator>Kim</ns1:creator>"
        "</ns0:coreProperties>"
    )
    d = run_import(hand_written(core=remapped)).doc
    assert d.properties is not None
    assert d.properties.title == "Basliksiz"
    assert d.properties.creator == "Kim"


def test_reads_properties_from_the_conventional_part_name_without_root_rels() -> None:
    """``hand_written`` ships NO ``_rels/.rels``, so this pins the
    conventional-name fallback for producers that skip the root relationships."""
    with zipfile.ZipFile(io.BytesIO(hand_written(core=CORE_XML))) as zf:
        assert "_rels/.rels" not in zf.namelist()
    d = run_import(hand_written(core=CORE_XML)).doc
    assert d.properties is not None
    assert d.properties.title == "Deneme"


def test_an_absent_property_part_leaves_the_model_untouched() -> None:
    assert run_import(hand_written()).doc.properties is None


def test_broken_property_xml_never_fails_the_import() -> None:
    """A property bag is not worth an import failure: any junk it can make
    sense of is read, anything else reads as absent."""
    for junk in ("<cp:coreProperties>", "", "not xml at all", "\x00\x01", "<a><b></a>"):
        props = run_import(hand_written(core=junk)).doc.properties
        assert props is None or props.title is None


def test_an_empty_property_element_is_treated_as_no_value() -> None:
    core = (
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/'
        'metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/">'
        "<dc:title/><dc:creator>Kim</dc:creator></cp:coreProperties>"
    )
    d = run_import(hand_written(core=core)).doc
    assert d.properties is not None
    assert d.properties.title is None
    assert d.properties.creator == "Kim"


def test_the_extended_properties_part_rides_along_untouched() -> None:
    """The model never interprets OOXML's counters, but a read must keep them."""
    d = run_import(hand_written(core=CORE_XML, app=APP_XML)).doc
    assert d.properties is not None
    assert d.properties.app_xml == APP_XML


# --- write ------------------------------------------------------------------


def test_round_trips_both_property_parts_through_export_and_re_import() -> None:
    source = DocProperties(
        title="Deneme",
        subject="Kalite",
        creator="Yazar",
        keywords="docx; round-trip",
        description="A&bul <test>",
        last_modified_by="Duzenleyen",
        revision="7",
        created="2024-05-01T10:20:30Z",
        modified="2025-01-02T03:04:05Z",
        category="Rapor",
        content_status="Final",
        version="1.4",
        app_xml=APP_XML,
    )
    data = write_docx(doc(source)).bytes
    back = run_import(data).doc
    assert back.properties == source


def test_writes_doc_props_only_when_the_model_carries_them() -> None:
    """Regression: the old exporter had no docProps part at all, and a document
    with no properties must not grow one now (existing exports stay stable)."""
    names = parts_of(write_docx(doc()).bytes)
    assert not any(n.startswith("docProps/") for n in names)
    assert read_part(write_docx(doc()).bytes, "_rels/.rels").count("<Relationship ") == 1


def test_declares_the_property_parts_in_content_types_and_root_relationships() -> None:
    data = write_docx(doc(DocProperties(title="T", app_xml=APP_XML))).bytes
    ct = read_part(data, "[Content_Types].xml")
    assert (
        'PartName="/docProps/core.xml" '
        'ContentType="application/vnd.openxmlformats-package.core-properties+xml"' in ct
    )
    assert (
        'PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-'
        'officedocument.extended-properties+xml"' in ct
    )
    root = read_part(data, "_rels/.rels")
    assert 'Target="docProps/core.xml"' in root
    assert 'Target="docProps/app.xml"' in root
    assert 'Target="word/document.xml"' in root
    # The two root relationships must not collide with the officeDocument one.
    assert root.count("<Relationship ") == 3


def test_the_emitted_core_properties_are_in_the_schema_sequence() -> None:
    """ECMA-376 CT_CoreProperties is an xsd:sequence; OOXML rejects an
    out-of-order property element on open."""
    out = core_properties_xml(
        DocProperties(
            version="1",
            category="C",
            created="2024-05-01T10:20:30Z",
            modified="2025-01-02T03:04:05Z",
            revision="7",
            last_modified_by="M",
            description="D",
            keywords="K",
            creator="C",
            subject="S",
            title="T",
        )
    )
    assert out is not None
    order = [
        "dc:title",
        "dc:subject",
        "dc:creator",
        "cp:keywords",
        "dc:description",
        "cp:lastModifiedBy",
        "cp:revision",
        "dcterms:created",
        "dcterms:modified",
        "cp:category",
        "cp:contentStatus",
        "cp:version",
    ]
    positions = [out.index(f"<{tag}") for tag in order if f"<{tag}" in out]
    assert positions == sorted(positions)
    # The two date fields must carry the W3CDTF type OOXML validates against.
    assert '<dcterms:created xsi:type="dcterms:W3CDTF">' in out
    assert '<dcterms:modified xsi:type="dcterms:W3CDTF">' in out


def test_the_writer_emits_nothing_when_no_core_field_is_set() -> None:
    """``app_xml`` alone writes the app part, never an empty core part."""
    assert core_properties_xml(DocProperties()) is None
    assert core_properties_xml(DocProperties(app_xml=APP_XML)) is None


def test_unparsable_property_xml_reads_as_absent() -> None:
    assert parse_doc_properties("<cp:coreProperties>", None) is None
    assert parse_doc_properties(None, None) is None
