# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The object frame view layer - ``solidwriting.ui.object_frame`` (the Qt ``ObjectFrameView``).

``solidwriting/input/object_controller`` speaks a protocol of WRITES (``frame_box``,
``handle_style``, ``capture_pointer``…); :mod:`solidwriting.ui.object_frame` implements it
with graphics items parented to the page, and these tests pin the three things that protocol
cannot express on its own:
"""

from __future__ import annotations

from typing import Any

from e2e_helpers import build as build  # the shared mount fixture (re-export; ruff-safe)
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QImage

from solidwriting.input.object_controller import HANDLES, BoxPx
from solidwriting.layout.geometry import Rect
from solidwriting.ui.object_frame import (
    BADGE_BASE,
    BADGE_FONT_PX,
    BADGE_SNAP,
    HANDLE_HIT_RADIUS_PX,
    ROTATE_HIT_RADIUS_PX,
    QtObjectFrameView,
    qt_cursor,
)
from solidwriting.ui.scene import PaintView

#: The box every test pins: doc px (zoom 1) at (100, 200), 300x160.
_BOX = BoxPx(left=100.0, top=200.0, width=300.0, height=160.0)

#: ``HANDLES`` order - (``se`` is index 4).
_SE = next(i for i, spec in enumerate(HANDLES) if spec.name == "se")


def _box_tuple(box: Any) -> tuple[float, float, float, float]:
    return (box.left(), box.top(), box.width(), box.height())


def _pt(editor: Any, point: QPointF) -> QPointF:
    """A page-local doc-px point → a VIEWPORT point (what the pointer speaks)."""
    frame = editor.object_frame_view.frame_item
    page = frame.parentItem()
    assert page is not None, "the frame is not mounted on a page"
    return editor.view.mapFromScene(page.mapToScene(point))


def _mounted(editor: Any) -> QtObjectFrameView:
    """A frame view with a box pinned on page 0 and every affordance shown.

    The view is exercised directly (no shape needed): this file pins the VIEW,
    not the controller that drives it."""
    view = editor.object_frame_view
    host = view.page_host(0)
    assert host is not None, "the page box for page 0 does not exist"
    view.mount_frame(host)
    view.frame_box(_BOX)
    for index in range(len(HANDLES)):
        view.handle_style(index, True, 0.0)
    view.rotate_visible(True)
    view.frame_visible(True)
    return view


def _lum(ch: float) -> float:
    """WCAG 2.1 relative luminance - ``ch`` is already an sRGB channel 0..1."""
    return ch / 12.92 if ch <= 0.04045 else ((ch + 0.055) / 1.055) ** 2.4


def _contrast(a: str, b: str) -> float:
    """The WCAG 2.1 contrast ratio between two ``#rrggbb`` colours."""
    ca, cb = QColor(a), QColor(b)
    la = 0.2126 * _lum(ca.redF()) + 0.7152 * _lum(ca.greenF()) + 0.0722 * _lum(ca.blueF())
    lb = 0.2126 * _lum(cb.redF()) + 0.7152 * _lum(cb.greenF()) + 0.0722 * _lum(cb.blueF())
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def _pill_ink(shot: QImage) -> tuple[str, str, float]:
    """The painted (face, ink, contrast) of a rendered badge pill.

    The face is the DOMINANT opaque colour - a corner pixel lands on the
    rounded-corner antialiasing instead, which reads as a phantom grey. The
    ink is whichever non-face opaque colour has the strongest contrast:
    antialiased glyph edges fall between face and ink, so the strongest pixel
    reads closest to the painted ink without a pixel-count cut-off that can
    drop a pure-white core on a narrower fallback font."""
    counts: dict[str, int] = {}
    for y in range(shot.height()):
        for x in range(shot.width()):
            colour = shot.pixelColor(x, y)
            if colour.alpha() >= 250:
                name = colour.name()
                counts[name] = counts.get(name, 0) + 1
    assert counts, "the badge rendered no opaque pixel at all"
    face = max(counts, key=lambda name: counts[name])
    ink, best = face, 0.0
    for name in counts:
        if name == face:
            continue
        ratio = _contrast(name, face)
        if ratio > best:
            best, ink = ratio, name
    assert best > 0.0, "no ink was found on the pill"
    return face, ink, best


# --- the coordinate contract ----------------------------------------------------


