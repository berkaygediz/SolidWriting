# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for load order."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.pdf import font_resolver
from solidwriting.formats.pdf.font_resolver import (
    builtins_registered,
    fonts_dir,
    fonts_loaded,
    register_builtin_fonts,
    register_custom_font_bytes,
    resolve_font,
)
from solidwriting.layout.custom_registry import (
    CustomFontDef,
    CustomFontFaceBytes,
    CustomFontFaces,
    FontsConfig,
    FontSizing,
    __reset_custom_fonts,
    default_font_registry,
    register_custom_fonts,
    set_active_font_registry,
)


@pytest.fixture(autouse=True)
def _module_registry() -> Iterator[None]:
    """Module registry."""
    before = dict(font_resolver._LOADED)
    font_resolver._LOADED.clear()
    __reset_custom_fonts()
    set_active_font_registry(default_font_registry())
    try:
        yield
    finally:
        font_resolver._LOADED.clear()
        font_resolver._LOADED.update(before)
        __reset_custom_fonts()
        set_active_font_registry(default_font_registry())


def test_loads_bundled_fonts_even_when_custom_fonts_were_registered_first() -> None:
    """
    "loads bundled fonts even when custom fonts were registered first"
    """
    arimo_bytes = (fonts_dir() / "Arimo-Regular.ttf").read_bytes()
    register_custom_fonts(
        FontsConfig(
            fonts=(
                CustomFontDef(
                    family="Brandish",
                    faces=CustomFontFaces(regular="x"),
                    sizing=FontSizing(ascent=0.9, descent=0.25),
                ),
            )
        )
    )
    register_custom_font_bytes(
        (CustomFontFaceBytes(family="Brandish", style="Regular", bytes=arimo_bytes),)
    )

    # The custom bytes populate the registry, but they must not count as the
    # bundled built-ins.
    assert fonts_loaded() is True
    assert builtins_registered() is False

    install_measure_host()
    register_builtin_fonts()
    assert builtins_registered() is True

    # A built-in family must still resolve (bundled clones were loaded).
    arial = resolve_font("Arial", False, False)
    assert arial.file == "Arimo-Regular.ttf"
    # And the custom family resolves to its own face.
    custom = resolve_font("Brandish", False, False)
    assert custom.file == "__custom__brandish-Regular.ttf"
    assert custom.substituted is False
