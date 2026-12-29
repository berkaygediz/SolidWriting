# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Contextual Equation Tools ribbon tab."""

from __future__ import annotations

from typing import Any, Literal

from PySide6.QtWidgets import QWidget

from solidwriting.editor.commands import (
    remove_block_object,
    remove_inline_equation_cmd,
    set_equation_align_cmd,
    set_equation_scale_cmd,
    set_para_props,
)
from solidwriting.model.query import get_block_by_id
from solidwriting.model.text import block_by_id
from solidwriting.ui.icons import ICONS


class EquationTabMixin:
    """Contextual Equation Tools tab shown when an equation is selected or active."""

    def _active_equation_block_id(self: Any) -> str | None:
        doc = self.app.runtime.doc
        sel = self.app.runtime.selection
        if sel is not None:
            blk = get_block_by_id(doc, sel.focus.block_id)
            if blk is not None and getattr(blk, "kind", None) == "equation":
                return blk.id
        selected_id = self.app.selected_object_id()
        if selected_id:
            blk = get_block_by_id(doc, selected_id)
            if blk is not None and getattr(blk, "kind", None) == "equation":
                return blk.id
        return None

    def _align_equation(self: Any, align: Literal["left", "center", "right"]) -> None:
        bid = self._active_equation_block_id()
        if bid is not None:
            self._dispatch(set_equation_align_cmd(bid, align))
            return
        self._dispatch(set_para_props({"align": align}))

    def _scale_equation(self: Any, scale: float) -> None:
        bid = self._active_equation_block_id()
        if bid is not None:
            self._dispatch(set_equation_scale_cmd(bid, scale))

    def _remove_equation(self: Any) -> None:
        bid = self._active_equation_block_id()
        if bid is not None:
            self._dispatch(remove_block_object(bid))
            return
        sel = self.app.runtime.selection
        if sel is not None:
            blk = block_by_id(self.app.runtime.doc, sel.focus.block_id)
            if blk is not None and getattr(blk, "kind", None) == "paragraph":
                acc = 0
                for run in blk.runs:
                    has_eq = (
                        getattr(getattr(run, "style", None), "equation", None)
                        is not None
                    )
                    if has_eq and acc <= sel.focus.offset <= acc + 1:
                        self._dispatch(remove_inline_equation_cmd(sel.focus.block_id, acc))
                        return
                    acc += len(run.text)

    def build_equation_tab(self: Any, panel: QWidget) -> None:
        self.group(panel, "Equation")
        self.btn(
            ICONS["equation"],
            "Edit Equation",
            self.open_equation_editor,
        )
        self.txt_btn(
            "Remove",
            "Remove selected equation",
            self._remove_equation,
            style="",
            caret=False,
        )

        self.group(panel, "Alignment")
        self.btn(
            ICONS["alignLeft"],
            "Align Equation Left",
            lambda: self._align_equation("left"),
        )
        self.btn(
            ICONS["alignCenter"],
            "Align Equation Center",
            lambda: self._align_equation("center"),
        )
        self.btn(
            ICONS["alignRight"],
            "Align Equation Right",
            lambda: self._align_equation("right"),
        )

        self.group(panel, "Scale")
        for lbl, factor in (("75%", 0.75), ("100%", 1.0), ("125%", 1.25), ("150%", 1.5)):
            self.txt_btn(
                lbl,
                f"Set equation scale to {lbl}",
                lambda f=factor: self._scale_equation(f),
                style="",
                caret=False,
            )
