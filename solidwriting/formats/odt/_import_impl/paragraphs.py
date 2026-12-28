# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Parse ODF paragraphs, notes, and image-only paragraphs."""

from __future__ import annotations

from dataclasses import replace
from typing import Literal, cast

from unified_libs.xml.model import XmlNode

from solidwriting.formats.odt._import_impl.images import (
    _image_frame_block,
    _is_simple_as_char_image_frame,
)
from solidwriting.formats.odt._import_impl.state import (
    _MAX_REPEAT,
    _ImportState,
    _Style,
)
from solidwriting.formats.odt._import_impl.styles import (
    _char_style,
    _para_style,
    _property,
    _resolved_style,
)
from solidwriting.formats.odt._import_impl.xml_helpers import (
    _attr,
    _find_child,
    _in_namespace,
    _is,
)
from solidwriting.formats.odt._namespaces import _DRAW, _OFFICE, _STYLE, _TEXT, _XLINK
from solidwriting.model.document import (
    SOFT_LINE_BREAK,
    CharStyle,
    ImageBlock,
    InlineImage,
    Paragraph,
    Run,
    ShapeBlock,
)


def _paragraph(
    node: XmlNode,
    ns: dict[str, str],
    state: _ImportState,
    *,
    ignore_drawings: bool = False,
    allow_inline_images: bool = True,
) -> Paragraph:
    is_heading = _is(node, _TEXT, "h", ns)
    style_name = _attr(node, _TEXT, "style-name", ns)
    resolved = _resolved_style(style_name, "paragraph", state)
    level_text = _attr(node, _TEXT, "outline-level", ns) if is_heading else None
    try:
        outline = None if level_text is None else max(0, int(level_text) - 1)
    except ValueError:
        outline = None
    para_style = _para_style(
        resolved.paragraph, outline, state.warnings, tab_stops=resolved.tab_stops
    )
    base_char = CharStyle(
        font_family="Times New Roman, serif",
        font_size_px=16.0,
        bold=False,
        italic=False,
        underline=False,
        strikethrough=False,
        color="#000000",
    )
    if state.cell_text_props:
        default_para = state.defaults.get("paragraph", _Style("paragraph", None, {}, {}))
        own_para_text = (
            {
                k: v
                for k, v in resolved.text.items()
                if default_para.text.get(k) != v
            }
            if style_name is not None
            else {}
        )
        effective_text = {**default_para.text, **state.cell_text_props, **own_para_text}
        base_char = _char_style(
            base_char, effective_text, font_faces=state.font_faces
        )
    else:
        base_char = _char_style(
            base_char, resolved.text, font_faces=state.font_faces
        )
    runs: list[tuple[str, CharStyle]] = []

    def append_text(value: str, style: CharStyle) -> None:
        if not value:
            return
        if runs and runs[-1][1] == style:
            previous, _ = runs[-1]
            runs[-1] = (previous + value, style)
        else:
            runs.append((value, style))

    def visit(child: XmlNode | str, current: CharStyle) -> None:
        if isinstance(child, str):
            if child.strip() or not child.isspace():
                append_text(child, current)
            return
        if _is(child, _TEXT, "s", ns):
            count_value = _attr(child, _TEXT, "c", ns)
            try:
                count = min(_MAX_REPEAT, max(1, int(count_value or "1")))
            except ValueError:
                count = 1
            append_text(" " * count, current)
            if count == _MAX_REPEAT and count_value not in (None, str(_MAX_REPEAT)):
                state.warnings.add(
                    "odt-repeat-limit",
                    "An excessive repeated text-space count was capped.",
                )
            return
        if _is(child, _TEXT, "tab", ns):
            append_text("\t", current)
            return
        if _is(child, _TEXT, "line-break", ns):
            append_text(SOFT_LINE_BREAK, current)
            return
        if allow_inline_images and _is_simple_as_char_image_frame(child, ns):
            parsed_image = _image_frame_block(child, ns, state)
            if parsed_image is None:
                state.warnings.add(
                    "odt-drawing-skipped",
                    "Embedded ODT images or objects are not yet imported.",
                )
            else:
                image, unsupported_formatting = parsed_image
                if not isinstance(image, ImageBlock):
                    return
                if unsupported_formatting:
                    state.warnings.add(
                        "odt-image-format-flattened",
                        "Some ODT image filters, margins, padding, or frame formatting "
                        "were not represented.",
                    )
                inline_image = InlineImage(
                    src=image.src,
                    width_px=image.width_px,
                    height_px=image.height_px,
                    media_id=image.media_id,
                    external_src=image.external_src,
                    svg_src=image.svg_src,
                    svg_media_id=image.svg_media_id,
                    crop=image.crop,
                    rotation=image.rotation,
                    drawing_id=image.drawing_id,
                )
                append_text(
                    "\uFFFC",
                    replace(current, inline_image=inline_image),
                )
            return
        if _is(child, _OFFICE, "annotation", ns) or _is(
            child, _OFFICE, "annotation-end", ns
        ):
            return
        if _in_namespace(child, _DRAW, ns):
            if not ignore_drawings:
                state.warnings.add(
                    "odt-drawing-skipped",
                    "Embedded ODT images or objects are not yet imported.",
                )
            return
        if _is(child, _TEXT, "note", ns):
            if state.note_depth:
                state.warnings.add(
                    "odt-nested-notes-flattened",
                    "Notes nested inside note bodies were imported as plain text.",
                )
                citation = _find_child(child, _TEXT, "note-citation", ns)
                append_text("" if citation is None else _node_text(citation, ns), current)
                return
            marker = _note_marker(child, current, ns, state)
            if marker is None:
                citation = _find_child(child, _TEXT, "note-citation", ns)
                append_text("" if citation is None else _node_text(citation, ns), current)
            else:
                marker_text, marker_style = marker
                if marker_text:
                    runs.append((marker_text, marker_style))
            return
        next_style = current
        if _is(child, _TEXT, "span", ns):
            span_name = _attr(child, _TEXT, "style-name", ns)
            span_props = _resolved_style(span_name, "text", state).text
            next_style = _char_style(current, span_props, font_faces=state.font_faces)
        elif _is(child, _TEXT, "a", ns):
            href = _attr(child, _XLINK, "href", ns)
            next_style = replace(current, link=href)
        for nested in child.children:
            visit(nested, next_style)

    for child in node.children:
        visit(child, base_char)
    if not runs:
        runs.append(("", base_char))
        if para_style.line_rule is None and base_char.font_size_px != 16.0:
            para_style = replace(
                para_style,
                line_rule="exact",
                line_height_px=round(
                    base_char.font_size_px * 1.15 * para_style.line_height, 4
                ),
            )
    pid = state.next_id("p")
    if resolved.master_page_name:
        state.block_master_pages[pid] = resolved.master_page_name
    return Paragraph(
        id=pid,
        revision=0,
        runs=tuple(Run(text, style) for text, style in runs),
        style=para_style,
    )


