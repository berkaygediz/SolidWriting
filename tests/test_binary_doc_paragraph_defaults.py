# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Binary DOC paragraph defaults and explicit spacing."""

import struct
from dataclasses import replace

import pytest

from solidwriting.formats.doc.fkp import PapxRun
from solidwriting.formats.doc.importer import (
    _FcLookup,
    _Mint,
    _para_style,
    _paragraph,
    _PieceLookup,
    _StyleCtx,
)
from solidwriting.formats.doc.piece import Piece
from solidwriting.formats.doc.sprm import SPRM_PDYAAFTER, SPRM_PDYALINE, parse_grpprl
from solidwriting.model.defaults import DEFAULT_PARA_STYLE
from solidwriting.model.stylesheet import NamedStyle, Stylesheet, resolve_style


def test_binary_doc_word_paragraph_defaults() -> None:
    style = _para_style(())
    assert style.line_height == 1.0
    assert style.space_before_px == 0.0
    assert style.space_after_px == 0.0
    assert DEFAULT_PARA_STYLE.line_height == 1.5
    assert DEFAULT_PARA_STYLE.space_after_px == 12.0


def test_binary_doc_inherited_spacing_overrides_defaults() -> None:
    inherited = replace(_para_style(()), line_height=1.25, space_after_px=8.0)
    assert _para_style((), inherited) == inherited
    direct = parse_grpprl(
        struct.pack("<HhH", SPRM_PDYALINE, 360, 1)
        + struct.pack("<Hh", SPRM_PDYAAFTER, 90)
    )
    style = _para_style(direct, inherited)
    assert style.line_height == pytest.approx(1.5)
    assert style.space_after_px == pytest.approx(6.0)


def test_binary_doc_paragraph_uses_inherited_style_and_direct_spacing() -> None:
    sheet = Stylesheet(
        styles=(
            NamedStyle(id="Normal", name="Normal", char={}, para={"line_height": 1.25}),
            NamedStyle(
                id="Child", name="Child", based_on="Normal", char={}, para={"space_after_px": 8.0}
            ),
        ),
        default_style_id="Normal",
    )
    styles = _StyleCtx(sheet, {1: "Child"}, {1: resolve_style(sheet, "Child")})
    direct = parse_grpprl(struct.pack("<HhH", SPRM_PDYALINE, 360, 1))
    paragraph = _paragraph(
        _Mint(),
        "text\r",
        0,
        4,
        _PieceLookup((Piece(0, 5, 0, True),)),
        _FcLookup(()),
        _FcLookup((PapxRun(4, 5, 1, direct),)),
        (),
        bytearray(5),
        (),
        None,
        styles=styles,
    )
    assert paragraph.style.named_style == "Child"
    assert paragraph.style.line_height == pytest.approx(1.5)
    assert paragraph.style.space_after_px == pytest.approx(8.0)
    assert paragraph.style.space_before_px == 0.0
