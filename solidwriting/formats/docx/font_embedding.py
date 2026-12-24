# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Compatibility shim for :mod:`unified_libs.ooxml.font_embedding`."""

from __future__ import annotations

from unified_libs.ooxml.font_embedding import ODTTF_CONTENT_TYPE as ODTTF_CONTENT_TYPE
from unified_libs.ooxml.font_embedding import (
    EmbeddedFace,
    EmbeddingParts,
    build_embedding,
    font_table_xml,
)

__all__ = [
    "EmbeddedFace",
    "EmbeddingParts",
    "build_embedding",
    "font_table_xml",
]
