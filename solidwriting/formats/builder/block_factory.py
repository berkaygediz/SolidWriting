# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
r"""The model keeps runs CONCRETE (every CharStyle/ParaStyle field present on every
run/paragraph), so the context owns the resolved defaults - derived from the styledesign's
default style over editor-matching baselines - and every factory stamps them. Modeled on the
run/para closures."""

from __future__ import annotations

import math
import random
from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass, replace
from typing import Any, Final, Literal

from solidwriting.formats.builder.table_styles import TableStylePreset, builtin_table_styles
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    Block,
    Document,
    EquationBlock,
    ImageBlock,
    ImageCrop,
    Paragraph,
    PathMoveTo,
    Run,
    ShapeBlock,
    ShapeFill,
    ShapeGeometry,
    ShapeGroup,
    ShapeGroupChild,
    ShapePath,
    ShapeStroke,
    ShapeTextBody,
)
from solidwriting.model.ids import create_id_generator
from solidwriting.model.stylesheet import ResolvedStyle, Stylesheet, resolve_style, style_by_id
from solidwriting.model.table_styles import WeakIdentityMap

__all__ = [
    "BuilderContext",
    "BuilderWarning",
    "ShapeGroupChildGroup",
    "ShapeGroupChildInput",
    "empty_paragraph_for",
]


@dataclass(frozen=True, slots=True)
class BuilderWarning:

    code: str
    message: str


BASE_CHAR: Final = DEFAULT_CHAR_STYLE
BASE_PARA: Final = DEFAULT_PARA_STYLE

_BASE36: Final = "0123456789abcdefghijklmnopqrstuvwxyz"


def _random_id_seed() -> str:
    return "bld" + "".join(random.choice(_BASE36) for _ in range(10))


@dataclass(frozen=True, slots=True)
class ShapeGroupChildGroup:

    children: tuple[ShapeGroupChildInput, ...]


@dataclass(frozen=True, slots=True)
class ShapeGroupChildInput:

    preset: str
    x_px: float
    y_px: float
    width_px: float
    height_px: float
    fill: ShapeFill | None = None
    stroke: ShapeStroke | None = None
    rotation: float | None = None
    adjust: Mapping[str, float] | None = None
    text: Sequence[str] | None = None
    # When set, this child is itself a NESTED group (OOXML nested wpg:grpSp); the
    # leaf facets are then ignored. Nesting may recurse to any depth.
    group: ShapeGroupChildGroup | None = None


def empty_paragraph_for(doc: Document, id: str) -> Paragraph:
    resolved = (
        resolve_style(doc.stylesheet, doc.stylesheet.default_style_id)
        if doc.stylesheet is not None
        else ResolvedStyle(char={}, para={})
    )
    return Paragraph(
        id=id,
        revision=0,
        runs=(Run(text="", style=replace(BASE_CHAR, **resolved.char)),),
        style=replace(BASE_PARA, **resolved.para),
    )


