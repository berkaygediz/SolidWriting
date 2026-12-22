# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for ``solidwriting.ui.floating_toolbars`` - manager, anchors, registrations.

Harness: session ``qapp`` (conftest.py), NO event loop, no clipboard."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent

from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.context_toolbar import BUILTIN_CONTEXT_TOOLBAR_PRIORITIES
from solidwriting.ui.floating_bar_position import AnchorRect, Viewport
from solidwriting.ui.floating_toolbars import (
    ContextToolbarManager,
    page_rect_to_client,
    selection_anchor_rect,
)
from solidwriting.ui.main_window import ViewOptions, mount_editor

# --- suite-standard fixtures (816x1056 page, Georgia 16px) -------------------

_SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
_CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
_PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


#: by priority descending (every built-in priority is distinct, so the final
#: order is exactly the descending list below).
TS_BUILTIN_ORDER: tuple[tuple[str, int], ...] = (
    ("shape", 31),
    ("image", 30),
    ("equation", 29),
    ("table", 28),
    ("review", 26),
    ("hyperlink", 25),
    ("note", 24),
    ("toc", 22),
    ("text-format", 20),
    ("list", 18),
    ("insert-menu", 16),
)

_VIEWPORT = Viewport(width=1000.0, height=800.0, top=0.0)
_RECT = AnchorRect(left=100.0, top=100.0, width=50.0, height=20.0)


def doc_of(*texts: str) -> Document:
    """One paragraph per text, ids ``p0..pn``."""
    return Document(
        section=_SECTION,
        blocks=tuple(
            Paragraph(
                id=f"p{i}",
                revision=0,
                runs=(Run(text=text, style=_CHAR),),
                style=_PARA,
            )
            for i, text in enumerate(texts)
        ),
    )


@pytest.fixture()
def build(qapp: Any) -> Iterator[Callable[..., Any]]:
    """Mount real shells and tear them down (``EditorApp.destroy`` is idempotent)."""
    created: list[Any] = []

    def factory(**kwargs: Any) -> Any:
        kwargs.setdefault("view", ViewOptions(zoom=1.0))
        document = kwargs.pop("doc", None)
        if document is None:
            document = doc_of("hello world")
        editor = mount_editor(document, **kwargs)
        created.append(editor)
        return editor

    yield factory
    for editor in created:
        editor.destroy()


class _FakeBar:
    """A ``ContextToolbar`` that only records what the manager asked of it."""

    def __init__(self, bar_id: str, priority: int, anchor: AnchorRect | None) -> None:
        self.id = bar_id
        self.priority = priority
        self._anchor = anchor
        self.shown: AnchorRect | None = None
        self.hidden = 0
        self.destroyed = 0

    def resolve(self) -> AnchorRect | None:
        return self._anchor

    def show(self, anchor: AnchorRect, viewport: Viewport | None = None) -> None:
        self.shown = anchor

    def hide(self) -> None:
        self.hidden += 1
        self.shown = None

    def destroy(self) -> None:
        self.destroyed += 1


def _escape() -> QKeyEvent:
    """A synthetic Escape (9-arg PySide6 6.11 ctor - see ``test_qt_key_adapter``)."""
    return QKeyEvent(
        QEvent.Type.KeyPress,
        Qt.Key.Key_Escape,
        Qt.KeyboardModifier.NoModifier,
        0,
        0,
        0,
        "",
        False,
        1,
    )


# ---------------------------------------------------------------------------
# Registrations
# ---------------------------------------------------------------------------


def test_registers_every_builtin_bar_in_priority_order(build: Callable[..., Any]) -> None:
    """``if (!readonly)`` builds the manager with all eleven bars.

The final order is ``register``'s priority-descending sort; the
    ids/priorities are the ones each ``create*ContextToolbar`` hands back."""
    editor = build()
    manager = editor._context_toolbars
    assert manager is not None
    registered = tuple((bar.id, bar.priority) for bar in manager.toolbars)
    assert registered == TS_BUILTIN_ORDER
    assert {bar_id for bar_id, _priority in registered} == set(
        BUILTIN_CONTEXT_TOOLBAR_PRIORITIES
    )
    assert manager.active is None  # nothing is selected yet


def test_a_readonly_mount_never_builds_a_manager(build: Callable[..., Any]) -> None:
    """the ``if (!readonly)`` gate returns nothing at all."""
    editor = build(readonly=True)
    assert editor.readonly is True
    assert editor._context_toolbars is None
    # The fan-outs must tolerate that: they are called on every change.
    editor.refresh_context_toolbars()
    editor.schedule_context_toolbars()