def test_frame_box_divides_the_zoomed_box_once_into_document_px(build: Any) -> None:
    """Divide once on the way in, and a later zoom change needs no rewrite -
    the frame simply rides the view's transform."""
    editor = build()
    view = editor.object_frame_view
    frame = view.frame_item

    editor.view.apply_zoom(2.0)
    view.frame_box(BoxPx(left=200.0, top=400.0, width=600.0, height=800.0))
    assert _box_tuple(frame.box) == (100.0, 200.0, 300.0, 400.0)

    # A zoom alone leaves the stored document px alone (no re-pin, no drift).
    editor.view.apply_zoom(4.0)
    assert _box_tuple(frame.box) == (100.0, 200.0, 300.0, 400.0)

    # At 1x a zoomed box passes through untouched.
    editor.view.apply_zoom(1.0)
    view.frame_box(BoxPx(left=10.0, top=20.0, width=30.0, height=40.0))
    assert _box_tuple(frame.box) == (10.0, 20.0, 30.0, 40.0)
    editor.view.apply_zoom(1.0)


# --- hit testing -----------------------------------------------------------------


def test_handle_hit_returns_the_nearest_handle_within_the_hit_radius(
    build: Any,
) -> None:
    """Handle hit returns the nearest handle within the hit radius.

    Outside the radius - or on a hidden handle - the hit is a miss, and a
    parked capture parks the hit test too (the drag owns the pointer)."""
    editor = build()
    view = _mounted(editor)
    centre = _pt(editor, view.frame_item.handle_center(_SE))

    assert HANDLES[_SE].name == "se"
    assert view.handle_at(centre.x(), centre.y()) == "se"
    assert view.handle_at(centre.x() + 5.0, centre.y()) == "se"  # inside 5.5px
    assert view.handle_at(centre.x() + 6.0, centre.y()) is None  # outside it

    view.handle_style(_SE, False, 0.0)  # hidden handles are not targets
    assert view.handle_at(centre.x(), centre.y()) is None
    view.handle_style(_SE, True, 0.0)
    assert view.handle_at(centre.x(), centre.y()) == "se"

    view.capture_pointer("handle:se", 1)  # a captured pointer parks hit tests
    assert view.handle_at(centre.x(), centre.y()) is None
    view.release_pointer("handle:se", 1)
    assert view.handle_at(centre.x(), centre.y()) == "se"
    assert HANDLE_HIT_RADIUS_PX == 5.5, "the hit radius drifted from the layout box"


def test_rotate_hit_is_checked_only_when_the_rotate_circle_is_shown(
    build: Any,
) -> None:
    """Rotate hit is checked only when the rotate circle is shown."""
    editor = build()
    view = _mounted(editor)
    centre = _pt(editor, view.frame_item.rotate_center())
    handle_centre = _pt(editor, view.frame_item.handle_center(_SE))

    assert view.rotate_at(centre.x(), centre.y()) is True
    assert view.rotate_at(centre.x() + 10.0, centre.y()) is False  # outside 9px
    assert view.handle_at(centre.x(), centre.y()) is None
    assert ROTATE_HIT_RADIUS_PX == 9.0, "the rotate radius drifted from the layout box"

    view.rotate_visible(False)
    assert view.rotate_at(centre.x(), centre.y()) is False
    view.rotate_visible(True)
    assert view.rotate_at(centre.x(), centre.y()) is True

    view.frame_visible(False)  # no frame ⇒ no hits at all
    assert view.rotate_at(centre.x(), centre.y()) is False
    assert view.handle_at(handle_centre.x(), handle_centre.y()) is None


def test_capture_pointer_parks_the_drag_token_and_release_swallows_a_foreign_release(
    qapp: Any,
) -> None:
    """Pointer capture never raises, and a foreign release is swallowed."""
    _ = qapp
    view = QtObjectFrameView(PaintView())
    assert view.active_capture is None

    view.capture_pointer("handle:se", 7)
    assert view.active_capture == "handle:se"
    view.release_pointer("rotate", 9)  # foreign release → swallowed
    assert view.active_capture == "handle:se", "a foreign release dropped the capture"
    view.release_pointer("handle:se", 7)
    assert view.active_capture is None
    view.release_pointer("handle:se", 7)  # idempotent
    assert view.active_capture is None

    view.capture_pointer("rotate", 1)
    assert view.active_capture == "rotate"
    view.release_pointer("rotate", 1)
    assert view.active_capture is None
    view.dispose()
    view.dispose()  


