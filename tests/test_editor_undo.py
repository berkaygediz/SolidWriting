# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for ``solidwriting.editor.undo``."""

from __future__ import annotations

from solidwriting.editor.state import TransactionOrigin
from solidwriting.editor.undo import COALESCE_MS, UndoEntry, UndoManager
from solidwriting.model.ops import DeleteRangeOp
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.review_ops import RemoveSuggestionOp


def op(n: int) -> DeleteRangeOp:
    """A recognizable placeholder op: ``deleteRange`` p0 ``[n, n+1)``."""
    return DeleteRangeOp(block_id="p0", start=n, end=n + 1)


def rop(n: int) -> RemoveSuggestionOp:
    """A recognizable placeholder review op: ``removeSuggestion`` ``s<n>``."""
    return RemoveSuggestionOp(id=f"s{n}")


def caret_sel(offset: int) -> DocSelection:
    """A collapsed caret selection at ``p0:offset`` (UTF-16 model units)."""
    pos = DocPosition(block_id="p0", offset=offset)
    return DocSelection(anchor=pos, focus=pos)


def entry(
    ops: list[DeleteRangeOp],
    inverse_ops: list[DeleteRangeOp],
    *,
    origin: TransactionOrigin = "typing",
    time: float = 0.0,
    selection_after: DocSelection | None = None,
    review_ops: list[RemoveSuggestionOp] | None = None,
    review_inverses: list[RemoveSuggestionOp] | None = None,
) -> UndoEntry:
    """Build an ``UndoEntry`` the way ``commit_core`` does."""
    return UndoEntry(
        ops=list(ops),
        inverse_ops=list(inverse_ops),
        selection_before=None,
        selection_after=selection_after,
        origin=origin,
        time=time,
        review_ops=list(review_ops) if review_ops else None,
        review_inverses=list(review_inverses) if review_inverses else None,
    )


# ---------------------------------------------------------------------------


def test_coalesce_window_constant_matches_the_reference() -> None:
    assert COALESCE_MS == 1000


def test_typing_entries_within_one_second_coalesce_into_one_undo_step() -> None:
    """
    a typing entry into the previous typing entry (ops concatenated, latest
    selectionAfter/time win); the run's inverses move to the open-run buffer."""
    mgr = UndoManager()
    first = entry([op(1)], [op(10)], time=1000.0, selection_after=caret_sel(1))
    second = entry([op(2)], [op(11)], time=1999.0, selection_after=caret_sel(2))
    mgr.record(first)
    mgr.record(second)
    assert mgr.can_undo
    assert len(mgr._undo_stack) == 1
    top = mgr._undo_stack[0]
    assert top is first  
    assert top.ops == [op(1), op(2)]  # forward ops in application order
    assert top.selection_after == caret_sel(2)  # latest keystroke's selectionAfter
    assert top.time == 1999.0  # window restarts from the latest keystroke
    assert top.inverse_ops == [op(10)]  # entry inverses untouched while the run is open
    assert mgr._run_inverses == [op(10), op(11)]  # …the run buffer holds the fold


def test_coalesce_breaks_at_exactly_one_second() -> None:
    """
    closes the run (``closeRun``) and pushes a fresh entry."""
    mgr = UndoManager()
    mgr.record(entry([op(1)], [op(10)], time=0.0))
    mgr.record(entry([op(2)], [op(11)], time=1000.0))
    assert len(mgr._undo_stack) == 2
    assert mgr._run_inverses is None  # the run folded on the non-coalescing record
    assert mgr._run_review_inverses is None


def test_coalesce_window_measures_from_the_latest_keystroke_not_the_run_start() -> None:
    """
    can exceed COALESCE_MS end-to-end as long as no single gap reaches it."""
    mgr = UndoManager()
    mgr.record(entry([op(1)], [op(10)], time=0.0))
    mgr.record(entry([op(2)], [op(11)], time=999.0))  # 999ms gap → folds
    mgr.record(entry([op(3)], [op(12)], time=1998.0))  # 1998-999 = 999ms → folds
    assert len(mgr._undo_stack) == 1
    mgr.record(entry([op(4)], [op(13)], time=2998.0))  # 2998-1998 = 1000ms → breaks
    assert len(mgr._undo_stack) == 2


def test_incoming_non_typing_origin_breaks_the_run() -> None:
    """
    "broken by a >1s pause or any non-typing transaction")."""
    mgr = UndoManager()
    mgr.record(entry([op(1)], [op(10)], time=0.0))
    mgr.record(entry([op(2)], [op(11)], origin="command", time=500.0))
    assert len(mgr._undo_stack) == 2
    assert mgr._run_inverses is None  # closed before the push


def test_previous_non_typing_entry_breaks_the_run() -> None:
    mgr = UndoManager()
    mgr.record(entry([op(1)], [op(10)], origin="command", time=0.0))
    mgr.record(entry([op(2)], [op(11)], time=500.0))  # typing, but last was command
    assert len(mgr._undo_stack) == 2


def test_consecutive_non_typing_entries_never_coalesce() -> None:
    mgr = UndoManager()
    mgr.record(entry([op(1)], [op(10)], origin="command", time=0.0))
    mgr.record(entry([op(2)], [op(11)], origin="command", time=1.0))
    assert len(mgr._undo_stack) == 2


