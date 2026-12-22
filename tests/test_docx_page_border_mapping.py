# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
from __future__ import annotations

import pytest

from solidwriting.formats.docx.map_to_model import ir_page_borders_to_model
from solidwriting.formats.docx.types import IRPageBorderEdge, IRPageBorders


@pytest.mark.parametrize(
    ("size_eighth_points", "expected_width_px"),
    [
        (None, 1.0),
        (0.0, 2.0 / 6.0),
        (1.0, 2.0 / 6.0),
        (2.0, 2.0 / 6.0),
        (8.0, 8.0 / 6.0),
        (96.0, 96.0 / 6.0),
        (120.0, 96.0 / 6.0),
    ],
)
def test_import_clamps_page_border_sz_to_spec_range(
    size_eighth_points: float | None, expected_width_px: float
) -> None:
    borders = ir_page_borders_to_model(
        IRPageBorders(
            top=IRPageBorderEdge(style="thick", sz=size_eighth_points)
        )
    )

    assert borders.top is not None
    assert borders.top.width_px == pytest.approx(expected_width_px)
