#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Build the Linux x86_64 Flatpak bundle from the tracked manifest."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.linux_release import channel_main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(channel_main("flatpak"))
