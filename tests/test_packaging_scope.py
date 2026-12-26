# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""1.0.0 Store release scope cleanup: deferred features stay out of active UI."""

from __future__ import annotations

import re
from typing import Any

from e2e_helpers import build as build
from e2e_helpers import doc_of, place_caret
from PySide6.QtWidgets import QLabel, QTextBrowser

from solidwriting.ui.i18n import locale_options

DEFERRED_PHRASES = (
    "mail merge",
    "citation",
    "bibliography",
    "read aloud",
    "accessibility checker",
    "check accessibility",
    "compare documents",
    "check for updates",
    "automatic updates",
    "auto-update",
    "thesaurus",
    "smartart",
)


def _assert_no_deferred_claim(text: str, where: str) -> None:
    lowered = text.casefold()
    for phrase in DEFERRED_PHRASES:
        assert phrase not in lowered, f"{where} advertises deferred feature {phrase!r}: {text!r}"
    assert re.search(r"\bink\b", lowered) is None, (
        f"{where} advertises deferred feature 'ink': {text!r}"
    )


def test_store_scope_ribbon_omits_deferred_feature_entry_points(build: Any) -> None:
    editor = build(doc=doc_of("hello world"), ribbon=True)
    controller = editor._ribbon_ctl

    assert "mailings" not in controller.tabs()
    assert "citations" not in controller.tabs()
    for excluded in ("mailings", "citations"):
        assert excluded not in controller.tabs_by_id
        assert editor.toolbar.button(excluded) is None

    assert tuple(controller.groups("references")) == (
        "references.table-of-contents",
        "references.footnotes",
        "references.fields",
    )
    assert tuple(controller.groups("review")) == (
        "review.tracking",
        "review.comments",
        "review.changes",
        "review.proofing",
        "review.compare",
    )

    for node in controller.tabs_by_id.values():
        _assert_no_deferred_claim(node.label, f"ribbon tab {node.tab_id}")
    for item_id, node in controller.items_by_id.items():
        assert not item_id.startswith(
            ("mailings.", "citations.", "review.speech.", "review.accessibility.")
        ), item_id
        _assert_no_deferred_claim(node.title, f"ribbon item {item_id}")
        assert "accessibility" not in node.title.casefold(), item_id


def test_store_scope_references_and_review_keep_supported_controls(build: Any) -> None:
    editor = build(doc=doc_of("hello world"), ribbon=True)
    controller = editor._ribbon_ctl

    references_titles = {
        node.title
        for group_id in controller.groups("references")
        for item_id in controller.items(group_id)
        for node in (controller.items_by_id[item_id],)
    }
    toc_title = "Insert / update table of contents (Ctrl+click an entry jumps to it)"
    assert toc_title in references_titles
    assert "Insert footnote" in references_titles
    assert "Insert a field (date, page number, cross-reference, …)" in references_titles

    review_titles = {
        node.title
        for group_id in controller.groups("review")
        for item_id in controller.items(group_id)
        for node in (controller.items_by_id[item_id],)
    }
    assert "New Comment" in review_titles
    assert "Accept all tracked changes" in review_titles
    assert "Reject all tracked changes" in review_titles
    assert "Show document and selection word count statistics" in review_titles

    help_titles = {
        node.title
        for group_id in controller.groups("help")
        for item_id in controller.items(group_id)
        for node in (controller.items_by_id[item_id],)
    }
    assert "Read the SolidWriting user guide" in help_titles
    assert "View keyboard shortcuts (Ctrl+/)" in help_titles
    assert "Open the Command Palette (Ctrl+K)" in help_titles
    assert "About SolidWriting and version details" in help_titles
    assert "Preview and save redacted local diagnostics" in help_titles

    place_caret(editor, "p0", 5)
    controller.items_by_id["references.footnotes.insert-footnote"].run()
    assert editor.runtime.doc.footnotes, "the kept footnote control stopped inserting"
    text = "".join(run.text for run in editor.runtime.doc.blocks[0].runs)
    assert "1" in text


def test_store_scope_system_menu_and_settings_hide_deferred_features(build: Any) -> None:
    editor = build(doc=doc_of("hello world"), ribbon=True)
    sm = editor.system_menu
    review_texts = [
        action.text().replace("&", "")
        for action in sm.menus["review"].actions()
        if not action.isSeparator()
    ]
    assert any("Track Changes" in text for text in review_texts)
    assert any("New Comment" in text for text in review_texts)

    for menu_name, menu in sm.menus.items():
        for action in menu.actions():
            if action.isSeparator():
                continue
            _assert_no_deferred_claim(action.text(), f"{menu_name} menu action")
            _assert_no_deferred_claim(action.toolTip(), f"{menu_name} menu tooltip")
            _assert_no_deferred_claim(action.statusTip(), f"{menu_name} menu status tip")

    options = editor._ribbon_ctl._settings_options()
    groups = {group.title: group for group in options.groups}
    row_ids = {row.id for group in options.groups for row in group.rows}
    assert "sw-read-aloud-speed" not in row_ids
    assert "sw-read-aloud-skip-citations" not in row_ids
    for kept in (
        "sw-animation-effects",
        "sw-caret-blink",
        "sw-smooth-caret",
    ):
        assert kept in row_ids
    assert "sw-high-contrast" not in row_ids

    language_row = next(
        row for row in groups["General"].rows if row.id == "sw-interface-language"
    )
    assert tuple(label for _value, label in language_row.options) == tuple(
        label for _tag, label in locale_options()
    )

    for group in options.groups:
        _assert_no_deferred_claim(group.title, "settings group title")
        for row in group.rows:
            _assert_no_deferred_claim(row.label, f"settings row {row.id}")
            if row.hint:
                _assert_no_deferred_claim(row.hint, f"settings row hint {row.id}")


def test_store_scope_palette_and_about_do_not_advertise_deferred_features(build: Any) -> None:
    editor = build(doc=doc_of("hello world"), ribbon=True)
    controller = editor._ribbon_ctl
    palette = controller.gather_palette_commands()
    assert palette
    for command in palette:
        assert not command.id.startswith(
            ("mailings.", "citations.", "review.speech.", "review.accessibility.")
        ), command.id
        _assert_no_deferred_claim(command.label, f"palette entry {command.id}")
        _assert_no_deferred_claim(command.hint, f"palette hint {command.id}")

    handle = editor.open_about_guide_dialog(initial_tab="guide")
    try:
        dialog = handle.dialog
        guide = dialog.findChild(QTextBrowser, "sw-about-guide")
        assert guide is not None and "Quick Start" in guide.toPlainText()
        _assert_no_deferred_claim(guide.toPlainText(), "User Guide")
        for label in dialog.findChildren(QLabel):
            _assert_no_deferred_claim(label.text(), "About label")
        for browser in dialog.findChildren(QTextBrowser):
            _assert_no_deferred_claim(browser.toPlainText(), "About browser text")
    finally:
        handle.close()
