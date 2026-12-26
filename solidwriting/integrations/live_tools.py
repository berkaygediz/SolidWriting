# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Live GUI tool schemas and handlers exposed through SolidWriting McpServer."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from solidwriting.integrations.live_ipc import LIVE_MCP_ENDPOINT, send_live_request

__all__ = ["LIVE_TOOL_SCHEMAS", "make_live_handlers"]

LIVE_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "name": "live_status",
        "description": (
            "Inspect the currently open SolidWriting window "
            "(path, title, dirty state, autosave, page/word count, mode, zoom)."
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "live_read",
        "description": "Read paragraphs and selection text from the open SolidWriting editor.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "start_paragraph": {"type": "integer", "default": 0},
                "max_paragraphs": {"type": "integer", "default": 100},
            },
        },
    },
    {
        "name": "live_insert_text",
        "description": "Insert text at the caret or end of a paragraph as one undoable edit.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "paragraph_index": {"type": "integer"},
            },
            "required": ["text"],
        },
    },
    {
        "name": "live_replace_text",
        "description": (
            "Find and replace text in the open SolidWriting document "
            "(supports dry-run preview and Track Changes suggestions)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "replacement": {"type": "string"},
                "replace_all": {"type": "boolean", "default": True},
                "preview": {"type": "boolean", "default": False},
                "as_suggestions": {"type": "boolean", "default": False},
                "author": {"type": "string", "default": "AI Assistant"},
            },
            "required": ["query", "replacement"],
        },
    },
    {
        "name": "live_preview_edit",
        "description": (
            "Dry-run structured edits against the active SolidWriting document "
            "and return the diff without modifying the editor."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "edits": {"type": "array", "items": {"type": "object"}},
            },
            "required": ["edits"],
        },
    },
    {
        "name": "live_apply_edit",
        "description": (
            "Apply structured edits to the active SolidWriting document as Track Changes "
            "suggestions (default) or direct edits."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "edits": {"type": "array", "items": {"type": "object"}},
                "as_suggestions": {"type": "boolean", "default": True},
                "author": {"type": "string", "default": "AI Assistant"},
            },
            "required": ["edits"],
        },
    },
    {
        "name": "live_format_selection",
        "description": "Apply character or paragraph formatting to the active selection.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "bold": {"type": "boolean"},
                "italic": {"type": "boolean"},
                "underline": {"type": "boolean"},
                "font_size_px": {"type": "number"},
                "color": {"type": "string"},
                "align": {"type": "string", "enum": ["left", "center", "right", "justify"]},
            },
        },
    },
    {
        "name": "live_apply_style",
        "description": "Apply a named paragraph style (for example Heading 1 or Normal).",
        "inputSchema": {
            "type": "object",
            "properties": {"style_name": {"type": "string"}},
            "required": ["style_name"],
        },
    },
    {
        "name": "live_insert_table",
        "description": (
            "Insert a table at the active caret position, optionally populated with rows."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "rows": {"type": "integer", "default": 2},
                "cols": {"type": "integer", "default": 2},
                "data": {
                    "type": "array",
                    "items": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
    },
    {
        "name": "live_undo",
        "description": "Undo the most recent edits in the open SolidWriting window.",
        "inputSchema": {
            "type": "object",
            "properties": {"steps": {"type": "integer", "default": 1}},
        },
    },
    {
        "name": "live_save",
        "description": "Save the open document in SolidWriting to its current or a specified path.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
        },
    },
]


def _make_caller(
    action: str,
    endpoint: str,
    token: str | None,
) -> Callable[[dict[str, Any]], dict[str, Any]]:
    def _call(args: dict[str, Any]) -> dict[str, Any]:
        return send_live_request(action, args, endpoint=endpoint, token=token)

    return _call


def make_live_handlers(
    endpoint: str = LIVE_MCP_ENDPOINT,
    *,
    token: str | None = None,
) -> dict[str, Callable[[dict[str, Any]], dict[str, Any]]]:
    """Build MCP tool handlers forwarding to a live SolidWriting GUI IPC endpoint."""
    return {
        str(schema["name"]): _make_caller(str(schema["name"]), endpoint, token)
        for schema in LIVE_TOOL_SCHEMAS
    }
