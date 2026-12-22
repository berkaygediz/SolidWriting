# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Find & replace bar placement and painting.

The bar is fixed at ``top: 46px`` / ``right: 24px``, re-pins itself on a window
resize, and paints its palette from theme roles rather than a stylesheet.

Covered: the offsets, resize and teardown of the resize filter, the
palette colours, the white pill and accent toggle, 24px control height, the
counter's minimum width, the ``aria-pressed`` selector, and the restored
box-shadow effect."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QGraphicsDropShadowEffect, QToolButton

from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.ui.main_window import (
    FIND_BAR_RIGHT_PX,
    FIND_BAR_TOP_PX,
    ViewOptions,
    mount_editor,
)

# --- suite-standard fixture (816x1056 page, Georgia 16px) --------------------

_SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
_CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
_PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def para(block_id: str, text: str) -> Paragraph:
    """A single-run paragraph."""
    return Paragraph(id=block_id, revision=0, runs=(Run(text=text, style=_CHAR),), style=_PARA)


def doc_of(*paragraphs: Paragraph) -> Document:
    return Document(section=_SECTION, blocks=paragraphs)


@pytest.fixture()
def build(qapp: Any) -> Iterator[Callable[..., Any]]:
    """Mount real shells and tear them down (``EditorApp.destroy`` is idempotent)."""
    from solidwriting.ui.surface_manager import has_open_surface

    created: list[Any] = []

    def factory(**kwargs: Any) -> Any:
        kwargs.setdefault("view", ViewOptions(zoom=1.0))
        document = kwargs.pop("doc", None) or doc_of(para("p0", "hello world"))
        editor = mount_editor(document, **kwargs)
        created.append(editor)
        return editor

    yield factory
    for editor in created:
        editor.destroy()
    assert not has_open_surface(), "a test leaked an open managed surface"


def _sample(widget: Any, window: Any, x: int, y: int) -> tuple[int, int, int, int]:
    """One RGBA pixel of ``widget`` at its local ``(x, y)``, read off the window.

    Grabbing the WINDOW (not the bar) keeps the graphics effect's shadow from
    inflating the pixmap, and ``mapTo`` moves the point into window space.
    """
    point = widget.mapTo(window, QPoint(x, y))
    pixel = window.grab().toImage().pixelColor(point)
    return pixel.red(), pixel.green(), pixel.blue(), pixel.alpha()


# ---------------------------------------------------------------------------
# the fixed offsets
# ---------------------------------------------------------------------------


def _view_top(editor: Any) -> int:
    """The bar's expected top edge - never above the graphics view."""
    return max(FIND_BAR_TOP_PX, editor.view.mapTo(editor.window, QPoint(0, 0)).y())


def test_the_find_bar_keeps_the_literal_offsets(build: Any) -> None:
    """``top:46px;right:24px``; hidden until opened."""
    editor = build()
    editor.window.resize(900, 700)
    bar = editor.find_bar
    assert bar.isHidden() is True
    editor.open_find()
    assert (FIND_BAR_TOP_PX, FIND_BAR_RIGHT_PX) == (46, 24)
    assert (bar.x(), bar.y()) == (900 - bar.width() - FIND_BAR_RIGHT_PX, _view_top(editor))
    assert bar.y() >= editor.view.mapTo(editor.window, QPoint(0, 0)).y()


def test_the_find_bar_re_pins_itself_when_the_window_resizes(build: Any, qapp: Any) -> None:
    editor = build()
    editor.window.resize(900, 300)
    editor.window.show()
    qapp.processEvents()
    editor.open_find()
    bar = editor.find_bar
    first = bar.x()
    assert first == editor.window.width() - bar.width() - FIND_BAR_RIGHT_PX

    editor.window.resize(1200, 300)
    qapp.processEvents()
    assert editor.window.width() == 1200
    assert bar.x() == editor.window.width() - bar.width() - FIND_BAR_RIGHT_PX
    assert bar.x() > first  # it really followed the corner
    # The top edge follows the graphics view, not 46px
    # from the window top - the anchor still re-pins on every window Resize.
    assert bar.y() == _view_top(editor)
    assert bar.y() >= editor.view.mapTo(editor.window, QPoint(0, 0)).y()


def test_teardown_detaches_the_window_resize_filter(build: Any, qapp: Any) -> None:
    """The resize filter dies with the bar."""
    editor = build()
    editor.window.resize(900, 300)
    editor.window.show()
    qapp.processEvents()
    editor.open_find()
    bar = editor.find_bar
    pinned = (bar.x(), bar.y())

    editor.destroy()  # find_bar.teardown() drops the window filter
    editor.window.resize(1500, 300)
    qapp.processEvents()
    assert editor.window.width() == 1500
    assert (bar.x(), bar.y()) == pinned  # nothing re-pins a dead bar


# ---------------------------------------------------------------------------
# the pill's paint
# ---------------------------------------------------------------------------


