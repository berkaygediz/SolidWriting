# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Applying an op returns the new document (structurally shared), the op's exact INVERSE (undo
is free), and a position mapper so selections survive edits. This seam is also where OT/CRDT
collaboration would slot in later."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from math import isfinite
from typing import Any, Final, Literal, cast

from unified_libs.math.math_ast import MathEquation
from unified_libs.unicode_text.utf16 import u16_len, u16_slice

from solidwriting.model.defaults import DEFAULT_CHAR_STYLE
from solidwriting.model.document import (
    BAND_CONTAINERS,
    BandContainer,
    Block,
    BookmarkRange,
    CellBorder,
    CellMargin,
    CharStyle,
    ColumnsSpec,
    CustomBlock,
    Document,
    EquationBlock,
    FieldDef,
    ImageAnchor,
    ImageBlock,
    ImageCrop,
    LineNumbering,
    NoteBlock,
    PageBorders,
    PageMargins,
    Paragraph,
    ParaStyle,
    RowHeight,
    RowProps,
    Run,
    RunLang,
    SectionBreakType,
    ShapeBlock,
    ShapeFill,
    ShapeGeometry,
    ShapeStroke,
    ShapeTextBody,
    SymbolGlyph,
    TableBlock,
    TableBorders,
    TableCell,
    TableCondOverrides,
    TablePreferredWidth,
    TableRow,
)
from solidwriting.model.lists import ListDefinition
from solidwriting.model.missing import MISSING, MissingType, is_missing
from solidwriting.model.position import DocPosition
from solidwriting.model.sdt import SdtProps, sdt_path_eq
from solidwriting.model.sections import band_attr
from solidwriting.model.stylesheet import Stylesheet
from solidwriting.model.table_grid import _grid_column_count as grid_column_count
from solidwriting.model.table_styles import TableStyle
from solidwriting.model.text import (
    BandLocation,
    CellLocation,
    ContainerWhere,
    EndnoteLocation,
    FootnoteLocation,
    ParaLocation,
    ShapeLocation,
    TopLocation,
    _inherit_split_indexes,
    _warm_split_indexes,
    container_list_of,
    locate_paragraph,
    paragraph_at,
    replace_paragraph_at,
    style_at_runs,
    text_of_runs,
)

__all__ = [
    "ApplyResult",
    "BlockLocation",
    "CellBlockLocation",
    "CellImageLocation",
    "Container",
    "ContainerLocation",
    "DeleteRangeOp",
    "IDENTITY_POSITION_MAP",
    "ImageLocation",
    "ImagePropsPatch",
    "InsertBlockOp",
    "InsertRunsOp",
    "InsertTableColumnOp",
    "InsertTableRowOp",
    "InsertTextOp",
    "LocateBlockKind",
    "MapTextFn",
    "MergeParagraphsOp",
    "NoteImageLocation",
    "Op",
    "OpError",
    "RemoveBlockOp",
    "RemoveTableColumnOp",
    "RemoveTableRowOp",
    "SectionGeometry",
    "SetBookmarkOp",
    "SetCustomBlockDataOp",
    "SetDocumentOp",
    "SetEndnoteOp",
    "SetEquationAlignOp",
    "SetEquationOp",
    "SetEquationScaleOp",
    "SetFieldOp",
    "SetFootnoteOp",
    "SetImagePropsOp",
    "SetListDefinitionOp",
    "SetParaStyleOp",
    "SetRowHeightOp",
    "SetRunsOp",
    "SetSectionBandOp",
    "SetSectionPropsOp",
    "SetSdtPropsOp",
    "SetShapePropsOp",
    "SetStylesheetOp",
    "SetTableAlignOp",
    "SetTableColFractionsOp",
    "SetTablePreferredWidthOp",
    "SetTablePropsOp",
    "SetTableStructureOp",
    "SetTableStyleRefOp",
    "SetTableStyleSheetOp",
    "SetTableRowOp",
    "SetTocInstructionOp",
    "SetWidthModeOp",
    "ShapePropsPatch",
    "SplitParagraphOp",
    "TablePropsPatch",
    "TopBlockLocation",
    "TopImageLocation",
    "affected_blocks_of",
    "apply_op",
    "apply_style_patch_to_runs",
    "container_blocks",
    "container_of",
    "delete_in_runs",
    "effective_fractions",
    "first_paragraph_in_rows",
    "grid_column_count",
    "insert_runs_in_runs",
    "insert_text_in_runs",
    "locate_block",
    "locate_equation",
    "locate_image",
    "locate_shape",
    "map_text_in_runs",
    "normalize_runs",
    "slice_runs",
    "split_runs_at",
    "style_eq",
]

Container = ContainerWhere

class OpError(KeyError):
    pass


# ---------------------------------------------------------------------------
# Op payload patches (tri-state: MISSING = leave unchanged, None = clear).


@dataclass(frozen=True, slots=True)
class ImagePropsPatch:
    """``wrap`` and ``anchor`` are mutually-exclusive states, so each accepts
    ``None`` as an explicit "clear this field" sentinel."""

    width_px: float | MissingType = MISSING
    height_px: float | MissingType = MISSING
    align: Literal["left", "center", "right"] | MissingType = MISSING
    # Clockwise rotation in degrees (a:xfrm@rot). None clears it.
    rotation: float | None | MissingType = MISSING
    wrap: Literal["block", "square"] | None | MissingType = MISSING
    anchor: ImageAnchor | None | MissingType = MISSING
    # Crop insets (a:srcRect 0..1 fractions). None clears the crop.
    crop: ImageCrop | None | MissingType = MISSING
    alt_text: str | None | MissingType = MISSING


@dataclass(frozen=True, slots=True)
class ShapePropsPatch:
    """
    ``fill``/``stroke``/``rotation``/``wrap``/``anchor``/``text`` accept ``None``
    as an explicit "clear this field" sentinel; ``MISSING`` means unchanged.
    """

    width_px: float | MissingType = MISSING
    height_px: float | MissingType = MISSING
    align: Literal["left", "center", "right"] | MissingType = MISSING
    geometry: ShapeGeometry | MissingType = MISSING
    fill: ShapeFill | None | MissingType = MISSING
    stroke: ShapeStroke | None | MissingType = MISSING
    rotation: float | None | MissingType = MISSING
    wrap: Literal["block", "square"] | None | MissingType = MISSING
    anchor: ImageAnchor | None | MissingType = MISSING
    text: ShapeTextBody | None | MissingType = MISSING
    alt_text: str | None | MissingType = MISSING


@dataclass(frozen=True, slots=True)
class TablePropsPatch:
    """
    Each key: a value sets the field, ``None`` clears it, :data:`MISSING` leaves
    it unchanged.
    """

    indent_px: float | None | MissingType = MISSING
    default_borders: TableBorders | None | MissingType = MISSING
    default_shading: str | None | MissingType = MISSING
    default_cell_margin: CellMargin | None | MissingType = MISSING


def _normalize_crop(c: ImageCrop) -> ImageCrop:

    def clamp(v: float) -> float:
        # Non-finite values clamp to 0; finite ones stay in [0, 0.999].
        return min(0.999, max(0.0, v)) if isfinite(v) else 0.0

    left, top, right, bottom = clamp(c.left), clamp(c.top), clamp(c.right), clamp(c.bottom)
    if left + right >= 1:
        k = 0.999 / (left + right)
        left *= k
        right *= k
    if top + bottom >= 1:
        k = 0.999 / (top + bottom)
        top *= k
        bottom *= k
    return ImageCrop(left=left, top=top, right=right, bottom=bottom)


@dataclass(frozen=True, slots=True)
class SectionGeometry:
    """Page-setup fields of the final section (``doc.section``). Bands are NOT here
    - they change through container ops; mid-document sections change through
    setParaStyle on their break paragraph's ``section_break.props``. ``None``
    clears the field."""

    page_width_px: float
    page_height_px: float
    margin_px: PageMargins
    # None = single column (the explicit "off"). `sep`/`cols` carry the
    # separator line and per-column widths respectively.
    columns: ColumnsSpec | None
    # None = continue numbering from the previous section.
    page_number_start: int | None
    # None = inherit (center band in margin). px from page top to header top.
    header_distance_px: float | None
    # None = inherit (center band in margin). px from page bottom to footer bottom.
    footer_distance_px: float | None
    # None = no page fill. "#rrggbb".
    page_color_hex: str | None
    # None = no page border.
    page_borders: PageBorders | None
    # OOXML w:sectPr/w:type for the section START. None = the default ("nextPage").
    break_type: SectionBreakType | None
    # w:sectPr/w:lnNumType - line numbering in the margin. None = off.
    line_numbering: LineNumbering | None
    # w:pgMar/@w:gutter - the binding strip inside this section's inside edge.
    # 0.0 = no gutter (the field is a plain number in the model, not a None-clears
    # one), so it rides at the end where a defaulted field belongs.
    gutter_px: float = 0.0
    # w:vAlign - the section's page vertical alignment (ST_VerticalJc): "center",
    # "both" (OOXML's "Justified"), or "bottom". None = "top", the default, which
    # is written as nothing (same rule as a cell's v_align). Like gutter_px this
    # is a None-clears default riding at the end.
    valign: str | None = None


# ---------------------------------------------------------------------------
# The Op union.


