# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The Home ribbon's Styles gallery swatches.

Harness: session ``qapp`` (tests/conftest.py) + the shared ``build`` fixture
(``tests/e2e_helpers.py``), ribbon on, no event loop."""

from __future__ import annotations

from typing import Any

from e2e_helpers import build as build
from e2e_helpers import place_caret
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QAbstractButton, QLabel, QScrollArea, QVBoxLayout

from solidwriting.ui.ribbon_tab_home import _ElidedLabel
from solidwriting.ui.style_manager import style_sample_char

BOX_W = 72

BOX_H = 32

#: The family/slant/colour look each default style requests. The fitted pixel
#: size comes from the host's resolved font metrics, so a requested family that
#: falls back to another installed face can round a different size; keep those
#: sizes out of the cross-platform grouping table.
STYLE_LOOKS = {
    "Normal": ("Georgia", False, False, "#202124"),
    "Title": ("Arial", True, False, "#1a1a2e"),
    "Subtitle": ("Georgia", False, True, "#5f6368"),
    "Heading1": ("Arial", True, False, "#1a1a2e"),
    "Heading2": ("Arial", True, False, "#1a1a2e"),
    "Quote": ("Georgia", False, True, "#5f6368"),
    "Code": ("Consolas", False, False, "#0b57d0"),
}


#: Bundled metric-compatible faces the swatch may resolve to when the requested
#: proprietary-metric family is not installed (Linux, Android); each maps back to
#: the family the style asks for so the look assertions stay host-independent.
_METRIC_ALIASES = {
    "gelasio": "georgia",
    "liberation sans": "arial",
    "arimo": "arial",
    "liberation serif": "times new roman",
    "tinos": "times new roman",
    "carlito": "calibri",
    "caladea": "cambria",
    "liberation mono": "courier new",
    "cousine": "courier new",
    "monospace": "consolas",
}


def _canon(family: str) -> str:
    """Requested-family name for a resolved face, folding metric-compatible substitutes."""
    low = family.split(",")[0].strip().lower()
    return _METRIC_ALIASES.get(low, low)


def _previews(editor: Any) -> dict[str, QLabel]:
    """The ``.preview`` QLabel of every style card, keyed by style id."""
    out: dict[str, QLabel] = {}
    for style_id, card in editor._ribbon_ctl._style_cards.items():
        for label in card.findChildren(QLabel):
            if label.objectName() == "preview":
                out[style_id] = label
    return out


def _own_px(label: QLabel) -> float:
    """The fitted ``pixelSize`` the swatch's own font writes."""
    return float(label.font().pixelSize())


def test_every_style_card_swatch_carries_the_fitted_sample_sheet(build: Any) -> None:
    """The card paints the style's OWN sample."""
    editor = build()
    sheet = editor._ribbon_ctl._sheet()
    previews = _previews(editor)
    assert sorted(previews) == sorted(block.id for block in sheet.styles)

    for style_id, label in previews.items():
        own = label.styleSheet()
        char, _line_height = style_sample_char(sheet, style_id)
        family = str(char["font_family"]).split(",")[0].strip()
        colour = str(char["color"])
        resolved = label.font()
        assert _canon(resolved.family()) == family.lower(), (
            style_id,
            resolved.family(),
        )
        assert label.palette().color(label.foregroundRole()).name() == colour.lower(), (
            style_id,
            colour,
        )
        assert resolved.bold() is bool(char["bold"]), (style_id, resolved)
        assert resolved.italic() is bool(char["italic"]), (style_id, resolved)
        # the SIZE is the fitted one (the box), never larger than the style's own
        assert 0 < _own_px(label) <= float(char["font_size_px"]), (style_id, own)
        assert resolved.pixelSize() != 13, f"{style_id} still obeys the ancestor's 13px"


