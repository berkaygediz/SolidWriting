# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Pure-Python WebAssembly (Pyodide) runtime bridge for solidwriting-web.

Runs inside a browser module Web Worker using Pyodide 314.0.8 (CPython 3.14.2)
and SolidWriting's Qt-free pure-Python core (``model/``, ``layout/``,
``editor/``, ``libs/``, ``formats/``, ``input/``) with zero server backend.
The bridge serializes real ``LayoutTree`` geometry (wrapped lines, positioned
spans, caret/selection rectangles, tables, images, shapes and typeset
equations) for Canvas2D and exports every supported format with the document's
embedded image bytes.
"""

from __future__ import annotations

import base64
import importlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any, Final
from urllib.parse import unquote_to_bytes

from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.editor.commands import (
    adjust_indent_cmd,
    apply_named_style,
    change_list_level,
    clear_char_formatting,
    delete_backward,
    delete_forward,
    insert_equation,
    insert_fragment,
    insert_image,
    insert_image_in_cell,
    insert_inline_equation,
    insert_page_break,
    insert_shape,
    insert_symbol_cmd,
    insert_table,
    insert_text,
    restyle_ops,
    selected_segments,
    set_alignment,
    set_char_style,
    set_direction,
    set_link_cmd,
    set_para_props,
    split_paragraph,
    toggle_highlight,
    toggle_list,
    toggle_vertical_align,
)
from solidwriting.editor.runtime import EditorRuntime
from solidwriting.editor.state import Transaction
from solidwriting.formats.builder import CreateOptions, DocumentBuilder
from solidwriting.formats.builder.math_input import (
    equation_from_latex,
    equation_from_mathml,
)
from solidwriting.formats.document_input import load_document_bytes
from solidwriting.formats.docx.types import ImportError as DocxImportError
from solidwriting.formats.docx.write_docx import write_docm, write_docx
from solidwriting.formats.export_images import collect_image_srcs
from solidwriting.formats.html import export_html
from solidwriting.formats.markdown import export_markdown
from solidwriting.formats.odt import write_fodt, write_odt, write_ott
from solidwriting.formats.rtf import export_rtf
from solidwriting.input.clipboard import (
    ClipboardContent,
    DocFragment,
    clipboard_payload_for,
    content_for_token,
    html_to_fragment,
    register_content,
    text_to_fragment,
)
from solidwriting.layout import geometry as geo
from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.layout_tree import (
    BlockMarker,
    LayoutTree,
    LineBox,
    PlacedBlock,
    PlacedShape,
    ShapeText,
)
from solidwriting.layout.paint_style import (
    SUB_SUPER_SCALE,
    para_decor_box,
    resolve_shape_paint,
    run_paint,
    run_vertical_shift,
    underline_plan,
)
from solidwriting.model.document import (
    Block,
    DocProperties,
    Document,
    ImageBlock,
    Paragraph,
    Run,
    ShapeBlock,
    ShapePath,
    TableBlock,
)
from solidwriting.model.ops import (
    SetDocumentOp,
    SetRunsOp,
    SetStylesheetOp,
    _fallback_style,
    normalize_runs,
    slice_runs,
)
from solidwriting.model.persist_media import media_id_for_bytes
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.stylesheet import (
    NamedStyle,
    Stylesheet,
    add_default_gallery,
    default_stylesheet,
    resolve_style,
    style_by_id,
    style_type,
)
from solidwriting.model.text import (
    block_by_id,
    block_exists,
    is_in_cell,
    navigable_paragraphs,
    next_grapheme,
    next_word_end,
    prev_grapheme,
    prev_word_start,
    style_at_runs,
    text_of_runs,
)

__all__ = [
    "PDFUnavailableError",
    "STARTER_TEMPLATES",
    "WebEditError",
    "WebExportError",
    "WebPasswordRequiredError",
    "apply_edit",
    "apply_edit_json",
    "capabilities_json",
    "copy_selection",
    "cut_selection",
    "export_bytes",
    "get_capabilities_json",
    "get_layout_json",
    "get_metadata_json",
    "get_templates_json",
    "hit_test_pointer",
    "mark_saved",
    "move_caret",
    "new_document",
    "open_bytes",
    "paste_clipboard",
    "paste_html",
    "paste_text",
    "pdf_support",
    "selection_text",
    "select_all",
    "set_caret_pointer",
    "set_selection",
    "styles_json",
    "templates_json",
]


class WebExportError(RuntimeError):
    """An export could not be completed; never a silently degraded placeholder."""


class PDFUnavailableError(WebExportError):
    """The self-hosted PDF runtime packages or fonts are unavailable."""


class WebEditError(ValueError):
    """An edit request was invalid or could not be applied."""


class WebPasswordRequiredError(RuntimeError):
    """An encrypted document requires a password or a different password."""

    def __init__(self, message: str, *, retry: bool = False) -> None:
        super().__init__(message)
        self.retry = retry


# ---------------------------------------------------------------------------
# Starter template catalog (identical ids and titles to the desktop Start Screen)

STARTER_TEMPLATES: Final[tuple[dict[str, str], ...]] = (
    {"id": "blank", "title": "Blank Document", "description": "Start from a clean page."},
    {
        "id": "letter",
        "title": "Business Letter",
        "description": "Sender, recipient, and formal body.",
    },
    {
        "id": "report",
        "title": "Structured Report",
        "description": "Title, summary, sections, and table.",
    },
    {"id": "notes", "title": "Meeting Notes", "description": "Agenda points and action items."},
    {
        "id": "essay",
        "title": "Academic Essay",
        "description": "Title, abstract, sections, and references.",
    },
    {
        "id": "resume",
        "title": "Resume / CV",
        "description": "Header, summary, experience, and skills.",
    },
    {
        "id": "invoice",
        "title": "Service Invoice",
        "description": "Billing header, line items, and totals.",
    },
    {
        "id": "proposal",
        "title": "Project Proposal",
        "description": "Problem scope, plan, and deliverables.",
    },
    {
        "id": "cover_letter",
        "title": "Cover Letter",
        "description": "Role pitch and structured highlights.",
    },
    {
        "id": "syllabus",
        "title": "Course Syllabus",
        "description": "Schedule, grading policy, and objectives.",
    },
    {
        "id": "handbook",
        "title": "Team Handbook",
        "description": "Policies, workflows, and standards.",
    },
    {
        "id": "minutes",
        "title": "Board Minutes",
        "description": "Attendees, motions, votes, and tasks.",
    },
    {
        "id": "press_release",
        "title": "Press Release",
        "description": "Headline, dateline, quote, and boilerplate.",
    },
    {
        "id": "memo",
        "title": "Executive Memo",
        "description": "To/From header and decision summary.",
    },
    {
        "id": "newsletter",
        "title": "Monthly Newsletter",
        "description": "Featured story, updates, and calendar.",
    },
    {
        "id": "contract",
        "title": "Service Agreement",
        "description": "Parties, scope clauses, and signatures.",
    },
    {
        "id": "research_paper",
        "title": "Research Paper",
        "description": "Abstract, methods, results table, refs.",
    },
    {
        "id": "project_plan",
        "title": "Project Charter",
        "description": "Milestones table, risks, and owners.",
    },
    {
        "id": "product_spec",
        "title": "Product Spec",
        "description": "Goals, requirements matrix, and UX notes.",
    },
    {
        "id": "changelog",
        "title": "Release Notes",
        "description": "Version summary, fixes, and upgrades.",
    },
    {
        "id": "sop",
        "title": "Standard Procedure",
        "description": "Purpose, prerequisites, and steps.",
    },
    {
        "id": "checklist",
        "title": "Launch Checklist",
        "description": "Pre-flight readiness verification table.",
    },
    {
        "id": "biography",
        "title": "Speaker Bio",
        "description": "Portrait intro, highlights, and contact.",
    },
    {
        "id": "certificate",
        "title": "Award Certificate",
        "description": "Centered recipient recognition layout.",
    },
    {
        "id": "agenda",
        "title": "Workshop Agenda",
        "description": "Timed sessions, speakers, and breaks.",
    },
    {
        "id": "itinerary",
        "title": "Travel Itinerary",
        "description": "Daily schedule, flights, and stays.",
    },
    {
        "id": "recipe_card",
        "title": "Structured Recipe",
        "description": "Prep metrics, ingredients, and steps.",
    },
    {
        "id": "whitepaper",
        "title": "Technical Whitepaper",
        "description": "Thesis, architecture table, takeaways.",
    },
    {
        "id": "briefing",
        "title": "Policy Briefing",
        "description": "Key takeaway, evidence, and options.",
    },
    {
        "id": "portfolio",
        "title": "Case Study",
        "description": "Challenge, solution, metrics, and results.",
    },
)

_OPEN_FORMATS: Final[tuple[str, ...]] = (
    "docx",
    "docm",
    "doc",
    "dotx",
    "odt",
    "ott",
    "fodt",
    "rtf",
    "md",
    "markdown",
    "html",
    "htm",
    "txt",
    "json",
)

_EXPORT_ALIASES: Final[dict[str, str]] = {
    "doc": "docx",
    "word": "docx",
    "docx": "docx",
    "openxml": "docx",
    "ooxml": "docx",
    "docm": "docm",
    "macro": "docm",
    "macroenabled": "docm",
    "odt": "odt",
    "opendocument": "odt",
    "ott": "ott",
    "fodt": "fodt",
    "flatodt": "fodt",
    "rtf": "rtf",
    "md": "md",
    "markdown": "md",
    "html": "html",
    "htm": "html",
    "xhtml": "html",
    "txt": "txt",
    "text": "txt",
    "plain": "txt",
    "plaintext": "txt",
    "pdf": "pdf",
}

_CANONICAL_EXPORT_FORMATS: Final[tuple[str, ...]] = (
    "docx",
    "docm",
    "odt",
    "ott",
    "fodt",
    "rtf",
    "md",
    "html",
    "txt",
    "pdf",
)

_PDF_MODULES = ("reportlab", "fontTools", "PIL")


def _extended_default_stylesheet() -> Stylesheet:
    sheet = add_default_gallery(default_stylesheet())
    existing = {style.id for style in sheet.styles}
    extra: list[NamedStyle] = []
    definitions = (
        ("Heading3", "Heading 3", "Heading2", 16.0, 12.0, 4.0),
        ("Heading4", "Heading 4", "Heading3", 14.0, 10.0, 3.0),
        ("Heading5", "Heading 5", "Heading4", 13.0, 8.0, 2.0),
        ("Heading6", "Heading 6", "Heading5", 12.0, 6.0, 2.0),
    )
    for style_id, name, based_on, size, before, after in definitions:
        if style_id in existing:
            continue
        extra.append(
            NamedStyle(
                id=style_id,
                name=name,
                based_on=based_on,
                quick=True,
                char={"font_size_px": size, "bold": True},
                para={"space_before_px": before, "space_after_px": after},
            )
        )
    if not extra:
        return sheet
    return replace(sheet, styles=(*sheet.styles, *extra))


def _build_welcome_document() -> Document:
    return (
        DocumentBuilder.create(CreateOptions(stylesheet=_extended_default_stylesheet()))
        .paragraph("Welcome to SolidWriting Web", style={"bold": True, "font_size_px": 22.0})
        .paragraph(
            "Running SolidWriting's pure-Python editor runtime, layout engine, and clean-room "
            "format codecs locally in your browser via WebAssembly (Pyodide)."
        )
        .paragraph("Drop or open a .docx, .doc, .odt, .rtf, .md, .html, or .txt file to begin.")
        .build()
    )


_RUNTIME: EditorRuntime = EditorRuntime(_build_welcome_document())
_RUNTIME.selection = DocSelection(
    anchor=DocPosition(_RUNTIME.doc.blocks[0].id, 0),
    focus=DocPosition(_RUNTIME.doc.blocks[0].id, 0),
)

_FILENAME: str = "Welcome.docx"
_FORMAT: str = "docx"
_TITLE: str = "Welcome"
_DOC_REVISION: int = 0
_SAVED_REVISION: int = 0
_IMPORT_WARNINGS: list[dict[str, str]] = []

_SEARCH_QUERY: str = ""
_SEARCH_OPTIONS: dict[str, bool] = {
    "case_sensitive": False,
    "whole_word": False,
    "regex": False,
}
_FIND_INDEX: int = -1
_LAST_REPLACE: dict[str, Any] | None = None

_MEDIA: dict[str, bytes] = {}
_MEDIA_MIME: dict[str, str] = {}

_CLIPBOARD_PAYLOAD: dict[str, Any] | None = None
_CLIPBOARD_TOKEN: str = ""
_CLIPBOARD_CONTENT: ClipboardContent | None = None

_LAYOUT_DOC: Document | None = None
_LAYOUT_TREE: LayoutTree | None = None


def _reset_selection() -> None:
    paras = navigable_paragraphs(_RUNTIME.doc)
    if paras:
        target = DocPosition(block_id=paras[0].id, offset=0)
    elif _RUNTIME.doc.blocks:
        target = DocPosition(block_id=_RUNTIME.doc.blocks[0].id, offset=0)
    else:
        _RUNTIME.selection = None
        return
    _RUNTIME.selection = DocSelection(anchor=target, focus=target)
    _RUNTIME.pending_style = None


def _reset_media(entries: tuple[Any, ...] = ()) -> None:
    global _MEDIA, _MEDIA_MIME
    _MEDIA = {}
    _MEDIA_MIME = {}
    for entry in entries:
        src = getattr(entry, "src", None)
        raw = getattr(entry, "bytes", None)
        if not isinstance(src, str) or not isinstance(raw, (bytes, bytearray)):
            continue
        _MEDIA[src] = bytes(raw)
        mime = getattr(entry, "mime", None)
        if isinstance(mime, str) and mime:
            _MEDIA_MIME[src] = mime


def _invalidate_tree() -> None:
    global _LAYOUT_DOC, _LAYOUT_TREE
    _LAYOUT_DOC = None
    _LAYOUT_TREE = None


def _touch_document() -> None:
    global _DOC_REVISION
    _DOC_REVISION += 1


def _is_dirty() -> bool:
    return _DOC_REVISION != _SAVED_REVISION


def _sniff_mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data.startswith(b"BM"):
        return "image/bmp"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    text = data[:512].lstrip()
    if text.startswith(b"<svg") or (text.startswith(b"<?xml") and b"<svg" in data[:1024]):
        return "image/svg+xml"
    return "application/octet-stream"


def _decode_data_url(src: str) -> tuple[str, bytes] | None:
    header, sep, payload = src.partition(",")
    if not sep or not header.lower().startswith("data:"):
        return None
    meta = header[5:]
    mime = meta.split(";", 1)[0] or "application/octet-stream"
    try:
        if ";base64" in meta.lower():
            data = base64.b64decode(payload, validate=True)
        else:
            data = unquote_to_bytes(payload)
    except Exception:  # noqa: BLE001 - malformed embedded data URL
        return None
    return mime, data


def _bytes_for_src(src: str) -> bytes | None:
    if src in _MEDIA:
        return _MEDIA[src]
    if src.startswith("data:"):
        decoded = _decode_data_url(src)
        return decoded[1] if decoded is not None else None
    return None


def _data_url_for_src(src: str) -> str | None:
    if src in _MEDIA:
        mime = _MEDIA_MIME.get(src) or _sniff_mime(_MEDIA[src])
        encoded = base64.b64encode(_MEDIA[src]).decode("ascii")
        return f"data:{mime};base64,{encoded}"
    if src.startswith("data:"):
        return src if _decode_data_url(src) is not None else None
    return None


def _document_images(doc: Document) -> dict[str, bytes]:
    """Resolve every reachable image src to bytes for format exporters."""
    images: dict[str, bytes] = {}
    for src in collect_image_srcs(doc):
        raw = _bytes_for_src(src)
        if raw is not None:
            images[src] = raw
    # Some imported blocks carry both src and portable media-id keys.
    for block in _walk_blocks(doc.blocks):
        if isinstance(block, ImageBlock):
            key = block.media_id or (f"sw-image:{block.media_id}" if block.media_id else None)
            if key and key not in images:
                raw = _bytes_for_src(block.src)
                if raw is not None:
                    images[key] = raw
    return images


def _walk_blocks(blocks: tuple[Block, ...] | None) -> list[Block]:
    out: list[Block] = []
    if not blocks:
        return out
    for block in blocks:
        out.append(block)
        if isinstance(block, TableBlock):
            for row in block.rows:
                for cell in row.cells:
                    out.extend(_walk_blocks(cell.blocks))
        elif isinstance(block, ShapeBlock) and block.text is not None:
            out.extend(block.text.blocks)
        elif isinstance(block, Paragraph) and block.style.section_break is not None:
            props = block.style.section_break.props
            out.extend(_walk_blocks(props.header))
            out.extend(_walk_blocks(props.footer))
            out.extend(_walk_blocks(props.header_first))
            out.extend(_walk_blocks(props.header_even))
            out.extend(_walk_blocks(props.footer_first))
            out.extend(_walk_blocks(props.footer_even))
    return out


# ---------------------------------------------------------------------------
# Metadata, stats and capabilities


def _paragraph_entries(doc: Document) -> list[tuple[str, str]]:
    """Body (including table cells and shape text) and band paragraphs in order."""
    entries: list[tuple[str, str]] = []

    def walk(blocks: Sequence[Block] | None) -> None:
        if not blocks:
            return
        for block in blocks:
            if isinstance(block, Paragraph):
                entries.append((block.id, "".join(run.text for run in block.runs)))
            elif isinstance(block, TableBlock):
                for row in block.rows:
                    for cell in row.cells:
                        walk(cell.blocks)
            elif isinstance(block, ShapeBlock) and block.text is not None:
                walk(block.text.blocks)

    walk(doc.blocks)
    section = doc.section
    for band in (
        section.header,
        section.footer,
        section.header_first,
        section.header_even,
        section.footer_first,
        section.footer_even,
    ):
        walk(band)
    return entries


def _iter_paragraph_texts(blocks: tuple[Block, ...] | None) -> list[str]:
    texts: list[str] = []
    if not blocks:
        return texts
    for block in blocks:
        if isinstance(block, Paragraph):
            texts.append("".join(r.text for r in block.runs))
        elif isinstance(block, TableBlock):
            for row in block.rows:
                for cell in row.cells:
                    texts.extend(_iter_paragraph_texts(cell.blocks))
        elif isinstance(block, ShapeBlock) and block.text is not None:
            texts.extend(_iter_paragraph_texts(block.text.blocks))
    return texts


def _count_layout_lines(blocks: Sequence[PlacedBlock] | None) -> int:
    total = 0
    if not blocks:
        return total
    for pb in blocks:
        total += len(pb.lines)
        if pb.table is not None:
            for row in pb.table.rows:
                for cell in row.cells:
                    total += _count_layout_lines(cell.blocks)
        elif pb.shape is not None:
            if pb.shape.text is not None:
                total += _count_layout_lines(pb.shape.text.blocks)
            if pb.shape.children:
                for child in pb.shape.children:
                    total += _count_layout_lines(
                        (
                            PlacedBlock(
                                block_id="",
                                x=0.0,
                                y=0.0,
                                first_line_index=0,
                                lines=(),
                                shape=child.shape,
                            ),
                        )
                    )
    return total


def _document_stats(doc: Document, tree: LayoutTree | None = None) -> dict[str, int]:
    text_parts = _iter_paragraph_texts(doc.blocks)
    full_text = " ".join(text_parts)
    words = len(re.findall(r"\S+", full_text))
    chars = len(full_text.replace(" ", ""))
    stats: dict[str, int] = {
        "words": words,
        "chars": chars,
        "paragraphs": len(text_parts),
    }
    if tree is not None:
        pages = tree.pages
        stats["pages"] = len(pages)
        line_count = 0
        for page in pages:
            line_count += _count_layout_lines(page.blocks)
            if page.header:
                line_count += _count_layout_lines(page.header)
            if page.footer:
                line_count += _count_layout_lines(page.footer)
        stats["lines"] = line_count
    else:
        stats["pages"] = 0
        stats["lines"] = 0
    all_blocks = _walk_blocks(doc.blocks)
    stats["blocks"] = len(doc.blocks)
    stats["tables"] = sum(1 for block in all_blocks if isinstance(block, TableBlock))
    stats["images"] = sum(1 for block in all_blocks if isinstance(block, ImageBlock))
    stats["shapes"] = sum(1 for block in all_blocks if isinstance(block, ShapeBlock))
    stats["equations"] = sum(1 for block in all_blocks if getattr(block, "kind", "") == "equation")
    inline_images = 0
    for block in all_blocks:
        if isinstance(block, Paragraph):
            inline_images += sum(1 for run in block.runs if run.style.inline_image is not None)
    stats["images"] += inline_images
    return stats


def _serialize_para_style(style: Any) -> dict[str, Any]:
    list_ref = getattr(style, "list", None)
    list_out = None
    if list_ref is not None:
        list_out = {
            "list_id": list_ref.list_id,
            "level": list_ref.level,
        }
    return {
        "align": style.align,
        "line_height": style.line_height,
        "line_rule": style.line_rule,
        "line_height_px": style.line_height_px,
        "space_before_px": style.space_before_px,
        "space_after_px": style.space_after_px,
        "indent_left_px": style.indent_left_px,
        "indent_right_px": style.indent_right_px,
        "indent_first_line_px": style.indent_first_line_px,
        "direction": style.direction,
        "named_style": style.named_style,
        "outline_level": style.outline_level,
        "list": list_out,
        "page_break_before": bool(style.page_break_before),
        "column_break_before": bool(getattr(style, "column_break_before", False)),
        "keep_with_next": bool(style.keep_with_next),
        "keep_lines_together": bool(style.keep_lines_together),
        "contextual_spacing": bool(style.contextual_spacing),
        "shading": style.shading,
        "borders": _serialize_borders(style.borders),
        "first_line_hanging": bool(style.indent_first_line_px and style.indent_first_line_px < 0),
    }


def _serialize_styles(doc: Document) -> list[dict[str, Any]]:
    sheet = doc.stylesheet if doc.stylesheet is not None else _extended_default_stylesheet()
    out: list[dict[str, Any]] = []
    default_ids = {style.id for style in default_stylesheet().styles}
    for style in sheet.styles:
        quick = style.quick
        if quick is None:
            quick = style.id in default_ids
        out.append(
            {
                "id": style.id,
                "name": style.name,
                "type": style_type(style),
                "based_on": style.based_on,
                "next": style.next_style,
                "linked": style.linked_style,
                "quick": bool(quick),
                "char": dict(style.char),
                "para": dict(style.para),
            }
        )
    return out


def _missing_pdf_modules() -> list[str]:
    missing: list[str] = []
    for name in _PDF_MODULES:
        try:
            importlib.import_module(name)
        except Exception:  # noqa: BLE001 - any import failure makes PDF unavailable
            missing.append(name)
    return missing


def _fonts_available() -> bool:
    try:
        from solidwriting.resources import fonts_dir

        folder = fonts_dir()
        return (folder / "Arimo-Regular.ttf").is_file()
    except Exception:  # noqa: BLE001 - missing bundled assets
        return False


def _pdf_support_data() -> dict[str, Any]:
    missing = _missing_pdf_modules()
    fonts_ok = _fonts_available()
    available = not missing and fonts_ok
    reason = ""
    if not available:
        reasons: list[str] = []
        if missing:
            reasons.append("missing PDF packages: " + ", ".join(missing))
        if not fonts_ok:
            reasons.append("bundled PDF font assets are missing")
        reason = "; ".join(reasons)
    shaping = False
    try:
        importlib.import_module("uharfbuzz")
        shaping = True
    except Exception:  # noqa: BLE001 - optional shaping module
        shaping = False
    return {
        "available": available,
        "engine": "solidwriting.formats.pdf",
        "missing": missing,
        "fonts": fonts_ok,
        "rtl_shaping": shaping,
        "reason": reason,
    }


def pdf_support() -> str:
    """Return JSON describing whether real PDF export is available in this runtime."""
    return json.dumps(_pdf_support_data())


def capabilities_json() -> str:
    """Return JSON describing runtime editing/export capabilities."""
    return json.dumps(_capabilities())


def get_capabilities_json() -> str:
    """Alias for :func:`capabilities_json`."""
    return capabilities_json()


def _capabilities() -> dict[str, Any]:
    return {
        "engine": "solidwriting.python",
        "pdf": _pdf_support_data(),
        "actions": sorted(_ACTION_HANDLERS),
        "export_formats": list(_CANONICAL_EXPORT_FORMATS),
        "export_aliases": dict(_EXPORT_ALIASES),
        "open_formats": list(_OPEN_FORMATS),
        "templates": len(STARTER_TEMPLATES),
        "clipboard": True,
        "find_replace": True,
        "selection_rects": True,
        "caret_rects": True,
        "styles": True,
        "tables": True,
        "images": True,
        "shapes": True,
        "equations": True,
    }


def templates_json() -> str:
    """Return the deterministic starter template catalog."""
    return json.dumps(
        {
            "templates": [
                {
                    "id": item["id"],
                    "key": item["id"],
                    "title": item["title"],
                    "name": item["title"],
                    "description": item["description"],
                }
                for item in STARTER_TEMPLATES
            ]
        }
    )


def get_templates_json() -> str:
    """Alias for :func:`templates_json`."""
    return templates_json()


def _build_metadata(
    doc: Document,
    tree: LayoutTree,
    *,
    stats: dict[str, int] | None = None,
    styles: list[dict[str, Any]] | None = None,
    capabilities: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if stats is None:
        stats = _document_stats(doc, tree)
    if styles is None:
        styles = _serialize_styles(doc)
    if capabilities is None:
        capabilities = _capabilities()
    return {
        "title": _TITLE,
        "filename": _FILENAME,
        "format": _FORMAT,
        "dirty": _is_dirty(),
        "can_undo": _RUNTIME.can_undo,
        "can_redo": _RUNTIME.can_redo,
        "stats": stats,
        "capabilities": capabilities,
        "styles": styles,
        "warnings": list(_IMPORT_WARNINGS),
    }


def get_metadata_json() -> str:
    """Return the current document metadata as JSON."""
    tree = _tree()
    return json.dumps(_build_metadata(_RUNTIME.doc, tree))


def styles_json() -> str:
    """Return the active document's named styles as JSON."""
    return json.dumps(_serialize_styles(_RUNTIME.doc))


