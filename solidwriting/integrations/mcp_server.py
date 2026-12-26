# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Pure-Python Model Context Protocol (MCP) stdio JSON-RPC 2.0 server for SolidWriting."""

from __future__ import annotations

import io
import json
import sys
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any, TextIO

from solidwriting.cli import convert, document_stats, inspect_document
from solidwriting.formats.builder import DocumentBuilder
from solidwriting.formats.document_input import load_document_bytes
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.integrations.doc_patch import apply_edits_to_document
from solidwriting.integrations.ipc_security import (
    atomic_write_bytes,
    ensure_allowed_path,
)
from solidwriting.integrations.live_ipc import LIVE_MCP_ENDPOINT
from solidwriting.integrations.live_tools import LIVE_TOOL_SCHEMAS, make_live_handlers
from solidwriting.model.diff import build_tracked_changes_document, diff_documents
from solidwriting.model.text import iter_paragraphs, text_of_runs

__all__ = [
    "MCP_MAX_JSON_DEPTH",
    "MCP_MAX_LINE_BYTES",
    "MCP_PROTOCOL_VERSION",
    "McpServer",
    "serve_stdio",
]

MCP_PROTOCOL_VERSION = "2024-11-05"
MCP_MAX_LINE_BYTES = 1024 * 1024
MCP_MAX_JSON_DEPTH = 64
_MAX_TOOL_DOCUMENT_BYTES = 64 * 1024 * 1024
_MCP_READ_EXTENSIONS = {
    ".doc", ".docx", ".docm", ".dotx", ".odt", ".ott", ".fodt", ".rtf", ".md",
    ".markdown", ".html", ".htm", ".txt", ".json",
}
_MCP_WRITE_EXTENSIONS = {".docx", ".odt", ".ott", ".pdf"}
_MCP_CREATE_EXTENSIONS = {".docx"}


def _heading_level(named_style: str | None) -> int | None:
    if not named_style:
        return None
    low = named_style.strip().lower()
    if low == "title":
        return 1
    if low.startswith("heading"):
        tail = low.removeprefix("heading").strip()
        if tail.isdigit():
            return int(tail)
    return None


def _input_document(
    args: dict[str, Any],
    roots: tuple[Path, ...],
    key: str = "path",
) -> Path:
    raw = args.get(key)
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"'{key}' must be a non-empty path string.")
    path = ensure_allowed_path(
        raw,
        roots,
        extensions=_MCP_READ_EXTENSIONS,
        must_exist=True,
    )
    if path.stat().st_size > _MAX_TOOL_DOCUMENT_BYTES:
        raise ValueError("Document exceeds the MCP input size limit.")
    return path


def _opt_password(args: dict[str, Any], key: str = "password") -> str | None:
    raw = args.get(key)
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ValueError(f"'{key}' must be a string.")
    return raw


def _tool_read_document(args: dict[str, Any], roots: tuple[Path, ...]) -> dict[str, Any]:
    path = _input_document(args, roots)
    result = load_document_bytes(path.read_bytes(), path.name, password=_opt_password(args))
    paragraphs = [
        text_of_runs(p.runs)
        for p in iter_paragraphs(result.doc)
        if text_of_runs(p.runs)
    ]
    return {
        "path": str(path),
        "warnings": [w.code for w in result.warnings],
        "paragraphs": paragraphs,
        "text": "\n\n".join(paragraphs),
    }


def _tool_inspect_document(args: dict[str, Any], roots: tuple[Path, ...]) -> dict[str, Any]:
    path = _input_document(args, roots)
    result = load_document_bytes(path.read_bytes(), path.name, password=_opt_password(args))
    data = inspect_document(result.doc)
    data["warnings"] = [w.code for w in result.warnings]
    return data


def _tool_document_stats(args: dict[str, Any], roots: tuple[Path, ...]) -> dict[str, Any]:
    path = _input_document(args, roots)
    result = load_document_bytes(path.read_bytes(), path.name, password=_opt_password(args))
    return document_stats(result.doc)


def _tool_extract_outline(args: dict[str, Any], roots: tuple[Path, ...]) -> dict[str, Any]:
    path = _input_document(args, roots)
    result = load_document_bytes(path.read_bytes(), path.name, password=_opt_password(args))
    entries: list[dict[str, Any]] = []
    for idx, p in enumerate(iter_paragraphs(result.doc)):
        lvl = _heading_level(p.style.named_style)
        txt = text_of_runs(p.runs).strip()
        if lvl is not None and txt:
            entries.append({"index": idx, "level": lvl, "text": txt, "block_id": p.id})
    return {"headings": entries}


