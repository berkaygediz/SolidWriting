# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Selection format bar: construction, placement and its controls.

- the native palette (no stylesheet) and the dark-theme roles
- ``HIGHLIGHT_COLORS`` and ``SIZE_PRESETS``
- the shell attributes, default button order and separator frames
- the context-toolbar contract (text format, priority 20, caret/range guards)
- font and size menus, the four toggles, colour, highlight, clear, custom buttons
- the show/hide/destroy lifecycle and the no-focus rule

Every test runs offscreen with no event loop, no clipboard and no modal dialog.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence

import pytest
import shiboken6
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QMenu, QWidget

from solidwriting.ui import floating_format_bar
from solidwriting.ui.config import (
    FloatingToolbarButtonSpec,
    FloatingToolbarConfig,
    FloatingToolbarOptions,
    resolve_floating_toolbar,
)
from solidwriting.ui.context_menu import MenuEntry, MenuSeparator
from solidwriting.ui.context_toolbar import BUILTIN_CONTEXT_TOOLBAR_PRIORITIES
from solidwriting.ui.current_format import CurrentFormat
from solidwriting.ui.dialog_shell import ColorButton
from solidwriting.ui.floating_bar_position import AnchorRect, BarSize, Viewport, place_selection_bar
from solidwriting.ui.floating_format_bar import (
    HIGHLIGHT_COLORS,
    SIZE_PRESETS,
    FloatingFormatBar,
    FloatingFormatBarActions,
    FloatingFormatBarDeps,
    FontChoice,
    create_floating_format_bar,
)
from solidwriting.ui.native_theme import ThemeName
from solidwriting.ui.surface_manager import close_top_surface, has_open_surface


def _hex(widget: QWidget, role: QPalette.ColorRole) -> str:
    """One role's hex of ``widget``'s live palette (Active group)."""
    return widget.palette().color(QPalette.ColorGroup.Active, role).name()

#: - a selection over the middle of the page.
RECT = AnchorRect(left=100.0, top=300.0, width=50.0, height=20.0)

#: The manager's viewport stand-in .
VIEW = Viewport(width=800.0, height=600.0)

#: - the host's font choices; the middle label differs from its value so
#: the label-vs-value paths ( vs ) are distinguishable.
DEFAULT_FONTS: tuple[FontChoice, ...] = (
    FontChoice(value="Arial", label="Arial"),
    FontChoice(value="Courier New", label="Courier New Mono"),
    FontChoice(value="Verdana", label="Verdana"),
)


# --- fixtures ----------------------------------------------------------------


def _drain() -> None:
    """Close every open surface (bounded - a runaway stack is a test failure)."""
    n = 0
    while close_top_surface():
        n += 1
        assert n < 50, "surface stack failed to drain"


@pytest.fixture(autouse=True)
def _clean_surface_stack() -> Iterator[None]:
    """Each test starts and ends with an empty surface stack."""
    _drain()
    yield
    _drain()


# --- test scaffolding --------------------------------------------------------


def _format(**over: object) -> CurrentFormat:
    base: dict[str, object] = dict(
        style_id=None,
        font_family=None,
        font_size_px=None,
        line_height=None,
        bold=False,
        italic=False,
        underline=False,
        strikethrough=False,
        highlight=False,
        superscript=False,
        subscript=False,
        caps=False,
        small_caps=False,
        double_strikethrough=False,
        underline_style=None,
        underline_color=None,
        position_px=None,
        width_scale_pct=None,
        letter_spacing_px=None,
        kerning_min_px=None,
        emphasis_mark=None,
        outline=False,
        shadow=False,
        emboss=False,
        imprint=False,
        fit_text_px=None,
        align=None,
        direction=None,
        list_kind=None,
        image_selected=False,
        shape_selected=False,
        multiple_shapes_selected=False,
        group_selected=False,
        in_table=False,
        in_content_control=False,
    )
    base.update(over)
    return CurrentFormat(**base)  # type: ignore[arg-type]


