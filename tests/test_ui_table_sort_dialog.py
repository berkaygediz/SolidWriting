# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the table sort dialog. Ascending/Descending choice, and a ``My table has a header
row`` toggle. This suite pins the same three, plus the two things that make the dialog a
dialog rather than a menu: the column picker spells OOXML's grid letters, and ``OK`` closes the
shell *before* handing ``(column, descending, header)`` back to ``on_submit`` (the
``input_dialog`` ordering, so the caller never sees a still-open surface).

``column_label`` is a pure function, so it is tested without a QApplication.
"""
from __future__ import annotations

from typing import Any

from solidwriting.ui.table_sort_dialog import (
    TableSortDialogOptions,
    column_label,
    show_table_sort_dialog,
)


def test_the_column_letters_follow_word_grid_letters() -> None:
    """0 -> A, 25 -> Z, 26 -> AA (the same letters OOXML's column headers use)"""
    assert column_label(0) == "A"
    assert column_label(1) == "B"
    assert column_label(25) == "Z"
    assert column_label(26) == "AA"
    assert column_label(27) == "AB"
    assert column_label(51) == "AZ"
    assert column_label(52) == "BA"


def test_the_dialog_reports_its_three_values_back(qapp: Any) -> None:
    """OK hands (column, descending, header) to on_submit, exactly as picked"""
    seen: list[tuple[int, bool, bool]] = []
    handle = show_table_sort_dialog(
        TableSortDialogOptions(
            title="Sort",
            column_count=3,
            on_submit=lambda c, d, h: seen.append((c, d, h)),
        )
    )
    try:
        handle.column_combo.setCurrentIndex(1)
        handle.descending.setChecked(True)
        handle.header.setChecked(True)
        handle.ok.click()
    finally:
        handle.close()
    assert seen == [(1, True, True)]


def test_the_dialog_defaults_to_ascending_without_a_header(qapp: Any) -> None:
    """A fresh dialog starts ascending with no header row, like 's"""
    seen: list[tuple[int, bool, bool]] = []
    handle = show_table_sort_dialog(
        TableSortDialogOptions(
            title="Sort",
            column_count=2,
            on_submit=lambda c, d, h: seen.append((c, d, h)),
        )
    )
    try:
        assert handle.column_combo.currentIndex() == 0
        assert handle.ascending.isChecked()
        assert not handle.descending.isChecked()
        assert not handle.header.isChecked()
        handle.ok.click()
    finally:
        handle.close()
    assert seen == [(0, False, False)]


def test_the_cancel_row_reports_nothing(qapp: Any) -> None:
    """Cancel closes without calling on_submit (no value leaks out)"""
    seen: list[tuple[int, bool, bool]] = []
    handle = show_table_sort_dialog(
        TableSortDialogOptions(
            title="Sort",
            column_count=2,
            on_submit=lambda c, d, h: seen.append((c, d, h)),
        )
    )
    try:
        handle.column_combo.setCurrentIndex(1)
        handle.cancel.click()
    finally:
        handle.close()
    assert seen == []


def test_the_picker_lists_every_column_as_a_grid_letter(qapp: Any) -> None:
    """one entry per column, spelled with OOXML's grid letters"""
    handle = show_table_sort_dialog(
        TableSortDialogOptions(
            title="Sort", column_count=4, on_submit=lambda _c, _d, _h: None
        )
    )
    try:
        labels = [handle.column_combo.itemText(i) for i in range(handle.column_combo.count())]
    finally:
        handle.close()
    assert labels == ["Column A", "Column B", "Column C", "Column D"]


def test_the_dialog_initial_column_is_honoured(qapp: Any) -> None:
    """initial_column picks the starting entry, clamped to the column count"""
    seen: list[tuple[int, bool, bool]] = []
    handle = show_table_sort_dialog(
        TableSortDialogOptions(
            title="Sort",
            column_count=3,
            on_submit=lambda c, d, h: seen.append((c, d, h)),
            initial_column=2,
            descending=True,
            header=True,
        )
    )
    try:
        assert handle.column_combo.currentIndex() == 2
        assert handle.descending.isChecked()
        assert not handle.ascending.isChecked()
        assert handle.header.isChecked()
        handle.ok.click()
    finally:
        handle.close()
    assert seen == [(2, True, True)]


def test_an_out_of_range_initial_column_clamps_to_the_last_column(qapp: Any) -> None:
    """a stale index from a wider table clamps rather than raising"""
    handle = show_table_sort_dialog(
        TableSortDialogOptions(
            title="Sort", column_count=2, on_submit=lambda _c, _d, _h: None, initial_column=9
        )
    )
    try:
        assert handle.column_combo.currentIndex() == 1
    finally:
        handle.close()