def _tool_search_document(args: dict[str, Any], roots: tuple[Path, ...]) -> dict[str, Any]:
    path = _input_document(args, roots)
    query = str(args.get("query") or "")
    q_low = query.casefold()
    result = load_document_bytes(path.read_bytes(), path.name, password=_opt_password(args))
    hits: list[dict[str, Any]] = []
    for idx, p in enumerate(iter_paragraphs(result.doc)):
        txt = text_of_runs(p.runs)
        if q_low and q_low in txt.casefold():
            hits.append({"index": idx, "block_id": p.id, "text": txt})
    return {"query": query, "count": len(hits), "matches": hits}


def _tool_convert_document(args: dict[str, Any], roots: tuple[Path, ...]) -> dict[str, Any]:
    src_raw = args.get("source_path")
    dst_raw = args.get("target_path")
    if not isinstance(src_raw, str) or not src_raw.strip():
        raise ValueError("'source_path' must be a non-empty path string.")
    if not isinstance(dst_raw, str) or not dst_raw.strip():
        raise ValueError("'target_path' must be a non-empty path string.")
    src = ensure_allowed_path(
        src_raw, roots, extensions=_MCP_READ_EXTENSIONS, must_exist=True
    )
    if src.stat().st_size > _MAX_TOOL_DOCUMENT_BYTES:
        raise ValueError("Document exceeds the MCP input size limit.")
    dst = ensure_allowed_path(
        dst_raw, roots, extensions=_MCP_WRITE_EXTENSIONS, must_exist=False
    )
    if src == dst:
        raise ValueError("Input and output must be different files.")
    dst.parent.mkdir(parents=True, exist_ok=True)
    convert(
        src,
        dst,
        password=_opt_password(args),
        encrypt_password=_opt_password(args, "encrypt_password"),
    )
    return {"converted": True, "source": str(src), "target": str(dst)}


def _tool_create_document(args: dict[str, Any], roots: tuple[Path, ...]) -> dict[str, Any]:
    raw_target = args.get("target_path")
    if not isinstance(raw_target, str) or not raw_target.strip():
        raise ValueError("'target_path' must be a non-empty path string.")
    dst = ensure_allowed_path(
        raw_target, roots, extensions=_MCP_CREATE_EXTENSIONS, must_exist=False
    )
    title = str(args.get("title") or "").strip()
    paragraphs = [str(p) for p in (args.get("paragraphs") or ())]
    if len(paragraphs) > 10000:
        raise ValueError("Too many paragraphs for create_document.")
    builder = DocumentBuilder.create()
    if title:
        builder.paragraph(title, style={"bold": True, "font_size_px": 22.0})
    for p in paragraphs or [""]:
        builder.paragraph(p)
    doc = builder.build()
    res = write_docx(doc)
    payload = res.bytes
    atomic_write_bytes(dst, payload)
    return {"created": True, "path": str(dst), "bytes": len(payload)}


def _tool_diff_documents(args: dict[str, Any], roots: tuple[Path, ...]) -> dict[str, Any]:
    base_path = _input_document(args, roots, key="base_path")
    rev_path = _input_document(args, roots, key="revised_path")
    base_doc = load_document_bytes(
        base_path.read_bytes(), base_path.name, password=_opt_password(args, "base_password")
    ).doc
    rev_doc = load_document_bytes(
        rev_path.read_bytes(), rev_path.name, password=_opt_password(args, "revised_password")
    ).doc
    diff = diff_documents(base_doc, rev_doc)
    return {
        "base_path": str(base_path),
        "revised_path": str(rev_path),
        "diff": diff.to_dict(),
        "markdown": diff.to_markdown(),
    }


def _tool_preview_document_diff(
    args: dict[str, Any], roots: tuple[Path, ...]
) -> dict[str, Any]:
    path = _input_document(args, roots)
    edits = args.get("edits")
    if not isinstance(edits, list):
        raise ValueError("'edits' must be a list of edit objects.")
    loaded = load_document_bytes(path.read_bytes(), path.name, password=_opt_password(args))
    proposed, applied = apply_edits_to_document(loaded.doc, edits)
    diff = diff_documents(loaded.doc, proposed)
    return {
        "path": str(path),
        "dry_run": True,
        "applied_edits": applied,
        "diff": diff.to_dict(),
        "markdown": diff.to_markdown(),
    }


