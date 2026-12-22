# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Bounded private clipboard format for paragraph fragments and raster images.

The caller must supply a resource-bounded raster decoder as ``validate_image``.
The codec cannot verify image contents itself. SVG and linked images are not
supported. Encoding rejects formatting outside the portable subset. No images
are registered by the codec.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import Any, NoReturn

from solidwriting.input.clipboard import DocFragment, FragmentBlock
from solidwriting.model.document import CharStyle, ImageCrop, InlineImage, ParaStyle, Run

MAX_PAYLOAD = 8 * 1024 * 1024
MAX_IMAGE = 4 * 1024 * 1024
MAX_MEDIA = 5 * 1024 * 1024
MAX_BLOCKS = 256
MAX_RUNS = 4096
MAX_TEXT = 1024 * 1024
MAX_IMAGES = 128


@dataclass(frozen=True, slots=True)
class DecodedInlineImageClipboard:
    fragment: DocFragment
    # SHA256 hex -> original raster bytes. Register only after the whole decode succeeds.
    media: dict[str, bytes]


def _fail() -> NoReturn:
    raise ValueError("invalid private clipboard payload")


def _object(value: Any, keys: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != keys:
        _fail()
    return value


def _string(value: Any, limit: int) -> str:
    if not isinstance(value, str) or len(value) > limit:
        _fail()
    for char in value:
        code = ord(char)
        if not (code in (9, 10, 13) or 0x20 <= code <= 0xD7FF
                or 0xE000 <= code <= 0xFFFD or 0x10000 <= code <= 0x10FFFF):
            _fail()
    return value


def _number(value: Any, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail()
    try:
        result = float(value)
    except (OverflowError, ValueError):
        _fail()
    if not math.isfinite(result) or not low <= result <= high:
        _fail()
    return result


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            _fail()
        out[key] = value
    return out


def _char_wire(style: CharStyle) -> dict[str, Any]:
    return {
        "font": style.font_family, "size": style.font_size_px,
        "bold": style.bold, "italic": style.italic, "underline": style.underline,
        "strike": style.strikethrough, "color": style.color,
        "highlight": style.highlight_color, "vertical": style.vertical_align,
    }


def _para_wire(style: ParaStyle) -> dict[str, Any]:
    return {
        "align": style.align, "line": style.line_height,
        "before": style.space_before_px, "after": style.space_after_px,
        "first": style.indent_first_line_px, "left": style.indent_left_px,
    }


def _char(value: Any) -> CharStyle:
    obj = _object(value, {"font", "size", "bold", "italic", "underline", "strike",
                          "color", "highlight", "vertical"})
    for key in ("bold", "italic", "underline", "strike"):
        if type(obj[key]) is not bool:
            _fail()
    highlight = obj["highlight"]
    if highlight is not None:
        highlight = _string(highlight, 128)
    vertical = obj["vertical"]
    if vertical not in (None, "sub", "super"):
        _fail()
    return CharStyle(
        font_family=_string(obj["font"], 256), font_size_px=_number(obj["size"], 1, 1000),
        bold=obj["bold"], italic=obj["italic"], underline=obj["underline"],
        strikethrough=obj["strike"], color=_string(obj["color"], 128),
        highlight_color=highlight, vertical_align=vertical,
    )


def _para(value: Any) -> ParaStyle:
    obj = _object(value, {"align", "line", "before", "after", "first", "left"})
    align = obj["align"]
    if align not in ("left", "center", "right", "justify"):
        _fail()
    return ParaStyle(
        align=align, line_height=_number(obj["line"], 0.01, 100),
        space_before_px=_number(obj["before"], -10000, 10000),
        space_after_px=_number(obj["after"], -10000, 10000),
        indent_first_line_px=_number(obj["first"], -10000, 10000),
        indent_left_px=_number(obj["left"], -10000, 10000),
    )


def encode_inline_image_clipboard(
    fragment: DocFragment,
    image_bytes: Mapping[str, bytes],
    validate_image: Callable[[bytes], bool],
) -> bytes:
    """Encode a fragment. Image bytes are looked up by media_id, then src.

    Raises ValueError for invalid, unsupported, oversized, or unvalidated input.
    The caller's validator must reject SVG and unsafe or malformed raster data.
    """
    if len(fragment.blocks) > MAX_BLOCKS:
        _fail()
    blocks: list[dict[str, Any]] = []
    media: dict[str, str] = {}
    count = 0
    total = 0
    text_total = 0
    for block in fragment.blocks:
        para_wire = _para_wire(block.style)
        if _para(para_wire) != block.style:
            _fail()
        runs: list[dict[str, Any]] = []
        for run in block.runs:
            count += 1
            _string(run.text, MAX_TEXT)
            text_total += len(run.text)
            if count > MAX_RUNS or text_total > MAX_TEXT:
                _fail()
            image = run.style.inline_image
            image_wire: dict[str, Any] | None = None
            if image is not None:
                if image.svg_src is not None or image.svg_media_id is not None:
                    _fail()
                if (image.external_src is not None or image.drawing_id is not None
                        or run.text != "\ufffc"):
                    _fail()
                data = image_bytes.get(image.media_id) if image.media_id is not None else None
                if data is None:
                    data = image_bytes.get(image.src)
                if not isinstance(data, bytes) or not 0 < len(data) <= MAX_IMAGE:
                    _fail()
                digest = hashlib.sha256(data).hexdigest()
                if image.media_id is not None and image.media_id != digest:
                    _fail()
                if digest not in media:
                    total += len(data)
                    if total > MAX_MEDIA or len(media) >= MAX_IMAGES:
                        _fail()
                    media[digest] = base64.b64encode(data).decode("ascii")
                crop = image.crop
                image_wire = {
                    "id": digest, "width": image.width_px, "height": image.height_px,
                    "crop": (
                        None if crop is None else [crop.left, crop.top, crop.right, crop.bottom]
                    ),
                    "rotation": image.rotation,
                }
            elif "\ufffc" in run.text:
                # Other embedded objects cannot be represented by this format.
                _fail()
            char_wire = _char_wire(run.style)
            if _char(char_wire) != replace(run.style, inline_image=None):
                _fail()
            runs.append({"text": run.text, "style": char_wire, "image": image_wire})
        blocks.append({"style": para_wire, "runs": runs})
    try:
        payload = json.dumps(
            {"version": 1, "inline": fragment.inline, "blocks": blocks, "media": media},
            ensure_ascii=True, allow_nan=False, separators=(",", ":"),
        ).encode("ascii")
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError("invalid private clipboard fragment") from exc
    # The same strict parser validates the encoded representation and all images.
    decode_inline_image_clipboard(payload, validate_image)
    return payload


def decode_inline_image_clipboard(
    payload: bytes, validate_image: Callable[[bytes], bool],
) -> DecodedInlineImageClipboard:
    """Decode untrusted bytes without registration or other codec side effects."""
    if not isinstance(payload, bytes) or len(payload) > MAX_PAYLOAD:
        _fail()
    try:
        root = _object(json.loads(payload.decode("ascii"), object_pairs_hook=_pairs), {
            "version", "inline", "blocks", "media",
        })
        if type(root["version"]) is not int or root["version"] != 1:
            _fail()
        if type(root["inline"]) is not bool or not isinstance(root["blocks"], list):
            _fail()
        if not 1 <= len(root["blocks"]) <= MAX_BLOCKS:
            _fail()
        if root["inline"] and len(root["blocks"]) != 1:
            _fail()
        encoded_media = root["media"]
        if not isinstance(encoded_media, dict) or len(encoded_media) > MAX_IMAGES:
            _fail()
        media: dict[str, bytes] = {}
        total = 0
        for digest, encoded in encoded_media.items():
            if (not isinstance(digest, str) or len(digest) != 64
                    or any(c not in "0123456789abcdef" for c in digest)):
                _fail()
            encoded = _string(encoded, 4 * ((MAX_IMAGE + 2) // 3))
            data = base64.b64decode(encoded, validate=True)
            total += len(data)
            if (not 0 < len(data) <= MAX_IMAGE or total > MAX_MEDIA
                    or hashlib.sha256(data).hexdigest() != digest
                    or base64.b64encode(data).decode("ascii") != encoded):
                _fail()
            media[digest] = data
        blocks: list[FragmentBlock] = []
        used: set[str] = set()
        run_count = 0
        text_count = 0
        for raw_block in root["blocks"]:
            block = _object(raw_block, {"style", "runs"})
            if not isinstance(block["runs"], list):
                _fail()
            run_count += len(block["runs"])
            if run_count > MAX_RUNS:
                _fail()
            runs: list[Run] = []
            for raw_run in block["runs"]:
                run = _object(raw_run, {"text", "style", "image"})
                text = _string(run["text"], MAX_TEXT)
                text_count += len(text)
                if text_count > MAX_TEXT:
                    _fail()
                style = _char(run["style"])
                raw_image = run["image"]
                if raw_image is not None:
                    img = _object(raw_image, {"id", "width", "height", "crop", "rotation"})
                    digest = _string(img["id"], 64)
                    if digest not in media or text != "\ufffc":
                        _fail()
                    used.add(digest)
                    crop = None
                    if img["crop"] is not None:
                        values = img["crop"]
                        if not isinstance(values, list) or len(values) != 4:
                            _fail()
                        edges = [_number(v, 0, 1) for v in values]
                        if edges[0] + edges[2] >= 1 or edges[1] + edges[3] >= 1:
                            _fail()
                        crop = ImageCrop(*edges)
                    rotation = img["rotation"]
                    if rotation is not None:
                        rotation = _number(rotation, -360000, 360000)
                    style = replace(style, inline_image=InlineImage(
                        src=f"sw-media:{digest}", media_id=digest,
                        width_px=_number(img["width"], 0.01, 100000),
                        height_px=_number(img["height"], 0.01, 100000),
                        crop=crop, rotation=rotation,
                    ))
                elif "\ufffc" in text:
                    _fail()
                runs.append(Run(text=text, style=style))
            blocks.append(FragmentBlock(runs=tuple(runs), style=_para(block["style"])))
        if used != set(media):
            _fail()
        # Validate only after every structural check, and once per distinct image.
        for data in media.values():
            try:
                valid = validate_image(data)
            except Exception as exc:
                raise ValueError("image validator failed") from exc
            if valid is not True:
                _fail()
        return DecodedInlineImageClipboard(
            fragment=DocFragment(blocks=tuple(blocks), inline=root["inline"]), media=media,
        )
    except (UnicodeError, json.JSONDecodeError, binascii.Error, RecursionError) as exc:
        raise ValueError("invalid private clipboard payload") from exc
