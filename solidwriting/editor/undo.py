# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Undo manager - bounded stacks of op groups with their inverses."""

from __future__ import annotations

import sys
from dataclasses import dataclass, fields, is_dataclass

from solidwriting.editor.state import TransactionOrigin
from solidwriting.model.ops import Op
from solidwriting.model.position import DocSelection
from solidwriting.model.review_ops import ReviewOp

__all__ = [
    "COALESCE_MS",
    "UNDO_MAX_BYTES",
    "UNDO_MAX_STEPS",
    "UndoEntry",
    "UndoManager",
]

COALESCE_MS = 1000

#: Retained history bounds. The newest step is always kept even when that
#: single entry alone exceeds the memory budget or step limit.
UNDO_MAX_STEPS = 100
UNDO_MAX_BYTES = 128 * 1024 * 1024


def _estimate_size(value: object, seen: set[int]) -> int:
    """Approximate retained bytes of an undo graph, counting shared objects once."""
    if value is None or isinstance(value, (bool, int, float)):
        return sys.getsizeof(value)
    object_id = id(value)
    if object_id in seen:
        return 0
    seen.add(object_id)
    size = sys.getsizeof(value)
    if isinstance(value, (str, bytes, bytearray, memoryview)):
        return size
    if isinstance(value, (list, tuple, set, frozenset)):
        for item in value:
            size += _estimate_size(item, seen)
        return size
    if isinstance(value, dict):
        for key, item in value.items():
            size += _estimate_size(key, seen)
            size += _estimate_size(item, seen)
        return size
    if is_dataclass(value) and not isinstance(value, type):
        for field in fields(value):
            try:
                item = getattr(value, field.name)
            except AttributeError:
                continue
            size += _estimate_size(item, seen)
        return size
    instance_dict = getattr(value, "__dict__", None)
    if isinstance(instance_dict, dict):
        size += _estimate_size(instance_dict, seen)
        return size
    slots = getattr(type(value), "__slots__", ())
    if isinstance(slots, str):
        slots = (slots,)
    for slot in slots:
        if slot in {"__dict__", "__weakref__"}:
            continue
        try:
            item = getattr(value, slot)
        except AttributeError:
            continue
        size += _estimate_size(item, seen)
    return size


def _estimate_entry(entry: UndoEntry) -> int:
    return _estimate_size(entry, set())


@dataclass(slots=True)
class _UndoEntryState:
    entry: UndoEntry
    ops: tuple[Op, ...]
    inverse_ops: tuple[Op, ...]
    selection_after: DocSelection | None
    time: float
    review_ops: tuple[ReviewOp, ...] | None
    review_inverses: tuple[ReviewOp, ...] | None


@dataclass(slots=True)
class _UndoCheckpoint:
    undo_stack: tuple[UndoEntry, ...]
    redo_stack: tuple[UndoEntry, ...]
    undo_sizes: tuple[int, ...]
    redo_sizes: tuple[int, ...]
    undo_bytes_total: int
    run_inverses: tuple[Op, ...] | None
    run_review_inverses: tuple[ReviewOp, ...] | None
    last_state: _UndoEntryState | None


@dataclass(slots=True)
class UndoEntry:

    # Forward ops (for redo), in application order.
    ops: list[Op]
    # Inverse ops (for undo), already in reverse application order.
    inverse_ops: list[Op]
    selection_before: DocSelection | None
    selection_after: DocSelection | None
    origin: TransactionOrigin
    time: float
    # Review-layer forward ops this action also applied (suggest mode), in
    # application order - replayed on redo. Empty for plain text edits.
    review_ops: list[ReviewOp] | None = None
    # Review-layer inverses, in reverse application order - replayed on undo,
    # AFTER the text inverses (so anchors are valid when records are restored).
    review_inverses: list[ReviewOp] | None = None


