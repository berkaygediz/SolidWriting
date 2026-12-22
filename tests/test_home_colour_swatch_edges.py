# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Highlight and font-colour edges end to end.

The paths are apply, paint, persist and reload, plus empty-selection
defaults, multi-paragraph ranges, dark-theme swatches and clearing back
to default.

Audit results pinned here:"""

from __future__ import annotations

import json
from typing import Any

from e2e_helpers import (
    build as build,  # the shared mount fixture (re-export)
)
from e2e_helpers import (
    doc_of,
    place_caret,
    press_caret,
    type_chars,
)
from PySide6.QtWidgets import QAbstractButton, QApplication

from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import Document
from solidwriting.model.persist_serialize import from_json, to_json
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.record_ctx import RecordingPaintSurface
from solidwriting.ui.renderer import PaintInputs, paint_page
from solidwriting.ui.ribbon_commands import _ColourBar, _SwatchButton

HIGHLIGHT = "#ffeb3b"  
FONT_COLOUR = "#e00000"  
AUTOMATIC_INK = "#202124"  # - ``Automatic`` clears to the default ink
DARK_POP_BG = "#1e1f22"  # - ``:root[data-theme="dark"].sw-pop``

FIRST = "first paragraph text"
SECOND = "second paragraph text"


# --- helpers ----------------------------------------------------------------


def _node(editor: Any, title_prefix: str) -> Any:
    """Return the first ribbon item whose title starts with the prefix."""
    editor.ribbon.button("home").click()
    QApplication.processEvents()
    return next(
        n
        for n in editor._ribbon_ctl.items_by_id.values()
        if (n.title or "").startswith(title_prefix)
    )


def _buttons(node: Any) -> list[QAbstractButton]:
    """The split button's two halves (face + ``- choose colour`` caret).

``_make_button`` builds ``QToolButton``s, so the search is on the base
    class; the face carries the plain title, the caret the ``- choose colour``
suffix (ribbon_commands.py )."""
    return node.widget.findChildren(QAbstractButton)


def _face_click(editor: Any, title_prefix: str) -> Any:
    """Click the split's ICON half - applies the remembered colour."""
    node = _node(editor, title_prefix)
    face = next(b for b in _buttons(node) if b.toolTip() == title_prefix)
    face.click()
    QApplication.processEvents()
    return node


def _visible_popover() -> Any | None:
    """The on-screen palette (``_Popover`` is NOT a managed surface)."""
    for top in reversed(QApplication.topLevelWidgets()):
        if type(top).__name__ == "_Popover" and top.isVisible():
            return top
    return None


def _open_palette(editor: Any, title_prefix: str) -> Any:
    """Open the colour palette popover and return it."""
    node = _node(editor, title_prefix)
    caret = next(b for b in _buttons(node) if "choose colour" in (b.toolTip() or ""))
    caret.click()
    QApplication.processEvents()
    pop = _visible_popover()
    assert pop is not None, f"the {title_prefix!r} caret opened no palette"
    return pop


def _row(pop: Any, label: str) -> QAbstractButton:
    """The palette row with exactly ``label`` (the clear action rows)."""
    for button in pop.findChildren(QAbstractButton):
        if button.text().strip() == label:
            return button
    labels = [b.text().strip() for b in pop.findChildren(QAbstractButton) if b.text().strip()]
    raise AssertionError(f"no {label!r} row in the palette: {labels}")


def _bars(node: Any) -> list[Any]:
    """The 18×3 colour bars painted inside each split colour button."""
    return [*node.widget.findChildren(_SwatchButton), *node.widget.findChildren(_ColourBar)]


def _select_both(editor: Any) -> None:
    """A range from the start of ``p0`` to offset 3 of ``p1``."""
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=0),
            focus=DocPosition(block_id="p1", offset=3),
        )
    )


def _highlights(doc: Document) -> dict[str, list[Any]]:
    """``block id → [run highlight_color, …]`` over the whole document."""
    return {b.id: [r.style.highlight_color for r in b.runs] for b in doc.blocks}


def _highlight_fills(doc: Document) -> list[tuple[float, float, float, float]]:
    """Every ``fill_rect`` painted right after the fill colour becomes #ffeb3b."""
    tree = create_layout_engine().layout(doc)
    ctx = RecordingPaintSurface()
    paint_page(ctx, tree.pages[0], PaintInputs(scale=1.0))
    ops = ctx.ops
    rects: list[tuple[float, float, float, float]] = []
    for index, op in enumerate(ops):
        if op[0] == "set" and op[1] == "fill_style" and op[2] == HIGHLIGHT:
            nxt = ops[index + 1]
            assert nxt[0] == "call" and nxt[1] == "fill_rect", nxt
            rects.append(tuple(nxt[2:6]))
    return rects


# --- tests ------------------------------------------------------------------


def test_a_highlight_applied_across_two_paragraphs_paints_both_of_them(
    build: Any,
) -> None:
    """Multi-paragraph apply → paint (the brief's ``apply → paint`` seam).

    The selection spans ``p0`` fully and only the first 3 characters of
    ``p1``: every covered run is coloured and no other one, and the page
    paints one highlight rect PER paragraph at two distinct y positions."""
    editor = build(doc=doc_of(FIRST, SECOND))
    press_caret(editor)
    _select_both(editor)
    _face_click(editor, "Text highlight colour")

    got = _highlights(editor.runtime.doc)
    assert got["p0"] == [HIGHLIGHT], got["p0"]  # the whole first paragraph
    assert got["p1"][0] == HIGHLIGHT, got["p1"]  # …the selected head of p1
    assert got["p1"][1] is None, got["p1"]  # …and NOT its unselected tail

    rects = _highlight_fills(editor.runtime.doc)
    assert len(rects) >= 2, rects
    rows = {round(rect[1], 1) for rect in rects}
    assert len(rows) >= 2, f"both paragraphs painted on one y: {rects}"
    editor.destroy()
    editor.window.hide()


