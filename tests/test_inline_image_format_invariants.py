# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Formatting and text maps must not change inline image content."""

from dataclasses import replace

from solidwriting.editor.commands import _style_patch
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE
from solidwriting.model.document import InlineImage, Run
from solidwriting.model.ops import apply_style_patch_to_runs, map_text_in_runs


def test_inline_image_format_patch_preserves_payload() -> None:
    image = InlineImage(src="image", width_px=12, height_px=8)
    image_style = replace(DEFAULT_CHAR_STYLE, inline_image=image)
    runs = (Run("x", DEFAULT_CHAR_STYLE), Run("\ufffc", image_style))
    result = apply_style_patch_to_runs(
        runs, 0, 2, {"bold": True, "inline_image": image}
    )
    assert result[0].text == "x" and result[0].style.inline_image is None
    assert result[1].text == "\ufffc" and result[1].style.inline_image == image
    cleared = apply_style_patch_to_runs(result, 1, 2, {"inline_image": None})
    assert cleared[1].style.inline_image == image


def test_inline_image_text_map_preserves_sentinel() -> None:
    image = InlineImage(src="image", width_px=12, height_px=8)
    image_style = replace(DEFAULT_CHAR_STYLE, inline_image=image)
    runs = (Run("x", DEFAULT_CHAR_STYLE), Run("\ufffc", image_style), Run("y", DEFAULT_CHAR_STYLE))
    result = map_text_in_runs(runs, 0, 3, lambda text: text.upper().replace("\ufffc", "Z"))
    assert tuple(run.text for run in result) == ("X", "\ufffc", "Y")
    assert result[1].style.inline_image == image


def test_inline_image_style_sampling_excludes_payload() -> None:
    image = InlineImage(src="image", width_px=12, height_px=8)
    style = replace(DEFAULT_CHAR_STYLE, inline_image=image, bold=True)
    patch = _style_patch(style)
    assert "inline_image" not in patch
    assert patch["bold"] is True
