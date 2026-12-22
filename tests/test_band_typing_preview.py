# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""A simple band edit can preview without waiting for full reflow."""

from dataclasses import replace
from typing import Any

import pytest
from e2e_helpers import CHAR, char_key, doc_of, send
from e2e_helpers import build as build

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.geometry import BandScope, caret_rect
from solidwriting.model.document import Run
from solidwriting.model.position import DocPosition


@pytest.mark.parametrize("band", ("header", "footer"))
def test_band_typing_preview_matches_scratch(build: Any, band: str) -> None:
    body = doc_of("Body")
    paragraph = replace(body.blocks[0], id="band", runs=(Run(text="Hello", style=CHAR),))
    doc = replace(body, section=replace(body.section, **{band: (paragraph,)}))
    editor = build(doc=doc)
    scope = BandScope(band=band, page_index=0)
    editor.set_band_story(scope)
    edited = replace(paragraph, revision=1, runs=(Run(text="Hello world", style=CHAR),))
    editor.runtime.doc = replace(doc, section=replace(doc.section, **{band: (edited,)}))
    editor.runtime.last_edit_new_paragraphs = {edited.id: edited}
    editor._layout_complete = False
    editor._caret_preview_pending = True

    position = DocPosition(block_id="band", offset=11)
    preview_caret = editor._preview_caret(position)
    preview_tree = editor.view.layer._tree
    scratch = create_layout_engine().layout(editor.runtime.doc)
    assert preview_caret == caret_rect(scratch, position, scope)
    assert preview_caret is not None
    assert getattr(preview_tree.pages[0], band) == getattr(scratch.pages[0], band)
    assert editor.tree is not preview_tree
    assert getattr(editor.tree.pages[0], band)[0].text_len == 5


@pytest.mark.parametrize("band", ("header", "footer"))
def test_band_preview_falls_back_on_reflow(build: Any, band: str) -> None:
    body = doc_of("Body")
    paragraph = replace(body.blocks[0], id="band", runs=(Run(text="Hello", style=CHAR),))
    doc = replace(body, section=replace(body.section, **{band: (paragraph,)}))
    editor = build(doc=doc)
    editor.set_band_story(BandScope(band=band, page_index=0))
    edited = replace(paragraph, revision=1, runs=(Run(text="Long words " * 200, style=CHAR),))
    editor.runtime.doc = replace(doc, section=replace(doc.section, **{band: (edited,)}))
    editor.runtime.last_edit_new_paragraphs = {edited.id: edited}
    editor._layout_complete = False
    editor._caret_preview_pending = True
    old_layer_tree = editor.view.layer._tree

    assert editor._preview_caret(DocPosition(block_id="band", offset=11)) is None
    assert editor.view.layer._tree is old_layer_tree


@pytest.mark.parametrize("band", ("header", "footer"))
def test_band_key_event_paints_before_reflow(build: Any, qapp: Any, band: str) -> None:
    body = doc_of(*[f"Body {i}" for i in range(450)])
    paragraph = replace(body.blocks[0], id="band", runs=(Run(text="Hello", style=CHAR),))
    doc = replace(body, section=replace(body.section, **{band: (paragraph,)}))
    editor = build(doc=doc)
    editor.window.resize(1200, 900)
    editor.window.show()
    qapp.processEvents()
    editor._cancel_progressive_pass()
    editor.tree = editor.engine.layout(editor.runtime.doc)
    editor.view.layer.set_tree(editor.tree)
    editor._layout_complete = True
    editor.enter_band_story(band)
    send(editor, char_key("X"))

    assert getattr(editor.runtime.doc.section, band)[0].runs[0].text == "XHello"
    assert not editor._layout_complete
    preview = getattr(editor.view.layer._tree.pages[0], band)[0]
    assert "XHello" == "".join(f.text for line in preview.lines for f in line.fragments)
    assert getattr(editor.tree.pages[0], band)[0].text_len == 5


def test_band_preview_rejects_changed_styles_and_fields(build: Any) -> None:
    body = doc_of("Body")
    paragraph = replace(body.blocks[0], id="band", runs=(Run(text="Hello", style=CHAR),))
    doc = replace(body, section=replace(body.section, header=(paragraph,)))
    editor = build(doc=doc)
    editor.set_band_story(BandScope(band="header", page_index=0))
    editor._layout_complete = False
    editor._caret_preview_pending = True
    for edited in (
        replace(paragraph, revision=1, style=replace(paragraph.style, space_after_px=30)),
        replace(paragraph, revision=1, runs=(Run(text="{page}", style=CHAR),)),
    ):
        editor.runtime.doc = replace(doc, section=replace(doc.section, header=(edited,)))
        assert editor._preview_caret(DocPosition("band", 1)) is None
    editor.runtime.doc = replace(
        doc,
        section=replace(
            doc.section,
            header=(replace(paragraph, revision=1, runs=(Run(text="Hello!", style=CHAR),)),),
            margin_px=replace(doc.section.margin_px, top=doc.section.margin_px.top + 10),
        ),
    )
    assert editor._preview_caret(DocPosition("band", 1)) is None
