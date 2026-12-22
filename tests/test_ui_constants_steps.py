# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""ZOOM_STEP / INDENT_STEP_PX coverage for remainder."""

from solidwriting.ui.ui_constants import INDENT_STEP_PX, ZOOM_STEP


def test_zoom_step_is_1_1() -> None:
    """Zoom step is 1 1."""
    assert ZOOM_STEP == 1.1


def test_indent_step_px_is_36() -> None:
    """Indent step px is 36."""
    assert INDENT_STEP_PX == 36
    assert isinstance(INDENT_STEP_PX, int)
