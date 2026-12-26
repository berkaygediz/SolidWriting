# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the one-frame key to model to layout flow."""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import dataclass
from typing import Any

import pytest
from PySide6.QtCore import QEvent, QMimeData, Qt
from PySide6.QtGui import QInputMethodEvent, QKeyEvent

from solidwriting.editor.commands import (
    delete_backward,
    insert_fragment,
    insert_text,
    split_paragraph,
)
from solidwriting.editor.runtime import EditorRuntime, RuntimeSeams
from solidwriting.input.clipboard import ClipboardFlavors, extract_fragment, html_to_fragment
from solidwriting.input.ime_proxy import (
    CompositionController,
    ImeProxyDeps,
    PastePayload,
    create_ime_proxy,
)
from solidwriting.input.keymap import KeyEventLike, KeymapDeps, create_keymap_handler
from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.layout_tree import PlacedBlock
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
from solidwriting.model.text import block_by_id, text_of_runs
from solidwriting.ui.clipboard_adapter import (
    fragment_from_mime,
    mime_from_flavors,
    payload_from_mime,
    read_clipboard_fragment,
    read_clipboard_payload,
    write_clipboard_flavors,
    write_clipboard_fragment,
)
from solidwriting.ui.ime_adapter import create_ime_adapter
from solidwriting.ui.key_adapter import qkey_to_key_event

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


def para(block_id: str, text: str) -> Paragraph:
    """A single-run paragraph."""
    return Paragraph(id=block_id, revision=0, runs=(Run(text=text, style=CHAR),), style=PARA)


def qkey(
    key: int,
    *,
    mods: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
    vk: int = 0,
    text: str = "",
) -> QKeyEvent:
    """A synthetic key press (9-arg PySide6 6.11 ctor - see test_qt_key_adapter)."""
    return QKeyEvent(QEvent.Type.KeyPress, key, mods, vk, vk, 0, text, False, 1)


def ime(preedit: str = "", commit: str = "") -> QInputMethodEvent:
    """A synthetic method event (``setCommitString`` for the commit flavour)."""
    event = QInputMethodEvent(preedit, [])
    if commit:
        event.setCommitString(commit)
    return event


def block_text(block: PlacedBlock) -> str:
    """Every fragment of every line of a placed block."""
    return "".join(f.text for line in block.lines for f in line.fragments)


@dataclass(frozen=True, slots=True)
class FrameCounters:
    """What ONE frame's input produced."""

    layout_passes: int  # engine.layout() calls (the relayout seam)
    paint_inputs: int  # paint.set_tree calls
    notifications: int  # notify_change calls ( /)


class FrameHost:
    """The input seams wired into one runtime + one layout engine."""

    def __init__(self, text: str = "hello world") -> None:
        self.layout_passes = 0
        self.paint_inputs = 0
        self.notifications = 0
        self.engine = create_layout_engine()
        self.doc = Document(section=SECTION, blocks=(para("p0", text),))
        self.tree = self.engine.layout(self.doc)  # startup layout, not a frame
        seams = RuntimeSeams(relayout=self._relayout, notify_change=self._notify_change)
        self.runtime = EditorRuntime(self.doc, seams=seams)
        self.controller = CompositionController(
            commit=self.runtime.commit,
            dispatch=self.runtime.dispatch,
            delete_backward=delete_backward,
            insert_text=insert_text,
        )
        self.proxy = create_ime_proxy(
            ImeProxyDeps(
                on_insert_text=lambda data: self.runtime.dispatch(insert_text(data)),
                on_delete_backward=lambda: self.runtime.dispatch(delete_backward()),
                on_delete_forward=lambda: None,
                on_split_paragraph=lambda: self.runtime.dispatch(split_paragraph()),
                on_paste=self.paste,
                on_composition_start=lambda: self.controller.start(
                    lambda: self.runtime.selection
                ),
                on_composition_update=lambda data: self.controller.update(
                    self.runtime.doc, data
                ),
                on_composition_end=self.controller.end,
            )
        )
        self.adapter = create_ime_adapter(self.proxy)
        self.handle_key = create_keymap_handler(
            KeymapDeps(
                dispatch=self.runtime.dispatch,
                undo=self.runtime.undo,
                redo=self.runtime.redo,
                toggle_style=self.runtime.toggle_style,
            )
        )

    # --- seams ---------------------------------------------------------------

    def _relayout(self, doc: Document) -> None:
        self.layout_passes += 1
        self.tree = self.engine.layout(doc)
        self.paint_inputs += 1  

    def _notify_change(self) -> None:
        self.notifications += 1

    # --- input (the Qt-side gestures) -----------------------------------------

    def press(self, event: QKeyEvent) -> KeyEventLike:
        """A key press through the adapter + keymap."""
        record = qkey_to_key_event(event)
        self.handle_key(record)
        return record

    def type_text(self, data: str) -> None:
        self.proxy.handle_input("insert_text", data=data)

    def paste(self, payload: PastePayload) -> None:
        """Paste."""
        if payload.html:
            fragment = html_to_fragment(payload.html)
            if fragment is not None:
                self.runtime.dispatch(insert_fragment(fragment))
                return
        if not payload.text:
            return
        parts = payload.text.replace("\r\n", "\n").split("\n")
        self.runtime.dispatch(insert_text(parts[0], "paste"))
        for part in parts[1:]:
            self.runtime.dispatch(split_paragraph())
            if part:
                self.runtime.dispatch(insert_text(part, "paste"))

    def method_event(self, event: QInputMethodEvent) -> None:
        """A Qt method event through the IME adapter."""
        self.adapter.handle(event)

    def select(self, offset: int) -> None:
        p = DocPosition(block_id="p0", offset=offset)
        self.runtime.selection = DocSelection(anchor=p, focus=p)
        self.runtime.cell_selection = None
        self.runtime.pending_style = None
        self.notifications += 1  # notify_change

    # --- frame boundary --------------------------------------------------------

    def flush(self) -> FrameCounters:
        """Close the frame: report and reset the counters accumulated so far.

        Nothing is deferred in the implementation (see the module docstring), so this is
        a counter read - the accounting itself is what the tests pin.
        """
        counters = FrameCounters(
            layout_passes=self.layout_passes,
            paint_inputs=self.paint_inputs,
            notifications=self.notifications,
        )
        self.layout_passes = 0
        self.paint_inputs = 0
        self.notifications = 0
        return counters

    # --- assertions helpers -----------------------------------------------------

    @property
    def text(self) -> str:
        """The live document's paragraph text."""
        block = block_by_id(self.runtime.doc, "p0")
        assert isinstance(block, Paragraph)
        return text_of_runs(block.runs)

    @property
    def tree_text(self) -> str:
        """The laid-out text (the engine's view of the model)."""
        assert self.tree.pages
        return "".join(block_text(b) for b in self.tree.pages[0].blocks)


