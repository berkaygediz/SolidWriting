# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
r"""Two entry shapes share this implementation."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, fields, replace
from typing import TYPE_CHECKING, Any, Literal

from solidwriting.formats.builder.table_styles import TableStylePreset
from solidwriting.model.document import (
    Block,
    CellBorders,
    CellMargin,
    CellPreferredWidth,
    Paragraph,
    RowHeight,
    RowProps,
    TableBlock,
    TableBorders,
    TableCell,
    TableCondOverrides,
    TableRow,
)
from solidwriting.model.table_grid import build_table_grid
from solidwriting.model.table_styles import (
    DEFAULT_TBL_LOOK,
    TableContentDefaults,
    TableStyle,
    bake_table_style_rows,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from solidwriting.formats.builder.block_factory import BuilderContext

__all__ = [
    "CellContent",
    "CellOptions",
    "CellSpec",
    "RowBuilder",
    "RowOptions",
    "TableBuilder",
    "TableOptions",
]

ParaAlign = Literal["left", "center", "right", "justify"]
CellVAlign = Literal["top", "center", "bottom"]
CellTextDirection = Literal["lrTb", "tbRl", "btLr", "lrTbV", "tbRlV", "tbLrV"]
HeightRule = Literal["atLeast", "exact"]
WidthMode = Literal["fixed", "autofitContents", "autofitWindow"]


@dataclass(frozen=True, slots=True)
class CellSpec:

    text: str = ""
    # Columns this cell covers (grid column span).
    col_span: int | None = None
    # Rows this cell covers - spanned-into rows simply omit the cell.
    row_span: int | None = None
    shading: str | None = None
    # Explicit clear (OOXML w:shd clear, ). Ignored if `shading` is set.
    shading_cleared: bool | None = None
    # Per-edge borders; absent = the renderer's default light grid.
    borders: CellBorders | None = None
    # Inner padding override, px per side.
    margin: CellMargin | None = None
    # Char formatting for the cell's text.
    style: Mapping[str, Any] | None = None
    align: ParaAlign | None = None
    # Preferred cell width (w:tcW): absolute px or a percent of table width.
    preferred_width: CellPreferredWidth | None = None
    # Vertical alignment of the cell's content (w:vAlign). Absent = "top".
    v_align: CellVAlign | None = None
    # Text flow direction inside the cell (w:textDirection). Absent = "lrTb".
    text_direction: CellTextDirection | None = None
    # Suppress content wrapping (w:noWrap). Absent = wrap.
    no_wrap: bool | None = None
    # Fit text to the cell width by tracking (w:tcFitText). Absent = off.
    fit_text: bool | None = None
    # Ignore the end-of-cell mark for row-height (w:hideMark). Absent = off.
    hide_mark: bool | None = None


CellOptions = CellSpec

CellContent = str | CellSpec


@dataclass(frozen=True, slots=True)
class RowOptions:

    # Fixed/minimum row height in px (w:trHeight). Pair with `height_rule`.
    height: float | None = None
    # How `height` is enforced: "atLeast" (min, grows - default) or "exact".
    height_rule: HeightRule | None = None
    # Keep the whole row on one page (w:cantSplit).
    cant_split: bool | None = None
    # Repeat this row as a header at each page break (w:tblHeader).
    header: bool | None = None


def _row_props_from(opts: RowOptions | None) -> RowProps | None:
    if opts is None:
        return None
    height = None
    if opts.height is not None and opts.height > 0:
        height = RowHeight(value=opts.height, rule=opts.height_rule or "atLeast")
    cant_split = True if opts.cant_split else None
    repeat_header = True if opts.header else None
    if height is None and cant_split is None and repeat_header is None:
        return None
    return RowProps(height=height, cant_split=cant_split, repeat_header=repeat_header)


@dataclass(frozen=True, slots=True)
class TableOptions:

    # Column widths as fractions of the content width (normalized to sum 1).
    col_fractions: Sequence[float] | None = None
    # Bold every run in the first row.
    header_row: bool | None = None
    # Apply a registered builder-only table-style preset. Mutually exclusive with
    # `style_id` - if both are given, `style_id` wins (with a warning).
    style: str | None = None
    # Reference a REAL table style registered via DocumentBuilder.table_style() and
    # BAKE its effective per-cell formatting onto the cells (so it renders) while
    # keeping the style_id reference for docx round-trip.
    style_id: str | None = None
    # Which conditional bands of the referenced `style_id` are active (w:tblLook).
    cond_overrides: TableCondOverrides | None = None
    # Column sizing strategy (w:tblLayout).
    width_mode: WidthMode | None = None
    # Table-level default borders (OOXML w:tblPr/w:tblBorders), interior edges too.
    borders: TableBorders | None = None
    # Table-level default shading fill (w:tblPr/w:shd).
    shading: str | None = None
    # Table-level default cell margins (w:tblPr/w:tblCellMar).
    cell_margin: CellMargin | None = None
    # Table indent from the leading content edge (w:tblPr/w:tblInd), in px.
    indent: float | None = None
    # Render the table's columns right-to-left (w:tblPr/w:bidiVisual).
    bidi_visual: bool | None = None
    # Floating-table overlap behavior (w:tblPr/w:tblOverlap).
    overlap: Literal["never", "overlap"] | None = None
    # Table caption / title (w:tblPr/w:tblCaption) - accessibility metadata.
    caption: str | None = None
    # Table description / alt text (w:tblPr/w:tblDescription) - accessibility metadata.
    description: str | None = None


CELL_PARA: dict[str, Any] = {"space_after_px": 0.0, "line_height": 1.35}


def _merge_spec(base: CellSpec, over: CellSpec | None) -> CellSpec:
    """
    A Python dataclass has every field present, so "absent" is ``None``: only the
    ``over`` fields the author actually set override ``base``.
    """
    if over is None:
        return base
    return replace(
        base,
        **{
            f.name: getattr(over, f.name)
            for f in fields(over)
            if getattr(over, f.name) is not None
        },
    )


def _apply_preset(
    rows: Sequence[TableRow], preset: TableStylePreset | None, header_row: bool
) -> list[TableRow]:
    out: list[TableRow] = []
    for ri, row in enumerate(rows):
        is_header = header_row and ri == 0
        cells: list[TableCell] = []
        for cell in row.cells:
            blocks = cell.blocks
            shading = cell.shading
            borders = cell.borders
            if is_header:
                char_patch: dict[str, Any] = {"bold": True}
                if preset is not None and preset.header_char is not None:
                    char_patch.update(preset.header_char)
                blocks = _apply_char_patch(blocks, char_patch)
            if cell.shading is None and not cell.shading_cleared:
                if is_header:
                    shading = preset.header_shading if preset is not None else None
                else:
                    shading = (
                        preset.stripe_shading
                        if (ri % 2 == 1 and preset is not None)
                        else None
                    )
                    if shading is None and preset is not None:
                        shading = preset.shading
            if borders is None and preset is not None and preset.borders is not None:
                borders = preset.borders
            cells.append(replace(cell, blocks=blocks, shading=shading, borders=borders))
        out.append(replace(row, cells=tuple(cells)))
    return out


class TableBuilder:

    __slots__ = ("_ctx", "_opts", "_rows", "_fractions")

    def __init__(self, ctx: BuilderContext, opts: TableOptions | None = None) -> None:
        self._ctx = ctx
        self._opts = opts if opts is not None else TableOptions()
        self._rows: list[TableRow] = []
        self._fractions: list[float] | None = (
            list(self._opts.col_fractions) if self._opts.col_fractions else None
        )

    def row(
        self,
        arg: Sequence[CellContent] | Callable[[Any], None],
        row_opts: RowOptions | None = None,
    ) -> TableBuilder:
        builder = RowBuilder(self._ctx)
        if callable(arg):
            arg(builder)
        else:
            for cell_content in arg:
                builder.cell(cell_content)
        props = _row_props_from(row_opts)
        self._rows.append(TableRow(cells=tuple(builder.cells), props=props))
        return self

    def rows(self, data: Sequence[Sequence[CellContent]]) -> TableBuilder:
        for row_data in data:
            self.row(row_data)
        return self

    def col_fractions(self, fractions: Sequence[float]) -> TableBuilder:
        self._fractions = list(fractions)
        return self

    def to_block(self) -> TableBlock:
        if len(self._rows) == 0:
            self._ctx.warn(
                "table-empty",
                "A table was built with no rows - a single empty cell was inserted.",
            )
            self.row([""])
        opts = self._opts
        # `style` (builder preset) and `styleId` (real table style) are mutually
        # exclusive - a real style reference takes precedence; the preset is ignored.
        if opts.style is not None and opts.style_id is not None:
            self._ctx.warn(
                "table-style-conflict",
                "Both `style` (preset) and `styleId` (real table style) "
                "were passed to .table() - `styleId` wins; the preset was ignored.",
            )
        preset: TableStylePreset | None = (
            self._ctx.table_style(opts.style)
            if opts.style_id is None and opts.style is not None
            else None
        )
        if opts.header_row is not None:
            header_row = opts.header_row
        else:
            header_row = bool(preset.header_row) if preset is not None else False
        rows = _apply_preset(self._rows, preset, header_row)
        table = TableBlock(id=self._ctx.ids.next(), revision=0, rows=tuple(rows))
        if self._fractions:
            total = sum(self._fractions)
            if total > 0:
                object.__setattr__(
                    table, "col_fractions", tuple(f / total for f in self._fractions)
                )
        if opts.width_mode is not None and opts.width_mode != "fixed":
            object.__setattr__(table, "width_mode", opts.width_mode)
        # A REAL table-style reference: bake the style's effective per-cell
        # formatting onto the cells and keep the style_id + active bands.
        if opts.style_id is not None:
            self._apply_table_style_ref(table, opts.style_id, opts.cond_overrides)
        self._apply_table_defaults(table)
        # Minor & advanced table props.
        if opts.indent is not None and opts.indent != 0:
            object.__setattr__(table, "indent_px", opts.indent)
        if opts.bidi_visual:
            object.__setattr__(table, "bidi_visual", True)
        if opts.overlap is not None:
            object.__setattr__(table, "overlap", opts.overlap)
        if opts.caption is not None:
            object.__setattr__(table, "caption", opts.caption)
        if opts.description is not None:
            object.__setattr__(table, "description", opts.description)
        return table

    def _apply_table_style_ref(
        self, table: TableBlock, style_id: str, overrides: TableCondOverrides | None
    ) -> None:
        look = overrides if overrides is not None else DEFAULT_TBL_LOOK
        styles: dict[str, TableStyle] = self._ctx.doc.table_styles or {}
        style = styles.get(style_id)
        object.__setattr__(table, "style_id", style_id)
        object.__setattr__(table, "cond_overrides", look)
        if style is None:
            self._ctx.warn(
                f"table-style-ref-missing:{style_id}",
                f'Table style "{style_id}" is not registered '
                "(DocumentBuilder.tableStyle) - the reference was set "
                "but no formatting was baked.",
            )
            return
        # Pass the builder's defaults so the band's char/para also render headlessly
        # (e.g. a header band's bold/white text) - applied only where a cell property
        # was not explicitly set, so an author's explicit CellSpec.style is preserved.
        object.__setattr__(
            table,
            "rows",
            bake_table_style_rows(
                table,
                style,
                styles,
                look,
                TableContentDefaults(
                    char=self._ctx.char_default,
                    para=self._ctx.para_default,
                    explicit_char=self._ctx.explicit_char_keys,
                    explicit_para=self._ctx.explicit_para_keys,
                ),
            ),
        )

    def _apply_table_defaults(self, table: TableBlock) -> None:
        borders = self._opts.borders
        shading = self._opts.shading
        cell_margin = self._opts.cell_margin
        if borders is not None:
            object.__setattr__(table, "default_borders", borders)
        if shading is not None:
            object.__setattr__(table, "default_shading", shading)
        if cell_margin is not None:
            object.__setattr__(table, "default_cell_margin", cell_margin)
        if borders is None and shading is None and cell_margin is None:
            return
        # Cascade shading + cell-margin onto cells that didn't set their own - the
        # layout engine reads concrete per-cell props, so this makes the table-wide
        # defaults render headlessly while explicit per-cell values still win.
        rows: list[TableRow] = []
        for row in table.rows:
            cells: list[TableCell] = []
            for cell in row.cells:
                updates: dict[str, Any] = {}
                if (
                    shading is not None
                    and cell.shading is None
                    and not cell.shading_cleared
                ):
                    updates["shading"] = shading
                if cell_margin is not None and cell.margin is None:
                    updates["margin"] = cell_margin
                cells.append(replace(cell, **updates) if updates else cell)
            rows.append(replace(row, cells=tuple(cells)))
        object.__setattr__(table, "rows", tuple(rows))
        if borders is not None:
            self._cascade_borders_onto_cells(table, borders)

    def _cascade_borders_onto_cells(self, table: TableBlock, b: TableBorders) -> None:
        rows = table.rows
        width = build_table_grid(table).cols
        last_row = len(rows) - 1
        occupied: list[list[bool]] = [[False] * width for _ in rows]

        def ensure_row(ri: int) -> None:
            while len(occupied) <= ri:
                occupied.append([False] * width)

        resolved_rows: list[TableRow] = []
        for ri, row in enumerate(rows):
            col = 0
            cells: list[TableCell] = []
            for cell in row.cells:
                while col < width and occupied[ri][col]:
                    col += 1
                if col >= width:
                    cells.append(cell)
                    continue
                cs = max(1, cell.col_span or 1)
                rs = max(1, cell.row_span or 1)
                start_col = col
                end_col = min(width - 1, col + cs - 1)
                end_row = ri + rs - 1
                for r in range(ri, end_row + 1):
                    ensure_row(r)
                    for c in range(start_col, end_col + 1):
                        occupied[r][c] = True
                if cell.borders is None:
                    top = b.top if ri == 0 else b.inside_h
                    bottom = b.bottom if end_row >= last_row else b.inside_h
                    left = b.left if start_col == 0 else b.inside_v
                    right = b.right if end_col == width - 1 else b.inside_v
                    if any(edge is not None for edge in (top, right, bottom, left)):
                        cells.append(
                            replace(
                                cell,
                                borders=CellBorders(
                                    top=top, right=right, bottom=bottom, left=left
                                ),
                            )
                        )
                    else:
                        cells.append(cell)
                else:
                    cells.append(cell)
                col = end_col + 1
            resolved_rows.append(replace(row, cells=tuple(cells)))
        object.__setattr__(table, "rows", tuple(resolved_rows))


class RowBuilder:

    __slots__ = ("_ctx", "_cells")

    def __init__(self, ctx: BuilderContext) -> None:
        self._ctx = ctx
        self._cells: list[TableCell] = []

    @property
    def cells(self) -> list[TableCell]:
        return self._cells

    def cell(
        self,
        content: CellContent | Callable[[Any], None],
        opts: CellOptions | None = None,
    ) -> RowBuilder:
        blocks: list[Block] = []
        if callable(content):
            from solidwriting.formats.builder.story_builder import StoryBuilder

            content(StoryBuilder(self._ctx, blocks))
            spec = opts if opts is not None else CellSpec()
        else:
            if isinstance(content, str):
                spec = replace(opts, text=content) if opts is not None else CellSpec(text=content)
            else:
                spec = _merge_spec(content, opts)
            para_patch: dict[str, Any] = dict(CELL_PARA)
            if spec.align is not None:
                para_patch["align"] = spec.align
            run = self._ctx.run(spec.text or "", spec.style)
            para = self._ctx.paragraph([run], para_patch)
            # ctx.run records the author-supplied CharStyle keys (spec.style) on the
            # run as provenance; the para `align` has no factory hook, so only the
            # author-set `align` is tracked here (CELL_PARA keeps value-equality).
            if spec.align is not None:
                self._ctx.explicit_para_keys.set(para, {"align"})
            blocks.append(para)
        # A cell needs at least one paragraph - it is the editor's caret target.
        if len(blocks) == 0:
            blocks.append(self._ctx.paragraph([], CELL_PARA))
        updates: dict[str, Any] = {}
        if spec.col_span is not None and spec.col_span > 1:
            updates["col_span"] = spec.col_span
        if spec.row_span is not None and spec.row_span > 1:
            updates["row_span"] = spec.row_span
        if spec.shading is not None:
            updates["shading"] = spec.shading
        elif spec.shading_cleared:  # explicit "No Color"
            updates["shading_cleared"] = True
        if spec.borders is not None:
            updates["borders"] = spec.borders
        if spec.margin is not None:
            updates["margin"] = spec.margin
        if spec.preferred_width is not None:
            updates["preferred_width"] = spec.preferred_width
        if spec.v_align is not None and spec.v_align != "top":
            updates["v_align"] = spec.v_align
        if spec.text_direction is not None and spec.text_direction != "lrTb":
            updates["text_direction"] = spec.text_direction
        if spec.no_wrap:
            updates["no_wrap"] = True
        if spec.fit_text:
            updates["fit_text"] = True
        if spec.hide_mark:
            updates["hide_mark"] = True
        self._cells.append(
            TableCell(id=self._ctx.ids.next(), blocks=tuple(blocks), **updates)
        )
        return self


def _apply_char_patch(blocks: Sequence[Block], patch: Mapping[str, Any]) -> tuple[Block, ...]:
    for block in blocks:
        if isinstance(block, Paragraph):
            for run in block.runs:
                for key, value in patch.items():
                    object.__setattr__(run.style, key, value)
    return tuple(blocks)
