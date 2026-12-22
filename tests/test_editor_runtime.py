# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for ``solidwriting.editor.runtime`` - the dispatch chain."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pytest

from solidwriting.editor.runtime import ChangeRecorder, EditorRuntime, RuntimeSeams
from solidwriting.editor.state import CellCoord, CellSelection, EditMode, Transaction
from solidwriting.layout.geometry import Rect
from solidwriting.model.change import UserInfo, color_for_id
from solidwriting.model.document import (
    BookmarkRange,
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.ids import current_site_id
from solidwriting.model.ops import (
    InsertBlockOp,
    InsertTextOp,
    RemoveBlockOp,
    SplitParagraphOp,
    apply_op,
)
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.review_model import (
    Comment,
    CommentThread,
    ReviewAnchor,
    ReviewLayer,
    StructuralChange,
    Suggestion,
    empty_review,
)
from solidwriting.model.review_ops import AddThreadOp, ReviewOpEnvelope
from solidwriting.model.review_resolve import Resolution
from solidwriting.model.text import block_by_id, text_of_runs

# ---------------------------------------------------------------------------
# Fixtures.


def section() -> SectionProps:
    """816x1056 page, 96px margins (the suite-standard ``section()``)."""
    return SectionProps(
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
    )


# Georgia 16px, #000 - the suite-standard CHAR.
CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
# left, 1.2, no spacing/indents - the suite-standard PARA.
PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)
ALICE = UserInfo(id="u-alice", first_name="Alice", last_name="A")
BOB = UserInfo(id="u-bob", first_name="Bob", last_name="B")


def para(id: str, text: str) -> Paragraph:
    """A single-run paragraph."""
    return Paragraph(id=id, revision=0, runs=(Run(text=text, style=CHAR),), style=PARA)


def doc_of(*ps: Paragraph) -> Document:
    """A document of the given top-level paragraphs."""
    return Document(section=section(), blocks=ps)


def pos(block_id: str, offset: int) -> DocPosition:
    """A document position."""
    return DocPosition(block_id=block_id, offset=offset)


def caret(block_id: str, offset: int) -> DocSelection:
    """A collapsed caret selection at ``block_id:offset``."""
    p = pos(block_id, offset)
    return DocSelection(anchor=p, focus=p)


def body_text(doc: Document) -> list[str]:
    """Paragraph text per top-level block (``<kind>`` for non-paragraphs)."""
    return [
        text_of_runs(b.runs) if isinstance(b, Paragraph) else f"<{b.kind}>"
        for b in doc.blocks
    ]


def point_anchor(block_id: str) -> ReviewAnchor:
    """A degenerate (point) anchor at the block's start."""
    p = pos(block_id, 0)
    return ReviewAnchor(start=p, end=p)


def suggestion(id: str = "s1") -> Suggestion:
    """An insert suggestion anchored to ``p:[0,0)`` (seed fixture)."""
    return Suggestion(
        id=id, kind="insert", anchor=point_anchor("p"), author=ALICE, created_at=1
    )


def thread(id: str = "t1") -> CommentThread:
    """An open thread with one comment, point-anchored at ``p``."""
    return CommentThread(
        id=id,
        anchor=point_anchor("p"),
        status="open",
        comments=(
            Comment(
                id="c1",
                author=ALICE,
                body=(Run(text="note", style=CHAR),),
                created_at=1,
            ),
        ),
    )


def insert_trn() -> Transaction:
    """The workhorse commit: insert ``!`` at ``p:5`` (``origin: "typing"``)."""
    return Transaction(
        ops=[InsertTextOp(at=pos("p", 5), text="!")],
        selection_after=caret("p", 6),
        origin="typing",
    )


