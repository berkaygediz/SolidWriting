# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
# ruff: noqa: E501 - the widths the other tab mixins carry.

"""The Review tab: tracking mode, comments and tracked-change resolution."""

from __future__ import annotations

from functools import partial
from typing import Any

from PySide6.QtWidgets import QWidget

from solidwriting.model.review_resolve import accept_all_suggestions, reject_all_suggestions
from solidwriting.ui.icons import ICONS
from solidwriting.ui.input_dialog import InputDialogOptions
from solidwriting.ui.ribbon_widgets import _class_with

#: ``(mode value, label, icon key)`` for the modes the header combo offers.
#: ``EditorApp`` builds the combo from the same triples.
MODES: tuple[tuple[str, str, str], ...] = (
    ("edit", "Editing", "stylePencil"),
    ("suggest", "Suggesting", "highlight"),
    ("view", "Viewing", "find"),
)


class ReviewTabMixin:
    """The Review tab."""

    # ------------------------------------------------------------------
    # Tracking - the mode the header combo selects
    # ------------------------------------------------------------------

    def build_review_tab(self: Any, panel: QWidget) -> None:
        app = self.app
        self.group(panel, "Tracking")

        available = {
            app.mode_select.itemData(i) for i in range(app.mode_select.count())
        }

        def choose(mode: str) -> None:
            # Drive the header combo rather than runtime.set_mode directly:
            # _on_mode_selected already handles a rejected switch by reverting
            # the combo, and sync_mode() then re-syncs these buttons.
            index = app.mode_select.findData(mode)
            if index >= 0 and index != app.mode_select.currentIndex():
                app.mode_select.setCurrentIndex(index)
            self.sync_review_modes()

        buttons: dict[str, Any] = {}
        mode_ids = {
            "edit": "review.tracking.editing-mode-switch-how-the-document-is-",
            "suggest": "review.tracking.suggesting-mode-switch-how-the-document-",
            "view": "review.tracking.viewing-mode-switch-how-the-document-is-",
        }
        for mode, label, icon in MODES:
            button = self.big_btn(
                ICONS[icon],
                label,
                f"{label} mode",
                partial(choose, mode),
                item_id=mode_ids[mode],
            )
            self.enable(
                button,
                lambda _fmt, mode=mode: mode in available,
                f"{label} is not offered by this document",
            )
            buttons[mode] = button
        self._review_mode_buttons = buttons
        self.sync_review_modes()

        self.group(panel, "Comments")
        self.big_btn(
            ICONS["comment"],
            "New\nComment",
            "New Comment",
            partial(self._new_review_comment, app),
            item_id="review.comments.new-comment-start-a-discussion-on-the-se",
        )
        self.big_btn(
            ICONS["outline"],
            "Show\nComments",
            "Show or hide the Review pane",
            lambda: app.set_review_open(app.review.isHidden()),
            item_id="review.comments.comments-and-suggestions-show-or-hide-th",
        )

        self.group(panel, "Changes")
        self.big_btn(
            ICONS["sdtCheckbox"],
            "Accept\nAll",
            "Accept all tracked changes",
            partial(self._resolve_all_review, app, True),
            item_id="review.changes.accept-all-accept-every-tracked-change-i",
        )
        self.big_btn(
            ICONS["trash"],
            "Reject\nAll",
            "Reject all tracked changes",
            partial(self._resolve_all_review, app, False),
            item_id="review.changes.reject-all-reject-every-tracked-change-i",
        )
        self.group(panel, "Proofing")
        self.big_btn(
            ICONS["wordCount"],
            "Word\nCount",
            "Show document and selection word count statistics",
            app.open_word_count_dialog,
        )
        self.big_btn(
            ICONS.get("checkAccessibility", ICONS["sdtCheckbox"]),
            "Accessibility",
            "Check document accessibility issues and alt text",
            app.open_accessibility_checker,
        )
        self.big_btn(
            ICONS.get("readAloud", ICONS["find"]),
            "Read\nAloud",
            "Read the document aloud using speech playback controls",
            app.open_read_aloud_bar,
        )
        self.group(panel, "Compare")
        self.big_btn(
            ICONS.get("compare", ICONS["outline"]),
            "Compare\nDocs",
            "Compare the active document with another DOCX/ODT/MD/HTML file",
            app.compare_documents,
        )
        self.big_btn(
            ICONS.get("mailMerge", ICONS["sdtText"]),
            "Mail\nMerge",
            "Merge CSV or tabular records into document template fields",
            lambda: self._dialog(app.open_mail_merge_dialog(show_modal=True)),
        )

    def sync_review_modes(self: Any) -> None:
        """Pressed state of the Tracking group follows the live mode.

        Called from :meth:`solidwriting.ui.main_window.EditorApp.sync_mode`, so
        a switch made from the header combo lands on the buttons too. A no-op
        until :meth:`build_review_tab` has run (the shell syncs the mode before
        the ribbon exists).
        """
        buttons = getattr(self, "_review_mode_buttons", None)
        app = getattr(self, "app", None)
        if not buttons or app is None:
            return
        live = app.runtime.mode
        for mode, button in buttons.items():
            _class_with(button, "active", mode == live)

    # ------------------------------------------------------------------
    # handlers
    # ------------------------------------------------------------------

    def _new_review_comment(self: Any, app: Any) -> None:
        """Ask for the text, then anchor a thread on the ordered selection.

        Deferred imports: ``ribbon_commands`` is this module's importer (a
        cycle at import time) and ``editor_panes`` is what the shell loads on
        first open. The ``show_input_dialog`` call goes through the facade
        module on purpose - that is the seam ``tests/e2e_helpers.dialog_watch``
        patches, so a sweep sees a ledger entry instead of a modal.
        """
        from solidwriting.ui import ribbon_commands
        from solidwriting.ui.editor_panes import _comment_fragment

        def submit(text: str) -> None:
            value = text.strip()
            if not value:
                return
            if app.runtime.add_comment(_comment_fragment(value)) is None:
                app.flash_status("Select some text first, then add a comment.")
            else:
                app.show_review_comments()
            app.focus_editor()

        self._input_dlg = self._dialog(
            ribbon_commands.show_input_dialog(
                InputDialogOptions(
                    title="New Comment",
                    label="Comment",
                    ok_label="Comment",
                    validate=lambda value: None if value.strip() else "Type a comment.",
                    on_submit=submit,
                    theme=app.theme_name,
                )
            )
        )

    def new_comment(self: Any) -> None:
        self._new_review_comment(self.app)

    def _resolve_all_review(self: Any, app: Any, accept: bool) -> None:
        """The Review pane's Accept All / Reject All, from the ribbon."""
        resolve = accept_all_suggestions if accept else reject_all_suggestions
        app.runtime.commit_resolution(resolve(app.runtime.doc, app.runtime.review))
        app.refresh_review()
        app.focus_editor()