# ---------------------------------------------------------------------------
# Templates


def _normalize_template_lookup(value: str) -> str:
    return re.sub(r"[\s\-/]+", "_", value.strip().lower()).strip("_")


def _resolve_template_id(template: str) -> str:
    raw = str(template or "blank").strip()
    if not raw:
        return "blank"
    lowered = raw.lower()
    normalized = _normalize_template_lookup(raw)
    for item in STARTER_TEMPLATES:
        if lowered == item["id"] or normalized == _normalize_template_lookup(item["id"]):
            return item["id"]
        if lowered == item["title"].lower() or normalized == _normalize_template_lookup(
            item["title"]
        ):
            return item["id"]
    raise WebEditError(
        f"Unknown template: {raw!r}. Available templates: "
        + ", ".join(item["id"] for item in STARTER_TEMPLATES)
    )


def _new_builder() -> DocumentBuilder:
    return DocumentBuilder.create(CreateOptions(stylesheet=_extended_default_stylesheet()))


def _build_template_document(template_id: str) -> Document:
    b = _new_builder()
    if template_id == "letter":
        b.paragraph("Sender Name", style={"bold": True, "font_size_px": 16.0})
        b.paragraph("123 Business Road, City, Country")
        b.paragraph("Date: ")
        b.paragraph("")
        b.paragraph("Recipient Name\nOrganization")
        b.paragraph("Dear Recipient,", style={"bold": True})
        b.paragraph(
            "Thank you for your note. Please find the summary and next steps "
            "outlined below for your review."
        )
        b.paragraph("")
        b.paragraph("Sincerely,")
        b.paragraph("Your Name", style={"bold": True})
    elif template_id == "report":
        b.paragraph("Report Title", style={"bold": True, "font_size_px": 24.0})
        b.paragraph("Quarterly overview and findings", style={"italic": True})
        b.paragraph("Executive Summary", style={"bold": True, "font_size_px": 18.0})
        b.paragraph("Summarize key metrics, highlights, and strategic recommendations here.")
        b.paragraph("Details", style={"bold": True, "font_size_px": 18.0})
        b.paragraph("Add analysis, supporting data, and operational commentary.")
        b.table(
            [
                ["Metric", "Value", "Notes"],
                ["Throughput", "100%", "On target"],
                ["Quality", "99.4%", "Verified"],
            ]
        )
    elif template_id == "notes":
        b.paragraph("Meeting Notes", style={"bold": True, "font_size_px": 22.0})
        b.paragraph("Date:    Location:    Attendees: ")
        b.paragraph("Agenda", style={"bold": True, "font_size_px": 16.0})
        b.bullet_list(["Review milestones", "Confirm blockers & owners", "Timeline sign-off"])
        b.paragraph("Action Items", style={"bold": True, "font_size_px": 16.0})
        b.bullet_list(["Owner - Deliverable and target date", "Follow-up meeting confirmation"])
    elif template_id == "essay":
        b.paragraph(
            "Title of Academic Paper",
            style={"bold": True, "font_size_px": 22.0},
        ).align("center")
        b.paragraph(
            "Author Name, Institution",
            style={"italic": True},
        ).align("center")
        b.paragraph("Abstract", style={"bold": True, "font_size_px": 15.0})
        b.paragraph(
            "Provide a concise summary of the research question, methodology, "
            "findings, and conclusion."
        )
        b.paragraph("1. Introduction", style={"bold": True, "font_size_px": 16.0})
        b.paragraph(
            "Introduce the historical context, thesis statement, and structure of the essay."
        )
        b.paragraph("2. Analysis", style={"bold": True, "font_size_px": 16.0})
        b.paragraph("Present primary evidence, analysis methods, and comparative discussion.")
        b.paragraph("References", style={"bold": True, "font_size_px": 16.0})
        b.paragraph("Author, A. (Year). Title of referenced work. Academic Press.")
    elif template_id == "resume":
        b.paragraph("Full Name", style={"bold": True, "font_size_px": 24.0})
        b.paragraph("City, Country  |  email@example.com  |  +1 555 0100")
        b.paragraph("Summary", style={"bold": True, "font_size_px": 15.0})
        b.paragraph("Concise overview of technical experience, domain strengths, and focus areas.")
        b.paragraph("Experience", style={"bold": True, "font_size_px": 15.0})
        b.paragraph("Senior Role Title, Company (2023 - Present)", style={"bold": True})
        b.bullet_list(
            [
                "Led architecture and delivery with measurable reliability gains.",
                "Coordinated cross-functional engineering and quality workflows.",
            ]
        )
        b.paragraph("Education", style={"bold": True, "font_size_px": 15.0})
        b.paragraph("B.Sc. in Computer Science, University (Year)")
        b.paragraph("Skills", style={"bold": True, "font_size_px": 15.0})
        b.paragraph("Python, Architecture, Writing, Project Delivery, Analysis")
    elif template_id in {"invoice", "project_plan", "product_spec", "checklist", "whitepaper"}:
        _build_structured_table_template(b, template_id)
    elif template_id in {"cover_letter", "memo", "press_release", "contract"}:
        _build_correspondence_template(b, template_id)
    elif template_id in {
        "syllabus",
        "handbook",
        "minutes",
        "sop",
        "changelog",
        "agenda",
        "itinerary",
        "recipe_card",
    }:
        _build_list_schedule_template(b, template_id)
    elif template_id != "blank":
        _build_editorial_template(b, template_id)
    return b.build()


def _build_structured_table_template(b: DocumentBuilder, template_id: str) -> None:
    specs: dict[str, tuple[str, str, list[list[str]]]] = {
        "invoice": (
            "INVOICE #2026-001",
            "Bill To: Client Organization  |  Due Date: 30 Days",
            [
                ["Item", "Qty", "Rate", "Total"],
                ["Consulting Services", "10", "$150", "$1,500"],
                ["Documentation Package", "1", "$400", "$400"],
                ["Subtotal / Balance Due", "", "", "$1,900"],
            ],
        ),
        "project_plan": (
            "Project Charter & Plan",
            "Owner: Project Lead  |  Status: Active",
            [
                ["Phase", "Deliverable", "Owner", "Target"],
                ["Phase 1", "Architecture Specification", "Engineering", "Week 2"],
                ["Phase 2", "Core Implementation", "Product Team", "Week 6"],
                ["Phase 3", "Verification & Rollout", "QA Lead", "Week 8"],
            ],
        ),
        "product_spec": (
            "Product Requirements Specification",
            "Author: Product Team  |  Version: 1.0",
            [
                ["Requirement", "Priority", "Acceptance Criteria"],
                ["Fast Local Opening", "P0", "Open standard files under 250 ms"],
                ["Cross-Platform Parity", "P1", "Consistent desktop and mobile layout"],
            ],
        ),
        "checklist": (
            "Release Readiness Checklist",
            "Verify every gate before production rollout.",
            [
                ["Check", "Category", "Status"],
                ["Automated Test Suite", "Quality", "Pending"],
                ["Packaging & Signing", "Release", "Pending"],
                ["Documentation Review", "Docs", "Pending"],
            ],
        ),
        "whitepaper": (
            "Technical Whitepaper Title",
            "Architecture, performance benchmarks, and design guarantees.",
            [
                ["Component", "Design Choice", "Measured Impact"],
                ["Pagination Engine", "Deterministic pure Python", "Consistent cross-OS output"],
                ["Canvas Surface", "Tiled hardware viewport", "Smooth 60 FPS zoom & scroll"],
            ],
        ),
    }
    title, subtitle, rows = specs[template_id]
    b.paragraph(title, style={"bold": True, "font_size_px": 22.0})
    b.paragraph(subtitle, style={"italic": True})
    b.paragraph("Overview", style={"bold": True, "font_size_px": 15.0})
    b.paragraph("Summarize the key goals, scope boundaries, and operational constraints.")
    b.table(rows)
    b.paragraph("Notes", style={"bold": True, "font_size_px": 14.0})
    b.paragraph("Add sign-off notes, assumptions, and open follow-up items below.")


def _build_correspondence_template(b: DocumentBuilder, template_id: str) -> None:
    if template_id == "memo":
        b.paragraph("INTERNAL MEMORANDUM", style={"bold": True, "font_size_px": 20.0})
        b.paragraph(
            "TO: Leadership Team\nFROM: Operations\nDATE: Current Date\nSUBJECT: Key Proposal"
        )
        b.paragraph("Summary", style={"bold": True, "font_size_px": 15.0})
        b.paragraph("State the core decision required and recommended timeline.")
        b.bullet_list(["Context and key drivers", "Recommended path", "Next review date"])
    elif template_id == "press_release":
        b.paragraph("FOR IMMEDIATE RELEASE", style={"bold": True, "font_size_px": 12.0})
        b.paragraph("Major Announcement Headline Here", style={"bold": True, "font_size_px": 22.0})
        b.paragraph("CITY - Date - Summarize the announcement in the opening paragraph.")
        b.paragraph('"Quote highlighting customer value and mission."', style={"italic": True})
        b.paragraph("About the Organization", style={"bold": True, "font_size_px": 14.0})
        b.paragraph("Brief boilerplate description and media contact details.")
    elif template_id == "contract":
        b.paragraph("SERVICE AGREEMENT", style={"bold": True, "font_size_px": 20.0}).align("center")
        b.paragraph("This Agreement is entered into between Provider and Client.")
        b.paragraph("1. Scope of Services", style={"bold": True, "font_size_px": 15.0})
        b.paragraph("Define deliverables, acceptance milestones, and support terms.")
        b.paragraph("2. Compensation & Term", style={"bold": True, "font_size_px": 15.0})
        b.paragraph("Specify billing schedule, notice window, and renewal clauses.")
        b.paragraph("Authorized Signatures", style={"bold": True, "font_size_px": 14.0})
        b.paragraph("Provider: ___________________     Client: ___________________")
    else:
        b.paragraph("Applicant Name", style={"bold": True, "font_size_px": 20.0})
        b.paragraph("Hiring Manager  |  Organization")
        b.paragraph("Re: Application for Target Role", style={"bold": True})
        b.paragraph("Describe core experience, achievements, and motivation cleanly.")
        b.bullet_list(["Key measurable accomplishment", "Relevant technical expertise"])
        b.paragraph("Sincerely,\nApplicant Name")


