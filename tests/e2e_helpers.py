# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Shared harness for the real-life simulation suite (new file - E2E).

The six ``tests/test_e2e_*.py`` files replay what a person actually does with the editor -
click, type, Enter, Backspace, find, save, view, zoom - instead of pinning one seam. That
needs a small shared kit the existing suites keep private (each defines its own ``build``
fixture and ``qkey`` helper), so the kit lives here rather than being copied six times:
"""

from __future__ import annotations

import contextlib
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

import pytest
from PySide6.QtCore import QEvent, QMimeData, QPointF, Qt
from PySide6.QtGui import QColor, QImage, QInputMethodEvent, QKeyEvent, QMouseEvent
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

# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------

#: The suite-standard page (816x1056 page px, 96 px margins) - the geometry
#: every existing mount fixture uses, so rulers/zoom/pages line up with them.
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


def doc_of(*texts: str) -> Document:
    """One single-run paragraph per argument, on the standard page."""
    return Document(
        section=SECTION,
        blocks=tuple(
            Paragraph(
                id=f"p{i}",
                revision=0,
                runs=(Run(text=text, style=CHAR),),
                style=PARA,
            )
            for i, text in enumerate(texts)
        ),
    )


def document_texts(doc: Document) -> list[str]:
    """Paragraph text for every run-carrying block, in document order."""
    return [
        text_of_runs(b.runs) for b in doc.blocks if hasattr(b, "runs") and b.runs
    ]


def paragraph_texts(editor: Any) -> list[str]:
    """The live document's paragraph text, in document order."""
    return document_texts(editor.runtime.doc)


def plain_text(editor: Any) -> str:
    """Every paragraph joined with ``"\\n"`` (what a user would see selected)."""
    return "\n".join(paragraph_texts(editor))


def place_caret(editor: Any, block_id: str, offset: int) -> None:
    """Put the caret at an exact document position (no mouse involved)."""
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id=block_id, offset=offset),
            focus=DocPosition(block_id=block_id, offset=offset),
        )
    )


# ---------------------------------------------------------------------------
# Keys and IME
# ---------------------------------------------------------------------------

#: Qt key ints whose reference name is fixed (``key_name_of``'s ``_NAMED_KEYS``).
_END = int(Qt.Key.Key_End)
_HOME = int(Qt.Key.Key_Home)


def char_key(ch: str) -> QKeyEvent:
    """A printable-key press carrying its own character (a real typing event).

``vk`` mirrors the physical key so ``code_name_of`` reports ``KeyA`` /
    ``Digit1`` the way Windows does; ``text`` is what ``_before_input_for``
turns into ``insertText`` (main_window.py )."""
    key = ord(ch.upper()) if ch.isalpha() else ord(ch)
    if 0x41 <= key <= 0x5A:
        vk = key
    elif 0x30 <= key <= 0x39:
        vk = key
    else:
        vk = 0
    return QKeyEvent(
        QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier, vk, vk, 0, ch, False, 1
    )


def named_key(
    key: int,
    *,
    mods: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
    vk: int = 0,
    text: str = "",
) -> QKeyEvent:
    """A named-key press (Return/Home/Ctrl+Z…) - the 9-arg PySide6 6.11 ctor."""
    return QKeyEvent(QEvent.Type.KeyPress, key, mods, vk, vk, 0, text, False, 1)


def ime_event(preedit: str = "", commit: str = "") -> QInputMethodEvent:
    """A synthetic method event (``setCommitString`` for the commit flavour)."""
    event = QInputMethodEvent(preedit, [])
    if commit:
        event.setCommitString(commit)
    return event


def send(editor: Any, event: Any, *, target: Any = None) -> bool:
    """Deliver ``event`` through ``EditorApp.eventFilter`` (the real route).

    The default target is the viewport - the branch a real click leaves focus
    on after the view/viewport split.
    """
    if target is None:
        target = editor.view.viewport()
    return bool(editor.eventFilter(target, event))


