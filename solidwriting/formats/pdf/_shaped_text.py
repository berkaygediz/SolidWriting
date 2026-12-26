# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""In-tree HarfBuzz shaped-text emission for the ReportLab backend.

ADR-0006: reportlab's own shaping pipeline is inert in our installs (it needs the commercial
``rlbidi`` extra). The PDF path shapes runs itself and emits them through the same
``ShapedStr`` mechanism reportlab uses internally, leaving reportlab's ``_formatText``
untouched.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, NamedTuple
from weakref import WeakKeyDictionary

_PLANE15_LOW = 0xF0000
_PLANE15_HIGH = 0xFFFFD
_HB_FONT_CACHE_MAX = 128

#: Cached ``(hb_face, hb_font, upem)`` per font-bytes identity so shaping
#: reuses parsed OpenType tables instead of re-parsing the TTF on every run.
_HB_FONT_CACHE: dict[tuple[int, int, bytes], tuple[Any, Any, int]] = {}


def _hb_font_for(face_bytes: bytes) -> tuple[Any, int]:
    """Return cached ``(uharfbuzz.Font, upem)`` for ``face_bytes``."""
    import uharfbuzz  # type: ignore[import-untyped]

    key = (len(face_bytes), hash(face_bytes[:64]), face_bytes[:32])
    hit = _HB_FONT_CACHE.get(key)
    if hit is not None:
        return hit[1], hit[2]
    hb_face = uharfbuzz.Face(face_bytes)
    upem = int(hb_face.upem or 1000)
    hb_font = uharfbuzz.Font(hb_face)
    if len(_HB_FONT_CACHE) >= _HB_FONT_CACHE_MAX:
        _HB_FONT_CACHE.clear()
    _HB_FONT_CACHE[key] = (hb_face, hb_font, upem)
    return hb_font, upem


def opentype_features(
    *,
    apply_kerning: bool = False,
    ligatures: str | None = None,
) -> dict[str, int]:
    """Build a HarfBuzz OpenType feature map for OOXML ``w:kern`` / ``w14:ligatures``."""
    feats: dict[str, int] = {"kern": 1 if apply_kerning else 0}
    if not ligatures or ligatures == "none":
        feats["liga"] = 0
        feats["clig"] = 0
        feats["dlig"] = 0
        feats["hlig"] = 0
        return feats
    norm = ligatures.strip().lower()
    if norm == "all":
        feats["liga"] = 1
        feats["clig"] = 1
        feats["dlig"] = 1
        feats["hlig"] = 1
    else:
        feats["liga"] = 1 if "standard" in norm else 0
        feats["clig"] = 1 if ("contextual" in norm or "standard" in norm) else 0
        feats["dlig"] = 1 if "discretional" in norm else 0
        feats["hlig"] = 1 if "historical" in norm else 0
    return feats


def shaped_advance_units(
    text: str,
    face_bytes: bytes,
    *,
    rtl: bool = False,
    features: Mapping[str, int] | None = None,
) -> float:
    """Return total HarfBuzz x_advance in font units (GPOS kerning + GSUB ligatures)."""
    if not text:
        return 0.0
    import uharfbuzz  # type: ignore[import-untyped]

    font, _upem = _hb_font_for(face_bytes)
    buffer = uharfbuzz.Buffer()
    buffer.add_str(text)
    buffer.guess_segment_properties()
    buffer.direction = "rtl" if rtl else "ltr"
    uharfbuzz.shape(font, buffer, dict(features) if features is not None else {})
    return float(sum(pos.x_advance for pos in buffer.glyph_positions))

#: ``doc -> {font_name -> {subset: {slot: sequence}}}`` for runs shaped since
#: the document started. Weak keys so a document that never calls addObjects
#: releases the registry with its canvas.
SEQUENCES: WeakKeyDictionary[
    object, dict[str, dict[int, dict[int, tuple[int, ...]]]]
] = WeakKeyDictionary()


class EmissionGlyph(NamedTuple):
    """One glyph slot ready for shaping into reportlab structures.

    All four positional fields are in 1/1000-em units, matching what
    reportlab expects from ``ShapeData`` for Widths, TJ adjustments and
    rise computation.
    """

    gid: int
    cluster: int
    sequence: tuple[int, ...]
    x_advance: float
    y_advance: float
    x_offset: float
    y_offset: float


