# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""``QClipboard``/``QMimeData`` ↔ clipboard flavors - the Qt half of copy/cut/paste."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QMimeData
from PySide6.QtGui import QClipboard

from solidwriting.input.clipboard import (
    CONTENT_MIME,
    ClipboardContent,
    ClipboardFlavors,
    DocFragment,
    content_for_token,
    fragment_to_html,
    fragment_to_plain_text,
    html_to_fragment,
    register_content,
)
from solidwriting.input.ime_proxy import PastePayload

__all__ = [
    "attach_content",
    "content_from_mime",
    "fragment_from_mime",
    "mime_from_flavors",
    "mime_from_fragment",
    "payload_from_mime",
    "read_clipboard_content",
    "read_clipboard_fragment",
    "read_clipboard_payload",
    "write_clipboard_flavors",
    "write_clipboard_fragment",
]


def attach_content(mime: QMimeData, content: ClipboardContent) -> None:
    """Name an in-process copy on the payload without copying its blocks.

    The token is minted here, on the thread that is about to hand the payload to
    the clipboard, so a copy made on a worker thread still registers its content
    at write time.
    """
    token = register_content(content)
    mime.setData(CONTENT_MIME, QByteArray(token.encode("ascii")))


def mime_from_flavors(flavors: ClipboardFlavors) -> QMimeData:
    """Build the copy payload: ``{ html, text }`` → ``QMimeData`` (both flavors).

    ``text/html`` AND ``text/plain`` are always set together (the HTML flavor is
    what keeps external rich-text editor styles on paste). A copy made by this process
    also carries the block payload token, so pasting back into SolidWriting
    keeps tables, images, shapes and equations intact.
    """
    mime = QMimeData()
    mime.setHtml(flavors.html)
    mime.setText(flavors.text)
    if flavors.content is not None:
        attach_content(mime, flavors.content)
    return mime


def mime_from_fragment(fragment: DocFragment) -> QMimeData:
    """Serialize a model fragment to the two clipboard flavors (a text copy/cut).

    ``fragmentToHtml``/``fragmentToPlainText`` → ``setData`` on both flavors.
    """
    return mime_from_flavors(
        ClipboardFlavors(
            html=fragment_to_html(fragment),
            text=fragment_to_plain_text(fragment),
        )
    )


def payload_from_mime(mime: QMimeData) -> PastePayload:
    """Read both flavors as the ``imeProxy`` paste payload (falsy ⇒ ``None``).
    null`` and the same for ``text/plain``; an absent/empty flavor therefore
    becomes ``None``."""
    return PastePayload(html=mime.html() or None, text=mime.text() or None)


def fragment_from_mime(mime: QMimeData) -> DocFragment | None:
    """``text/html`` flavor → model fragment; ``None`` when absent/unparseable.

    ``htmlToFragment(html)`` and only a non-null fragment is inserted; an
    empty or unparsable payload falls through to the plain-text pass.
    """
    html = mime.html()
    if not html:
        return None
    return html_to_fragment(html)


def content_from_mime(mime: QMimeData) -> ClipboardContent | None:
    """The in-process copy named by the payload token, if it is still live."""
    if not mime.hasFormat(CONTENT_MIME):
        return None
    raw = bytes(mime.data(CONTENT_MIME).data())
    try:
        token = raw.decode("ascii")
    except UnicodeDecodeError:
        return None
    return content_for_token(token)


def write_clipboard_flavors(clipboard: QClipboard, flavors: ClipboardFlavors) -> None:
    """Copy/cut: put both flavors on the system clipboard (synchronously).
    collapses to one ``setMimeData`` - ."""
    clipboard.setMimeData(mime_from_flavors(flavors))


def write_clipboard_fragment(clipboard: QClipboard, fragment: DocFragment) -> None:
    """Copy/cut: serialize the selected fragment onto the clipboard.

    cell-rectangle and text-selection branches both end in these two flavors.
    """
    clipboard.setMimeData(mime_from_fragment(fragment))


def read_clipboard_payload(clipboard: QClipboard) -> PastePayload:
    """Read the current clipboard as ``PastePayload(html, text)``.
    :func:`read_clipboard_fragment` first, fall back to the plain text."""
    return payload_from_mime(clipboard.mimeData())


def read_clipboard_fragment(clipboard: QClipboard) -> DocFragment | None:
    """Read the clipboard's HTML flavor as a model fragment (``None`` if none).

    a host pastes this first and only then the text from
    :func:`read_clipboard_payload`.
    """
    return fragment_from_mime(clipboard.mimeData())


def read_clipboard_content(clipboard: QClipboard) -> ClipboardContent | None:
    """Read the in-process block payload named by the clipboard token."""
    return content_from_mime(clipboard.mimeData())
