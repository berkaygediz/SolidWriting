# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""MIME types used across import/export and the collaboration backend.

Single source so the long OOXML type string isn't retyped (and mistyped) per file.
"""

__all__ = [
    "DOCX_MIME",
    "OCTET_STREAM_MIME",
    "PDF_MIME",
    "PNG_MIME",
]

#: OOXML WordprocessingML document (.docx).
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
#: Portable Document Format (.pdf).
PDF_MIME = "application/pdf"
#: PNG image - the default for rasterized/unknown editor media.
PNG_MIME = "image/png"
#: Opaque binary fallback when a media item's type is unknown.
OCTET_STREAM_MIME = "application/octet-stream"
