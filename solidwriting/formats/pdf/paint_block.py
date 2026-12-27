# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""PlacedBlock → PDF, the inverse of ``solidwriting.ui.renderer``.

The same baseline formula (``block.y + line.y + line.ascent``), sub/super
shifts, underline and strike offsets, grid colour, footnote-rule width and
leader dash patterns are used, so the PDF matches the canvas pixel for pixel
apart from metric-clone glyph shapes. Both pipelines use y-down, top-left
coordinates.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from unified_libs.math.layout.math_box import MathBox
from unified_libs.textprep import bridge_arabic_runs

from solidwriting.formats.pdf.canvas_to_pdf import WarnFn, render_custom_block_pdf
from solidwriting.formats.pdf.font_resolver import FontFace, has_rtl_script, is_rtl_run
from solidwriting.formats.pdf.measure_context import word_advance
from solidwriting.layout.block_registry import CustomBlockBox, get_block_type
from solidwriting.layout.clones import MATH_FONT_FAMILY
from solidwriting.layout.layout_tree import (
    LineBox,
    LineNumberLabel,
    PlacedBlock,
    PlacedImage,
    PlacedShape,
    PlacedTableCell,
)
from solidwriting.layout.paint_style import (
    DEFAULT_GRID_COLOR,
    IMAGE_PLACEHOLDER_COLOR,
    MATH_TEXT_COLOR,
    SUB_SUPER_SCALE,
    UNDERLINE_OFFSET_PX,
    BulletShape,
    RunPaint,
    bullet_shape_for,
    cell_border_dash,
    cell_border_width,
    decoration_thickness,
    double_border_gap,
    double_strike_offsets,
    double_underline_gap,
    leader_dash,
    leader_width,
    normalize_link_blue,
    para_decor_box,
    resolve_shape_paint,
    run_paint,
    run_vertical_shift,
    strike_offset,
    underline_plan,
    underline_wave_points,
    width_scale,
)
from solidwriting.layout.shape_effects import (
    ParsedGradientFill,
    ParsedPatternFill,
    gradient_endpoints,
    parse_shape_effect_xml,
    parse_shape_fill_xml,
    pattern_lines,
)
from solidwriting.model.document import (
    CellBorder,
    PathClose,
    PathCubicBezierTo,
    PathLineTo,
    PathMoveTo,
    ShapePath,
    ShapePreset,
)

__all__ = [
    "DestRef",
    "PaintCtx",
    "PaintTextSegment",
    "draw_bullet_shape",
    "draw_image",
    "draw_math_box_pdf",
    "paint_block",
    "paint_cell_borders",
    "paint_line",
    "paint_line_numbers",
    "paint_shape_pdf",
    "paint_underline_pdf",
    "placeholder_box",
    "stroke_cell_edge",
]


def _round_half_up(v: float) -> float:
    """Round halves toward positive infinity; Python's round is banker's."""
    return float(math.floor(v + 0.5))


def _raw_dash(dash: Sequence[float]) -> list[float]:
    """Dash lengths rounded to two decimals for the PDF content stream."""
    return [float(f"{d:.2f}") for d in dash]


def first_family(stack: str) -> str:
    parts = stack.split(",")
    return (parts[0] if parts else "sans-serif").strip()


@dataclass(frozen=True, slots=True)
class DestRef:

    block_id: str | None = None
    anchor: str | None = None


@dataclass(frozen=True, slots=True)
class PaintTextSegment:
    """One text segment drawn with a single face.

    ``font`` is the parsed face whose ``layout_advance`` drives the x advance.
    """

    text: str
    pdf_font_name: str
    font: FontFace
    synth_bold: bool = False
    synth_italic: bool = False


TextSegmentsFn = Callable[[str, str, bool, bool], tuple[PaintTextSegment, ...]]


@dataclass(frozen=True, slots=True)
class PaintCtx:
    """
    ``text_segments`` and ``dest_name`` are optional exactly as in
    only exercise non-text paint paths (markers, bullets) supply a minimal ctx,
    and ``paint_line`` falls back to a single-segment paint when
    ``text_segments`` is absent.
    """

    #: The PDF document being painted into.
    doc: Any
    #: Register (idempotently) the bundled face and return its PDF font name.
    font: Callable[[str, bool, bool], str]
    #: Image bytes for a src, or None if unresolved/unsupported.
    image: Callable[[str], bytes | None]
    warn: WarnFn
    #: Split text into face-homogeneous segments, registering every face used.
    text_segments: TextSegmentsFn | None = None
    #: Resolve a TOC target blockId or an in-document "#anchor" to a registered
    #: named-destination string, or None when the target doesn't exist.
    dest_name: Callable[[DestRef], str | None] | None = None


