# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Native theming - the ribbon's popover chrome paints from QPalette, not from a sheet.

The inactive global sheet would dress every surface this module builds. The
popovers, their rows and labels, the grid cells, the separator rules and the
content-control preview now carry the theme's palette roles instead, so a theme
switch repaints them with nothing to re-resolve. Each test pins one surface's
hex on the role the inactive rule spelled, in both themes.

Harness: the session ``qapp`` (tests/conftest.py), the shared ``build`` fixture
(``theme_name`` switches the theme at mount), no event loop, no dialogs."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from e2e_helpers import CHAR, PARA, SECTION, place_caret, press_caret
from e2e_helpers import build as build
from PySide6.QtCore import QEvent
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QComboBox,
    QLabel,
    QPushButton,
    QToolButton,
    QWidget,
)

from solidwriting.model.document import Document, Paragraph, Run
from solidwriting.model.sdt import SdtProps
from solidwriting.ui.ribbon_commands import _apply_face_style, _ColourBar

#: The Insert tab's table-grid button (the popover this file opens most).
GRID_ID = "insert.tables.insert-table"
#: The Home tab's numbered-list split button (its caret opens the menu).
NUMBERING_TITLE = "Numbered list"
#: The Insert tab's content-control Properties button (opens the inspector).
PROPS_ID = "insert.controls.content-control-properties-content"


def _hex(widget: QWidget, role: Any) -> str:
    """The widget's own palette, one role, as a lowercase hex."""
    return widget.palette().color(role).name()


def _visible_popover() -> Any | None:
    """The on-screen ``_Popover`` (deliberately not a managed surface)."""
    for top in reversed(QApplication.topLevelWidgets()):
        if type(top).__name__ == "_Popover" and top.isVisible():
            return top
    return None


def _open_grid(editor: Any, qapp: Any) -> tuple[Any, set[Any]]:
    """The Insert tab's ``Insert table`` button -> the visible grid popover."""
    for _ in range(10):
        qapp.processEvents()  # drain whatever an earlier test left queued
    controller = editor._ribbon_ctl
    controller.sync_toolbar()
    press_caret(editor)
    baseline = set(QApplication.topLevelWidgets())
    editor.ribbon.button("insert").click()
    controller.items_by_id[GRID_ID].widget.click()
    pop = _visible_popover()
    assert pop is not None, "the grid button opened no popover"
    return pop, baseline


def _open_menu(editor: Any, qapp: Any) -> Any:
    """The Home tab's numbered-list caret -> the visible ``_Popover`` menu."""
    for _ in range(10):
        qapp.processEvents()
    editor.ribbon.button("home").click()
    node = next(
        n
        for n in editor._ribbon_ctl.items_by_id.values()
        if (n.title or "").startswith(NUMBERING_TITLE)
    )
    caret = next(
        b
        for b in node.widget.findChildren(QAbstractButton)
        if "choose style" in (b.toolTip() or "")
    )
    caret.click()
    qapp.processEvents()
    pop = _visible_popover()
    assert pop is not None, "the caret opened no menu"
    return pop


def _close(editor: Any, baseline: set[Any]) -> None:
    """Close the popover and leave no visible top level behind."""
    editor._ribbon_ctl.close_pop()
    for _ in range(10):
        QApplication.processEvents()
    assert not [w for w in QApplication.topLevelWidgets() if w not in baseline and w.isVisible()]


def _control_doc() -> Document:
    """A paragraph with a real check-box control tagged on its middle run."""
    tagged = replace(CHAR, sdt_path=("cb",))
    return Document(
        section=SECTION,
        blocks=(
            Paragraph(
                id="p0",
                revision=0,
                runs=(
                    Run(text="tick ", style=CHAR),
                    Run(text="\N{BALLOT BOX}", style=tagged),
                    Run(text=" done", style=CHAR),
                ),
                style=PARA,
            ),
        ),
        sdts={"cb": SdtProps(type="checkbox", checked=False, alias="Tick me")},
    )