def _open(
    config_input: FloatingToolbarConfig | None = None,
    *,
    fmt: Callable[[], CurrentFormat] | None = None,
    has_range: bool = True,
    anchor: AnchorRect | None = RECT,
    fonts: tuple[FontChoice, ...] = DEFAULT_FONTS,
    px_to_pt: Callable[[float], float] | None = None,
    theme_name: ThemeName = "light",
) -> tuple[FloatingFormatBar, list[tuple]]:
    """Build the bar with recorders for the actions and the custom runner."""
    calls: list[tuple] = []
    format_fn: Callable[[], CurrentFormat] = fmt if fmt is not None else (lambda: _format())
    actions = FloatingFormatBarActions(
        toggle=lambda k: calls.append(("toggle", k)),
        set_font_family=lambda v: calls.append(("family", v)),
        set_font_size_pt=lambda pt: calls.append(("size", pt)),
        set_color=lambda c: calls.append(("color", c)),
        set_highlight=lambda c: calls.append(("highlight", c)),
        clear_highlight=lambda: calls.append(("clear_highlight",)),
        clear_formatting=lambda: calls.append(("clear",)),
    )
    deps = FloatingFormatBarDeps(
        anchor_rect=lambda: anchor,
        format=format_fn,
        has_range_selection=lambda: has_range,
        fonts=lambda: fonts,
        px_to_pt=px_to_pt if px_to_pt is not None else (lambda px: px * 0.75),
        focus=lambda: calls.append(("focus",)),
        config=resolve_floating_toolbar(config_input),
        actions=actions,
        run_custom_button=lambda spec: calls.append(("custom", spec.id)),
    )
    return create_floating_format_bar(deps, theme=theme_name), calls


def _classes(widget: QWidget) -> list[str]:
    tokens = [t for t in str(widget.objectName() or "").split() if t]
    if widget.property("active"):
        tokens.append("active")
    return tokens


def _children(bar: FloatingFormatBar) -> list[QWidget]:
    """The bar's children in build order (its layout has no spacers)."""
    lay = bar.bar.layout()
    assert lay is not None
    out: list[QWidget] = []
    for i in range(lay.count()):
        w = lay.itemAt(i).widget()
        assert w is not None
        out.append(w)
    return out


def _faces(bar: FloatingFormatBar) -> list[str]:
    """Each child as its tooltip, with ``"sep"`` marking a ``.sep`` divider."""
    out: list[str] = []
    for w in _children(bar):
        out.append("sep" if isinstance(w, QFrame) else w.toolTip())
    return out


def _by_tip(bar: FloatingFormatBar, tip: str) -> QWidget:
    for w in _children(bar):
        if w.toolTip() == tip:
            return w
    raise AssertionError(f"no button with tooltip {tip!r}")


def _face_label(button: QWidget) -> QLabel:
    """The text node inside a label-and-caret face."""
    lay = button.layout()
    assert lay is not None, "face button should carry its label row"
    w = lay.itemAt(0).widget()
    assert isinstance(w, QLabel)
    return w


def _record_menus(
    monkeypatch: pytest.MonkeyPatch,
) -> list[tuple[int, int, list[MenuEntry]]]:
    """Replace the shared menu seam with a recorder."""
    opened: list[tuple[int, int, list[MenuEntry]]] = []

    def _fake(x: int, y: int, entries: Sequence[MenuEntry], *, theme: str = "light") -> None:
        del theme
        opened.append((x, y, list(entries)))

    monkeypatch.setattr(floating_format_bar, "show_context_menu", _fake)
    return opened


# --- constants ------------------------------------------------------


