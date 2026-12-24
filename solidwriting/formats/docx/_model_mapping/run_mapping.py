# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Map DOCX run properties and per-run extras onto model runs and styles."""

from __future__ import annotations

from solidwriting.formats.docx._model_mapping.defaults import (
    _DEFAULT_CHAR_FIELDS,
    CHECKBOX_CHECKED_GLYPH,
    CHECKBOX_UNCHECKED_GLYPH,
    DEFAULT_CHAR,
    LinkResolver,
)
from solidwriting.formats.docx._model_mapping.mapper_base import _MapperBase
from solidwriting.formats.docx._model_mapping.style_mapping import apply_run_props
from solidwriting.formats.docx.types import IRRunProps
from solidwriting.model.document import CharStyle, Run


class _RunsMixin(_MapperBase):
    """Cached run-style construction and run mapping with link/note/SDT extras."""

    def _base_char_style(self, effective: IRRunProps) -> CharStyle:
        """Concrete CharStyle for the run-props layer alone (no per-run extras).

        Identity-memoized: identical resolved props always come back as the
        same object from the style resolver, so a `dict[int, ...]` keyed on
        ``id(effective)`` (holding a strong ref in the value tuple) hits for
        the majority of runs and skips the ~11us dict-build + apply + kwarg
        construction entirely.
        """
        cache = self._base_char_cache
        key = id(effective)
        hit = cache.get(key)
        if hit is not None and hit[0] is effective:
            return hit[1]
        style = dict(_DEFAULT_CHAR_FIELDS)
        apply_run_props(style, effective)
        if effective.size_half_points is None and self._unsized_size_px is not None:
            style["font_size_px"] = self._unsized_size_px
        out = CharStyle(**style)
        if len(cache) >= 16384:
            cache.clear()
        cache[key] = (effective, out)
        return out

    def _extra_char_style_for(
        self,
        effective: IRRunProps,
        sdt_path: tuple[str, ...] | None,
        field_id: str | None,
        url: str | None,
        text_nonempty: bool,
    ) -> CharStyle:
        """Concrete CharStyle for a run carrying per-run extras (memoized).

        The slow half of :meth:`_map_run` rebuilds the same style whenever resolved props
        repeat (schema sample: ~36k slow calls over a few hundred distinct extras), so key on
        ``id(effective)`` - the value tuple holds the strong ref and the hit path re-checks
        identity, as in ``_base_char_cache`` - plus every extra that shapes the output: the
        sdt path, the inline field id, the resolved link URL (body and bands parts resolve
        against different rels), and whether the text was non-empty at the checkbox branch (it
        """
        key = (id(effective), sdt_path, field_id, url, text_nonempty)
        hit = self._extra_char_cache.get(key)
        if hit is not None and hit[0] is effective:
            return hit[1]
        style = dict(_DEFAULT_CHAR_FIELDS)
        apply_run_props(style, effective)
        if effective.size_half_points is None and self._unsized_size_px is not None:
            style["font_size_px"] = self._unsized_size_px
        if effective.link_rel_id:
            if url:
                style["link"] = url
        elif effective.link_anchor:
            style["link"] = f"#{effective.link_anchor}"  # in-document bookmark
        if effective.footnote_id is not None:
            style["footnote_ref"] = f"fn{effective.footnote_id}"
            style["vertical_align"] = "super"
        if effective.endnote_id is not None:
            style["endnote_ref"] = f"en{effective.endnote_id}"
            style["vertical_align"] = "super"
        if sdt_path and len(sdt_path) > 0:
            style["sdt_path"] = tuple(sdt_path)
            sdt = self._sdts.get(sdt_path[-1])
            if sdt is not None and sdt.type == "checkbox" and text_nonempty:
                style["font_family"] = DEFAULT_CHAR.font_family
        if field_id:
            style["field_id"] = field_id  # inline built-in field result run
        if effective.style_id:
            # Character-style reference (w:rStyle) - kept for round-trip +
            # "what style?" UI; the concrete formatting is already baked above.
            style["char_style_id"] = effective.style_id
        out = CharStyle(**style)
        if len(self._extra_char_cache) >= 16384:
            self._extra_char_cache.clear()
        self._extra_char_cache[key] = (effective, out)
        return out

    def _map_run(
        self,
        raw_text: str,
        effective: IRRunProps,
        resolve_link: LinkResolver,
        sdt_path: tuple[str, ...] | None = None,
        field_id: str | None = None,
    ) -> Run:
        # "\t" is preserved - the layout engine positions it at the paragraph's tab
        # stops (or the default interval); no flattening to spaces.
        text = raw_text
        if (
            effective.link_rel_id is None
            and effective.link_anchor is None
            and effective.footnote_id is None
            and effective.endnote_id is None
            and not sdt_path
            and not field_id
            and not effective.style_id
        ):
            # No per-run extras: the concrete style is the memoized props layer.
            return Run(text=text, style=self._base_char_style(effective))
        # Externals first: text mutations run in HEAD's order and stay outside
        # the memo; the style build below is a pure function of its arguments.
        url = None
        if effective.link_rel_id:
            url = resolve_link(effective.link_rel_id)
            if not url:
                # Emitted at HEAD's position (before the text rewrites); the sink
                # dedupes by code, so every replay below is unobservable.
                self._warnings.add(
                    "links-unresolved",
                    "A hyperlink target could not be resolved and was dropped.",
                )
        if effective.footnote_id is not None:
            # The ref run's TEXT is its number (the engine paints it at page bottom);
            # numbers are sequential in document order, matching the editor's convention.
            text = self._footnote_number(effective.footnote_id)
        if effective.endnote_id is not None:
            # Same as footnotes, but the engine paints these at the document end.
            text = self._endnote_number(effective.endnote_id)
        # Captured before the glyph rewrite: the style's forced font family keys
        # on the pre-glyph text length, exactly as HEAD's branch order did.
        text_nonempty = len(text) > 0
        if sdt_path and len(sdt_path) > 0:
            # Checkbox glyphs arrive in symbol fonts (MS Gothic / Wingdings private
            # chars) - normalize to the Unicode glyphs the editor toggles between. A
            # checkbox is always a leaf control, so key on the innermost id.
            sdt = self._sdts.get(sdt_path[-1])
            if sdt is not None and sdt.type == "checkbox" and text_nonempty:
                text = CHECKBOX_CHECKED_GLYPH if sdt.checked else CHECKBOX_UNCHECKED_GLYPH
        style = self._extra_char_style_for(
            effective, sdt_path, field_id, url, text_nonempty
        )
        return Run(text=text, style=style)