def paint_underline_pdf(
    doc: Any,
    x: float,
    y_top: float,
    width: float,
    font_size_px: float,
    rp: RunPaint,
) -> None:
    """Stroke a run's underline into the PDF.

    Single lines fill a thin rectangle; richer styles follow the shared plan
    (dashed and dotted approximations, double as two lines, wave as a sampled
    polyline).
    """
    if rp.underline_style == "single":
        doc.rect(x, y_top, width, decoration_thickness(font_size_px)).fill(rp.underline_color)
        return
    plan = underline_plan(rp.underline_style, font_size_px)
    y_center = y_top + plan.thickness / 2
    doc.save()
    doc.line_width(plan.thickness).stroke_color(rp.underline_color)
    # reportlab's setDash takes the whole array, so multi-segment patterns
    # (dotDash, dotDotDash) keep their full rhythm.
    if len(plan.dash) == 2:
        doc.dash(plan.dash[0], space=plan.dash[1])
    elif len(plan.dash) > 2:
        doc.dash(_raw_dash(plan.dash))
    if plan.wave:
        pts = underline_wave_points(x, y_center, width, font_size_px)
        doc.move_to(pts[0].x, pts[0].y)
        for p in pts[1:]:
            doc.line_to(p.x, p.y)
        doc.stroke()
    else:
        doc.move_to(x, y_center).line_to(x + width, y_center).stroke()
        if plan.double:
            dy = double_underline_gap(plan.thickness)
            doc.move_to(x, y_center + dy).line_to(x + width, y_center + dy).stroke()
    doc.undash()
    doc.restore()


def paint_line_numbers(ctx: PaintCtx, line_numbers: tuple[LineNumberLabel, ...]) -> None:
    """Paint a page's margin line numbers (w:lnNumType).

    right-aligned (``x`` is its left edge, ``baseline`` the text baseline), so
    this just selects the font and draws - the PDF counterpart of the canvas
    renderer's line-number pass.
    """
    doc = ctx.doc
    for ln in line_numbers:
        s = ln.style
        name = ctx.font(first_family(s.font_family), s.bold, s.italic)
        doc.font(name).font_size(s.font_size_px).fill_color(s.color).text(
            ln.text, ln.x, ln.baseline, line_break=False, baseline="alphabetic"
        )


