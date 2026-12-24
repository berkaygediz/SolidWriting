# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Run and paragraph XML writers for OpenDocument Text export."""

from __future__ import annotations

from xml.etree import ElementTree as ET

from unified_libs.unicode_text.utf16 import u16_len, u16_slice

from solidwriting.formats.export_warnings import WarningSink
from solidwriting.formats.odt._export_impl.common import (
    _append_text,
    _q,
    _warn_char_style,
    _warn_para_style,
)
from solidwriting.formats.odt._export_impl.styles import _NoteBook, _StyleBook
from solidwriting.formats.odt._namespaces import _DC, _OFFICE, _TEXT, _XLINK
from solidwriting.model.document import (
    CharStyle,
    CommentDef,
    ImageBlock,
    Paragraph,
)


def _write_run(
    parent: ET.Element,
    text: str,
    style: CharStyle,
    styles: _StyleBook,
    warnings: WarningSink,
    notes: _NoteBook,
    *,
    flat: bool = False,
) -> None:
    if style.equation is not None:
        _warn_char_style(style, warnings)
        warnings.warn(
            "odt-equation-skipped",
            "Math equations are not yet exported as OpenDocument Math.",
        )
        text = text.replace("\uFFFC", "[Equation]")
    elif style.footnote_ref is not None or style.endnote_ref is not None:
        if style.footnote_ref is not None and style.endnote_ref is not None:
            warnings.warn(
                "odt-note-reference-ambiguous",
                "A run marked as both a footnote and endnote was written as plain text.",
            )
        elif notes.depth:
            warnings.warn(
                "odt-nested-notes-flattened",
                "Notes nested inside note bodies were written as plain text.",
            )
        else:
            kind = "footnote" if style.footnote_ref is not None else "endnote"
            reference = (
                style.footnote_ref
                if style.footnote_ref is not None
                else style.endnote_ref
            )
            note_map = notes.footnotes if kind == "footnote" else notes.endnotes
            body = note_map.get(reference or "")
            if body is None:
                warnings.warn(
                    "odt-note-body-missing",
                    "A note reference has no body and was written as plain text.",
                )
            else:
                _warn_char_style(style, warnings, note_supported=True)
                note = ET.SubElement(
                    parent,
                    _q(_TEXT, "note"),
                    {
                        _q(_TEXT, "id"): notes.next_id(kind, reference or ""),
                        _q(_TEXT, "note-class"): kind,
                    },
                )
                citation = ET.SubElement(note, _q(_TEXT, "note-citation"))
                _append_text(citation, text)
                body_node = ET.SubElement(note, _q(_TEXT, "note-body"))
                if kind == "footnote":
                    notes.used_footnotes.add(reference or "")
                else:
                    notes.used_endnotes.add(reference or "")
                notes.depth += 1
                try:
                    if body:
                        from solidwriting.formats.odt._export_impl.blocks import (
                            _write_blocks,
                        )

                        _write_blocks(
                            body_node,
                            body,
                            styles,
                            warnings,
                            notes.images,
                            notes.media,
                            notes,
                            flat=flat,
                        )
                    else:
                        ET.SubElement(body_node, _q(_TEXT, "p"))
                finally:
                    notes.depth -= 1
                return
        _warn_char_style(style, warnings)
    elif style.inline_image is not None:
        _warn_char_style(style, warnings)
        payload = style.inline_image
        if (
            payload.external_src is not None
            or payload.svg_src is not None
            or payload.svg_media_id is not None
        ):
            warnings.warn(
                "odt-inline-image-companion-flattened",
                "An inline image's external or vector companion was not exported.",
            )
        image = ImageBlock(
            id="inline-image",
            revision=0,
            src=payload.src,
            width_px=payload.width_px,
            height_px=payload.height_px,
            align="left",
            media_id=payload.media_id,
            external_src=payload.external_src,
            crop=payload.crop,
            rotation=payload.rotation,
            drawing_id=payload.drawing_id,
            svg_src=payload.svg_src,
            svg_media_id=payload.svg_media_id,
        )
        image_parent = parent
        if style.link:
            image_parent = ET.SubElement(
                parent,
                _q(_TEXT, "a"),
                {_q(_XLINK, "href"): style.link},
            )
        from solidwriting.formats.odt._export_impl.blocks import _write_image_frame

        if not _write_image_frame(
            image_parent,
            image,
            styles,
            notes.images,
            notes.media,
            warnings,
            flat=flat,
        ) and image_parent is not parent:
            parent.remove(image_parent)
        return
    else:
        _warn_char_style(style, warnings)
    if not text:
        return
    span = ET.Element(
        _q(_TEXT, "span"),
        {_q(_TEXT, "style-name"): styles.character(style)},
    )
    _append_text(span, text)
    if style.link:
        link = ET.SubElement(
            parent,
            _q(_TEXT, "a"),
            {_q(_XLINK, "href"): style.link},
        )
        link.append(span)
    else:
        parent.append(span)


