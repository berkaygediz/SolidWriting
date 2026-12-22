# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for persist serialize."""

from __future__ import annotations

import json
from dataclasses import fields, is_dataclass, replace
from typing import Any

import pytest
import unified_libs.math.math_ast
from unified_libs.math.math_ast import (
    MathEquation,
    MathFrac,
    MathIdent,
    MathNumber,
    MathOperator,
    MathRow,
)

import solidwriting.model.document
import solidwriting.model.lists
import solidwriting.model.position
import solidwriting.model.sdt
import solidwriting.model.stylesheet
import solidwriting.model.table_styles
from solidwriting.model.document import (
    BookmarkRange,
    CharStyle,
    ColumnsSpec,
    CompatSetting,
    CustomBlock,
    Document,
    EquationBlock,
    FieldDef,
    FieldSpecDate,
    ImageBlock,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    RunLang,
    SectionBreak,
    SectionPatch,
    SectionProps,
    ShapeBlock,
    ShapeFillSolid,
    ShapeGeometry,
    ShapeStrokeNone,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.lists import ListDefinition, ListLevel
from solidwriting.model.missing import MISSING
from solidwriting.model.persist_media import media_id_for_bytes
from solidwriting.model.persist_serialize import (
    SNAPSHOT_VERSION,
    _wire_key,
    collect_media_ids,
    deserialize_document,
    for_each_image,
    from_json,
    serialize_document,
    to_json,
)
from solidwriting.model.position import DocPosition
from solidwriting.model.sdt import SdtProps
from solidwriting.model.sections import band_attr
from solidwriting.model.stylesheet import NamedStyle, Stylesheet
from solidwriting.model.table_styles import TableCondProps, TableStyle

CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)

PARA_STYLE = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def _section() -> SectionProps:
    return SectionProps(
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
    )


def _img(id: str, media_id: str | None, src: str) -> ImageBlock:
    return ImageBlock(
        id=id,
        revision=0,
        src=src,
        media_id=media_id,
        width_px=10,
        height_px=10,
        align="left",
    )


def _para(id: str, text: str) -> Paragraph:
    return Paragraph(id=id, revision=0, runs=(Run(text, CHAR),), style=PARA_STYLE)


def _table_with_image(cell_img: ImageBlock) -> TableBlock:
    return TableBlock(
        id="t1",
        revision=0,
        rows=(TableRow(cells=(TableCell(id="c1", blocks=(cell_img,)),)),),
    )


def _doc_with_break(props: SectionPatch) -> Document:
    """A one-paragraph doc whose para style ends a section with ``props``."""
    style = replace(PARA_STYLE, section_break=SectionBreak(type="nextPage", props=props))
    return Document(section=_section(), blocks=(replace(_para("p1", "x"), style=style),))


class TestSerializeDocumentDeserializeDocument:

    def test_drops_blob_src_but_keeps_media_id_and_round_trips_structure(self) -> None:
        doc = Document(
            section=_section(),
            blocks=(_para("p1", "hello"), _img("i1", "hashA", "sw-image:http://x/abc")),
        )
        snap = serialize_document(doc)
        assert snap.version == SNAPSHOT_VERSION == 1
        stored = snap.doc.blocks[1]
        assert isinstance(stored, ImageBlock)
        assert stored.src == ""  # blob URL dropped
        assert stored.media_id == "hashA"  # portable handle kept

        back = deserialize_document(snap)
        assert back.blocks[0] == doc.blocks[0]  # paragraph identical
        assert isinstance(back.blocks[1], ImageBlock)
        assert back.blocks[1].media_id == "hashA"
        # serialize must not mutate the input doc
        assert isinstance(doc.blocks[1], ImageBlock)
        assert doc.blocks[1].src == "sw-image:http://x/abc"

    def test_keeps_inline_data_urls_already_portable(self) -> None:
        doc = Document(section=_section(), blocks=(_img("i1", None, "data:image/png;base64,AAAA"),))
        snap = serialize_document(doc)
        stored = snap.doc.blocks[0]
        assert isinstance(stored, ImageBlock)
        assert stored.src == "data:image/png;base64,AAAA"

    def test_keeps_external_src_for_a_linked_image(self) -> None:
        url = "https://example.com/linked.png"
        linked = replace(_img("i1", None, url), external_src=url)
        snap = serialize_document(Document(section=_section(), blocks=(linked,)))
        stored = snap.doc.blocks[0]
        assert isinstance(stored, ImageBlock)
        assert stored.src == ""  # runtime http src blanked like any non-data: src
        assert stored.external_src == url  # portable handle survives - rehydrate refills src

    def test_collects_media_ids_across_body_table_cells_and_bands(self) -> None:
        doc = Document(
            section=replace(_section(), header=(_img("h1", "hashHeader", "sw-image:1"),)),
            blocks=(
                _img("i1", "hashBody", "sw-image:2"),
                _table_with_image(_img("i2", "hashCell", "sw-image:3")),
            ),
        )
        assert collect_media_ids(doc) == {"hashBody", "hashCell", "hashHeader"}

        seen: list[str] = []
        for_each_image(doc, lambda im: seen.append(im.id))
        assert sorted(seen) == ["h1", "i1", "i2"]




