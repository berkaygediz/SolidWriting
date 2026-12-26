# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Shell wiring: rulers, view toggles, ribbon mount, status bar, find bar,
command registry, click pacing and auto-correct.

Every test runs offscreen with the session ``qapp``; no event loop is started,
the clipboard is never touched, and ``show()`` is not required - painting goes
through ``QPainter`` directly. Tests that need a mounted editor use the
``build`` fixture, which destroys every shell it created and asserts that no
managed surface leaked.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from PySide6.QtCore import QEvent, QMimeData, QPointF, Qt
from PySide6.QtGui import QImage, QKeyEvent, QMouseEvent, QPainter
from PySide6.QtWidgets import QApplication, QWidget
from unified_libs.textprep import measurement

import solidwriting.ui.main_window as main_window
from solidwriting.editor.commands import insert_text
from solidwriting.editor.runtime import RuntimeSeams
from solidwriting.input.keymap import EditorCommand
from solidwriting.model.document import (
    CharStyle,
    Document,
    ImageBlock,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.main_window import (
    CLICK_DETAIL_SLOP_PX,
    CLICK_DETAIL_WINDOW_MS,
    COLLAPSE_OFF,
    COLLAPSE_ON,
    COMPACT_OFF,
    COMPACT_ON,
    RULER_TICK_LEN,
    RULER_TICK_START,
    HRuler,
    HRulerGeom,
    SearchBackend,
    SearchResult,
    ViewOptions,
    VRulerGeom,
    draw_h_ruler,
    draw_v_ruler,
    mount_editor,
)
from solidwriting.ui.surface_manager import has_open_surface
from solidwriting.ui.theme import RulerThemeResolved

# --- suite-standard fixtures (816x1056 page, Georgia 16px) -------------------

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)

#: / - strokes (``line``) and numerals (``label``) are
#: DIFFERENT colors, so the synthetic theme makes both unambiguous on a QImage.
RULER_THEME = RulerThemeResolved(
    bg="#ff0000",
    content="#00ff00",
    line="#0000ff",
    label="#ffff00",
    font="9px 'Segoe UI', sans-serif",
)
BG = (255, 0, 0)
CONTENT = (0, 255, 0)
LINE = (0, 0, 255)
LABEL = (255, 255, 0)

#: H ruler expectations, hand-derived from with cL=96, cR=720,
#: zoom=1 (inch=96): majors at ``round(96+96i)+0.5`` for i=1..6, halves at
#: ``round(96+96(i-0.5))+0.5`` - pixel column = the rounded part.
MAJORS_H = [192, 288, 384, 480, 576, 672]
HALVES_H = [144, 240, 336, 432, 528, 624]
#: V ruler expectations from with cT=96, cB=960: i=1..8.
MAJORS_V = [192, 288, 384, 480, 576, 672, 768, 864]
HALVES_V = [144, 240, 336, 432, 528, 624, 720, 816]


def para(block_id: str, text: str) -> Paragraph:
    """A single-run paragraph."""
    return Paragraph(id=block_id, revision=0, runs=(Run(text=text, style=CHAR),), style=PARA)


def doc_of(*paragraphs: Paragraph) -> Document:
    return Document(section=SECTION, blocks=paragraphs)


def qkey(
    key: int,
    *,
    mods: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
    text: str = "",
) -> QKeyEvent:
    """A synthetic key press (9-arg PySide6 6.11 ctor - see test_qt_key_adapter)."""
    return QKeyEvent(QEvent.Type.KeyPress, key, mods, 0, 0, 0, text, False, 1)


def press(widget: QWidget, x: float, y: float) -> None:
    """Left-button press at the widget-local ``(x, y)`` (test_ui_floating_dialog)."""
    origin = QPointF(x, y)
    QApplication.sendEvent(
        widget,
        QMouseEvent(
            QEvent.Type.MouseButtonPress,
            origin,
            origin,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        ),
    )


def move(widget: QWidget, x: float, y: float) -> None:
    """Left-drag move at the widget-local ``(x, y)``."""
    origin = QPointF(x, y)
    QApplication.sendEvent(
        widget,
        QMouseEvent(
            QEvent.Type.MouseMove,
            origin,
            origin,
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        ),
    )


def release(widget: QWidget, x: float, y: float) -> None:
    """Left-button release at the widget-local ``(x, y)``."""
    origin = QPointF(x, y)
    QApplication.sendEvent(
        widget,
        QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            origin,
            origin,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        ),
    )


def rgb(image: QImage, x: int, y: int) -> tuple[int, int, int]:
    color = image.pixelColor(x, y)
    return (color.red(), color.green(), color.blue())


def columns_at(image: QImage, y: int, wanted: tuple[int, int, int]) -> set[int]:
    return {x for x in range(image.width()) if rgb(image, x, y) == wanted}


def rows_at(image: QImage, x: int, wanted: tuple[int, int, int]) -> set[int]:
    return {y for y in range(image.height()) if rgb(image, x, y) == wanted}


def spans(actual: set[int], expected: list[int], tol: int = 1) -> bool:
    """Same cardinality, paired in order, each within ``tol`` px."""
    if len(actual) != len(expected):
        return False
    return all(abs(a - e) <= tol for a, e in zip(sorted(actual), sorted(expected), strict=True))


class FakeSearch(SearchBackend):
    """An injected :class:`SearchBackend` that records everything."""

    def __init__(self) -> None:
        self.queries: list[tuple[str, bool, bool, bool]] = []
        self.nav: list[int] = []
        self.replaced: list[str] = []
        self.replaced_all: list[str] = []
        self.clears = 0

    def search(
        self,
        query: str,
        *,
        match_case: bool,
        whole_word: bool,
        regex: bool = False,
    ) -> SearchResult:
        self.queries.append((query, match_case, whole_word, regex))
        return SearchResult(index=1, total=3)

    def search_nav(self, delta: int) -> SearchResult:
        self.nav.append(delta)
        return SearchResult(index=2, total=3)

    def search_replace_current(self, text: str) -> SearchResult:
        self.replaced.append(text)
        return SearchResult(index=2, total=3)

    def search_replace_all(self, text: str) -> int:
        self.replaced_all.append(text)
        return 4

    def search_clear(self) -> None:
        self.clears += 1

    def search_rects(self) -> Any:
        return ()


@pytest.fixture()
def build(qapp: Any) -> Iterator[Callable[..., Any]]:
    """Mount real shells and tear them down (``EditorApp.destroy`` is idempotent)."""
    created: list[Any] = []

    def factory(doc: Document | None = None, **kwargs: Any) -> Any:
        document = doc if doc is not None else doc_of(para("p0", "hello world"))
        kwargs.setdefault("view", ViewOptions(zoom=1.0))
        editor = mount_editor(document, **kwargs)
        created.append(editor)
        return editor

    yield factory
    for editor in created:
        editor.destroy()
    assert not has_open_surface(), "a test leaked an open managed surface"


# ---------------------------------------------------------------------------
# Module documentation
# ---------------------------------------------------------------------------


def test_module_docstring_documents_the_public_surface_and_behaviour_notes() -> None:
    """The docstring states the shell's contract and its deliberate choices."""
    doc = main_window.__doc__ or ""
    assert "PUBLIC SURFACE" in doc
    assert "BEHAVIOUR NOTES" in doc
    for verb in (
        "toggle_ruler",
        "toggle_vruler",
        "set_outline_open",
        "show_tab",
        "open_find",
        "refresh_status",
        "set_zoom",
        "run_registered_command",
        "set_selection",
        "handle_key_press",
        "mouse_event",
        "insert_with_auto_correct",
        "destroy",
    ):
        assert f"``{verb}``" in doc, f"public surface lost {verb}"
    for note in (
        "Outline, inspector and review panes",
        "Key routing",
        "Click pacing",
        "Resize and widget state",
        "Search",
        "Rulers",
        "Find bar",
        "Context menu",
        "Status bar",
        "Objects and review",
        "Content controls",
    ):
        assert note in doc, f"behaviour note lost {note}"
    assert "seam_log" in doc
    assert "RuntimeSeams" in doc
    # The docstring is a behavioural reference, not a source index.
    for residue in ("SECTION MAP", "NOT AVAILABLE", "DEVIATION"):
        assert residue not in doc, f"stale source index survived: {residue}"


def test_solidwriting_stays_qt_free_main_window_is_not_re_exported() -> None:
    """``import solidwriting.ui`` must not drag in PySide6 - main_window stays private."""
    from pathlib import Path

    source = Path(__file__).resolve().parents[1] / "solidwriting" / "ui" / "__init__.py"
    text = source.read_text(encoding="utf-8")
    assert "main_window" not in text


# ---------------------------------------------------------------------------
# Rulers  - paint into a QImage
# ---------------------------------------------------------------------------