class BuilderContext:
    """``body`` holds the document body under construction;
    ``sync()`` writes it back to ``Document.blocks``."""

    __slots__ = (
        "_ids",
        "_doc",
        "_warnings",
        "_seen_warnings",
        "_footnote_counter",
        "_endnote_counter",
        "body",
        "char_default",
        "para_default",
        "table_styles",
        "explicit_char_keys",
        "explicit_para_keys",
    )

    def __init__(self, doc: Document, id_seed: str | None = None) -> None:
        self._doc = doc
        # 10 random base36 chars (~52 bits) - two independently-built documents must
        # not share an id space, because merge_documents/merge_all fold builder
        # outputs together.
        self._ids = create_id_generator(id_seed if id_seed is not None else _random_id_seed())
        self._warnings: list[BuilderWarning] = []
        self._seen_warnings: set[str] = set()
        self._footnote_counter = 0
        self._endnote_counter = 0
        self.body: list[Block] = list(doc.blocks)
        self.char_default, self.para_default = _resolve_defaults(doc)
        self.table_styles: dict[str, TableStylePreset] = builtin_table_styles()
        # Per-object provenance of author-supplied style keys.
        self.explicit_char_keys: WeakIdentityMap[Set[str]] = WeakIdentityMap()
        self.explicit_para_keys: WeakIdentityMap[Set[str]] = WeakIdentityMap()

    @property
    def ids(self) -> Any:
        return self._ids

    @property
    def doc(self) -> Document:
        return self._doc

    @property
    def warnings(self) -> list[BuilderWarning]:
        return self._warnings

    def refresh_defaults(self) -> None:
        self.char_default, self.para_default = _resolve_defaults(self._doc)

    def sync(self) -> None:
        """Write the live body back onto ``Document.blocks``."""
        object.__setattr__(self._doc, "blocks", tuple(self.body))

    def next_footnote_number(self) -> int:
        self._footnote_counter += 1
        return self._footnote_counter

    def next_endnote_number(self) -> int:
        self._endnote_counter += 1
        return self._endnote_counter

    def table_style(self, name: str) -> TableStylePreset | None:
        preset = self.table_styles.get(name)
        if preset is None:
            self.warn(
                f"table-style-missing:{name}",
                f'Table style "{name}" is not registered - '
                f'.table({{ style: "{name}" }}) used no preset.',
            )
        return preset

    def stylesheet(self) -> Stylesheet:
        sheet = self._doc.stylesheet
        if sheet is None:
            sheet = Stylesheet(styles=(), default_style_id="Normal")
            object.__setattr__(self._doc, "stylesheet", sheet)
        return sheet

    def lookup_style(self, id: str) -> ResolvedStyle | None:
        sheet = self._doc.stylesheet
        if sheet is None or style_by_id(sheet, id) is None:
            self.warn(
                f"style-missing:{id}",
                f'Named style "{id}" is not in the stylesheet - .withStyle("{id}") was ignored.',
            )
            return None
        return resolve_style(sheet, id)

    def warn(self, code: str, message: str) -> None:
        if code in self._seen_warnings:
            return
        self._seen_warnings.add(code)
        self._warnings.append(BuilderWarning(code=code, message=message))

    def run(self, text: str, patch: Mapping[str, Any] | None = None) -> Run:
        patch = dict(patch) if patch else {}
        run = Run(text=text, style=replace(self.char_default, **patch))
        # Record which char keys the author explicitly supplied via `patch`, keyed by
        # run identity - table-style baking consults this provenance so an explicit
        # value that EQUALS the resolved default survives a conflicting band
        # (#30/#45). Harmless for non-table runs: the map is read only when a
        # table style is baked.
        if patch:
            self.explicit_char_keys.set(run, set(patch))
        return run

    def paragraph(
        self, runs: Sequence[Run], patch: Mapping[str, Any] | None = None
    ) -> Paragraph:
        return Paragraph(
            id=self._ids.next(),
            revision=0,
            runs=tuple(runs) if len(runs) > 0 else (self.run(""),),
            style=replace(self.para_default, **(dict(patch) if patch else {})),
        )

    def image(
        self,
        src: str,
        width_px: float,
        height_px: float,
        align: Literal["left", "center", "right"],
        wrap: Literal["block", "square"] | None = None,
        crop: ImageCrop | None = None,
        external_src: str | None = None,
        rotation: float | None = None,
    ) -> ImageBlock:
        updates: dict[str, Any] = {}
        if wrap is not None:
            updates["wrap"] = wrap
        if crop is not None:
            updates["crop"] = crop
        if rotation:
            updates["rotation"] = rotation
        # Linked ("Link to File") image: bytes live outside the document at this URL.
        if external_src is not None:
            updates["external_src"] = external_src
        return ImageBlock(
            id=self._ids.next(),
            revision=0,
            src=src,
            width_px=width_px,
            height_px=height_px,
            align=align,
            **updates,
        )

    def shape(
        self,
        preset: str,
        width_px: float,
        height_px: float,
        align: Literal["left", "center", "right"],
        fill: ShapeFill | None = None,
        stroke: ShapeStroke | None = None,
        rotation: float | None = None,
        adjust: Mapping[str, float] | None = None,
        text: Sequence[str] | None = None,
        wrap: Literal["block", "square"] | None = None,
        path: Sequence[Any] | None = None,
        anchor: Any = None,
    ) -> ShapeBlock:
        geometry: dict[str, Any] = {"preset": preset}
        if adjust and len(adjust) > 0:
            geometry["adjust"] = dict(adjust)
        # Freeform custom geometry - painters and export use the path and ignore the
        # preset (which stays a schema fallback). A well-formed path opens with a move
        # segment; if it does not, prepend an implicit move at (0, 0) so a stray line
        # or curve still has a defined start point.
        if path is not None and len(path) > 0:
            segments = tuple(path)
            if getattr(segments[0], "type", None) != "moveTo":
                segments = (PathMoveTo(x=0, y=0), *segments)
            geometry["custom"] = ShapePath(segments=segments)
        updates: dict[str, Any] = {}
        if fill is not None:
            updates["fill"] = fill
        if stroke is not None:
            updates["stroke"] = stroke
        if rotation:
            updates["rotation"] = rotation
        # Text box body: one paragraph per string (a single default-styled run each).
        if text is not None and len(text) > 0:
            updates["text"] = ShapeTextBody(
                blocks=tuple(self.paragraph([self.run(line)]) for line in text)
            )
        # `wrap` (square float) and `anchor` (absolute position reference) are
        # ORTHOGONAL, as wp:wrapSquare is to wp:anchor: an anchored shape may
        # still claim a band that text wraps around.
        if anchor is not None:
            updates["anchor"] = anchor
        if wrap is not None:
            updates["wrap"] = wrap
        return ShapeBlock(
            id=self._ids.next(),
            revision=0,
            geometry=ShapeGeometry(**geometry),
            width_px=width_px,
            height_px=height_px,
            align=align,
            **updates,
        )

    def shape_group(
        self,
        width_px: float,
        height_px: float,
        align: Literal["left", "center", "right"],
        child_inputs: Sequence[ShapeGroupChildInput],
        wrap: Literal["block", "square"] | None = None,
    ) -> ShapeBlock:
        """
        The child coordinate space is the group box itself (child_offset 0,
        child_extent = width×height), so ``x_px``/``y_px`` are authored directly in
        the box's pixels; resizing the group later scales them.
        """
        children: list[ShapeGroupChild] = []
        for child in child_inputs:
            # A nested-group child builds a group ShapeBlock (its box is
            # child.width_px × child.height_px); otherwise a leaf preset/custom shape.
            if child.group is not None and len(child.group.children) > 0:
                shape = self.shape_group(
                    child.width_px, child.height_px, "left", child.group.children
                )
            else:
                shape = self.shape(
                    child.preset,
                    child.width_px,
                    child.height_px,
                    "left",
                    child.fill,
                    child.stroke,
                    child.rotation,
                    child.adjust,
                    child.text,
                )
            children.append(ShapeGroupChild(x_px=child.x_px, y_px=child.y_px, shape=shape))
        group = ShapeGroup(
            children=tuple(children),
            child_offset_x_px=0,
            child_offset_y_px=0,
            child_extent_x_px=width_px,
            child_extent_y_px=height_px,
        )
        updates: dict[str, Any] = {"group": group}
        if wrap is not None:
            updates["wrap"] = wrap
        return ShapeBlock(
            id=self._ids.next(),
            revision=0,
            geometry=ShapeGeometry(preset="rect"),
            width_px=width_px,
            height_px=height_px,
            align=align,
            **updates,
        )

    def equation(
        self, equation: Any, align: Literal["left", "center", "right"] | None = None,
        scale: float | None = None,
    ) -> EquationBlock:
        updates: dict[str, Any] = {}
        if align is not None:
            updates["align"] = align
        if scale is not None and math.isfinite(scale) and scale != 1:
            updates["scale"] = min(4, max(0.25, scale))
        return EquationBlock(id=self._ids.next(), revision=0, equation=equation, **updates)


def _resolve_defaults(doc: Document) -> tuple[Any, Any]:
    resolved = (
        resolve_style(doc.stylesheet, doc.stylesheet.default_style_id)
        if doc.stylesheet is not None
        else ResolvedStyle(char={}, para={})
    )
    return replace(BASE_CHAR, **resolved.char), replace(BASE_PARA, **resolved.para)
