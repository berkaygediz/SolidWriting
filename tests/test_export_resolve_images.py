# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the main-thread image resolver.

No Qt, no I/O: the stub never touches the network."""

from __future__ import annotations

import pytest

import solidwriting.formats.export_images as export_images
from solidwriting.formats.export_images import FetchResponse, resolve_images
from solidwriting.model.document import Document, ImageBlock, PageMargins, SectionProps

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


def img(img_id: str, src: str) -> ImageBlock:
    return ImageBlock(
        id=img_id,
        revision=0,
        src=src,
        width_px=10,
        height_px=10,
        align="left",
    )


def doc(srcs: list[str]) -> Document:
    return Document(
        section=SECTION,
        blocks=tuple(img(f"i{i}", s) for i, s in enumerate(srcs)),
    )


class _StubResponse:
    """Tests for StubResponse."""

    def __init__(self, ok: bool, status: int = 200, payload: bytes | None = None) -> None:
        self.ok = ok
        self.status = status
        self.payload = payload

    def array_buffer(self) -> bytes:
        if self.payload is None:
            raise AttributeError("arrayBuffer")
        return self.payload


def _rejecting(src: str) -> FetchResponse:
    raise TypeError("Failed to fetch")




def test_flags_an_external_url_whose_fetch_rejects_cors_network_as_failedexternal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    "flags an external URL whose fetch rejects (CORS/network) as failedExternal"
    """
    monkeypatch.setattr(export_images, "_fetch", _rejecting)
    result = resolve_images(doc(["https://cdn.example.com/a.jpg"]))
    assert result.failed_external == ["https://cdn.example.com/a.jpg"]
    assert result.images.get("https://cdn.example.com/a.jpg") is None


def test_flags_an_external_url_returning_a_non_ok_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    "flags an external URL returning a non-OK status"
    """
    monkeypatch.setattr(
        export_images, "_fetch", lambda _src: _StubResponse(ok=False, status=403)
    )
    result = resolve_images(doc(["https://cdn.example.com/forbidden.png"]))
    assert result.failed_external == ["https://cdn.example.com/forbidden.png"]


def test_embeds_an_external_url_that_fetches_successfully_no_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    "embeds an external URL that fetches successfully (no warning)"
    """
    monkeypatch.setattr(
        export_images,
        "_fetch",
        lambda _src: _StubResponse(ok=True, payload=bytes([1, 2, 3])),
    )
    result = resolve_images(doc(["https://cdn.example.com/ok.png"]))
    assert result.failed_external == []
    assert result.images["https://cdn.example.com/ok.png"] == bytes([1, 2, 3])


def test_does_not_flag_non_external_session_image_or_data_srcs_that_fail_only_https(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    "does not flag session image or data: sources that fail - only http(s)"
    """

    # including the data: URL, which the default _fetch would decode.
    monkeypatch.setattr(export_images, "_fetch", _rejecting)
    result = resolve_images(doc(["sw-image:https://app/abc", "data:image/png;base64,AAAA"]))
    assert result.failed_external == []
