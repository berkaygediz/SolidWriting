# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression: ruler origin after init / resize / scroll.

Real-session symptom: after ``run_solidwriting.py`` started (or the window was
resized), the horizontal and vertical rulers sat offset from the page - their
origin was read from a stale box, so the indent/margin markers pointed into
empty space.

Harness rules: session ``qapp`` (tests/conftest.py), offscreen platform, no
event loop, no ``-q`` overrides, no new skips."""

from __future__ import annotations

from typing import Any

import pytest
from e2e_helpers import build as build  # noqa: F401 - fixture re-export
from e2e_helpers import doc_of

#: Two short paragraphs - a single page, so "topmost visible page" is p0's page.
TEXTS = ("one", "two")


# ---------------------------------------------------------------------------
# independent expectations
# ---------------------------------------------------------------------------


def _expected_hruler(editor: Any) -> tuple[float, float, float, float]:
    """``(page_left, page_width, content_left, content_right)`` in client px."""
    zoom = editor.view.layer.get_zoom()
    container_w, _ = editor.view.container_client_size()
    scroll_x, _ = editor.view.scroll_offset()
    page_w = editor.tree.pages[0].width_px
    page_width = page_w * zoom
    if page_width > container_w:
        page_left = -scroll_x
    else:
        page_left = (container_w - page_width) / 2 - scroll_x
    margins = editor.runtime.doc.section.margin_px
    return (
        page_left,
        page_width,
        page_left + margins.left * zoom,
        page_left + page_width - margins.right * zoom,
    )


def _expected_vruler(editor: Any) -> tuple[float, float, float]:
    """Expected vruler."""
    zoom = editor.view.layer.get_zoom()
    _scroll_x, scroll_y = editor.view.scroll_offset()
    page_h = editor.tree.pages[0].height_px
    page_top = editor.view.layer.gap * zoom - scroll_y  # wrap padding-top gap
    margins = editor.runtime.doc.section.margin_px
    return (
        page_top,
        page_top + margins.top * zoom,
        page_top + page_h * zoom - margins.bottom * zoom,
    )


def _assert_hruler_fresh(editor: Any) -> None:
    geom = editor.ruler.geom
    assert geom is not None, "the horizontal ruler has no geometry"
    left, width, content_left, content_right = _expected_hruler(editor)
    assert geom.page_left == pytest.approx(left)
    assert geom.page_width == pytest.approx(width)
    assert geom.content_left == pytest.approx(content_left)
    assert geom.content_right == pytest.approx(content_right)


def _assert_vruler_fresh(editor: Any) -> None:
    geom = editor.vruler.geom
    assert geom is not None, "the vertical ruler has no geometry"
    top, content_top, content_bottom = _expected_vruler(editor)
    assert geom.page_top == pytest.approx(top)
    assert geom.content_top == pytest.approx(content_top)
    assert geom.content_bottom == pytest.approx(content_bottom)


# ---------------------------------------------------------------------------
# init / resize / scroll
# ---------------------------------------------------------------------------


def test_the_ruler_origin_is_fresh_after_the_first_show(build: Any, qapp: Any) -> None:
    """The init case: showing the shell gives the viewport its real size, and
    the ruler must follow the viewport layout.

    The ``before_container != after_container`` guard proves the show really
    resized the viewport, i.e. the test can fail.
    """
    editor = build(doc=doc_of(*TEXTS))
    before_container, _ = editor.view.container_client_size()
    editor.window.show()
    qapp.processEvents()
    after_container, _ = editor.view.container_client_size()
    assert (
        after_container != before_container
    ), "the show did not resize the viewport - test impotent"
    _assert_hruler_fresh(editor)


def test_the_ruler_origin_follows_the_viewport_across_a_resize(
    build: Any, qapp: Any
) -> None:
    """Also asserts the paint layer's own page box moved with it (the resize
    branch runs ``layer.refresh_layout()`` first, so ruler and layer read the
    same rect)."""
    editor = build(doc=doc_of(*TEXTS))
    editor.window.show()
    qapp.processEvents()
    before_left, *_ = _expected_hruler(editor)

    editor.window.resize(1100, 760)
    qapp.processEvents()
    after_left, *_ = _expected_hruler(editor)
    assert after_left != before_left, "the resize did not move the page box — test impotent"
    _assert_hruler_fresh(editor)

    zoom = editor.view.layer.get_zoom()
    scroll_x, _ = editor.view.scroll_offset()
    layer_left = editor.view.layer.page_geometry(0)[0] * zoom - scroll_x
    assert editor.ruler.geom is not None
    assert editor.ruler.geom.page_left == pytest.approx(layer_left)


def test_the_ruler_origin_follows_horizontal_scroll(build: Any, qapp: Any) -> None:
    """The ruler origin follows horizontal scroll."""
    editor = build(doc=doc_of(*TEXTS))
    editor.window.show()
    qapp.processEvents()
    editor.view.horizontalScrollBar().setValue(20)
    qapp.processEvents()
    scroll_x, _ = editor.view.scroll_offset()
    assert scroll_x == pytest.approx(20), "the horizontal scroll did not take"
    _assert_hruler_fresh(editor)


def test_the_vruler_follows_the_topmost_page_across_resize_and_scroll(
    build: Any, qapp: Any
) -> None:
    """The vruler follows the topmost page across resize and scroll."""
    editor = build(doc=doc_of(*TEXTS))
    editor.window.show()
    qapp.processEvents()
    _assert_vruler_fresh(editor)

    editor.window.resize(1100, 760)
    qapp.processEvents()
    _assert_vruler_fresh(editor)

    editor.view.verticalScrollBar().setValue(60)
    qapp.processEvents()
    _scroll_x, scroll_y = editor.view.scroll_offset()
    assert scroll_y == pytest.approx(60), "the vertical scroll did not take"
    _assert_vruler_fresh(editor)
