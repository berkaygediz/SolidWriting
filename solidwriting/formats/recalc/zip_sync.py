# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Stable-timestamp ZIP rewrite adapter over :mod:`unified_libs.opc.zip_sync`."""

from __future__ import annotations

from unified_libs.opc.zip_sync import _ZIP_EPOCH as _ZIP_EPOCH
from unified_libs.opc.zip_sync import (
    unzip_sync,
    zip_sync,
)

__all__ = ["unzip_sync", "zip_sync"]
