# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Semantic HTML5 serialization for SolidWriting document models."""

from __future__ import annotations

import html
from collections.abc import Mapping
from dataclasses import dataclass, field

from solidwriting.model.document import (
    Document,
    ImageBlock,
    Paragraph,
    Run,
    TableBlock,
)

from ._shared import (
    WarnCallback,
    _emit_document_warnings,
    _is_safe_link,
    _render_image_src,
)


def _heading_level(paragraph: Paragraph) -> int | None:
    named = (paragraph.style.named_style or "").lower()
    if named.startswith("heading"):
        digits = "".join(ch for ch in named if ch.isdigit())
        return max(1, min(6, int(digits))) if digits else 1
    outline = paragraph.style.outline_level
    if outline is not None and 0 <= outline <= 5:
        return outline + 1
    return None


def _render_inline_html(
    runs: tuple[Run, ...],
    images: Mapping[str, bytes] | None,
    *,
    embed_images: bool,
    asset_prefix: str,
    assets: dict[str, bytes],
    asset_names: dict[str, str],
    suppress_bold: bool = False,
    suppress_css: bool = False,
    suppress_font_size: bool = False,
) -> str:
    spans: list[str] = []
    for run in runs:
        image = run.style.inline_image
        if image is not None:
            src = _render_image_src(
                image.src,
                images,
                embed_images=embed_images,
                asset_prefix=asset_prefix,
                assets=assets,
                asset_names=asset_names,
            )
            if src:
                alt = html.escape(image.alt_text or "", quote=True)
                spans.append(
                    f'<img src="{src}" alt="{alt}" '
                    f'width="{round(image.width_px)}" '
                    f'height="{round(image.height_px)}">'
                )
            continue
        text = html.escape(run.text, quote=False).replace("\n", "<br>")
        if not text:
            continue
        font = run.style.font_family or ""
        lowered_font = font.lower()
        is_code = any(token in lowered_font for token in ("courier", "consolas", "mono"))
        if is_code:
            text = f"<code>{text}</code>"
        if run.style.bold and not suppress_bold:
            text = f"<strong>{text}</strong>"
        if run.style.italic:
            text = f"<em>{text}</em>"
        if run.style.underline:
            text = f"<u>{text}</u>"
        if run.style.strikethrough:
            text = f"<s>{text}</s>"
        link = _is_safe_link(run.style.link)
        if link:
            text = f'<a href="{html.escape(link, quote=True)}">{text}</a>'
        css: list[str] = []
        color = run.style.color
        if color and color.lower() not in ("#000000", "#202124", "#1a1a2e", "#000"):
            css.append(f"color:{color}")
        if run.style.highlight_color:
            css.append(f"background-color:{run.style.highlight_color}")
        if font and not is_code and not lowered_font.startswith(("georgia", "times")):
            css.append(f"font-family:{font}")
        if (
            run.style.font_size_px
            and not suppress_font_size
            and abs(run.style.font_size_px - 16.0) > 0.01
        ):
            css.append(f"font-size:{run.style.font_size_px:g}px")
        if css and not suppress_css:
            text = f'<span style="{html.escape(";".join(css), quote=True)}">{text}</span>'
        spans.append(text)
    return "".join(spans)


def _render_image_block(
    block: ImageBlock,
    images: Mapping[str, bytes] | None,
    *,
    embed_images: bool,
    asset_prefix: str,
    assets: dict[str, bytes],
    asset_names: dict[str, str],
) -> str | None:
    src = _render_image_src(
        block.src,
        images,
        embed_images=embed_images,
        asset_prefix=asset_prefix,
        assets=assets,
        asset_names=asset_names,
    )
    if not src:
        return None
    alt = html.escape(block.alt_text or "", quote=True)
    style = (
        f' style="text-align: {block.align}"' if block.align in ("center", "right") else ""
    )
    return (
        f"<p{style}><img src=\"{src}\" alt=\"{alt}\" "
        f"width=\"{round(block.width_px)}\" height=\"{round(block.height_px)}\"></p>"
    )


def _list_kind(doc: Document, paragraph: Paragraph) -> str:
    ref = paragraph.style.list
    if ref is None:
        return "bullet"
    definition = doc.lists.get(ref.list_id) if doc.lists else None
    if definition is not None and definition.levels:
        index = min(max(0, ref.level), len(definition.levels) - 1)
        if definition.levels[index].format != "bullet":
            return "number"
    return "bullet"