def test_media_id_for_bytes_is_the_sha256_hex_of_the_bytes() -> None:
    # sha256("") = e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
    empty = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    assert media_id_for_bytes(b"") == empty

    abc = b"abc"
    abc_hex = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert media_id_for_bytes(abc) == abc_hex
    # identical bytes → identical id (dedup)
    assert media_id_for_bytes(b"abc") == media_id_for_bytes(abc)


# ---------------------------------------------------------------------------
# Wire layer (Python-only): to_json / from_json.


def _full_document() -> Document:
    """A document touching every corner of the model the codec walks."""
    char = replace(CHAR, lang=RunLang(val="en-US"))
    style = replace(PARA_STYLE, named_style="Normal")
    # One run carries an astral char AND lone surrogates - the UTF-16 code

    p1 = Paragraph(
        id="p1",
        revision=0,
        runs=(Run("a\U0001F600b\ud800c\udfff", char), Run(" plain", char)),
        style=style,
    )
    p2 = Paragraph(
        id="p2",
        revision=3,
        runs=(Run("field result", char),),
        style=style,
        field_id="f1",
        sdt_path=("s1",),
        para_id="1A2B3C4D",
        text_id="5E6F7A8B",
    )
    cell_para = Paragraph(id="cp1", revision=0, runs=(Run("cell", char),), style=style)
    table = TableBlock(
        id="t1",
        revision=0,
        style_id="Grid",
        rows=(
            TableRow(
                cells=(
                    TableCell(id="c1", blocks=(cell_para,), shading="#fafafa", col_span=1),
                )
            ),
        ),
    )
    image = ImageBlock(
        id="i1",
        revision=0,
        src="data:image/png;base64,AAAA",
        media_id="hashA",
        width_px=10.5,
        height_px=10,
        align="left",
    )
    equation = EquationBlock(
        id="e1",
        revision=0,
        equation=MathEquation(
            root=MathRow(
                children=(
                    MathIdent(text="x"),
                    MathOperator(text="+"),
                    MathFrac(num=MathNumber(text="1"), den=MathNumber(text="2")),
                )
            ),
            display=True,
        ),
    )
    shape = ShapeBlock(
        id="sp1",
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=100,
        height_px=50,
        align="left",
        fill=ShapeFillSolid(color="#fee"),
        stroke=ShapeStrokeNone(),
    )
    custom = CustomBlock(
        id="cu1",
        revision=0,
        custom_type="embed",
        data={"items": [1, 2, "x"], "on": True},
    )
    p3 = Paragraph(
        id="p3",
        revision=0,
        runs=(),
        style=replace(
            style,
            section_break=SectionBreak(type="nextPage", props=SectionPatch(page_number_start=2)),
        ),
    )
    section = SectionProps(
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
        page_number_start=1,
        header_distance_px=50.0,
        header=(_img("h1", "hashHeader", "data:image/gif;base64,R0lGOD"),),
    )
    footnote = Paragraph(id="fn1", revision=0, runs=(Run("note", char),), style=style)
    return Document(
        section=section,
        blocks=(p1, p2, table, image, equation, shape, custom, p3),
        stylesheet=Stylesheet(
            default_style_id="Normal",
            styles=(
                NamedStyle(
                    id="Normal",
                    name="Normal",
                    char={"font_family": "Georgia", "font_size_px": 16},
                    para={"line_height": 1.5},
                ),
                NamedStyle(
                    id="Heading1",
                    name="Heading 1",
                    based_on="Normal",
                    char={"bold": True},
                    para={"space_before_px": 18.0},
                ),
            ),
        ),
        lists={
            "L1": ListDefinition(
                id="L1",
                levels=(
                    ListLevel(
                        format="decimal",
                        text="%1.",
                        indent_left_px=36.0,
                        hanging_px=18.0,
                        start=1,
                    ),
                ),
            ),
        },
        table_styles={
            "Grid": TableStyle(
                id="Grid",
                name="Grid",
                row_band_size=1,
                conds={"firstRow": TableCondProps(shading="#eeeeee")},
            )
        },
        footnotes={"fn1": (footnote,)},
        sdts={"s1": SdtProps(type="richText", alias="A")},
        bookmarks={
            "sec": BookmarkRange(
                start=DocPosition(block_id="p1", offset=0),
                end=DocPosition(block_id="p1", offset=5),
            )
        },
        toc_instruction=' TOC \\o "1-3" \\h \\z \\u',
        toc_anchor_block_id="p3",
        fields={
            "f1": FieldDef(
                kind="builtin",
                id="f1",
                instruction=" DATE ",
                name="DATE",
                spec=FieldSpecDate(format="yyyy-MM-dd"),
            )
        },
        default_tab_stop_px=48.0,
        compat_settings=(
            CompatSetting(
                name="compatibilityMode",
                uri="http://schemas.microsoft.com/office/word",
                val="15",
            ),
        ),
        doc_id="{2E7A3C41-8A4B-4C5D-9E0F-112233445566}",
    )