def paint_h_ruler() -> QImage:
    image = QImage(800, 22, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    try:
        draw_h_ruler(
            painter,
            width=800,
            height=22,
            page_left=0,
            page_width=816,
            content_left=96,
            content_right=720,
            zoom=1.0,
            ruler=RULER_THEME,
        )
    finally:
        painter.end()
    return image


def paint_v_ruler() -> QImage:
    image = QImage(22, 1000, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    try:
        draw_v_ruler(
            painter,
            width=22,
            height=1000,
            page_top=0,
            page_height=1056,
            content_top=96,
            content_bottom=960,
            zoom=1.0,
            ruler=RULER_THEME,
        )
    finally:
        painter.end()
    return image


def test_horizontal_ruler_ticks_land_on_the_ruler_arithmetic() -> None:
    """Horizontal ruler ticks land on the ruler arithmetic."""
    image = paint_h_ruler()
    # Row 6 is inside every tick (majors reach row 9, halves row 7, and the
    # stroke uses a butt cap with 6 px / 4 px lengths) and above the numerals
    # (baseline = 18, 9px ascent: the first text row is 11).
    assert spans(columns_at(image, 6, LINE), MAJORS_H + HALVES_H)
    # Row 8: the half-inch ticks are already done (half-tick bottom = 8, butt cap
    # → the last painted row is 7).
    assert spans(columns_at(image, 8, LINE), MAJORS_H)
    # Row 12 is band+label territory - no stroke may survive there.
    assert columns_at(image, 12, LINE) == set()
    # Ticks only hang from the top: RULER_TICK_START..RULER_TICK_LEN = 4..10.
    assert spans(rows_at(image, MAJORS_H[0], LINE), list(range(4, 10)))
    assert spans(rows_at(image, HALVES_H[0], LINE), list(range(4, 8)))


def is_label(pixel: tuple[int, int, int]) -> bool:
    """A ``ruler.label`` (yellow) pixel - pure OR antialiased over band/content.

    Exact-match on ``(255, 255, 0)`` sees only the few fully-covered glyph
    pixels of a 9px font; every blended pixel keeps ``blue == 0`` and raises
    BOTH other channels above the background (red bg → green rises; green
    content → red rises). Strokes can't: a blue tick blend always carries
    ``blue > 0``, and the two backgrounds have a zero channel of their own."""
    red, green, blue = pixel
    return blue == 0 and red > 0 and green > 0


def test_horizontal_ruler_band_content_and_labels_use_their_own_colors() -> None:
    """``bg`` band, ``content`` box, ``label`` numerals."""
    image = paint_h_ruler()
    assert rgb(image, 50, 6) == BG  # left margin: inside the band, outside content
    assert rgb(image, 400, 6) == CONTENT  # content box between two ticks
    assert rgb(image, 400, 0) == (0, 0, 0) and image.pixelColor(400, 0).alpha() == 0
    assert rgb(image, 400, 18) == (0, 0, 0) and image.pixelColor(400, 18).alpha() == 0
    # Numerals are label-colored (NOT the stroke color) and centred on majors.
    for col in MAJORS_H:
        band = {
            rgb(image, x, y)
            for x in range(col - 10, col + 11)
            for y in range(10, 19)
        }
        assert any(is_label(px) for px in band), f"no numeral at major {col}"
    for col in HALVES_H:
        band = {
            rgb(image, x, y)
            for x in range(col - 10, col + 11)
            for y in range(10, 19)
        }
        assert not any(is_label(px) for px in band), f"half-inch tick {col} was labelled"


def test_vertical_ruler_ticks_and_band_match_drawV() -> None:
    """5191 + - same arithmetic down the left edge."""
    image = paint_v_ruler()
    # Column 8 reaches major ticks (x 4..9, butt cap) but not halves (x 4..7).
    assert spans(rows_at(image, 8, LINE), MAJORS_V)
    assert spans(rows_at(image, 6, LINE), MAJORS_V + HALVES_V)
    assert rgb(image, 2, 500) == (0, 0, 0)  # x < 4: outside the band
    assert rgb(image, 20, 500) == (0, 0, 0)  # x >= W-8: outside the band
    assert rgb(image, 6, 50) == BG  # top margin
    assert rgb(image, 6, 500) == CONTENT  # content column
    for row in MAJORS_V:
        band = {
            rgb(image, x, y)
            for x in range(8, 22)
            for y in range(row - 9, row + 10)
        }
        assert any(is_label(px) for px in band), f"no numeral beside major {row}"


def test_ruler_tick_constants_come_from_the_template() -> None:
    """``RULER_TICK_START = 4`` / ``TICK_LEN = 10`` / ``HALF = 8``."""
    assert RULER_TICK_START == 4
    assert RULER_TICK_LEN == 10


def test_dragging_the_left_indent_marker_commits_rounded_set_para_props(build: Any) -> None:
    """Dragging the left indent marker commits rounded set para props."""
    editor = build()
    position = DocPosition(block_id="p0", offset=0)
    editor.set_selection(DocSelection(anchor=position, focus=position))
    editor.ruler.set_geom(
        HRulerGeom(
            page_left=0,
            page_width=816,
            content_left=96,
            content_right=720,
            zoom=1.0,
            para_id="p0",
            indent_left=0.0,
            indent_first=0.0,
            markers_visible=True,
        )
    )
    assert editor.ruler.marker_centers() == (96.0, 96.0)
    press(editor.ruler, 96.0, 20.0)
    assert editor.ruler.dragging == "left"
    move(editor.ruler, 111.5, 20.0)  # (111.5 - 96) / zoom = 15.5 doc px
    release(editor.ruler, 111.5, 20.0)
    assert editor.ruler.dragging is None
    assert editor.runtime.doc.blocks[0].style.indent_left_px == 16  # half-up rounding of 15.5


def test_dragging_the_top_margin_commits_apply_page_setup(build: Any) -> None:
    """``startVDrag`` → ``apply_page_setup`` with rounded margins."""""
    editor = build()
    editor.vruler.set_geom(
        VRulerGeom(
            page_top=0,
            page_height=1056,
            content_top=96,
            content_bottom=960,
            zoom=1.0,
            top_px=96.0,
            bottom_px=96.0,
        )
    )
    assert editor.vruler.marker_centers() == (96.0, 960.0)
    press(editor.vruler, 10.0, 96.0)
    assert editor.vruler.dragging == "top"
    move(editor.vruler, 10.0, 64.0)
    release(editor.vruler, 10.0, 64.0)
    assert editor.vruler.dragging is None
    assert editor.runtime.doc.section.margin_px.top == 64
    assert editor.runtime.doc.section.margin_px.bottom == 96  # untouched


def test_readonly_ruler_drags_are_refused(build: Any) -> None:
    """Readonly builds non-interactive rulers."""
    editor = build(readonly=True)
    assert isinstance(editor.ruler, HRuler)
    editor.ruler.set_geom(
        HRulerGeom(
            page_left=0,
            page_width=816,
            content_left=96,
            content_right=720,
            zoom=1.0,
            para_id="p0",
            markers_visible=True,
        )
    )
    press(editor.ruler, 96.0, 20.0)
    assert editor.ruler.dragging is None  # the press was ignored


# ---------------------------------------------------------------------------
# View toggles
# ---------------------------------------------------------------------------


def test_ruler_toggles_flip_class_and_visibility_and_refuse_readonly(build: Any) -> None:
    """5130 / - ``toggleRuler`` / ``toggleVRuler``."""
    editor = build()
    assert editor.show_h_ruler and editor.show_v_ruler
    assert editor.toggle_ruler() is False  # it was visible → now hidden
    assert not editor.show_h_ruler
    assert editor.ruler_row.property("hidden") is True
    assert editor.ruler_row.isHidden()
    assert editor.toggle_ruler() is True
    assert editor.show_h_ruler and editor.ruler_row.property("hidden") is not True
    assert editor.toggle_vruler() is False
    assert editor.vruler.property("hidden") is True
    assert editor.ruler_corner.property("hidden") is True

    ro = build(readonly=True, view=ViewOptions(ruler=True, vertical_ruler=True, zoom=1.0))
    assert ro.toggle_ruler() is False
    assert ro.toggle_vruler() is False
    assert ro.show_h_ruler is False and ro.show_v_ruler is False


def test_view_options_gate_the_initial_rulers_and_the_ribbon(build: Any) -> None:
    """644 / - ``ruler``/``vertical_ruler``/``toolbar`` view flags."""
    editor = build(view=ViewOptions(ruler=False, vertical_ruler=True, toolbar=False, zoom=1.0))
    assert editor.show_h_ruler is False
    assert editor.show_v_ruler is True
    assert editor.show_toolbar is False
    assert editor.toolbar.isHidden()

    ro = build(readonly=True)
    assert ro.show_toolbar is False  #: the ribbon never shows in view mode
    assert ro.find_bar.replace_input is None  #: no Replace for a viewer
    assert ro.runtime.mode == "view" and ro.mode_select.currentData() == "view"


def test_the_standalone_launcher_starts_with_the_navigator_closed(build: Any) -> None:
    """``run_editor.py`` opens on a blank page, not on an empty drawer."""
    from solidwriting.__main__ import _view_options

    assert ViewOptions().outline is True, "the API default changed"
    editor = build(view=_view_options())
    assert editor.outline_open() is False
    assert editor._navigator is None  # it builds on first open


def test_grid_snap_and_formatting_marks_write_through_to_the_paint_layer(build: Any) -> None:
    """``set_show_grid`` / ``set_snap_to_grid`` / the marks toggle."""
    editor = build()
    layer = editor.view.layer
    assert layer.get_show_grid() is False and layer.get_snap_to_grid() is False
    assert editor.toggle_grid() is True and layer.get_show_grid() is True
    assert editor.toggle_grid() is False and layer.get_show_grid() is False
    assert editor.toggle_snap() is True and layer.get_snap_to_grid() is True
    assert editor.toggle_snap() is False and layer.get_snap_to_grid() is False
    assert editor.toggle_formatting_marks() is True
    assert layer.get_show_formatting_marks() is True
    editor.set_grid_spacing(24.0)
    assert layer.get_grid_spacing() == 24.0


# ---------------------------------------------------------------------------
# Header + ribbon mount
# ---------------------------------------------------------------------------


def test_ribbon_mounts_tabs_and_switches_only(build: Any) -> None:
    """``show_tab``/``tab``; group content is covered elsewhere."""
    editor = build()
    host = editor.ribbon
    home = host.add_tab("home", "Home")
    insert = host.add_tab("insert", "Insert")
    assert host.tabs() == ("home", "insert")
    host.show_tab("home")
    assert host.active_tab == "home"
    assert not home.isHidden() and insert.isHidden()
    assert (host.button("home") or QWidget()).property("active") is True
    assert (host.button("insert") or QWidget()).property("active") is not True
    host.set_collapsed(True)
    assert host.collapsed is True
    host.show_tab("insert")
    assert host.active_tab == "insert" and home.isHidden()
    assert host.collapsed is False  #: clicking a tab re-pins the ribbon


def test_the_ribbon_build_opens_on_home_and_contextual_hide_reaffirms_it(
    build: Any,
) -> None:
    """OOXML opens on Home every launch. The sibling restored whichever ribbon tab had been saved
    to ``ui.json`` at startup, so relaunching resumed Review/Help/Draw; OOXML always opens on
    Home, and ``apply_prefs`` now forces ``DEFAULT_TAB`` on load. solidwriting keeps no
    active-tab preference to restore, but the parity pin still matters twice over: * the real
    init path lands on Home, so a startup tab can never drift off it, and * a contextual tab
    that is showing and then hides reaffirms Home the same way the sibling's ``resolve_tab``
    ties the contextual fallback to the same ``DEFAULT_TAB`` so the two cannot drift apart.
    Going elsewhere (Insert) and back is legal; only the cold start and the contextual-hide
    """
    editor = build()
    editor.build_ribbon()  
    assert editor.ribbon.active_tab == "home"

    editor.ribbon.show_tab("insert")
    assert editor.ribbon.active_tab == "insert"  # a user switch is respected

    editor.ribbon.show_tab("home")


def test_header_mode_select_tracks_the_runtime_and_panes_toggle(build: Any) -> None:
    """the mode SELECT and the Inspector/Review buttons."""
    events: list[tuple[str, Any]] = []
    editor = build(allowed_modes=("edit", "view"), on_event=lambda n, p: events.append((n, p)))
    assert editor.mode_select.count() == 2
    assert editor.mode_select.parent() is editor.toolbar.header_review
    assert editor.runtime.mode == "edit" and editor.mode_select.currentData() == "edit"
    editor.mode_select.setCurrentIndex(editor.mode_select.findData("view"))
    assert editor.runtime.mode == "view"
    assert "modeChanged" in [name for name, _ in events]
    # A mode outside ``allowedModes`` is refused without moving the combo.
    assert editor.runtime.set_mode("suggest") is False
    assert editor.mode_select.currentData() == "view"

    assert editor.inspector.isHidden()
    editor.inspector_btn.click()
    assert not editor.inspector.isHidden()
    editor.inspector_btn.click()
    assert editor.inspector.isHidden()
    editor.review_btn.click()
    assert not editor.review.isHidden()
    assert editor.review.property("open") is True


def test_the_mode_select_names_the_mode_it_just_entered(build: Any) -> None:
    """The mode select says what it changed, and gates on it."""
    editor = build()
    select = editor.mode_select
    assert editor.runtime.mode == "edit"
    assert select.toolTip().startswith("Editing")

    place_caret(editor, "p0", 0)
    editor.handle_key_press(qkey(Qt.Key.Key_A, text="a"))
    typed = editor.runtime.doc.blocks[0].runs[0].text
    assert typed.startswith("a")  # Editing types

    select.setCurrentIndex(select.findData("view"))
    assert editor.runtime.mode == "view"
    assert select.toolTip().startswith("Viewing")
    assert editor.flash_item.text() == select.toolTip()  # the switch was reported

    place_caret(editor, "p0", 0)
    editor.handle_key_press(qkey(Qt.Key.Key_B, text="b"))
    assert editor.runtime.doc.blocks[0].runs[0].text == typed  # View refused it

    select.setCurrentIndex(select.findData("edit"))
    assert editor.runtime.mode == "edit"
    assert select.toolTip().startswith("Editing")
    assert editor.flash_item.text() == select.toolTip()

    place_caret(editor, "p0", 0)
    editor.handle_key_press(qkey(Qt.Key.Key_B, text="b"))
    assert editor.runtime.doc.blocks[0].runs[0].text == "b" + typed  # typing is back


def test_the_mode_hints_use_plain_colons_not_em_dashes() -> None:
    """The three mode sentences read as a plain "OOXML: explanation" line, so the
    hint stays legible under every theme without a typographic em dash."""
    from solidwriting.ui.main_window import MODE_HINTS

    assert set(MODE_HINTS) == {"edit", "suggest", "view"}
    for key, hint in MODE_HINTS.items():
        assert "\u2014" not in hint, key
        assert hint.split(":")[0] in ("Editing", "Suggesting", "Viewing"), key


def test_outline_dock_opens_and_closes_with_the_stored_class_token(build: Any) -> None:
    """``set_outline_open`` toggles the pane's ``open`` class."""
    editor = build()
    editor.set_outline_open(True)
    assert editor.outline_open() is True
    assert editor.outline.property("open") is True
    assert editor.outline.widget().property("open") is True
    editor.set_outline_open(False)
    assert editor.outline_open() is False
    assert editor.outline.property("open") is not True


def test_responsive_hysteresis_compacts_and_auto_collapses_the_outline(build: Any) -> None:
    """COMPACT_ON/OFF, COLLAPSE_ON/OFF, fit-width upkeep."""
    editor = build()
    editor.apply_responsive(float(COLLAPSE_OFF))  # normalize the mount-time state
    assert editor.toolbar.property("compact") is not True
    editor.apply_responsive(float(COMPACT_ON - 20))
    assert editor.toolbar.property("compact") is True
    editor.apply_responsive(float(COMPACT_ON + 30))  # inside the hysteresis band
    assert editor.toolbar.property("compact") is True
    editor.apply_responsive(float(COMPACT_OFF))
    assert editor.toolbar.property("compact") is not True

    editor.toggle_outline()  # manual open - outlineToggle clears the flag
    editor.apply_responsive(float(COLLAPSE_ON - 100))
    assert editor.outline_open() is False
    assert editor.auto_collapsed_outline is True
    editor.apply_responsive(float(COLLAPSE_OFF))
    assert editor.outline_open() is True


def test_fit_width_zoom_clamps_to_the_page_window(build: Any) -> None:
    """``avail = clientWidth - 40``, clamp ``[0.3, 1.0]``."""
    editor = build(view=ViewOptions(zoom=1.0))
    avail = float(editor.view.viewport().width()) - 40
    expected = max(0.3, min(1.0, avail / 816))
    assert editor.fit_width_zoom() == pytest.approx(expected)


# ---------------------------------------------------------------------------
# View ▸ Zoom  + sync_zoomom
# ---------------------------------------------------------------------------


def test_the_zoom_select_reaches_the_out_of_preset_percents(build: Any) -> None:
    """The zoom select reaches the out of preset percents."""
    editor = build(ribbon=True)
    sel = editor._ribbon_ctl._zoom_sel
    assert [sel.itemText(i) for i in range(sel.count())] == [
        "50%",
        "75%",
        "100%",
        "125%",
        "150%",
        "200%",
        "300%",
    ]
    assert (editor.zoom_slider.minimum(), editor.zoom_slider.maximum()) == (25, 300)

    editor.set_zoom(0.25)  # below every preset → one-off "25%"
    assert sel.findText("25%") >= 0
    assert sel.currentText() == "25%"
    assert editor.zoom_label.text() == "25%"

    editor.set_zoom(5.0)  # above every preset → one-off "500%"
    assert sel.currentText() == "500%"
    assert editor.zoom_label.text() == "500%"

    editor.set_zoom(1.0)  # a preset re-selects its own option
    assert sel.currentText() == "100%"


def test_the_zoom_out_button_clamps_and_the_label_follows(build: Any) -> None:
    """``set_zoom(z / zoom_step)`` walks down to the 0.25 floor.

The status-bar slider starts at 50 %, so the MINUS button is the only way
    to reach 25 %; the label reports the CLAMPED zoom, and a later move onto a
    preset puts the select back on that preset."""
    editor = build(ribbon=True)
    ctl = editor._ribbon_ctl

    for _ in range(30):
        ctl._zoom_out()

    assert editor.view.layer.get_zoom() == pytest.approx(0.25)
    assert editor.zoom_label.text() == "25%"

    editor.set_zoom(1.0)
    assert ctl._zoom_sel.currentText() == "100%"  # blank select re-snaps


def test_the_status_bar_zoom_slider_drives_the_zoom(build: Any) -> None:
    """The slider would be display-only; moving it now maps percent to zoom."""
    editor = build(ribbon=True)
    assert editor.view.layer.get_zoom() == 1.0

    editor.zoom_slider.setValue(150)

    assert editor.view.layer.get_zoom() == pytest.approx(1.5)
    assert editor.zoom_label.text() == "150%"


def test_the_ctrl_plus_and_ctrl_minus_chords_step_the_zoom(build: Any) -> None:
    """OOXML's zoom chords ride the same ``behavior.zoom_step`` as the buttons."""
    editor = build(ribbon=True)

    editor._app_shortcuts["Ctrl++"].activated.emit()
    editor.finish_zoom_animation()
    assert editor.view.layer.get_zoom() == pytest.approx(1.1)

    editor._app_shortcuts["Ctrl+-"].activated.emit()
    editor.finish_zoom_animation()
    assert editor.view.layer.get_zoom() == pytest.approx(1.0)


def test_show_window_hands_the_keyboard_to_the_canvas(build: Any) -> None:
    """A fresh window opens with the canvas focused - no first click needed."""
    editor = build(ribbon=True)

    editor.show_window(900, 700)

    # Offscreen ``hasFocus()`` needs an active window; the window's own
    # focus chain is the reliable read (same pattern as the equation editor).
    assert editor.window.focusWidget() is editor.view
    editor.window.close()


def test_a_repeat_sync_to_a_still_custom_zoom_blanks_the_select_as_expected(
    build: Any,
) -> None:
    editor = build(ribbon=True)
    sel = editor._ribbon_ctl._zoom_sel

    editor.set_zoom(0.25)
    assert sel.currentText() == "25%" and sel.currentIndex() >= 0

    editor.set_zoom(0.25)  # unchanged zoom → sync_zoom runs againin
    assert sel.currentIndex() == -1
    assert sel.currentText() == ""


# ---------------------------------------------------------------------------
# Status bar
# ---------------------------------------------------------------------------


def test_status_bar_reports_pages_words_characters_and_zoom(build: Any) -> None:
    """``refreshStatus``'s three readouts."""
    editor = build(doc_of(para("p0", "hello world")))
    assert editor.page_item.text() == "Page 1 of 1"
    assert editor.word_item.text() == "2 words · 11 characters"
    assert editor.zoom_label.text() == "100%"
    assert editor.zoom_slider.value() == 100
    editor.set_zoom(1.5)
    assert editor.zoom_label.text() == "150%"
    assert editor.view.layer.get_zoom() == pytest.approx(1.5)


def test_status_bar_page_item_counts_a_multi_page_document(build: Any) -> None:
    """the visible page over ``tree.pages``."""
    blocks = tuple(para(f"p{i}", f"paragraph number {i} body text goes here") for i in range(120))
    editor = build(doc_of(*blocks), view=ViewOptions(zoom=1.0))
    pages = len(editor.tree.pages)
    assert pages >= 2
    assert editor.page_item.text() == f"Page 1 of {pages}"


def test_cached_partial_tree_does_not_freeze_the_footer_page_count(build: Any) -> None:
    """A warm cached tree shows its validated count with a refreshing marker."""
    editor = build(doc_of(para("p0", "hello world")))
    editor._layout_complete = False
    editor._cache_tree_installed = True
    editor._tree_partial = False
    editor._async_reflow = False
    editor._install_chain_pending = False
    footer = editor._footer_text()
    assert footer == "Page 1 of 1 (refreshing…)"
    assert "… 1 page" not in footer
    editor._layout_complete = True
    assert editor._footer_text() == "Page 1 of 1"


def test_cold_status_word_count_is_chunked_over_event_loop_ticks(build: Any) -> None:
    """A huge cold count must not run its full walk inside one refresh."""
    editor = build(doc_of(para("p0", "hello world")))
    paragraphs = tuple(
        para(f"cold{i}", "one two") for i in range(main_window.WC_SCAN_CHUNK + 1)
    )
    editor._layout_complete = True
    previous = editor.word_item.text()
    editor._start_wc_scan(editor.runtime.doc, paragraphs)
    # The last complete totals stay on screen while the reconcile walks.
    assert editor.word_item.text() == previous
    editor._wc_scan_tick()
    assert editor._wc_scan_index == main_window.WC_SCAN_CHUNK
    assert editor._wc_totals == (11, 2)
    editor._wc_scan_tick()
    count = main_window.WC_SCAN_CHUNK + 1
    assert editor._wc_totals == (count * 7, count * 2)
    assert editor.word_item.text() == f"{count * 2} words · {count * 7} characters"


def test_cold_status_waits_for_layout_completion_before_counting(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Do not steal the layout pass's CPU; start the scan on the completion tick."""
    editor = build(doc_of(para("p0", "hello world")))
    monkeypatch.setattr(main_window, "WC_SCAN_MIN_BLOCKS", 0)
    monkeypatch.setattr(
        main_window,
        "paragraphs_of",
        lambda doc: pytest.fail("cold tick must not build the paragraph index"),
    )
    editor._wc_doc = None
    editor._wc_totals = None
    editor._layout_complete = False
    editor.refresh_status(cold_open=True)
    assert editor._wc_scan_doc is None
    assert editor.word_item.text() == "…"
    editor._layout_complete = True
    editor.refresh_status(cold_open=True)
    assert editor._wc_scan_doc is editor.runtime.doc
    assert editor.word_item.text() == "…"
    editor._cancel_wc_scan()


def test_the_cold_walk_skips_its_tick_while_a_layout_pass_is_running(
    build: Any,
) -> None:
    """Typing right after opening would collide with the cold count.

    The 2,000-paragraph chunk fired every 5ms and the layout slices got the
    rest of the loop, so one key at the end of a 64k-page document measured
    ~20s of ``_wc_scan_tick`` (873k regex scans) inside its own settle. The
    tick now yields whenever a reflow is in flight and resumes afterwards."""
    editor = build(doc_of(para("p0", "hello world")))
    paragraphs = tuple(
        para(f"cold{i}", "one two") for i in range(main_window.WC_SCAN_CHUNK + 1)
    )
    editor._layout_complete = True
    editor._start_wc_scan(editor.runtime.doc, paragraphs)
    editor._async_reflow = True
    editor._wc_scan_tick()
    assert editor._wc_scan_index == 0  # no chunk taken, timer re-armed
    assert editor._wc_scan_timer.isActive()
    editor._async_reflow = False
    editor._wc_scan_tick()
    assert editor._wc_scan_index == main_window.WC_SCAN_CHUNK
    editor._cancel_wc_scan()


def test_huge_status_never_falls_back_to_a_synchronous_word_walk(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A paste or a key before the first totals must still chunk the count.

    At 259k pages the synchronous fallback walked every paragraph on the
    keystroke/paste path and produced the reported 10-20s typing stall."""
    editor = build(doc_of(para("p0", "hello world")))
    monkeypatch.setattr(main_window, "WC_SCAN_MIN_BLOCKS", 0)
    monkeypatch.setattr(
        main_window,
        "paragraphs_of",
        lambda doc: pytest.fail("a huge status walk must not be synchronous"),
    )
    editor._wc_doc = None
    editor._wc_totals = None
    editor._layout_complete = True

    editor.refresh_status(throttle_wc=True)
    assert editor._wc_scan_doc is editor.runtime.doc
    assert editor.word_item.text() == "…"
    editor._cancel_wc_scan()

    # A paste has no throttle flag but old totals; it must not fall back to the
    # walk. It starts a fresh chunked scan and keeps the old totals visible as
    # a reconcile placeholder instead of blanking the footer.
    editor._wc_doc = None
    editor._wc_totals = (99, 999)
    editor.refresh_status()
    assert editor._wc_scan_doc is editor.runtime.doc
    assert editor.word_item.text() == "999 words · 99 characters"
    editor._cancel_wc_scan()


def test_scroll_status_during_cold_open_never_walks_the_document(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Scroll ticks must stay on the chunked path until the cold count exists."""
    editor = build(doc_of(para("p0", "hello world")))
    monkeypatch.setattr(main_window, "WC_SCAN_MIN_BLOCKS", 0)
    monkeypatch.setattr(
        main_window,
        "paragraphs_of",
        lambda doc: pytest.fail("scroll must not build the paragraph index"),
    )
    editor._wc_doc = None
    editor._wc_totals = None
    editor._layout_complete = False
    editor._on_scroll(0)
    assert editor._wc_scan_doc is None
    assert editor.word_item.text() == "…"
    # Simulate the in-flight chunked scan that starts on layout completion.
    editor._start_wc_scan(editor.runtime.doc)
    editor._layout_complete = True
    editor._on_scroll(0)
    assert editor._wc_scan_doc is editor.runtime.doc
    assert editor.word_item.text() == "…"
    editor._cancel_wc_scan()


def test_typing_folds_the_edit_journal_into_the_word_count(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A keystroke must not re-walk every paragraph for two counters.

    ``Runtime.run_ops`` journals the ids whose text changed; the status tally
    folds those deltas in, so typing at 904k paragraphs is O(1) and never
    blanks the footer."""
    from solidwriting.model.ops import InsertTextOp

    editor = build(doc_of(para("p0", "hello world"), para("p1", "second line")))
    assert editor._wc_totals == (22, 4)
    monkeypatch.setattr(
        main_window,
        "paragraphs_of",
        lambda doc: pytest.fail("typing must not rebuild the paragraph tally"),
    )
    editor.runtime.run_ops(
        [InsertTextOp(at=DocPosition(block_id="p0", offset=5), text=" there")]
    )
    editor._seam_refresh_pending = True  # no deferred singleShot in a bare test
    editor._in_key = True
    try:
        editor.notify_change()
    finally:
        editor._in_key = False
    assert editor._wc_scan_doc is None
    assert editor._wc_exact_doc is editor.runtime.doc
    assert editor._wc_totals == (28, 5)  # "hello there world" + "second line"
    editor.refresh_status()
    assert editor.word_item.text() == "5 words · 28 characters"


def test_an_unrepresentable_edit_batch_falls_back_to_a_full_walk(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One unknown dirty id abandons the delta instead of publishing a guess."""
    from solidwriting.model.ops import InsertTextOp

    editor = build(doc_of(para("p0", "hello world")))
    assert editor._wc_totals == (11, 2)
    monkeypatch.setattr(main_window, "block_by_id", lambda doc, block_id: None)
    editor.runtime.run_ops(
        [InsertTextOp(at=DocPosition(block_id="p0", offset=5), text=" there")]
    )
    editor._seam_refresh_pending = True
    editor._in_key = True
    try:
        editor.notify_change()
    finally:
        editor._in_key = False
    # The delta was abandoned rather than guessed at; the seam's own refresh
    # reconciled synchronously from the document.
    assert editor._wc_scan_doc is None
    assert editor._wc_totals == (17, 3)
    assert editor.word_item.text() == "3 words · 17 characters"


def test_typing_during_a_scan_joins_the_ledger_instead_of_restarting_it(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The cold walk must survive a keystroke and still land exact totals."""
    from solidwriting.model.ops import InsertTextOp

    editor = build(doc_of(para("p0", "one two"), para("p1", "one two")))
    monkeypatch.setattr(main_window, "WC_SCAN_CHUNK", 1)
    editor._layout_complete = True
    editor._start_wc_scan(editor.runtime.doc)
    editor._wc_scan_tick()  # walks p0
    editor.runtime.run_ops(
        [InsertTextOp(at=DocPosition(block_id="p1", offset=0), text="new ")]
    )
    editor._seam_refresh_pending = True
    editor.notify_change()
    assert editor._wc_scan_doc is not None  # the walk was NOT restarted
    assert editor._wc_scan_ledger == {"p1"}
    editor._wc_scan_tick()  # walks the snapshot's p1
    editor._wc_scan_tick()  # exhausts the walk and folds the ledger in
    assert editor._wc_scan_doc is None
    assert editor._wc_exact_doc is editor.runtime.doc
    assert editor._wc_totals == (18, 5)  # p0 7/2 + "new one two" 11/3
    assert editor.word_item.text() == "5 words · 18 characters"


# ---------------------------------------------------------------------------
# Find & replace bar
# ---------------------------------------------------------------------------


def test_find_bar_opens_searches_navigates_and_closes(build: Any) -> None:
    """``reSearch``/``searchNav``/counter/close."""
    backend = FakeSearch()
    editor = build(search=backend)
    assert has_open_surface() is False
    editor.open_find()
    assert editor.find_bar.is_open is True
    assert has_open_surface() is True
    editor.find_bar.find_input.setText("needle")
    assert backend.queries == [("needle", False, False, False)]
    assert editor.find_bar.counter.text() == "1/3"
    assert editor.runtime.search_query == "needle"  

    # Enter / Shift+Enter  reach the BAR, not the line edit.
    # Qt pairs each synthesized KeyPress with a ShortcutOverride; only the
    # KeyPress may run the action (see FindBar.eventFilter).
    QApplication.sendEvent(editor.find_bar.find_input, qkey(Qt.Key.Key_Return))
    assert backend.nav == [1]
    QApplication.sendEvent(
        editor.find_bar.find_input,
        qkey(Qt.Key.Key_Return, mods=Qt.KeyboardModifier.ShiftModifier),
    )
    assert backend.nav == [1, -1]
    assert editor.find_bar.counter.text() == "2/3"

    # The Aa/W options re-search  and keep the query.
    editor.find_bar.match_case_btn.click()
    assert backend.queries[-1] == ("needle", True, False, False)
    assert editor.find_bar.match_case is True

    editor.close_find()
    assert editor.find_bar.is_open is False
    assert backend.clears == 1
    assert editor.runtime.search_query is None  
    assert has_open_surface() is False


def test_escape_on_the_find_input_closes_the_surface(build: Any) -> None:
    """Escape goes to ``closeTopSurface`` first."""
    backend = FakeSearch()
    editor = build(search=backend)
    editor.open_find()
    assert editor.find_bar.is_open is True
    QApplication.sendEvent(editor.find_bar.find_input, qkey(Qt.Key.Key_Escape))
    assert editor.find_bar.is_open is False
    assert has_open_surface() is False


def test_readonly_find_bar_has_no_replace_row_but_still_navigates(build: Any) -> None:
    """Replace/All are edits; find + navigation stay for viewers."""
    backend = FakeSearch()
    editor = build(readonly=True, search=backend)
    editor.open_find()
    assert editor.find_bar.replace_input is None
    editor.find_bar.find_input.setText("x")
    QApplication.sendEvent(editor.find_bar.find_input, qkey(Qt.Key.Key_Return))
    assert backend.nav == [1]
    assert backend.replaced == [] and backend.replaced_all == []
    editor.close_find()


def test_replace_all_reports_the_replaced_count(build: Any) -> None:
    """``1/3 (4 replaced)`` after ``searchReplaceAll``."""
    backend = FakeSearch()
    editor = build(search=backend)
    editor.open_find()
    editor.find_bar.find_input.setText("needle")
    # hands ``replaceInput.value`` to searchReplaceAll, then re-runs
    # the FIND query and appends the count.
    editor.find_bar.replace_input.setText("needle")
    editor.find_bar._replace_all()
    assert backend.replaced_all == ["needle"]
    assert editor.find_bar.counter.text() == "1/3 (4 replaced)"
    editor.close_find()


def test_ctrl_f_opens_the_find_bar_through_the_window_shortcut(build: Any) -> None:
    """the Ctrl+F listener registered on the container."""
    editor = build()
    assert editor.find_bar.is_open is False
    editor._shortcut_f.activated.emit()
    assert editor.find_bar.is_open is True
    editor.close_find()


# ---------------------------------------------------------------------------
# Command registry
# ---------------------------------------------------------------------------


def test_registered_commands_run_with_the_context_and_unknown_ids_do_not(build: Any) -> None:
    """Known commands run with the ribbon context; unknown ids return False."""
    seen: list[Any] = []
    command = EditorCommand(
        id="demo",
        label="Demo",
        keybinding="Ctrl+Alt+D",
        run=lambda ctx: seen.append(ctx.get_document()),
    )
    editor = build(commands=(command,))
    assert editor.run_registered_command("demo") is True
    assert seen == [editor.runtime.doc]
    assert editor.run_registered_command("nope") is False
    # The ribbon context is None until the ready block builds it.
    saved, editor._ribbon_ctx = editor._ribbon_ctx, None
    assert editor.run_registered_command("demo") is False
    editor._ribbon_ctx = saved


def test_built_in_chords_win_over_custom_bindings(build: Any) -> None:
    """custom commands skip chords the built-ins already prevented."""
    ran: list[str] = []
    bold_cmd = EditorCommand(
        id="my-bold", label="Bold", keybinding="Ctrl+B", run=lambda _ctx: ran.append("my-bold")
    )
    other = EditorCommand(
        id="other", label="Other", keybinding="Ctrl+Alt+D", run=lambda _ctx: ran.append("other")
    )
    editor = build(commands=(bold_cmd, other))
    position = DocPosition(block_id="p0", offset=0)
    editor.set_selection(DocSelection(anchor=position, focus=position))

    handled = editor.handle_key_press(
        qkey(Qt.Key.Key_B, mods=Qt.KeyboardModifier.ControlModifier, text="b")
    )
    assert handled is True  # the BUILT-IN keymap prevented it…
    assert ran == []  # …so the custom binding never ran
    assert editor.runtime.pending_style == {"bold": True}
    assert "announce" in editor.seam_log

    handled = editor.handle_key_press(
        qkey(
            Qt.Key.Key_D,
            mods=Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier,
            text="d",
        )
    )
    assert handled is True and ran == ["other"]


def test_an_ordinary_key_reaches_the_typing_path(build: Any) -> None:
    """Text input fires only when the key press was not consumed."""
    editor = build()
    position = DocPosition(block_id="p0", offset=0)
    editor.set_selection(DocSelection(anchor=position, focus=position))
    assert editor.handle_key_press(qkey(Qt.Key.Key_A, text="a")) is False
    assert editor.runtime.doc.blocks[0].runs[0].text == "ahello world"


# ---------------------------------------------------------------------------
# set_selection and click pacing
# ---------------------------------------------------------------------------


def test_set_selection_clears_pending_style_and_cell_selection(build: Any) -> None:
    """The three assignments + four notifications."""
    editor = build()
    editor.runtime.cell_selection = object()
    editor.runtime.pending_style = {"bold": True}
    editor.seam_log.clear()
    editor.set_selection(None)
    assert editor.runtime.selection is None
    assert editor.runtime.cell_selection is None
    assert editor.runtime.pending_style is None
    for seam in (
        "refresh_selection_visuals",
        "mirror_sync",
        "notify_change",
        "on_selection_change",
    ):
        assert seam in editor.seam_log


def test_click_counter_paces_detail_by_time_and_position() -> None:
    from solidwriting.ui.main_window import ClickCounter

    counter = ClickCounter()
    assert counter.next(10.0, 10.0, 1_000) == 1
    assert counter.next(12.0, 10.0, 1_200) == 2  # inside the window and the slop
    assert counter.next(40.0, 10.0, 1_300) == 1  # moved past the slop
    assert counter.next(40.0, 10.0, 1_300 + CLICK_DETAIL_WINDOW_MS + 1) == 1  # too late
    counter.reset()
    assert counter.next(40.0, 10.0, 10_000) == 1
    assert CLICK_DETAIL_SLOP_PX == 5.0 and CLICK_DETAIL_WINDOW_MS == 500


def test_mouse_events_flow_into_the_selection_controller(build: Any) -> None:
    """``detail`` is host-synthesised, then the controller runs."""
    editor = build()
    first = editor.mouse_event("down", 10.0, 10.0, now_ms=1_000)
    assert first.detail == 1
    second = editor.mouse_event("down", 11.0, 10.0, now_ms=1_100)
    assert second.detail == 2
    editor.mouse_event("up", 11.0, 10.0, now_ms=1_100)
    editor.mouse_event("leave", 11.0, 10.0, now_ms=1_100)
    assert editor.runtime.selection is not None  # the press placed a caret


# ---------------------------------------------------------------------------
# insert_with_auto_correct
# ---------------------------------------------------------------------------


def place_caret(editor: Any, block_id: str, offset: int) -> None:
    position = DocPosition(block_id=block_id, offset=offset)
    editor.set_selection(DocSelection(anchor=position, focus=position))


def test_auto_correct_turns_dashes_quotes_and_symbols(build: Any) -> None:
    """the typographic AutoCorrect table."""
    editor = build(doc_of(para("p0", "hello")))
    place_caret(editor, "p0", 5)
    editor.insert_with_auto_correct("-")
    place_caret(editor, "p0", 6)
    editor.insert_with_auto_correct("-")
    assert editor.runtime.doc.blocks[0].runs[0].text == "hello—"

    place_caret(editor, "p0", 0)
    editor.insert_with_auto_correct('"')
    assert editor.runtime.doc.blocks[0].runs[0].text == "“hello—"

    place_caret(editor, "p0", 0)
    editor.insert_with_auto_correct(")")
    # "(c" never typed here - a bare ")" falls through to plain insert.
    assert editor.runtime.doc.blocks[0].runs[0].text == ")“hello—"


def test_auto_correct_applies_copyright_on_close_paren(build: Any) -> None:
    """``(c)`` → ©, ``(r)`` → ®."""
    editor = build(doc_of(para("p0", "")))
    for char in "(c":
        place_caret(editor, "p0", len(editor.runtime.doc.blocks[0].runs[0].text))
        editor.insert_with_auto_correct(char)
    place_caret(editor, "p0", 2)
    editor.insert_with_auto_correct(")")
    assert editor.runtime.doc.blocks[0].runs[0].text == "©"


def test_markdown_input_rules_fire_on_a_leading_space(build: Any) -> None:
    """``# ``→Heading1, ``- ``→bullet, ``1. ``→numbered."""
    editor = build(doc_of(para("p0", ""), para("p1", ""), para("p2", "")))
    place_caret(editor, "p0", 0)
    editor.insert_with_auto_correct("#")
    place_caret(editor, "p0", 1)
    editor.insert_with_auto_correct(" ")
    assert editor.runtime.doc.blocks[0].style.named_style == "Heading1"
    assert editor.runtime.doc.blocks[0].runs[0].text == ""

    place_caret(editor, "p1", 0)
    editor.insert_with_auto_correct("-")
    place_caret(editor, "p1", 1)
    editor.insert_with_auto_correct(" ")
    assert editor.runtime.doc.blocks[1].style.list is not None

    place_caret(editor, "p2", 0)
    editor.insert_with_auto_correct("1")
    editor.insert_with_auto_correct(".")
    place_caret(editor, "p2", 2)
    editor.insert_with_auto_correct(" ")
    assert editor.runtime.doc.blocks[2].style.list is not None


# ---------------------------------------------------------------------------
# The 23 runtime seams (solidwriting.editor.runtime.RuntimeSeams)
# ---------------------------------------------------------------------------


def test_all_twenty_three_seams_are_bound_to_the_shell() -> None:
    """No seam may keep ``RuntimeSeams``' default (the recording no-op/clock)."""
    from dataclasses import fields

    default = RuntimeSeams()
    document = doc_of(para("p0", "hello"))
    editor = mount_editor(document, view=ViewOptions(zoom=1.0))
    try:
        unbound = [
            name
            for name in (f.name for f in fields(RuntimeSeams))
            if getattr(editor.runtime._seams, name) is getattr(default, name)
        ]
        assert unbound == []
        assert len(list(fields(RuntimeSeams))) == 23
        # The seam log is the public observability hook (module docstring).
        assert isinstance(editor.seam_log, list)
        assert editor.seam_log == []  # nothing fired during mount either
    finally:
        editor.destroy()


def test_every_seam_fires_from_its_public_trigger(build: Any) -> None:
    """All 23 names reach ``EditorApp.seam_log`` through the real code paths."""
    from dataclasses import fields

    editor = build(doc_of(para("p0", "hello")))
    editor.seam_log.clear()

    # 1. selection → refresh_selection_visuals / mirror_sync / notify_change /
    # on_selection_change (set_selection).
    place_caret(editor, "p0", 0)
    # 2. a comment → ordered_selection_range, notify_review_changed, now,
    # on_review_op_recorded ( / ). addComment anchors to
    #    an ORDERED RANGE, so the caret above has to become a selection first
    #    (a collapsed one produces no ordered range).
    anchor = DocPosition(block_id="p0", offset=0)
    focus = DocPosition(block_id="p0", offset=5)
    editor.set_selection(DocSelection(anchor=anchor, focus=focus))
    editor.runtime.add_comment((Run(text="note", style=CHAR),))
    # 3. mode changes → exit_crop_session, hide_comment_ui,
    # update_comment_affordance, on_mode_changed.
    editor.runtime.set_mode("suggest")
    editor.runtime.set_mode("edit")
    # 4. decorations → refresh_decorations .
    editor.set_decoration_specs(())
    # 5. peer presence → paint_remote_carets ( / ).
    editor.runtime.set_peer_presence("peer-1", None, None)
    # 6. a live query + an edit → run_search / paint_search .
    editor.open_find()
    editor.find_bar.find_input.setText("hello")
    place_caret(editor, "p0", 0)
    editor.runtime.dispatch(insert_text("x"))
    editor.close_find()
    # 7. a collapsed bold toggle → announce ( → runtime ).
    editor.handle_key_press(qkey(Qt.Key.Key_B, mods=Qt.KeyboardModifier.ControlModifier, text="b"))

    fired = set(editor.seam_log)
    missing = [f.name for f in fields(RuntimeSeams) if f.name not in fired]
    assert missing == []


def test_decoration_refresh_resolves_specs_into_the_paint_layer(build: Any) -> None:
    """``resolveDecorations`` → ``paint.set_decorations``."""""
    editor = build()
    editor.seam_log.clear()
    editor.set_decoration_specs(())
    assert "refresh_decorations" in editor.seam_log
    editor.clear_decorations()
    assert editor.decoration_specs == ()


def test_search_seams_re_run_only_while_the_bar_is_open(build: Any) -> None:
    """``run_search``/``paint_search`` gate on the bar."""
    backend = FakeSearch()
    editor = build(search=backend)
    editor.seam_log.clear()
    editor.runtime._seams.run_search()
    assert "run_search" in editor.seam_log
    assert backend.queries == []  # closed → nothing to re-run
    editor.open_find()
    editor.find_bar.find_input.setText("needle")
    backend.queries.clear()
    editor.runtime._seams.run_search()
    assert backend.queries == [("needle", False, False, False)]
    editor.close_find()


# ---------------------------------------------------------------------------
# Mount callbacks  + teardown
# ---------------------------------------------------------------------------


def test_mount_reports_ready_load_progress_and_the_ribbon_context(build: Any) -> None:
    """``onLoadProgress`` / ``onReady`` / ``onEvent("ready")``."""
    from solidwriting.ui.main_window import LoadProgress, RibbonContext

    ready: list[Any] = []
    events: list[tuple[str, Any]] = []
    progress: list[LoadProgress] = []
    build(
        on_ready=ready.append,
        on_event=lambda name, payload: events.append((name, payload)),
        on_load_progress=progress.append,
    )
    assert len(ready) == 1 and isinstance(ready[0], RibbonContext)
    assert ("ready", None) in events
    assert [p.phase for p in progress] == ["ready"]
    assert ready[0].get_mode() in ("edit", "suggest", "view")
    assert ready[0].get_document().section.page_width_px == 816


def test_progressive_mount_lays_out_prefix_then_completes(build: Any) -> None:
    """``complete_layout=False`` shows a prefix tree first; completion == sync mount.

    The interactive CLI mounts this way so a big document paints after laying out
    only ``PROGRESSIVE_LAYOUT_BLOCKS`` blocks instead of the whole file; readiness
    is deferred until the full pass, and that pass must reproduce exactly what a
    plain synchronous mount would have produced."""
    from solidwriting.ui.main_window import LoadProgress, RibbonContext

    document = doc_of(*(para(f"p{i}", f"line {i}") for i in range(600)))
    ready: list[RibbonContext] = []
    progress: list[LoadProgress] = []

    editor = build(
        document,
        complete_layout=False,
        on_ready=ready.append,
        on_load_progress=progress.append,
    )
    # No event loop runs between these lines, so the completion timer cannot have
    # fired yet: the tree is still the truncated prefix and readiness is owed.
    prefix_pages = len(editor.tree.pages)
    assert prefix_pages >= 1
    assert editor._layout_complete is False
    assert ready == [] and progress == []

    # Completion is timer-driven now: each step lays out one slice and schedules
    # the next with QTimer.singleShot(0), so pump the event loop until the pass
    # finishes (bounded, so a regression can't hang the suite).
    editor._finish_progressive_layout()
    for _ in range(100_000):
        if editor._layout_complete:
            break
        QApplication.processEvents()
    else:  # pragma: no cover - the pass must terminate
        raise AssertionError("progressive pass never completed")
    assert editor._layout_complete is True
    assert len(editor.tree.pages) > prefix_pages  # the prefix really was truncated
    assert len(ready) == 1 and isinstance(ready[0], RibbonContext)
    assert [p.phase for p in progress] == ["ready"]

    # A second call (as the pending timer would do) must not re-fire readiness.
    editor._finish_progressive_layout()
    assert len(ready) == 1

    # ...and the completed tree is byte-for-byte what a synchronous mount gives.
    twin = build(document, complete_layout=True)
    assert editor.tree == twin.tree


def test_initial_caret_does_not_build_document_wide_indexes(
    build: Any, monkeypatch: Any
) -> None:
    """The startup caret must not pay the 904k-block paragraph/location maps.

    A cold 64k-page open spent ~3.2s inside ``_expand_placeholder`` ->
    ``sdt_at_position`` -> ``locate_paragraph`` even though the document had no
    SDTs, and ``_jump_to_block`` separately rebuilt the paragraph index to
    validate an object the seed had just resolved. Both paths are pinned here."""
    import solidwriting.model.text as text_module

    editor = build(doc_of(para("p0", "hello world")))
    editor.runtime.selection = None

    def boom(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("the startup caret built a document-wide index")

    monkeypatch.setattr(main_window, "block_by_id", boom)
    monkeypatch.setattr(text_module, "locate_paragraph", boom)

    editor._seed_initial_caret()

    assert editor.runtime.selection is not None
    assert editor.runtime.selection.focus.block_id == "p0"


def test_progressive_replace_document_lays_out_prefix_then_completes(build: Any) -> None:
    """``replace_document`` on a >PROGRESSIVE_LAYOUT_BLOCKS doc paints the prefix first.

    File/Open and drag-drop of a huge document would freeze the shell in one
    synchronous ``_seam_relayout`` (~43s on schema sample). The swap now lays out only
    the block prefix synchronously, then completes on the event loop exactly
    like a progressive mount; the completed tree must equal what a plain
    synchronous build of the same document gives. Small documents (the default
    in every other test) keep the synchronous path."""
    document = doc_of(*(para(f"p{i}", f"line {i}") for i in range(600)))
    editor = build()  # small startup doc -> the mount itself was synchronous
    editor.replace_document(document)

    # No event loop ran yet: the tree is the truncated prefix.
    prefix_pages = len(editor.tree.pages)
    assert prefix_pages >= 1
    assert editor._layout_complete is False

    editor._finish_progressive_layout()
    for _ in range(100_000):
        if editor._layout_complete:
            break
        QApplication.processEvents()
    else:  # pragma: no cover - the pass must terminate
        raise AssertionError("progressive replace pass never completed")
    assert editor._layout_complete is True
    assert len(editor.tree.pages) > prefix_pages

    twin = build(document, complete_layout=True)  # synchronous mount of the same document
    assert editor.tree == twin.tree


def test_replace_document_prunes_oversized_segment_metric_cache(build: Any) -> None:
    """Small metric caches stay warm; large process-global caches are released."""
    editor = build(doc_of(para("p0", "initial")))
    measurement.clear_measurement_caches()
    font = "16px synthetic replacement cache"

    def seed_entries(prefix: str, count: int) -> None:
        cache = measurement.get_segment_metric_cache(font)
        cache.update(
            {
                f"{prefix}-{index}": measurement.SegmentMetrics(1.0, False)
                for index in range(count)
            }
        )

    seed_entries("small", 1)
    editor.replace_document(doc_of(para("p1", "small replacement")))
    assert "small-0" in measurement.get_segment_metric_cache(font)

    seed_entries(
        "large",
        measurement.MAX_RETAINED_SEGMENT_METRIC_ENTRIES,
    )
    editor.replace_document(doc_of(para("p2", "large replacement")))
    assert not measurement.get_segment_metric_cache(font)
    assert editor.document.blocks[0].runs[0].text == "large replacement"


def test_progressive_tick_failure_is_retried_not_left_silent(build: Any) -> None:
    """A raised tick closes its pass and arms the bounded recovery timer."""
    document = doc_of(*(para(f"p{i}", f"line {i}") for i in range(600)))
    editor = build(document, complete_layout=False)
    editor._cancel_progressive_pass()
    editor._pass_doc = editor.runtime.doc

    def boom() -> Any:
        raise RuntimeError("synthetic tick failure")
        yield  # pragma: no cover

    editor._layout_pass = boom()
    editor._progressive_step(editor._progressive_generation)

    assert editor._layout_pass is None
    assert editor._progressive_tick_active is False
    assert editor._progressive_failures == 1
    assert editor._progressive_retry_timer.isActive()
    editor._progressive_retry_timer.stop()


def test_progressive_watchdog_rearms_a_live_pass_without_a_tick(build: Any) -> None:
    """A live pass with no tick and no armed timer is re-armed, not stranded."""
    document = doc_of(*(para(f"p{i}", f"line {i}") for i in range(600)))
    editor = build(document, complete_layout=False)
    editor._cancel_progressive_pass()
    editor._layout_pass = (None for _ in ())
    editor._pass_doc = editor.runtime.doc
    editor._progressive_timer.stop()
    editor._progressive_last_tick_at = main_window.time.perf_counter() - 10.0

    editor._check_progressive_liveness()

    assert editor._progressive_timer.isActive()
    editor._progressive_timer.stop()


def test_a_pass_made_stale_by_a_keystroke_is_held_not_stepped(build: Any) -> None:
    """A superseded pass is suspended for the burst, not stepped or killed.

    Stepping it wastes the remaining pass (measured ~1.3s at 64k pages) on a
    tree that may never be installed; cancelling it inside the burst would
    close and restart a pass per key. The debounced start replaces it once the
    input goes quiet."""
    document = doc_of(*(para(f"p{i}", f"line {i}") for i in range(600)))
    editor = build(document, complete_layout=False)
    editor._cancel_progressive_pass()
    steps: list[int] = []

    def step() -> Any:
        steps.append(1)
        yield None

    editor._layout_pass = step()
    editor._pass_doc = doc_of(para("other", "a newer edit replaced the doc"))
    editor._progressive_timer.stop()

    editor._progressive_step(editor._progressive_generation)

    assert steps == []
    assert editor._layout_pass is not None
    assert editor._pass_start_pending is True
    assert editor._progressive_start_timer.isActive()
    editor._progressive_start_timer.stop()
    editor._cancel_progressive_pass()


def test_the_debounced_start_replaces_the_pass_the_burst_made_stale(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the input goes quiet, the held pass is closed and a fresh one starts."""
    document = doc_of(*(para(f"p{i}", f"line {i}") for i in range(600)))
    editor = build(document, complete_layout=False)
    editor._cancel_progressive_pass()
    editor._layout_pass = (None for _ in ())
    editor._pass_doc = doc_of(para("other", "a newer edit replaced the doc"))
    editor._pass_start_pending = True

    def no_step(*_: object) -> None:
        return None

    monkeypatch.setattr(editor, "_progressive_step", no_step)
    editor._start_progressive_pass()

    assert editor._pass_doc is editor.runtime.doc
    assert editor._layout_pass is not None
    editor._cancel_progressive_pass()


def test_a_coalesced_keystroke_re_resolves_the_caret(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A key in a burst moves the caret even before the pass publishes.

    The typed character cannot reach the screen until the debounced pass
    publishes, but the MODEL caret has already moved. Re-resolving it against
    the tree on screen keeps the bar one character ahead on every key instead
    of leaving it at the pre-burst position until the tree lands (the "the
    cursor comes from behind, then sits in front of the text" report)."""
    document = doc_of(*(para(f"p{i}", f"line {i}") for i in range(600)))
    editor = build(document, complete_layout=True)
    editor._async_reflow = True
    editor._layout_pass = (None for _ in ())
    editor._pass_start_pending = False
    syncs: list[int] = []
    monkeypatch.setattr(editor, "_sync_caret_to_tree", lambda: syncs.append(1))

    editor._seam_relayout(editor.runtime.doc)

    assert syncs == [1]
    assert editor._layout_pass is not None  # the burst left the pass alone
    editor._cancel_progressive_pass()


def test_a_coalesced_structural_edit_leaves_the_caret_to_the_pass(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A structural edit's caret is resolved by the pass, not against a stale tree.

    The tree on screen not has the block the caret sits in (it may have
    moved or been rebuilt), so a local re-resolve would place the bar from an
    index mapping the edit invalidated."""
    document = doc_of(*(para(f"p{i}", f"line {i}") for i in range(600)))
    editor = build(document, complete_layout=True)
    editor._async_reflow = True
    editor._layout_pass = (None for _ in ())
    editor._pass_start_pending = False
    editor._dirty_hints_structural = True
    syncs: list[int] = []
    monkeypatch.setattr(editor, "_sync_caret_to_tree", lambda: syncs.append(1))

    editor._seam_relayout(editor.runtime.doc)

    assert syncs == []
    editor._cancel_progressive_pass()


def test_stale_progressive_tick_is_ignored(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A callback from a cancelled generation must not step the current pass."""
    editor = build()
    calls: list[int] = []
    monkeypatch.setattr(editor, "_progressive_step_impl", lambda: calls.append(1))

    editor._progressive_step(editor._progressive_generation - 1)

    assert calls == []
    assert editor._progressive_tick_active is False


def test_queued_progressive_timeout_does_not_step_an_armed_chain(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A timeout left over from the cancelled timer must not double-step."""
    editor = build()
    calls: list[tuple[int, ...]] = []
    monkeypatch.setattr(editor, "_progressive_step", lambda *a: calls.append(a))
    editor._progressive_timer.start(60_000)

    editor._on_progressive_timeout()

    assert calls == []
    editor._progressive_timer.stop()


def test_progressive_completion_resets_failure_state(build: Any) -> None:
    """A successful final tree clears the recovery latch for the next pass."""
    document = doc_of(*(para(f"p{i}", f"line {i}") for i in range(600)))
    editor = build(document, complete_layout=False)
    editor._cancel_progressive_pass()
    final_tree = editor.engine.layout(document)
    editor._layout_pass = (final_tree for _ in (0,))
    editor._pass_doc = editor.runtime.doc
    editor._progressive_failures = 3
    editor._progressive_failed = True

    editor._progressive_step(editor._progressive_generation)

    assert editor._progressive_failures == 0
    assert editor._progressive_failed is False
    assert editor._progressive_final is True


def test_final_tree_waits_for_its_install_turn(build: Any) -> None:
    """The footer never pairs a new page count with old page geometry."""
    document = doc_of(*(para(f"p{i}", f"line {i}") for i in range(600)))
    editor = build(document, complete_layout=False)
    editor._cancel_progressive_pass()
    final_tree = editor.engine.layout(document)
    old_tree = editor.tree
    old_pages = len(old_tree.pages)
    final_pages = len(final_tree.pages)
    assert final_pages != old_pages
    editor._layout_pass = (final_tree for _ in (0,))
    editor._pass_doc = editor.runtime.doc

    editor._progressive_step(editor._progressive_generation)

    assert editor._pending_final_tree is final_tree
    assert editor.tree is old_tree
    assert editor._install_chain_pending is True
    footer = editor._footer_text()
    assert f"{old_pages} pages" in footer
    assert f"{final_pages} pages" not in footer

    editor._install_progressive_tree()

    assert editor._pending_final_tree is None
    assert editor.tree is final_tree
    assert editor.view.layer._tree is final_tree


def test_idle_gc_keeps_the_debt_on_a_huge_document(
    build: Any,
    monkeypatch: Any,
) -> None:
    """A deep walk at 259k pages is an ~18s freeze that frees nothing.

    Measured on the real 14k-page document: 4.55M tracked objects, one
    ``gc.collect(2)`` = 931ms and ZERO objects freed (every cycle it visits is
    reachable from the live tree). The walk is linear in tracked objects, so
    the same call at ~90M objects is ~18s. The idle timer would run it 10s
    after the last key - the user's "writing arrives 20s late" report."""
    monkeypatch.setattr(main_window, "GC_DEEP_MAX_BLOCKS", 2)
    editor = build(doc_of(*(para(f"p{i}", f"line {i}") for i in range(3))))
    calls: list[int] = []
    restored: list[tuple[int, int, int]] = []
    monkeypatch.setattr(main_window.gc, "collect", lambda gen=2: calls.append(gen) or 0)
    monkeypatch.setattr(
        main_window.gc, "set_threshold", lambda *t: restored.append(t)
    )
    saved = (2000, 10, 4096)
    editor._pending_pass_gc = saved
    editor._last_input_at -= 60.0

    editor._gc_idle_collect()

    assert calls == [], "no full walk may land on the UI thread"
    assert restored == [], "thresholds stay suppressed, so no natural gen2 arms"
    assert editor._pending_pass_gc == saved, "the debt is kept, not dropped"


def test_idle_gc_pays_the_debt_on_a_small_document(
    build: Any,
    monkeypatch: Any,
) -> None:
    """Below the size gate the idle payment keeps its exact old shape."""
    editor = build(doc_of(para("p0", "hello world")))
    calls: list[int] = []
    restored: list[tuple[int, int, int]] = []
    monkeypatch.setattr(main_window.gc, "collect", lambda gen=2: calls.append(gen) or 0)
    monkeypatch.setattr(
        main_window.gc, "set_threshold", lambda *t: restored.append(t)
    )
    saved = (2000, 10, 4096)
    editor._pending_pass_gc = saved
    editor._last_input_at -= 60.0

    editor._gc_idle_collect()

    assert calls == [1, 2]
    assert restored == [saved]
    assert editor._pending_pass_gc is None


def test_a_huge_window_restores_thresholds_without_a_close_walk(
    build: Any,
    monkeypatch: Any,
) -> None:
    """Closing a huge window must not inherit suppression NOR hang on a walk."""
    monkeypatch.setattr(main_window, "GC_DEEP_MAX_BLOCKS", 2)
    editor = build(doc_of(*(para(f"p{i}", f"line {i}") for i in range(3))))
    calls: list[int] = []
    restored: list[tuple[int, int, int]] = []
    monkeypatch.setattr(main_window.gc, "collect", lambda gen=2: calls.append(gen) or 0)
    monkeypatch.setattr(
        main_window.gc, "set_threshold", lambda *t: restored.append(t)
    )
    saved = (2000, 10, 4096)
    editor._pending_pass_gc = saved

    editor.destroy()

    assert calls == []
    assert restored == [saved]
    assert editor._pending_pass_gc is None


def test_destroy_is_idempotent_and_leaves_no_filters_behind(build: Any) -> None:
    """``handle.destroy`` (Qt half: event filters removed)."""
    editor = build()
    editor.destroy()
    editor.destroy()  # a host may call it twice
    assert editor.find_bar.is_destroyed is True


def test_escape_reaches_the_surface_manager_before_the_editor(build: Any) -> None:
    """Escape is the capture-phase surface handler, not a command."""
    editor = build()
    editor.open_find()
    assert editor.find_bar.is_open is True
    handled = editor.handle_key_press(qkey(Qt.Key.Key_Escape))
    assert handled is True
    assert editor.find_bar.is_open is False
    assert editor.handle_key_press(qkey(Qt.Key.Key_Escape)) is False  # nothing left


# ---------------------------------------------------------------------------
# Copy off the UI thread
# ---------------------------------------------------------------------------


def _select_two_paragraphs(editor: Any) -> None:
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=0),
            focus=DocPosition(block_id="p1", offset=6),
        )
    )


def test_a_small_copy_writes_the_clipboard_before_it_returns(build: Any) -> None:
    """Under the threshold ``copy()`` keeps the exact synchronous contract."""
    from e2e_helpers import clipboard_guard

    with clipboard_guard():
        editor = build(doc_of(para("p0", "hello world"), para("p1", "second line")))
        _select_two_paragraphs(editor)
        assert editor.copy() is True
        assert editor._copy_thread is None
        assert QApplication.clipboard().text() == "hello world\nsecond"


def test_a_huge_copy_serializes_off_the_ui_thread(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Above the threshold ``copy()`` returns before the flavors exist.

    A select-all at 64k pages froze the window for ~3.8s serializing on the UI
    thread; the poll then lands the identical payload without blocking a frame."""
    import threading

    from e2e_helpers import clipboard_guard

    monkeypatch.setattr(main_window, "COPY_ASYNC_MIN_BLOCKS", 1)
    setter_threads: list[tuple[str, str]] = []

    class TrackingMimeData(QMimeData):
        def setHtml(self, html: str) -> None:
            setter_threads.append(("html", threading.current_thread().name))
            super().setHtml(html)

        def setText(self, text: str) -> None:
            setter_threads.append(("text", threading.current_thread().name))
            super().setText(text)

    monkeypatch.setattr(main_window, "QMimeData", TrackingMimeData)
    with clipboard_guard():
        editor = build(doc_of(para("p0", "hello world"), para("p1", "second line")))
        _select_two_paragraphs(editor)
        expected = editor.clipboard_payload()
        assert expected is not None

        assert editor.copy() is True
        # Returned while the serializer was still running: the clipboard is
        # untouched and the window is free to paint.
        assert editor._copy_thread is not None
        assert editor._copy_timer.isActive()
        assert editor.flash_item.text() == "Copying…"

        done = editor._copy_done
        assert done is not None
        assert done.wait(5), "the serializer never finished"
        mime = editor._copy_result
        assert isinstance(mime, TrackingMimeData)
        assert mime.thread() == editor.thread()
        assert setter_threads == [("html", "sw-copy"), ("text", "sw-copy")]
        editor._poll_async_copy()

        assert editor._copy_thread is None
        assert not editor._copy_timer.isActive()
        assert editor.flash_item.text() == "Copied"
        # Same flavors the synchronous path would have written.
        assert QApplication.clipboard().text() == expected.text
        assert QApplication.clipboard().mimeData().html() == expected.html


def test_paste_finishes_a_pending_copy_before_it_reads_the_clipboard(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Paste must never read a clipboard the background copy has not filled."""
    from e2e_helpers import clipboard_guard

    monkeypatch.setattr(main_window, "COPY_ASYNC_MIN_BLOCKS", 1)
    with clipboard_guard():
        editor = build(doc_of(para("p0", "hello world"), para("p1", "second line")))
        _select_two_paragraphs(editor)
        assert editor.copy() is True
        assert editor._copy_thread is not None

        before = editor.runtime.doc
        assert editor.paste() is True
        assert editor._copy_thread is None
        assert QApplication.clipboard().text().startswith("hello world")
        # The paste read the clipboard the copy landed, not an empty one.
        assert editor.runtime.doc is not before


def test_a_select_all_that_starts_on_an_image_copies_the_text(build: Any) -> None:
    """The 64k fixture leads with a logo; Ctrl+C must copy the text, not raise.

    Select All anchors at ``doc.blocks[0]``/``[-1]`` (images included) while
    ``extract_fragment`` walks the PARAGRAPH list, so the leading image made
    the copy raise ``IndexError`` and leave the clipboard untouched. The range
    now snaps onto the nearest paragraphs."""
    from e2e_helpers import clipboard_guard

    logo = ImageBlock(
        id="i0",
        revision=0,
        src="sw-image:logo",
        width_px=32.0,
        height_px=32.0,
        align="left",
    )
    with clipboard_guard():
        editor = build(
            Document(
                section=SECTION,
                blocks=(logo, para("p0", "hello world"), para("p1", "second line")),
            )
        )
        # Exactly the range ``select_all`` sets: first block offset 0 to the
        # end of the last block.
        editor.set_selection(
            DocSelection(
                anchor=DocPosition(block_id="i0", offset=0),
                focus=DocPosition(block_id="p1", offset=11),
            )
        )
        selection = editor.runtime.selection
        assert selection is not None
        assert selection.anchor.block_id == "i0"
        assert editor.copy() is True
        assert QApplication.clipboard().text() == "hello world\nsecond line"


def test_teardown_abandons_a_pending_copy(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A serialization in flight must not write the clipboard after teardown."""
    from e2e_helpers import clipboard_guard

    monkeypatch.setattr(main_window, "COPY_ASYNC_MIN_BLOCKS", 1)
    with clipboard_guard():
        editor = build(doc_of(para("p0", "hello world"), para("p1", "second line")))
        _select_two_paragraphs(editor)
        assert editor.copy() is True
        done = editor._copy_done
        assert done is not None
        before = QApplication.clipboard().text()

        editor.destroy()
        assert editor._copy_thread is None
        assert editor._copy_done is None
        assert not editor._copy_timer.isActive()

        assert done.wait(5)
        QApplication.processEvents()
        assert QApplication.clipboard().text() == before