def test_a_colour_pick_at_a_collapsed_caret_stages_the_next_typed_text(
    build: Any,
) -> None:
    """Empty selection = default for the NEXT typing (brief's first edge).

A collapsed caret cannot colour a range, so ``set_char_style`` stages
``pending_style`` (main_window.py ); the run typed afterwards
    inherits it while the untouched text keeps its own colour."""
    editor = build(doc=doc_of("hello world"))
    press_caret(editor)
    place_caret(editor, "p0", 0)

    _face_click(editor, "Font colour")
    assert editor.runtime.pending_style == {"color": FONT_COLOUR}

    type_chars(editor, "XY")
    runs = editor.runtime.doc.blocks[0].runs
    assert [(r.text, r.style.color) for r in runs] == [
        ("XY", FONT_COLOUR),
        ("hello world", "#000"),
    ]
    editor.destroy()
    editor.window.hide()


def test_the_automatic_clear_row_returns_font_colour_to_the_default_ink(
    build: Any,
) -> None:
    """The row runs ``on_clear`` (``_set_char_style({"color": "#202124"})`` -
ribbon_commands.py ), closes its popover, and the staged default is
    what the next typed characters paint with."""
    editor = build(doc=doc_of("hello world"))
    press_caret(editor)
    place_caret(editor, "p0", 0)

    pop = _open_palette(editor, "Font colour")
    _row(pop, "Automatic").click()
    QApplication.processEvents()

    assert editor.runtime.pending_style == {"color": AUTOMATIC_INK}
    assert _visible_popover() is None, "the clear row left the palette open"

    type_chars(editor, "ZZ")
    runs = editor.runtime.doc.blocks[0].runs
    assert [(r.text, r.style.color) for r in runs] == [
        ("ZZ", AUTOMATIC_INK),
        ("hello world", "#000"),
    ]
    editor.destroy()
    editor.window.hide()


def test_the_no_color_clear_row_strips_the_highlight(build: Any) -> None:
    """``on_clear`` is ``_set_char_style({"highlight_color": None})``
(ribbon_commands.py ), so BOTH paragraphs lose the band - including
    the partially selected ``p1``."""
    editor = build(doc=doc_of(FIRST, SECOND))
    press_caret(editor)
    _select_both(editor)
    _face_click(editor, "Text highlight colour")
    assert _highlights(editor.runtime.doc)["p0"] == [HIGHLIGHT]

    pop = _open_palette(editor, "Text highlight colour")
    _row(pop, "No Color").click()
    QApplication.processEvents()

    got = _highlights(editor.runtime.doc)
    assert got["p0"] == [None], got["p0"]
    # p1's two runs (coloured head + plain tail) coalesce once both carry the
    # same style again - the text itself must be untouched.
    assert got["p1"] == [None], got["p1"]
    assert "".join(r.text for r in editor.runtime.doc.blocks[1].runs) == SECOND
    assert _highlight_fills(editor.runtime.doc) == [], "the cleared band still paints"
    editor.destroy()
    editor.window.hide()


def test_a_highlight_survives_a_serialize_reload_round_trip(build: Any) -> None:
    """Persist → reload: the run styles are on the wire and paint again."""
    editor = build(doc=doc_of(FIRST, SECOND))
    press_caret(editor)
    _select_both(editor)
    _face_click(editor, "Text highlight colour")

    wire = json.loads(json.dumps(to_json(editor.runtime.doc)))
    back = from_json(wire).doc
    assert _highlights(back)["p0"] == [HIGHLIGHT], "the colour fell off the wire"
    assert back == from_json(json.loads(json.dumps(to_json(back)))).doc, (
        "serialize → reload is not stable for the highlighted document"
    )
    rects = _highlight_fills(back)
    assert len(rects) >= 2, f"the reloaded page painted no highlight: {rects}"
    editor.destroy()
    editor.window.hide()


def test_the_swatch_bars_and_palette_keep_the_expected_colours_in_the_dark_theme(
    build: Any,
) -> None:
    """Dark-theme swatch display (the brief's explicit edge)."""
    for theme, expected in (("dark", DARK_POP_BG), ("light", "#f7f7f5")):
        editor = build(doc=doc_of("hello world"), theme_name=theme)
        press_caret(editor)

        highlight_bar = _bars(_node(editor, "Text highlight colour"))
        colour_bar = _bars(_node(editor, "Font colour"))
        assert [b._fill.name() for b in highlight_bar] == [HIGHLIGHT], highlight_bar
        assert [b._fill.name() for b in colour_bar] == [FONT_COLOUR], colour_bar

        pop = _open_palette(editor, "Font colour")
        painted = pop.grab().toImage().pixelColor(4, 4).name()
        assert painted == expected, f"{theme}: the palette panel is {painted}"
        # the palette cells are data, not chrome: the hex must survive theming
        cells = [b for b in pop.findChildren(QAbstractButton) if not b.text().strip()]
        assert cells, "the palette offered no swatch cells"
        assert cells[0].toolTip() == cells[0].grab().toImage().pixelColor(2, 2).name()

        editor._ribbon_ctl.close_pop()
        QApplication.processEvents()
        assert _visible_popover() is None
        editor.destroy()
        editor.window.hide()
