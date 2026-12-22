# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Names and a standard-library client for the local JSON automation channel."""

from __future__ import annotations

import socket
import struct
import sys
from concurrent.futures import Future
from threading import Thread
from typing import Any, BinaryIO, cast
from uuid import uuid4

from solidwriting.integrations.ipc_security import (
    default_user_endpoint,
    endpoint_token_name,
    read_token,
)
from solidwriting.integrations.meshranium.protocol import (
    MAX_FRAME_BYTES,
    PROTOCOL_VERSION,
    MeshraniumEnvelope,
    decode_frame,
    encode_frame,
)

AUTOMATION_APP = "solidwriting-automation"
AUTOMATION_ENDPOINT = default_user_endpoint("automation")


def _read(stream: BinaryIO, count: int) -> bytes:
    data = bytearray()
    while len(data) < count:
        chunk = stream.read(count - len(data))
        if not chunk:
            raise OSError("The editor closed the automation connection.")
        data.extend(chunk)
    return bytes(data)


def _exchange(stream: BinaryIO, request: bytes) -> dict[str, Any]:
    stream.write(request)
    stream.flush()
    header = _read(stream, 4)
    size = struct.unpack("<I", header)[0]
    if size <= 0 or size > MAX_FRAME_BYTES:
        raise ValueError("The editor returned an oversized automation response.")
    return decode_frame(header + _read(stream, size))[0]


def request_automation(
    action: str,
    *,
    timeout: float = 3,
    token: str | None = None,
) -> dict[str, Any]:
    """Issue one bounded, token-authenticated local request without importing the GUI stack."""
    request_token = (
        token
        if token is not None
        else read_token(endpoint_token_name("automation", AUTOMATION_ENDPOINT))
    )
    if not request_token:
        raise RuntimeError(
            "SolidWriting local automation token is unavailable. Enable automation in Settings."
        )
    envelope = MeshraniumEnvelope(
        v=PROTOCOL_VERSION,
        id=uuid4().hex,
        origin="desktop",
        app=AUTOMATION_APP,
        action=action,
        source={"type": "desktop", "app": AUTOMATION_APP},
        auth=request_token,
    )
    request = encode_frame(envelope.to_dict())
    result: Future[dict[str, Any]] = Future()

    def exchange() -> None:
        try:
            if sys.platform == "win32":
                import ctypes

                k32 = ctypes.windll.kernel32
                k32.WaitNamedPipeW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32]
                k32.WaitNamedPipeW.restype = ctypes.c_int
                k32.WaitNamedPipeW(AUTOMATION_ENDPOINT, max(1, int(timeout * 1000)))
                with open(AUTOMATION_ENDPOINT, "r+b", buffering=0) as stream:
                    response = _exchange(stream, request)
            else:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                    connection.settimeout(timeout)
                    connection.connect(AUTOMATION_ENDPOINT)
                    with connection.makefile("rwb") as stream:
                        response = _exchange(cast(BinaryIO, stream), request)
            if response.get("id") != envelope.id or response.get("v") != envelope.v:
                raise ValueError("The editor returned a mismatched automation response.")
            result.set_result(response)
        except (OSError, ValueError) as error:
            result.set_exception(error)

    Thread(target=exchange, name="solidwriting-automation-client", daemon=True).start()
    return result.result(timeout)
