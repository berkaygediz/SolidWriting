# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The Qt side of the clone-token font aliases.

The clone tokens emitted by :func:`solidwriting.layout.clones.char_style_to_font`
(``Cousine``, ``TimesNewRoman``, ...) are names the Qt font database has no face for: the
bundled clone TTFs are never added to it, so :class:`QFont` falls back to the generic default
face and every advance width comes out too narrow - the wrapped text runs long, pages get
short (``schema sample`` measured 687 pages against OOXML's 735 before the alias).
"""

from __future__ import annotations

from PySide6.QtGui import QFont

from solidwriting.layout.clones import char_style_to_font
from solidwriting.model.document import CharStyle


def test_the_registry_maps_the_clone_token_onto_the_word_face(qapp: object) -> None:
    from solidwriting.ui.main_window import _CANONICAL_FONT_SUBSTITUTIONS

    assert ("Cousine", "Courier New") in _CANONICAL_FONT_SUBSTITUTIONS
    assert ("TimesNewRoman", "Times New Roman") in _CANONICAL_FONT_SUBSTITUTIONS


def test_qt_resolves_the_clone_token_through_that_registry(qapp: object) -> None:
    """``QFont.substitute`` answers the installed alias; without the import
    call it would answer the token itself and the fallback face wins.
    Qt normalises the registered name to lower case, hence the ``.lower``."""
    from solidwriting.ui.main_window import _CANONICAL_FONT_SUBSTITUTIONS

    for token, canonical in _CANONICAL_FONT_SUBSTITUTIONS:
        assert QFont.substitute(token).lower() == canonical.lower()


def test_the_emitter_keeps_sending_the_clone_token(qapp: object) -> None:
    """Guard the premise the alias exists for: the token never becomes the
    real name. Font strings are recorded verbatim into rendered test images, so
    the mapping has to stay on the Qt side alone.
    """
    courier = CharStyle("Courier New", 13.33, False, False, False, False, "#000000")
    assert char_style_to_font(courier).endswith(" Cousine")

    times = CharStyle("Times New Roman", 16.0, False, False, False, False, "#000000")
    assert char_style_to_font(times).endswith(" Tinos")
