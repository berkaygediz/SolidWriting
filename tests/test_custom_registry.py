# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for custom registry."""

from __future__ import annotations

import dataclasses
import warnings

import pytest

from solidwriting.layout.clones import (
    CLONE_METRICS,
    ToolbarFontsConfig,
    clone_family_for,
    metrics_for,
    toolbar_fonts,
)
from solidwriting.layout.custom_registry import (
    CustomFontDef,
    CustomFontFaces,
    FontsConfig,
    FontSizing,
    __reset_custom_fonts,
    all_custom_fonts,
    create_font_registry,
    custom_font_file_name,
    custom_metrics,
    default_font_registry,
    register_custom_fonts,
    set_active_font_registry,
)

INTER: CustomFontDef = CustomFontDef(
    family="Inter",
    faces=CustomFontFaces(
        regular="https://x/Inter-Regular.ttf",
        bold="https://x/Inter-Bold.ttf",
    ),
    sizing=FontSizing(ascent=0.95, descent=0.24),
)


@pytest.fixture(autouse=True)
def _reset_registry_state():
    yield
    __reset_custom_fonts()
    set_active_font_registry(default_font_registry())


# ---------------------------------------------------------------------------
# Custom font overlay


def test_resolves_a_registered_custom_family_to_itself_not_substituted():
    """resolves a registered custom family to itself (not substituted)"""
    register_custom_fonts(FontsConfig(fonts=(INTER,)))
    assert clone_family_for("Inter") == ("Inter", False)
    # case/quote-insensitive, like built-in resolution
    assert clone_family_for(' "inter" ') == ("Inter", False)


def test_leaves_builtin_resolution_intact_for_unregistered_families():
    """leaves built-in resolution intact for unregistered families"""
    assert clone_family_for("Calibri") == ("Carlito", False)
    assert clone_family_for("Nonesuch") == ("Arimo", True)


def test_returns_caller_supplied_metrics_for_a_custom_family_baked_for_clones():
    """returns caller-supplied metrics for a custom family, baked for clones"""
    register_custom_fonts(FontsConfig(fonts=(INTER,)))
    assert custom_metrics("Inter") == (0.95, 0.24)
    assert metrics_for("Inter") == (0.95, 0.24)
    assert metrics_for("Carlito") == CLONE_METRICS["Carlito"]


def test_a_custom_family_named_like_a_builtin_shadows_the_clone():
    """a custom family named like a built-in shadows the clone"""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        register_custom_fonts(FontsConfig(fonts=(dataclasses.replace(INTER, family="Calibri"),)))
    assert clone_family_for("Calibri") == ("Calibri", False)
    assert metrics_for("Calibri") == (0.95, 0.24)


def test_builds_a_stable_synthetic_file_name_per_family_and_style():
    """builds a stable synthetic file name per family+style"""
    assert custom_font_file_name("Inter", "Bold") == "__custom__inter-Bold.ttf"
    assert custom_font_file_name(" Inter ", "Regular") == "__custom__inter-Regular.ttf"


def test_rejects_invalid_size_and_woff2_and_warns_on_conflicting_redefine():
    """rejects invalid sizing and WOFF2, and warns on conflicting redefine"""
    with warnings.catch_warnings(record=True) as rec:
        warnings.simplefilter("always")
        register_custom_fonts(
            FontsConfig(
                fonts=(dataclasses.replace(INTER, family="BadSize", sizing=FontSizing(0.0, 0.2)),)
            )
        )
        register_custom_fonts(
            FontsConfig(
                fonts=(
                    dataclasses.replace(
                        INTER, family="Woff2", faces=CustomFontFaces(regular="https://x/F.woff2")
                    ),
                )
            )
        )
        register_custom_fonts(
            FontsConfig(
                fonts=(
                    dataclasses.replace(
                        INTER, family="Woff1", faces=CustomFontFaces(regular="https://x/F.woff")
                    ),
                )
            )
        )
        families = [f.family for f in all_custom_fonts()]
        assert "BadSize" not in families
        assert "Woff2" not in families  # Brotli-wrapped SFNT
        assert "Woff1" not in families  # zlib-wrapped SFNT

        register_custom_fonts(FontsConfig(fonts=(INTER,)))
        register_custom_fonts(
            FontsConfig(fonts=(dataclasses.replace(INTER, sizing=FontSizing(0.8, 0.2)),))
        )
        assert custom_metrics("Inter") == (0.8, 0.2)  # latest wins
        assert len(rec) > 0


def test_toolbar_built_ins_minus_disable_builtin_plus_custom_per_instance():
    """toolbar: built-ins minus disableBuiltin, plus custom (per-instance)"""
    register_custom_fonts(FontsConfig(fonts=(INTER,)))
    lst = toolbar_fonts(
        ToolbarFontsConfig(disable_builtin=("Calibri",), fonts=(INTER,))
    )
    values = [f.value for f in lst]
    assert "Calibri, sans-serif" not in values  # hidden
    assert "Arial, sans-serif" in values  # other built-ins stay
    inter_entry = next((f for f in lst if f.value == "Inter"), None)
    assert inter_entry is not None
    assert inter_entry.label == "Inter"  # custom appended
    # disableBuiltin does NOT affect resolution - Calibri still maps to its clone.
    assert clone_family_for("Calibri") == ("Carlito", False)


def test_toolbar_hides_custom_defs_that_would_fail_registration_so_they_always_resolve():
    """toolbar hides custom defs that would fail registration (so they always resolve)"""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        woff = dataclasses.replace(
            INTER, family="BadWoff", faces=CustomFontFaces(regular="https://x/B.woff2")
        )
        values = [f.value for f in toolbar_fonts(ToolbarFontsConfig(fonts=(INTER, woff)))]
    assert "Inter" in values
    assert "BadWoff" not in values  # cloneFamilyFor could never resolve it


def test_registry_instances_are_isolated_resolvers_read_the_active_one():
    """registry instances are isolated; resolvers read the ACTIVE one"""
    a = create_font_registry()
    b = create_font_registry()
    custom_a = dataclasses.replace(INTER, family="CustomSans")
    a.register(FontsConfig(fonts=(custom_a,)))
    b.register(
        FontsConfig(
            fonts=(dataclasses.replace(INTER, family="Roboto", sizing=FontSizing(0.7, 0.2)),)
        )
    )
    # Distinct synthetic face-key namespaces so two concurrent export jobs that both
    # define the same custom family with different bytes can't collide in the loaded map.
    assert a.face_key("CustomSans", "Regular") != b.face_key("CustomSans", "Regular")

    set_active_font_registry(a)
    assert clone_family_for("CustomSans") == ("CustomSans", False)
    assert clone_family_for("Roboto") == ("Arimo", True)  # not in A

    set_active_font_registry(b)
    assert clone_family_for("Roboto") == ("Roboto", False)
    assert clone_family_for("CustomSans") == ("Arimo", True)  # not in B
