# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Lay out a document and render it to PDF bytes."""

from __future__ import annotations

import base64

from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.export_pages import _bookmark_positions, resolve_page_refs
from solidwriting.formats.export_types import ExportResult, ImageBytes
from solidwriting.formats.export_warnings import WarningSink
from solidwriting.formats.pdf.backend import create_document
from solidwriting.formats.pdf.font_resolver import (
    clear_custom_font_bytes,
    register_custom_font_bytes,
    resolve_font,
    segment_by_face,
)
from solidwriting.formats.pdf.paint_block import (
    DestRef,
    PaintCtx,
    PaintTextSegment,
    paint_block,
    paint_line_numbers,
)
from solidwriting.formats.pdf.pdf_accel import install_fast_base85
from solidwriting.formats.pdf.units import PT
from solidwriting.layout.clones import approximate_clone_for
from solidwriting.layout.custom_registry import (
    CustomFontPayload,
    FontsConfig,
    create_font_registry,
    default_font_registry,
    set_active_font_registry,
)
from solidwriting.layout.engine import LayoutEngineOptions, create_layout_engine
from solidwriting.layout.layout_tree import PlacedBlock
from solidwriting.layout.paint_style import (
    COLUMN_SEPARATOR_COLOR,
    FOOTNOTE_RULE_COLOR,
    FOOTNOTE_RULE_WIDTH_FRACTION,
    page_border_segments,
)
from solidwriting.model.document import Block, Document, Paragraph, TableBlock
from solidwriting.model.text import text_of_runs
from solidwriting.model.toc import detect_toc_headings

__all__ = ["run_pdf_export"]


def _has_toc_entries(doc: Document) -> bool:
    """Whether any paragraph carries a ``tocEntry``."""


    def scan(blocks: tuple[Block, ...]) -> bool:
        for b in blocks:
            if isinstance(b, Paragraph) and b.style.toc_entry is not None:
                return True
            if isinstance(b, TableBlock):
                for r in b.rows:
                    for c in r.cells:
                        if scan(c.blocks):
                            return True
        return False

    return scan(doc.blocks)


def _index_positions(
    blocks: tuple[PlacedBlock, ...],
    page_index: int,
    pos: dict[str, tuple[int, float]],
) -> None:
    """First-occurrence page index + top-Y (px) of every laid-out block (incl. cells).

    """
    for b in blocks:
        if b.block_id not in pos:
            pos[b.block_id] = (page_index, b.y)
        if b.table is not None:
            for row in b.table.rows:
                for cell in row.cells:
                    _index_positions(cell.blocks, page_index, pos)


def run_pdf_export(
    doc: Document,
    images: ImageBytes | None = None,
    fonts: CustomFontPayload | None = None,
    cjk: LayoutEngineOptions | None = None,
) -> ExportResult:
    """Render ``doc`` to a PDF (``bytes`` + deduplicated warnings).

    for the whole render so concurrent exports never share custom-font state,
    registers this job's custom defs+bytes and makes the registry active, then
    renders; the registry's bytes are dropped (and the process default
    restored) in ``finally``.
    """
    if images is None:
        images = {}
    font_reg = create_font_registry()
    try:
        # Inside the try so the finally still restores the active registry and clears
        # this job's bytes if register_custom_font_bytes throws on an invalid face.
        set_active_font_registry(font_reg)
        if fonts is not None:
            font_reg.register(
                FontsConfig(
                    disable_builtin=fonts.defs.disable_builtin,
                    fonts=fonts.defs.fonts,
                )
            )
            register_custom_font_bytes(fonts.faces)
        return _run_pdf_export_inner(doc, images, cjk, font_reg)
    finally:
        clear_custom_font_bytes(font_reg)
        set_active_font_registry(default_font_registry())


