# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Editor panes and their drawer bodies.

Each drawer opens at its reference width, installs a layout that fills the dock,
closes from the navigator button, keeps a manual resize across close and reopen,
and picks up the dark theme. These cases show the shell
(resize the shell to 1600x900 and pump ``processEvents``) because a dock only gets its
real width from a layout pass; no event loop is started.

Harness: session ``qapp`` (conftest.py), NO event loop, no clipboard."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QLabel,
    QPushButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
)

from solidwriting.model.document import (
    BookmarkRange,
    CharStyle,
    Document,
    ImageBlock,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.position import DocPosition
from solidwriting.model.stylesheet import NamedStyle, Stylesheet, default_stylesheet
from solidwriting.ui.editor_panes import (
    OutlineEntry,
    bookmark_name_error,
    collect_entries,
    has_children,
    heading_level,
    label_level,
    outline_signature,
    section_range,
    visible_rows,
)
from solidwriting.ui.main_window import PANE_WIDTHS, ViewOptions, mount_editor

# --- suite-standard fixtures (816x1056 page, Georgia 16px) -------------------

_SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
_CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
def para_style(named_style: str | None = None) -> ParaStyle:
    """The suite's base paragraph style, optionally on a named style."""
    return ParaStyle(
        align="left",
        line_height=1.2,
        space_before_px=0,
        space_after_px=0,
        indent_first_line_px=0,
        indent_left_px=0,
        named_style=named_style,
    )


def para(block_id: str, text: str, named_style: str | None = None) -> Paragraph:
    """A single-run paragraph, optionally on a named style."""
    return Paragraph(
        id=block_id,
        revision=0,
        runs=(Run(text=text, style=_CHAR),),
        style=para_style(named_style),
    )


def doc_of(*blocks: Paragraph | ImageBlock) -> Document:
    return Document(section=_SECTION, blocks=blocks)


def outline_doc() -> Document:
    """Title / H1 / body / H2 / H2 / H1 - the shape ``collect_entries`` sees."""
    return doc_of(
        para("p0", "Title", "Title"),
        para("p1", "Chapter one", "Heading 1"),
        para("p2", "plain body"),
        para("p3", "Section a", "Heading 2"),
        para("p4", "Section b", "Heading 2"),
        para("p5", "Chapter two", "Heading 1"),
    )


@pytest.fixture()
def build(qapp: Any) -> Iterator[Callable[..., Any]]:
    """Mount real shells and tear them down (``EditorApp.destroy`` is idempotent)."""
    created: list[Any] = []

    def factory(**kwargs: Any) -> Any:
        kwargs.setdefault("view", ViewOptions(zoom=1.0))
        document = kwargs.pop("doc", None)
        if document is None:
            document = doc_of(para("p0", "hello world"))
        editor = mount_editor(document, **kwargs)
        created.append(editor)
        return editor

    yield factory
    for editor in created:
        editor.destroy()
    from solidwriting.ui.surface_manager import has_open_surface

    assert not has_open_surface(), "a test leaked an open managed surface"


# ---------------------------------------------------------------------------
# labelLevel / headingLevel
# ---------------------------------------------------------------------------


def test_label_level_parses_the_heading_number() -> None:
    r"""``/\bheading\s*([1-9])\b/i``, then Title, then bare."""
    assert label_level("Heading 3") == 3
    assert label_level("heading 9") == 9
    assert label_level("Heading3") == 3  # ``\\s*`` - no space required
    assert label_level("Title") == 0
    assert label_level(" title ") == 0
    assert label_level("Heading") == 1  # bare "Heading" still counts as level 1
    assert label_level("Normal") is None
    assert label_level(None) is None


def test_heading_level_walks_the_style_chain_to_a_heading() -> None:
    """Heading level walks the style chain to a heading."""
    sheet = default_stylesheet()
    assert heading_level("Heading1", sheet) == 1  # its name is "Heading 1"
    assert heading_level("Title", sheet) == 0
    assert heading_level("Normal", sheet) is None
    assert heading_level(None, sheet) is None
    assert heading_level("NoSuchStyle", sheet) is None

    # A custom id whose NAME is unreadable - only ``basedOn`` can save it.
    chained = Stylesheet(
        default_style_id=sheet.default_style_id,
        styles=(
            *sheet.styles,
            NamedStyle(
                id="CustomHead",
                name="Custom Outline",
                char={},
                para={},
                type=None,
                based_on="Heading2",
            ),
        ),
    )
    assert heading_level("CustomHead", chained) == 2

    # - the ``seen`` set: A -> B -> A must terminate, not loop.
    cyclic = Stylesheet(
        default_style_id=sheet.default_style_id,
        styles=(
            *sheet.styles,
            NamedStyle(id="CycA", name="Cyc A", char={}, para={}, type=None, based_on="CycB"),
            NamedStyle(id="CycB", name="Cyc B", char={}, para={}, type=None, based_on="CycA"),
        ),
    )
    assert heading_level("CycA", cyclic) is None


# ---------------------------------------------------------------------------
# collectEntries / hasChildren / sectionRange
# ---------------------------------------------------------------------------


def test_collect_entries_returns_headings_in_document_order() -> None:
    """Collect entries returns headings in document order."""
    empty_heading = Paragraph(id="pEmpty", revision=0, runs=(), style=para_style("Heading 2"))
    document = doc_of(
        para("p0", "Title", "Title"),
        para("p1", "Chapter one", "Heading 1"),
        para("p2", "plain body"),
        empty_heading,
        ImageBlock(
            id="img0",
            revision=0,
            src="data:image/png;base64,iVBOR",
            width_px=100.0,
            height_px=60.0,
            align="left",
        ),
        para("p3", "Section a", "Heading 2"),
    )

    entries = collect_entries(document)

    assert [(e.id, e.index, e.level, e.text) for e in entries] == [
        ("p0", 0, 0, "Title"),
        ("p1", 1, 1, "Chapter one"),
        ("p3", 5, 2, "Section a"),
    ]
    # ``index`` is the position in ``doc.blocks``, not in the entry list.
    assert all(document.blocks[e.index].id == e.id for e in entries)


def test_has_children_requires_a_strictly_deeper_next_entry() -> None:
    """the next entry must be strictly deeper, and must exist."""
    entries = collect_entries(outline_doc())
    assert [has_children(entries, i) for i in range(len(entries))] == [
        True,  # Title -> Heading 1 (deeper)
        True,  # Heading 1 -> Heading 2 (deeper)
        False,  # Heading 2 -> Heading 2 (same level)
        False,  # Heading 2 -> Heading 1 (shallower)
        False,  # last entry - no next entry at all
    ]


def test_section_range_runs_to_the_next_same_or_shallower_heading() -> None:
    """Section range runs to the next same or shallower heading."""
    document = outline_doc()
    entries = collect_entries(document)

    assert section_range(entries, document.blocks, "p1") == ("p1", "p4")
    assert section_range(entries, document.blocks, "p3") == ("p3", "p3")
    assert section_range(entries, document.blocks, "p5") == ("p5", "p5")
    assert section_range(entries, document.blocks, "missing") is None
    # ``end_idx - 1 < start_idx`` guard : a heading whose own
    # block vanished out from under the cache returns nothing, not a backwards slice.
    assert section_range(entries, (), "p1") is None


# ---------------------------------------------------------------------------
# render - visibility pass
# ---------------------------------------------------------------------------


def test_visible_rows_hide_the_children_of_a_collapsed_entry() -> None:
    """Visible rows hide the children of a collapsed entry."""
    entries = collect_entries(outline_doc())

    rows = visible_rows(entries, ["p1"], "")

    assert [r.id for r in rows] == ["p0", "p1", "p5"]
    top, collapsed_heading, tail = rows
    assert top.chevron == "▾"  # has children and is expanded
    assert collapsed_heading.chevron == "▸"  # collapsed
    assert tail.chevron is None  # last heading has no children
    assert collapsed_heading.has_children is True
    assert tail.has_children is False
    assert collapsed_heading.collapsed is True
    assert top.collapsed is False
    # indent + level class
    assert (top.padding_left_px, top.level_class) == (6.0, "lvl-0")
    assert (collapsed_heading.padding_left_px, collapsed_heading.level_class) == (18.0, "lvl-1")
    assert visible_rows(entries, [], "")[3].level_class == "lvl-2"
    # ``min(level, 3)`` - anything deeper than Heading 3 shares the class.
    deep = visible_rows([OutlineEntry(id="d0", index=0, level=5, text="Deep")], [], "")
    assert (deep[0].padding_left_px, deep[0].level_class) == (66.0, "lvl-3")


def test_a_filter_query_makes_the_outline_list_flat() -> None:
    """A filter query makes the outline list flat."""
    entries = collect_entries(outline_doc())

    rows = visible_rows(entries, ["p1"], "  SECTION  ")

    # The collapsed branch reappears: a query ignores ``collapsed`` entirely.
    assert [r.id for r in rows] == ["p3", "p4"]
    assert all(r.chevron is None for r in rows)  # nothing is interactive
    assert all(not r.collapsed for r in rows)

    #...including a heading that really does have children.
    with_children = visible_rows(entries, [], "chapter")
    assert [r.id for r in with_children] == ["p1", "p5"]
    assert visible_rows(entries, [], "chapter")[0].has_children is True
    assert all(r.chevron is None for r in with_children)

    assert visible_rows(entries, [], "nope") == []


def test_outline_signature_gates_on_entries_collapse_and_filter() -> None:
    """Outline signature gates on entries collapse and filter."""
    entries = collect_entries(outline_doc())

    base = outline_signature(entries, [], "")
    assert outline_signature(entries, [], "") == base
    assert outline_signature(entries, [], "  seCTion ") == outline_signature(
        entries, [], "section"
    )  # trim + case fold
    assert outline_signature(entries, ["p1"], "") != base  # collapse changed
    assert outline_signature(entries, [], "section") != outline_signature(entries, [], "")
    assert outline_signature(entries[:2], [], "") != base  # the entries changed


# ---------------------------------------------------------------------------
# bookmarks
# ---------------------------------------------------------------------------


def test_bookmark_name_error_rejects_an_invalid_or_duplicate_name() -> None:
    """the exact five messages, plus the rename escape."""
    assert bookmark_name_error("") == "Enter a name."
    assert bookmark_name_error("   ") == "Enter a name."
    assert bookmark_name_error("x" * 41) == "Use 40 characters or fewer."
    assert bookmark_name_error("two words") == (
        "No spaces: use letters, digits, or underscores."
    )
    assert bookmark_name_error("1st") == (
        "Start with a letter or _, then letters, digits, or _."
    )
    assert bookmark_name_error("dup", existing=["dup"]) == '"dup" already exists.'
    assert bookmark_name_error("_ok") is None
    assert bookmark_name_error("dup", self_name="dup", existing=["dup"]) is None


# ---------------------------------------------------------------------------
# Navigator drawer widget
# ---------------------------------------------------------------------------


def test_navigator_set_nav_activates_the_requested_panel(
    build: Callable[..., Any],
    qapp: Any,
) -> None:
    """Navigator set nav activates the requested panel."""
    editor = build(doc=outline_doc())
    qapp.processEvents()  # the mount defers the drawer body to an idle turn (option B)
    nav = editor._navigator
    assert nav is not None
    assert nav._nav == "headings"  # - the default tab

    nav.set_nav("marks")

    assert nav._nav == "marks"
    assert nav.title.text() == "Marks"
    for key, panel in nav._panels.items():
        assert panel.isHidden() is (key != "marks")
    for key, button in nav._rail_buttons.items():
        assert button.isChecked() is (key == "marks")


def test_toggle_bookmarks_opens_the_drawer_on_the_marks_panel(
    build: Callable[..., Any],
) -> None:
    """``set_outline_open(true); navShow("marks")``."""
    editor = build(doc=outline_doc())
    editor.set_outline_open(False)
    assert editor.outline_open() is False

    editor.toggle_bookmarks()

    assert editor.outline_open() is True
    assert editor._navigator._nav == "marks"


def test_bookmark_row_actions_paint_palette_icons_instead_of_glyphs(
    build: Callable[..., Any],
) -> None:
    """The rename and delete marks on a bookmark row are painted SVG icons
    (stylePencil / trash), not the pencil and wastebasket emoji glyphs."""
    doc = Document(
        section=_SECTION,
        blocks=(para("p0", "hello world"),),
        bookmarks={"mark": BookmarkRange(start=DocPosition("p0", 0), end=DocPosition("p0", 4))},
    )
    editor = build(doc=doc)
    editor.set_outline_open(True)  # the visibility gate needs an open drawer
    editor._navigator.set_nav("marks")  # entry rebuild (visibility-gated refresh)

    marks = editor._navigator.marks_host
    buttons = marks.findChildren(QToolButton)
    assert len(buttons) == 2  # rename + delete
    for button in buttons:
        assert button.text() == ""  # no glyph text
        assert not button.icon().isNull()  # a palette icon is painted


def test_the_marks_list_carries_the_sort_and_hidden_bookmarks_controls(
    build: Callable[..., Any],
    qapp: Any,
) -> None:
    """OOXML's Bookmark dialog puts "Sort by Name or Location" over its list and
    a "Hidden bookmarks" box under it."""
    doc = Document(
        section=_SECTION,
        blocks=(para("p0", "alpha"), para("p1", "beta")),
        bookmarks={
            # OOXML's own bookmark first in the file, "Alpha" second: alphabetical
            # and document order disagree, so the sort choice is observable.
            "_GoBack": BookmarkRange(start=DocPosition("p0", 0), end=DocPosition("p0", 0)),
            "Alpha": BookmarkRange(start=DocPosition("p1", 0), end=DocPosition("p1", 1)),
        },
    )
    editor = build(doc=doc)
    qapp.processEvents()  # the mount defers the drawer body to an idle turn (option B)
    nav = editor._navigator
    editor.set_outline_open(True)  # the visibility gate needs an open drawer
    nav.set_nav("marks")  # entry rebuild (visibility-gated refresh)

    assert nav.bm_sort.itemText(0) == "Sort by Name"
    assert nav.bm_sort.itemText(1) == "Sort by Location"
    assert nav.bm_hidden.text() == "Hidden bookmarks"
    assert nav.bm_hidden.isChecked() is False

    def labels() -> list[str]:
        return [b.text() for b in nav.marks_host.findChildren(QPushButton)]

    assert labels() == ["Alpha"]  # OOXML's own is hidden, by name

    nav.bm_hidden.setChecked(True)
    assert labels() == ["Alpha", "_GoBack"]  # hidden ones shown, by name

    nav.bm_sort.setCurrentIndex(1)  # Sort by Location
    assert labels() == ["_GoBack", "Alpha"]  # document order, not alphabetical


def test_the_outline_drawer_builds_one_widget_per_visible_row(
    build: Callable[..., Any],
) -> None:
    """the rendered row widgets track the visibility pass."""
    editor = build(doc=outline_doc())
    editor.set_outline_open(True)
    nav = editor._navigator
    assert nav.is_open() is True
    entries = nav._entries

    assert list(nav._row_widgets) == [e.id for e in entries]
    assert nav.list_layout.count() == len(entries)

    nav._collapsed.add("p1")
    nav.build()
    assert list(nav._row_widgets) == [
        r.id for r in visible_rows(entries, ["p1"], "")
    ] == ["p0", "p1", "p5"]

    nav._collapsed.clear()
    nav.filter_input.setText("section")
    assert list(nav._row_widgets) == ["p3", "p4"]

    nav.filter_input.setText("")
    assert list(nav._row_widgets) == [e.id for e in entries]


def test_a_closed_drawer_does_not_rebuild_on_change(
    build: Callable[..., Any],
    qapp: Any,
) -> None:
    """``refreshOutline`` builds only while open."""
    editor = build(doc=outline_doc())
    qapp.processEvents()  # the mount defers the drawer body to an idle turn (option B)
    nav = editor._navigator
    editor.set_outline_open(True)
    seen: list[int] = []
    nav.build = lambda: seen.append(1)  # type: ignore[method-assign]

    # Closed → the refresher is a no-op.
    editor.set_outline_open(False)
    editor.refresh_outline()
    assert seen == []

    # Open → set_open rebuilds, and the refresher rebuilds on top of it.
    editor.set_outline_open(True)
    editor.refresh_outline()
    assert seen == [1, 1]


# ---------------------------------------------------------------------------
# Pane lifecycle + Inspector refresh
# ---------------------------------------------------------------------------


def test_pane_bodies_build_on_first_open_and_are_then_cached(
    build: Callable[..., Any],
    qapp: Any,
) -> None:
    """Pane bodies build on first open and are then cached."""
    editor = build(doc=outline_doc())
    # The mount defers the drawer body to the next idle turn (it would stand
    # between ``__init__`` and the first frame), so the default-open navigator
    # exists after one turn rather than before ``build()`` returns.
    qapp.processEvents()
    assert editor._navigator is not None  # ``ViewOptions.outline`` defaults on
    assert editor._inspector_body is None
    assert editor._review_body is None

    editor.set_inspector_open(True)
    inspector = editor._inspector_body
    assert inspector is not None
    editor.set_inspector_open(False)
    assert editor._inspector_body is inspector

    editor.set_review_open(True)
    review = editor._review_body
    assert review is not None
    editor.set_review_open(False)
    assert editor._review_body is review


def test_inspector_refresh_is_skipped_while_the_pane_is_closed(
    build: Callable[..., Any],
) -> None:
    """the ``open`` guard: a closed Inspector never rebuilds."""
    editor = build(doc=outline_doc())
    editor.set_inspector_open(True)
    inspector = editor._inspector_body
    editor.set_inspector_open(False)

    seen: list[int] = []
    inspector.rebuild = lambda: seen.append(1)  # type: ignore[method-assign]
    editor.refresh_inspector()

    assert seen == []


def test_inspector_refresh_never_clobbers_a_focused_field(
    build: Callable[..., Any],
) -> None:
    editor = build(doc=outline_doc())
    editor.set_inspector_open(True)
    inspector = editor._inspector_body
    boxes = inspector.findChildren(QDoubleSpinBox)
    assert boxes, "the Inspector renders at least one numeric field"

    seen: list[int] = []
    inspector.rebuild = lambda: seen.append(1)  # type: ignore[method-assign]
    boxes[0].setFocus()
    assert isinstance(
        inspector.focusWidget(), QDoubleSpinBox
    ), "a focused numeric field must be visible to the pane"

    editor.refresh_inspector()

    assert seen == []


def test_inspector_refresh_rebuilds_when_nothing_is_focused(
    build: Callable[..., Any],
) -> None:
    """open + idle → the sections are re-rendered."""
    editor = build(doc=outline_doc())
    editor.set_inspector_open(True)
    inspector = editor._inspector_body

    seen: list[int] = []
    inspector.rebuild = lambda: seen.append(1)  # type: ignore[method-assign]
    assert inspector.focusWidget() is None

    editor.refresh_inspector()

    assert seen == [1]


def test_object_selection_does_not_flash_inspector_sections(
    build: Callable[..., Any], qapp: Any
) -> None:
    """Selecting an object must not flash the Inspector's dropped sections as
    floating windows over the canvas.

    ``_clear`` would ``setParent(None)`` each removed widget with no
    ``hide()``, so on object selection the floating-element positioning re-showed
    those detached windows at the object rect - the half-second flash of
    duplicated sections. The detached window is now hidden, so no transient
    window appears.
    """
    from solidwriting.editor.commands import insert_image
    from solidwriting.model.position import DocSelection

    editor = build(doc=outline_doc())
    editor.window.resize(1600, 900)
    editor.window.show()
    qapp.processEvents()
    editor.set_inspector_open(True)
    qapp.processEvents()

    def floating_windows() -> set[int]:
        return {
            id(w)
            for w in qapp.topLevelWidgets()
            if w.isVisible() and w.isWindow() and w is not editor.window
        }

    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=0),
            focus=DocPosition(block_id="p0", offset=0),
        )
    )
    before = floating_windows()
    editor.runtime.dispatch(insert_image("sw-image:flash", 200.0, 100.0))
    qapp.processEvents()

    assert floating_windows() - before == set(), (
        "object selection flashed a dropped Inspector section as a floating window"
    )