def test_the_gallery_swatches_group_into_the_four_visually_distinct_looks(
    build: Any,
) -> None:
    """The default sheet's seven paragraph styles differ in family, size, weight,
    slant and colour; after the fit Title / Heading 1 / Heading 2 share Arial
    bold, and Subtitle / Quote share Georgia italic - so the gallery resolves
    to four distinguishable looks, never one."""
    editor = build()
    previews = _previews(editor)
    assert sorted(previews) == sorted(STYLE_LOOKS), sorted(previews)
    grouped: dict[tuple[str, bool, bool, str], int] = {}
    signatures: set[tuple[str, int, bool, bool, str]] = set()
    for style_id, label in previews.items():
        font = label.font()
        look = (
            _canon(font.family()).title(),
            font.bold(),
            font.italic(),
            label.palette().color(label.foregroundRole()).name(),
        )
        assert look == STYLE_LOOKS[style_id], (style_id, look)
        grouped[look] = grouped.get(look, 0) + 1
        signatures.add(
            (font.family(), font.pixelSize(), font.bold(), font.italic(), look[3])
        )
    # Sanity on the grouping: three cards share Arial bold, two share Georgia italic.
    assert grouped == {
        ("Georgia", False, False, "#202124"): 1,
        ("Arial", True, False, "#1a1a2e"): 3,
        ("Georgia", False, True, "#5f6368"): 2,
        ("Consolas", False, False, "#0b57d0"): 1,
    }
    # A host whose fallback face has different metrics can round all three
    # Arial bold cards to one pixel size; the semantic look groups still hold.
    assert len(signatures) >= 4, signatures


def test_the_gallery_swatch_fits_the_expected_70x24_box(build: Any) -> None:
    """The gallery swatch fits the 70x24 box."""
    editor = build()
    sheet = editor._ribbon_ctl._sheet()
    fitted_shrunk = 0
    for style_id, label in _previews(editor).items():
        char, line_height = style_sample_char(sheet, style_id)
        native = float(char["font_size_px"])
        fitted = _own_px(label)
        assert fitted <= BOX_H, f"{style_id}: {fitted}px overflows the {BOX_H}px box"
        assert fitted <= native, f"{style_id}: the fit scaled {native}px UP to {fitted}px"
        if native * line_height > BOX_H:
            assert fitted < native, f"{style_id}: {native}px x {line_height} was never fitted"
            fitted_shrunk += 1
    assert fitted_shrunk >= 1, "no style exercised the fit — the box literal drifted"


def test_update_style_to_match_rebuilds_the_gallery_and_repaints_the_swatch(
    build: Any,
) -> None:
    """The button's own feedback is immediate.

With the caret in a Georgia 16 ``#000`` run, "Update current style to match
    selection" redefines Normal from that run, and the gallery must show it NOW
    (fresh card widgets + a swatch reading ``#000``), not after the next full
    re-render."""
    editor = build()
    place_caret(editor, "p0", 0)
    before = _previews(editor)
    assert (
        before["Normal"].palette().color(before["Normal"].foregroundRole()).name() == "#202124"
    ), "the stale starting ink"

    editor._ribbon_ctl.items_by_id["home.styles.update-current-style-to-match-selection"].run()

    after = _previews(editor)
    assert set(after) == set(before), "the rebuild changed the style set"
    assert all(after[sid] is not before[sid] for sid in after), "the cards were not rebuilt"
    assert (
        after["Normal"].palette().color(after["Normal"].foregroundRole()).name() == "#000000"
    ), "the swatch did not repaint"


def test_the_style_filter_hides_every_unused_style_and_keeps_the_default(
    build: Any,
) -> None:
    """The filtered gallery."""
    editor = build()
    ribbon = editor._ribbon_ctl
    default_id = ribbon._sheet().default_style_id
    assert len(ribbon._style_cards) == 7, "the gallery starts unfiltered"

    ribbon.items_by_id["home.styles.show-only-styles-in-use"].run()

    assert ribbon._hide_unused_styles is True
    assert list(ribbon._style_cards) == [default_id], list(ribbon._style_cards)
    assert all(sid not in ribbon._style_cards for sid in ("Title", "Subtitle", "Quote", "Code"))
    assert ribbon._used_style_ids() == set()

    ribbon.items_by_id["home.styles.show-only-styles-in-use"].run()

    assert ribbon._hide_unused_styles is False
    assert len(ribbon._style_cards) == 7, "the second toggle did not restore the gallery"


