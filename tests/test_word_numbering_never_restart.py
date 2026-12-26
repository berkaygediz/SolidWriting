# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Numbering controls measured against OOXML's list labels."""

from __future__ import annotations

import io
import zipfile
from dataclasses import replace

import pytest
from docx_fixture import CONTENT_TYPES_XML, REL_TYPES, RelSpec, document_xml, make_docx, rels_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.layout.engine import create_layout_engine


@pytest.mark.parametrize(
    ("restart", "expected"),
    [
        (None, ["1.", "a.", "b.", "2.", "a.", "b."]),
        (0, ["1.", "a.", "b.", "2.", "c.", "d."]),
    ],
)
def test_word_numbering_never_restart_control(restart: int | None, expected: list[str]) -> None:
    """A zero restart value keeps the lower counter across parent items."""
    data = _package(restart)
    assert _markers(data) == expected
    assert _markers(write_docx(run_import(data).doc).bytes) == expected


def _package(restart: int | None) -> bytes:
    flag = "" if restart is None else f'<w:lvlRestart w:val="{restart}"/>'
    levels = (
        '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/>'
        '<w:lvlText w:val="%1."/></w:lvl>'
        '<w:lvl w:ilvl="1"><w:start w:val="1"/><w:numFmt w:val="lowerLetter"/>'
        f'{flag}<w:lvlText w:val="%2."/></w:lvl>'
    )
    numbering = (
        '<w:numbering xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:abstractNum w:abstractNumId="9">{levels}</w:abstractNum>'
        '<w:num w:numId="12"><w:abstractNumId w:val="9"/></w:num></w:numbering>'
    )
    body = "".join(
        f'<w:p><w:pPr><w:numPr><w:ilvl w:val="{level}"/><w:numId w:val="12"/>'
        f'</w:numPr></w:pPr><w:r><w:t>Control {i}</w:t></w:r></w:p>'
        for i, level in enumerate((0, 1, 1, 0, 1, 1))
    )
    return make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(body),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec(id="rN", type=REL_TYPES.numbering, target="numbering.xml")]
            ),
            "word/numbering.xml": numbering,
        }
    )


def _tree_markers(tree: object) -> list[str]:
    return [
        block.marker.text
        for page in tree.pages
        for block in page.blocks
        if block.marker is not None
    ]


def _markers(package: bytes) -> list[str]:
    return _tree_markers(create_layout_engine().layout(run_import(package).doc))


def test_word_never_restart_reflow_and_undo() -> None:
    """Changing a restart rule invalidates numbering in a reused layout."""
    original = run_import(_package(None)).doc
    list_id, definition = next(iter(original.lists.items()))
    levels = list(definition.levels)
    levels[1] = replace(levels[1], restart_after_level=0)
    changed = replace(
        original, lists={**original.lists, list_id: replace(definition, levels=tuple(levels))}
    )
    engine = create_layout_engine()
    before = _tree_markers(engine.layout(original))
    updated = _tree_markers(engine.layout(changed))
    assert updated == _tree_markers(create_layout_engine().layout(changed))
    assert before == ["1.", "a.", "b.", "2.", "a.", "b."]
    assert updated == ["1.", "a.", "b.", "2.", "c.", "d."]
    assert _tree_markers(engine.layout(original)) == before


def test_word_numbering_restart_at_first_level_only() -> None:
    """The third level restarts on level one, not on level two."""
    source = _package(None)
    result = io.BytesIO()
    body = "".join(
        f'<w:p><w:pPr><w:numPr><w:ilvl w:val="{level}"/><w:numId w:val="12"/>'
        f'</w:numPr></w:pPr><w:r><w:t>Control {i}</w:t></w:r></w:p>'
        for i, level in enumerate((0, 1, 2, 2, 1, 2, 0, 1, 2))
    )
    level = (
        '<w:lvl w:ilvl="2"><w:start w:val="1"/><w:numFmt w:val="decimal"/>'
        '<w:lvlRestart w:val="1"/><w:lvlText w:val="%3."/></w:lvl>'
    )
    with zipfile.ZipFile(io.BytesIO(source)) as original, zipfile.ZipFile(
        result, "w", zipfile.ZIP_DEFLATED
    ) as output:
        for name in original.namelist():
            data = original.read(name)
            if name == "word/numbering.xml":
                data = data.replace(b"</w:abstractNum>", level.encode() + b"</w:abstractNum>")
            elif name == "word/document.xml":
                data = document_xml(body).encode()
            output.writestr(name, data)
    expected = ["1.", "a.", "1.", "2.", "b.", "3.", "2.", "a.", "1."]
    package = result.getvalue()
    assert _markers(package) == expected
    assert _markers(write_docx(run_import(package).doc).bytes) == expected


@pytest.mark.parametrize(
    ("levels", "expected"),
    [
        ((0, 1, 0, 1), ["1.", "a.", "2.", "a."]),
        ((0, 1, 2, 0, 1), ["1.", "a.", "1.", "2.", "a."]),
        ((0, 1, 2, 0, 2, 1), ["1.", "a.", "1.", "2.", "1.", "b."]),
        ((0, 1, 2, 0, 2, 2, 1), ["1.", "a.", "1.", "2.", "1.", "2.", "b."]),
        ((0, 1, 2, 0, 2, 1, 1), ["1.", "a.", "1.", "2.", "1.", "b.", "c."]),
    ],
)
def test_word_skipped_numbering_level_restart(
    levels: tuple[int, ...], expected: list[str]
) -> None:
    """Skipping an intermediate level does not restart that level's counter."""
    package = _skipped_package(levels)
    assert _markers(package) == expected
    assert _markers(write_docx(run_import(package).doc).bytes) == expected


def _skipped_package(levels: tuple[int, ...]) -> bytes:
    source = _package(None)
    body = "".join(
        f'<w:p><w:pPr><w:numPr><w:ilvl w:val="{level}"/><w:numId w:val="12"/>'
        f'</w:numPr></w:pPr><w:r><w:t>Control {i}</w:t></w:r></w:p>'
        for i, level in enumerate(levels)
    )
    third = (
        '<w:lvl w:ilvl="2"><w:start w:val="1"/><w:numFmt w:val="decimal"/>'
        '<w:lvlText w:val="%3."/></w:lvl>'
    )
    result = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(source)) as original, zipfile.ZipFile(
        result, "w", zipfile.ZIP_DEFLATED
    ) as output:
        for name in original.namelist():
            data = original.read(name)
            if name == "word/numbering.xml":
                data = data.replace(b"</w:abstractNum>", third.encode() + b"</w:abstractNum>")
            elif name == "word/document.xml":
                data = document_xml(body).encode()
            output.writestr(name, data)
    return result.getvalue()


def test_word_skipped_numbering_reflow_undo() -> None:
    """Reused layout follows a changed level sequence and restores it on undo."""
    original = run_import(_skipped_package((0, 1, 2, 0, 2, 1))).doc
    blocks = list(original.blocks)
    para = blocks[4]
    blocks[4] = replace(para, style=replace(para.style, list=replace(para.style.list, level=1)))
    changed = replace(original, blocks=tuple(blocks))
    engine = create_layout_engine()
    before = _tree_markers(engine.layout(original))
    updated = _tree_markers(engine.layout(changed))
    assert before == ["1.", "a.", "1.", "2.", "1.", "b."]
    assert updated == _tree_markers(create_layout_engine().layout(changed))
    assert updated != before
    assert _tree_markers(engine.layout(original)) == before