def test_the_bar_wears_no_stylesheet_and_paints_from_the_theme_palette() -> None:
    """The bar wears no stylesheet and paints from the theme palette."""
    bar, _calls = _open(fmt=lambda: _format(bold=True))
    bar.show(RECT, VIEW)  # - the refreshers run on every show
    assert bar.bar.styleSheet() == ""
    assert bar.bar.autoFillBackground() is True  # reference ``background:#fff``
    assert _hex(bar.bar, QPalette.ColorRole.Window) == "#ffffff"
    assert _hex(bar.bar, QPalette.ColorRole.WindowText) == "#18181b"
    assert bar.bar.font().pixelSize() == 13  # reference ``font:13px``

    bold = bar.buttons["bold"]  # reference rest / ``button.active``
    assert bold.styleSheet() == ""
    assert bold.autoFillBackground() is True  # ``background:transparent`` over the bar
    assert _hex(bold, QPalette.ColorRole.Button) == "#1d4ed8"
    assert _hex(bold, QPalette.ColorRole.Light) == "#1d4ed8"
    assert bold.font().bold() is True  # reference ``.sw-fmtbar-b``
    italic = bar.buttons["italic"]  # reference ``.sw-fmtbar-i``
    assert italic.font().italic() is True
    assert italic.font().families()[:1] == ["Georgia"]
    assert bar.buttons["underline"].font().underline() is True  # styling
    assert bar.buttons["strikethrough"].font().strikeOut() is True  # styling
    assert _hex(italic, QPalette.ColorRole.Button) == "#ffffff"  # unpressed
    font_btn = bar.buttons["font"]  # reference / - the caret is its own label
    assert font_btn.minimumWidth() == 74 and font_btn.maximumWidth() == 120
    caret = font_btn.findChildren(QLabel)[-1]
    assert caret.font().pixelSize() == 10  # reference ``font-size:10px``
    assert _hex(caret, QPalette.ColorRole.WindowText) == "#52525b"
    assert bar.buttons["font_size"].minimumWidth() == 34  # styling


def test_hovering_a_bar_button_fills_it_with_the_expected_hover_hex() -> None:
    """Hovering a bar button fills it with the inactive hover hex."""
    bar, _calls = _open()
    bold = bar.buttons["bold"]
    rest = bold.palette()
    assert _hex(bold, QPalette.ColorRole.Button) == "#ffffff"
    bold.grab()  # on screen, so Enter/Leave are meaningful
    assert QApplication.sendEvent(bold, QEvent(QEvent.Type.Enter))
    assert _hex(bold, QPalette.ColorRole.Button) == "#ecece8"  # styling
    assert QApplication.sendEvent(bold, QEvent(QEvent.Type.Leave))
    assert bold.palette() == rest  # Leave restores the rest palette


def test_the_dark_theme_paints_the_bar_with_the_dark_hexes() -> None:
    """The dark theme paints the bar with the dark hexes."""
    bar, _calls = _open(theme_name="dark")
    assert bar.bar.styleSheet() == ""
    assert _hex(bar.bar, QPalette.ColorRole.Window) == "#25272c"  # styling
    assert _hex(bar.bar, QPalette.ColorRole.WindowText) == "#dfe1e5"  # styling
    bold = bar.buttons["bold"]
    assert _hex(bold, QPalette.ColorRole.Button) == "#25272c"  # reference rest
    assert _hex(bold, QPalette.ColorRole.ButtonText) == "#dfe1e5"
    bold.grab()
    assert QApplication.sendEvent(bold, QEvent(QEvent.Type.Enter))
    assert _hex(bold, QPalette.ColorRole.Button) == "#3b3f49"  # reference hover
    assert QApplication.sendEvent(bold, QEvent(QEvent.Type.Leave))
    for s in bar.separators:  # reference ``.sep{background:#4a4a4a}``
        assert _hex(s, QPalette.ColorRole.Window) == "#3c4049"


def test_the_highlight_palette_and_size_presets_are_the_expected_values() -> None:
    """The palette and the preset list, verbatim."""
    assert HIGHLIGHT_COLORS == (
        ("Yellow", "#ffff00"),
        ("Bright green", "#00ff00"),
        ("Turquoise", "#00ffff"),
        ("Pink", "#ff00ff"),
        ("Gray", "#bfbfbf"),
    )
    assert SIZE_PRESETS == (8, 9, 10, 11, 12, 14, 16, 18, 20, 24, 28, 32, 36, 48, 72)


# --- the bar ( of, private here) --------------------


def test_the_bar_carries_the_expected_shell_attributes_and_chrome() -> None:
    """The bar carries the expected shell attributes and chrome."""
    bar, _ = _open()
    assert "sw-fmtbar" in _classes(bar.bar)  # object name ``"sw-fmtbar"``
    assert bar.bar.property("role") == "toolbar"  # contextToolbar
    assert bar.bar.accessibleName() == "Text formatting"
    assert bar.bar.isVisible() is False  # contextToolbar ``display:none``
    lay = bar.bar.layout()
    assert lay is not None
    m = lay.contentsMargins()
    assert (m.left(), m.top(), m.right(), m.bottom()) == (3, 3, 3, 3)  # reference padding:3px
    assert lay.spacing() == 1  # reference ``gap:1px``
    assert bar.bar.styleSheet() == ""  # the sheet is gone
    assert "sw-fmtbar-font" in _classes(bar.buttons["font"])  # styling
    assert "sw-fmtbar-caret" in _classes(bar.buttons["font"].findChildren(QLabel)[-1])  
    assert all("sep" in _classes(s) for s in bar.separators)


