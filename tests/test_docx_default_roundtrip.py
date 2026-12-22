# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Round-trip stability: saving and reopening the sample document is a fixed point.

doc0 = sample document           the in-memory default
  doc1 = import(export(doc0))    opened once
  doc2 = import(export(doc1))    opened, saved, opened again

The meaningful "no losses on open→save→open" property is that doc1 is a FIXED
POINT: doc2 must equal doc1 (a stable save never mutates the document). We also
pin a structural fingerprint so a regression that drops/duplicates content is
caught with a legible diff rather than a giant object mismatch.

No Qt, no I/O."""

from __future__ import annotations

import base64
import dataclasses
import json
import math
from collections.abc import Iterator
from datetime import datetime
from typing import Any

import pytest

import solidwriting.model.sample_doc as sample_doc_module
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import RunImportOpts
from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.export_pipeline import run_export
from solidwriting.model.document import Block, Document
from solidwriting.model.missing import MISSING
from solidwriting.model.sample_doc import sample_doc

MEDIA_OPTS = RunImportOpts(collect_media_bytes=True)


class _FrozenDateTime(datetime):
    """Frozen to 2026-07-30: the date the suite's ``chars: 25275`` pin was
    authored with ("July 30, 2026", 13 chars)."""

    @classmethod
    def now(cls, tz: Any = None) -> datetime:
        return cls(2026, 7, 30, 9, 0, 0)


def _fetch_bytes(src: str) -> bytes:
    """Fetch bytes."""
    header, sep, payload = src.partition(",")
    if not src.startswith("data:") or not sep or ";base64" not in header:
        raise ValueError(f"unsupported image src scheme: {src.split(',')[0]!r}")
    return base64.b64decode(payload)


def resolve_images(doc: Document) -> dict[str, bytes]:
    srcs: set[str] = set()

    def walk(blocks: tuple[Block, ...] | None) -> None:
        if not blocks:
            return
        for b in blocks:
            if b.kind == "image":
                srcs.add(b.src)
            elif b.kind == "table":
                for r in b.rows:
                    for c in r.cells:
                        walk(c.blocks)
            elif b.kind == "paragraph" and b.style.section_break is not None:
                p = b.style.section_break.props
                walk(p.header)
                walk(p.footer)
                walk(p.header_first)
                walk(p.header_even)
                walk(p.footer_first)
                walk(p.footer_even)

    walk(doc.blocks)
    s = doc.section
    walk(s.header)
    walk(s.footer)
    walk(s.header_first)
    walk(s.header_even)
    walk(s.footer_first)
    walk(s.footer_even)

    out: dict[str, bytes] = {}
    for src in srcs:
        try:
            out[src] = _fetch_bytes(src)
        except Exception:  # noqa: BLE001
            continue
    return out


def import_with_media(data: bytes) -> tuple[Document, dict[str, bytes]]:
    """Import ``data`` and return the doc plus the bytes behind each of its image srcs."""
    result = run_import(data, None, MEDIA_OPTS)
    return result.doc, {m.src: m.bytes for m in result.media}


def _jsonish(v: Any) -> Any:
    """Flatten a dataclass to its JSON form, with tuples becoming arrays.

    The helper mirrors two JSON encoding rules:

    * keys whose value is ``None`` are SKIPPED - that is the tri-state
      ``MISSING`` sentinel (README contract #2) and, for ordinary optional
      fields, Python ``None`` (the "absent" value);
    * non-finite floats serialize as JSON null."""
    if v is MISSING or v is None:
        return None
    if dataclasses.is_dataclass(v) and not isinstance(v, type):
        out: dict[str, Any] = {}
        for f in dataclasses.fields(v):
            val = getattr(v, f.name)
            if val is MISSING or val is None:
                continue
            if f.name in ("src", "media_id") and isinstance(val, str):
                out[f.name] = f"<{f.name}>"
            else:
                out[f.name] = _jsonish(val)
        return out
    if isinstance(v, (list, tuple)):
        return [_jsonish(x) for x in v]
    if isinstance(v, dict):
        return {
            k: _jsonish(x) for k, x in v.items() if x is not MISSING and x is not None
        }
    if isinstance(v, bool) or isinstance(v, str):
        return v
    if isinstance(v, float):
        if math.isnan(v) or math.isinf(v):
            return None
        return int(v) if v.is_integer() else v
    if isinstance(v, int):
        return v
    raise TypeError(f"normalize: unsupported value {type(v).__name__}")


def normalize(v: Any) -> Any:
    # Image `src` (fresh session-image/synthetic URL per import) and any media_id are volatile
    # by construction; blank them before the deep compare so only real content drift
    # registers.
    return json.loads(json.dumps(_jsonish(v), ensure_ascii=False, allow_nan=False))


def fingerprint(doc: Document) -> dict[str, int]:
    paras = 0
    runs = 0
    tables = 0
    cells = 0
    images = 0
    chars = 0
    section_breaks = 0
    equations = 0
    shapes = 0

    def walk(blocks: tuple[Block, ...] | None) -> None:
        nonlocal paras, runs, tables, cells, images, chars, section_breaks
        nonlocal equations, shapes
        if not blocks:
            return
        for b in blocks:
            if b.kind == "paragraph":
                paras += 1
                if b.style.section_break is not None:
                    section_breaks += 1
                    p = b.style.section_break.props
                    walk(p.header)
                    walk(p.footer)
                    walk(p.header_first)
                    walk(p.header_even)
                    walk(p.footer_first)
                    walk(p.footer_even)
                for r in b.runs:
                    runs += 1
                    chars += len(r.text)
            elif b.kind == "table":
                tables += 1
                for r in b.rows:
                    for c in r.cells:
                        cells += 1
                        walk(c.blocks)
            elif b.kind == "image":
                images += 1
            elif b.kind == "equation":
                equations += 1
            elif b.kind == "shape":
                shapes += 1
                walk(None if b.text is None else b.text.blocks)
                if b.group is not None:
                    for c in b.group.children:
                        walk((c.shape,))

    walk(doc.blocks)
    return {
        "paras": paras,
        "runs": runs,
        "tables": tables,
        "cells": cells,
        "images": images,
        "chars": chars,
        "sectionBreaks": section_breaks,
        "equations": equations,
        "shapes": shapes,
        "footnotes": len(doc.footnotes or {}),
        "endnotes": len(doc.endnotes or {}),
        "fields": len(doc.fields or {}),
        "sdts": len(doc.sdts or {}),
        "bookmarks": len(doc.bookmarks or {}),
    }


def _value_type(v: Any) -> str:
    if v is None:
        return "none"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, (int, float)):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, (dict, list)):
        return "object"
    return "other"


def _strict_equals(a: Any, b: Any) -> bool:
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    if isinstance(a, (dict, list)) or isinstance(b, (dict, list)):
        return False  # Object identity: two model copies are never strictly equal
    if a is None or b is None:
        return a is None and b is None
    return type(a) is type(b) and a == b


def _stringify(v: Any) -> str:
    if isinstance(v, float) and v.is_integer():
        v = int(v)  # Integer-valued numbers print without a trailing .0
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))


def diff_paths(
    a: Any,
    b: Any,
    path: str = "",
    out: list[str] | None = None,
    limit: int = 80,
) -> list[str]:
    if out is None:
        out = []
    if len(out) >= limit or _strict_equals(a, b):
        return out
    ta = _value_type(a)
    if ta != _value_type(b) or a is None or b is None or ta != "object":
        out.append(f"{path or '(root)'}: {_stringify(a)} → {_stringify(b)}")
        return out
    if isinstance(a, list) or isinstance(b, list):
        aa = a if isinstance(a, list) else []
        bb = b if isinstance(b, list) else []
        if len(aa) != len(bb):
            out.append(f"{path}.length: {len(aa)} → {len(bb)}")
        for i in range(max(len(aa), len(bb))):
            if len(out) >= limit:
                break
            diff_paths(aa[i], bb[i], f"{path}[{i}]", out, limit)
        return out
    ao: dict[str, Any] = a
    bo: dict[str, Any] = b
    for k in dict.fromkeys([*ao, *bo]):
        if len(out) >= limit:
            break
        diff_paths(ao.get(k), bo.get(k), f"{path}.{k}" if path else k, out, limit)
    return out


@pytest.fixture(scope="module", autouse=True)
def _before_all() -> None:
    install_measure_host()


@pytest.fixture(scope="module", autouse=True)
def _frozen_sample_doc_clock() -> Iterator[None]:
    original = sample_doc_module.datetime
    sample_doc_module.datetime = _FrozenDateTime
    try:
        yield
    finally:
        sample_doc_module.datetime = original




def test_is_a_stable_fixed_point_across_open_save_open_doc1_equals_doc2() -> None:
    r"""Is a stable fixed point across open save open doc1 equals doc2."""
    doc0 = sample_doc()
    doc1, images1 = import_with_media(run_export(doc0, "docx", resolve_images(doc0)).bytes)
    doc2, _ = import_with_media(run_export(doc1, "docx", images1).bytes)

    fp1 = fingerprint(doc1)
    fp2 = fingerprint(doc2)
    assert fp2 == fp1  # no content dropped/duplicated on the second save

    paths = diff_paths(normalize(doc1), normalize(doc2))
    assert paths == []  # byte-for-byte stable model - no silent drift


def test_first_export_preserves_the_document_structural_census() -> None:
    """first export preserves the document's structural census"""
    # Pins the shape of the default doc after one round-trip. Benign, EXPECTED
    # normalizations vs the in-memory model: adjacent same-style runs coalesce
    # (fewer runs, identical char count), and the TOC's implicit PAGEREF anchor
    # bookmarks materialize. If these numbers change, confirm the cause is a
    # deliberate change to the sample document or the pipeline before updating them.
    doc0 = sample_doc()
    doc1 = run_import(run_export(doc0, "docx", resolve_images(doc0)).bytes).doc
    assert fingerprint(doc1) == {
        "paras": 339,
        "runs": 508,
        "tables": 11,
        "cells": 203,
        "images": 5,
        "chars": 25275,
        "sectionBreaks": 2,
        "equations": 5,
        "shapes": 34,
        "footnotes": 1,
        "endnotes": 1,
        "fields": 10,
        "sdts": 13,
        "bookmarks": 16,
    }
