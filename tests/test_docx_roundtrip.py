# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for persistence round-trip for ``.docx`` → model → JSON wire."""

from __future__ import annotations

import json

import pytest
from docx_fixture import simple_docx, styled_docx, styles_part_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import RunImportOpts
from solidwriting.model.persist_serialize import from_json, serialize_document, to_json

# The options both import paths share

# media bytes are collected, so two imports of the same archive agree on every
# image's media_id instead of minting a fresh blob URL per run.
OPTS = RunImportOpts(collect_media_bytes=True)

BODY = "<w:p><w:r><w:t>Hello</w:t></w:r></w:p>"

STYLES = styles_part_xml(
    """<w:style w:type="paragraph" w:default="1" w:styleId="Normal">
      <w:name w:val="Normal"/>
    </w:style>
   <w:style w:type="paragraph" w:styleId="Heading1">
      <w:basedOn w:val="Normal"/>
      <w:pPr><w:keepNext/><w:spacing w:before="240" w:after="0"/></w:pPr>
      <w:rPr><w:b/><w:sz w:val="32"/></w:rPr>
    </w:style>"""
)


def _simple() -> bytes:
    return simple_docx(BODY)


def _styled() -> bytes:
    return styled_docx(BODY, STYLES)




FIXTURES = {"simple": _simple, "styled": _styled}
FIXTURE_IDS = ["simple", "styled"]




def docx_bytes(name: str) -> bytes:
    """The named fixture's archive bytes (built fresh per call)."""
    return FIXTURES[name]()


def import_doc(name: str):
    """Import the named fixture with the shared options."""
    return run_import(docx_bytes(name), None, OPTS)


def camel(key: str) -> str:
    """Camel."""
    head, *rest = key.split("_")
    return head + "".join(part[:1].upper() + part[1:] for part in rest)


@pytest.mark.parametrize("name", FIXTURE_IDS)
def test_docx_import_round_trips_byte_identically_through_to_json_from_json(
    name: str,
) -> None:
    """`.docx` → model → `to_json` → `from_json` → `to_json` emits the same bytes.


    decoded snapshot must be a fixed point (nothing rewritten, nothing dropped).
    """
    doc = import_doc(name).doc
    once = json.dumps(to_json(doc), ensure_ascii=False)

    snap = from_json(json.loads(once))
    # Session-local image sources are intentionally removed from snapshots.
    assert snap.doc == serialize_document(doc).doc

    twice = json.dumps(to_json(snap.doc), ensure_ascii=False)
    assert twice == once


@pytest.mark.parametrize("name", FIXTURE_IDS)
def test_re_importing_the_same_bytes_yields_the_same_document(name: str) -> None:
    """The import pipeline is a pure function of the archive bytes.


    same fixture and gets the same document back.
    """
    first = import_doc(name).doc
    second = import_doc(name).doc
    assert first == second
    # …and the wire agrees, image `src` normalization included.
    assert to_json(first) == to_json(second)


def test_style_template_dicts_use_snake_case_model_keys_and_camel_case_wire_keys() -> None:
    """Style template dicts use snake case model keys and camel case wire keys."""
    doc = import_doc("styled").doc
    styles = doc.stylesheet.styles
    heading = next(s for s in styles if s.id == "Heading1")

    # Model side: snake_case keys with the imported values.
    assert "font_size_px" in heading.char
    assert "bold" in heading.char
    assert "keep_with_next" in heading.para and heading.para["keep_with_next"] is True
    assert "space_before_px" in heading.para
    assert all("_" not in key or key.islower() for key in (*heading.char, *heading.para))
    assert not any(key != key.lower() for key in (*heading.char, *heading.para))

    # Wire side: exactly the camelCase spelling of those keys, nothing else.
    wire_styles = to_json(doc)["doc"]["stylesheet"]["styles"]
    wire_heading = next(s for s in wire_styles if s["id"] == "Heading1")
    assert set(wire_heading["char"]) == {camel(key) for key in heading.char}
    assert set(wire_heading["para"]) == {camel(key) for key in heading.para}
    assert "fontSizePx" in wire_heading["char"]
    assert "keepWithNext" in wire_heading["para"]
    assert "font_size_px" not in wire_heading["char"]

    # …and decoding the wire puts the snake_case keys back on the model.
    back = from_json(json.loads(json.dumps(to_json(doc)))).doc
    back_heading = next(s for s in back.stylesheet.styles if s.id == "Heading1")
    assert back_heading.char == heading.char
    assert back_heading.para == heading.para
