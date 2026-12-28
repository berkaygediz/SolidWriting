# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The original-size silhouette is a drag overlay, not a fixture.

Pressing a resize handle arms two overlays: the live preview bitmap and a dashed
outline pinned to the footprint the object started from, so the drag can be
judged against the original size. Releasing the handle inactive the preview
bitmap only, which left the dashed outline on the page for the rest of the
session, and so did deselecting the object. Both overlays are now inactive by
the one funnel every teardown path already runs through."""

from __future__ import annotations

from solidwriting.input.object_controller import (
    BoxPx,
    ClientRect,
    FramePointerEvent,
    ObjectFrame,
    ObjectFrameDeps,
    PageHost,
)
from solidwriting.layout.geometry import Rect


class _Host:
    """The page element the overlay parents onto."""

    def __init__(self, client_width: float = 800.0) -> None:
        self._client_width = client_width

    @property
    def client_width(self) -> float:
        return self._client_width

    @property
    def background_color(self) -> str:
        return "#ffffff"


class _RecordingView:
    """Keeps only the writes this test asserts on; the rest are inert."""

    def __init__(self) -> None:
        self.size_ghost_visibility: list[bool] = []
        self.ghost_hide_calls = 0
        self.ghost_box_calls: list[tuple[BoxPx, float, float, float, float]] = []

    def mount_frame(self, host: PageHost) -> None:
        return

    def mount_ghost(self, host: PageHost) -> None:
        return

    def mount_size_ghost(self, host: PageHost) -> None:
        return

    def mount_badge(self) -> None:
        return

    def mount_crop(self, host: PageHost) -> None:
        return

    def frame_box(self, box: BoxPx) -> None:
        return

    def frame_visible(self, visible: bool) -> None:
        return

    def frame_transform(self, deg: float | None) -> None:
        return

    def frame_accessible_name(self, name: str | None) -> None:
        return

    def frame_client_rect(self) -> ClientRect:
        return ClientRect(left=0.0, top=0.0, width=0.0, height=0.0)

    def handle_style(self, index: int, visible: bool, corner_outset: float) -> None:
        return

    def rotate_visible(self, visible: bool) -> None:
        return

    def rotate_handle_left(self, flipped: bool) -> None:
        return

    def rotate_cursor(self, cursor: str) -> None:
        return

    def badge_anchor(self, x: float, y: float) -> None:
        return

    def badge_paint(self, text: str, snapped: bool) -> None:
        return

    def badge_visible(self, visible: bool) -> None:
        return

    def ghost_arm(self, src: str, backdrop: str) -> None:
        return

    def ghost_box(
        self, box: BoxPx, bg_pos_x: float, bg_pos_y: float, size_w: float, size_h: float
    ) -> None:
        self.ghost_box_calls.append((box, bg_pos_x, bg_pos_y, size_w, size_h))

    def ghost_move_cross_page(
        self,
        source_host: PageHost,
        target_host: PageHost,
        source_box: BoxPx,
        target_box: BoxPx,
        src: str,
        source_backdrop: str,
        target_backdrop: str,
    ) -> None:
        return

    def ghost_hide(self) -> None:
        self.ghost_hide_calls += 1

    def size_ghost_box(self, box: BoxPx) -> None:
        return

    def size_ghost_visible(self, visible: bool) -> None:
        self.size_ghost_visibility.append(visible)

    def crop_backgrounds(self, src: str | None) -> None:
        return

    def crop_visible(self, visible: bool) -> None:
        return

    def crop_paint(self, full: BoxPx, win: BoxPx, win_bg_pos: tuple[float, float]) -> None:
        return

    def capture_pointer(self, target: str, pointer_id: int) -> None:
        return

    def release_pointer(self, target: str, pointer_id: int) -> None:
        return

    def dispose(self) -> None:
        return


def _frame_and_view() -> tuple[ObjectFrame, _RecordingView]:
    view = _RecordingView()
    host = _Host()
    deps = ObjectFrameDeps(
        get_page_element=lambda _index: host,
        get_zoom=lambda: 1.0,
        on_resize_commit=lambda _w, _h: None,
        on_rotate_commit=lambda _deg: None,
        on_crop_preview=lambda _insets: None,
        schedule_frame=lambda _cb: None,
        cancel_frame=lambda _token: None,
    )
    return ObjectFrame(deps, view), view


def _press_se(frame: ObjectFrame) -> None:
    frame.show(Rect(page_index=0, x=10, y=20, width=80, height=40), max_width=600)
    frame.on_handle_down(FramePointerEvent(client_x=90, client_y=60, handle="se"))


def test_releasing_a_resize_handle_retires_the_original_size_silhouette() -> None:
    frame, view = _frame_and_view()
    _press_se(frame)
    assert view.size_ghost_visibility == [True]

    frame.on_handle_up(FramePointerEvent(client_x=110, client_y=70, handle="se"))

    assert view.ghost_hide_calls == 1
    assert view.size_ghost_visibility == [True, False]


def test_deselecting_the_object_retires_the_original_size_silhouette() -> None:
    frame, view = _frame_and_view()
    _press_se(frame)
    assert view.size_ghost_visibility == [True]

    frame.hide()

    assert view.ghost_hide_calls == 1
    assert view.size_ghost_visibility == [True, False]


def test_the_move_ghost_follows_the_landing_on_the_vertical_axis_too() -> None:
    """The target-only ghost preview follows the landing on the vertical axis too.

    A stretched cover box spanning start->target blanked intervening document text
    along the drag path; the preview box lands strictly on the target footprint.
    """
    frame, view = _frame_and_view()
    frame.show(
        Rect(page_index=0, x=100.0, y=100.0, width=50.0, height=40.0),
        max_width=600,
        src="data:image/png;base64,",
    )
    frame.begin_move(Rect(page_index=0, x=100.0, y=100.0, width=50.0, height=40.0))
    # Straight 80px drop: x never changes, y goes 100 -> 180.
    frame.move_preview(Rect(page_index=0, x=100.0, y=180.0, width=50.0, height=40.0))
    frame._flush_move_preview()

    box, bg_x, bg_y, width, height = view.ghost_box_calls[-1]
    assert (box.top, box.height) == (180.0, 40.0)
    assert (bg_x, bg_y) == (0.0, 0.0)
    assert (width, height) == (50.0, 40.0)
