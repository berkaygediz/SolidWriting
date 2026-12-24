# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""DOCX relationship reader adapter over :mod:`unified_libs.opc.relationships`.

The writing side - ``RelManager`` (``list_rels``), ``rels_xml`` - lives in
:mod:`solidwriting.formats.docx.rel_writer`.
"""

from __future__ import annotations

from typing import cast

from unified_libs.opc.errors import PackageError
from unified_libs.opc.relationships import (
    Relationship,
    Relationships,
    find_by_type,
    rels_part_for,
)
from unified_libs.opc.relationships import _resolve_target as _resolve_target
from unified_libs.opc.relationships import parse_relationships as _parse_relationships

from solidwriting.formats.docx.types import ImportError, ImportErrorCode

__all__ = [
    "Relationship",
    "Relationships",
    "find_by_type",
    "parse_relationships",
    "rels_part_for",
]


def parse_relationships(rels_xml: str, source_part: str) -> Relationships:
    """Parse a ``.rels`` part, mapping malformed XML to ``ImportError``."""
    try:
        return _parse_relationships(rels_xml, source_part)
    except PackageError as exc:
        raise ImportError(cast(ImportErrorCode, exc.code), str(exc)) from None
