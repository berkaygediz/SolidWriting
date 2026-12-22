# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""F-122 regression tests: live review survives save, export and recovery."""

from __future__ import annotations

import io
import time
import zipfile
from dataclasses import replace
from pathlib import Path
from typing import Any

from e2e_helpers import build as build

from solidwriting.formats.document_input import load_document_bytes
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.export_pipeline import run_export
from solidwriting.model.change import UserInfo
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.ops import InsertTextOp, apply_op
from solidwriting.model.position import DocPosition
from solidwriting.model.recovery import RecoveryStore
from solidwriting.model.review_model import (
    Comment,
    CommentThread,
    ReviewAnchor,
    ReviewLayer,
    StructuralChange,
    Suggestion,
    empty_review,
)
from solidwriting.model.review_resolve import (
    accept_all_suggestions,
    reject_all_suggestions,
)
from solidwriting.model.review_serialize import from_json as review_from_json
from solidwriting.model.review_serialize import to_json as review_to_json
from solidwriting.model.text import text_of_runs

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
ALICE = UserInfo(id="alice", first_name="Alice", last_name="Writer")
BOB = UserInfo(id="bob", first_name="Bob", last_name="Reviewer")


def section() -> SectionProps:
    return SectionProps(
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
    )


def para(block_id: str, text: str) -> Paragraph:
    return Paragraph(
        id=block_id,
        revision=0,
        runs=(Run(text=text, style=CHAR),),
        style=PARA,
    )


def doc_of_paras(*props: Paragraph) -> Document:
    return Document(section=section(), blocks=props)


def pos(block_id: str, offset: int) -> DocPosition:
    return DocPosition(block_id=block_id, offset=offset)


def review_layer() -> ReviewLayer:
    return replace(
        empty_review("d"),
        suggestions=(
            Suggestion(
                id="ins-1",
                kind="insert",
                anchor=ReviewAnchor(pos("p", 0), pos("p", 5)),
                author=ALICE,
                created_at=1_700_000_000_000,
            ),
            Suggestion(
                id="del-1",
                kind="delete",
                anchor=ReviewAnchor(pos("p", 6), pos("p", 11)),
                author=ALICE,
                created_at=1_700_000_001_000,
            ),
        ),
        threads=(
            CommentThread(
                id="thread-1",
                anchor=ReviewAnchor(pos("p", 0), pos("p", 5)),
                status="open",
                comments=(
                    Comment(
                        id="c-1",
                        author=BOB,
                        body=(Run(text="Nice addition", style=CHAR),),
                        created_at=1_700_000_002_000,
                    ),
                ),
            ),
        ),
    )


