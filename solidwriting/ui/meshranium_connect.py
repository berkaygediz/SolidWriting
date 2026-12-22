# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Run the Meshranium local transport off the GUI thread and deliver editor actions."""

from __future__ import annotations

import secrets
import struct
import sys
from collections.abc import Callable, Sequence
from concurrent.futures import Future
from dataclasses import dataclass, field, replace
from time import monotonic, perf_counter
from typing import Any
from uuid import uuid4

from PySide6.QtCore import QCoreApplication, QObject, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtGui import QResizeEvent, QShowEvent
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from solidwriting.integrations.ipc_security import (
    get_or_create_endpoint_token,
    verify_token,
)
from solidwriting.integrations.meshranium.client import (
    build_outgoing_envelope,
    send_to_relay_http,
)
from solidwriting.integrations.meshranium.handlers import EditorBridge as EditorHost
from solidwriting.integrations.meshranium.handlers import dispatch_envelope
from solidwriting.integrations.meshranium.policy import (
    MeshraniumAuditLog,
    MeshraniumPolicy,
)
from solidwriting.integrations.meshranium.protocol import (
    MAX_FRAME_BYTES,
    PIPE_NAME_UNIX,
    PIPE_NAME_WINDOWS,
    MeshraniumEnvelope,
    MeshraniumResponse,
    decode_frame,
    encode_frame,
)
from solidwriting.integrations.meshranium.relay import (
    RELAY_HOST,
    RELAY_PORT,
    RelayProbeResult,
    disable_relay_session,
    enable_relay_session,
    relay_session_active,
    relay_session_remaining_s,
    summarize_at_loopback,
)
from solidwriting.integrations.meshranium.transport import TransportIdentity
from solidwriting.ui.i18n import get_active_locale, tl
from solidwriting.ui.native_theme import ThemeName, build_palette
from solidwriting.ui.ui_tokens import tokens_for

_RELAY_UI_SESSION_SECONDS = 300.0
_PERMISSION_APPS: tuple[tuple[str, str], ...] = (
    ("ukick", "uKick Browser Extension"),
    ("mobile", "Meshranium Mobile"),
    ("connect", "Meshranium Connect"),
    ("scheme", "Meshranium Links"),
    ("llm", "Local LLM Service"),
    ("solidwriting", "SolidWriting (self)"),
)


@dataclass(slots=True)
class _FrameBuffer:
    data: bytearray = field(default_factory=bytearray)

    def read(self, socket: QLocalSocket) -> dict[str, Any] | None:
        self.data.extend(socket.readAll().data())
        if len(self.data) < 4:
            return None
        length = struct.unpack_from("<I", self.data)[0]
        if not 0 < length <= MAX_FRAME_BYTES:
            raise ValueError("Invalid IPC frame size.")
        expected = 4 + length
        if len(self.data) < expected:
            return None
        if len(self.data) != expected:
            raise ValueError("Send one request per connection.")
        return decode_frame(bytes(self.data))[0]


class _PipeListener(QObject):
    request = Signal(int, object)
    status = Signal(bool, str)

    def __init__(self, endpoint: str, socket_options: QLocalServer.SocketOption) -> None:
        super().__init__()
        self._endpoint = endpoint
        self._socket_options = socket_options
        self._server: QLocalServer | None = None
        self._clients: dict[int, tuple[QLocalSocket, _FrameBuffer]] = {}
        self._sequence = 0

    @Slot(bool)
    def configure(self, enabled: bool) -> None:
        if not enabled:
            self._close()
            self.status.emit(False, "Disabled")
            return
        if self._server is not None:
            return
        server = QLocalServer(self)
        server.setSocketOptions(self._socket_options)
        server.setMaxPendingConnections(8)
        if not server.listen(self._endpoint):
            self.status.emit(False, server.errorString())
            server.deleteLater()
            return
        self._server = server
        server.newConnection.connect(self._accept)
        self.status.emit(True, "Listening")

    @Slot()
    def _accept(self) -> None:
        server = self._server
        if server is None:
            return
        while server.hasPendingConnections():
            socket = server.nextPendingConnection()
            if socket is None:
                break
            if len(self._clients) >= 8:
                socket.abort()
                socket.deleteLater()
                continue
            self._sequence += 1
            token = self._sequence
            socket.setReadBufferSize(MAX_FRAME_BYTES + 4)
            socket.readyRead.connect(lambda client=token: self._read(client))
            socket.disconnected.connect(lambda client=token: self._drop(client))
            timer = QTimer(socket)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda sock=socket: sock.abort())
            timer.start(15_000)
            self._clients[token] = (socket, _FrameBuffer())
            self._read(token)

    def _read(self, token: int) -> None:
        client = self._clients.get(token)
        if client is None:
            return
        socket, buffer = client
        try:
            frame = buffer.read(socket)
            if frame is None:
                return
            envelope = MeshraniumEnvelope.from_dict(frame)
        except (ValueError, TypeError, OverflowError) as error:
            reply = MeshraniumResponse(
                id="", status="error", code="invalid_message", message=str(error)
            )
            self.reply(token, reply)
            return
        socket.readyRead.disconnect()
        self.request.emit(token, envelope)

    @Slot(int, object)
    def reply(self, token: int, response: MeshraniumResponse) -> None:
        client = self._clients.get(token)
        if client is None:
            return
        socket, _buffer = client
        try:
            frame = encode_frame(response.to_dict())
        except (ValueError, TypeError):
            frame = encode_frame(
                MeshraniumResponse(
                    id=response.id,
                    status="error",
                    code="app_error",
                    message="Response is too large.",
                ).to_dict()
            )
        socket.write(frame)
        socket.disconnectFromServer()

    def _drop(self, token: int) -> None:
        client = self._clients.pop(token, None)
        if client is not None:
            client[0].deleteLater()

    def _close(self) -> None:
        server, self._server = self._server, None
        if server is not None:
            server.close()
        for token, (socket, _buffer) in list(self._clients.items()):
            socket.abort()
            self._drop(token)
        if server is not None:
            server.deleteLater()

    @Slot()
    def shutdown(self) -> None:
        self._close()
        QThread.currentThread().quit()


