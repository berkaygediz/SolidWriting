# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Shared namespace and MIME constants for OpenDocument Text packages."""

from __future__ import annotations

from typing import Final

ODT_MIMETYPE: Final = "application/vnd.oasis.opendocument.text"
ODT_TEMPLATE_MIMETYPE: Final = "application/vnd.oasis.opendocument.text-template"
_ODT_MIMETYPES: Final = frozenset((ODT_MIMETYPE, ODT_TEMPLATE_MIMETYPE))
_FLAT_ODT_MIMETYPES: Final = frozenset(
    (
        ODT_MIMETYPE,
        ODT_TEMPLATE_MIMETYPE,
        "application/vnd.oasis.opendocument.text-flat-xml",
        "application/vnd.oasis.opendocument.text-template-flat-xml",
    )
)

_OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
_STYLE = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
_TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
_FO = "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
_TABLE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
_DRAW = "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
_XLINK = "http://www.w3.org/1999/xlink"
_MANIFEST = "urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"
_SVG = "urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"
_DC = "http://purl.org/dc/elements/1.1/"
_LOEXT = "urn:org:documentfoundation:names:experimental:office:xmlns:loext:1.0"