def _node_text(node: XmlNode, ns: dict[str, str]) -> str:
    """Return visible text from a small inline ODF node such as note citation."""
    out: list[str] = []

    def visit(child: XmlNode | str) -> None:
        if isinstance(child, str):
            out.append(child)
            return
        if _is(child, _TEXT, "s", ns):
            count_value = _attr(child, _TEXT, "c", ns)
            try:
                count = min(_MAX_REPEAT, max(1, int(count_value or "1")))
            except ValueError:
                count = 1
            out.append(" " * count)
        elif _is(child, _TEXT, "tab", ns):
            out.append("\t")
        elif _is(child, _TEXT, "line-break", ns):
            out.append("\n")
        else:
            for nested in child.children:
                visit(nested)

    for child in node.children:
        visit(child)
    return "".join(out)


def _note_marker(
    node: XmlNode,
    current: CharStyle,
    ns: dict[str, str],
    state: _ImportState,
) -> tuple[str, CharStyle] | None:
    note_class = _attr(node, _TEXT, "note-class", ns)
    note_id = _attr(node, _TEXT, "id", ns)
    if note_class not in ("footnote", "endnote") or not note_id:
        state.warnings.add(
            "odt-notes-skipped",
            "An ODT note without a supported class and ID was not imported.",
        )
        return None

    prefix = "fn" if note_class == "footnote" else "en"
    reference_id = f"{prefix}{note_id}"
    notes = state.footnotes if note_class == "footnote" else state.endnotes
    if reference_id not in notes:
        body = _find_child(node, _TEXT, "note-body", ns)
        if body is None:
            state.warnings.add(
                "odt-note-body-missing",
                "An ODT note reference has no note body.",
            )
            return None
        state.note_depth += 1
        try:
            from solidwriting.formats.odt._import_impl.blocks import _parse_blocks

            note_blocks = _parse_blocks(body.children, ns, state)
        finally:
            state.note_depth -= 1
        paragraphs = tuple(
            block for block in note_blocks if isinstance(block, Paragraph)
        )
        if len(paragraphs) < len(note_blocks):
            state.warnings.add(
                "odt-note-content-flattened",
                "Non-paragraph content in an ODT note body was omitted.",
            )
        notes[reference_id] = paragraphs

    citation = _find_child(node, _TEXT, "note-citation", ns)
    marker_text = "" if citation is None else _node_text(citation, ns)
    if not marker_text:
        marker_text = str(len(notes))
    marker_style = replace(
        current,
        footnote_ref=reference_id if note_class == "footnote" else None,
        endnote_ref=reference_id if note_class == "endnote" else None,
        vertical_align="super",
    )
    return marker_text, marker_style


