# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Compatibility facade for the shared WordprocessingML property decoders."""

from unified_libs.ooxml.wml.props import (
    JC_MAP,
    decode_doc_grid,
    decode_line_numbering,
    decode_para_props,
    decode_run_props,
)
from unified_libs.ooxml.wml.props import _bag_sig as _bag_sig

__all__ = [
    "JC_MAP",
    "decode_doc_grid",
    "decode_line_numbering",
    "decode_para_props",
    "decode_run_props",
]
