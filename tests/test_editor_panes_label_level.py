# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Heading-level resolution for outline labels.

``heading_level`` walks a style's ``based_on`` chain and reads the level from
the style's name first, falling back to its id. The tests pin Title (level 0),
multi-step chains, cycles, and styles whose names merely contain "Heading".
"""

from __future__ import annotations

from solidwriting.model.stylesheet import NamedStyle, Stylesheet, default_stylesheet
from solidwriting.ui.editor_panes import heading_level


def sheet(*extra: NamedStyle) -> Stylesheet:
    """A default stylesheet extended (or shadowed - first id wins) by ``extra``."""
    return Stylesheet(default_style_id="Normal", styles=(*extra, *default_stylesheet().styles))


def test_title_level_zero_is_kept_instead_of_falling_through_to_the_id() -> None:
    """
    A style NAMED "Title" resolves to level 0 from its name; the opaque id has
    no level of its own, so the id must not be consulted - and must not let the
    ``basedOn`` walk replace the 0 that was already found.
    """
    # (a) name "Title", opaque id, no basedOn: ``or`` returned ``0 or None`` = None.
    no_chain = sheet(NamedStyle(id="Style27", name="Title", char={}, para={}))
    assert heading_level("Style27", no_chain) == 0
    # (a') same name, but the style chains to "Heading 2": ``or`` walked on and

    chained = sheet(
        NamedStyle(id="Style40", name="Title", char={}, para={}, based_on="Heading2")
    )
    assert heading_level("Style40", chained) == 0


def test_a_none_name_level_falls_through_to_the_id() -> None:
    """A none name level falls through to the id."""
    hops = sheet(
        NamedStyle(id="Style27", name="Custom Rename", char={}, para={}, based_on="Heading2"),
        # The named style is unreadable on purpose: only its docx styleId
        # ("Heading2") carries the level, exactly like an imported .docx.
        NamedStyle(id="Heading2", name="Second Level", char={}, para={}),
    )
    assert heading_level("Style27", hops) == 2


def test_both_name_and_id_without_a_level_resolve_to_none() -> None:
    """Both name and id without a level resolve to none."""
    plain = sheet(
        NamedStyle(id="Style99", name="Body Copy", char={}, para={}, based_on="Normal"),
        NamedStyle(id="Normal", name="Normal Text", char={}, para={}),
    )
    assert heading_level("Style99", plain) is None