def _build_list_schedule_template(b: DocumentBuilder, template_id: str) -> None:
    headings: dict[str, tuple[str, str, str, list[str], list[str]]] = {
        "syllabus": (
            "Course Syllabus: CS 101",
            "Instructor, office hours, and grading weights.",
            "Weekly Modules",
            ["Week 1: Foundations", "Week 2: Abstractions", "Week 3: Midterm Review"],
            ["Attendance & Labs: 30%", "Projects: 40%", "Final Exam: 30%"],
        ),
        "handbook": (
            "Engineering Team Handbook",
            "Standards for communication, code reviews, and reliability.",
            "Core Principles",
            ["Write clear specifications first", "Verify every change with automated tests"],
            ["Code review expectations", "Incident response playbook"],
        ),
        "minutes": (
            "Board Meeting Minutes",
            "Date  |  Chair  |  Quorum Verified",
            "Motions & Resolutions",
            ["Approved prior meeting minutes", "Adopted quarterly budget plan"],
            ["Action: Circulate signed packet", "Next Meeting: Next Month"],
        ),
        "sop": (
            "Standard Operating Procedure",
            "Document ID: SOP-001  |  Owner: Operations",
            "Execution Steps",
            ["1. Verify prerequisites", "2. Execute workflow stage", "3. Log completion metrics"],
            ["Required tooling verified", "Backup snapshot confirmed"],
        ),
        "changelog": (
            "Version 2026.12 Release Notes",
            "Summary of user-facing improvements and fixes.",
            "Highlights",
            ["Added: 30 starter templates", "Improved: Faster smooth ruler updates"],
            ["Fixed: Header/footer alignment", "Verified: Cross-platform parity"],
        ),
        "agenda": (
            "Workshop Agenda",
            "Half-day collaborative working session",
            "Schedule",
            ["09:00 - Kickoff", "10:15 - Deep Dive Session", "11:30 - Decisions & Wrap-up"],
            ["Bring quarterly roadmap", "Pre-read shared notes"],
        ),
        "itinerary": (
            "Travel & Conference Itinerary",
            "Dates, transit details, and local schedule.",
            "Day 1 Schedule",
            ["08:30 - Arrival & Check-in", "11:00 - Briefing", "18:30 - Team Dinner"],
            ["Hotel Confirmation: #REF-100", "Local Transit Card Ready"],
        ),
        "recipe_card": (
            "Artisan Sourdough Loaf",
            "Prep: 25 mins  |  Bake: 40 mins  |  Yield: 1 Loaf",
            "Method",
            ["Mix flour, water, salt, starter", "Fold during bulk rise", "Bake covered at 245 C"],
            ["450g bread flour", "330g warm water", "90g starter, 9g salt"],
        ),
    }
    title, sub, s1, items1, items2 = headings[template_id]
    b.paragraph(title, style={"bold": True, "font_size_px": 22.0})
    b.paragraph(sub, style={"italic": True})
    b.paragraph(s1, style={"bold": True, "font_size_px": 15.0})
    b.bullet_list(items1)
    b.paragraph("Additional Details", style={"bold": True, "font_size_px": 15.0})
    b.bullet_list(items2)


def _build_editorial_template(b: DocumentBuilder, template_id: str) -> None:
    if template_id == "certificate":
        b.paragraph("CERTIFICATE OF ACHIEVEMENT", style={"bold": True, "font_size_px": 24.0}).align(
            "center"
        )
        b.paragraph("This certificate is proudly presented to", style={"italic": True}).align(
            "center"
        )
        b.paragraph("Recipient Name", style={"bold": True, "font_size_px": 22.0}).align("center")
        b.paragraph("In recognition of outstanding dedication and excellence.").align("center")
        b.paragraph("Date  |  Authorized Signature").align("center")
        return
    titles = {
        "proposal": ("Project Proposal", "Goals, phased timeline, budget, and expected impact."),
        "newsletter": (
            "Monthly Community Newsletter",
            "Highlights, upcoming events, and contributor spotlights.",
        ),
        "research_paper": (
            "Empirical Study Title",
            "Abstract, methodology, evaluation results, and references.",
        ),
        "biography": (
            "Executive & Speaker Biography",
            "Background, keynote topics, publications, and media contact.",
        ),
        "briefing": (
            "Executive Policy Briefing",
            "Key recommendation, evidence summary, and trade-offs.",
        ),
        "portfolio": (
            "Client Case Study",
            "Challenge background, technical execution, and measurable results.",
        ),
    }
    default_pair = (template_id.replace("_", " ").title(), "Structured document layout.")
    title, subtitle = titles.get(template_id, default_pair)
    b.paragraph(title, style={"bold": True, "font_size_px": 22.0})
    b.paragraph(subtitle, style={"italic": True})
    b.paragraph("Key Section", style={"bold": True, "font_size_px": 16.0})
    b.paragraph("Replace this text with your narrative, structured points, or data tables.")
    b.paragraph("Highlights", style={"bold": True, "font_size_px": 15.0})
    b.bullet_list(["Primary takeaway or goal", "Supporting metric or milestone"])


def new_document(template: str = "blank") -> str:
    """Create a fresh starter document (key or title alias) and return layout JSON."""
    global _RUNTIME
    global _FILENAME, _FORMAT, _TITLE, _DOC_REVISION, _SAVED_REVISION
    global _IMPORT_WARNINGS, _SEARCH_QUERY, _SEARCH_OPTIONS, _FIND_INDEX, _LAST_REPLACE
    template_id = _resolve_template_id(template)
    doc = _build_template_document(template_id)
    _RUNTIME = EditorRuntime(doc)
    _reset_media()
    _reset_selection()
    _FILENAME = "Untitled.docx"
    _FORMAT = "docx"
    _TITLE = "Untitled"
    _DOC_REVISION = 0
    _SAVED_REVISION = 0
    _IMPORT_WARNINGS = []
    _SEARCH_QUERY = ""
    _SEARCH_OPTIONS = {"case_sensitive": False, "whole_word": False, "regex": False}
    _FIND_INDEX = -1
    _LAST_REPLACE = None
    _invalidate_tree()
    return get_layout_json()


def _normalize_extension_suffix(filename: str) -> str:
    base = filename.replace("\\", "/").rsplit("/", 1)[-1]
    if "." not in base:
        return ""
    return base.rsplit(".", 1)[-1].lower()


def _format_for_suffix(suffix: str) -> str:
    lowered = suffix.lower().strip(".")
    if lowered in {"markdown", "mdown", "mkd"}:
        return "md"
    if lowered in {"htm", "xhtml"}:
        return "html"
    if lowered == "dotx":
        return "docx"
    if lowered == "text":
        return "txt"
    return lowered or "txt"


def _sniff_document_filename(filename: str, data: bytes) -> str:
    suffix = _normalize_extension_suffix(filename)
    if suffix:
        return filename
    head = data[:2048].lstrip()
    if data.startswith(b"PK\x03\x04"):
        return "document.docx"
    if data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "document.doc"
    if data.startswith(b"{\\rtf"):
        return "document.rtf"
    if head.startswith(b"<") and (b"office:document" in head or b"office:document-content" in head):
        return "document.fodt"
    if head.startswith((b"<html", b"<!doctype html", b"<meta", b"<div", b"<p")):
        return "document.html"
    return "document.txt"


def _warnings_payload(result: Any) -> list[dict[str, str]]:
    warnings = getattr(result, "warnings", ()) or ()
    out: list[dict[str, str]] = []
    for warning in warnings:
        code = getattr(warning, "code", "")
        message = getattr(warning, "message", "")
        if isinstance(warning, dict):
            code = warning.get("code", code)
            message = warning.get("message", message)
        out.append({"code": str(code), "message": str(message)})
    return out


def _title_from_doc(doc: Document, filename: str) -> str:
    props = doc.properties
    if props is not None and props.title and props.title.strip():
        return props.title.strip()
    base = filename.replace("\\", "/").rsplit("/", 1)[-1]
    stem = base.rsplit(".", 1)[0] if "." in base else base
    return stem or "Untitled"


def open_bytes(
    filename: str, raw_bytes: bytes, password: str | None = None
) -> str:
    """Import any supported document format from bytes and return layout JSON."""
    global _RUNTIME
    global _FILENAME, _FORMAT, _TITLE, _DOC_REVISION, _SAVED_REVISION
    global _IMPORT_WARNINGS, _SEARCH_QUERY, _SEARCH_OPTIONS, _FIND_INDEX, _LAST_REPLACE
    data = bytes(raw_bytes)
    original_name = str(filename or "document")
    effective_name = _sniff_document_filename(original_name, data)
    try:
        result = load_document_bytes(data, effective_name, password=password)
    except DocxImportError as exc:
        if exc.code in {"ENCRYPTED", "INVALID_PASSWORD"}:
            from unified_libs.ooxml_crypto import (
                EncryptedDocumentError,
                EncryptionIntegrityError,
                UnsupportedEncryptionError,
            )

            cause = exc.__cause__
            if isinstance(cause, EncryptedDocumentError) and not isinstance(
                cause, (UnsupportedEncryptionError, EncryptionIntegrityError)
            ):
                retry = exc.code == "INVALID_PASSWORD" or password is not None
                marker = "INVALID_PASSWORD" if retry else "PASSWORD_REQUIRED"
                raise WebPasswordRequiredError(
                    f"{marker}: {exc}", retry=retry
                ) from exc
        raise
    _RUNTIME = EditorRuntime(result.doc)
    _reset_media(tuple(getattr(result, "media", ()) or ()))
    _reset_selection()
    base = original_name.replace("\\", "/").rsplit("/", 1)[-1].strip() or effective_name
    _FILENAME = base
    suffix = _normalize_extension_suffix(effective_name) or _normalize_extension_suffix(base)
    _FORMAT = _format_for_suffix(suffix)
    _TITLE = _title_from_doc(result.doc, base)
    _DOC_REVISION = 0
    _SAVED_REVISION = 0
    _IMPORT_WARNINGS = _warnings_payload(result)
    _SEARCH_QUERY = ""
    _SEARCH_OPTIONS = {"case_sensitive": False, "whole_word": False, "regex": False}
    _FIND_INDEX = -1
    _LAST_REPLACE = None
    _invalidate_tree()
    return get_layout_json()


# ---------------------------------------------------------------------------
# Layout tree, geometry and serialization


def _tree() -> LayoutTree:
    global _LAYOUT_DOC, _LAYOUT_TREE
    doc = _RUNTIME.doc
    if _LAYOUT_DOC is doc and _LAYOUT_TREE is not None:
        return _LAYOUT_TREE
    tree = create_layout_engine().layout(doc)
    _LAYOUT_DOC = doc
    _LAYOUT_TREE = tree
    return tree


def _serialize_rect(rect: geo.Rect) -> dict[str, Any]:
    return {
        "page_index": rect.page_index,
        "page": rect.page_index,
        "x": rect.x,
        "y": rect.y,
        "width": rect.width,
        "height": rect.height,
    }


def _serialize_caret(rect: geo.CaretRect | None) -> dict[str, Any] | None:
    if rect is None:
        return None
    out: dict[str, Any] = {
        "page_index": rect.page_index,
        "page": rect.page_index,
        "x": rect.x,
        "y": rect.y,
        "height": rect.height,
    }
    if rect.angle is not None:
        out["angle"] = rect.angle
    else:
        out["angle"] = None
    return out


def _serialize_border(border: Any) -> dict[str, Any] | None:
    if border is None:
        return None
    return {
        "color": border.color,
        "width": border.width_px,
        "style": border.style or "single",
    }


def _serialize_borders(borders: Any) -> dict[str, Any] | None:
    if borders is None:
        return None
    return {
        "top": _serialize_border(borders.top),
        "right": _serialize_border(borders.right),
        "bottom": _serialize_border(borders.bottom),
        "left": _serialize_border(borders.left),
    }


def _serialize_math_box(box: Any, color: str | None = None) -> dict[str, Any]:
    return {
        "width": box.width,
        "ascent": box.ascent,
        "descent": box.descent,
        "glyphs": [
            {
                "x": g.x,
                "y": g.y,
                "text": g.text,
                "size": g.size_px,
                "italic": bool(g.italic),
                "bold": bool(g.bold),
                "scaleX": g.scale_x,
            }
            for g in box.glyphs
        ],
        "rules": [{"x": r.x, "y": r.y, "w": r.w, "h": r.h} for r in box.rules],
        "color": color,
    }


def _serialize_style(style: Any) -> dict[str, Any]:
    paint = run_paint(style)
    size = float(style.font_size_px) * (SUB_SUPER_SCALE if style.vertical_align else 1.0)
    underline = underline_plan(paint.underline_style, size) if paint.underline else None
    return {
        "font": style.font_family,
        "size": size,
        "bold": bool(style.bold),
        "italic": bool(style.italic),
        "underline": paint.underline,
        "underline_style": paint.underline_style if paint.underline else None,
        "underline_color": paint.underline_color if paint.underline else None,
        "underline_thickness": getattr(underline, "thickness", None) if underline else None,
        "underline_offset": getattr(underline, "offset", None) if underline else None,
        "strike": paint.strike,
        "double_strike": bool(style.double_strikethrough),
        "color": paint.color,
        "highlight": style.highlight_color,
        "v_shift": run_vertical_shift(style),
        "width_scale": (
            style.width_scale_pct / 100.0
            if style.width_scale_pct is not None and style.width_scale_pct > 0
            else 1.0
        ),
        "vertical_align": style.vertical_align,
        "link": style.link,
        "letter_spacing": style.letter_spacing_px,
        "caps": bool(style.caps),
        "small_caps": bool(style.small_caps),
        "font_size_px": style.font_size_px,
        "char_style_id": getattr(style, "char_style_id", None),
    }


def _line_offsets(line: LineBox) -> tuple[int, int]:
    if line.fragments:
        return (
            min(frag.start_offset for frag in line.fragments),
            max(frag.end_offset for frag in line.fragments),
        )
    empty = line.empty_offset if line.empty_offset is not None else 0
    return empty, empty


def _serialize_line(
    line: LineBox,
    images: dict[str, str],
    *,
    block_id: str,
    line_index: int,
    first_line_index: int = 0,
) -> dict[str, Any]:
    start_offset, end_offset = _line_offsets(line)
    fragments: list[dict[str, Any]] = []
    for frag_index, frag in enumerate(line.fragments):
        style = frag.style
        inline = getattr(style, "inline_image", None)
        inline_out: dict[str, Any] | None = None
        if inline is not None:
            inline_out = {
                "src": inline.src,
                "data_url": _image_url_for(inline.src, images),
                "width": inline.width_px,
                "height": inline.height_px,
                "crop": _serialize_crop(inline.crop),
                "rotation": inline.rotation,
            }
        equation = frag.equation
        fragments.append(
            {
                "text": frag.text,
                "x": frag.x,
                "width": frag.width,
                "start_offset": frag.start_offset,
                "end_offset": frag.end_offset,
                "start": frag.start_offset,
                "end": frag.end_offset,
                "block_id": frag.block_id or block_id,
                "offset_map": list(frag.offset_map) if frag.offset_map is not None else None,
                "level": frag.level,
                "index": frag_index,
                "style": _serialize_style(style),
                "rtl": bool((frag.level or 0) & 1),
                "word_spacing": frag.word_spacing_px,
                "inline_image": inline_out,
                "equation": (
                    _serialize_math_box(equation, style.color) if equation is not None else None
                ),
            }
        )
    leaders = [
        {
            "x1": ld.x1,
            "x2": ld.x2,
            "kind": ld.kind,
            "color": ld.color,
            "font_size": ld.font_size_px,
        }
        for ld in (line.leaders or ())
    ]
    return {
        "y": line.y,
        "height": line.height,
        "ascent": line.ascent,
        "baseline": line.y + line.ascent,
        "x": line.fragments[0].x if line.fragments else 0.0,
        "width": (
            (line.fragments[-1].x + line.fragments[-1].width) - line.fragments[0].x
            if line.fragments
            else 0.0
        ),
        "text": "".join(frag.text for frag in line.fragments),
        "start_offset": start_offset,
        "end_offset": end_offset,
        "start": start_offset,
        "end": end_offset,
        "block_id": block_id,
        "line_index": first_line_index + line_index,
        "index": line_index,
        "fragments": fragments,
        "leaders": leaders,
        "empty_offset": line.empty_offset,
        "paragraph_end": line.paragraph_end,
        "line_break": line.line_break,
    }


def _serialize_crop(crop: Any) -> dict[str, float] | None:
    if crop is None:
        return None
    return {"left": crop.left, "top": crop.top, "right": crop.right, "bottom": crop.bottom}


def _serialize_math_box_or_none(box: Any) -> dict[str, Any] | None:
    return _serialize_math_box(box) if box is not None else None


def _serialize_shape_path(path: ShapePath | None) -> list[dict[str, Any]] | None:
    if path is None:
        return None
    out: list[dict[str, Any]] = []
    for seg in path.segments:
        kind = getattr(seg, "type", None)
        if kind == "moveTo":
            out.append({"type": "moveTo", "x": seg.x, "y": seg.y})
        elif kind == "lineTo":
            out.append({"type": "lineTo", "x": seg.x, "y": seg.y})
        elif kind == "cubicBezierTo":
            out.append(
                {
                    "type": "cubicBezierTo",
                    "x1": seg.x1,
                    "y1": seg.y1,
                    "x2": seg.x2,
                    "y2": seg.y2,
                    "x": seg.x,
                    "y": seg.y,
                }
            )
        else:
            out.append({"type": "close"})
    return out


def _serialize_shape(
    shape: PlacedShape,
    images: dict[str, str],
    model_blocks: dict[str, Block] | None = None,
) -> dict[str, Any]:
    paint = resolve_shape_paint(shape)
    children = None
    if shape.children is not None:
        children = [
            {
                "x": child.x,
                "y": child.y,
                "shape": _serialize_shape(child.shape, images, model_blocks),
            }
            for child in shape.children
        ]
    text = None
    if shape.text is not None:
        text = _serialize_shape_text(shape.text, images, model_blocks)
    fill_src = shape.fill_image_src
    return {
        "preset": shape.preset,
        "width": shape.width,
        "height": shape.height,
        "custom": _serialize_shape_path(shape.custom),
        "fill": paint.fill,
        "stroke": (
            {
                "color": paint.stroke.color,
                "width": paint.stroke.width_px,
                "dash": list(paint.stroke.dash),
            }
            if paint.stroke is not None
            else None
        ),
        "rotation": shape.rotation,
        "fill_image_src": fill_src,
        "fill_image_url": _image_url_for(fill_src, images),
        "fill_image_stretch": bool(shape.fill_image_stretch),
        "children": children,
        "text": text,
    }


