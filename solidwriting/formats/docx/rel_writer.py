# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""DOCX relationship writer adapter over :mod:`unified_libs.opc.rel_writer`."""

from __future__ import annotations

from unified_libs.opc.rel_writer import BASE as BASE
from unified_libs.opc.rel_writer import (
    REL,
    Rel,
    RelManager,
    rels_xml,
)

__all__ = ["REL", "Rel", "RelManager", "rels_xml"]
