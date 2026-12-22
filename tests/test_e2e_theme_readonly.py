# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Real-life session, part 5 - themes and read-only viewing.

Two questions a user actually asks: *"does dark mode change what I see?"* and *"can a viewer
still type?"* - answered at the two seams the app has:
"""

from __future__ import annotations

from typing import Any

from e2e_helpers import (
    build as build,  # the shared mount fixture (re-export; ruff-safe)
)
from e2e_helpers import (
    doc_of,
    image_has_color,
    image_stats,
    named_key,
    paint_ready,
    paragraph_texts,
    place_caret,
    press_caret,
    type_chars,
    type_text,
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication, QToolButton

from solidwriting.ui.config import EditorConfigInput, resolve_config
from solidwriting.ui.surface_manager import has_open_surface
from solidwriting.ui.theme import dark_canvas_theme

#: ready-made dark preset.
LIGHT_CANVAS = "#e8eaed"
DARK_CANVAS = "#1e1f22"


def test_a_dark_chrome_mount_paints_the_dark_window_palette(build: Any) -> None:
    """Dark chrome is the dark PALETTE - a user's whole window restyles.

    Native theming - the global window sheet is inactive: the mount stamps the theme's
    palette (``build_palette``) on the window and the shell wears no
    stylesheet at all.
    """
    light = build(theme_name="light")
    dark = build(theme_name="dark")

    assert light.window.styleSheet() == "", "the light window wears a sheet"
    assert dark.window.styleSheet() == "", "the dark window wears a sheet"
    light_pal = light.window.palette()
    dark_pal = dark.window.palette()
    assert light_pal.color(QPalette.ColorRole.Window).name() == "#f7f7f5"
    assert dark_pal.color(QPalette.ColorRole.Window).name() == "#1e1f22"
    assert (
        dark_pal.color(QPalette.ColorRole.Base).name() == "#1e1f22"
    ), "the dark mount shipped the light palette"
    assert dark_pal.color(QPalette.ColorRole.Text).name() == "#dfe1e5"


def test_a_dark_canvas_config_changes_what_the_paint_layer_paints(
    build: Any, qapp: Any
) -> None:
    """The canvas colour is a separate knob from the chrome: passing the
    ``darkCanvasTheme`` preset makes the paint layer resolve and RENDER the
    dark canvas, while the page itself stays white."""
    light = build()
    dark = build(
        config=resolve_config(EditorConfigInput(theme=dark_canvas_theme)),
    )

    assert light.view.layer.theme.canvas_background == LIGHT_CANVAS
    assert dark.view.layer.theme.canvas_background == DARK_CANVAS

    light_frame = paint_ready(light, qapp)
    dark_frame = paint_ready(dark, qapp)
    assert image_has_color(light_frame, LIGHT_CANVAS)
    assert image_has_color(dark_frame, DARK_CANVAS)
    assert not image_has_color(dark_frame, LIGHT_CANVAS)
    # both still paint the white page box on top of it
    assert image_has_color(light_frame, "#ffffff")
    assert image_has_color(dark_frame, "#ffffff")


def test_a_readonly_viewer_cannot_type_into_the_document(build: Any) -> None:
    """A readonly viewer cannot type into the document."""
    editor = build(readonly=True)
    before = paragraph_texts(editor)

    press_caret(editor)
    place_caret(editor, "p0", 0)
    type_chars(editor, "a viewer must not type this")

    assert paragraph_texts(editor) == before
    assert editor.runtime.mode == "view"


def test_switching_the_mode_to_view_mid_session_stops_the_next_keystroke(
    build: Any,
) -> None:
    """Switching the mode to view mid session stops the next keystroke."""
    editor = build()
    type_text(editor, " before")
    assert paragraph_texts(editor) == ["hello world before"]

    assert editor.runtime.set_mode("view") is True
    place_caret(editor, "p0", 0)
    type_chars(editor, "XYZ")
    assert paragraph_texts(editor) == ["hello world before"], "view mode let a mutation in"

    assert editor.runtime.set_mode("edit") is True
    type_chars(editor, "XYZ")
    assert paragraph_texts(editor) == ["XYZhello world before"]


def test_a_readonly_viewer_still_sees_the_document_rendered(
    build: Any, qapp: Any
) -> None:
    """Read-only is not blank: the page, its text and its shadow are all
    painted - only the interaction is taken away."""
    editor = build(readonly=True)
    frame = paint_ready(editor, qapp)
    colors, dark_pixels = image_stats(frame)
    assert colors > 10, f"the viewer sees a flat {colors}-colour frame"
    assert dark_pixels > 20, "no glyphs were painted for the viewer"


def test_remounting_dark_after_light_restyles_the_next_session(build: Any) -> None:
    """The session lifecycle a theme switch actually has: close the app in
    light, reopen it in dark, and the NEXT window gets the dark palette
    (the same ``build_palette`` roles the light window carried) with a fully
    working editor - nothing from the first session leaks forward.

    ``destroy`` is the user closing the window (idempotent - the fixture calls
    it again at teardown), and the reopened shell has to take a real click and
    a typed sentence, not just carry the palette.
    """
    first = build(theme_name="light")
    assert first.window.styleSheet() == "", "the light session shipped a stylesheet"
    assert first.window.palette().color(QPalette.ColorRole.Window).name() == "#f7f7f5"
    first.destroy()

    second = build(theme_name="dark")
    assert second.window.styleSheet() == "", "the dark session shipped a stylesheet"
    assert (
        second.window.palette().color(QPalette.ColorRole.Window).name() == "#1e1f22"
    ), "the re-opened dark session lost the dark palette"

    type_text(second, " back in dark")
    assert paragraph_texts(second) == ["hello world back in dark"]


def test_dark_chrome_paints_the_dark_pasteboard_at_mount_too(
    build: Any, qapp: Any
) -> None:
    """A dark session starts on the dark pasteboard whether it was MOUNTED dark
    or TOGGLED dark mid-session, so the two arrival paths agree. (The old
    two-knob split left a dark mount on the light backdrop while the runtime
    switch darkened it, so the same Dark pick rendered two different frames.)
    The white page box survives both."""
    mounted_dark = build(theme_name="dark")
    frame = paint_ready(mounted_dark, qapp)
    assert image_has_color(frame, DARK_CANVAS), "a dark mount kept the light pasteboard"
    assert not image_has_color(frame, LIGHT_CANVAS), "the light pasteboard is still there"
    assert image_has_color(frame, "#ffffff"), "the white page disappeared"
    mounted_dark.destroy()

    toggled_dark = build(theme_name="light")
    toggled_dark.set_theme("dark")
    frame = paint_ready(toggled_dark, qapp)
    assert image_has_color(frame, DARK_CANVAS), "the runtime dark toggle lost the pasteboard"
    assert image_has_color(frame, "#ffffff"), "the white page disappeared"


def test_a_readonly_viewer_searches_the_real_document_and_gets_no_replace_row(
    build: Any,
) -> None:
    """``test_readonly_find_bar_has_no_replace_row_but_still_navigates`` proves
    the shape against FakeSearch; this drives ``solidwriting.ui.search_engine``'s real
    engine over the real document, counters and all."""
    editor = build(
        readonly=True,
        doc=doc_of("alpha beta alpha beta alpha beta alpha"),
    )
    assert editor.find_bar.replace_input is None  

    editor._shortcut_f.activated.emit()
    assert editor.find_bar.is_open is True
    editor.find_bar.find_input.setText("alpha")
    assert editor.find_bar.counter.text() == "1/4"
    assert editor.runtime.search_query == "alpha"

    buttons = {b.accessibleName(): b for b in editor.find_bar.findChildren(QToolButton)}
    assert "Replace current" not in buttons and "Replace all" not in buttons

    buttons["Next (Enter)"].click()
    assert editor.find_bar.counter.text() == "2/4"

    QApplication.sendEvent(editor.find_bar.find_input, named_key(int(Qt.Key.Key_Escape)))
    assert editor.find_bar.is_open is False
    assert has_open_surface() is False