def test_review_pane_builds_an_empty_state_for_an_empty_review_layer(
    build: Callable[..., Any],
) -> None:
    """Review pane builds an empty state for an empty review layer."""
    editor = build(doc=outline_doc())
    editor.set_review_open(True)
    review = editor._review_body
    assert review is not None
    assert review._open is True
    assert review.sug_pill.text() == "0"
    assert review.com_pill.text() == "0"
    assert review.body_layout.count() == 1  # the empty-state widget only

    editor.refresh_review()  # the ``open`` guard lets it rebuild
    assert review.body_layout.count() == 1


def test_refresh_helpers_tolerate_a_pane_that_was_never_built(
    build: Callable[..., Any],
) -> None:
    """Refresh helpers tolerate a pane that was never built."""
    editor = build(doc=outline_doc())
    assert editor._inspector_body is None
    assert editor._review_body is None

    editor.refresh_inspector()
    editor.refresh_review()
    editor.refresh_bookmarks()
    editor.refresh_outline()
    editor.refresh_minimal()


# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------


def test_each_drawer_opens_at_its_reference_width(
    build: Callable[..., Any], qapp: Any
) -> None:
    """Reported symptom: Qt sized a dock from its content's size hint, so a
    freshly opened drawer came up as a 100x30 stub the user had to drag wider
    by hand - and with no minimum or maximum to stop them dragging it away."""
    editor = build(doc=outline_doc())
    editor.window.resize(1600, 900)
    editor.window.show()
    qapp.processEvents()

    # - the outline is open at mount, already at its reference width.
    assert editor.outline.width() == PANE_WIDTHS["outline"][0]
    assert (
        editor.outline.minimumWidth(),
        editor.outline.maximumWidth(),
    ) == PANE_WIDTHS["outline"][1:]
    editor.set_outline_open(False)
    qapp.processEvents()

    for token, dock, opener in (
        ("inspector", editor.inspector, editor.set_inspector_open),
        ("review", editor.review, editor.set_review_open),
    ):
        default_w, min_w, max_w = PANE_WIDTHS[token]
        opener(True)
        qapp.processEvents()
        assert dock.width() == default_w, token
        assert (dock.minimumWidth(), dock.maximumWidth()) == (min_w, max_w), token
        opener(False)
        qapp.processEvents()


