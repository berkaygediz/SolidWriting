# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors

"""Policy tests for the zero-network startup contract (A47/A29)."""

from __future__ import annotations

import ast
import http.client
import socket
from pathlib import Path

from PySide6.QtWidgets import QApplication

from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.ui.main_window import ViewOptions, mount_editor
from solidwriting.ui.preference_store import (
    MemoryPreferenceStore,
    reset_preference_store,
    set_preference_store,
)

ROOT = Path(__file__).resolve().parents[1] / "solidwriting"
ALLOWED_HTTP_CLIENT = {
    "integrations/meshranium/client.py",
    "integrations/meshranium/relay.py",
}
FORBIDDEN_IMPORTS = {
    "requests",
    "httpx",
    "aiohttp",
    "websockets",
    "urllib.request",
    "PySide6.QtNetwork",
}
FORBIDDEN_FROM_MODULES = {
    "requests",
    "httpx",
    "aiohttp",
    "websockets",
    "http.client",
}


def _iter_modules() -> list[Path]:
    return sorted(
        path
        for path in ROOT.rglob("*.py")
        if "__pycache__" not in path.parts
    )


def test_product_code_has_no_remote_network_clients() -> None:
    violations: list[str] = []
    for path in _iter_modules():
        rel = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name in FORBIDDEN_IMPORTS or alias.name.startswith(
                        "PySide6.QtNetwork"
                    ):
                        violations.append(f"{rel}:{node.lineno}: {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if module in FORBIDDEN_FROM_MODULES:
                    violations.append(f"{rel}:{node.lineno}: {module}")
                if module == "urllib.request":
                    names = {alias.name for alias in node.names}
                    if names - {"url2pathname"}:
                        violations.append(f"{rel}:{node.lineno}: urllib.request")
                if module.startswith("PySide6.QtNetwork"):
                    local_names = {"QLocalServer", "QLocalSocket", "QAbstractSocket"}
                    names = {alias.name for alias in node.names}
                    if names - local_names:
                        violations.append(f"{rel}:{node.lineno}: {module}")
                if module == "http.client" and rel not in ALLOWED_HTTP_CLIENT:
                    violations.append(f"{rel}:{node.lineno}: http.client outside local Meshranium")
            elif isinstance(node, ast.Attribute):
                if node.attr in {"QNetworkAccessManager", "QNetworkRequest"}:
                    violations.append(f"{rel}:{node.lineno}: {node.attr}")
    assert violations == []


def test_startup_mount_makes_no_outbound_network_connections(qapp) -> None:
    del qapp
    store = MemoryPreferenceStore()
    store.set_item("sw-first-run-notice-seen", "1")
    set_preference_store(store)

    def blocked(*_args, **_kwargs):
        raise AssertionError("startup attempted an outbound network connection")

    original_connect = socket.socket.connect
    original_create = socket.create_connection
    original_http_connect = http.client.HTTPConnection.connect
    socket.socket.connect = blocked  # type: ignore[method-assign]
    socket.create_connection = blocked  # type: ignore[assignment]
    http.client.HTTPConnection.connect = blocked  # type: ignore[method-assign]
    editor = None
    try:
        section = SectionProps(
            page_width_px=816,
            page_height_px=1056,
            margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
        )
        char = CharStyle(
            font_family="Georgia",
            font_size_px=16,
            bold=False,
            italic=False,
            underline=False,
            strikethrough=False,
            color="#000",
        )
        para = ParaStyle(
            align="left",
            line_height=1.2,
            space_before_px=0,
            space_after_px=0,
            indent_first_line_px=0,
            indent_left_px=0,
        )
        document = Document(
            section=section,
            blocks=(
                Paragraph(
                    id="b0",
                    revision=0,
                    runs=(Run(text="Offline startup", style=char),),
                    style=para,
                ),
            ),
        )
        editor = mount_editor(
            document,
            view=ViewOptions(zoom=1.0),
            ribbon=True,
        )
        editor.show_window(900, 700)
        QApplication.processEvents()
        assert editor.window.isVisible()
    finally:
        socket.socket.connect = original_connect  # type: ignore[method-assign]
        socket.create_connection = original_create  # type: ignore[assignment]
        http.client.HTTPConnection.connect = original_http_connect  # type: ignore[method-assign]
        if editor is not None:
            editor.window.close()
            editor.window.deleteLater()
            QApplication.processEvents()
        reset_preference_store()