# ---------------------------------------------------------------------------


def test_a_chord_key_reaches_the_model_and_the_layout_within_one_frame() -> None:
    """Ctrl+Z (a synthetic ``QKeyEvent``) → undo → ONE layout + ONE set_tree.

→ ``after_mutation`` → ``relayout`` - all synchronous,
    so the frame that received the key already carries the new tree."""
    h = FrameHost("hello world")
    h.select(11)
    h.flush()  # the caret move is its own, layout-free frame
    h.type_text("!")  # an edit to undo
    assert h.flush() == FrameCounters(1, 1, 1)  # the typing frame, now closed

    record = h.press(qkey(int(Qt.Key.Key_Z), mods=Qt.KeyboardModifier.ControlModifier, vk=0x5A))
    assert record.prevented_default  # the chord was claimed

    counters = h.flush()
    assert counters == FrameCounters(1, 1, 1)  # key → model → layout, same frame
    assert h.text == "hello world" and h.tree_text == "hello world"
    assert h.runtime.can_undo is False


def test_a_qt_method_event_reaches_the_model_and_the_layout_within_one_frame() -> None:
    """One ``QInputMethodEvent`` (preview) → model + tree inside the SAME frame."""
    h = FrameHost("abc")
    h.select(0)
    h.flush()
    h.method_event(ime(preedit="に"))
    counters = h.flush()
    assert counters == FrameCounters(1, 1, 1)
    assert h.text == "にabc" and h.tree_text == "にabc"  # preview visible in the tree
    assert h.runtime.can_undo is False  # transient frames stay out of the undo stack


def test_plain_typing_reaches_the_model_and_the_layout_within_one_frame() -> None:
    """The text-input path frames like a key."""
    h = FrameHost("ab")
    h.select(2)
    h.flush()
    h.type_text("c")
    counters = h.flush()
    assert counters == FrameCounters(1, 1, 1)
    assert h.text == "abc" and h.tree_text == "abc"


def test_a_key_the_keymap_does_not_claim_queues_nothing_for_the_frame() -> None:
    h = FrameHost("abc")
    h.select(0)
    h.flush()
    record = h.press(qkey(int(Qt.Key.Key_Escape), vk=0x1B))
    assert not record.prevented_default
    assert h.flush() == FrameCounters(0, 0, 0)


def test_two_edits_before_the_frame_boundary_each_lay_out_on_their_own() -> None:
    """
    Two edits in one frame produce two engine passes and two ``set_tree`` calls,
    in commit order.
    """
    h = FrameHost("ab")
    h.select(2)
    h.flush()
    h.type_text("c")
    h.type_text("d")
    counters = h.flush()
    assert counters == FrameCounters(2, 2, 2)
    assert h.text == h.tree_text == "abcd"


