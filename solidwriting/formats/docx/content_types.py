# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""DOCX content-type reader adapter over :mod:`unified_libs.opc.content_types`.

The writing side - ``content_types_xml`` - lives in
:mod:`solidwriting.formats.docx.content_types_writer`.
"""

from __future__ import annotations

from typing import cast

from unified_libs.opc.content_types import (
    MAIN_DOCUMENT_CONTENT_TYPES as _MAIN_CONTENT_TYPES,  # noqa: F401 - compatibility alias
)
from unified_libs.opc.content_types import find_main_document_part as _find_main_document_part
from unified_libs.opc.errors import PackageError

from solidwriting.formats.docx.types import ImportError, ImportErrorCode

__all__ = ["find_main_document_part"]


def find_main_document_part(content_types_xml: str) -> str | None:
    """Locate the main document part, mapping malformed XML to ``ImportError``."""
    try:
        return _find_main_document_part(content_types_xml)
    except PackageError as exc:
        raise ImportError(cast(ImportErrorCode, exc.code), str(exc)) from None