def test_a_drawer_container_installs_a_layout_that_fills_the_dock(
    build: Callable[..., Any], qapp: Any
) -> None:
    """A drawer container installs a layout that fills the dock."""
    editor = build(doc=outline_doc())
    editor.window.resize(1600, 900)
    editor.window.show()
    qapp.processEvents()
    editor.set_inspector_open(True)
    editor.set_review_open(True)
    qapp.processEvents()

    nav = editor.ensure_navigator()
    for dock, body in (
        (editor.outline, nav),
        (editor.inspector, editor.ensure_inspector()),
        (editor.review, editor.ensure_review()),
    ):
        assert isinstance(dock.widget().layout(), QVBoxLayout)
        assert body.width() == dock.width(), "the pane does not fill its drawer"
        assert body.height() > 400, "the drawer is still a stub"

    # the scroll wrappers mirror the scrollable-overflow behaviour
    assert len(nav.findChildren(QScrollArea)) == 2  # headings + marks
    assert len(editor.ensure_review().findChildren(QScrollArea)) == 1


def test_the_navigator_close_button_closes_the_drawer(
    build: Callable[..., Any], qapp: Any
) -> None:
    """The close button would leave the dock on screen while ``is_open()``
    already read ``False`` ("the X doesn't close it")."""
    editor = build(doc=outline_doc())
    editor.window.resize(1600, 900)
    editor.window.show()
    qapp.processEvents()
    nav = editor.ensure_navigator()
    assert editor.outline_open() is True

    close_btn = next(
        (
            button
            for button in nav.findChildren(QToolButton)
            if button.accessibleName() == "Close navigator"
        ),
        None,
    )
    assert close_btn is not None, "the drawer header lost its X"

    close_btn.click()
    qapp.processEvents()

    assert editor.outline.isHidden() is True
    assert editor.outline_open() is False
    assert nav.is_open() is False
    assert editor.auto_collapsed_outline is False  # the X cancels the auto-reopen