def test_the_default_button_order_matches_the_expected_dispatch() -> None:
    """Every item in config order."""
    bar, _ = _open()
    assert _faces(bar) == [
        "Font",  # buildFont
        "sep",  
        "Shrink font",  
        "Font size",  
        "Grow font",  
        "sep",
        "Bold (Ctrl+B)",  
        "Italic (Ctrl+I)",  
        "Underline (Ctrl+U)",  
        "Strikethrough",  
        "sep",
        "Font colour",  
        "Text highlight colour",  
        "sep",
        "Clear all formatting",  
    ]
    assert sorted(bar.buttons) == [
        "bold",
        "clearFormat",
        "color",
        "font",
        "font_size",
        "highlight",
        "italic",
        "strikethrough",
        "underline",
    ]
    assert len(bar.separators) == 4  # the default set has four ``"|"``
    assert bar.buttons["font"].text() == ""  # the face is its label row
    assert _face_label(bar.buttons["font"]).text() == "Font"
    assert bar.buttons["font_size"].text() == ""  # refilled on every show


def test_the_separator_frames_carry_the_expected_sep_rule() -> None:
    """The separator frames carry the expected separator rule."""
    bar, _ = _open()
    assert len(bar.separators) == 4
    for s in bar.separators:
        assert isinstance(s, QFrame)
        assert "sep" in _classes(s)
        assert (s.width(), s.height()) == (1, 18)  # reference ``width:1px;height:18px``
        assert s.autoFillBackground() is True  # reference ``background:#e1dfdd``
        assert _hex(s, QPalette.ColorRole.Window) == "#d4d4d8"


def test_no_widget_in_the_bar_takes_focus() -> None:
    """The bar never steals the selection (DEV 5)."""
    bar, _ = _open()
    assert bar.bar.focusPolicy() == Qt.FocusPolicy.NoFocus  # contextToolbar
    assert _children(bar), "the default bar should be built"
    for w in _children(bar):
        assert w.focusPolicy() == Qt.FocusPolicy.NoFocus  # buttons, seps, swatches


def test_a_trimmed_config_builds_only_the_requested_controls() -> None:
    """The button list drives what is built."""
    bar, _ = _open(FloatingToolbarOptions(buttons=("bold", "|", "italic")))
    assert _faces(bar) == ["Bold (Ctrl+B)", "sep", "Italic (Ctrl+I)"]
    assert sorted(bar.buttons) == ["bold", "italic"]
    assert len(bar.separators) == 1


# --- the ContextToolbar contract ----------------------------------


def test_the_context_toolbar_contract_is_text_format_at_priority_20() -> None:
    """Id + priority registration."""
    bar, _ = _open()
    assert bar.id == "text-format"  
    assert bar.priority == 20  
    assert bar.priority == BUILTIN_CONTEXT_TOOLBAR_PRIORITIES["text-format"]
    for name in ("resolve", "show", "hide", "destroy"):
        assert callable(getattr(bar, name))


def test_resolve_follows_the_enabled_caret_and_range_guards() -> None:
    """Resolve runs only when enabled and either a caret or a range is active."""
    ranged, _ = _open()
    assert ranged.resolve() is RECT  # a range resolves to the anchor
    no_range, _ = _open(has_range=False)
    assert no_range.resolve() is None  # bare caret, onCaret unset
    caret, _ = _open(FloatingToolbarOptions(on_caret=True), has_range=False)
    assert caret.resolve() is RECT  # ``onCaret`` unlocks the caret case
    off, _ = _open(FloatingToolbarOptions(enabled=False))
    assert off.resolve() is None  # disabled config never shows
    no_anchor, _ = _open(anchor=None)
    assert no_anchor.resolve() is None  # the host reports no geometry


