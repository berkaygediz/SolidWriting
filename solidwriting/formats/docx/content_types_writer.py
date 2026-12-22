# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""NAME PAIRING (both modules exist on purpose, they do NOT collide)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from unified_libs.xml.write import XML_DECL, el

__all__ = ["CT", "content_types_xml"]

CT: Final[dict[str, str]] = {
    "document": "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
    "documentMacroEnabled": "application/vnd.ms-word.document.macroEnabled.main+xml",
    "styles": "application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml",
    "numbering": "application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml",
    "footnotes": "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml",
    "endnotes": "application/vnd.openxmlformats-officedocument.wordprocessingml.endnotes+xml",
    "settings": "application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml",
    "fontTable": "application/vnd.openxmlformats-officedocument.wordprocessingml.fontTable+xml",
    "comments": "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml",
    "commentsExtended": (
        "application/vnd.openxmlformats-officedocument."
        "wordprocessingml.commentsExtended+xml"
    ),
    "commentsIds": "application/vnd.openxmlformats-officedocument.wordprocessingml.commentsIds+xml",
    "commentsExtensible": (
        "application/vnd.openxmlformats-officedocument."
        "wordprocessingml.commentsExtensible+xml"
    ),
    "people": "application/vnd.openxmlformats-officedocument.wordprocessingml.people+xml",
    "header": "application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml",
    "footer": "application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml",
    "theme": "application/vnd.openxmlformats-officedocument.theme+xml",
    # docProps - the package properties Word reads on File > Info.
    "coreProperties": "application/vnd.openxmlformats-package.core-properties+xml",
    "appProperties": (
        "application/vnd.openxmlformats-officedocument.extended-properties+xml"
    ),
    "customProperties": "application/vnd.openxmlformats-officedocument.custom-properties+xml",
}


def content_types_xml(
    overrides: Sequence[tuple[str, str]],
    image_exts: Sequence[tuple[str, str]],
) -> str:
    """
    ``overrides``: ``[partName, contentType]`` pairs (one Override per part).
    ``image_exts``: ``[ext, contentType]`` pairs for the image Default rules.
    """
    defaults = (
        el(
            "Default",
            {
                "Extension": "rels",
                "ContentType": "application/vnd.openxmlformats-package.relationships+xml",
            },
        )
        + el("Default", {"Extension": "xml", "ContentType": "application/xml"})
        + "".join(el("Default", {"Extension": ext, "ContentType": ct}) for ext, ct in image_exts)
    )
    over = "".join(el("Override", {"PartName": part, "ContentType": ct}) for part, ct in overrides)
    return XML_DECL + el(
        "Types",
        {"xmlns": "http://schemas.openxmlformats.org/package/2006/content-types"},
        defaults + over,
    )