def paint_block(ctx: PaintCtx, block: PlacedBlock) -> None:
    """Paint one placed block: image, custom content, table or paragraph."""
    doc = ctx.doc

    if block.image is not None:
        image = block.image
        data = ctx.image(image.src)
        width, height, clip, crop, rotation = (
            image.width,
            image.height,
            image.clip,
            image.crop,
            image.rotation,
        )
        if clip is not None:
            doc.save()
            doc.rect(clip.x, clip.y, clip.width, clip.height).clip()
        # Rotate the image about its box center (ImageBlock.rotation), paint
        # only. The rotation is in degrees about the given origin and composes
        # with the crop and cover clips below.
        if rotation:
            doc.save()
            doc.rotate(rotation, origin=(block.x + width / 2, block.y + height / 2))
        if data is not None:
            try:
                if crop is not None:
                    # The PDF path cannot source-crop, so clip to the box and
                    # scale up the full image until its visible
                    # [left,1-right]×[top,1-bottom] window fills it.
                    frac_w = max(0.0001, 1 - crop.left - crop.right)
                    frac_h = max(0.0001, 1 - crop.top - crop.bottom)
                    full_w = width / frac_w
                    full_h = height / frac_h
                    doc.save()
                    doc.rect(block.x, block.y, width, height).clip()
                    try:
                        draw_image(
                            doc,
                            data,
                            block.x - crop.left * full_w,
                            block.y - crop.top * full_h,
                            full_w,
                            full_h,
                        )
                    finally:
                        # Always pop the clip, even if draw_image raises on an
                        # undecodable image: otherwise the clip leaks and blanks the
                        # rest of the page (body, header, footer). The outer handler
                        # then draws the placeholder unclipped, which keeps an SVG
                        # image from painting a white-on-white page.
                        doc.restore()
                else:
                    draw_image(doc, data, block.x, block.y, width, height)
            except Exception:  # noqa: BLE001
                ctx.warn("image-format-unsupported", image.src)
                placeholder_box(ctx, block.x, block.y, width, height)
        else:
            # A linked ("Link to File") http(s) image is never downloaded - this
            # environment does no network fetch - so it neither embeds nor paints.
            # The model keeps ImageBlock.src as the http(s) URL for such linked
            # images (the layout tree keeps it verbatim), so detect it here and
            # report the code the editor shell watches for.
            target = image.src
            if target.lower().startswith(("http://", "https://")):
                ctx.warn("image-external-unfetchable", target)
            else:
                ctx.warn("image-not-found", image.src)
            placeholder_box(ctx, block.x, block.y, width, height)
        if rotation:
            doc.restore()
        if clip is not None:
            doc.restore()
        return

    if block.shape is not None:
        paint_placed_shape_pdf(ctx, block.shape, block.x, block.y)
        return

    if block.equation is not None:
        draw_math_box_pdf(
            ctx,
            block.equation.box,
            block.x,
            block.y + block.equation.baseline,
            MATH_TEXT_COLOR,
        )
        return

    if block.custom is not None:
        # Render the registered block's paint() through the PaintSurface-to-PDF
        # shim, the same paint used on screen. The type must be registered in
        # this export context. A `pdf: "raster"` type opts out of the vector
        # path; until a raster backend exists it reserves space and warns.
        btype = get_block_type(block.custom.custom_type)
        if btype is not None and btype.pdf != "raster":
            render_custom_block_pdf(
                ctx.doc,
                block.x,
                block.y,
                CustomBlockBox(width=block.custom.width, height=block.custom.height),
                btype,
                block.custom.data,
                lambda family, bold, italic: ctx.font(family, bold, italic),
                ctx.warn,
            )
            return
        # Unregistered here (no font registry was installed) or raster-only:
        # reserve the height and warn so the blank gap isn't a silent surprise.
        ctx.warn("custom-block-not-rendered", block.custom.custom_type)
        return

    if block.table is not None:
        rows = block.table.rows
        # 1) fills, 2) contents, 3) borders - so a neighbour's fill never clips a
        # shared edge that was already drawn.
        for row in rows:
            for cell in row.cells:
                if cell.shading:
                    doc.rect(cell.x, cell.y, cell.width, cell.height).fill(cell.shading)
        for row in rows:
            for cell in row.cells:
                clip = cell.content_clip
                if clip is not None:
                    doc.save()
                    doc.rect(clip.x, clip.y, clip.width, clip.height).clip()
                # Vertical text: rotate the cell's local content frame so the
                # PDF matches the canvas. Translate to the origin, then rotate;
                # both pipelines use y-down space and degrees, so the same angle
                # rotates the same way.
                rot = cell.rotation
                if rot is not None:
                    doc.save()
                    doc.translate(rot.origin_x, rot.origin_y)
                    doc.rotate(rot.angle * 180 / math.pi)
                for cb in cell.blocks:
                    paint_block(ctx, cb)
                if rot is not None:
                    doc.restore()
                if clip is not None:
                    doc.restore()
        for row in rows:
            for cell in row.cells:
                paint_cell_borders(ctx, cell)
        return

    # Paragraph shading (w:shd) - a fill behind the text box, beneath the runs.
    if block.para_decor is not None and block.para_decor.shading:
        decor = block.para_decor
        box = para_decor_box(block.x, block.y, decor)
        doc.rect(box.x, box.y, box.width, box.height).fill(decor.shading)

    # List marker - paint-only, first line's baseline in the hanging indent.
    first_line = block.lines[0] if block.lines else None
    if block.marker is not None and first_line is not None:
        marker = block.marker
        s = marker.style
        marker_baseline = (
            block.y + first_line.y + first_line.ascent + run_vertical_shift(s)
        )
        marker_size = (
            _round_half_up(s.font_size_px * SUB_SUPER_SCALE)
            if s.vertical_align
            else s.font_size_px
        )
        # The three default bullets render as vector shapes so ◦/▪ (absent from the
        # bundled Latin font subset) never draw as .notdef/tofu; everything else
        # (numbers, custom glyphs) paints as text. Mirrors the canvas renderer.
        shape = bullet_shape_for(marker.text, marker_size, marker.x, marker_baseline)
        if shape is not None:
            draw_bullet_shape(doc, shape, s.color)
        else:
            name = ctx.font(first_family(s.font_family), s.bold, s.italic)
            doc.font(name).font_size(marker_size).fill_color(s.color).text(
                marker.text, marker.x, marker_baseline, line_break=False, baseline="alphabetic"
            )

    # TOC decoration - page number + dot leader on its line.
    if block.toc is not None:
        toc = block.toc
        line = block.lines[toc.line_index] if toc.line_index < len(block.lines) else None
        if line is not None:
            baseline = block.y + line.y + line.ascent
            s = toc.style
            color = normalize_link_blue(s.color)
            name = ctx.font(first_family(s.font_family), s.bold, s.italic)
            doc.font(name).font_size(s.font_size_px).fill_color(color).text(
                toc.num_text, toc.num_x, baseline, line_break=False, baseline="alphabetic"
            )
            last_frag = line.fragments[-1] if line.fragments else None
            from_x = block.x + (
                last_frag.x + last_frag.width if last_frag else 0.0
            )
            if toc.leader_text:
                doc.font(name).font_size(s.font_size_px).fill_color(color).text(
                    toc.leader_text,
                    from_x,
                    baseline,
                    line_break=False,
                    baseline="alphabetic",
                )
        # Whole entry is a clickable GoTo to its heading (Ctrl+click in the editor).
        entry_dest = (
            ctx.dest_name(DestRef(block_id=toc.target_id)) if ctx.dest_name is not None else None
        )
        if entry_dest:
            for ln in block.lines:
                last = ln.fragments[-1] if ln.fragments else None
                right = (
                    max(block.x + last.x + last.width, toc.num_x)
                    if last is not None
                    else max(block.x, toc.num_x)
                )
                if right > block.x:
                    doc.go_to(block.x, block.y + ln.y, right - block.x, ln.height, entry_dest)

    for line in block.lines:
        baseline_y = block.y + line.y + line.ascent
        if line.leaders:
            for ld in line.leaders:
                doc.save()
                doc.line_width(leader_width(ld.font_size_px)).stroke_color(
                    normalize_link_blue(ld.color)
                )
                dash = leader_dash(ld.kind)
                if dash:
                    doc.dash(dash[0], space=dash[1])
                x0 = block.x + ld.x1
                doc.move_to(x0, baseline_y).line_to(block.x + ld.x2, baseline_y).stroke()
                doc.undash().restore()
        paint_line(ctx, block, line, baseline_y)

    # Paragraph border box (w:pBdr) - over the shading and text, like cell edges.
    # `between` is not drawn for a standalone paragraph (matches the canvas renderer).
    if block.para_decor is not None and block.para_decor.borders is not None:
        decor = block.para_decor
        borders = block.para_decor.borders
        # Box expanded outward by the border-to-text padding (paraDecorBox), so the
        # rules sit outside the glyphs - identical to the canvas renderer.
        box = para_decor_box(block.x, block.y, decor)
        x = box.x
        y_top = box.y
        x_right = box.x + box.width
        y_bottom = box.y + box.height
        stroke_cell_edge(ctx, borders.top, x, y_top, x_right, y_top, 0, 1)
        stroke_cell_edge(ctx, borders.bottom, x, y_bottom, x_right, y_bottom, 0, -1)
        stroke_cell_edge(ctx, borders.left, x, y_top, x, y_bottom, 1, 0)
        stroke_cell_edge(ctx, borders.right, x_right, y_top, x_right, y_bottom, -1, 0)