def press_caret(editor: Any) -> None:
    """A left press into the canvas - the focus precondition.

``selection.focus`` starts ``None``, faithful to
    receives ``keydown`` once a click focused it, so typing before the first
click is a no-op there too (test_main_window_key_routing.py )."""
    origin = QPointF(120, 100)
    QApplication.sendEvent(
        editor.view.viewport(),
        QMouseEvent(
            QEvent.Type.MouseButtonPress,
            origin,
            origin,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        ),
    )


def focus_at(editor: Any, block_id: str, offset: int) -> None:
    """Click into the canvas (focus precondition), then pin the caret exactly.

    Order matters: the synthetic press lands wherever the hit-test puts it, so
    the explicit placement comes second - a user clicks, then arrow-keys.
    """
    press_caret(editor)
    place_caret(editor, block_id, offset)


def type_chars(editor: Any, text: str) -> None:
    """Send every character of ``text`` - no click, no caret settling.

    For the second and later runs in one session: a fresh mouse press would
    drag the caret back to where the click landed, which is not what a user
    does when they keep typing.
    """
    for ch in text:
        send(editor, char_key(ch))


def type_text(editor: Any, text: str, *, caret: str | None = "end") -> None:
    """Click into the canvas, settle the caret, then type every character.

    ``caret="end"`` presses End first - what a user does after clicking
    anywhere in the last line, and what makes the assertions deterministic
    regardless of where the synthetic press landed. ``caret=None`` keeps
    whatever the click (or an earlier Ctrl+A) left selected.
    """
    press_caret(editor)
    if caret == "end":
        send(editor, named_key(_END))
    elif caret == "start":
        send(editor, named_key(_HOME))
    type_chars(editor, text)


# ---------------------------------------------------------------------------
# Mount fixture
# ---------------------------------------------------------------------------


@pytest.fixture()
def build(qapp: Any) -> Iterator[Callable[..., Any]]:
    """Mount real shells (ribbon on by default) and tear everything down.

    Teardown mirrors the existing suites: ``EditorApp.destroy`` first, then the
    managed-surface assertion - a test that leaves a popover open fails here
    rather than poisoning the next one.
    """
    created: list[Any] = []

    def factory(**kwargs: Any) -> Any:
        kwargs.setdefault("view", ViewOptions(zoom=1.0))
        kwargs.setdefault("ribbon", True)
        document = kwargs.pop("doc", None)
        if document is None:
            document = doc_of("hello world")
        editor = mount_editor(document, **kwargs)
        created.append(editor)
        return editor

    yield factory
    for editor in created:
        editor.destroy()
        editor.window.hide()  # a test that showed its shell must not leave it up
    assert not has_open_surface(), "a test leaked an open managed surface"
    from PySide6.QtCore import QCoreApplication, QEvent

    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


# ---------------------------------------------------------------------------
# Dialog quarantine
# ---------------------------------------------------------------------------


@dataclass
class DialogWatch:
    """What the quarantine saw: every blocking entry point, in click order."""

    opened: list[str] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.opened)

    @property
    def kinds(self) -> list[str]:
        """Opened entry points, de-duplicated, in first-seen order."""
        seen: list[str] = []
        for name in self.opened:
            if name not in seen:
                seen.append(name)
        return seen


def _auto_submit(options: Any) -> None:
    """Drive ``solidwriting.ui.input_dialog.show_input_dialog``'s submit closure now.

    It is non-blocking, so the real payload builder (``_insert_dropdown_sdt``)
    would otherwise never run; handing back ``None`` leaves nothing open.
    """
    options.on_submit(options.initial or "One, Two")


