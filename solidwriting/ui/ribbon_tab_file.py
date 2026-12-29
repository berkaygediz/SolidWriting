# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
# ruff: noqa: E501 - moved lines keep the widths they had in
# ``solidwriting.ui.ribbon_commands``.

"""The File tab: open, save, print and document history."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QWidget

from solidwriting.ui.icons import ICONS
from solidwriting.ui.ribbon_widgets import ONLINE, THEME_UI_OFFERED


class FileTabMixin:
    """The File tab: storage commands (open, save, undo, settings entry)."""

    # ------------------------------------------------------------------
    # - the File tab's storage half
    # (open_docx / export_as / save_docx live on EditorApp - moved them
    # mount scope,; ``build_file_tab`` binds ``self.app.*``)
    # ------------------------------------------------------------------

    def build_file_tab(self: Any, panel: QWidget) -> None:
        """Open, Save/Save As, Undo
        and Settings are all LIVE:  closed the File-tab half of
         with :meth:`solidwriting.ui.main_window.EditorApp.open_docx` and
        :meth:`solidwriting.ui.main_window.EditorApp.export_as` - the flows the
        chords share. The online-only Share group
        never builds."""
        self.group(panel, "Document")
        self.big_btn(
            ICONS["newDoc"],
            "New",
            "Create a new blank document (Ctrl+N)",
            self.app.new_document,
        )
        self.big_btn(
            ICONS["open"],
            "Open",
            "Open a document (Ctrl+O)",
            self.app.open_docx,  # - the Ctrl+O chord runs this same bound method
            item_id="file.open.open-a-word-document",
        )
        if ONLINE:  # - ``if (online)``
            self.group(panel, "Share")
            self.big_btn(
                ICONS["share"],
                "Share<br>Link",
                "Publish and get a shareable link",
                lambda: self._note_unavailable("online", "share link"),
            )
        # Save (user request): the "Export" group folded into the two
        # standard save flows - Save writes in place (or opens the save
        # dialog with no target), Save As always opens the dialog, whose type
        # filter picks the format. "Export" as a separate concept is gone.
        self.group(panel, "Save")
        self.big_btn(
            ICONS["save"],
            "Save",
            "Save the document (Ctrl+S)",
            self.app.save_docx,  # - the QAT button and Ctrl+S flow
        )
        self.big_btn(
            ICONS["save"],
            "Save<br>As",
            "Save as .docx, .odt or PDF (Ctrl+Shift+S)",
            self.app.save_docx_as,  # - the Ctrl+Shift+S chord
            item_id="file.save.save-as-a-docx-or-pdf",
        )
        self.big_btn(
            ICONS["pageSetup"],
            "Print",
            "Open print preview",
            self.app.open_print_preview,
        )
        self.group(panel, "Undo")
        self.btn(ICONS["undo"], "Undo (Ctrl+Z)", lambda: self.app.runtime.undo())
        self.btn(ICONS["redo"], "Redo (Ctrl+Y)", lambda: self.app.runtime.redo())
        cfg = self.app.config
        # The gate is settings enabled AND either the theme UI is offered or
        # chrome is on; otherwise the surface would open empty.
        if cfg.settings.enabled and (
            (THEME_UI_OFFERED and cfg.settings.theme) or cfg.settings.chrome
        ):
            self.group(panel, "Settings")
            self.big_btn(
                ICONS["settings"],
                "Settings",
                "Settings",
                lambda: self.app.open_start_screen(page="options"),
            )
