# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Exercise registered ribbon actions and palette entries in a mounted editor.

Blocking dialogs are quarantined while enabled actions are executed."""

from __future__ import annotations

import contextlib
import dis
from collections.abc import Callable, Iterator
from dataclasses import replace
from functools import partial
from typing import Any

import pytest
from e2e_helpers import clipboard_guard, seed_clipboard_payload
from PySide6.QtWidgets import (
    QApplication,
    QColorDialog,
    QDialog,
    QFileDialog,
    QFontDialog,
    QInputDialog,
    QMessageBox,
)

from solidwriting.editor.commands import insert_text
from solidwriting.model.document import (
    BookmarkRange,
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.text import text_of_runs
from solidwriting.ui.main_window import ViewOptions, mount_editor
from solidwriting.ui.surface_manager import close_top_surface, has_open_surface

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
_PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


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
    """Mount real shells, build the ribbon, and tear everything down."""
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


def _groups_of(controller: Any) -> list[str]:
    return [g for tab in controller.tabs() for g in controller.groups(tab)]


# ---------------------------------------------------------------------------
# (a) every id has a callable handler
# ---------------------------------------------------------------------------


def test_every_registered_ribbon_item_id_has_a_callable_handler(
    build: Callable[..., Any],
) -> None:
    """Every registered ribbon item id has a callable handler."""
    editor = build()
    controller = editor._ribbon_ctl

    assert controller.items_by_id, "the ribbon registered nothing"
    dead = [
        item_id
        for item_id, node in controller.items_by_id.items()
        if not callable(node.run) or node.widget is None or not node.title
    ]
    assert dead == []

    # Every id belongs to a group the controller itself lists (the flat
    # ``items_by_id`` order is BUILD order, which interleaves the contextual

    listed = [i for g in _groups_of(controller) for i in controller.items(g)]
    assert len(listed) == len(controller.items_by_id)
    assert set(listed) == set(controller.items_by_id)

    # Non-buttons (separators, selects, split-button shells) still carry a title.
    non_buttons = [i for i, n in controller.items_by_id.items() if not n.is_button]
    assert len(non_buttons) >= 8, non_buttons
    assert all(
        controller.items_by_id[i].title and controller.items_by_id[i].widget is not None
        for i in non_buttons
    )


# ---------------------------------------------------------------------------
# (b) no dead buttons
# ---------------------------------------------------------------------------

#: Instructions that prove a handler body does nothing at all.
_NEVER_DOES = frozenset(
    {
        "RESUME",
        "NOP",
        "CACHE",
        "COPY_FREE_VARS",
        "EXTENDED_ARG",
        "LOAD_CONST",
        "RETURN_VALUE",
        "RETURN_CONST",
    }
)


def _code_of(fn: Any) -> Any:
    code = getattr(fn, "__code__", None)
    if code is not None:
        return code
    func = getattr(fn, "__func__", None)
    if func is not None:
        return getattr(func, "__code__", None)
    if isinstance(fn, partial):
        return _code_of(fn.func)
    return None


def _is_placeholder(fn: Any) -> bool:
    """True only for a handler that can never do anything: ``lambda: None``."""
    code = _code_of(fn)
    if code is None:
        return False
    ops = [i.opname for i in dis.get_instructions(code)]
    return (
        bool(ops)
        and all(op in _NEVER_DOES for op in ops)
        and code.co_consts == (None,)
    )


@contextlib.contextmanager
def _quarantine() -> Iterator[None]:
    """Stop every blocking dialog entry point for the duration of the block.

    Without it, ``QFileDialog.getOpenFileName`` (Insert ▸ Image) and the
    ``QMessageBox``/``QDialog.exec`` paths would hang the suite; there is no
    event loop to break out of.
    """
    saved: list[tuple[Any, str, Any, Any]] = []

    def patch(obj: Any, name: str, value: Any) -> None:
        # ``QMessageBox.exec`` lives on ``QDialog`` - remember the real owner so
        # the restore puts the original descriptor back where it came from.
        if hasattr(obj, "__mro__"):
            owner = next(k for k in obj.__mro__ if name in k.__dict__)
        else:  # a plain module (``solidwriting.ui.ribbon_commands``)
            owner = obj
        saved.append((obj, name, owner, owner.__dict__[name]))
        setattr(obj, name, value)

    def auto_submit(options: Any) -> None:
        # ``solidwriting.ui.input_dialog.show_input_dialog`` is non-blocking, so the submit
        # closure (the real payload builder - see ``_insert_dropdown_sdt``)
        # would never run. Drive it now, then hand back ``None`` (``_dialog``
        # tolerates that) so nothing is left open.
        options.on_submit(options.initial or "One, Two")
        return None

    try:
        from solidwriting.ui import ribbon_commands

        patch(ribbon_commands, "show_input_dialog", auto_submit)
        patch(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: ("", "")))
        patch(
            QFileDialog, "getOpenFileNames", staticmethod(lambda *a, **k: ([], ""))
        )
        patch(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: ("", "")))
        patch(QColorDialog, "getColor", staticmethod(lambda *a, **k: None))
        patch(
            QFontDialog,
            "getFont",
            staticmethod(lambda *a, **k: (None, False, False)),
        )
        patch(QInputDialog, "getText", staticmethod(lambda *a, **k: ("", False)))
        patch(QInputDialog, "getInt", staticmethod(lambda *a, **k: (0, False)))
        patch(QInputDialog, "getDouble", staticmethod(lambda *a, **k: (0.0, False)))
        patch(QInputDialog, "getItem", staticmethod(lambda *a, **k: ("", False)))
        patch(QMessageBox, "exec", lambda self, *a, **k: 0)
        patch(QMessageBox, "open", lambda self, *a, **k: None)
        patch(
            QMessageBox,
            "information",
            staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok),
        )
        patch(
            QMessageBox,
            "warning",
            staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok),
        )
        patch(
            QMessageBox,
            "critical",
            staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok),
        )
        patch(
            QMessageBox,
            "question",
            staticmethod(lambda *a, **k: QMessageBox.StandardButton.No),
        )
        patch(QMessageBox, "about", staticmethod(lambda *a, **k: None))
        patch(QDialog, "exec", lambda self, *a, **k: 0)
        yield
    finally:
        for obj, name, owner, value in reversed(saved):
            if obj is owner:
                setattr(obj, name, value)
            else:
                delattr(obj, name)  # drop the shadow, revealing the inherited one


def _no_enabled_button_is_a_dead_end(
    editor: Any, controller: Any
) -> tuple[int, int, list[str], int]:
    """Run every enabled button; return (enabled, dispatched, raised, disabled).

    The now-live clipboard buttons (Paste/Cut/Copy) act on the SYSTEM
    clipboard, so the whole pass runs inside ``e2e_helpers.clipboard_guard``
    with a seeded payload - deterministic, and the developer's clipboard comes
    back byte-for-byte.
    """
    dispatched = 0
    raised: list[str] = []

    original_dispatch = editor.runtime.dispatch

    def counting_dispatch(cmd: Any) -> None:
        nonlocal dispatched
        dispatched += 1
        original_dispatch(cmd)

    editor.runtime.dispatch = counting_dispatch

    # A range selection makes the format/clipboard commands apply, and one
    # pre-seeded edit gives file.undo.undo / redo something to pop.
    editor.runtime.selection = DocSelection(
        anchor=DocPosition(block_id="p0", offset=11),
        focus=DocPosition(block_id="p0", offset=11),
    )
    editor.runtime.dispatch(insert_text("z"))

    baseline = set(QApplication.topLevelWidgets())
    enabled = 0
    disabled = 0
    with clipboard_guard() as clipboard:
        seed_clipboard_payload(clipboard)
        try:
            with _quarantine():
                for item_id, node in list(controller.items_by_id.items()):
                    if not node.is_button:
                        continue
                    if not node.widget.isEnabled():
                        disabled += 1
                        continue
                    enabled += 1
                    saved_doc = editor.runtime.doc
                    editor.set_selection(
                        DocSelection(
                            anchor=DocPosition(block_id="p0", offset=0),
                            focus=DocPosition(block_id="p0", offset=5),
                        )
                    )
                    saved_sel = editor.runtime.selection
                    try:
                        node.run()
                    except Exception as exc:  # noqa: BLE001 - the point of the test
                        raised.append(f"{item_id}: {type(exc).__name__}: {exc}")
                    finally:
                        editor.runtime.doc = saved_doc
                        editor.runtime.selection = saved_sel
                        editor.runtime.cell_selection = None
                        while close_top_surface():
                            pass
                        editor.close_find()
        finally:
            editor.runtime.dispatch = original_dispatch
            # Sweep every top-level this run created (dialogs, popovers).
            for widget in set(QApplication.topLevelWidgets()) - baseline:
                widget.close()
                widget.hide()
            while close_top_surface():
                pass
            editor.close_find()
    return enabled, dispatched, raised, disabled


def test_no_enabled_ribbon_button_is_a_dead_end(
    build: Callable[..., Any],
) -> None:
    """(b) - an enabled button must actually DO something.

    Four probes: nothing raises (this is what caught ``dateFormat`` → ``date_format`` in the
    date-picker command, then ``listItems`` → ``list_items`` in the drop-down one), nothing is
    an empty ``lambda: None``, the command-shaped majority reaches ``Runtime.dispatch``, and
    no surface is left open behind us. Buttons ``sync_toolbar`` greys out are skipped - they
    are gated on a selection/object that is not there yet.
    """
    # The detector itself, pinned first.
    assert _is_placeholder(lambda: None) is True
    assert _is_placeholder(lambda: 1 + 1) is False

    editor = build(doc=doc_of("hello world"))
    controller = editor._ribbon_ctl
    controller.sync_toolbar()  # - applies every enable predicate

    enabled, dispatched, raised, disabled = _no_enabled_button_is_a_dead_end(
        editor, controller
    )

    assert raised == []
    assert enabled >= 50, f"only {enabled} buttons were enabled"
    assert disabled >= 10, "sync_toolbar() enabled everything (no gating)"
    assert dispatched >= 30, f"only {dispatched} handlers reached dispatch()"

    placeholders = [
        item_id
        for item_id, node in controller.items_by_id.items()
        if node.is_button and _is_placeholder(node.run)
    ]
    assert placeholders == []


# ---------------------------------------------------------------------------
# Registered items belong to groups and the command palette remains coherent.
# ---------------------------------------------------------------------------


def test_palette_commands_cover_registered_items(
    build: Callable[..., Any],
) -> None:
    """Registered items belong to groups and palette entries remain usable."""
    editor = build()
    controller = editor._ribbon_ctl
    py_groups = _groups_of(controller)

    # Nothing is registered outside a group, and the palette draws from the table.
    assert all(node.group_id in py_groups for node in controller.items_by_id.values())
    palette = controller.gather_palette_commands()
    assert len(palette) >= 60
    assert all(callable(cmd.run) and cmd.id in controller.items_by_id for cmd in palette)
    assert len({cmd.id for cmd in palette}) == len(palette)


# ---------------------------------------------------------------------------
# (closed) - Insert ▸ References ▸ Recalculate TOC


def test_recalculate_toc_dispatches_the_real_page_number_rewrite(
    build: Callable[..., Any],
) -> None:
    """Recalculate TOC rewrites the page numbers with the real layout."""
    doc = Document(
        section=_SECTION,
        blocks=(
            Paragraph(
                id="toc1",
                revision=0,
                runs=(
                    Run(text="Chapter One", style=replace(_CHAR, link="#_Toc1")),
                    Run(text="\t9", style=_CHAR),
                ),
                style=_PARA,
            ),
            Paragraph(
                id="h1",
                revision=0,
                runs=(Run(text="Chapter One", style=replace(_CHAR, bold=True)),),
                style=replace(_PARA, named_style="heading1"),
            ),
        ),
        bookmarks={
            "_Toc1": BookmarkRange(
                start=DocPosition(block_id="h1", offset=0),
                end=DocPosition(block_id="h1", offset=len("Chapter One")),
            )
        },
    )
    editor = build(doc=doc)
    controller = editor._ribbon_ctl
    controller.sync_toolbar()  # - applies every enable predicate
    node = next(
        n
        for n in controller.items_by_id.values()
        if n.title == "Recalculate TOC page numbers from the current layout"
    )

    def entry_text() -> str:
        block = next(
            b for b in editor.runtime.doc.blocks if isinstance(b, Paragraph) and b.id == "toc1"
        )
        return text_of_runs(block.runs)

    assert entry_text() == "Chapter One\t9"  # stale, heading is on page 1

    dispatched: list[Any] = []
    original = editor.runtime.dispatch

    def spy(command: Any) -> Any:
        dispatched.append(command)
        return original(command)

    editor.runtime.dispatch = spy
    try:
        node.run()  # pass 1 - the rewrite reaches Runtime.dispatch
        assert entry_text() == "Chapter One\t1"
        node.run()  # pass 2 - already current: early return, no dispatch
    finally:
        editor.runtime.dispatch = original

    assert len(dispatched) == 1
    assert entry_text() == "Chapter One\t1"
