# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The builder never mints session image URLs. A session URL is tied to one editor
process; a data: URL is self-contained, so built documents stay portable across the
editor and export hosts."""

from __future__ import annotations

import base64

__all__ = ["bytes_to_base64", "bytes_to_data_url"]


def bytes_to_base64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def bytes_to_data_url(data: bytes, mime: str) -> str:
    return f"data:{mime};base64,{bytes_to_base64(data)}"