def _serialize_shape_text(
    text: ShapeText,
    images: dict[str, str],
    model_blocks: dict[str, Block] | None = None,
) -> dict[str, Any]:
    return {
        "offset_x": text.offset_x,
        "offset_y": text.offset_y,
        "overflow": bool(text.overflow),
        "blocks": [_serialize_placed_block(child, images, model_blocks) for child in text.blocks],
    }


def _image_url_for(src: str | None, images: dict[str, str]) -> str | None:
    if not src:
        return None
    if src in images:
        return images[src]
    url = _data_url_for_src(src)
    if url is not None:
        images[src] = url
    return url


def _serialize_placed_block(
    pb: PlacedBlock,
    images: dict[str, str],
    model_blocks: dict[str, Block] | None = None,
) -> dict[str, Any]:
    model = model_blocks.get(pb.block_id) if model_blocks is not None else None
    if pb.image is not None:
        img = pb.image
        return {
            "kind": "image",
            "block_id": pb.block_id,
            "x": pb.x,
            "y": pb.y,
            "width": img.width,
            "height": img.height,
            "src": img.src,
            "data_url": _image_url_for(img.src, images),
            "alt": getattr(model, "alt_text", None),
            "clip": (
                {
                    "x": img.clip.x,
                    "y": img.clip.y,
                    "width": img.clip.width,
                    "height": img.clip.height,
                }
                if img.clip is not None
                else None
            ),
            "crop": _serialize_crop(img.crop),
            "rotation": img.rotation,
            "behind": bool(img.behind),
            "front": bool(img.front),
            "z": img.z,
        }
    if pb.shape is not None:
        out = _serialize_shape(pb.shape, images, model_blocks)
        out.update(
            {
                "kind": "shape",
                "block_id": pb.block_id,
                "x": pb.x,
                "y": pb.y,
                "alt": getattr(model, "alt_text", None),
                "behind": bool(pb.shape.behind),
                "front": bool(pb.shape.front),
                "z": pb.shape.z,
            }
        )
        return out
    if pb.equation is not None:
        return {
            "kind": "equation",
            "block_id": pb.block_id,
            "x": pb.x,
            "y": pb.y,
            "width": pb.equation.width,
            "height": pb.equation.height,
            "baseline": pb.equation.baseline,
            "box": _serialize_math_box_or_none(pb.equation.box),
        }
    if pb.table is not None:
        table = pb.table
        rows_out: list[dict[str, Any]] = []
        for row in table.rows:
            cells_out: list[dict[str, Any]] = []
            for cell in row.cells:
                cell_blocks = [
                    _serialize_placed_block(cb, images, model_blocks) for cb in cell.blocks
                ]
                cell_text = " ".join(
                    "".join(
                        f.get("text", "")
                        for line in cb.get("lines", [])
                        for f in line.get("fragments", [])
                    )
                    for cb in cell_blocks
                    if cb.get("kind") == "paragraph"
                ).strip()
                cells_out.append(
                    {
                        "x": cell.x,
                        "y": cell.y,
                        "width": cell.width,
                        "height": cell.height,
                        "origin_row": cell.origin_row,
                        "origin_col": cell.origin_col,
                        "shading": cell.shading,
                        "borders": _serialize_borders(cell.borders),
                        "content_clip": (
                            {
                                "x": cell.content_clip.x,
                                "y": cell.content_clip.y,
                                "width": cell.content_clip.width,
                                "height": cell.content_clip.height,
                            }
                            if cell.content_clip is not None
                            else None
                        ),
                        "rotation": (
                            {
                                "angle": cell.rotation.angle,
                                "origin_x": cell.rotation.origin_x,
                                "origin_y": cell.rotation.origin_y,
                            }
                            if cell.rotation is not None
                            else None
                        ),
                        "blocks": cell_blocks,
                        "text": cell_text,
                    }
                )
            rows_out.append({"y": row.y, "height": row.height, "cells": cells_out})
        return {
            "kind": "table",
            "block_id": pb.block_id,
            "x": table.x,
            "y": table.y,
            "width": table.width,
            "height": table.height,
            "col_widths": list(table.col_widths),
            "bidi_visual": bool(table.bidi_visual),
            "rows": rows_out,
        }
    if pb.custom is not None:
        return {
            "kind": "custom",
            "block_id": pb.block_id,
            "x": pb.x,
            "y": pb.y,
            "width": pb.custom.width,
            "height": pb.custom.height,
            "custom_type": pb.custom.custom_type,
        }

    lines_out = [
        _serialize_line(
            line,
            images,
            block_id=pb.block_id,
            line_index=line_idx,
            first_line_index=pb.first_line_index,
        )
        for line_idx, line in enumerate(pb.lines)
    ]
    if isinstance(model, Paragraph):
        text = "".join(run.text for run in model.runs)
        align = model.style.align
        paragraph_style = _serialize_para_style(model.style)
        named_style = model.style.named_style
        text_len = u16_len(text)
    else:
        text = "".join(frag["text"] for line in lines_out for frag in line["fragments"])
        align = "left"
        paragraph_style = None
        named_style = None
        text_len = pb.text_len
    marker_out = None
    if pb.marker is not None:
        marker_out = _serialize_marker(pb.marker)
    decor_out = None
    if pb.para_decor is not None:
        box = para_decor_box(pb.x, pb.y, pb.para_decor)
        decor_out = {
            "x": box.x,
            "y": box.y,
            "width": box.width,
            "height": box.height,
            "shading": pb.para_decor.shading,
            "borders": _serialize_borders(pb.para_decor.borders),
        }
    first_line_start = lines_out[0]["start_offset"] if lines_out else 0
    last_line_end = lines_out[-1]["end_offset"] if lines_out else 0
    return {
        "kind": "paragraph",
        "block_id": pb.block_id,
        "paragraph_id": pb.block_id,
        "x": pb.x,
        "y": pb.y,
        "width": max(
            (frag["x"] + frag["width"] for line in lines_out for frag in line["fragments"]),
            default=0.0,
        ),
        "height": (
            (lines_out[-1]["y"] + lines_out[-1]["height"] - lines_out[0]["y"]) if lines_out else 0.0
        ),
        "text": text,
        "text_len": text_len,
        "start_offset": first_line_start,
        "end_offset": last_line_end,
        "align": align,
        "named_style": named_style,
        "paragraph_style": paragraph_style,
        "lines": lines_out,
        "marker": marker_out,
        "decor": decor_out,
        "hidden_ranges": [list(rng) for rng in pb.hidden_ranges],
    }


def _serialize_marker(marker: BlockMarker) -> dict[str, Any]:
    return {
        "text": marker.text,
        "x": marker.x,
        "style": _serialize_style(marker.style),
    }


# ---------------------------------------------------------------------------
# Search / replace


def _search_options_from(value: Any) -> dict[str, bool]:
    options = dict(_SEARCH_OPTIONS)
    if isinstance(value, Mapping):
        if "case_sensitive" in value or "caseSensitive" in value:
            key = "case_sensitive" if "case_sensitive" in value else "caseSensitive"
            options["case_sensitive"] = bool(value[key])
        if "whole_word" in value or "wholeWord" in value:
            key = "whole_word" if "whole_word" in value else "wholeWord"
            options["whole_word"] = bool(value[key])
        if "regex" in value or "use_regex" in value or "useRegex" in value:
            key = (
                "regex"
                if "regex" in value
                else ("use_regex" if "use_regex" in value else "useRegex")
            )
            options["regex"] = bool(value[key])
    return options


def _query_from_value(value: Any) -> str | None:
    if isinstance(value, str):
        return value
    if isinstance(value, Mapping):
        for key in ("query", "find", "search", "text", "needle"):
            if key in value and value[key] is not None:
                return str(value[key])
    return None


def _search_matches_in_doc(
    doc: Document, query: str, options: Mapping[str, bool]
) -> list[dict[str, Any]]:
    if not query:
        return []
    matches: list[dict[str, Any]] = []
    flags = 0 if options.get("case_sensitive") else re.IGNORECASE
    if options.get("regex"):
        pattern_source = query
    else:
        pattern_source = re.escape(query)
    if options.get("whole_word"):
        pattern_source = rf"(?<!\w)(?:{pattern_source})(?!\w)"
    try:
        pattern = re.compile(pattern_source, flags)
    except re.error as exc:
        raise WebEditError(f"Invalid search pattern {query!r}: {exc}") from exc
    for para_order, (block_id, text) in enumerate(_paragraph_entries(doc)):
        for match in pattern.finditer(text):
            start_cp, end_cp = match.start(), match.end()
            if end_cp <= start_cp:
                continue
            start = u16_len(text[:start_cp])
            end = u16_len(text[:end_cp])
            if end <= start:
                continue
            matches.append(
                {
                    "block_id": block_id,
                    "start": start,
                    "end": end,
                    "text": match.group(0),
                    "order": para_order,
                    "index": len(matches),
                }
            )
    return matches


def _current_matches() -> list[dict[str, Any]]:
    return _search_matches_in_doc(_RUNTIME.doc, _SEARCH_QUERY, _SEARCH_OPTIONS)


def _position_order_key(doc: Document, pos: DocPosition) -> tuple[int, int]:
    for order, (block_id, _text) in enumerate(_paragraph_entries(doc)):
        if block_id == pos.block_id:
            return order, pos.offset
    return len(_paragraph_entries(doc)) + 1, pos.offset


def _rects_for_range(tree: LayoutTree, block_id: str, start: int, end: int) -> list[geo.Rect]:
    if end <= start:
        return []
    try:
        return geo.selection_rects(
            tree,
            DocSelection(
                anchor=DocPosition(block_id=block_id, offset=start),
                focus=DocPosition(block_id=block_id, offset=end),
            ),
        )
    except Exception:  # noqa: BLE001 - unplaced or stale endpoints have no rects
        return []


def _build_find_section(doc: Document, tree: LayoutTree) -> dict[str, Any]:
    matches = _current_matches()
    active_index = _FIND_INDEX if 0 <= _FIND_INDEX < len(matches) else -1
    items: list[dict[str, Any]] = []
    for i, match in enumerate(matches):
        rects = _rects_for_range(tree, match["block_id"], match["start"], match["end"])
        page_index = rects[0].page_index if rects else None
        items.append(
            {
                "index": i,
                "block_id": match["block_id"],
                "start": match["start"],
                "end": match["end"],
                "text": match["text"],
                "active": i == active_index,
                "page_index": page_index,
                "rects": [_serialize_rect(rect) for rect in rects],
            }
        )
    active = items[active_index] if active_index >= 0 else None
    return {
        "query": _SEARCH_QUERY,
        "matches": len(matches),
        "count": len(matches),
        "options": dict(_SEARCH_OPTIONS),
        "active_index": active_index,
        "index": active_index,
        "active": active,
        "active_rects": active["rects"] if active is not None else [],
        "items": items,
        "last_replace": _LAST_REPLACE,
    }


# ---------------------------------------------------------------------------
# Selection, caret, pointer and styles


def _position_json(pos: DocPosition) -> dict[str, Any]:
    return {
        "block_id": pos.block_id,
        "blockId": pos.block_id,
        "offset": pos.offset,
    }


def _parse_position(value: Any, label: str = "position") -> DocPosition:
    if isinstance(value, DocPosition):
        return value
    if isinstance(value, Mapping):
        block_id = value.get("block_id", value.get("blockId", value.get("id")))
        offset = value.get("offset", 0)
    elif isinstance(value, (list, tuple)) and len(value) >= 2:
        block_id = value[0]
        offset = value[1]
    else:
        raise WebEditError(f"Invalid {label}: expected {{block_id, offset}}")
    if not isinstance(block_id, str) or not block_id:
        raise WebEditError(f"Invalid {label}: missing block_id")
    try:
        offset_int = int(offset)
    except (TypeError, ValueError) as exc:
        raise WebEditError(f"Invalid {label}: offset must be an integer") from exc
    if offset_int < 0:
        raise WebEditError(f"Invalid {label}: offset must be >= 0")
    return DocPosition(block_id=block_id, offset=offset_int)


def _clamp_position(doc: Document, pos: DocPosition) -> DocPosition:
    if not block_exists(doc, pos.block_id):
        raise WebEditError(f"Unknown block id: {pos.block_id!r}")
    block = block_by_id(doc, pos.block_id)
    if block is None:
        return DocPosition(block_id=pos.block_id, offset=0)
    length = u16_len(text_of_runs(block.runs))
    return DocPosition(block_id=pos.block_id, offset=max(0, min(pos.offset, length)))


def _apply_selection(selection: DocSelection | None) -> None:
    undo_mgr = getattr(_RUNTIME, "_undo", None)
    close_run = getattr(undo_mgr, "close_run", None)
    if callable(close_run):
        close_run()
    _RUNTIME.selection = selection
    _RUNTIME.pending_style = None


def _ordered_selection(tree: LayoutTree, sel: DocSelection) -> tuple[DocPosition, DocPosition]:
    try:
        cmp = geo.compare_positions(tree, sel.anchor, sel.focus)
    except Exception:  # noqa: BLE001 - stale selection endpoints
        cmp = 0
    if cmp <= 0:
        return sel.anchor, sel.focus
    return sel.focus, sel.anchor


def _selection_plain_text(doc: Document, tree: LayoutTree, sel: DocSelection | None) -> str:
    if sel is None or sel.is_collapsed:
        return ""
    frm, to = _ordered_selection(tree, sel)
    try:
        payload = clipboard_payload_for(doc, frm, to)
        if payload is not None:
            return payload.text
    except Exception:  # noqa: BLE001 - selection spanning non-text endpoints
        pass
    return ""


def selection_text() -> str:
    """Return the selected plain text (empty when collapsed)."""
    return _selection_plain_text(_RUNTIME.doc, _tree(), _RUNTIME.selection)


def _selection_style_info(doc: Document, sel: DocSelection | None) -> dict[str, Any] | None:
    if sel is None:
        return None
    focus = sel.focus
    block = block_by_id(doc, focus.block_id)
    char_out: dict[str, Any] | None = None
    para_out: dict[str, Any] | None = None
    if block is not None:
        style = style_at_runs(block.runs, focus.offset)
        if style is None and block.runs:
            style = block.runs[0].style
        if style is not None:
            pending = _RUNTIME.pending_style
            if pending:
                try:
                    style = replace(style, **dict(pending))
                except Exception:  # noqa: BLE001 - ignore unknown pending key
                    pass
            char_out = _serialize_style(style)
        para_out = _serialize_para_style(block.style)
        sheet = doc.stylesheet if doc.stylesheet is not None else default_stylesheet()
        style_id = block.style.named_style or sheet.default_style_id
        named = style_by_id(sheet, style_id)
        para_out["style_id"] = style_id
        para_out["style_name"] = named.name if named is not None else style_id
    return {
        "char": char_out,
        "paragraph": para_out,
        "pending": dict(_RUNTIME.pending_style) if _RUNTIME.pending_style else None,
    }


def _build_selection_section(doc: Document, tree: LayoutTree) -> dict[str, Any]:
    sel = _RUNTIME.selection
    if sel is None:
        return {
            "collapsed": True,
            "anchor": None,
            "focus": None,
            "text": "",
            "rects": [],
            "caret": None,
            "anchor_caret": None,
            "style": None,
            "pending_style": None,
        }
    caret = None
    anchor_caret = None
    rects: list[geo.Rect] = []
    try:
        caret = geo.caret_rect(tree, sel.focus)
    except Exception:  # noqa: BLE001 - stale selection endpoint
        caret = None
    try:
        anchor_caret = geo.caret_rect(tree, sel.anchor)
    except Exception:  # noqa: BLE001
        anchor_caret = None
    if not sel.is_collapsed:
        try:
            rects = geo.selection_rects(tree, sel)
        except Exception:  # noqa: BLE001
            rects = []
    else:
        rects = []
    return {
        "collapsed": sel.is_collapsed,
        "anchor": _position_json(sel.anchor),
        "focus": _position_json(sel.focus),
        "goal_x": sel.goal_x,
        "text": _selection_plain_text(doc, tree, sel),
        "rects": [_serialize_rect(rect) for rect in rects],
        "caret": _serialize_caret(caret),
        "anchor_caret": _serialize_caret(anchor_caret),
        "style": _selection_style_info(doc, sel),
        "pending_style": dict(_RUNTIME.pending_style) if _RUNTIME.pending_style else None,
    }


