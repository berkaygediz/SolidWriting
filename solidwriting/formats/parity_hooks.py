# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Stage 7 parity hook scaffolding (empty measurement placeholders only).

Defines the typed registry and hook contracts for format parity evaluation
without bundling corpus files or executing heavy external suites by default.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

__all__ = [
    "DEFAULT_PARITY_REGISTRY",
    "ParityCheckHook",
    "ParityFormatId",
    "ParityHookRegistry",
    "ParityProbeSpec",
    "ParityResult",
]

ParityFormatId = Literal[
    "docx",
    "docm",
    "doc",
    "odt",
    "rtf",
    "markdown",
    "html",
    "pdf",
    "latex",
    "metafile",
]


@dataclass(frozen=True, slots=True)
class ParityProbeSpec:
    """Descriptor for an optional format parity comparison slot."""

    format_id: ParityFormatId
    label: str
    reference_engine: str
    enabled: bool = False


@dataclass(frozen=True, slots=True)
class ParityResult:
    """Normalized outcome returned by an external parity comparison hook."""

    format_id: ParityFormatId
    passed: bool
    score: float = 0.0
    notes: str = ""


ParityCheckHook = Callable[[str], ParityResult]


class ParityHookRegistry:
    """Registry holding optional Stage 7 format parity probes and callbacks."""

    def __init__(self, specs: tuple[ParityProbeSpec, ...] = ()) -> None:
        self._specs: dict[ParityFormatId, ParityProbeSpec] = {
            spec.format_id: spec for spec in specs
        }
        self._hooks: dict[ParityFormatId, ParityCheckHook] = {}

    def specs(self) -> tuple[ParityProbeSpec, ...]:
        """Return registered format probe specs in insertion order."""
        return tuple(self._specs.values())

    def register(self, format_id: ParityFormatId, hook: ParityCheckHook) -> None:
        """Bind a parity runner callable for ``format_id``."""
        self._hooks[format_id] = hook

    def has_hook(self, format_id: ParityFormatId) -> bool:
        """Return whether a concrete parity callback is attached for ``format_id``."""
        return format_id in self._hooks

    def hook_for(self, format_id: ParityFormatId) -> ParityCheckHook | None:
        """Return the registered parity callback for ``format_id`` if any."""
        return self._hooks.get(format_id)


DEFAULT_PARITY_REGISTRY: ParityHookRegistry = ParityHookRegistry(
    specs=(
        ParityProbeSpec("docx", "DOCX OOXML Layout Parity", "word_2024"),
        ParityProbeSpec("docm", "DOCM Macro Retention Parity", "word_2024"),
        ParityProbeSpec("doc", "Legacy DOC Import Parity", "word_2024"),
        ParityProbeSpec("odt", "ODT Round-Trip Parity", "libreoffice"),
        ParityProbeSpec("rtf", "RTF Import/Export Parity", "libreoffice"),
        ParityProbeSpec("markdown", "Markdown Round-Trip Parity", "internal"),
        ParityProbeSpec("html", "HTML Import/Export Parity", "internal"),
        ParityProbeSpec("pdf", "PDF Visual Page Fidelity", "pdf_render"),
        ParityProbeSpec("latex", "LaTeX Export Parity", "internal"),
        ParityProbeSpec("metafile", "WMF/EMF Vector Fidelity", "word_2024"),
    )
)
