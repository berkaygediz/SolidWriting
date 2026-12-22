# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""An ordered group of operations recorded as one undo entry."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Literal

from solidwriting.model.ops import Op
from solidwriting.model.position import DocSelection

__all__ = [
    "ChangeOrigin",
    "UserInfo",
    "Change",
    "user_display_name",
    "deterministic_user_id",
    "color_for_id",
    "order_by_seq",
    "change_ops",
]

ChangeOrigin = Literal["typing", "command", "paste", "undo", "redo"]

_MAX_SEQ: Final[int] = 9007199254740991


@dataclass(frozen=True, slots=True)
class UserInfo:
    """``None`` means "missing part" - display helpers handle
    it gracefully."""

    id: str
    first_name: str | None = None
    last_name: str | None = None


def user_display_name(u: UserInfo) -> str:
    first = u.first_name if u.first_name is not None else ""
    last = u.last_name if u.last_name is not None else ""
    return f"{first} {last}".strip() or "Anonymous"


def _utf16_units(s: str) -> list[int]:
    units: list[int] = []
    for ch in s:
        cp = ord(ch)
        if cp > 0xFFFF:
            cp -= 0x10000
            units.append(0xD800 + (cp >> 10))
            units.append(0xDC00 + (cp & 0x3FF))
        else:
            units.append(cp)
    return units


def _to_int32(v: int) -> int:
    """``ToInt32`` - wrap to a signed 32-bit integer."""
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v & 0x80000000 else v


def _imul32(a: int, b: int) -> int:
    """32-bit signed integer multiply with two's-complement wrap."""
    return _to_int32(a * b)


def deterministic_user_id(name: str) -> str:
    """
    A stable id derived from a name (POC identity: same name → same id). Small
    FNV-1a hash → 8 hex digits; NOT cryptographic - the embedder supplies real
    ids in production.
    """
    s = re.sub(r"\s+", " ", name.strip().lower())
    h = 0x811C9DC5
    for unit in _utf16_units(s):
        # XOR one UTF-16 code unit, then multiply by the FNV prime.
        h = _imul32(_to_int32(h ^ unit), 0x01000193)
    return "u" + f"{h & 0xFFFFFFFF:08x}"


def color_for_id(id: str) -> str:
    """The author's stable tint.
emits ``hsl(h, 70%, 45%)`` and the web canvas paints that string
    directly; the Qt canvas and QSS understand only hex/rgb/named, so the
    same hue is converted here to ``#rrggbb`` (identical visual colour)."""
    h = 0
    for unit in _utf16_units(id):
        h = (h * 31 + unit) & 0xFFFFFFFF
    return _hsl_to_hex(h % 360, 0.7, 0.45)


def _hsl_to_hex(h: int, s: float, light: float) -> str:
    c = (1.0 - abs(2.0 * light - 1.0)) * s
    hp = h / 60.0
    x = c * (1.0 - abs(hp % 2.0 - 1.0))
    if hp < 1.0:
        r1, g1, b1 = c, x, 0.0
    elif hp < 2.0:
        r1, g1, b1 = x, c, 0.0
    elif hp < 3.0:
        r1, g1, b1 = 0.0, c, x
    elif hp < 4.0:
        r1, g1, b1 = 0.0, x, c
    elif hp < 5.0:
        r1, g1, b1 = x, 0.0, c
    else:
        r1, g1, b1 = c, 0.0, x
    m = light - c / 2.0

    def byte(v: float) -> str:
        return f"{int((v + m) * 255.0 + 0.5):02x}"

    return f"#{byte(r1)}{byte(g1)}{byte(b1)}"


@dataclass(frozen=True, slots=True)
class Change:

    # Globally-unique, client-minted id. Idempotency key: re-submitting the same
    # change (after a reconnect) must not double-apply.
    id: str
    # Which document this change belongs to.
    doc_id: str
    # The server version (seq) this change was generated against - what the
    # client had applied when it made the edit. Drives OT rebasing.
    base_version: int
    # The session that authored the change (see solidwriting.model.ids).
    site_id: str
    # What kind of edit produced this change (audit/filtering; does not affect replay).
    origin: ChangeOrigin
    # Author wall-clock time (ms since epoch); display/audit only - seq is the
    # source of truth for ordering.
    ts: int
    # The forward operations, in application order.
    ops: tuple[Op, ...]
    # Canonical position in the total order, assigned by the server on accept.
    # Tentative-local until acknowledged; None = not yet sequenced.
    seq: int | None = None
    # The caller-supplied user id of the author (attribution). Optional: offline /
    # no-identity sessions omit it.
    user_id: str | None = None
    # The author's selection after applying - lets a viewer restore the caret.
    selection_after: DocSelection | None = None

    def __post_init__(self) -> None:
        # Arrays: copy-on-construct, then treat as immutable (style contract 4).
        object.__setattr__(self, "ops", tuple(self.ops))


def order_by_seq(changes: Sequence[Change]) -> tuple[Change, ...]:
    return tuple(sorted(changes, key=lambda c: _MAX_SEQ if c.seq is None else c.seq))


def change_ops(changes: Sequence[Change]) -> tuple[Op, ...]:
    out: list[Op] = []
    for c in order_by_seq(changes):
        out.extend(c.ops)
    return tuple(out)
