# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Interaction semantics for an inline image imported from a synthetic ODT.

A ``draw:frame`` with ``text:anchor-type="as-char"`` becomes a paragraph run
whose text is one U+FFFC placeholder and whose character style carries the
``InlineImage`` payload. The placeholder is one UTF-16 code unit, so the
product treats the picture as text-flow content: Backspace/Delete next to it
removes the whole object, a selection across it deletes it with the range, and
undo restores the payload. This file pins those gestures; it does not claim
object-frame selection, drag or resize support for inline pictures.
"""

from io import BytesIO
from pathlib import Path
from typing import Any
from zipfile import ZipFile

from e2e_helpers import build as build
from e2e_helpers import char_key, named_key, paragraph_texts, place_caret, send
from PySide6.QtCore import Qt
from test_odt_import import PNG_1PX, _content, _odt_package

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import RunImportOpts
from solidwriting.formats.export_pipeline import run_export
from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.geometry import hit_test, hit_test_selectable_object
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.image_registry import clear_images

_CTRL = Qt.KeyboardModifier.ControlModifier
_BACKSPACE = int(Qt.Key.Key_Backspace)
_DELETE = int(Qt.Key.Key_Delete)


def _install_mixed_image(build: Any) -> Any:
    """Mount an editor holding ``before<image>after`` from synthetic ODT bytes."""
    content = _content(
        '<text:p>before<draw:frame text:anchor-type="as-char" '
        'svg:width="0.6in" svg:height="0.6in"><draw:image '
        'xlink:href="Pictures/synthetic.png" draw:mime-type="image/png"/>'
        "</draw:frame>after</text:p>"
    )
    result = run_import(
        _odt_package(content, parts={"Pictures/synthetic.png": PNG_1PX}),
        opts=RunImportOpts(collect_media_bytes=True),
    )
    editor = build()
    editor._install_import_result(result, Path("synthetic.odt"))
    return editor


def test_backspace_after_imported_inline_image_removes_it_and_undo_restores(
    build: Any,
) -> None:
    clear_images()
    try:
        editor = _install_mixed_image(build)
        paragraph = editor.runtime.doc.blocks[0]
        assert paragraph_texts(editor) == ["before\ufffcafter"]
        original = paragraph.runs[1].style.inline_image
        assert original is not None

        before = run_export(
            editor.runtime.doc, "odt", images={original.src: PNG_1PX}
        )
        with ZipFile(BytesIO(before.bytes)) as archive:
            assert any(
                name.startswith("Pictures/") for name in archive.namelist()
            ), "the export mapping did not package the original picture"

        place_caret(editor, paragraph.id, 7)
        send(editor, named_key(_BACKSPACE, text="\x08"))

        assert paragraph_texts(editor) == ["beforeafter"]
        assert all(
            run.style.inline_image is None
            for run in editor.runtime.doc.blocks[0].runs
        ), "backspace left the image payload on a text run"

        exported = run_export(
            editor.runtime.doc, "odt", images={original.src: PNG_1PX}
        )
        with ZipFile(BytesIO(exported.bytes)) as archive:
            pictures = [
                name
                for name in archive.namelist()
                if name.startswith("Pictures/")
            ]
        assert pictures == [], "a deleted inline image was packaged again"

        send(
            editor,
            named_key(
                int(Qt.Key.Key_Z), mods=_CTRL, vk=0x5A, text="\x1a"
            ),
        )

        restored = editor.runtime.doc.blocks[0]
        assert paragraph_texts(editor) == ["before\ufffcafter"]
        images = [
            run.style.inline_image
            for run in restored.runs
            if run.style.inline_image is not None
        ]
        assert images == [original]
    finally:
        clear_images()


def test_delete_forward_before_imported_inline_image_removes_it(build: Any) -> None:
    clear_images()
    try:
        editor = _install_mixed_image(build)
        paragraph = editor.runtime.doc.blocks[0]
        place_caret(editor, paragraph.id, 6)

        send(editor, named_key(_DELETE, text="\x7f"))

        assert paragraph_texts(editor) == ["beforeafter"]
        assert all(
            run.style.inline_image is None
            for run in editor.runtime.doc.blocks[0].runs
        )
    finally:
        clear_images()


def test_typing_over_selection_containing_imported_inline_image_replaces_it(
    build: Any,
) -> None:
    clear_images()
    try:
        editor = _install_mixed_image(build)
        paragraph = editor.runtime.doc.blocks[0]
        editor.set_selection(
            DocSelection(
                anchor=DocPosition(block_id=paragraph.id, offset=3),
                focus=DocPosition(block_id=paragraph.id, offset=8),
            )
        )

        send(editor, char_key("X"))

        assert paragraph_texts(editor) == ["befXfter"]
        assert all(
            run.style.inline_image is None
            for run in editor.runtime.doc.blocks[0].runs
        )
    finally:
        clear_images()


def test_imported_inline_image_click_is_a_caret_hit_not_an_object_selection(
    build: Any,
) -> None:
    """The picture is text-flow content: a click maps to a caret edge.

    Block images and anchored shapes expose an object frame; an as-character
    picture does not. Clicking its left half asks for the offset before the
    placeholder, its right half for the offset after it.
    """
    clear_images()
    try:
        editor = _install_mixed_image(build)
        paragraph = editor.runtime.doc.blocks[0]
        tree = create_layout_engine().layout(editor.runtime.doc)
        block = tree.pages[0].blocks[0]
        line = block.lines[0]
        fragment = next(
            item for item in line.fragments if item.style.inline_image is not None
        )
        y = block.y + line.y + line.height / 2
        left = block.x + fragment.x + 0.25
        right = block.x + fragment.x + fragment.width - 0.25

        assert hit_test_selectable_object(tree, 0, left, y) is None
        assert (
            hit_test_selectable_object(
                tree, 0, block.x + fragment.x + fragment.width / 2, y
            )
            is None
        )
        assert hit_test(tree, 0, left, y) == DocPosition(paragraph.id, 6)
        assert hit_test(tree, 0, right, y) == DocPosition(paragraph.id, 7)
    finally:
        clear_images()