def draw_math_box_pdf(
    ctx: PaintCtx,
    box: MathBox,
    origin_x: float,
    baseline_y: float,
    color: str,
) -> None:
    """Paint a math box at an absolute origin and baseline."""
    doc = ctx.doc
    family = first_family(MATH_FONT_FAMILY)
    for r in box.rules:
        doc.rect(origin_x + r.x, baseline_y + r.y, r.w, r.h).fill(color)
    for g in box.glyphs:
        name = ctx.font(family, g.bold, g.italic)
        if g.scale_x != 1.0:
            doc.save().scale(
                g.scale_x, 1.0, origin=(origin_x + g.x, baseline_y + g.y)
            )
            doc.font(name).font_size(g.size_px).fill_color(color).text(
                g.text,
                origin_x + g.x,
                baseline_y + g.y,
                line_break=False,
                baseline="alphabetic",
            )
            doc.restore()
            continue
        doc.font(name).font_size(g.size_px).fill_color(color).text(
            g.text, origin_x + g.x, baseline_y + g.y, line_break=False, baseline="alphabetic"
        )


def paint_line(
    ctx: PaintCtx,
    block: PlacedBlock,
    line: LineBox,
    baseline_y: float,
) -> None:
    doc = ctx.doc
    frag_texts = (
        bridge_arabic_runs([f.text for f in line.fragments])
        if len(line.fragments) > 1
        else tuple(f.text for f in line.fragments)
    )
    for frag_idx, frag in enumerate(line.fragments):
        inline = frag.style.inline_image
        if inline is not None:
            # Reuse the image block path for cropping, rotation and diagnostics.
            # An inline image sits on the text baseline, even when an exact line
            # height places part of it outside the line box.
            x = block.x + frag.x
            y = baseline_y - inline.height_px
            paint_block(
                ctx,
                PlacedBlock(
                    block_id=frag.block_id,
                    x=x,
                    y=y,
                    first_line_index=0,
                    lines=(),
                    image=PlacedImage(
                        src=inline.src,
                        width=inline.width_px,
                        height=inline.height_px,
                        crop=inline.crop,
                        rotation=inline.rotation,
                    ),
                ),
            )
            link = frag.style.link
            if link and run_paint(frag.style).external_link:
                doc.link(x, y, inline.width_px, inline.height_px, link)
            elif link and link.startswith("#"):
                name = ctx.dest_name(DestRef(anchor=link[1:])) if ctx.dest_name else None
                if name:
                    doc.go_to(x, y, inline.width_px, inline.height_px, name)
            continue
        # Equation fragments paint the math box regardless of their (sentinel) text -
        # check before the empty-text skip. Mirror the run path so a styled or
        # hyperlinked inline equation keeps its highlight, color, rules, and link.
        if frag.equation is not None:
            s = frag.style
            x = block.x + frag.x
            if s.highlight_color:
                doc.rect(x, block.y + line.y, frag.width, line.height).fill(s.highlight_color)
            rp = run_paint(s)
            draw_math_box_pdf(ctx, frag.equation, x, baseline_y, rp.color)
            th = decoration_thickness(s.font_size_px)
            if rp.underline:
                paint_underline_pdf(
                    doc, x, baseline_y + UNDERLINE_OFFSET_PX, frag.width, s.font_size_px, rp
                )
            if rp.strike:
                doc.rect(
                    x, baseline_y + strike_offset(s.font_size_px), frag.width, th
                ).fill(rp.color)
            if rp.external_link and s.link:
                doc.link(x, block.y + line.y, frag.width, line.height, s.link)
            elif s.link is not None and s.link.startswith("#"):
                name = (
                    ctx.dest_name(DestRef(anchor=s.link[1:]))
                    if ctx.dest_name is not None
                    else None
                )
                if name:
                    doc.go_to(x, block.y + line.y, frag.width, line.height, name)
            continue
        if len(frag.text) == 0:
            continue
        s = frag.style
        x = block.x + frag.x
        # sub/super shift + explicit w:position raise/lower, folded together.
        v_shift = run_vertical_shift(s)
        # Sub/super are measured (and so must paint) at the scaled size.
        if s.vertical_align:
            size_px = _round_half_up(s.font_size_px * SUB_SUPER_SCALE)
        else:
            size_px = s.font_size_px

        if s.highlight_color:
            doc.rect(x, block.y + line.y, frag.width, line.height).fill(s.highlight_color)

        rp = run_paint(s)
        # Character width scaling (w:w): the fragment box already reserves the scaled
        # advance, so stretch the glyphs horizontally about the fragment's left edge.
        w_scale = width_scale(s)

        # Per-glyph fallback: split the fragment text into face-homogeneous segments
        # so characters the primary face lacks are rendered from a fallback face
        # (StixTwoMath covers ✓ U+2713, ☒ U+2612, etc.). Both measure
        # (measure_context) and paint use segment_by_face so reserved widths match
        # painted positions.
        if ctx.text_segments is not None:
            frag_text = frag_texts[frag_idx]
            segs = ctx.text_segments(frag_text, first_family(s.font_family), s.bold, s.italic)
            # Apply wScale once around all segments - the scale origin is the fragment's
            # left edge (x) so every segment's logical advance maps to the right visual x.
            if w_scale != 1:
                doc.save().scale(w_scale, 1, origin=(x, baseline_y + v_shift))
            word_spacing_px = frag.word_spacing_px if frag.word_spacing_px is not None else 0
            cur_x = x
            for seg in segs:
                apply_kern = s.kerning_min_px is not None and size_px >= s.kerning_min_px
                has_lig = bool(s.ligatures and s.ligatures != "none")
                seg_advance = word_advance(
                    seg.font,
                    seg.text,
                    size_px,
                    kerning_min_px=s.kerning_min_px,
                    ligatures=s.ligatures,
                )
                rtl_seg = has_rtl_script(seg.text)
                if rtl_seg or apply_kern or has_lig:
                    from solidwriting.formats.pdf._shaped_text import opentype_features

                    ot_features = (
                        opentype_features(apply_kerning=apply_kern, ligatures=s.ligatures)
                        if (apply_kern or has_lig)
                        else None
                    )
                    doc.font(seg.pdf_font_name).font_size(size_px).fill_color(rp.color).shaped_text(
                        seg.text,
                        cur_x,
                        baseline_y + v_shift,
                        rtl=is_rtl_run(seg.text) if rtl_seg else False,
                        word_spacing=word_spacing_px,
                        features=ot_features,
                        synth_bold=seg.synth_bold,
                        synth_italic=seg.synth_italic,
                    )
                elif not word_spacing_px and " " in seg.text:
                    parts = seg.text.split(" ")
                    pen = 0.0
                    compiled: list[tuple[float, str]] = []
                    for idx, part in enumerate(parts):
                        if part:
                            compiled.append((cur_x + pen, part))
                        pen += word_advance(seg.font, part, size_px)
                        if idx != len(parts) - 1:
                            pen += word_advance(seg.font, " ", size_px)
                    doc.font(seg.pdf_font_name).font_size(size_px).fill_color(rp.color).text_sequence(
                        compiled,
                        baseline_y + v_shift,
                        baseline="alphabetic",
                        synth_bold=seg.synth_bold,
                        synth_italic=seg.synth_italic,
                    )
                else:
                    doc.font(seg.pdf_font_name).font_size(size_px).fill_color(rp.color).text(
                        seg.text,
                        cur_x,
                        baseline_y + v_shift,
                        line_break=False,
                        baseline="alphabetic",
                        word_spacing=word_spacing_px,
                        synth_bold=seg.synth_bold,
                        synth_italic=seg.synth_italic,
                    )
                # Advance by the glyph width plus the per-space word spacing,
                # which is added to every U+0020. Otherwise a segment with
                # spaces leaves the next fallback segment shifted too far left.
                space_count = seg.text.count(" ") if word_spacing_px else 0
                cur_x += seg_advance + space_count * word_spacing_px
            if w_scale != 1:
                doc.restore()
        else:
            # Fallback for minimal PaintCtx (tests that don't supply text_segments).
            name = ctx.font(first_family(s.font_family), s.bold, s.italic)
            if w_scale != 1:
                doc.save().scale(w_scale, 1, origin=(x, baseline_y + v_shift))
            doc.font(name).font_size(size_px).fill_color(rp.color).text(
                frag.text,
                x,
                baseline_y + v_shift,
                line_break=False,
                baseline="alphabetic",
                word_spacing=frag.word_spacing_px if frag.word_spacing_px is not None else 0,
            )
            if w_scale != 1:
                doc.restore()

        th = decoration_thickness(s.font_size_px)
        if rp.underline:
            paint_underline_pdf(
                doc,
                x,
                baseline_y + v_shift + UNDERLINE_OFFSET_PX,
                frag.width,
                s.font_size_px,
                rp,
            )
        if rp.strike:
            doc.rect(
                x, baseline_y + v_shift + strike_offset(s.font_size_px), frag.width, th
            ).fill(rp.color)
        # Double strikethrough (w:dstrike): two rules straddling the single-strike line.
        if s.double_strikethrough:
            for off in double_strike_offsets(s.font_size_px):
                doc.rect(x, baseline_y + v_shift + off, frag.width, th).fill(rp.color)
        if rp.external_link and s.link:
            # Clickable annotation over the run's line box.
            doc.link(x, block.y + line.y, frag.width, line.height, s.link)
        elif s.link is not None and s.link.startswith("#"):
            # In-document anchor (cross-reference / hyperlinked TOC entry): GoTo the
            # resolved heading instead of an external URI.
            name = ctx.dest_name(DestRef(anchor=s.link[1:])) if ctx.dest_name is not None else None
            if name:
                doc.go_to(x, block.y + line.y, frag.width, line.height, name)


