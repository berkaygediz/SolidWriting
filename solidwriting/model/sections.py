# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""
A section-break paragraph TERMINATES a section (OOXML sectPr placement); blocks
after the last break belong to ``doc.section``. Absent patch fields inherit from
``doc.section`` ("link to previous").
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from solidwriting.model.document import BAND_CONTAINERS, Paragraph, SectionProps
from solidwriting.model.missing import MissingType

if TYPE_CHECKING:
    from solidwriting.model.document import (
        Block,
        ColumnsSpec,
        Document,
        SectionBreakType,
        SectionPatch,
    )

__all__ = [
    "band_attr",
    "effective_section",
    "ResolvedSection",
    "resolve_sections",
]


# keep a two-letter uppercase suffix (``autoSpaceDE``/``autoSpaceDN``), so the
# per-character fold below preserves it; older snapshots used ``autoSpaceDe``
# and still fold correctly.
_WIRE_ATTR_EXCEPTIONS: Final[dict[str, str]] = {
    "autoSpaceDE": "auto_space_de",
    "autoSpaceDN": "auto_space_dn",
}


def band_attr(key: str) -> str:
    """
    e.g. "headerFirst" → "header_first" (BandContainer wire name → model field).
    """
    excepted = _WIRE_ATTR_EXCEPTIONS.get(key)
    if excepted is not None:
        return excepted
    out = ""
    for ch in key:
        if ch.isupper():
            out += "_" + ch.lower()
        else:
            out += ch
    return out


# Wire name → model attribute for the six margin-band stories.
_BAND_ATTRS: tuple[tuple[str, str], ...] = tuple((key, band_attr(key)) for key in BAND_CONTAINERS)


def effective_section(base: SectionProps, patch: SectionPatch) -> SectionProps:
    """Note ``breakType`` is never copied - mid-document
    sections carry their type on the sectionBreak paragraph instead."""
    # single-column (suppresses the inherited spec).
    columns: ColumnsSpec | None
    if isinstance(patch.columns, MissingType):
        columns = base.columns
    elif patch.columns is None:
        columns = None
    else:
        columns = patch.columns
    values: dict[str, Any] = {}
    if columns is not None:
        values["columns"] = columns
    # page-number restart is a section's OWN property - never inherited
    if patch.page_number_start is not None:
        values["page_number_start"] = patch.page_number_start
    # w:pgNumType's format and its bare-element marker are the section's OWN
    # properties too - the same never-inherited rule as the restart above.
    if patch.page_number_format is not None:
        values["page_number_format"] = patch.page_number_format
    if patch.page_number_set:
        values["page_number_set"] = True
    # Band distances inherit from the document section (the report sets them once).
    header_dist = (
        patch.header_distance_px
        if patch.header_distance_px is not None
        else base.header_distance_px
    )
    if header_dist is not None:
        values["header_distance_px"] = header_dist
    footer_dist = (
        patch.footer_distance_px
        if patch.footer_distance_px is not None
        else base.footer_distance_px
    )
    if footer_dist is not None:
        values["footer_distance_px"] = footer_dist
    # The gutter rides with the band distances: absent = inherit the base section.
    values["gutter_px"] = patch.gutter_px if patch.gutter_px is not None else base.gutter_px
    # w:formProt rides like the gutter: a patch that does not state it keeps the base.
    values["form_prot"] = patch.form_prot if patch.form_prot is not None else base.form_prot
    # w:textDirection follows the same rule - a section break that states no
    # direction keeps the one it inherited.
    values["text_direction"] = (
        patch.text_direction if patch.text_direction is not None else base.text_direction
    )
    # w:vAlign rides the same way: a break that states no vertical alignment
    # keeps the base section's.
    values["valign"] = patch.valign if patch.valign is not None else base.valign
    # w:docGrid rides the same way: a break that states no document grid keeps
    # the base section's (the common case is one grid for the whole document).
    doc_grid = patch.doc_grid if patch.doc_grid is not None else base.doc_grid
    if doc_grid is not None:
        values["doc_grid"] = doc_grid
    # Page fill & borders inherit from the document section unless overridden.
    page_color = patch.page_color_hex if patch.page_color_hex is not None else base.page_color_hex
    if page_color is not None:
        values["page_color_hex"] = page_color
    page_borders = patch.page_borders if patch.page_borders is not None else base.page_borders
    if page_borders is not None:
        values["page_borders"] = page_borders
    # Line numbering is a section's OWN property (like page-number restart): a
    # section either declares its own w:lnNumType or has none - it never inherits.
    if patch.line_numbering is not None:
        values["line_numbering"] = patch.line_numbering
    # w:footnotePr / w:endnotePr ride the way vAlign and docGrid do: a break
    # that states no note config keeps the one it inherited.
    values["footnote_pr_xml"] = (
        patch.footnote_pr_xml if patch.footnote_pr_xml is not None else base.footnote_pr_xml
    )
    values["endnote_pr_xml"] = (
        patch.endnote_pr_xml if patch.endnote_pr_xml is not None else base.endnote_pr_xml
    )
    for _key, attr in _BAND_ATTRS:
        patch_blocks: tuple[Block, ...] | None = getattr(patch, attr)
        blocks = patch_blocks if patch_blocks is not None else getattr(base, attr)
        # `if (blocks)` - any array (even empty) overrides; only None inherits.
        if blocks is not None:
            values[attr] = blocks
    return SectionProps(
        page_width_px=(
            patch.page_width_px if patch.page_width_px is not None else base.page_width_px
        ),
        page_height_px=(
            patch.page_height_px if patch.page_height_px is not None else base.page_height_px
        ),
        margin_px=patch.margin_px if patch.margin_px is not None else base.margin_px,
        **values,
    )


@dataclass(frozen=True, slots=True)
class ResolvedSection:

    # 0-based position of this section within the document's section list.
    index: int
    props: SectionProps
    # Index (inclusive) of this section's FIRST top-level block.
    start_block: int
    # Index (inclusive) of this section's LAST top-level block.
    end_block: int
    # The OOXML w:type that governs how THIS section's first page begins.
    break_type: SectionBreakType


def resolve_sections(doc: Document) -> tuple[ResolvedSection, ...]:
    out: list[ResolvedSection] = []
    start_block = 0
    for i, b in enumerate(doc.blocks):
        if isinstance(b, Paragraph) and b.style.section_break is not None:
            break_ = b.style.section_break
            base_props = out[-1].props if out else doc.section
            out.append(
                ResolvedSection(
                    index=len(out),
                    props=effective_section(base_props, break_.props),
                    start_block=start_block,
                    end_block=i,
                    break_type=break_.type,
                )
            )
            start_block = i + 1
    # The trailing body section keeps its own start type (even/odd parity), so a
    # document whose final section begins on a parity page is honored, not flattened.
    body_break = doc.section.break_type
    out.append(
        ResolvedSection(
            index=len(out),
            props=doc.section,
            start_block=start_block,
            end_block=len(doc.blocks) - 1,
            break_type="nextPage" if body_break is None else body_break,
        )
    )
    return tuple(out)
