# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the ribbon icon set."""

from __future__ import annotations

from typing import get_args

from solidwriting.ui.icons import FILLED_TEMPLATE, ICONS, SVG_TEMPLATE, IconName, filled, svg


def test_svg_and_filled_expand_the_body_like_the_template_helpers() -> None:
    """``${body}`` substitution, nothing else touched."""
    body = '<path d="M0 0"/>'
    assert svg(body) == SVG_TEMPLATE.replace("${body}", body)
    assert filled(body) == FILLED_TEMPLATE.replace("${body}", body)
    assert body in svg(body) and body in filled(body)
    # The outline wrapper carries the stroke attributes; the solid one does not.
    assert 'stroke="currentColor"' in svg(body) and 'fill="none"' in svg(body)
    assert 'stroke="none"' not in filled(body) and 'fill="currentColor"' in filled(body)



#: The three icons the Line and Page Breaks row needs, plus the crop marks
#: of Picture Tools ▸ Crop. They are pinned here byte-for-byte against the
#: rendered icon set.
EXTRA_ICONS: dict[str, str] = {
    "keepNext": '<path d="M3 3h10M3 6h10M3 10h10M3 13h10"/><path d="M6.6 7.5h2.8"/>',
    "keepLines": '<path d="M5 3H3.5v10H5"/><path d="M6.5 4.2h6M6.5 8h6M6.5 11.8h6"/>',
    "widowControl": '<path d="M3 4h10M3 7.5h10"/><path d="M3 12h5" stroke-dasharray="2.2 1.6"/>',
    "crop": '<path d="M1 5v10h10"/><path d="M5 1h10v10"/>',
}


def test_every_icon_entry_matches_its_source_byte_for_byte() -> None:
    """Check the locally defined extra icon shapes."""
    for key, body in EXTRA_ICONS.items():
        assert ICONS[key] == svg(body), key


def test_iconname_literal_carries_the_icon_keys_verbatim() -> None:
    """The public icon names match the available icons."""
    assert list(get_args(IconName)) == list(ICONS)


def test_every_icon_is_a_16_viewbox_svg_ready_for_display() -> None:
    """Markup-ready ``<svg viewBox="0 0 16 16" …>`` strings."""
    for key, value in ICONS.items():
        assert value.startswith('<svg viewBox="0 0 16 16" '), key
        assert value.endswith("</svg>"), key
        assert value.count("<svg") == 1 and value.count("</svg>") == 1, key


def test_rotate_is_the_glyph_the_object_controller_paints() -> None:
    """``ICONS.rotate`` matches the glyph the object controller paints."""
    from solidwriting.input.object_controller import ROTATE_GLYPH

    assert ICONS["rotate"] == ROTATE_GLYPH
    assert "M12.5 5.2A5 5 0 1 0 13.4 9" in ICONS["rotate"]
