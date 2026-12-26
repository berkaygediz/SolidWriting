# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Map DOCX IR tables, rows, cells, and table-style cascades onto model tables."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from solidwriting.formats.docx._model_mapping.converters import (
    PlacedCell,
    first_defined_shd,
)
from solidwriting.formats.docx._model_mapping.defaults import (
    WORD_CELL_MARGIN_TWIPS,
    LinkResolver,
    _preferred_width,
)
from solidwriting.formats.docx._model_mapping.list_mapping import column_fractions
from solidwriting.formats.docx._model_mapping.mapper_base import _MapperBase
from solidwriting.formats.docx._model_mapping.stylesheet_builders import (
    _COND_BORDER_PRIORITY,
)
from solidwriting.formats.docx.borders import (
    BorderSources,
    CellPosition,
    merge_borders,
    resolve_cell_borders,
    table_borders_from_ir,
)
from solidwriting.formats.docx.media import MediaStore
from solidwriting.formats.docx.styles import ResolvedTableStyle, TblCondDef
from solidwriting.formats.docx.types import (
    IRBorders,
    IRParaProps,
    IRPreferredWidthPct,
    IRTable,
    IRTableCell,
)
from solidwriting.formats.docx.units import (
    TwipsBox,
    margin_twips_to_px,
    round2,
    twips_to_px,
)
from solidwriting.model.document import (
    Block,
    CellMargin,
    CellPreferredWidth,
    Paragraph,
    RowHeight,
    RowProps,
    Run,
    TableBlock,
    TableBorders,
    TableCell,
    TableCondOverrides,
    TableFloat,
    TablePreferredWidth,
    TableRow,
)
from solidwriting.model.missing import MISSING, MissingType
from solidwriting.model.table_styles import (
    TableCond,
    TableCondProps,
    active_cond_types,
    cell_cond_flags,
    effective_cell_props,
    resolve_table_style,
)


