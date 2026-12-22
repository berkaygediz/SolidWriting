# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors

"""Check architectural import boundaries and library independence.

The release plan separates standalone stdlib-only libraries under
``the external unified-libs package/<name>`` from application format adapters under
``solidwriting/formats``.  This tool builds an import graph from Python ASTs
and reports imports that cross those boundaries.
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path

APP_LAYERS = ("model", "layout", "editor", "input", "io", "ui", "integrations")
STDLIB = set(sys.stdlib_module_names) | {"__future__"}
LEGACY_PREFIXES = ("solidwriting.packages", "solidwriting.io")


@dataclass(frozen=True)
class Finding:
    """One boundary violation with a stable location."""

    code: str
    path: str
    line: int
    module: str
    message: str


def _module_imports(path: Path) -> Iterable[tuple[int, str, int]]:
    """Yield ``(line, module, level)`` for imports in *path*."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    except (SyntaxError, UnicodeDecodeError, OSError):
        return
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name, 0
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            yield node.lineno, module, node.level


def _resolve(module: str, level: int, path: Path, root: Path) -> str:
    if level == 0:
        return module
    try:
        package = path.resolve().relative_to(root.resolve()).with_suffix("")
    except ValueError:
        return module
    parts = list(package.parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    if level > 1:
        parts = parts[: max(0, len(parts) - (level - 1))]
    if module:
        parts.extend(module.split("."))
    return ".".join(parts)


def _is_type_checking_test(node: ast.expr) -> bool:
    if isinstance(node, ast.Name):
        return node.id == "TYPE_CHECKING"
    if isinstance(node, ast.Attribute):
        return node.attr == "TYPE_CHECKING"
    return False


def _runtime_imports(path: Path) -> Iterable[tuple[int, str, int, str]]:
    """Yield import-time imports, skipping TYPE_CHECKING and function-local lazy imports."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    except (SyntaxError, UnicodeDecodeError, OSError):
        return

    def visit(node: ast.AST) -> Iterable[tuple[int, str, int, str]]:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return
        if isinstance(node, ast.If) and _is_type_checking_test(node.test):
            for child in node.orelse:
                yield from visit(child)
            return
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name, 0, ""
            return
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                yield node.lineno, node.module or "", node.level, alias.name
            return
        for child in ast.iter_child_nodes(node):
            yield from visit(child)

    yield from visit(tree)



def _check_formats(root: Path) -> list[Finding]:
    findings: list[Finding] = []
    formats = root / "solidwriting" / "formats"
    if not formats.is_dir():
        return findings
    for path in sorted(formats.rglob("*.py")):
        rel = path.relative_to(root)
        if "__pycache__" in rel.parts:
            continue
        for line, module, level in _module_imports(path):
            resolved = _resolve(module, level, path, root)
            if resolved == "PySide6" or resolved.startswith(("PySide6.", "PyQt5", "PyQt6")):
                findings.append(
                    Finding(
                        "formats-qt",
                        rel.as_posix(),
                        line,
                        resolved,
                        "format libraries must not import Qt",
                    )
                )
            if resolved == "solidwriting.ui" or resolved.startswith("solidwriting.ui."):
                findings.append(
                    Finding(
                        "formats-ui",
                        rel.as_posix(),
                        line,
                        resolved,
                        "format libraries must not import the UI layer",
                    )
                )
    return findings


def _check_layer_boundaries(root: Path) -> list[Finding]:
    findings: list[Finding] = []
    for layer in APP_LAYERS:
        base = root / "solidwriting" / layer
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            rel = path.relative_to(root)
            if "__pycache__" in rel.parts:
                continue
            for line, module, level in _module_imports(path):
                resolved = _resolve(module, level, path, root)
                if layer == "ui":
                    continue
                if resolved == "solidwriting.ui" or resolved.startswith("solidwriting.ui."):
                    findings.append(
                        Finding(
                            "layer-ui",
                            rel.as_posix(),
                            line,
                            resolved,
                            f"{layer} must not import the UI layer",
                        )
                    )
    return findings


def _check_legacy(root: Path) -> list[Finding]:
    findings: list[Finding] = []
    source = root / "solidwriting"
    if not source.is_dir():
        return findings
    for path in sorted(source.rglob("*.py")):
        rel = path.relative_to(root)
        if "__pycache__" in rel.parts or "archive" in rel.parts:
            continue
        for line, module, level in _module_imports(path):
            resolved = _resolve(module, level, path, root)
            if any(resolved == p or resolved.startswith(p + ".") for p in LEGACY_PREFIXES):
                findings.append(
                    Finding(
                        "legacy-import",
                        rel.as_posix(),
                        line,
                        resolved,
                        f"legacy import path must be migrated: {resolved}",
                    )
                )
    return findings


def _cycle_findings(root: Path) -> list[Finding]:
    """Find import cycles between solidwriting modules with Tarjan's SCC."""
    graph: dict[str, set[str]] = {}
    source = root / "solidwriting"
    if not source.is_dir():
        return []
    modules: list[Path] = sorted(source.rglob("*.py"))
    module_names: dict[str, Path] = {}
    for path in modules:
        if "__pycache__" in path.parts:
            continue
        rel = path.relative_to(root).with_suffix("")
        parts = list(rel.parts)
        if parts[-1] == "__init__":
            parts = parts[:-1]
        module_names[".".join(parts)] = path
    for name, path in module_names.items():
        graph.setdefault(name, set())
        for _, module, level, alias in _runtime_imports(path):
            if level == 0:
                candidate = f"{module}.{alias}" if module and alias else module
                target = candidate if candidate in module_names else module
            else:
                base = _resolve(module, level, path, root)
                candidate = f"{base}.{alias}" if base and alias else base
                target = candidate if candidate in module_names else base
            if target in module_names and target != name:
                graph[name].add(target)

    index = 0
    stack: list[str] = []
    on_stack: set[str] = set()
    indices: dict[str, int] = {}
    low: dict[str, int] = {}
    findings: list[Finding] = []

    def strongconnect(node: str) -> None:
        nonlocal index
        indices[node] = index
        low[node] = index
        index += 1
        stack.append(node)
        on_stack.add(node)
        for nxt in sorted(graph.get(node, ())):
            if nxt not in graph:
                continue
            if nxt not in indices:
                strongconnect(nxt)
                low[node] = min(low[node], low[nxt])
            elif nxt in on_stack:
                low[node] = min(low[node], indices[nxt])
        if low[node] == indices[node]:
            component: list[str] = []
            while True:
                item = stack.pop()
                on_stack.discard(item)
                component.append(item)
                if item == node:
                    break
            if len(component) > 1:
                findings.append(
                    Finding(
                        "import-cycle",
                        "solidwriting",
                        0,
                        ", ".join(sorted(component)),
                        "import cycle detected among modules",
                    )
                )

    for node in sorted(graph):
        if node not in indices:
            strongconnect(node)
    return findings


def run(root: Path, *, include_legacy: bool = True, include_cycles: bool = True) -> list[Finding]:
    root = root.resolve()
    findings = _check_formats(root) + _check_layer_boundaries(root)
    if include_legacy:
        findings.extend(_check_legacy(root))
    if include_cycles:
        findings.extend(_cycle_findings(root))
    return sorted(findings, key=lambda f: (f.path, f.line, f.code, f.module))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    parser.add_argument("--no-legacy", action="store_true", help="skip legacy import path scan")
    parser.add_argument("--no-cycles", action="store_true", help="skip import cycle scan")
    args = parser.parse_args(argv)
    findings = run(args.root, include_legacy=not args.no_legacy, include_cycles=not args.no_cycles)
    if args.json:
        print(json.dumps([asdict(f) for f in findings], indent=2))
    else:
        for finding in findings:
            print(
                f"{finding.path}:{finding.line}: [{finding.code}] {finding.module}: "
                f"{finding.message}"
            )
        print(f"{len(findings)} architecture finding(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