def _run_pdf_export_inner(
    doc: Document,
    images: ImageBytes,
    cjk_opts: LayoutEngineOptions | None,
    font_reg: object,
) -> ExportResult:
    install_measure_host()
    install_fast_base85()
    # Measure through the REAL font advances for this layout pass, not the
    # deterministic ``u16*size*0.5`` context: the editor host measures with a
    # font-backed context, so the deterministic formula paginates differently
    # (e.g. a private OOXML sample's export came out 9 pages where OOXML and the
    # editor both say 7). ``swap`` restores the prior injected context
    # afterwards so the layout suites, which pin the deterministic path,
    # never see this.
    # Paint already advances through ``segment_by_face``, so layout and
    # paint now agree on every reserved width.
    from solidwriting.formats.pdf.measure_context import PdfMeasureContext
    from solidwriting.layout.metrics import swap_measure_context

    prev_ctx = swap_measure_context(PdfMeasureContext())
    try:
        # layout() re-asserts font_reg + this job's CJK fallback/locale, so the whole
        # resolution span sees this job's config.
        engine = create_layout_engine(font_reg, cjk_opts)  # type: ignore[arg-type]
        tree = engine.layout(doc)
        from solidwriting.formats.recalc.recalc_toc import page_of_block_map, refresh_toc

        toc_refreshed = refresh_toc(doc, pages=page_of_block_map(tree))
        if toc_refreshed.changed:
            doc = toc_refreshed.doc
            tree = engine.layout(doc)
        # A stored field result goes stale when the document repaginates, so OOXML
        # refreshes PAGEREF results as it saves. Their page is only known after a
        # layout pass: when one has a stale result, rewrite it and lay out again
        # so the printed numbers match this PDF's own pagination.
        refreshed_doc = resolve_page_refs(doc, tree)
        if refreshed_doc is not None:
            # The refresh bumps the revision of every block it rewrote and touches
            # no other input, so the same engine re-measures just those blocks and
            # adopts the rest of its prior pass: 2.7s against 37.2s for a cold
            # engine on the OOXML part 3 corpus, with an identical tree.
            doc = refreshed_doc
            tree = engine.layout(doc)
    finally:
        swap_measure_context(prev_ctx)

    warnings = WarningSink()
    # autoFirstPage: false + compress: true. The
    # only resolves a base-14 name when a draw call selects it, and every draw
    # call selects a registered TTF first.
    pdf = create_document(compress=True)

    registered: set[str] = set()
    warned_substitutions: set[str] = set()
    warned_approximate: set[str] = set()

    def warn_substitution(family: str) -> None:
        if family not in warned_substitutions:
            warnings.warn("font-substituted", family)
            warned_substitutions.add(family)

    def warn_approximate(family: str) -> None:
        substitute = approximate_clone_for(family)
        if substitute is not None and family not in warned_approximate:
            warnings.warn("font-approximate-substitution", f"{family} -> {substitute}")
            warned_approximate.add(family)

    def font_name(family: str, bold: bool, italic: bool) -> str:
        r = resolve_font(family, bold, italic)
        if r.substituted:
            warn_substitution(family)
        else:
            warn_approximate(family)
        if r.file not in registered:
            pdf.register_font(r.file, r.bytes)
            registered.add(r.file)
        return r.file

    def text_segments(
        text: str, family: str, bold: bool, italic: bool
    ) -> tuple[PaintTextSegment, ...]:
        primary = resolve_font(family, bold, italic)
        if primary.substituted:
            warn_substitution(family)
        else:
            warn_approximate(family)
        if primary.file not in registered:
            pdf.register_font(primary.file, primary.bytes)
            registered.add(primary.file)
        out: list[PaintTextSegment] = []
        for seg in segment_by_face(
            text, primary, requested_family=family, bold=bold, italic=italic
        ):
            if seg.face.file not in registered:
                pdf.register_font(seg.face.file, seg.face.bytes)
                registered.add(seg.face.file)
            out.append(
                PaintTextSegment(
                    text=seg.text,
                    pdf_font_name=seg.face.file,
                    font=seg.face.font,
                    synth_bold=seg.face.synth_bold,
                    synth_italic=seg.face.synth_italic,
                )
            )
        return tuple(out)

    # --- internal navigation -------------------------------------------------
    # Targets = every bookmark-start block ∪ every TOC entry's heading. Each gets
    # a named destination at its top (keyed by blockId); TOC targets and "#anchor"
    # links resolve to those names so the PDF jumps like Ctrl+click in the editor.
    target_block_ids: set[str] = set()
    if doc.bookmarks:
        for bm in doc.bookmarks.values():
            target_block_ids.add(bm.start.block_id)
    for b in doc.blocks:
        if isinstance(b, Paragraph) and b.style.toc_entry is not None:
            target_block_ids.add(b.style.toc_entry.target_id)

    # First-occurrence page index + top-Y (px) of every laid-out block (incl. cells).
    pos: dict[str, tuple[int, float]] = {}
    for page in tree.pages:
        _index_positions(page.blocks, page.index, pos)

    bookmark_positions = _bookmark_positions(
        tree, {bookmark.start for bookmark in (doc.bookmarks or {}).values()}
    )
    bookmark_dests: dict[str, str] = {}
    dests_by_page: dict[int, list[tuple[str, float]]] = {}
    for name, bookmark in (doc.bookmarks or {}).items():
        bookmark_hit = bookmark_positions.get(bookmark.start)
        if bookmark_hit is None:
            continue
        key = f"bm_{name.encode('utf-8').hex()}"
        bookmark_dests[name] = key
        dests_by_page.setdefault(bookmark_hit[0], []).append((key, bookmark_hit[2]))

    def dest_name(block_id: str) -> str | None:
        if block_id in target_block_ids and block_id in pos:
            return f"b_{block_id}"
        return None

    def dest_name_ref(ref: DestRef) -> str | None:
        if ref.block_id:
            return dest_name(ref.block_id)
        return bookmark_dests.get(ref.anchor) if ref.anchor else None

    # Destinations grouped by the page they live on - registered while that page
    # is current (addNamedDestination anchors to pdf.page and ignores the CTM).
    for block_id in target_block_ids:
        hit = pos.get(block_id)
        if hit is None:
            continue
        dests_by_page.setdefault(hit[0], []).append((f"b_{block_id}", hit[1]))

    # The outline: headings nested by level, each with its own XYZ destination
    # bound while its page is current. Computed up front so the page loop can
    # register the keys; ``addOutlineEntry`` runs after every page exists.
    outline_entries = _outline_entries(doc, pos, dests_by_page)

    data_uri_cache: dict[str, bytes | None] = {}

    def resolve_image(src: str) -> bytes | None:
        raw = images.get(src)
        if raw is not None:
            return raw
        if src.startswith("data:") and ";base64," in src:
            if src in data_uri_cache:
                return data_uri_cache[src]
            try:
                decoded = base64.b64decode(src.split(";base64,", 1)[1], validate=False)
            except Exception:
                decoded = None
            data_uri_cache[src] = decoded or None
            return data_uri_cache[src]
        return None

    ctx = PaintCtx(
        doc=pdf,
        font=font_name,
        image=resolve_image,
        warn=warnings.warn,
        text_segments=text_segments,
        dest_name=dest_name_ref,
    )

    for page in tree.pages:
        pdf.add_page(page.width_px, page.height_px)
        # Register this page's named destinations (points; the writer flips y by page height).
        for name, y_px in dests_by_page.get(page.index, ()):
            pdf.add_named_destination(name, y_px)
        pdf.save()
        pdf.scale(PT)  # every subsequent draw is in document px

        pdf.rect(0, 0, page.width_px, page.height_px).fill(page.page_color_hex or "#ffffff")

        # page borders (w:pgBorders) - behind content, identical geometry to canvas.
        if page.page_borders:
            for s in page_border_segments(
                page.page_borders, page.width_px, page.height_px, page.margin_px
            ):
                pdf.line_width(s.width_px).stroke_color(s.color)
                if s.dash:
                    pdf.dash(s.dash[0], space=s.dash[1] if len(s.dash) > 1 else s.dash[0])
                else:
                    pdf.undash()
                pdf.move_to(s.x1, s.y1).line_to(s.x2, s.y2).stroke()
            pdf.undash()

        # Margin bands paint BEFORE the body, exactly like the editor canvas:
        # a behindDoc picture watermark lives in the header and must sit under
        # the body text, not over it (2025 ÖSYM report: painting the band last
        # blanked every black span under the watermark).
        if page.header:
            for hb in page.header:
                paint_block(ctx, hb)
        if page.footer:
            for fb in page.footer:
                paint_block(ctx, fb)

        for block in page.blocks:
            paint_block(ctx, block)

        # column separator rules (w:cols/@w:sep).
        if page.column_separators_x:
            pdf.undash().line_width(1).stroke_color(COLUMN_SEPARATOR_COLOR)
            for x in page.column_separators_x:
                pdf.move_to(x + 0.5, page.content_top_px).line_to(
                    x + 0.5, page.content_bottom_px
                ).stroke()

        for rule_y in (page.footnote_rule_y, page.endnote_rule_y):
            if rule_y is None:
                continue
            content_w = page.width_px - page.margin_px.left - page.margin_px.right
            pdf.undash().line_width(1).stroke_color(FOOTNOTE_RULE_COLOR)
            pdf.move_to(page.margin_px.left, rule_y + 0.5).line_to(
                page.margin_px.left + content_w * FOOTNOTE_RULE_WIDTH_FRACTION,
                rule_y + 0.5,
            ).stroke()

        if page.line_numbers:
            paint_line_numbers(ctx, page.line_numbers)

        pdf.restore()

    for title, key, level in outline_entries:
        pdf.outline(title, key, level, closed=False)

    blob = pdf.end()
    if not blob:
        raise OSError("PDF export produced 0 bytes")
    if not blob.startswith(b"%PDF"):
        raise OSError("PDF export produced an invalid document (missing %PDF header)")
    return ExportResult(bytes=blob, warnings=warnings.list())


def _outline_entries(
    doc: Document,
    pos: dict[str, tuple[int, float]],
    dests_by_page: dict[int, list[tuple[str, float]]],
) -> tuple[tuple[str, str, int], ...]:
    """Build the PDF outline (bookmarks panel): ``(title, key, level)`` per heading.

    destination key is bound on the heading's page while that page is current
    (reportlab's ``bookmarkPage`` anchors to the current page), so the entries
    are queued into ``dests_by_page`` here and emitted after every page exists.
    """
    headings = detect_toc_headings(doc, None, 9)
    if not headings:
        return ()
    entries: list[tuple[str, str, int]] = []
    stack: list[int] = []
    for heading in headings:
        hit = pos.get(heading.block.id)
        if hit is None:
            continue
        while stack and stack[-1] >= heading.level:
            stack.pop()
        title = text_of_runs(heading.block.runs).strip() or "(untitled)"
        key = f"o_{heading.block.id}"
        entries.append((title, key, len(stack)))
        dests_by_page.setdefault(hit[0], []).append((key, hit[1]))
        stack.append(heading.level)
    return tuple(entries)
