# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""``Insert image from your device`` inserts a real image.

Harness: session ``qapp`` (tests/conftest.py), the shared ``build`` fixture,
``monkeypatch`` for the file dialog (``e2e_helpers.dialog_watch`` CANCELS the
picker - it answers ``("", "")`` - so a test that needs a successful pick
patches ``QFileDialog.getOpenFileName`` itself), and an autouse fixture that
keeps the session registry empty on both sides of every test."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from e2e_helpers import build as build
from e2e_helpers import place_caret, press_caret
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QFileDialog

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import RunImportOpts
from solidwriting.formats.export_pipeline import run_export
from solidwriting.model.document import ImageBlock
from solidwriting.model.persist_media import media_id_for_bytes
from solidwriting.ui import ribbon_commands
from solidwriting.ui.image_registry import (
    clear_images,
    image_bytes,
    media_src,
    register_image_bytes,
    registered_images,
    resolve_image,
)

#: The item id the Insert tab registers the picker button under.
IMAGE_BUTTON = "insert.illustrations.insert-image-from-your-device"


@pytest.fixture(autouse=True)
def _fresh_registry() -> Iterator[None]:
    """Every test starts (and ends) with an empty session image registry."""
    clear_images()
    yield
    clear_images()


def _png(tmp_path: Path, name: str, width: int, height: int) -> tuple[Path, bytes]:
    """A real PNG on disk - the native picker hands back a PATH, not bytes."""
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor("#3366cc"))
    path = tmp_path / name
    assert image.save(str(path)), f"Qt could not write {path}"
    return path, path.read_bytes()


def _pick(monkeypatch: pytest.MonkeyPatch, paths: Sequence[Path]) -> None:
    """Point ``QFileDialog.getOpenFileName`` at ``paths``, in order."""
    remaining = list(paths)

    def _open(*_args: Any, **_kwargs: Any) -> tuple[str, str]:
        return (str(remaining.pop(0)), "PNG image") if remaining else ("", "")

    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(_open))


def _insert_via_ribbon(editor: Any, clicks: int = 1) -> None:
    """Click Insert ▸ ``Insert image from your device`` - one pick per click."""
    editor.ribbon.button("insert").click()
    assert editor.ribbon.active_tab == "insert"
    button = editor._ribbon_ctl.items_by_id[IMAGE_BUTTON].widget
    for _ in range(clicks):
        button.click()


def _images(editor: Any) -> list[ImageBlock]:
    """Every top-level image block of the live document."""
    return [b for b in editor.runtime.doc.blocks if isinstance(b, ImageBlock)]


def test_insert_image_from_your_device_inserts_a_real_image(
    build: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Insert image from your device inserts a real image."""
    wide, wide_bytes = _png(tmp_path, "wide.png", 600, 200)
    small, small_bytes = _png(tmp_path, "small.png", 300, 100)
    _pick(monkeypatch, [wide, small])
    editor = build()
    press_caret(editor)
    place_caret(editor, "p0", 5)

    _insert_via_ribbon(editor, clicks=2)

    # One block per pick - the in-cell dispatch (insertImageInCell) is the
    # no-op half here, because the caret is not inside a cell .
    images = _images(editor)
    assert len(images) == 2

    by_media = {b.media_id: b for b in images}
    wide_id = media_id_for_bytes(wide_bytes)
    small_id = media_id_for_bytes(small_bytes)
    assert set(by_media) == {wide_id, small_id}

    capped = by_media[wide_id]
    assert (capped.width_px, capped.height_px) == (480.0, 160.0)
    assert capped.src == media_src(wide_id)
    assert image_bytes(capped.src) == wide_bytes  # registered, not just named

    native = by_media[small_id]
    assert (native.width_px, native.height_px) == (300.0, 100.0)

    resolved = resolve_image(capped.src)
    assert resolved is not None and resolved.complete
    assert (resolved.natural_width, resolved.natural_height) == (600.0, 200.0)


def test_image_roundtrip_through_export(
    build: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Image roundtrip through export."""
    path, payload = _png(tmp_path, "round.png", 64, 48)
    _pick(monkeypatch, [path])
    editor = build()
    press_caret(editor)
    place_caret(editor, "p0", 5)
    _insert_via_ribbon(editor)
    assert len(_images(editor)) == 1

    filled = run_export(editor.runtime.doc, "docx", registered_images())
    assert not [w for w in filled.warnings if w.code == "image-unresolved"]
    result = run_import(filled.bytes, opts=RunImportOpts(collect_media_bytes=True))
    assert len(result.media) == 1
    assert result.media[0].bytes == payload
    imported = [b for b in result.doc.blocks if isinstance(b, ImageBlock)]
    assert len(imported) == 1
    assert imported[0].src == result.media[0].src

    # Control: the same document exported WITHOUT the map has nothing to
    # embed - ``resolve_images`` swallows the failed read, warns, and the
    # re-import comes back with no image at all.
    bare = run_export(editor.runtime.doc, "docx")
    assert [w.code for w in bare.warnings] == ["image-unresolved"]
    dropped = run_import(bare.bytes, opts=RunImportOpts(collect_media_bytes=True))
    assert dropped.media == ()
    assert not [b for b in dropped.doc.blocks if isinstance(b, ImageBlock)]


def test_minibar_picture_button_inserts_an_image(
    build: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Minibar picture button inserts an image."""
    path, payload = _png(tmp_path, "minibar.png", 320, 180)
    _pick(monkeypatch, [path])
    opened: list[list[Any]] = []
    monkeypatch.setattr(
        ribbon_commands,
        "show_context_menu",
        lambda _x, _y, entries, **_kw: opened.append(list(entries)),
    )
    editor = build()
    press_caret(editor)
    place_caret(editor, "p0", 5)

    insert_btn = editor._ribbon_ctl._minibar_insert_btn
    assert insert_btn is not None  # build_minibar runs with the ribbon
    insert_btn.click()

    assert len(opened) == 1
    pictures = [e for e in opened[0] if getattr(e, "label", None) == "Picture…"]
    assert len(pictures) == 1, [getattr(e, "label", None) for e in opened[0]]
    pictures[0].on_click()

    images = _images(editor)
    assert len(images) == 1
    assert images[0].media_id == media_id_for_bytes(payload)
    assert (images[0].width_px, images[0].height_px) == (320, 180)


def test_unregistered_media_src_resolves_to_none(tmp_path: Path) -> None:
    """The paint contract (``solidwriting.ui.scene`` installs ``resolve_image`` when no
    resolver is given): only REGISTERED srcs decode - anything else answers
    ``None``, the same value ``image_resolver=None`` produced before, so every
    reference that paints image placeholders still does."""
    assert resolve_image(media_src("not-registered")) is None

    # Registered bytes that are not a bitmap stay on the placeholder path too.
    assert resolve_image(register_image_bytes(b"not a bitmap")) is None

    path, payload = _png(tmp_path, "registry.png", 64, 48)
    src = register_image_bytes(payload)
    assert resolve_image(src) is not None

    clear_images()  
    assert resolve_image(src) is None
