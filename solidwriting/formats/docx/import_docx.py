# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Import a DOCX package into the document model."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import (
    ImportError,
    ImportPhase,
    ImportResult,
    ImportWarning,
)

__all__ = [
    "ImportError",
    "ImportOptions",
    "ImportPhase",
    "ImportResult",
    "ImportWarning",
    "import_docx",
]


@dataclass(frozen=True, slots=True)
class ImportOptions:

    on_progress: Callable[[ImportPhase, float], None] | None = None


def import_docx(data: bytes, opts: ImportOptions | None = None) -> ImportResult:
    options = ImportOptions() if opts is None else opts
    try:
        return run_import(data, options.on_progress)
    except ImportError:
        raise
    except Exception as err:
        raise ImportError("MALFORMED_XML", str(err)) from err