def test_a_manual_drawer_resize_survives_close_and_reopen(
    build: Callable[..., Any], qapp: Any
) -> None:
    """A manual drawer resize survives close and reopen.
    so a width the user dragged to is still there the next time the drawer
    opens, while a drawer never sized keeps its default."""
    editor = build(doc=outline_doc())
    editor.window.resize(1600, 900)
    editor.window.show()
    qapp.processEvents()

    editor.pane_window.resizeDocks([editor.outline], [400], Qt.Orientation.Horizontal)
    qapp.processEvents()
    assert editor.outline.width() == 400

    editor.set_outline_open(False)
    qapp.processEvents()
    editor.set_outline_open(True)
    qapp.processEvents()
    assert editor.outline.width() == 400

    editor.set_review_open(True)  # never sized before → the default
    qapp.processEvents()
    assert editor.review.width() == PANE_WIDTHS["review"][0]


def test_the_dark_theme_styles_the_drawer_surface(
    build: Callable[..., Any], qapp: Any
) -> None:
    """The dark theme styles the drawer surface."""
    editor = build(doc=outline_doc(), theme_name="dark")
    editor.window.resize(1600, 900)
    editor.window.show()
    qapp.processEvents()
    dark_nav = editor.ensure_navigator()
    qapp.processEvents()
    dark_pixel = dark_nav.grab().toImage().pixelColor(4, 4).name()

    light = build(doc=outline_doc())
    light.window.resize(1600, 900)
    light.window.show()
    qapp.processEvents()
    light_nav = light.ensure_navigator()
    qapp.processEvents()
    light_pixel = light_nav.grab().toImage().pixelColor(4, 4).name()

    assert dark_pixel != light_pixel, "the dark sheet never reached the drawer"
    assert int(dark_pixel[1:3], 16) < 0x60, f"{dark_pixel} is a light surface"


