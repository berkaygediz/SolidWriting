# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Private image clipboard codec validation and portability."""

from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import replace

import pytest

from solidwriting.input.clipboard import DocFragment, FragmentBlock
from solidwriting.input.inline_image_clipboard import (
    MAX_PAYLOAD,
    decode_inline_image_clipboard,
    encode_inline_image_clipboard,
)
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import ImageCrop, InlineImage, Run


def _fragment(data: bytes) -> DocFragment:
    digest = hashlib.sha256(data).hexdigest()
    image = InlineImage(
        src="session-local", media_id=digest, width_px=20, height_px=30,
        crop=ImageCrop(0.1, 0.2, 0.1, 0.2), rotation=45,
    )
    style = replace(DEFAULT_CHAR_STYLE, bold=True)
    image_style = replace(style, inline_image=image)
    return DocFragment(
        blocks=(
            FragmentBlock(
                runs=(Run("before", style), Run("\ufffc", image_style), Run("\ufffc", image_style)),
                style=DEFAULT_PARA_STYLE,
            ),
            FragmentBlock(runs=(Run("after", style),), style=DEFAULT_PARA_STYLE),
        ),
        inline=False,
    )


def _accept(data: bytes) -> bool:
    return data == b"validated raster"


def test_private_image_codec_round_trip_deduplicates_portable_formatting() -> None:
    data = b"validated raster"
    digest = hashlib.sha256(data).hexdigest()
    fragment = _fragment(data)
    seen: list[bytes] = []

    def validate(value: bytes) -> bool:
        seen.append(value)
        return _accept(value)

    payload = encode_inline_image_clipboard(fragment, {digest: data}, validate)
    assert seen == [data]
    seen.clear()
    decoded = decode_inline_image_clipboard(payload, validate)
    assert seen == [data]
    assert decoded.media == {digest: data}
    assert not decoded.fragment.inline
    first = decoded.fragment.blocks[0]
    assert first.style.named_style is None
    assert first.runs[0].style.bold
    assert first.runs[0].style.field_id is None
    assert first.runs[0].style.link is None
    image = first.runs[1].style.inline_image
    assert image is not None
    assert image.src == f"sw-media:{digest}"
    assert image.crop == ImageCrop(0.1, 0.2, 0.1, 0.2)
    assert image.rotation == 45
    assert decoded.fragment.blocks[1].runs[0].text == "after"


def test_private_image_codec_rejects_unsupported_style() -> None:
    data = b"validated raster"
    digest = hashlib.sha256(data).hexdigest()
    fragment = _fragment(data)
    block = fragment.blocks[0]
    for style in (
        replace(block.runs[0].style, hidden=True),
        replace(block.runs[0].style, link="https://example.com"),
    ):
        changed = replace(block, runs=(replace(block.runs[0], style=style),))
        with pytest.raises(ValueError):
            encode_inline_image_clipboard(
                replace(fragment, blocks=(changed,)), {digest: data}, _accept
            )
    hidden_block = replace(block, style=replace(block.style, mark_hidden=True))
    with pytest.raises(ValueError):
        encode_inline_image_clipboard(
            replace(fragment, blocks=(hidden_block,)), {digest: data}, _accept
        )


def test_private_image_codec_rejects_invalid_unicode() -> None:
    data = b"validated raster"
    digest = hashlib.sha256(data).hexdigest()
    fragment = _fragment(data)
    block = fragment.blocks[0]
    for text in ("\ud800", "\x01"):
        changed = replace(block, runs=(replace(block.runs[0], text=text),))
        with pytest.raises(ValueError):
            encode_inline_image_clipboard(
                replace(fragment, blocks=(changed,)), {digest: data}, _accept
            )


def test_private_image_codec_rejects_validator_failure_and_exceptions() -> None:
    data = b"validated raster"
    digest = hashlib.sha256(data).hexdigest()
    fragment = _fragment(data)
    payload = encode_inline_image_clipboard(fragment, {digest: data}, _accept)
    with pytest.raises(ValueError):
        encode_inline_image_clipboard(fragment, {digest: data}, lambda _: False)
    with pytest.raises(ValueError):
        decode_inline_image_clipboard(payload, lambda _: False)

    def broken(_: bytes) -> bool:
        raise RuntimeError("decoder failure")

    with pytest.raises(ValueError):
        decode_inline_image_clipboard(payload, broken)


def test_private_image_codec_rejects_malformed_before_invoking_validator() -> None:
    data = b"validated raster"
    digest = hashlib.sha256(data).hexdigest()
    payload = encode_inline_image_clipboard(_fragment(data), {digest: data}, _accept)
    doc = json.loads(payload)
    doc["blocks"][0]["runs"][0]["extra"] = 1
    called: list[bytes] = []

    def validate(value: bytes) -> bool:
        called.append(value)
        return True

    with pytest.raises(ValueError):
        decode_inline_image_clipboard(json.dumps(doc).encode(), validate)
    assert called == []
    doc["blocks"][0]["runs"][0].pop("extra")
    doc["media"][digest] = base64.b64encode(b"wrong").decode()
    with pytest.raises(ValueError):
        decode_inline_image_clipboard(json.dumps(doc).encode(), validate)
    with pytest.raises(ValueError):
        decode_inline_image_clipboard(b'{"version":1,"version":1}', validate)
    with pytest.raises(ValueError):
        decode_inline_image_clipboard(b"x" * (MAX_PAYLOAD + 1), validate)
    assert called == []


def test_private_image_codec_rejects_svg_and_external_image_references() -> None:
    data = b"validated raster"
    digest = hashlib.sha256(data).hexdigest()
    fragment = _fragment(data)
    block = fragment.blocks[0]
    run = block.runs[1]
    image = run.style.inline_image
    assert image is not None
    for changed in (replace(image, svg_src="svg"), replace(image, external_src="https://x")):
        changed_run = replace(run, style=replace(run.style, inline_image=changed))
        changed_block = replace(block, runs=(changed_run,))
        changed_fragment = replace(fragment, blocks=(changed_block,))
        with pytest.raises(ValueError):
            encode_inline_image_clipboard(changed_fragment, {digest: data}, _accept)
