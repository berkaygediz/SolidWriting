# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Pure-Python declarative edit list application for MCP and live diff previews."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import Block, Document, Paragraph, Run
from solidwriting.model.ids import fresh_id
from solidwriting.model.text import text_of_runs

__all__ = ["apply_edits_to_document"]


def _paragraph_block_indices(blocks: Sequence[Block]) -> list[int]:
    return [idx for idx, blk in enumerate(blocks) if isinstance(blk, Paragraph)]


def _replace_para_text(para: Paragraph, new_text: str) -> Paragraph:
    base_style = para.runs[0].style if para.runs else DEFAULT_CHAR_STYLE
    return replace(para, runs=(Run(text=new_text, style=base_style),), revision=para.revision + 1)


def apply_edits_to_document(
    doc: Document,
    edits: Sequence[dict[str, Any]],
) -> tuple[Document, int]:
    """Return ``(proposed_doc, applied_count)`` without mutating ``doc``.

    Supported edit actions:
    - ``{"action": "replace", "query": str, "replacement": str, "replace_all": bool = True}``
    - ``{"action": "replace_paragraph", "paragraph_index": int, "text": str}``
    - ``{"action": "insert_paragraph", "text": str, "paragraph_index": int | None}``
    - ``{"action": "delete_paragraph", "paragraph_index": int}``
    """
    blocks = list(doc.blocks)
    applied = 0

    for item in edits:
        if not isinstance(item, dict):
            raise ValueError("Each edit entry must be a JSON object.")
        action = str(item.get("action") or "").strip().lower()
        if action == "replace":
            query = str(item.get("query") or "")
            if not query:
                raise ValueError("replace edit requires a non-empty 'query'.")
            replacement = str(item.get("replacement") or "")
            replace_all = bool(item.get("replace_all", True))
            done = False
            for idx, blk in enumerate(blocks):
                if not isinstance(blk, Paragraph):
                    continue
                old_text = text_of_runs(blk.runs)
                if query not in old_text:
                    continue
                if replace_all:
                    count = old_text.count(query)
                    new_text = old_text.replace(query, replacement)
                    blocks[idx] = _replace_para_text(blk, new_text)
                    applied += count
                else:
                    new_text = old_text.replace(query, replacement, 1)
                    blocks[idx] = _replace_para_text(blk, new_text)
                    applied += 1
                    done = True
                    break
            if done:
                continue
        elif action == "replace_paragraph":
            p_indices = _paragraph_block_indices(blocks)
            p_idx = int(item["paragraph_index"])
            if not 0 <= p_idx < len(p_indices):
                raise ValueError(f"paragraph_index out of range: {p_idx}")
            blk_idx = p_indices[p_idx]
            target = blocks[blk_idx]
            assert isinstance(target, Paragraph)
            blocks[blk_idx] = _replace_para_text(target, str(item.get("text") or ""))
            applied += 1
        elif action == "insert_paragraph":
            p_indices = _paragraph_block_indices(blocks)
            new_text = str(item.get("text") or "")
            ref_style = DEFAULT_CHAR_STYLE
            ref_pstyle = DEFAULT_PARA_STYLE
            if p_indices:
                first_p = blocks[p_indices[0]]
                assert isinstance(first_p, Paragraph)
                ref_pstyle = first_p.style
                if first_p.runs:
                    ref_style = first_p.runs[0].style
            new_para = Paragraph(
                id=fresh_id(),
                runs=(Run(text=new_text, style=ref_style),),
                style=ref_pstyle,
                revision=0,
            )
            raw_idx = item.get("paragraph_index")
            if raw_idx is None:
                blocks.append(new_para)
            else:
                p_idx = int(raw_idx)
                if p_idx <= 0:
                    blocks.insert(0, new_para)
                elif p_idx >= len(p_indices):
                    blocks.append(new_para)
                else:
                    blocks.insert(p_indices[p_idx], new_para)
            applied += 1
        elif action == "delete_paragraph":
            p_indices = _paragraph_block_indices(blocks)
            p_idx = int(item["paragraph_index"])
            if not 0 <= p_idx < len(p_indices):
                raise ValueError(f"paragraph_index out of range: {p_idx}")
            del blocks[p_indices[p_idx]]
            applied += 1
        else:
            raise ValueError(f"Unsupported edit action: {action!r}")

    if not blocks:
        blocks.append(
            Paragraph(
                id=fresh_id(),
                runs=(Run(text="", style=DEFAULT_CHAR_STYLE),),
                style=DEFAULT_PARA_STYLE,
                revision=0,
            )
        )
    return replace(doc, blocks=tuple(blocks)), applied
