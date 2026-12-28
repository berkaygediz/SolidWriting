# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Pure-Python outgoing client for Meshranium Connect IPC pipes and local HTTP relay."""

from __future__ import annotations

import base64
import http.client
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from time import monotonic
from typing import Any, cast
from uuid import uuid4

from solidwriting.integrations.ipc_security import (
    endpoint_token_name,
    get_or_create_token,
    runtime_directory,
)
from solidwriting.integrations.meshranium.protocol import (
    MAX_FRAME_BYTES,
    PIPE_NAME_UNIX,
    PIPE_NAME_WINDOWS,
    PROTOCOL_VERSION,
    MeshraniumEnvelope,
    MeshraniumResponse,
    decode_frame,
    encode_frame,
)
from solidwriting.integrations.meshranium.relay import (
    RELAY_HOST,
    RELAY_PORT,
    require_relay_session,
)

__all__ = [
    "build_outgoing_envelope",
    "default_connect_endpoint",
    "find_solidsheets_command",
    "send_edit_embedded_chart",
    "send_edit_embedded_chart_or_launch",
    "send_envelope_sync",
    "send_to_relay_http",
]


def default_connect_endpoint(app: str = "connect") -> str:
    """Return the platform OS IPC endpoint for Meshranium Connect or a peer app."""
    normalized = app.strip().lower() or "connect"
    if sys.platform == "win32":
        if normalized == "solidwriting":
            return PIPE_NAME_WINDOWS
        return rf"\\.\pipe\meshranium.{normalized}"
    if normalized == "solidwriting":
        return PIPE_NAME_UNIX
    return str(runtime_directory(create=False) / f"meshranium.{normalized}.sock")


def build_outgoing_envelope(
    target_app: str,
    action: str,
    payload: dict[str, Any] | None = None,
    *,
    origin: str = "desktop",
    source_app: str = "solidwriting",
) -> MeshraniumEnvelope:
    """Construct a compliant Meshranium v1 outgoing request originating from SolidWriting."""
    return MeshraniumEnvelope(
        v=PROTOCOL_VERSION,
        id=uuid4().hex,
        origin=origin,
        app=target_app.strip().lower(),
        action=action.strip(),
        payload=dict(payload or {}),
        source={"type": "desktop", "app": source_app, "name": "SolidWriting"},
    )


def send_envelope_sync(
    envelope: MeshraniumEnvelope,
    *,
    endpoint: str | None = None,
    timeout: float = 5.0,
    auth_token: str | None = None,
) -> MeshraniumResponse:
    """Send one framed v1 request to an OS pipe/Unix socket and wait for the response."""
    target = endpoint or default_connect_endpoint(envelope.app)
    token = auth_token if auth_token is not None else get_or_create_token(
        endpoint_token_name("meshranium-server", target)
    )
    outgoing = replace(envelope, auth=token)
    framed = encode_frame(outgoing.to_dict())

    if target.startswith(r"\\.\pipe"):
        if sys.platform != "win32":
            raise OSError("Windows named pipes are only supported on win32.")
        raw_reply = _roundtrip_win32_pipe(target, framed, timeout=timeout)
    else:
        raw_reply = _roundtrip_unix_socket(target, framed, timeout=timeout)

    obj, _rest = decode_frame(raw_reply)
    reply_v = int(obj.get("v", PROTOCOL_VERSION))
    reply_id = str(obj.get("id", ""))
    if reply_id != outgoing.id or reply_v != outgoing.v:
        raise ValueError("The Meshranium peer returned a mismatched response id or version.")
    raw_data = obj.get("data")
    return MeshraniumResponse(
        v=reply_v,
        id=reply_id,
        status=str(obj.get("status", "error")),
        data=raw_data if isinstance(raw_data, dict) else {},
        code=obj.get("code") if isinstance(obj.get("code"), str) else None,
        message=obj.get("message") if isinstance(obj.get("message"), str) else None,
    )


def send_edit_embedded_chart(
    block_id: str,
    xlsx_bytes: bytes,
    *,
    title: str = "Chart Data",
    endpoint: str | None = None,
    timeout: float = 5.0,
    auth_token: str | None = None,
) -> MeshraniumResponse:
    """Ask a running SolidSheets instance to open an embedded chart workbook live."""
    envelope = build_outgoing_envelope(
        "solidsheets",
        "edit_embedded_chart",
        {
            "block_id": block_id,
            "title": title,
            "xlsx_base64": base64.b64encode(xlsx_bytes).decode("ascii"),
            "callback_app": "solidwriting",
            "callback_action": "apply_embedded_chart_update",
        },
    )
    return send_envelope_sync(
        envelope,
        endpoint=endpoint,
        timeout=timeout,
        auth_token=auth_token,
    )