def _tool_apply_document_patch(
    args: dict[str, Any], roots: tuple[Path, ...]
) -> dict[str, Any]:
    path = _input_document(args, roots)
    edits = args.get("edits")
    if not isinstance(edits, list):
        raise ValueError("'edits' must be a list of edit objects.")
    loaded = load_document_bytes(path.read_bytes(), path.name, password=_opt_password(args))
    proposed, applied = apply_edits_to_document(loaded.doc, edits)
    diff = diff_documents(loaded.doc, proposed)
    dry_run = bool(args.get("dry_run", False))
    as_suggestions = bool(args.get("as_suggestions", False))
    author = str(args.get("author") or "AI Assistant")
    if dry_run:
        return {
            "path": str(path),
            "dry_run": True,
            "written": False,
            "applied_edits": applied,
            "diff": diff.to_dict(),
            "markdown": diff.to_markdown(),
        }
    target_raw = args.get("target_path")
    if isinstance(target_raw, str) and target_raw.strip():
        dst = ensure_allowed_path(
            target_raw, roots, extensions=_MCP_CREATE_EXTENSIONS, must_exist=False
        )
    else:
        dst = ensure_allowed_path(
            str(path), roots, extensions=_MCP_CREATE_EXTENSIONS, must_exist=True
        )
    if as_suggestions:
        final_doc, _review = build_tracked_changes_document(loaded.doc, proposed, author=author)
    else:
        final_doc = proposed
    images = {m.src: m.bytes for m in loaded.media}
    payload = write_docx(final_doc, images=images).bytes
    enc_pw = _opt_password(args, "encrypt_password")
    if enc_pw is not None:
        from unified_libs.ooxml_crypto import encrypt_ooxml_agile

        payload = encrypt_ooxml_agile(payload, enc_pw)
    dst.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(dst, payload)
    return {
        "path": str(dst),
        "dry_run": False,
        "written": True,
        "as_suggestions": as_suggestions,
        "applied_edits": applied,
        "bytes": len(payload),
        "diff": diff.to_dict(),
        "markdown": diff.to_markdown(),
    }


