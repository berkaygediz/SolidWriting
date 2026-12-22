# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Cold-pass navigation: a far jump survives the progressive pass.

The extent estimate lets the scrollbar reach a document tail that has no page boxes yet, and
each partial publish re-trims the scene - so during a cold pass a jump would be silently
clamped back to the top (or parked in the un-boxed void) and never re-applied: visible content
stayed at page 0 for the whole pass. These tests pin the contract:
"""

from __future__ import annotations

import math
import time
from dataclasses import replace
from typing import Any

from e2e_helpers import CHAR, PARA, char_key, doc_of, place_caret, send
from e2e_helpers import build as build  # noqa: F401 - fixture re-export

from solidwriting.layout.engine import _layout_band
from solidwriting.layout.prepare_cache import PrepareCache
from solidwriting.model.document import Paragraph, Run, TabStop

#: Big enough that the cold pass outlives the in-test pumps (small documents
#: finish inside a few turns and would let the assertions race past the pass).
_COLD_BLOCKS = 900


def _pump(qapp: Any, turns: int = 1) -> None:
    for _ in range(turns):
        qapp.processEvents()


def _drive_until(qapp: Any, predicate: Any, timeout: float) -> bool:
    """Pump event-loop turns until ``predicate()`` or the deadline."""
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        if predicate():
            return True
        qapp.processEvents()
        time.sleep(0.005)
    return bool(predicate())


def _park_max(editor: Any) -> float:
    """Scene Y up to which the viewport can sit on materialized content."""
    view = editor.view
    viewport = view.viewport()
    top_y = view.mapToScene(viewport.rect().topLeft()).y()
    bottom_y = view.mapToScene(viewport.rect().bottomLeft()).y()
    view_h = abs(bottom_y - top_y)
    return max(0.0, editor.view.layer.covered_bottom() - view_h)


def _bottom_y(editor: Any) -> float:
    view = editor.view
    return view.mapToScene(view.viewport().rect().bottomLeft()).y()


def test_a_cold_far_jump_is_not_reverted_by_the_first_partial_publish(
    build: Any,
    qapp: Any,
) -> None:
    """Defect A: a partial tree replace clamps the jump; intent must hold.

    The cold pass publishes only closed pages, so the first partial
    not shrinks the prefix scene to one page - it may keep the same box
    count. The clamp moment is still the tree replace itself, so the test
    anchors on that identity change instead of a box-count drop.
    """
    editor = build(doc=doc_of(*[f"para {i}" for i in range(_COLD_BLOCKS)]), ribbon=False)
    bar = editor.view.verticalScrollBar()
    assert editor._layout_complete is False, "900 blocks -> progressive pass"
    prefix_tree = editor.view.layer._tree

    # Jump BEFORE the first partial publish (the moment take-2 lost it).
    target = bar.maximum()
    assert target > 0
    bar.setValue(target)
    # Pinned to the bottom = "the end" (infinity), not the prefix-scene value.
    assert editor._scroll_intent is not None and math.isinf(
        editor._scroll_intent
    ), "jump captured as the end intent"
    # Parked at (or before) the frontier - never resting in the void.
    assert bar.value() <= _park_max(editor) + 1.0

    # Drive until the first partial publish replaces the prefix tree: that
    # replace is the clamp moment. Anchoring on the event (not a pump count)
    # keeps the assertion independent of how many ticks one processEvents
    # drains.
    assert _drive_until(
        qapp,
        lambda: editor.view.layer._tree is not prefix_tree,
        timeout=30.0,
    ), "the first partial publish must replace the prefix tree"
    # The request survived the trim, and the viewport still sits on content.
    assert editor._scroll_intent is not None and math.isinf(
        editor._scroll_intent
    ), "clamp did not eat the intent"
    assert bar.value() <= _park_max(editor) + 1.0, "never parked past the frontier"
    assert (
        _bottom_y(editor) <= editor.view.layer.covered_bottom() + 1.0
    ), "viewport bottom never reaches past materialized content"


def test_the_jump_lands_once_the_frontier_reaches_it(
    build: Any,
    qapp: Any,
) -> None:
    """Defect B: jump into the estimated void; land on the last page at the end.

    The engine's own estimate engages on a timing-dependent guard (done>=64
    AND flow pages>0), which a fast pass can outrun - so the test stretches
    the scene through the very API that implements the estimate. The scene
    condition (far more extent than boxes) is what creates the void; the
    capture/park/land code under test is untouched production logic.
    """
    editor = build(doc=doc_of(*[f"para {i}" for i in range(_COLD_BLOCKS)]), ribbon=False)
    bar = editor.view.verticalScrollBar()
    assert editor._layout_complete is False, "900 blocks -> progressive pass"

    editor.view.layer.set_page_estimate(10_000)
    far_end = bar.maximum()
    assert far_end > editor.view.layer.covered_bottom(), "scene stretched past boxes"
    bar.setValue(far_end)
    # Synchronous capture - no event-loop turn has run yet, pass still live.
    # Pinned to the bottom = "the end": infinity rides on until install
    # clamps it to the REAL end instead of landing at the estimate's spot.
    assert editor._scroll_intent is not None and math.isinf(
        editor._scroll_intent
    ), "the far jump is on record as the end intent"
    assert bar.value() <= _park_max(editor) + 1.0, "parked, not in the void"

    # A few publishes ride by: never park past the frontier while the
    # intent is still ahead of it.
    for _ in range(3):
        qapp.processEvents()
        assert bar.value() <= _park_max(editor) + 1.0
        if editor._layout_complete:
            break

    assert _drive_until(
        qapp, lambda: editor._layout_complete, timeout=60.0
    ), "progressive pass must finish"
    # Installed: intent cleared, viewport on the last page - never blank.
    assert editor._scroll_intent is None
    assert (
        _bottom_y(editor) >= editor.view.layer.covered_bottom() - 2.0
    ), "the far jump completed onto the materialized last page"


def test_a_backward_scroll_mid_pass_stays_put(
    build: Any,
    qapp: Any,
) -> None:
    """A later backward request replaces the pending far target."""
    editor = build(doc=doc_of(*[f"para {i}" for i in range(_COLD_BLOCKS)]), ribbon=False)
    bar = editor.view.verticalScrollBar()
    assert editor._layout_complete is False, "900 blocks -> progressive pass"

    bar.setValue(bar.maximum())
    assert editor._scroll_intent is not None
    bar.setValue(0)
    assert editor._scroll_intent == 0.0, "backward scroll replaces the intent"
    assert bar.value() == 0

    assert _drive_until(
        qapp, lambda: editor._layout_complete, timeout=60.0
    ), "progressive pass must finish"
    assert bar.value() == 0, "the backward position survived completion"
    assert editor._scroll_intent is None


def test_a_warm_document_scrolls_immediately_without_intent(
    build: Any,
    qapp: Any,
) -> None:
    """Small document = no progressive pass: plain scrolling, no parking."""
    editor = build(doc=doc_of(*[f"para {i}" for i in range(40)]), ribbon=False)
    _pump(qapp, 3)
    assert editor._layout_complete is True, "40 blocks lay out synchronously"
    bar = editor.view.verticalScrollBar()
    target = bar.maximum()
    assert target > 0, "the scene spans more than the viewport"
    bar.setValue(target)
    assert bar.value() == target, "warm jump lands immediately"
    assert editor._scroll_intent is None, "warm scrolls never arm the hold"


def test_the_startup_caret_seed_does_not_steal_a_navigated_view(
    build: Any,
    qapp: Any,
) -> None:
    """Ready fires only when the cold pass ends - the seed must not yank back.

    The startup caret lands on block 0; revealing it from a view the reader
    has already jumped through scrolls the viewport onto the caret's own
    coordinates (measured as a jump back to y=198 on a 707-page document).
    The caret is still placed - only the reveal is suppressed.
    """
    editor = build(doc=doc_of(*[f"para {i}" for i in range(_COLD_BLOCKS)]), ribbon=False)
    bar = editor.view.verticalScrollBar()
    assert editor._layout_complete is False, "900 blocks -> progressive pass"

    bar.setValue(bar.maximum())
    far = bar.value()
    assert far > 0

    editor._seed_initial_caret()

    assert editor.runtime.selection is not None, "the caret is still placed"
    assert bar.value() == far, "the seed never moves a navigated view"


def test_a_keystroke_during_a_cold_pass_restarts_instead_of_freezing(
    build: Any,
    qapp: Any,
) -> None:
    """A mid-pass edit restarts the pass; it never runs a full sync layout.

    The old path (_seam_relayout) cancelled the pass and laid the WHOLE
    document out synchronously inside the keystroke: measured 35.55s on the
    18615-block schema document. The contract: the keystroke returns with
    the edited prefix on screen, NO inline pass restart (debounced to the
    quiet window - one restart per typing burst instead of one per key) and
    the document still incomplete.
    """
    from solidwriting.model.document import Paragraph

    editor = build(doc=doc_of(*[f"para {i}" for i in range(_COLD_BLOCKS)]), ribbon=False)
    assert editor._layout_complete is False, "900 blocks -> progressive pass"

    target = next(
        b for b in editor.runtime.doc.blocks if isinstance(b, Paragraph)
    )
    place_caret(editor, target.id, 0)
    assert editor.runtime.selection is not None

    # One keystroke, timed by the round-trip itself: it must return while
    # the layout is STILL progressive (the frozen path completed it inline).
    send(editor, char_key("x"))

    assert (
        editor._layout_complete is False
    ), "the keystroke must not have run a full sync layout"
    assert editor._layout_pass is None, "the pass restart is debounced, not inline"
    assert editor._cold_restart_timer.isActive(), "the quiet window arms the restart"
    assert editor.view.layer.page_box_count() >= 1, "the edited prefix is on screen"

    assert _drive_until(
        qapp, lambda: editor._layout_complete, timeout=60.0
    ), "the restarted pass must finish"
    assert len(editor.tree.pages) > 0, "the final tree is complete"


def test_the_startup_caret_is_seeded_while_the_pass_still_runs(
    build: Any,
    qapp: Any,
) -> None:
    """The writing caret appears within the first tick, not at pass end.

    Readiness still fires only at completion; the seed itself is scheduled
    when the pass starts, so a cold open is typeable immediately.
    """
    editor = build(doc=doc_of(*[f"para {i}" for i in range(_COLD_BLOCKS)]), ribbon=False)
    assert editor._layout_complete is False, "900 blocks -> progressive pass"
    assert editor.runtime.selection is None, "no caret before the pass starts"

    # The 900-block pass can finish in a single fast tick under full-suite
    # load, which would make this test assert a transient state it had
    # already missed. Hold the pass start instead of depending on slice
    # timing; the contract under test is that _finish_progressive_layout
    # schedules the caret while completion is still False.
    editor._cancel_progressive_pass()
    editor._pass_start_pending = False
    editor._progressive_start_timer.stop()
    editor._progressive_start_timer.timeout.disconnect()
    editor._progressive_start_timer.timeout.connect(lambda: None)
    editor._finish_progressive_layout()
    assert editor._layout_pass is None, "the held pass must not run"

    assert _drive_until(
        qapp,
        lambda: editor.runtime.selection is not None
        and not editor._layout_complete,
        timeout=15.0,
    ), "the caret must be placed while the pass is still running"


def test_the_pass_yields_to_recent_interaction_and_resumes_at_full_speed(
    build: Any,
    qapp: Any,
) -> None:
    """The re-arm delay is nonzero only while the user is active."""
    editor = build(doc=doc_of(*[f"para {i}" for i in range(40)]), ribbon=False)
    _pump(qapp, 3)
    assert editor._layout_complete is True, "40 blocks lay out synchronously"

    editor._last_input_at = time.perf_counter()
    assert editor._progressive_rearm_delay() > 0, "recent input -> the tick yields"

    editor._last_input_at = time.perf_counter() - 10.0
    assert editor._progressive_rearm_delay() == 0.0, "quiet input -> full speed"


def test_a_post_completion_keystroke_reflows_in_the_background(
    build: Any,
    qapp: Any,
) -> None:
    """An edit on a completed large doc never runs a full sync layout.

    The old path (_seam_relayout) laid the WHOLE document out synchronously
    inside the keystroke once the doc was complete: measured 4.02s / 6.98s per
    keystroke and 2.50s for a header/footer change on the 300k-block doc. The
    contract: the keystroke returns immediately with the OLD tree still on
    screen (no collapse) and a background re-flow running; the completed tree is
    installed byte-identically at the end.
    """
    from solidwriting.model.document import Paragraph

    editor = build(doc=doc_of(*[f"para {i}" for i in range(_COLD_BLOCKS)]), ribbon=False)
    assert _drive_until(
        qapp, lambda: editor._layout_complete, timeout=60.0
    ), "the cold pass must finish first"
    before_pages = len(editor.tree.pages)
    assert before_pages > 0

    target = next(b for b in editor.runtime.doc.blocks if isinstance(b, Paragraph))
    place_caret(editor, target.id, 0)
    send(editor, char_key("x"))

    # The keystroke returns with a BACKGROUND re-flow: the OLD tree is retained
    # (no prefix collapse) and the document reads incomplete while it runs.
    assert editor._async_reflow is True, "the edit started a background re-flow"
    assert editor._layout_complete is False, "no full sync layout ran inline"
    assert len(editor.tree.pages) == before_pages, "the old tree stayed on screen"
    # The pass start is deferred to the next event-loop turn.
    assert editor._pass_start_pending is True, "the pass start is deferred"
    assert editor._layout_pass is None, "no slice ran inside the keystroke"
    for _ in range(50):
        qapp.processEvents()
        if editor._layout_pass is not None:
            break
    assert editor._layout_pass is not None, "the background re-flow is live"

    assert _drive_until(
        qapp, lambda: editor._layout_complete and not editor._async_reflow, timeout=60.0
    ), "the background re-flow must finish"
    assert len(editor.tree.pages) > 0, "the final tree is complete"


def test_a_warm_re_flow_adopts_the_prior_prefix_instead_of_re_flowing_from_block_0(
    build: Any,
    qapp: Any,
) -> None:
    """A warm re-flow reuses the prior pass's prefix pages as objects.

    Every sliced pass would take the budget branch of the flow driver -
    prev_art = None, flow_cursor = 0 - so each keystroke on a completed large
    document re-flowed the WHOLE document from block 0 (the user's "herhangi
    bir yere harf metin yazmam sıfırdan 1. sayfadan ölçmeye başlıyor"). The
    contract: an edit deep in the document keeps the pages before the edit
    as the SAME objects from the prior pass (prefix adoption) instead of
    rebuilding every page.
    """
    from solidwriting.model.document import Paragraph

    editor = build(doc=doc_of(*[f"para {i}" for i in range(_COLD_BLOCKS)]), ribbon=False)
    assert _drive_until(
        qapp, lambda: editor._layout_complete, timeout=60.0
    ), "the cold pass must finish first"
    before_ids = {id(p) for p in editor.tree.pages}
    assert len(before_ids) > 0

    # Deep in the document: everything before it must survive as objects.
    target = next(
        b for b in editor.runtime.doc.blocks[600:] if isinstance(b, Paragraph)
    )
    place_caret(editor, target.id, 0)
    send(editor, char_key("x"))
    assert editor._async_reflow is True, "the edit started a background re-flow"

    assert _drive_until(
        qapp,
        lambda: editor._layout_complete and not editor._async_reflow,
        timeout=60.0,
    ), "the warm re-flow must finish"
    after = editor.tree.pages
    assert len(after) > 0, "the final tree is complete"
    reused = sum(1 for p in after if id(p) in before_ids)
    assert reused > 0, (
        "pages before the edit were adopted from the prior pass "
        f"(0 of {len(after)} reused - the pass re-flowed from block 0)"
    )


def test_a_cold_keystroke_keeps_the_far_jump_and_defers_the_restart(
    build: Any,
    qapp: Any,
) -> None:
    """Far-jump half: a mid-pass keystroke not eats the intent.

    Measured on the 707-page schema document (user report: "typing at the end
    throws me back to page 1"): the cold-restart branch swapped the scene to
    the 400-block prefix UNGUARDED, the scrollbar clamp that follows reached
    _on_scroll_intent as fake user input, and the far target was overwritten
    with the collapsed value - the view stuck at page 1 for the whole typing
    burst while the caret sat unseen at the frontier. The contract: the
    keystroke keeps the viewport ON THE CARET'S FRONTIER (never collapses to
    page 1), defers the pass restart to the quiet window (one restart per
    burst, not per key), and the view rides on to the real end at completion.
    """
    from solidwriting.model.document import Paragraph
    from solidwriting.ui.main_window import PROGRESSIVE_LAYOUT_BLOCKS

    editor = build(doc=doc_of(*[f"para {i}" for i in range(_COLD_BLOCKS)]), ribbon=False)
    bar = editor.view.verticalScrollBar()
    assert editor._layout_complete is False, "900 blocks -> progressive pass"

    # The reader CLICKED at the materialized frontier (the only content they
    # can see mid-pass), so the caret sits on the last prefix block - then
    # drags the scrollbar to the estimate-stretched end and types there.
    prefix_last = next(
        b
        for b in reversed(editor.runtime.doc.blocks[:PROGRESSIVE_LAYOUT_BLOCKS])
        if isinstance(b, Paragraph)
    )
    place_caret(editor, prefix_last.id, 0)
    bar.setValue(bar.maximum())
    assert editor._scroll_intent is not None and math.isinf(
        editor._scroll_intent
    ), "the far jump is on record as the end intent"

    send(editor, char_key("x"))

    assert (
        editor._layout_pass is None
    ), "the pass restart is deferred to the quiet window"
    assert editor._cold_restart_timer.isActive(), "the quiet window arms the restart"
    # The caret-follow after the prefix swap must keep the viewport on the
    # caret's frontier - the pre-fix clamp threw it back to page 1 (measured:
    # value 617/552520 = inside page 1 while the caret sat at the frontier).
    assert bar.value() > 2 * editor.view.viewport().height(), (
        f"the viewport collapsed toward page 1 (value={bar.value()} - the "
        "prefix swap's clamp ate the reader's position)"
    )
    assert bar.value() <= _park_max(editor) + 1.0, "parked on materialized content"

    assert _drive_until(
        qapp, lambda: editor._layout_complete, timeout=60.0
    ), "the deferred pass must finish"
    assert (
        bar.value() > 2 * editor.view.viewport().height()
    ), "the view never collapsed to page 1 through completion"


def test_a_background_reflows_never_restarts_the_page_counter(
    build: Any,
    qapp: Any,
) -> None:
    """Counter half: the footer stays at "Page X of Y" while a
    post-completion reflow runs.

    The user's report: the bottom-left counter restarted from zero on every
    keystroke ("processed page count re-renders the whole document from 0")
    - every async reflow tick republished the progressive "… N pages · …"
    countdown even though the OLD tree stayed on screen. The contract: the
    reflow is background work the reader never has to watch; the footer keeps
    reading "Page X of Y" throughout.
    """
    from solidwriting.model.document import Paragraph

    editor = build(doc=doc_of(*[f"para {i}" for i in range(_COLD_BLOCKS)]), ribbon=False)
    assert _drive_until(
        qapp, lambda: editor._layout_complete, timeout=60.0
    ), "the cold pass must finish first"

    target = next(b for b in editor.runtime.doc.blocks if isinstance(b, Paragraph))
    place_caret(editor, target.id, 0)
    send(editor, char_key("x"))
    assert editor._async_reflow is True, "the edit started a background re-flow"

    # Several reflow turns: the footer must never fall back to the counting
    # text (the "… N pages · …" form restarts the count the reader watches).
    for _ in range(5):
        qapp.processEvents()
        text = editor.page_item.text()
        assert "·" not in text, f"the counter restarted: {text!r}"
        assert not text.endswith("pages"), f"the bare counting form returned: {text!r}"

    assert _drive_until(
        qapp,
        lambda: editor._layout_complete and not editor._async_reflow,
        timeout=60.0,
    ), "the background re-flow must finish"
    # The installed tree's footer flip rides singleShot(0) turns after the
    # pass closes - pump them out before reading the counter back.
    assert _drive_until(
        qapp,
        lambda: editor.page_item.text().startswith("Page"),
        timeout=10.0,
    ), "the footer reads the page once the tree installs"


def test_a_keystroke_in_the_install_gap_keeps_the_full_tree(
    build: Any,
    qapp: Any,
) -> None:
    """Install-gap half: a keystroke between install and finisher never collapses the tree.

    The install chain runs _install_progressive_tree (swaps in the full tree, clears
    _async_reflow) then _finish_progressive_refreshes (flips _layout_complete) via
    singleShot(0) turns. During those turns BOTH routing flags are False while the full tree
    is on screen: a keystroke there would compute cold_pass=True and re-install the 400-block
    PREFIX tree (11 pages of schema sample), which the stale finisher then sealed as
    "complete" - the user saw "Page 11 of 11" and a 3-4s reflow. The contract: the keystroke
    """
    from solidwriting.model.document import Paragraph

    editor = build(doc=doc_of(*[f"para {i}" for i in range(_COLD_BLOCKS)]), ribbon=False)
    assert _drive_until(
        qapp, lambda: editor._layout_complete, timeout=60.0
    ), "the cold pass must finish first"
    before_pages = len(editor.tree.pages)
    assert before_pages > 0

    # Enter the gap: full tree on screen, routing flags both False.
    editor._layout_complete = False
    editor._async_reflow = False
    editor._install_progressive_tree()
    assert editor._install_chain_pending is True, "the gap marker arms"

    target = next(b for b in editor.runtime.doc.blocks if isinstance(b, Paragraph))
    place_caret(editor, target.id, 0)
    send(editor, char_key("x"))

    # The keystroke must NOT have collapsed the tree to the prefix.
    assert len(editor.tree.pages) == before_pages, (
        "the gap keystroke collapsed the tree to the prefix "
        f"({len(editor.tree.pages)} pages vs {before_pages})"
    )
    assert editor._async_reflow is True, "the gap keystroke routed async"
    assert editor._install_chain_pending is True, "the gap marker stays armed"
    assert editor._layout_complete is False, "no premature completion"

    # The background re-flow must finish and install the full tree.
    assert _drive_until(
        qapp,
        lambda: editor._layout_complete and not editor._async_reflow,
        timeout=60.0,
    ), "the background re-flow must finish"
    assert len(editor.tree.pages) == before_pages, "the full tree survived"
    assert (
        editor._install_chain_pending is False
    ), "the gap marker clears at the finisher"
    assert _drive_until(
        qapp,
        lambda: editor.page_item.text().startswith("Page"),
        timeout=10.0,
    ), "the footer reads the page once the tree installs"


def test_a_keystroke_during_a_warm_mount_reflows_in_the_background(
    build: Any,
    qapp: Any,
) -> None:
    """Warm-mount half: typing during a warm cache-hit mount never freezes.

    A warm mount installs the full tree from the page cache
    (_cache_tree_installed=True) while a cache-warming pass still runs. A
    keystroke there would fall through to the FULL SYNC layout (measured
    as a 1-4s freeze on the 707-page document). The contract: the keystroke
    routes async - the windowed tree stays on screen and the re-flow runs
    in the background.
    """
    from solidwriting.model.document import Paragraph

    editor = build(doc=doc_of(*[f"para {i}" for i in range(_COLD_BLOCKS)]), ribbon=False)
    assert _drive_until(
        qapp, lambda: editor._layout_complete, timeout=60.0
    ), "the cold pass must finish first"
    before_pages = len(editor.tree.pages)

    # Simulate a warm cache-hit mount: full tree installed, cache flag set.
    editor._layout_complete = False
    editor._cache_tree_installed = True

    target = next(b for b in editor.runtime.doc.blocks if isinstance(b, Paragraph))
    place_caret(editor, target.id, 0)
    send(editor, char_key("x"))

    assert editor._async_reflow is True, "the warm keystroke routed async"
    assert (
        len(editor.tree.pages) == before_pages
    ), "the windowed tree stayed on screen"
    assert editor._layout_complete is False, "no full sync layout ran inline"

    assert _drive_until(
        qapp,
        lambda: editor._layout_complete and not editor._async_reflow,
        timeout=60.0,
    ), "the background re-flow must finish"


def test_a_typing_burst_never_restarts_the_live_reflow_pass(
    build: Any,
    qapp: Any,
) -> None:
    """Coalescing: keys during a live re-flow never cancel it.

    Measured on the 100k-block doc (user report: every keystroke costs
    5-10s at 29k pages): each key landing while a pass was live closed
    the engine generator - paying its gc.collect(2) debt inside the
    keystroke (3344ms measured) - and started a fresh pass (621-1186ms
    first slice), so rapid typing paid a full cancel + restart per key.
    The contract: the keystroke lands in the coalesced early return, the
    SAME pass object survives the burst, and the re-flow finishes on the
    document as it stands when the burst went quiet.
    """
    from solidwriting.model.document import Paragraph

    editor = build(doc=doc_of(*[f"para {i}" for i in range(_COLD_BLOCKS)]), ribbon=False)
    assert _drive_until(
        qapp, lambda: editor._layout_complete, timeout=60.0
    ), "the cold pass must finish first"
    before_pages = len(editor.tree.pages)

    target = next(b for b in editor.runtime.doc.blocks if isinstance(b, Paragraph))
    place_caret(editor, target.id, 0)
    send(editor, char_key("a"))
    assert editor._async_reflow is True, "the first key opened the re-flow"
    # The pass is created on the next event-loop turn so a burst
    # never pays the first slice (510-809ms at 100k blocks) inside a key.
    assert editor._pass_start_pending is True, "the pass start is deferred"
    assert editor._layout_pass is None, "no slice ran inside the keystroke"
    for _ in range(50):
        qapp.processEvents()
        if editor._layout_pass is not None:
            break
    live_pass = editor._layout_pass
    assert live_pass is not None, "the re-flow pass went live"

    # No event-loop turn between the keys: the pass cannot have finished,
    # so a cancel+restart would show up as a DIFFERENT generator object.
    send(editor, char_key("b"))
    assert editor._layout_pass is live_pass, (
        "the burst key cancelled and restarted the pass "
        "(coalescing broken - measured pre-fix: 3344ms cancel + "
        "1186ms restart inside the keystroke)"
    )
    assert editor._async_reflow is True, "the re-flow stays armed"
    assert editor._layout_complete is False, "no premature completion"
    assert len(editor.tree.pages) == before_pages, (
        "the tree collapsed under the burst "
        f"({len(editor.tree.pages)} pages vs {before_pages})"
    )

    assert _drive_until(
        qapp,
        lambda: editor._layout_complete and not editor._async_reflow,
        timeout=60.0,
    ), "the coalesced re-flow must finish"
    assert len(editor.tree.pages) == before_pages, "the full tree survived"
    assert editor._layout_pass is None, "the pass is consumed at completion"


def test_a_bulk_edit_restarts_the_live_reflow_pass(
    build: Any,
    qapp: Any,
) -> None:
    """A large paste must not coalesce behind the old document snapshot.

    A 64k-page paste lands as one bulk batch. Coalescing it behind the live
    re-flow left the old tree's total on screen for minutes and only a later
    keypress restarted the pass (259k report: total stayed 129,570 until a
    keypress produced 194,663). A bulk edit cancels the stale pass at once.
    """
    from solidwriting.model.document import Paragraph
    from solidwriting.ui.main_window import PROGRESSIVE_BULK_RESTART_OPS

    editor = build(doc=doc_of(*[f"para {i}" for i in range(_COLD_BLOCKS)]), ribbon=False)
    assert _drive_until(
        qapp, lambda: editor._layout_complete, timeout=60.0
    ), "the cold pass must finish first"

    target = next(b for b in editor.runtime.doc.blocks if isinstance(b, Paragraph))
    place_caret(editor, target.id, 0)
    send(editor, char_key("a"))
    assert editor._async_reflow is True, "the first key opened the re-flow"
    for _ in range(50):
        qapp.processEvents()
        if editor._layout_pass is not None:
            break
    stale_pass = editor._layout_pass
    assert stale_pass is not None, "the re-flow pass went live"

    editor.runtime.last_edit_op_count = PROGRESSIVE_BULK_RESTART_OPS
    editor._seam_relayout(editor.runtime.doc)

    assert editor._layout_pass is None, "the stale pass must be cancelled"
    assert editor._pass_start_pending is True, "the fresh pass is deferred"
    assert editor._async_reflow is True, "the re-flow stays armed"
    assert editor._progressive_start_timer.isActive(), (
        "a fresh pass must be scheduled on the next turn"
    )
    assert editor.runtime.last_edit_op_count == 0, (
        "the bulk marker is consumed so a later drag frame cannot restart again"
    )


def test_a_keystroke_defers_the_pass_start_to_the_next_turn(
    build: Any,
    qapp: Any,
) -> None:
    """Deferred pass start: the first slice never runs inside a key.

    Measured at 100k blocks: creating the pass inside the keystroke paid its
    first slice (510-809ms) synchronously, which read as "every key takes
    1-2 seconds" at the user's 29k-page scale. The contract: the key only
    arms the re-flow; the pass is created on the next event-loop turn.
    """
    from solidwriting.model.document import Paragraph

    editor = build(doc=doc_of(*[f"para {i}" for i in range(_COLD_BLOCKS)]), ribbon=False)
    assert _drive_until(
        qapp, lambda: editor._layout_complete, timeout=60.0
    ), "the cold pass must finish first"
    before_pages = len(editor.tree.pages)

    target = next(b for b in editor.runtime.doc.blocks if isinstance(b, Paragraph))
    place_caret(editor, target.id, 0)
    send(editor, char_key("x"))

    assert editor._async_reflow is True, "the key armed the re-flow"
    assert editor._pass_start_pending is True, "the pass start is deferred"
    assert editor._layout_pass is None, "no slice ran inside the keystroke"
    assert len(editor.tree.pages) == before_pages, "the full tree stayed up"

    for _ in range(50):
        qapp.processEvents()
        if editor._layout_pass is not None:
            break
    assert editor._layout_pass is not None, "the next turn created the pass"
    assert editor._pass_start_pending is False, "the deferred start consumed"

    assert _drive_until(
        qapp,
        lambda: editor._layout_complete and not editor._async_reflow,
        timeout=60.0,
    ), "the re-flow must finish"


def test_a_huge_document_skips_the_cache_persist(
    build: Any,
    qapp: Any,
    monkeypatch: Any,
) -> None:
    """A whole-model cache write must not stall a large document.

    Measured at 100k blocks: the page-store daemon pickled the model for
    11.9s and held the GIL while the reader typed (the first key took 3.2s
    and the typed character stayed invisible for 15s). Above
    CACHE_PERSIST_MAX_BLOCKS the optional stores are skipped entirely.
    """
    from solidwriting.ui import main_window as app_module

    editor = build(doc=doc_of(*[f"para {i}" for i in range(_COLD_BLOCKS)]), ribbon=False)
    assert _drive_until(
        qapp, lambda: editor._layout_complete, timeout=60.0
    ), "the cold pass must finish first"

    writes: list[str] = []
    monkeypatch.setattr(app_module, "CACHE_PERSIST_MAX_BLOCKS", 10)
    monkeypatch.setattr(
        app_module, "write_page_cache", lambda **_kwargs: writes.append("page")
    )
    monkeypatch.setattr(
        app_module, "write_engine_cache", lambda **_kwargs: writes.append("engine")
    )
    editor._persist_page_cache()
    editor._persist_engine_cache()
    assert writes == [], "a document above the cap must not start cache writes"


def test_destroy_pays_the_deferred_pass_gc_debt(build: Any, qapp: Any) -> None:
    """Deferred GC payment: suppressed thresholds never outlive the editor.

    A progressive pass suppresses the gen1/gen2 thresholds for the typing
    window and hands its payment to the app instead of collecting inline
    (measured: the inline payment cost 824ms at 18k blocks and up to
    4390ms at 100k blocks, inside the keystroke or the completion turn).
    The contract: while the debt is unpaid the thresholds stay
    suppressed, and destroy() consumes the debt - a leak here would
    silently disable collection for the whole process afterwards.
    """
    import gc

    saved = gc.get_threshold()
    editor = build(doc=doc_of(*[f"para {i}" for i in range(_COLD_BLOCKS)]), ribbon=False)
    # Determinism: the 15s idle timer must not race the payment under test.
    editor._gc_timer.stop()
    try:
        assert _drive_until(
            qapp, lambda: editor._layout_complete, timeout=60.0
        ), "the cold pass must finish first"
        assert editor._pending_pass_gc is not None, (
            "the completed pass handed its payment to the app"
        )
        thr = gc.get_threshold()
        assert thr[1] == 2**31 - 1 and thr[2] == 2**31 - 1, (
            f"thresholds stay suppressed while the debt is unpaid ({thr})"
        )

        editor.destroy()
        assert editor._pending_pass_gc is None, "destroy() consumed the debt"
        thr = gc.get_threshold()
        assert thr[1] != 2**31 - 1 and thr[2] != 2**31 - 1, (
            f"destroy() must restore the thresholds ({thr})"
        )
    finally:
        now = gc.get_threshold()
        if now[1] == 2**31 - 1 or now[2] == 2**31 - 1:
            gc.set_threshold(*saved)


def test_an_edit_inherits_the_paragraph_index_across_identities() -> None:
    """Paragraph index half: the per-edit O(N) rebuild is gone.

    Every edit replaces the Document object, so the identity-keyed paragraph
    index missed on the new document and rebuilt by walking all blocks: 301ms
    at 400k blocks (extrapolating to ~600-900ms at the user's 29k pages) on
    the FIRST block lookup after each keystroke. The contract: an in-place
    same-id paragraph swap inherits the parent index through a parent chain,
    so the new document resolves the edited block in O(1) with the correct
    (edited) paragraph, and the loc-key cache carries over unchanged.
    """
    from solidwriting.model.document import Paragraph
    from solidwriting.model.ops import InsertTextOp, apply_op
    from solidwriting.model.position import DocPosition
    from solidwriting.model.text import block_by_id, block_index_of, text_of_runs

    doc = doc_of(*[f"para {i}" for i in range(3000)])
    target = next(b for b in doc.blocks if isinstance(b, Paragraph))
    index_before = block_index_of(doc, target.id)
    # Warm the parent index the way the editor does (selection/caret lookups)
    # before the first edit - inheritance starts from a live parent node.
    assert block_by_id(doc, target.id) is target

    current = doc
    for step in range(3):
        para = block_by_id(current, target.id)
        assert isinstance(para, Paragraph)
        res = apply_op(
            current,
            InsertTextOp(
                at=DocPosition(block_id=target.id, offset=len(text_of_runs(para.runs))),
                text="x",
            ),
        )
        current = res.doc
        updated = block_by_id(current, target.id)
        assert isinstance(updated, Paragraph)
        assert text_of_runs(updated.runs).endswith("x" * (step + 1)), (
            "the inherited index resolved a stale paragraph "
            f"after edit {step + 1}"
        )
        assert block_index_of(current, target.id) == index_before
        assert res.dirty_block_ids == (target.id,)
        assert res.dirty_block_indices == (index_before,)
        assert res.in_place is True


def test_the_dirty_block_hints_match_a_full_layout(
    build: Any,
    qapp: Any,
) -> None:
    """Dirty-hint adoption half: the fast path is correctness-neutral.

    The engine would sweep the whole document on every pass start to prove
    what changed (an O(N) key build plus adopt verify, measured at every
    keystroke's fresh pass). The edit now carries its dirty block id and
    index, letting the pass adopt the prior artifacts and re-measure only the
    edited window. The contract: the tree produced from the hints is exactly
    the tree a full layout produces - same pages, same placements, same line
    splits.
    """
    from solidwriting.model.document import Paragraph
    from solidwriting.model.ops import InsertTextOp, apply_op
    from solidwriting.model.position import DocPosition
    from solidwriting.model.text import block_index_of, text_of_runs

    editor = build(doc=doc_of(*[f"para {i}" for i in range(_COLD_BLOCKS)]), ribbon=False)
    assert _drive_until(
        qapp, lambda: editor._layout_complete, timeout=60.0
    ), "the cold pass must finish first"

    doc = editor.runtime.doc
    target = next(b for b in doc.blocks if isinstance(b, Paragraph))
    index = block_index_of(doc, target.id)
    res = apply_op(
        doc,
        InsertTextOp(
            at=DocPosition(block_id=target.id, offset=len(text_of_runs(target.runs))),
            text="Z",
        ),
    )
    assert res.dirty_block_indices == (index,)

    hinted = None
    for item in editor.engine.layout_progressive(
        res.doc,
        slice_s=0.02,
        dirty_block_ids=res.dirty_block_ids,
        dirty_block_indices=res.dirty_block_indices,
    ):
        if item is not None:
            hinted = item
    assert hinted is not None, "the hinted pass produced a tree"

    full = editor.engine.layout(res.doc)

    def shape(tree: Any) -> Any:
        return tuple(
            (
                page.index,
                tuple(
                    (
                        placed.block_id,
                        placed.x,
                        placed.y,
                        placed.first_line_index,
                        len(placed.lines),
                    )
                    for placed in page.blocks
                ),
            )
            for page in tree.pages
        )

    assert shape(hinted) == shape(full), (
        "the dirty-hint adoption diverged from a full layout "
        f"({len(hinted.pages)} vs {len(full.pages)} pages)"
    )


def test_a_length_changing_edit_adopts_the_warm_prefix(
    build: Any,
    qapp: Any,
    monkeypatch: Any,
) -> None:
    """Engine adoption half: paste, shape and table must not cold-reflow.

    The old warm gate required the block count to match, so every
    length-changing edit fell into the cold interleave and re-flowed from
    block 0 (the user saw pagination restart at page 1 after a table insert
    on a 27k-page document). The gate now only requires a complete prior
    artifact set; the existing length-changing branch aligns the arrays by
    identity prefix and carries the index shift. The proof is that the pass
    never freezes page 0 again and its tree still equals a full layout.
    """
    from dataclasses import replace

    from solidwriting.layout import engine as E
    from solidwriting.model.ops import InsertBlockOp, apply_op

    editor = build(doc=doc_of(*[f"para {i}" for i in range(_COLD_BLOCKS)]), ribbon=False)
    assert _drive_until(
        qapp,
        lambda: editor._layout_complete and editor._layout_pass is None,
        timeout=60.0,
    ), "the cold pass must finish first"

    doc = editor.runtime.doc
    target_index = 400
    inserted = replace(doc.blocks[target_index], id="inserted-block")
    res = apply_op(doc, InsertBlockOp(index=target_index, block=inserted))
    assert res.in_place is False, "a block insert is a structural edit"

    frozen: list[int] = []
    real_freeze = E._freeze_page

    def spy(pg: Any) -> Any:
        frozen.append(pg.index)
        return real_freeze(pg)

    monkeypatch.setattr(E, "_freeze_page", spy)
    final = None
    try:
        for item in editor.engine.layout_progressive(res.doc, slice_s=0.02):
            if item is not None:
                final = item
    finally:
        monkeypatch.setattr(E, "_freeze_page", real_freeze)

    assert final is not None, "the length-changing pass produced a tree"
    assert frozen, "the pass must freeze at least the edited page"
    assert 0 not in frozen, (
        "the length-changing pass re-froze page 0 - it cold-restarted instead "
        f"of adopting the prefix (frozen={frozen[:12]})"
    )

    full = editor.engine.layout(res.doc)

    def shape(tree: Any) -> Any:
        return tuple(
            (
                page.index,
                tuple(
                    (
                        placed.block_id,
                        placed.x,
                        placed.y,
                        placed.first_line_index,
                        len(placed.lines),
                    )
                    for placed in page.blocks
                ),
            )
            for page in tree.pages
        )

    assert shape(final) == shape(full), (
        "the length-changing adoption diverged from a full layout "
        f"({len(final.pages)} vs {len(full.pages)} pages)"
    )


def test_the_footer_form_is_chosen_by_pass_kind(
    build: Any,
    qapp: Any,
) -> None:
    """Footer half: one decision, no timer-driven alternation.

    ``refresh_status`` and the progressive tick would choose the footer
    form independently, so scrolling during a pass alternated between
    ``Page X of Y`` and ``… N pages``. The form now follows what is on
    screen: a partial/structural pass shows progress, a complete tree -
    including the old tree kept during an in-place typing reflow - shows
    the stable page readout.
    """
    editor = build(doc=doc_of(*[f"para {i}" for i in range(50)]), ribbon=False)
    assert _drive_until(qapp, lambda: editor._layout_complete, timeout=60.0)

    editor._progressive_final = False
    editor._tree_partial = False
    editor._pass_structural = False
    editor._layout_complete = True
    editor.refresh_status()
    stable = editor.page_item.text()
    assert " of " in stable, f"a complete tree must show Page X of Y, got {stable!r}"

    editor._pass_structural = True
    editor.refresh_status()
    structural = editor.page_item.text()
    assert " of " not in structural.lower(), (
        f"a structural pass must not show the page readout, got {structural!r}"
    )
    assert "page" in structural.lower(), (
        f"a structural pass must show progress, got {structural!r}"
    )

    editor._pass_structural = False
    editor._tree_partial = True
    editor.refresh_status()
    partial = editor.page_item.text()
    assert " of " not in partial.lower(), (
        f"a partial tree must not show the page readout, got {partial!r}"
    )

    editor._tree_partial = False
    editor.refresh_status()
    assert editor.page_item.text() == stable, (
        "the footer must return to the stable form after the pass"
    )


def _band_signature(res: Any) -> Any:
    """Every painted field of a band layout, rounded away from float noise."""
    return (
        round(res.height, 6),
        tuple(
            (
                pb.block_id,
                round(pb.x, 6),
                round(pb.y, 6),
                tuple(
                    (
                        round(line.y, 6),
                        round(line.height, 6),
                        tuple(
                            (f.text, round(f.x, 6), round(f.width, 6))
                            for f in line.fragments
                        ),
                    )
                    for line in pb.lines
                ),
            )
            for pb in res.placed
        ),
    )


def test_a_page_token_band_is_patched_from_a_template(build: Any) -> None:
    """Page-number band half: the footer lays out once per digit shape.

    The ten-paste probe spent 94s re-shaping the same two-paragraph footer for
    every new page. The template path must be identical to a full layout for
    every digit shape, including the patched block ids; a font with
    proportional digits must fall back instead of returning wrong geometry.
    """
    editor = build(doc=doc_of("x"), ribbon=False)
    engine = editor.engine
    footer = [
        Paragraph(
            id="band-page",
            revision=0,
            runs=(
                Run(
                    text="Footer\tPage {page} of {pages}",
                    style=replace(CHAR, font_family="Liberation Sans, serif"),
                ),
            ),
            style=replace(PARA, tab_stops=(TabStop(pos_px=200.0),)),
        )
    ]
    total = 10_000
    for page in (1, 9, 10, 99, 100, 999, 1000, 9999):
        full = _layout_band(
            footer, 500.0, 0.0, page, total, PrepareCache(), False, None
        )
        fast = engine._get_band_layout(
            footer, 500.0, 0.0, page, total, PrepareCache(), False, None
        )
        assert _band_signature(fast) == _band_signature(full), f"page {page}"
    assert engine._band_token_templates, (
        "the tabular footer must use the template fast path"
    )