def set_selection(
    value: Any, offset: int | None = None, focus: Any = None, focus_offset: int | None = None
) -> str:
    """Set the active selection from model positions and return layout JSON."""
    if isinstance(value, DocPosition) and isinstance(offset, DocPosition):
        _apply_selection(
            DocSelection(
                anchor=_clamp_position(_RUNTIME.doc, value),
                focus=_clamp_position(_RUNTIME.doc, offset),
            )
        )
        return get_layout_json()
    if isinstance(value, Mapping) and isinstance(offset, Mapping):
        anchor_pos = _parse_position(value, "anchor")
        focus_pos = _parse_position(offset, "focus")
        _apply_selection(
            DocSelection(
                anchor=_clamp_position(_RUNTIME.doc, anchor_pos),
                focus=_clamp_position(_RUNTIME.doc, focus_pos),
            )
        )
        return get_layout_json()
    if offset is not None and isinstance(value, str):
        anchor_pos = DocPosition(block_id=value, offset=max(0, int(offset)))
        if isinstance(focus, str):
            focus_pos = DocPosition(
                block_id=focus,
                offset=max(0, int(focus_offset if focus_offset is not None else offset)),
            )
        elif isinstance(focus, int):
            focus_pos = DocPosition(block_id=value, offset=max(0, focus))
        else:
            focus_pos = anchor_pos
        _apply_selection(
            DocSelection(
                anchor=_clamp_position(_RUNTIME.doc, anchor_pos),
                focus=_clamp_position(_RUNTIME.doc, focus_pos),
            )
        )
        return get_layout_json()
    if isinstance(value, DocSelection):
        selection = value
    elif isinstance(value, Mapping):

        def _nested_position(source: Mapping[str, Any], prefix: str) -> Any | None:
            camel = prefix + "BlockId"
            snake = prefix + "_block_id"
            if camel in source or snake in source:
                block = source.get(camel, source.get(snake))
                off = source.get(prefix + "Offset", source.get(prefix + "_offset", 0))
                return {"block_id": block, "offset": off}
            if isinstance(source.get(prefix), Mapping) or isinstance(
                source.get(prefix), (list, tuple)
            ):
                return source.get(prefix)
            return None

        if (
            "anchor" in value
            or "focus" in value
            or "anchorBlockId" in value
            or "anchor_block_id" in value
            or ("start" in value and isinstance(value.get("start"), Mapping))
        ):
            anchor_raw = value.get("anchor")
            if anchor_raw is None:
                anchor_raw = _nested_position(value, "anchor")
            if anchor_raw is None:
                anchor_raw = value.get("start", value.get("focus"))
            focus_raw = value.get("focus")
            if focus_raw is None:
                focus_raw = _nested_position(value, "focus")
            if focus_raw is None:
                focus_raw = anchor_raw
            anchor = _parse_position(anchor_raw, "anchor")
            focus = _parse_position(focus_raw, "focus")
        elif (
            "start" in value
            and "end" in value
            and isinstance(value.get("start"), (int, float))
            and isinstance(value.get("end"), (int, float))
        ):
            block_id = value.get("block_id", value.get("blockId"))
            anchor = _parse_position({"block_id": block_id, "offset": value.get("start")}, "anchor")
            focus = _parse_position(
                {
                    "block_id": value.get("end_block_id", block_id),
                    "offset": value.get("end"),
                },
                "focus",
            )
        else:
            anchor = _parse_position(value, "anchor")
            if isinstance(value.get("focus_position"), Mapping):
                focus = _parse_position(value["focus_position"], "focus")
            elif (
                "focus_block_id" in value
                or "focusBlockId" in value
                or "focus_offset" in value
                or "focusOffset" in value
            ):
                focus_id = value.get(
                    "focus_block_id",
                    value.get("focusBlockId", value.get("block_id", value.get("blockId"))),
                )
                focus_offset = value.get(
                    "focus_offset", value.get("focusOffset", value.get("offset", 0))
                )
                focus = _parse_position({"block_id": focus_id, "offset": focus_offset}, "focus")
            else:
                focus = anchor
        goal_x_raw = value.get("goal_x", value.get("goalX"))
        goal_x = float(goal_x_raw) if isinstance(goal_x_raw, (int, float)) else None
        anchor = _clamp_position(_RUNTIME.doc, anchor)
        focus = _clamp_position(_RUNTIME.doc, focus)
        selection = DocSelection(anchor=anchor, focus=focus, goal_x=goal_x)
    elif isinstance(value, (list, tuple)):
        if len(value) == 2:
            anchor = _clamp_position(_RUNTIME.doc, _parse_position(value, "position"))
            focus = anchor
        elif len(value) >= 4:
            anchor = _clamp_position(
                _RUNTIME.doc,
                _parse_position([value[0], value[1]], "anchor"),
            )
            focus = _clamp_position(
                _RUNTIME.doc,
                _parse_position([value[2], value[3]], "focus"),
            )
        else:
            raise WebEditError(
                "set_selection expects {anchor, focus}, {block_id, offset}, or [block_id, offset]"
            )
        selection = DocSelection(anchor=anchor, focus=focus)
    else:
        raise WebEditError(
            "set_selection expects {anchor, focus}, {block_id, offset}, or [block_id, offset]"
        )
    _apply_selection(selection)
    return get_layout_json()


def hit_test_pointer(page_index: int, x: float, y: float) -> str:
    """Resolve a rendered page coordinate to the nearest model position."""
    tree = _tree()
    tree_len = len(tree.pages)
    try:
        page_int = int(page_index)
    except (TypeError, ValueError) as exc:
        raise WebEditError("page_index must be an integer") from exc
    if page_int < 0 or (tree_len > 0 and page_int >= tree_len):
        raise WebEditError(f"Page index out of range: {page_int} (pages: {tree_len})")
    pos = geo.hit_test(tree, page_int, float(x), float(y))
    if pos is None:
        return json.dumps({"position": None, "page_index": page_int, "x": float(x), "y": float(y)})
    return json.dumps(
        {
            "position": _position_json(pos),
            "page_index": page_int,
            "x": float(x),
            "y": float(y),
            "caret": _serialize_caret(geo.caret_rect(tree, pos)),
        }
    )


def _pointer_args(value: Any) -> tuple[int, float, float, bool, bool]:
    extend = False
    if isinstance(value, Mapping):
        page_raw = value.get("page_index", value.get("page", value.get("pageIndex", 0)))
        x = value.get("x", 0.0)
        y = value.get("y", 0.0)
        extend = bool(value.get("extend", value.get("shift", False)))
    elif isinstance(value, (list, tuple)) and len(value) >= 3:
        page_raw, x, y = value[0], value[1], value[2]
        if len(value) >= 4:
            extend = bool(value[3])
    else:
        raise WebEditError(
            "set_caret_pointer expects {page_index, x, y, extend?} or [page_index, x, y]"
        )
    try:
        page_index = int(page_raw)
        xf = float(x)
        yf = float(y)
    except (TypeError, ValueError) as exc:
        raise WebEditError("set_caret_pointer requires numeric page_index, x and y") from exc
    if not (math.isfinite(xf) and math.isfinite(yf)):
        raise WebEditError("set_caret_pointer coordinates must be finite")
    return page_index, xf, yf, extend, False


def set_caret_pointer(page_index: Any, x: Any = 0.0, y: Any = 0.0, extend: bool = False) -> str:
    """Place the caret (or extend selection) from rendered page coordinates."""
    if isinstance(page_index, Mapping) or (
        isinstance(page_index, (list, tuple)) and y == 0.0 and x == 0.0
    ):
        page_int, xf, yf, ext, _ = _pointer_args(page_index)
    else:
        try:
            page_int = int(page_index)
            xf = float(x)
            yf = float(y)
        except (TypeError, ValueError) as exc:
            raise WebEditError("set_caret_pointer requires numeric page_index, x and y") from exc
        ext = bool(extend)
    tree = _tree()
    if page_int < 0 or (tree.pages and page_int >= len(tree.pages)):
        raise WebEditError(f"Page index out of range: {page_int} (pages: {len(tree.pages)})")
    pos = geo.hit_test(tree, page_int, xf, yf)
    if pos is None:
        return get_layout_json()
    old = _RUNTIME.selection
    if ext and old is not None:
        anchor = old.anchor
    else:
        anchor = pos
    _apply_selection(DocSelection(anchor=anchor, focus=pos))
    return get_layout_json()


# ---------------------------------------------------------------------------
# Caret movement


def _same_caret_xy(a: tuple[int, float, float] | None, b: tuple[int, float, float] | None) -> bool:
    if a is None or b is None:
        return a is b
    return a[0] == b[0] and abs(a[1] - b[1]) < 0.5 and abs(a[2] - b[2]) < 0.5


def _caret_xy_of(tree: LayoutTree, pos: DocPosition) -> tuple[int, float, float] | None:
    try:
        rect = geo.caret_rect(tree, pos)
    except Exception:  # noqa: BLE001
        return None
    if rect is None:
        return None
    return rect.page_index, rect.x, rect.y


def _advance_visible_offset(
    tree: LayoutTree, block_id: str, text: str, offset: int, direction: int, by_word: bool
) -> int | None:
    length = u16_len(text)
    from_xy = _caret_xy_of(tree, DocPosition(block_id=block_id, offset=offset))
    current = offset
    if direction > 0:
        while current < length:
            nxt = next_word_end(text, current) if by_word else next_grapheme(text, current)
            if nxt <= current:
                break
            current = nxt
            if not _same_caret_xy(
                from_xy, _caret_xy_of(tree, DocPosition(block_id=block_id, offset=current))
            ):
                return current
        return None
    while current > 0:
        prv = prev_word_start(text, current) if by_word else prev_grapheme(text, current)
        if prv >= current:
            break
        current = prv
        if not _same_caret_xy(
            from_xy, _caret_xy_of(tree, DocPosition(block_id=block_id, offset=current))
        ):
            return current
    return None


def _adjacent_navigable_paragraph(doc: Document, block_id: str, direction: int) -> Paragraph | None:
    paras = navigable_paragraphs(doc)
    idx = next((i for i, p in enumerate(paras) if p.id == block_id), -1)
    if idx < 0:
        return None
    target = idx + direction
    if 0 <= target < len(paras):
        return paras[target]
    return None


def _move_horizontal_target(
    doc: Document,
    tree: LayoutTree,
    pos: DocPosition,
    direction: int,
    by_word: bool,
) -> DocPosition:
    block = block_by_id(doc, pos.block_id)
    if block is None:
        return pos
    text = text_of_runs(block.runs)
    if not by_word:
        try:
            visual = geo.visual_caret_step(tree, pos, -1 if direction < 0 else 1)
        except Exception:  # noqa: BLE001
            visual = None
        if visual is not None:
            return visual
        if block.style.direction == "rtl":
            logical_dir = -direction
        else:
            logical_dir = direction
    else:
        logical_dir = direction
    stop = _advance_visible_offset(tree, pos.block_id, text, pos.offset, logical_dir, by_word)
    if stop is not None:
        return DocPosition(block_id=pos.block_id, offset=stop)
    sibling = _adjacent_navigable_paragraph(doc, pos.block_id, logical_dir)
    if sibling is None:
        return pos
    if logical_dir < 0:
        return DocPosition(block_id=sibling.id, offset=u16_len(text_of_runs(sibling.runs)))
    return DocPosition(block_id=sibling.id, offset=0)


def _move_vertical_target(
    tree: LayoutTree, sel: DocSelection, direction: str, goal_x: float | None
) -> tuple[DocPosition, float] | None:
    focus = sel.focus
    if goal_x is None:
        try:
            rect = geo.caret_rect(tree, focus)
        except Exception:  # noqa: BLE001
            rect = None
        goal_x = rect.x if rect is not None else 0.0
    try:
        target = geo.position_in_table_column(tree, focus, direction, goal_x)  # type: ignore[arg-type]
    except Exception:  # noqa: BLE001
        target = None
    if target is None:
        try:
            target = geo.position_on_adjacent_line(tree, focus, direction, goal_x)  # type: ignore[arg-type]
        except Exception:  # noqa: BLE001
            target = None
    if target is None:
        return None
    return target, goal_x


def _move_page_target(
    tree: LayoutTree,
    focus: DocPosition,
    direction: str,
    goal_x: float | None,
) -> tuple[DocPosition, float] | None:
    try:
        rect = geo.caret_rect(tree, focus)
    except Exception:  # noqa: BLE001
        rect = None
    if rect is not None and goal_x is None:
        goal_x = rect.x
    down = direction == "page_down"
    if rect is None or not tree.pages:
        edges = geo.document_edges(tree)
        if edges is None:
            return None
        target = edges.end if down else edges.start
        return target, goal_x if goal_x is not None else 0.0
    target_page = rect.page_index + (1 if down else -1)
    if 0 <= target_page < len(tree.pages):
        gx = goal_x if goal_x is not None else rect.x
        pos = geo.hit_test(tree, target_page, gx, rect.y)
        if pos is not None:
            return pos, gx
    edges = geo.document_edges(tree)
    if edges is None:
        return None
    target = edges.end if down else edges.start
    return target, goal_x if goal_x is not None else rect.x


_DIRECTION_ALIASES: Final[dict[str, str]] = {
    "left": "left",
    "arrowleft": "left",
    "right": "right",
    "arrowright": "right",
    "up": "up",
    "arrowup": "up",
    "down": "down",
    "arrowdown": "down",
    "home": "home",
    "end": "end",
    "pageup": "page_up",
    "page_up": "page_up",
    "pgup": "page_up",
    "pagedown": "page_down",
    "page_down": "page_down",
    "pgdn": "page_down",
    "docstart": "doc_start",
    "doc_start": "doc_start",
    "start": "doc_start",
    "start_doc": "doc_start",
    "docend": "doc_end",
    "doc_end": "doc_end",
    "end_doc": "doc_end",
}


def _parse_move_request(value: Any) -> tuple[str, bool, bool]:
    if isinstance(value, str):
        raw = value.strip()
        extend = False
        by_word = False
        ctrl_pressed = False
        tokens = [part.strip().lower() for part in raw.split("+") if part.strip()]
        if not tokens:
            raise WebEditError("move_caret requires a direction")
        for token in tokens[:-1]:
            if token in {"shift", "extend"}:
                extend = True
            elif token in {"ctrl", "control", "meta"}:
                by_word = True
                ctrl_pressed = True
            elif token == "word":
                by_word = True
        direction_raw = tokens[-1]
        if direction_raw in {"left_word", "word_left"}:
            return "left", extend, True
        if direction_raw in {"right_word", "word_right"}:
            return "right", extend, True
        direction = _DIRECTION_ALIASES.get(direction_raw)
        if direction is None:
            raise WebEditError(f"Unknown caret move direction: {value!r}")
        if ctrl_pressed and direction == "home":
            direction = "doc_start"
        elif ctrl_pressed and direction == "end":
            direction = "doc_end"
        if direction not in {"left", "right"}:
            by_word = False
        return direction, extend, by_word
    if isinstance(value, Mapping):
        direction_raw = value.get("direction", value.get("move", value.get("key", "")))
        if not isinstance(direction_raw, str) or not direction_raw:
            raise WebEditError("move_caret requires a direction")
        direction_key = direction_raw.strip().lower()
        direction = _DIRECTION_ALIASES.get(direction_key)
        if direction is None:
            raise WebEditError(f"Unknown caret move direction: {direction_raw!r}")
        extend = bool(value.get("extend", value.get("shift", False)))
        by_word = bool(value.get("by_word", value.get("byWord", value.get("word", False))))
        ctrl_pressed = bool(value.get("ctrl", value.get("control", False)))
        if ctrl_pressed and direction == "home":
            direction = "doc_start"
        elif ctrl_pressed and direction == "end":
            direction = "doc_end"
        by_word = (by_word or ctrl_pressed) and direction in {"left", "right"}
        return direction, extend, by_word
    raise WebEditError("move_caret expects a direction string or {direction, extend?, by_word?}")


def _action_move_caret(value: Any) -> None:
    direction, extend, by_word = _parse_move_request(value)
    doc = _RUNTIME.doc
    tree = _tree()
    if _RUNTIME.selection is None:
        _reset_selection()
    sel = _RUNTIME.selection
    if sel is None:
        return
    focus = sel.focus
    if direction in {"left", "right"}:
        if not extend and not sel.is_collapsed and not by_word:
            low, high = _ordered_selection(tree, sel)
            focus_block = block_by_id(doc, sel.focus.block_id)
            rtl = focus_block is not None and focus_block.style.direction == "rtl"
            if direction == "left":
                target = high if rtl else low
            else:
                target = low if rtl else high
            _apply_selection(DocSelection(anchor=target, focus=target))
            return
        target = _move_horizontal_target(
            doc, tree, focus, -1 if direction == "left" else 1, by_word
        )
        anchor = sel.anchor if extend else target
        _apply_selection(DocSelection(anchor=anchor, focus=target))
        return
    if direction in {"up", "down"}:
        result = _move_vertical_target(tree, sel, direction, sel.goal_x)
        if result is None:
            return
        target, goal_x = result
        anchor = sel.anchor if extend else target
        _apply_selection(DocSelection(anchor=anchor, focus=target, goal_x=goal_x))
        return
    if direction in {"home", "end"}:
        try:
            edges = geo.line_edges(tree, focus)
        except Exception:  # noqa: BLE001
            edges = None
        if edges is not None:
            target = edges.home if direction == "home" else edges.end
        else:
            block = block_by_id(doc, focus.block_id)
            if block is None:
                return
            length = u16_len(text_of_runs(block.runs))
            target = DocPosition(block_id=block.id, offset=0 if direction == "home" else length)
        anchor = sel.anchor if extend else target
        _apply_selection(DocSelection(anchor=anchor, focus=target))
        return
    if direction in {"doc_start", "doc_end"}:
        edges = geo.document_edges(tree)
        if edges is not None:
            target = edges.start if direction == "doc_start" else edges.end
        else:
            paras = navigable_paragraphs(doc)
            if not paras:
                return
            target = DocPosition(
                block_id=paras[0].id if direction == "doc_start" else paras[-1].id,
                offset=0 if direction == "doc_start" else u16_len(text_of_runs(paras[-1].runs)),
            )
        anchor = sel.anchor if extend else target
        _apply_selection(DocSelection(anchor=anchor, focus=target))
        return
    result = _move_page_target(tree, focus, direction, sel.goal_x)
    if result is None:
        return
    target, goal_x = result
    anchor = sel.anchor if extend else target
    _apply_selection(DocSelection(anchor=anchor, focus=target, goal_x=goal_x))


def _action_select_all(_value: Any = None) -> None:
    tree = _tree()
    edges = geo.document_edges(tree)
    if edges is None:
        return
    _apply_selection(DocSelection(anchor=edges.start, focus=edges.end))


def select_all() -> str:
    """Select the whole document and return layout JSON."""
    _action_select_all(None)
    return get_layout_json()


def move_caret(direction: Any, extend: bool = False) -> str:
    """Move the caret (direction string or request object) and return layout JSON."""
    if isinstance(direction, Mapping):
        value: Any = direction
    elif extend:
        value = {"direction": direction, "extend": True}
    else:
        value = direction
    _action_move_caret(value)
    return get_layout_json()


# ---------------------------------------------------------------------------
# Edit action helpers


def _ensure_selection() -> None:
    if _RUNTIME.selection is None:
        _reset_selection()


def _dispatch_command(command: Any, origin: str | None = None) -> bool:
    _ensure_selection()
    before = _RUNTIME.doc
    if origin is None:
        _RUNTIME.dispatch(command)
    else:

        def wrapped(state: Any) -> Transaction | None:
            trn = command(state)
            if trn is None:
                return None
            return Transaction(
                ops=trn.ops,
                selection_after=trn.selection_after,
                origin=origin,  # type: ignore[arg-type]
            )

        _RUNTIME.dispatch(wrapped)
    if _RUNTIME.doc is not before:
        _touch_document()
        return True
    return False


