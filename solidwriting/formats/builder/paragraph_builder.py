# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
r"""Returned by:meth:`StoryBuilder.paragraph
<solidwriting.formats.builder.story_builder.StoryBuilder.paragraph>` styles the paragraph it
wraps, and re-implements the block-starting surface by delegating to its parent scope - so
``.paragraph(..).with_style(..).paragraph(..)`` pops back up without an explicit
end-of-scope call."""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, fields, replace
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal, cast

from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.formats.builder.math_input import equation_from_latex, equation_from_mathml
from solidwriting.model.document import (
    AUTO_PARA_SPACING_PX,
    Block,
    BookmarkRange,
    CellBorder,
    CharStyle,
    EmphasisMark,
    FieldDef,
    FieldSpec,
    FieldSpecDate,
    FieldSpecIf,
    FieldSpecNumPages,
    FieldSpecPage,
    FieldSpecPageRef,
    FieldSpecRef,
    FieldSpecTime,
    IfOp,
    ParaBorders,
    Paragraph,
    ParaListRef,
    Run,
    RunLang,
    SymbolGlyph,
    TabStop,
    UnderlineStyle,
)
from solidwriting.model.field_eval import (
    FieldEvalCtx,
    build_instruction,
    evaluate_field,
    field_name,
)
from solidwriting.model.lists import default_list_definition
from solidwriting.model.position import DocPosition
from solidwriting.model.sdt import SdtListItem, SdtProps, SdtSymbol
from solidwriting.model.stylesheet import resolve_style, style_by_id, style_type
from solidwriting.model.text import text_of_runs

if TYPE_CHECKING:  # pragma: no cover - typing only
    from solidwriting.formats.builder.block_factory import BuilderContext
    from solidwriting.formats.builder.document_builder import (
        BandOptions,
        DocumentBuilder,
        ListDefinitionSpec,
        PageSetup,
        SectionBreakOptions,
    )
    from solidwriting.formats.builder.story_builder import (
        EquationOptions,
        ImageOptions,
        ListItem,
        ListOptions,
        StoryBuilder,
    )
    from solidwriting.formats.builder.table_builder import TableBuilder, TableOptions
    from solidwriting.formats.builder.table_styles import TableStylePreset
    from solidwriting.model.document import PageNumFmt
    from solidwriting.model.stylesheet import NamedStyle
    from solidwriting.model.table_styles import TableStyle
    from solidwriting.model.toc import TocOptions

__all__ = [
    "EffectsOptions",
    "IndentOptions",
    "ParagraphBuilder",
    "SpacingOptions",
]

ParaAlign = Literal["left", "center", "right", "justify"]


@dataclass(frozen=True, slots=True)
class SpacingOptions:

    # Space before the paragraph, px.
    before: float | None = None
    # Space after the paragraph, px.
    after: float | None = None
    # Line height multiplier (1.0 = single). Used when `line_rule` is omitted.
    line_height: float | None = None
    # Fixed line-spacing rule (docx w:lineRule): "exact" (clips taller content)
    # or "atLeast" (grows). Set `line_height_px` alongside it.
    line_rule: Literal["exact", "atLeast"] | None = None
    # Fixed line height in px - used with `line_rule`.
    line_height_px: float | None = None
    # OOXML's "automatic" space before/after: bakes the approximate
    # auto value and re-emits the attribute; overrides `before`/`after`.
    before_auto: bool | None = None
    after_auto: bool | None = None


@dataclass(frozen=True, slots=True)
class IndentOptions:

    # Left indent, px.
    left: float | None = None
    # Right indent, px.
    right: float | None = None
    # First-line indent, px (negative = hanging).
    first_line: float | None = None


@dataclass(frozen=True, slots=True)
class EffectsOptions:
    """
    Minor run typography & effects (OOXML w:rPr extras). Additive - only the
    provided fields are applied.
    """

    double_strikethrough: bool | None = None
    position_px: float | None = None
    width_scale_pct: float | None = None
    kerning_min_px: float | None = None
    emphasis_mark: EmphasisMark | None = None
    outline: bool | None = None
    shadow: bool | None = None
    emboss: bool | None = None
    imprint: bool | None = None
    # Snap glyph advances to the document grid (OOXML w:snapToGrid).
    snap_to_grid: bool | None = None
    border: CellBorder | None = None
    fit_text_px: float | None = None


def _identical(a: Any, b: Any) -> bool:
    if a is b:
        return True
    if isinstance(a, bool) or isinstance(b, bool):
        return False  # `a is b` already covered equal booleans (True/1 must not match)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b  # has a single number type (13 and 13.0 are one value)
    if isinstance(a, str) and isinstance(b, str):
        return a == b
    # Object-typed fields (equation/sdt_path/runBorder/…) compare by reference.
    return False


