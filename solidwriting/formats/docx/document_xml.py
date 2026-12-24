# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""
The inverse of the importer's ``document_parser`` + ``map_to_model``: each model
field maps back to the ``w:*`` element the decoder reads, so a written file
re-imports to an equal model.

Runs carry FULL direct formatting so ``w:pStyle`` can't leak run properties on
re-import; paragraph styles ride as ``w:pStyle`` only. No Qt, no I/O. This
facade re-exports the implementation under
:mod:`solidwriting.formats.docx._document_writer`.
"""

from __future__ import annotations

import logging

from solidwriting.formats.docx._document_writer.blocks import block_xml as block_xml
from solidwriting.formats.docx._document_writer.blocks import custom_block_xml as custom_block_xml
from solidwriting.formats.docx._document_writer.blocks import emit_blocks as emit_blocks
from solidwriting.formats.docx._document_writer.blocks import emit_leaf_blocks as emit_leaf_blocks
from solidwriting.formats.docx._document_writer.blocks import (
    equation_paragraph_xml as equation_paragraph_xml,
)
from solidwriting.formats.docx._document_writer.blocks import field_region_xml as field_region_xml
from solidwriting.formats.docx._document_writer.blocks import inject_after_p_pr as inject_after_p_pr
from solidwriting.formats.docx._document_writer.blocks import (
    inject_before_p_close as inject_before_p_close,
)
from solidwriting.formats.docx._document_writer.blocks import is_toc_entry as is_toc_entry
from solidwriting.formats.docx._document_writer.blocks import iter_emit_blocks as iter_emit_blocks
from solidwriting.formats.docx._document_writer.blocks import iter_leaf_blocks as iter_leaf_blocks
from solidwriting.formats.docx._document_writer.blocks import (
    iter_toc_field_xml as iter_toc_field_xml,
)
from solidwriting.formats.docx._document_writer.blocks import pageref_field_xml as pageref_field_xml
from solidwriting.formats.docx._document_writer.blocks import toc_field_xml as toc_field_xml
from solidwriting.formats.docx._document_writer.context import AddBandPart as AddBandPart
from solidwriting.formats.docx._document_writer.context import (
    ExportBookmarkMark as ExportBookmarkMark,
)
from solidwriting.formats.docx._document_writer.context import PartCtx as PartCtx
from solidwriting.formats.docx._document_writer.context import _sdt_id_at as _sdt_id_at
from solidwriting.formats.docx._document_writer.context import drawing_id_attrs as drawing_id_attrs
from solidwriting.formats.docx._document_writer.document import _open_tag as _open_tag
from solidwriting.formats.docx._document_writer.document import (
    build_document_xml as build_document_xml,
)
from solidwriting.formats.docx._document_writer.document import (
    iter_document_xml as iter_document_xml,
)
from solidwriting.formats.docx._document_writer.images import _anchor_wrap_el as _anchor_wrap_el
from solidwriting.formats.docx._document_writer.images import _doc_pr_attrs as _doc_pr_attrs
from solidwriting.formats.docx._document_writer.images import (
    image_paragraph_xml as image_paragraph_xml,
)
from solidwriting.formats.docx._document_writer.paragraph import _P_ONOFF as _P_ONOFF
from solidwriting.formats.docx._document_writer.paragraph import _mark_rank as _mark_rank
from solidwriting.formats.docx._document_writer.paragraph import _track_attrs as _track_attrs
from solidwriting.formats.docx._document_writer.paragraph import bookmark_el as bookmark_el
from solidwriting.formats.docx._document_writer.paragraph import p_pr_xml as p_pr_xml
from solidwriting.formats.docx._document_writer.paragraph import para_id_attrs as para_id_attrs
from solidwriting.formats.docx._document_writer.paragraph import paragraph_xml as paragraph_xml
from solidwriting.formats.docx._document_writer.runs import _PAGE_FMT as _PAGE_FMT
from solidwriting.formats.docx._document_writer.runs import _RUN_SEP_ELS as _RUN_SEP_ELS
from solidwriting.formats.docx._document_writer.runs import _RUN_SEP_RE as _RUN_SEP_RE
from solidwriting.formats.docx._document_writer.runs import PAGE_TOKEN_RE as PAGE_TOKEN_RE
from solidwriting.formats.docx._document_writer.runs import PAGE_TOKEN_TEST as PAGE_TOKEN_TEST
from solidwriting.formats.docx._document_writer.runs import field_instr as field_instr
from solidwriting.formats.docx._document_writer.runs import field_runs_xml as field_runs_xml
from solidwriting.formats.docx._document_writer.runs import fld_run as fld_run
from solidwriting.formats.docx._document_writer.runs import instr_run as instr_run
from solidwriting.formats.docx._document_writer.runs import nest_run_sdt as nest_run_sdt
from solidwriting.formats.docx._document_writer.runs import (
    run_body_with_fields as run_body_with_fields,
)
from solidwriting.formats.docx._document_writer.runs import run_content as run_content
from solidwriting.formats.docx._document_writer.runs import runs_xml as runs_xml
from solidwriting.formats.docx._document_writer.runs import sdt_pr_xml as sdt_pr_xml
from solidwriting.formats.docx._document_writer.runs import single_run as single_run
from solidwriting.formats.docx._document_writer.section import _twips_attr as _twips_attr
from solidwriting.formats.docx._document_writer.section import doc_grid_xml as doc_grid_xml
from solidwriting.formats.docx._document_writer.section import ln_num_type_xml as ln_num_type_xml
from solidwriting.formats.docx._document_writer.section import pg_borders_xml as pg_borders_xml
from solidwriting.formats.docx._document_writer.section import sect_pr_xml as sect_pr_xml
from solidwriting.formats.docx._document_writer.shapes import CUSTOM_PATH_UNIT as CUSTOM_PATH_UNIT
from solidwriting.formats.docx._document_writer.shapes import EMU_PER_PT as EMU_PER_PT
from solidwriting.formats.docx._document_writer.shapes import WPG_URI as WPG_URI
from solidwriting.formats.docx._document_writer.shapes import WPS_URI as WPS_URI
from solidwriting.formats.docx._document_writer.shapes import cust_geom_xml as cust_geom_xml
from solidwriting.formats.docx._document_writer.shapes import group_child_xml as group_child_xml
from solidwriting.formats.docx._document_writer.shapes import group_shape_xml as group_shape_xml
from solidwriting.formats.docx._document_writer.shapes import (
    shape_paragraph_xml as shape_paragraph_xml,
)
from solidwriting.formats.docx._document_writer.shapes import wsp_xml as wsp_xml
from solidwriting.formats.docx._document_writer.tables import PendingMerge as PendingMerge
from solidwriting.formats.docx._document_writer.tables import _gap_width_xml as _gap_width_xml
from solidwriting.formats.docx._document_writer.tables import borders_xml as borders_xml
from solidwriting.formats.docx._document_writer.tables import cell_xml as cell_xml
from solidwriting.formats.docx._document_writer.tables import continue_cell_xml as continue_cell_xml
from solidwriting.formats.docx._document_writer.tables import row_gap_xml as row_gap_xml
from solidwriting.formats.docx._document_writer.tables import row_pr_xml as row_pr_xml
from solidwriting.formats.docx._document_writer.tables import row_prex_xml as row_prex_xml
from solidwriting.formats.docx._document_writer.tables import table_xml as table_xml
from solidwriting.formats.docx._document_writer.tables import tbl_cell_mar_xml as tbl_cell_mar_xml
from solidwriting.formats.docx._document_writer.tables import tbl_look_xml as tbl_look_xml

__all__ = [
    "AddBandPart",
    "ExportBookmarkMark",
    "PartCtx",
    "block_xml",
    "build_document_xml",
    "emit_blocks",
    "emit_leaf_blocks",
    "field_region_xml",
    "iter_document_xml",
    "iter_emit_blocks",
    "iter_leaf_blocks",
    "iter_toc_field_xml",
    "image_paragraph_xml",
    "paragraph_xml",
    "run_content",
    "runs_xml",
    "sect_pr_xml",
    "toc_field_xml",
]

logger = logging.getLogger(__name__)
