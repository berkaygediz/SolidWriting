# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Filesystem locations for bundled application resources."""

from __future__ import annotations

from pathlib import Path

__all__ = ["assets_dir", "fonts_dir", "icon_path"]


def assets_dir() -> Path:
    """Return the package's bundled assets directory."""
    return Path(__file__).resolve().parent / "assets"


def fonts_dir() -> Path:
    """Return the directory containing the bundled font faces and licenses."""
    directory = assets_dir() / "fonts"
    if not directory.is_dir():
        raise FileNotFoundError(f"SolidWriting font directory not found: {directory}")
    return directory


def icon_path() -> Path:
    """Return the path to the bundled application icon."""
    path = assets_dir() / "icon.png"
    if not path.is_file():
        raise FileNotFoundError(f"SolidWriting icon not found: {path}")
    return path
