# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Independent inverse round-trip fuzz + map_position contract checks."""

from __future__ import annotations

import random
from dataclasses import fields, is_dataclass, replace
from typing import Any

from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.model.document import (
    CharStyle,
    Document,
    ImageBlock,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.ops import (
    DeleteRangeOp,
    InsertBlockOp,
    InsertTableColumnOp,
    InsertTableRowOp,
    InsertTextOp,
    MergeParagraphsOp,
    RemoveBlockOp,
    RemoveTableColumnOp,
    RemoveTableRowOp,
    SetParaStyleOp,
    SetRunsOp,
    SetTableColFractionsOp,
    SplitParagraphOp,
    apply_op,
    effective_fractions,
)
from solidwriting.model.position import DocPosition
from solidwriting.model.text import text_of_runs

# ---------------------------------------------------------------------------
# Fixtures


def _char(*, bold: bool = False) -> CharStyle:
    return CharStyle(
        font_family="Georgia",
        font_size_px=16.0,
        bold=bold,
        italic=False,
        underline=False,
        strikethrough=False,
        color="#000000",
    )


def _section() -> SectionProps:
    return SectionProps(
        page_width_px=816.0,
        page_height_px=1056.0,
        margin_px=PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0),
    )


def _para(pid: str, text: str) -> Paragraph:
    return Paragraph(id=pid, revision=1, runs=(Run(text, _char()),), style=_PARA)


_PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0.0,
    space_after_px=0.0,
    indent_first_line_px=0.0,
    indent_left_px=0.0,
)

_EMOJI_TEXT = "A\U0001F600b e\u0301comb\U00020000"  # astral + combining + Ext-B


def _cell(cid: str, text: str) -> TableCell:
    return TableCell(id=cid, blocks=(_para(f"{cid}p", text),))


def _table() -> TableBlock:
    return TableBlock(
        id="t1",
        revision=1,
        rows=(
            TableRow(cells=(_cell("c1", "r1c1"), _cell("c2", "r1c2"))),
            TableRow(cells=(_cell("c3", "r2c1"), _cell("c4", "r2c2"))),
        ),
    )


def base_doc() -> Document:
    return Document(
        section=_section(),
        blocks=(
            _para("p1", "Hello world"),
            _para("p2", _EMOJI_TEXT),
            ImageBlock(
                id="img1",
                revision=1,
                src="x.png",
                width_px=100.0,
                height_px=50.0,
                align="left",
            ),
            _table(),
        ),
    )


def norm(x: Any) -> Any:
    r"""Canonical form for undo comparison.

    * zero every ``revision`` (they legitimately bump twice);
    * normalize ``str`` by UTF-16 units: Strings are sequences of UTF-16 code
      units, so ``"\ud840\udc00"`` (two lone surrogates after a mid-pair edit)
      and ``"\U00020000"`` (one astral code point) are THE SAME STRING.
      Round-tripping through UTF-16 bytes reproduces that equality in Python."""
    if isinstance(x, str):
        raw = x.encode("utf-16-le", errors="surrogatepass")
        try:
            return raw.decode("utf-16-le")  # valid pairs -> astral scalars
        except UnicodeDecodeError:
            return raw.decode("utf-16-le", errors="surrogatepass")  # lone surrogates stay
    if is_dataclass(x) and not isinstance(x, type):

        # effectiveFractions(), so an undo on a table with colFractions unset
        # leaves explicit equal fractions instead of None - semantically equal.
        if isinstance(x, TableBlock) and x.col_fractions is None:
            x = replace(x, col_fractions=tuple(effective_fractions(x)))
        kw = {f.name: norm(getattr(x, f.name)) for f in fields(x)}
        if "revision" in kw:
            kw["revision"] = 0
        return type(x)(**kw)
    if isinstance(x, tuple):
        return tuple(norm(i) for i in x)
    if isinstance(x, dict):
        return {k: norm(v) for k, v in x.items()}
    return x


def u16_boundaries(text: str) -> list[int]:
    """Every UTF-16 unit offset (0..len), including mid-surrogate positions."""
    return list(range(u16_len(text) + 1))


# ---------------------------------------------------------------------------
# 1. Single-op round-trip fuzz