def placeholder_box(ctx: PaintCtx, x: float, y: float, w: float, h: float) -> None:
    ctx.doc.rect(x, y, w, h).fill(IMAGE_PLACEHOLDER_COLOR)


def shape_path_pdf(
    doc: Any,
    preset: ShapePreset,
    x: float,
    y: float,
    w: float,
    h: float,
) -> None:
    """Trace a preset geometry into the PDF path inside the box.

    Coordinates are scaled to the box proportions, so screen and export match.
    The path is retraced for each fill or stroke.
    """

    def poly(pts: Sequence[tuple[float, float]]) -> None:
        doc.move_to(pts[0][0], pts[0][1])
        for p in pts[1:]:
            doc.line_to(p[0], p[1])
        doc.close_path()

    if preset == "ellipse":
        doc.ellipse(x + w / 2, y + h / 2, w / 2, h / 2)
        return
    if preset == "line":
        doc.move_to(x, y).line_to(x + w, y + h)
        return
    if preset == "roundRect":
        doc.rounded_rect(x, y, w, h, min(w, h) * 0.18)
        return
    if preset == "triangle":
        poly([(x + w / 2, y), (x + w, y + h), (x, y + h)])
        return
    if preset == "diamond":
        poly([(x + w / 2, y), (x + w, y + h / 2), (x + w / 2, y + h), (x, y + h / 2)])
        return
    if preset == "rightArrow":
        head = min(0.4 * w, w)
        t = y + h * 0.25
        b = y + h * 0.75
        poly(
            [
                (x, t),
                (x + w - head, t),
                (x + w - head, y),
                (x + w, y + h / 2),
                (x + w - head, y + h),
                (x + w - head, b),
                (x, b),
            ]
        )
        return
    if preset == "leftArrow":
        head = min(0.4 * w, w)
        t = y + h * 0.25
        b = y + h * 0.75
        poly(
            [
                (x + w, t),
                (x + head, t),
                (x + head, y),
                (x, y + h / 2),
                (x + head, y + h),
                (x + head, b),
                (x + w, b),
            ]
        )
        return
    if preset == "pentagon":
        poly(
            [
                (x + w / 2, y),
                (x + w, y + h * 0.38),
                (x + w * 0.82, y + h),
                (x + w * 0.18, y + h),
                (x, y + h * 0.38),
            ]
        )
        return
    if preset == "hexagon":
        poly(
            [
                (x + w * 0.25, y),
                (x + w * 0.75, y),
                (x + w, y + h / 2),
                (x + w * 0.75, y + h),
                (x + w * 0.25, y + h),
                (x, y + h / 2),
            ]
        )
        return
    if preset == "star5":
        cx = x + w / 2
        cy = y + h / 2
        pts: list[tuple[float, float]] = []
        for i in range(10):
            ang = -math.pi / 2 + (i * math.pi) / 5
            rx = (0.5 if i % 2 == 0 else 0.38) * w
            ry = (0.5 if i % 2 == 0 else 0.38) * h
            pts.append((cx + rx * math.cos(ang), cy + ry * math.sin(ang)))
        poly(pts)
        return
    if preset == "parallelogram":
        poly([(x + w * 0.25, y), (x + w, y), (x + w * 0.75, y + h), (x, y + h)])
        return
    if preset == "trapezoid":
        poly([(x + w * 0.25, y), (x + w * 0.75, y), (x + w, y + h), (x, y + h)])
        return
    if preset == "upArrow":
        head = min(0.4 * h, h)
        left = x + w * 0.25
        right = x + w * 0.75
        poly(
            [
                (left, y + h),
                (left, y + head),
                (x, y + head),
                (x + w / 2, y),
                (x + w, y + head),
                (right, y + head),
                (right, y + h),
            ]
        )
        return
    if preset == "downArrow":
        head = min(0.4 * h, h)
        left = x + w * 0.25
        right = x + w * 0.75
        poly(
            [
                (left, y),
                (left, y + h - head),
                (x, y + h - head),
                (x + w / 2, y + h),
                (x + w, y + h - head),
                (right, y + h - head),
                (right, y),
            ]
        )
        return
    doc.rect(x, y, w, h)