class _TablesMixin(_MapperBase):
    """Table cell/row placement, merge spans, borders, and conditional styles."""

    # --- tables ----------------------------------------------------------------

    def _style_cell(
        self,
        p: PlacedCell,
        ir: IRTable,
        styled: ResolvedTableStyle,
        has_border_info: bool,
        width: int,
        row_count: int,
        cond_shd: MissingType | str | None = MISSING,
        cond_borders: IRBorders | None = None,
    ) -> None:
        """
        Collapse the OOXML border/shading cascade onto one placed cell. Borders
        are set only when the table carries border info at SOME layer (style,
        table, or any cell) - otherwise left absent so the renderer draws its
        default grid. `cond_borders` is this cell's raw w:tblStylePr band
        (firstRow/...); OOXML resolves it above the table's own borders, and
        only the IR layer keeps an explicit w:val="nil" cancel.
        """
        row_span = p.cell.row_span if p.cell.row_span is not None else 1
        pos = CellPosition(
            top=p.start_row == 0,
            bottom=p.start_row + row_span - 1 == row_count - 1,
            left=p.start_col == 0,
            right=p.start_col + p.col_span - 1 == width - 1,
        )
        # Cell over table over style-COND over style base - but tri-state:
        # the most specific layer that DEFINES shading wins, and an
        # explicit clear (None) at that layer suppresses the inherited fill
        # instead of falling through. `cond_shd` is the style's conditional
        # firstRow/band fill for THIS cell (OOXML: conditional beats the style's
        # whole-table fill; direct cell/table still beat both). `styled.shd` is
        # None when the style declares no fill.
        cell_shd = p.ir.shd if p.ir is not None else MISSING
        table_shd = ir.shd
        style_shd = MISSING if styled.shd is None else styled.shd
        shd = first_defined_shd(cell_shd, table_shd, cond_shd, style_shd)
        if shd is None:
            object.__setattr__(p.cell, "shading_cleared", True)
        elif shd:
            object.__setattr__(p.cell, "shading", shd)
        if has_border_info:
            # Cell over row over table over table-style: the row's w:tblPrEx
            # exceptions beat the table's own
            # borders for every cell of that row.
            r_props = ir.rows[p.start_row].props if p.start_row < len(ir.rows) else None
            src = BorderSources(
                cell=p.ir.borders if p.ir is not None else None,
                row=r_props.row_borders if r_props is not None else None,
                cond=cond_borders,
                table=ir.borders,
                style=styled.borders,
            )
            object.__setattr__(p.cell, "borders", resolve_cell_borders(src, pos))

    def _apply_cond_text_props(
        self,
        p: PlacedCell,
        table_style_id: str | None,
        eff_cond: TableCondProps,
    ) -> None:
        """Apply conditional table-style char/para overrides onto unstyled cell text."""
        char_patch = eff_cond.char
        para_patch = eff_cond.para
        if not char_patch and not para_patch:
            return
        default_char = self._mark_char_for(None, None)
        default_para, _ = self._para_style_for(IRParaProps(), True, table_style_id)
        # Collect explicit per-paragraph/per-run overrides from the raw IR cell
        # when present so an explicit value that happens to equal the default
        # (e.g. w:b w:val="0") is never overwritten by the band style.
        ir_paras = (
            [b for b in p.ir.blocks if b.kind == "paragraph"]
            if p.ir is not None
            else []
        )
        para_idx = 0
        new_blocks: list[Block] = []
        changed = False
        for blk in p.cell.blocks:
            if not isinstance(blk, Paragraph):
                new_blocks.append(blk)
                continue
            ir_para = ir_paras[para_idx] if para_idx < len(ir_paras) else None
            para_idx += 1
            new_style = blk.style
            if para_patch:
                # Per ECMA-376 §17.7.2, paragraph-style spacing/line-height
                # outranks table-style pPr; only inherit alignment from a
                # conditional band when neither the paragraph nor its style
                # explicitly aligned it.
                band_align = para_patch.get("align")
                if (
                    band_align is not None
                    and new_style.align == default_para.align
                    and (ir_para is None or ir_para.props.align is None)
                ):
                    new_style = replace(new_style, align=band_align)
            new_runs = blk.runs
            if char_patch:
                explicit_bold_false = False
                explicit_italic_false = False
                if ir_para is not None:
                    for inl in ir_para.inlines:
                        if inl.kind == "run":
                            if inl.props.bold is False:
                                explicit_bold_false = True
                            if inl.props.italic is False:
                                explicit_italic_false = True
                updated_runs: list[Run] = []
                runs_changed = False
                for r in blk.runs:
                    char_updates: dict[str, Any] = {}
                    for k, v in char_patch.items():
                        if v is None:
                            continue
                        if k == "bold" and explicit_bold_false:
                            continue
                        if k == "italic" and explicit_italic_false:
                            continue
                        cur = getattr(r.style, k, None)
                        if cur is None or cur == getattr(default_char, k, None):
                            char_updates[k] = v
                    if char_updates:
                        updated_runs.append(replace(r, style=replace(r.style, **char_updates)))
                        runs_changed = True
                    else:
                        updated_runs.append(r)
                if runs_changed:
                    new_runs = tuple(updated_runs)
            if new_style is not blk.style or new_runs is not blk.runs:
                new_blocks.append(replace(blk, style=new_style, runs=new_runs))
                changed = True
            else:
                new_blocks.append(blk)
        if changed:
            object.__setattr__(p.cell, "blocks", tuple(new_blocks))

    def _map_table(self, ir: IRTable, media: MediaStore, resolve_link: LinkResolver):

        def build_cell(ir_cell: IRTableCell) -> TableCell:
            blocks: list[Block] = []
            for b in ir_cell.blocks:
                if b.kind == "paragraph":
                    mapped: list[Block] = self._map_paragraph(
                        b, media, resolve_link, in_cell=True, table_style_id=ir.style_id
                    )
                elif b.kind == "math":
                    mapped = [self._equation_block(b)]
                else:
                    # nested table - model renders one level
                    mapped = [self._map_table(b, media, resolve_link)]
                # Block-level control inside a cell: stamp every produced model block.
                if b.sdt_path:
                    for mb in mapped:
                        object.__setattr__(mb, "sdt_path", b.sdt_path)
                blocks.extend(mapped)
            cell_kw: dict[str, Any] = {
                "id": self._id(),
                "blocks": tuple(blocks) if blocks else (self.empty_paragraph(),),
            }
            if ir_cell.grid_span > 1:
                cell_kw["col_span"] = ir_cell.grid_span
            # Cell-margin cascade: this cell's w:tcMar over the table's w:tblCellMar
            # over OOXML's defaults, resolved per side (a cell may set only top/bottom).

            def side(s: str) -> float:
                value = getattr(ir_cell.margin_twips, s) if ir_cell.margin_twips else None
                if value is None and ir.cell_margin_twips is not None:
                    value = getattr(ir.cell_margin_twips, s)
                if value is None:
                    value = WORD_CELL_MARGIN_TWIPS[s]
                return value

            _margin = margin_twips_to_px(
                TwipsBox(
                    top=side("top"),
                    right=side("right"),
                    bottom=side("bottom"),
                    left=side("left"),
                )
            )
            # Build the declared ``TableCell.margin`` type.
            cell_kw["margin"] = CellMargin(
                top=_margin.top,
                right=_margin.right,
                bottom=_margin.bottom,
                left=_margin.left,
            )
            if ir_cell.preferred_width is not None:
                pref = ir_cell.preferred_width
                if isinstance(pref, IRPreferredWidthPct):
                    cell_kw["preferred_width"] = CellPreferredWidth(px=pref.frac, type="pct")
                else:
                    cell_kw["preferred_width"] = CellPreferredWidth(
                        px=round2(twips_to_px(pref.twips)), type="abs"
                    )
            if ir_cell.v_align:
                cell_kw["v_align"] = ir_cell.v_align
            if ir_cell.text_direction:
                cell_kw["text_direction"] = ir_cell.text_direction
            if ir_cell.no_wrap:
                cell_kw["no_wrap"] = True
            if ir_cell.fit_text:
                cell_kw["fit_text"] = True
            if ir_cell.hide_mark:
                cell_kw["hide_mark"] = True
            if ir_cell.cell_change_xml:
                cell_kw["cell_change_xml"] = ir_cell.cell_change_xml
            if ir_cell.cell_mark_xml:
                cell_kw["cell_mark_xml"] = ir_cell.cell_mark_xml
            if ir_cell.cnf_style:
                cell_kw["cnf_style"] = ir_cell.cnf_style
            return TableCell(**cell_kw)

        # Column count: the widest row by grid columns. Merge-continuation cells are
        # still present in their rows, so every row sums to the full width.
        # gridBefore/gridAfter are column gaps - they reserve grid columns but
        # carry no cells - so the grid width budget counts them alongside the
        # cells, and each row's cells are placed starting after its gap.
        width = max(
            [1, *(
                (r.grid_before or 0)
                + sum(max(1, c.grid_span) for c in r.cells)
                + (r.grid_after or 0)
                for r in ir.rows
            )]
        )

        # owner[col] = the cell currently spanning down into column `col` (HTML
        # rowspan). A w:vMerge="continue" cell is dropped and bumps its owner's
        # rowSpan; the row simply omits a cell for those columns.
        owner: list[TableCell | None] = [None] * width
        placed_rows: list[list[PlacedCell]] = []
        for ri, ir_row in enumerate(ir.rows):
            placed: list[PlacedCell] = []
            col = ir_row.grid_before or 0
            trailing_gap = ir_row.grid_after or 0
            for ir_cell in ir_row.cells:
                if col >= width:
                    break  # overflow beyond the declared grid - drop
                span = max(1, min(ir_cell.grid_span, width - col))
                if ir_cell.v_merge_continue:
                    o = owner[col]
                    if o is not None:
                        object.__setattr__(o, "row_span", (o.row_span or 1) + 1)
                    else:
                        self._warnings.add(
                            "cell-vmerge-orphan",
                            "A merged-cell continuation had no cell above to extend.",
                        )
                    # owner[col..] persists so deeper continuations find it
                    col += span
                    continue
                cell = build_cell(ir_cell)
                placed.append(
                    PlacedCell(
                        cell=cell, ir=ir_cell, start_row=ri, start_col=col, col_span=span
                    )
                )
                for k in range(span):
                    if col + k < width:
                        owner[col + k] = cell
                col += span
            # Genuinely short row (not rowspan holes): pad the trailing columns,
            # leaving the row's reserved gridAfter gap empty.
            pad_end = width - trailing_gap
            while col < pad_end:
                cell = TableCell(id=self._id(), blocks=(self.empty_paragraph(),))
                placed.append(
                    PlacedCell(cell=cell, ir=None, start_row=ri, start_col=col, col_span=1)
                )
                owner[col] = cell
                col += 1
            placed_rows.append(placed)

        # Borders/shading after all rows so each owner's rowSpan is final.
        styled = self._table_style(ir.style_id) if ir.style_id else ResolvedTableStyle()
        # Style-conditional shading (firstRow / band cells) as its own cascade
        # layer: direct cell > direct table > style-COND > style base (OOXML).
        # The style's conds come from the model table styles the pipeline built
        # from w:tblStylePr; a missing tblLook means OOXML's defaults
        # (firstRow + row banding on, per DEFAULT_TBL_LOOK).
        cond_map: dict[TableCond, TableCondProps] | None = None
        # Raw IR conds: the model CellBorders view drops an explicit
        # w:val="nil" cancel, so the border cascade also merges the raw
        # w:tblStylePr defs (in COND_ORDER) for each cell below.
        ir_conds: dict[str, TblCondDef] = {}
        band_sizes = (1, 1)
        look_flags: tuple[bool, bool, bool, bool, bool, bool] | None = None
        if ir.style_id and self._model_table_styles:
            style_def = self._model_table_styles.get(ir.style_id)
            if style_def is not None:
                cond_map = resolve_table_style(self._model_table_styles, ir.style_id)
                # Raw IR conds from the leaf style itself (nil cancels intact).
                # Conditional formatting rarely travels the basedOn chain, and
                # the merge order would need per-edge resolution there too.
                style_def_ir = (
                    self._style_data.styles.get(ir.style_id)
                    if self._style_data is not None
                    else None
                )
                if style_def_ir is not None:
                    ir_conds = style_def_ir.tbl_style_pr or {}
                band_sizes = (style_def.row_band_size or 1, style_def.col_band_size or 1)
                if ir.look is None:
                    look_flags = (True, False, False, False, True, False)
                else:
                    look_flags = (
                        bool(ir.look.first_row),
                        bool(ir.look.last_row),
                        bool(ir.look.first_col),
                        bool(ir.look.last_col),
                        bool(ir.look.band_rows),
                        bool(ir.look.band_cols),
                    )
        # An explicitly-declared (even empty) w:tblBorders/w:tcBorders counts as
        # border info: the author chose "no borders", which must override the
        # renderer's default grid rather than fall through to it.
        has_border_info = (
            bool(styled.borders)
            or bool(ir.borders)
            or bool(ir.borders_specified)
            or any(
                c.borders or c.borders_specified
                for r in ir.rows
                for c in r.cells
            )
            or any(
                r.props is not None and r.props.row_borders is not None
                for r in ir.rows
            )
            or any(cd.borders is not None for cd in ir_conds.values())
        )
        band_cond_map: dict[TableCond, TableCondProps] | None = (
            {k: v for k, v in cond_map.items() if k != "wholeTable"}
            if cond_map is not None
            else None
        )
        row_count = len(ir.rows)
        for row in placed_rows:
            for p in row:
                cond_shd: MissingType | str | None = MISSING
                cond_borders_ir: IRBorders | None = None
                if cond_map is not None and look_flags is not None:
                    flags = cell_cond_flags(
                        p.start_row,
                        p.start_col,
                        row_count,
                        width,
                        first_row=look_flags[0],
                        last_row=look_flags[1],
                        first_col=look_flags[2],
                        last_col=look_flags[3],
                        band_rows=look_flags[4],
                        band_cols=look_flags[5],
                        row_band_size=band_sizes[0],
                        col_band_size=band_sizes[1],
                    )
                    eff_cond = effective_cell_props(cond_map, flags)
                    if eff_cond.shading is not None:
                        cond_shd = eff_cond.shading
                    if band_cond_map:
                        band_eff = effective_cell_props(band_cond_map, flags)
                        if band_eff.char or band_eff.para:
                            self._apply_cond_text_props(p, ir.style_id, band_eff)
                    # OOXML's conditional-border priority is FIRST definition
                    # wins (the charter's Medium List 2 proves firstRow beats
                    # firstCol: the header keeps firstRow's bottom single while
                    # firstCol would nil it, and firstRow's right nil beats
                    # firstCol's inside column rule). Walk priority HIGH -> LOW
                    # with the accumulated record as `over`, so the first def
                    # keeps every edge it defines.
                    active = set(active_cond_types(flags))
                    for cond in _COND_BORDER_PRIORITY:
                        if cond not in active:
                            continue
                        cond_def = ir_conds.get(cond)
                        if cond_def is not None and cond_def.borders is not None:
                            cond_borders_ir = merge_borders(
                                cond_def.borders, cond_borders_ir
                            )
                self._style_cell(
                    p, ir, styled, has_border_info, width, row_count, cond_shd,
                    cond_borders_ir,
                )

        rows: list[TableRow] = []
        for ri, row in enumerate(placed_rows):
            row_gap_kw: dict[str, Any] = {}
            ir_gap_row = ir.rows[ri]
            if ir_gap_row.grid_before is not None:
                row_gap_kw["grid_before"] = ir_gap_row.grid_before
            if ir_gap_row.grid_after is not None:
                row_gap_kw["grid_after"] = ir_gap_row.grid_after
            if ir_gap_row.grid_before_width is not None:
                row_gap_kw["grid_before_width"] = _preferred_width(
                    ir_gap_row.grid_before_width
                )
            if ir_gap_row.grid_after_width is not None:
                row_gap_kw["grid_after_width"] = _preferred_width(ir_gap_row.grid_after_width)
            out = TableRow(cells=tuple(p.cell for p in row), **row_gap_kw)
            ir_props = ir.rows[ri].props if ri < len(ir.rows) else None
            if ir_props is not None:
                row_kw: dict[str, Any] = {}
                if ir_props.height_twips is not None and ir_props.height_rule:
                    row_kw["height"] = RowHeight(
                        value=round2(twips_to_px(ir_props.height_twips)),
                        rule=ir_props.height_rule,
                    )
                if ir_props.cant_split:
                    row_kw["cant_split"] = True
                if ir_props.tbl_header:
                    row_kw["repeat_header"] = True
                if ir_props.row_change_xml:
                    row_kw["row_change_xml"] = ir_props.row_change_xml
                if ir_props.tbl_prex_xml:
                    row_kw["tbl_prex_xml"] = ir_props.tbl_prex_xml
                if row_kw:
                    out = replace(out, props=RowProps(**row_kw))
            rows.append(out)

        table_kw: dict[str, Any] = {"id": self._id(), "revision": 0, "rows": tuple(rows)}
        # Table-style reference + active bands (the style itself goes to
        # Document.table_styles via build_table_styles; cells are baked above).
        if ir.style_id:
            table_kw["style_id"] = ir.style_id
        if ir.look is not None:
            table_kw["cond_overrides"] = TableCondOverrides(
                first_row=ir.look.first_row,
                last_row=ir.look.last_row,
                first_col=ir.look.first_col,
                last_col=ir.look.last_col,
                band_rows=ir.look.band_rows,
                band_cols=ir.look.band_cols,
            )
        # Always emit colFractions of the true width: dropped continuation cells mean
        # a row's cell count not equals the column count.
        table_kw["col_fractions"] = column_fractions(ir.col_widths_twips, width)
        if ir.width_mode and ir.width_mode != "fixed":
            table_kw["width_mode"] = ir.width_mode
        if ir.preferred_width_twips:
            table_kw["preferred_width"] = TablePreferredWidth(
                type="px", value=round2(twips_to_px(ir.preferred_width_twips))
            )
        elif ir.preferred_width_pct:
            table_kw["preferred_width"] = TablePreferredWidth(
                type="pct", value=ir.preferred_width_pct
            )
        if ir.align and ir.align != "left":
            table_kw["align"] = ir.align
        # Minor & advanced table props: indent + RTL column order drive
        # layout; overlap/caption/description round-trip as metadata.
        if ir.indent_twips:
            table_kw["indent_px"] = round2(twips_to_px(ir.indent_twips))
        if ir.bidi_visual:
            table_kw["bidi_visual"] = True
        if ir.overlap:
            table_kw["overlap"] = ir.overlap
        if ir.float_props is not None:
            f = ir.float_props
            _px = lambda v: round2(twips_to_px(v)) if v is not None else None  # noqa: E731
            table_kw["float_props"] = TableFloat(
                horz_anchor=f.horz_anchor,
                vert_anchor=f.vert_anchor,
                left_offset_px=_px(f.left_offset_twips),
                top_offset_px=_px(f.top_offset_twips),
                left_align=f.left_align,
                top_align=f.top_align,
                left_from_text_px=_px(f.left_from_text_twips),
                right_from_text_px=_px(f.right_from_text_twips),
                top_from_text_px=_px(f.top_from_text_twips),
                bottom_from_text_px=_px(f.bottom_from_text_twips),
            )
        if ir.caption:
            table_kw["caption"] = ir.caption
        if ir.description:
            table_kw["description"] = ir.description
        # Table-level defaults (w:tblBorders/w:shd/w:tblCellMar). Cascaded onto the
        # cells above for layout/paint; retained here so export re-emits them at
        # tblPr level rather than only as the baked per-cell copies.
        def_borders = table_borders_from_ir(ir.borders)
        if def_borders:
            table_kw["default_borders"] = def_borders
        # An explicitly-declared but empty/all-none w:tblBorders ("no borders") still
        # round-trips its container: keep an empty CellBorders so export re-emits the
        # <w:tblBorders/> intent.
        elif ir.borders_specified:
            table_kw["default_borders"] = TableBorders()
        if ir.shd:
            table_kw["default_shading"] = ir.shd
        if ir.cell_margin_twips is not None:
            m = ir.cell_margin_twips
            _def_mar = margin_twips_to_px(
                TwipsBox(
                    top=WORD_CELL_MARGIN_TWIPS["top"] if m.top is None else m.top,
                    right=WORD_CELL_MARGIN_TWIPS["right"] if m.right is None else m.right,
                    bottom=WORD_CELL_MARGIN_TWIPS["bottom"] if m.bottom is None else m.bottom,
                    left=WORD_CELL_MARGIN_TWIPS["left"] if m.left is None else m.left,
                )
            )
            table_kw["default_cell_margin"] = CellMargin(
                top=_def_mar.top,
                right=_def_mar.right,
                bottom=_def_mar.bottom,
                left=_def_mar.left,
            )
        if ir.tbl_change_xml:
            table_kw["tbl_change_xml"] = ir.tbl_change_xml

        return TableBlock(**table_kw)
