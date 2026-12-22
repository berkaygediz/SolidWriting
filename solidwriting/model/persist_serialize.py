# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Serialize and restore the document model."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import MISSING as _NO_DEFAULT
from dataclasses import dataclass, fields, is_dataclass
from types import NoneType, UnionType
from typing import Any, Final, Literal, get_args, get_origin, get_type_hints

import unified_libs.math.math_ast as _math

import solidwriting.model.document as _document
import solidwriting.model.lists as _lists
import solidwriting.model.position as _position
import solidwriting.model.sdt as _sdt
import solidwriting.model.stylesheet as _stylesheet
import solidwriting.model.table_styles as _table_styles
from solidwriting.model.document import (
    BAND_CONTAINERS,
    Block,
    CharStyle,
    Document,
    ImageBlock,
    InlineImage,
    Paragraph,
    ParaStyle,
    ShapeBlock,
    ShapeGroupChild,
    TableBlock,
)
from solidwriting.model.missing import MISSING, MissingType, is_missing
from solidwriting.model.sections import band_attr

__all__ = [
    "SNAPSHOT_VERSION",
    "SerializedDocument",
    "collect_media_ids",
    "deserialize_document",
    "for_each_image",
    "for_each_shape",
    "from_json",
    "serialize_document",
    "to_json",
]

SNAPSHOT_VERSION: Final[int] = 1


@dataclass(frozen=True, slots=True)
class SerializedDocument:

    version: int
    doc: Document


# ---------------------------------------------------------------------------


def _walk_images(blocks: tuple[Block, ...], fn: Callable[[ImageBlock], None]) -> None:
    for b in blocks:
        if isinstance(b, ImageBlock):
            fn(b)
        elif isinstance(b, TableBlock):
            for row in b.rows:
                for cell in row.cells:
                    _walk_images(cell.blocks, fn)


def for_each_image(doc: Document, fn: Callable[[ImageBlock], None]) -> None:
    """Visit images in the body, margin bands, notes, and table cells."""
    _walk_images(doc.blocks, fn)
    for band in BAND_CONTAINERS:
        # (band_attr("headerFirst") == "header_first").
        arr = getattr(doc.section, band_attr(band))
        if arr:
            _walk_images(arr, fn)
    for arr in _earlier_section_bands(doc):
        _walk_images(arr, fn)
    for notes in (doc.footnotes or {}).values():
        _walk_images(notes, fn)
    for notes in (doc.endnotes or {}).values():
        _walk_images(notes, fn)


def _walk_shape_children(
    children: tuple[ShapeGroupChild, ...], fn: Callable[[ShapeBlock], None]
) -> None:
    for child in children:
        fn(child.shape)
        if child.shape.group is not None:
            _walk_shape_children(child.shape.group.children, fn)


def _walk_shapes(blocks: tuple[Block, ...], fn: Callable[[ShapeBlock], None]) -> None:
    for b in blocks:
        if isinstance(b, ShapeBlock):
            fn(b)
            if b.group is not None:
                _walk_shape_children(b.group.children, fn)
        elif isinstance(b, TableBlock):
            for row in b.rows:
                for cell in row.cells:
                    _walk_shapes(cell.blocks, fn)


def for_each_shape(doc: Document, fn: Callable[[ShapeBlock], None]) -> None:
    """Visit shapes in the body, margin bands, and table cells (notes hold none)."""
    _walk_shapes(doc.blocks, fn)
    for band in BAND_CONTAINERS:
        # (band_attr("headerFirst") == "header_first").
        arr = getattr(doc.section, band_attr(band))
        if arr:
            _walk_shapes(arr, fn)
    for arr in _earlier_section_bands(doc):
        _walk_shapes(arr, fn)


def _earlier_section_bands(doc: Document) -> tuple[tuple[Block, ...], ...]:
    """Return explicitly defined bands on body section breaks."""
    bands: list[tuple[Block, ...]] = []
    for block in doc.blocks:
        if not isinstance(block, Paragraph) or block.style.section_break is None:
            continue
        props = block.style.section_break.props
        for band in BAND_CONTAINERS:
            blocks = getattr(props, band_attr(band))
            if blocks is not None:
                bands.append(blocks)
    return tuple(bands)