class UndoManager:
    """
    Stacks of op groups with their inverses; while a typing run is open its
    accumulated inverses live in ``_run_inverses`` in application order (the
    O(n) buffer rationale is in the ``UndoManager`` module docstring).
    """

    def __init__(self) -> None:
        self._undo_stack: list[UndoEntry] = []
        self._redo_stack: list[UndoEntry] = []
        self._undo_sizes: list[int] = []
        self._redo_sizes: list[int] = []
        self._undo_bytes_total = 0
        # While a typing run coalesces, its accumulated inverses live here in
        # APPLICATION order, so each keystroke is an O(its own ops) append - the old
        # prepend-and-respread (`[...entry.inverseOps, ...last.inverseOps]`) copied
        # the whole run per keystroke, O(n²) array churn across a long burst. They
        # fold back into the entry, in the documented reverse-application order, the
        # moment the run closes (a non-coalescing record, or a pop).
        self._run_inverses: list[Op] | None = None
        self._run_review_inverses: list[ReviewOp] | None = None

    def _top_entry_size(self, entry: UndoEntry) -> int:
        return _estimate_size(
            (entry, self._run_inverses, self._run_review_inverses),
            set(),
        )

    def checkpoint(self) -> _UndoCheckpoint:
        """Capture enough state to undo one in-progress ``record`` call."""
        last = self._undo_stack[-1] if self._undo_stack else None
        last_state: _UndoEntryState | None = None
        if last is not None:
            last_state = _UndoEntryState(
                entry=last,
                ops=tuple(last.ops),
                inverse_ops=tuple(last.inverse_ops),
                selection_after=last.selection_after,
                time=last.time,
                review_ops=(
                    None if last.review_ops is None else tuple(last.review_ops)
                ),
                review_inverses=(
                    None
                    if last.review_inverses is None
                    else tuple(last.review_inverses)
                ),
            )
        return _UndoCheckpoint(
            undo_stack=tuple(self._undo_stack),
            redo_stack=tuple(self._redo_stack),
            undo_sizes=tuple(self._undo_sizes),
            redo_sizes=tuple(self._redo_sizes),
            undo_bytes_total=self._undo_bytes_total,
            run_inverses=(
                None if self._run_inverses is None else tuple(self._run_inverses)
            ),
            run_review_inverses=(
                None
                if self._run_review_inverses is None
                else tuple(self._run_review_inverses)
            ),
            last_state=last_state,
        )

    def restore(self, checkpoint: _UndoCheckpoint) -> None:
        """Restore a checkpoint captured by :meth:`checkpoint`."""
        self._undo_stack = list(checkpoint.undo_stack)
        self._redo_stack = list(checkpoint.redo_stack)
        self._undo_sizes = list(checkpoint.undo_sizes)
        self._redo_sizes = list(checkpoint.redo_sizes)
        self._undo_bytes_total = checkpoint.undo_bytes_total
        self._run_inverses = (
            None if checkpoint.run_inverses is None else list(checkpoint.run_inverses)
        )
        self._run_review_inverses = (
            None
            if checkpoint.run_review_inverses is None
            else list(checkpoint.run_review_inverses)
        )
        state = checkpoint.last_state
        if state is not None:
            state.entry.ops = list(state.ops)
            state.entry.inverse_ops = list(state.inverse_ops)
            state.entry.selection_after = state.selection_after
            state.entry.time = state.time
            state.entry.review_ops = (
                None if state.review_ops is None else list(state.review_ops)
            )
            state.entry.review_inverses = (
                None
                if state.review_inverses is None
                else list(state.review_inverses)
            )

    def _refresh_top_size(self) -> None:
        if not self._undo_stack or not self._undo_sizes:
            return
        new_size = _estimate_entry(self._undo_stack[-1])
        old_size = self._undo_sizes[-1]
        self._undo_sizes[-1] = new_size
        self._undo_bytes_total += new_size - old_size

    def _trim_undo_budget(self) -> None:
        step_limit = max(1, int(UNDO_MAX_STEPS))
        byte_limit = int(UNDO_MAX_BYTES)
        while self._undo_stack and (
            len(self._undo_stack) > step_limit
            or (self._undo_bytes_total > byte_limit and len(self._undo_stack) > 1)
        ):
            self._undo_stack.pop(0)
            removed = self._undo_sizes.pop(0) if self._undo_sizes else 0
            self._undo_bytes_total -= removed

    def close_run(self) -> None:
        """
        Fold an open typing run's accumulated inverses back onto its entry.
        """
        if self._run_inverses is None and self._run_review_inverses is None:
            return
        last = self._undo_stack[-1] if self._undo_stack else None
        if last is not None and self._run_inverses is not None:
            self._run_inverses.reverse()
            last.inverse_ops = self._run_inverses
        if last is not None and self._run_review_inverses is not None:
            self._run_review_inverses.reverse()
            last.review_inverses = self._run_review_inverses
        self._run_inverses = None
        self._run_review_inverses = None
        if last is not None:
            self._refresh_top_size()

    def record(self, entry: UndoEntry) -> None:
        """
        Coalescing rule (OOXML behavior): a "typing" entry folds into the
        previous entry when that entry is also "typing" and the gap is
        ``< COALESCE_MS``; anything else closes the open run and pushes a fresh
        entry. Recording always clears the redo stack first.
        """
        self._redo_stack.clear()
        self._redo_sizes.clear()
        last = self._undo_stack[-1] if self._undo_stack else None
        if (
            last is not None
            and last.origin == "typing"
            and entry.origin == "typing"
            and entry.time - last.time < COALESCE_MS
        ):
            last.ops.extend(entry.ops)
            # entry.inverseOps is reverse-ordered within the entry; the run buffer is
            # application-ordered, so append the entry's inverses reversed.
            if self._run_inverses is None:
                self._run_inverses = list(reversed(last.inverse_ops))
            self._run_inverses.extend(reversed(entry.inverse_ops))
            if entry.review_ops:
                if last.review_ops is None:
                    last.review_ops = []
                last.review_ops.extend(entry.review_ops)
            if entry.review_inverses:
                if self._run_review_inverses is None:
                    self._run_review_inverses = list(reversed(last.review_inverses or []))
                self._run_review_inverses.extend(reversed(entry.review_inverses))
            last.selection_after = entry.selection_after
            last.time = entry.time
            if self._undo_sizes:
                old_size = self._undo_sizes[-1]
                new_size = self._top_entry_size(last)
                self._undo_sizes[-1] = new_size
                self._undo_bytes_total += new_size - old_size
            self._trim_undo_budget()
            return
        self.close_run()
        self._undo_stack.append(entry)
        size = _estimate_entry(entry)
        self._undo_sizes.append(size)
        self._undo_bytes_total += size
        self._trim_undo_budget()

    def pop_undo(self) -> UndoEntry | None:
        self.close_run()  # the popped entry may be the still-open typing run
        if not self._undo_stack:
            return None
        entry = self._undo_stack.pop()
        size = self._undo_sizes.pop() if self._undo_sizes else 0
        self._undo_bytes_total -= size
        self._redo_stack.append(entry)
        self._redo_sizes.append(size)
        return entry

    def pop_redo(self) -> UndoEntry | None:
        """
        a record already cleared the redo stack, so no run can be open here)."""
        if not self._redo_stack:
            return None
        entry = self._redo_stack.pop()
        size = self._redo_sizes.pop() if self._redo_sizes else 0
        self._undo_stack.append(entry)
        self._undo_sizes.append(size)
        self._undo_bytes_total += size
        return entry

    @property
    def can_undo(self) -> bool:
        return bool(self._undo_stack)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo_stack)