def _dispatch_transaction(
    ops: Sequence[Any], selection_after: DocSelection | None, origin: str = "command"
) -> bool:
    if not ops:
        return False
    before = _RUNTIME.doc
    _RUNTIME.dispatch(
        lambda _state: Transaction(
            ops=list(ops),
            selection_after=selection_after,
            origin=origin,  # type: ignore[arg-type]
        )
    )
    if _RUNTIME.doc is not before:
        _touch_document()
        return True
    return False


def _apply_char_patch(patch: Mapping[str, Any]) -> None:
    _ensure_selection()
    sel = _RUNTIME.selection
    if sel is None:
        return
    if not sel.is_collapsed:
        _dispatch_command(set_char_style(patch))
        return
    pending = dict(_RUNTIME.pending_style or {})
    pending.update(patch)
    _RUNTIME.pending_style = pending


def _toggle_vertical_action(which: str) -> None:
    _ensure_selection()
    sel = _RUNTIME.selection
    if sel is None:
        return
    if not sel.is_collapsed:
        _dispatch_command(toggle_vertical_align(which))  # type: ignore[arg-type]
        return
    block = block_by_id(_RUNTIME.doc, sel.focus.block_id)
    inherited = style_at_runs(block.runs, sel.focus.offset) if block is not None else None
    pending = dict(_RUNTIME.pending_style or {})
    current = pending.get(
        "vertical_align",
        getattr(inherited, "vertical_align", None) if inherited is not None else None,
    )
    pending["vertical_align"] = None if current == which else which
    _RUNTIME.pending_style = pending


def _toggle_highlight_action(color: str) -> None:
    _ensure_selection()
    sel = _RUNTIME.selection
    if sel is None:
        return
    if not sel.is_collapsed:
        _dispatch_command(toggle_highlight(color))
        return
    block = block_by_id(_RUNTIME.doc, sel.focus.block_id)
    inherited = style_at_runs(block.runs, sel.focus.offset) if block is not None else None
    pending = dict(_RUNTIME.pending_style or {})
    current = pending.get(
        "highlight_color",
        getattr(inherited, "highlight_color", None) if inherited is not None else None,
    )
    pending["highlight_color"] = None if current == color else color
    _RUNTIME.pending_style = pending


