# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Binary Word LSPD line-spacing decoding."""

import struct
from dataclasses import replace

import pytest

from solidwriting.formats.doc.importer import _para_style
from solidwriting.formats.doc.sprm import SPRM_PDYALINE, parse_grpprl
from solidwriting.model.defaults import DEFAULT_PARA_STYLE


@pytest.mark.parametrize(
    ("value", "multiple", "rule", "height", "factor"),
    [(360, 1, None, None, 1.5), (-400, 0, "exact", 400 / 15, None),
     (300, 0, "atLeast", 20.0, None)],
)
def test_doc_binary_line_spacing_lspd_decoding(
    value: int, multiple: int, rule: str | None, height: float | None, factor: float | None
) -> None:
    raw = struct.pack("<HhH", 0x6412, value, multiple)
    parsed = parse_grpprl(raw)
    assert len(parsed) == 1
    assert parsed[0].sprm == SPRM_PDYALINE
    base = replace(DEFAULT_PARA_STYLE, line_rule="exact", line_height_px=40.0)
    style = _para_style(parsed, base)
    assert style.line_rule == rule
    assert style.line_height_px == height
    if factor is not None:
        assert style.line_height == factor
