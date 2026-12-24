# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Build the optional DOCX scanner when a suitable C compiler is available."""

from pathlib import Path

from setuptools import Extension, setup


def _project_version() -> str:
    version_file = Path(__file__).resolve().parent / "VERSION"
    if not version_file.is_file():
        raise RuntimeError("VERSION file is missing; it is the single version source (A26)")
    version = version_file.read_text(encoding="utf-8").strip()
    if not version:
        raise RuntimeError("VERSION file is empty")
    return version


setup(
    version=_project_version(),
    ext_modules=[
        Extension(
            "solidwriting.formats.docx.native._body_scanner",
            ["solidwriting/formats/docx/native/_body_scanner.c"],
            optional=True,
        )
    ],
)