def _image_only_paragraph(
    node: XmlNode, ns: dict[str, str], state: _ImportState
) -> ImageBlock | ShapeBlock | Paragraph | None:
    """Map a paragraph containing only one safe image frame."""
    frames = [
        child
        for child in node.children
        if isinstance(child, XmlNode) and _is(child, _DRAW, "frame", ns)
    ]
    if len(frames) != 1:
        return None
    frame = frames[0]
    for child in node.children:
        if child is frame:
            continue
        if isinstance(child, str) and not child.strip():
            continue
        return None

    if _is_simple_as_char_image_frame(frame, ns):
        paragraph = _paragraph(node, ns, state)
        if (
            len(paragraph.runs) != 1
            or paragraph.runs[0].text != "\uFFFC"
            or paragraph.runs[0].style.inline_image is None
        ):
            return None

        graphic_name = _attr(frame, _DRAW, "style-name", ns)
        graphic = _resolved_style(graphic_name, "graphic", state).graphic
        vertical_position = _property(graphic, _STYLE, "vertical-pos")
        vertical_relative = _property(graphic, _STYLE, "vertical-rel")
        text_alignment: Literal["top", "center", "bottom", "baseline"] | None
        # An as-character image sits on the text baseline. With no explicit
        # vertical position, ODF keeps the image at the top of its
        # line; proportional line spacing adds the extra leading below it.
        # Mapping the default to "bottom" instead pushed the image down by
        # that leading. Explicit top/middle/bottom positions map to the same
        # line alignment so the approximation stays as close as the model can.
        alignment_by_position: dict[
            str | None, Literal["top", "center", "bottom", "baseline"]
        ] = {
            None: "top",
            "top": "top",
            "middle": "center",
            "bottom": "bottom",
            "baseline": "baseline",
        }
        text_alignment = alignment_by_position.get(vertical_position)
        if vertical_relative == "paragraph" and vertical_position not in (
            None,
            "bottom",
        ):
            state.warnings.add(
                "odt-as-char-image-alignment-normalized",
                "Paragraph-relative vertical positioning on an as-char "
                "image was approximated by the image line's vertical alignment.",
            )
        if vertical_position not in (
            None,
            "top",
            "middle",
            "bottom",
            "baseline",
        ):
            state.warnings.add(
                "odt-image-vertical-alignment-unsupported",
                "This ODT inline-image vertical position was not represented.",
            )
        return replace(
            paragraph,
            style=replace(paragraph.style, text_alignment=text_alignment),
        )

    parsed = _image_frame_block(frame, ns, state)
    if parsed is None:
        return None
    image, unsupported_formatting = parsed
    paragraph = _paragraph(
        node,
        ns,
        state,
        ignore_drawings=True,
        allow_inline_images=False,
    )
    align = cast(Literal["left", "center", "right"], paragraph.style.align)
    if align not in ("left", "center", "right"):
        align = "left"
    image = replace(image, align=align)
    if unsupported_formatting:
        state.warnings.add(
            "odt-image-format-flattened",
            "Some ODT image filters, margins, padding, or frame formatting "
            "were not represented.",
        )
    return image