def test_show_refreshes_the_faces_before_placing_the_bar() -> None:
    """Refresh FIRST, then ``fb.place``."""
    bar, _ = _open(
        fmt=lambda: _format(bold=True, underline=True, font_family="Arial", font_size_px=16.0)
    )
    bar.show(RECT, VIEW)
    assert bar.fb.visible() is True  # contextToolbar
    assert bar.bar.isVisible() is True
    size = bar.bar.sizeHint()  # the module measures exactly this
    expected = place_selection_bar(
        RECT, BarSize(width=float(size.width()), height=float(size.height())), VIEW
    )
    assert (bar.bar.pos().x(), bar.bar.pos().y()) == (
        int(expected.left),
        int(expected.top),
    )
    # The refreshers ran before placing:
    assert "active" in _classes(bar.buttons["bold"])  
    assert bar.buttons["bold"].property("aria-pressed") == "true"  
    assert "active" in _classes(bar.buttons["underline"])
    assert "active" not in _classes(bar.buttons["italic"])
    assert _face_label(bar.buttons["font"]).text() == "Arial"  
    assert bar.buttons["font_size"].text() == "12"  # 16 px -> 12 pt


def test_hide_is_idempotent_and_destroy_takes_the_bar_down() -> None:
    """The ``shown`` guard and ``el.remove``."""
    bar, _ = _open()
    bar.show(RECT, VIEW)
    assert bar.fb.visible() is True
    bar.hide()  
    assert bar.fb.visible() is False
    assert bar.bar.isVisible() is False
    bar.hide()  # - hiding a hidden bar is a no-op
    assert bar.fb.visible() is False
    bar.destroy()  
    assert bar.fb.visible() is False
    assert bar.bar.isVisible() is False
    # deletion waits for an event loop no test spins.
    assert shiboken6.isValid(bar.bar) is True
    bar.destroy()  # still safe
    assert shiboken6.isValid(bar.bar) is True


# --- font control -------------------------------------------------