def custom_path_pdf(
    doc: Any,
    path: ShapePath,
    x: float,
    y: float,
    w: float,
    h: float,
) -> None:
    """Trace a freeform custom geometry into the PDF path.

    Coordinates fit the box, matching the canvas path trace. Retraced per
    fill or stroke like the preset path helper.
    """
    for seg in path.segments:
        if isinstance(seg, PathMoveTo):
            doc.move_to(x + seg.x * w, y + seg.y * h)
        elif isinstance(seg, PathLineTo):
            doc.line_to(x + seg.x * w, y + seg.y * h)
        elif isinstance(seg, PathCubicBezierTo):
            doc.bezier_curve_to(
                x + seg.x1 * w,
                y + seg.y1 * h,
                x + seg.x2 * w,
                y + seg.y2 * h,
                x + seg.x * w,
                y + seg.y * h,
            )
        elif isinstance(seg, PathClose):
            doc.close_path()


def paint_shape_pdf(
    doc: Any,
    shape: PlacedShape,
    x: float,
    y: float,
    *,
    picture_fill: bytes | None = None,
    picture_fill_src: str | None = None,
    warn: WarnFn | None = None,
) -> None:
    """Draw a placed drawing shape's geometry into its box at (x,y).

    paintShapeCanvas: fill, then the (optionally dashed) stroke, about the box
    center when rotated. A custom freeform path is traced when present; otherwise
    the preset (line is the box diagonal, OOXML prst="line").
    """
    paint = resolve_shape_paint(shape)
    fill = paint.fill
    stroke = paint.stroke
    w = shape.width
    h = shape.height

    def trace() -> None:
        if shape.custom is not None:
            custom_path_pdf(doc, shape.custom, x, y, w, h)
        else:
            shape_path_pdf(doc, shape.preset, x, y, w, h)

    doc.save()
    try:
        if shape.rotation:
            doc.rotate(shape.rotation, origin=(x + w / 2, y + h / 2))
        has_interior = shape.custom is not None or shape.preset != "line"
        shadow = parse_shape_effect_xml(shape.effect_extra_xml) if has_interior else None
        if shadow is not None:
            doc.save()
            try:
                doc.translate(shadow.dx_px, shadow.dy_px)
                doc.fill_opacity(shadow.alpha)
                trace()
                doc.fill(shadow.color)
            finally:
                doc.restore()
        picture_painted = False
        if picture_fill is not None and has_interior:
            doc.save()
            try:
                trace()
                doc.clip()
                draw_image(doc, picture_fill, x, y, w, h)
                picture_painted = True
            except Exception:  # noqa: BLE001 - retain the ordinary shape-fill fallback
                if warn is not None and picture_fill_src is not None:
                    warn("image-format-unsupported", picture_fill_src)
            finally:
                doc.restore()
        extra_painted = False
        if has_interior and not picture_painted and shape.fill_extra_xml:
            extra_fill = parse_shape_fill_xml(shape.fill_extra_xml)
            if isinstance(extra_fill, ParsedGradientFill):
                if extra_fill.kind == "radial":
                    cx, cy = x + w * 0.5, y + h * 0.5
                    rad = max(0.5, math.hypot(w * 0.5, h * 0.5))
                    grad = doc.radial_gradient(cx, cy, 0.0, cx, cy, rad)
                else:
                    gx0, gy0, gx1, gy1 = gradient_endpoints(extra_fill.angle_deg, x, y, w, h)
                    grad = doc.linear_gradient(gx0, gy0, gx1, gy1)
                for stop in extra_fill.stops:
                    col = stop.color
                    if stop.alpha < 0.999 and len(col) == 7 and col.startswith("#"):
                        r, g, b = int(col[1:3], 16), int(col[3:5], 16), int(col[5:7], 16)
                        col = f"rgba({r},{g},{b},{stop.alpha:.4f})"
                    grad.stop(stop.offset, col)
                trace()
                doc.fill(grad)
                extra_painted = True
            elif isinstance(extra_fill, ParsedPatternFill):
                trace()
                doc.fill(extra_fill.bg_color)
                doc.save()
                try:
                    trace()
                    doc.clip()
                    doc.line_width(0.75)
                    for lx1, ly1, lx2, ly2 in pattern_lines(extra_fill.preset, x, y, w, h):
                        doc.move_to(lx1, ly1).line_to(lx2, ly2).stroke(extra_fill.fg_color)
                finally:
                    doc.restore()
                extra_painted = True
        if fill is not None and has_interior and not picture_painted and not extra_painted:
            trace()
            doc.fill(fill)
        if stroke is not None:
            trace()
            doc.line_width(stroke.width_px)
            if len(stroke.dash) == 2:
                doc.dash(stroke.dash[0], space=stroke.dash[1])
            elif len(stroke.dash) > 2:
                doc.dash(_raw_dash(stroke.dash))
            doc.stroke(stroke.color)
            doc.undash()
    finally:
        doc.restore()


