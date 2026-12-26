# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Cross-platform Meshranium Connect IPC server (Unix domain socket + Windows Named Pipe)."""

from __future__ import annotations

import inspect
import os
import socket
import stat
import struct
import sys
import threading
from collections.abc import Callable
from time import monotonic
from typing import Any, cast

from solidwriting.integrations.ipc_security import (
    get_or_create_endpoint_token,
    safe_remove_unix_socket,
    verify_token,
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
from solidwriting.integrations.meshranium.transport import TransportIdentity

__all__ = ["MeshraniumIpcServer"]

EnvelopeHandler = Callable[[MeshraniumEnvelope], MeshraniumResponse]
TransportEnvelopeHandler = Callable[
    [MeshraniumEnvelope, TransportIdentity], MeshraniumResponse
]
Handler = EnvelopeHandler | TransportEnvelopeHandler
_UMASK_LOCK = threading.Lock()


def _handler_takes_transport(handler: Handler) -> bool:
    try:
        signature = inspect.signature(handler)
    except (TypeError, ValueError):
        return False
    positional = [
        parameter
        for parameter in signature.parameters.values()
        if parameter.kind
        in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    if any(
        parameter.kind == inspect.Parameter.VAR_POSITIONAL
        for parameter in signature.parameters.values()
    ):
        return True
    if len(positional) >= 2:
        return True
    return False


class MeshraniumIpcServer:
    """Background IPC server implementing Meshranium Protocol v1 framing."""

    def __init__(
        self,
        handler: Handler,
        *,
        endpoint: str | None = None,
        auth_token: str | None = None,
        request_timeout: float = 5.0,
        transport_identity: TransportIdentity | None = None,
        transport_source_app: str | None = None,
        transport_origin: str = "local",
        source_app: str | None = None,
    ) -> None:
        self._handler = handler
        self._handler_takes_transport = _handler_takes_transport(handler)
        chosen_source = (
            transport_source_app if transport_source_app is not None else source_app
        )
        self._transport_identity = transport_identity or TransportIdentity(
            chosen_source or "connect",
            origin=transport_origin,
            session="ipc",
        )
        self._custom_endpoint = endpoint is not None
        self._endpoint = endpoint or (
            PIPE_NAME_WINDOWS if sys.platform == "win32" else PIPE_NAME_UNIX
        )
        self._auth_token = auth_token or get_or_create_endpoint_token(
            "meshranium-server", self._endpoint
        )
        self._request_timeout = max(0.1, float(request_timeout))
        self._stop_event = threading.Event()
        self._ready_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._sock: socket.socket | None = None
        self._pipe_handle: int | None = None
        self._active_connections: set[socket.socket] = set()
        self._active_handles: set[int] = set()
        self._active_lock = threading.Lock()
        self._started_ok = False
        self.last_error: str | None = None

    @property
    def endpoint(self) -> str:
        return self._endpoint

    @property
    def auth_token(self) -> str:
        return self._auth_token

    @property
    def transport_identity(self) -> TransportIdentity:
        return self._transport_identity

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _invoke_handler(
        self, env: MeshraniumEnvelope, transport: TransportIdentity
    ) -> MeshraniumResponse:
        if self._handler_takes_transport:
            return cast(TransportEnvelopeHandler, self._handler)(env, transport)
        return cast(EnvelopeHandler, self._handler)(env)

    def handle_raw_frame(
        self,
        framed: bytes,
        *,
        transport: TransportIdentity | None = None,
        transport_identity: TransportIdentity | None = None,
        source_app: str | None = None,
        origin: str | None = None,
    ) -> bytes:
        """Process one authenticated length-prefixed request frame and return a response."""
        try:
            obj, _rest = decode_frame(framed)
            env = MeshraniumEnvelope.from_dict(obj)
            if not verify_token(self._auth_token, env.auth):
                resp = MeshraniumResponse(
                    v=env.v,
                    id=env.id,
                    status="error",
                    code="unauthorized",
                    message="Invalid or missing Meshranium IPC authentication token.",
                )
            else:
                active = transport if transport is not None else transport_identity
                if active is None and (source_app is not None or origin is not None):
                    active = TransportIdentity(
                        source_app or self._transport_identity.source_app,
                        origin=origin or self._transport_identity.origin,
                        session=self._transport_identity.session,
                    )
                if active is None:
                    active = self._transport_identity
                resp = self._invoke_handler(env, active)
        except Exception as exc:  # noqa: BLE001
            resp = MeshraniumResponse(
                id="",
                status="error",
                code="invalid_message",
                message=str(exc),
            )
        return encode_frame(resp.to_dict())

    def start(self, wait_ready_s: float = 1.0) -> bool:
        if self.running:
            return True
        if (
            (sys.platform == "android" or os.environ.get("ANDROID_ARGUMENT"))
            and not self._custom_endpoint
        ):
            # Android uses Activity Intent filters rather than desktop pipes/sockets.
            return False
        self._stop_event.clear()
        self._ready_event.clear()
        self._started_ok = False
        self.last_error = None
        use_unix = hasattr(socket, "AF_UNIX") and not self._endpoint.startswith(r"\\.\pipe")
        target = self._serve_unix if use_unix else self._serve_win32_pipe
        self._thread = threading.Thread(
            target=target, name="meshranium-ipc", daemon=True
        )
        self._thread.start()
        if wait_ready_s > 0:
            self._ready_event.wait(timeout=wait_ready_s)
            return bool(self._started_ok and self.running)
        return True

    def stop(self) -> None:
        self._stop_event.set()
        sock = self._sock
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
            self._sock = None
        with self._active_lock:
            connections = list(self._active_connections)
            handles = list(self._active_handles)
        for conn in connections:
            try:
                conn.close()
            except OSError:
                pass
        pipe_handle = self._pipe_handle
        if pipe_handle is not None:
            self._cancel_win32_handle(pipe_handle)
            self._close_win32_handle(pipe_handle)
        for handle in handles:
            self._cancel_win32_handle(handle)
        if self._thread is not None:
            self._thread.join(timeout=0.8)
            self._thread = None
        if not self._endpoint.startswith(r"\\.\pipe"):
            try:
                safe_remove_unix_socket(self._endpoint)
            except (OSError, PermissionError):
                pass

    @staticmethod
    def _cancel_win32_handle(handle: int) -> None:
        if sys.platform != "win32":
            return
        try:
            import ctypes
            from ctypes import wintypes

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CancelIoEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
            k32.CancelIoEx.restype = wintypes.BOOL
            k32.CancelIoEx(handle, None)
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def _close_win32_handle(handle: int) -> None:
        if sys.platform != "win32":
            return
        try:
            import ctypes
            from ctypes import wintypes

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CloseHandle.argtypes = [wintypes.HANDLE]
            k32.CloseHandle.restype = wintypes.BOOL
            k32.CloseHandle(handle)
        except Exception:  # noqa: BLE001
            pass

    def _serve_unix(self) -> None:
        af_unix = getattr(socket, "AF_UNIX", None)
        if af_unix is None:
            self.last_error = "Unix domain sockets are unavailable."
            self._ready_event.set()
            return
        endpoint_path = self._endpoint
        try:
            parent = os.path.dirname(endpoint_path)
            if parent:
                os.makedirs(parent, mode=0o700, exist_ok=True)
            safe_remove_unix_socket(endpoint_path)
        except (OSError, PermissionError) as exc:
            self.last_error = str(exc)
            self._ready_event.set()
            return
        sock = socket.socket(af_unix, socket.SOCK_STREAM)
        self._sock = sock
        try:
            with _UMASK_LOCK:
                previous_umask = os.umask(0o077)
                try:
                    sock.bind(endpoint_path)
                finally:
                    os.umask(previous_umask)
            if hasattr(os, "chmod"):
                try:
                    os.chmod(endpoint_path, 0o600)
                except OSError:
                    pass
            sock.listen(8)
            sock.settimeout(0.25)
            self._started_ok = True
            self._ready_event.set()
            while not self._stop_event.is_set():
                try:
                    conn, _addr = sock.accept()
                except TimeoutError:
                    continue
                except OSError:
                    break
                if self._stop_event.is_set():
                    conn.close()
                    break
                conn.settimeout(self._request_timeout)
                with self._active_lock:
                    self._active_connections.add(conn)
                threading.Thread(
                    target=self._handle_socket,
                    args=(conn,),
                    name="meshranium-ipc-client",
                    daemon=True,
                ).start()
        except OSError as exc:
            self.last_error = str(exc)
            if not self._ready_event.is_set():
                self._ready_event.set()
        finally:
            try:
                sock.close()
            except OSError:
                pass
            self._sock = None
            if self._started_ok:
                try:
                    info = os.lstat(endpoint_path)
                    if stat.S_ISSOCK(info.st_mode):
                        safe_remove_unix_socket(endpoint_path)
                except (OSError, PermissionError):
                    pass

    def _handle_socket(self, conn: socket.socket) -> None:
        try:
            hdr = _recv_exact(conn, 4)
            if hdr is None:
                return
            length = struct.unpack("<I", hdr)[0]
            if length <= 0 or length > MAX_FRAME_BYTES:
                return
            body = _recv_exact(conn, length)
            if body is None:
                return
            reply = self.handle_raw_frame(hdr + body)
            conn.sendall(reply)
        except (OSError, TimeoutError):
            pass
        finally:
            with self._active_lock:
                self._active_connections.discard(conn)
            try:
                conn.close()
            except OSError:
                pass

    def _serve_win32_pipe(self) -> None:
        if sys.platform != "win32":
            self._ready_event.set()
            return
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateNamedPipeW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
            wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
        ]
        k32.CreateNamedPipeW.restype = wintypes.HANDLE
        k32.ConnectNamedPipe.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        k32.ConnectNamedPipe.restype = wintypes.BOOL
        k32.DisconnectNamedPipe.argtypes = [wintypes.HANDLE]
        k32.DisconnectNamedPipe.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL
        k32.CancelIoEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        k32.CancelIoEx.restype = wintypes.BOOL

        pipe_access_duplex = 0x00000003
        first_pipe_instance = 0x00080000
        pipe_type_byte = 0x00000000
        pipe_wait = 0x00000000
        invalid_handle = ctypes.c_void_p(-1).value
        error_pipe_connected = 535
        first_instance = True
        security_attributes = _win_user_only_security_attributes(ctypes)
        while not self._stop_event.is_set():
            flags = pipe_access_duplex | (first_pipe_instance if first_instance else 0)
            sa_arg: Any = (
                ctypes.byref(security_attributes)
                if security_attributes is not None
                else None
            )
            handle = k32.CreateNamedPipeW(
                self._endpoint,
                flags,
                pipe_type_byte | pipe_wait,
                8,
                65536,
                65536,
                0,
                sa_arg,
            )
            if handle == invalid_handle or handle is None:
                self.last_error = f"CreateNamedPipeW failed (err={ctypes.get_last_error()})"
                if not self._ready_event.is_set():
                    self._ready_event.set()
                    break
                self._stop_event.wait(0.2)
                continue
            self._pipe_handle = int(handle)
            if not self._ready_event.is_set():
                self._started_ok = True
                self._ready_event.set()
            connected = k32.ConnectNamedPipe(handle, None)
            error = ctypes.get_last_error()
            if self._stop_event.is_set():
                self._pipe_handle = None
                break
            if not connected and error != error_pipe_connected:
                self._pipe_handle = None
                k32.CloseHandle(handle)
                continue
            self._pipe_handle = None
            first_instance = False
            with self._active_lock:
                self._active_handles.add(int(handle))
            threading.Thread(
                target=self._handle_win_pipe,
                args=(int(handle),),
                name="meshranium-ipc-pipe-client",
                daemon=True,
            ).start()
        if not self._ready_event.is_set():
            self._ready_event.set()

    def _handle_win_pipe(self, handle: int) -> None:
        if sys.platform != "win32":
            return
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.ReadFile.argtypes = [
            wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
        ]
        k32.ReadFile.restype = wintypes.BOOL
        k32.WriteFile.argtypes = [
            wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
        ]
        k32.WriteFile.restype = wintypes.BOOL
        k32.PeekNamedPipe.argtypes = [
            wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
            ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
        ]
        k32.PeekNamedPipe.restype = wintypes.BOOL
        k32.FlushFileBuffers.argtypes = [wintypes.HANDLE]
        k32.FlushFileBuffers.restype = wintypes.BOOL
        k32.DisconnectNamedPipe.argtypes = [wintypes.HANDLE]
        k32.DisconnectNamedPipe.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL
        deadline = monotonic() + self._request_timeout
        try:
            hdr = _win_read_exact(k32, handle, 4, deadline, self._stop_event)
            if hdr is None:
                return
            length = struct.unpack("<I", hdr)[0]
            if length <= 0 or length > MAX_FRAME_BYTES:
                return
            body = _win_read_exact(k32, handle, length, deadline, self._stop_event)
            if body is None:
                return
            reply = self.handle_raw_frame(hdr + body)
            if not _win_write_all(k32, handle, reply, self._stop_event):
                return
            k32.FlushFileBuffers(handle)
        finally:
            with self._active_lock:
                self._active_handles.discard(handle)
            try:
                k32.DisconnectNamedPipe(handle)
            except Exception:  # noqa: BLE001
                pass
            try:
                k32.CloseHandle(handle)
            except Exception:  # noqa: BLE001
                pass


def _current_win_user_sid(ctypes: Any) -> str | None:
    """Return the current process token's string SID (e.g. ``S-1-5-21-...``)."""
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    k32.LocalFree.argtypes = [ctypes.c_void_p]
    k32.LocalFree.restype = ctypes.c_void_p
    advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.GetTokenInformation.restype = wintypes.BOOL
    advapi32.ConvertSidToStringSidW.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.LPWSTR),
    ]
    advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL

    token_query = 0x0008
    token_user_class = 1
    token_handle = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(
        k32.GetCurrentProcess(), token_query, ctypes.byref(token_handle)
    ):
        return None
    try:
        needed = wintypes.DWORD(0)
        advapi32.GetTokenInformation(
            token_handle, token_user_class, None, 0, ctypes.byref(needed)
        )
        if needed.value <= 0:
            return None
        buf = ctypes.create_string_buffer(needed.value)
        if not advapi32.GetTokenInformation(
            token_handle, token_user_class, buf, needed.value, ctypes.byref(needed)
        ):
            return None
        # TOKEN_USER begins with PSID User.Sid pointer.
        sid_ptr = ctypes.c_void_p.from_buffer(buf).value
        if not sid_ptr:
            return None
        sid_wstr = wintypes.LPWSTR()
        if not advapi32.ConvertSidToStringSidW(sid_ptr, ctypes.byref(sid_wstr)):
            return None
        try:
            return str(sid_wstr.value) if sid_wstr.value else None
        finally:
            k32.LocalFree(ctypes.cast(sid_wstr, ctypes.c_void_p))
    finally:
        k32.CloseHandle(token_handle)