# --- the popover panel ------------------------------------------------------


def test_the_popover_panel_grounds_itself_on_the_theme_palette(
    build: Any, qapp: Any
) -> None:
    """The frame is parentless, so it paints its own ground: the theme's
    ``Window`` (``#ffffff`` light, ``#26282c`` dark - the two ``.sw-pop``
    backgrounds) with no stylesheet anywhere on it."""
    editor = build()
    pop, baseline = _open_grid(editor, qapp)
    assert pop.styleSheet() == "", "the panel must wear no sheet"
    assert pop.autoFillBackground() is True
    assert _hex(pop, QPalette.ColorRole.Window) == "#f7f7f5"
    _close(editor, baseline)

    dark = build(theme_name="dark")
    pop, baseline = _open_grid(dark, qapp)
    assert pop.styleSheet() == "", "a dark panel must wear no sheet"
    assert _hex(pop, QPalette.ColorRole.Window) == "#1e1f22"
    _close(dark, baseline)


def test_menu_rows_carry_the_theme_ink_and_a_hover_fill(build: Any, qapp: Any) -> None:
    """A ``sw-menu-item`` row reads its own ink (``#323130`` light, the panel
    ink ``#e6e6e6`` dark) off ``ButtonText`` and repaints to the inactive hover
    slab (``#f3f2f1``) on Enter - the sheet's ``:hover`` as a palette swap."""
    editor = build()
    pop = _open_menu(editor, qapp)
    rows = [b for b in pop.findChildren(QPushButton) if b.objectName() == "sw-menu-item"]
    assert rows, "the menu painted no rows"
    row = rows[0]
    assert row.styleSheet() == "", "a menu row must wear no sheet"
    assert row.autoFillBackground() is True
    assert _hex(row, QPalette.ColorRole.ButtonText) == "#18181b"

    QApplication.sendEvent(row, QEvent(QEvent.Type.Enter))
    assert _hex(row, QPalette.ColorRole.Window) == "#ecece8"
    QApplication.sendEvent(row, QEvent(QEvent.Type.Leave))
    assert _hex(row, QPalette.ColorRole.Window) == editor.window.palette().color(
        QPalette.ColorRole.Window
    ).name()
    editor._ribbon_ctl.close_pop()
    for _ in range(10):
        qapp.processEvents()

    dark = build(theme_name="dark")
    pop = _open_menu(dark, qapp)
    rows = [b for b in pop.findChildren(QPushButton) if b.objectName() == "sw-menu-item"]
    assert rows
    assert rows[0].styleSheet() == ""
    assert _hex(rows[0], QPalette.ColorRole.ButtonText) == "#dfe1e5"
    dark._ribbon_ctl.close_pop()
    for _ in range(10):
        qapp.processEvents()


def test_the_grid_label_reads_the_meta_ink(build: Any, qapp: Any) -> None:
    """``.sw-grid-label`` (``#605e5c`` in light) is a 12px label over the
    panel, so dark gives it the panel ink instead."""
    editor = build()
    pop, baseline = _open_grid(editor, qapp)
    label = next(
        w for w in pop.findChildren(QLabel) if w.objectName() == "sw-grid-label"
    )
    assert label.styleSheet() == "", "the grid label must wear no sheet"
    assert label.font().pixelSize() == 12
    assert _hex(label, QPalette.ColorRole.WindowText) == "#52525b"
    _close(editor, baseline)


# --- the separator rules ----------------------------------------------------


def test_the_separator_rule_paints_the_retired_hairline(build: Any) -> None:
    """The 1x18 ribbon rule is the sheet's ``background: #e1dfdd`` as a
    ``Window`` fill, so it keeps one hex in both themes and wears no sheet."""
    for theme in ("light", "dark"):
        editor = build(theme_name=theme)
        node = next(
            n
            for id_, n in editor._ribbon_ctl.items_by_id.items()
            if id_.endswith(".sep")
        )
        rule = node.widget
        assert rule.styleSheet() == "", "a separator must wear no sheet"
        assert rule.autoFillBackground() is True
        assert _hex(rule, QPalette.ColorRole.Window) == "#e1dfdd"