def _normalize_color(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise WebEditError("Color must be a string")
    raw = value.strip()
    if not raw or raw.lower() in {"none", "transparent", "clear"}:
        return None
    if re.fullmatch(r"[0-9a-fA-F]{3}", raw):
        return "#" + "".join(ch * 2 for ch in raw)
    if re.fullmatch(r"[0-9a-fA-F]{6}", raw):
        return "#" + raw
    return raw


def _parse_numeric(value: Any, label: str) -> float:
    if isinstance(value, Mapping):
        for key in (label, "value", "px", "pt", "size"):
            if key in value and isinstance(value[key], (int, float)):
                raw = float(value[key])
                if key == "pt":
                    raw = raw * 96.0 / 72.0
                return raw
        if "font_size_px" in value and isinstance(value["font_size_px"], (int, float)):
            return float(value["font_size_px"])
        raise WebEditError(f"{label} requires a numeric value")
    if isinstance(value, (int, float)):
        raw = float(value)
    elif isinstance(value, str):
        text = value.strip().lower()
        factor = 1.0
        if text.endswith("pt"):
            factor = 96.0 / 72.0
            text = text[:-2].strip()
        elif text.endswith("px"):
            text = text[:-2].strip()
        try:
            raw = float(text) * factor
        except ValueError as exc:
            raise WebEditError(f"Invalid {label}: {value!r}") from exc
    else:
        raise WebEditError(f"{label} requires a numeric value")
    if not math.isfinite(raw):
        raise WebEditError(f"{label} must be finite")
    return raw


def _resolve_paragraph_style_id(doc: Document, value: Any) -> tuple[str, bool]:
    raw = value
    if isinstance(value, Mapping):
        for key in ("id", "style", "name", "style_id", "styleId"):
            if key in value and value[key] is not None:
                raw = value[key]
                break
    if not isinstance(raw, str) or not raw.strip():
        raise WebEditError("set_paragraph_style requires a style id or name")
    target = raw.strip()
    sheet = doc.stylesheet if doc.stylesheet is not None else default_stylesheet()
    normalized = re.sub(r"[\s_\-]+", "", target).lower()

    def _find(source: Stylesheet) -> str | None:
        for style in source.styles:
            if style_type(style) != "paragraph":
                continue
            if (
                style.id == target
                or style.name.casefold() == target.casefold()
                or re.sub(r"[\s_\-]+", "", style.id).lower() == normalized
                or re.sub(r"[\s_\-]+", "", style.name).lower() == normalized
            ):
                return style.id
        return None

    found = _find(sheet)
    if found is not None:
        return found, False
    builtin = _find(_extended_default_stylesheet())
    if builtin is not None:
        return builtin, True
    raise WebEditError(f"Unknown paragraph style: {target!r}")


def _action_set_font_size(value: Any) -> None:
    size = _parse_numeric(value, "font_size")
    if size <= 0:
        raise WebEditError("font_size must be positive")
    size = max(1.0, min(size, 1000.0))
    _apply_char_patch({"font_size_px": size})


def _action_set_font_family(value: Any) -> None:
    raw = value
    if isinstance(value, Mapping):
        for key in ("family", "font_family", "fontFamily", "font", "value"):
            if key in value and value[key] is not None:
                raw = value[key]
                break
    if not isinstance(raw, str) or not raw.strip():
        raise WebEditError("set_font_family requires a font family name")
    _apply_char_patch({"font_family": raw.strip()})


def _action_set_text_color(value: Any) -> None:
    raw = value
    if isinstance(value, Mapping):
        for key in ("color", "value", "hex"):
            if key in value:
                raw = value[key]
                break
    color = _normalize_color(raw)
    if color is None:
        color = "#202124"
    _apply_char_patch({"color": color})


def _action_set_highlight(value: Any) -> None:
    raw = value
    if isinstance(value, Mapping):
        for key in ("color", "highlight", "value"):
            if key in value:
                raw = value[key]
                break
    color = _normalize_color(raw)
    _apply_char_patch({"highlight_color": color})


def _action_set_line_spacing(value: Any) -> None:
    _ensure_selection()
    patch: dict[str, Any] = {}
    if isinstance(value, Mapping):
        if "px" in value or "pt" in value or "line_height_px" in value or "lineHeightPx" in value:
            raw = value.get(
                "px", value.get("pt", value.get("line_height_px", value.get("lineHeightPx")))
            )
            if "pt" in value:
                px = float(value["pt"]) * 96.0 / 72.0
            else:
                px = float(raw)
            if not math.isfinite(px) or px <= 0:
                raise WebEditError("Line spacing must be positive")
            rule = str(value.get("rule", value.get("line_rule", "exact"))).lower()
            if rule not in {"exact", "atleast", "at_least"}:
                rule = "exact"
            patch = {
                "line_rule": "atLeast" if rule in {"atleast", "at_least"} else "exact",
                "line_height_px": px,
            }
        else:
            raw = value.get(
                "line_height",
                value.get("lineHeight", value.get("multiplier", value.get("value", 1.0))),
            )
            mult = float(raw)
            if not math.isfinite(mult) or mult <= 0:
                raise WebEditError("Line spacing multiplier must be positive")
            patch = {"line_height": mult, "line_rule": None, "line_height_px": None}
    elif isinstance(value, str):
        text = value.strip().lower()
        aliases = {"single": 1.0, "double": 2.0, "one_half": 1.5, "1.5": 1.5}
        if text in aliases:
            patch = {"line_height": aliases[text], "line_rule": None, "line_height_px": None}
        else:
            mult = _parse_numeric(text, "line_spacing")
            if mult <= 0:
                raise WebEditError("Line spacing must be positive")
            patch = {"line_height": mult, "line_rule": None, "line_height_px": None}
    elif isinstance(value, (int, float)):
        mult = float(value)
        if not math.isfinite(mult) or mult <= 0:
            raise WebEditError("Line spacing must be positive")
        patch = {"line_height": mult, "line_rule": None, "line_height_px": None}
    else:
        raise WebEditError("set_line_spacing expects a multiplier or {px, rule?}")
    _dispatch_command(set_para_props(patch))


def _action_insert_table(value: Any) -> None:
    if isinstance(value, Mapping):
        rows = value.get("rows", 3)
        cols = value.get("cols", value.get("columns", 3))
    elif isinstance(value, (list, tuple)) and len(value) >= 2:
        rows, cols = value[0], value[1]
    elif isinstance(value, str) and "x" in value.lower():
        parts = value.lower().split("x", 1)
        rows, cols = parts[0], parts[1]
    else:
        rows, cols = 3, 3
    try:
        rows_int = int(rows)
        cols_int = int(cols)
    except (TypeError, ValueError) as exc:
        raise WebEditError("insert_table requires integer rows and cols") from exc
    if rows_int < 1 or cols_int < 1:
        raise WebEditError("insert_table requires rows >= 1 and cols >= 1")
    if rows_int > 200 or cols_int > 50:
        raise WebEditError("insert_table dimensions are too large")
    before = _RUNTIME.doc
    _dispatch_command(insert_table(rows_int, cols_int))
    if _RUNTIME.doc is before:
        raise WebEditError("insert_table requires a collapsed caret in a body paragraph")
    before_ids = {block.id for block in _walk_blocks(before.blocks)}
    inserted = next(
        (
            block
            for block in _walk_blocks(_RUNTIME.doc.blocks)
            if isinstance(block, TableBlock) and block.id not in before_ids
        ),
        None,
    )
    if inserted is not None:
        first_para = next(
            (
                child
                for row in inserted.rows
                for cell in row.cells
                for child in cell.blocks
                if isinstance(child, Paragraph)
            ),
            None,
        )
        if first_para is not None:
            target = DocPosition(block_id=first_para.id, offset=0)
            _apply_selection(DocSelection(anchor=target, focus=target))


def _decode_base64_payload(raw: str) -> bytes:
    text = raw.strip()
    if text.startswith("data:"):
        decoded = _decode_data_url(text)
        if decoded is None:
            raise WebEditError("Malformed data URL for insert_image")
        try:
            return base64.b64decode(text.partition(",")[2], validate=True)
        except Exception as exc:  # noqa: BLE001
            raise WebEditError("Malformed base64 image data") from exc
    try:
        return base64.b64decode(text, validate=False)
    except Exception as exc:  # noqa: BLE001
        raise WebEditError("Malformed base64 image data") from exc


def _image_dimensions(data: bytes, mime: str) -> tuple[float, float] | None:
    try:
        if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
            width = int.from_bytes(data[16:20], "big")
            height = int.from_bytes(data[20:24], "big")
            if width > 0 and height > 0:
                return float(width), float(height)
        if data.startswith((b"GIF87a", b"GIF89a")) and len(data) >= 10:
            width = int.from_bytes(data[6:8], "little")
            height = int.from_bytes(data[8:10], "little")
            if width > 0 and height > 0:
                return float(width), float(height)
        if data.startswith(b"BM") and len(data) >= 26:
            width = abs(int.from_bytes(data[18:22], "little", signed=True))
            height = abs(int.from_bytes(data[22:26], "little", signed=True))
            if width > 0 and height > 0:
                return float(width), float(height)
        if data.startswith(b"\xff\xd8"):
            i = 2
            while i + 9 < len(data):
                if data[i] != 0xFF:
                    i += 1
                    continue
                marker = data[i + 1]
                if marker in {0xD8, 0xD9} or 0xD0 <= marker <= 0xD7:
                    i += 2
                    continue
                if i + 3 >= len(data):
                    break
                seglen = int.from_bytes(data[i + 2 : i + 4], "big")
                if seglen < 2:
                    break
                if marker in {
                    0xC0,
                    0xC1,
                    0xC2,
                    0xC3,
                    0xC5,
                    0xC6,
                    0xC7,
                    0xC9,
                    0xCA,
                    0xCB,
                    0xCD,
                    0xCE,
                    0xCF,
                } and i + 9 <= len(data):
                    height = int.from_bytes(data[i + 5 : i + 7], "big")
                    width = int.from_bytes(data[i + 7 : i + 9], "big")
                    if width > 0 and height > 0:
                        return float(width), float(height)
                    break
                i += 2 + seglen
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP" and len(data) >= 30:
            chunk = data[12:16]
            if chunk == b"VP8X":
                width = 1 + int.from_bytes(data[24:27], "little")
                height = 1 + int.from_bytes(data[27:30], "little")
                return float(width), float(height)
            if chunk == b"VP8 " and len(data) >= 30:
                width = int.from_bytes(data[26:28], "little") & 0x3FFF
                height = int.from_bytes(data[28:30], "little") & 0x3FFF
                if width and height:
                    return float(width), float(height)
        if mime == "image/svg+xml" or b"<svg" in data[:1024]:
            text = data[:4096].decode("utf-8", errors="ignore")
            width_match = re.search(r'<svg[^>]*\bwidth=["\']([0-9.]+)(?:px)?["\']', text)
            height_match = re.search(r'<svg[^>]*\bheight=["\']([0-9.]+)(?:px)?["\']', text)
            if width_match and height_match:
                return float(width_match.group(1)), float(height_match.group(1))
            view_box = re.search(
                r'viewBox=["\']\s*[0-9.\-]+\s+[0-9.\-]+\s+([0-9.]+)\s+([0-9.]+)', text
            )
            if view_box:
                return float(view_box.group(1)), float(view_box.group(2))
    except Exception:  # noqa: BLE001
        return None
    return None


def _decode_image_value(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        if value.startswith("data:"):
            decoded = _decode_data_url(value)
            if decoded is None:
                raise WebEditError("Malformed data URL for insert_image")
            mime, data = decoded
            return {"bytes": data, "mime": mime}
        text = value.strip()
        if text:
            data = _decode_base64_payload(text)
            return {"bytes": data, "mime": _sniff_mime(data)}
        raise WebEditError("insert_image requires image data")
    if isinstance(value, (bytes, bytearray, memoryview)):
        data = bytes(value)
        return {"bytes": data, "mime": _sniff_mime(data)}
    if not isinstance(value, Mapping):
        raise WebEditError("insert_image requires {data_url|base64|bytes, ...}")
    data_url = None
    for key in ("data_url", "dataUrl", "src", "url"):
        raw = value.get(key)
        if isinstance(raw, str) and raw.startswith("data:"):
            data_url = raw
            break
    if data_url is not None:
        decoded = _decode_data_url(data_url)
        if decoded is None:
            raise WebEditError("Malformed data URL for insert_image")
        mime, data = decoded
    else:
        buf = value.get("bytes")
        if isinstance(buf, (bytes, bytearray, memoryview)):
            data = bytes(buf)
        elif isinstance(buf, list) and all(isinstance(x, int) for x in buf):
            data = bytes(buf)
        else:
            raw_b64 = value.get("base64", value.get("b64", value.get("content_base64")))
            if not isinstance(raw_b64, str) or not raw_b64.strip():
                raise WebEditError("insert_image requires data_url, base64, or bytes image data")
            data = _decode_base64_payload(raw_b64)
        mime = value.get("mime", value.get("mime_type", value.get("mimeType")))
        if not isinstance(mime, str) or not mime or mime == "application/octet-stream":
            mime = _sniff_mime(data)
    if not data:
        raise WebEditError("insert_image received empty image data")
    out: dict[str, Any] = {
        "bytes": data,
        "mime": mime,
        "name": str(value.get("name", "image")),
    }
    for key, out_key in (
        ("width", "width"),
        ("height", "height"),
        ("width_px", "width"),
        ("height_px", "height"),
        ("alt", "alt"),
        ("alt_text", "alt"),
    ):
        if key in value and value[key] is not None:
            out[out_key] = value[key]
    if "width_px" in value and "width" not in value:
        out["width"] = value["width_px"]
    if "height_px" in value and "height" not in value:
        out["height"] = value["height_px"]
    return out


def _action_insert_image(value: Any) -> None:
    decoded = _decode_image_value(value)
    data: bytes = decoded["bytes"]
    mime: str = decoded["mime"]
    media_id = media_id_for_bytes(data)
    src = f"sw-image:{media_id[:16]}"
    if src in _MEDIA and _MEDIA[src] != data:
        src = f"sw-image:{media_id}"
    _MEDIA[src] = data
    _MEDIA_MIME[src] = mime
    dims = _image_dimensions(data, mime)
    width_raw = decoded.get("width")
    height_raw = decoded.get("height")
    try:
        width = float(width_raw) if width_raw is not None else (dims[0] if dims else 240.0)
        height = float(height_raw) if height_raw is not None else (dims[1] if dims else 160.0)
    except (TypeError, ValueError) as exc:
        raise WebEditError("insert_image width/height must be numeric") from exc
    if not (math.isfinite(width) and math.isfinite(height)) or width <= 0 or height <= 0:
        if dims is not None:
            width, height = dims
        else:
            width, height = 240.0, 160.0
    _ensure_selection()
    before = _RUNTIME.doc
    sel = _RUNTIME.selection
    if sel is not None and sel.is_collapsed and is_in_cell(_RUNTIME.doc, sel.focus.block_id):
        _dispatch_command(insert_image_in_cell(src, width, height, media_id))
    else:
        _dispatch_command(insert_image(src, width, height, media_id))
    if _RUNTIME.doc is before:
        raise WebEditError("insert_image requires a collapsed caret in a paragraph")


_SHAPE_ALIASES: Final[dict[str, str]] = {
    "rectangle": "rect",
    "square": "rect",
    "rounded": "roundRect",
    "roundedrect": "roundRect",
    "roundrect": "roundRect",
    "circle": "ellipse",
    "oval": "ellipse",
    "ellipse": "ellipse",
    "triangle": "triangle",
    "diamond": "diamond",
    "arrow": "rightArrow",
    "rightarrow": "rightArrow",
    "leftarrow": "leftArrow",
    "line": "line",
    "pentagon": "pentagon",
    "hexagon": "hexagon",
    "star": "star5",
    "star5": "star5",
    "parallelogram": "parallelogram",
    "trapezoid": "trapezoid",
    "uparrow": "upArrow",
    "downarrow": "downArrow",
}


def _action_insert_shape(value: Any) -> None:
    preset_raw = (
        value.get("preset", value.get("shape", "rect")) if isinstance(value, Mapping) else value
    )
    if not isinstance(preset_raw, str) or not preset_raw.strip():
        raise WebEditError("insert_shape requires a preset name")
    normalized = re.sub(r"[\s_\-]+", "", preset_raw.strip()).lower()
    preset = _SHAPE_ALIASES.get(normalized)
    if preset is None:
        valid = ", ".join(sorted(set(_SHAPE_ALIASES.values())))
        raise WebEditError(f"Unknown shape preset: {preset_raw!r}. Available: {valid}")
    before = _RUNTIME.doc
    _dispatch_command(insert_shape(preset))  # type: ignore[arg-type]
    if _RUNTIME.doc is before:
        raise WebEditError("insert_shape requires a collapsed caret in a body paragraph")


def _action_insert_equation(value: Any) -> None:
    latex = value
    mathml: str | None = None
    inline = False
    if isinstance(value, Mapping):
        mathml_raw = value.get("mathml")
        if isinstance(mathml_raw, str) and mathml_raw.strip():
            mathml = mathml_raw
        latex = value.get("latex", value.get("equation", value.get("text", value.get("value"))))
        inline = bool(value.get("inline", False))
        if str(value.get("mode", "")).lower() == "inline":
            inline = True
    if mathml is None and (not isinstance(latex, str) or not latex.strip()):
        raise WebEditError("insert_equation requires LaTeX or MathML text")
    try:
        if mathml is not None:
            equation = equation_from_mathml(mathml, display=not inline)
        else:
            assert isinstance(latex, str)
            equation = equation_from_latex(latex, False if inline else True)
    except Exception as exc:  # noqa: BLE001
        raise WebEditError(f"Invalid equation input: {exc}") from exc
    _ensure_selection()
    before = _RUNTIME.doc
    if inline:
        _dispatch_command(insert_inline_equation(equation))
    else:
        _dispatch_command(insert_equation(equation))
    if _RUNTIME.doc is before:
        raise WebEditError("insert_equation requires a collapsed caret in a body paragraph")


def _action_insert_symbol(value: Any) -> None:
    if not isinstance(value, Mapping):
        raise WebEditError("insert_symbol requires {font, char}")
    font = str(value.get("font", "Symbol"))
    char = str(value.get("char", value.get("code", "")))
    if not re.fullmatch(r"[0-9a-fA-F]{2,6}", char):
        raise WebEditError("insert_symbol char must be a hexadecimal code point")
    _ensure_selection()
    before = _RUNTIME.doc
    _dispatch_command(insert_symbol_cmd(font, char))
    if _RUNTIME.doc is before:
        raise WebEditError("insert_symbol requires a collapsed caret in a body paragraph")


def _action_insert_text_box(value: Any) -> None:
    from solidwriting.editor.commands import fresh_block_id, insert_text_box

    shape_id = fresh_block_id()
    para_id = fresh_block_id()
    before = _RUNTIME.doc
    _dispatch_command(insert_text_box(shape_id, para_id))
    if _RUNTIME.doc is before:
        raise WebEditError("insert_text_box requires a collapsed caret in a body paragraph")


def _action_set_link(value: Any) -> None:
    url_raw: Any = value
    if isinstance(value, Mapping):
        if value.get("remove"):
            url_raw = None
        else:
            url_raw = value.get("url", value.get("href", value.get("link")))
    if url_raw is None or (isinstance(url_raw, str) and not url_raw.strip()):
        url: str | None = None
    elif isinstance(url_raw, str):
        url = url_raw.strip()
        if re.match(r"^(?:javascript|data|vbscript):", url, re.IGNORECASE):
            raise WebEditError("Link URL must use http, https, mailto or an in-document anchor")
    else:
        raise WebEditError("set_link requires a URL string or null to remove the link")
    before = _RUNTIME.doc
    _dispatch_command(set_link_cmd(url))
    if _RUNTIME.doc is before:
        raise WebEditError(
            "Select text or put the caret inside a word before adding a link"
            if url is not None
            else "Select linked text or put the caret inside a link to remove it"
        )


def _action_set_paragraph_style(value: Any) -> None:
    style_id, needs_builtin = _resolve_paragraph_style_id(_RUNTIME.doc, value)
    if not needs_builtin:
        _dispatch_command(apply_named_style(style_id))
        return
    _ensure_selection()
    doc = _RUNTIME.doc
    sheet = doc.stylesheet if doc.stylesheet is not None else default_stylesheet()
    extended = _extended_default_stylesheet()
    extra = style_by_id(extended, style_id)
    if extra is None:
        raise WebEditError(f"Unknown paragraph style: {style_id!r}")
    merged_sheet = replace(
        sheet,
        styles=(*sheet.styles, extra),
    )
    resolved = resolve_style(merged_sheet, style_id)
    ops: list[Any] = [SetStylesheetOp(stylesheet=merged_sheet)]
    seen: set[str] = set()
    for segment in selected_segments(_RUNTIME.state()):
        if segment.block.id in seen:
            continue
        seen.add(segment.block.id)
        ops.extend(restyle_ops(segment.block, resolved.char, resolved.para, style_id))
    _dispatch_transaction(ops, _RUNTIME.selection, "command")


def _action_set_paragraph_spacing(value: Any) -> None:
    before = 0.0
    after = 0.0
    if isinstance(value, Mapping):
        before_raw = value.get("before", value.get("space_before_px", 0.0))
        after_raw = value.get("after", value.get("space_after_px", 0.0))
        before = float(before_raw or 0.0)
        after = float(after_raw or 0.0)
    elif isinstance(value, (list, tuple)) and len(value) >= 2:
        before, after = float(value[0]), float(value[1])
    elif isinstance(value, (int, float)):
        before = after = float(value)
    else:
        raise WebEditError("set_paragraph_spacing expects {before, after} or [before, after]")
    if not (math.isfinite(before) and math.isfinite(after)) or before < 0 or after < 0:
        raise WebEditError("Paragraph spacing must be finite and >= 0")
    _dispatch_command(set_para_props({"space_before_px": before, "space_after_px": after}))


# ---------------------------------------------------------------------------
# Find / replace actions


def _parse_replace_request(value: Any) -> tuple[str, str]:
    global _SEARCH_QUERY, _SEARCH_OPTIONS
    query = _SEARCH_QUERY
    replacement = ""
    if isinstance(value, str):
        replacement = value
    elif isinstance(value, Mapping):
        found_query = _query_from_value(value)
        if found_query is not None:
            query = found_query
            _SEARCH_QUERY = query
        if any(
            key in value
            for key in (
                "case_sensitive",
                "caseSensitive",
                "whole_word",
                "wholeWord",
                "regex",
                "use_regex",
                "useRegex",
            )
        ):
            _SEARCH_OPTIONS = _search_options_from(value)
        for key in ("replace", "replacement", "with", "text", "value"):
            if key in value and value[key] is not None:
                replacement = str(value[key])
                break
    elif value is None:
        replacement = ""
    else:
        raise WebEditError("replace expects a replacement string or {query, replace}")
    if not query:
        raise WebEditError("No active search query; run find first")
    return query, replacement


def _replace_runs_range(
    runs: Sequence[Run], start: int, end: int, replacement: str
) -> tuple[Run, ...]:
    length = u16_len(text_of_runs(runs))
    head = slice_runs(runs, 0, start)
    tail = slice_runs(runs, end, length)
    style = _fallback_style(runs, start)
    middle: tuple[Run, ...] = (Run(text=replacement, style=style),) if replacement else ()
    return normalize_runs((*head, *middle, *tail), style)


def _selection_matches_index(sel: DocSelection, match: Mapping[str, Any]) -> bool:
    if sel.is_collapsed:
        return False
    if sel.anchor.block_id != match["block_id"] or sel.focus.block_id != match["block_id"]:
        return False
    lo = min(sel.anchor.offset, sel.focus.offset)
    hi = max(sel.anchor.offset, sel.focus.offset)
    return lo == match["start"] and hi == match["end"]


def _next_match_index(matches: Sequence[Mapping[str, Any]], forward: bool) -> int:
    if not matches:
        return -1
    sel = _RUNTIME.selection
    doc = _RUNTIME.doc
    if sel is not None:
        for i, match in enumerate(matches):
            if _selection_matches_index(sel, match):
                if forward:
                    return i + 1 if i + 1 < len(matches) else 0
                return i - 1 if i >= 1 else len(matches) - 1
        focus_order, focus_offset = _position_order_key(doc, sel.focus)
        if forward:
            for i, match in enumerate(matches):
                if (match["order"], match["start"]) >= (focus_order, focus_offset):
                    if match["block_id"] == sel.focus.block_id and match["end"] <= focus_offset:
                        continue
                    if match["order"] == focus_order and match["start"] < focus_offset:
                        continue
                    return i
            return 0
        for i in range(len(matches) - 1, -1, -1):
            match = matches[i]
            if (match["order"], match["end"]) <= (focus_order, focus_offset):
                return i
        return len(matches) - 1
    return 0 if forward else len(matches) - 1


def _select_match(match: Mapping[str, Any], index: int) -> None:
    global _FIND_INDEX
    _FIND_INDEX = index
    _apply_selection(
        DocSelection(
            anchor=DocPosition(block_id=match["block_id"], offset=match["start"]),
            focus=DocPosition(block_id=match["block_id"], offset=match["end"]),
        )
    )


def _action_find(value: Any) -> None:
    global _SEARCH_QUERY, _SEARCH_OPTIONS, _FIND_INDEX
    if isinstance(value, Mapping):
        parsed_query = _query_from_value(value)
        if parsed_query is not None:
            _SEARCH_QUERY = parsed_query
        _SEARCH_OPTIONS = _search_options_from(value)
    elif value is None:
        _SEARCH_QUERY = ""
    else:
        _SEARCH_QUERY = str(value)
    matches = _current_matches()
    _FIND_INDEX = 0 if matches else -1


def _action_find_direction(forward: bool) -> Any:
    def handler(value: Any) -> None:
        global _SEARCH_QUERY, _SEARCH_OPTIONS, _FIND_INDEX
        if isinstance(value, Mapping):
            parsed_query = _query_from_value(value)
            if parsed_query is not None:
                _SEARCH_QUERY = parsed_query
            if any(
                key in value
                for key in (
                    "case_sensitive",
                    "caseSensitive",
                    "whole_word",
                    "wholeWord",
                    "regex",
                    "use_regex",
                    "useRegex",
                )
            ):
                _SEARCH_OPTIONS = _search_options_from(value)
        elif isinstance(value, str) and value:
            _SEARCH_QUERY = value
        matches = _current_matches()
        if not matches:
            _FIND_INDEX = -1
            return
        wrap = True
        if isinstance(value, Mapping):
            wrap = bool(value.get("wrap", True))
        sel = _RUNTIME.selection
        index = _next_match_index(matches, forward)
        if not wrap and sel is not None:
            if forward and index == 0 and not _selection_matches_index(sel, matches[0]):
                key = _position_order_key(_RUNTIME.doc, sel.focus)
                if (matches[0]["order"], matches[0]["start"]) < key:
                    return
            if not forward and index == len(matches) - 1:
                key = _position_order_key(_RUNTIME.doc, sel.focus)
                if (matches[-1]["order"], matches[-1]["end"]) > key:
                    return
        _select_match(matches[index], index)

    return handler


def _action_replace(value: Any) -> None:
    global _FIND_INDEX, _LAST_REPLACE
    query, replacement = _parse_replace_request(value)
    matches = _current_matches()
    if not matches:
        _LAST_REPLACE = {
            "query": query,
            "replacement": replacement,
            "count": 0,
            "mode": "replace",
        }
        _FIND_INDEX = -1
        return
    target_index = -1
    sel = _RUNTIME.selection
    if sel is not None:
        for i, match in enumerate(matches):
            if _selection_matches_index(sel, match):
                target_index = i
                break
    if target_index < 0:
        target_index = _next_match_index(matches, True)
        if target_index < 0:
            target_index = 0
    match = matches[target_index]
    block_id = match["block_id"]
    block = block_by_id(_RUNTIME.doc, block_id)
    if block is None:
        raise WebEditError(f"Cannot replace match in unknown block {block_id!r}")
    new_runs = _replace_runs_range(block.runs, int(match["start"]), int(match["end"]), replacement)
    caret_after = DocPosition(block_id=block_id, offset=int(match["start"]) + u16_len(replacement))
    changed = _dispatch_transaction(
        [SetRunsOp(block_id=block_id, runs=new_runs)],
        DocSelection(anchor=caret_after, focus=caret_after),
        "command",
    )
    _LAST_REPLACE = {
        "query": query,
        "replacement": replacement,
        "count": 1 if changed else 0,
        "mode": "replace",
    }
    post_matches = _current_matches()
    if post_matches:
        _FIND_INDEX = min(target_index, len(post_matches) - 1)
    else:
        _FIND_INDEX = -1


def _action_replace_all(value: Any) -> None:
    global _FIND_INDEX, _LAST_REPLACE
    query, replacement = _parse_replace_request(value)
    matches = _current_matches()
    if not matches:
        _LAST_REPLACE = {
            "query": query,
            "replacement": replacement,
            "count": 0,
            "mode": "replace_all",
        }
        _FIND_INDEX = -1
        return
    by_block: dict[str, list[dict[str, Any]]] = {}
    for match in matches:
        by_block.setdefault(match["block_id"], []).append(match)
    ops: list[SetRunsOp] = []
    for block_id, block_matches in by_block.items():
        block = block_by_id(_RUNTIME.doc, block_id)
        if block is None:
            continue
        runs = block.runs
        for match in sorted(block_matches, key=lambda m: int(m["start"]), reverse=True):
            runs = _replace_runs_range(runs, int(match["start"]), int(match["end"]), replacement)
        ops.append(SetRunsOp(block_id=block_id, runs=runs))
    first = matches[0]
    caret_after = DocPosition(block_id=first["block_id"], offset=int(first["start"]))
    changed = _dispatch_transaction(
        ops,
        DocSelection(anchor=caret_after, focus=caret_after),
        "command",
    )
    _LAST_REPLACE = {
        "query": query,
        "replacement": replacement,
        "count": len(matches) if changed else 0,
        "mode": "replace_all",
    }
    post_matches = _current_matches()
    _FIND_INDEX = 0 if post_matches else -1


# ---------------------------------------------------------------------------
# Clipboard


def _current_clipboard_flavors() -> dict[str, Any] | None:
    sel = _RUNTIME.selection
    if sel is None or sel.is_collapsed:
        return None
    tree = _tree()
    frm, to = _ordered_selection(tree, sel)
    try:
        payload = clipboard_payload_for(_RUNTIME.doc, frm, to)
    except Exception:  # noqa: BLE001 - unsupported/non-text endpoints
        return None
    if payload is None:
        return None
    token = ""
    if payload.content is not None:
        token = register_content(payload.content)
    return {
        "text": payload.text,
        "html": payload.html,
        "token": token,
        "selection": {
            "anchor": _position_json(sel.anchor),
            "focus": _position_json(sel.focus),
            "text": payload.text,
        },
    }


def copy_selection() -> str:
    """Copy the current selection to the internal clipboard and return its flavors JSON."""
    global _CLIPBOARD_PAYLOAD, _CLIPBOARD_TOKEN, _CLIPBOARD_CONTENT
    flavors = _current_clipboard_flavors()
    if flavors is None:
        return json.dumps({"text": "", "html": "", "token": "", "selection": None})
    payload_content = None
    if flavors["token"]:
        payload_content = content_for_token(flavors["token"])
    _CLIPBOARD_PAYLOAD = flavors
    _CLIPBOARD_TOKEN = str(flavors["token"])
    _CLIPBOARD_CONTENT = payload_content
    return json.dumps(flavors)


def _action_copy_selection(_value: Any = None) -> None:
    copy_selection()


def cut_selection() -> str:
    """Copy the current selection, delete it, and return clipboard flavors JSON."""
    flavors_json = copy_selection()
    if _RUNTIME.selection is not None and not _RUNTIME.selection.is_collapsed:
        _dispatch_command(delete_backward(), origin="command")
    return flavors_json


def _action_cut_selection(_value: Any = None) -> None:
    cut_selection()


def _paste_fragment(fragment: DocFragment | None) -> bool:
    if fragment is None or not fragment.blocks:
        return False
    _ensure_selection()
    return _dispatch_command(insert_fragment(fragment))


def _paste_content(content: ClipboardContent | None) -> bool:
    if content is None:
        return False
    _ensure_selection()
    if content.blocks is not None and content.blocks.blocks:
        from solidwriting.editor.commands import insert_block_fragment

        before = _RUNTIME.doc
        _dispatch_command(insert_block_fragment(content.blocks))
        if _RUNTIME.doc is not before:
            return True
    if content.fragment is not None:
        return _paste_fragment(content.fragment)
    return False


def paste_text(text: str) -> str:
    """Insert plain text (multi-line becomes multiple paragraphs) at the selection."""
    if not isinstance(text, str):
        raise WebEditError("paste_text requires a string")
    _paste_fragment(text_to_fragment(text))
    return get_layout_json()


def paste_html(html: str) -> str:
    """Insert an HTML clipboard fragment at the selection, falling back to text."""
    if not isinstance(html, str):
        raise WebEditError("paste_html requires a string")
    fragment = html_to_fragment(html)
    if fragment is None:
        return paste_text(re.sub(r"<[^>]+>", "", html))
    _paste_fragment(fragment)
    return get_layout_json()


def paste_clipboard(payload: Any = None) -> str:
    """Paste internal/current clipboard content or a provided payload."""
    if payload is None:
        content = _CLIPBOARD_CONTENT
        if content is None and _CLIPBOARD_TOKEN:
            content = content_for_token(_CLIPBOARD_TOKEN)
        if _paste_content(content):
            return get_layout_json()
        fallback = _CLIPBOARD_PAYLOAD
        if fallback is not None:
            if fallback.get("html"):
                return paste_html(str(fallback["html"]))
            return paste_text(str(fallback.get("text", "")))
        return get_layout_json()
    if isinstance(payload, str):
        return paste_text(payload)
    if isinstance(payload, Mapping):
        token = payload.get("token")
        internal: ClipboardContent | None = None
        if isinstance(token, str) and token:
            internal = content_for_token(token)
            if internal is None and token == _CLIPBOARD_TOKEN:
                internal = _CLIPBOARD_CONTENT
        if internal is None and payload.get("internal"):
            internal = _CLIPBOARD_CONTENT
        if internal is not None and _paste_content(internal):
            return get_layout_json()
        if payload.get("html"):
            return paste_html(str(payload["html"]))
        if isinstance(payload.get("text"), str):
            return paste_text(str(payload["text"]))
        raise WebEditError("paste payload must include token, html, or text")
    raise WebEditError("paste payload must be a string or object")


def _action_paste_text(value: Any) -> None:
    if isinstance(value, Mapping):
        value = value.get("text", value.get("value", ""))
    paste_text("" if value is None else str(value))


def _action_paste_html(value: Any) -> None:
    if isinstance(value, Mapping):
        value = value.get("html", value.get("value", ""))
    paste_html("" if value is None else str(value))


def _action_paste(value: Any = None) -> None:
    paste_clipboard(value)


def _action_paste_clipboard(value: Any = None) -> None:
    paste_clipboard(value)


# ---------------------------------------------------------------------------
# Document title / filename / save state


def _action_set_title(value: Any) -> None:
    global _TITLE
    title = str(value or "").strip()
    if not title:
        raise WebEditError("set_title requires a non-empty title")
    doc = _RUNTIME.doc
    props = doc.properties
    if props is None:
        props = DocProperties(title=title)
    else:
        props = replace(props, title=title)
    new_doc = replace(doc, properties=props)
    _dispatch_transaction([SetDocumentOp(doc=new_doc)], _RUNTIME.selection, "command")
    _TITLE = title


def _action_set_filename(value: Any) -> None:
    global _FILENAME, _FORMAT, _TITLE
    if isinstance(value, Mapping):
        raw = value.get("filename", value.get("name", ""))
    else:
        raw = value
    if not isinstance(raw, str) or not raw.strip():
        raise WebEditError("set_filename requires a non-empty filename")
    base = raw.replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not base:
        raise WebEditError("set_filename requires a non-empty filename")
    _FILENAME = base
    suffix = _normalize_extension_suffix(base)
    if suffix:
        _FORMAT = _format_for_suffix(suffix)
    props = _RUNTIME.doc.properties
    if props is None or not (props.title and props.title.strip()):
        stem = base.rsplit(".", 1)[0] if "." in base else base
        _TITLE = stem or "Untitled"


def mark_saved() -> None:
    """Mark the current document state as saved (clears the dirty flag)."""
    global _SAVED_REVISION
    _SAVED_REVISION = _DOC_REVISION


def _action_mark_saved(_value: Any = None) -> None:
    mark_saved()


# ---------------------------------------------------------------------------
# Edit action dispatch


def _action_insert_text(value: Any) -> None:
    if isinstance(value, Mapping):
        value = value.get("text", value.get("value", ""))
    if not isinstance(value, str):
        raise WebEditError("insert_text requires a string value")
    _ensure_selection()
    if value:
        sel = _RUNTIME.selection
        origin = "command" if sel is not None and not sel.is_collapsed else None
        _dispatch_command(insert_text(value), origin=origin)


def _action_insert_paragraph(_value: Any = None) -> None:
    _dispatch_command(split_paragraph())


def _action_insert_line_break(_value: Any = None) -> None:
    _ensure_selection()
    sel = _RUNTIME.selection
    origin = "command" if sel is not None and not sel.is_collapsed else None
    _dispatch_command(insert_text("\v"), origin=origin)


def _action_delete_backward(_value: Any = None) -> None:
    _dispatch_command(delete_backward(), origin="command")


def _action_delete_forward(_value: Any = None) -> None:
    _dispatch_command(delete_forward(), origin="command")


def _action_undo(_value: Any = None) -> None:
    before = _RUNTIME.doc
    _RUNTIME.undo()
    if _RUNTIME.doc is not before:
        _touch_document()


def _action_redo(_value: Any = None) -> None:
    before = _RUNTIME.doc
    _RUNTIME.redo()
    if _RUNTIME.doc is not before:
        _touch_document()


def _action_set_selection(value: Any) -> None:
    set_selection(value)


def _action_set_caret_pointer(value: Any) -> None:
    set_caret_pointer(value)


def _toggle_style_and_touch(key: str) -> None:
    before = _RUNTIME.doc
    _RUNTIME.toggle_style(key)
    if _RUNTIME.doc is not before:
        _touch_document()


def _action_toggle_bold(_value: Any = None) -> None:
    _toggle_style_and_touch("bold")


def _action_toggle_italic(_value: Any = None) -> None:
    _toggle_style_and_touch("italic")


def _action_toggle_underline(_value: Any = None) -> None:
    _toggle_style_and_touch("underline")


def _action_toggle_strike(_value: Any = None) -> None:
    _toggle_style_and_touch("strikethrough")


def _action_toggle_subscript(_value: Any = None) -> None:
    _toggle_vertical_action("sub")


def _action_toggle_superscript(_value: Any = None) -> None:
    _toggle_vertical_action("super")


def _action_toggle_highlight(value: Any = None) -> None:
    color_raw = value
    if isinstance(value, Mapping):
        color_raw = value.get("color", value.get("value", "#ffeb3b"))
    color = _normalize_color(color_raw if color_raw is not None else "#ffeb3b") or "#ffeb3b"
    _toggle_highlight_action(color)


def _action_set_align(value: Any) -> None:
    raw = value
    if isinstance(value, Mapping):
        raw = value.get("align", value.get("alignment", value.get("value")))
    if raw not in ("left", "center", "right", "justify"):
        raise WebEditError("set_align requires one of: left, center, right, justify")
    _dispatch_command(set_alignment(raw))  # type: ignore[arg-type]


def _action_set_direction(value: Any) -> None:
    raw = value
    if isinstance(value, Mapping):
        raw = value.get("direction", value.get("value"))
    if raw not in ("ltr", "rtl"):
        raise WebEditError("set_direction requires 'ltr' or 'rtl'")
    _dispatch_command(set_direction(raw))  # type: ignore[arg-type]


def _action_toggle_bullet_list(_value: Any = None) -> None:
    _dispatch_command(toggle_list("bullet"))


def _action_toggle_numbered_list(_value: Any = None) -> None:
    _dispatch_command(toggle_list("decimal"))


def _action_increase_indent(value: Any = None) -> None:
    step = _parse_numeric(value, "indent") if value is not None else 36.0
    if step <= 0:
        step = 36.0
    _dispatch_command(adjust_indent_cmd(step))


def _action_decrease_indent(value: Any = None) -> None:
    step = _parse_numeric(value, "indent") if value is not None else 36.0
    if step <= 0:
        step = 36.0
    _dispatch_command(adjust_indent_cmd(-step))


def _action_change_list_level(value: Any) -> None:
    raw = value
    if isinstance(value, Mapping):
        raw = value.get("direction", value.get("delta", value.get("value")))
    if raw in ("increase", "promote", "indent", 1, "1"):
        delta = 1
    elif raw in ("decrease", "demote", "outdent", -1, "-1"):
        delta = -1
    else:
        raise WebEditError("change_list_level expects 'increase' or 'decrease'")
    _dispatch_command(change_list_level(delta))  # type: ignore[arg-type]


def _action_clear_formatting(_value: Any = None) -> None:
    _ensure_selection()
    sel = _RUNTIME.selection
    if sel is None:
        return
    if sel.is_collapsed:
        _RUNTIME.pending_style = None
        return
    _dispatch_command(clear_char_formatting())


def _action_insert_page_break(_value: Any = None) -> None:
    _dispatch_command(insert_page_break())


_ACTION_HANDLERS: dict[str, Any] = {
    "insert_text": _action_insert_text,
    "insert_paragraph": _action_insert_paragraph,
    "insert_line_break": _action_insert_line_break,
    "delete_backward": _action_delete_backward,
    "delete_forward": _action_delete_forward,
    "undo": _action_undo,
    "redo": _action_redo,
    "set_selection": _action_set_selection,
    "set_caret_pointer": _action_set_caret_pointer,
    "move_caret": _action_move_caret,
    "select_all": _action_select_all,
    "toggle_bold": _action_toggle_bold,
    "toggle_italic": _action_toggle_italic,
    "toggle_underline": _action_toggle_underline,
    "toggle_strike": _action_toggle_strike,
    "toggle_subscript": _action_toggle_subscript,
    "toggle_superscript": _action_toggle_superscript,
    "toggle_highlight": _action_toggle_highlight,
    "set_font_family": _action_set_font_family,
    "set_font_size": _action_set_font_size,
    "set_text_color": _action_set_text_color,
    "set_highlight": _action_set_highlight,
    "set_align": _action_set_align,
    "set_direction": _action_set_direction,
    "set_paragraph_style": _action_set_paragraph_style,
    "set_line_spacing": _action_set_line_spacing,
    "set_paragraph_spacing": _action_set_paragraph_spacing,
    "toggle_bullet_list": _action_toggle_bullet_list,
    "toggle_numbered_list": _action_toggle_numbered_list,
    "increase_indent": _action_increase_indent,
    "decrease_indent": _action_decrease_indent,
    "change_list_level": _action_change_list_level,
    "clear_formatting": _action_clear_formatting,
    "insert_table": _action_insert_table,
    "insert_image": _action_insert_image,
    "insert_page_break": _action_insert_page_break,
    "insert_shape": _action_insert_shape,
    "insert_equation": _action_insert_equation,
    "insert_symbol": _action_insert_symbol,
    "insert_text_box": _action_insert_text_box,
    "set_link": _action_set_link,
    "find": _action_find,
    "find_next": _action_find_direction(True),
    "find_previous": _action_find_direction(False),
    "replace": _action_replace,
    "replace_all": _action_replace_all,
    "copy": _action_copy_selection,
    "copy_selection": _action_copy_selection,
    "cut": _action_cut_selection,
    "cut_selection": _action_cut_selection,
    "paste": _action_paste,
    "paste_text": _action_paste_text,
    "paste_html": _action_paste_html,
    "paste_clipboard": _action_paste_clipboard,
    "set_title": _action_set_title,
    "set_filename": _action_set_filename,
    "mark_saved": _action_mark_saved,
}


def apply_edit(action: str, value: Any = None) -> str:
    """Apply an edit action and return fresh layout JSON."""
    if not isinstance(action, str) or not action:
        raise WebEditError("Edit action must be a non-empty string")
    handler = _ACTION_HANDLERS.get(action)
    if handler is None:
        raise WebEditError(
            f"Unknown edit action: {action!r}. Available actions: "
            + ", ".join(sorted(_ACTION_HANDLERS))
        )
    handler(value)
    return get_layout_json()


def apply_edit_json(action: str, value_json: str | None = None) -> str:
    """Apply an edit action whose value arrives as JSON text (Web Worker boundary)."""
    value: Any = None
    if value_json not in (None, "", "null", "undefined"):
        try:
            value = json.loads(str(value_json))
        except (TypeError, ValueError) as exc:
            raise WebEditError(f"Invalid JSON edit value: {exc}") from exc
    return apply_edit(action, value)


# ---------------------------------------------------------------------------
# Export


def _export_pdf(doc: Document, images: dict[str, bytes]) -> bytes:
    support = _pdf_support_data()
    if not support.get("available"):
        raise PDFUnavailableError(
            "PDF export is unavailable in this build ("
            + str(support.get("reason") or "PDF runtime missing")
            + "). No substitute or truncated PDF was generated."
        )
    try:
        from solidwriting.formats.pdf import run_pdf_export

        result = run_pdf_export(doc, images=images)
    except ModuleNotFoundError as exc:
        raise PDFUnavailableError(
            f"PDF export is unavailable in this build: missing optional module "
            f"{exc.name!r}. No substitute or truncated PDF was generated."
        ) from exc
    except Exception as exc:  # noqa: BLE001 - report the real failure, never fake a PDF
        raise WebExportError(f"PDF export failed: {exc}") from exc
    payload = getattr(result, "bytes", b"")
    if not isinstance(payload, (bytes, bytearray)) or not payload.startswith(b"%PDF-"):
        raise WebExportError("PDF export failed: engine returned no valid PDF payload.")
    return bytes(payload)


def _export_txt(doc: Document) -> bytes:
    lines: list[str] = []

    def paragraph_text(block: Paragraph) -> str:
        return text_of_runs(block.runs).replace("\v", "\n").replace("\u2028", "\n")

    def walk(blocks: Sequence[Block] | None) -> None:
        if not blocks:
            return
        for block in blocks:
            if isinstance(block, Paragraph):
                lines.append(paragraph_text(block))
            elif isinstance(block, TableBlock):
                for row in block.rows:
                    cells: list[str] = []
                    for cell in row.cells:
                        cell_paras = [
                            paragraph_text(b) for b in cell.blocks if isinstance(b, Paragraph)
                        ]
                        cells.append(" ".join(p.replace("\n", " ") for p in cell_paras).strip())
                    lines.append("\t".join(cells))
            elif isinstance(block, ShapeBlock) and block.text is not None:
                walk(block.text.blocks)
            elif isinstance(block, ImageBlock):
                lines.append(getattr(block, "alt_text", None) or "")

    walk(doc.blocks)
    text = "\n".join(lines)
    if text and not text.endswith("\n"):
        text += "\n"
    return text.encode("utf-8")


def _normalize_export_format(fmt: str) -> str:
    raw = str(fmt or "").strip().lower().lstrip(".")
    alias_key = re.sub(r"[\s_\-]+", "", raw)
    canonical = _EXPORT_ALIASES.get(raw) or _EXPORT_ALIASES.get(alias_key)
    if canonical is None:
        raise WebExportError(f"Unsupported web export format: {fmt!r}")
    return canonical


def export_bytes(fmt: str, password: str | None = None) -> bytes:
    """Export the active document to docx, docm, odt, ott, fodt, rtf, md, html, txt or PDF bytes."""
    canonical = _normalize_export_format(fmt)
    if password is not None and canonical not in {"docx", "docm", "odt", "ott"}:
        raise WebExportError(
            "Password encryption is supported only for docx, docm, odt, and ott."
        )
    doc = _RUNTIME.doc
    images = _document_images(doc)
    if canonical == "docx":
        res = write_docx(doc, images=images)
        out = res.bytes if hasattr(res, "bytes") else bytes(res)  # type: ignore[arg-type]
    elif canonical == "docm":
        res_m = write_docm(doc, images=images)
        out = res_m.bytes if hasattr(res_m, "bytes") else bytes(res_m)  # type: ignore[arg-type]
    elif canonical == "odt":
        res_o = write_odt(doc, images=images)
        out = res_o.bytes if hasattr(res_o, "bytes") else bytes(res_o)  # type: ignore[arg-type]
    elif canonical == "ott":
        res_t = write_ott(doc, images=images)
        out = res_t.bytes if hasattr(res_t, "bytes") else bytes(res_t)  # type: ignore[arg-type]
    elif canonical == "fodt":
        res_f = write_fodt(doc, images=images)
        out = res_f.bytes if hasattr(res_f, "bytes") else bytes(res_f)  # type: ignore[arg-type]
    elif canonical == "rtf":
        out = export_rtf(doc, images=images)
    elif canonical == "md":
        out = export_markdown(doc, images=images)
    elif canonical == "html":
        out = export_html(doc, images=images)
    elif canonical == "txt":
        out = _export_txt(doc)
    elif canonical == "pdf":
        out = _export_pdf(doc, images)
    else:  # pragma: no cover - alias table keeps this unreachable
        raise WebExportError(f"Unsupported web export format: {fmt!r}")
    payload = bytes(out)
    if password is not None:
        from unified_libs.ooxml_crypto import encrypt_odt, encrypt_ooxml_agile

        payload = (
            encrypt_ooxml_agile(payload, password)
            if canonical in {"docx", "docm"}
            else encrypt_odt(payload, password)
        )
    mark_saved()
    return payload


# ---------------------------------------------------------------------------
# Layout JSON


def get_layout_json() -> str:
    """Paginate the active document and serialize positioned Canvas2D primitives."""
    doc = _RUNTIME.doc
    tree = _tree()
    images: dict[str, str] = {}
    pages_out: list[dict[str, Any]] = []
    model_blocks: dict[str, Block] = {}
    for block in _walk_blocks(doc.blocks):
        model_blocks[block.id] = block
    section = doc.section
    for band in (
        section.header,
        section.footer,
        section.header_first,
        section.header_even,
        section.footer_first,
        section.footer_even,
    ):
        for block in _walk_blocks(band):
            model_blocks[block.id] = block

    for pg in tree.pages:
        items = [_serialize_placed_block(pb, images, model_blocks) for pb in pg.blocks]
        page_out: dict[str, Any] = {
            "number": pg.number,
            "index": pg.index,
            "width": pg.width_px,
            "height": pg.height_px,
            "background": pg.page_color_hex,
            "blocks": items,
        }
        if pg.header:
            page_out["header"] = [
                _serialize_placed_block(pb, images, model_blocks) for pb in pg.header
            ]
        if pg.footer:
            page_out["footer"] = [
                _serialize_placed_block(pb, images, model_blocks) for pb in pg.footer
            ]
        pages_out.append(page_out)

    stats = _document_stats(doc, tree)
    styles = _serialize_styles(doc)
    capabilities = _capabilities()
    metadata = _build_metadata(
        doc,
        tree,
        stats=stats,
        styles=styles,
        capabilities=capabilities,
    )
    find_section = _build_find_section(doc, tree)
    selection_section = _build_selection_section(doc, tree)
    return json.dumps(
        {
            "pages": pages_out,
            "images": images,
            "stats": stats,
            "find": find_section,
            "selection": selection_section,
            "selection_rects": selection_section["rects"],
            "caret": selection_section["caret"],
            "metadata": metadata,
            "styles": styles,
            "title": metadata["title"],
            "filename": metadata["filename"],
            "format": metadata["format"],
            "dirty": metadata["dirty"],
            "can_undo": metadata["can_undo"],
            "can_redo": metadata["can_redo"],
            "capabilities": capabilities,
        }
    )
