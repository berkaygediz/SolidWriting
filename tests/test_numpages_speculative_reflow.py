# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
from dataclasses import replace

import pytest
from test_engine import table
from test_flow_reuse_regressions import CHAR, SECTION, paragraph

from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import (
    Document,
    FieldDef,
    FieldSpecNumPages,
    FieldSpecPage,
    Run,
    TableCell,
)


@pytest.mark.parametrize("inside_table", [False, True])
@pytest.mark.parametrize("progressive", [False, True])
def test_numpages_speculative_transitions(inside_table: bool, progressive: bool) -> None:
    field = replace(
        paragraph("field"),
        runs=(Run("{pages}", replace(CHAR, field_id="np")),),
    )
    block = (
        table(((TableCell(id="cell", blocks=(field,)),),), (1,))
        if inside_table else field
    )
    band = replace(paragraph("header"), runs=(Run("{pages}", CHAR),))
    section = replace(SECTION, header=(band,), footer=(replace(band, id="footer"),))
    definition = FieldDef(
        kind="builtin", id="np", instruction="NUMPAGES", name="NUMPAGES",
        spec=FieldSpecNumPages(),
    )
    page_definition = FieldDef(
        kind="builtin", id="np", instruction="PAGE", name="PAGE", spec=FieldSpecPage(),
    )
    blocks = tuple(paragraph(f"p{i}", page_break_before=True) for i in range(10))
    base = Document(section=section, blocks=(block, *blocks[:8]), fields={"np": definition})
    ten = replace(base, blocks=(block, *blocks[:9]))
    eleven = replace(base, blocks=(block, *blocks))
    changed = replace(ten, fields={"np": page_definition})
    removed = replace(ten, fields={})
    engine = create_layout_engine()
    for doc, count in (
        (base, 9), (ten, 10), (eleven, 11), (ten, 10), (base, 9),
        (ten, 10), (changed, 10), (removed, 10), (ten, 10),
    ):
        if progressive:
            actual = None
            for result in engine.layout_progressive(doc, slice_s=1e-9):
                if result is not None:
                    actual = result
        else:
            actual = engine.layout(doc)
        assert actual is not None
        assert len(actual.pages) == count
        assert actual == create_layout_engine().layout(doc)
        for page in actual.pages:
            assert page.header is not None
            assert "".join(
                fragment.text
                for placed in page.header
                for line in placed.lines
                for fragment in line.fragments
            ) == str(count)


def test_numpages_speculative_same_count_reuses_prefix() -> None:
    field = replace(
        paragraph("field"),
        runs=(Run("{pages}", replace(CHAR, field_id="np")),),
    )
    definition = FieldDef(
        kind="builtin", id="np", instruction="NUMPAGES", name="NUMPAGES",
        spec=FieldSpecNumPages(),
    )
    last = paragraph("last", "a", page_break_before=True)
    middle = paragraph("middle", page_break_before=True)
    original = Document(section=SECTION, blocks=(field, middle, last), fields={"np": definition})
    edited = replace(
        original,
        blocks=(field, middle, replace(last, revision=1, runs=(replace(last.runs[0], text="b"),))),
    )
    engine = create_layout_engine()
    first = engine.layout(original)
    result = engine.layout(edited)
    assert result == create_layout_engine().layout(edited)
    assert result.pages[0] is first.pages[0]


def test_numpages_speculative_changed_field_reference() -> None:
    total = replace(
        paragraph("total"), runs=(Run("{pages}", replace(CHAR, field_id="total-id")),),
    )
    reference = replace(
        paragraph("reference", page_break_before=True),
        runs=(Run("{page}", replace(CHAR, field_id="missing")),),
    )
    fields = {
        "total-id": FieldDef(
            kind="builtin", id="total-id", instruction="NUMPAGES", name="NUMPAGES",
            spec=FieldSpecNumPages(),
        ),
        "page-id": FieldDef(
            kind="builtin", id="page-id", instruction="PAGE", name="PAGE", spec=FieldSpecPage(),
        ),
    }
    original = Document(section=SECTION, blocks=(total, reference), fields=fields)
    changed = replace(
        reference,
        revision=1,
        runs=(replace(reference.runs[0], style=replace(CHAR, field_id="page-id")),),
    )
    updated = replace(original, blocks=(total, changed))
    engine = create_layout_engine()
    for doc in (original, updated, original, updated):
        assert engine.layout(doc) == create_layout_engine().layout(doc)