class Probe:
    """Tests for Probe."""

    def __init__(self, clock: int = 1000) -> None:
        self.calls: list[str] = []
        self.announcements: list[str] = []
        self.envelopes: list[ReviewOpEnvelope] = []
        self.reviews: list[ReviewLayer] = []
        self.clock = clock
        self.now_calls = 0

        self.caret_result: Rect | None = None

    def _mark(self, name: str) -> Callable[..., None]:
        def seam(*_args: Any) -> None:
            self.calls.append(name)

        return seam

    def _caret_rect(self, _focus: DocPosition) -> Rect | None:
        self.calls.append("caret_rect")
        return self.caret_result

    def _now(self) -> int:
        self.now_calls += 1
        return self.clock

    def _ordered(
        self, sel: DocSelection
    ) -> tuple[DocPosition, DocPosition]:
        # Test stand-in for compare_positions(tree, …): block ids sort inin
        # document order in these fixtures ("p" < "q").
        self.calls.append("ordered_selection_range")
        a, b = sel.anchor, sel.focus
        if (a.block_id, a.offset) <= (b.block_id, b.offset):
            return (a, b)
        return (b, a)

    def _announce(self, message: str) -> None:
        self.calls.append("announce")
        self.announcements.append(message)

    def _on_review_changed(self, layer: ReviewLayer) -> None:
        self.calls.append("notify_review_changed")
        self.reviews.append(layer)

    def _on_envelope(self, envelope: ReviewOpEnvelope) -> None:
        self.calls.append("on_review_op_recorded")
        self.envelopes.append(envelope)

    def build(self) -> RuntimeSeams:
        """The fully-recording seam set (``now`` uses the fixed clock)."""
        return RuntimeSeams(
            relayout=self._mark("relayout"),
            refresh_selection_visuals=self._mark("refresh_selection_visuals"),
            refresh_object_frame=self._mark("refresh_object_frame"),
            refresh_multi_select_overlay=self._mark("refresh_multi_select_overlay"),
            run_search=self._mark("run_search"),
            paint_search=self._mark("paint_search"),
            caret_rect=self._caret_rect,
            ensure_visible=self._mark("ensure_visible"),
            paint_remote_carets=self._mark("paint_remote_carets"),
            refresh_review_decorations=self._mark("refresh_review_decorations"),
            refresh_decorations=self._mark("refresh_decorations"),
            mirror_sync=self._mark("mirror_sync"),
            notify_change=self._mark("notify_change"),
            on_selection_change=self._mark("on_selection_change"),
            notify_review_changed=self._on_review_changed,
            on_review_op_recorded=self._on_envelope,
            now=self._now,
            exit_crop_session=self._mark("exit_crop_session"),
            hide_comment_ui=self._mark("hide_comment_ui"),
            update_comment_affordance=self._mark("update_comment_affordance"),
            on_mode_changed=self._mark("on_mode_changed"),
            ordered_selection_range=self._ordered,
            announce=self._announce,
        )


def make_rt(
    probe: Probe | None = None,
    mode: EditMode = "edit",
    doc: Document | None = None,
    **kwargs: Any,
) -> EditorRuntime:
    """A runtime over ``"hello"`` in ``p`` (recording seams when given a probe)."""
    if probe is not None:
        kwargs["seams"] = probe.build()
    return EditorRuntime(
        doc if doc is not None else doc_of(para("p", "hello")),
        mode=mode,
        **kwargs,
    )


# ---------------------------------------------------------------------------


def test_state_snapshots_the_let_bindings() -> None:
    rt = make_rt()
    s0 = rt.state()
    assert s0.doc is rt.doc
    assert s0.selection is None
    assert s0.cell_selection is None
    assert s0.pending_style is None
    rt.selection = caret("p", 2)
    rt.pending_style = {"bold": True}
    s1 = rt.state()
    assert s1.selection == caret("p", 2)
    assert s1.pending_style == {"bold": True}


def test_seeded_review_paints_decorations_once_at_startup() -> None:
    probe = Probe()
    seeded = replace(empty_review("d"), suggestions=(suggestion(),))
    rt = make_rt(probe=probe, review=seeded)
    assert probe.calls == ["refresh_review_decorations"]
    assert rt.review is seeded
    # No seed ⇒ nothing painted at startup.
    bare = Probe()
    make_rt(probe=bare)
    assert bare.calls == []


# ---------------------------------------------------------------------------


def insert_exclamation(state: Any) -> Transaction | None:
    """Insert exclamation."""
    if state.selection is None:
        return None
    return insert_trn()


def test_dispatch_runs_a_command_through_the_commit_chokepoint() -> None:
    probe = Probe()
    rt = make_rt(probe=probe)
    rt.selection = caret("p", 5)
    rt.dispatch(insert_exclamation)
    assert body_text(rt.doc) == ["hello!"]
    assert rt.selection == caret("p", 6)
    assert rt.can_undo
    log = rt.change_log()
    assert len(log) == 1
    assert log[0].origin == "typing"
    assert [op.type for op in log[0].ops] == ["insertText"]
    # commit_core stamps the undo entry and the change with TWO clock reads
    # ( + are two separate Date.now calls).
    assert probe.now_calls == 2
    assert "notify_change" in probe.calls
    assert "on_selection_change" in probe.calls