def _for_each_inline_image(doc: Document, fn: Callable[[InlineImage], None]) -> None:
    def visit_paragraph(paragraph: Paragraph) -> None:
        for run in paragraph.runs:
            if run.style.inline_image is not None:
                fn(run.style.inline_image)

    def visit_blocks(blocks: tuple[Block, ...]) -> None:
        for block in blocks:
            if isinstance(block, Paragraph):
                visit_paragraph(block)
            elif isinstance(block, TableBlock):
                for row in block.rows:
                    for cell in row.cells:
                        visit_blocks(cell.blocks)

    def visit_shape(shape: ShapeBlock) -> None:
        if shape.text is not None:
            for paragraph in shape.text.blocks:
                visit_paragraph(paragraph)

    visit_blocks(doc.blocks)
    for band in BAND_CONTAINERS:
        blocks = getattr(doc.section, band_attr(band))
        if blocks:
            visit_blocks(blocks)
    for blocks in _earlier_section_bands(doc):
        visit_blocks(blocks)
    for notes in (doc.footnotes or {}).values():
        visit_blocks(notes)
    for notes in (doc.endnotes or {}).values():
        visit_blocks(notes)
    for_each_shape(doc, visit_shape)


def collect_media_ids(doc: Document) -> frozenset[str]:
    """
    Every distinct media_id referenced by the document - the media a snapshot
    needs bundled alongside it for a faithful reload.
    """
    ids: set[str] = set()

    def add(img: ImageBlock | InlineImage) -> None:
        if img.media_id:
            ids.add(img.media_id)
        if img.svg_media_id:
            ids.add(img.svg_media_id)

    def add_shape(shape: ShapeBlock) -> None:
        if shape.fill_image_media_id:
            ids.add(shape.fill_image_media_id)

    for_each_image(doc, add)
    _for_each_inline_image(doc, add)
    for_each_shape(doc, add_shape)
    return frozenset(ids)


# ---------------------------------------------------------------------------