def paint_placed_shape_pdf(ctx: PaintCtx, shape: PlacedShape, x: float, y: float) -> None:
    """Paint a placed drawing shape at (x,y).

    ``children``) recurses into its members (each already offset into the box); a
    leaf paints its preset geometry and its text box body - editable for a
    top-level shape, read-only when cell-nested - (clipped + translated into the
    local text frame). Recursive so nested groups compose. Mirrors the canvas
    painter, minus the on-screen overflow indicator (an editor hint, not printed
    output).
    """
    doc = ctx.doc
    if shape.children is not None:
        if not shape.children:
            return
        # A rotated group turns the whole child cluster about the group-box center.
        rot = shape.rotation
        if rot:
            doc.save().rotate(rot, origin=(x + shape.width / 2, y + shape.height / 2))
        for c in shape.children:
            paint_placed_shape_pdf(ctx, c.shape, x + c.x, y + c.y)
        if rot:
            doc.restore()
        return
    picture_fill: bytes | None = None
    fill_src = shape.fill_image_src
    if (
        shape.fill_image_stretch
        and fill_src is not None
        and (shape.custom is not None or shape.preset != "line")
    ):
        picture_fill = ctx.image(fill_src)
        if picture_fill is None:
            ctx.warn("image-not-found", fill_src)
    paint_shape_pdf(
        doc,
        shape,
        x,
        y,
        picture_fill=picture_fill,
        picture_fill_src=fill_src,
        warn=ctx.warn,
    )
    # Text box body - editable for a top-level shape, read-only when cell-nested
    # (mirrors canvas). When the shape is rotated, the text
    # rotates WITH the geometry about the box center (same transform paintShapePdf
    # applies) - the sub-flow layout stays in the local frame; rotation is paint-only.
    text = shape.text
    if text is not None and len(text.blocks) > 0:
        doc.save()
        if shape.rotation:
            doc.rotate(shape.rotation, origin=(x + shape.width / 2, y + shape.height / 2))
        doc.rect(x, y, shape.width, shape.height).clip()
        doc.translate(x + text.offset_x, y + text.offset_y)
        for cb in text.blocks:
            paint_block(ctx, cb)
        doc.restore()


