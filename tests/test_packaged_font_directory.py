# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for locating fonts in the installed application package."""

from pathlib import Path

import pytest

from solidwriting.formats.pdf import font_resolver


def test_font_directory_is_package_local(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from solidwriting import resources

    package = tmp_path / "package"
    directory = package / "assets" / "fonts"
    directory.mkdir(parents=True)
    monkeypatch.setattr(resources, "__file__", str(package / "resources.py"))
    monkeypatch.setattr(font_resolver, "_FONTS_DIR", None)
    monkeypatch.chdir(tmp_path)

    assert resources.fonts_dir() == directory
    assert font_resolver.fonts_dir() == directory


def test_times_family_uses_bundled_tinos() -> None:
    from solidwriting.layout.clones import FONT_STYLES, clone_family_for

    assert clone_family_for("Times New Roman") == ("Tinos", False)
    assert all(
        (font_resolver.fonts_dir() / f"Tinos-{style}.ttf").is_file() for style in FONT_STYLES
    )


def test_legacy_fallback_tokens_reach_the_spaced_family_names() -> None:
    from solidwriting.layout.clones import clone_family_for

    assert clone_family_for("NotoSansSC") == ("Noto Sans SC", False)
    assert clone_family_for("NotoSansArabic") == ("Noto Sans Arabic", False)
    assert clone_family_for("NotoSansHebrew") == ("Noto Sans Hebrew", False)
    assert clone_family_for("StixTwoMath") == ("STIX Two Math", False)


def test_hangul_legacy_token_reaches_the_spaced_family_name() -> None:
    from solidwriting.layout.clones import clone_family_for

    assert clone_family_for("NotoSansKR") == ("Noto Sans KR", False)
    assert (font_resolver.fonts_dir() / "NotoSansKR-Regular.ttf").is_file()


def test_bundled_hangul_fallback_family_resolves_to_its_own_face(qapp: object) -> None:
    """The bundled Hangul fallback is installed in Qt's font database.

    See ``test_bundled_fallback_families_resolve_to_their_own_faces`` for why
    the database (not ``QFontInfo``) is the source of truth.
    """
    from PySide6.QtGui import QFontDatabase

    from solidwriting.layout.clones import HANGUL_FONT_FAMILY
    from solidwriting.ui.main_window import _load_bundled_faces

    _load_bundled_faces()
    registered = set(QFontDatabase.families())
    assert HANGUL_FONT_FAMILY in registered
    styles = QFontDatabase.styles(HANGUL_FONT_FAMILY)
    assert styles, f"{HANGUL_FONT_FAMILY} has no registered style"
    assert QFontDatabase.font(HANGUL_FONT_FAMILY, styles[0], 12).family() == HANGUL_FONT_FAMILY


def test_bundled_fallback_families_resolve_to_their_own_faces(qapp: object) -> None:
    """Each bundled fallback exposes its own family and face in Qt's database.

    ``QFontInfo`` is deliberately not used here: Qt caches fallback resolution
    globally, so after a long UI session it can report an unrelated installed
    face for a family that is registered correctly. The database is the stable
    source of truth for what the package installed.
    """
    from PySide6.QtGui import QFontDatabase

    from solidwriting.layout.clones import (
        ARABIC_FONT_FAMILY,
        CJK_FONT_FAMILY,
        HEBREW_FONT_FAMILY,
        MATH_FONT_FAMILY,
    )
    from solidwriting.ui.main_window import _load_bundled_faces

    _load_bundled_faces()
    registered = set(QFontDatabase.families())
    for family in (MATH_FONT_FAMILY, CJK_FONT_FAMILY, ARABIC_FONT_FAMILY, HEBREW_FONT_FAMILY):
        assert family in registered
        styles = QFontDatabase.styles(family)
        assert styles, f"{family} has no registered style"
        assert QFontDatabase.font(family, styles[0], 12).family() == family