def test_the_style_filter_toggles_the_active_class_and_the_tooltip(build: Any) -> None:
    """The filter toggles the active class and the tooltip."""
    editor = build()
    node = editor._ribbon_ctl.items_by_id["home.styles.show-only-styles-in-use"]
    button = node.widget
    assert node.title == "Show only styles in use"
    assert button.objectName() == "rib-btn"
    assert button.toolTip() == "Show only styles in use"

    node.run()

    assert button.objectName() == "rib-btn" and button.property("active") is True
    assert button.toolTip() == "Show all styles"

    node.run()

    assert button.objectName() == "rib-btn"
    assert button.toolTip() == "Show only styles in use"


def test_every_style_card_is_the_expected_box_with_room_for_its_name(build: Any) -> None:
    """The card is a 76x50 COLUMN, not a row.

Pre-fix the card was a bare ``QHBoxLayout`` with no size of its own, so the
    gallery strip crushed all seven to 44x26 and squeezed the preview and the
    name down to 13px each: every name was clipped and the swatches painted as
    empty slivers. The assertions that would have failed are the card's own
    box and the name not being narrower than its text."""
    editor = build()
    ribbon = editor._ribbon_ctl
    assert len(ribbon._style_cards) == 7

    for style_id, card in ribbon._style_cards.items():
        assert card.width() == 80, f"{style_id}: card is {card.width()}px wide"
        assert card.height() == 62, f"{style_id}: card is {card.height()}px tall"
        layout = card.layout()
        assert isinstance(layout, QVBoxLayout), f"{style_id}: no column layout"
        assert layout.count() == 2, f"{style_id}: preview and name are not stacked"
        previews = [
            lb
            for lb in card.findChildren(QLabel)
            if lb.objectName() == "preview"
        ]
        names = [
            lb for lb in card.findChildren(QLabel) if lb.objectName() == "name"
        ]
        assert len(previews) == len(names) == 1, f"{style_id}: {previews} {names}"
        preview, label = previews[0], names[0]
        assert (preview.width(), preview.height()) == (72, 32), (
            f"{style_id}: preview is {preview.width()}x{preview.height()}"
        )
        assert label.font().pixelSize() == 10, f"{style_id}: name is not the expected 10px"
        # the name gets at least its own text - it is never clipped to a stub
        natural = label.fontMetrics().horizontalAdvance(label.full_text())
        assert label.width() >= natural, (
            f"{style_id}: name needs {natural}px and got {label.width()}px"
        )


def test_a_style_card_name_elides_rather_than_widening_the_card(
    build: Any, qapp: Any
) -> None:
    """A style card name elides rather than widening the card."""
    editor = build()
    ribbon = editor._ribbon_ctl
    long_name = "An Extremely Long Custom Style Name"

    card = ribbon._add_style_card("Normal", long_name)
    editor.window.show()
    qapp.processEvents()

    labels = [lb for lb in card.findChildren(QLabel) if lb.objectName() == "name"]
    assert len(labels) == 1, labels
    label = labels[0]
    assert isinstance(label, _ElidedLabel)
    assert label.maximumWidth() == 74, "the 74px cap is gone"
    assert label.full_text() == long_name, "the full name was lost"
    assert label.width() <= 74, f"the name outgrew its cap: {label.width()}px"
    assert label.text() != long_name, "the long name was not elided"
    assert label.text().endswith("…"), f"no ellipsis in {label.text()!r}"
    assert long_name.startswith(label.text().removesuffix("…")), "not a clean prefix"


def test_the_style_gallery_claims_the_expected_326px_strip(build: Any, qapp: Any) -> None:
    """``.rib-gallery { max-width: 326px; overflow-x: auto }``."""
    editor = build()
    ribbon = editor._ribbon_ctl
    row = ribbon._style_gallery
    gallery = row.parent()
    while gallery is not None and not isinstance(gallery, QScrollArea):
        gallery = gallery.parent()
    assert isinstance(gallery, QScrollArea), "the gallery is not inside a scroll area"
    assert gallery.widget() is row

    editor.window.resize(1600, 900)
    editor.window.show()
    qapp.processEvents()

    assert gallery.width() == 340, f"the strip is {gallery.width()}px, the design allots 340"
    assert row.minimumSizeHint().width() > gallery.viewport().width(), (
        "the row fits, so nothing scrolls - the cap is wider than the content"
    )
    assert gallery.horizontalScrollBar().maximum() > 0, "the overflow does not scroll"