class EditorBridge(QObject):
    """Connect framed requests from the listener thread to GUI-thread actions."""

    listener_status = Signal(bool, str)
    event_received = Signal(str, str)
    audit_recorded = Signal(object)
    _configure = Signal(bool)
    _reply = Signal(int, object)
    _shutdown = Signal()

    def __init__(
        self,
        host: EditorHost,
        parent: QObject,
        *,
        endpoint: str | None = None,
        socket_options: QLocalServer.SocketOption = QLocalServer.SocketOption.UserAccessOption,
        handler: Callable[[MeshraniumEnvelope], MeshraniumResponse] | None = None,
        policy: MeshraniumPolicy | None = None,
        audit_log: MeshraniumAuditLog | None = None,
        auth_token: str | None = None,
        token_scope: str = "meshranium-server",
        transport_identity: TransportIdentity | None = None,
        transport_source_app: str | None = None,
        transport_origin: str = "local",
        source_app: str | None = None,
    ) -> None:
        super().__init__(parent)
        default_pipe = PIPE_NAME_WINDOWS if sys.platform == "win32" else PIPE_NAME_UNIX
        self.endpoint = endpoint or default_pipe
        self.auth_token = auth_token or get_or_create_endpoint_token(token_scope, self.endpoint)
        chosen_source = (
            transport_source_app if transport_source_app is not None else source_app
        )
        if transport_identity is not None:
            self.transport_identity = transport_identity
        else:
            default_source = chosen_source or (
                "solidwriting-automation"
                if token_scope == "automation"
                else "connect"
            )
            self.transport_identity = TransportIdentity(
                default_source,
                origin=transport_origin,
                session=token_scope,
            )
        self._self_transport = TransportIdentity(
            "solidwriting", origin="local", session="self"
        )
        self._self_auth_token = secrets.token_urlsafe(32)
        self.enabled = False
        self.listening = False
        self.detail = "Disabled"
        self.allow_lan_peers = False
        self.policy = policy if policy is not None else MeshraniumPolicy()
        self.audit_log = audit_log if audit_log is not None else MeshraniumAuditLog()
        self._busy = False
        self._closed = False
        self._host = host
        self._handler = handler
        self._started = monotonic()
        self._thread = QThread(self)
        self._listener = _PipeListener(self.endpoint, socket_options)
        self._listener.moveToThread(self._thread)
        self._thread.finished.connect(self._listener.deleteLater)
        self._configure.connect(self._listener.configure)
        self._reply.connect(self._listener.reply)
        self._shutdown.connect(self._listener.shutdown)
        self._listener.request.connect(self._deliver)
        self._listener.status.connect(self._record_status)
        import weakref

        self_ref = weakref.ref(self)
        parent.destroyed.connect(lambda _obj=None, r=self_ref: r() and r().shutdown())
        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(lambda r=self_ref: r() and r().shutdown())
        self._thread.start()

    @property
    def host(self) -> EditorHost:
        return self._host

    @property
    def self_auth_token(self) -> str:
        """Return the in-memory credential bound to the local self session."""
        return self._self_auth_token

    def set_enabled(self, enabled: bool) -> None:
        if getattr(self, "_closed", True):
            return
        self.enabled = enabled
        if enabled and not self.listening:
            self._started = monotonic()
            self.detail = "Starting"
        self._configure.emit(enabled)

    def send_active_document_to_relay(
        self,
        target_app: str = "connect",
        action: str = "documentize",
        *,
        host: str = RELAY_HOST,
        port: int = RELAY_PORT,
    ) -> dict[str, Any]:
        """Push the current document over HTTP to the local Meshranium Connect relay."""
        title_fn = getattr(self._host, "active_document_title", None)
        title = title_fn() if callable(title_fn) else "Untitled"
        text = self._host.current_plain_text()
        envelope = build_outgoing_envelope(
            target_app,
            action,
            payload={
                "source": {
                    "type": "document",
                    "app": "solidwriting",
                    "title": title,
                    "content": text,
                }
            },
        )
        try:
            resp = send_to_relay_http(envelope, host=host, port=port)
            status = str(resp.get("status") or "ok")
        except PermissionError as exc:
            resp = {"status": "error", "code": "relay_disabled", "message": str(exc)}
            status = "relay_disabled"
        except (OSError, ValueError) as exc:
            resp = {"status": "error", "code": "relay_unreachable", "message": str(exc)}
            status = "relay_unreachable"
        entry = self.audit_log.record(
            direction="out",
            origin="desktop",
            source_app="solidwriting",
            target_app=target_app,
            action=action,
            status=status,
            detail=title,
        )
        self.audit_recorded.emit(entry)
        self.event_received.emit(f"out:{action}", status)
        return resp

    @Slot(bool, str)
    def _record_status(self, listening: bool, detail: str) -> None:
        self.listening = listening
        self.detail = detail
        self.listener_status.emit(listening, detail)

    def _resolve_transport(self, envelope: MeshraniumEnvelope) -> TransportIdentity | None:
        if verify_token(self._self_auth_token, envelope.auth):
            return self._self_transport
        if verify_token(self.auth_token, envelope.auth):
            return self.transport_identity
        return None

    @Slot(int, object)
    def _deliver(
        self,
        token: int,
        envelope: MeshraniumEnvelope,
        transport: TransportIdentity | None = None,
    ) -> None:
        trusted = transport
        if trusted is None:
            trusted = self._resolve_transport(envelope)
        elif not (
            verify_token(self.auth_token, envelope.auth)
            or verify_token(self._self_auth_token, envelope.auth)
        ):
            trusted = None
        if self._closed or not self.enabled:
            reply = MeshraniumResponse(id=envelope.id, status="error", code="disabled")
        elif trusted is None:
            reply = MeshraniumResponse(
                id=envelope.id,
                status="error",
                code="unauthorized",
                message="Invalid or missing Meshranium IPC authentication token.",
            )
        elif trusted.is_remote and not self.allow_lan_peers:
            reply = MeshraniumResponse(
                id=envelope.id,
                status="error",
                code="peer_not_allowed",
                message="Remote Meshranium peers are disabled in SolidWriting settings.",
            )
        elif trusted.origin == "relay" and not relay_session_active():
            reply = MeshraniumResponse(
                id=envelope.id,
                status="error",
                code="peer_not_allowed",
                message="Meshranium relay session is not active.",
            )
        elif not self.policy.is_allowed(envelope, source_app=trusted.source_app)[0]:
            reply = MeshraniumResponse(
                id=envelope.id,
                status="error",
                code="permission_denied",
                message=(
                    f"Source '{trusted.source_app}' is blocked by SolidWriting "
                    "permission settings."
                ),
            )
        elif self._busy:
            reply = MeshraniumResponse(id=envelope.id, status="error", code="editor_busy")
        elif (
            self._handler is None
            and envelope.app == "solidwriting"
            and envelope.v == 1
            and envelope.action == "summarize_llm"
            and self.policy.has_consent(trusted.source_app, None)
            and self._start_summary(token, envelope, trusted)
        ):
            return
        else:
            self._busy = True
            try:
                reply = (
                    self._handler(envelope)
                    if self._handler is not None
                    else dispatch_envelope(
                        envelope,
                        self._host,
                        endpoint=self.endpoint,
                        started=self._started,
                        policy=self.policy,
                        source_app=trusted.source_app,
                    )
                )
            except (ValueError, OSError) as error:
                reply = MeshraniumResponse(
                    id=envelope.id, status="error", code="app_error", message=str(error)
                )
            finally:
                self._busy = False
        outcome = reply.code or reply.status
        self._reply.emit(token, reply)
        audit_source = trusted.source_app if trusted is not None else "unauthorized"
        audit_origin = trusted.origin if trusted is not None else "unknown"
        entry = self.audit_log.record(
            direction="in",
            origin=audit_origin,
            source_app=audit_source,
            target_app=envelope.app,
            action=envelope.action,
            status=outcome,
        )
        self.audit_recorded.emit(entry)
        self.event_received.emit(envelope.action, outcome)

    def _start_summary(
        self,
        token: int,
        envelope: MeshraniumEnvelope,
        transport: TransportIdentity,
    ) -> bool:
        get_endpoint = getattr(self._host, "local_summary_endpoint", None)
        endpoint = get_endpoint() if callable(get_endpoint) else ""
        if not endpoint:
            return False
        src_app = transport.source_app
        origin = transport.origin
        try:
            pending = summarize_at_loopback(endpoint, self._host.current_plain_text())
        except (ValueError, PermissionError) as error:
            error_code = (
                "relay_disabled" if isinstance(error, PermissionError) else "invalid_endpoint"
            )
            self._reply.emit(
                token,
                MeshraniumResponse(
                    id=envelope.id,
                    status="error",
                    code=error_code,
                    message=str(error),
                ),
            )
            entry = self.audit_log.record(
                direction="in",
                origin=origin,
                source_app=src_app,
                target_app=envelope.app,
                action="summarize_llm",
                status=error_code,
            )
            self.audit_recorded.emit(entry)
            self.event_received.emit("summarize_llm", error_code)
            return True

        self._busy = True
        timer = QTimer(self)

        def poll() -> None:
            if not pending.done():
                return
            timer.stop()
            timer.deleteLater()
            self._busy = False
            if self._closed:
                return
            try:
                reply = MeshraniumResponse(
                    id=envelope.id, status="ok", data={"summary": pending.result()},
                )
            except (OSError, ValueError, RuntimeError) as error:
                reply = MeshraniumResponse(
                    id=envelope.id, status="error", code="app_error", message=str(error),
                )
            outcome = reply.code or reply.status
            self._reply.emit(token, reply)
            entry = self.audit_log.record(
                direction="in",
                origin=origin,
                source_app=src_app,
                target_app=envelope.app,
                action="summarize_llm",
                status=outcome,
            )
            self.audit_recorded.emit(entry)
            self.event_received.emit("summarize_llm", outcome)

        timer.timeout.connect(poll)
        timer.start(50)
        return True

    def shutdown(self) -> None:
        if getattr(self, "_closed", True):
            return
        self._closed = True
        if self._thread.isRunning():
            self._shutdown.emit()
            self._thread.wait(3000)


