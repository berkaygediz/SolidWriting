# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Font slots in exported style patches remain independently inherited."""

from solidwriting.formats.docx.styles import create_style_resolver, parse_styles_xml
from solidwriting.formats.docx.styles_xml import styles_xml
from solidwriting.formats.docx.theme import EMPTY_THEME
from solidwriting.formats.docx.types import IRRunProps, WarningSink
from solidwriting.model.stylesheet import NamedStyle, Stylesheet


def test_partial_style_latin_font_preserves_inherited_complex_script() -> None:
    sheet = Stylesheet(
        default_style_id="Base",
        styles=(
            NamedStyle(
                id="Base",
                name="Base",
                char={"font_family": "Calibri", "font_family_complex_script": "Amiri"},
                para={},
            ),
            NamedStyle(
                id="Child",
                name="Child",
                based_on="Base",
                char={"font_family": "Arial"},
                para={},
            ),
        ),
    )
    data = parse_styles_xml(styles_xml(sheet), WarningSink())
    assert data.styles["Child"].r_pr.font_cs is None
    resolved = create_style_resolver(data, EMPTY_THEME).run("Child", IRRunProps())
    assert resolved.font_ascii == "Arial"
    assert resolved.font_cs == "Amiri"
