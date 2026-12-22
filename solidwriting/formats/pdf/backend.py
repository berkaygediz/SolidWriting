# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Create the ReportLab PDF document used by the exporter."""

from __future__ import annotations

from typing import Any

__all__ = ["create_document"]


def create_document(*, compress: bool) -> Any:
    """Create the ReportLab document implementation.

    The return type is intentionally untyped: the concrete implementation
    satisfies the shared paint seam structurally.
    """
    from solidwriting.formats.pdf.pdf_document import PdfDocument

    return PdfDocument(auto_first_page=False, compress=compress)