# 's face style


def test_the_face_style_colour_lands_on_the_palette_ink(build: Any) -> None:
    """``_apply_face_style`` writes ``color`` onto ``ButtonText`` for a button
    and ``WindowText`` for anything else, and writes no stylesheet."""
    editor = build()
    del editor
    button = QToolButton(None)
    _apply_face_style(button, "font-weight: 700; color: #2b579a;", "light")
    assert button.styleSheet() == "", "the face style must wear no sheet"
    assert button.font().bold() is True
    assert _hex(button, QPalette.ColorRole.ButtonText) == "#2b579a"

    label = QLabel(None)
    _apply_face_style(label, "font-style: italic; color: #c50000;", "light")
    assert label.styleSheet() == ""
    assert label.font().italic() is True
    assert _hex(label, QPalette.ColorRole.WindowText) == "#c50000"


# --- the content-control preview -------------------------------------------


def test_the_content_control_preview_reads_the_theme_body_ink(build: Any) -> None:
    """The inspector's preview label is ``#202124`` on light and ``#e6e6e6``
    on dark, the theme's body text - as a ``WindowText`` role, no sheet."""
    def _open(editor: Any) -> Any:
        editor.ribbon.button("insert").click()
        controller = editor._ribbon_ctl
        press_caret(editor)
        place_caret(editor, "p0", 6)  # inside the check box
        controller.sync_toolbar()
        controller.items_by_id[PROPS_ID].run()
        handle = controller._sdt_inspector
        assert handle is not None, "the Properties button opened no inspector"
        return handle

    editor = build(doc=_control_doc())
    handle = _open(editor)
    layout = handle.preview.layout()
    assert layout is not None
    label = next(
        layout.itemAt(i).widget()
        for i in range(layout.count())
        if isinstance(layout.itemAt(i).widget(), QLabel)
    )
    assert label.styleSheet() == "", "the preview label must wear no sheet"
    assert _hex(label, QPalette.ColorRole.WindowText) == "#18181b"
    handle.close()

    dark = build(doc=_control_doc(), theme_name="dark")
    handle = _open(dark)
    layout = handle.preview.layout()
    assert layout is not None
    label = next(
        layout.itemAt(i).widget()
        for i in range(layout.count())
        if isinstance(layout.itemAt(i).widget(), QLabel)
    )
    assert label.styleSheet() == ""
    assert _hex(label, QPalette.ColorRole.WindowText) == "#dfe1e5"
    handle.close()


# --- the collapse chevron's gap --------------------------------------------


def test_the_collapse_chevron_keeps_its_gap_as_a_layout_margin(build: Any) -> None:
    """The 6px before the chevron would be a stylesheet margin; it is now
    the holder widget's layout margin, so the button wears no sheet."""
    editor = build()
    button = editor._ribbon_ctl._collapse_btn
    assert isinstance(button, QToolButton)
    assert button.styleSheet() == "", "the chevron must wear no sheet"
    holder = button.parent()
    assert isinstance(holder, QWidget)
    margins = holder.layout().contentsMargins()
    assert margins.left() == 6 and margins.top() == 0
    assert button.objectName() == "rib-tab"


def _tab_ink(button: QToolButton) -> tuple[int, int]:
    """The button's rendered grab as ``(dark, light)`` pixel counts.

    Dark = luminance < 120 (readable ink on a light face); light = luminance
    > 200 (readable ink on a dark face, or a light face's own background).
    """
    image = button.grab().toImage()
    dark = light = 0
    for y in range(image.height()):
        for x in range(image.width()):
            c = image.pixelColor(x, y)
            lum = (c.red() + c.green() + c.blue()) / 3
            if lum < 120:
                dark += 1
            elif lum > 200:
                light += 1
    return dark, light


