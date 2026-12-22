# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Opt-in runtime diagnostics for the editor shell and the layout engine.

The module is inert unless ``SW_DIAG`` is set: every public method returns immediately, so a
normal run pays only a handful of Python calls. When it is enabled, events go to a JSON Lines
file plus a plain-text stack file. The watchdog is deliberately independent of Qt: it can
report a stalled main thread even when the event loop itself is blocked.
"""

from __future__ import annotations

import atexit
import contextlib
import ctypes
import faulthandler
import gc
import json
import os
import sys
import tempfile
import threading
import time
import traceback
import tracemalloc
from collections.abc import Iterator
from pathlib import Path
from typing import Any

_FALSE_VALUES = {"", "0", "false", "no", "off", "none"}


def _env_truthy(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() not in _FALSE_VALUES


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError:
        return default


if sys.platform == "win32":

    class _ProcessMemoryCountersEx(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_ulong),
            ("PageFaultCount", ctypes.c_ulong),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
            ("PrivateUsage", ctypes.c_size_t),
        ]

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    _memory_info: Any = getattr(_kernel32, "K32GetProcessMemoryInfo", None)
    if _memory_info is None:
        _memory_info = ctypes.WinDLL("psapi", use_last_error=True).GetProcessMemoryInfo
    _memory_info.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(_ProcessMemoryCountersEx),
        ctypes.c_ulong,
    ]
    _memory_info.restype = ctypes.c_int
    _process_handle = _kernel32.GetCurrentProcess()

    def _process_memory_mb() -> tuple[float | None, float | None]:
        counters = _ProcessMemoryCountersEx()
        counters.cb = ctypes.sizeof(counters)
        if not _memory_info(
            _process_handle, ctypes.byref(counters), counters.cb
        ):
            return None, None
        return (
            counters.WorkingSetSize / (1024.0 * 1024.0),
            counters.PrivateUsage / (1024.0 * 1024.0),
        )

else:

    def _process_memory_mb() -> tuple[float | None, float | None]:
        try:
            import resource
        except ImportError:
            return None, None
        usage = resource.getrusage(resource.RUSAGE_SELF)
        rss = float(usage.ru_maxrss)
        if sys.platform == "darwin":
            rss /= 1024.0
        return rss / 1024.0, None


class Diagnostics:
    """One process-wide JSONL recorder; ``diag`` is the singleton below."""

    def __init__(
        self,
        path: str | os.PathLike[str] | None = None,
        *,
        enabled: bool | None = None,
        watchdog: bool = True,
        stack_timeout_s: float | None = None,
    ) -> None:
        self.enabled = _env_truthy("SW_DIAG") if enabled is None else bool(enabled)
        self._t0 = time.monotonic()
        self._started_wall = time.time()
        self._pid = os.getpid()
        self._main_ident = threading.main_thread().ident
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._watchdog_thread: threading.Thread | None = None
        self._stream: Any = None
        self._stack_stream: Any = None
        self._crash_stream: Any = None
        self._path: Path | None = None
        self._stack_path: Path | None = None
        self._ff_owned = False
        self._stack_dump_armed = False
        self._traced = False

        self._pass_id = 0
        self._tick_id = 0
        self._pass_active = False
        self._tick_active = False
        self._pass_started = 0.0
        self._tick_started = 0.0
        self._last_tick_at = 0.0
        self._last_tick_end = 0.0
        self._phase = "idle"
        self._phase_started = 0.0
        self._pass_kind = ""
        self._pass_blocks = 0
        self._max_tick_s = 0.0
        self._max_gap_s = 0.0
        self._peak_ws_mb = 0.0
        self._peak_private_mb = 0.0
        self._pass_peak_ws_mb = 0.0
        self._pass_peak_private_mb = 0.0
        self._stall_since = 0.0
        self._stall_logged = 0.0
        self._progress_key: tuple[int, int, int] | None = None
        self._progress_pages = 0
        self._counts: dict[str, float | int] = {}

        self._slow_tick_s = max(
            0.0, _env_float("SW_DIAG_SLOW_TICK_MS", 100.0) / 1000.0
        )
        self._stall_after_s = max(
            0.5, _env_float("SW_DIAG_STALL_SECONDS", 2.0)
        )
        self._stall_repeat_s = max(1.0, self._stall_after_s * 5.0)
        if stack_timeout_s is None:
            stack_timeout_s = _env_float("SW_DIAG_STACK_SECONDS", 30.0)

        if not self.enabled:
            return

        if path is None:
            configured = os.environ.get("SW_DIAG_FILE", "").strip()
            if configured:
                path = configured
            else:
                stamp = time.strftime("%Y%m%d-%H%M%S")
                path = os.path.join(
                    tempfile.gettempdir(),
                    f"solidwriting-diag-{self._pid}-{stamp}.log",
                )
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._stream = self._path.open("a", encoding="utf-8", buffering=1)
        self._stack_path = self._path.with_suffix(self._path.suffix + ".stack")
        self._crash_path = self._path.with_suffix(self._path.suffix + ".crash")
        self._stack_stream = self._stack_path.open(
            "a", encoding="utf-8", buffering=1
        )
        self._crash_stream = self._crash_path.open(
            "a", encoding="utf-8", buffering=1
        )
        self._install_faulthandler()
        if stack_timeout_s > 0:
            self._stack_timeout_s = stack_timeout_s
        else:
            self._stack_timeout_s = 0.0
        if _env_truthy("SW_DIAG_TRACE"):
            tracemalloc.start(10)
            self._traced = True
        if watchdog:
            self._watchdog_thread = threading.Thread(
                target=self._watchdog_loop,
                name="solidwriting-diag",
                daemon=True,
            )
            self._watchdog_thread.start()
        atexit.register(self.close)
        print(f"solidwriting diagnostics: {self._path}", file=sys.stderr)

    # -- lifecycle ---------------------------------------------------------

    def begin_pass(self, doc: Any, kind: str = "layout") -> int:
        if not self.enabled:
            return 0
        now = time.monotonic()
        with self._lock:
            self._pass_id += 1
            pass_id = self._pass_id
            self._pass_active = True
            self._pass_started = now
            self._pass_kind = kind
            blocks = getattr(doc, "blocks", ())
            self._pass_blocks = len(blocks) if blocks is not None else 0
            # The first progressive tick begins BEFORE the generator enters
            # layout_progressive(), so begin_pass must not erase an in-flight
            # tick: doing that hid the first slice from the slow-tick log and
            # made the watchdog report its 2s stack as a "gap".
            if not self._tick_active:
                self._last_tick_at = now
                self._last_tick_end = now
            self._phase = "start"
            self._phase_started = now
            self._max_tick_s = 0.0
            self._max_gap_s = 0.0
            self._pass_peak_ws_mb = 0.0
            self._pass_peak_private_mb = 0.0
            self._stall_since = 0.0
            self._stall_logged = 0.0
            self._progress_key = None
            self._progress_pages = 0
            self._counts["passes"] = int(self._counts.get("passes", 0)) + 1
        self._start_stack_dump()
        self.record("pass_begin", pass_kind=kind, blocks=self._pass_blocks)
        return pass_id

    def end_pass(self, outcome: str = "complete", **fields: Any) -> None:
        if not self.enabled:
            return
        now = time.monotonic()
        with self._lock:
            if not self._pass_active:
                return
            duration = now - self._pass_started
            self._pass_active = False
            self._tick_active = False
            self._phase = "idle"
            self._counts[f"pass_{outcome}"] = (
                int(self._counts.get(f"pass_{outcome}", 0)) + 1
            )
            max_tick_s = self._max_tick_s
            max_gap_s = self._max_gap_s
            pass_peak_ws = self._pass_peak_ws_mb
            pass_peak_private = self._pass_peak_private_mb
        self._stop_stack_dump()
        self.record(
            "pass_end",
            outcome=outcome,
            pass_kind=self._pass_kind,
            blocks=self._pass_blocks,
            duration=round(duration, 4),
            max_tick_s=round(max_tick_s, 4),
            max_gap_s=round(max_gap_s, 4),
            peak_ws_mb=round(pass_peak_ws, 1),
            peak_private_mb=round(pass_peak_private, 1),
            **fields,
        )

    # -- slice heartbeat ---------------------------------------------------

    def begin_tick(self, pass_id: int | None = None, **fields: Any) -> int:
        if not self.enabled:
            return 0
        now = time.monotonic()
        slow_gap = 0.0
        previous_tick = 0
        with self._lock:
            if self._pass_active and self._last_tick_end > 0.0:
                gap = now - self._last_tick_end
                if gap > self._max_gap_s:
                    self._max_gap_s = gap
                if gap >= 1.0:
                    slow_gap = gap
                    previous_tick = self._tick_id
                    self._counts["gaps"] = int(self._counts.get("gaps", 0)) + 1
            self._tick_id += 1
            tick_id = self._tick_id
            self._tick_active = True
            self._tick_started = now
            self._last_tick_at = now
            self._counts["ticks"] = int(self._counts.get("ticks", 0)) + 1
        if slow_gap:
            self.record(
                "tick_gap",
                gap=round(slow_gap, 4),
                previous_tick=previous_tick,
                pass_id=pass_id,
                **fields,
            )
        return tick_id

    def end_tick(self, tick_id: int = 0, outcome: str = "ok", **fields: Any) -> None:
        if not self.enabled:
            return
        now = time.monotonic()
        with self._lock:
            if not self._tick_active:
                return
            duration = now - self._tick_started
            self._tick_active = False
            self._last_tick_end = now
            if duration > self._max_tick_s:
                self._max_tick_s = duration
            self._counts["tick_time_s"] = float(
                self._counts.get("tick_time_s", 0.0)
            ) + duration
            pass_active = self._pass_active
        if pass_active and (
            duration >= self._slow_tick_s or outcome != "ok"
        ):
            self.record(
                "tick",
                duration=round(duration, 4),
                outcome=outcome,
                **fields,
            )

    def rearm(self, delay: float, **fields: Any) -> None:
        if not self.enabled:
            return
        self._counts["rearms"] = int(self._counts.get("rearms", 0)) + 1
        if delay >= 0.1:
            self.record("rearm", delay=round(delay, 4), **fields)

    # -- phases and progress ----------------------------------------------

    def phase(self, name: str, **fields: Any) -> None:
        if not self.enabled:
            return
        now = time.monotonic()
        with self._lock:
            previous = self._phase
            duration = now - self._phase_started
            if duration > 0:
                key = f"phase:{previous}"
                self._counts[key] = float(self._counts.get(key, 0.0)) + duration
            self._phase = name
            self._phase_started = now
        self.record(
            "phase",
            name=name,
            previous=previous,
            duration=round(duration, 4),
            **fields,
        )

    def progress(
        self,
        done: int,
        total: int,
        pages: int = 0,
        **fields: Any,
    ) -> None:
        if not self.enabled:
            return
        total = max(1, int(total or 0))
        done = max(0, min(int(done or 0), total))
        pages = int(pages or 0)
        pct = int(done * 100 / total)
        bucket = pct // 10
        with self._lock:
            key = (total, bucket, done >= total)
            pages_changed = abs(pages - self._progress_pages) >= 5000
            if key == self._progress_key and not pages_changed:
                return
            self._progress_key = key
            self._progress_pages = pages
            self._counts["progress_events"] = int(
                self._counts.get("progress_events", 0)
            ) + 1
        self.record(
            "progress",
            done=done,
            total=total,
            pct=pct,
            pages=pages,
            **fields,
        )

    # -- generic events ----------------------------------------------------

    def mark(self, kind: str, **fields: Any) -> None:
        if not self.enabled:
            return
        self.record(kind, **fields)

    def sample(self, label: str, **fields: Any) -> None:
        if not self.enabled:
            return
        self.record("sample", label=label, **fields)

    def exception(
        self,
        kind: str,
        exc: BaseException,
        *,
        tb: Any = None,
        **fields: Any,
    ) -> None:
        if not self.enabled:
            return
        if tb is not None:
            stack = "".join(
                traceback.format_exception(type(exc), exc, tb)
            )[-6000:]
        else:
            stack = traceback.format_exc()[-6000:]
        self.record(
            "exception",
            label=kind,
            exception=type(exc).__name__,
            message=str(exc)[:1000],
            stack=stack,
            **fields,
        )

    @contextlib.contextmanager
    def timed(
        self, kind: str, slow_ms: float = 100.0, **fields: Any
    ) -> Iterator[None]:
        if not self.enabled:
            yield
            return
        started = time.perf_counter()
        try:
            yield
        except BaseException as exc:
            self.record(
                "exception",
                label=kind,
                exception=type(exc).__name__,
                message=str(exc)[:1000],
                duration=round(time.perf_counter() - started, 4),
                **fields,
            )
            raise
        duration = time.perf_counter() - started
        if duration * 1000.0 >= slow_ms:
            self.record(
                "span",
                label=kind,
                duration=round(duration, 4),
                **fields,
            )

    def snapshot(self, label: str, limit: int = 15) -> None:
        if not self.enabled or not self._traced:
            return
        snapshot = tracemalloc.take_snapshot()
        stats = snapshot.statistics("lineno")[:limit]
        top = [
            {
                "size_kb": round(stat.size / 1024.0, 1),
                "count": stat.count,
                "where": " | ".join(stat.traceback.format()[-2:]),
            }
            for stat in stats
        ]
        self.record("trace", label=label, top=top)

    # -- output ------------------------------------------------------------

    def record(self, kind: str, **fields: Any) -> None:
        if not self.enabled:
            return
        stream = self._stream
        if stream is None or stream.closed:
            return
        ws_mb, private_mb = _process_memory_mb()
        with self._lock:
            if ws_mb is not None and ws_mb > self._peak_ws_mb:
                self._peak_ws_mb = ws_mb
            if private_mb is not None and private_mb > self._peak_private_mb:
                self._peak_private_mb = private_mb
            if ws_mb is not None and ws_mb > self._pass_peak_ws_mb:
                self._pass_peak_ws_mb = ws_mb
            if private_mb is not None and private_mb > self._pass_peak_private_mb:
                self._pass_peak_private_mb = private_mb
            event: dict[str, Any] = {
                "t": round(time.monotonic() - self._t0, 6),
                "wall": round(time.time(), 3),
                "pid": self._pid,
                "kind": kind,
                "pass": self._pass_id,
                "tick": self._tick_id,
                "phase": self._phase,
                "ws_mb": None if ws_mb is None else round(ws_mb, 1),
                "private_mb": None
                if private_mb is None
                else round(private_mb, 1),
                "cpu_s": round(time.process_time(), 3),
                "gc": list(gc.get_count()),
            }
            event.update(fields)
            try:
                line = json.dumps(event, ensure_ascii=False, default=str)
            except (TypeError, ValueError):
                line = json.dumps(
                    {"kind": kind, "t": event["t"], "error": "json_failed"},
                    ensure_ascii=False,
                )
            try:
                stream.write(line + "\n")
            except (OSError, ValueError):
                pass

    def summary(self) -> None:
        if not self.enabled:
            return
        with self._lock:
            counts = dict(self._counts)
            max_tick = self._max_tick_s
            max_gap = self._max_gap_s
            peak_ws = self._peak_ws_mb
            peak_private = self._peak_private_mb
        ws_mb, private_mb = _process_memory_mb()
        self.record(
            "summary",
            wall_s=round(time.monotonic() - self._t0, 3),
            passes=counts.get("passes", 0),
            ticks=counts.get("ticks", 0),
            rearms=counts.get("rearms", 0),
            max_tick_s=round(max_tick, 4),
            max_gap_s=round(max_gap, 4),
            peak_ws_mb=round(peak_ws, 1),
            peak_private_mb=round(peak_private, 1),
            final_ws_mb=None if ws_mb is None else round(ws_mb, 1),
            final_private_mb=None
            if private_mb is None
            else round(private_mb, 1),
            counts={key: round(value, 3) for key, value in counts.items()},
        )

    def close(self) -> None:
        if not self.enabled:
            return
        if self._pass_active:
            self.end_pass("process_exit")
        self.summary()
        with self._lock:
            self.enabled = False
            self._stop.set()
            streams = (self._stream, self._stack_stream, self._crash_stream)
            for stream in streams:
                if stream is not None and not stream.closed:
                    try:
                        stream.flush()
                        stream.close()
                    except (OSError, ValueError):
                        pass
        thread = self._watchdog_thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.0)
        if self._stack_dump_armed:
            faulthandler.cancel_dump_traceback_later()
            self._stack_dump_armed = False
        if self._ff_owned:
            faulthandler.disable()
            self._ff_owned = False
        if self._traced:
            tracemalloc.stop()
            self._traced = False
        try:
            atexit.unregister(self.close)
        except Exception:
            pass

    # -- watchdog ----------------------------------------------------------

    def _watchdog_loop(self) -> None:
        while not self._stop.wait(0.5):
            if not self.enabled:
                continue
            now = time.monotonic()
            with self._lock:
                active = self._pass_active
                tick_active = self._tick_active
                last_tick = self._last_tick_at
                tick_started = self._tick_started
                stall_since = self._stall_since
                last_log = self._stall_logged
            if not active:
                continue
            if tick_active:
                silent_for = now - tick_started
                reason = "tick"
            else:
                silent_for = now - last_tick
                reason = "gap"
            if silent_for < self._stall_after_s:
                if stall_since > 0.0:
                    with self._lock:
                        self._stall_since = 0.0
                        self._stall_logged = 0.0
                    self.record(
                        "stall_end",
                        duration=round(now - stall_since, 4),
                        reason=reason,
                    )
                continue
            if stall_since <= 0.0:
                with self._lock:
                    self._stall_since = now
                    self._stall_logged = now
                self._log_stall("stall_begin", silent_for, reason, tick_active)
            elif now - last_log >= self._stall_repeat_s:
                with self._lock:
                    self._stall_logged = now
                self._log_stall("stall_still", silent_for, reason, tick_active)

    def _log_stall(
        self, state: str, silent_for: float, reason: str, tick_active: bool
    ) -> None:
        stack = self._main_stack()
        if stack and self._stack_stream is not None:
            try:
                self._stack_stream.write(
                    f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} "
                    f"{state} silent={silent_for:.2f}s reason={reason} ===\n"
                    f"{stack}\n"
                )
            except (OSError, ValueError):
                pass
        self.record(
            "stall",
            state=state,
            silent_s=round(silent_for, 3),
            reason=reason,
            tick_active=tick_active,
            stack=stack,
        )

    def _main_stack(self) -> str:
        if self._main_ident is None:
            return ""
        frame = sys._current_frames().get(self._main_ident)
        if frame is None:
            return ""
        return "".join(traceback.format_stack(frame, limit=30))[-6000:]

    # -- faulthandler ------------------------------------------------------

    def _install_faulthandler(self) -> None:
        if self._crash_stream is None:
            return
        if not faulthandler.is_enabled():
            try:
                faulthandler.enable(file=self._crash_stream, all_threads=True)
                self._ff_owned = True
            except (OSError, RuntimeError, ValueError):
                pass

    def _start_stack_dump(self) -> None:
        if not self._stack_timeout_s or self._stack_stream is None:
            return
        try:
            faulthandler.dump_traceback_later(
                self._stack_timeout_s,
                repeat=True,
                file=self._stack_stream,
            )
            self._stack_dump_armed = True
        except (OSError, RuntimeError, ValueError):
            pass

    def _stop_stack_dump(self) -> None:
        if not self._stack_dump_armed:
            return
        faulthandler.cancel_dump_traceback_later()
        self._stack_dump_armed = False


diag = Diagnostics()

_previous_sys_excepthook: Any = None
_previous_threading_excepthook: Any = None


def _crash_sys_excepthook(
    exc_type: type[BaseException],
    exc_value: BaseException,
    exc_traceback: Any,
) -> None:
    try:
        if isinstance(exc_value, BaseException):
            diag.exception("sys_excepthook", exc_value, tb=exc_traceback)
    except Exception:
        pass
    previous = _previous_sys_excepthook or sys.__excepthook__
    previous(exc_type, exc_value, exc_traceback)


def _crash_threading_excepthook(args: Any) -> None:
    try:
        exc_value = getattr(args, "exc_value", None)
        if isinstance(exc_value, BaseException):
            thread = getattr(args, "thread", None)
            diag.exception(
                "threading_excepthook",
                exc_value,
                tb=getattr(args, "exc_traceback", None),
                thread=getattr(thread, "name", "") or "",
            )
    except Exception:
        pass
    previous = _previous_threading_excepthook or threading.__excepthook__
    previous(args)


def install_crash_hooks() -> None:
    """Route uncaught main/thread exceptions to opt-in diagnostics.

    The hooks are inert unless ``SW_DIAG`` enabled :data:`diag`: in the
    default configuration :meth:`Diagnostics.exception` returns immediately
    and no log file or directory is created. The previous hooks always run
    after an optional diagnostic event, so normal traceback reporting and
    ``KeyboardInterrupt`` propagation are preserved.
    """
    global _previous_sys_excepthook, _previous_threading_excepthook
    if sys.excepthook is not _crash_sys_excepthook:
        _previous_sys_excepthook = sys.excepthook
        sys.excepthook = _crash_sys_excepthook
    if threading.excepthook is not _crash_threading_excepthook:
        _previous_threading_excepthook = threading.excepthook
        threading.excepthook = _crash_threading_excepthook


def uninstall_crash_hooks() -> None:
    """Restore the hooks that preceded :func:`install_crash_hooks`."""
    global _previous_sys_excepthook, _previous_threading_excepthook
    if sys.excepthook is _crash_sys_excepthook:
        sys.excepthook = _previous_sys_excepthook or sys.__excepthook__
    _previous_sys_excepthook = None
    if threading.excepthook is _crash_threading_excepthook:
        threading.excepthook = (
            _previous_threading_excepthook or threading.__excepthook__
        )
    _previous_threading_excepthook = None


__all__ = [
    "Diagnostics",
    "diag",
    "install_crash_hooks",
    "uninstall_crash_hooks",
]