def _wait_for(predicate: Any, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError("condition was not reached before timeout")


def test_review_layer_persists_tracked_changes_and_comments() -> None:
    doc = doc_of_paras(para("p", "Hello world"))
    review = review_layer()
    result = run_export(doc, "docx", review=review)
    with zipfile.ZipFile(io.BytesIO(result.bytes)) as archive:
        names = set(archive.namelist())
        body = archive.read("word/document.xml").decode("utf-8")
        assert "word/comments.xml" in names
        comments_xml = archive.read("word/comments.xml").decode("utf-8")
    assert "<w:ins " in body
    assert "<w:del " in body
    assert ">world</w:delText>" in body
    assert "commentRangeStart" in body
    assert "Nice addition" in comments_xml
    assert "Bob Reviewer" in comments_xml

    # Production export never mutates or rejects the live document/review.
    assert text_of_runs(doc.blocks[0].runs) == "Hello world"
    assert review.suggestions and review.threads

    back = run_import(result.bytes).doc
    assert back.revisions is not None
    revisions = list(back.revisions.values())
    assert any(r.kind == "ins" and r.author == "Alice Writer" for r in revisions)
    assert any(r.kind == "del" and r.text == "world" for r in revisions)
    assert back.comments is not None
    assert any(
        c.author == "Bob Reviewer" and c.body == "Nice addition"
        for c in back.comments.values()
    )
    assert "world" not in text_of_runs(back.blocks[0].runs)


def test_odt_export_reports_review_warnings_and_writes_annotations() -> None:
    doc = doc_of_paras(para("p", "Hello world"))
    result = run_export(doc, "odt", review=review_layer())
    codes = {warning.code for warning in result.warnings}
    assert any("comment" in code for code in codes)
    assert any(
        token in code for code in codes for token in ("revision", "tracked", "change")
    )
    with zipfile.ZipFile(io.BytesIO(result.bytes)) as archive:
        content = archive.read("content.xml").decode("utf-8")
    assert "Nice addition" in content
    assert "office:annotation" in content or "annotation" in content


def test_recovery_snapshot_round_trips_review_layer(tmp_path: Path) -> None:
    doc = doc_of_paras(para("p", "Hello world"))
    review = review_layer()
    store = RecoveryStore(tmp_path / "recovery")
    draft_id = "a" * 32
    store.save(draft_id, "Draft", doc, {}, review=review)
    restored_doc, title, media, restored_review = store.restore_with_review(draft_id)
    assert title == "Draft"
    assert media == {}
    assert text_of_runs(restored_doc.blocks[0].runs) == "Hello world"
    assert restored_review == review
    # Existing 3-tuple restore API remains compatible.
    legacy_doc, legacy_title, legacy_media = store.restore(draft_id)
    assert legacy_title == "Draft" and legacy_media == {}
    assert text_of_runs(legacy_doc.blocks[0].runs) == "Hello world"


def test_review_snapshot_round_trips_format_and_structural() -> None:
    anchor = ReviewAnchor(pos("p", 0), pos("p", 1))
    op = InsertTextOp(at=pos("p", 0), text="x")
    layer = replace(
        empty_review("d", base_version=4),
        suggestions=(
            Suggestion(
                id="fmt-1",
                kind="format",
                anchor=anchor,
                author=ALICE,
                created_at=10,
                patch={"bold": True},
                inverse={"bold": False},
            ),
            Suggestion(
                id="struct-1",
                kind="structural",
                anchor=anchor,
                author=BOB,
                created_at=20,
                structural=StructuralChange(op=op, inverse=op, block_id="p"),
            ),
        ),
    )
    encoded = review_to_json(layer)
    assert review_from_json(encoded) == layer


def test_cross_block_delete_accept_reject_is_deterministic() -> None:
    doc = doc_of_paras(para("p", "hello"), para("q", "world"))
    suggestion = Suggestion(
        id="cross-del",
        kind="delete",
        anchor=ReviewAnchor(pos("p", 2), pos("q", 3)),
        author=ALICE,
        created_at=1,
    )
    review = replace(empty_review("d"), suggestions=(suggestion,))

    accepted = accept_all_suggestions(doc, review)
    assert [op.type for op in accepted.ops] == [
        "deleteRange",
        "deleteRange",
        "mergeParagraphs",
    ]
    first = doc
    for op in accepted.ops:
        first = apply_op(first, op).doc
    second = doc
    for op in accepted.ops:
        second = apply_op(second, op).doc
    texts = [
        text_of_runs(b.runs) if isinstance(b, Paragraph) else b.kind for b in first.blocks
    ]
    assert texts == ["held"]
    assert second == first

    rejected = reject_all_suggestions(doc, review)
    assert rejected.ops == ()
    rerun = reject_all_suggestions(doc, review)
    assert rerun == rejected


def test_editor_save_docx_clears_dirty_and_recovery_only_with_review(
    build: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setenv("SOLIDWRITING_CONFIG_HOME", str(tmp_path / "config"))
    editor = build(doc=doc_of_paras(para("p", "Hello world")))
    doc = editor.runtime.doc
    first = doc.blocks[0]
    assert isinstance(first, Paragraph)
    editor.runtime.seed_review(review_layer())
    editor._seam_notify_review_changed(editor.runtime.review)
    assert editor._doc_dirty is True

    session = editor.recovery_session()
    session.set_enabled(True)
    session.capture()
    if session._job is not None:
        session._job.result(timeout=5)
    assert len(session.store.drafts()) == 1

    target = tmp_path / "review-saved.docx"
    assert editor._save_bytes_to(target, "docx", in_place=True)
    restored = load_document_bytes(target.read_bytes(), "review-saved.docx").doc
    assert restored.revisions and restored.comments
    assert editor._doc_dirty is False
    _wait_for(lambda: session.store.drafts() == ())

    # Saving to ODT does not silently clear pending tracked changes.
    editor.runtime.seed_review(review_layer())
    editor._seam_notify_review_changed(editor.runtime.review)
    assert editor._doc_dirty is True
    odt_target = tmp_path / "review-export.odt"
    assert editor._save_bytes_to(odt_target, "odt", in_place=True)
    assert odt_target.read_bytes().startswith(b"PK")
    assert editor._doc_dirty is True


def test_recovery_restore_seeds_live_review_layer(
    build: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setenv("SOLIDWRITING_CONFIG_HOME", str(tmp_path / "config"))
    editor = build(doc=doc_of_paras(para("p", "Hello world")))
    editor.runtime.seed_review(review_layer())
    editor._seam_notify_review_changed(editor.runtime.review)
    session = editor.recovery_session()
    session.set_enabled(True)
    session.capture()
    if session._job is not None:
        session._job.result(timeout=5)
    drafts = session.store.drafts()
    assert drafts
    draft_id = drafts[0].id
    editor.runtime.seed_review(empty_review("local"))
    editor.restore_recovery_draft(draft_id)
    assert editor.runtime.review.suggestions
    assert editor.runtime.review.threads
    comment_thread = editor.runtime.review.threads[0]
    assert comment_thread.comments[0].body[0].text == "Nice addition"