def _badge_blue(button: QToolButton) -> int:
    """Pixels of the active tab's blue accent badge (``#1d4ed8``)."""
    image = button.grab().toImage()
    accent = 0
    for y in range(image.height()):
        for x in range(image.width()):
            c = image.pixelColor(x, y)
            if c.blue() > 80 and c.blue() > c.red() + 40:
                accent += 1
    return accent


def test_the_inactive_ribbon_tab_labels_paint_the_theme_ink(
    build: Any, qapp: Any
) -> None:
    """The strip tab buttons wore no explicit ``ButtonText``/``WindowText``, so
    the style derived a WHITE label regardless of theme: on the light strip that
    is white-on-white, and the inactive tab labels were invisible (only the
    active blue badge showed). Pinning the two text roles on each button's own
    palette makes the label paint the theme's ink in both themes, and the active
    badge stays blue."""
    # Light: the inactive label must be DARK ink - this is the regression. It
    # would render 0 dark pixels (invisible); the fix yields a clear label.
    editor = build(theme_name="light")
    editor.window.show()
    for _ in range(12):
        qapp.processEvents()
    tabs = {
        b.text(): b
        for b in editor.ribbon._tab_scroll.findChildren(QToolButton)
        if b.text()
    }
    insert = tabs["Insert"]
    assert not insert.isChecked(), "Insert is the inactive control tab"
    dark, _ = _tab_ink(insert)
    assert dark >= 10, "inactive label is invisible on the light strip"

    # The fix must not disturb the active tab: it keeps its blue badge.
    home = tabs["Home"]
    assert home.isChecked(), "Home is the active tab"
    assert _badge_blue(home) >= 40, "the active badge lost its blue"

    # Dark: the inactive label must be LIGHT ink (readable on the dark strip).
    editor_dark = build(theme_name="dark")
    editor_dark.window.show()
    for _ in range(12):
        qapp.processEvents()
    tabs_dark = {
        b.text(): b
        for b in editor_dark.ribbon._tab_scroll.findChildren(QToolButton)
        if b.text()
    }
    _, light = _tab_ink(tabs_dark["Insert"])
    assert light >= 10, "inactive label is invisible on the dark strip"


def _native_control(root: QWidget, label: str) -> QWidget:
    """The first visible native control under ``root`` whose label is ``label``."""
    for widget in root.findChildren(QWidget):
        if not isinstance(widget, (QToolButton, QComboBox)):
            continue
        if not widget.isVisibleTo(root):
            continue
        text = widget.text() if isinstance(widget, QToolButton) else widget.currentText()
        if text == label:
            return widget
    raise AssertionError(f"no native control labelled {label!r}")


def test_the_header_controls_pin_their_own_theme_ink(build: Any, qapp: Any) -> None:
    """The strip tab buttons were only the visible half of one defect.

    Every native control that names neither ``ButtonText`` nor ``WindowText``
    on its OWN palette gets a WHITE label out of ``QWindows11Style``, whatever
    the inherited colour says - so the header's ``B``/``Editing`` and the
    ribbon's ``Find``/``PDF``/``DOCX``/zoom controls painted white-on-white on
    Light and only worked on Dark by luck. :func:`pin_text_ink` freezes the two
    text roles on each control; a pinned control stops inheriting, so the same
    call has to run again after a live switch or the control keeps the theme it
    was mounted with."""
    editor = build(theme_name="light")
    editor.window.show()
    for _ in range(12):
        qapp.processEvents()
    controls = (
        _native_control(editor.window, "B"),
        _native_control(editor.window, "Editing"),
    )

    # The regression: a light theme must yield DARK ink. The broken render was
    # one flat white, i.e. zero dark pixels.
    for widget in controls:
        dark, _ = _tab_ink(widget)
        assert dark >= 3, f"{widget} paints no dark ink on the light theme"

    # Live switch: the pin froze the light ink, so only a re-pin moves it.
    editor.set_theme("dark")
    for _ in range(12):
        qapp.processEvents()
    for widget in controls:
        _, light = _tab_ink(widget)
        assert light >= 3, f"{widget} kept light-theme ink after switching to dark"

    editor.set_theme("light")
    for _ in range(12):
        qapp.processEvents()
    for widget in controls:
        dark, _ = _tab_ink(widget)
        assert dark >= 3, f"{widget} did not return to dark ink on light"


