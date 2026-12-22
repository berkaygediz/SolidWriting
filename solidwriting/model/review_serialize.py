# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""JSON-safe wire codec for the live review layer."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, cast

import solidwriting.model.persist_serialize as _persist
from solidwriting.model import change as _change
from solidwriting.model import ops as _ops
from solidwriting.model import review_model as _review_model
from solidwriting.model import review_ops as _review_ops
from solidwriting.model.review_model import ReviewLayer

__all__ = ["from_json", "to_json"]

_TYPES_REGISTERED = False


def _register_types() -> None:
    global _TYPES_REGISTERED
    if _TYPES_REGISTERED:
        return
    for module in (_ops, _review_model, _review_ops, _change):
        _persist._MODEL_TYPE_NS.update(vars(module))
    _TYPES_REGISTERED = True


def to_json(layer: ReviewLayer) -> dict[str, Any]:
    """Encode a :class:`ReviewLayer` to JSON-safe plain data."""
    _register_types()
    encoded = _persist._encode(layer)
    if not isinstance(encoded, dict):
        raise TypeError("ReviewLayer did not encode to an object")
    return cast(dict[str, Any], encoded)


def from_json(data: Mapping[str, Any]) -> ReviewLayer:
    """Decode JSON-safe plain data back into a :class:`ReviewLayer`."""
    if not isinstance(data, Mapping):
        raise ValueError("review snapshot must be an object")
    _register_types()
    decoded = _persist._decode(data, ReviewLayer)
    if not isinstance(decoded, ReviewLayer):
        raise ValueError("review snapshot did not decode to a ReviewLayer")
    return decoded
