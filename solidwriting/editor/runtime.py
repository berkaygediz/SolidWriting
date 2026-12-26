# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The editor runtime: command dispatch, seams, and undo integration."""

from __future__ import annotations

import gc
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Final, Literal, cast

from solidwriting.editor.commands import toggle_char_style
from solidwriting.editor.intercept import intercept
from solidwriting.editor.state import (
    CellSelection,
    Command,
    EditMode,
    EditorState,
    Transaction,
)
from solidwriting.editor.undo import UndoEntry, UndoManager
from solidwriting.layout.geometry import Rect
from solidwriting.model.change import Change, ChangeOrigin, UserInfo, color_for_id
from solidwriting.model.document import BookmarkRange, Document, Paragraph
from solidwriting.model.ids import current_site_id, fresh_id
from solidwriting.model.ops import (
    IDENTITY_POSITION_MAP,
    Op,
    RemoveBlockOp,
    SetBookmarkOp,
    SplitParagraphOp,
    affected_blocks_of,
    apply_op,
)
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.review_model import (
    Comment,
    CommentThread,
    Fragment,
    ReviewAnchor,
    ReviewLayer,
    empty_review,
)
from solidwriting.model.review_ops import (
    AddCommentOp,
    AddThreadOp,
    RemoveThreadOp,
    ReviewOp,
    ReviewOpEnvelope,
    SetThreadStatusOp,
    apply_review_op,
)
from solidwriting.model.review_rebase import (
    MapPosition,
    gc_structural_review_layer,
    rebase_review,
)
from solidwriting.model.review_resolve import Resolution
from solidwriting.model.text import _replace_bookmarks_with_indexes, block_by_id, style_at_runs

__all__ = [
    "ChangeRecorder",
    "ChangeSink",
    "EditorRuntime",
    "RemotePeer",
    "RuntimeSeams",
]

ChangeSink = Callable[[Change], None]


def _noop(*_args: Any, **_kwargs: Any) -> None:
    """Default seam body - accept any call, do nothing, return None.
    ``None`` is also a valid value for the seams that return something
    (``caret_rect``, ``ordered_selection_range``), so one function backs them all."""
    return None


def _now_ms() -> int:
    """Default clock seam - milliseconds since the epoch."""
    return int(time.time() * 1000)


#: Batches at or above this size relax the cyclic-GC thresholds for the loop.
#: apply_op rebuilds the whole Document per op, so a select-all delete (18.6k
#: ops) churns hundreds of thousands of objects; under the tuned typing
#: thresholds (2000, 10, 4096) each gen-0 collection promoted into gen-1/2
#: scans of the ~500MB heap - 137s of the 142s delete-all wall. Raising the
#: thresholds (100k, 50, 100) did NOT fix it (A/B: 466s - gen2 still fired
#: every 10 gen1 collections over the live heap). DISABLING gc around the
#: same loop measures run_ops at ~11s plus one ~1s collect() after
#: re-enabling. Refcounting still frees the acyclic majority instantly;
#: cycle collection resumes right after the batch. Single-op typing
#: batches never pay the dance.
_BULK_GC_MIN_OPS: Final[int] = 32


@dataclass(frozen=True, slots=True)
class RuntimeSeams:
    """The host surface the runtime closes over, as injectable callbacks.
    One field per seam-table row in the module docstring; defaults are no-ops, except ``now`` which
    keeps a real clock. Field order follows the ``after_mutation`` / ``set_mode`` call order for
    readability."""

    # relayout: re-lay-out the current document (the host owns tree and paint).
    relayout: Callable[[Document], None] = _noop
    # Repaint the caret and selection from state.
    refresh_selection_visuals: Callable[[EditorState], None] = _noop
    # Images move and resize with reflow; keep the object frame in step.
    refresh_object_frame: Callable[[], None] = _noop
    # Co-selected outlines follow the reflow.
    refresh_multi_select_overlay: Callable[[], None] = _noop
    # Re-run the live search while the find bar is open.
    run_search: Callable[[], None] = _noop
    # Repaint the match highlights.
    paint_search: Callable[[], None] = _noop
    # Measure the caret rectangle; tree and scope stay host-side.
    caret_rect: Callable[[DocPosition], Rect | None] = _noop
    # Scroll the caret into view; called only when caret_rect is non-null.
    ensure_visible: Callable[[Rect], None] = _noop
    # Re-measure peer carets against the new layout.
    paint_remote_carets: Callable[[], None] = _noop
    # Re-measure suggestion and comment overlays.
    refresh_review_decorations: Callable[[], None] = _noop
    # Re-measure embedder custom decorations.
    refresh_decorations: Callable[[], None] = _noop
    # The accessibility mirror follows every mutation.
    mirror_sync: Callable[[EditorState], None] = _noop
    # Synchronise toolbar state after a change.
    notify_change: Callable[[], None] = _noop
    # Broadcast the selection to presence consumers.
    on_selection_change: Callable[[DocSelection | None], None] = _noop
    # Notify panels and the embedder about review changes.
    notify_review_changed: Callable[[ReviewLayer], None] = _noop
    # Publish and persist a recorded review op.
    on_review_op_recorded: Callable[[ReviewOpEnvelope], None] = _noop
    # Clock for undo-entry times, change timestamps, intercept time and comment creation.
    now: Callable[[], int] = _now_ms
    # Leave any active object crop session.
    exit_crop_session: Callable[[], None] = _noop
    # Hide the comment chip and close the comment composer.
    hide_comment_ui: Callable[[], None] = _noop
    # Reflect the new mode immediately in the comment affordance.
    update_comment_affordance: Callable[[], None] = _noop
    # Notify listeners when the edit mode changes.
    on_mode_changed: Callable[[EditMode], None] = _noop
    # Order the selection endpoints in document order (the layout tree lives in
    # the host implementation).
    ordered_selection_range: Callable[
        [DocSelection], tuple[DocPosition, DocPosition] | None
    ] = _noop
    # Announce a toggle change to assistive technology.
    announce: Callable[[str], None] = _noop