def test_dispatch_ignores_a_none_transaction() -> None:
    probe = Probe()
    rt = make_rt(probe=probe)
    rt.dispatch(lambda state: None)
    assert body_text(rt.doc) == ["hello"]
    assert not rt.can_undo
    assert rt.change_log() == ()
    assert probe.calls == []


def test_commit_core_couples_review_ops_into_a_single_undo_entry() -> None:
    probe = Probe()
    rt = make_rt(probe=probe, user=ALICE)
    rt.selection = caret("p", 5)
    rt.commit_core(
        Transaction(
            ops=[InsertTextOp(at=pos("p", 5), text="!")],
            selection_after=caret("p", 6),
            origin="command",
        ),
        [AddThreadOp(t=thread())],
    )
    assert body_text(rt.doc) == ["hello!"]
    assert len(rt.review.threads) == 1
    assert rt.can_undo
    assert rt.change_head() == 1
    # The envelope carries the core version it depends on + the local author.
    env = probe.envelopes[0]
    assert env.op.type == "addThread"
    assert env.depends_on_seq == 0
    assert env.author == ALICE
    # ONE undo reverses text + review record together.
    rt.undo()
    assert body_text(rt.doc) == ["hello"]
    assert rt.review.threads == ()
    assert not rt.can_undo
    assert rt.can_redo
    assert "notify_review_changed" in probe.calls


def test_commit_core_pure_review_transaction_records_no_change() -> None:
    probe = Probe()
    rt = make_rt(probe=probe, user=ALICE)
    rt.commit_core(
        Transaction(ops=[], selection_after=caret("p", 0), origin="command"),
        [AddThreadOp(t=thread())],
    )
    assert len(rt.review.threads) == 1
    assert rt.change_log() == ()  # no core ops ⇒ no Change ( comment)
    assert rt.can_undo  # …but the coupled entry is still undoable
    rt.undo()
    assert rt.review.threads == ()


def test_transient_commit_bypasses_undo_recorder_and_heavy_refreshes() -> None:
    probe = Probe()
    rt = make_rt(probe=probe)
    rt.selection = caret("p", 5)
    rt.commit(
        Transaction(
            ops=[InsertTextOp(at=pos("p", 5), text="!")],
            selection_after=caret("p", 6),
            origin="transient",
        )
    )
    assert body_text(rt.doc) == ["hello!"]  # the ops really ran
    assert not rt.can_undo
    assert rt.change_log() == ()
    assert probe.now_calls == 0  # neither clock stamp ran
    # after_mutation(transient): the drag-irrelevant work is deferred.
    assert "paint_remote_carets" not in probe.calls
    assert "refresh_review_decorations" not in probe.calls
    assert "mirror_sync" in probe.calls


# ---------------------------------------------------------------------------


def test_run_ops_returns_inverses_in_reverse_application_order() -> None:
    rt = make_rt()
    inverses = rt.run_ops(
        [
            InsertTextOp(at=pos("p", 0), text="AB"),
            InsertTextOp(at=pos("p", 0), text="C"),
        ]
    )
    assert body_text(rt.doc) == ["CABhello"]
    assert len(inverses) == 2
    # inverses[0] undoes the SECOND op ("C" at [0,1)); inverses[1] the first.
    assert inverses[0].type == "deleteRange"
    assert (inverses[0].start, inverses[0].end) == (0, 1)
    assert inverses[1].type == "deleteRange"
    assert (inverses[1].start, inverses[1].end) == (0, 2)
    d = rt.doc
    for op in inverses:
        d = apply_op(d, op).doc
    assert body_text(d) == ["hello"]  # round-trips


def test_a_split_publishes_its_new_paragraphs_for_the_caret_preview() -> None:
    """A new tail id cannot inherit the old paragraph index; keep its object.

    The caret preview runs before the next tree install and must not rebuild
    the whole id map (905k paragraphs at 64k pages) just to find the tail.
    """
    rt = make_rt()
    rt.run_ops([SplitParagraphOp(at=pos("p", 2), new_block_id="tail")])
    assert body_text(rt.doc) == ["he", "llo"]
    assert rt.last_edit_split == ("p", "tail")
    new = rt.last_edit_new_paragraphs
    assert new is not None
    assert set(new) == {"p", "tail"}
    assert text_of_runs(new["p"].runs) == "he"
    assert text_of_runs(new["tail"].runs) == "llo"
    # The command layer gets the same object without an id-index rebuild.
    rt.selection = caret("tail", 0)
    assert rt.state().focus_block is new["tail"]

    # A following typing key refreshes the map entry for the same tail id.
    rt.run_ops([InsertTextOp(at=pos("tail", 3), text="!")])
    assert rt.last_edit_split is None
    new = rt.last_edit_new_paragraphs
    assert new is not None
    assert text_of_runs(new["tail"].runs) == "llo!"
    assert rt.state().focus_block is new["tail"]


