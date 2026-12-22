# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Local IPC transport for live SolidWriting GUI control from MCP tools."""

from __future__ import annotations

import os
import sys
import threading
from collections.abc import Callable
from multiprocessing.connection import Client, Listener
from time import monotonic
from typing import Any

from solidwriting.integrations.ipc_security import (
    default_user_endpoint,
    endpoint_token_name,
    get_or_create_token,
    read_token,
    safe_remove_unix_socket,
    verify_token,
)

__all__ = ["LIVE_MCP_ENDPOINT", "LiveMcpPipeServer", "send_live_request"]

LIVE_MCP_ENDPOINT = default_user_endpoint("mcp")
_UMASK_LOCK = threading.Lock()


def send_live_request(
    action: str,
    params: dict[str, Any] | None = None,
    endpoint: str = LIVE_MCP_ENDPOINT,
    timeout: float = 5.0,
    token: str | None = None,
) -> dict[str, Any]:
    """Send an authenticated synchronous live command to an open SolidWriting window."""
    request_token = (
        token
        if token is not None
        else read_token(endpoint_token_name("live-mcp", endpoint))
    )
    if not request_token:
        raise RuntimeError(
            "SolidWriting live MCP token is unavailable. Enable Live MCP in Settings -> CLI & MCP."
        )
    try:
        conn = Client(endpoint)
    except OSError as exc:
        raise RuntimeError(
            "SolidWriting live GUI MCP is not running. Open SolidWriting with MCP enabled "
            "in Settings -> CLI & MCP."
        ) from exc
    try:
        conn.send({"action": action, "params": params or {}, "token": request_token})
        if not conn.poll(timeout):
            raise TimeoutError("Timed out waiting for SolidWriting GUI response.")
        resp = conn.recv()
        if not isinstance(resp, dict):
            raise RuntimeError("Invalid response from SolidWriting GUI.")
        if not resp.get("ok"):
            raise RuntimeError(str(resp.get("error") or "Live GUI command failed"))
        result = resp.get("result")
        return dict(result) if isinstance(result, dict) else {}
    except (EOFError, OSError) as exc:
        raise RuntimeError("SolidWriting live GUI connection failed.") from exc
    finally:
        conn.close()


class LiveMcpPipeServer:
    """Background IPC listener forwarding authenticated live MCP commands to a GUI handler."""

    def __init__(
        self,
        handler: Callable[[str, dict[str, Any]], dict[str, Any]],
        endpoint: str = LIVE_MCP_ENDPOINT,
        *,
        auth_token: str | None = None,
        request_timeout: float = 5.0,
        max_clients: int = 8,
    ) -> None:
        self._handler = handler
        self._custom_endpoint = endpoint != LIVE_MCP_ENDPOINT
        self._endpoint = endpoint
        self._auth_token = auth_token or get_or_create_token(
            endpoint_token_name("live-mcp", endpoint)
        )
        self._request_timeout = max(0.1, float(request_timeout))
        self._max_clients = max(1, int(max_clients))
        self._stop_ev = threading.Event()
        self._ready_ev = threading.Event()
        self._thread: threading.Thread | None = None
        self._listener: Listener | None = None
        self._active: set[Any] = set()
        self._active_lock = threading.Lock()
        self._started_ok = False
        self.last_error: str | None = None

    @property
    def endpoint(self) -> str:
        return self._endpoint

    @property
    def auth_token(self) -> str:
        return self._auth_token

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, wait_ready_s: float = 1.0) -> bool:
        if self.is_running():
            return True
        if (
            (sys.platform == "android" or os.environ.get("ANDROID_ARGUMENT"))
            and not self._custom_endpoint
        ):
            return False
        self._stop_ev.clear()
        self._ready_ev.clear()
        self._started_ok = False
        self.last_error = None
        self._thread = threading.Thread(
            target=self._serve, name="SolidWritingLiveMCP", daemon=True
        )
        self._thread.start()
        if wait_ready_s > 0:
            self._ready_ev.wait(timeout=wait_ready_s)
        return bool(self._started_ok and self.is_running())

    def stop(self) -> None:
        self._stop_ev.set()
        with self._active_lock:
            connections = list(self._active)
        for conn in connections:
            try:
                conn.close()
            except OSError:
                pass
        listener = self._listener
        if listener is not None:
            try:
                probe = Client(self._endpoint)
                probe.close()
            except (OSError, EOFError):
                pass
            try:
                listener.close()
            except OSError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=0.5)
        self._thread = None
        if sys.platform != "win32":
            try:
                safe_remove_unix_socket(self._endpoint)
            except (OSError, PermissionError):
                pass

    def _serve(self) -> None:
        if sys.platform != "win32":
            parent = os.path.dirname(self._endpoint)
            if parent:
                os.makedirs(parent, mode=0o700, exist_ok=True)
            try:
                safe_remove_unix_socket(self._endpoint)
            except (OSError, PermissionError) as exc:
                self.last_error = str(exc)
                self._ready_ev.set()
                return
        try:
            if sys.platform != "win32":
                with _UMASK_LOCK:
                    previous = os.umask(0o077)
                    try:
                        self._listener = Listener(self._endpoint)
                    finally:
                        os.umask(previous)
                try:
                    os.chmod(self._endpoint, 0o600)
                except OSError:
                    pass
            else:
                self._listener = Listener(self._endpoint)
        except OSError as exc:
            self.last_error = str(exc)
            self._listener = None
            self._ready_ev.set()
            return
        self._started_ok = True
        self._ready_ev.set()
        listener = self._listener
        if listener is None:
            return
        try:
            while not self._stop_ev.is_set():
                try:
                    conn = listener.accept()
                except (OSError, EOFError):
                    if self._stop_ev.is_set():
                        break
                    continue
                if self._stop_ev.is_set():
                    conn.close()
                    break
                with self._active_lock:
                    if len(self._active) >= self._max_clients:
                        conn.close()
                        continue
                    self._active.add(conn)
                threading.Thread(
                    target=self._handle_connection,
                    args=(conn,),
                    name="SolidWritingLiveMCPClient",
                    daemon=True,
                ).start()
        finally:
            try:
                listener.close()
            except OSError:
                pass
            self._listener = None
            if sys.platform != "win32":
                try:
                    safe_remove_unix_socket(self._endpoint)
                except (OSError, PermissionError):
                    pass

    def _handle_connection(self, conn: Any) -> None:
        deadline = monotonic() + self._request_timeout
        try:
            message: Any = None
            while not self._stop_ev.is_set():
                remaining = deadline - monotonic()
                if remaining <= 0:
                    return
                try:
                    if conn.poll(min(0.2, remaining)):
                        message = conn.recv()
                        break
                except (EOFError, OSError):
                    return
            if not isinstance(message, dict) or "action" not in message:
                return
            if not verify_token(self._auth_token, message.get("token")):
                try:
                    conn.send({"ok": False, "error": "unauthorized"})
                except OSError:
                    pass
                return
            raw_params = message.get("params")
            params = dict(raw_params) if isinstance(raw_params, dict) else {}
            try:
                res = self._handler(str(message["action"]), params)
                reply = {"ok": True, "result": res}
            except Exception as exc:  # noqa: BLE001
                reply = {"ok": False, "error": str(exc)}
            if not self._stop_ev.is_set():
                try:
                    conn.send(reply)
                except OSError:
                    pass
        except (EOFError, OSError):
            pass
        finally:
            with self._active_lock:
                self._active.discard(conn)
            try:
                conn.close()
            except OSError:
                pass
