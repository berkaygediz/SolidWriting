# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Opt-in, time-limited loopback-only helpers for the local Meshranium relay."""

from __future__ import annotations

import http.client
import json
import socket
import threading
from concurrent.futures import Future
from dataclasses import dataclass
from threading import Thread
from time import monotonic, perf_counter
from urllib.parse import urlsplit

__all__ = [
    "RELAY_HOST",
    "RELAY_PORT",
    "RelayProbeResult",
    "disable_relay_session",
    "enable_relay_session",
    "probe_relay",
    "relay_session_active",
    "relay_session_remaining_s",
    "require_relay_session",
    "summarize_at_loopback",
]

RELAY_HOST = "127.0.0.1"
RELAY_PORT = 47619
MAX_RELAY_SESSION_SECONDS = 3600.0
_SESSION_LOCK = threading.Lock()
_SESSION_EXPIRES_AT: float | None = None


@dataclass(frozen=True, slots=True)
class RelayProbeResult:
    connected: bool
    latency_ms: float
    error: str | None = None


def enable_relay_session(*, consent: bool, duration_s: float = 300.0) -> float:
    """Enable relay use for a bounded time after explicit user consent."""
    if consent is not True:
        raise ValueError("Meshranium relay requires explicit user consent.")
    try:
        duration = float(duration_s)
    except (TypeError, ValueError) as exc:
        raise ValueError("Relay session duration must be numeric.") from exc
    if duration <= 0:
        raise ValueError("Relay session duration must be positive.")
    bounded = min(duration, MAX_RELAY_SESSION_SECONDS)
    global _SESSION_EXPIRES_AT
    with _SESSION_LOCK:
        _SESSION_EXPIRES_AT = monotonic() + bounded
    return bounded


def disable_relay_session() -> None:
    """Turn the relay off immediately and invalidate the current session."""
    global _SESSION_EXPIRES_AT
    with _SESSION_LOCK:
        _SESSION_EXPIRES_AT = None


def relay_session_remaining_s() -> float:
    """Return seconds left in the active consent session, or 0.0 when off/expired."""
    global _SESSION_EXPIRES_AT
    with _SESSION_LOCK:
        if _SESSION_EXPIRES_AT is None:
            return 0.0
        remaining = _SESSION_EXPIRES_AT - monotonic()
        if remaining <= 0:
            _SESSION_EXPIRES_AT = None
            return 0.0
        return remaining


def relay_session_active() -> bool:
    """Return True only while a consented, unexpired relay session exists."""
    return relay_session_remaining_s() > 0.0


def require_relay_session() -> None:
    """Raise when no active consented relay session exists."""
    if not relay_session_active():
        raise PermissionError(
            "Meshranium relay is disabled by default; enable a time-limited session with consent."
        )


def probe_relay(*, port: int = RELAY_PORT, timeout: float = 1.0) -> Future[RelayProbeResult]:
    """Return immediately and report when the loopback TCP connection finishes."""
    result: Future[RelayProbeResult] = Future()
    if not relay_session_active():
        result.set_result(RelayProbeResult(False, 0.0, "Relay opt-in is off"))
        return result

    def connect() -> None:
        if not result.set_running_or_notify_cancel():
            return
        started = perf_counter()
        try:
            with socket.create_connection((RELAY_HOST, port), timeout):
                result.set_result(RelayProbeResult(True, (perf_counter() - started) * 1000))
        except OSError as error:
            elapsed_ms = (perf_counter() - started) * 1000
            result.set_result(RelayProbeResult(False, elapsed_ms, str(error)))
        except (ValueError, OverflowError) as error:
            result.set_exception(error)

    Thread(target=connect, name="meshranium-relay-probe", daemon=True).start()
    return result


def summarize_at_loopback(endpoint: str, document: str) -> Future[str]:
    """Send a summary request to a configured 127.0.0.1 HTTP service."""
    require_relay_session()
    url = urlsplit(endpoint)
    if (
        url.scheme != "http"
        or url.hostname != RELAY_HOST
        or url.username
        or url.password
        or url.fragment
    ):
        raise PermissionError("Use an HTTP URL on 127.0.0.1 for local summarization.")
    address = url.hostname
    port = url.port or 80
    path = url.path or "/"
    if url.query:
        path += "?" + url.query
    body = json.dumps({"text": document}, ensure_ascii=False).encode("utf-8")
    if len(body) > 8 * 1024 * 1024:
        raise ValueError("The document exceeds the local summary request limit.")
    result: Future[str] = Future()

    def post() -> None:
        connection = http.client.HTTPConnection(address, port, timeout=8)
        try:
            connection.request("POST", path, body, {"Content-Type": "application/json"})
            response = connection.getresponse()
            if response.status != 200:
                raise OSError(f"Local summary service returned HTTP {response.status}.")
            maximum = 1024 * 1024
            received = response.read(maximum + 1)
            if len(received) > maximum:
                raise ValueError("The local summary exceeded the response limit.")
            decoded = json.loads(received)
            summary = decoded.get("summary") if isinstance(decoded, dict) else None
            if not isinstance(summary, str):
                raise ValueError("The local service did not return a summary string.")
            result.set_result(summary)
        except (OSError, ValueError) as error:
            result.set_exception(error)
        except http.client.HTTPException as error:
            result.set_exception(OSError(str(error)))
        finally:
            connection.close()

    Thread(target=post, name="meshranium-summary", daemon=True).start()
    return result