def test_cursor_at_maps_a_handle_to_its_cursor_name(build: Any) -> None:
    """``cursor_at`` names the affordance under the pointer so the host can set
    the viewport cursor - and returns None when there is none to restore."""
    editor = build()
    view = _mounted(editor)
    assert qt_cursor(HANDLES[_SE].cursor) == Qt.CursorShape.SizeFDiagCursor

    centre = _pt(editor, view.frame_item.handle_center(_SE))
    assert view.cursor_at(centre.x(), centre.y()) == HANDLES[_SE].cursor
    assert view.cursor_at(centre.x(), centre.y() + 200.0) is None  # off everything

    rotate_centre = _pt(editor, view.frame_item.rotate_center())
    assert view.cursor_at(rotate_centre.x(), rotate_centre.y()) == "grab"
    assert qt_cursor("grab") == Qt.CursorShape.OpenHandCursor
    view.rotate_cursor("grabbing")  # - the drag swaps to a closed hand
    assert view.cursor_at(rotate_centre.x(), rotate_centre.y()) == "grabbing"
    assert qt_cursor("grabbing") == Qt.CursorShape.ClosedHandCursor


# --- the co-select outline pool  ----------------------------


def test_co_select_place_outlines_each_co_selected_shape_on_its_page(build: Any) -> None:
    """``refresh_multi_select_overlay``'s pool: one outline per co-selected shape,
    parented to THAT shape's page box and outset by the 2px outline stroke -
    ``None`` host means no page to draw on and the outline stays hidden."""
    editor = build()
    overlay = editor.co_select_overlay

    rect = Rect(page_index=0, x=50.0, y=60.0, width=100.0, height=80.0)
    assert overlay.place(0, rect, editor.object_frame_view.page_host(0)) is True
    first = overlay.items[0]
    assert first.shown is True
    assert first.parentItem() is editor.view.surfaces[0]
    assert _box_tuple(first.box) == (48.0, 58.0, 104.0, 84.0)


    second_rect = Rect(page_index=0, x=300.0, y=400.0, width=60.0, height=40.0)
    assert overlay.place(1, second_rect, editor.object_frame_view.page_host(0)) is True
    assert len(overlay.items) == 2
    assert _box_tuple(overlay.items[1].box) == (298.0, 398.0, 64.0, 44.0)

    assert overlay.place(2, rect, None) is False  # no page to draw on
    assert overlay.items[2].shown is False
    assert overlay.items[0].shown is True  # a miss does not disturb its neighbours

    overlay.hide_all()
    assert not any(item.shown for item in overlay.items)


# --- the angle badge -----------------------------------------------------------


def test_the_rotate_badge_ink_clears_wcag_aa_on_both_of_its_pills(build: Any) -> None:
    """The rotate badge ink clears wcag aa on both of its pills."""
    editor = build()
    view = _mounted(editor)
    assert BADGE_FONT_PX == 11, "the badge font drifted from the expected 11px"

    ratios: dict[str, float] = {}
    for tag, snapped in (("base", False), ("snap", True)):
        view.badge_paint("45°", snapped)
        view.badge_visible(True)
        badge = view._badge
        # ``display`` is the widget's OWN flag (``isVisible`` would also ask
        # every ancestor, and this file never shows the window).
        assert badge.isHidden() is False
        assert badge.text() == "45°"

        font = badge.font()
        assert font.pixelSize() == BADGE_FONT_PX, "the badge font size drifted"
        assert int(font.weight()) == int(QFont.Weight.DemiBold), "the badge is no longer 600"
        assert font.family() == "Arial", "the badge font family drifted"

        shot = QImage(badge.size(), QImage.Format.Format_ARGB32)
        shot.fill(QColor(0, 0, 0, 0))
        badge.render(shot)

        face, _ink, ratio = _pill_ink(shot)
        assert face == (BADGE_SNAP if snapped else BADGE_BASE), "the pill colour drifted"
        assert badge.palette().color(badge.foregroundRole()).name() == "#ffffff", (
            "the badge ink drifted from #fff"
        )
        assert ratio >= 4.5, f"{tag} pill is below WCAG AA at {ratio:.2f}:1"
        ratios[tag] = ratio

    # The blue is the thin margin of the two - a reader who tightens it loses AA.
    assert ratios["base"] < ratios["snap"], "the snap green is now the harder read"
    assert _contrast(BADGE_BASE, "#ffffff") >= 4.5, "the base blue no longer clears AA"
    assert _contrast(BADGE_SNAP, "#ffffff") >= 4.5, "the snap green no longer clears AA"