def test_record_clears_the_redo_stack() -> None:
    """
    any new entry (coalescing or not) wipes the redo history."""
    mgr = UndoManager()
    mgr.record(entry([op(1)], [op(10)], time=0.0))  # typing, pushed
    mgr.record(entry([op(2)], [op(11)], origin="command", time=50.0))  # breaks the run
    assert mgr.pop_undo() is not None  # redo = [command entry], undo = [typing entry]
    assert mgr.can_redo
    # A record that WOULD coalesce into the still-open typing entry still has to

    # the coalesce branch.
    mgr.record(entry([op(3)], [op(12)], time=60.0))
    assert not mgr.can_redo
    assert len(mgr._undo_stack) == 1  # …and it did coalesce
    assert mgr.can_undo


# ---------------------------------------------------------------------------


def test_pop_undo_folds_the_open_run_in_reverse_application_order() -> None:
    """
    (application order) reverses back into the entry's REVERSE-application
    order, i.e. entry.inverse_ops = latest-entry inverses + … + first-entry
    inverses, each entry's own order preserved."""
    mgr = UndoManager()
    first = entry([op(1), op(2)], [op(10), op(11)], time=0.0, selection_after=caret_sel(2))
    second = entry([op(3)], [op(12), op(13)], time=100.0, selection_after=caret_sel(3))
    mgr.record(first)
    mgr.record(second)
    popped = mgr.pop_undo()
    assert popped is first
    assert popped is not None
    assert popped.ops == [op(1), op(2), op(3)]  # forward ops, application order
    # fold = reverse(reversed(first) + reversed(second)) = second + first
    assert popped.inverse_ops == [op(12), op(13), op(10), op(11)]
    assert popped.selection_after == caret_sel(3)  # selectionAfter tracked the run
    assert mgr._run_inverses is None  # buffers die with the fold
    assert mgr.can_redo
    assert not mgr.can_undo


def test_a_non_coalescing_record_closes_and_folds_the_open_run() -> None:
    """
    pushing, so the run entry on the stack gets its accumulated inverses back."""
    mgr = UndoManager()
    first = entry([op(1)], [op(10), op(11)], time=0.0)
    second = entry([op(2)], [op(12), op(13)], time=100.0)
    third = entry([op(3)], [op(14)], origin="command", time=200.0)
    mgr.record(first)
    mgr.record(second)
    mgr.record(third)
    assert mgr._run_inverses is None
    assert mgr._undo_stack[-1] is third
    assert first.inverse_ops == [op(12), op(13), op(10), op(11)]  # folded in place


def test_close_run_without_an_open_run_is_a_no_op() -> None:
    mgr = UndoManager()
    single = entry([op(1)], [op(10)], time=0.0)
    mgr.record(single)
    mgr.close_run()
    mgr.close_run()
    assert single.inverse_ops == [op(10)]  # untouched
    assert len(mgr._undo_stack) == 1


def test_pop_undo_and_pop_redo_move_entries_between_stacks() -> None:
    """
    undo; canUndo/canRedo mirror the stack lengths."""
    mgr = UndoManager()
    e = entry([op(1)], [op(10)], origin="command", time=0.0)
    mgr.record(e)
    assert mgr.can_undo and not mgr.can_redo
    popped = mgr.pop_undo()
    assert popped is e
    assert not mgr.can_undo and mgr.can_redo
    restored = mgr.pop_redo()
    assert restored is e
    assert mgr.can_undo and not mgr.can_redo


def test_empty_stacks_pop_to_none() -> None:
    mgr = UndoManager()
    assert mgr.pop_undo() is None
    assert mgr.pop_redo() is None
    assert not mgr.can_undo
    assert not mgr.can_redo


# ---------------------------------------------------------------------------


def test_review_ops_merge_in_application_order_and_review_inverses_fold_after_text() -> None:
    """
    order (replayed on redo); ``reviewInverses`` ride the run buffer and fold
    back in REVERSE application order (replayed on undo, AFTER the text
    inverses - so anchors are valid when records are restored)."""
    mgr = UndoManager()
    first = entry(
        [op(1)],
        [op(10)],
        time=0.0,
        review_ops=[rop(1), rop(2)],
        review_inverses=[rop(11), rop(12)],
    )
    second = entry(
        [op(2)],
        [op(20)],
        time=100.0,
        review_ops=[rop(3)],
        review_inverses=[rop(13), rop(14)],
    )
    mgr.record(first)
    mgr.record(second)
    # Forward review ops merge straight onto the entry, application order.
    assert first.review_ops == [rop(1), rop(2), rop(3)]
    # Inverses ride the run buffer (application order) while the run is open…
    assert mgr._run_review_inverses == [rop(12), rop(11), rop(14), rop(13)]
    popped = mgr.pop_undo()
    assert popped is first
    assert popped is not None
    # …then fold: reverse(buffer) = second's inverses + first's inverses,
    # each entry's reverse-application order preserved - same rule as text.
    assert popped.review_inverses == [rop(13), rop(14), rop(11), rop(12)]
    # The text inverses coexist on the same entry for the undo-time replay order.
    assert popped.inverse_ops == [op(20), op(10)]
    assert popped.review_ops == [rop(1), rop(2), rop(3)]  # survives for redo
    assert mgr._run_review_inverses is None