class PipeRequest(QObject):
    """Send a framed request to the actual local endpoint without a nested loop."""

    finished = Signal(object, float)

    def __init__(
        self,
        endpoint: str,
        envelope: MeshraniumEnvelope,
        parent: QObject,
        *,
        auth_token: str | None = None,
    ) -> None:
        super().__init__(parent)
        self._endpoint = endpoint
        self._envelope = envelope
        self._auth_token = (
            auth_token
            if auth_token is not None
            else get_or_create_endpoint_token("meshranium-server", endpoint)
        )
        self._socket = QLocalSocket(self)
        self._buffer = _FrameBuffer()
        self._done = False
        self._started = perf_counter()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(lambda: self._fail("The pipe did not respond in time."))
        self._socket.setReadBufferSize(MAX_FRAME_BYTES + 4)
        self._socket.connected.connect(self._send)
        self._socket.readyRead.connect(self._receive)
        self._socket.errorOccurred.connect(lambda _error: self._fail(self._socket.errorString()))

    def start(self) -> None:
        self._started = perf_counter()
        self._timer.start(14_000)
        self._socket.connectToServer(self._endpoint)

    @Slot()
    def _send(self) -> None:
        try:
            outgoing = replace(self._envelope, auth=self._auth_token)
            self._socket.write(encode_frame(outgoing.to_dict()))
        except (ValueError, TypeError) as error:
            self._fail(str(error))

    @Slot()
    def _receive(self) -> None:
        try:
            response = self._buffer.read(self._socket)
        except (ValueError, TypeError) as error:
            self._fail(str(error))
            return
        if response is None:
            return
        if response.get("id") != self._envelope.id or response.get("v") != self._envelope.v:
            self._fail("The pipe returned a mismatched response.")
        else:
            self._finish(response)

    def _fail(self, message: str) -> None:
        self._finish({"status": "error", "message": message})

    def _finish(self, response: dict[str, Any]) -> None:
        if self._done:
            return
        self._done = True
        self._timer.stop()
        self._socket.abort()
        self.finished.emit(response, (perf_counter() - self._started) * 1000)
        self.deleteLater()