@contextlib.contextmanager
def dialog_watch() -> Iterator[DialogWatch]:
    """Record + close every blocking dialog instead of running its event loop.

    The suite has no event loop: ``QDialog.exec`` and the ``QMessageBox`` /
    ``QFileDialog`` statics would hang the run. Same patch set as
    ``test_ribbon_command_table._quarantine`` (read it for the rationale of
    each target), plus the recording this suite reports on.
    """
    watch = DialogWatch()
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

    def rec(label: str, result: Any) -> Any:
        watch.opened.append(label)
        return result

    def submit_and_record(options: Any) -> None:
        watch.opened.append("show_input_dialog")
        _auto_submit(options)

    def file_dialog(label: str):
        return staticmethod(lambda *a, **k: rec(label, ("", "")))

    def color_dialog(*_a: Any, **_k: Any) -> Any:
        return rec("QColorDialog.getColor", None)

    def font_dialog(*_a: Any, **_k: Any) -> Any:
        return rec("QFontDialog.getFont", (None, False, False))

    def input_text(*_a: Any, **_k: Any) -> Any:
        return rec("QInputDialog.getText", ("", False))

    def input_int(*_a: Any, **_k: Any) -> Any:
        return rec("QInputDialog.getInt", (0, False))

    def input_double(*_a: Any, **_k: Any) -> Any:
        return rec("QInputDialog.getDouble", (0.0, False))

    def input_item(*_a: Any, **_k: Any) -> Any:
        return rec("QInputDialog.getItem", ("", False))

    def box_exec(self: Any, *_a: Any, **_k: Any) -> int:
        return int(rec(f"QMessageBox:{getattr(self, 'windowTitle', lambda: '')()}", 0))

    def box_open(self: Any, *_a: Any, **_k: Any) -> None:
        rec(f"QMessageBox:{getattr(self, 'windowTitle', lambda: '')()}", None)

    def box_static(label: str, result: Any):
        return staticmethod(lambda *a, **k: rec(label, result))

    def dialog_exec(self: Any, *_a: Any, **_k: Any) -> int:
        return int(rec(f"{type(self).__name__}.exec", 0))

    try:
        from solidwriting.ui import ribbon_commands

        patch(ribbon_commands, "show_input_dialog", submit_and_record)
        patch(QFileDialog, "getOpenFileName", file_dialog("QFileDialog.getOpenFileName"))
        patch(QFileDialog, "getOpenFileNames", file_dialog("QFileDialog.getOpenFileNames"))
        patch(QFileDialog, "getSaveFileName", file_dialog("QFileDialog.getSaveFileName"))
        patch(QColorDialog, "getColor", color_dialog)
        patch(QFontDialog, "getFont", font_dialog)
        patch(QInputDialog, "getText", input_text)
        patch(QInputDialog, "getInt", input_int)
        patch(QInputDialog, "getDouble", input_double)
        patch(QInputDialog, "getItem", input_item)
        patch(QMessageBox, "exec", box_exec)
        patch(QMessageBox, "open", box_open)
        _ok = QMessageBox.StandardButton.Ok
        _no = QMessageBox.StandardButton.No
        patch(QMessageBox, "information", box_static("QMessageBox.information", _ok))
        patch(QMessageBox, "warning", box_static("QMessageBox.warning", _ok))
        patch(QMessageBox, "critical", box_static("QMessageBox.critical", _ok))
        patch(QMessageBox, "question", box_static("QMessageBox.question", _no))
        patch(QMessageBox, "about", box_static("QMessageBox.about", None))
        patch(QDialog, "exec", dialog_exec)
        yield watch
    finally:
        for obj, name, owner, value in reversed(saved):
            if obj is owner:
                setattr(obj, name, value)
            else:
                delattr(obj, name)  # drop the shadow, revealing the inherited one


def new_top_levels(baseline: set[Any]) -> list[Any]:
    """Every top-level widget the block created (dialogs, popovers, panels)."""
    return list(set(QApplication.topLevelWidgets()) - baseline)


def sweep_top_levels(baseline: set[Any]) -> list[str]:
    """Close + hide everything opened since ``baseline``; return their names."""
    leaked: list[str] = []
    for widget in new_top_levels(baseline):
        leaked.append(type(widget).__name__)
        widget.close()
        widget.hide()
    return leaked


def close_surfaces(editor: Any) -> None:
    """Return the shell to a neutral state (surfaces, find bar, cell select)."""
    while close_top_surface():
        pass
    if editor is not None:
        editor.close_find()
        editor.runtime.cell_selection = None


# ---------------------------------------------------------------------------
# Clipboard
# ---------------------------------------------------------------------------