def _clone(value: Any) -> Any:
    """
    Implemented as an explicit recursive clone instead of ``json.dumps``/``loads``:
    the graph is JSON-safe data plus dataclasses, but Python's ``json`` cannot
    carry a lone (unpaired) UTF-16 surrogate through an ``ensure_ascii=False``
    encode pass (the wire text form escapes them - see :func:`to_json`), and a
    ``default=`` encoder for dataclasses would be lossy anyway. Strings are
    returned as-is - immutable, and an unpaired surrogate is a legal (if
    unusual) Python str, so run text survives verbatim. MISSING (the patch
    "leave unchanged" sentinel) is a singleton and passes through untouched.
    Same shape as ``solidwriting.model.review_serialize._clone``.
    """
    if value is None or isinstance(value, (str, bytes, int, float, bool)):
        return value
    if is_missing(value):
        return value
    if isinstance(value, Mapping):
        return {k: _clone(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clone(v) for v in value]
    if isinstance(value, (tuple, set, frozenset)):
        return type(value)(_clone(v) for v in value)
    if is_dataclass(value) and not isinstance(value, type):
        return type(value)(**{f.name: _clone(getattr(value, f.name)) for f in fields(value)})
    # Unknown exotic value (enum, opaque handle): keep the reference - nothing
    # in a Document is mutable-and-shared except through these containers.
    return value


def _is_portable_src(src: str) -> bool:
    return src.startswith("data:")


def serialize_document(doc: Document) -> SerializedDocument:
    """
    Session image URLs are process-local and unserializable - dropped (``src = ""``).
    media_id (kept) is how the bytes are found again. Inline ``data:`` URLs are
    already portable, so they are left as a fallback for images without a
    media_id. The input document is never mutated.
    """
    copy = _clone(doc)

    # ""` (frozen dataclass → object.__setattr__, as Document.__post_init__ does).
    def blank(img: ImageBlock | InlineImage) -> None:
        if not _is_portable_src(img.src):
            object.__setattr__(img, "src", "")
        if img.svg_src and not _is_portable_src(img.svg_src):
            object.__setattr__(img, "svg_src", None)

    def blank_shape(shape: ShapeBlock) -> None:
        if shape.fill_image_src and not _is_portable_src(shape.fill_image_src):
            object.__setattr__(shape, "fill_image_src", None)

    for_each_image(copy, blank)
    _for_each_inline_image(copy, blank)
    for_each_shape(copy, blank_shape)
    return SerializedDocument(version=SNAPSHOT_VERSION, doc=copy)


def deserialize_document(
    snap: SerializedDocument, media_src: Callable[[str], str | None] | None = None
) -> Document:
    """Future versions branch on ``snap.version`` here.
    The clone's image ``src`` is "" (session-image-derived) or an inline ``data:`` URL;
    When supplied, ``media_src`` resolves content IDs to session sources; missing
    IDs remain blank. Portable sources are not replaced."""
    doc: Document = _clone(snap.doc)
    if media_src is not None:
        resolver = media_src

        def restore(img: ImageBlock | InlineImage) -> None:
            if not img.src and img.media_id:
                src = resolver(img.media_id)
                if src is not None:
                    object.__setattr__(img, "src", src)
            if not img.svg_src and img.svg_media_id:
                svg_src = resolver(img.svg_media_id)
                if svg_src is not None:
                    object.__setattr__(img, "svg_src", svg_src)

        def restore_shape(shape: ShapeBlock) -> None:
            if not shape.fill_image_src and shape.fill_image_media_id:
                src = resolver(shape.fill_image_media_id)
                if src is not None:
                    object.__setattr__(shape, "fill_image_src", src)

        for_each_image(doc, restore)
        _for_each_inline_image(doc, restore)
        for_each_shape(doc, restore_shape)
    return doc


# ---------------------------------------------------------------------------
# Python-only wire codec.

# document.py imports its record value types (ListDefinition, MathEquation,
# DocPosition, SdtProps, Stylesheet, TableStyle) under `if TYPE_CHECKING`, so
# get_type_hints needs those names supplied at runtime - the merged namespaces
# of every model module a Document annotation can mention provide them.
def _build_model_type_ns() -> dict[str, Any]:
    ns: dict[str, Any] = {}
    for mod in (
        _document,
        _lists,
        _math,
        _position,
        _sdt,
        _stylesheet,
        _table_styles,
    ):
        ns.update(vars(mod))
    return ns


_MODEL_TYPE_NS: Final[dict[str, Any]] = _build_model_type_ns()


_HINTS_CACHE: dict[type[Any], dict[str, Any]] = {}


def _hints(cls: type[Any]) -> dict[str, Any]:
    """Resolved annotations for a model class (cached per class)."""
    hints = _HINTS_CACHE.get(cls)
    if hints is None:
        hints = get_type_hints(cls, localns=_MODEL_TYPE_NS)
        _HINTS_CACHE[cls] = hints
    return hints


_WIRE_KEY_EXCEPTIONS: Final[dict[str, str]] = {
    "auto_space_de": "autoSpaceDE",
    "auto_space_dn": "autoSpaceDN",
}


def _wire_key(name: str) -> str:
    excepted = _WIRE_KEY_EXCEPTIONS.get(name)
    if excepted is not None:
        return excepted
    head, *rest = name.split("_")
    return head + "".join(part[:1].upper() + part[1:] for part in rest)


# band_attr (camelCase → snake_case) is the inverse; imported from sections.

_STYLE_DICT_FIELDS: Final[frozenset[tuple[type[Any], str]]] = frozenset(
    (
        (_stylesheet.NamedStyle, "char"),
        (_stylesheet.NamedStyle, "para"),
        (_lists.ListLevel, "marker_style"),
        (_table_styles.TableCondProps, "char"),
        (_table_styles.TableCondProps, "para"),
    )
)

# annotation) - used on decode to re-hydrate the NESTED dataclasses a template
# value can hold (``ParaStyle.borders``, ``CharStyle.lang``, ``equation``,
# ``run_border``, ``symbol``, ``list``, ``section_break``, ``toc_entry``).
# Without this a snapshot's ``para["borders"]`` comes back as a plain dict and
# ``solidwriting.layout.engine._para_decor_for`` (``style.borders.top``) AttributeErrors on
# the reloaded document; every other value is plain JSON and stays plain.
_STYLE_DICT_VALUE_TYPES: Final[dict[tuple[type[Any], str], type[Any]]] = {
    (_stylesheet.NamedStyle, "char"): CharStyle,
    (_stylesheet.NamedStyle, "para"): ParaStyle,
    (_lists.ListLevel, "marker_style"): CharStyle,
    (_table_styles.TableCondProps, "char"): CharStyle,
    (_table_styles.TableCondProps, "para"): ParaStyle,
}


def _encode_float(value: float) -> int | float:
    if not math.isfinite(value):
        raise ValueError(f"non-finite float {value!r} has no JSON representation")
    # Integral doubles print without a decimal point.
    return int(value) if value.is_integer() else value


def _encode(value: Any) -> Any:
    """Model value → JSON-safe plain data."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return _encode_float(value)
    if is_missing(value):
        raise TypeError("MISSING (patch sentinel) is not JSON-representable here")
    if isinstance(value, Mapping):
        return {k: _encode(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_encode(v) for v in value]
    if is_dataclass(value) and not isinstance(value, type):
        return _encode_dataclass(value)
    raise TypeError(f"not JSON-serializable: {type(value).__name__!r}")


def _encode_dataclass(value: Any) -> dict[str, Any]:
    hints = _hints(type(value))
    out: dict[str, Any] = {}
    for f in fields(value):
        v = getattr(value, f.name)
        if is_missing(v):
            continue  # unset → key omitted
        if v is None:
            if MissingType in get_args(hints[f.name]):
                out[_wire_key(f.name)] = None
            continue
        if (type(value), f.name) in _STYLE_DICT_FIELDS:
            # Style-template dict: its KEYS are field names, so they go through
            # Partial<CharStyle> here, not a Record<string, …>); the values then
            # encode like any other value.
            out[_wire_key(f.name)] = _encode({_wire_key(k): v[k] for k in v})
            continue
        out[_wire_key(f.name)] = _encode(v)
    return out


def _plain(value: Any) -> Any:
    """Deep-copy plain JSON data into fresh containers."""
    if isinstance(value, Mapping):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, tuple):
        return tuple(_plain(v) for v in value)
    return value


def _plain_mapping(value: Any) -> Mapping[Any, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(f"expected object, got {type(value).__name__}")
    return value


def _coerce_scalar(value: Any, hint: type) -> Any:
    """Convert a JSON number to the declared scalar type."""
    if hint is bool:
        if isinstance(value, bool):
            return value
        raise ValueError(f"expected bool, got {type(value).__name__}")
    if hint is str:
        if isinstance(value, str):
            return value
        raise ValueError(f"expected string, got {type(value).__name__}")
    if isinstance(value, bool):
        raise ValueError(f"expected {'int' if hint is int else 'number'}, got bool")
    if hint is int:
        if isinstance(value, int):
            return value
        # prints every integer-valued number bare ("2"); counts stay int.
        if isinstance(value, float) and math.isfinite(value) and value.is_integer():
            return int(value)
        raise ValueError(f"expected integer, got {value!r}")
    if isinstance(value, (int, float)):
        return float(value)
    raise ValueError(f"expected number, got {type(value).__name__}")


def _literal_match(value: Mapping[str, Any], cls: type) -> bool:
    """True iff a Literal-typed wire key of ``cls`` is present AND matches."""
    hints = _hints(cls)
    for f in fields(cls):
        hint = hints[f.name]
        if get_origin(hint) is not Literal:
            continue
        wire = _wire_key(f.name)
        if wire in value and value[wire] in get_args(hint):
            return True
    return False


def _has_literal_field(cls: type) -> bool:
    hints = _hints(cls)
    return any(get_origin(hints[f.name]) is Literal for f in fields(cls))


def _discriminate(value: Mapping[str, Any], candidates: list[type]) -> type:
    """Pick the union member a wire object belongs to (kind/type/none tags).

    The FIRST pass keys on the Literal-typed field every variant shares - the
    union's real discriminant (``kind``/``type``) - so a per-variant tag like
    ImageBlock's ``align: "left"`` cannot claim a ShapeBlock too. With no
    shared discriminant (ShapeFill's ``{color}`` vs ``{none}``), a present
    matching literal tag claims the variant, else the single candidate with NO
    literal fields wins.
    """
    hints = {c: _hints(c) for c in candidates}

    def lit_args(cls: type, wire: str) -> tuple[Any, ...] | None:
        for f in fields(cls):
            if _wire_key(f.name) == wire and get_origin(hints[cls][f.name]) is Literal:
                return get_args(hints[cls][f.name])
        return None

    lit_keys = [
        {_wire_key(f.name) for f in fields(c) if get_origin(hints[c][f.name]) is Literal}
        for c in candidates
    ]
    shared = set.intersection(*(set(keys) for keys in lit_keys)) if lit_keys else set()
    if shared:
        key = sorted(shared)[0]
        claimed = [
            c
            for c in candidates
            if key in value and (args := lit_args(c, key)) is not None and value[key] in args
        ]
        if len(claimed) == 1:
            return claimed[0]
        raise ValueError(
            f"cannot discriminate {[c.__name__ for c in candidates]} by {key!r} "
            f"in {value.get(key, '<absent>')!r}"
        )
    claimed = [c for c in candidates if _literal_match(value, c)]
    if len(claimed) == 1:
        return claimed[0]
    if len(claimed) > 1:
        raise ValueError(f"wire object matches several types: {[c.__name__ for c in claimed]}")
    bare = [c for c in candidates if not _has_literal_field(c)]
    if len(bare) == 1:
        return bare[0]
    raise ValueError(
        f"cannot discriminate {[c.__name__ for c in candidates]} from keys {sorted(value)!r}"
    )


def _accepts(value: Any, hint: Any) -> bool:
    """Whether a scalar/union member can carry ``value`` (with number coercion)."""
    origin = get_origin(hint)
    if origin is Literal:
        return value in get_args(hint)
    if hint is str:
        return isinstance(value, str)
    if hint is bool:
        return isinstance(value, bool)
    if hint is int:
        if isinstance(value, bool):
            return False
        if isinstance(value, int):
            return True
        return isinstance(value, float) and math.isfinite(value) and value.is_integer()
    if hint is float:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return False


def _decode_union(value: Any, args: tuple[Any, ...]) -> Any:
    if value is None:
        if NoneType in args:
            return None
        raise ValueError("null is not allowed for this field")
    if is_missing(value):
        if MissingType in args:
            return MISSING
        raise ValueError("MISSING is not allowed for this field")
    rest = [a for a in args if a is not NoneType and a is not MissingType]
    if len(rest) == 1:
        return _decode(value, rest[0])
    if isinstance(value, Mapping):
        candidates = [a for a in rest if isinstance(a, type) and is_dataclass(a)]
        if candidates:
            # Older paragraph-only note snapshots may omit the default kind.
            if set(candidates) == {_document.Paragraph, ImageBlock} and "kind" not in value:
                return _decode(value, _document.Paragraph)
            return _decode(value, _discriminate(value, candidates))
    for a in rest:
        if _accepts(value, a):
            return _decode(value, a)
    raise ValueError(f"cannot decode {value!r} for {rest!r}")


def _decode_tuple(value: Any, hint: Any) -> tuple[Any, ...]:
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"expected array, got {type(value).__name__}")
    args = get_args(hint)
    if len(args) == 2 and args[1] is Ellipsis:
        return tuple(_decode(v, args[0]) for v in value)
    if len(value) != len(args):
        raise ValueError(f"expected {len(args)} items, got {len(value)}")
    return tuple(_decode(v, a) for v, a in zip(value, args, strict=True))


def _decode_dict(value: Any, hint: Any) -> dict[Any, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(f"expected object, got {type(value).__name__}")
    _, value_hint = get_args(hint)
    # Keys are wire strings (record keys / TableCond tags) - verbatim, never
    # field names; only VALUES go through hint-driven decoding.
    return {k: _decode(v, value_hint) for k, v in value.items()}


def _has_dataclass_hint(hint: Any) -> bool:
    """Whether ``hint`` names a dataclass (directly or through a union)."""
    if isinstance(hint, type) and is_dataclass(hint):
        return True
    return any(_has_dataclass_hint(a) for a in get_args(hint))


def _decode_style_dict(raw: Mapping[str, Any], value_cls: type) -> dict[str, Any]:
    """Style-template dict: wire camelCase keys → the model's snake_case keys.

    A value is decoded against its ``value_cls`` field ONLY when that field's
    annotation carries a dataclass (the nested objects a template can hold -
    ``ParaStyle.borders``, ``CharStyle.lang``/``equation``/``run_border``/
    ``symbol``, ``ParaStyle.list``/``section_break``/``toc_entry``); every other
    value is plain JSON and stays plain, exactly as before. Keys already spelled
    snake_case are left alone, so snapshots written before the camel/snake rule
    still decode.
    """
    field_hints = {f.name: _hints(value_cls)[f.name] for f in fields(value_cls)}
    out: dict[str, Any] = {}
    for key, value in raw.items():
        name = band_attr(key)  # "keepWithNext" → "keep_with_next" (idempotent on snake)
        hint = field_hints.get(name)
        if hint is not None and _has_dataclass_hint(hint):
            out[name] = _decode(value, hint)
        else:
            out[name] = _plain(value)
    return out


def _decode_dataclass(value: Any, cls: type) -> Any:
    if not isinstance(value, Mapping):
        raise ValueError(f"expected object for {cls.__name__}, got {type(value).__name__}")
    hints = _hints(cls)
    kwargs: dict[str, Any] = {}
    for f in fields(cls):
        wire = _wire_key(f.name)
        if wire in value:
            raw = value[wire]
            if (cls, f.name) in _STYLE_DICT_FIELDS:
                # snake_case keys, re-hydrating nested dataclass values (see
                # _decode_style_dict); already-snake keys are untouched, so
                # snapshots written before this rule still decode.
                if not isinstance(raw, Mapping):
                    raise ValueError(
                        f"expected object for {cls.__name__}.{f.name}, got {type(raw).__name__}"
                    )
                kwargs[f.name] = _decode_style_dict(raw, _STYLE_DICT_VALUE_TYPES[(cls, f.name)])
            else:
                kwargs[f.name] = _decode(raw, hints[f.name])
        elif f.default is _NO_DEFAULT and f.default_factory is _NO_DEFAULT:
            raise ValueError(f"{cls.__name__}.{f.name} (wire key {wire!r}) is required")
        # else: absent → the field default applies (None / MISSING / literal),
    return cls(**kwargs)


def _decode(value: Any, hint: Any) -> Any:
    """Wire plain data → the model value declared by ``hint``."""
    if hint is Any:
        return _plain(value)
    if is_missing(value):
        if hint is MissingType or MissingType in get_args(hint):
            return MISSING
        raise ValueError("MISSING is not allowed for this field")
    origin = get_origin(hint)
    if origin is Literal:
        if value not in get_args(hint):
            raise ValueError(f"{value!r} is not one of {get_args(hint)!r}")
        return value
    if origin is UnionType:
        return _decode_union(value, get_args(hint))
    if origin is tuple:
        return _decode_tuple(value, hint)
    if origin is dict:
        return _decode_dict(value, hint)
    if origin is Mapping:
        args = get_args(hint)
        if len(args) == 2 and args[1] is not Any:
            return {k: _decode(v, args[1]) for k, v in _plain_mapping(value).items()}
        return _plain(value)
    if hint in (str, int, float, bool):
        return _coerce_scalar(value, hint)
    if isinstance(hint, type) and is_dataclass(hint):
        return _decode_dataclass(value, hint)
    raise TypeError(f"unsupported annotation {hint!r}")


def to_json(snap: Document | SerializedDocument) -> dict[str, Any]:
    """Wire plain data for a snapshot: ``{"version": int, "doc": {...}}``.

    Accepts a raw :class:`~solidwriting.model.document.Document` too - it is run through
    :func:`serialize_document` first, so non-portable image ``src`` is blanked
    on the wire. Dump the result with ``json.dumps(data)`` (the default
    ``ensure_ascii=True`` emits ES2019 ``\\ud800``-style surrogate escapes -
    ASCII-only, UTF-8-safe and accepted by any JSON parser).
    """
    if isinstance(snap, Document):
        snap = serialize_document(snap)
    return {"version": snap.version, "doc": _encode(snap.doc)}


def from_json(data: Mapping[str, Any]) -> SerializedDocument:
    """Inverse of :func:`to_json` - wire plain data → a :class:`SerializedDocument`.
    snapshot. Number normalization applies per declared field type; unknown
    wire keys are ignored, missing required keys raise ``ValueError``.
    ``version`` is carried through unchecked."""
    if not isinstance(data, Mapping):
        raise TypeError("from_json expects the {version, doc} object")
    if "version" not in data:
        raise ValueError("SerializedDocument is missing 'version'")
    if "doc" not in data:
        raise ValueError("SerializedDocument is missing 'doc'")
    return SerializedDocument(
        version=_decode(data["version"], int),
        doc=_decode(data["doc"], Document),
    )
