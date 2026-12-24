# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Shared slot contract for the mixins composing the stateful DOCX mapper."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from solidwriting.formats.docx._model_mapping.converters import (
    PlacedCell,
    RefPgSize,
    RefSectionOwn,
    TocFieldRef,
    _BookmarkStart,
)
from solidwriting.formats.docx._model_mapping.defaults import LinkResolver
from solidwriting.formats.docx.media import MediaStore
from solidwriting.formats.docx.numbering import NumberingData
from solidwriting.formats.docx.styles import (
    ResolvedTableStyle,
    StyleResolver,
    StylesData,
)
from solidwriting.formats.docx.types import (
    IRBlock,
    IRBorders,
    IRInlineImage,
    IRInlineShape,
    IRParagraph,
    IRParaProps,
    IRRunProps,
    IRSdtProps,
    IRTable,
    RevisionMarker,
    WarningSink,
)
from solidwriting.model.document import (
    Block,
    CharStyle,
    EquationBlock,
    ImageBlock,
    Paragraph,
    ParaStyle,
    Run,
    SectionPatch,
)
from solidwriting.model.lists import ListDefinition
from solidwriting.model.missing import MISSING, MissingType
from solidwriting.model.note_numbering import NoteNumberFormat
from solidwriting.model.position import DocPosition
from solidwriting.model.table_styles import TableStyle


class _MapperBase:
    """State and cross-mixin method contract; concrete slots live on Mapper."""

    __slots__ = ()

    _base_char_cache: dict[int, tuple[IRRunProps, CharStyle]]
    _bookmark_ends: dict[str, DocPosition]
    _bookmark_starts: dict[str, _BookmarkStart]
    _comment_ends: dict[str, DocPosition]
    _comment_starts: dict[str, DocPosition]
    _document_char: CharStyle
    _document_para: ParaStyle
    _effective_cache: dict[
        tuple[str | None, int], tuple[IRRunProps, IRRunProps]
    ]
    _endnote_num: dict[str, str]
    _endnote_numbering: NoteNumberFormat
    _endnote_order: list[str]
    _extra_char_cache: dict[
        tuple[int, tuple[str, ...] | None, str | None, str | None, bool],
        tuple[IRRunProps, CharStyle],
    ]
    _footnote_num: dict[str, str]
    _footnote_numbering: NoteNumberFormat
    _footnote_order: list[str]
    _heading_cache: dict[str | None, bool]
    _mark_char_cache: dict[
        tuple[str | None, IRRunProps | None], CharStyle
    ]
    _mid_section_bands: list[tuple[SectionPatch, Any, Any, bool]]
    _model_table_styles: dict[str, TableStyle] | None
    _next_n: int
    _numbering: NumberingData
    _para_style_cache: dict[
        tuple[bool, str | None, int], tuple[IRParaProps, ParaStyle, float]
    ]
    _ref_pg_size: RefPgSize | None
    _ref_section_own: RefSectionOwn | None
    _resolver: StyleResolver
    _revision_ends: dict[str, DocPosition]
    _revision_meta: dict[str, RevisionMarker]
    _revision_starts: dict[str, DocPosition]
    _sdts: dict[str, IRSdtProps]
    _style_data: StylesData | None
    _table_style: Callable[[str], ResolvedTableStyle]
    _toc_anchor: TocFieldRef | None
    _unsized_size_px: float | None
    _used_lists: dict[str, ListDefinition]
    _warnings: WarningSink

    def _id(self) -> str:
        raise NotImplementedError

    def _footnote_number(self, docx_id: str) -> str:
        raise NotImplementedError

    def _endnote_number(self, docx_id: str) -> str:
        raise NotImplementedError

    def empty_paragraph(self) -> Paragraph:
        raise NotImplementedError

    def _para_style_for(
        self, ir_props: IRParaProps, in_cell: bool, table_style_id: str | None = None
    ) -> tuple[ParaStyle, float]:
        raise NotImplementedError

    def _run_effective_for(
        self, p_style_id: str | None, direct: IRRunProps
    ) -> IRRunProps:
        raise NotImplementedError

    def _mark_char_for(
        self, style_id: str | None, mark_props: IRRunProps | None
    ) -> CharStyle:
        raise NotImplementedError

    def _is_heading(self, p_style_id: str | None) -> bool:
        raise NotImplementedError

    def map_blocks(
        self,
        blocks: Sequence[IRBlock],
        media: MediaStore,
        resolve_link: LinkResolver | None = None,
        *,
        inline_textbox_images: bool = False,
        body_story: bool = False,
    ) -> list[Block]:
        raise NotImplementedError

    def _map_paragraph(
        self,
        ir: IRParagraph,
        media: MediaStore,
        resolve_link: LinkResolver,
        *,
        in_cell: bool = False,
        table_style_id: str | None = None,
        carry: dict[str, bool] | None = None,
        inline_textbox_images: bool = False,
        body_story: bool = False,
        defer_trailing_break: bool = False,
    ) -> list[Block]:
        raise NotImplementedError

    def _map_image(
        self, inline: IRInlineImage, media: MediaStore, para_align: str
    ) -> ImageBlock | None:
        raise NotImplementedError

    def _map_shape(
        self,
        inline: IRInlineShape,
        para_align: str,
        media: MediaStore,
        resolve_link: LinkResolver,
    ):
        raise NotImplementedError

    def _map_run(
        self,
        raw_text: str,
        effective: IRRunProps,
        resolve_link: LinkResolver,
        sdt_path: tuple[str, ...] | None = None,
        field_id: str | None = None,
    ) -> Run:
        raise NotImplementedError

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
        raise NotImplementedError

    def _map_table(self, ir: IRTable, media: MediaStore, resolve_link: LinkResolver):
        raise NotImplementedError

    def _equation_block(self, b: Any) -> EquationBlock:
        raise NotImplementedError