def test_registration_sorts_by_priority_descending_and_keeps_ties() -> None:
    """Registration sorts by priority descending and keeps ties."""
    low, tied_a, tied_b, high = (
        _FakeBar("low", 10, _RECT),
        _FakeBar("tied-a", 20, _RECT),
        _FakeBar("tied-b", 20, _RECT),
        _FakeBar("high", 30, _RECT),
    )
    manager = ContextToolbarManager(viewport=lambda: _VIEWPORT)
    manager.register(low)
    manager.register(tied_a)
    manager.register(high)
    manager.register(tied_b)
    assert [bar.id for bar in manager.toolbars] == ["high", "tied-a", "tied-b", "low"]


# ---------------------------------------------------------------------------
# The manager itself
# ---------------------------------------------------------------------------


def test_refresh_shows_only_the_highest_priority_active_bar() -> None:
    """one winner takes the screen; every other bar is hidden."""
    winner = _FakeBar("winner", 30, _RECT)
    loser = _FakeBar("loser", 10, _RECT)
    manager = ContextToolbarManager(viewport=lambda: _VIEWPORT)
    manager.register(loser)
    manager.register(winner)

    manager.refresh()

    assert manager.active is winner
    assert winner.shown == _RECT
    assert loser.shown is None
    assert loser.hidden >= 1


def test_refresh_hides_every_bar_when_none_resolves() -> None:
    """an inactive context list means nothing is shown."""
    a = _FakeBar("a", 30, None)
    b = _FakeBar("b", 10, _RECT)
    manager = ContextToolbarManager(viewport=lambda: _VIEWPORT)
    manager.register(a)
    manager.register(b)
    # ``b``'s anchor is inside the viewport, so it wins...
    manager.refresh()
    assert manager.active is b
    # ...now everything goes inactive.
    b._anchor = None
    manager.refresh()
    assert manager.active is None
    assert a.shown is None and b.shown is None


def test_suppression_skips_the_pick_entirely() -> None:
    """Suppression skips the pick entirely."""
    bar = _FakeBar("bar", 30, _RECT)
    suppressed = [True]
    manager = ContextToolbarManager(
        viewport=lambda: _VIEWPORT, suppressed=lambda: suppressed[0]
    )
    manager.register(bar)

    manager.refresh()
    assert manager.active is None
    assert bar.shown is None

    suppressed[0] = False
    manager.refresh()
    assert manager.active is bar


def test_schedule_refresh_coalesces_repeated_calls_into_one_refresh() -> None:
    """Schedule refresh coalesces repeated calls into one refresh."""
    bar = _FakeBar("bar", 30, _RECT)
    manager = ContextToolbarManager(viewport=lambda: _VIEWPORT)
    manager.register(bar)

    manager.schedule_refresh()
    assert manager.refresh_pending is True
    assert bar.shown is None  # the timer has not fired yet - no event loop here

    manager.schedule_refresh()
    manager.schedule_refresh()
    assert manager.refresh_pending is True  # still the same single queued tick

    manager._on_timeout()  # the scheduled refresh callback
    assert manager.refresh_pending is False
    assert manager.active is bar
    assert bar.shown == _RECT


def test_a_refresh_waits_for_the_layout_pass_to_finish() -> None:
    """A debounced tick re-arms while a background pass owns the turn."""
    bar = _FakeBar("bar", 30, _RECT)
    busy = [True]
    manager = ContextToolbarManager(viewport=lambda: _VIEWPORT, busy=lambda: busy[0])
    manager.register(bar)

    manager.schedule_refresh()
    manager._on_timeout()

    assert bar.shown is None
    assert manager.active is None
    assert manager.refresh_pending is True  # re-armed, not dropped

    busy[0] = False
    manager._on_timeout()

    assert manager.refresh_pending is False
    assert manager.active is bar


def test_hide_active_clears_the_shown_bar() -> None:
    """``hideActive`` (the Escape path) hides and forgets."""
    bar = _FakeBar("bar", 30, _RECT)
    manager = ContextToolbarManager(viewport=lambda: _VIEWPORT)
    manager.register(bar)
    manager.refresh()
    assert manager.active is bar

    manager.hide_active()

    assert manager.active is None
    assert bar.shown is None
    assert bar.hidden == 1


def test_destroy_stops_the_timer_and_drops_every_bar() -> None:
    """Destroy stops the timer and drops every bar."""
    a = _FakeBar("a", 30, _RECT)
    b = _FakeBar("b", 10, None)
    manager = ContextToolbarManager(viewport=lambda: _VIEWPORT)
    manager.register(a)
    manager.register(b)
    manager.schedule_refresh()

    manager.destroy()

    assert manager.toolbars == ()
    assert manager.active is None
    assert manager.refresh_pending is False
    assert a.destroyed == 1 and b.destroyed == 1
    # A post-destroy schedule cannot queue a timer tick.
    manager.schedule_refresh()
    assert manager.refresh_pending is False


