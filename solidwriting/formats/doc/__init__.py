# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""SolidWriting legacy legacy binary document (.doc) parser and importer."""

from __future__ import annotations

from unified_libs.cfb import CfbEntry, CfbError, CfbFile
from unified_libs.msdoc.errors import DocError, EncryptedDocError

from solidwriting.formats.doc.importer import load_document

__all__ = [
    "CfbEntry",
    "CfbError",
    "CfbFile",
    "DocError",
    "EncryptedDocError",
    "load_document",
]