def _write_annotation(
    parent: ET.Element, comment: CommentDef, notes: _NoteBook
) -> None:
    notes.annotation_serial += 1
    annotation = ET.SubElement(
        parent,
        _q(_OFFICE, "annotation"),
        {_q(_OFFICE, "name"): f"comment-{notes.annotation_serial}"},
    )
    if comment.author:
        creator = ET.SubElement(annotation, _q(_DC, "creator"))
        creator.text = comment.author
    if comment.date:
        date = ET.SubElement(annotation, _q(_DC, "date"))
        date.text = comment.date
    lines = comment.body.split("\n") if comment.body else [""]
    for line in lines:
        body = ET.SubElement(annotation, _q(_TEXT, "p"))
        body.text = line


def _write_paragraph_runs(
    element: ET.Element,
    paragraph: Paragraph,
    styles: _StyleBook,
    warnings: WarningSink,
    notes: _NoteBook,
    *,
    flat: bool,
) -> None:
    annotations: list[tuple[int, CommentDef]] = []
    for comment in notes.comments.values():
        start = comment.start
        if start is None or start.block_id != paragraph.id:
            continue
        annotations.append((max(0, start.offset), comment))
    if not annotations:
        for run in paragraph.runs:
            _write_run(element, run.text, run.style, styles, warnings, notes, flat=flat)
        return
    annotations.sort(key=lambda item: (item[0], item[1].author, item[1].body))
    index = 0

    def emit_annotations(upto: int) -> None:
        nonlocal index
        while index < len(annotations) and annotations[index][0] <= upto:
            _write_annotation(element, annotations[index][1], notes)
            index += 1

    cursor = 0
    for run in paragraph.runs:
        run_length = u16_len(run.text)
        run_end = cursor + run_length
        pos = cursor
        emit_annotations(pos)
        while index < len(annotations) and annotations[index][0] < run_end:
            at = annotations[index][0]
            if at > pos:
                _write_run(
                    element,
                    u16_slice(run.text, pos - cursor, at - cursor),
                    run.style,
                    styles,
                    warnings,
                    notes,
                    flat=flat,
                )
            emit_annotations(at)
            pos = max(pos, at)
        if pos < run_end or not run.text:
            global_start = pos - cursor
            global_end = run_end - cursor
            _write_run(
                element,
                u16_slice(run.text, global_start, global_end),
                run.style,
                styles,
                warnings,
                notes,
                flat=flat,
            )
        cursor = run_end
    while index < len(annotations):
        _write_annotation(element, annotations[index][1], notes)
        index += 1


def _write_paragraph(
    parent: ET.Element,
    paragraph: Paragraph,
    styles: _StyleBook,
    warnings: WarningSink,
    notes: _NoteBook,
    *,
    list_supported: bool = False,
    master_page_name: str | None = None,
    flat: bool = False,
) -> ET.Element:
    style = paragraph.style
    _warn_para_style(style, warnings, list_supported=list_supported)
    level = style.outline_level
    is_heading = level is not None and 0 <= level <= 8
    attrs = {
        _q(_TEXT, "style-name"): styles.paragraph(
            style,
            character_style=(
                paragraph.runs[0].style
                if paragraph.runs and not any(run.text for run in paragraph.runs)
                else None
            ),
            master_page_name=master_page_name,
        )
    }
    if level is not None and 0 <= level <= 8:
        attrs[_q(_TEXT, "outline-level")] = str(level + 1)
    element = ET.SubElement(
        parent,
        _q(_TEXT, "h" if is_heading else "p"),
        attrs,
    )
    _write_paragraph_runs(element, paragraph, styles, warnings, notes, flat=flat)
    return element