def test_run_ops_rebases_bookmarks_through_applied_ops() -> None:
    doc = Document(
        section=section(),
        blocks=(para("p", "hello"),),
        bookmarks={"bm": BookmarkRange(start=pos("p", 2), end=pos("p", 5))},
    )
    rt = make_rt(doc=doc)
    rt.run_ops([InsertTextOp(at=pos("p", 0), text="XY")])
    bm = rt.doc.bookmarks["bm"]
    assert (bm.start.offset, bm.end.offset) == (4, 7)


def test_run_ops_rebases_peer_carets_through_applied_ops() -> None:
    probe = Probe()
    rt = make_rt(probe=probe)
    rt.set_peer_presence("site-b", BOB, caret("p", 3))
    rt.run_ops([InsertTextOp(at=pos("p", 0), text="XY")])
    peer = rt._remote_peers["site-b"]
    assert peer.selection == caret("p", 5)
    assert peer.color == color_for_id("u-bob")


def test_run_ops_gcs_structural_records_for_removed_blocks() -> None:
    doc = doc_of(para("p", "keep"), para("q", "gone"))
    structural = Suggestion(
        id="s1",
        kind="structural",
        anchor=point_anchor("q"),
        author=ALICE,
        created_at=1,
        structural=StructuralChange(
            op=RemoveBlockOp(block_id="q"),
            inverse=InsertBlockOp(index=1, block=para("q", "gone")),
            block_id="q",
        ),
    )
    seeded = replace(empty_review("d"), suggestions=(structural,))
    rt = make_rt(doc=doc, review=seeded)
    rt.run_ops([RemoveBlockOp(block_id="q")])
    assert body_text(rt.doc) == ["keep"]
    assert rt.review.suggestions == ()  # its block is gone ⇒ record dropped


# ---------------------------------------------------------------------------


def test_after_mutation_calls_the_seams_in_reference_order() -> None:
    probe = Probe()
    probe.caret_result = Rect(page_index=0, x=10.0, y=20.0, width=1.0, height=12.0)
    rt = make_rt(probe=probe)
    rt.selection = caret("p", 1)
    rt.search_query = "ell"  # find bar open ⇒ live re-search
    rt.after_mutation(caret("p", 2))
    assert probe.calls == [
        "relayout",
        "refresh_selection_visuals",
        "refresh_object_frame",
        "refresh_multi_select_overlay",
        "run_search",
        "paint_search",
        "caret_rect",
        "ensure_visible",
        "paint_remote_carets",
        "refresh_review_decorations",
        "refresh_decorations",
        "mirror_sync",
        "notify_change",
        "on_selection_change",
    ]


def test_after_mutation_transient_defers_search_and_remeasurement() -> None:
    probe = Probe()
    rt = make_rt(probe=probe)
    rt.selection = caret("p", 1)
    rt.search_query = "ell"
    rt.after_mutation(caret("p", 2), transient=True)
    # Deferred: search re-run + peer-caret/review/decoration re-measurement.
    assert "run_search" not in probe.calls
    assert "paint_search" not in probe.calls
    assert "paint_remote_carets" not in probe.calls
    assert "refresh_review_decorations" not in probe.calls
    assert "refresh_decorations" not in probe.calls
    # Per-frame: relayout, visuals, mirror, change + selection notifications.
    assert "relayout" in probe.calls
    assert "refresh_selection_visuals" in probe.calls
    assert "mirror_sync" in probe.calls
    assert "notify_change" in probe.calls
    assert "on_selection_change" in probe.calls


def test_after_mutation_chases_the_caret_only_when_it_moved() -> None:
    probe = Probe()
    probe.caret_result = Rect(page_index=0, x=10.0, y=20.0, width=1.0, height=12.0)
    rt = make_rt(probe=probe)
    # (a) caret did not move ⇒ no chase.
    rt.selection = caret("p", 2)
    rt.after_mutation(caret("p", 2))
    assert "caret_rect" not in probe.calls
    # (b) collapsed caret moved ⇒ chase it into view.
    probe.calls.clear()
    rt.after_mutation(caret("p", 3))
    assert "caret_rect" in probe.calls
    assert "ensure_visible" in probe.calls
    # (c) range selection ⇒ never chase a collapsed caret.
    probe.calls.clear()
    rt.after_mutation(DocSelection(anchor=pos("p", 0), focus=pos("p", 4)))
    assert "caret_rect" not in probe.calls

    probe.calls.clear()
    probe.caret_result = None
    rt.after_mutation(caret("p", 5))
    assert "caret_rect" in probe.calls
    assert "ensure_visible" not in probe.calls