def test_a_navigator_empty_state_wraps_rather_than_overflowing_the_drawer(
    build: Callable[..., Any], qapp: Any
) -> None:
    """A navigator empty state wraps rather than overflowing the drawer."""
    editor = build(doc=doc_of(para("p0", "hello world")))
    editor.window.resize(1600, 900)
    editor.window.show()
    qapp.processEvents()
    editor.ensure_navigator()
    qapp.processEvents()
    nav = editor._navigator
    assert nav is not None

    checked: list[str] = []
    for panel_id in ("headings", "objects", "marks"):
        nav.set_nav(panel_id)
        qapp.processEvents()
        for label in nav._panels[panel_id].findChildren(QLabel):
            if label.objectName() != "outline-empty":
                continue
            checked.append(panel_id)
            assert label.wordWrap() is True, f"{panel_id} hint is single-line"
            host = label.parent()
            while host is not None and not isinstance(host, QScrollArea):
                host = host.parent()
            if host is None:
                # objects/styles park the hint straight on the panel, so the
                # panel itself is the bound - it has no scrollbar to grow.
                panel = nav._panels[panel_id]
                assert label.width() <= panel.width(), (
                    f"{panel_id} hint is {label.width()} px in a "
                    f"{panel.width()} px panel"
                )
                continue
            assert isinstance(host, QScrollArea)
            assert label.width() <= host.viewport().width(), (
                f"{panel_id} hint is {label.width()} px in a "
                f"{host.viewport().width()} px viewport"
            )
            assert host.horizontalScrollBar().maximum() == 0, (
                f"{panel_id} grew a horizontal scrollbar"
            )

    assert checked == ["headings", "objects", "marks"]
