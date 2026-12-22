# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Track open floating surfaces and route Escape."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Final, Literal, Protocol

__all__ = [
    "BASE_Z",
    "STEP",
    "ManagedSurface",
    "SurfaceEl",
    "SurfaceHandle",
    "close_top_surface",
    "handle_escape",
    "has_open_surface",
    "open_surface",
]

BASE_Z: Final = 1400

STEP: Final = 10


class SurfaceEl(Protocol):
    """
    A widget the surface manager can restack: ``set_z_index`` assigns the
    stacking level and ``is_connected`` reports whether the widget still exists.
    """

    def set_z_index(self, z_index: int) -> None:
        """Assign this surface's stacking level (``BASE_Z + i * STEP``)."""

    def is_connected(self) -> bool:
        """False once the surface was torn down outside its ``close()``."""


@dataclass(frozen=True, slots=True)
class ManagedSurface:

    el: SurfaceEl
    close: Callable[[], None]
    kind: Literal["dialog", "overlay"]


@dataclass(frozen=True, slots=True)
class SurfaceHandle:
    """A released handle.

    ``release`` is idempotent: ``released`` flips once through
    ``object.__setattr__``.
    """

    surface: ManagedSurface
    released: bool = False

    def release(self) -> None:
        if self.released:
            return
        object.__setattr__(self, "released", True)
        _stack_remove(self.surface)


_stack: Final[list[ManagedSurface]] = []


def _stack_remove(surface: ManagedSurface) -> None:
    """Splice ``surface`` out of the stack and reassign stacking levels."""
    if surface in _stack:
        _stack.remove(surface)
        _restack()


def _restack() -> None:
    for i, s in enumerate(_stack):
        s.el.set_z_index(BASE_Z + i * STEP)


def open_surface(surface: ManagedSurface) -> SurfaceHandle:
    """
    Apply dialog exclusivity (evicting any other open dialog first), push the
    surface, restack, and return the handle the surface releases on close.
    """
    if surface.kind == "dialog":
        for other in list(_stack):  # iterate a copy: close() mutates the stack
            if other.kind == "dialog":
                other.close()
    _stack.append(surface)
    _restack()
    return SurfaceHandle(surface=surface)


def close_top_surface() -> bool:
    """
    Closes the topmost managed surface; returns whether one was closed.
    """
    if not _stack:
        return False
    _stack[-1].close()
    return True


def handle_escape() -> bool:
    """
    Purges trailing surfaces torn down without their ``close()`` (``is_connected``
    false), then closes the single topmost surface. Returns whether one closed.
    """
    while _stack and not _stack[-1].el.is_connected():
        _stack.pop()
    return close_top_surface()


def has_open_surface() -> bool:
    return bool(_stack)