def test_the_undo_frame_repaints_the_restored_text() -> None:
    """One frame after the edit: the tree is rebuilt from the UNDO'd model."""
    h = FrameHost("ab")
    h.select(2)
    h.type_text("c")
    assert h.tree_text == "abc"
    h.flush()
    h.press(qkey(int(Qt.Key.Key_Z), mods=Qt.KeyboardModifier.ControlModifier, vk=0x5A))
    counters = h.flush()
    assert counters.layout_passes == 1 and counters.paint_inputs == 1
    assert h.text == "ab" and h.tree_text == "ab"  # the tree carries the undone text


def test_a_caret_move_refreshes_selection_but_never_lays_out() -> None:
    """
    Only ``refresh_selection_visuals``/``notify_change`` run - the frame carries
    a notification and zero engine work.
    """
    h = FrameHost("abc")
    h.flush()
    h.select(2)
    counters = h.flush()
    assert counters == FrameCounters(0, 0, 1)
    assert h.runtime.selection is not None and h.runtime.selection.focus.offset == 2


def test_every_layout_pass_in_a_mixed_frame_paired_with_exactly_one_paint_input() -> None:
    """The ``relayout`` invariant : one layout ⇒ one set_tree.

A chord edit, plain typing and a composition preview run back-to-back
    before the boundary; the counts stay paired 1:1."""
    h = FrameHost("ab")
    h.select(2)
    h.flush()
    h.type_text("c")  # text-input path
    h.method_event(ime(preedit="に"))  # composition preview
    h.press(qkey(int(Qt.Key.Key_B), mods=Qt.KeyboardModifier.ControlModifier, vk=0x42))  # chord
    counters = h.flush()
    assert counters.layout_passes > 0
    assert counters.layout_passes == counters.paint_inputs
    assert counters.notifications >= 2  # typing + preview + (the chord's toggle)


# ---------------------------------------------------------------------------


@pytest.fixture(scope="module", autouse=True)
def _release_the_clipboard_before_teardown(qapp: Any) -> Generator[None]:
    """Save → yield → put the clipboard back, so the gate's EXIT CODE stays green.

    The two clipboard tests below hand a ``QMimeData`` to the REAL ``QClipboard``. Two probes
    on this machine (PySide6 6.11.2) forced this fixture:
    """
    clipboard = qapp.clipboard()
    previous = clipboard.mimeData()
    saved: dict[str, bytes] = {}
    if previous is not None:
        saved = {fmt: bytes(previous.data(fmt)) for fmt in previous.formats()}
    yield
    if saved:
        restored = QMimeData()
        for fmt, blob in saved.items():
            restored.setData(fmt, blob)
        clipboard.setMimeData(restored)
    else:
        clipboard.clear()


def test_both_clipboard_flavors_travel_together_through_qmime_data() -> None:
    """
    together (the HTML flavor is what keeps styles on paste into OOXML/Docs)."""
    flavors = ClipboardFlavors(html="<p>hi</p>", text="hi")
    mime = mime_from_flavors(flavors)
    assert (mime.html(), mime.text()) == ("<p>hi</p>", "hi")
    assert payload_from_mime(mime) == PastePayload(html="<p>hi</p>", text="hi")


def test_an_absent_flavor_reads_back_as_none_exactly_like_reference_falsy_data() -> None:
    text_only = QMimeData()
    text_only.setText("only")
    assert payload_from_mime(text_only) == PastePayload(html=None, text="only")
    assert fragment_from_mime(text_only) is None  #: no html ⇒ plain pass
    html_only = QMimeData()
    html_only.setHtml("<p>x</p>")
    assert payload_from_mime(html_only).text is None  # Qt does NOT synthesize text/plain


def test_a_copied_fragment_round_trips_through_the_system_clipboard(qapp: Any) -> None:
    """
    Round-trip loss to remember: ``line-height``/spacing do NOT survive
    ``html → fragment`` (only ``text-align`` is read from block styles), so the
    assertion is on the TEXT content and the flavor pair.
    """
    source = extract_fragment(
        (para("p0", "copied text"),),
        DocPosition(block_id="p0", offset=0),
        DocPosition(block_id="p0", offset=11),
    )
    clip = qapp.clipboard()
    write_clipboard_fragment(clip, source)
    back = read_clipboard_fragment(clip)
    assert back is not None
    assert "".join(r.text for b in back.blocks for r in b.runs) == "copied text"
    payload = read_clipboard_payload(clip)
    assert payload.text == "copied text"
    assert payload.html is not None and "copied text" in payload.html


def test_a_clipboard_paste_reaches_the_model_and_the_layout_within_one_frame(
    qapp: Any,
) -> None:
    """A paste reaches the model and the layout within one frame."""
    h = FrameHost("ab")
    h.select(2)
    h.flush()
    write_clipboard_flavors(qapp.clipboard(), ClipboardFlavors(html="<p>cd</p>", text="cd"))
    payload = read_clipboard_payload(qapp.clipboard())
    h.proxy.handle_input("paste", html=payload.html, text=payload.text)
    counters = h.flush()
    assert counters == FrameCounters(1, 1, 1)
    assert h.text == h.tree_text == "abcd"
    assert h.runtime.can_undo is True  # origin "paste" lands on the undo stack
