# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Desktop single-instance IPC guard and macOS QFileOpenEvent dispatcher."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from pathlib import Path

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QFileOpenEvent
from PySide6.QtNetwork import QAbstractSocket, QLocalServer, QLocalSocket

DEFAULT_SINGLE_INSTANCE_KEY = "solidwriting.single_instance.v1"


class SingleInstanceGuard(QObject):
    """Coordinate single-instance desktop launches over Qt local sockets."""

    def __init__(
        self,
        app_key: str = DEFAULT_SINGLE_INSTANCE_KEY,
        *,
        on_open_file: Callable[[Path], None] | None = None,
        on_activate: Callable[[], None] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.app_key = app_key
        self._on_open_file = on_open_file
        self._on_activate = on_activate
        self._server: QLocalServer | None = None
        self._pending_sockets: list[QLocalSocket] = []
        self._buffers: dict[int, bytearray] = {}

    def try_forward(
        self,
        paths: Sequence[str | Path],
        *,
        connect_timeout_ms: int = 250,
    ) -> bool:
        """Forward ``paths`` to an active instance; return True if handled remotely."""
        socket = QLocalSocket(self)
        socket.connectToServer(self.app_key)
        if not socket.waitForConnected(connect_timeout_ms):
            socket.abort()
            return False
        payload = json.dumps(
            {
                "action": "open",
                "paths": [str(Path(p)) for p in paths],
            },
            ensure_ascii=False,
        ).encode("utf-8")
        socket.write(payload + b"\n")
        socket.flush()
        socket.waitForBytesWritten(500)
        socket.waitForReadyRead(250)
        socket.disconnectFromServer()
        if socket.state() != QAbstractSocket.SocketState.UnconnectedState:
            socket.waitForDisconnected(200)
        return True

    def listen(self) -> bool:
        """Bind a primary local server, recovering cleanly from stale socket files."""
        if self._server is not None and self._server.isListening():
            return True
        server = QLocalServer(self)
        server.newConnection.connect(self._accept_pending)
        if not server.listen(self.app_key):
            QLocalServer.removeServer(self.app_key)
            if not server.listen(self.app_key):
                return False
        self._server = server
        return True

    def close(self) -> None:
        """Stop listening and remove the local server endpoint."""
        for sock in list(self._pending_sockets):
            try:
                sock.readyRead.disconnect()
            except RuntimeError:
                pass
            try:
                sock.disconnected.disconnect()
            except RuntimeError:
                pass
            sock.abort()
            sock.deleteLater()
        self._pending_sockets.clear()
        self._buffers.clear()
        if self._server is not None:
            try:
                self._server.newConnection.disconnect()
            except RuntimeError:
                pass
            self._server.close()
            self._server.deleteLater()
            self._server = None
        QLocalServer.removeServer(self.app_key)

    def _accept_pending(self) -> None:
        if self._server is None:
            return
        while self._server.hasPendingConnections():
            socket = self._server.nextPendingConnection()
            if socket is None:
                continue
            self._pending_sockets.append(socket)
            self._buffers[id(socket)] = bytearray()
            socket.readyRead.connect(lambda s=socket: self._consume_socket(s))
            socket.disconnected.connect(lambda s=socket: self._drop_socket(s))
            if socket.bytesAvailable() > 0:
                self._consume_socket(socket)

    def _consume_socket(self, socket: QLocalSocket, *, flush_eof: bool = False) -> None:
        key = id(socket)
        buf = self._buffers.setdefault(key, bytearray())
        chunk = bytes(socket.readAll().data())
        if chunk:
            buf.extend(chunk)
        while b"\n" in buf:
            idx = buf.index(b"\n")
            line = bytes(buf[:idx]).decode("utf-8", errors="replace").strip()
            del buf[: idx + 1]
            if line and self._dispatch_payload(line):
                socket.write(b"ok\n")
                socket.flush()
        if flush_eof and buf:
            tail = bytes(buf).decode("utf-8", errors="replace").strip()
            buf.clear()
            if tail:
                self._dispatch_payload(tail)

    def _drop_socket(self, socket: QLocalSocket) -> None:
        self._consume_socket(socket, flush_eof=True)
        self._buffers.pop(id(socket), None)
        if socket in self._pending_sockets:
            self._pending_sockets.remove(socket)
        socket.deleteLater()

    def _dispatch_payload(self, raw_json: str) -> bool:
        try:
            data = json.loads(raw_json)
        except json.JSONDecodeError:
            return False
        if not isinstance(data, dict) or data.get("action") != "open":
            return False
        paths = data.get("paths")
        if self._on_activate is not None:
            self._on_activate()
        if isinstance(paths, list) and self._on_open_file is not None:
            for item in paths:
                if isinstance(item, str) and item.strip():
                    self._on_open_file(Path(item))
        return True


class FileOpenEventFilter(QObject):
    """Handle macOS Finder/Dock ``QFileOpenEvent`` notifications on QApplication."""

    def __init__(
        self,
        on_open_file: Callable[[Path], None],
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_open_file = on_open_file

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        del watched
        if event.type() == QEvent.Type.FileOpen and isinstance(event, QFileOpenEvent):
            target = event.file()
            if target:
                self._on_open_file(Path(target))
                return True
        return False