def shape_emission(
    text: str,
    face_bytes: bytes,
    rtl: bool,
    *,
    features: Mapping[str, int] | None = None,
) -> list[EmissionGlyph]:
    """Shape ``text`` with HarfBuzz MONOTONE_CHARACTERS.

    ``rtl`` must match the fragment's base direction: the buffer guesses its
    script and language from the text (chaining into the right shaper) but the
    direction is then forced explicitly, so a fragment embedded in a
    differently-directed paragraph never flips. The
    returned list is in HarfBuzz's emission order - visual order for RTL,
    logical order for LTR - which is what the paint must emit left to
    right, one glyph cluster at a time.
    """
    import uharfbuzz  # type: ignore[import-untyped]

    font, upem = _hb_font_for(face_bytes)
    scale = 1000.0 / upem
    buffer = uharfbuzz.Buffer()
    buffer.cluster_level = uharfbuzz.BufferClusterLevel.MONOTONE_CHARACTERS
    buffer.add_str(text)
    # HarfBuzz needs a script to pick a shaper; the caller only overrides the
    # direction, which keeps an embedded fragment from flipping while still
    # letting the buffer settle on Hebrew/Arabic/etc.
    buffer.guess_segment_properties()
    buffer.direction = "rtl" if rtl else "ltr"
    uharfbuzz.shape(font, buffer, dict(features) if features is not None else {})
    infos = buffer.glyph_infos
    positions = buffer.glyph_positions
    cps = [ord(ch) for ch in text]
    n = len(infos)
    if n == 0:
        return []
    order = sorted(range(n), key=lambda k: infos[k].cluster)
    seqs: list[tuple[int, ...]] = [()] * n
    i = 0
    while i < n:
        j = i + 1
        while j < n and infos[order[j]].cluster == infos[order[i]].cluster:
            j += 1
        group = order[i:j]
        span_start = max(0, min(infos[order[i]].cluster, len(cps)))
        span_end = (
            infos[order[j]].cluster
            if j < n
            else len(cps)
        )
        span_end = max(span_start + len(group), min(span_end, len(cps)))
        if len(group) == 1:
            if span_end <= span_start:
                span_end = min(span_start + 1, len(cps))
            seqs[group[0]] = tuple(cps[span_start:span_end])
        else:
            firsts = len(group) - 1
            for k, gid_index in enumerate(group[:-1]):
                seqs[gid_index] = (cps[min(span_start + k, len(cps) - 1)],)
            last = group[-1]
            seqs[last] = tuple(
                cps[span_start + firsts:span_end]
                or (cps[min(span_start + len(group) - 1, len(cps) - 1)],)
            )
        i = j
    # Fallback: an empty ToUnicode entry is illegal. If anything slipped
    # through the staircase, bind the glyph to its cluster cp.
    for k, info in enumerate(infos):
        if not seqs[k]:
            cp = cps[min(info.cluster, len(cps) - 1)] if cps else 0
            seqs[k] = (cp,)
    return [
        EmissionGlyph(
            gid=info.codepoint,
            cluster=info.cluster,
            sequence=seqs[k],
            x_advance=positions[k].x_advance * scale,
            y_advance=positions[k].y_advance * scale,
            x_offset=positions[k].x_offset * scale,
            y_offset=positions[k].y_offset * scale,
        )
        for k, info in enumerate(infos)
    ]


def alloc_vkeys(face: Any, count: int) -> list[int]:
    """Return ``count`` unused plane-15 virtual key codes for ``face``.

    The cursor lives on the reportlab face object: codes are only ever
    allocated from the same face, and the plane-15 allocations are per face
    (reportlab keys subset state per face/document pair, so the same slot
    code in two faces never collides).
    """
    if count == 0:
        return []
    cursor = getattr(face, "_shaped_vkey_cursor", _PLANE15_LOW)
    keys: list[int] = []
    char_to_glyph = face.charToGlyph
    while len(keys) < count:
        if cursor > _PLANE15_HIGH:
            raise RuntimeError("Plane 15 virtual slot range exhausted")
        candidate = cursor
        cursor += 1
        if candidate in char_to_glyph:
            continue
        keys.append(candidate)
    face._shaped_vkey_cursor = cursor
    return keys


def alloc_vkeys_for_glyphs(face: Any, glyphs: list[EmissionGlyph]) -> list[int]:
    """Return Plane-15 virtual keys for ``glyphs``, reusing cached slots on ``face``.

    Caching by ``(gid, round(x_advance, 3), sequence)`` avoids burning a new
    subset slot for every occurrence of the same glyph in a document while
    keeping kerning-adjusted advances and ligature Unicode sequences distinct.
    """
    if not glyphs:
        return []
    cache: dict[tuple[int, float, tuple[int, ...]], int] | None = getattr(
        face, "_shaped_vkey_cache", None
    )
    if cache is None:
        cache = {}
        face._shaped_vkey_cache = cache
    out: list[int] = []
    missing_indices: list[int] = []
    missing_keys: list[tuple[int, float, tuple[int, ...]]] = []
    for idx, glyph in enumerate(glyphs):
        gkey = (glyph.gid, round(glyph.x_advance, 3), glyph.sequence)
        hit = cache.get(gkey)
        if hit is not None:
            out.append(hit)
        else:
            out.append(0)
            missing_indices.append(idx)
            missing_keys.append(gkey)
    if missing_indices:
        fresh = alloc_vkeys(face, len(missing_indices))
        for idx, gkey, vkey in zip(missing_indices, missing_keys, fresh, strict=True):
            cache[gkey] = vkey
            out[idx] = vkey
    return out


def register_doc_sequences(
    doc: object,
    font_name: str,
    entries: dict[int, dict[int, tuple[int, ...]]],
) -> None:
    """Merge shaped-slot sequences for ``(doc, font_name)`` into the registry."""
    dst = SEQUENCES.setdefault(doc, {}).setdefault(font_name, {})
    for subset, slots in entries.items():
        dst.setdefault(subset, {}).update(slots)


def purge_doc_sequences(doc: object, font_name: str | None = None) -> None:
    """Drop shaped-slot sequences for ``font_name`` (or the whole ``doc``)."""
    if font_name is None:
        SEQUENCES.pop(doc, None)
        return
    per_font = SEQUENCES.get(doc)
    if per_font is not None:
        per_font.pop(font_name, None)
        if not per_font:
            SEQUENCES.pop(doc, None)