def test_full_document_round_trips_through_to_json_from_json() -> None:
    """Roundtrip: full doc → to_json → from_json → deep-equal, incl. JSON text."""
    doc = _full_document()
    snap = to_json(doc)
    assert type(snap["version"]) is int and snap["version"] == 1
    assert from_json(snap).doc == doc

    # Through actual JSON text: default ensure_ascii=True emits the ES2019
    # well-formed compact JSON encoding form (lone surrogates escaped, ASCII-only,
    # UTF-8-safe), and json.loads rebuilds the exact code units.
    text = json.dumps(snap, ensure_ascii=True)
    assert text.isascii()
    back = from_json(json.loads(text)).doc
    assert back == doc
    assert back.blocks[0].runs[0].text == "a\U0001F600b\ud800c\udfff"


    wire = snap["doc"]
    assert "pageWidthPx" in wire["section"] and "page_width_px" not in wire["section"]
    assert [b["kind"] for b in wire["blocks"]] == [
        "paragraph",
        "paragraph",
        "table",
        "image",
        "equation",
        "shape",
        "custom",
        "paragraph",
    ]
    assert wire["blocks"][3]["mediaId"] == "hashA"
    assert wire["blocks"][3]["src"].startswith("data:image/png")
    assert wire["blocks"][3]["widthPx"] == 10.5
    assert wire["blocks"][5]["fill"] == {"color": "#fee"}
    assert wire["blocks"][5]["stroke"] == {"none": True}
    assert wire["stylesheet"]["styles"][1]["basedOn"] == "Normal"
    assert wire["bookmarks"]["sec"]["start"] == {"blockId": "p1", "offset": 0}
    assert wire["fields"]["f1"]["spec"]["type"] == "DATE"
    assert wire["section"]["header"][0]["mediaId"] == "hashHeader"