def _win_user_only_security_attributes(ctypes: Any) -> Any:
    """Create a current-user-only DACL for Windows named pipes when available."""
    try:
        from ctypes import wintypes

        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(wintypes.DWORD),
        ]
        advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.LocalFree.argtypes = [ctypes.c_void_p]
        k32.LocalFree.restype = ctypes.c_void_p

        class SecurityAttributes(ctypes.Structure):
            _fields_ = [
                ("nLength", wintypes.DWORD),
                ("lpSecurityDescriptor", ctypes.c_void_p),
                ("bInheritHandle", wintypes.BOOL),
            ]

        # Protected DACL: SYSTEM, Administrators, and the exact current user SID.
        # Note: CO (Creator Owner) only applies to inheritable container ACEs and
        # does not grant access to a non-elevated owner on a named pipe object.
        user_sid = _current_win_user_sid(ctypes)
        owner_ace = f"(A;;GA;;;{user_sid})" if user_sid else "(A;;GA;;;OW)"
        descriptor = ctypes.c_void_p()
        sddl = f"D:P(A;;GA;;;SY)(A;;GA;;;BA){owner_ace}"
        if not advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl, 1, ctypes.byref(descriptor), None
        ):
            return None
        attrs = SecurityAttributes()
        attrs.nLength = ctypes.sizeof(SecurityAttributes)
        attrs.lpSecurityDescriptor = descriptor
        attrs.bInheritHandle = False
        _KEEP_ALIVE_DESCRIPTORS.append(descriptor)
        return attrs
    except Exception:  # noqa: BLE001
        return None


