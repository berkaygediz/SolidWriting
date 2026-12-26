# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Headless SolidWriting document conversion and inspection."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from solidwriting.formats.document_input import load_document_bytes
from solidwriting.formats.docx.types import ImportError as DocumentImportError
from solidwriting.formats.export_images import collect_image_srcs
from solidwriting.formats.export_types import export_format_for_suffix
from solidwriting.model.document import Document
from solidwriting.model.text import iter_paragraphs, text_of_runs

FORMATS = ("docx", "docm", "odt", "ott", "fodt", "pdf", "rtf", "markdown", "md", "html", "htm")


def document_stats(doc: Document) -> dict[str, int]:
    paragraphs = words = characters = characters_no_spaces = 0
    for paragraph in iter_paragraphs(doc):
        paragraphs += 1
        text = text_of_runs(paragraph.runs)
        parts = text.split()
        words += len(parts)
        characters += len(text)
        characters_no_spaces += sum(map(len, parts))
    return {
        "blocks": len(doc.blocks),
        "paragraphs": paragraphs,
        "words": words,
        "characters": characters,
        "characters_no_spaces": characters_no_spaces,
        "tables": sum(block.kind == "table" for block in doc.blocks),
        "images": len(collect_image_srcs(doc)),
    }


def inspect_document(doc: Document) -> dict[str, Any]:
    return {
        "title": doc.properties.title if doc.properties else None,
        "author": doc.properties.creator if doc.properties else None,
        "page_size_px": {"width": doc.section.page_width_px, "height": doc.section.page_height_px},
        "block_kinds": dict(Counter(block.kind for block in doc.blocks)),
        "stats": document_stats(doc),
    }


def _resolve_cli_password(args: argparse.Namespace) -> str | None:
    password = getattr(args, "password", None)
    if password is not None:
        return str(password)
    env_name = getattr(args, "password_env", None)
    if env_name:
        value = os.environ.get(str(env_name))
        if value is None:
            raise ValueError(f"Password environment variable {env_name!r} is not set.")
        return value
    return None


def _add_password_args(subparser: argparse.ArgumentParser) -> None:
    subparser.add_argument(
        "--password",
        default=None,
        help="password for encrypted DOCX/DOCM/ODT/OTT input",
    )
    subparser.add_argument(
        "--password-env",
        default=None,
        help="environment variable holding the password for encrypted input",
    )