def find_solidsheets_command() -> list[str] | None:
    """Locate a desktop SolidSheets executable or local checkout launcher, if installed."""
    if (
        sys.platform == "emscripten"
        or os.environ.get("ANDROID_ROOT")
        or os.environ.get("PYSIDE_ANDROID_BUNDLE_DIR")
    ):
        return None
    override = os.environ.get("SOLIDSHEETS_EXECUTABLE", "").strip()
    if override and Path(override).is_file():
        return [override]
    on_path = shutil.which("solidsheets")
    if on_path:
        return [on_path]
    # Check sibling repo checkout next to the SolidWriting workspace
    repo_root = Path(__file__).resolve().parents[3]
    for candidate_dir in (repo_root.parent / "SolidSheets", repo_root.parent / "solidsheets"):
        if sys.platform == "win32":
            py = candidate_dir / ".venv" / "Scripts" / "python.exe"
        else:
            py = candidate_dir / ".venv" / "bin" / "python"
        if py.is_file() and (candidate_dir / "src" / "solidsheets").is_dir():
            return [str(py), "-m", "solidsheets"]
    return None


def send_edit_embedded_chart_or_launch(
    block_id: str,
    xlsx_bytes: bytes,
    *,
    title: str = "Chart Data",
    endpoint: str | None = None,
    timeout: float = 5.0,
    launch_wait_seconds: float = 3.0,
    auth_token: str | None = None,
) -> MeshraniumResponse | None:
    """Send an embedded chart to SolidSheets, auto-launching SolidSheets if not yet running."""
    try:
        return send_edit_embedded_chart(
            block_id=block_id,
            xlsx_bytes=xlsx_bytes,
            title=title,
            endpoint=endpoint,
            timeout=timeout,
            auth_token=auth_token,
        )
    except OSError:
        pass

    cmd = find_solidsheets_command()
    if not cmd:
        return None
    try:
        popen_kwargs: dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
        if sys.platform == "win32":
            popen_kwargs["creationflags"] = (
                getattr(subprocess, "DETACHED_PROCESS", 0)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            )
        else:
            popen_kwargs["start_new_session"] = True
        subprocess.Popen(cmd, **popen_kwargs)
    except OSError:
        return None

    deadline = monotonic() + max(0.3, float(launch_wait_seconds))
    while monotonic() < deadline:
        time.sleep(0.15)
        try:
            return send_edit_embedded_chart(
                block_id=block_id,
                xlsx_bytes=xlsx_bytes,
                title=title,
                endpoint=endpoint,
                timeout=min(1.0, timeout),
                auth_token=auth_token,
            )
        except OSError:
            continue
    return None


