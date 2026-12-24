# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""DOCX media naming adapter over :mod:`unified_libs.opc.media_pack`."""

from __future__ import annotations

from unified_libs.opc.media_pack import MediaManager
from unified_libs.opc.media_pack import sniff_image_type as _sniff  # noqa: F401 - compatibility alias

__all__ = ["MediaManager"]