def test_after_mutation_clears_the_cell_selection() -> None:
    rt = make_rt()
    rt.cell_selection = CellSelection(
        table_id="t1", anchor=CellCoord(0, 0), focus=CellCoord(0, 1)
    )
    rt.after_mutation(caret("p", 0))
    assert rt.cell_selection is None
    assert rt.selection == caret("p", 0)


# ---------------------------------------------------------------------------


def test_undo_restores_text_and_selection_and_records_a_forward_change() -> None:
    probe = Probe()
    rt = make_rt(probe=probe)
    rt.selection = caret("p", 1)
    rt.commit(
        Transaction(
            ops=[InsertTextOp(at=pos("p", 5), text="!")],
            selection_after=caret("p", 6),
            origin="command",
        )
    )
    assert body_text(rt.doc) == ["hello!"]
    rt.undo()
    assert body_text(rt.doc) == ["hello"]
    assert rt.selection == caret("p", 1)  # selectionBefore restored
    assert rt.can_redo
    log = rt.change_log()
    assert len(log) == 2
    assert log[1].origin == "undo"
    assert [op.type for op in log[1].ops] == ["deleteRange"]


def test_redo_reapplies_ops_and_restores_selection_after() -> None:
    rt = make_rt()
    rt.commit(
        Transaction(
            ops=[InsertTextOp(at=pos("p", 5), text="!")],
            selection_after=caret("p", 6),
            origin="command",
        )
    )
    rt.undo()
    assert body_text(rt.doc) == ["hello"]
    rt.redo()
    assert body_text(rt.doc) == ["hello!"]
    assert rt.selection == caret("p", 6)  # entry.selectionAfter restored
    assert rt.change_log()[-1].origin == "redo"
    assert not rt.can_redo


# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------


def test_replace_document_restarts_the_session_over_the_incoming_doc() -> None:
    """Replace document restarts the session over the incoming doc."""
    rt = make_rt()
    rt.selection = caret("p", 1)
    rt.cell_selection = CellSelection(
        table_id="t1", anchor=CellCoord(0, 0), focus=CellCoord(0, 1)
    )
    rt.pending_style = {"bold": True}
    rt.search_query = "hel"
    rt.commit(
        Transaction(
            ops=[InsertTextOp(at=pos("p", 5), text="!")],
            selection_after=caret("p", 6),
            origin="command",
        )
    )
    assert rt.can_undo and rt.change_head() == 1

    incoming = doc_of(para("q", "incoming"))
    session_doc_id = rt.review.doc_id  # the SESSION id the recorder was built with
    rt.replace_document(incoming)

    assert rt.doc is incoming
    assert rt.selection is None
    assert rt.cell_selection is None
    assert rt.pending_style is None
    assert rt.search_query is None
    # The outgoing document's history is gone in both directions.
    assert not rt.can_undo and not rt.can_redo
    assert rt.change_head() == 0 and rt.change_log() == ()
    # The review layer restarts empty and keeps the session's doc id: a seeded
    # overlay's anchors would point into blocks that not exist.
    assert rt.review.suggestions == () and rt.review.threads == ()
    assert rt.review.doc_id == session_doc_id
    # The first edit after the swap records against the fresh head (0 -> 1).
    rt.selection = caret("q", 0)
    rt.commit(
        Transaction(
            ops=[InsertTextOp(at=pos("q", 8), text="?")],
            selection_after=caret("q", 9),
            origin="command",
        )
    )
    assert rt.can_undo
    assert rt.change_head() == 1
    assert body_text(rt.doc) == ["incoming?"]
    # ...and it undoes only its own entry, leaving the incoming text intact.
    rt.undo()
    assert body_text(rt.doc) == ["incoming"]


# ---------------------------------------------------------------------------


def test_commit_resolution_lands_without_a_view_gate() -> None:
    probe = Probe()
    rt = make_rt(probe=probe, mode="view")
    res = Resolution(
        ops=(InsertTextOp(at=pos("p", 5), text="!"),),
        review_ops=(AddThreadOp(t=thread()),),
    )
    rt.commit_resolution(res)
    assert body_text(rt.doc) == ["hello!"]  # a resolution lands in view mode
    assert len(rt.review.threads) == 1
    assert rt.can_undo