def _repolish(widget: QWidget) -> None:
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)
    widget.update()


class DiagnosticsPanel(QWidget):
    """Simplified Meshranium settings with flat Connect and Mobile cards."""

    def __init__(
        self,
        bridge: EditorBridge,
        *,
        theme: ThemeName = "light",
        extra_advanced: QWidget | None = None,
    ) -> None:
        super().__init__()
        self._bridge = bridge
        self._extra_advanced = extra_advanced
        self._pending_probe: Future[RelayProbeResult] | None = None
        self._relay_port = RELAY_PORT
        self._theme: ThemeName = theme
        self._locale = get_active_locale()
        self._compact = False
        self._relay_was_active = False
        self._pending_kind = "ping"
        self._listening = bool(bridge.listening)
        self._pipe_detail = str(bridge.detail)
        self._reply_state: tuple[Any, ...] | None = None

        self.setObjectName("sw-meshranium-diagnostics")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(0)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 2, 0, 0)
        root.setSpacing(8)

        # Card 1: Meshranium Connect
        self._connect_card = QFrame(self)
        self._connect_card.setObjectName("sw-meshranium-connect-card")
        connect_lay = QVBoxLayout(self._connect_card)
        connect_lay.setContentsMargins(12, 10, 12, 10)
        connect_lay.setSpacing(6)
        self._connect_lay = connect_lay

        connect_head = QHBoxLayout()
        connect_head.setProperty("sw-keep-horizontal", True)
        connect_head.setSpacing(8)
        self._connect_head = connect_head
        self._title_lbl = QLabel(self._connect_card)
        self._title_lbl.setObjectName("sw-meshranium-title")
        self._title_lbl.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        self._state_pill = QLabel(self._connect_card)
        self._state_pill.setObjectName("sw-meshranium-state-pill")
        self._state_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._state_pill.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        self._state_pill.setMinimumWidth(68)
        from solidwriting.ui.toggle_switch import MaterialSwitch

        self._toggle_btn = MaterialSwitch(
            theme,
            self._connect_card,
            object_name="sw-meshranium-toggle-btn",
        )
        self._toggle_btn.set_checked_immediate(bool(getattr(bridge, "enabled", False)))
        self._toggle_btn.toggled.connect(
            lambda checked: self._set_service_enabled(bool(checked))
        )
        connect_head.addWidget(self._title_lbl, 1)
        connect_head.addWidget(self._state_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        connect_head.addWidget(self._toggle_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        connect_lay.addLayout(connect_head)

        self._intro_lbl = QLabel(self._connect_card)
        self._intro_lbl.setObjectName("sw-meshranium-intro")
        self._intro_lbl.setWordWrap(True)
        connect_lay.addWidget(self._intro_lbl)

        self.pipe_status = QLabel(self._connect_card)
        self.pipe_status.setObjectName("sw-meshranium-pipe-status")
        self.pipe_status.setWordWrap(True)
        self.pipe_status.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        connect_lay.addWidget(self.pipe_status)

        self._actions_grid = QGridLayout()
        self._actions_grid.setHorizontalSpacing(6)
        self._actions_grid.setVerticalSpacing(6)
        self._ping_button = QPushButton(self._connect_card)
        self._ping_button.setObjectName("sw-meshranium-ping-btn")
        self._ping_button.clicked.connect(
            lambda _checked=False: self._send("ping", {})
        )
        self._send_doc_button = QPushButton(self._connect_card)
        self._send_doc_button.setObjectName("sw-meshranium-send-doc-btn")
        self._send_doc_button.clicked.connect(
            lambda _checked=False: self._route_active_document()
        )
        self._pipe_buttons: list[QPushButton] = [self._ping_button]
        self._action_buttons: list[QPushButton] = [
            self._ping_button,
            self._send_doc_button,
        ]
        connect_lay.addLayout(self._actions_grid)

        self._reply_summary = QLabel(self._connect_card)
        self._reply_summary.setObjectName("sw-meshranium-reply-summary")
        self._reply_summary.setWordWrap(True)
        connect_lay.addWidget(self._reply_summary)

        self._usage_hint = QLabel(self._connect_card)
        self._usage_hint.setObjectName("sw-meshranium-hint")
        self._usage_hint.setWordWrap(True)
        connect_lay.addWidget(self._usage_hint)
        root.addWidget(self._connect_card)

        # Card 2: Meshranium Mobile
        self._mobile_card = QFrame(self)
        self._mobile_card.setObjectName("sw-meshranium-mobile-card")
        mobile_lay = QVBoxLayout(self._mobile_card)
        mobile_lay.setContentsMargins(12, 10, 12, 10)
        mobile_lay.setSpacing(6)
        self._mobile_lay = mobile_lay

        mobile_head = QHBoxLayout()
        mobile_head.setProperty("sw-keep-horizontal", True)
        mobile_head.setSpacing(8)
        self._mobile_head = mobile_head
        self._mobile_title_lbl = QLabel(self._mobile_card)
        self._mobile_title_lbl.setObjectName("sw-meshranium-mobile-title")
        self._perm_checks: dict[str, MaterialSwitch] = {}
        mobile_cb = MaterialSwitch(
            theme,
            self._mobile_card,
            object_name="sw-meshranium-perm-mobile",
        )
        mobile_cb.set_checked_immediate(bool(bridge.policy.allowed_apps.get("mobile", False)))
        mobile_cb.toggled.connect(
            lambda checked: self._on_permission_toggled("mobile", checked)
        )
        self._perm_checks["mobile"] = mobile_cb
        mobile_head.addWidget(self._mobile_title_lbl, 1)
        mobile_head.addWidget(mobile_cb, 0, Qt.AlignmentFlag.AlignVCenter)
        mobile_lay.addLayout(mobile_head)

        self._relay_hint = QLabel(self._mobile_card)
        self._relay_hint.setObjectName("sw-meshranium-hint")
        self._relay_hint.setWordWrap(True)
        mobile_lay.addWidget(self._relay_hint)

        self.relay_session_status = QLabel(self._mobile_card)
        self.relay_session_status.setObjectName("sw-meshranium-relay-session-status")
        self.relay_session_status.setWordWrap(True)
        mobile_lay.addWidget(self.relay_session_status)

        self._relay_buttons_grid = QGridLayout()
        self._relay_buttons_grid.setHorizontalSpacing(6)
        self._relay_buttons_grid.setVerticalSpacing(6)
        self._enable_relay_button = QPushButton(self._mobile_card)
        self._enable_relay_button.setObjectName("sw-meshranium-relay-enable-btn")
        self._enable_relay_button.clicked.connect(
            lambda _checked=False: self._enable_relay_session()
        )
        self._disable_relay_button = QPushButton(self._mobile_card)
        self._disable_relay_button.setObjectName("sw-meshranium-relay-disable-btn")
        self._disable_relay_button.clicked.connect(
            lambda _checked=False: self._disable_relay_session()
        )
        self._relay_buttons: list[QPushButton] = [
            self._enable_relay_button,
            self._disable_relay_button,
        ]
        mobile_lay.addLayout(self._relay_buttons_grid)
        root.addWidget(self._mobile_card)

        if extra_advanced is not None:
            extra_advanced.hide()

        bridge.listener_status.connect(self._pipe_status_changed)
        bridge.event_received.connect(self._log_action)
        self._relay_timer = QTimer(self)
        self._relay_timer.setInterval(500)
        self._relay_timer.timeout.connect(self._refresh_relay_session)
        self.apply_theme(theme)
        self._retranslate()
        self._apply_responsive_columns(False)
        self._relay_timer.start()

    @staticmethod
    def _format_audit_line(entry: Any) -> str:
        direction = "IN" if entry.direction == "in" else "OUT"
        action = str(entry.action).replace("_", " ")
        return (
            f"{str(entry.timestamp)[-8:]}  [{direction}]  "
            f"{entry.source_app} -> {entry.target_app}  {action}  ({entry.status})"
        )

    def apply_theme(self, theme: ThemeName) -> None:
        """Apply theme-coherent surfaces, controls and status colors."""
        from solidwriting.ui.toggle_switch import checkbox_indicator_qss

        self._theme = theme
        self.setPalette(build_palette(theme))
        t = tokens_for(theme)
        self._toggle_btn.set_theme(theme)
        self._perm_checks["mobile"].set_theme(theme)
        self.setStyleSheet(
            f"QWidget#sw-meshranium-diagnostics {{ background: transparent; }}"
            f"QWidget#sw-meshranium-diagnostics QLabel {{ color: {t.ink_primary}; "
            f"background: transparent; }}"
            f"QWidget#sw-meshranium-diagnostics QLabel#sw-meshranium-title, "
            f"QWidget#sw-meshranium-diagnostics QLabel#sw-meshranium-mobile-title {{ "
            f"font-size: 13px; font-weight: 700; }}"
            f"QWidget#sw-meshranium-diagnostics QLabel#sw-meshranium-intro, "
            f"QWidget#sw-meshranium-diagnostics QLabel#sw-meshranium-hint, "
            f"QWidget#sw-meshranium-diagnostics QLabel#sw-meshranium-reply-summary {{ "
            f"color: {t.ink_secondary}; font-size: 11px; }}"
            f"QWidget#sw-meshranium-diagnostics QLabel#sw-meshranium-pipe-status {{ "
            f"font-weight: 600; font-size: 11px; }}"
            f"QWidget#sw-meshranium-diagnostics QLabel#sw-meshranium-state-pill {{ "
            f"border-radius: 4px; padding: 2px 8px; font-weight: 600; font-size: 11px; "
            f"border: 1px solid {t.border_subtle}; }}"
            f"QWidget#sw-meshranium-diagnostics QLabel#sw-meshranium-state-pill"
            f"[state=\"off\"] {{ background: {t.surface_subtle}; "
            f"color: {t.ink_secondary}; border-color: {t.border_subtle}; }}"
            f"QWidget#sw-meshranium-diagnostics QLabel#sw-meshranium-state-pill"
            f"[state=\"on\"] {{ background: {t.success_fill}; "
            f"color: {t.success_ink}; border-color: {t.success_fill}; }}"
            f"QWidget#sw-meshranium-diagnostics QLabel#sw-meshranium-state-pill"
            f"[state=\"starting\"] {{ background: {t.accent_subtle}; "
            f"color: {t.accent_text}; border-color: {t.accent_subtle}; }}"
            f"QWidget#sw-meshranium-diagnostics QLabel#sw-meshranium-state-pill"
            f"[state=\"error\"] {{ background: {t.danger_fill}; "
            f"color: {t.danger_ink}; border-color: {t.danger_fill}; }}"
            f"QWidget#sw-meshranium-diagnostics QFrame#sw-meshranium-connect-card, "
            f"QWidget#sw-meshranium-diagnostics QFrame#sw-meshranium-mobile-card {{ "
            f"background: {t.surface_card}; border: 1px solid {t.border_subtle}; "
            f"border-radius: 4px; }}"
            f"QWidget#sw-meshranium-diagnostics QCheckBox {{ "
            f"color: {t.ink_primary}; background: transparent; spacing: 6px; }}"
            + checkbox_indicator_qss(
                theme, scope="QWidget#sw-meshranium-diagnostics", size=15, radius=3
            )
            + f"QWidget#sw-meshranium-diagnostics QPushButton {{ "
            f"background: {t.surface_card}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_strong}; border-radius: 4px; "
            f"padding: 4px 10px; min-height: 28px; font-size: 12px; }}"
            f"QWidget#sw-meshranium-diagnostics QPushButton:hover {{ "
            f"background: {t.surface_hover}; }}"
            f"QWidget#sw-meshranium-diagnostics QPushButton:pressed {{ "
            f"background: {t.accent_subtle}; }}"
            f"QWidget#sw-meshranium-diagnostics QPushButton:focus {{ "
            f"border: 1px solid {t.focus_ring}; }}"
            f"QWidget#sw-meshranium-diagnostics QPushButton:disabled {{ "
            f"background: {t.surface_subtle}; color: {t.disabled_ink}; "
            f"border-color: {t.border_subtle}; }}"
        )
        _repolish(self)
        _repolish(self._state_pill)
        self._sync_toggle_semantic_color()

    def _retranslate(self) -> None:
        self._locale = get_active_locale()
        self._title_lbl.setText(tl("Meshranium Connect"))
        self._title_lbl.setAccessibleName(tl("Meshranium Connect"))
        self._mobile_title_lbl.setText(tl("Meshranium Mobile"))
        self._mobile_title_lbl.setAccessibleName(tl("Meshranium Mobile"))
        self._intro_lbl.setText(
            tl(
                "Private local link between SolidWriting and Meshranium apps on "
                "this device. Off by default."
            )
        )
        self._toggle_btn.setAccessibleName(self._toggle_btn.text())
        self._ping_button.setText(tl("Test Connection"))
        self._ping_button.setAccessibleName(tl("Test Connection"))
        self._send_doc_button.setText(tl("Send Active Document"))
        self._send_doc_button.setAccessibleName(tl("Send Active Document"))
        self._relay_hint.setText(
            tl(
                "Optional. Routes allowed requests through 127.0.0.1 for up to "
                "5 minutes at a time."
            )
        )
        self._enable_relay_button.setText(tl("Enable for 5 Minutes"))
        self._enable_relay_button.setAccessibleName(tl("Enable for 5 Minutes"))
        self._disable_relay_button.setText(tl("Turn Off Relay"))
        self._disable_relay_button.setAccessibleName(tl("Turn Off Relay"))
        mobile_text = tl("Meshranium Mobile")
        self._perm_checks["mobile"].setText(mobile_text)
        self._perm_checks["mobile"].setAccessibleName(mobile_text)
        self._usage_hint.setText(
            tl(
                "Works with Meshranium Connect and Meshranium Mobile on this device. "
                "Turn on the connection above to begin."
            )
        )
        self._ping_button.setToolTip(
            tl("Send a local status request to SolidWriting.")
        )
        self._send_doc_button.setToolTip(
            tl("Send the active document through the local relay.")
        )
        self._update_relay_tooltips()
        self._pipe_status_changed(self._listening, self._pipe_detail)
        self._refresh_relay_session()
        self._render_reply_summary()

    def apply_language(self) -> None:
        """Refresh visible text after the active interface locale changes."""
        if get_active_locale() != self._locale:
            self._retranslate()

    def _apply_responsive_columns(self, compact: bool) -> None:
        self._compact = compact
        card_margin = 8 if compact else 12
        for card_layout in (self._connect_lay, self._mobile_lay):
            card_layout.setContentsMargins(card_margin, 10, card_margin, 10)
        head_gap = 6 if compact else 8
        self._connect_head.setSpacing(head_gap)
        self._mobile_head.setSpacing(head_gap)
        self._reflow_grid(self._actions_grid, self._action_buttons, 1 if compact else 2)
        self._reflow_grid(self._relay_buttons_grid, self._relay_buttons, 1 if compact else 2)

    @staticmethod
    def _reflow_grid(
        grid: QGridLayout, widgets: Sequence[QWidget], columns: int
    ) -> None:
        for widget in widgets:
            grid.removeWidget(widget)
        columns = max(1, columns)
        for index, widget in enumerate(widgets):
            grid.addWidget(widget, index // columns, index % columns)
        for column in range(4):
            grid.setColumnStretch(column, 1 if column < columns else 0)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        compact = event.size().width() < 380
        if compact != self._compact:
            self._apply_responsive_columns(compact)

    def _set_pill(self, state: str, text: str) -> None:
        self._state_pill.setText(text)
        self._state_pill.setAccessibleName(text)
        self._state_pill.setProperty("state", state)
        _repolish(self._state_pill)

    def _sync_toggle_semantic_color(self) -> None:
        enabled = bool(getattr(self._bridge, "enabled", False))
        t = tokens_for(self._theme)
        if not enabled:
            self._toggle_btn.set_on_color(None)
        elif self._listening:
            self._toggle_btn.set_on_color(t.success_fill)
        else:
            self._toggle_btn.set_on_color(t.danger_ink)

    def _sync_toggle_button(self) -> None:
        enabled = bool(getattr(self._bridge, "enabled", False))
        text = (
            tl("Turn Off Meshranium Connect")
            if enabled
            else tl("Turn On Meshranium Connect")
        )
        self._toggle_btn.setToolTip(text)
        self._toggle_btn.setAccessibleName(text)
        self._toggle_btn.set_checked_immediate(enabled)
        self._sync_toggle_semantic_color()

    def _toggle_service(self) -> None:
        target = not bool(getattr(self._bridge, "enabled", False))
        self._set_service_enabled(target)

    def _set_service_enabled(self, target: bool) -> None:
        before = bool(getattr(self._bridge, "enabled", False))
        setter = getattr(self._bridge.host, "set_editor_setting", None)
        if callable(setter):
            setter("sw-meshranium-enabled", "on" if target else "off")
        if bool(getattr(self._bridge, "enabled", False)) == before:
            self._bridge.set_enabled(target)
        if not target:
            disable_relay_session()
        self._refresh_setting_rows()
        self._pipe_status_changed(self._bridge.listening, self._bridge.detail)
        self._refresh_relay_session()

    def _refresh_setting_rows(self) -> None:
        parent = self.parentWidget()
        while parent is not None and parent is not self:
            refresh = getattr(parent, "refresh_values", None)
            if callable(refresh):
                refresh()
                return
            parent = parent.parentWidget()

    def _update_relay_tooltips(self) -> None:
        self._enable_relay_button.setToolTip(
            tl("Allow 127.0.0.1 relay routing for 5 minutes.")
        )
        self._disable_relay_button.setToolTip(tl("End the relay session immediately."))

    def _on_permission_toggled(self, app_key: str, allowed: bool) -> None:
        self._bridge.policy.set_app_allowed(app_key, allowed)
        save_hook = getattr(self._bridge.host, "save_meshranium_permissions", None)
        if callable(save_hook):
            save_hook(self._bridge.policy.to_json())

    def _refresh_relay_session(self) -> None:
        active = relay_session_active()
        self._relay_was_active = active
        if active:
            remaining = max(0.0, relay_session_remaining_s())
            total_s = int(remaining + 0.999)
            minutes, seconds = divmod(total_s, 60)
            clock = f"{minutes}:{seconds:02d}"
            self.relay_session_status.setText(
                tl("Active, {clock} left (127.0.0.1 only)").format(clock=clock)
            )
            self.relay_session_status.setToolTip(
                tl("Only connections from 127.0.0.1 are accepted during this session.")
            )
            self._enable_relay_button.setEnabled(False)
            self._disable_relay_button.setEnabled(True)
        else:
            self.relay_session_status.setText(tl("Off (explicit opt-in required)"))
            self.relay_session_status.setToolTip(
                tl("The local relay is off until you enable a short session.")
            )
            self._enable_relay_button.setEnabled(True)
            self._disable_relay_button.setEnabled(False)

    def _enable_relay_session(self) -> None:
        try:
            enable_relay_session(
                consent=True, duration_s=_RELAY_UI_SESSION_SECONDS
            )
        except ValueError:
            return
        self._refresh_relay_session()

    def _disable_relay_session(self) -> None:
        disable_relay_session()
        self._refresh_relay_session()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        if get_active_locale() != self._locale:
            self._retranslate()
        compact = self.width() > 0 and self.width() < 520
        if compact != self._compact:
            self._apply_responsive_columns(compact)
        self._refresh_relay_session()

    @Slot(bool, str)
    def _pipe_status_changed(self, listening: bool, detail: str) -> None:
        self._listening = bool(listening)
        self._pipe_detail = str(detail)
        enabled = bool(getattr(self._bridge, "enabled", False))
        if listening:
            state, pill_key = "on", "Listening"
            status = tl("Listening. Allowed apps on this device can reach SolidWriting.")
            tip = tl("Local channel: {endpoint}").format(endpoint=self._bridge.endpoint)
        elif enabled or detail == "Starting":
            state, pill_key = "starting", "Starting..."
            status = tl("Starting the local service...")
            tip = ""
        elif detail and detail not in ("Disabled", "Listening"):
            state, pill_key = "error", "Needs attention"
            status = tl("Could not start the local service: {detail}").format(
                detail=detail
            )
            tip = detail
        else:
            state, pill_key = "off", "Off"
            status = tl("Off. Nothing is listening on this device.")
            tip = tl("Turn on Meshranium Connect to accept requests from allowed apps.")
        self.pipe_status.setText(status)
        self.pipe_status.setToolTip(tip)
        self._set_pill(state, tl(pill_key))
        self._sync_toggle_button()
        for button in self._pipe_buttons:
            button.setEnabled(bool(listening))
            button.setToolTip(
                tl("Send a local status request to SolidWriting.")
                if listening
                else tl("Turn on Meshranium Connect to test the connection.")
            )
        self._render_reply_summary()

    @Slot(str, str)
    def _log_action(self, action: str, result: str) -> None:
        del action, result

    def _send(self, action: str, payload: dict[str, Any]) -> None:
        request = MeshraniumEnvelope(
            v=1,
            id=uuid4().hex,
            origin="desktop",
            app="solidwriting",
            action=action,
            payload=payload,
            source={"type": "desktop", "app": "solidwriting"},
        )
        token = getattr(self._bridge, "self_auth_token", None)
        pipe = PipeRequest(self._bridge.endpoint, request, self, auth_token=token)
        pipe.finished.connect(self._show_response)
        self._pending_kind = action
        self._reply_state = ("waiting", action)
        self._render_reply_summary()
        pipe.start()

    @Slot()
    def _route_active_document(self) -> None:
        started = perf_counter()
        self._pending_kind = "route"
        response = self._bridge.send_active_document_to_relay(port=self._relay_port)
        elapsed_ms = (perf_counter() - started) * 1000
        self._show_response(response, elapsed_ms)

    @Slot(object, float)
    def _show_response(self, response: Any, latency: float) -> None:
        payload = response if isinstance(response, dict) else {"status": "error"}
        self._reply_state = (
            "response",
            payload,
            float(latency),
            self._pending_kind,
        )
        self._render_reply_summary()

    def _render_reply_summary(self) -> None:
        state = self._reply_state
        if state is None:
            text = tl("No tests run yet.")
        elif state[0] == "waiting":
            action = str(state[1])
            text = (
                tl("Sending the active document...")
                if action == "route"
                else tl("Testing the local connection...")
            )
        elif state[0] == "response":
            payload = state[1] if isinstance(state[1], dict) else {}
            latency = float(state[2])
            kind = str(state[3]) if len(state) > 3 else "ping"
            text = self._describe_response(payload, latency, kind)
        else:
            text = tl("No tests run yet.")
        self._reply_summary.setText(text)

    @staticmethod
    def _describe_response(
        response: dict[str, Any], latency: float, kind: str
    ) -> str:
        status = str(response.get("status") or "ok")
        code = str(response.get("code") or "")
        if status == "ok":
            if kind == "route":
                return tl("Sent the active document through the local relay.")
            return tl("Connection works. SolidWriting answered in {ms} ms.").format(
                ms=f"{latency:.1f}"
            )
        if code == "relay_disabled":
            return tl(
                "The local relay is off. Turn on a relay session to send the "
                "document."
            )
        if code == "relay_unreachable":
            return tl(
                "Could not reach the local relay. Check that Meshranium Connect "
                "is running, then try again."
            )
        if code == "disabled":
            return tl("Meshranium Connect is off. Turn it on first.")
        if code == "unauthorized":
            return tl(
                "The local authorization token did not match. Restart Meshranium "
                "Connect and SolidWriting, then try again."
            )
        if code == "peer_not_allowed":
            return tl(
                "This source is not allowed. Check Allowed Apps or the relay "
                "session."
            )
        if code == "permission_denied":
            return tl(
                "This request was blocked by your permission settings. Allow the "
                "app under Allowed Apps."
            )
        if code == "editor_busy":
            return tl("SolidWriting is busy with another request. Try again in a moment.")
        if code == "app_error":
            message = str(response.get("message") or tl("unknown error"))
            return tl("SolidWriting could not complete the request: {message}").format(
                message=message
            )
        if code == "invalid_message":
            message = str(response.get("message") or tl("unknown error"))
            return tl("The request could not be read: {message}").format(message=message)
        message = str(response.get("message") or code or tl("unknown error"))
        return tl("The request failed: {message}").format(message=message)
