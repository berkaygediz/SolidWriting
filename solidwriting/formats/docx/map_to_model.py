# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
# ruff: noqa: F401
"""Map the DOCX intermediate records onto the document model."""

from __future__ import annotations

from solidwriting.formats.docx._model_mapping.converters import (
    NoteRef,
    PlacedCell,
    RefPgSize,
    RefSectionOwn,
    TocFieldRef,
    _BookmarkStart,
    first_defined_shd,
    ir_columns_to_model,
    ir_doc_grid_to_model,
    ir_line_numbering_to_model,
    ir_page_borders_to_model,
)
from solidwriting.formats.docx._model_mapping.defaults import (
    _DEFAULT_CHAR_FIELDS,
    _DEFAULT_PARA_FIELDS,
    CHECKBOX_CHECKED_GLYPH,
    CHECKBOX_UNCHECKED_GLYPH,
    DEFAULT_CHAR,
    DEFAULT_PARA,
    DEFAULT_SECTION,
    KNOWN_DASHES,
    KNOWN_PRESETS,
    MATH_INLINE_GLYPH,
    NO_LINKS,
    PAGE_BORDER_STYLES,
    WORD_CELL_MARGIN_TWIPS,
    WORD_UNSPECIFIED_SIZE_PX,
    LinkResolver,
    _no_links,
    _page_margins,
    _preferred_width,
)
from solidwriting.formats.docx._model_mapping.list_mapping import (
    NUM_FORMAT_MAP,
    build_list_definition,
    build_list_level,
    bullet_glyph,
    column_fractions,
)
from solidwriting.formats.docx._model_mapping.mapper import (
    Mapper,
    _last_paragraph_of,
    _map_shape_fill,
    create_mapper,
)
from solidwriting.formats.docx._model_mapping.style_mapping import (
    EMPHASIS_MARK_MAP,
    TAB_ALIGN,
    TAB_LEADER,
    UNDERLINE_STYLE_MAP,
    _clone_para_style,
    apply_para_props,
    apply_run_props,
    map_char_patch,
    map_char_style,
    map_emphasis_mark,
    map_minor_para_props,
    map_para_patch,
    map_para_style,
    map_tab_stops,
    map_underline_style,
)
from solidwriting.formats.docx._model_mapping.stylesheet_builders import (
    _COND_BORDER_PRIORITY,
    build_stylesheet,
    build_table_styles,
    map_sdts,
)

__all__ = [
    "LinkResolver",
    "Mapper",
    "NoteRef",
    "RefPgSize",
    "RefSectionOwn",
    "TocFieldRef",
    "build_list_definition",
    "build_stylesheet",
    "build_table_styles",
    "create_mapper",
    "map_sdts",
]
