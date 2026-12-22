# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Launcher shim for the SolidWriting editor.

The real entry point lives in ``solidwriting.__main__`` (also runnable as
``python -m solidwriting``); this file starts the native window with the same
command-line options: ``python run_solidwriting.py [file.docx|snap.json]
[--readonly] [--theme light|dark]``.
"""

from solidwriting.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