@dataclass(slots=True)
class RemotePeer:

    user: UserInfo | None
    color: str
    selection: DocSelection | None


@dataclass(slots=True)
class _DispatchCheckpoint:
    doc: Document
    selection: DocSelection | None
    cell_selection: CellSelection | None
    pending_style: Mapping[str, Any] | None
    search_query: str | None
    mode: EditMode
    review: ReviewLayer
    remote_peers: dict[str, RemotePeer]
    bm_index: dict[str, set[str]] | None
    last_edit_dirty_ids: tuple[str, ...] | None
    last_edit_dirty_indices: tuple[int, ...] | None
    last_edit_new_paragraphs: dict[str, Paragraph] | None
    last_edit_split: tuple[str, str] | None
    last_edit_structural: bool
    last_edit_op_count: int
    undo: Any
    recorder: tuple[int, int]


class ChangeRecorder:
    """
    Captures committed edits as Changes for the document history. The runtime
    calls ``record()`` from its single commit chokepoint (and from undo/redo,
    which apply forward ops directly). Each Change carries forward ops only; the
    recorder keeps an in-memory log and forwards to an optional sink (the
    SyncClient once a backend lands).
    """

    def __init__(self, doc_id: str, sink: ChangeSink | None = None) -> None:
        self._log: list[Change] = []
        # Tentative-local version counter. The server reassigns the canonical seq
        # once a backend exists; until then this IS the order (single writer).
        self._version = 0
        self._doc_id = doc_id
        self._sink = sink

    def record(
        self,
        ops: Sequence[Op],
        origin: ChangeOrigin,
        selection_after: DocSelection | None,
        ts: int,
    ) -> Change | None:
        if len(ops) == 0:
            return None
        change = Change(
            id=fresh_id(),
            doc_id=self._doc_id,
            base_version=self._version,
            site_id=current_site_id(),
            origin=origin,
            ts=ts,
            ops=tuple(ops),
            seq=self._version,
            selection_after=selection_after,
        )
        self._version += 1
        self._log.append(change)
        if self._sink is not None:
            self._sink(change)
        return change

    def changes(self) -> list[Change]:
        return list(self._log)

    def head(self) -> int:
        return self._version

    def checkpoint(self) -> tuple[int, int]:
        """Capture (log length, version) for a same-turn rollback."""
        return len(self._log), self._version

    def restore(self, checkpoint: tuple[int, int]) -> None:
        """Drop changes recorded since :meth:`checkpoint` and restore the head."""
        length, version = checkpoint
        del self._log[length:]
        self._version = version


# the snake_case CharStyle fields ``toggle_char_style`` accepts
# .
_ToggleField = Literal[
    "bold",
    "italic",
    "underline",
    "strikethrough",
    "caps",
    "small_caps",
    "double_strikethrough",
]

_STYLE_FIELDS: Final[dict[str, str]] = {
    "bold": "bold",
    "italic": "italic",
    "underline": "underline",
    "strikethrough": "strikethrough",
    "caps": "caps",
    "smallCaps": "small_caps",
    "doubleStrikethrough": "double_strikethrough",
}