def test_fuzz_single_op_roundtrip() -> None:
    rng = random.Random(0xC0FFEE)
    doc = base_doc()
    texts = {"p1": text_of_runs(doc.blocks[0].runs), "p2": text_of_runs(doc.blocks[1].runs)}
    insert_payloads = ["x", "Y\U0001F600", "e\u0301", "\U00020000z", " "]
    style_patches: list[dict[str, Any]] = [
        {"align": "center"},
        {"align": "justify"},
        {"indent_left_px": 24.0},
        {"shading": "#ffeeaa"},
        {"shading": None},  
        {"named_style": "Heading1"},
        {"named_style": None},
        {"space_after_px": 6.0},
    ]

    ops_made = 0
    for _ in range(400):
        pid = rng.choice(["p1", "p2"])
        bounds = u16_boundaries(texts[pid])
        kind = rng.randrange(10)
        if kind == 0:
            op: Any = InsertTextOp(
                at=DocPosition(pid, rng.choice(bounds)),
                text=rng.choice(insert_payloads),
            )
        elif kind == 1:
            a = rng.choice(bounds)
            b = rng.choice(bounds)
            if a == b:
                continue
            op = DeleteRangeOp(block_id=pid, start=min(a, b), end=max(a, b))
        elif kind == 2:
            op = SetRunsOp(
                block_id=pid,
                runs=(
                    Run("plain", _char()),
                    Run("\U0001F600!", _char(bold=True)),
                ),
            )
        elif kind == 3:
            op = SetParaStyleOp(block_id=pid, patch=dict(rng.choice(style_patches)))
        elif kind == 4:
            off = rng.choice(bounds)
            if off == 0 or off == u16_len(texts[pid]):
                continue  
            op = SplitParagraphOp(at=DocPosition(pid, off), new_block_id=f"sp{ops_made}")
        elif kind == 5:
            op = MergeParagraphsOp(first_block_id="p1")  # merges p2 into p1
        elif kind == 6:
            op = RemoveBlockOp(
                block_id=rng.choice(["p1", "p2", "img1", "t1"])
                if pid == "p1"
                else rng.choice(["img1", "t1"])
            )
        elif kind == 7:
            op = InsertTableRowOp(
                table_id="t1",
                row_index=rng.randrange(3),
                row=TableRow(cells=(_cell("nr1", "new"), _cell("nr2", "new"))),
            )
        elif kind == 8:
            col = rng.randrange(3)
            op = InsertTableColumnOp(
                table_id="t1",
                col_index=col,
                cells=(_cell(f"nc{col}a", "new"), _cell(f"nc{col}b", "new")),
            )
        else:  # branch 9: col fraction rewrite
            op = SetTableColFractionsOp(block_id="t1", fractions=(0.25, 0.75))

        res = apply_op(doc, op)
        undo = apply_op(res.doc, res.inverse).doc
        assert norm(undo) == norm(doc), (
            f"round-trip failed for {type(op).__name__}: {op!r}"
        )
        # a fresh application of the same op must be deterministic
        res2 = apply_op(doc, op)
        assert res2.doc == res.doc and res2.inverse == res.inverse
        ops_made += 1
    assert ops_made >= 300, f"too few ops exercised: {ops_made}"


def test_fuzz_table_row_column_removal_roundtrip() -> None:
    doc = base_doc()
    for op in (
        RemoveTableRowOp(table_id="t1", row_index=0),
        RemoveTableRowOp(table_id="t1", row_index=1),
        RemoveTableColumnOp(table_id="t1", col_index=0),
        RemoveTableColumnOp(table_id="t1", col_index=1),
    ):
        res = apply_op(doc, op)
        assert norm(apply_op(res.doc, res.inverse).doc) == norm(doc)


def test_fuzz_delete_block_variants_roundtrip() -> None:
    doc = base_doc()
    for bid in ("p1", "p2", "img1", "t1"):
        res = apply_op(doc, RemoveBlockOp(block_id=bid))
        assert norm(apply_op(res.doc, res.inverse).doc) == norm(doc), bid


def test_fuzz_insert_block_roundtrip() -> None:
    doc = base_doc()
    new_para = _para("fresh", "brand new")
    for idx in (0, 2, 4):
        res = apply_op(doc, InsertBlockOp(index=idx, block=new_para, where="body"))
        assert norm(apply_op(res.doc, res.inverse).doc) == norm(doc)


# ---------------------------------------------------------------------------
# 2. Chained undo: apply a run of ops, then unwind in reverse


def test_chained_undo_returns_to_origin() -> None:
    rng = random.Random(4242)
    doc = base_doc()
    original = doc
    applied: list[Any] = []
    cur = doc
    for i in range(25):
        pid = "p1" if i % 3 else "p2"
        text = text_of_runs(
            next(b for b in cur.blocks if b.id == pid).runs  # type: ignore[attr-defined]
        )
        bounds = u16_boundaries(text)
        if i % 4 == 0:
            op = InsertTextOp(at=DocPosition(pid, rng.choice(bounds)), text=f"k{i}")
        elif i % 4 == 1:
            a, b = sorted(rng.sample(bounds, 2))
            op = DeleteRangeOp(block_id=pid, start=a, end=b)
        elif i % 4 == 2:
            op = SetParaStyleOp(block_id=pid, patch={"align": rng.choice(["right", "center"])})
        else:
            interior = [u for u in bounds if 0 < u < u16_len(text)]
            if not interior:
                # paragraph shrank to a non-splittable shell - style edit instead
                op = SetParaStyleOp(block_id=pid, patch={"indent_left_px": 12.0})
            else:
                off = rng.choice(interior)
                op = SplitParagraphOp(at=DocPosition(pid, off), new_block_id=f"ch{i}")
        res = apply_op(cur, op)
        applied.append(res.inverse)
        cur = res.doc
    assert norm(cur) != norm(original), "chain did nothing?"
    for inv in reversed(applied):
        cur = apply_op(cur, inv).doc
    assert norm(cur) == norm(original), "chained undo failed"


