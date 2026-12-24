# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Compatibility facade for the DOCX document parser.

The implementation lives in :mod:`solidwriting.formats.docx._parser`.
The public entry points decode direct formatting only; style references
(w:pStyle, w:rStyle) are recorded in the IR unresolved and resolved by
:mod:`solidwriting.formats.docx.styles` during mapping.
"""

from __future__ import annotations

import math as math
import re as re
from collections.abc import Callable as Callable
from collections.abc import Iterable as Iterable
from dataclasses import dataclass as dataclass
from dataclasses import field as dc_field  # noqa: F401 - compatibility re-export
from dataclasses import replace as replace
from typing import Any as Any
from typing import Final as Final
from typing import Literal as Literal
from typing import cast as cast

from unified_libs.math.layout.equation_layout import (
    EQUATION_DISPLAY_PX as EQUATION_DISPLAY_PX,
)
from unified_libs.math.mathml import (
    omml_to_mathml as omml_to_mathml,
)
from unified_libs.unicode_text.utf16 import (
    u16_len as u16_len,
)
from unified_libs.xml.emitter import (
    stringify_verbatim as stringify_verbatim,
)
from unified_libs.xml.entities import XML_WS_CLASS as _XML_WS_CLASS  # noqa: F401 - compatibility re-export
from unified_libs.xml.entities import xml_trim as xml_trim

from solidwriting.formats.docx._parser.anchors import REL_FROM_H as REL_FROM_H
from solidwriting.formats.docx._parser.anchors import REL_FROM_V as REL_FROM_V
from solidwriting.formats.docx._parser.anchors import ParsedAnchor as ParsedAnchor
from solidwriting.formats.docx._parser.anchors import RelFromH as RelFromH
from solidwriting.formats.docx._parser.anchors import RelFromV as RelFromV
from solidwriting.formats.docx._parser.anchors import parse_anchor_props as parse_anchor_props
from solidwriting.formats.docx._parser.anchors import pos_offset_emu as pos_offset_emu
from solidwriting.formats.docx._parser.anchors import rel_from_h as rel_from_h
from solidwriting.formats.docx._parser.anchors import rel_from_v as rel_from_v
from solidwriting.formats.docx._parser.blocks import block_meta as block_meta
from solidwriting.formats.docx._parser.blocks import paragraph_block as paragraph_block
from solidwriting.formats.docx._parser.blocks import walk_blocks as walk_blocks
from solidwriting.formats.docx._parser.drawing import (
    parse_drawing as parse_drawing,
)
from solidwriting.formats.docx._parser.entry import _BODY_CHUNK_BLOCKS as _BODY_CHUNK_BLOCKS
from solidwriting.formats.docx._parser.entry import _BODY_CHUNK_CHARS as _BODY_CHUNK_CHARS
from solidwriting.formats.docx._parser.entry import (
    _document_source_from_text as _document_source_from_text,
)
from solidwriting.formats.docx._parser.entry import (
    _parse_document_children as _parse_document_children,
)
from solidwriting.formats.docx._parser.entry import parse_document_stream as parse_document_stream
from solidwriting.formats.docx._parser.entry import parse_document_xml as parse_document_xml
from solidwriting.formats.docx._parser.entry import (
    parse_header_footer_xml as parse_header_footer_xml,
)
from solidwriting.formats.docx._parser.fields import BUILTIN_INLINE as BUILTIN_INLINE
from solidwriting.formats.docx._parser.fields import FIELD_SPEC_STYLE as FIELD_SPEC_STYLE
from solidwriting.formats.docx._parser.fields import anchor_from_instr as anchor_from_instr
from solidwriting.formats.docx._parser.fields import field_token as field_token
from solidwriting.formats.docx._parser.fields import handle_fld_char as handle_fld_char
from solidwriting.formats.docx._parser.fields import page_token_for as page_token_for
from solidwriting.formats.docx._parser.fields import track_change_text as track_change_text
from solidwriting.formats.docx._parser.math import bookmark_name as bookmark_name
from solidwriting.formats.docx._parser.math import math_para_jc as math_para_jc
from solidwriting.formats.docx._parser.math import math_para_scale as math_para_scale
from solidwriting.formats.docx._parser.math import math_uniform_run_size as math_uniform_run_size
from solidwriting.formats.docx._parser.notes import parse_endnotes_xml as parse_endnotes_xml
from solidwriting.formats.docx._parser.notes import parse_footnotes_xml as parse_footnotes_xml
from solidwriting.formats.docx._parser.paragraphs import parse_paragraph as parse_paragraph
from solidwriting.formats.docx._parser.paragraphs import walk_inlines as walk_inlines
from solidwriting.formats.docx._parser.runs import _EMPTY_RUN_PROPS as _EMPTY_RUN_PROPS
from solidwriting.formats.docx._parser.runs import _PROPS_FIELD_IDX as _PROPS_FIELD_IDX
from solidwriting.formats.docx._parser.runs import _PROPS_FIELDS as _PROPS_FIELDS
from solidwriting.formats.docx._parser.runs import _PROPS_TPL_CACHE as _PROPS_TPL_CACHE
from solidwriting.formats.docx._parser.runs import _PROPS_TPL_MAX as _PROPS_TPL_MAX
from solidwriting.formats.docx._parser.runs import _clone_run_props as _clone_run_props
from solidwriting.formats.docx._parser.runs import backfill_link as backfill_link
from solidwriting.formats.docx._parser.runs import first_run_props as first_run_props
from solidwriting.formats.docx._parser.runs import parse_int_hex as parse_int_hex
from solidwriting.formats.docx._parser.runs import parse_run as parse_run
from solidwriting.formats.docx._parser.runs import symbol_glyph as symbol_glyph
from solidwriting.formats.docx._parser.sdt import (
    parse_sdt_pr as parse_sdt_pr,
)
from solidwriting.formats.docx._parser.section import band_refs as band_refs
from solidwriting.formats.docx._parser.section import parse_section as parse_section
from solidwriting.formats.docx._parser.shapes import GroupXfrm as GroupXfrm
from solidwriting.formats.docx._parser.shapes import WspCore as WspCore
from solidwriting.formats.docx._parser.shapes import apply_drawing_ids as apply_drawing_ids
from solidwriting.formats.docx._parser.shapes import apply_shape_anchor as apply_shape_anchor
from solidwriting.formats.docx._parser.shapes import fresh_block_container as fresh_block_container
from solidwriting.formats.docx._parser.shapes import parse_cust_geom as parse_cust_geom
from solidwriting.formats.docx._parser.shapes import parse_group_xfrm as parse_group_xfrm
from solidwriting.formats.docx._parser.shapes import (
    parse_shape_group_data as parse_shape_group_data,
)
from solidwriting.formats.docx._parser.shapes import (
    parse_shape_group_drawing as parse_shape_group_drawing,
)
from solidwriting.formats.docx._parser.shapes import parse_shape_wsp as parse_shape_wsp
from solidwriting.formats.docx._parser.shapes import parse_wsp_core as parse_wsp_core
from solidwriting.formats.docx._parser.shapes import xfrm_rect as xfrm_rect
from solidwriting.formats.docx._parser.state import _NOT_WS as _NOT_WS
from solidwriting.formats.docx._parser.state import _RE_GD_FMLA as _RE_GD_FMLA
from solidwriting.formats.docx._parser.state import _RE_HYPERLINK as _RE_HYPERLINK
from solidwriting.formats.docx._parser.state import _RE_INT_HEX as _RE_INT_HEX
from solidwriting.formats.docx._parser.state import _RE_PAGEREF as _RE_PAGEREF
from solidwriting.formats.docx._parser.state import _RE_TOC as _RE_TOC
from solidwriting.formats.docx._parser.state import _RE_TOC_ANCHOR as _RE_TOC_ANCHOR
from solidwriting.formats.docx._parser.state import _RE_VML_LEN as _RE_VML_LEN
from solidwriting.formats.docx._parser.state import _RE_VML_SPT as _RE_VML_SPT
from solidwriting.formats.docx._parser.state import _WA as _WA
from solidwriting.formats.docx._parser.state import _WB as _WB
from solidwriting.formats.docx._parser.state import _WS_INNER as _WS_INNER
from solidwriting.formats.docx._parser.state import _WS_RUN as _WS_RUN
from solidwriting.formats.docx._parser.state import FieldState as FieldState
from solidwriting.formats.docx._parser.state import FieldTrack as FieldTrack
from solidwriting.formats.docx._parser.state import ParseCtx as ParseCtx
from solidwriting.formats.docx._parser.state import _new_ctx as _new_ctx
from solidwriting.formats.docx._parser.state import _new_field_track as _new_field_track
from solidwriting.formats.docx._parser.state import decide_custom_field as decide_custom_field
from solidwriting.formats.docx._parser.state import inline_offset as inline_offset
from solidwriting.formats.docx._parser.tables import _apply_h_merge as _apply_h_merge
from solidwriting.formats.docx._parser.tables import (
    _custom_xml_table_children as _custom_xml_table_children,
)
from solidwriting.formats.docx._parser.tables import _decode_grid_gap as _decode_grid_gap
from solidwriting.formats.docx._parser.tables import _decode_grid_width as _decode_grid_width
from solidwriting.formats.docx._parser.tables import _h_merge_kind as _h_merge_kind
from solidwriting.formats.docx._parser.tables import change_xml as change_xml
from solidwriting.formats.docx._parser.tables import decode_cell_margin as decode_cell_margin
from solidwriting.formats.docx._parser.tables import parse_cell as parse_cell
from solidwriting.formats.docx._parser.tables import parse_row_props as parse_row_props
from solidwriting.formats.docx._parser.tables import parse_table as parse_table
from solidwriting.formats.docx._parser.vml import _RE_VML_WS_SPLIT as _RE_VML_WS_SPLIT
from solidwriting.formats.docx._parser.vml import EMU_PER as EMU_PER
from solidwriting.formats.docx._parser.vml import VML_NAMED_COLORS as VML_NAMED_COLORS
from solidwriting.formats.docx._parser.vml import VML_SHAPE_TAGS as VML_SHAPE_TAGS
from solidwriting.formats.docx._parser.vml import VML_SPT_PRESET as VML_SPT_PRESET
from solidwriting.formats.docx._parser.vml import _vml_fraction as _vml_fraction
from solidwriting.formats.docx._parser.vml import _vml_style_value as _vml_style_value
from solidwriting.formats.docx._parser.vml import count_vml_shapes as count_vml_shapes
from solidwriting.formats.docx._parser.vml import parse_vml_pict as parse_vml_pict
from solidwriting.formats.docx._parser.vml import parse_vml_shape as parse_vml_shape
from solidwriting.formats.docx._parser.vml import vml_bool as vml_bool
from solidwriting.formats.docx._parser.vml import vml_color as vml_color
from solidwriting.formats.docx._parser.vml import vml_element_preset as vml_element_preset
from solidwriting.formats.docx._parser.vml import vml_length_to_emu as vml_length_to_emu
from solidwriting.formats.docx._parser.vml import vml_point as vml_point
from solidwriting.formats.docx._parser.vml import vml_style as vml_style
from solidwriting.formats.docx._parser.vml import vml_watermark as vml_watermark
from solidwriting.formats.docx.borders import decode_borders as decode_borders
from solidwriting.formats.docx.borders import decode_shd_fill as decode_shd_fill
from solidwriting.formats.docx.props import decode_doc_grid as decode_doc_grid
from solidwriting.formats.docx.props import decode_line_numbering as decode_line_numbering
from solidwriting.formats.docx.props import decode_para_props as decode_para_props
from solidwriting.formats.docx.props import decode_run_props as decode_run_props
from solidwriting.formats.docx.svg_namespaces import namespaces as namespaces
from solidwriting.formats.docx.svg_namespaces import normalize_svg_nodes as normalize_svg_nodes
from solidwriting.formats.docx.svg_namespaces import svg_embed as svg_embed
from solidwriting.formats.docx.theme import EMPTY_THEME as EMPTY_THEME
from solidwriting.formats.docx.theme import Theme as Theme
from solidwriting.formats.docx.theme import outline_width_emu as outline_width_emu
from solidwriting.formats.docx.theme import theme_color as theme_color
from solidwriting.formats.docx.types import BandRefs as BandRefs
from solidwriting.formats.docx.types import BookmarkMarker as BookmarkMarker
from solidwriting.formats.docx.types import CommentMarker as CommentMarker
from solidwriting.formats.docx.types import ImportError as ImportError
from solidwriting.formats.docx.types import IRAnchorFloat as IRAnchorFloat
from solidwriting.formats.docx.types import IRBlock as IRBlock
from solidwriting.formats.docx.types import IRCellMargin as IRCellMargin
from solidwriting.formats.docx.types import IRColumnEntry as IRColumnEntry
from solidwriting.formats.docx.types import IRColumns as IRColumns
from solidwriting.formats.docx.types import IRCrop as IRCrop
from solidwriting.formats.docx.types import IRDocument as IRDocument
from solidwriting.formats.docx.types import IRInline as IRInline
from solidwriting.formats.docx.types import IRInlineBreak as IRInlineBreak
from solidwriting.formats.docx.types import IRInlineImage as IRInlineImage
from solidwriting.formats.docx.types import IRInlineMath as IRInlineMath
from solidwriting.formats.docx.types import IRInlinePict as IRInlinePict
from solidwriting.formats.docx.types import IRInlineRuby as IRInlineRuby
from solidwriting.formats.docx.types import IRInlineRun as IRInlineRun
from solidwriting.formats.docx.types import IRInlineShape as IRInlineShape
from solidwriting.formats.docx.types import IRMath as IRMath
from solidwriting.formats.docx.types import IRPageBorderEdge as IRPageBorderEdge
from solidwriting.formats.docx.types import IRPageBorders as IRPageBorders
from solidwriting.formats.docx.types import IRParagraph as IRParagraph
from solidwriting.formats.docx.types import IRParaProps as IRParaProps
from solidwriting.formats.docx.types import IRPreferredWidthAbs as IRPreferredWidthAbs
from solidwriting.formats.docx.types import IRPreferredWidthPct as IRPreferredWidthPct
from solidwriting.formats.docx.types import IRRunProps as IRRunProps
from solidwriting.formats.docx.types import IRSdtListItem as IRSdtListItem
from solidwriting.formats.docx.types import IRSdtProps as IRSdtProps
from solidwriting.formats.docx.types import IRSdtStateSymbol as IRSdtStateSymbol
from solidwriting.formats.docx.types import IRSection as IRSection
from solidwriting.formats.docx.types import IRShapeChild as IRShapeChild
from solidwriting.formats.docx.types import IRShapeFill as IRShapeFill
from solidwriting.formats.docx.types import IRShapeFillNone as IRShapeFillNone
from solidwriting.formats.docx.types import IRShapeFillSolid as IRShapeFillSolid
from solidwriting.formats.docx.types import IRShapeGroup as IRShapeGroup
from solidwriting.formats.docx.types import IRShapeStroke as IRShapeStroke
from solidwriting.formats.docx.types import IRShapeStrokeNone as IRShapeStrokeNone
from solidwriting.formats.docx.types import IRShapeStrokeSolid as IRShapeStrokeSolid
from solidwriting.formats.docx.types import IRSymbol as IRSymbol
from solidwriting.formats.docx.types import IRTable as IRTable
from solidwriting.formats.docx.types import IRTableCell as IRTableCell
from solidwriting.formats.docx.types import IRTableFloat as IRTableFloat
from solidwriting.formats.docx.types import IRTableLook as IRTableLook
from solidwriting.formats.docx.types import IRTableRow as IRTableRow
from solidwriting.formats.docx.types import IRTableRowProps as IRTableRowProps
from solidwriting.formats.docx.types import IRWatermark as IRWatermark
from solidwriting.formats.docx.types import RevisionMarker as RevisionMarker
from solidwriting.formats.docx.types import WarningSink as WarningSink
from solidwriting.formats.docx.units import TwipsBox as TwipsBox
from solidwriting.formats.docx.units import _round_half_up as _round_half_up
from solidwriting.formats.docx.units import half_points_to_px as half_points_to_px
from solidwriting.formats.docx.xml import BodyStreamInfo as BodyStreamInfo
from solidwriting.formats.docx.xml import XmlNode as XmlNode
from solidwriting.formats.docx.xml import _parse_number as _parse_number
from solidwriting.formats.docx.xml import attr as attr
from solidwriting.formats.docx.xml import children as children
from solidwriting.formats.docx.xml import el as el
from solidwriting.formats.docx.xml import element_snippet as element_snippet
from solidwriting.formats.docx.xml import els as els
from solidwriting.formats.docx.xml import find_deep as find_deep
from solidwriting.formats.docx.xml import has_element as has_element
from solidwriting.formats.docx.xml import iter_body_children as iter_body_children
from solidwriting.formats.docx.xml import iter_body_children_stream as iter_body_children_stream
from solidwriting.formats.docx.xml import num_attr as num_attr
from solidwriting.formats.docx.xml import on_off as on_off
from solidwriting.formats.docx.xml import opening_attributes as opening_attributes
from solidwriting.formats.docx.xml import parse_xml as parse_xml
from solidwriting.formats.docx.xml import root_el as root_el
from solidwriting.formats.docx.xml import text_of as text_of
from solidwriting.formats.docx.xml import val as val
from solidwriting.model.document import CharStyle as CharStyle
from solidwriting.model.document import FieldDef as FieldDef
from solidwriting.model.document import FieldSpec as FieldSpec
from solidwriting.model.document import PathClose as PathClose
from solidwriting.model.document import PathCubicBezierTo as PathCubicBezierTo
from solidwriting.model.document import PathLineTo as PathLineTo
from solidwriting.model.document import PathMoveTo as PathMoveTo
from solidwriting.model.document import ShapePath as ShapePath
from solidwriting.model.field_eval import (
    parse_field_spec as parse_field_spec,
)
from solidwriting.model.fields import is_custom_field_instruction as is_custom_field_instruction
from solidwriting.model.fields import parse_field_instruction as parse_field_instruction
from solidwriting.model.missing import (
    MISSING as MISSING,
)

__all__ = [
    "parse_document_xml",
    "parse_endnotes_xml",
    "parse_footnotes_xml",
    "parse_header_footer_xml",
]
