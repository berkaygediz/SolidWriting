# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
from __future__ import annotations

import pytest

from solidwriting.layout.paint_style import page_border_segments
from solidwriting.model.document import PageBorderEdge, PageBorders, PageMargins


@pytest.mark.parametrize("offset_from", ["page", "text"])
@pytest.mark.parametrize("style", ["single", "double", "thick"])
def test_page_border_space_is_measured_to_nearest_stroke_edge(
    offset_from: str, style: str
) -> None:
    page_width = 816.0
    page_height = 1056.0
    margins = PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0)
    edge = PageBorderEdge(
        style=style, width_px=4.0 / 3.0, color="#ff0000", space_px=32.0
    )
    borders = PageBorders(
        top=edge,
        right=edge,
        bottom=edge,
        left=edge,
        offset_from=offset_from,  # type: ignore[arg-type]
    )

    segments = page_border_segments(borders, page_width, page_height, margins)
    group_size = 2 if style == "double" else 1
    groups = tuple(
        segments[index : index + group_size]
        for index in range(0, len(segments), group_size)
    )
    assert len(groups) == 4
    width = groups[0][0].width_px
    assert all(segment.width_px == width for segment in segments)

    if offset_from == "page":
        top, bottom, left, right = (group[0] for group in groups)
        assert top.y1 - width / 2 == pytest.approx(32.0)
        assert bottom.y1 + width / 2 == pytest.approx(page_height - 32.0)
        assert left.x1 - width / 2 == pytest.approx(32.0)
        assert right.x1 + width / 2 == pytest.approx(page_width - 32.0)
    else:
        top, bottom, left, right = (group[-1] for group in groups)
        assert top.y1 + width / 2 == pytest.approx(margins.top - 32.0)
        assert bottom.y1 - width / 2 == pytest.approx(
            page_height - margins.bottom + 32.0
        )
        assert left.x1 + width / 2 == pytest.approx(margins.left - 32.0)
        assert right.x1 - width / 2 == pytest.approx(
            page_width - margins.right + 32.0
        )


@pytest.mark.parametrize("style", ["single", "double", "dashed", "thick"])
@pytest.mark.parametrize("width_px", [2.0 / 6.0, 8.0 / 6.0, 16.0])
def test_page_border_stroke_width_preserves_ooxml_point_size(
    style: str, width_px: float
) -> None:
    edge = PageBorderEdge(style=style, width_px=width_px, color="#ff0000")
    segments = page_border_segments(
        PageBorders(top=edge),
        816.0,
        1056.0,
        PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0),
    )

    assert segments
    assert all(segment.width_px == pytest.approx(width_px) for segment in segments)
