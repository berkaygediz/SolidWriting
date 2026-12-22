# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Public block-type registry - add a NEW document block type via one registration."""

from __future__ import annotations

import warnings
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

__all__ = [
    "CustomBlockBox",
    "CustomBlockMeasureCtx",
    "CustomBlockSize",
    "CustomBlockType",
    "get_block_type",
    "has_block_type",
    "register_block_type",
]


@dataclass(frozen=True, slots=True)
class CustomBlockMeasureCtx:
    """Measurement context passed to a custom block's ``measure``.

    """

    #: The content width (document px) available to the block on its page/section.
    width: float


@dataclass(frozen=True, slots=True)
class CustomBlockSize:
    """What ``measure`` returns - the block's atomic box height for the width.

    """

    height: float


@dataclass(frozen=True, slots=True)
class CustomBlockBox:
    """The box a custom block is painted into (document px).

    context is already translated to the block's top-left, so paint in local
    coordinates: ``[0, width] × [0, height]``.
    """

    width: float
    height: float


@dataclass(frozen=True, slots=True)
class CustomBlockType:
    """A registered custom block type. ``type`` is the key stored on a block's
    ``customType``.

    """

    #: Unique key; matches ``CustomBlock.custom_type``.
    type: str
    #: Measure the block: given the available content width, return its height.
    #: Called during layout; must be a pure function of ``data`` + width (it
    #: feeds the revision-keyed layout cache).
    measure: Callable[[Any, CustomBlockMeasureCtx], CustomBlockSize]
    #: Paint the block in ``[0, box.width] × [0, box.height]``, clipped to the
    #: box. Draw only - never measure text here (paint-never-measures). The
    #: first argument is the canvas context (``Any`` - no Qt in solidwriting.layout).
    paint: Callable[[Any, CustomBlockBox, Any], None]
    #: OPTIONAL: serialize the block to WordprocessingML for ``.docx`` export.
    #: Omit and export is lossy (a placeholder empty paragraph is emitted).
    to_ooxml: Callable[[Any], str] | None = None
    #: How to render this block into PDF. Default ``"vector"``: ``paint()`` is
    #: replayed through a PaintSurface-to-PDF shim. ``"raster"`` is a reserved
    #: escape hatch (until it ships, a raster block reserves its space and
    #: reports a warning).
    pdf: Literal["vector", "raster"] | None = None


_REGISTRY: dict[str, CustomBlockType] = {}
_REGISTRY_GENERATION = 0


def register_block_type(definition: CustomBlockType) -> Callable[[], None]:
    """Register a custom block type; returns a disposer that unregisters it.

    overwrites the previous registration (with a warning), so hot-reload /
    re-registration is safe.
    """
    global _REGISTRY_GENERATION
    if definition.type in _REGISTRY:
        msg = (
            "[solidwriting] registerBlockType: overwriting existing block type "
            f'"{definition.type}"'
        )
        warnings.warn(msg, stacklevel=2)
    if _REGISTRY.get(definition.type) is not definition:
        _REGISTRY_GENERATION += 1
    _REGISTRY[definition.type] = definition

    def dispose() -> None:
        global _REGISTRY_GENERATION
        # No-op after the type was overwritten.
        if _REGISTRY.get(definition.type) is definition:
            del _REGISTRY[definition.type]
            _REGISTRY_GENERATION += 1

    return dispose


def _block_type_registry_generation() -> int:
    """Return the generation of the in-process custom block registry."""
    return _REGISTRY_GENERATION


def get_block_type(type: str) -> CustomBlockType | None:
    """Look up a registered block type, or None.

    """
    return _REGISTRY.get(type)


def has_block_type(type: str) -> bool:
    """Whether a block type is registered.

    """
    return type in _REGISTRY


def _clear_block_types() -> None:
    """Test-only: clear all registrations.

    """
    global _REGISTRY_GENERATION
    if _REGISTRY:
        _REGISTRY_GENERATION += 1
    _REGISTRY.clear()