@dataclass(slots=True)
class _ListNode:
    tag: str
    items: list[tuple[str, list[_ListNode]]] = field(default_factory=list)


def _render_nested_list_html(entries: list[tuple[str, int, str]]) -> list[str]:
    if not entries:
        return []
    base_level = entries[0][1]
    roots: list[_ListNode] = []
    stack: list[tuple[int, _ListNode]] = []
    for kind, level, inner in entries:
        rel = max(0, level - base_level)
        tag = "ol" if kind == "number" else "ul"
        while stack and stack[-1][0] > rel:
            stack.pop()
        if not stack:
            node = _ListNode(tag)
            roots.append(node)
            stack = [(rel, node)]
            node.items.append((inner, []))
            continue
        top_level, top = stack[-1]
        if rel > top_level:
            child = _ListNode(tag)
            if top.items:
                top.items[-1][1].append(child)
            else:
                top.items.append(("", [child]))
            stack.append((rel, child))
            child.items.append((inner, []))
            continue
        if top.tag != tag:
            stack.pop()
            sibling = _ListNode(tag)
            if stack:
                parent = stack[-1][1]
                if parent.items:
                    parent.items[-1][1].append(sibling)
                    stack.append((rel, sibling))
                    sibling.items.append((inner, []))
                    continue
                roots.append(sibling)
                stack = [(rel, sibling)]
                sibling.items.append((inner, []))
                continue
            roots.append(sibling)
            stack = [(rel, sibling)]
            sibling.items.append((inner, []))
            continue
        top.items.append((inner, []))

    def render(node: _ListNode) -> str:
        parts = [f"<{node.tag}>"]
        for inner, children in node.items:
            parts.append(f"<li>{inner}")
            for child in children:
                parts.append(render(child))
            parts.append("</li>")
        parts.append(f"</{node.tag}>")
        return "".join(parts)

    return [render(node) for node in roots]


def _render_html_body(
    doc: Document,
    images: Mapping[str, bytes] | None,
    *,
    embed_images: bool,
    asset_prefix: str,
    assets: dict[str, bytes],
    asset_names: dict[str, str],
) -> str:
    blocks = list(doc.blocks)
    body: list[str] = []
    index = 0
    while index < len(blocks):
        block = blocks[index]
        if isinstance(block, ImageBlock):
            rendered = _render_image_block(
                block,
                images,
                embed_images=embed_images,
                asset_prefix=asset_prefix,
                assets=assets,
                asset_names=asset_names,
            )
            if rendered:
                body.append(rendered)
            index += 1
            continue
        if isinstance(block, TableBlock):
            rows_html: list[str] = []
            for row in block.rows:
                cells_html: list[str] = []
                for cell in row.cells:
                    paragraphs = [
                        child for child in cell.blocks if isinstance(child, Paragraph)
                    ]
                    inner = "<br>".join(
                        _render_inline_html(
                            paragraph.runs,
                            images,
                            embed_images=embed_images,
                            asset_prefix=asset_prefix,
                            assets=assets,
                            asset_names=asset_names,
                        )
                        for paragraph in paragraphs
                    )
                    attrs: list[str] = []
                    if cell.col_span and cell.col_span > 1:
                        attrs.append(f'colspan="{cell.col_span}"')
                    if cell.row_span and cell.row_span > 1:
                        attrs.append(f'rowspan="{cell.row_span}"')
                    cell_css: list[str] = []
                    if cell.shading:
                        cell_css.append(f"background-color:{cell.shading}")
                    if paragraphs:
                        align = paragraphs[0].style.align
                        if align in ("center", "right", "justify"):
                            cell_css.append(f"text-align:{align}")
                    if cell_css:
                        attrs.append(f'style="{html.escape(";".join(cell_css), quote=True)}"')
                    attr_text = (" " + " ".join(attrs)) if attrs else ""
                    cells_html.append(f"<td{attr_text}>{inner}</td>")
                rows_html.append("<tr>" + "".join(cells_html) + "</tr>")
            body.append("<table>" + "".join(rows_html) + "</table>")
            index += 1
            continue
        if not isinstance(block, Paragraph):
            index += 1
            continue
        if block.style.list is not None:
            entries: list[tuple[str, int, str]] = []
            while index < len(blocks):
                current = blocks[index]
                if not isinstance(current, Paragraph) or current.style.list is None:
                    break
                kind = "number" if _list_kind(doc, current) == "number" else "bullet"
                level = max(0, current.style.list.level)
                inner = _render_inline_html(
                    current.runs,
                    images,
                    embed_images=embed_images,
                    asset_prefix=asset_prefix,
                    assets=assets,
                    asset_names=asset_names,
                )
                entries.append((kind, level, inner))
                index += 1
            body.extend(_render_nested_list_html(entries))
            continue
        align_attr = (
            f' style="text-align: {block.style.align}"'
            if block.style.align in ("center", "right", "justify")
            else ""
        )
        named = (block.style.named_style or "").lower()
        if named == "quote":
            inner = _render_inline_html(
                block.runs,
                images,
                embed_images=embed_images,
                asset_prefix=asset_prefix,
                assets=assets,
                asset_names=asset_names,
            )
            body.append(f"<blockquote><p{align_attr}>{inner}</p></blockquote>")
            index += 1
            continue
        heading_level = _heading_level(block)
        if heading_level is not None:
            inner = _render_inline_html(
                block.runs,
                images,
                embed_images=embed_images,
                asset_prefix=asset_prefix,
                assets=assets,
                asset_names=asset_names,
                suppress_bold=True,
                suppress_font_size=True,
            )
            body.append(f"<h{heading_level}{align_attr}>{inner}</h{heading_level}>")
        else:
            inner = _render_inline_html(
                block.runs,
                images,
                embed_images=embed_images,
                asset_prefix=asset_prefix,
                assets=assets,
                asset_names=asset_names,
            )
            body.append(f"<p{align_attr}>{inner}</p>")
        index += 1
    return "\n".join(body)