def test_escape_is_still_safe_when_the_format_bar_is_gated_off(
    build: Callable[..., Any],
) -> None:
    """EDITED (the only existing test changed by this task): it would pin
    ``manager.active.id == "text-format"`` after a selection - the exact
    caret/selection auto-pop  (USER-DIRECTED) removes. It now pins
    the new contract: a selection never pops a bar, and Escape stays a safe
    no-op on an idle manager (the ``hideActive()`` route it covered still runs)."""
    editor = build(doc=doc_of("hello world"))
    manager = editor._context_toolbars
    assert manager is not None
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=0),
            focus=DocPosition(block_id="p0", offset=5),
        )
    )
    manager.refresh()
    assert manager.active is None  # no auto-pop on selection
    # The bar is still REGISTERED (the priority matrix is unchanged)…
    assert any(bar.id == "text-format" for bar in manager.toolbars)

    assert editor.handle_key_press(_escape()) is False  # no surface was open

    assert manager.active is None  # hideActive() route still harmless


# ---------------------------------------------------------------------------
# Anchor geometry
# ---------------------------------------------------------------------------


def test_page_rect_to_client_scales_the_anchor_by_the_zoom(
    build: Callable[..., Any],
) -> None:
    """Page rect to client scales the anchor by the zoom."""
    editor = build()
    at_100 = page_rect_to_client(editor, 0, 10.0, 20.0, 30.0, 40.0)
    assert at_100 is not None

    editor.set_zoom(2.0)
    at_200 = page_rect_to_client(editor, 0, 10.0, 20.0, 30.0, 40.0)
    assert at_200 is not None

    assert (at_100.width, at_100.height) == (30.0, 40.0)
    assert (at_200.width, at_200.height) == (60.0, 80.0)


def test_page_rect_to_client_subtracts_the_scroll_offset(
    build: Callable[..., Any],
) -> None:
    """Page rect to client subtracts the scroll offset."""
    editor = build()
    before = page_rect_to_client(editor, 0, 10.0, 20.0, 30.0, 40.0)
    assert before is not None

    editor.view.verticalScrollBar().setValue(120)
    after = page_rect_to_client(editor, 0, 10.0, 20.0, 30.0, 40.0)
    assert after is not None

    assert editor.view.scroll_offset() == (0.0, 120.0)
    assert after.top == before.top - 120.0
    assert after.left == before.left


def test_a_negative_page_index_never_produces_an_anchor(
    build: Callable[..., Any],
) -> None:
    """the ``pr`` guard: no page element, no rect."""
    editor = build()
    assert page_rect_to_client(editor, -1, 0.0, 0.0, 10.0, 10.0) is None


def test_selection_anchor_rect_is_zero_width_for_a_collapsed_caret(
    build: Callable[..., Any],
) -> None:
    """Selection anchor rect is zero width for a collapsed caret."""
    editor = build(doc=doc_of("hello world"))
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=0),
            focus=DocPosition(block_id="p0", offset=0),
        )
    )
    anchor = selection_anchor_rect(editor)
    assert anchor is not None
    assert anchor.width == 0.0
    assert anchor.height > 0.0


def test_selection_anchor_rect_is_none_without_a_selection(
    build: Callable[..., Any],
) -> None:
    """Selection anchor rect is None without a selection."""
    editor = build(doc=doc_of("hello world"))
    editor.set_selection(None)
    assert selection_anchor_rect(editor) is None


def test_object_bars_never_resolve_before_the_object_seam(
    build: Callable[..., Any],
) -> None:
    editor = build()
    manager = editor._context_toolbars
    assert manager is not None
    by_id = {bar.id: bar for bar in manager.toolbars}
    for bar_id in ("image", "shape", "equation"):
        assert by_id[bar_id].resolve() is None


def test_a_staged_bar_records_the_anchor_it_would_render_at(
    build: Callable[..., Any],
) -> None:
    """Built-in contextual bars are now real OverlayActionToolbar viewport overlays."""
    editor = build()
    manager = editor._context_toolbars
    assert manager is not None
    toc_bar = {bar.id: bar for bar in manager.toolbars}["toc"]
    assert type(toc_bar).__name__ == "OverlayActionToolbar"

    toc_bar.show(_RECT)
    assert toc_bar.shown_at == _RECT
    toc_bar.hide()
    assert toc_bar.shown_at is None
    toc_bar.destroy()
    assert toc_bar.shown_at is None