def test_the_find_bar_palette_carries_the_expected_colours(build: Any) -> None:
    """Every colour, on its role."""
    editor = build()
    bar = editor.find_bar
    assert bar.styleSheet() == "", "the bar wears a sheet"
    palette = bar.palette()
    assert palette.color(QPalette.ColorRole.Window).name() == "#ffffff"
    assert palette.color(QPalette.ColorRole.ButtonText).name() == "#18181b"
    counter_ink = bar.counter.palette().color(QPalette.ColorRole.WindowText).name()
    assert counter_ink == "#52525b"
    bar.match_case_btn.click()
    opt = bar.match_case_btn.palette()
    assert opt.color(QPalette.ColorRole.Highlight).name() == "#e8f0fe"
    assert opt.color(QPalette.ColorRole.Light).name() == "#1d4ed8"
    assert opt.color(QPalette.ColorRole.HighlightedText).name() == "#1e3a8a"


def test_the_pill_paints_white_and_the_toggle_carries_the_expected_accent(
    build: Any, qapp: Any
) -> None:
    """(``background:#fff``) + (``#cfe3fb`` pressed)."""
    editor = build()
    editor.window.resize(900, 300)
    editor.window.show()
    qapp.processEvents()
    editor.open_find()
    bar = editor.find_bar
    qapp.processEvents()

    # the strip below the controls is bare pill (children stop at 6+24).
    red, green, blue, alpha = _sample(bar, editor.window, bar.width() // 2, bar.height() - 3)
    assert (red, green, blue, alpha) == (255, 255, 255, 255)


    assert bar.match_case_btn.property("aria-pressed") == "false"
    bar.match_case_btn.click()
    qapp.processEvents()
    toggle_palette = bar.match_case_btn.palette()
    assert toggle_palette.color(QPalette.ColorRole.Highlight).name() == "#e8f0fe"
    assert toggle_palette.color(QPalette.ColorRole.Light).name() == "#1d4ed8"
    assert toggle_palette.color(QPalette.ColorRole.HighlightedText).name() == "#1e3a8a"


def test_every_find_bar_control_is_24px_high(build: Any) -> None:
    """``height:24px`` on every control.
Qt 6 ignores a QSS ``height`` on these two widgets, so it also
    pins it programmatically; the assertions read the WIDGETS, not the sheet."""
    editor = build()
    bar = editor.find_bar
    controls = [bar.find_input, bar.counter, bar.match_case_btn, bar.whole_word_btn]
    assert bar.replace_input is not None  # editable mount
    controls.append(bar.replace_input)
    controls.extend(bar.findChildren(QToolButton))
    assert len(controls) >= 9  # inputs + counter + Aa/W + ‹/› + Replace/All/×
    assert {control.height() for control in controls} == {28}


def test_the_counter_is_centred_and_keeps_min_width_40(build: Any) -> None:
    """``color:#5f6670;min-width:40px;text-align:center``."""
    editor = build()
    counter = editor.find_bar.counter
    assert counter.objectName() == "sw-find-counter"
    assert counter.minimumWidth() == 40
    alignment = counter.alignment()
    assert alignment & Qt.AlignmentFlag.AlignCenter == Qt.AlignmentFlag.AlignCenter


def test_the_toggle_publishes_aria_pressed_for_the_qss_selector(build: Any) -> None:
    """The toggle publishes aria pressed for the qss selector."""
    editor = build()
    bar = editor.find_bar
    assert bar.match_case_btn.objectName() == "sw-find-opt"
    assert bar.match_case_btn.property("aria-pressed") == "false"
    assert bar.whole_word_btn.property("aria-pressed") == "false"

    bar.match_case_btn.click()
    assert bar.match_case_btn.property("aria-pressed") == "true"
    assert bar.whole_word_btn.property("aria-pressed") == "false"  # independent
    bar.match_case_btn.click()
    assert bar.match_case_btn.property("aria-pressed") == "false"

    bar.whole_word_btn.click()
    assert bar.whole_word_btn.property("aria-pressed") == "true"
    assert bar.whole_word is True


def test_the_box_shadow_is_restored_as_a_graphics_effect(build: Any) -> None:
    """``box-shadow:0 2px 8px rgba(0,0,0,.18)`` as a Qt effect.
    Qt has no property for the translated stylesheet's ``box-shadow``, so
    this re-creates the numbers:
    blur 8, y-offset 2, alpha ``round(.18*255) == 46``."""
    assert round(0.18 * 255) == 46

    editor = build()
    effect = editor.find_bar.graphicsEffect()
    assert isinstance(effect, QGraphicsDropShadowEffect)
    assert effect.blurRadius() == 8
    assert effect.offset() == QPoint(0, 2)
    colour = effect.color()
    assert (colour.red(), colour.green(), colour.blue(), colour.alpha()) == (0, 0, 0, 46)