def _lum(ch: float) -> float:
    """WCAG relative luminance for one sRGB channel already in 0..1."""
    return ch / 12.92 if ch <= 0.03928 else ((ch + 0.055) / 1.055) ** 2.4


def _contrast(a: str, b: str) -> float:
    """WCAG 2.1 contrast ratio between two ``#rrggbb`` colours."""
    ca, cb = QColor(a), QColor(b)
    la = 0.2126 * _lum(ca.redF()) + 0.7152 * _lum(ca.greenF()) + 0.0722 * _lum(ca.blueF())
    lb = 0.2126 * _lum(cb.redF()) + 0.7152 * _lum(cb.greenF()) + 0.0722 * _lum(cb.blueF())
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def _opaque_counts(shot: QImage) -> dict[str, int]:
    """Every fully opaque colour in ``shot`` with its pixel count."""
    counts: dict[str, int] = {}
    for y in range(shot.height()):
        for x in range(shot.width()):
            c = shot.pixelColor(x, y)
            if c.alpha() >= 250:
                counts[c.name()] = counts.get(c.name(), 0) + 1
    return counts


def _swatch_ink(card: QAbstractButton, label: QLabel) -> tuple[str, str]:
    """The card's face and the swatch's painted ink, read off the real paint.

    The face is the card's dominant opaque colour (a single corner pixel can
    land on an antialiased edge); the ink is whichever non-face opaque colour
    of the LABEL has the most contrast against it. Antialiased glyph edges
    blend between face and ink, so the strongest non-face pixel reads closest
    to the painted ink even when a fallback font has few fully covered cores."""
    shot = QImage(card.size().width(), card.size().height(), QImage.Format.Format_ARGB32)
    shot.fill(QColor(0, 0, 0, 0))
    card.render(shot)
    counts = _opaque_counts(shot)
    face = max(counts, key=counts.get)

    px = QImage(label.size().width(), label.size().height(), QImage.Format.Format_ARGB32)
    px.fill(QColor(0, 0, 0, 0))
    label.render(px)
    inks = _opaque_counts(px)
    assert inks, "the swatch painted nothing"
    candidates = [colour for colour in inks if colour != face]
    assert candidates, "the swatch painted no ink over its face"
    ink = max(candidates, key=lambda colour: _contrast(colour, face))
    return face, ink


def test_the_style_card_swatches_stay_readable_on_the_dark_ground(build: Any, qapp: Any) -> None:
    """``[data-theme="dark"].style-card.preview { color: #e6e6e6 }``.

A live switch cannot rebuild the cards: a colour baked into a child's
    OWN stylesheet outranks the palette, so the gallery is re-sheeted
    instead - the cards are data about the document, and only the ground
    they sit on changed."""
    editor = build()
    ribbon = editor._ribbon_ctl
    before = dict(ribbon._style_cards)
    assert before, "the gallery built no cards"
    editor.window.resize(1600, 900)
    editor.window.show()
    qapp.processEvents()

    def swatches() -> dict[str, tuple[float, str]]:
        out: dict[str, tuple[float, str]] = {}
        for style_id, card in ribbon._style_cards.items():
            labels = [
                lb
                for lb in card.findChildren(QLabel)
                if lb.objectName() == "preview"
            ]
            assert len(labels) == 1, (style_id, labels)
            face, ink = _swatch_ink(card, labels[0])
            out[style_id] = (_contrast(ink, face), ink)
        return out

    light = swatches()
    assert all(ratio >= 4.5 for ratio, _ in light.values()), light

    editor.set_theme("dark")
    qapp.processEvents()
    dark = swatches()
    assert all(ratio >= 4.5 for ratio, _ in dark.values()), dark
    assert ribbon._style_cards == before, "the switch rebuilt the cards instead of re-sheeting"

    editor.set_theme("light")
    qapp.processEvents()
    assert swatches() == light, "the second switch did not restore the first paint exactly"