def seed_clipboard_payload(clipboard: Any, text: str = "hello") -> None:
    """Put a deterministic html+text payload on the clipboard (tests only).

    Paste reads the REAL system clipboard, so a sweep that clicks
    ``Paste`` must find something specific rather than whatever the developer
    last copied. Both flavors are set together, exactly like
    ``solidwriting.ui.clipboard_adapter.mime_from_flavors``,
    through ``setData`` so no ``QMimeData`` ownership question is left to
    ``setText``.
    """
    mime = QMimeData()
    mime.setHtml(f"<p>{text}</p>")
    mime.setText(text)
    clipboard.setMimeData(mime)


@contextlib.contextmanager
def clipboard_guard() -> Iterator[Any]:
    """Save the system clipboard on entry, restore it on exit - always.

    The clipboard group writes the REAL system clipboard now, so the ribbon sweep and the
    dead-end detector both paste/cut through it. Proving that must never leave the user's
    clipboard replaced by a sentinel (or by the sweep's own payload), hence the guard.
    """
    clipboard = QApplication.clipboard()
    previous = clipboard.mimeData()
    saved: dict[str, bytes] = {}
    if previous is not None:
        saved = {fmt: bytes(previous.data(fmt).data()) for fmt in previous.formats()}
    try:
        yield clipboard
    finally:
        if saved:
            restored = QMimeData()
            for fmt, blob in saved.items():
                restored.setData(fmt, blob)
            clipboard.setMimeData(restored)
        else:
            clipboard.clear()


# ---------------------------------------------------------------------------
# Async open
# ---------------------------------------------------------------------------