def test_commit_resolution_none_is_a_noop() -> None:
    probe = Probe()
    rt = make_rt(probe=probe)
    rt.commit_resolution(None)
    assert body_text(rt.doc) == ["hello"]
    assert probe.calls == []


def test_record_review_only_adds_a_thread_as_one_undoable_entry() -> None:
    probe = Probe()
    rt = make_rt(probe=probe)
    rt.record_review_only([AddThreadOp(t=thread())])
    assert len(rt.review.threads) == 1
    assert rt.can_undo
    assert "notify_review_changed" in probe.calls
    assert "refresh_review_decorations" in probe.calls
    assert "relayout" not in probe.calls  # decorations repaint only
    rt.undo()
    assert rt.review.threads == ()  # one entry reverses the record
    assert not rt.can_undo


def test_record_review_only_empty_ops_is_a_noop() -> None:
    probe = Probe()
    rt = make_rt(probe=probe)
    rt.record_review_only([])
    assert rt.review.threads == ()
    assert not rt.can_undo
    assert probe.calls == []


# ---------------------------------------------------------------------------


def test_add_comment_anchors_a_thread_on_the_ordered_selection_range() -> None:
    probe = Probe()
    rt = make_rt(probe=probe, user=ALICE)
    rt.selection = DocSelection(anchor=pos("p", 5), focus=pos("p", 2))  # reversed
    body = (Run(text="nit", style=CHAR),)
    thread_id = rt.add_comment(body, mentions=[BOB])
    assert thread_id is not None
    assert len(rt.review.threads) == 1
    t = rt.review.threads[0]
    assert t.id == thread_id
    assert t.anchor == ReviewAnchor(start=pos("p", 2), end=pos("p", 5))  # ordered
    assert t.status == "open"
    assert len(t.comments) == 1
    c = t.comments[0]
    assert c.author == ALICE
    assert c.body == body
    assert c.created_at == probe.clock  
    assert c.mentions == (BOB,)
    assert "ordered_selection_range" in probe.calls
    assert probe.envelopes[0].op.type == "addThread"
    assert rt.can_undo


def test_add_comment_returns_none_in_view_mode_or_without_a_selection() -> None:
    probe = Probe()
    rt = make_rt(probe=probe, mode="view")
    rt.selection = caret("p", 0)
    assert rt.add_comment((Run(text="x", style=CHAR),)) is None
    assert rt.review.threads == ()
    # Edit mode with no selection has no range.
    bare = make_rt()
    assert bare.add_comment((Run(text="x", style=CHAR),)) is None
    assert bare.review.threads == ()


def test_reply_and_resolve_route_through_record_review_only() -> None:
    probe = Probe()
    rt = make_rt(probe=probe, user=ALICE)
    rt.selection = caret("p", 1)
    thread_id = rt.add_comment((Run(text="q", style=CHAR),))
    assert thread_id is not None
    rt.reply_to_comment(thread_id, (Run(text="a", style=CHAR),))
    assert len(rt.review.threads[0].comments) == 2
    rt.resolve_thread(thread_id)
    assert rt.review.threads[0].status == "resolved"
    rt.resolve_thread(thread_id, resolved=False)
    assert rt.review.threads[0].status == "open"
    assert len(probe.envelopes) == 4  # add + reply + resolve + reopen
    # View mode: recordReviewOnly's own gate drops a reply too.
    seeded = replace(empty_review("d"), threads=(thread(),))
    view = make_rt(mode="view", review=seeded)
    view.reply_to_comment("t1", (Run(text="z", style=CHAR),))
    assert len(view.review.threads[0].comments) == 1


def test_remove_thread_deletes_the_whole_thread_review_only() -> None:
    """Delete Comment (the review pane's new Delete button): one
    ``removeThread`` op through ``record_review_only``, the thread gone from
    the layer, and - like add/reply - an inert no-op in view mode.
    """
    probe = Probe()
    rt = make_rt(probe=probe, user=ALICE)
    rt.selection = caret("p", 1)
    thread_id = rt.add_comment((Run(text="q", style=CHAR),))
    assert thread_id is not None
    rt.remove_thread(thread_id)
    assert rt.review.threads == ()
    assert probe.envelopes[-1].op.type == "removeThread"
    seeded = replace(empty_review("d"), threads=(thread(),))
    view = make_rt(mode="view", review=seeded)
    view.remove_thread("t1")
    assert len(view.review.threads) == 1