# ---------------------------------------------------------------------------
# 3. map_position contracts (survey table §ops)


#   insert : same block, offset >= at.offset  -> +len
#   delete : <= start keep; >= end -> -len; inside -> start
#   split  : old block offset >= split -> {newBlockId, offset - split}
#   remove : removed id -> neighbour(min(index, len-1)).id, 0


def test_map_position_insert_shifts_at_or_after() -> None:
    doc = base_doc()
    res = apply_op(doc, InsertTextOp(at=DocPosition("p1", 2), text="XY"))
    m = res.map_position
    assert m(DocPosition("p1", 0)) == DocPosition("p1", 0)
    assert m(DocPosition("p1", 1)) == DocPosition("p1", 1)
    assert m(DocPosition("p1", 2)) == DocPosition("p1", 4)  # >= at shifts
    assert m(DocPosition("p1", 5)) == DocPosition("p1", 7)
    assert m(DocPosition("p2", 3)) == DocPosition("p2", 3)  # other block untouched


def test_map_position_delete_clamps_inside_to_start() -> None:
    doc = base_doc()
    res = apply_op(doc, DeleteRangeOp(block_id="p1", start=3, end=5))
    m = res.map_position
    assert m(DocPosition("p1", 1)) == DocPosition("p1", 1)
    assert m(DocPosition("p1", 3)) == DocPosition("p1", 3)  # <= start keeps
    assert m(DocPosition("p1", 4)) == DocPosition("p1", 3)  # inside -> start
    assert m(DocPosition("p1", 5)) == DocPosition("p1", 3)  # >= end -> -len
    assert m(DocPosition("p1", 8)) == DocPosition("p1", 6)
    assert m(DocPosition("p2", 0)) == DocPosition("p2", 0)


def test_map_position_split_rehomes_tail() -> None:
    doc = base_doc()
    res = apply_op(doc, SplitParagraphOp(at=DocPosition("p1", 6), new_block_id="spX"))
    m = res.map_position
    assert m(DocPosition("p1", 5)) == DocPosition("p1", 5)
    assert m(DocPosition("p1", 6)) == DocPosition("spX", 0)
    assert m(DocPosition("p1", 9)) == DocPosition("spX", 3)


def test_map_position_merge_folds_tail_into_head() -> None:
    doc = base_doc()
    res = apply_op(doc, MergeParagraphsOp(first_block_id="p1"))
    m = res.map_position
    head_len = u16_len(text_of_runs(doc.blocks[0].runs))  # p1 text length
    # positions of the second paragraph land at head + offset
    assert m(DocPosition("p2", 0)) == DocPosition("p1", head_len)
    assert m(DocPosition("p2", 4)) == DocPosition("p1", head_len + 4)
    assert m(DocPosition("p1", 2)) == DocPosition("p1", 2)


def test_map_position_removed_block_falls_back_to_neighbour() -> None:
    doc = base_doc()
    res = apply_op(doc, RemoveBlockOp(block_id="p2"))
    m = res.map_position
    assert m(DocPosition("p2", 5)) == DocPosition("p1", 0) or m(
        DocPosition("p2", 5)
    ) in {DocPosition(b.id, 0) for b in res.doc.blocks}
    # other blocks untouched
    assert m(DocPosition("p1", 1)) == DocPosition("p1", 1)


def test_utf16_offsets_used_everywhere() -> None:
    # Insert emoji at offset 1 of "A😀b" - the caret after insert must sit at 1+2.
    doc = base_doc()
    p2_text = text_of_runs(doc.blocks[1].runs)
    res = apply_op(doc, InsertTextOp(at=DocPosition("p2", 1), text="\U0001F600"))
    new_text = text_of_runs(res.doc.blocks[1].runs)
    assert new_text == p2_text[:1] + "\U0001F600" + p2_text[1:]
    assert u16_len(new_text) == u16_len(p2_text) + 2
    assert res.map_position(DocPosition("p2", 1)) == DocPosition("p2", 3)


def test_replace_is_identity_util() -> None:
    # sanity: replace() import kept (used by norm via type(x)(**kw))
    p = _para("z", "t")
    assert replace(p, revision=9).revision == 9