def send_to_relay_http(
    envelope_or_dict: MeshraniumEnvelope | dict[str, Any],
    *,
    host: str = RELAY_HOST,
    port: int = RELAY_PORT,
    path: str = "/route",
    token: str | None = None,
    timeout: float = 5.0,
) -> dict[str, Any]:
    """POST an envelope to the opted-in local Meshranium Connect HTTP relay."""
    require_relay_session()
    if host != RELAY_HOST:
        raise PermissionError("The Meshranium relay only accepts explicit 127.0.0.1 connections.")
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError("Relay port must be between 1 and 65535.")
    if not path.startswith("/") or "\r" in path or "\n" in path:
        raise ValueError("Relay request path is invalid.")
    body_dict = (
        envelope_or_dict.to_dict()
        if isinstance(envelope_or_dict, MeshraniumEnvelope)
        else dict(envelope_or_dict)
    )
    body = json.dumps(body_dict, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(body) > MAX_FRAME_BYTES:
        raise ValueError(f"Relay payload exceeds limit ({len(body)} > {MAX_FRAME_BYTES})")

    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request("POST", path, body, headers)
        resp = conn.getresponse()
        raw = resp.read(MAX_FRAME_BYTES + 1)
        if len(raw) > MAX_FRAME_BYTES:
            raise ValueError("Relay HTTP response exceeds size limit")
        decoded = json.loads(raw.decode("utf-8")) if raw else {}
        if not isinstance(decoded, dict):
            return {"status": "ok" if resp.status < 400 else "error", "http_status": resp.status}
        decoded.setdefault("http_status", resp.status)
        if resp.status >= 400 and decoded.get("status") != "error":
            decoded["status"] = "error"
        return decoded
    finally:
        conn.close()


def _roundtrip_unix_socket(endpoint: str, framed: bytes, *, timeout: float) -> bytes:
    af_unix = getattr(socket, "AF_UNIX", None)
    if af_unix is None:
        raise OSError("Unix domain sockets are unavailable on this platform.")
    with socket.socket(af_unix, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        sock.connect(endpoint)
        sock.sendall(framed)
        hdr = _recv_exact(sock, 4)
        length = struct.unpack_from("<I", hdr, 0)[0]
        if length <= 0 or length > MAX_FRAME_BYTES:
            raise ValueError(f"Reply exceeds maximum frame limit: {length}")
        body = _recv_exact(sock, length)
        return hdr + body


def _recv_exact(sock: socket.socket, count: int) -> bytes:
    chunks: list[bytes] = []
    got = 0
    while got < count:
        chunk = sock.recv(count - got)
        if not chunk:
            raise EOFError("Peer closed IPC connection before sending complete frame")
        chunks.append(chunk)
        got += len(chunk)
    return b"".join(chunks)


def _roundtrip_win32_pipe(endpoint: str, framed: bytes, *, timeout: float) -> bytes:
    import ctypes
    from ctypes import wintypes

    def _last_error() -> int:
        return int(getattr(ctypes, "get_last_error", lambda: 0)())

    win_dll = cast(Any, ctypes).WinDLL
    k32 = win_dll("kernel32", use_last_error=True)
    k32.WaitNamedPipeW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD]
    k32.WaitNamedPipeW.restype = wintypes.BOOL
    k32.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ]
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.WriteFile.argtypes = [
        wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
    ]
    k32.WriteFile.restype = wintypes.BOOL
    k32.ReadFile.argtypes = [
        wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
    ]
    k32.ReadFile.restype = wintypes.BOOL
    k32.PeekNamedPipe.argtypes = [
        wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
        ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
    ]
    k32.PeekNamedPipe.restype = wintypes.BOOL
    k32.FlushFileBuffers.argtypes = [wintypes.HANDLE]
    k32.FlushFileBuffers.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL

    timeout_ms = max(100, int(timeout * 1000))
    generic_rw = 0x80000000 | 0x40000000
    open_existing = 3
    invalid_handle = ctypes.c_void_p(-1).value

    k32.WaitNamedPipeW(endpoint, timeout_ms)
    handle = k32.CreateFileW(endpoint, generic_rw, 0, None, open_existing, 0, None)
    if handle == invalid_handle or handle is None:
        raise OSError(
            f"Could not connect to named pipe {endpoint!r} (err={_last_error()})"
        )
    deadline = monotonic() + max(0.1, timeout)
    try:
        offset = 0
        while offset < len(framed):
            chunk = framed[offset:]
            buf = ctypes.create_string_buffer(chunk, len(chunk))
            written = wintypes.DWORD(0)
            if not k32.WriteFile(handle, buf, len(chunk), ctypes.byref(written), None):
                raise OSError(f"WriteFile failed on {endpoint!r} (err={_last_error()})")
            if written.value == 0:
                raise OSError(f"WriteFile wrote zero bytes on {endpoint!r}")
            offset += int(written.value)
        k32.FlushFileBuffers(handle)
        hdr = _win_read_exact_client(k32, handle, 4, deadline)
        length = struct.unpack_from("<I", hdr, 0)[0]
        if length <= 0 or length > MAX_FRAME_BYTES:
            raise ValueError(f"Reply exceeds maximum frame limit: {length}")
        body = _win_read_exact_client(k32, handle, length, deadline)
        return hdr + body
    finally:
        k32.CloseHandle(handle)


def _win_read_exact_client(k32: Any, handle: int, count: int, deadline: float) -> bytes:
    import ctypes
    from ctypes import wintypes

    chunks: list[bytes] = []
    got = 0
    while got < count:
        if monotonic() > deadline:
            raise TimeoutError("Timed out waiting for named pipe reply.")
        avail = wintypes.DWORD(0)
        if not k32.PeekNamedPipe(handle, None, 0, None, ctypes.byref(avail), None):
            raise EOFError("Named pipe disconnected before sending complete frame")
        if avail.value <= 0:
            continue
        read_size = min(count - got, int(avail.value))
        buf = ctypes.create_string_buffer(read_size)
        nread = wintypes.DWORD(0)
        if not k32.ReadFile(handle, buf, read_size, ctypes.byref(nread), None):
            raise EOFError("Named pipe read failed before sending complete frame")
        if nread.value == 0:
            raise EOFError("Named pipe closed before sending complete frame")
        data = buf.raw[: int(nread.value)]
        chunks.append(data)
        got += len(data)
    return b"".join(chunks)
