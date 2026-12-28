# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for legal notices, copyright lines, and About/license strings."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtWidgets import QLabel, QPlainTextEdit, QTableWidget

REPO_ROOT = Path(__file__).resolve().parents[1]
OFFICIAL_COPYRIGHT = "Copyright 2026 Berkay Gediz and SolidWriting contributors"


def _cell(table: QTableWidget, row: int, column: int) -> str:
    item = table.item(row, column)
    assert item is not None
    return item.text()


def test_official_copyright_line_in_notice_pyproject_and_about_dialog(build: Any) -> None:
    notice = (REPO_ROOT / "NOTICE").read_text(encoding="utf-8")
    assert OFFICIAL_COPYRIGHT in notice

    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    authors = [author["name"] for author in pyproject["project"]["authors"]]
    assert authors == ["Berkay Gediz and SolidWriting contributors"]

    license_text = (REPO_ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "Apache License" in license_text
    assert "Version 2.0, January 2004" in license_text
    assert "limitations under the License." in license_text

    editor = build(doc=doc_of("Legal notice check"), ribbon=True)
    handle = editor.open_about_guide_dialog(initial_tab="about")
    try:
        copyright_label = handle.dialog.findChild(QLabel, "sw-about-copyright")
        assert copyright_label is not None
        assert copyright_label.text() == OFFICIAL_COPYRIGHT

        libs_table = handle.dialog.findChild(QTableWidget, "sw-about-libs-table")
        assert libs_table is not None
        rows = [
            (_cell(libs_table, row, 0), _cell(libs_table, row, 1))
            for row in range(libs_table.rowCount())
        ]
        assert ("uharfbuzz", "Apache-2.0") in rows
        assert ("unified-libs", "Apache-2.0") in rows
        assert ("Bundled fonts (15 families)", "OFL-1.1 / Bitstream Vera / GUST") in rows

        lic_view = handle.dialog.findChild(QPlainTextEdit, "sw-about-lic")
        assert lic_view is not None
        lic_text = lic_view.toPlainText()
        assert "Apache License" in lic_text
        assert OFFICIAL_COPYRIGHT in lic_text
        assert "Bootstrap Icons" in lic_text
        assert "Source Sans 3" in lic_text
    finally:
        handle.close()


def test_code_of_conduct_contributor_covenant_release_gate_contact() -> None:
    coc_path = REPO_ROOT / "CODE_OF_CONDUCT.md"
    assert coc_path.is_file()
    coc = coc_path.read_text(encoding="utf-8")
    for phrase in (
        "Contributor Covenant",
        "version 2.1",
        "Our Pledge",
        "Enforcement Guidelines",
        "Permanent Ban",
    ):
        assert phrase in coc
    assert "https://github.com/berkaygediz/solidwriting/issues" in coc
    assert "release gate" in coc
    assert "[INSERT CONTACT METHOD]" not in coc
    assert not re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", coc)

    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "CODE_OF_CONDUCT.md" in readme


def test_third_party_notices_include_bootstrap_icons_and_ofl_font_records() -> None:
    notices = (REPO_ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    notice = (REPO_ROOT / "NOTICE").read_text(encoding="utf-8")

    assert "SIL OPEN FONT LICENSE Version 1.1" in notices
    font_records = (
        ("Source Sans 3", "Copyright 2010-2024 Adobe"),
        ("Source Serif 4", "Copyright 2014-2024 Adobe"),
        ("Inter", "Copyright 2016 The Inter Project Authors"),
        ("JetBrains Mono", "Copyright 2020 The JetBrains Mono Project Authors"),
    )
    for family, copyright_line in font_records:
        assert family in notices
        assert copyright_line in notices
        assert family in notice

    source_rows = [
        line
        for line in notices.splitlines()
        if line.startswith(("| Source Sans 3 |", "| Source Serif 4 |"))
    ]
    assert len(source_rows) == 2
    assert all("`Source`" in row for row in source_rows)

    assert "Bootstrap Icons" in notices
    assert "Copyright (c) 2019-2024 The Bootstrap Authors" in notices
    assert "MIT License" in notices
    assert "Permission is hereby granted, free of charge" in notices
    assert 'THE SOFTWARE IS PROVIDED "AS IS"' in notices
    assert "Bootstrap Icons" in notice
    assert "MIT License" in notice
    assert "PyJNIus" in notices
    assert "Kivy Team" in notices
    assert "PyJNIus" in notice
    pyjnius_license = (
        REPO_ROOT / "packaging" / "android" / "licenses" / "PyJNIus-LICENSE.txt"
    ).read_text(encoding="utf-8")
    assert "MIT License" in pyjnius_license
    assert "Kivy Team" in pyjnius_license
