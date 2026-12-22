# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""``QInputMethodEvent`` → ``solidwriting.input.ime_proxy`` composition callbacks (Qt IME
bridge)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from PySide6.QtGui import QInputMethodEvent

from solidwriting.input.ime_proxy import ImeProxy

__all__ = [
    "CompositionCall",
    "CompositionKind",
    "QtImeAdapter",
    "create_ime_adapter",
]

#: The ``ImeProxyDeps`` composition callbacks emitted by :class:`QtImeAdapter`.
CompositionKind = Literal["start", "update", "end", "delete_backward"]


@dataclass(frozen=True, slots=True)
class CompositionCall:
    """``start`` carries no payload; ``update`` and ``end`` carry the data string."""

    kind: CompositionKind
    data: str = ""


def _cursor_of(event: QInputMethodEvent) -> int | None:
    """The ``AttributeType.Cursor`` value of a method event, if the IME sent one.
    Qt has no ``cursorPosition()`` accessor (verified on PySide6 6.11.2) - the
    caret index inside the preedit lives in the attribute list. The value is
    ignored by the model and only surfaced to the host."""
    for attr in event.attributes():
        if attr.type == QInputMethodEvent.AttributeType.Cursor:
            return attr.value if isinstance(attr.value, int) else None
    return None


class QtImeAdapter:
    """Stateful ``QInputMethodEvent`` → ``ImeProxy`` composition translator.
    ``create_ime_proxy`` while Qt keeps no such flag, so
    this class remembers whether a ``start`` has been emitted without its
    ``end`` - exactly the lifetime of ``ImeProxy.composing`` when driven
    through :meth:`handle`."""

    def __init__(self, proxy: ImeProxy) -> None:
        self._proxy = proxy
        self._composing = False
        self._preedit = ""
        self._preedit_cursor: int | None = None

    @property
    def composing(self) -> bool:
        return self._composing

    @property
    def preedit(self) -> str:
        """The last event's ``preeditString()``."""
        return self._preedit

    @property
    def preedit_cursor(self) -> int | None:
        """Cursor index inside :attr:`preedit` (Qt ``AttributeType.Cursor``).
        ``None`` when the IME sent no cursor attribute or no composition is
        live. The MODEL caret ignores it - it follows the end of the preedit."""
        return self._preedit_cursor

    def translate(self, event: QInputMethodEvent) -> list[CompositionCall]:
        """Advances the composition state but does NOT touch the proxy - a host
        can inspect/queue the calls (:meth:`apply` renders them later). Use
        either ``translate`` or :meth:`handle` for a given event, never both
        (the second pass would re-emit from the advanced state)."""
        preedit = event.preeditString()
        commit = event.commitString()
        cursor = _cursor_of(event)
        replace_len = max(0, int(event.replacementLength()))
        prefix: list[CompositionCall] = (
            [CompositionCall(kind="delete_backward")] * replace_len
            if replace_len > 0 and not self._composing
            else []
        )
        if not self._composing:
            if preedit:
                self._composing = True
                self._preedit = preedit
                self._preedit_cursor = cursor
                return [
                    *prefix,
                    CompositionCall(kind="start"),
                    CompositionCall(kind="update", data=preedit),
                ]
            if commit:
                # arm the preview and finalize it in one step.
                return [
                    *prefix,
                    CompositionCall(kind="start"),
                    CompositionCall(kind="end", data=commit),
                ]
            return prefix
        if not preedit:
            self._composing = False
            self._preedit = ""
            self._preedit_cursor = None
            return [CompositionCall(kind="end", data=commit)]  # commit="" = cancel
        if commit:
            # preview the residual preedit, then drop it for the commit.
            self._composing = False
            self._preedit = ""
            self._preedit_cursor = None
            return [
                CompositionCall(kind="update", data=preedit),
                CompositionCall(kind="end", data=commit),
            ]
        self._preedit = preedit
        self._preedit_cursor = cursor
        return [CompositionCall(kind="update", data=preedit)]

    def apply(self, calls: Sequence[CompositionCall]) -> None:
        """Render already-translated calls onto the proxy (``deps`` callbacks)."""
        for call in calls:
            match call.kind:
                case "delete_backward":
                    self._proxy.handle_input("delete_backward")
                case "start":
                    self._proxy.composition_start()
                case "update":
                    self._proxy.composition_update(call.data)
                case "end":
                    self._proxy.composition_end(call.data)

    def handle(self, event: QInputMethodEvent) -> list[CompositionCall]:
        """Translate one method event AND apply it to the proxy.
        callbacks, ``apply`` runs them in order, so the proxy's ``composing``
        flag and the editor's ``transient`` preview track Qt exactly."""
        calls = self.translate(event)
        self.apply(calls)
        return calls

    def cancel(self) -> list[CompositionCall]:
        """Abort a live composition (focus loss, ``QInputMethod.reset()``).
        ``compositionend`` with empty data → the transient preview is removed
        and nothing is inserted. A no-op when idle"""
        if not self._composing:
            return []
        self._composing = False
        self._preedit = ""
        self._preedit_cursor = None
        calls = [CompositionCall(kind="end", data="")]
        self.apply(calls)
        return calls


def create_ime_adapter(proxy: ImeProxy) -> QtImeAdapter:
    """
    Mirrors :func:`solidwriting.input.ime_proxy.create_ime_proxy`: the factory shape keeps
    the Qt half swappable in tests and in the future host wiring.
    """
    return QtImeAdapter(proxy)
