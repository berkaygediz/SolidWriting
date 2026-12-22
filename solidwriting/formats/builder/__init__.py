# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
r"""Pure data in, pure data out: ``build`` returns the same Document model the editor renders
and the exporter writes - usable server-side (DOCX/PDF generation) as well as in-process."""

from __future__ import annotations

from solidwriting.formats.builder.block_factory import BuilderWarning
from solidwriting.formats.builder.document_builder import (
    BandOptions,
    CreateOptions,
    DocumentBuilder,
    ListDefinitionSpec,
    PageSetup,
    SectionBreakOptions,
    TemplateOptions,
)
from solidwriting.formats.builder.media import bytes_to_data_url
from solidwriting.formats.builder.paragraph_builder import (
    IndentOptions,
    ParagraphBuilder,
    SpacingOptions,
)
from solidwriting.formats.builder.story_builder import (
    ImageOptions,
    ListItem,
    ListOptions,
    StoryBuilder,
)
from solidwriting.formats.builder.table_builder import (
    CellContent,
    CellOptions,
    CellSpec,
    RowBuilder,
    RowOptions,
    TableBuilder,
    TableOptions,
)
from solidwriting.formats.builder.table_styles import TableStylePreset
from solidwriting.formats.builder.units import (
    PAGE_SIZES,
    PageSize,
    PageSizeName,
    cm,
    inches,
    pt,
    twips,
)
from solidwriting.model.document import (
    Block,
    CharStyle,
    Document,
    FieldSpec,
    IfOp,
    PageNumFmt,
    ParaStyle,
)
from solidwriting.model.sdt import SdtProps, SdtType
from solidwriting.model.stylesheet import NamedStyle, Stylesheet
from solidwriting.model.toc import TocOptions

__all__ = [
    "BandOptions",
    "Block",
    "BuilderWarning",
    "CellContent",
    "CellOptions",
    "CellSpec",
    "CharStyle",
    "CreateOptions",
    "Document",
    "DocumentBuilder",
    "FieldSpec",
    "IfOp",
    "ImageOptions",
    "IndentOptions",
    "ListDefinitionSpec",
    "ListItem",
    "ListOptions",
    "NamedStyle",
    "PAGE_SIZES",
    "PageNumFmt",
    "PageSetup",
    "PageSize",
    "PageSizeName",
    "ParaStyle",
    "ParagraphBuilder",
    "RowBuilder",
    "RowOptions",
    "SdtProps",
    "SdtType",
    "SectionBreakOptions",
    "SpacingOptions",
    "StoryBuilder",
    "Stylesheet",
    "TableBuilder",
    "TableOptions",
    "TableStylePreset",
    "TemplateOptions",
    "TocOptions",
    "bytes_to_data_url",
    "cm",
    "inches",
    "pt",
    "twips",
]