def test_the_font_menu_ticks_the_current_face_and_applies_the_pick(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The picker, its ``✓`` tick, its action."""
    opened = _record_menus(monkeypatch)
    bar, calls = _open(fmt=lambda: _format(font_family="COURIER NEW"))
    bar.buttons["font"].click()
    assert len(opened) == 1
    x, y, entries = opened[0]
    b = bar.buttons["font"]
    left = b.mapToGlobal(QPoint(0, 0))  # ``r.left`` / ``r.bottom + 2``
    bottom = b.mapToGlobal(QPoint(0, b.height()))
    assert (x, y) == (left.x(), bottom.y() + 2)
    assert [e.label for e in entries] == ["Arial", "Courier New Mono", "Verdana"]  
    assert [e.shortcut for e in entries] == [None, "✓", None]  # (case-insensitive)
    entries[2].on_click()
    assert calls == [("family", "Verdana"), ("focus",)]  # + act


def test_the_font_face_label_tracks_the_live_format() -> None:
    """Label match, family fallback, placeholder."""
    holder: dict[str, CurrentFormat] = {"f": _format()}
    bar, _ = _open(fmt=lambda: holder["f"])
    bar.show(RECT, VIEW)
    assert _face_label(bar.buttons["font"]).text() == "Font"  # unset → placeholder
    holder["f"] = _format(font_family="Courier New")
    bar.show(RECT, VIEW)
    assert _face_label(bar.buttons["font"]).text() == "Courier New Mono"  # match.label
    holder["f"] = _format(font_family="Comic Sans MS")
    bar.show(RECT, VIEW)
    assert _face_label(bar.buttons["font"]).text() == "Comic Sans MS"  # no match → family


def test_the_font_menu_opens_through_the_shared_context_menu() -> None:
    """The real, non-blocking shared popup."""
    bar, _ = _open()
    bar.buttons["font"].click()
    menus = [
        w for w in QApplication.topLevelWidgets() if isinstance(w, QMenu) and w.isVisible()
    ]
    assert menus, "the shared context menu should be open"
    assert has_open_surface() is False  # a popup is not a managed surface
    menus[0].close()
    assert menus[0].isVisible() is False


# --- size control -------------------------------------------------


def test_the_size_buttons_step_a_point_and_default_to_eleven() -> None:
    """``curPt ± 1`` around the live size."""
    bar, calls = _open(fmt=lambda: _format(font_size_px=16.0))  # 16 px -> 12 pt = 12
    _by_tip(bar, "Shrink font").click()
    assert calls[-2:] == [("size", 11), ("focus",)]  
    _by_tip(bar, "Grow font").click()
    assert calls[-2:] == [("size", 13), ("focus",)]  

    default, default_calls = _open(fmt=lambda: _format(font_size_px=None))
    _by_tip(default, "Shrink font").click()  # - no size → 11
    assert default_calls[-2:] == [("size", 10), ("focus",)]
    _by_tip(default, "Grow font").click()
    assert default_calls[-2:] == [("size", 12), ("focus",)]


def test_the_size_menu_lists_the_expected_presets_and_applies_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One entry per preset, applied as pt."""
    opened = _record_menus(monkeypatch)
    bar, calls = _open()
    bar.buttons["font_size"].click()
    assert len(opened) == 1
    entries = opened[0][2]
    assert [e.label for e in entries] == [str(p) for p in SIZE_PRESETS]
    entries[5].on_click()  # "14"
    assert calls == [("size", 14), ("focus",)]  


def test_the_size_readout_is_points_or_blank() -> None:
    """The size readout is points or blank."""
    holder: dict[str, CurrentFormat] = {"f": _format(font_size_px=None)}
    bar, _ = _open(fmt=lambda: holder["f"])
    bar.show(RECT, VIEW)
    assert bar.buttons["font_size"].text() == ""  # None → blank
    holder["f"] = _format(font_size_px=16.0)
    bar.show(RECT, VIEW)
    assert bar.buttons["font_size"].text() == "12"  # integral, no ``.0``
    holder["f"] = _format(font_size_px=11.5)
    bar.show(RECT, VIEW)
    assert bar.buttons["font_size"].text() == "8.625"  # 8.625 keeps its fraction


# --- the four toggles ----------------------------------------------


def test_the_four_toggle_faces_apply_their_key_and_refresh_on_show() -> None:
    """Glyphs, actions, pressed state on show."""
    bar, calls = _open(fmt=lambda: _format(bold=True, underline=True))
    specs = (
        ("bold", "B", "Bold (Ctrl+B)"),
        ("italic", "I", "Italic (Ctrl+I)"),
        ("underline", "U", "Underline (Ctrl+U)"),
        ("strikethrough", "S", "Strikethrough"),
    )
    for key, glyph, tip in specs:
        b = bar.buttons[key]
        assert b.text() == glyph  
        assert b.toolTip() == tip  # titles
        assert b.property("aria-pressed") == "false"  # seed
        b.click()
        assert calls[-2:] == [("toggle", key), ("focus",)]  # + act
        # / - pressed state is refreshed on ``show``, not on click:
        assert "active" not in _classes(b)
    bar.show(RECT, VIEW)
    assert "active" in _classes(bar.buttons["bold"])  
    assert bar.buttons["bold"].property("aria-pressed") == "true"  
    assert "active" in _classes(bar.buttons["underline"])
    assert "active" not in _classes(bar.buttons["italic"])
    assert "active" not in _classes(bar.buttons["strikethrough"])
    assert bar.buttons["italic"].property("aria-pressed") == "false"


# --- colour + highlight + clear ------------------------------------


def test_the_colour_face_applies_a_pick_and_keeps_the_underline_in_sync() -> None:
    """The colour face."""
    bar, calls = _open()
    b = bar.buttons["color"]
    assert isinstance(b, ColorButton)
    assert b.text() == "A"  
    assert b.toolTip() == "Font colour"  
    assert "sw-fmtbar-color" in _classes(b)  
    assert b.value() == "#e00000"  # ``lastColor``
    assert b.font().underline() is True  # underlined
    assert b.font().bold() is True  # bold
    b.set_value("#00ff00")  # the picker seam, never QColorDialog
    assert calls == [("color", "#00ff00"), ("focus",)]  # + act
    # The inactive ``border-bottom: 3px solid <value>`` is now the A's
    # own font underline; only the ColorButton's swatch sheet survives.
    assert b.font().underline() is True
    assert "border-bottom" not in b.styleSheet()
    assert b.palette().button().color().name() == "#00ff00"  # the swatch (DEV 2)


def test_the_highlight_menu_lists_the_palette_then_no_colour(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Palette, separator, No colour."""
    opened = _record_menus(monkeypatch)
    bar, calls = _open(fmt=lambda: _format(highlight=True))
    bar.buttons["highlight"].click()
    assert len(opened) == 1
    entries = opened[0][2]
    assert [e.label for e in entries[:5]] == [label for label, _ in HIGHLIGHT_COLORS]  
    # each row carries its swatch.
    for e, (_label, value) in zip(entries[:5], HIGHLIGHT_COLORS, strict=True):
        assert e.icon is not None and e.icon.startswith("<svg") and value in e.icon
    assert isinstance(entries[5], MenuSeparator)  # ``{ kind: "sep" }``
    assert entries[6].label == "No colour"  
    entries[1].on_click()
    assert calls[-2:] == [("highlight", "#00ff00"), ("focus",)]  
    entries[6].on_click()
    assert calls[-2:] == [("clear_highlight",), ("focus",)]  
    bar.show(RECT, VIEW)
    assert "active" in _classes(bar.buttons["highlight"])  
    assert bar.buttons["highlight"].property("aria-pressed") == "true"


def test_the_clear_button_calls_clear_formatting_and_returns_focus() -> None:
    """The ⌫ face."""
    bar, calls = _open()
    b = bar.buttons["clearFormat"]
    assert b.text() == "⌫"
    assert b.toolTip() == "Clear all formatting"
    b.click()
    assert calls == [("clear",), ("focus",)]


# --- custom buttons ------------------------------------------------


def test_a_custom_button_runs_the_host_callback_without_refocusing() -> None:
    """Custom clicks skip ``deps.focus`` ."""
    spec = FloatingToolbarButtonSpec(
        id="myco.upper", label="UPPER", tooltip="Upper it", on_click=lambda: None
    )
    bar, calls = _open(FloatingToolbarOptions(buttons=(spec,)))
    b = bar.buttons["myco.upper"]
    assert b.toolTip() == "Upper it"  # tooltip, then label, then id
    assert b.text() == "UPPER"  
    assert b.property("aria-pressed") is None  # not a toggle ( plain button)
    b.click()
    assert calls == [("custom", "myco.upper")]  # - no ("focus",) entry
    assert "sw-fmtbar-custom" in _classes(b)  

    # label/tooltip omitted → the id is the label and the face.
    bare = FloatingToolbarButtonSpec(id="myco.macro", on_click=lambda: None)
    bare_bar, bare_calls = _open(FloatingToolbarOptions(buttons=(bare,)))
    bare_b = bare_bar.buttons["myco.macro"]
    assert bare_b.toolTip() == "myco.macro"
    assert bare_b.text() == "myco.macro"
    bare_b.click()
    assert bare_calls == [("custom", "myco.macro")]

    # An icon keeps its markup on the button beside the text face.
    icon_spec = FloatingToolbarButtonSpec(
        id="myco.icon", label="Macro", icon='<svg width="16"></svg>', on_click=lambda: None
    )
    icon_bar, _ = _open(FloatingToolbarOptions(buttons=(icon_spec,)))
    icon_b = icon_bar.buttons["myco.icon"]
    assert icon_b.property("sw_icon") == '<svg width="16"></svg>'  
    assert icon_b.text() == "Macro"


def test_a_custom_button_with_a_predicate_is_seeded_and_refreshed() -> None:
    """``spec.active`` drives pressed state."""
    spec = FloatingToolbarButtonSpec(
        id="myco.track", label="Track", on_click=lambda: None, active=lambda f: f.superscript
    )
    bar, _ = _open(FloatingToolbarOptions(buttons=(spec,)), fmt=lambda: _format(superscript=True))
    b = bar.buttons["myco.track"]
    assert b.property("aria-pressed") == "false"  # seed
    assert "active" not in _classes(b)
    bar.show(RECT, VIEW)  # refreshers run on show
    assert "active" in _classes(b)
    assert b.property("aria-pressed") == "true"


def test_an_unknown_button_warns_and_builds_nothing() -> None:
    """An unknown button warns and builds nothing."""
    with pytest.warns(UserWarning, match=r"unknown floating toolbar button: nope"):
        bar, _ = _open(FloatingToolbarOptions(buttons=("nope",)))  # type: ignore[arg-type]
    assert dict(bar.buttons) == {}
    assert bar.separators == ()
    assert _children(bar) == []
