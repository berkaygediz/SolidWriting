# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Compatibility shim for :mod:`unified_libs.ooxml.schema_order`."""

from __future__ import annotations

from unified_libs.ooxml.schema_order import (
    PPR_ORDER,
    RPR_ORDER,
    SECTPR_ORDER,
    TCPR_ORDER,
    order_children,
)
from unified_libs.ooxml.schema_order import tag_of as tag_of

__all__ = ["PPR_ORDER", "RPR_ORDER", "SECTPR_ORDER", "TCPR_ORDER", "order_children"]