def test_wire_text_escapes_lone_surrogates_like_well_formed_json_stringify() -> None:
    doc = Document(section=_section(), blocks=(_para("p1", "a\ud800b"), _para("p2", "\udfff")))
    text = json.dumps(to_json(doc), ensure_ascii=True)
    # compact JSON encoding escapes lone surrogates as \udXXX in the output.
    assert text.isascii()  # → .encode("utf-8") can never fail on the wire
    assert "\\ud800" in text and "\\udfff" in text
    got = from_json(json.loads(text)).doc
    assert got.blocks[0].runs[0].text == "a\ud800b"
    assert got.blocks[1].runs[0].text == "\udfff"


def test_surrogate_pairs_canonicalize_to_the_astral_code_point() -> None:
    # A string IS a UTF-16 code-unit sequence: "😀" and "\ud83d\ude00" are
    # the same value there. Python's json escapes an uncombined pair as
    # \ud83d\ude00 and json.loads combines it back to the canonical astral
    # code point - pinned so the normalization is deliberate, not accidental.
    pair = "\ud83d\ude00"
    doc = Document(section=_section(), blocks=(_para("p1", pair),))
    got = from_json(json.loads(json.dumps(to_json(doc)))).doc.blocks[0].runs[0].text
    assert got == "\U0001F600"
    # The canonical astral spelling round-trips exactly.
    doc2 = Document(section=_section(), blocks=(_para("p1", "\U0001F600"),))
    assert from_json(json.loads(json.dumps(to_json(doc2)))).doc == doc2


def test_camelcase_json_decodes_and_re_encodes_with_declared_types() -> None:
    """Camel-case JSON decodes and re-encodes with declared types."""
    ts_text = (
        '{"version":1,"doc":{"section":{"pageWidthPx":816,"pageHeightPx":1056,'
        '"marginPx":{"top":96,"right":96,"bottom":96,"left":96}},'
        '"blocks":[{"kind":"paragraph","id":"p1","revision":0,'
        '"runs":[{"text":"hi","style":{"fontFamily":"Georgia","fontSizePx":16,'
        '"bold":false,"italic":false,"underline":false,"strikethrough":false,'
        '"color":"#000"}}],"style":{"align":"left","lineHeight":1.2,"spaceBeforePx":0,'
        '"spaceAfterPx":0,"indentFirstLinePx":0,"indentLeftPx":0}}]}}'
    )
    snap = from_json(json.loads(ts_text))
    doc = snap.doc
    # Declared types: px/measure floats absorb bare integers; counts stay int.
    assert type(doc.section.page_width_px) is float and doc.section.page_width_px == 816.0
    assert type(doc.section.margin_px.top) is float
    block = doc.blocks[0]
    assert isinstance(block, Paragraph)
    assert type(block.revision) is int and block.revision == 0
    assert type(block.runs[0].style.font_size_px) is float
    assert block.style.line_height == 1.2
    assert block == _para("p1", "hi")  

    # Back out: compact JSON encoding of 816.0 is "816" - integral doubles print integral.
    out = to_json(snap)
    wire = out["doc"]
    assert type(wire["section"]["pageWidthPx"]) is int and wire["section"]["pageWidthPx"] == 816
    assert type(wire["section"]["marginPx"]["top"]) is int
    assert type(wire["blocks"][0]["revision"]) is int
    assert type(wire["blocks"][0]["style"]["lineHeight"]) is float
    assert wire["blocks"][0]["style"]["lineHeight"] == 1.2
    # ...and the wire text parses back to the same model.
    assert from_json(json.loads(json.dumps(out))).doc == doc


def test_to_json_of_a_raw_document_strips_non_portable_src() -> None:
    doc = Document(section=_section(), blocks=(_img("i1", "hashA", "sw-image:http://x/abc"),))
    wire = to_json(doc)["doc"]["blocks"][0]
    assert wire["src"] == ""  # blob URL dropped at the wire level too
    assert wire["mediaId"] == "hashA"
    # The input document is untouched - to_json serializes a clone.
    assert doc.blocks[0].src == "sw-image:http://x/abc"


