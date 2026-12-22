# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for DOCX round-trip: showcase field."""

from __future__ import annotations

from collections.abc import Iterable

import pytest

import solidwriting.model.sample_doc as _sample_doc
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.export_pipeline import run_export
from solidwriting.model.document import Document
from solidwriting.model.sample_doc import sample_doc


def field_types(doc: Document) -> list[str]:
    out: list[str] = []
    for d in (doc.fields or {}).values():
        if d.kind == "builtin":
            spec_type = d.spec.type if d.spec is not None else "absent"
            out.append(f"builtin:{spec_type}")
        else:
            out.append("custom")
    return sorted(out)


@pytest.fixture(scope="module", autouse=True)
def _before_all() -> None:

    # The sample document always starts from pristine module-level state. pytest shares one
    # process: earlier files already called sample_doc() and its registries grew.
    # Reset exactly the module-level state documented in solidwriting/model/sample_doc.py.
    _sample_doc._next_id = 0
    _sample_doc._fld_n = 0
    _sample_doc._sdt_n = 0
    _sample_doc.fields.clear()
    _sample_doc.sdts.clear()
    _sample_doc.footnotes.clear()
    _sample_doc.endnotes.clear()
    _sample_doc.bookmarks.clear()
    _sample_doc.toc_items.clear()
    install_measure_host()


WANT: tuple[str, ...] = (
    "builtin:DATE",
    "builtin:DATE",
    "builtin:DATE",
    "builtin:IF",
    "builtin:PAGE",
    "builtin:PAGE",
    "builtin:PAGE",
    "builtin:PAGE",
    "builtin:PAGEREF",
    "builtin:REF",
)


def _equal_types(a: Iterable[str], b: Iterable[str]) -> bool:
    return list(a) == list(b)


# ---------------------------------------------------------------------------


def test_preserves_every_field_body_and_table_cells_across_export_import_idempotently() -> None:
    r"""
    "preserves every field (body + table cells) across export→import, idempotently"
    """
    orig = sample_doc()
    want = field_types(orig)
    # The showcase has 3×DATE, 4×PAGE, 1×IF (body inline, inside table cells, and
    # in the CJK/RTL section's bidi table cell + RTL field paragraph), plus a
    # REF/PAGEREF cross-reference pair pointing at the "sample" bookmark.
    assert _equal_types(want, WANT)

    r1 = run_import(run_export(orig, "docx").bytes).doc
    assert _equal_types(field_types(r1), want)  # nothing dropped on round-trip

    r2 = run_import(run_export(r1, "docx").bytes).doc
    assert _equal_types(field_types(r2), want)  # stable - no drift on repeated open/save
