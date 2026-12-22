# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""C-speed replacements for the pure-Python encoders reportlab falls back to.

reportlab ships a C accelerator (``reportlab.pdfbase._rl_accel``) that supplies
``asciiBase85Encode`` and ``fp_str``. When the wheel is installed without a compiler the
library silently keeps its Python versions, which encode every embedded image one 32-bit word
at a time. ``base64.a85encode`` is the same ASCII-85 alphabet implemented in C and ships with
CPython, so the encoding work can move to C without adding a dependency or a build step.
"""

from __future__ import annotations

import base64
from typing import Any, Final

import reportlab.pdfbase.pdfdoc as pdfdoc  # type: ignore[import-untyped]

#: Samples the replacement must reproduce before it is installed: the four
#: remainder sizes, the all-zero word that encodes as ``z``, and a blob long
#: enough to exercise many words.
_VERIFICATION_SAMPLES: Final[tuple[bytes, ...]] = (
    b"",
    b"x",
    b"xy",
    b"xyz",
    bytes(4),
    bytes(8),
    bytes(range(256)) * 5,
)

_installed = False


def ascii_base85(data: bytes) -> str:
    """Encode ``data`` the way a PDF content stream carries binary data."""
    return base64.a85encode(data).decode("ascii") + "~>"


def install_fast_base85() -> bool:
    """Install :func:`ascii_base85` as reportlab's encoder when it is equivalent.

    Returns whether the fast path is active. Safe to call repeatedly.
    """
    global _installed
    if _installed:
        return True
    current: Any = pdfdoc.asciiBase85Encode
    for sample in _VERIFICATION_SAMPLES:
        if current(sample) != ascii_base85(sample):
            return False
    pdfdoc.asciiBase85Encode = ascii_base85
    _installed = True
    return True