def _render_html_document(
    doc: Document,
    *,
    title: str | None,
    images: Mapping[str, bytes] | None,
    embed_images: bool,
    asset_prefix: str,
    assets: dict[str, bytes],
) -> bytes:
    document_title = (
        title
        if title is not None
        else (
            doc.properties.title
            if doc.properties is not None and doc.properties.title
            else "Document"
        )
    )
    body = _render_html_body(
        doc,
        images,
        embed_images=embed_images,
        asset_prefix=asset_prefix,
        assets=assets,
        asset_names={},
    )
    doc_html = (
        "<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\">"
        f"<title>{html.escape(document_title)}</title>"
        "<style>body{font-family:Georgia,serif;line-height:1.5;}"
        "table{border-collapse:collapse;}"
        "td,th{border:1px solid #ccc;padding:4px 8px;}</style></head>\n<body>\n"
        + body
        + "\n</body></html>\n"
    )
    return doc_html.encode("utf-8")


def export_html(
    doc: Document,
    *,
    title: str | None = None,
    images: Mapping[str, bytes] | None = None,
    embed_images: bool = True,
    asset_prefix: str = "assets",
    warn: WarnCallback | None = None,
) -> bytes:
    """Serialize a SolidWriting :class:`Document` to semantic HTML5 bytes.

    With default arguments every image that can be resolved is embedded as a
    ``data:`` URI, so the result is a single self-contained file. Passing
    ``embed_images=False`` writes relative asset paths; use
    :func:`export_html_assets` to obtain the matching files.
    """
    _emit_document_warnings(doc, warn, images)
    assets: dict[str, bytes] = {}
    return _render_html_document(
        doc,
        title=title,
        images=images,
        embed_images=embed_images,
        asset_prefix=asset_prefix,
        assets=assets,
    )


def export_html_assets(
    doc: Document,
    *,
    title: str | None = None,
    images: Mapping[str, bytes] | None = None,
    asset_prefix: str = "assets",
    warn: WarnCallback | None = None,
) -> dict[str, bytes]:
    """Return ``index.html`` plus relative image assets for a folder export."""
    _emit_document_warnings(doc, warn, images)
    assets: dict[str, bytes] = {}
    html_bytes = _render_html_document(
        doc,
        title=title,
        images=images,
        embed_images=False,
        asset_prefix=asset_prefix,
        assets=assets,
    )
    bundle: dict[str, bytes] = {"index.html": html_bytes}
    bundle.update(assets)
    return bundle