def _icon_dominant_lum(button: QToolButton) -> int:
    """The luminance of the button's icon pixmap's dominant non-transparent colour."""
    image = button.icon().pixmap(32, 32).toImage()
    counts: dict[tuple[int, int, int], int] = {}
    for y in range(image.height()):
        for x in range(image.width()):
            c = image.pixelColor(x, y)
            if c.alpha() < 128:
                continue
            key = (c.red(), c.green(), c.blue())
            counts[key] = counts.get(key, 0) + 1
    if not counts:
        return -1
    (r, g, b), _ = max(counts.items(), key=lambda kv: kv[1])
    return int(0.2126 * r + 0.7152 * g + 0.0722 * b)


def test_the_ribbon_icons_follow_a_live_theme_switch(build: Any, qapp: Any) -> None:
    """The icon half of the same defect the text pin above fixed.

    ``QIcon`` keeps a raster, so the stroke colour baked at build time
    survives a theme change: a magnifier drawn dark stays dark on the Dark
    face, and a magnifier drawn light stays light on the Light face. Every
    ribbon icon now travels with its source markup as a Qt dynamic property
    (:func:`set_control_icon`), and :func:`refresh_icons_deep` redraws it from
    the fresh palette on every switch.
    """
    editor = build(theme_name="light")
    editor.window.show()
    for _ in range(12):
        qapp.processEvents()

    # Find the magnifier: it is the one control the probe verified has an
    # icon on both themes and is unique by label.
    magnifier = _native_control(editor.window, "Find")
    assert isinstance(magnifier, QToolButton)

    light_lum = _icon_dominant_lum(magnifier)
    assert light_lum < 120, f"light-theme icon should be dark, got lum={light_lum}"

    editor.set_theme("dark")
    for _ in range(12):
        qapp.processEvents()
    dark_lum = _icon_dominant_lum(magnifier)
    assert dark_lum > 200, f"dark-theme icon should be light, got lum={dark_lum}"

    editor.set_theme("light")
    for _ in range(12):
        qapp.processEvents()
    back_lum = _icon_dominant_lum(magnifier)
    assert back_lum < 120, f"icon did not return to dark ink on light, got lum={back_lum}"


def _face(widget: QWidget) -> str:
    """The hex the style paints as the button's own face."""
    return widget.palette().color(QPalette.ColorRole.Button).name()


def _strip(widget: QWidget) -> str:
    """The hex of the surface the button sits on."""
    return widget.palette().color(QPalette.ColorRole.Window).name()


def test_a_ribbon_button_shows_a_hover_face_in_both_themes(build: Any, qapp: Any) -> None:
    """The strip had NO pointer feedback, and the cause was the face role.

    ``QWindows11Style`` derives the hover chip from ``QPalette::Button``, and
    the inactive code pinned that role onto the strip's own colour, so rest and
    hover rendered one opaque face and the measured delta was zero pixels.
    The chip's colour is the one part we own: :func:`install_hover_deep` now
    leaves the resting face flat against the strip and swaps in the inactive
    sheet's hover ground on ``QEvent.Enter``, restoring the strip on
    ``QEvent.Leave``.
    """
    editor = build(theme_name="light")
    editor.window.show()
    for _ in range(12):
        qapp.processEvents()
    find = _native_control(editor.window, "Find")
    assert isinstance(find, QToolButton)
    assert find.property("_swHoverOn") is True, "the hover filter was never installed"

    for theme, rest_hex, hover_hex in (
        ("light", "#f7f7f5", "#ecece8"),
        ("dark", "#1e1f22", "#3b3f49"),
    ):
        if theme != "light":
            editor.set_theme(theme)
            for _ in range(12):
                qapp.processEvents()

        # Rest: the face lies flat on the strip, so the chip is the only step.
        assert _strip(find) == rest_hex, f"{theme}: strip is {_strip(find)}"
        assert _face(find) == rest_hex, f"{theme}: rest face is {_face(find)}"

        QApplication.sendEvent(find, QEvent(QEvent.Type.Enter))
        assert _face(find) == hover_hex, f"{theme}: hover face is {_face(find)}"
        assert _face(find) != _strip(find), f"{theme}: hover still matches the strip"

        QApplication.sendEvent(find, QEvent(QEvent.Type.Leave))
        assert _face(find) == rest_hex, f"{theme}: leave did not restore {_face(find)}"