def draw_bullet_shape(doc: Any, shape: BulletShape, color: str) -> None:
    """Draw a default-bullet marker as a vector shape (disc / ring / square).

    renderer's paintBulletShape - both consume the same BulletShape so a bullet
    looks identical on screen and in the export.
    """
    if shape.kind == "square":
        doc.rect(shape.x, shape.y, shape.size, shape.size).fill(color)
    elif shape.kind == "ring":
        doc.save().line_width(shape.line_width).circle(
            shape.cx, shape.cy, shape.r
        ).stroke(color).restore()
    else:
        doc.circle(shape.cx, shape.cy, shape.r).fill(color)


def draw_image(
    doc: Any,
    buf: bytes,
    x: float,
    y: float,
    w: float,
    h: float,
) -> None:
    """Draw an image at (x, y) sized (w, h).
     in this module's docstring; reportlab decodes JPEG colourspaces
    correctly on its own)."""
    doc.image(buf, x, y, w, h)


def paint_cell_borders(ctx: PaintCtx, cell: PlacedTableCell) -> None:
    doc = ctx.doc
    x, y, w, h = cell.x, cell.y, cell.width, cell.height
    if cell.borders is None:
        doc.undash().line_width(1).stroke_color(DEFAULT_GRID_COLOR)
        doc.rect(x + 0.5, y + 0.5, w, h).stroke()
        return
    borders = cell.borders
    stroke_cell_edge(ctx, borders.top, x, y, x + w, y, 0, 1)
    stroke_cell_edge(ctx, borders.bottom, x, y + h, x + w, y + h, 0, -1)
    stroke_cell_edge(ctx, borders.left, x, y, x, y + h, 1, 0)
    stroke_cell_edge(ctx, borders.right, x + w, y, x + w, y + h, -1, 0)


def stroke_cell_edge(
    ctx: PaintCtx,
    spec: CellBorder | None,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    ix: float,
    iy: float,
) -> None:
    if spec is None:
        return
    doc = ctx.doc
    w = cell_border_width(spec.width_px)
    doc.line_width(w).stroke_color(spec.color)
    dash = cell_border_dash(spec.style, w)
    if dash:
        doc.dash(dash[0], space=dash[1])
    else:
        doc.undash()
    horizontal = y1 == y2
    off = 0.5 if _round_half_up(w) % 2 else 0.0
    ox = 0.0 if horizontal else off
    oy = off if horizontal else 0.0

    def line(dx: float, dy: float) -> None:
        doc.move_to(x1 + ox + dx, y1 + oy + dy).line_to(x2 + ox + dx, y2 + oy + dy).stroke()

    line(0.0, 0.0)
    if spec.style == "double":
        g = double_border_gap(w)
        line(ix * g, iy * g)
    doc.undash()
