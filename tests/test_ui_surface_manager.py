# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for solidwriting.ui.surface_manager - z-order, exclusivity, Escape.

- ``ManagedSurface`` (``el`` / ``close`` / ``kind``)
- ``SurfaceHandle`` (``release()``)
- ``BASE_Z = 1400`` / ``STEP = 10``; ``restack`` assigns ``BASE_Z + i * STEP``
- Escape purges detached entries and closes the topmost surface
- ``open_surface`` enforces dialog exclusivity; ``has_open_surface`` reports state

Qt: none - the module is Qt-free (``SurfaceEl`` is a protocol), which is what
keeps ``import solidwriting.ui`` PySide6-free."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import FrozenInstanceError

import pytest

from solidwriting.ui.surface_manager import (
    BASE_Z,
    STEP,
    ManagedSurface,
    SurfaceHandle,
    close_top_surface,
    handle_escape,
    has_open_surface,
    open_surface,
)


class _FakeEl:
    """Minimal ``SurfaceEl``: records z-index writes and connection state."""

    def __init__(self, connected: bool = True) -> None:
        self.z: int | None = None
        self.connected = connected
        self.z_history: list[int] = []

    def set_z_index(self, z_index: int) -> None:
        self.z = z_index
        self.z_history.append(z_index)

    def is_connected(self) -> bool:
        return self.connected


class _Surface:
    """A ``ManagedSurface`` whose ``close`` releases its own handle ."""

    def __init__(self, kind: str, *, connected: bool = True) -> None:
        self.el = _FakeEl(connected)
        self.closed = 0
        self.handle: SurfaceHandle | None = None
        self.surface = ManagedSurface(el=self.el, close=self._close, kind=kind)  # type: ignore[arg-type]

    def _close(self) -> None:
        self.closed += 1
        if self.handle is not None:
            self.handle.release()

    def open(self) -> SurfaceHandle:
        self.handle = open_surface(self.surface)
        return self.handle


def _drain() -> None:
    """Close every open surface (bounded - a runaway stack is a test failure)."""
    n = 0
    while close_top_surface():
        n += 1
        assert n < 50, "surface stack failed to drain"


@pytest.fixture(autouse=True)
def _clean_stack() -> Iterator[None]:
    """Each test starts and ends with an empty stack (tests share one process)."""
    _drain()
    yield
    _drain()


def test_base_z_and_step_match_the_expected_constants() -> None:
    """Above context menus (1300), below the overlays."""
    assert BASE_Z == 1400
    assert STEP == 10


def test_open_surface_restacks_by_stack_position() -> None:
    """``BASE_Z + i * STEP``, newest surface on top."""
    first, second = _Surface("overlay"), _Surface("overlay")
    first.open()
    second.open()
    assert first.el.z == BASE_Z
    assert second.el.z == BASE_Z + STEP
    # Releasing the first re-assigns the remaining one to the bottom slot, and
    # the released surface is never restacked again.
    history = len(first.el.z_history)
    first.handle.release()  # type: ignore[union-attr]
    assert len(first.el.z_history) == history
    assert second.el.z == BASE_Z


def test_opening_a_dialog_evicts_any_other_open_dialog() -> None:
    """Dialog exclusivity; overlays coexist."""
    overlay = _Surface("overlay")
    old_dialog = _Surface("dialog")
    overlay.open()
    old_dialog.open()
    new_dialog = _Surface("dialog")
    new_dialog.open()
    assert old_dialog.closed == 1  # evicted by the new dialog
    assert overlay.closed == 0  # ``overlay`` surfaces are not exclusive
    assert new_dialog.closed == 0
    assert has_open_surface()
    _drain()
    assert not has_open_surface()
    assert new_dialog.closed == 1


def test_handle_release_is_idempotent_and_splices_the_surface_out() -> None:
    """The ``released`` closure flag, once only."""
    first, second = _Surface("overlay"), _Surface("overlay")
    first.open()
    second.open()
    handle = first.handle
    assert handle is not None
    assert handle.released is False
    history = len(first.el.z_history)
    handle.release()
    handle.release()
    assert handle.released is True
    assert len(first.el.z_history) == history  # one release, no second restack
    # The released slot is gone: the survivor moves down to BASE_Z.
    assert second.el.z == BASE_Z


def test_a_frozen_handle_cannot_be_marked_released_by_hand() -> None:
    """``release`` is the only way out (frozen dataclass)."""
    surface = _Surface("overlay")
    handle = surface.open()
    with pytest.raises(FrozenInstanceError):
        handle.released = True  # type: ignore[misc]
    handle.release()


def test_close_top_surface_closes_the_newest_and_reports_failure_when_empty() -> None:
    """Returns whether a surface was closed."""
    assert close_top_surface() is False
    first, second = _Surface("overlay"), _Surface("overlay")
    first.open()
    second.open()
    assert close_top_surface() is True
    assert second.closed == 1
    assert first.closed == 0
    assert close_top_surface() is True
    assert first.closed == 1
    assert close_top_surface() is False


def test_handle_escape_purges_detached_entries_before_closing_the_topmost() -> None:
    """Handle escape purges detached entries before closing the topmost."""
    detached = _Surface("overlay", connected=False)
    live = _Surface("overlay")
    detached.open()
    live.open()
    detached.closed = 0  # its ``close()`` must NOT run: it is already gone
    assert handle_escape() is True
    assert live.closed == 1
    assert detached.closed == 0
    assert handle_escape() is False  # stack empty afterwards


def test_has_open_surface_tracks_the_stack() -> None:
    """Has open surface tracks the stack."""
    assert has_open_surface() is False
    surface = _Surface("dialog")
    surface.open()
    assert has_open_surface() is True
    surface.handle.release()  # type: ignore[union-attr]
    assert has_open_surface() is False


def test_the_surface_dataclasses_are_frozen_and_slotted() -> None:
    """The surface records are frozen slots dataclasses with ``Literal`` kinds."""
    surface = _Surface("overlay")
    assert isinstance(surface.surface, ManagedSurface)
    assert surface.surface.kind == "overlay"
    assert not hasattr(surface.surface, "__dict__")
    with pytest.raises(FrozenInstanceError):
        surface.surface.kind = "dialog"  # type: ignore[misc]
    handle = surface.open()
    assert isinstance(handle, SurfaceHandle)
    with pytest.raises(FrozenInstanceError):
        handle.surface = surface.surface  # type: ignore[misc]
