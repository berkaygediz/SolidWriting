# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""OOXML numbering suffixes affect the first text position."""

from __future__ import annotations

import io
import zipfile
from dataclasses import replace

import pytest
from test_docx_shared_abstract_counter import _package

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.layout.engine import create_layout_engine


def _suffix_package(suffix: str | None) -> bytes:
    source = _package((12,), None)
    result = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(source)) as original, zipfile.ZipFile(
        result, "w", zipfile.ZIP_DEFLATED
    ) as output:
        for name in original.namelist():
            data = original.read(name)
            if name == "word/numbering.xml" and suffix is not None:
                data = data.replace(b"<w:lvlText", f'<w:suff w:val="{suffix}"/><w:lvlText'.encode())
            output.writestr(name, data)
    return result.getvalue()


def _first_x(data: bytes) -> tuple[float, str | None]:
    doc = run_import(data).doc
    tree = create_layout_engine().layout(doc)
    placed = next(block for page in tree.pages for block in page.blocks if block.marker)
    fragment = next(frag for line in placed.lines for frag in line.fragments)
    return placed.x + fragment.x, next(iter(doc.lists.values())).levels[0].suffix


@pytest.mark.parametrize("suffix", [None, "tab", "space", "nothing"])
def test_word_list_suffix_roundtrip(suffix: str | None) -> None:
    data = _suffix_package(suffix)
    expected = suffix or "tab"
    position, actual = _first_x(data)
    assert actual == expected
    exported = write_docx(run_import(data).doc).bytes
    roundtrip_position, roundtrip_suffix = _first_x(exported)
    assert roundtrip_suffix == expected
    assert roundtrip_position == pytest.approx(position)


def test_word_list_suffix_changes_first_line_position() -> None:
    nothing, _ = _first_x(_suffix_package("nothing"))
    space, _ = _first_x(_suffix_package("space"))
    tab, _ = _first_x(_suffix_package("tab"))
    assert nothing < space < tab


def test_word_list_suffix_incremental_matches_fresh() -> None:
    doc = run_import(_suffix_package("tab")).doc
    list_id, definition = next(iter(doc.lists.items()))
    changed_level = replace(definition.levels[0], suffix="nothing")
    changed = replace(
        doc, lists={**doc.lists, list_id: replace(definition, levels=(changed_level,))}
    )
    engine = create_layout_engine()

    def position(tree: object) -> float:
        placed = next(block for page in tree.pages for block in page.blocks if block.marker)
        return placed.x + placed.lines[0].fragments[0].x

    initial = position(engine.layout(doc))
    updated = position(engine.layout(changed))
    assert updated == pytest.approx(position(create_layout_engine().layout(changed)))
    assert updated < initial
    assert position(engine.layout(doc)) == pytest.approx(initial)
