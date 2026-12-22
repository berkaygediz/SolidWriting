# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Missing-value sentinel."""

from __future__ import annotations

from typing import Any, Final

__all__ = ["MissingType", "MISSING", "is_missing"]


class MissingType:
    """Singleton sentinel meaning "field untouched"."""

    _instance: MissingType | None = None

    def __new__(cls) -> MissingType:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self) -> str:
        return "MISSING"

    def __bool__(self) -> bool:
        return False

    def __eq__(self, other: object) -> bool:
        return self is other

    def __hash__(self) -> int:
        return id(self)


MISSING: Final[MissingType] = MissingType()


def is_missing(value: Any) -> bool:
    """True iff ``value`` is the untouched-field sentinel."""
    return value is MISSING