def test_section_patch_columns_tri_state_survives_the_wire() -> None:
    def wire_of(props: SectionPatch) -> dict[str, Any]:
        return to_json(_doc_with_break(props))["doc"]["blocks"][0]["style"]["sectionBreak"]["props"]


    # None is encoded as JSON null (kept); a spec is an object.
    assert "columns" not in wire_of(SectionPatch())
    assert wire_of(SectionPatch(columns=None))["columns"] is None
    assert wire_of(SectionPatch(columns=ColumnsSpec(count=2, gap_px=24.0)))["columns"] == {
        "count": 2,
        "gapPx": 24,
    }
    for props in (
        SectionPatch(),
        SectionPatch(columns=None),
        SectionPatch(columns=ColumnsSpec(count=2, gap_px=24.0)),
    ):
        doc = _doc_with_break(props)
        assert from_json(to_json(doc)).doc == doc

    def columns_of(props: SectionPatch) -> Any:
        got = from_json(to_json(_doc_with_break(props))).doc.blocks[0].style.section_break
        assert got is not None
        return got.props.columns

    assert columns_of(SectionPatch()) is MISSING
    assert columns_of(SectionPatch(columns=None)) is None
    assert columns_of(SectionPatch(columns=ColumnsSpec(count=2, gap_px=24.0))) == ColumnsSpec(
        count=2, gap_px=24.0
    )


def test_serialize_document_deep_clones_the_graph() -> None:

    # must too, so a snapshot can never alias the live document's records.
    doc = _full_document()
    snap = serialize_document(doc)
    assert snap.doc is not doc
    assert snap.doc.section is not doc.section
    assert snap.doc.stylesheet is not None and doc.stylesheet is not None
    assert snap.doc.stylesheet.styles[0].char is not doc.stylesheet.styles[0].char


def test_unknown_wire_keys_are_dropped_and_missing_required_keys_raise() -> None:
    doc = Document(section=_section(), blocks=(_para("p1", "x"),))
    wire = to_json(doc)["doc"]

    # it; the closed Python model drops it - documented deviation).
    polluted = {**wire, "fieldFromTheFuture": {"nested": [1, 2]}}
    assert from_json({"version": 1, "doc": polluted}).doc == doc
    # A missing required key is an error, not a None-filled object.
    with pytest.raises(ValueError, match="section"):
        from_json({"version": 1, "doc": {k: v for k, v in wire.items() if k != "section"}})
    with pytest.raises(ValueError, match="version"):
        from_json({"doc": wire})
    with pytest.raises(ValueError, match="doc"):
        from_json({"version": 1})
    with pytest.raises(TypeError):
        from_json(["not", "an", "object"])  # type: ignore[arg-type]


def test_non_finite_numbers_are_rejected_at_the_wire() -> None:

    # Python fails loudly instead of writing JSON text the reader cannot parse.
    for bad in (float("inf"), float("nan")):
        doc = Document(section=replace(_section(), page_width_px=bad), blocks=())
        with pytest.raises(ValueError, match="non-finite"):
            to_json(doc)


def test_every_model_field_name_round_trips_through_its_wire_key() -> None:
    # snake_case → camelCase → snake_case must be the identity for EVERY field
    # of every dataclass a Document can hold, or a wire key silently misses.
    modules = (
        solidwriting.model.document,
        solidwriting.model.lists,
        unified_libs.math.math_ast,
        solidwriting.model.position,
        solidwriting.model.sdt,
        solidwriting.model.stylesheet,
        solidwriting.model.table_styles,
    )
    walked = 0
    for mod in modules:
        for obj in vars(mod).values():
            if isinstance(obj, type) and is_dataclass(obj):
                for f in fields(obj):
                    assert band_attr(_wire_key(f.name)) == f.name, f"{obj.__name__}.{f.name}"
                    walked += 1
    assert walked >= 150  # the whole Document model surface was walked
