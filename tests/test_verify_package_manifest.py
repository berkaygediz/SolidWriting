# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors

"""Contract tests for the release package manifest verifier."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]


def _load_verifier() -> ModuleType:
    path = ROOT / "tools" / "verify_package_manifest.py"
    spec = importlib.util.spec_from_file_location("verify_package_manifest_test_target", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_version_code_matches_release_formula() -> None:
    verifier = _load_verifier()
    assert verifier._version_code("1.0.0") == 1_000_000
    assert verifier._version_code("1.2.3.4") == 1_020_304


def test_current_worktree_manifests_pass_contract() -> None:
    verifier = _load_verifier()
    report = verifier.run(ROOT)
    assert report.errors == []


def test_web_verifier_rejects_cdn_and_missing_hsts(tmp_path: Path) -> None:
    verifier = _load_verifier()
    web = tmp_path / "solidwriting-web"
    web.mkdir()
    (web / "_headers").write_text(
        "Content-Security-Policy: default-src 'self'\n"
        "X-Content-Type-Options: nosniff\n"
        "Referrer-Policy: no-referrer\n"
        "Permissions-Policy: geolocation=()\n",
        encoding="utf-8",
    )
    (web / "worker.js").write_text("import 'https://cdn.jsdelivr.net/pyodide';", encoding="utf-8")
    wrangler = tmp_path / "packaging" / "web"
    wrangler.mkdir(parents=True)
    (wrangler / "wrangler.toml").write_text(
        'name = "solidwriting-web"\nassets = "dist"\n', encoding="utf-8"
    )
    for name in ("index.html", "bridge.py", "build_wheel.py"):
        (web / name).write_text("", encoding="utf-8")
    report = verifier.Report()
    verifier.verify_web(tmp_path, report)
    assert "_headers missing Strict-Transport-Security" in report.errors
    assert "worker.js must self-host Pyodide without CDN" in report.errors


def test_secret_like_material_is_rejected(tmp_path: Path) -> None:
    verifier = _load_verifier()
    (tmp_path / "packaging" / "web").mkdir(parents=True)
    (tmp_path / "packaging" / "web" / "wrangler.toml").write_text(
        'name = "solidwriting-web"\nassets = "dist"\nnote = "github_pat_1234567890abcdef"\n',
        encoding="utf-8",
    )
    (tmp_path / "LICENSE").write_text("", encoding="utf-8")
    (tmp_path / "NOTICE").write_text(
        "Copyright 2026 Berkay Gediz and SolidWriting contributors\n",
        encoding="utf-8",
    )
    for name in (
        "THIRD_PARTY_NOTICES.md",
        "COPYING",
        "COPYING.LESSER",
        "LICENSE.PYTHON",
        "PRIVACY.md",
        "SECURITY.md",
        "SUPPORT.md",
        "ACCESSIBILITY.md",
        "CODE_OF_CONDUCT.md",
    ):
        (tmp_path / name).write_text("", encoding="utf-8")
    report = verifier.Report()
    verifier.verify_cross_platform(tmp_path, report)
    assert any("secret-like material" in error for error in report.errors)