def wait_for_open(editor: Any, qapp: Any, timeout: float = 15.0) -> bool:
    """Pump the Qt loop until the docx import worker has applied its result.

    ``EditorApp.open_docx_path_async`` hands the parse to a daemon thread and
    returns immediately. A test that fires Ctrl+O or clicks File > Open must
    therefore drive the loop before it can assert the new title or document.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if editor._open_worker is None:
            qapp.processEvents()
            return True
        time.sleep(0.01)
    return editor._open_worker is None


# ---------------------------------------------------------------------------
# Visual sanity
# ---------------------------------------------------------------------------


def paint_ready(editor: Any, qapp: Any, *, size: tuple[int, int] = (1200, 800)) -> QImage:
    """Show the shell at a known size, pump the event queue, grab one frame.

    Offscreen, a freshly mounted view has nothing painted until the window is
    shown and the resize/paint events have run - and the frame a test grabs
    depends on the viewport size (a page wider than the viewport clips its own
    glyphs away). Doing it the same way everywhere is what makes the visual
    assertions reproducible.
    """
    editor.window.resize(*size)
    editor.window.show()
    for _ in range(10):
        qapp.processEvents()
    editor.view.repaint()
    qapp.processEvents()
    editor.view.layer.flush()
    return editor.view.snapshot()


def image_has_color(image: QImage, color: str, *, step: int = 4) -> bool:
    """True when ``color`` (``"#rrggbb"``) appears anywhere in the grab.

    Sampled on a coarse grid: the regions a theme colour owns (canvas, gutter,
    page) are far larger than the step, so a miss would mean the colour is
    genuinely absent.
    """
    target = QColor(color).rgb()
    for y in range(0, image.height(), step):
        for x in range(0, image.width(), step):
            if image.pixelColor(x, y).rgb() == target:
                return True
    return False


def image_stats(image: QImage, *, step: int = 2) -> tuple[int, int]:
    """``(distinct RGB colours, dark pixels)`` sampled on a grid.

    A blank/unpainted surface comes back as 1 colour and 0 dark pixels; a real
    page render (white paper + shadow + black glyphs) is in the dozens of
    colours with a large dark count. ``step`` keeps 800x600 grabs cheap.
    """
    colors: set[tuple[int, int, int]] = set()
    dark = 0
    for y in range(0, image.height(), step):
        for x in range(0, image.width(), step):
            color = image.pixelColor(x, y)
            colors.add((color.red(), color.green(), color.blue()))
            if color.lightness() < 80:
                dark += 1
    return len(colors), dark


# ---------------------------------------------------------------------------
# The ribbon sweep (the real-life "click everything" pass)
# ---------------------------------------------------------------------------


@dataclass
class SweepResult:
    """One full ribbon pass, reported per tab (the suite's ribbon tally)."""

    #: ``tab_id -> {"enabled": n, "dispatched": n, "disabled": n}``
    per_tab: dict[str, dict[str, int]] = field(default_factory=dict)
    #: ``f"{item_id}: {type}: {message}"`` for every handler that raised.
    raised: list[str] = field(default_factory=list)
    #: Entry points the quarantine caught, in click order.
    dialogs: list[str] = field(default_factory=list)
    #: ``RibbonController.unavailable`` after the pass.
    unavailable: list[tuple[str, str]] = field(default_factory=list)
    #: Top-level widgets the pass opened (names); the cleanup closes them all.
    toplevels_swept: list[str] = field(default_factory=list)
    #: Top-levels still VISIBLE after that cleanup - must be empty.
    left_open: list[str] = field(default_factory=list)
    #: Item ids that reached ``Runtime.dispatch``.
    dispatched_ids: list[str] = field(default_factory=list)

    @property
    def enabled(self) -> int:
        return sum(t["enabled"] for t in self.per_tab.values())

    @property
    def dispatched(self) -> int:
        return sum(t["dispatched"] for t in self.per_tab.values())

    @property
    def disabled(self) -> int:
        return sum(t["disabled"] for t in self.per_tab.values())


def sweep_ribbon(editor: Any) -> SweepResult:
    """Click every ENABLED ribbon button once, tab by tab, quarantined.

    A faithful user pass: select a range first (so the format/clipboard commands apply), seed
    one edit so undo/redo have something to pop, then run each button and immediately restore
    the document, the selection and any surface it opened - the shape of
    ``test_ribbon_command_table._no_enabled_button_is_a_dead_end``, re-cut as a per-tab tally
    for the final report rather than as a dead-end detector.
    """
    with clipboard_guard() as clipboard:
        seed_clipboard_payload(clipboard)
        return _sweep_ribbon(editor)


def _sweep_ribbon(editor: Any) -> SweepResult:
    """The sweep body - clipboard already guarded and seeded (see the wrapper)."""
    controller = editor._ribbon_ctl
    controller.sync_toolbar()  # applies every enable() predicate

    empty = {t: {"enabled": 0, "dispatched": 0, "disabled": 0} for t in controller.tabs()}
    result = SweepResult(per_tab=empty)
    dispatched = 0
    original_dispatch = editor.runtime.dispatch

    def counting_dispatch(cmd: Any) -> None:
        nonlocal dispatched
        dispatched += 1
        original_dispatch(cmd)

    editor.runtime.dispatch = counting_dispatch
    baseline = set(QApplication.topLevelWidgets())
    try:
        # A range selection makes the format/clipboard commands apply; one
        # pre-seeded edit gives file.undo.undo / redo something to pop.
        editor.runtime.selection = DocSelection(
            anchor=DocPosition(block_id="p0", offset=11),
            focus=DocPosition(block_id="p0", offset=11),
        )
        original_dispatch(insert_text("z"))
        with dialog_watch() as watch:
            for tab_id in controller.tabs():
                editor.ribbon.show_tab(tab_id)
                for group_id in controller.groups(tab_id):
                    for item_id in controller.items(group_id):
                        node = controller.items_by_id.get(item_id)
                        if node is None or not node.is_button:
                            continue
                        if not node.widget.isEnabled():
                            result.per_tab[tab_id]["disabled"] += 1
                            continue
                        result.per_tab[tab_id]["enabled"] += 1
                        before = dispatched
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
                        except Exception as exc:  # noqa: BLE001 - the point of the sweep
                            result.raised.append(f"{item_id}: {type(exc).__name__}: {exc}")
                        finally:
                            editor.runtime.doc = saved_doc
                            editor.runtime.selection = saved_sel
                            close_surfaces(editor)
                        if dispatched > before:
                            result.per_tab[tab_id]["dispatched"] += 1
                            result.dispatched_ids.append(item_id)
            result.dialogs = list(watch.opened)
    finally:
        editor.runtime.dispatch = original_dispatch
        result.toplevels_swept = sweep_top_levels(baseline)
        close_surfaces(editor)
        result.left_open = [
            type(w).__name__ for w in new_top_levels(baseline) if w.isVisible()
        ]
    result.unavailable = list(controller.unavailable)
    return result
