# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Deterministic key order for mappings that carry numeric list identifiers.

Some document mappings use dynamic decimal string keys, chiefly
``Document.lists`` (``w:numId``). A plain ``dict`` preserves insertion order,
but sorting canonical decimal keys by numeric value (``"1"``, ``"2"``, ``"10"``)
keeps export identities stable across a load/save round trip. Keys that are not
canonical decimal integers follow in insertion order.

Use these helpers wherever such a mapping is enumerated; do not rely on raw
``dict`` iteration for list ids.
"""

from __future__ import annotations

from collections.abc import Mapping

__all__ = ["ordered_items", "ordered_keys", "ordered_values"]

# A canonical decimal key names an integer in [0, 2**32 - 2].
_MAX_NUMERIC_KEY = 0xFFFFFFFE


def _numeric_key(key: str) -> int | None:
    """
    >>> _numeric_key("2")
    2
    >>> _numeric_key("02") is None  # not canonical - insertion order, not numeric
    True
    >>> _numeric_key("-1") is None   # negative numbers are not numeric keys
    True
    """
    if not key.isascii() or not key.isdecimal():
        return None
    if len(key) > 1 and key[0] == "0":  # leading zeros are not canonical
        return None
    value = int(key)
    return value if value <= _MAX_NUMERIC_KEY else None


def ordered_keys[V](record: Mapping[str, V]) -> list[str]:
    """Numeric keys ascending, then the remaining keys in insertion order.

    >>> ordered_keys({"2": 1, "10": 2, "x": 3, "-1": 4})
    ['2', '10', 'x', '-1']
    """
    numeric: list[tuple[int, str]] = []
    rest: list[str] = []
    for key in record:
        value = _numeric_key(key)
        if value is None:
            rest.append(key)
        else:
            numeric.append((value, key))
    numeric.sort()
    return [key for _, key in numeric] + rest


def ordered_items[V](record: Mapping[str, V]) -> list[tuple[str, V]]:
    """The record's items in :func:`ordered_keys` order."""
    keys = ordered_keys(record)
    return [(key, record[key]) for key in keys]


def ordered_values[V](record: Mapping[str, V]) -> list[V]:
    """The record's values in :func:`ordered_keys` order."""
    return [record[key] for key in ordered_keys(record)]
