# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Shared exception for the legacy ``.doc`` format layer.

The container (:mod:`unified_libs.cfb.cfb`) keeps its own ``CfbError`` -
container failure vs Word-format failure is a meaningful split; everything
from the FIB onward raises :class:`DocError`. The importer catches both at its
boundary and translates to a single ImportError (code + message), so no
``io.doc`` submodule depends on ``io.docx.types``.
"""

from __future__ import annotations

__all__ = ["DocError"]


class DocError(Exception):
    """Word binary-format failure (bad FIB, broken piece table, corrupt FKP)."""


class EncryptedDocError(DocError):
    """FIB ``fEncrypted`` is set: the document IS password-protected.

    Distinct from :class:`DocError` so the importer can surface the same
    ``ENCRYPTED`` ImportError code the .docx path uses for ``EncryptionInfo``
    containers - the .doc password flag lives in the FIB, not the container.
    """
