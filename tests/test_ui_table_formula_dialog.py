# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
r"""Tests for the table formula dialog.

The dialog offers a formula box, edit controls, and a ``Paste function:``
picker that appends ``NAME()``. This suite pins the box seed, the OK gating
 (a trimmed formula starts with "=" and has more than one character), and that
OK closes the shell *before* handing the trimmed text to ``on_submit`` (the
``input_dialog`` ordering, so the caller never sees a still-open surface).

The dispatch wiring (the menu row → ``_formula_click`` → ``on_submit`` →
``formula_table_cmd``) is covered by ``tests/test_editor_formula_field.py``,
which already asserts the command's semantics; this file covers only the
dialog's own seam."""
from __future__ import annotations

from typing import Any

from solidwriting.ui.table_formula_dialog import (
    FORMULA_FUNCTIONS,
    TableFormulaDialogOptions,
    show_table_formula_dialog,
)


def test_the_dialog_reports_the_formula_back(qapp: Any) -> None:
    """OK hands the trimmed formula to on_submit, exactly as typed"""
    seen: list[str] = []
    handle = show_table_formula_dialog(
        TableFormulaDialogOptions(
            title="Formula",
            formula="=SUM(ABOVE)",
            on_submit=seen.append,
        )
    )
    try:
        handle.formula_edit.setText("=A1:B2*2")
        handle.ok.click()
    finally:
        handle.close()
    assert seen == ["=A1:B2*2"]


def test_the_dialog_opens_with_what_the_caller_suggested(qapp: Any) -> None:
    """the box is seeded from the suggestion, never left blank"""
    seen: list[str] = []
    handle = show_table_formula_dialog(
        TableFormulaDialogOptions(title="Formula", formula="=SUM(LEFT)", on_submit=seen.append)
    )
    try:
        assert handle.formula_edit.text() == "=SUM(LEFT)"
        assert handle.ok.isEnabled()
        handle.ok.click()
    finally:
        handle.close()
    assert seen == ["=SUM(LEFT)"]


def test_the_cancel_row_reports_nothing(qapp: Any) -> None:
    """Cancel closes without calling on_submit (no formula leaks out)"""
    seen: list[str] = []
    handle = show_table_formula_dialog(
        TableFormulaDialogOptions(title="Formula", on_submit=seen.append)
    )
    try:
        handle.formula_edit.setText("=MAX(B3)")
        handle.cancel.click()
    finally:
        handle.close()
    assert seen == []


def test_the_function_picker_appends_the_call(qapp: Any) -> None:
    """picking a name does ``paste(name)``: append ``NAME``"""
    seen: list[str] = []
    handle = show_table_formula_dialog(
        TableFormulaDialogOptions(title="Formula", formula="=", on_submit=seen.append)
    )
    try:
        assert [handle.paste_combo.itemText(i) for i in range(handle.paste_combo.count())] == list(
            FORMULA_FUNCTIONS
        )
        handle.paste_combo.setCurrentIndex(list(FORMULA_FUNCTIONS).index("SUM"))
        assert handle.formula_edit.text() == "=SUM()"
        # The picker itself is not a value: it resets so it never reads as
        # though the formula became ``SUM``.
        assert handle.paste_combo.currentIndex() == -1
        handle.ok.click()
    finally:
        handle.close()
    assert seen == ["=SUM()"]


def test_ok_is_disabled_until_the_formula_looks_like_one(qapp: Any) -> None:
    """The readiness rule: an ``=`` and something after it."""
    seen: list[str] = []
    handle = show_table_formula_dialog(
        TableFormulaDialogOptions(title="Formula", formula="", on_submit=seen.append)
    )
    try:
        assert not handle.ok.isEnabled()
        handle.formula_edit.setText("sum")
        assert not handle.ok.isEnabled()
        handle.formula_edit.setText("=")
        assert not handle.ok.isEnabled()
        handle.formula_edit.setText("  =SUM(ABOVE) ")
        assert handle.ok.isEnabled()
        handle.ok.click()
    finally:
        handle.close()
    assert seen == ["=SUM(ABOVE)"]


def test_ok_closes_the_shell_before_reporting(qapp: Any) -> None:
    """the caller never sees a still-open surface (input_dialog )"""
    holder: list[Any] = []
    seen: list[tuple[str, bool]] = []

    def record(text: str) -> None:
        seen.append((text, holder[0].dialog.isVisible()))

    handle = show_table_formula_dialog(
        TableFormulaDialogOptions(title="Formula", on_submit=record)
    )
    holder.append(handle)
    try:
        handle.ok.click()
    finally:
        handle.close()
    assert seen == [("=SUM(ABOVE)", False)]
