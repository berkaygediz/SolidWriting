# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Cross-platform non-blocking OS speech synthesis backend for Read Aloud."""

from __future__ import annotations

import shutil
import subprocess
import sys
from collections.abc import Callable
from typing import Any

__all__ = ["SpeechEngine", "build_speech_command"]


def build_speech_command(speed: float = 1.0, *, platform: str | None = None) -> list[str] | None:
    """Return the OS speech command reading UTF-8 text from stdin, or None if unavailable."""
    plat = platform or sys.platform
    if plat == "android":
        return None
    clamped = max(0.5, min(2.5, float(speed)))
    if plat == "win32":
        # Map 0.75x..2.0x to System.Speech Rate integer range [-2..+5].
        rate = max(-10, min(10, round((clamped - 1.0) * 5)))
        script = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            f"$s.Rate = {rate}; "
            "$t = [Console]::In.ReadToEnd(); "
            "if ($t) { $s.Speak($t) }"
        )
        exe = shutil.which("powershell") or "powershell"
        return [exe, "-NoProfile", "-Command", script]
    if plat == "darwin":
        say_bin = shutil.which("say") or "/usr/bin/say"
        wpm = max(90, min(420, round(180 * clamped)))
        return [say_bin, "-r", str(wpm)]
    for candidate in ("spd-say", "espeak-ng", "espeak"):
        found = shutil.which(candidate)
        if found:
            rate_pct = max(-50, min(100, round((clamped - 1.0) * 60)))
            if candidate == "spd-say":
                return [found, "-w", "-r", str(rate_pct), "-e"]
            wpm = max(80, min(450, round(175 * clamped)))
            return [found, "-s", str(wpm), "--stdin"]
    return None


class SpeechEngine:
    """Manages an active background OS speech synthesis process."""

    def __init__(
        self,
        *,
        launcher: Callable[[list[str]], Any] | None = None,
        platform: str | None = None,
    ) -> None:
        self._launcher = launcher
        self._platform = platform
        self._proc: Any = None

    @property
    def available(self) -> bool:
        return build_speech_command(1.0, platform=self._platform) is not None

    @property
    def is_speaking(self) -> bool:
        proc = self._proc
        if proc is None:
            return False
        poll = getattr(proc, "poll", None)
        return callable(poll) and poll() is None

    def speak(self, text: str, *, speed: float = 1.0) -> bool:
        """Speak ``text`` asynchronously via the OS speech synthesizer."""
        clean = text.strip()
        if not clean:
            self.stop()
            return False
        self.stop()
        cmd = build_speech_command(speed, platform=self._platform)
        if cmd is None:
            return False
        try:
            if self._launcher is not None:
                proc = self._launcher(cmd)
            else:
                kwargs: dict[str, Any] = {
                    "stdin": subprocess.PIPE,
                    "stdout": subprocess.DEVNULL,
                    "stderr": subprocess.DEVNULL,
                }
                if sys.platform == "win32" and hasattr(subprocess, "CREATE_NO_WINDOW"):
                    kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
                proc = subprocess.Popen(cmd, **kwargs)
            self._proc = proc
            stdin = getattr(proc, "stdin", None)
            if stdin is not None:
                try:
                    stdin.write(clean.encode("utf-8"))
                except TypeError:
                    stdin.write(clean)
                stdin.close()
            return True
        except OSError:
            self._proc = None
            return False

    def stop(self) -> None:
        """Stop any currently running speech process cleanly."""
        proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            poll = getattr(proc, "poll", None)
            if callable(poll) and poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=0.3)
                except Exception:  # noqa: BLE001
                    proc.kill()
        except OSError:
            pass
