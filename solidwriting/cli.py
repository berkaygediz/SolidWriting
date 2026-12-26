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


class StrictModeError(ValueError):
    """Raised when ``--strict`` is enabled and a lossy warning or conflict occurs."""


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


def _resolve_cli_password(
    args: argparse.Namespace,
    *,
    attr: str = "password",
    env_attr: str = "password_env",
) -> str | None:
    password = getattr(args, attr, None)
    if password is not None:
        return str(password)
    env_name = getattr(args, env_attr, None)
    if env_name:
        value = os.environ.get(str(env_name))
        if value is None:
            raise ValueError(f"Password environment variable {env_name!r} is not set.")
        return value
    return None


def _add_password_args(subparser: argparse.ArgumentParser, *, encrypt: bool = False) -> None:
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
    if encrypt:
        subparser.add_argument(
            "--encrypt-password",
            default=None,
            help="encrypt exported DOCX/DOCM/ODT/OTT output with this password",
        )
        subparser.add_argument(
            "--encrypt-password-env",
            default=None,
            help="environment variable holding the encryption password for exported output",
        )


def convert(
    source: Path,
    target: Path,
    *,
    password: str | None = None,
    encrypt_password: str | None = None,
    strict: bool = False,
) -> dict[str, Any]:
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
    if encrypt_password is not None and fmt not in ("docx", "docm", "odt", "ott"):
        raise ValueError(
            "Output encryption is supported only for docx, docm, odt, and ott targets."
        )
    result = load_document_bytes(source.read_bytes(), source.name, password=password)
    import_warning_list = [
        {"code": warning.code, "message": warning.message} for warning in result.warnings
    ]
    for warning in result.warnings:
        print(f"[import:{warning.code}] {warning.message}", file=sys.stderr)
    if strict and result.warnings:
        codes = ", ".join(w.code for w in result.warnings)
        raise StrictModeError(f"Strict mode aborted on import warning(s): {codes}")

    images = {medium.src: medium.bytes for medium in result.media}

    temporary: Path | None = None
    try:
        with NamedTemporaryFile(dir=target.parent, suffix=".part", delete=False) as handle:
            temporary = Path(handle.name)
        if encrypt_password is not None:
            from unified_libs.ooxml_crypto import encrypt_odt, encrypt_ooxml_agile

            exported = run_export(result.doc, fmt, images=images)
            payload = (
                encrypt_ooxml_agile(exported.bytes, encrypt_password)
                if fmt in ("docx", "docm")
                else encrypt_odt(exported.bytes, encrypt_password)
            )
            temporary.write_bytes(payload)
            warnings = exported.warnings
        elif fmt in ("docx", "docm"):
            warnings = run_export_to_path(result.doc, fmt, temporary, images=images).warnings
        else:
            exported = run_export(result.doc, fmt, images=images)
            temporary.write_bytes(exported.bytes)
            warnings = exported.warnings

        export_warning_list = [
            {"code": w.code, "detail": w.detail or w.count} for w in warnings
        ]
        for export_warning in warnings:
            detail = export_warning.detail or export_warning.count
            print(f"[export:{export_warning.code}] {detail}", file=sys.stderr)
        if strict and warnings:
            codes = ", ".join(w.code for w in warnings)
            raise StrictModeError(f"Strict mode aborted on export warning(s): {codes}")
        temporary.replace(target)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return {
        "status": "ok",
        "source": str(source),
        "target": str(target),
        "format": fmt,
        "import_warnings": import_warning_list,
        "export_warnings": export_warning_list,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m solidwriting.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    conversion = commands.add_parser("convert", help="convert one local file")
    conversion.add_argument("input", type=Path)
    conversion.add_argument("output", type=Path)
    conversion.add_argument(
        "--strict",
        action="store_true",
        help="fail closed without writing output if any import or export warning occurs",
    )
    conversion.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="emit a machine-readable JSON report to stdout",
    )
    _add_password_args(conversion, encrypt=True)
    batch = commands.add_parser("batch", help="convert several local files")
    batch.add_argument("inputs", type=Path, nargs="+")
    batch.add_argument("--format", choices=FORMATS, required=True)
    batch.add_argument("--out-dir", type=Path, required=True)
    batch.add_argument(
        "--strict",
        action="store_true",
        help="fail closed on the first import or export warning",
    )
    batch.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="emit a machine-readable JSON summary to stdout",
    )
    _add_password_args(batch, encrypt=True)
    for name in ("inspect", "stats"):
        sub = commands.add_parser(name, help=f"report document {name}")
        sub.add_argument("input", type=Path)
        sub.add_argument(
            "--strict",
            action="store_true",
            help="exit non-zero if any import warning occurs",
        )
        _add_password_args(sub)
    diff_cmd = commands.add_parser("diff", help="structurally compare two documents")
    diff_cmd.add_argument("base", type=Path)
    diff_cmd.add_argument("revised", type=Path)
    diff_cmd.add_argument("--base-password", default=None)
    diff_cmd.add_argument("--base-password-env", default=None)
    diff_cmd.add_argument("--revised-password", default=None)
    diff_cmd.add_argument("--revised-password-env", default=None)
    diff_cmd.add_argument(
        "--encrypt-password",
        default=None,
        help="encrypt --out-docx output with this password",
    )
    diff_cmd.add_argument(
        "--encrypt-password-env",
        default=None,
        help="environment variable holding the encryption password for --out-docx",
    )
    diff_cmd.add_argument(
        "--out-docx",
        type=Path,
        default=None,
        help="write a DOCX document containing OOXML Track Changes (w:ins/w:del)",
    )
    diff_cmd.add_argument("--author", default="SolidWriting", help="Track Changes author name")
    diff_cmd.add_argument("--json", action="store_true", dest="as_json")
    diff_cmd.add_argument(
        "--strict",
        action="store_true",
        help="exit non-zero when documents differ or any import/export warning occurs",
    )
    merge_cmd = commands.add_parser("merge", help="three-way merge two documents against a base")
    merge_cmd.add_argument("base", type=Path)
    merge_cmd.add_argument("ours", type=Path)
    merge_cmd.add_argument("theirs", type=Path)
    merge_cmd.add_argument("--output", "-o", type=Path, required=True)
    merge_cmd.add_argument(
        "--strategy",
        choices=("mark", "ours", "theirs"),
        default="mark",
        help="conflict resolution strategy (default: mark)",
    )
    merge_cmd.add_argument("--json", action="store_true", dest="as_json")
    merge_cmd.add_argument(
        "--strict",
        action="store_true",
        help="fail closed without writing output if merge conflicts or warnings occur",
    )
    merge_cmd.add_argument("--base-password", default=None)
    merge_cmd.add_argument("--base-password-env", default=None)
    merge_cmd.add_argument("--ours-password", default=None)
    merge_cmd.add_argument("--ours-password-env", default=None)
    merge_cmd.add_argument("--theirs-password", default=None)
    merge_cmd.add_argument("--theirs-password-env", default=None)
    _add_password_args(merge_cmd, encrypt=True)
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
            conv_report = convert(
                args.input,
                args.output,
                password=_resolve_cli_password(args),
                encrypt_password=_resolve_cli_password(
                    args, attr="encrypt_password", env_attr="encrypt_password_env"
                ),
                strict=bool(args.strict),
            )
            if args.as_json:
                print(json.dumps(conv_report, ensure_ascii=False, indent=2))
        elif args.command == "batch":
            targets = [args.out_dir / f"{path.stem}.{args.format}" for path in args.inputs]
            if len(set(targets)) != len(targets):
                raise ValueError("Input files would produce the same output filename.")
            args.out_dir.mkdir(parents=True, exist_ok=True)
            pw = _resolve_cli_password(args)
            enc_pw = _resolve_cli_password(
                args, attr="encrypt_password", env_attr="encrypt_password_env"
            )
            results = [
                convert(
                    source,
                    target,
                    password=pw,
                    encrypt_password=enc_pw,
                    strict=bool(args.strict),
                )
                for source, target in zip(args.inputs, targets, strict=True)
            ]
            if args.as_json:
                print(json.dumps({"status": "ok", "files": results}, ensure_ascii=False, indent=2))
        elif args.command == "diff":
            from solidwriting.formats.export_pipeline import run_export
            from solidwriting.model.diff import build_tracked_changes_document, diff_documents

            base_pw = _resolve_cli_password(
                args, attr="base_password", env_attr="base_password_env"
            )
            rev_pw = _resolve_cli_password(
                args, attr="revised_password", env_attr="revised_password_env"
            )
            base_res = load_document_bytes(args.base.read_bytes(), args.base.name, password=base_pw)
            rev_res = load_document_bytes(
                args.revised.read_bytes(), args.revised.name, password=rev_pw
            )
            if args.strict and (base_res.warnings or rev_res.warnings):
                codes = ", ".join(w.code for w in (*base_res.warnings, *rev_res.warnings))
                raise StrictModeError(f"Strict mode aborted on import warning(s): {codes}")
            diff = diff_documents(base_res.doc, rev_res.doc)
            if args.out_docx is not None:
                tracked_doc, _review = build_tracked_changes_document(
                    base_res.doc, rev_res.doc, author=args.author
                )
                images = {
                    **{m.src: m.bytes for m in base_res.media},
                    **{m.src: m.bytes for m in rev_res.media},
                }
                exported = run_export(tracked_doc, "docx", images=images)
                if args.strict and exported.warnings:
                    codes = ", ".join(w.code for w in exported.warnings)
                    raise StrictModeError(f"Strict mode aborted on export warning(s): {codes}")
                diff_enc_pw = _resolve_cli_password(
                    args, attr="encrypt_password", env_attr="encrypt_password_env"
                )
                payload = exported.bytes
                if diff_enc_pw is not None:
                    from unified_libs.ooxml_crypto import encrypt_ooxml_agile

                    payload = encrypt_ooxml_agile(payload, diff_enc_pw)
                args.out_docx.parent.mkdir(parents=True, exist_ok=True)
                args.out_docx.write_bytes(payload)
            if args.as_json:
                out_payload = diff.to_dict()
                out_payload["base"] = str(args.base)
                out_payload["revised"] = str(args.revised)
                if args.out_docx is not None:
                    out_payload["out_docx"] = str(args.out_docx)
                print(json.dumps(out_payload, ensure_ascii=False, indent=2))
            else:
                print(diff.to_markdown(), end="")
            if args.strict and not diff.identical:
                return 2
        elif args.command == "merge":
            from solidwriting.formats.export_pipeline import run_export
            from solidwriting.model.diff import merge_three_way

            pw = _resolve_cli_password(args)
            base_pw = (
                _resolve_cli_password(
                    args, attr="base_password", env_attr="base_password_env"
                )
                or pw
            )
            ours_pw = (
                _resolve_cli_password(
                    args, attr="ours_password", env_attr="ours_password_env"
                )
                or pw
            )
            theirs_pw = (
                _resolve_cli_password(
                    args, attr="theirs_password", env_attr="theirs_password_env"
                )
                or pw
            )
            enc_pw = _resolve_cli_password(
                args, attr="encrypt_password", env_attr="encrypt_password_env"
            )
            base_res = load_document_bytes(
                args.base.read_bytes(), args.base.name, password=base_pw
            )
            ours_res = load_document_bytes(
                args.ours.read_bytes(), args.ours.name, password=ours_pw
            )
            theirs_res = load_document_bytes(
                args.theirs.read_bytes(), args.theirs.name, password=theirs_pw
            )
            all_imp_warnings = (*base_res.warnings, *ours_res.warnings, *theirs_res.warnings)
            if args.strict and all_imp_warnings:
                codes = ", ".join(w.code for w in all_imp_warnings)
                raise StrictModeError(f"Strict mode aborted on import warning(s): {codes}")
            merged = merge_three_way(
                base_res.doc,
                ours_res.doc,
                theirs_res.doc,
                conflict_strategy=args.strategy,
            )
            if args.strict and merged.has_conflicts:
                raise StrictModeError(
                    f"Strict mode aborted with {len(merged.conflicts)} merge conflict(s)."
                )
            fmt = export_format_for_suffix(args.output.suffix) or "docx"
            images = {
                **{m.src: m.bytes for m in base_res.media},
                **{m.src: m.bytes for m in ours_res.media},
                **{m.src: m.bytes for m in theirs_res.media},
            }
            exported = run_export(merged.doc, fmt, images=images)
            if args.strict and exported.warnings:
                codes = ", ".join(w.code for w in exported.warnings)
                raise StrictModeError(f"Strict mode aborted on export warning(s): {codes}")
            payload = exported.bytes
            if enc_pw is not None:
                from unified_libs.ooxml_crypto import encrypt_odt, encrypt_ooxml_agile

                payload = (
                    encrypt_ooxml_agile(payload, enc_pw)
                    if fmt in ("docx", "docm")
                    else encrypt_odt(payload, enc_pw)
                )
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_bytes(payload)
            if args.as_json:
                out_data = merged.to_dict()
                out_data["output"] = str(args.output)
                print(json.dumps(out_data, ensure_ascii=False, indent=2))
            elif merged.has_conflicts:
                print(
                    f"Merged with {len(merged.conflicts)} conflict(s) -> {args.output}",
                    file=sys.stderr,
                )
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
            if args.strict and result.warnings:
                codes = ", ".join(w.code for w in result.warnings)
                raise StrictModeError(f"Strict mode aborted on import warning(s): {codes}")
            report: dict[str, Any] = (
                document_stats(result.doc)
                if args.command == "stats"
                else inspect_document(result.doc)
            )
            if args.command == "inspect":
                report["warnings"] = [warning.code for warning in result.warnings]
            print(json.dumps(report, ensure_ascii=False, indent=2))
    except StrictModeError as error:
        print(f"SolidWriting (strict): {error}", file=sys.stderr)
        return 2
    except (OSError, ValueError, ImportError, DocumentImportError, RuntimeError) as error:
        print(f"SolidWriting: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