def convert(source: Path, target: Path, *, password: str | None = None) -> None:
    """Import a document, preserve its media and atomically install the result."""
    from solidwriting.formats.export_pipeline import run_export, run_export_to_path

    if source.resolve() == target.resolve():
        raise ValueError("Input and output must be different files.")
    fmt = export_format_for_suffix(target.suffix)
    if fmt is None:
        raise ValueError(f"Unsupported output format: {target.suffix or '(no extension)'}")
    suffix = target.suffix.lower().lstrip(".")
    if suffix not in FORMATS:
        raise ValueError(f"Unsupported output format: {target.suffix or '(no extension)'}")
    result = load_document_bytes(source.read_bytes(), source.name, password=password)
    images = {medium.src: medium.bytes for medium in result.media}
    for warning in result.warnings:
        print(f"[import:{warning.code}] {warning.message}", file=sys.stderr)

    temporary: Path | None = None
    try:
        with NamedTemporaryFile(dir=target.parent, suffix=".part", delete=False) as handle:
            temporary = Path(handle.name)
        if fmt in ("docx", "docm"):
            warnings = run_export_to_path(result.doc, fmt, temporary, images=images).warnings
        else:
            exported = run_export(result.doc, fmt, images=images)
            temporary.write_bytes(exported.bytes)
            warnings = exported.warnings
        temporary.replace(target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    for export_warning in warnings:
        detail = export_warning.detail or export_warning.count
        print(f"[export:{export_warning.code}] {detail}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m solidwriting.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    conversion = commands.add_parser("convert", help="convert one local file")
    conversion.add_argument("input", type=Path)
    conversion.add_argument("output", type=Path)
    _add_password_args(conversion)
    batch = commands.add_parser("batch", help="convert several local files")
    batch.add_argument("inputs", type=Path, nargs="+")
    batch.add_argument("--format", choices=FORMATS, required=True)
    batch.add_argument("--out-dir", type=Path, required=True)
    _add_password_args(batch)
    for name in ("inspect", "stats"):
        sub = commands.add_parser(name, help=f"report document {name}")
        sub.add_argument("input", type=Path)
        _add_password_args(sub)
    control = commands.add_parser("control", help="query the active editor through local IPC")
    control.add_argument("action", choices=("ping", "stats", "inspect"))
    mcp_cmd = commands.add_parser("mcp", help="run the MCP stdio JSON-RPC 2.0 server")
    mcp_cmd.add_argument(
        "--root",
        action="append",
        default=[],
        type=Path,
        help="allowed filesystem root for MCP document tools (repeatable; required unless "
        "sw-mcp-allowed-roots is configured)",
    )
    args = parser.parse_args(argv)
    try:
        if args.command == "mcp":
            from importlib import import_module

            serve_stdio = import_module("solidwriting.integrations.mcp_server").serve_stdio
            from solidwriting.ui.preference_store import (
                JsonPreferenceStore,
                preference_directory,
                preference_store,
            )

            persisted = JsonPreferenceStore(preference_directory() / "preferences.json")
            mcp_pref = preference_store().get_item("sw-mcp-enabled")
            if mcp_pref is None:
                mcp_pref = persisted.get_item("sw-mcp-enabled")
            if mcp_pref != "on":
                print(
                    "MCP stdio server is disabled by default; enable sw-mcp-enabled=on in "
                    "Settings -> CLI & MCP first.",
                    file=sys.stderr,
                )
                return 1
            roots: list[Path] = [Path(root).expanduser() for root in args.root]
            if not roots:
                raw_roots = preference_store().get_item("sw-mcp-allowed-roots")
                if raw_roots is None:
                    raw_roots = persisted.get_item("sw-mcp-allowed-roots")
                if raw_roots:
                    stripped = raw_roots.strip()
                    if stripped.startswith("["):
                        parsed = json.loads(stripped)
                        if isinstance(parsed, list) and all(
                            isinstance(item, str) for item in parsed
                        ):
                            roots = [Path(item).expanduser() for item in parsed]
                    else:
                        roots = [
                            Path(line.strip()).expanduser()
                            for line in stripped.splitlines()
                            if line.strip()
                        ]
            if not roots:
                print(
                    "MCP stdio requires an explicit allowed filesystem root (--root DIR).",
                    file=sys.stderr,
                )
                return 1
            resolved_roots = [root.resolve() for root in roots]
            for root in resolved_roots:
                if not root.exists():
                    print(f"MCP allowed root does not exist: {root}", file=sys.stderr)
                    return 1
            return serve_stdio(roots=resolved_roots)
        if args.command == "convert":
            convert(args.input, args.output, password=_resolve_cli_password(args))
        elif args.command == "batch":
            targets = [args.out_dir / f"{path.stem}.{args.format}" for path in args.inputs]
            if len(set(targets)) != len(targets):
                raise ValueError("Input files would produce the same output filename.")
            args.out_dir.mkdir(parents=True, exist_ok=True)
            pw = _resolve_cli_password(args)
            for source, target in zip(args.inputs, targets, strict=True):
                convert(source, target, password=pw)
        elif args.command == "control":
            from solidwriting.integrations.local_automation import request_automation

            response = request_automation(args.action)
            print(json.dumps(response, ensure_ascii=False, indent=2))
            return 0 if response.get("status") == "ok" else 1
        else:
            source = args.input
            result = load_document_bytes(
                source.read_bytes(), source.name, password=_resolve_cli_password(args)
            )
            report: dict[str, Any] = (
                document_stats(result.doc)
                if args.command == "stats"
                else inspect_document(result.doc)
            )
            if args.command == "inspect":
                report["warnings"] = [warning.code for warning in result.warnings]
            print(json.dumps(report, ensure_ascii=False, indent=2))
    except (OSError, ValueError, ImportError, DocumentImportError, RuntimeError) as error:
        print(f"SolidWriting: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
