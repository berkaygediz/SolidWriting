#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Generate deterministic packaging icon assets from ``branding/icon.png``.

Creates the MSIX tile assets referenced by
``packaging/desktop/windows/AppxManifest.xml``, a committed macOS ICNS
fallback and the web favicon copy. Images preserve the source aspect ratio on
the brand background colour ``#1E3A5F`` from ``branding/icon.svg``.

Usage::

    python tools/build_assets.py
    python tools/build_assets.py --check
"""

from __future__ import annotations

import argparse
import io
import sys
from pathlib import Path

from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCE_PNG = REPO_ROOT / "branding" / "icon.png"
SOURCE_SVG = REPO_ROOT / "branding" / "icon.svg"
WINDOWS_ASSETS_DIR = REPO_ROOT / "packaging" / "desktop" / "windows" / "Assets"
MACOS_ICNS = REPO_ROOT / "packaging" / "desktop" / "macos" / "SolidWriting.icns"
WEB_ICON = REPO_ROOT / "solidwriting-web" / "icon.svg"
BRAND_BACKGROUND = (0x1E, 0x3A, 0x5F, 255)

WINDOWS_LOGO_SIZES: dict[str, tuple[int, int]] = {
    "StoreLogo.png": (50, 50),
    "Square44x44Logo.png": (44, 44),
    "Square150x150Logo.png": (150, 150),
    "Wide310x150Logo.png": (310, 150),
    "Square310x310Logo.png": (310, 310),
}


def _render_png(source: Image.Image, size: tuple[int, int]) -> bytes:
    width, height = size
    canvas = Image.new("RGBA", size, BRAND_BACKGROUND)
    shortest = min(width, height)
    padding = max(2, round(shortest * 0.08))
    inner_w = max(1, width - 2 * padding)
    inner_h = max(1, height - 2 * padding)
    scale = min(inner_w / source.width, inner_h / source.height)
    resized_w = max(1, round(source.width * scale))
    resized_h = max(1, round(source.height * scale))
    resized = source.resize((resized_w, resized_h), Image.Resampling.LANCZOS)
    offset_x = (width - resized_w) // 2
    offset_y = (height - resized_h) // 2
    canvas.alpha_composite(resized, (offset_x, offset_y))
    buffer = io.BytesIO()
    canvas.save(buffer, format="PNG", optimize=True, compress_level=9)
    return buffer.getvalue()


def _image_content_matches(expected: bytes, actual: bytes) -> bool:
    """Compare decoded RGBA pixels so encoder differences do not fail the check."""
    try:
        with Image.open(io.BytesIO(expected)) as expected_image:
            expected_rgba = expected_image.convert("RGBA")
            with Image.open(io.BytesIO(actual)) as actual_image:
                actual_rgba = actual_image.convert("RGBA")
                return (
                    expected_rgba.size == actual_rgba.size
                    and expected_rgba.tobytes() == actual_rgba.tobytes()
                )
    except (OSError, ValueError):
        return False


def _path_matches(path: Path, expected: bytes) -> bool:
    """Check a committed asset by pixels for images and by bytes otherwise."""
    try:
        actual = path.read_bytes()
    except OSError:
        return False
    if path.suffix.lower() in {".png", ".icns"}:
        return _image_content_matches(expected, actual)
    return actual == expected


def build_assets() -> dict[Path, bytes]:
    if not SOURCE_PNG.is_file():
        raise RuntimeError(f"missing source icon: {SOURCE_PNG}")
    if not SOURCE_SVG.is_file():
        raise RuntimeError(f"missing source SVG: {SOURCE_SVG}")
    with Image.open(SOURCE_PNG) as raw:
        source = raw.convert("RGBA")
    if source.size != (512, 512):
        raise RuntimeError(f"expected 512x512 branding/icon.png, got {source.size}")
    outputs: dict[Path, bytes] = {}
    for name, size in WINDOWS_LOGO_SIZES.items():
        outputs[WINDOWS_ASSETS_DIR / name] = _render_png(source, size)
    icns_buffer = io.BytesIO()
    source.save(icns_buffer, format="ICNS")
    outputs[MACOS_ICNS] = icns_buffer.getvalue()
    outputs[WEB_ICON] = SOURCE_SVG.read_bytes()
    return outputs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify committed assets")
    args = parser.parse_args(argv)
    try:
        outputs = build_assets()
    except (OSError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    status = 0
    for path, data in sorted(outputs.items()):
        relative = path.relative_to(REPO_ROOT)
        if args.check:
            if not _path_matches(path, data):
                print(f"out of date: {relative}", file=sys.stderr)
                status = 1
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            print(f"wrote {relative} ({len(data)} bytes)")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
