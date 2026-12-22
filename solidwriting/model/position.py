# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Document positions and ranges."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

__all__ = ["DocPosition", "DocSelection"]


@dataclass(frozen=True, slots=True)
class DocPosition:
    """A caret location: block id + UTF-16 offset inside that block's text."""

    block_id: str
    offset: int

    def __post_init__(self) -> None:
        if self.offset < 0:
            raise ValueError(f"DocPosition offset must be >= 0, got {self.offset}")

    def to_json(self) -> dict[str, Any]:
        """Wire format matches"""
        return {"blockId": self.block_id, "offset": self.offset}

    @staticmethod
    def from_json(data: Mapping[str, Any]) -> DocPosition:
        return DocPosition(block_id=str(data["blockId"]), offset=int(data["offset"]))


@dataclass(frozen=True, slots=True)
class DocSelection:
    """An ordered selection: ``anchor`` (fixed end) + ``focus`` (moving end).
    ``goal_x`` keeps the desired column across vertical caret moves."""

    anchor: DocPosition
    focus: DocPosition
    goal_x: float | None = None

    @property
    def is_collapsed(self) -> bool:
        return self.anchor == self.focus

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "anchor": self.anchor.to_json(),
            "focus": self.focus.to_json(),
        }
        if self.goal_x is not None:
            out["goalX"] = self.goal_x
        return out

    @staticmethod
    def from_json(data: Mapping[str, Any]) -> DocSelection:
        goal = data.get("goalX")
        return DocSelection(
            anchor=DocPosition.from_json(data["anchor"]),
            focus=DocPosition.from_json(data["focus"]),
            goal_x=float(goal) if goal is not None else None,
        )
