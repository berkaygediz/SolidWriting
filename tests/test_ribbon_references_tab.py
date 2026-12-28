# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The References tab (ribbon_tab_references.py project extension)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest

from solidwriting.editor.commands import insert_field_cmd
from solidwriting.model.document import (
    BookmarkRange,
    CharStyle,
    Document,
    FieldSpecDate,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.main_window import ViewOptions, mount_editor
from solidwriting.ui.surface_manager import has_open_surface

# --- suite-standard fixtures (816x1056 page, Georgia 16px) ------------------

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
_PARA = ParaStyle(
    align="left",
    line_height=1.5,
    space_before_px=0,
    space_after_px=12,
    indent_first_line_px=0,
    indent_left_px=0,
)

TOC_GROUP = "references.table-of-contents"
NOTES_GROUP = "references.footnotes"
FIELDS_GROUP = "references.fields"
TOC_ITEM = f"{TOC_GROUP}.insert-update-table-of-contents"
TOC_REFRESH_ITEM = f"{TOC_GROUP}.recalculate-toc-page-numbers-from-the-cu"
FOOTNOTE_ITEM = f"{NOTES_GROUP}.insert-footnote"
ENDNOTE_ITEM = f"{NOTES_GROUP}.insert-endnote"
INSERT_FIELD_ITEM = f"{FIELDS_GROUP}.insert-a-field"
EDIT_FIELD_ITEM = f"{FIELDS_GROUP}.edit-the-field-at-the-caret"
UPDATE_FIELD_ITEM = f"{FIELDS_GROUP}.update-the-field-at-the-caret"

GROUPS = (TOC_GROUP, NOTES_GROUP, FIELDS_GROUP)
MOVED_ORDER = (TOC_ITEM, TOC_REFRESH_ITEM, FOOTNOTE_ITEM, ENDNOTE_ITEM)
FIELD_ORDER = (INSERT_FIELD_ITEM, EDIT_FIELD_ITEM, UPDATE_FIELD_ITEM)

#: The four titles the Insert tab would own - byte-identical, which is what
#: keeps their ids stable across the move (only the group prefix differs).
MOVED_TITLES = {
    TOC_ITEM: "Insert / update table of contents (Ctrl+click an entry jumps to it)",
    TOC_REFRESH_ITEM: "Recalculate TOC page numbers from the current layout",
    FOOTNOTE_ITEM: "Insert footnote",
    ENDNOTE_ITEM: "Insert endnote",
}


def doc_of(*texts: str) -> Document:
    return Document(
        section=_SECTION,
        blocks=tuple(
            Paragraph(
                id=f"p{i}",
                revision=0,
                runs=(Run(text=text, style=_CHAR),),
                style=_PARA,
            )
            for i, text in enumerate(texts)
        ),
    )


@pytest.fixture()
def build(qapp: Any) -> Iterator[Callable[..., Any]]:
    """Mount a real shell, build the ribbon, and tear everything down."""
    created: list[Any] = []

    def factory(**kwargs: Any) -> Any:
        kwargs.setdefault("view", ViewOptions(zoom=1.0))
        document = kwargs.pop("doc", None)
        if document is None:
            document = doc_of("hello world")
        editor = mount_editor(document, **kwargs)
        editor.build_ribbon()
        created.append(editor)
        return editor

    yield factory
    for editor in created:
        editor.destroy()
    assert not has_open_surface(), "a test leaked an open managed surface"


def node(editor: Any, item_id: str) -> Any:
    found = editor._ribbon_ctl.items_by_id.get(item_id)
    assert found is not None, item_id
    return found


def place_caret(editor: Any, block_id: str, offset: int) -> None:
    pos = DocPosition(block_id=block_id, offset=offset)
    editor.set_selection(DocSelection(anchor=pos, focus=pos))


# --- structure ---------------------------------------------------------------


def test_the_references_tab_takes_over_the_insert_group(build: Any) -> None:
    editor = build()
    controller = editor._ribbon_ctl

    # the tab lands between Layout and
    # Review, as in OOXML.
    assert tuple(controller.tabs()) == (
        "file",
        "home",
        "insert",
        "draw",
        "design",
        "layout",
        "references",
        "review",
        "view",
        "help",
        "table-design",
        "table",
        "equation",
        "picture",
        "shape",
        "chart-design",
        "diagram-design",
    )
    assert tuple(controller.groups("references")) == GROUPS
    assert tuple(controller.items(TOC_GROUP)) == (
        TOC_ITEM,
        TOC_REFRESH_ITEM,
        f"{TOC_GROUP}.table-of-contents-options",
    )
    assert tuple(controller.items(NOTES_GROUP)) == (FOOTNOTE_ITEM, ENDNOTE_ITEM)
    assert tuple(controller.items(FIELDS_GROUP)) == FIELD_ORDER

    # The group LEFT Insert - no shadow copy stays behind.
    assert "insert.references" not in controller.groups("insert")


def test_the_moved_buttons_kept_their_titles_and_are_all_live(build: Any) -> None:
    editor = build()
    controller = editor._ribbon_ctl

    for item_id, title in MOVED_TITLES.items():
        item = node(editor, item_id)
        assert item.title == title, item_id
        assert item.is_button, item_id
        assert item.widget.isEnabled(), item_id


    # inactive, not silently re-pointed.
    assert "insert.references.insert-footnote" not in controller.items_by_id


def test_the_field_group_registers_three_buttons_with_the_caret_gated(
    build: Any,
) -> None:
    editor = build()

    for item_id in FIELD_ORDER:
        assert node(editor, item_id).is_button, item_id

    # Insert is always available; nothing is a field yet, so the two
    # caret-bound commands are greyed out.
    assert node(editor, INSERT_FIELD_ITEM).widget.isEnabled()
    assert not node(editor, EDIT_FIELD_ITEM).widget.isEnabled()
    assert not node(editor, UPDATE_FIELD_ITEM).widget.isEnabled()


def test_a_field_at_the_caret_lights_up_the_two_gated_buttons(build: Any) -> None:
    editor = build()
    place_caret(editor, "p0", 5)
    editor.runtime.dispatch(insert_field_cmd(FieldSpecDate(format="yyyy")))
    assert editor.runtime.doc.fields, "the field never registered"

    # The DATE result lands at the caret - stand on it.
    place_caret(editor, "p0", 6)
    editor._ribbon_ctl.sync_toolbar()

    assert node(editor, EDIT_FIELD_ITEM).widget.isEnabled()
    assert node(editor, UPDATE_FIELD_ITEM).widget.isEnabled()


# --- the field dialog --------------------------------------------------------


class _StubShell:
    """Stands in for the ``_ShellDialog`` the real constructor returns."""

    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


def test_insert_field_opens_the_field_constructor_and_inserts_the_spec(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import solidwriting.ui.ribbon_tab_references as references_tab

    captured: dict[str, Any] = {}
    shell = _StubShell()

    def fake_show(options: Any, *, theme: str = "light") -> _StubShell:
        captured["options"] = options
        captured["theme"] = theme
        # A user pressing OK - the dialog applies then closes itself.
        options.on_apply(FieldSpecDate(format="yyyy"))
        return shell

    monkeypatch.setattr(references_tab, "show_field_constructor", fake_show)

    editor = build()
    place_caret(editor, "p0", 5)
    node(editor, INSERT_FIELD_ITEM).run()

    options = captured["options"]
    assert options.initial is None, "Insert field must open in insert mode"
    assert captured["theme"] == "light"
    # The preview styles itself off the caret's run, falling back to the default.
    assert options.base_style == _CHAR

    fields = editor.runtime.doc.fields or {}
    assert len(fields) == 1
    assert next(iter(fields.values())).spec == FieldSpecDate(format="yyyy")
    # ``_dialog`` tracked it, so ``destroy()`` will close it.
    assert shell in editor._ribbon_ctl._open_dialogs


def test_edit_field_reopens_the_constructor_with_the_existing_spec(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import solidwriting.ui.ribbon_tab_references as references_tab

    captured: dict[str, Any] = []
    shell = _StubShell()

    def fake_show(options: Any, *, theme: str = "light") -> _StubShell:
        captured.append(options)
        return shell

    monkeypatch.setattr(references_tab, "show_field_constructor", fake_show)

    editor = build()
    place_caret(editor, "p0", 5)
    editor.runtime.dispatch(insert_field_cmd(FieldSpecDate(format="yyyy")))
    place_caret(editor, "p0", 6)
    editor._ribbon_ctl.sync_toolbar()

    node(editor, EDIT_FIELD_ITEM).run()

    assert len(captured) == 1
    assert captured[0].initial == FieldSpecDate(format="yyyy")


def test_the_field_constructor_is_offered_every_bookmark_in_the_document(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import solidwriting.ui.ribbon_tab_references as references_tab

    captured: dict[str, Any] = {}

    def fake_show(options: Any, *, theme: str = "light") -> _StubShell:
        captured["options"] = options
        return _StubShell()

    monkeypatch.setattr(references_tab, "show_field_constructor", fake_show)

    doc = Document(
        section=_SECTION,
        blocks=(Paragraph(id="p0", revision=0, runs=(Run(text="hi", style=_CHAR),), style=_PARA),),
        bookmarks={
            "chapter1": BookmarkRange(
                start=DocPosition(block_id="p0", offset=0),
                end=DocPosition(block_id="p0", offset=2),
            )
        },
    )
    editor = build(doc=doc)
    node(editor, INSERT_FIELD_ITEM).run()

    assert captured["options"].bookmarks == ("chapter1",)


# --- the handlers ------------------------------------------------------------


def test_the_moved_note_buttons_still_insert_from_the_new_tab(build: Any) -> None:
    editor = build()
    place_caret(editor, "p0", 5)

    node(editor, FOOTNOTE_ITEM).run()

    # The ref runs in the body, the note lives outside it (insert_footnote_cmd).
    assert editor.runtime.doc.footnotes, "the footnote never landed"
    text = "".join(r.text for r in editor.runtime.doc.blocks[0].runs)
    assert "1" in text


def test_update_field_recomputes_rather_than_raising(build: Any) -> None:
    editor = build()
    place_caret(editor, "p0", 5)
    editor.runtime.dispatch(insert_field_cmd(FieldSpecDate(format="yyyy")))
    assert editor.runtime.doc.fields
    place_caret(editor, "p0", 6)
    editor._ribbon_ctl.sync_toolbar()

    calls: list[Any] = []
    original = editor.runtime.dispatch

    def counting(command: Any) -> Any:
        calls.append(command)
        return original(command)

    editor.runtime.dispatch = counting  # type: ignore[method-assign]
    try:
        node(editor, UPDATE_FIELD_ITEM).run()
    finally:
        editor.runtime.dispatch = original  # type: ignore[method-assign]

    assert calls, "Update field dispatched nothing"