_KEEP_ALIVE_DESCRIPTORS: list[Any] = []


def _win_read_exact(
    k32: Any,
    handle: int,
    count: int,
    deadline: float,
    stop_event: threading.Event,
) -> bytes | None:
    import ctypes
    from ctypes import wintypes

    chunks: list[bytes] = []
    got = 0
    while got < count:
        if stop_event.is_set() or monotonic() > deadline:
            return None
        avail = wintypes.DWORD(0)
        if not k32.PeekNamedPipe(handle, None, 0, None, ctypes.byref(avail), None):
            return None
        if avail.value <= 0:
            stop_event.wait(0.02)
            continue
        read_size = min(count - got, int(avail.value))
        buf = ctypes.create_string_buffer(read_size)
        nread = wintypes.DWORD(0)
        if not k32.ReadFile(handle, buf, read_size, ctypes.byref(nread), None):
            return None
        if nread.value == 0:
            return None
        data = buf.raw[: int(nread.value)]
        chunks.append(data)
        got += len(data)
    return b"".join(chunks)


def _win_write_all(
    k32: Any,
    handle: int,
    data: bytes,
    stop_event: threading.Event,
) -> bool:
    import ctypes
    from ctypes import wintypes

    offset = 0
    while offset < len(data):
        if stop_event.is_set():
            return False
        chunk = data[offset:]
        buf = ctypes.create_string_buffer(chunk, len(chunk))
        nwritten = wintypes.DWORD(0)
        if not k32.WriteFile(handle, buf, len(chunk), ctypes.byref(nwritten), None):
            return False
        if nwritten.value == 0:
            return False
        offset += int(nwritten.value)
    return True


def _recv_exact(conn: socket.socket, count: int) -> bytes | None:
    chunks: list[bytes] = []
    got = 0
    while got < count:
        chunk = conn.recv(count - got)
        if not chunk:
            return None
        chunks.append(chunk)
        got += len(chunk)
    return b"".join(chunks)