# ---------------------------------------------------------------------------


def test_apply_remote_ops_rebases_selection_without_recording() -> None:
    probe = Probe()
    rt = make_rt(probe=probe)
    rt.selection = caret("p", 2)
    first = rt.doc.blocks[0]
    assert isinstance(first, Paragraph)
    rt.last_edit_new_paragraphs = {"p": first}
    rt.last_edit_split = ("p", "q")
    rt.apply_remote_ops([InsertTextOp(at=pos("p", 0), text="XY")])
    assert body_text(rt.doc) == ["XYhello"]
    assert rt.selection == caret("p", 4)  # local caret mapped forward
    assert rt.last_edit_new_paragraphs is None  # local preview map is stale
    assert rt.last_edit_split is None
    assert not rt.can_undo  # a user can't undo a peer's edit
    assert rt.change_log() == ()  # the server's log already holds it
    assert "notify_review_changed" in probe.calls  # ops.length > 0
    assert "mirror_sync" in probe.calls
    # Empty batch ⇒ no review notification, but the pipeline still runs.
    probe.calls.clear()
    rt.apply_remote_ops([])
    assert "notify_review_changed" not in probe.calls
    assert "relayout" in probe.calls


def test_peer_presence_repaints_and_rebases_carets() -> None:
    probe = Probe()
    rt = make_rt(probe=probe)
    rt.set_peer_presence("site-b", BOB, caret("p", 3))
    assert probe.calls.count("paint_remote_carets") == 1
    assert rt._remote_peers["site-b"].color == color_for_id("u-bob")
    rt.run_ops([InsertTextOp(at=pos("p", 0), text="XY")])
    assert rt._remote_peers["site-b"].selection == caret("p", 5)

    rt.set_peer_presence("site-c", None, None)
    assert rt._remote_peers["site-c"].color == color_for_id("site-c")
    assert rt._remote_peers["site-c"].selection is None
    rt.remove_peer("site-b")
    assert "site-b" not in rt._remote_peers
    assert probe.calls.count("paint_remote_carets") == 3
    rt.remove_peer("missing")  
    assert probe.calls.count("paint_remote_carets") == 4


def test_remote_review_op_and_seed_review_repaint_the_overlay() -> None:
    probe = Probe()
    rt = make_rt(probe=probe)
    rt.apply_remote_review_op(AddThreadOp(t=thread()))
    assert len(rt.review.threads) == 1
    assert "notify_review_changed" in probe.calls
    assert "refresh_review_decorations" in probe.calls
    seed = replace(empty_review("d"), suggestions=(suggestion(),))
    rt.seed_review(seed)
    assert rt.review is seed
    assert probe.reviews[-1] is seed


# ---------------------------------------------------------------------------


def test_set_mode_gates_on_allowed_modes_and_short_circuits() -> None:
    probe = Probe()
    rt = make_rt(probe=probe, mode="edit", allowed_modes=("edit", "suggest"))
    assert rt.set_mode("view") is False
    assert rt.mode == "edit"
    assert probe.calls == []  # rejected before any seam ran
    assert rt.set_mode("edit") is True  # same mode short-circuit
    assert probe.calls == []
    assert rt.set_mode("suggest") is True
    assert rt.mode == "suggest"
    assert "exit_crop_session" in probe.calls  # end crop before the switch
    assert "update_comment_affordance" in probe.calls
    assert "on_mode_changed" in probe.calls
    assert "notify_change" in probe.calls


def test_set_mode_clears_pending_style_and_hides_comment_ui_outside_suggest() -> None:
    probe = Probe()
    rt = make_rt(probe=probe)
    rt.pending_style = {"bold": True}
    rt.set_mode("suggest")
    assert rt.pending_style is None
    assert "hide_comment_ui" not in probe.calls  # suggest KEEPS the chip
    probe.calls.clear()
    rt.set_mode("edit")
    assert "hide_comment_ui" in probe.calls


# ---------------------------------------------------------------------------


def test_toggle_style_over_a_range_dispatches_a_restyle() -> None:
    rt = make_rt()
    rt.selection = DocSelection(anchor=pos("p", 0), focus=pos("p", 5))
    rt.toggle_style("bold")
    assert body_text(rt.doc) == ["hello"]  # text untouched
    block = block_by_id(rt.doc, "p")
    assert block is not None
    assert block.runs[0].style.bold is True
    assert rt.pending_style is None  # the range path never stages pending