_TOOLS: dict[
    str,
    tuple[
        str,
        dict[str, Any],
        Callable[[dict[str, Any], tuple[Path, ...]], dict[str, Any]],
    ],
] = {
    "read_document": (
        "Read plain-text paragraphs from a .docx, .odt, .doc, .rtf, .md, or .html document.",
        {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
        _tool_read_document,
    ),
    "inspect_document": (
        "Inspect document metadata, page dimensions, block distribution, and import warnings.",
        {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
        _tool_inspect_document,
    ),
    "document_stats": (
        "Count paragraphs, words, characters, tables, and embedded images in a document.",
        {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
        _tool_document_stats,
    ),
    "extract_outline": (
        "Extract document heading hierarchy with block IDs.",
        {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
        _tool_extract_outline,
    ),
    "search_document": (
        "Search paragraphs in a document for matching text.",
        {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "query": {"type": "string"},
            },
            "required": ["path", "query"],
        },
        _tool_search_document,
    ),
    "convert_document": (
        "Convert a local document cleanly to .docx, .odt, .ott, or .pdf.",
        {
            "type": "object",
            "properties": {
                "source_path": {"type": "string"},
                "target_path": {"type": "string"},
            },
            "required": ["source_path", "target_path"],
        },
        _tool_convert_document,
    ),
    "create_document": (
        "Create a structured .docx document from a title and list of paragraphs.",
        {
            "type": "object",
            "properties": {
                "target_path": {"type": "string"},
                "title": {"type": "string"},
                "paragraphs": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["target_path"],
        },
        _tool_create_document,
    ),
    "diff_documents": (
        "Compare two local documents and return structural block, word, table, and format diffs.",
        {
            "type": "object",
            "properties": {
                "base_path": {"type": "string"},
                "revised_path": {"type": "string"},
                "base_password": {"type": "string"},
                "revised_password": {"type": "string"},
            },
            "required": ["base_path", "revised_path"],
        },
        _tool_diff_documents,
    ),
    "preview_document_diff": (
        "Dry-run a list of edits on a document and preview the structural diff without writing.",
        {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "password": {"type": "string"},
                "edits": {"type": "array", "items": {"type": "object"}},
            },
            "required": ["path", "edits"],
        },
        _tool_preview_document_diff,
    ),
    "apply_document_patch": (
        "Apply edits to a .docx file directly or as OOXML Track Changes suggestions.",
        {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "target_path": {"type": "string"},
                "password": {"type": "string"},
                "encrypt_password": {"type": "string"},
                "edits": {"type": "array", "items": {"type": "object"}},
                "dry_run": {"type": "boolean", "default": False},
                "as_suggestions": {"type": "boolean", "default": False},
                "author": {"type": "string", "default": "AI Assistant"},
            },
            "required": ["path", "edits"],
        },
        _tool_apply_document_patch,
    ),
}


def mcp_tool_catalog() -> tuple[tuple[str, str], ...]:
    """Return all static and live MCP tools as ``(name, description)`` pairs."""
    items: list[tuple[str, str]] = [
        (name, desc) for name, (desc, _schema, _fn) in _TOOLS.items()
    ]
    for schema in LIVE_TOOL_SCHEMAS:
        items.append((str(schema["name"]), str(schema["description"])))
    return tuple(items)


def _json_depth_exceeds(value: Any, max_depth: int) -> bool:
    stack: list[tuple[Any, int]] = [(value, 0)]
    while stack:
        current, depth = stack.pop()
        if isinstance(current, dict):
            if depth + 1 > max_depth:
                return True
            for item in current.values():
                stack.append((item, depth + 1))
        elif isinstance(current, list):
            if depth + 1 > max_depth:
                return True
            for item in current:
                stack.append((item, depth + 1))
    return False


def _json_depth_exceeds_text(text: str, max_depth: int) -> bool:
    depth = 0
    in_string = False
    escaped = False
    for ch in text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch in "[{":
            depth += 1
            if depth > max_depth:
                return True
        elif ch in "]}":
            depth = max(0, depth - 1)
    return False


def _make_static_handler(
    fn: Callable[[dict[str, Any], tuple[Path, ...]], dict[str, Any]],
    roots: tuple[Path, ...],
) -> Callable[[dict[str, Any]], dict[str, Any]]:
    def handler(args: dict[str, Any]) -> dict[str, Any]:
        return fn(args, roots)

    return handler


class McpServer:
    """JSON-RPC 2.0 Model Context Protocol dispatcher."""

    def __init__(
        self,
        *,
        live_endpoint: str = LIVE_MCP_ENDPOINT,
        allowed_roots: Sequence[str | Path] | None = None,
        token: str | None = None,
        max_json_depth: int = MCP_MAX_JSON_DEPTH,
    ) -> None:
        self._allowed_roots: tuple[Path, ...] = tuple(
            Path(root) for root in (allowed_roots or ())
        )
        self._max_json_depth = max(1, int(max_json_depth))
        live_handlers = make_live_handlers(live_endpoint, token=token)
        self._tools: dict[
            str,
            tuple[str, dict[str, Any], Callable[[dict[str, Any]], dict[str, Any]]],
        ] = {}
        for name, (desc, schema, fn) in _TOOLS.items():
            self._tools[name] = (
                desc,
                dict(schema),
                _make_static_handler(fn, self._allowed_roots),
            )
        for schema in LIVE_TOOL_SCHEMAS:
            name = str(schema["name"])
            self._tools[name] = (
                str(schema["description"]),
                dict(schema["inputSchema"]),
                live_handlers[name],
            )

    def handle_request(self, request: dict[str, Any]) -> dict[str, Any] | None:
        req_id = request.get("id")
        method = str(request.get("method") or "")
        params = request.get("params")
        param_map = params if isinstance(params, dict) else {}

        if _json_depth_exceeds(request, self._max_json_depth):
            if req_id is None:
                return None
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32600, "message": "JSON depth limit exceeded"},
            }

        if req_id is None:
            # JSON-RPC notifications never receive a response.
            return None

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "solidwriting-mcp", "version": "2.1.0"},
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}

        if method == "tools/list":
            tools = [
                {
                    "name": name,
                    "description": desc,
                    "inputSchema": schema,
                }
                for name, (desc, schema, _fn) in self._tools.items()
            ]
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": tools}}

        if method == "tools/call":
            name = str(param_map.get("name") or "")
            tool_entry = self._tools.get(name)
            if tool_entry is None:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Unknown tool: {name}"},
                }
            tool_args = param_map.get("arguments")
            arg_map = tool_args if isinstance(tool_args, dict) else {}
            try:
                payload = tool_entry[2](arg_map)
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [
                            {"type": "text", "text": json.dumps(payload, ensure_ascii=False)}
                        ],
                        "structuredContent": payload,
                        "isError": False,
                    },
                }
            except Exception as exc:  # noqa: BLE001
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": str(exc)}],
                        "isError": True,
                    },
                }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }


def _force_utf8_stdio() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if not callable(reconfigure):
            continue
        try:
            reconfigure(encoding="utf-8", errors="strict" if stream is sys.stdin else "replace")
        except (TypeError, ValueError, OSError):
            try:
                reconfigure(encoding="utf-8")
            except (TypeError, ValueError, OSError):
                pass


def _iter_bounded_lines(
    source: TextIO | Any,
    max_line_bytes: int,
) -> Iterator[tuple[str | None, str | None]]:
    """Yield ``(line, error)``; oversized lines are drained and reported once."""
    binary_source = getattr(source, "buffer", None) if hasattr(source, "buffer") else None
    if binary_source is None and isinstance(
        source, (io.BufferedIOBase, io.RawIOBase, io.BytesIO)
    ):
        binary_source = source
    if binary_source is not None:
        while True:
            raw = binary_source.readline(max_line_bytes + 1)
            if not raw:
                return
            if len(raw) > max_line_bytes:
                while not raw.endswith(b"\n"):
                    more = binary_source.readline(max_line_bytes + 1)
                    if not more:
                        break
                    raw = more
                yield None, "Line exceeds the maximum MCP message size."
                continue
            try:
                text = raw.decode("utf-8", errors="strict")
            except UnicodeDecodeError:
                yield None, "MCP input must be valid UTF-8."
                continue
            yield text, None
        return
    while True:
        line = source.readline(max_line_bytes + 1)
        if not line:
            return
        try:
            encoded = line.encode("utf-8", errors="strict")
        except UnicodeEncodeError:
            yield None, "MCP input must be valid UTF-8."
            continue
        if len(encoded) > max_line_bytes:
            while not line.endswith("\n"):
                more = source.readline(max_line_bytes + 1)
                if not more:
                    break
                line = more
            yield None, "Line exceeds the maximum MCP message size."
            continue
        yield line, None


def serve_stdio(
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    *,
    roots: Sequence[str | Path] | None = None,
    token: str | None = None,
    live_endpoint: str = LIVE_MCP_ENDPOINT,
    max_line_bytes: int = MCP_MAX_LINE_BYTES,
    max_json_depth: int = MCP_MAX_JSON_DEPTH,
) -> int:
    """Serve line-delimited JSON-RPC 2.0 MCP requests over bounded UTF-8 stdin/stdout."""
    if stdin is None or stdout is None:
        _force_utf8_stdio()
    src: Any = sys.stdin if stdin is None else stdin
    dst: Any = sys.stdout if stdout is None else stdout
    server = McpServer(
        live_endpoint=live_endpoint,
        allowed_roots=roots,
        token=token,
        max_json_depth=max_json_depth,
    )

    def write_text(text: str) -> None:
        try:
            dst.write(text)
        except TypeError:
            dst.write(text.encode("utf-8"))
        dst.flush()

    def write_error(code: int, message: str) -> None:
        err = {"jsonrpc": "2.0", "id": None, "error": {"code": code, "message": message}}
        write_text(json.dumps(err) + "\n")

    for raw_line, line_error in _iter_bounded_lines(src, max_line_bytes):
        if line_error is not None:
            write_error(-32600, line_error)
            continue
        assert raw_line is not None
        line = raw_line.strip()
        if not line:
            continue
        if _json_depth_exceeds_text(line, max_json_depth):
            write_error(-32600, "JSON depth limit exceeded")
            continue
        try:
            msg = json.loads(line)
        except (json.JSONDecodeError, RecursionError) as exc:
            write_error(-32700, str(exc))
            continue
        if not isinstance(msg, dict):
            write_error(-32600, "JSON-RPC request must be an object")
            continue
        reply = server.handle_request(msg)
        if reply is not None:
            write_text(json.dumps(reply, ensure_ascii=False) + "\n")
    return 0