@dataclass(frozen=True, slots=True, kw_only=True)
class InsertTextOp:

    type: Literal["insertText"] = "insertText"
    at: DocPosition
    text: str
    style: CharStyle | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class InsertRunsOp:

    type: Literal["insertRuns"] = "insertRuns"
    at: DocPosition
    runs: tuple[Run, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class DeleteRangeOp:

    type: Literal["deleteRange"] = "deleteRange"
    block_id: str
    start: int
    end: int


@dataclass(frozen=True, slots=True, kw_only=True)
class SetRunsOp:

    type: Literal["setRuns"] = "setRuns"
    block_id: str
    runs: tuple[Run, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class SetParaStyleOp:

    type: Literal["setParaStyle"] = "setParaStyle"
    block_id: str
    patch: dict[str, Any]

    def __post_init__(self) -> None:
        object.__setattr__(self, "patch", dict(self.patch))


@dataclass(frozen=True, slots=True, kw_only=True)
class SplitParagraphOp:

    type: Literal["splitParagraph"] = "splitParagraph"
    at: DocPosition
    new_block_id: str
    new_style: ParaStyle | None = None
    # The tail's block-level content control; absent/empty → tail belongs to none.
    new_sdt_path: tuple[str, ...] | None = None
    # Optional top-level body index of the split paragraph. A local edit knows
    # it without rebuilding the whole location index; apply_op verifies the
    # id and falls back to locate_paragraph when the hint is stale.
    at_index: int | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class MergeParagraphsOp:

    type: Literal["mergeParagraphs"] = "mergeParagraphs"
    first_block_id: str


@dataclass(frozen=True, slots=True, kw_only=True)
class InsertBlockOp:

    type: Literal["insertBlock"] = "insertBlock"
    index: int
    block: Block
    where: Container | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class RemoveBlockOp:

    type: Literal["removeBlock"] = "removeBlock"
    block_id: str


@dataclass(frozen=True, slots=True, kw_only=True)
class SetImagePropsOp:

    type: Literal["setImageProps"] = "setImageProps"
    block_id: str
    patch: ImagePropsPatch


@dataclass(frozen=True, slots=True, kw_only=True)
class SetShapePropsOp:

    type: Literal["setShapeProps"] = "setShapeProps"
    block_id: str
    patch: ShapePropsPatch


@dataclass(frozen=True, slots=True, kw_only=True)
class SetEquationOp:

    type: Literal["setEquation"] = "setEquation"
    block_id: str
    equation: MathEquation


@dataclass(frozen=True, slots=True, kw_only=True)
class SetEquationAlignOp:

    type: Literal["setEquationAlign"] = "setEquationAlign"
    block_id: str
    align: Literal["left", "center", "right"]


@dataclass(frozen=True, slots=True, kw_only=True)
class SetEquationScaleOp:

    type: Literal["setEquationScale"] = "setEquationScale"
    block_id: str
    scale: float


@dataclass(frozen=True, slots=True, kw_only=True)
class SetCustomBlockDataOp:

    type: Literal["setCustomBlockData"] = "setCustomBlockData"
    block_id: str
    data: Any


@dataclass(frozen=True, slots=True, kw_only=True)
class SetTableRowOp:

    type: Literal["setTableRow"] = "setTableRow"
    table_id: str
    row_index: int
    row: TableRow


@dataclass(frozen=True, slots=True, kw_only=True)
class SetTableStructureOp:

    type: Literal["setTableStructure"] = "setTableStructure"
    table_id: str
    rows: tuple[TableRow, ...]
    col_fractions: tuple[float, ...] | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class SetTableStyleRefOp:

    type: Literal["setTableStyleRef"] = "setTableStyleRef"
    table_id: str
    style_id: str | None
    cond_overrides: TableCondOverrides | None | MissingType = MISSING


@dataclass(frozen=True, slots=True, kw_only=True)
class SetTableColFractionsOp:

    type: Literal["setTableColFractions"] = "setTableColFractions"
    block_id: str
    fractions: tuple[float, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class SetWidthModeOp:

    type: Literal["setTableWidthMode"] = "setTableWidthMode"
    block_id: str
    mode: Literal["fixed", "autofitContents", "autofitWindow"] | None


@dataclass(frozen=True, slots=True, kw_only=True)
class SetTablePreferredWidthOp:

    type: Literal["setTablePreferredWidth"] = "setTablePreferredWidth"
    block_id: str
    width: TablePreferredWidth | None


@dataclass(frozen=True, slots=True, kw_only=True)
class SetTableAlignOp:

    type: Literal["setTableAlign"] = "setTableAlign"
    block_id: str
    align: Literal["left", "center", "right"] | None


@dataclass(frozen=True, slots=True, kw_only=True)
class SetTablePropsOp:

    type: Literal["setTableProps"] = "setTableProps"
    block_id: str
    patch: TablePropsPatch


@dataclass(frozen=True, slots=True, kw_only=True)
class InsertTableRowOp:

    type: Literal["insertTableRow"] = "insertTableRow"
    table_id: str
    row_index: int
    row: TableRow


@dataclass(frozen=True, slots=True, kw_only=True)
class RemoveTableRowOp:

    type: Literal["removeTableRow"] = "removeTableRow"
    table_id: str
    row_index: int


@dataclass(frozen=True, slots=True, kw_only=True)
class SetRowHeightOp:

    type: Literal["setRowHeight"] = "setRowHeight"
    table_id: str
    row_index: int
    height: RowHeight | None


@dataclass(frozen=True, slots=True, kw_only=True)
class InsertTableColumnOp:

    type: Literal["insertTableColumn"] = "insertTableColumn"
    table_id: str
    col_index: int
    cells: tuple[TableCell, ...]
    fractions: tuple[float, ...] | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class RemoveTableColumnOp:

    type: Literal["removeTableColumn"] = "removeTableColumn"
    table_id: str
    col_index: int


@dataclass(frozen=True, slots=True, kw_only=True)
class SetStylesheetOp:

    type: Literal["setStylesheet"] = "setStylesheet"
    stylesheet: Stylesheet


@dataclass(frozen=True, slots=True, kw_only=True)
class SetTableStyleSheetOp:

    type: Literal["setTableStyleSheet"] = "setTableStyleSheet"
    table_styles: dict[str, TableStyle]

    def __post_init__(self) -> None:
        object.__setattr__(self, "table_styles", dict(self.table_styles))


@dataclass(frozen=True, slots=True, kw_only=True)
class SetListDefinitionOp:

    type: Literal["setListDefinition"] = "setListDefinition"
    list_id: str
    def_: ListDefinition | None


@dataclass(frozen=True, slots=True, kw_only=True)
class SetSectionPropsOp:

    type: Literal["setSectionProps"] = "setSectionProps"
    geometry: SectionGeometry


@dataclass(frozen=True, slots=True, kw_only=True)
class SetSectionBandOp:

    type: Literal["setSectionBand"] = "setSectionBand"
    band: BandContainer
    blocks: tuple[Block, ...] | None


@dataclass(frozen=True, slots=True, kw_only=True)
class SetFootnoteOp:

    type: Literal["setFootnote"] = "setFootnote"
    note_id: str
    paras: tuple[NoteBlock, ...] | None


@dataclass(frozen=True, slots=True, kw_only=True)
class SetEndnoteOp:

    type: Literal["setEndnote"] = "setEndnote"
    note_id: str
    paras: tuple[NoteBlock, ...] | None


@dataclass(frozen=True, slots=True, kw_only=True)
class SetSdtPropsOp:

    type: Literal["setSdtProps"] = "setSdtProps"
    id: str
    props: SdtProps | None


@dataclass(frozen=True, slots=True, kw_only=True)
class SetFieldOp:

    type: Literal["setField"] = "setField"
    id: str
    def_: FieldDef | None


@dataclass(frozen=True, slots=True, kw_only=True)
class SetTocInstructionOp:

    type: Literal["setTocInstruction"] = "setTocInstruction"
    instruction: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class SetBookmarkOp:

    type: Literal["setBookmark"] = "setBookmark"
    name: str
    range: BookmarkRange | None


@dataclass(frozen=True, slots=True, kw_only=True)
class SetDocumentOp:

    type: Literal["setDocument"] = "setDocument"
    doc: Document


Op = (
    InsertTextOp
    | InsertRunsOp
    | DeleteRangeOp
    | SetRunsOp
    | SetParaStyleOp
    | SplitParagraphOp
    | MergeParagraphsOp
    | InsertBlockOp
    | RemoveBlockOp
    | SetImagePropsOp
    | SetShapePropsOp
    | SetEquationOp
    | SetEquationAlignOp
    | SetEquationScaleOp
    | SetCustomBlockDataOp
    | SetTableRowOp
    | SetTableStructureOp
    | SetTableStyleRefOp
    | SetTableColFractionsOp
    | SetWidthModeOp
    | SetTablePreferredWidthOp
    | SetTableAlignOp
    | SetTablePropsOp
    | InsertTableRowOp
    | RemoveTableRowOp
    | SetRowHeightOp
    | InsertTableColumnOp
    | RemoveTableColumnOp
    | SetStylesheetOp
    | SetTableStyleSheetOp
    | SetListDefinitionOp
    | SetSectionPropsOp
    | SetSectionBandOp
    | SetFootnoteOp
    | SetEndnoteOp
    | SetSdtPropsOp
    | SetFieldOp
    | SetTocInstructionOp
    | SetBookmarkOp
    | SetDocumentOp
)


@dataclass(frozen=True, slots=True)
class ApplyResult:

    # The new document (structurally shared along the untouched path).
    doc: Document
    # The op's exact inverse - undo is a single apply.
    inverse: Op
    # Remaps any stored position across this edit (selection, bookmarks).
    map_position: Callable[[DocPosition], DocPosition]
    # Blocks to re-lay-out; empty = full relayout (layout re-derives).
    dirty_block_ids: tuple[str, ...]
    # Top-level block positions of the same dirty blocks, when the op replaced
    # one in the body. Lets the layout engine adopt the prior pass without the
    # O(N) key sweep; None = unknown, fall back to the full scan.
    dirty_block_indices: tuple[int, ...] | None = None
    # True only when this op replaced one top-level paragraph in place (the
    # typing case). The layout hint is valid only if EVERY op in the batch
    # qualifies; a structural op elsewhere would move indices under it.
    in_place: bool = False
    #: Paragraph objects this op created, in document order: the replacement
    #: for an in-place text/style edit, or ``(head, tail)`` for a split. The
    #: editor's optimistic caret preview resolves these by id without
    #: rebuilding the full paragraph index (a split introduces a new id, so
    #: the prior index cannot be inherited).
    new_paragraphs: tuple[Paragraph, ...] = ()


# ---------------------------------------------------------------------------
# Run-list surgery (pure helpers).


def _symbol_eq(a: SymbolGlyph | None, b: SymbolGlyph | None) -> bool:
    if a is None or b is None:
        return (a is None) == (b is None)
    return a.font == b.font and a.char == b.char


def style_eq(a: CharStyle, b: CharStyle) -> bool:

    def or0(v: float | None) -> float:
        return 0.0 if v is None else v

    return (
        a.font_family == b.font_family
        and a.font_family_complex_script == b.font_family_complex_script
        and a.font_family_east_asia == b.font_family_east_asia
        and a.font_size_px == b.font_size_px
        and a.bold == b.bold
        and a.italic == b.italic
        and a.underline == b.underline
        and a.underline_style == b.underline_style
        and a.underline_color == b.underline_color
        and a.strikethrough == b.strikethrough
        and a.color == b.color
        # hidden runs must never merge with visible ones
        and bool(a.hidden) == bool(b.hidden)
        and a.no_proof == b.no_proof
        and a.web_hidden == b.web_hidden
        and a.east_asian_layout == b.east_asian_layout
        and or0(a.letter_spacing_px) == or0(b.letter_spacing_px)
        and a.highlight_color == b.highlight_color
        and a.vertical_align == b.vertical_align
        # case transforms change the rendered glyphs - never merge across
        and bool(a.caps) == bool(b.caps)
        and bool(a.small_caps) == bool(b.small_caps)
        and a.link == b.link
        # adjacent refs must never merge into one run
        and a.footnote_ref == b.footnote_ref
        # content-control boundaries (incl. nesting) survive normalization
        and sdt_path_eq(a.sdt_path, b.sdt_path)
        # inline-field boundaries survive normalization
        and a.field_id == b.field_id
        and a.equation is b.equation
        and a.inline_image == b.inline_image
        # ruby islands survive normalization - never merge with plain runs
        and a.ruby_xml == b.ruby_xml
        and a.pict_xml == b.pict_xml
        # Minor run typography & effects (w:rPr extras) - compared so styled runs
        # never merge with plain ones (and a struck-through pair keeps its boundary).
        and bool(a.double_strikethrough) == bool(b.double_strikethrough)
        and or0(a.position_px) == or0(b.position_px)
        and or0(a.kerning_min_px) == or0(b.kerning_min_px)
        and a.ligatures == b.ligatures
        and (100.0 if a.width_scale_pct is None else a.width_scale_pct)
        == (100.0 if b.width_scale_pct is None else b.width_scale_pct)
        and a.emphasis_mark == b.emphasis_mark
        and bool(a.outline) == bool(b.outline)
        and bool(a.shadow) == bool(b.shadow)
        and bool(a.emboss) == bool(b.emboss)
        and bool(a.imprint) == bool(b.imprint)
        # w:snapToGrid defaults ON - an explicit OFF run must not merge with a
        # plain (default-on) neighbour.
        and (True if a.snap_to_grid is None else a.snap_to_grid)
        == (True if b.snap_to_grid is None else b.snap_to_grid)
        and or0(a.fit_text_px) == or0(b.fit_text_px)
        # proofing language (w:lang) - runs with different tags must not merge
        and _lang_eq(a.lang, b.lang)
        and _run_border_eq(a.run_border, b.run_border)
        # symbol glyphs (w:sym) carry font+codepoint - never merge with text
        and _symbol_eq(a.symbol, b.symbol)
    )


def _lang_eq(a: RunLang | None, b: RunLang | None) -> bool:
    if a is b:
        return True
    if a is None or b is None:
        return False
    return a.val == b.val and a.east_asia == b.east_asia and a.bidi == b.bidi


def _run_border_eq(a: CellBorder | None, b: CellBorder | None) -> bool:
    if a is b:
        return True
    if a is None or b is None:
        return False
    return a.color == b.color and a.width_px == b.width_px and a.style == b.style


def normalize_runs(runs: Sequence[Run], fallback: CharStyle) -> tuple[Run, ...]:
    """
    An all-empty paragraph keeps ONE empty run so the paragraph mark still
    carries a style (OOXML behavior).
    """
    non_empty = [
        r
        for r in runs
        if r.text or r.style.ruby_xml is not None or r.style.pict_xml is not None
    ]
    if not non_empty:
        style = runs[0].style if runs else fallback
        if style.inline_image is not None:
            style = replace(style, inline_image=None)
        return (Run(text="", style=style),)
    out: list[Run] = [Run(text=non_empty[0].text, style=non_empty[0].style)]
    for r in non_empty[1:]:
        last = out[-1]
        if last.style.inline_image is None and r.style.inline_image is None and style_eq(
            last.style, r.style
        ):
            out[-1] = Run(text=last.text + r.text, style=last.style)
        else:
            out.append(Run(text=r.text, style=r.style))
    return tuple(out)


def split_runs_at(runs: Sequence[Run], offset: int) -> tuple[tuple[Run, ...], tuple[Run, ...]]:
    head: list[Run] = []
    tail: list[Run] = []
    cum = 0
    for r in runs:
        n = u16_len(r.text)
        end = cum + n
        if end <= offset:
            head.append(r)
        elif cum >= offset:
            tail.append(r)
        else:
            head.append(Run(text=u16_slice(r.text, 0, offset - cum), style=r.style))
            tail.append(Run(text=u16_slice(r.text, offset - cum), style=r.style))
        cum = end
    return tuple(head), tuple(tail)


def slice_runs(runs: Sequence[Run], start: int, end: int) -> tuple[Run, ...]:
    _, from_start = split_runs_at(runs, start)
    middle, _tail = split_runs_at(from_start, end - start)
    return middle


def _fallback_style(runs: Sequence[Run], offset: int) -> CharStyle:
    st = style_at_runs(runs, offset)
    if st is None:
        return DEFAULT_CHAR_STYLE
    # Text typed after a footnote/endnote number is body
    # text, not another raised number. A note marker's style (footnote_ref /
    # endnote_ref) marks the number itself; inheriting it would keep typing
    # superscript after the marker, so strip the marker flags (and the
    # superscript they carry) from the inherited typing style.
    if st.footnote_ref is not None or st.endnote_ref is not None:
        st = replace(st, footnote_ref=None, endnote_ref=None, vertical_align=None)
    if st.inline_image is not None:
        st = replace(st, inline_image=None)
    return st


def insert_text_in_runs(
    runs: Sequence[Run], offset: int, text: str, style: CharStyle | None = None
) -> tuple[Run, ...]:
    st = style if style is not None else _fallback_style(runs, offset)
    if st.inline_image is not None:
        st = replace(st, inline_image=None)
    head, tail = split_runs_at(runs, offset)
    return normalize_runs((*head, Run(text=text, style=st), *tail), st)


def insert_runs_in_runs(
    runs: Sequence[Run], offset: int, inserted: Sequence[Run]
) -> tuple[Run, ...]:
    head, tail = split_runs_at(runs, offset)
    return normalize_runs((*head, *inserted, *tail), _fallback_style(runs, offset))


def delete_in_runs(runs: Sequence[Run], start: int, end: int) -> tuple[Run, ...]:
    head, from_start = split_runs_at(runs, start)
    _, tail = split_runs_at(from_start, end - start)
    return normalize_runs((*head, *tail), _fallback_style(runs, start))


def apply_style_patch_to_runs(
    runs: Sequence[Run],
    start: int,
    end: int,
    patch: Mapping[str, Any],
) -> tuple[Run, ...]:
    # Image payload is content, not character formatting. A style patch may
    # format an image run but must not create, replace or remove its object.
    # Also guard ``color`` against None/empty/"None" so canvas paint never fails.
    sanitized: dict[str, Any] = {}
    for key, value in patch.items():
        if key == "inline_image":
            continue
        if key == "color" and (
            not isinstance(value, str)
            or not value.strip()
            or value.strip().lower() in {"none", "auto"}
        ):
            sanitized[key] = "#202124"
        else:
            sanitized[key] = value
    patch = sanitized
    head, from_start = split_runs_at(runs, start)
    middle, tail = split_runs_at(from_start, end - start)
    styled = (Run(text=r.text, style=replace(r.style, **patch)) for r in middle)
    return normalize_runs((*head, *styled, *tail), _fallback_style(runs, start))


MapTextFn = Callable[[str], str]


def map_text_in_runs(
    runs: Sequence[Run],
    start: int,
    end: int,
    fn: MapTextFn,
) -> tuple[Run, ...]:
    """
    ``fn`` receives the whole covered string and must return a string of the
    SAME UTF-16 length - if the length changes the slice is left untouched
    (run offsets must stay stable).
    """
    head, from_start = split_runs_at(runs, start)
    middle, tail = split_runs_at(from_start, end - start)
    original = text_of_runs(middle)
    nxt = fn(original)
    if u16_len(nxt) == u16_len(original):
        i = 0
        out: list[Run] = []
        for r in middle:
            n = u16_len(r.text)
            text = r.text if r.style.inline_image is not None else u16_slice(nxt, i, i + n)
            out.append(Run(text=text, style=r.style))
            i += n
        out_tuple: tuple[Run, ...] = tuple(out)
    else:
        out_tuple = middle
    return normalize_runs((*head, *out_tuple, *tail), _fallback_style(runs, start))


# ---------------------------------------------------------------------------
# apply_op plumbing: containers, tables, locators.


def _identity(p: DocPosition) -> DocPosition:
    return p


#: The exact object ``ApplyResult.map_position`` carries when the op moves NO
#: position (identity map). Callers compare against it with ``is`` to skip
#: whole rebasing sweeps - a bulk 18k-op delete would run every bookmark
#: endpoint through this no-op map (205M identity calls + pairwise position
#: equalities ~95s of pure waste; skipping is behaviour-identical because the
#: map itself changes nothing).
IDENTITY_POSITION_MAP: Final[Callable[[DocPosition], DocPosition]] = _identity


def affected_blocks_of(op: Op) -> frozenset[str] | None:
    """Block ids whose positions ``op``'s ``map_position`` CAN move.

    Soundness contract: any position the op's map returns unchanged has its ``block_id``
    outside this set, so a rebase sweep (bookmarks/selection) may skip every position whose
    start AND end block ids are outside it. Returns ``None`` = unknown, which must fall back
    to a full sweep (always sound). Per-branch proof lives with each map: text ops match only
    on ``p.block_id == para.id``; split matches the old block only (the new id is fresh);
    remove matches ``op.block_id``; merge/table-row/structure maps match doc-derived id sets
    """
    match op:
        case InsertTextOp(at=at) | InsertRunsOp(at=at) | SplitParagraphOp(at=at):
            return frozenset((at.block_id,))
        case DeleteRangeOp(block_id=bid) | RemoveBlockOp(block_id=bid):
            return frozenset((bid,))
        case _:
            return None


def _must_locate(doc: Document, block_id: str) -> tuple[ParaLocation, Paragraph]:
    loc = locate_paragraph(doc, block_id)
    if loc is None:
        raise OpError(f"paragraph {block_id} not found")
    return loc, paragraph_at(doc, loc)


def container_blocks(doc: Document, where: Container) -> tuple[Block, ...]:
    return container_list_of(doc, where)


def _with_container_blocks(
    doc: Document, where: Container, blocks: tuple[Block, ...]
) -> Document:
    if where == "body":
        return replace(doc, blocks=blocks)
    # `**dict[str, Any]` keeps mypy from matching the value against every field.
    band_kwargs: dict[str, Any] = {band_attr(where): blocks}
    section = replace(doc.section, **band_kwargs)
    return replace(doc, section=section)


@dataclass(frozen=True, slots=True)
class ContainerLocation:

    where: Container
    index: int


_ALL_CONTAINERS: tuple[Container, ...] = ("body", *BAND_CONTAINERS)


def container_of(doc: Document, block_id: str) -> ContainerLocation | None:
    """
    Paragraphs in table cells are not top-level and return None.
    """
    for where in _ALL_CONTAINERS:
        for index, b in enumerate(container_blocks(doc, where)):
            if b.id == block_id:
                return ContainerLocation(where=where, index=index)
    return None


def _must_table(doc: Document, block_id: str) -> tuple[Container, int, TableBlock]:
    found = container_of(doc, block_id)
    if found is None:
        raise OpError(f"table {block_id} not found")
    block = container_blocks(doc, found.where)[found.index]
    if block.kind != "table":
        raise OpError(f"table {block_id} not found")
    return found.where, found.index, cast(TableBlock, block)


def _replace_table(
    doc: Document, where: Container, bi: int, table: TableBlock
) -> Document:
    blocks = list(container_blocks(doc, where))
    blocks[bi] = replace(table, revision=table.revision + 1)
    return _with_container_blocks(doc, where, tuple(blocks))


def _replace_cell_blocks(
    doc: Document,
    where: Container,
    bi: int,
    ri: int,
    ci: int,
    cell_blocks: tuple[Block, ...],
) -> Document:
    """Replace cell content while preserving the surrounding row properties."""
    blocks = list(container_blocks(doc, where))
    table = cast(TableBlock, blocks[bi])
    rows = list(table.rows)
    cells = list(rows[ri].cells)
    cells[ci] = replace(cells[ci], blocks=cell_blocks)
    rows[ri] = replace(rows[ri], cells=tuple(cells))
    blocks[bi] = replace(table, rows=tuple(rows), revision=table.revision + 1)
    return _with_container_blocks(doc, where, tuple(blocks))


def _replace_shape_text_blocks(
    doc: Document,
    where: Container,
    bi: int,
    text_blocks: tuple[Paragraph, ...],
) -> Document:
    blocks = list(container_blocks(doc, where))
    shape = cast(ShapeBlock, blocks[bi])
    if shape.text is None:
        raise OpError(f"shape {shape.id} has no text box")
    blocks[bi] = replace(
        shape,
        text=replace(shape.text, blocks=text_blocks),
        revision=shape.revision + 1,
    )
    return _with_container_blocks(doc, where, tuple(blocks))


def first_paragraph_in_rows(rows: Sequence[TableRow]) -> Paragraph | None:
    """
    may start with images)."""
    for row in rows:
        for cell in row.cells:
            for b in cell.blocks:
                if isinstance(b, Paragraph):
                    return b
    return None


# -- image / generic block locators -----------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class TopImageLocation:

    kind: Literal["top"] = "top"
    where: Container
    index: int
    image: ImageBlock


@dataclass(frozen=True, slots=True, kw_only=True)
class CellImageLocation:
    """
    (locateImage cells are body-only)."""

    kind: Literal["cell"] = "cell"
    bi: int
    ri: int
    ci: int
    ii: int
    image: ImageBlock


@dataclass(frozen=True, slots=True, kw_only=True)
class NoteImageLocation:

    kind: Literal["footnote", "endnote"]
    note_id: str
    index: int
    image: ImageBlock


ImageLocation = TopImageLocation | CellImageLocation | NoteImageLocation


def locate_image(doc: Document, block_id: str) -> ImageLocation | None:
    found = container_of(doc, block_id)
    if found is not None:
        block = container_blocks(doc, found.where)[found.index]
        if isinstance(block, ImageBlock):
            return TopImageLocation(where=found.where, index=found.index, image=block)
        return None
    # Not top-level - scan table cells in the body story.
    for bi, b in enumerate(doc.blocks):
        if not isinstance(b, TableBlock):
            continue
        for ri, row in enumerate(b.rows):
            for ci, cell in enumerate(row.cells):
                for ii, cb in enumerate(cell.blocks):
                    if isinstance(cb, ImageBlock) and cb.id == block_id:
                        return CellImageLocation(bi=bi, ri=ri, ci=ci, ii=ii, image=cb)
    for kind, registry in (("footnote", doc.footnotes), ("endnote", doc.endnotes)):
        for note_id, blocks in (registry or {}).items():
            for index, block in enumerate(blocks):
                if isinstance(block, ImageBlock) and block.id == block_id:
                    return NoteImageLocation(
                        kind=cast(Literal["footnote", "endnote"], kind),
                        note_id=note_id, index=index, image=block
                    )
    return None




@dataclass(frozen=True, slots=True, kw_only=True)
class TopBlockLocation[BlockT: Block]:

    kind: Literal["top"] = "top"
    where: Container
    index: int
    block: BlockT


@dataclass(frozen=True, slots=True, kw_only=True)
class CellBlockLocation[BlockT: Block]:

    kind: Literal["cell"] = "cell"
    where: Container
    bi: int
    ri: int
    ci: int
    ii: int
    block: BlockT


type BlockLocation[BlockT: Block] = TopBlockLocation[BlockT] | CellBlockLocation[BlockT]

LocateBlockKind = Literal["paragraph", "image", "table", "equation", "custom", "shape"]


def locate_block[BlockT: Block](
    doc: Document, block_id: str, block_kind: LocateBlockKind
) -> BlockLocation[BlockT] | None:
    """
    top-level in any container OR one level deep in a table cell). Returns None
    when no block with that id and kind exists; an id that IS top-level but of
    another kind does not fall through to the cell scan."""
    found = container_of(doc, block_id)
    if found is not None:
        block = container_blocks(doc, found.where)[found.index]
        if block.kind == block_kind:
            loc: BlockLocation[BlockT] = TopBlockLocation(
                where=found.where, index=found.index, block=cast(BlockT, block)
            )
            return loc
        return None
    # Not top-level - scan table cells in the body and every band story.
    for where in _ALL_CONTAINERS:
        for bi, b in enumerate(container_blocks(doc, where)):
            if not isinstance(b, TableBlock):
                continue
            for ri, row in enumerate(b.rows):
                for ci, cell in enumerate(row.cells):
                    for ii, cb in enumerate(cell.blocks):
                        if cb.kind == block_kind and cb.id == block_id:
                            loc = CellBlockLocation(
                                where=where,
                                bi=bi,
                                ri=ri,
                                ci=ci,
                                ii=ii,
                                block=cast(BlockT, cb),
                            )
                            return loc
    return None


def locate_equation(doc: Document, block_id: str) -> BlockLocation[EquationBlock] | None:
    # mypy has no explicit type application for generic functions → narrow by cast.
    return cast("BlockLocation[EquationBlock] | None", locate_block(doc, block_id, "equation"))


def locate_shape(doc: Document, block_id: str) -> BlockLocation[ShapeBlock] | None:
    return cast("BlockLocation[ShapeBlock] | None", locate_block(doc, block_id, "shape"))


def _locate_custom(doc: Document, block_id: str) -> BlockLocation[CustomBlock] | None:
    return cast("BlockLocation[CustomBlock] | None", locate_block(doc, block_id, "custom"))


def _replace_located_block[BlockT: Block](
    doc: Document, loc: BlockLocation[BlockT], block: BlockT
) -> Document:
    if isinstance(loc, TopBlockLocation):
        blocks = list(container_blocks(doc, loc.where))
        blocks[loc.index] = block
        return _with_container_blocks(doc, loc.where, tuple(blocks))
    table = cast(TableBlock, container_blocks(doc, loc.where)[loc.bi])
    cell_blocks = list(table.rows[loc.ri].cells[loc.ci].blocks)
    cell_blocks[loc.ii] = block
    return _replace_cell_blocks(doc, loc.where, loc.bi, loc.ri, loc.ci, tuple(cell_blocks))


def _bump(block: Paragraph, runs: tuple[Run, ...]) -> Paragraph:
    return replace(block, runs=runs, revision=block.revision + 1)


def effective_fractions(t: TableBlock) -> tuple[float, ...]:
    n = grid_column_count(t)
    uniform = _uniform_cell_width_fractions(t, n)
    if uniform is not None:
        return uniform
    if t.col_fractions is not None and len(t.col_fractions) == n:
        return t.col_fractions
    return tuple(1.0 / n for _ in range(n))


def _uniform_cell_width_fractions(t: TableBlock, n: int) -> tuple[float, ...] | None:
    """Fractions from uniform per-cell preferred widths.

    Returns None (fall through to the shared col_fractions grid) unless the
    first row's cells all carry a finite positive preferred width, they sum to
    a total matching the current grid, and every row has the same cell count
    with every cell span==1 and the same width. Conflicting widths, spans and
    percentages need the full shared-grid algorithm.
    """
    if n == 0 or not t.rows:
        return None
    first = t.rows[0]
    if len(first.cells) != n:
        return None
    widths_list: list[float] = []
    for cell in first.cells:
        w = cell.preferred_width
        if w is None or w.type != "abs":
            widths_list = []
            break
        px = w.px
        if not isfinite(px) or px <= 0.0:
            widths_list = []
            break
        widths_list.append(px)
    if not widths_list:
        return None
    widths = widths_list
    total = sum(widths)
    if not isfinite(total):
        return None
    current_total = sum(
        t.col_fractions if t.col_fractions is not None and len(t.col_fractions) == n
        else (1.0 / n,) * n
    )
    if abs(total - current_total) > 0.01:
        return None
    for row in t.rows:
        if len(row.cells) != n:
            return None
        for i, cell in enumerate(row.cells):
            span = max(1, cell.col_span or 1)
            if span != 1:
                return None
            w = cell.preferred_width
            if w is None or w.type != "abs" or abs(w.px - widths[i]) > 0.01:
                return None
    return tuple(width / total for width in widths)


# ---------------------------------------------------------------------------
# apply_op - the whole switch.


def apply_op(doc: Document, op: Op) -> ApplyResult:
    match op.type:
        # -- text content ----------------------------------------------------
        case "insertText":
            loc, para = _must_locate(doc, op.at.block_id)
            runs = insert_text_in_runs(para.runs, op.at.offset, op.text, op.style)
            bumped = _bump(para, runs)
            n = u16_len(op.text)

            def map_insert(p: DocPosition) -> DocPosition:
                if p.block_id == para.id and p.offset >= op.at.offset:
                    return DocPosition(block_id=p.block_id, offset=p.offset + n)
                return p

            return ApplyResult(
                doc=replace_paragraph_at(doc, loc, bumped),
                inverse=DeleteRangeOp(
                    block_id=para.id, start=op.at.offset, end=op.at.offset + n
                ),
                map_position=map_insert,
                dirty_block_ids=(para.id,),
                dirty_block_indices=(loc.bi,) if isinstance(loc, TopLocation) else None,
                in_place=isinstance(loc, TopLocation),
                new_paragraphs=(bumped,),
            )

        case "insertRuns":
            loc, para = _must_locate(doc, op.at.block_id)
            n = u16_len(text_of_runs(op.runs))
            runs = insert_runs_in_runs(para.runs, op.at.offset, op.runs)
            bumped = _bump(para, runs)

            def map_insert_runs(p: DocPosition) -> DocPosition:
                if p.block_id == para.id and p.offset >= op.at.offset:
                    return DocPosition(block_id=p.block_id, offset=p.offset + n)
                return p

            return ApplyResult(
                doc=replace_paragraph_at(doc, loc, bumped),
                inverse=DeleteRangeOp(
                    block_id=para.id, start=op.at.offset, end=op.at.offset + n
                ),
                map_position=map_insert_runs,
                dirty_block_ids=(para.id,),
                dirty_block_indices=(loc.bi,) if isinstance(loc, TopLocation) else None,
                in_place=isinstance(loc, TopLocation),
                new_paragraphs=(bumped,),
            )

        case "deleteRange":
            loc, para = _must_locate(doc, op.block_id)
            removed = slice_runs(para.runs, op.start, op.end)
            runs = delete_in_runs(para.runs, op.start, op.end)
            bumped = _bump(para, runs)
            n = op.end - op.start

            def map_delete(p: DocPosition) -> DocPosition:
                if p.block_id != para.id or p.offset <= op.start:
                    return p
                if p.offset >= op.end:
                    return DocPosition(block_id=p.block_id, offset=p.offset - n)
                return DocPosition(block_id=p.block_id, offset=op.start)

            return ApplyResult(
                doc=replace_paragraph_at(doc, loc, bumped),
                inverse=InsertRunsOp(
                    at=DocPosition(block_id=para.id, offset=op.start), runs=removed
                ),
                map_position=map_delete,
                dirty_block_ids=(para.id,),
                dirty_block_indices=(loc.bi,) if isinstance(loc, TopLocation) else None,
                in_place=isinstance(loc, TopLocation),
                new_paragraphs=(bumped,),
            )

        case "setRuns":
            loc, para = _must_locate(doc, op.block_id)
            bumped = _bump(para, op.runs)
            return ApplyResult(
                doc=replace_paragraph_at(doc, loc, bumped),
                inverse=SetRunsOp(block_id=para.id, runs=para.runs),
                # callers use setRuns for length-preserving restyles
                map_position=_identity,
                dirty_block_ids=(para.id,),
                dirty_block_indices=(loc.bi,) if isinstance(loc, TopLocation) else None,
                in_place=isinstance(loc, TopLocation),
                new_paragraphs=(bumped,),
            )

        case "setParaStyle":
            loc, para = _must_locate(doc, op.block_id)
            # keyed copy of the previous values for the inverse
            old_patch = {key: getattr(para.style, key) for key in op.patch}
            styled = replace(
                para,
                style=replace(para.style, **op.patch),
                revision=para.revision + 1,
            )
            return ApplyResult(
                doc=replace_paragraph_at(doc, loc, styled),
                inverse=SetParaStyleOp(block_id=para.id, patch=old_patch),
                map_position=_identity,
                dirty_block_ids=(para.id,),
                dirty_block_indices=(loc.bi,) if isinstance(loc, TopLocation) else None,
                in_place=isinstance(loc, TopLocation),
                new_paragraphs=(styled,),
            )

        # -- paragraph structure --------------------------------------------
        case "splitParagraph":
            warm_indexes = _warm_split_indexes(doc)
            sloc: ParaLocation | None = None
            if op.at_index is not None and 0 <= op.at_index < len(doc.blocks):
                hinted = doc.blocks[op.at_index]
                if isinstance(hinted, Paragraph) and hinted.id == op.at.block_id:
                    sloc = TopLocation(bi=op.at_index)
            if sloc is None:
                sloc = locate_paragraph(doc, op.at.block_id)
            if sloc is None:
                raise OpError(f"paragraph {op.at.block_id} not found")
            para = paragraph_at(doc, sloc)
            head_runs, tail_runs = split_runs_at(para.runs, op.at.offset)
            carry = _fallback_style(para.runs, op.at.offset)
            head = _bump(para, normalize_runs(head_runs, carry))
            # The tail's para-level content control is declared by the op; absent
            # → the tail belongs to no para control.
            sdt_kwargs: dict[str, Any] = {}
            if op.new_sdt_path:
                sdt_kwargs["sdt_path"] = tuple(op.new_sdt_path)
            tail = Paragraph(
                id=op.new_block_id,
                revision=0,
                runs=normalize_runs(tail_runs, carry),
                style=para.style if op.new_style is None else op.new_style,
                **sdt_kwargs,
            )
            next_doc: Document
            if isinstance(sloc, CellLocation):
                table = cast(TableBlock, container_blocks(doc, sloc.where)[sloc.bi])
                cell_blocks = list(table.rows[sloc.ri].cells[sloc.ci].blocks)
                cell_blocks[sloc.pi : sloc.pi + 1] = [head, tail]
                next_doc = _replace_cell_blocks(
                    doc, sloc.where, sloc.bi, sloc.ri, sloc.ci, tuple(cell_blocks)
                )
            elif isinstance(sloc, FootnoteLocation):
                paras = list((doc.footnotes or {})[sloc.note_id])
                paras[sloc.pi : sloc.pi + 1] = [head, tail]
                notes = dict(doc.footnotes or {})
                notes[sloc.note_id] = tuple(paras)
                next_doc = replace(doc, footnotes=notes)
            elif isinstance(sloc, EndnoteLocation):
                paras = list((doc.endnotes or {})[sloc.note_id])
                paras[sloc.pi : sloc.pi + 1] = [head, tail]
                notes = dict(doc.endnotes or {})
                notes[sloc.note_id] = tuple(paras)
                next_doc = replace(doc, endnotes=notes)
            elif isinstance(sloc, ShapeLocation):
                # Split a paragraph inside a shape's text box body (wps:txbx).
                shape = cast(ShapeBlock, container_blocks(doc, sloc.where)[sloc.bi])
                if shape.text is None:
                    raise OpError(f"shape {shape.id} has no text box")
                text_blocks = list(shape.text.blocks)
                text_blocks[sloc.pi : sloc.pi + 1] = [head, tail]
                next_doc = _replace_shape_text_blocks(
                    doc, sloc.where, sloc.bi, tuple(text_blocks)
                )
            elif isinstance(sloc, BandLocation):
                blocks = list(container_blocks(doc, sloc.band))
                blocks[sloc.bi : sloc.bi + 1] = [head, tail]
                next_doc = _with_container_blocks(doc, sloc.band, tuple(blocks))
            else:  # TopLocation - body top-level para
                assert isinstance(sloc, TopLocation)
                blocks = list(container_blocks(doc, "body"))
                blocks[sloc.bi : sloc.bi + 1] = [head, tail]
                next_doc = _with_container_blocks(doc, "body", tuple(blocks))
            _inherit_split_indexes(doc, next_doc, sloc, para, head, tail, warm_indexes)
            split_offset = op.at.offset

            def map_split(p: DocPosition) -> DocPosition:
                if p.block_id == para.id and p.offset >= split_offset:
                    return DocPosition(
                        block_id=op.new_block_id, offset=p.offset - split_offset
                    )
                return p

            return ApplyResult(
                doc=next_doc,
                inverse=MergeParagraphsOp(first_block_id=para.id),
                map_position=map_split,
                dirty_block_ids=(para.id, op.new_block_id),
                dirty_block_indices=(
                    (sloc.bi, sloc.bi + 1) if isinstance(sloc, TopLocation) else ()
                ),
                new_paragraphs=(head, tail),
            )

        case "mergeParagraphs":
            mloc = locate_paragraph(doc, op.first_block_id)
            if mloc is None:
                raise OpError(f"paragraph {op.first_block_id} not found")
            para = paragraph_at(doc, mloc)
            next_para: Paragraph
            if isinstance(mloc, CellLocation):
                table = cast(TableBlock, container_blocks(doc, mloc.where)[mloc.bi])
                candidate = table.rows[mloc.ri].cells[mloc.ci].blocks
                if mloc.pi + 1 >= len(candidate) or not isinstance(
                    candidate[mloc.pi + 1], Paragraph
                ):
                    raise OpError("mergeParagraphs: no next paragraph in cell")
                next_para = cast(Paragraph, candidate[mloc.pi + 1])
            elif isinstance(mloc, FootnoteLocation):
                m_paras = (doc.footnotes or {})[mloc.note_id]
                if mloc.pi + 1 >= len(m_paras):
                    raise OpError("mergeParagraphs: no next paragraph in footnote")
                note_candidate = m_paras[mloc.pi + 1]
                if not isinstance(note_candidate, Paragraph):
                    raise OpError("mergeParagraphs: no next paragraph in footnote")
                next_para = note_candidate
            elif isinstance(mloc, EndnoteLocation):
                m_paras = (doc.endnotes or {})[mloc.note_id]
                if mloc.pi + 1 >= len(m_paras):
                    raise OpError("mergeParagraphs: no next paragraph in endnote")
                note_candidate = m_paras[mloc.pi + 1]
                if not isinstance(note_candidate, Paragraph):
                    raise OpError("mergeParagraphs: no next paragraph in endnote")
                next_para = note_candidate
            elif isinstance(mloc, ShapeLocation):
                shape = cast(ShapeBlock, container_blocks(doc, mloc.where)[mloc.bi])
                if shape.text is None:
                    raise OpError("mergeParagraphs: no next paragraph in shape text")
                shape_blocks = shape.text.blocks
                if mloc.pi + 1 >= len(shape_blocks):
                    raise OpError("mergeParagraphs: no next paragraph in shape text")
                next_para = shape_blocks[mloc.pi + 1]
            elif isinstance(mloc, BandLocation):
                candidate = container_blocks(doc, mloc.band)
                if mloc.bi + 1 >= len(candidate) or not isinstance(
                    candidate[mloc.bi + 1], Paragraph
                ):
                    raise OpError("mergeParagraphs: no next paragraph")
                next_para = cast(Paragraph, candidate[mloc.bi + 1])
            else:  # TopLocation - body top-level para
                assert isinstance(mloc, TopLocation)
                candidate = container_blocks(doc, "body")
                if mloc.bi + 1 >= len(candidate) or not isinstance(
                    candidate[mloc.bi + 1], Paragraph
                ):
                    raise OpError("mergeParagraphs: no next paragraph")
                next_para = cast(Paragraph, candidate[mloc.bi + 1])
            head_len = u16_len(text_of_runs(para.runs))
            merged = _bump(
                para,
                normalize_runs(
                    (*para.runs, *next_para.runs), _fallback_style(para.runs, head_len)
                ),
            )
            merged_doc: Document
            if isinstance(mloc, CellLocation):
                table = cast(TableBlock, container_blocks(doc, mloc.where)[mloc.bi])
                cell_blocks = list(table.rows[mloc.ri].cells[mloc.ci].blocks)
                cell_blocks[mloc.pi : mloc.pi + 2] = [merged]
                merged_doc = _replace_cell_blocks(
                    doc, mloc.where, mloc.bi, mloc.ri, mloc.ci, tuple(cell_blocks)
                )
            elif isinstance(mloc, FootnoteLocation):
                m_splice = list((doc.footnotes or {})[mloc.note_id])
                m_splice[mloc.pi : mloc.pi + 2] = [merged]
                notes = dict(doc.footnotes or {})
                notes[mloc.note_id] = tuple(m_splice)
                merged_doc = replace(doc, footnotes=notes)
            elif isinstance(mloc, EndnoteLocation):
                m_splice = list((doc.endnotes or {})[mloc.note_id])
                m_splice[mloc.pi : mloc.pi + 2] = [merged]
                notes = dict(doc.endnotes or {})
                notes[mloc.note_id] = tuple(m_splice)
                merged_doc = replace(doc, endnotes=notes)
            elif isinstance(mloc, ShapeLocation):
                shape = cast(ShapeBlock, container_blocks(doc, mloc.where)[mloc.bi])
                if shape.text is None:
                    raise OpError(f"shape {shape.id} has no text box")
                text_blocks = list(shape.text.blocks)
                text_blocks[mloc.pi : mloc.pi + 2] = [merged]
                merged_doc = _replace_shape_text_blocks(
                    doc, mloc.where, mloc.bi, tuple(text_blocks)
                )
            elif isinstance(mloc, BandLocation):
                blocks = list(container_blocks(doc, mloc.band))
                blocks[mloc.bi : mloc.bi + 2] = [merged]
                merged_doc = _with_container_blocks(doc, mloc.band, tuple(blocks))
            else:
                assert isinstance(mloc, TopLocation)
                blocks = list(container_blocks(doc, "body"))
                blocks[mloc.bi : mloc.bi + 2] = [merged]
                merged_doc = _with_container_blocks(doc, "body", tuple(blocks))
            merged_target = next_para.id
            # Restore the merged-away tail's para-level control on undo.
            inv_kwargs: dict[str, Any] = {}
            if next_para.sdt_path:
                inv_kwargs["new_sdt_path"] = next_para.sdt_path
            inverse = SplitParagraphOp(
                at=DocPosition(block_id=para.id, offset=head_len),
                new_block_id=next_para.id,
                new_style=next_para.style,
                **inv_kwargs,
            )

            def map_merge(p: DocPosition) -> DocPosition:
                if p.block_id == merged_target:
                    return DocPosition(block_id=para.id, offset=head_len + p.offset)
                return p

            return ApplyResult(
                doc=merged_doc,
                inverse=inverse,
                map_position=map_merge,
                dirty_block_ids=(para.id, next_para.id),
            )

        # -- top-level container structure ----------------------------------
        case "insertBlock":
            where: Container = "body" if op.where is None else op.where
            blocks = list(container_blocks(doc, where))
            blocks.insert(op.index, op.block)
            return ApplyResult(
                doc=_with_container_blocks(doc, where, tuple(blocks)),
                inverse=RemoveBlockOp(block_id=op.block.id),
                map_position=_identity,
                dirty_block_ids=(op.block.id,),
            )

        case "removeBlock":
            found = container_of(doc, op.block_id)
            if found is None:
                raise OpError(f"block {op.block_id} not found")
            blocks = list(container_blocks(doc, found.where))
            block = blocks[found.index]
            del blocks[found.index]
            neighbor_index = min(found.index, len(blocks) - 1)
            neighbor = blocks[neighbor_index] if neighbor_index >= 0 else None

            def map_remove(p: DocPosition) -> DocPosition:
                if p.block_id == op.block_id and neighbor is not None:
                    return DocPosition(block_id=neighbor.id, offset=0)
                return p

            return ApplyResult(
                doc=_with_container_blocks(doc, found.where, tuple(blocks)),
                inverse=InsertBlockOp(index=found.index, block=block, where=found.where),
                map_position=map_remove,
                dirty_block_ids=(op.block_id,),
            )

        # -- image / shape / equation / custom blocks ------------------------
        case "setImageProps":
            iloc = locate_image(doc, op.block_id)
            if iloc is None:
                raise OpError(f"image {op.block_id} not found")
            img = iloc.image
            # Inverse restores prior values; a field absent before is cleared (None)
            # on undo. wrap/anchor use None to mean "clear" (exclusive states).
            old_kwargs: dict[str, Any] = {}
            if not is_missing(op.patch.width_px):
                old_kwargs["width_px"] = img.width_px
            if not is_missing(op.patch.height_px):
                old_kwargs["height_px"] = img.height_px
            if not is_missing(op.patch.align):
                old_kwargs["align"] = img.align
            if not is_missing(op.patch.rotation):
                old_kwargs["rotation"] = img.rotation
            if not is_missing(op.patch.wrap):
                old_kwargs["wrap"] = img.wrap
            if not is_missing(op.patch.anchor):
                old_kwargs["anchor"] = img.anchor
            if not is_missing(op.patch.crop):
                old_kwargs["crop"] = img.crop
            if not is_missing(op.patch.alt_text):
                old_kwargs["alt_text"] = img.alt_text
            new_kwargs: dict[str, Any] = {"revision": img.revision + 1}
            if not is_missing(op.patch.width_px):
                new_kwargs["width_px"] = op.patch.width_px
            if not is_missing(op.patch.height_px):
                new_kwargs["height_px"] = op.patch.height_px
            if not is_missing(op.patch.align):
                new_kwargs["align"] = op.patch.align
            if not is_missing(op.patch.rotation):
                new_kwargs["rotation"] = op.patch.rotation
            if not is_missing(op.patch.wrap):
                new_kwargs["wrap"] = op.patch.wrap
            if not is_missing(op.patch.anchor):
                new_kwargs["anchor"] = op.patch.anchor
            if not is_missing(op.patch.crop):
                crop = cast("ImageCrop | None", op.patch.crop)
                new_kwargs["crop"] = None if crop is None else _normalize_crop(crop)
            if not is_missing(op.patch.alt_text):
                new_kwargs["alt_text"] = op.patch.alt_text
            img_next = replace(img, **new_kwargs)
            if isinstance(iloc, TopImageLocation) and iloc.where == "body":
                img_dirty_indices: tuple[int, ...] | None = (iloc.index,)
                img_in_place = True
            elif isinstance(iloc, CellImageLocation):
                img_dirty_indices = (iloc.bi,)
                img_in_place = True
            else:
                img_dirty_indices = None
                img_in_place = False
            img_doc: Document
            if isinstance(iloc, TopImageLocation):
                blocks = list(container_blocks(doc, iloc.where))
                blocks[iloc.index] = img_next
                img_doc = _with_container_blocks(doc, iloc.where, tuple(blocks))
            elif isinstance(iloc, NoteImageLocation):
                registry = doc.footnotes if iloc.kind == "footnote" else doc.endnotes
                notes = dict(registry or {})
                note_blocks = list(notes[iloc.note_id])
                note_blocks[iloc.index] = img_next
                notes[iloc.note_id] = tuple(note_blocks)
                if iloc.kind == "footnote":
                    img_doc = replace(doc, footnotes=notes)
                else:
                    img_doc = replace(doc, endnotes=notes)
            else:
                # locateImage cells are body-only
                table = cast(TableBlock, doc.blocks[iloc.bi])
                cell_blocks = list(table.rows[iloc.ri].cells[iloc.ci].blocks)
                cell_blocks[iloc.ii] = img_next
                img_doc = _replace_cell_blocks(
                    doc, "body", iloc.bi, iloc.ri, iloc.ci, tuple(cell_blocks)
                )
            return ApplyResult(
                doc=img_doc,
                dirty_block_indices=img_dirty_indices,
                in_place=img_in_place,
                inverse=SetImagePropsOp(
                    block_id=op.block_id, patch=ImagePropsPatch(**old_kwargs)
                ),
                map_position=_identity,
                dirty_block_ids=(op.block_id,),
            )

        case "setShapeProps":
            # Cell-aware (like setImageProps): shapes inside table cells resize too.
            shloc = locate_shape(doc, op.block_id)
            if shloc is None:
                raise OpError(f"shape {op.block_id} not found")
            shp = shloc.block
            # Inverse restores prior values; a field absent before is cleared (None)
            # on undo. fill/stroke/wrap/anchor/text use None to mean "clear".
            shp_old: dict[str, Any] = {}
            if not is_missing(op.patch.width_px):
                shp_old["width_px"] = shp.width_px
            if not is_missing(op.patch.height_px):
                shp_old["height_px"] = shp.height_px
            if not is_missing(op.patch.align):
                shp_old["align"] = shp.align
            if not is_missing(op.patch.geometry):
                shp_old["geometry"] = shp.geometry
            if not is_missing(op.patch.fill):
                shp_old["fill"] = shp.fill
            if not is_missing(op.patch.stroke):
                shp_old["stroke"] = shp.stroke
            if not is_missing(op.patch.rotation):
                shp_old["rotation"] = shp.rotation
            if not is_missing(op.patch.wrap):
                shp_old["wrap"] = shp.wrap
            if not is_missing(op.patch.anchor):
                shp_old["anchor"] = shp.anchor
            if not is_missing(op.patch.text):
                shp_old["text"] = shp.text
            if not is_missing(op.patch.alt_text):
                shp_old["alt_text"] = shp.alt_text
            shp_new: dict[str, Any] = {"revision": shp.revision + 1}
            if not is_missing(op.patch.width_px):
                shp_new["width_px"] = op.patch.width_px
            if not is_missing(op.patch.height_px):
                shp_new["height_px"] = op.patch.height_px
            if not is_missing(op.patch.align):
                shp_new["align"] = op.patch.align
            if not is_missing(op.patch.geometry):
                shp_new["geometry"] = op.patch.geometry
            if not is_missing(op.patch.fill):
                shp_new["fill"] = op.patch.fill
            if not is_missing(op.patch.stroke):
                shp_new["stroke"] = op.patch.stroke
            if not is_missing(op.patch.rotation):
                shp_new["rotation"] = op.patch.rotation
            if not is_missing(op.patch.wrap):
                shp_new["wrap"] = op.patch.wrap
            if not is_missing(op.patch.anchor):
                shp_new["anchor"] = op.patch.anchor
            if not is_missing(op.patch.text):
                shp_new["text"] = op.patch.text
            if not is_missing(op.patch.alt_text):
                shp_new["alt_text"] = op.patch.alt_text
            shp_next = replace(shp, **shp_new)
            if shloc.where == "body":
                shp_dirty_indices: tuple[int, ...] | None = (
                    (shloc.index,) if isinstance(shloc, TopBlockLocation) else (shloc.bi,)
                )
                shp_in_place = True
            else:
                shp_dirty_indices = None
                shp_in_place = False
            return ApplyResult(
                doc=_replace_located_block(doc, shloc, shp_next),
                dirty_block_indices=shp_dirty_indices,
                in_place=shp_in_place,
                inverse=SetShapePropsOp(
                    block_id=op.block_id, patch=ShapePropsPatch(**shp_old)
                ),
                map_position=_identity,
                dirty_block_ids=(op.block_id,),
            )

        case "setEquation":
            # Container-aware: body / header-footer band / table cell.
            eloc = locate_equation(doc, op.block_id)
            if eloc is None:
                raise OpError(f"equation {op.block_id} not found")
            prev_eq = eloc.block.equation
            eq_next = replace(
                eloc.block, revision=eloc.block.revision + 1, equation=op.equation
            )
            return ApplyResult(
                doc=_replace_located_block(doc, eloc, eq_next),
                inverse=SetEquationOp(block_id=op.block_id, equation=prev_eq),
                map_position=_identity,
                dirty_block_ids=(op.block_id,),
            )

        case "setCustomBlockData":
            # Replace a registered custom block's JSON `data`, bump its revision.
            cloc = _locate_custom(doc, op.block_id)
            if cloc is None:
                raise OpError(f"custom block {op.block_id} not found")
            prev_data = cloc.block.data
            custom_next = replace(cloc.block, revision=cloc.block.revision + 1, data=op.data)
            return ApplyResult(
                doc=_replace_located_block(doc, cloc, custom_next),
                inverse=SetCustomBlockDataOp(block_id=op.block_id, data=prev_data),
                map_position=_identity,
                dirty_block_ids=(op.block_id,),
            )

        case "setEquationAlign":
            ealoc = locate_equation(doc, op.block_id)
            if ealoc is None:
                raise OpError(f"equation {op.block_id} not found")
            prev_align = ealoc.block.align if ealoc.block.align is not None else "center"
            align_next = replace(ealoc.block, revision=ealoc.block.revision + 1, align=op.align)
            return ApplyResult(
                doc=_replace_located_block(doc, ealoc, align_next),
                inverse=SetEquationAlignOp(block_id=op.block_id, align=prev_align),
                map_position=_identity,
                dirty_block_ids=(op.block_id,),
            )

        case "setEquationScale":
            esloc = locate_equation(doc, op.block_id)
            if esloc is None:
                raise OpError(f"equation {op.block_id} not found")
            prev_scale = esloc.block.scale if esloc.block.scale is not None else 1
            # Normalize the default away (like setTableAlign drops "left") so
            # scale 1 is never persisted. The inverse restores the prior scale.
            scale_next = replace(
                esloc.block,
                revision=esloc.block.revision + 1,
                scale=None if op.scale == 1 else op.scale,
            )
            return ApplyResult(
                doc=_replace_located_block(doc, esloc, scale_next),
                inverse=SetEquationScaleOp(block_id=op.block_id, scale=prev_scale),
                map_position=_identity,
                dirty_block_ids=(op.block_id,),
            )

        # -- table column fractions / sizing ---------------------------------
        case "setTableColFractions":
            where, bi, block = _must_table(doc, op.block_id)
            prev_fracs = effective_fractions(block)
            return ApplyResult(
                doc=_replace_table(doc, where, bi, replace(block, col_fractions=op.fractions)),
                inverse=SetTableColFractionsOp(block_id=op.block_id, fractions=prev_fracs),
                map_position=_identity,
                dirty_block_ids=(op.block_id,),
            )

        case "setTableWidthMode":
            where, bi, block = _must_table(doc, op.block_id)
            prev_mode = block.width_mode
            mode = op.mode if (op.mode is not None and op.mode != "fixed") else None
            return ApplyResult(
                doc=_replace_table(doc, where, bi, replace(block, width_mode=mode)),
                inverse=SetWidthModeOp(block_id=op.block_id, mode=prev_mode),
                map_position=_identity,
                dirty_block_ids=(op.block_id,),
            )

        case "setTablePreferredWidth":
            where, bi, block = _must_table(doc, op.block_id)
            prev_width = block.preferred_width
            width = op.width if op.width is not None else None
            return ApplyResult(
                doc=_replace_table(doc, where, bi, replace(block, preferred_width=width)),
                inverse=SetTablePreferredWidthOp(block_id=op.block_id, width=prev_width),
                map_position=_identity,
                dirty_block_ids=(op.block_id,),
            )

        case "setTableAlign":
            where, bi, block = _must_table(doc, op.block_id)
            prev_tbl_align = block.align
            align = (
                op.align if (op.align is not None and op.align != "left") else None
            )
            return ApplyResult(
                doc=_replace_table(doc, where, bi, replace(block, align=align)),
                inverse=SetTableAlignOp(block_id=op.block_id, align=prev_tbl_align),
                map_position=_identity,
                dirty_block_ids=(op.block_id,),
            )

        case "setTableProps":
            # Table-LEVEL props (indent + cascade defaults). Keys present are
            # applied (a value sets, None clears); the inverse captures each
            # touched field's prior value (None = was absent).
            where, bi, block = _must_table(doc, op.block_id)
            tbl_old: dict[str, Any] = {}
            tbl_new: dict[str, Any] = {}
            for key in (
                "indent_px",
                "default_borders",
                "default_shading",
                "default_cell_margin",
            ):
                value = getattr(op.patch, key)
                if is_missing(value):
                    continue
                tbl_old[key] = getattr(block, key)
                tbl_new[key] = None if value is None else value
            return ApplyResult(
                doc=_replace_table(doc, where, bi, replace(block, **tbl_new)),
                inverse=SetTablePropsOp(
                    block_id=op.block_id, patch=TablePropsPatch(**tbl_old)
                ),
                map_position=_identity,
                dirty_block_ids=(op.block_id,),
            )

        # -- table rows --------------------------------------------------------
        case "setTableRow":
            where, bi, block = _must_table(doc, op.table_id)
            if not 0 <= op.row_index < len(block.rows):
                raise OpError("setTableRow: no such row")
            prev_row = block.rows[op.row_index]
            removed_ids = {p.id for cell in prev_row.cells for p in cell.blocks}
            rows = list(block.rows)
            rows[op.row_index] = op.row
            fallback = first_paragraph_in_rows((op.row,))

            def map_set_row(p: DocPosition) -> DocPosition:
                if p.block_id not in removed_ids:
                    return p
                # position survives if its paragraph still exists in the new row
                kept = any(
                    b.id == p.block_id for c in op.row.cells for b in c.blocks
                )
                if kept or fallback is None:
                    return p
                return DocPosition(block_id=fallback.id, offset=0)

            return ApplyResult(
                doc=_replace_table(doc, where, bi, replace(block, rows=tuple(rows))),
                inverse=SetTableRowOp(
                    table_id=op.table_id, row_index=op.row_index, row=prev_row
                ),
                map_position=map_set_row,
                dirty_block_ids=(op.table_id,),
            )

        case "insertTableRow":
            where, bi, block = _must_table(doc, op.table_id)
            rows = list(block.rows)
            rows.insert(op.row_index, op.row)
            return ApplyResult(
                doc=_replace_table(doc, where, bi, replace(block, rows=tuple(rows))),
                inverse=RemoveTableRowOp(table_id=op.table_id, row_index=op.row_index),
                map_position=_identity,
                dirty_block_ids=(op.table_id,),
            )

        case "removeTableRow":
            where, bi, block = _must_table(doc, op.table_id)
            if not 0 <= op.row_index < len(block.rows):
                raise OpError("removeTableRow: no such row")
            removed_row = block.rows[op.row_index]
            rows = list(block.rows)
            del rows[op.row_index]
            removed_ids = {p.id for cell in removed_row.cells for p in cell.blocks}
            fallback_index = min(op.row_index, len(rows) - 1)
            fallback_row = rows[fallback_index] if fallback_index >= 0 else None
            fallback = (
                first_paragraph_in_rows((fallback_row,)) if fallback_row is not None else None
            )

            def map_remove_row(p: DocPosition) -> DocPosition:
                if p.block_id in removed_ids and fallback is not None:
                    return DocPosition(block_id=fallback.id, offset=0)
                return p

            return ApplyResult(
                doc=_replace_table(doc, where, bi, replace(block, rows=tuple(rows))),
                inverse=InsertTableRowOp(
                    table_id=op.table_id, row_index=op.row_index, row=removed_row
                ),
                map_position=map_remove_row,
                dirty_block_ids=(op.table_id,),
            )

        case "setRowHeight":
            # Interactive row-drag height (w:trHeight). Mirrors the column op:
            # replace a single row's props.height, invert to the prior height.
            where, bi, block = _must_table(doc, op.table_id)
            if not 0 <= op.row_index < len(block.rows):
                raise OpError("setRowHeight: no such row")
            row = block.rows[op.row_index]
            prev_height = row.props.height if row.props is not None else None
            props = replace(row.props) if row.props is not None else RowProps()
            props = replace(props, height=op.height)
            has_props = (
                props.height is not None
                or props.cant_split is not None
                or props.repeat_header is not None
            )
            next_row = replace(row, props=props if has_props else None)
            rows = list(block.rows)
            rows[op.row_index] = next_row
            return ApplyResult(
                doc=_replace_table(doc, where, bi, replace(block, rows=tuple(rows))),
                inverse=SetRowHeightOp(
                    table_id=op.table_id, row_index=op.row_index, height=prev_height
                ),
                map_position=_identity,
                dirty_block_ids=(op.table_id,),
            )

        # -- list definitions ---------------------------------------------------
        case "setListDefinition":
            prev_def = (doc.lists or {}).get(op.list_id)
            lists = dict(doc.lists or {})
            if op.def_ is not None:
                lists[op.list_id] = op.def_
            else:
                lists.pop(op.list_id, None)
            return ApplyResult(
                doc=replace(doc, lists=lists),
                inverse=SetListDefinitionOp(list_id=op.list_id, def_=prev_def),
                map_position=_identity,
                # Indents come from the definition → every paragraph in the list
                # must re-measure; their (revision,width) line-cache keys change.
                dirty_block_ids=(),
            )

        # -- table structure -----------------------------------------------------
        case "setTableStructure":
            where, bi, block = _must_table(doc, op.table_id)
            old_ids = {
                p.id for r in block.rows for c in r.cells for p in c.blocks
            }
            fallback = first_paragraph_in_rows(op.rows)
            next_block = replace(
                block,
                rows=op.rows,
                col_fractions=op.col_fractions if op.col_fractions is not None else None,
            )
            struct_inv = SetTableStructureOp(
                table_id=op.table_id,
                rows=block.rows,
                col_fractions=block.col_fractions,
            )

            def map_structure(p: DocPosition) -> DocPosition:
                if p.block_id not in old_ids:
                    return p
                kept = any(
                    b.id == p.block_id
                    for r in op.rows
                    for c in r.cells
                    for b in c.blocks
                )
                if kept or fallback is None:
                    return p
                return DocPosition(block_id=fallback.id, offset=0)

            return ApplyResult(
                doc=_replace_table(doc, where, bi, next_block),
                inverse=struct_inv,
                map_position=map_structure,
                dirty_block_ids=(op.table_id,),
            )

        case "insertTableColumn":
            where, bi, block = _must_table(doc, op.table_id)
            snapshot = SetTableStructureOp(
                table_id=op.table_id,
                rows=block.rows,
                col_fractions=block.col_fractions,
            )
            # Span-aware: a merged cell covering the insertion point grows by one
            # column instead of having a new cell slotted into its middle.
            ins_rows: list[TableRow] = []
            for ri, row in enumerate(block.rows):
                ins_cells: list[TableCell] = []
                col = 0
                inserted = False
                for cell in row.cells:
                    span = cell.col_span if cell.col_span is not None else 1
                    if not inserted and op.col_index > col and op.col_index < col + span:
                        ins_cells.append(replace(cell, col_span=span + 1))
                        inserted = True
                    elif not inserted and op.col_index == col:
                        fresh = op.cells[ri] if ri < len(op.cells) else None
                        if fresh is not None:
                            ins_cells.append(fresh)
                        ins_cells.append(cell)
                        inserted = True
                    else:
                        ins_cells.append(cell)
                    col += span
                if not inserted:
                    fresh = op.cells[ri] if ri < len(op.cells) else None
                    if fresh is not None:
                        ins_cells.append(fresh)  # append at the right edge
                # Keep the rebuilt row's properties (height, cantSplit, repeated
                # header, tracked changes, tblPrEx): the column only re-arranges
                # cells, so a fresh TableRow must carry them over.
                ins_rows.append(TableRow(cells=tuple(ins_cells), props=row.props))
            fractions = op.fractions
            if fractions is None:
                prev_fracs = effective_fractions(block)
                fresh_w = 1.0 / (len(prev_fracs) + 1)
                new_fracs = [f * (1 - fresh_w) for f in prev_fracs]
                new_fracs.insert(op.col_index, fresh_w)
                fractions = tuple(new_fracs)
            next_block = replace(block, rows=tuple(ins_rows), col_fractions=fractions)
            return ApplyResult(
                doc=_replace_table(doc, where, bi, next_block),
                inverse=snapshot,
                map_position=_identity,
                dirty_block_ids=(op.table_id,),
            )

        # -- stylesheet / table stylesheet ---------------------------------------
        case "setStylesheet":
            prev_sheet = (
                doc.stylesheet
                if doc.stylesheet is not None
                else Stylesheet(styles=(), default_style_id="Normal")
            )
            return ApplyResult(
                doc=replace(doc, stylesheet=op.stylesheet),
                inverse=SetStylesheetOp(stylesheet=prev_sheet),
                map_position=_identity,
                # restyling paragraphs happens via setRuns/setParaStyle ops
                dirty_block_ids=(),
            )

        case "setTableStyleSheet":
            prev_tsheet = doc.table_styles if doc.table_styles is not None else {}
            return ApplyResult(
                doc=replace(doc, table_styles=op.table_styles),
                inverse=SetTableStyleSheetOp(table_styles=prev_tsheet),
                map_position=_identity,
                # re-baking cells happens via the table-replace ops
                dirty_block_ids=(),
            )

        case "setTableStyleRef":
            where, bi, block = _must_table(doc, op.table_id)
            old_style_id = block.style_id
            old_cond = block.cond_overrides
            style_id = None if op.style_id is None else op.style_id
            kwargs: dict[str, Any] = {"style_id": style_id}
            if not is_missing(op.cond_overrides):
                kwargs["cond_overrides"] = op.cond_overrides
            return ApplyResult(
                doc=_replace_table(doc, where, bi, replace(block, **kwargs)),
                inverse=SetTableStyleRefOp(
                    table_id=op.table_id,
                    style_id=old_style_id,
                    cond_overrides=old_cond,
                ),
                map_position=_identity,
                dirty_block_ids=(op.table_id,),
            )

        # -- section props / bands ------------------------------------------------
        case "setSectionProps":
            s = doc.section
            prev_geom = SectionGeometry(
                page_width_px=s.page_width_px,
                page_height_px=s.page_height_px,
                margin_px=s.margin_px,
                columns=s.columns,
                page_number_start=s.page_number_start,
                header_distance_px=s.header_distance_px,
                footer_distance_px=s.footer_distance_px,
                page_color_hex=s.page_color_hex,
                page_borders=s.page_borders,
                break_type=s.break_type,
                line_numbering=s.line_numbering,
                gutter_px=s.gutter_px,
                valign=s.valign,
            )
            g = op.geometry
            next_section = replace(
                s,
                page_width_px=g.page_width_px,
                page_height_px=g.page_height_px,
                margin_px=g.margin_px,
                columns=g.columns,
                page_number_start=g.page_number_start,
                header_distance_px=g.header_distance_px,
                footer_distance_px=g.footer_distance_px,
                page_color_hex=g.page_color_hex,
                page_borders=g.page_borders,
                break_type=g.break_type,
                line_numbering=g.line_numbering,
                gutter_px=g.gutter_px,
                valign=g.valign,
            )
            return ApplyResult(
                doc=replace(doc, section=next_section),
                inverse=SetSectionPropsOp(geometry=prev_geom),
                map_position=_identity,
                # geometry change → full re-walk; line caches keyed by width
                dirty_block_ids=(),
            )

        case "setSectionBand":
            attr = band_attr(op.band)
            prev_blocks = getattr(doc.section, attr)
            band_kwargs: dict[str, Any] = {attr: op.blocks}
            section = replace(doc.section, **band_kwargs)
            removed_ids = {
                b.id for b in (prev_blocks or ()) if isinstance(b, Paragraph)
            }
            fallback = next(
                (b for b in doc.blocks if isinstance(b, Paragraph)), None
            )

            def map_band(p: DocPosition) -> DocPosition:
                if p.block_id not in removed_ids:
                    return p
                kept = any(b.id == p.block_id for b in (op.blocks or ()))
                if kept or fallback is None:
                    return p
                return DocPosition(block_id=fallback.id, offset=0)

            return ApplyResult(
                doc=replace(doc, section=section),
                inverse=SetSectionBandOp(band=op.band, blocks=prev_blocks),
                map_position=map_band,
                dirty_block_ids=(),
            )

        # -- footnotes / endnotes / inline records ---------------------------------
        case "setFootnote":
            notes = dict(doc.footnotes or {})
            prev_fn = notes.get(op.note_id)
            if op.paras is not None:
                notes[op.note_id] = op.paras
            else:
                notes.pop(op.note_id, None)
            removed_ids = {p.id for p in (prev_fn or ())}
            fallback = next(
                (b for b in doc.blocks if isinstance(b, Paragraph)), None
            )

            def map_footnote(p: DocPosition) -> DocPosition:
                if p.block_id not in removed_ids:
                    return p
                kept = any(b.id == p.block_id for b in (op.paras or ()))
                if kept or fallback is None:
                    return p
                return DocPosition(block_id=fallback.id, offset=0)

            return ApplyResult(
                doc=replace(doc, footnotes=notes),
                inverse=SetFootnoteOp(note_id=op.note_id, paras=prev_fn),
                map_position=map_footnote,
                dirty_block_ids=(),
            )

        case "setEndnote":
            notes = dict(doc.endnotes or {})
            prev_en = notes.get(op.note_id)
            if op.paras is not None:
                notes[op.note_id] = op.paras
            else:
                notes.pop(op.note_id, None)
            removed_ids = {p.id for p in (prev_en or ())}
            fallback = next(
                (b for b in doc.blocks if isinstance(b, Paragraph)), None
            )

            def map_endnote(p: DocPosition) -> DocPosition:
                if p.block_id not in removed_ids:
                    return p
                kept = any(b.id == p.block_id for b in (op.paras or ()))
                if kept or fallback is None:
                    return p
                return DocPosition(block_id=fallback.id, offset=0)

            return ApplyResult(
                doc=replace(doc, endnotes=notes),
                inverse=SetEndnoteOp(note_id=op.note_id, paras=prev_en),
                map_position=map_endnote,
                dirty_block_ids=(),
            )

        case "setSdtProps":
            sdts = dict(doc.sdts or {})
            prev_props = sdts.get(op.id)
            if op.props is not None:
                sdts[op.id] = op.props
            else:
                sdts.pop(op.id, None)
            return ApplyResult(
                doc=replace(doc, sdts=sdts),
                inverse=SetSdtPropsOp(id=op.id, props=prev_props),
                map_position=_identity,
                # run markers change via setRuns ops
                dirty_block_ids=(),
            )

        case "setField":
            fields = dict(doc.fields or {})
            prev_field = fields.get(op.id)
            if op.def_ is not None:
                fields[op.id] = op.def_
            else:
                fields.pop(op.id, None)
            return ApplyResult(
                doc=replace(doc, fields=fields),
                inverse=SetFieldOp(id=op.id, def_=prev_field),
                map_position=_identity,
                # run/block field_id markers change via setRuns/insert ops
                dirty_block_ids=(),
            )

        case "setTocInstruction":
            prev_toc = doc.toc_instruction
            return ApplyResult(
                doc=replace(doc, toc_instruction=op.instruction),
                inverse=SetTocInstructionOp(instruction=prev_toc),
                map_position=_identity,
                # entries are regenerated via insert/removeBlock ops in the same tx
                dirty_block_ids=(),
            )

        case "setBookmark":
            bookmarks = dict(doc.bookmarks or {})
            prev_bm = bookmarks.get(op.name)
            if op.range is not None:
                bookmarks[op.name] = op.range
            else:
                bookmarks.pop(op.name, None)
            return ApplyResult(
                doc=replace(doc, bookmarks=bookmarks),
                inverse=SetBookmarkOp(name=op.name, range=prev_bm),
                map_position=_identity,
                dirty_block_ids=(),
            )

        # -- whole-document replace ----------------------------------------------
        case "setDocument":
            # A coarse, whole-document replace - the inverse is the prior document,
            # so it undoes/redoes as one step. Treated as LWW by transform; positions
            # can't be mapped across a wholesale swap (identity), and layout must
            # fully re-derive (no dirty subset).
            return ApplyResult(
                doc=op.doc,
                inverse=SetDocumentOp(doc=doc),
                map_position=_identity,
                dirty_block_ids=(),
            )

        # table columns
        case "removeTableColumn":
            where, bi, block = _must_table(doc, op.table_id)
            snapshot = SetTableStructureOp(
                table_id=op.table_id,
                rows=block.rows,
                col_fractions=block.col_fractions,
            )
            old_fractions = effective_fractions(block)
            drop_ids: set[str] = set()
            # Span-aware: a merged cell covering the removed column shrinks; an
            # unmerged cell at that column is dropped.
            rem_rows: list[TableRow] = []
            for row in block.rows:
                rem_cells: list[TableCell] = []
                col = 0
                for cell in row.cells:
                    span = cell.col_span if cell.col_span is not None else 1
                    if op.col_index >= col and op.col_index < col + span:
                        if span > 1:
                            new_span = span - 1
                            rem_cells.append(
                                replace(cell, col_span=new_span if new_span > 1 else None)
                            )
                        else:
                            drop_ids.update(p.id for p in cell.blocks)
                    else:
                        rem_cells.append(cell)
                    col += span
                # Same rule as insert: the column re-arranges cells, the row's
                # properties survive the rebuild.
                rem_rows.append(TableRow(cells=tuple(rem_cells), props=row.props))
            rest = [f for i, f in enumerate(old_fractions) if i != op.col_index]
            total = sum(rest) or 1
            fractions = tuple(f / total for f in rest)
            fallback = first_paragraph_in_rows(tuple(rem_rows))

            def map_remove_col(p: DocPosition) -> DocPosition:
                if p.block_id in drop_ids and fallback is not None:
                    return DocPosition(block_id=fallback.id, offset=0)
                return p

            next_block = replace(block, rows=tuple(rem_rows), col_fractions=fractions)
            return ApplyResult(
                doc=_replace_table(doc, where, bi, next_block),
                inverse=snapshot,
                map_position=map_remove_col,
                dirty_block_ids=(op.table_id,),
            )