class EditorRuntime:
    """``dispatch`` → ``commit`` → (suggest: ``intercept``) → ``commit_core`` → ``run_ops`` →
    ``after_mutation``; ``undo`` / ``redo`` replay ``UndoEntry`` lists; ``apply_remote_ops``
    applies a collaborator's ops without recording (a user can't undo a peer's edit). The
    review actions couple review ops into the undo entry so one Ctrl+Z reverses text + records
    as one action; ``set_mode`` gates the mode picker; ``toggle_style`` dispatches over a
    range or stages a pending style at a collapsed caret. Attributes: * ``doc`` - the live
    document (never shared with ``review``, its sibling); * ``selection`` / ``cell_selection``
    / ``pending_style`` - selection state, * ``review`` - the track-changes/comments overlay,
    """

    def __init__(
        self,
        doc: Document,
        *,
        review: ReviewLayer | None = None,
        mode: EditMode = "edit",
        allowed_modes: Sequence[EditMode] | None = None,
        user: UserInfo | None = None,
        doc_id: str = "local",
        change_sink: ChangeSink | None = None,
        seams: RuntimeSeams | None = None,
    ) -> None:
        """
        Maps 1:1 onto EditorOptions where an option is pure state
        (``mode``/``allowedModes``/``user``/``review``/``docId``/
        ``onChangeRecorded``); everything paint-shaped moved to ``seams``.
        """
        self._seams = seams if seams is not None else RuntimeSeams()
        self._user = user
        self._allowed_modes = (
            tuple(allowed_modes) if allowed_modes is not None else None
        )
        self._undo = UndoManager()
        # Document history: every committed edit (and undo/redo, as forward ops)
        # is recorded as a Change.
        self._recorder = ChangeRecorder(doc_id, change_sink)
        # Remote collaborator presence (live carets)
        self._remote_peers: dict[str, RemotePeer] = {}
        # Per-batch bookmark candidate index (block id -> names) - see
        # ``_rebase_bookmarks``. Lives on the instance so a batch's moves keep
        # it in step across ops; reset at the start of every run/remote batch.
        self._bm_index: dict[str, set[str]] | None = None

        self.doc = doc
        # Dirty block ids/indices produced by the most recent run_ops batch.
        # The layout seam reads these to hand the engine a precise adoption
        # hint instead of making it re-walk every block.
        self.last_edit_dirty_ids: tuple[str, ...] | None = None
        #: Paragraph objects created by the most recent run_ops batch, keyed by
        #: id (the replacement paragraph for typing/style ops, head+tail for a
        #: split). The optimistic caret preview reads these instead of building
        #: the full paragraph index on a document whose index a split could not
        #: inherit.
        self.last_edit_new_paragraphs: dict[str, Paragraph] | None = None
        #: ``(head_id, tail_id)`` when the most recent batch split a paragraph,
        #: else None. The host keeps this across the typing keys that follow the
        #: split, until the new tree lands.
        self.last_edit_split: tuple[str, str] | None = None
        self.last_edit_dirty_indices: tuple[int, ...] | None = None
        #: Number of ops in the last transaction batch. A large paste is one
        #: bulk batch; the editor uses this to restart a stale progressive pass
        #: immediately instead of coalescing behind the old document snapshot.
        self.last_edit_op_count = 0
        # True when the last run_ops batch contained a structural op. The
        # engine's dirty fast path may only adopt the prior layout when every
        # edit since that layout was an in-place paragraph swap; a structural
        # op invalidates the index mapping even if a later text op republishes
        # hints, so the shell forces one full scan first.
        self.last_edit_structural = False
        self.selection: DocSelection | None = None
        self.cell_selection: CellSelection | None = None
        self.pending_style: Mapping[str, Any] | None = None
        self.search_query: str | None = None
        self.mode: EditMode = mode
        # Review overlay (track changes + comments) - a SIBLING of doc, never
        # folded into it.
        self.review: ReviewLayer = (
            review if review is not None else empty_review(doc_id, self._recorder.head())
        )
        if self.review.suggestions or self.review.threads:
            self._seams.refresh_review_decorations()

    # ---- accessors ---------------------------------

    def state(self) -> EditorState:
        focus_block: Paragraph | None = None
        if self.selection is not None and self.last_edit_new_paragraphs:
            candidate = self.last_edit_new_paragraphs.get(self.selection.focus.block_id)
            if isinstance(candidate, Paragraph):
                focus_block = candidate
        return EditorState(
            doc=self.doc,
            selection=self.selection,
            cell_selection=self.cell_selection,
            pending_style=self.pending_style,
            focus_block=focus_block,
        )

    @property
    def can_undo(self) -> bool:
        return self._undo.can_undo

    @property
    def can_redo(self) -> bool:
        return self._undo.can_redo

    def change_log(self) -> tuple[Change, ...]:
        return tuple(self._recorder.changes())

    def change_head(self) -> int:
        return self._recorder.head()

    # ---- document swap ----------------

    def replace_document(self, doc: Document) -> None:
        self.doc = doc
        self.selection = None
        self.cell_selection = None
        self.pending_style = None
        self.search_query = None
        self._undo = UndoManager()
        self._bm_index = None  # bookmark index belongs to the outgoing doc
        self.last_edit_dirty_ids = None
        self.last_edit_dirty_indices = None
        self.last_edit_new_paragraphs = None
        self.last_edit_split = None
        self.last_edit_structural = False
        self.last_edit_op_count = 0
        # Own-module private reads (the recorder is this runtime's own, and the
        # editor keeps ``doc_id``/``sink`` there): the replacement
        # keeps the same identity and sink, drops the outgoing document's log.
        self._recorder = ChangeRecorder(self._recorder._doc_id, self._recorder._sink)
        self.review = empty_review(self._recorder._doc_id, self._recorder.head())

    # ---- review author + local review application -------------------------

    def set_user(self, user: UserInfo | None) -> None:
        """Update the local author identity used for new comments and suggestions."""
        self._user = user

    def _review_author(self) -> UserInfo:
        if self._user is not None:
            return self._user
        return UserInfo(id="anon", first_name="Anonymous", last_name="")

    def apply_local_review_op(self, op: ReviewOp) -> ReviewOp:
        """
        Mutate the layer, broadcast/persist the op via the seam (with the core
        version it depends on), and return its inverse for the undo coupling.
        """
        res = apply_review_op(self.review, op)
        self.review = res.layer
        self._seams.on_review_op_recorded(
            ReviewOpEnvelope(
                op=op,
                depends_on_seq=self._recorder.head(),
                author=self._user,
            )
        )
        return res.inverse

    # ---- rebasing helpers (bookmarks / peers / review ride map_position) ----

    def _rebase_peers(self, map_position: MapPosition) -> None:
        for peer in self._remote_peers.values():
            if peer.selection is not None:
                peer.selection = DocSelection(
                    anchor=map_position(peer.selection.anchor),
                    focus=map_position(peer.selection.focus),
                )

    def _rebase_bookmarks(
        self,
        map_position: MapPosition,
        scope: frozenset[str] | None = None,
        bm_work: dict[str, BookmarkRange] | None = None,
    ) -> None:
        """Only rewrites ``doc`` when an endpoint actually moved. Two-phase so the common case
        (large bookmark dicts where only a handful of endpoints move) skips both the
        per-bookmark ``BookmarkRange`` rebuild and the full dict copy: first collect the
        movers, then rebuild only if something actually moved (schema sample carries 5k+
        bookmarks). ``scope`` (from ``affected_blocks_of``) narrows the sweep to bookmarks
        whose endpoints live in blocks the map CAN move, via a per-batch ``_bm_index`` (block
        id -> bookmark names). A delete-all's 18.6k offset-shifting ops would iterate all 5.5k
        bookmarks EACH - the index makes each op O(bookmarks in that block) ~= 0. The index is
        """
        bm = bm_work if bm_work is not None else self.doc.bookmarks
        if not bm:
            return
        idx = self._bm_index
        if scope is None:
            # Full sweep (unknown scope): rebuild the candidate index from the
            # live dict first so mid-batch name changes are visible.
            idx = {}
            for n, r in bm.items():
                idx.setdefault(r.start.block_id, set()).add(n)
                idx.setdefault(r.end.block_id, set()).add(n)
            self._bm_index = idx
            iterable: Iterable[tuple[str, BookmarkRange]] = bm.items()
        else:
            if idx is None:
                idx = {}
                for n, r in bm.items():
                    idx.setdefault(r.start.block_id, set()).add(n)
                    idx.setdefault(r.end.block_id, set()).add(n)
                self._bm_index = idx
            cand: set[str] = set()
            for b in scope:
                names = idx.get(b)
                if names:
                    cand |= names
            if not cand:
                return
            iterable = ((n, bm[n]) for n in cand if n in bm)
        moved: list[tuple[str, DocPosition, DocPosition]] | None = None
        for name, r in iterable:
            start = map_position(r.start)
            end = map_position(r.end)
            if start != r.start or end != r.end:
                if moved is None:
                    moved = []
                moved.append((name, start, end))
                # Keep the candidate index in step with the new endpoints so
                # later ops in this batch find the bookmark at its new block.
                for old_b, new_b in (
                    (r.start.block_id, start.block_id),
                    (r.end.block_id, end.block_id),
                ):
                    if old_b != new_b:
                        old_names = idx.get(old_b)
                        if old_names:
                            old_names.discard(name)
                        idx.setdefault(new_b, set()).add(name)
        if moved is None:
            return
        if bm_work is not None:
            # Bulk batch: mutate the private working dict in place. The caller
            # writes it back to self.doc once after the loop (no per-op copy).
            for name, start, end in moved:
                bm_work[name] = BookmarkRange(start=start, end=end)
            return
        next_ = dict(bm)
        for name, start, end in moved:
            next_[name] = BookmarkRange(start=start, end=end)
        self.doc = _replace_bookmarks_with_indexes(self.doc, next_)

    def _rebase_bookmarks_deferred(
        self, fate: dict[str, str], deferred: list[tuple[Any, Op]]
    ) -> None:
        """Resolve cascaded collapses once, then sweep the few deferred maps.

        ``fate[deleted_block]=survivor`` was recorded per RemoveBlockOp (O(1),
        no pileup). We resolve every bookmark through a path-compressed fate
        chain - deleted blocks collapse to offset 0 of their surviving block,
        survivors keep their exact position - then apply the held offset/merge
        maps via the normal scoped sweep (they only touch the first/last block,
        a small candidate set). Iterative chain-walk (a delete-all chain is ~18k
        deep, so no recursion).
        """
        bm = self.doc.bookmarks
        if not bm:
            return
        memo: dict[str, str] = {}

        def survive(b: str) -> str:
            chain: list[str] = []
            while True:
                nxt = fate.get(b)
                if nxt is None:
                    break  # b is a survivor
                cached = memo.get(b)
                if cached is not None:
                    b = cached
                    break
                chain.append(b)
                b = nxt
            for node in chain:
                memo[node] = b  # path-compress the whole walked chain
            return b

        next_: dict[str, BookmarkRange] = {}
        moved = False
        for name, r in bm.items():
            sb = survive(r.start.block_id)
            eb = survive(r.end.block_id)
            ns = r.start if sb == r.start.block_id else DocPosition(sb, 0)
            ne = r.end if eb == r.end.block_id else DocPosition(eb, 0)
            next_[name] = BookmarkRange(start=ns, end=ne)
            if ns is not r.start or ne is not r.end:
                moved = True
        if moved:
            self.doc = _replace_bookmarks_with_indexes(self.doc, next_)
        # Deferred offset/merge maps: peers already rode them inside the loop;
        # only the bookmark sweep remains (small first/last-block candidate set).
        for map_pos, op in deferred:
            self._rebase_bookmarks(map_pos, affected_blocks_of(op))

    def _rebase_review_layer(self, map_position: MapPosition) -> None:
        self.review = rebase_review(self.review, map_position)

    # ---- transaction pipeline --------------------------------------------

    def run_ops(self, ops: Sequence[Op]) -> list[Op]:
        inverses: list[Op] = []
        dirty_ids: list[str] = []
        dirty_indices: list[int] = []
        new_paragraphs: dict[str, Paragraph] = {}
        split_pair: tuple[str, str] | None = None
        hints_ok = True
        self.last_edit_dirty_ids = None
        self.last_edit_dirty_indices = None
        self.last_edit_new_paragraphs = None
        self.last_edit_split = None
        self.last_edit_structural = False
        self.last_edit_op_count = len(ops)
        self._bm_index = None  # fresh candidate index for this batch
        bulk = len(ops) >= _BULK_GC_MIN_OPS
        # Deferred bookmark rebase (bulk only): pull the bookmark dict out ONCE, rebase a
        # private copy in place per op, and write it back once at the end. The per-op path
        # copied the whole dict + rebuilt the frozen Document on EVERY moved op - a
        # delete-all's 18.6k ops each moved a bookmark onto the shrinking frontier, costing
        # ~412s (O(bookmarks x ops)). apply_op for structural ops never reads doc.bookmarks,
        # so leaving it stale through the loop is behaviour-neutral. A SetBookmarkOp mutates
        # doc.bookmarks itself, so a batch containing one opts out (per-op path, which
        # invalidates the index correctly). The single-op typing path isn't bulk and is
        defer: dict[str, str] | None = None
        deferred_ops: list[tuple[Any, Op]] | None = None
        if bulk and self.doc.bookmarks and not any(
            type(op) is SetBookmarkOp for op in ops
        ):
            defer = {}
            deferred_ops = []
        gc_was_on = gc.isenabled()
        if bulk and gc_was_on:
            gc.disable()
        try:
            for op in ops:
                res = apply_op(self.doc, op)
                self.doc = res.doc
                if not res.in_place:
                    # A structural op anywhere in the batch moves indices: the
                    # position hints from the text ops are not trustworthy.
                    hints_ok = False
                    self.last_edit_structural = True
                if res.dirty_block_ids:
                    dirty_ids.extend(res.dirty_block_ids)
                if res.dirty_block_indices:
                    dirty_indices.extend(res.dirty_block_indices)
                if res.new_paragraphs:
                    for paragraph in res.new_paragraphs:
                        new_paragraphs[paragraph.id] = paragraph
                    if type(op) is SplitParagraphOp and len(res.new_paragraphs) >= 2:
                        split_pair = (
                            res.new_paragraphs[-2].id,
                            res.new_paragraphs[-1].id,
                        )
                if type(op) is SetBookmarkOp:
                    # A name was added/removed outside the sweep: the cached
                    # block->names index is stale, so drop it (rebuilt lazily).
                    self._bm_index = None
                if res.map_position is not IDENTITY_POSITION_MAP:
                    self._rebase_peers(res.map_position)  # keep peer carets aligned
                    if defer is not None and type(op) is RemoveBlockOp:
                        # Structural collapse: record where this block's positions
                        # land (always offset 0 of the neighbour) and skip the
                        # per-op sweep - the fate chain resolves it once below.
                        probe = res.map_position(DocPosition(op.block_id, 0))
                        defer[op.block_id] = probe.block_id
                    elif deferred_ops is not None:
                        # Non-remove structural/offset op: hold its captured map
                        # for a single post-fate sweep (they touch only the
                        # first/last block). The map is a closure bound to its
                        # intermediate doc state, so we keep the ApplyResult's
                        # map_position, not the op.
                        deferred_ops.append((res.map_position, op))
                    else:
                        self._rebase_bookmarks(
                            res.map_position, affected_blocks_of(op),  # scope the sweep
                        )
                self._rebase_review_layer(res.map_position)  # anchors travel too
                inverses.append(res.inverse)
        finally:
            if bulk and gc_was_on:
                gc.enable()
        if defer is not None and deferred_ops is not None:
            self._rebase_bookmarks_deferred(defer, deferred_ops)
        if bulk and gc_was_on:
            # The loop churned mostly intermediate Documents: acyclic ones
            # were freed by refcounting, cycles piled up - one full sweep
            # (~1s on a 707-page delete-all) hands the heap back clean.
            gc.collect()
        # Preview data survives a structural batch too: a split's new ids are
        # exactly what the caret preview must resolve before the tree lands.
        self.last_edit_new_paragraphs = new_paragraphs or None
        self.last_edit_split = split_pair
        if hints_ok:
            self.last_edit_dirty_ids = tuple(dict.fromkeys(dirty_ids)) or None
            self.last_edit_dirty_indices = tuple(sorted(set(dirty_indices))) or None
        inverses.reverse()
        # Structural records are block-keyed (no text range to ride
        # map_position), so GC them by block existence once the doc reaches its
        # new shape.
        self.review = gc_structural_review_layer(self.review, self.doc)
        return inverses

    def after_mutation(
        self, selection_after: DocSelection | None, transient: bool = False
    ) -> None:
        """
        ``transient`` marks a live drag/composition frame (column-grip drag, IME
        preview): per-frame it relayouts + repaints + repositions the caret but
        DEFERS the drag-irrelevant work (search re-run, peer-caret and
        review-overlay re-measurement) to the final commit.
        """
        prev_selection = self.selection
        self._seams.relayout(self.doc)
        self.selection = selection_after
        self.cell_selection = None  # grid coords are invalidated by any change
        self._seams.refresh_selection_visuals(self.state())
        self._seams.refresh_object_frame()  # images move/resize with reflow
        self._seams.refresh_multi_select_overlay()  # outlines follow the reflow
        if self.search_query and not transient:
            self._seams.run_search()  # live re-search while the find bar is open
            self._seams.paint_search()
        # Only chase the caret into view when the mutation actually MOVED it
        # .
        caret_moved = (
            prev_selection is None
            or self.selection is None
            or prev_selection.focus.block_id != self.selection.focus.block_id
            or prev_selection.focus.offset != self.selection.focus.offset
        )
        if self.selection is not None and self.selection.is_collapsed and caret_moved:
            caret = self._seams.caret_rect(self.selection.focus)
            if caret is not None:
                self._seams.ensure_visible(caret)
        if not transient:
            self._seams.paint_remote_carets()  # peers re-measured vs new layout
            self._seams.refresh_review_decorations()  # overlays re-measured too
            self._seams.refresh_decorations()  # embedder decorations re-measured
        self._seams.mirror_sync(self.state())
        self._seams.notify_change()
        self._seams.on_selection_change(self.selection)

    def commit_core(self, trn: Transaction, review_ops: Sequence[ReviewOp]) -> None:
        """
        Raw commit: applies core ops + already-decided review ops WITHOUT mode
        interception. Couples the review ops into the undo entry so Ctrl+Z
        reverses text + records as one action. Used by the mode-aware commit
        (after intercept) and by accept/reject (``commit_resolution``).
        """
        selection_before = self.selection
        inverses = self.run_ops(trn.ops)
        # Review ops apply AFTER core ops, so their anchors are in post-core coords.
        review_inverses: list[ReviewOp] = []
        for rop in review_ops:
            review_inverses.insert(0, self.apply_local_review_op(rop))
        if trn.origin != "transient" and (
            len(trn.ops) > 0 or len(review_ops) > 0
        ):
            self._undo.record(
                UndoEntry(
                    ops=list(trn.ops),
                    inverse_ops=inverses,
                    review_ops=list(review_ops),
                    review_inverses=review_inverses,
                    selection_before=selection_before,
                    selection_after=trn.selection_after,
                    origin=trn.origin,
                    time=self._seams.now(),  # Date.now
                )
            )
            # Mirror the core edit into the document-history log (empty for a
            # pure deletion-suggestion; the recorder no-ops on empty ops).
            # a SECOND Date.now call - preserved (two seam calls).
            self._recorder.record(
                trn.ops,
                trn.origin,  # transient excluded by the guard above (mypy-narrowed)
                trn.selection_after,
                self._seams.now(),
            )
        if len(review_ops) > 0:
            self._seams.notify_review_changed(self.review)
        self.after_mutation(trn.selection_after, trn.origin == "transient")

    def commit(self, trn: Transaction) -> None:
        if self.mode == "view":
            return  # view-only: drop every local mutation
        if self.mode == "suggest" and trn.origin != "transient":
            # Rewrite destructive edits into non-destructive review records.
            r = intercept(
                trn, self.review, self.doc, self._review_author(), self._seams.now()
            )
            self.commit_core(r.core, r.review_ops)
            return
        self.commit_core(trn, ())

    def _checkpoint_dispatch(self) -> _DispatchCheckpoint:
        return _DispatchCheckpoint(
            doc=self.doc,
            selection=self.selection,
            cell_selection=self.cell_selection,
            pending_style=(
                None if self.pending_style is None else dict(self.pending_style)
            ),
            search_query=self.search_query,
            mode=self.mode,
            review=self.review,
            remote_peers={
                key: RemotePeer(peer.user, peer.color, peer.selection)
                for key, peer in self._remote_peers.items()
            },
            bm_index=(
                None
                if self._bm_index is None
                else {key: set(value) for key, value in self._bm_index.items()}
            ),
            last_edit_dirty_ids=self.last_edit_dirty_ids,
            last_edit_dirty_indices=self.last_edit_dirty_indices,
            last_edit_new_paragraphs=(
                None
                if self.last_edit_new_paragraphs is None
                else dict(self.last_edit_new_paragraphs)
            ),
            last_edit_split=self.last_edit_split,
            last_edit_structural=self.last_edit_structural,
            last_edit_op_count=self.last_edit_op_count,
            undo=self._undo.checkpoint(),
            recorder=self._recorder.checkpoint(),
        )

    def _rollback_dispatch(self, checkpoint: _DispatchCheckpoint) -> None:
        self.doc = checkpoint.doc
        self.selection = checkpoint.selection
        self.cell_selection = checkpoint.cell_selection
        self.pending_style = checkpoint.pending_style
        self.search_query = checkpoint.search_query
        self.mode = checkpoint.mode
        self.review = checkpoint.review
        self._remote_peers = checkpoint.remote_peers
        self._bm_index = checkpoint.bm_index
        self.last_edit_dirty_ids = checkpoint.last_edit_dirty_ids
        self.last_edit_dirty_indices = checkpoint.last_edit_dirty_indices
        self.last_edit_new_paragraphs = checkpoint.last_edit_new_paragraphs
        self.last_edit_split = checkpoint.last_edit_split
        self.last_edit_structural = checkpoint.last_edit_structural
        self.last_edit_op_count = checkpoint.last_edit_op_count
        self._undo.restore(checkpoint.undo)
        self._recorder.restore(checkpoint.recorder)

    def dispatch(self, cmd: Command) -> None:
        checkpoint = self._checkpoint_dispatch()
        try:
            trn = cmd(self.state())
            if trn is not None:
                self.commit(trn)
        except BaseException:
            self._rollback_dispatch(checkpoint)
            raise

    def undo(self) -> None:
        if self.mode == "view":
            return  # undo/ redo bypass commit() - gate them directly
        entry = self._undo.pop_undo()
        if entry is None:
            return
        self.run_ops(entry.inverse_ops)
        # Review inverses AFTER the text inverses, so anchors are valid when
        # records are restored (reverse application order - unshifted on record).
        if entry.review_inverses:
            for rop in entry.review_inverses:
                self.apply_local_review_op(rop)
            self._seams.notify_review_changed(self.review)
        # Undo is a real forward edit in history terms - record the inverse ops
        # it applied so the log faithfully replays the same end state.
        self._recorder.record(
            entry.inverse_ops, "undo", entry.selection_before, self._seams.now()
        )
        self.after_mutation(entry.selection_before)

    def redo(self) -> None:
        if self.mode == "view":
            return
        entry = self._undo.pop_redo()
        if entry is None:
            return
        self.run_ops(entry.ops)
        if entry.review_ops:
            for rop in entry.review_ops:
                self.apply_local_review_op(rop)
            self._seams.notify_review_changed(self.review)
        self._recorder.record(
            entry.ops, "redo", entry.selection_after, self._seams.now()
        )
        self.after_mutation(entry.selection_after)

    def apply_remote_ops(self, ops: Sequence[Op]) -> None:
        """
        Ops from another collaborator: NOT recorded (the server's log already
        holds them) and NOT undoable (a user can't undo a peer's edit). The
        local selection is rebased through each op's mapper so it survives the
        remote insert/delete; remote ops bypass the mode gates entirely (a
        read-only client tracks the session, it just can't author).
        """
        sel = self.selection
        self._bm_index = None  # fresh candidate index for this batch
        # Remote ops bypass ``run_ops``, so the local edit's paragraph map is
        # stale: the caret preview must resolve through the document again.
        self.last_edit_new_paragraphs = None
        self.last_edit_split = None
        bulk = len(ops) >= _BULK_GC_MIN_OPS
        # Same fate-chain bookmark rebase as run_ops (bulk-only): record
        # deleted->survivor collapses O(1) (no pileup), defer the non-remove
        # maps, resolve once after the loop. A SetBookmarkOp opts out.
        defer: dict[str, str] | None = None
        deferred_ops: list[tuple[Any, Op]] | None = None
        if bulk and self.doc.bookmarks and not any(
            type(op) is SetBookmarkOp for op in ops
        ):
            defer = {}
            deferred_ops = []
        gc_was_on = gc.isenabled()
        if bulk and gc_was_on:
            gc.disable()
        try:
            for op in ops:
                res = apply_op(self.doc, op)
                self.doc = res.doc
                if type(op) is SetBookmarkOp:
                    self._bm_index = None  # name churn invalidates the index
                identity = res.map_position is IDENTITY_POSITION_MAP
                if not identity:
                    self._rebase_peers(res.map_position)  # peers' carets travel too
                    if defer is not None and type(op) is RemoveBlockOp:
                        probe = res.map_position(DocPosition(op.block_id, 0))
                        defer[op.block_id] = probe.block_id
                    elif deferred_ops is not None:
                        deferred_ops.append((res.map_position, op))
                    else:
                        self._rebase_bookmarks(
                            res.map_position, affected_blocks_of(op),  # scope the sweep
                        )
                self._rebase_review_layer(res.map_position)  # everyone's pins shift
                if sel is not None and not identity:
                    # rebuilds { anchor, focus,...(goalX present? …: {}) }
                    sel = replace(
                        sel,
                        anchor=res.map_position(sel.anchor),
                        focus=res.map_position(sel.focus),
                    )
        finally:
            if bulk and gc_was_on:
                gc.enable()
        if defer is not None and deferred_ops is not None:
            self._rebase_bookmarks_deferred(defer, deferred_ops)
        if bulk and gc_was_on:
            gc.collect()  # same post-batch sweep as run_ops
        # Remote removeBlock kills its structural record.
        self.review = gc_structural_review_layer(self.review, self.doc)
        if len(ops) > 0:
            self._seams.notify_review_changed(self.review)
        self.after_mutation(sel)

    # ---- review actions (track changes + comments) ------------------------

    def record_review_only(self, ops: Sequence[ReviewOp]) -> None:
        """
        Pure review-layer action (comments, status) - no core ops. Undoable as
        a coupled review-only entry; repaints decorations (no relayout).
        """
        if self.mode == "view" or len(ops) == 0:
            return
        review_inverses: list[ReviewOp] = []
        for op in ops:
            review_inverses.insert(0, self.apply_local_review_op(op))
        self._undo.record(
            UndoEntry(
                ops=[],
                inverse_ops=[],
                review_ops=list(ops),
                review_inverses=review_inverses,
                selection_before=self.selection,
                selection_after=self.selection,
                origin="command",
                time=self._seams.now(),
            )
        )
        self._seams.notify_review_changed(self.review)
        self._seams.refresh_review_decorations()

    def commit_resolution(self, r: Resolution | None) -> None:
        """Raw commit of an accept/reject resolution.

        Unlike an edit, a resolution lands even in view mode; this is
        deliberate.
        """
        if r is None:
            return
        self.commit_core(
            Transaction(
                ops=list(r.ops),
                selection_after=self.selection,
                origin="command",
            ),
            r.review_ops,
        )

    def _ordered_selection_range(
        self,
    ) -> tuple[DocPosition, DocPosition] | None:
        sel = self.selection
        if sel is None:
            return None
        return self._seams.ordered_selection_range(sel)

    def add_comment(
        self, body: Fragment, mentions: Sequence[UserInfo] | None = None
    ) -> str | None:
        """
        Returns the new thread id, or None in view mode / with no selection.
        """
        if self.mode == "view":
            return None
        rng = self._ordered_selection_range()
        if rng is None:
            return None
        author = self._review_author()
        now = self._seams.now()
        comment = Comment(
            id=fresh_id(),
            author=author,
            body=body,
            created_at=now,
            mentions=tuple(mentions) if mentions else None,  # mentionField
        )
        thread = CommentThread(
            id=fresh_id(),
            anchor=ReviewAnchor(start=rng[0], end=rng[1]),
            status="open",
            comments=(comment,),
        )
        self.record_review_only([AddThreadOp(t=thread)])
        return thread.id

    def reply_to_comment(
        self, thread_id: str, body: Fragment, mentions: Sequence[UserInfo] | None = None
    ) -> None:
        comment = Comment(
            id=fresh_id(),
            author=self._review_author(),
            body=body,
            created_at=self._seams.now(),
            mentions=tuple(mentions) if mentions else None,  # mentionField
        )
        self.record_review_only([AddCommentOp(thread_id=thread_id, c=comment)])

    def resolve_thread(self, thread_id: str, resolved: bool = True) -> None:
        self.record_review_only(
            [
                SetThreadStatusOp(
                    thread_id=thread_id,
                    status="resolved" if resolved else "open",
                )
            ]
        )

    def remove_thread(self, thread_id: str) -> None:
        """Delete a whole comment thread - OOXML's Delete Comment.

        The op existed (``RemoveThreadOp``) but carried no UI until the review
        pane grew a Delete button; like ``add_comment`` it is review-only and
        inert in view mode.
        """
        if self.mode == "view":
            return
        self.record_review_only([RemoveThreadOp(id=thread_id)])

    def apply_remote_review_op(self, op: ReviewOp) -> None:
        self.review = apply_review_op(self.review, op).layer
        self._seams.notify_review_changed(self.review)
        self._seams.refresh_review_decorations()

    def seed_review(self, layer: ReviewLayer) -> None:
        self.review = layer
        self._seams.notify_review_changed(self.review)
        self._seams.refresh_review_decorations()

    # ---- mode + formatting -------------------------------------------------

    def set_mode(self, next_mode: EditMode) -> bool:
        if self._allowed_modes is not None and next_mode not in self._allowed_modes:
            return False
        if next_mode == self.mode:
            return True
        # End any crop session BEFORE the switch so it commits under the
        # still-active editable mode and never outlives it (crop is
        # editing-only, session/UI state).
        self._seams.exit_crop_session()
        self.mode = next_mode
        self.pending_style = None  # clear pending preview on switch
        if self.mode != "suggest":
            self._seams.hide_comment_ui()  # chip + composer are suggest-only
        self._seams.update_comment_affordance()  # reflect the new mode at once
        self._seams.on_mode_changed(self.mode)
        self._seams.notify_change()
        return True

    def toggle_style(self, key: str) -> None:
        """A range dispatches ``toggleCharStyle`` through the normal commit path;
        a collapsed caret stages ``pending_style`` (applied to the NEXT typed
        text, dropped when the caret moves) - in EVERY mode, no gate at ."""
        sel = self.selection
        if sel is not None and not sel.is_collapsed:
            field = _STYLE_FIELDS.get(key, key)
            self.dispatch(toggle_char_style(cast(_ToggleField, field)))
            return
        if sel is None:
            return
        block = block_by_id(self.doc, sel.focus.block_id)
        inherited = (
            style_at_runs(block.runs, sel.focus.offset) if block is not None else None
        )
        field = _STYLE_FIELDS.get(key, key)
        pending: dict[str, Any] = (
            dict(self.pending_style) if self.pending_style is not None else {}
        )
        base = getattr(inherited, field, None) if inherited is not None else None
        effective = pending.get(field, base)
        pending[field] = not effective
        self.pending_style = pending
        # echoes the wire key before the Python field rename.
        self._seams.announce(f"{key} {'on' if pending[field] else 'off'}")
        self._seams.notify_change()  # pending toggle drives the ribbon state

    # ---- remote collaborator presence (live carets) -----------------------

    def set_peer_presence(
        self, site_id: str, user: UserInfo | None, selection: DocSelection | None
    ) -> None:
        self._remote_peers[site_id] = RemotePeer(
            user=user,
            color=color_for_id(user.id if user is not None else site_id),
            selection=selection,
        )
        self._seams.paint_remote_carets()

    def remove_peer(self, site_id: str) -> None:
        self._remote_peers.pop(site_id, None)
        self._seams.paint_remote_carets()
