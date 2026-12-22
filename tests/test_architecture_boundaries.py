# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors

"""Regression tests for the architecture boundary checker."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType


def _load_checker() -> ModuleType:
    path = Path(__file__).resolve().parents[1] / "tools" / "check_architecture.py"
    spec = importlib.util.spec_from_file_location("check_architecture_test_target", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _write(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_architecture_checker_rejects_qt_in_formats_and_ui_in_model(tmp_path: Path) -> None:
    checker = _load_checker()
    _write(tmp_path, "solidwriting/formats/pdf/render.py", "import PySide6.QtGui\n")
    _write(tmp_path, "solidwriting/model/document.py", "from solidwriting.ui import widget\n")
    findings = checker.run(tmp_path, include_cycles=False)
    assert {f.code for f in findings} == {"formats-qt", "layer-ui"}


def test_architecture_checker_rejects_legacy_and_cycles(tmp_path: Path) -> None:
    checker = _load_checker()
    _write(tmp_path, "solidwriting/packages/old.py", "x = 1\n")
    _write(tmp_path, "solidwriting/model/a.py", "from solidwriting.model import b\n")
    _write(tmp_path, "solidwriting/model/b.py", "from solidwriting.model import a\n")
    _write(tmp_path, "solidwriting/cli.py", "from solidwriting.packages import old\n")
    findings = checker.run(tmp_path)
    codes = {f.code for f in findings}
    assert "legacy-import" in codes
    assert "import-cycle" in codes