def identical_styles(a: CharStyle, b: CharStyle) -> bool:
    for f in fields(a):
        if not _identical(getattr(a, f.name), getattr(b, f.name)):
            return False
    return True


_HEX_PREFIX = re.compile(r"\s*([+-]?[0-9a-fA-F]+)")


def _parse_int_hex(raw: str) -> int | None:
    m = _HEX_PREFIX.match(raw)
    if m is None:
        return None
    return int(m.group(1), 16)


class ParagraphBuilder:

    __slots__ = ("_parent", "_ctx", "_para", "_char_patch")

    def __init__(self, parent: StoryBuilder, ctx: BuilderContext, para: Paragraph) -> None:
        self._parent = parent
        self._ctx = ctx
        self._para = para
        # Char formatting accrued in this scope - future text() runs inherit it.
        self._char_patch: dict[str, Any] = {}

    # ---- paragraph scope ---------------------------------------------------

    def with_style(self, id: str) -> ParagraphBuilder:
        resolved = self._ctx.lookup_style(id)
        if resolved is None:
            return self  # unknown style → warning already recorded
        style = self._para.style
        object.__setattr__(style, "named_style", id)
        for key, value in resolved.para.items():
            object.__setattr__(style, key, value)
        # shading and the explicit-clear marker are mutually exclusive:
        # whichever the applied style provides wins, so drop the stale counterpart.
        if resolved.para.get("shading") is not None:
            object.__setattr__(style, "shading_cleared", None)
        elif resolved.para.get("shading_cleared"):
            object.__setattr__(style, "shading", None)
        if resolved.para.get("borders") is not None:
            object.__setattr__(style, "borders_cleared", None)
        elif resolved.para.get("borders_cleared"):
            object.__setattr__(style, "borders", None)
        char_keys = list(resolved.char.keys())
        for run in self._para.runs:
            for key, value in resolved.char.items():
                object.__setattr__(run.style, key, value)
            # Author-explicit like applyChar: record the keys so table-style baking
            # preserves a styled value that equals the resolved default (#45).
            self._mark_run_char_keys(run, char_keys)
        self._char_patch.update(resolved.char)
        return self

    def _push_run(self, run: Run) -> ParagraphBuilder:
        runs = list(self._para.runs)
        if len(runs) == 1 and runs[0].text == "":
            runs[0] = run
            object.__setattr__(self._para, "runs", tuple(runs))
            return self
        last = runs[-1] if runs else None
        if (
            last is not None
            and len(last.text) > 0
            and len(run.text) > 0
            and identical_styles(last.style, run.style)
        ):
            # The model's invariant is that adjacent equal-styled runs are merged on
            # every edit - builder output should be canonical from the start.
            object.__setattr__(last, "text", last.text + run.text)
            # Union the merged run's explicit-key provenance into the survivor.
            extra = self._ctx.explicit_char_keys.get(run)
            if extra:
                self._mark_run_char_keys(last, extra)
            return self
        runs.append(run)
        object.__setattr__(self._para, "runs", tuple(runs))
        return self

    def text(self, text: str, style: Mapping[str, Any] | None = None) -> ParagraphBuilder:
        return self._push_run(self._ctx.run(text, {**self._char_patch, **(style or {})}))

    def _apply_char(self, patch: Mapping[str, Any]) -> ParagraphBuilder:
        if not patch:
            return self  # e.g. effects({}) - nothing to do
        self._char_patch.update(patch)
        for run in self._para.runs:
            for key, value in patch.items():
                object.__setattr__(run.style, key, value)
            # Direct formatting applied to existing runs is author-explicit too -
            # record it so table-style baking preserves a value that equals the
            # default against a conflicting band (#45). Runs added LATER inherit
            # charPatch via ctx.run, which records their keys at creation.
            self._mark_run_char_keys(run, patch.keys())
        return self

    def _mark_run_char_keys(self, run: Run, keys: Any) -> None:
        """
        Each run owns its Set (minted in ctx.run / here), so chained formatting
        doesn't reallocate one per call.
        """
        prev = cast("set[str] | None", self._ctx.explicit_char_keys.get(run))
        if prev is not None:
            prev.update(keys)
            return
        self._ctx.explicit_char_keys.set(run, set(keys))

    def bold(self, on: bool = True) -> ParagraphBuilder:
        return self._apply_char({"bold": on})

    def italic(self, on: bool = True) -> ParagraphBuilder:
        return self._apply_char({"italic": on})

    def underline(
        self,
        on: bool = True,
        style: UnderlineStyle | None = None,
        color: str | None = None,
    ) -> ParagraphBuilder:
        patch: dict[str, Any] = {"underline": on}
        if on and style:
            patch["underline_style"] = style
        if on and color:
            patch["underline_color"] = color
        return self._apply_char(patch)

    def strikethrough(self, on: bool = True) -> ParagraphBuilder:
        return self._apply_char({"strikethrough": on})

    def effects(self, opts: EffectsOptions) -> ParagraphBuilder:
        patch: dict[str, Any] = {}
        if opts.double_strikethrough is not None:
            patch["double_strikethrough"] = opts.double_strikethrough
        if opts.position_px is not None:
            patch["position_px"] = opts.position_px
        if opts.width_scale_pct is not None:
            # OOXML w:w (and the import/export round-trip) only preserve a positive
            # percentage in 1..600; reject out-of-range values rather than author
            # state the .docx pipeline would silently drop. Warn-and-skip (not
            # throw) - the builder's uniform invalid-input contract.
            if opts.width_scale_pct <= 0 or opts.width_scale_pct > 600:
                self._ctx.warn(
                    "effects-width-scale-invalid",
                    ".effects({ widthScalePct }) must be in 1..600; ignored.",
                )
            else:
                patch["width_scale_pct"] = opts.width_scale_pct
        if opts.kerning_min_px is not None:
            patch["kerning_min_px"] = opts.kerning_min_px
        if opts.emphasis_mark is not None:
            patch["emphasis_mark"] = opts.emphasis_mark
        if opts.outline is not None:
            patch["outline"] = opts.outline
        if opts.shadow is not None:
            patch["shadow"] = opts.shadow
        if opts.emboss is not None:
            patch["emboss"] = opts.emboss
        if opts.imprint is not None:
            patch["imprint"] = opts.imprint
        if opts.snap_to_grid is not None:
            patch["snap_to_grid"] = opts.snap_to_grid
        if opts.border is not None:
            patch["run_border"] = opts.border
        if opts.fit_text_px is not None:
            # w:fitText is a positive width; a non-positive value would not round-trip.
            if opts.fit_text_px <= 0:
                self._ctx.warn(
                    "effects-fit-text-invalid",
                    ".effects({ fitTextPx }) must be greater than 0; ignored.",
                )
            else:
                patch["fit_text_px"] = opts.fit_text_px
        return self._apply_char(patch)

    def color(self, color_value: str) -> ParagraphBuilder:
        return self._apply_char({"color": color_value})

    def highlight(self, color_value: str) -> ParagraphBuilder:
        return self._apply_char({"highlight_color": color_value, "highlight_cleared": None})

    def clear_highlight(self) -> ParagraphBuilder:
        return self._apply_char({"highlight_color": None, "highlight_cleared": True})

    def font_size(self, px: float) -> ParagraphBuilder:
        return self._apply_char({"font_size_px": px})

    def font(self, family: str) -> ParagraphBuilder:
        return self._apply_char({"font_family": family})

    def font_complex_script(self, family: str) -> ParagraphBuilder:
        return self._apply_char({"font_family_complex_script": family})

    def font_east_asia(self, family: str) -> ParagraphBuilder:
        return self._apply_char({"font_family_east_asia": family})

    def lang(
        self, val: str | None = None, east_asia: str | None = None, bidi: str | None = None
    ) -> ParagraphBuilder:
        """
        Replaces any existing lang on the run; omitted fields are cleared.
        """
        patch: dict[str, Any] = {}
        if val is not None:
            patch["val"] = val
        if east_asia is not None:
            patch["east_asia"] = east_asia
        if bidi is not None:
            patch["bidi"] = bidi
        return self._apply_char({"lang": replace(_empty_lang(), **patch)})

    def link(self, url: str) -> ParagraphBuilder:
        return self._apply_char({"link": url})

    def _clear_char(self, key: str) -> ParagraphBuilder:
        self._char_patch.pop(key, None)
        for run in self._para.runs:
            object.__setattr__(run.style, key, None)
            # Not author-set - drop it from provenance (value-equality fallback).
            provenance = cast(
                "set[str] | None", self._ctx.explicit_char_keys.get(run)
            )
            if provenance is not None:
                provenance.discard(key)
        return self

    def superscript(self, on: bool = True) -> ParagraphBuilder:
        if on:
            return self._apply_char({"vertical_align": "super"})
        return self._clear_char("vertical_align")

    def subscript(self, on: bool = True) -> ParagraphBuilder:
        if on:
            return self._apply_char({"vertical_align": "sub"})
        return self._clear_char("vertical_align")

    def letter_spacing(self, px: float) -> ParagraphBuilder:
        return self._apply_char({"letter_spacing_px": px})

    def hidden(self, on: bool = True) -> ParagraphBuilder:
        if on:
            return self._apply_char({"hidden": True})
        return self._clear_char("hidden")

    def caps(self, on: bool = True) -> ParagraphBuilder:
        return self._apply_char({"caps": on})

    def small_caps(self, on: bool = True) -> ParagraphBuilder:
        return self._apply_char({"small_caps": on})

    def rtl(self, on: bool = True) -> ParagraphBuilder:
        if on:
            return self._apply_char({"rtl": True})
        return self._clear_char("rtl")

    def symbol(self, font: str, char_hex: str) -> ParagraphBuilder:
        cp = _parse_int_hex(char_hex)
        text = chr(cp) if cp is not None and cp > 0 and cp <= 0x10FFFF else "�"
        return self._push_run(
            self._ctx.run(
                text,
                {
                    **self._char_patch,
                    "font_family": f"{font}, sans-serif",
                    "symbol": SymbolGlyph(font=font, char=char_hex.upper()),
                },
            )
        )

    def char_style(self, id: str) -> ParagraphBuilder:
        sheet = self._ctx.doc.stylesheet
        definition = style_by_id(sheet, id) if sheet is not None else None
        # NamedStyle.type defaults to "paragraph" when absent - only an explicit
        # "character" style is a valid w:rStyle target.
        if sheet is None or definition is None or style_type(definition) != "character":
            self._ctx.warn(
                f'char-style-invalid:{id}',
                f'.charStyle("{id}") - no such character style '
                "(it is missing or a paragraph style); ignored.",
            )
            return self
        # The style is validated present above - resolve directly (lookupStyle would
        # redundantly re-run the styleById existence check).
        return self._apply_char({**resolve_style(sheet, id).char, "char_style_id": id})

    def inline_equation(
        self, latex: str, style: Mapping[str, Any] | None = None
    ) -> ParagraphBuilder:
        return self._push_run(
            self._ctx.run(
                "￼",
                {
                    **self._char_patch,
                    **(style or {}),
                    "equation": equation_from_latex(latex, False),
                },
            )
        )

    def inline_equation_mathml(
        self, mathml: str, style: Mapping[str, Any] | None = None
    ) -> ParagraphBuilder:
        return self._push_run(
            self._ctx.run(
                "￼",
                {
                    **self._char_patch,
                    **(style or {}),
                    "equation": equation_from_mathml(mathml, False),
                },
            )
        )

    # ---- inline fields ------------------------------------------------------

    def _emit_field(
        self,
        spec: FieldSpec,
        now: datetime | None = None,
        style: Mapping[str, Any] | None = None,
    ) -> ParagraphBuilder:
        doc = self._ctx.doc
        field_defs = doc.fields
        if field_defs is None:
            field_defs = {}
            object.__setattr__(doc, "fields", field_defs)
        fid = self._ctx.ids.next()
        field_defs[fid] = FieldDef(
            kind="builtin",
            id=fid,
            instruction=build_instruction(spec),
            name=field_name(spec),
            spec=spec,
        )
        out = evaluate_field(
            spec,
            self._ctx.char_default,
            FieldEvalCtx(now=now if now is not None else datetime.now()),
        )
        result_text = out.token if out.kind == "token" else "".join(r.text for r in out.runs)
        return self._push_run(
            self._ctx.run(
                result_text, {**self._char_patch, **(style or {}), "field_id": fid}
            )
        )

    def field(
        self,
        spec: FieldSpec,
        now: datetime | None = None,
        style: Mapping[str, Any] | None = None,
    ) -> ParagraphBuilder:
        return self._emit_field(spec, now, style)

    def page_field(
        self, num_fmt: PageNumFmt | None = None, style: Mapping[str, Any] | None = None
    ) -> ParagraphBuilder:
        spec: FieldSpec = FieldSpecPage(num_fmt=num_fmt) if num_fmt else FieldSpecPage()
        return self._emit_field(spec, style=style)

    def num_pages_field(
        self, num_fmt: PageNumFmt | None = None, style: Mapping[str, Any] | None = None
    ) -> ParagraphBuilder:
        spec: FieldSpec = (
            FieldSpecNumPages(num_fmt=num_fmt) if num_fmt else FieldSpecNumPages()
        )
        return self._emit_field(spec, style=style)

    def date_field(self, format: str = "M/d/yyyy", now: datetime | None = None) -> ParagraphBuilder:
        return self._emit_field(FieldSpecDate(format=format), now=now)

    def time_field(
        self, format: str = "h:mm AM/PM", now: datetime | None = None
    ) -> ParagraphBuilder:
        return self._emit_field(FieldSpecTime(format=format), now=now)

    def if_field(
        self, operand_a: str, op: IfOp, operand_b: str, if_true: str, if_false: str
    ) -> ParagraphBuilder:
        return self._emit_field(
            FieldSpecIf(
                operand_a=operand_a,
                op=op,
                operand_b=operand_b,
                true_runs=(self._ctx.run(if_true),),
                false_runs=(self._ctx.run(if_false),),
            )
        )

    def custom_field(
        self,
        instruction: str,
        result_text: str,
        name: str | None = None,
        style: Mapping[str, Any] | None = None,
    ) -> ParagraphBuilder:
        doc = self._ctx.doc
        field_defs = doc.fields
        if field_defs is None:
            field_defs = {}
            object.__setattr__(doc, "fields", field_defs)
        fid = self._ctx.ids.next()
        keyword = name if name is not None else re.split(r"\s+", instruction.strip())[0].upper()
        field_defs[fid] = FieldDef(kind="custom", id=fid, instruction=instruction, name=keyword)
        return self._push_run(
            self._ctx.run(
                result_text, {**self._char_patch, **(style or {}), "field_id": fid}
            )
        )

    def cross_reference(
        self,
        bookmark_name: str,
        kind: Literal["ref", "pageRef"] | None = None,
        result_text: str | None = None,
    ) -> ParagraphBuilder:
        resolved_kind = kind if kind is not None else "ref"
        spec: FieldSpec = (
            FieldSpecPageRef(bookmark=bookmark_name)
            if resolved_kind == "pageRef"
            else FieldSpecRef(bookmark=bookmark_name)
        )
        text = result_text
        if text is None:
            text = "1" if resolved_kind == "pageRef" else bookmark_name
        doc = self._ctx.doc
        field_defs = doc.fields
        if field_defs is None:
            field_defs = {}
            object.__setattr__(doc, "fields", field_defs)
        fid = self._ctx.ids.next()
        field_defs[fid] = FieldDef(
            kind="builtin",
            id=fid,
            instruction=build_instruction(spec),
            name=field_name(spec),
            spec=spec,
        )
        return self._push_run(
            self._ctx.run(text, {**self._char_patch, "field_id": fid})
        )

    # ---- inline content controls (SDT) --------------------------------------

    def _emit_sdt(
        self, props: SdtProps, text: str, style: Mapping[str, Any] | None = None
    ) -> ParagraphBuilder:
        doc = self._ctx.doc
        sdts = doc.sdts
        if sdts is None:
            sdts = {}
            object.__setattr__(doc, "sdts", sdts)
        sid = self._ctx.ids.next()
        sdts[sid] = props
        return self._push_run(
            self._ctx.run(
                text, {**self._char_patch, **(style or {}), "sdt_path": (sid,)}
            )
        )

    def content_control(
        self, props: SdtProps, text: str, style: Mapping[str, Any] | None = None
    ) -> ParagraphBuilder:
        return self._emit_sdt(props, text, style)

    def rich_text_control(
        self, text: str, alias: str | None = None, tag: str | None = None
    ) -> ParagraphBuilder:
        return self._emit_sdt(
            SdtProps(type="richText", alias=alias, tag=tag), text
        )

    def plain_text_control(
        self, text: str, alias: str | None = None, tag: str | None = None
    ) -> ParagraphBuilder:
        return self._emit_sdt(
            SdtProps(type="plainText", alias=alias, tag=tag), text
        )

    def checkbox(
        self,
        checked: bool,
        alias: str | None = None,
        tag: str | None = None,
        checked_symbol: SdtSymbol | None = None,
        unchecked_symbol: SdtSymbol | None = None,
    ) -> ParagraphBuilder:
        return self._emit_sdt(
            SdtProps(
                type="checkbox",
                checked=checked,
                alias=alias,
                tag=tag,
                checked_symbol=checked_symbol,
                unchecked_symbol=unchecked_symbol,
            ),
            "☒" if checked else "☐",
        )

    def drop_down(
        self, selected: str, items: Sequence[SdtListItem], alias: str | None = None,
        tag: str | None = None,
    ) -> ParagraphBuilder:
        return self._emit_sdt(
            SdtProps(
                type="dropDown", list_items=tuple(items), alias=alias, tag=tag
            ),
            selected,
        )

    def combo_box(
        self, selected: str, items: Sequence[SdtListItem], alias: str | None = None,
        tag: str | None = None,
    ) -> ParagraphBuilder:
        return self._emit_sdt(
            SdtProps(
                type="comboBox", list_items=tuple(items), alias=alias, tag=tag
            ),
            selected,
        )

    def date_control(
        self, text: str, date_format: str = "M/d/yyyy", alias: str | None = None,
        tag: str | None = None,
    ) -> ParagraphBuilder:
        return self._emit_sdt(
            SdtProps(type="date", date_format=date_format, alias=alias, tag=tag), text
        )

    # ---- footnotes + bookmarks ----------------------------------------------

    def _emit_note(
        self, kind: Literal["footnote", "endnote"], content: str | Callable[[StoryBuilder], None]
    ) -> ParagraphBuilder:
        doc = self._ctx.doc
        registry_name = "footnotes" if kind == "footnote" else "endnotes"
        notes = getattr(doc, registry_name)
        if notes is None:
            notes = {}
            object.__setattr__(doc, registry_name, notes)
        n = (
            self._ctx.next_footnote_number()
            if kind == "footnote"
            else self._ctx.next_endnote_number()
        )
        note_id = self._ctx.ids.next()
        if isinstance(content, str):
            paragraphs: tuple[Paragraph, ...] = (
                self._ctx.paragraph(
                    [self._ctx.run(content, {"font_size_px": 12.0})],
                    {"space_after_px": 0.0},
                ),
            )
        else:
            from solidwriting.formats.builder.story_builder import (
                StoryBuilder,  # local: avoids a cycle
            )

            blocks: list[Block] = []
            content(StoryBuilder(self._ctx, blocks))
            paragraphs = tuple(b for b in blocks if isinstance(b, Paragraph))
            if len(paragraphs) < len(blocks):
                label = "Footnote" if kind == "footnote" else "Endnote"
                self._ctx.warn(
                    f"{kind}-non-paragraph",
                    f"{label} bodies hold paragraphs only - non-paragraph blocks were dropped.",
                )
            if len(paragraphs) == 0:
                paragraphs = (self._ctx.paragraph([]),)
        notes[note_id] = paragraphs
        ref: dict[str, Any] = (
            {"footnote_ref": note_id} if kind == "footnote" else {"endnote_ref": note_id}
        )
        return self._push_run(
            self._ctx.run(
                str(n), {**ref, "vertical_align": "super", "font_size_px": 11.0}
            )
        )

    def footnote(self, content: str | Callable[[StoryBuilder], None]) -> ParagraphBuilder:
        return self._emit_note("footnote", content)

    def endnote(self, content: str | Callable[[StoryBuilder], None]) -> ParagraphBuilder:
        return self._emit_note("endnote", content)

    def bookmark(
        self, name: str, text: str, style: Mapping[str, Any] | None = None
    ) -> ParagraphBuilder:
        doc = self._ctx.doc
        bookmarks = doc.bookmarks
        if bookmarks is None:
            bookmarks = {}
            object.__setattr__(doc, "bookmarks", bookmarks)
        # The appended run adds exactly text.length - no second full-run-list scan.
        start = u16_len(text_of_runs(self._para.runs))
        self._push_run(self._ctx.run(text, {**self._char_patch, **(style or {})}))
        bookmarks[name] = BookmarkRange(
            start=DocPosition(block_id=self._para.id, offset=start),
            end=DocPosition(block_id=self._para.id, offset=start + u16_len(text)),
        )
        return self

    # ---- paragraph-level styling --------------------------------------------

    def align(self, align: ParaAlign) -> ParagraphBuilder:
        object.__setattr__(self._para.style, "align", align)
        # Author explicitly set align - record it (mirrors CellSpec.align in the
        # data path) so table-style baking preserves it even at the default (#45).
        prev = self._ctx.explicit_para_keys.get(self._para)
        keys = set(prev) if prev is not None else set()
        keys.add("align")
        self._ctx.explicit_para_keys.set(self._para, keys)
        return self

    def spacing(self, opts: SpacingOptions) -> ParagraphBuilder:
        style = self._para.style
        if opts.before is not None:
            object.__setattr__(style, "space_before_px", opts.before)
        if opts.after is not None:
            object.__setattr__(style, "space_after_px", opts.after)
        # Auto-spacing: bake the approximate auto value + set the flag.
        if opts.before_auto is not None:
            object.__setattr__(style, "space_before_auto", opts.before_auto)
            if opts.before_auto:
                object.__setattr__(style, "space_before_px", AUTO_PARA_SPACING_PX)
        if opts.after_auto is not None:
            object.__setattr__(style, "space_after_auto", opts.after_auto)
            if opts.after_auto:
                object.__setattr__(style, "space_after_px", AUTO_PARA_SPACING_PX)
        if opts.line_rule is not None:
            # A fixed rule is meaningless without its height; never store a half-set
            # rule (it would export as w:line="0" and disagree with layout).
            if opts.line_height_px is None:
                self._ctx.warn(
                    "spacing-line-height-missing",
                    "spacing with a fixed rule needs a line height; ignored.",
                )
            else:
                object.__setattr__(style, "line_rule", opts.line_rule)
                object.__setattr__(style, "line_height_px", opts.line_height_px)
        elif opts.line_height is not None:
            # Switching back to multiplier spacing - drop any earlier-set fixed
            # rule so call-order precedence holds.
            object.__setattr__(style, "line_rule", None)
            object.__setattr__(style, "line_height_px", None)
        if opts.line_height is not None:
            object.__setattr__(style, "line_height", opts.line_height)
        return self

    def indent(self, opts: IndentOptions) -> ParagraphBuilder:
        style = self._para.style
        if opts.left is not None:
            object.__setattr__(style, "indent_left_px", opts.left)
        if opts.right is not None:
            object.__setattr__(style, "indent_right_px", opts.right)
        if opts.first_line is not None:
            object.__setattr__(style, "indent_first_line_px", opts.first_line)
        return self

    def keep_with_next(self, on: bool = True) -> ParagraphBuilder:
        object.__setattr__(self._para.style, "keep_with_next", on)
        return self

    def keep_together(self, on: bool = True) -> ParagraphBuilder:
        object.__setattr__(self._para.style, "keep_lines_together", on)
        return self

    def contextual_spacing(self, on: bool = True) -> ParagraphBuilder:
        object.__setattr__(self._para.style, "contextual_spacing", on)
        return self

    def direction(self, dir: Literal["ltr", "rtl"]) -> ParagraphBuilder:
        object.__setattr__(self._para.style, "direction", dir)
        return self

    def outline_level(self, level: float) -> ParagraphBuilder:
        object.__setattr__(
            self._para.style, "outline_level", max(0, min(8, math.floor(level)))
        )
        return self

    def tab_stops(self, stops: Sequence[TabStop]) -> ParagraphBuilder:
        object.__setattr__(
            self._para.style,
            "tab_stops",
            tuple(sorted(stops, key=lambda stop: stop.pos_px)),
        )
        return self

    def borders(self, borders: ParaBorders) -> ParagraphBuilder:
        object.__setattr__(self._para.style, "borders", borders)
        # a concrete box supersedes an explicit clear
        object.__setattr__(self._para.style, "borders_cleared", None)
        return self

    def clear_borders(self) -> ParagraphBuilder:
        object.__setattr__(self._para.style, "borders", None)
        object.__setattr__(self._para.style, "borders_cleared", True)
        return self

    def shading(self, color_value: str) -> ParagraphBuilder:
        object.__setattr__(self._para.style, "shading", color_value)
        # a concrete fill supersedes an explicit clear
        object.__setattr__(self._para.style, "shading_cleared", None)
        return self

    def clear_shading(self) -> ParagraphBuilder:
        object.__setattr__(self._para.style, "shading", None)
        object.__setattr__(self._para.style, "shading_cleared", True)
        return self

    def list_item(self, list_id: str, level: float = 0) -> ParagraphBuilder:
        doc = self._ctx.doc
        lists = doc.lists
        if lists is None:
            lists = {}
            object.__setattr__(doc, "lists", lists)
        if list_id not in lists:
            self._ctx.warn(
                f"list-missing:{list_id}",
                f'List definition "{list_id}" is not in the document - '
                "a default bullet definition was registered under that id.",
            )
            lists[list_id] = replace(default_list_definition("bullet"), id=list_id)
        style = self._para.style
        object.__setattr__(
            style,
            "list",
            ParaListRef(list_id=list_id, level=max(0, min(8, math.floor(level)))),
        )
        # concrete membership supersedes an opt-out
        object.__setattr__(style, "list_cleared", None)
        return self

    def clear_list(self) -> ParagraphBuilder:
        object.__setattr__(self._para.style, "list", None)
        object.__setattr__(self._para.style, "list_cleared", True)
        return self

    def widow_control(self, on: bool = True) -> ParagraphBuilder:
        object.__setattr__(self._para.style, "widow_control", on)
        return self

    def suppress_line_numbers(self, on: bool = True) -> ParagraphBuilder:
        object.__setattr__(self._para.style, "suppress_line_numbers", on)
        return self

    def text_alignment(
        self, v: Literal["top", "center", "bottom", "baseline"]
    ) -> ParagraphBuilder:
        object.__setattr__(self._para.style, "text_alignment", v)
        return self

    def mirror_indents(self, on: bool = True) -> ParagraphBuilder:
        object.__setattr__(self._para.style, "mirror_indents", on)
        return self

    def adjust_right_ind(self, on: bool = True) -> ParagraphBuilder:
        object.__setattr__(self._para.style, "adjust_right_ind", on)
        return self

    def snap_to_grid(self, on: bool = True) -> ParagraphBuilder:
        object.__setattr__(self._para.style, "snap_to_grid", on)
        return self

    def suppress_auto_hyphens(self, on: bool = True) -> ParagraphBuilder:
        object.__setattr__(self._para.style, "suppress_auto_hyphens", on)
        return self

    def kinsoku(self, on: bool = True) -> ParagraphBuilder:
        object.__setattr__(self._para.style, "kinsoku", on)
        return self

    def overflow_punct(self, on: bool = True) -> ParagraphBuilder:
        object.__setattr__(self._para.style, "overflow_punct", on)
        return self

    def word_wrap(self, on: bool = True) -> ParagraphBuilder:
        object.__setattr__(self._para.style, "word_wrap", on)
        return self

    def top_line_punct(self, on: bool = True) -> ParagraphBuilder:
        object.__setattr__(self._para.style, "top_line_punct", on)
        return self

    def auto_space_de(self, on: bool = True) -> ParagraphBuilder:
        object.__setattr__(self._para.style, "auto_space_de", on)
        return self

    def auto_space_dn(self, on: bool = True) -> ParagraphBuilder:
        object.__setattr__(self._para.style, "auto_space_dn", on)
        return self

    def end(self) -> StoryBuilder:
        return self._parent

    # ---- delegated block-starting surface (pops this scope) -----------------

    def paragraph(
        self, text: str | None = None, style: Mapping[str, Any] | None = None
    ) -> ParagraphBuilder:
        return self._parent.paragraph(text, style)

    def table(
        self,
        arg: Sequence[Sequence[Any]] | Callable[[TableBuilder], None],
        opts: TableOptions | None = None,
    ) -> StoryBuilder:
        return self._parent.table(arg, opts)

    def image(self, src: Any, opts: ImageOptions) -> StoryBuilder:
        return self._parent.image(src, opts)

    def shape(self, preset: str, opts: Any) -> StoryBuilder:
        return self._parent.shape(preset, opts)

    def list(
        self, items: Sequence[str | ListItem], opts: ListOptions | None = None
    ) -> StoryBuilder:
        return self._parent.list(items, opts)

    def bullet_list(self, items: Sequence[str | ListItem]) -> StoryBuilder:
        return self._parent.bullet_list(items)

    def equation(self, latex: str, opts: EquationOptions | None = None) -> StoryBuilder:
        return self._parent.equation(latex, opts)

    def equation_mathml(
        self, mathml: str, opts: EquationOptions | None = None
    ) -> StoryBuilder:
        return self._parent.equation_mathml(mathml, opts)

    def numbered_list(self, items: Sequence[str | ListItem]) -> StoryBuilder:
        return self._parent.numbered_list(items)

    def page_break(self) -> StoryBuilder:
        return self._parent.page_break()

    def column_break(self) -> StoryBuilder:
        return self._parent.column_break()

    def bookmark_range(
        self, name: str, build: Callable[[StoryBuilder], None]
    ) -> StoryBuilder:
        return self._parent.bookmark_range(name, build)

    def content_control_range(
        self, props: SdtProps, build: Callable[[StoryBuilder], None]
    ) -> StoryBuilder:
        return self._parent.content_control_range(props, build)

    # ---- document-level delegators (only when the parent is the root builder)

    @property
    def _root(self) -> DocumentBuilder:
        return cast("DocumentBuilder", self._parent)

    def header(
        self, build: Callable[[StoryBuilder], None], opts: BandOptions | None = None
    ) -> Any:
        return self._root.header(build, opts)

    def footer(
        self, build: Callable[[StoryBuilder], None], opts: BandOptions | None = None
    ) -> Any:
        return self._root.footer(build, opts)

    def page_setup(self, setup: PageSetup) -> Any:
        return self._root.page_setup(setup)

    def style(self, def_: NamedStyle) -> Any:
        return self._root.style(def_)

    def build(self) -> Any:
        return self._root.build()

    def table_of_contents(self, opts: TocOptions | None = None) -> Any:
        return self._root.table_of_contents(opts)

    def section_break(self, opts: SectionBreakOptions | None = None) -> Any:
        return self._root.section_break(opts)

    def default_style(self, id: str) -> Any:
        return self._root.default_style(id)

    def list_definition(self, id: str, spec: ListDefinitionSpec) -> Any:
        return self._root.list_definition(id, spec)

    def table_style_preset(self, name: str, preset: TableStylePreset) -> Any:
        return self._root.table_style_preset(name, preset)

    def table_style(self, def_: TableStyle) -> Any:
        return self._root.table_style(def_)


def _empty_lang() -> Any:
    return RunLang()
