# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
# ruff: noqa: E501
"""The References tab."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import QWidget

from solidwriting.editor.commands import (
    edit_field_cmd,
    field_at_position,
    field_base_style,
    insert_field_cmd,
    set_toc_switches_cmd,
    update_field_cmd,
)
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE
from solidwriting.model.toc import parse_toc_instruction
from solidwriting.ui.field_constructor import (
    FieldConstructorOptions,
    show_field_constructor,
)
from solidwriting.ui.icons import ICONS
from solidwriting.ui.toc_properties import (
    TocPropertiesOptions,
    show_toc_properties,
)

if TYPE_CHECKING:
    from solidwriting.model.document import CharStyle, FieldSpec

__all__ = ["ReferencesTabMixin"]


def _extend_tip(button: Any, detail: str) -> None:
    button.setToolTip(f"{button.toolTip()}\n{detail}")


class ReferencesTabMixin:
    """Builds the References tab. The TOC/note handlers stay on
    ``InsertTabMixin`` - every mixin lands on the same controller, so
    ``self._insert_toc`` resolves here without a second implementation."""

    def build_references_tab(self: Any, panel: QWidget) -> None:
        self.group(panel, "Table of Contents")
        toc_btn = self.big_btn(
            ICONS["toc"],
            "Table of\nContents",
            "Insert / update table of contents (Ctrl+click an entry jumps to it)",
            self._insert_toc,
        )
        _extend_tip(
            toc_btn,
            "List every Heading 1-3 paragraph as a clickable contents page at the "
            "caret, or rebuild the one already in the document. Needs at least "
            "one heading, otherwise nothing is inserted.",
        )
        prev = self.begin_col()
        toc_refresh_btn = self.small_btn(
            ICONS["tocRefresh"],
            "Update Table",
            "Recalculate TOC page numbers from the current layout",
            self._recalculate_toc,
        )
        _extend_tip(
            toc_refresh_btn,
            "Rewrite each imported entry's trailing page number to the page its "
            "heading now lands on. Entries this editor generates carry no number "
            "in the text (they paint it live), so those are already current.",
        )
        self.small_btn(
            ICONS["settings"],
            "TOC Options",
            "Table of Contents options",
            self.open_toc_properties,
        )
        self.end_col(prev)

        self.group(panel, "Footnotes")
        self.big_btn(
            ICONS["comment"],
            "Insert\nFootnote",
            "Insert footnote",
            self._insert_footnote,
        )
        prev = self.begin_col()
        self.small_btn(
            ICONS["sdtText"],
            "Insert Endnote",
            "Insert endnote",
            self._insert_endnote,
        )
        self.end_col(prev)

        self.group(panel, "Fields")
        self.big_btn(
            ICONS["sdtText"],
            "Insert\nField",
            "Insert a field (date, page number, cross-reference, …)",
            self._insert_field,
        )
        prev = self.begin_col()
        edit_btn = self.small_btn(
            ICONS["stylePencil"],
            "Edit Field",
            "Edit the field at the caret",
            self._edit_field,
        )
        update_btn = self.small_btn(
            ICONS["tocRefresh"],
            "Update Field",
            "Update the field at the caret (F9)",
            self._update_field,
        )
        self.end_col(prev)

        def in_field(_fmt: Any) -> bool:
            return self._field_at_caret() is not None

        self.enable(edit_btn, in_field, "place the caret inside a field first")
        self.enable(update_btn, in_field, "place the caret inside a field first")

    # ------------------------------------------------------------------
    # Field plumbing
    # ------------------------------------------------------------------

    def _field_at_caret(self: Any) -> str | None:
        """The inline field id under the caret, or None."""
        selection = self.app.runtime.selection
        if selection is None:
            return None
        return field_at_position(self.app.runtime.doc, selection.focus)

    def _field_base_style(self: Any) -> CharStyle:
        """The run style the dialog previews with - the caret's, else the default."""
        selection = self.app.runtime.selection
        if selection is not None:
            style = field_base_style(
                self.app.runtime.doc,
                selection.focus.block_id,
                selection.focus.offset,
            )
            if style is not None:
                return style
        return DEFAULT_CHAR_STYLE

    def _open_field_constructor(self: Any, initial: FieldSpec | None) -> None:
        """Open the Insert/Edit field modal - insert mode when the caret sits on
        no field, edit mode when it does (OOXML's double-click behaviour)."""
        app = self.app
        existing = self._field_at_caret() if initial is not None else None

        def on_apply(spec: FieldSpec) -> None:
            if existing is None:
                app.runtime.dispatch(insert_field_cmd(spec))
            else:
                app.runtime.dispatch(edit_field_cmd(existing, spec))
            app.focus_editor()

        self._field_dlg = self._dialog(
            show_field_constructor(
                FieldConstructorOptions(
                    base_style=self._field_base_style(),
                    on_apply=on_apply,
                    initial=initial,
                    bookmarks=tuple(sorted(app.runtime.doc.bookmarks or {})),
                ),
                theme=app.theme_name,
            )
        )

    def _insert_field(self: Any) -> None:
        self._open_field_constructor(None)

    def _edit_field(self: Any) -> None:
        field_id = self._field_at_caret()
        if field_id is None:
            return
        fields = self.app.runtime.doc.fields
        def_ = (fields or {}).get(field_id)
        self._open_field_constructor(def_.spec if def_ is not None else None)

    def _update_field(self: Any) -> None:
        field_id = self._field_at_caret()
        if field_id is None:
            return
        self._dispatch(update_field_cmd(field_id))
        self.focus_editor()

    # ------------------------------------------------------------------
    # Public front doors (the context menu routes through these) ---------
    # ------------------------------------------------------------------

    def field_at_caret(self: Any) -> str | None:
        """The inline field id under the caret, or None."""
        return self._field_at_caret()

    def open_field_constructor(self: Any, initial: FieldSpec | None = None) -> None:
        """Public alias for the Insert/Edit field modal."""
        self._open_field_constructor(initial)

    def update_field_at_caret(self: Any) -> None:
        """OOXML's F9 on the caret's field."""
        self._update_field()

    def open_toc_properties(self: Any) -> None:
        """Open the Table of Contents options dialog seeded to the document's
        current switches - the
        context menu's "Table of Contents options…" row. ``show_toc_properties``
        had zero production callers before this front door, mirroring how the
        Fields group first reached ``show_field_constructor``."""
        doc = self.app.runtime.doc
        init = (
            parse_toc_instruction(doc.toc_instruction)
            if doc.toc_instruction
            else parse_toc_instruction(' TOC \\o "1-3" \\h \\z ')
        )

        def on_apply(sw: Any) -> None:
            self._dispatch(set_toc_switches_cmd(sw))
            self.focus_editor()

        self._toc_props_dlg = self._dialog(
            show_toc_properties(
                TocPropertiesOptions(initial=init, on_apply=on_apply),
                theme=self.app.theme_name,
            )
        )