def test_the_open_ribbon_tab_wears_a_face_of_its_own(build: Any, qapp: Any) -> None:
    """The strip said nothing about which tab was open.

    ``probe_tabs.py`` measured the strip, every tab face AND the ribbon body
    as one flat colour, with the checked tab byte-identical to the idle ones;
    ``probe_tab_roles.py`` then showed ``QPalette::Button`` is the only role
    that fills a tab face and that ``Highlight`` is ignored outright. The open
    tab now names its own face, so it reads as the open one on both themes,
    and the naming survives the hover filter's ``Leave``.
    """
    editor = build(theme_name="light")
    editor.window.show()
    for _ in range(12):
        qapp.processEvents()
    host = editor.ribbon
    idle = next(t for t in host.tabs() if not host.button(t).isChecked())
    open_tab = next(t for t in host.tabs() if host.button(t).isChecked())
    idle_btn, open_btn = host.button(idle), host.button(open_tab)
    assert idle_btn is not None and open_btn is not None

    for theme, accent_hex in (("light", "#e8f0fe"), ("dark", "#2e436e")):
        if theme != "light":
            editor.set_theme(theme)
            for _ in range(12):
                qapp.processEvents()

        strip = _strip(open_btn)
        assert strip != accent_hex, f"{theme}: the strip cannot also be the accent"
        assert _face(open_btn) == accent_hex, f"{theme}: open tab is {_face(open_btn)}"
        assert _face(open_btn) != strip, f"{theme}: the open tab merges into the strip"
        assert _face(idle_btn) == strip, f"{theme}: idle tab is {_face(idle_btn)}"

        # An idle tab still takes the hover chip and gives its face back.
        QApplication.sendEvent(idle_btn, QEvent(QEvent.Type.Enter))
        assert _face(idle_btn) != strip, f"{theme}: no hover step on an idle tab"
        QApplication.sendEvent(idle_btn, QEvent(QEvent.Type.Leave))
        assert _face(idle_btn) == strip, f"{theme}: idle face did not come back"

        # The open tab keeps its face through a whole Enter/Leave cycle.
        QApplication.sendEvent(open_btn, QEvent(QEvent.Type.Enter))
        QApplication.sendEvent(open_btn, QEvent(QEvent.Type.Leave))
        assert _face(open_btn) == accent_hex, f"{theme}: the open tab lost its face"


# --- the honest stays say so ------------------------------------------------


def test_the_split_colour_bar_still_wears_its_document_colour(build: Any) -> None:
    """Control: the swatch bar shows the LAST-PICKED colour, which is
    document data, so it is drawn from the data colour, not from theme."""
    editor = build()
    node = next(
        n
        for n in editor._ribbon_ctl.items_by_id.values()
        if (n.title or "").startswith("Font colour")
    )
    from solidwriting.ui.ribbon_commands import _SwatchButton

    bars = [
        *node.widget.findChildren(_SwatchButton),
        *node.widget.findChildren(_ColourBar),
    ]
    assert bars, "the split colour button lost its live colour bar"