def test_toggle_style_at_a_collapsed_caret_stages_the_pending_style() -> None:
    probe = Probe()
    rt = make_rt(probe=probe)
    rt.selection = caret("p", 3)
    rt.toggle_style("bold")
    assert rt.pending_style == {"bold": True}
    assert probe.announcements == ["bold on"]
    rt.toggle_style("bold")  # effective now True ⇒ flips back off
    assert rt.pending_style == {"bold": False}
    assert probe.announcements == ["bold on", "bold off"]
    assert probe.calls.count("notify_change") == 2

    # while the announcement echoes the original key.
    rt.toggle_style("smallCaps")
    assert rt.pending_style == {"bold": False, "small_caps": True}
    assert probe.announcements[-1] == "smallCaps on"


def test_toggle_style_without_a_selection_is_a_noop() -> None:
    probe = Probe()
    rt = make_rt(probe=probe)
    rt.toggle_style("bold")
    assert rt.pending_style is None
    assert probe.calls == []


# ---------------------------------------------------------------------------


def test_change_recorder_records_heads_and_forwards_to_the_sink() -> None:
    sunk: list[Any] = []
    rec = ChangeRecorder("doc-7", sunk.append)
    assert rec.head() == 0
    assert rec.changes() == []
    op = InsertTextOp(at=pos("p", 0), text="x")
    assert rec.record([], "command", None, 5) is None  # empty ops ⇒ no Change
    ch = rec.record([op], "typing", caret("p", 1), 1234)
    assert ch is not None
    assert (ch.doc_id, ch.origin, ch.ts) == ("doc-7", "typing", 1234)
    assert ch.base_version == 0 and ch.seq == 0  # tentative-local version
    assert ch.site_id == current_site_id()
    assert ch.ops == (op,)
    assert ch.selection_after == caret("p", 1)
    assert rec.head() == 1
    assert sunk == [ch]  # sink fired once
    ch2 = rec.record([op], "command", None, 1235)
    assert ch2 is not None
    assert (ch2.base_version, ch2.seq) == (1, 1)
    assert rec.head() == 2
    assert len(rec.changes()) == 2
    rec.changes().clear()  # changes() hands out a copy
    assert len(rec.changes()) == 2


# ---------------------------------------------------------------------------
# Mode matrix - the four mutation gates x three modes.
# Mode matrix - the four mutation gates x three modes.
# intercepts commit only; undo/redo bypass commit entirely).


@pytest.mark.parametrize("mode", ["edit", "suggest", "view"])
@pytest.mark.parametrize("action", ["commit", "undo", "redo", "record_review_only"])
def test_mode_gate_matrix(action: str, mode: str) -> None:
    """One case per (action, mode): what each gate does in each mode."""
    if action == "commit":
        rt = make_rt(mode=mode)  # type: ignore[arg-type]
        rt.commit(insert_trn())
        if mode == "view":
            assert body_text(rt.doc) == ["hello"]  # dropped whole
            assert not rt.can_undo
            assert rt.change_log() == ()
            assert rt.review.suggestions == ()
        elif mode == "suggest":
            # Intercepted: text really inserted + an overlay record emitted.
            assert body_text(rt.doc) == ["hello!"]
            assert len(rt.review.suggestions) == 1
            assert rt.review.suggestions[0].kind == "insert"
            assert rt.can_undo
        else:
            assert body_text(rt.doc) == ["hello!"]
            assert rt.review.suggestions == ()
            assert rt.can_undo
    elif action == "undo":
        rt = make_rt(mode="edit")
        rt.commit(insert_trn())
        rt.set_mode(mode)  # type: ignore[arg-type]
        rt.undo()
        if mode == "view":
            assert body_text(rt.doc) == ["hello!"]  # gate: nothing popped
        else:
            # undo/redo bypass commit() - suggest mode replays raw inverses.
            assert body_text(rt.doc) == ["hello"]
    elif action == "redo":
        rt = make_rt(mode="edit")
        rt.commit(insert_trn())
        rt.undo()
        rt.set_mode(mode)  # type: ignore[arg-type]
        rt.redo()
        if mode == "view":
            assert body_text(rt.doc) == ["hello"]  # gate: nothing replayed
        else:
            assert body_text(rt.doc) == ["hello!"]
    else:  # record_review_only
        rt = make_rt(mode=mode)  # type: ignore[arg-type]
        rt.record_review_only([AddThreadOp(t=thread())])
        if mode == "view":
            assert rt.review.threads == ()
            assert not rt.can_undo
        else:
            assert len(rt.review.threads) == 1
            assert rt.can_undo
