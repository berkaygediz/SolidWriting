# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for the security release gate and URL schema allowlists."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

from solidwriting.formats.html import _is_safe_link as html_is_safe_link
from solidwriting.formats.html import run_html_import
from solidwriting.formats.markdown import _is_safe_link as markdown_is_safe_link
from solidwriting.formats.markdown import run_markdown_import
from solidwriting.model.document import Paragraph
from solidwriting.ui import main_window as main_window_module
from tools import check_security

REPO_ROOT = Path(__file__).resolve().parents[1]


def _marker(*parts: str) -> str:
    return "".join(parts)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _links_in_paragraphs(doc: Any) -> list[str]:
    links: list[str] = []
    for block in doc.blocks:
        if not isinstance(block, Paragraph):
            continue
        for run in block.runs:
            if run.style.link:
                links.append(run.style.link)
    return links


def test_security_gate_clean_repository_passes(capsys: Any) -> None:
    assert check_security.main(["--check", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["findings"] == []
    assert payload["files_scanned"] > 0
    assert payload["required_tests_checked"] == len(
        check_security.REQUIRED_REGRESSION_TESTS
    )


def test_security_gate_required_regression_tests_exist() -> None:
    findings = check_security.verify_required_tests(REPO_ROOT)
    assert findings == [], [finding.format() for finding in findings]
    assert {label for label, _path, _names in check_security.REQUIRED_REGRESSION_TESTS} >= {
        "progressive layout",
        "security defaults",
        "recovery storage security",
        "android SAF validation",
        "license",
        "security gate",
    }


def test_security_gate_detects_missing_required_regression_tests(tmp_path: Path) -> None:
    findings = check_security.verify_required_tests(tmp_path)
    assert any(
        finding.code == "missing-security-test"
        and finding.message.startswith("required progressive layout regression test file")
        for finding in findings
    )


def test_security_gate_detects_forbidden_patterns(tmp_path: Path) -> None:
    bad_python = "\n".join(
        [
            "api_key = " + repr(_marker("AKIA", "ABCDEFGHIJKLMNOP")),
            "private_material = " + repr("-----BEGIN " + "RSA PRIVATE KEY-----"),
            "eval('1')",
            "import pickle",
            "pickle.loads(payload)",
            "import yaml",
            "yaml.load(text)",
            "import subprocess",
            "subprocess.run(['echo', 'hi'], shell=True)",
            "subprocess.run('echo hi')",
            "import hashlib",
            "hashlib.md5(b'x')",
            "SW_PDF_BACKEND = 'fpdf2'",
            "source_app = extract_source_app(envelope)",
            "src_app = extract_source_app(envelope)",
            "allow_unknown_apps = True",
        ]
    ) + "\n"
    _write(tmp_path / "solidwriting" / "bad.py", bad_python)
    _write(
        tmp_path / "packaging" / "desktop" / "windows" / "AppxManifest.xml",
        "<Package><SupportUrl>http://example.invalid/support</SupportUrl></Package>\n",
    )
    _write(
        tmp_path / "packaging" / "android" / "AndroidManifest.xml",
        '<manifest android:debuggable="true" android:allowBackup="true" />\n',
    )
    findings, files_scanned = check_security.scan_paths(
        tmp_path, ["solidwriting", "packaging"]
    )
    codes = {finding.code for finding in findings}
    assert files_scanned == 3
    assert {
        "hardcoded-secret",
        "hardcoded-token",
        "dangerous-builtin",
        "pickle-deserialization",
        "yaml-load",
        "shell-true",
        "subprocess-string-command",
        "weak-crypto",
        "pdf-backend-remnant",
        "source-app-trust",
        "http-shipping-link",
        "debuggable-true",
        "allow-backup-true",
    } <= codes


def test_security_gate_allowlist_is_exact_path_and_line(tmp_path: Path) -> None:
    # A new pickle use outside the exact allowlisted file:line is rejected.
    _write(
        tmp_path / "solidwriting" / "new_cache.py",
        "import pickle\nvalue = pickle.loads(blob)\n",
    )
    findings, _files = check_security.scan_paths(tmp_path, ["solidwriting"])
    assert any(finding.code == "pickle-deserialization" for finding in findings)
    assert all(finding.path == "solidwriting/new_cache.py" for finding in findings)


def test_security_gate_cli_json_and_explicit_paths(tmp_path: Path, capsys: Any) -> None:
    _write(tmp_path / "solidwriting" / "bad.py", "value = eval('1')\n")
    code = check_security.main(
        ["--root", str(tmp_path), "--json", "solidwriting"]
    )
    assert code == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["files_scanned"] == 1
    codes = {finding["code"] for finding in payload["findings"]}
    assert "dangerous-builtin" in codes
    assert "missing-security-test" in codes


def test_security_gate_url_schema_allowlist_corpus() -> None:
    allowed = (
        "https://example.com/path?q=1",
        "http://example.com/path",
        "mailto:user@example.com",
        "/relative/path",
        "#anchor",
    )
    rejected = (
        "javascript:alert(1)",
        "JavaScript:alert(1)",
        "file:///etc/passwd",
        "data:text/html,<script>alert(1)</script>",
        "vbscript:msgbox(1)",
    )
    for safe_link in (html_is_safe_link, markdown_is_safe_link):
        for value in allowed:
            assert safe_link(value) == value
        for value in rejected:
            assert safe_link(value) is None
        assert safe_link("") is None
        assert safe_link("https://example.com/\x00bad") is None

    markdown_doc = run_markdown_import(
        b"[safe](https://example.com) [bad](javascript:alert(1)) "
        b"[file](file:///etc/passwd) [data](data:text/html,x)"
    )
    assert _links_in_paragraphs(markdown_doc) == ["https://example.com"]

    html_doc = run_html_import(
        b'<p><a href="https://example.com">safe</a> '
        b'<a href="javascript:alert(1)">bad</a> '
        b'<a href="file:///etc/passwd">file</a> '
        b'<a href="data:text/html,x">data</a></p>'
    )
    assert _links_in_paragraphs(html_doc) == ["https://example.com"]


def test_security_gate_open_external_url_rejects_unsafe_schemes(
    monkeypatch: Any,
) -> None:
    opened: list[Any] = []

    def _record_open(url: Any) -> bool:
        opened.append(url)
        return True

    fake_services = SimpleNamespace(openUrl=_record_open)
    monkeypatch.setattr(main_window_module, "QDesktopServices", fake_services)
    host = cast(
        Any,
        SimpleNamespace(
            _on_event=None, emit_event=lambda _name, _payload: None
        ),
    )

    allowed = (
        "https://example.com/path?q=1",
        "http://example.com/path",
        "mailto:user@example.com",
        "HTTPS://example.com/upper",
    )
    for href in allowed:
        opened.clear()
        main_window_module.EditorApp._open_external_url(host, href)
        assert len(opened) == 1
        assert opened[0].isValid()
        assert opened[0].scheme().lower() in {"http", "https", "mailto"}

    rejected = (
        "",
        "   ",
        "/relative/path",
        "//example.com/path",
        "javascript:alert(1)",
        "JavaScript:alert(1)",
        "file:///etc/passwd",
        "data:text/html,<script>alert(1)</script>",
        "vbscript:msgbox(1)",
        "https://example.com/\x00bad",
        "https://example.com/\nnewline",
        "https://example.com/\ttab",
        "https://",
    )
    for href in rejected:
        opened.clear()
        main_window_module.EditorApp._open_external_url(host, href)
        assert opened == [], href

    events: list[tuple[str, Any]] = []
    embedder_host = cast(
        Any,
        SimpleNamespace(
            _on_event=lambda name, payload: events.append((name, payload)),
            emit_event=lambda name, payload: events.append((name, payload)),
        ),
    )
    main_window_module.EditorApp._open_external_url(
        embedder_host, "https://example.com/embedder"
    )
    assert events == [("openUrl", "https://example.com/embedder")]
    events.clear()
    main_window_module.EditorApp._open_external_url(
        embedder_host, "javascript:alert(1)"
    )
    assert events == []

def test_security_gate_android_builder_agp9_debug_exemption_is_narrow(tmp_path: Path) -> None:
    """AGP 9 debug literals are exempt only in the reviewed builder debug branch."""
    builder = (
        tmp_path
        / "packaging"
        / "android"
        / "windows_native"
        / "build_windows_native_apk.py"
    )
    builder.parent.mkdir(parents=True, exist_ok=True)
    builder.write_text(
        "\n".join(
            [
                'if variant == "release":',
                '    gradle_task = "bundleRelease"',
                "resolve_release_signing()",
                'marker = "app-debug.apk"',
                "debuggable = false",
                "debuggable = true",
                'gradle_task = "assembleDebug"',
                'ks = Path(os.environ["USERPROFILE"]) / ".android" / "debug.keystore"',
                '"androiddebugkey",',
                '"CN=Android Debug,O=Android,C=US",',
                '"pass:android",',
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    findings, _scanned = check_security.scan_paths(tmp_path, ["packaging"])
    codes = {finding.code for finding in findings}
    assert not {"debuggable-true", "debug-signing", "debug-keystore"} & codes

    leaked = (
        tmp_path / "packaging" / "android" / "windows_native" / "other.py"
    )
    leaked.write_text('password = "pass:android"\n', encoding="utf-8")
    findings, _scanned = check_security.scan_paths(tmp_path, ["packaging"])
    assert any(
        finding.code == "debug-keystore" and str(finding.path).endswith("other.py")
        for finding in findings
    )


def test_security_gate_flags_local_user_paths(tmp_path: Path) -> None:
    """Hardcoded workstation user paths are flagged while placeholders are allowed."""
    bad = tmp_path / "solidwriting" / "leak.py"
    bad.parent.mkdir(parents=True, exist_ok=True)
    bad.write_text(
        'WIN = r"C:\\Users\\developer42\\repo"\n'
        'WSL = "/mnt/c/Users/developer42/repo"\n'
        'MAC = "/Users/developer42/repo"\n',
        encoding="utf-8",
    )
    ok = tmp_path / "solidwriting" / "ok.py"
    ok.write_text('EXAMPLE = r"C:\\Users\\user\\docs"\n', encoding="utf-8")

    findings, _scanned = check_security.scan_paths(tmp_path, ["solidwriting"])
    leaks = [f for f in findings if f.code == "local-user-path"]
    assert len(leaks) == 3
    assert all(str(f.path).endswith("leak.py") for f in leaks)


def test_security_gate_forbids_pillow_imagemath_usage(tmp_path: Path) -> None:
    """PIL.ImageMath imports are rejected to stay immune to Pillow CWE-190 SIGFPE."""
    sample_a = tmp_path / "solidwriting" / "math_a.py"
    sample_a.parent.mkdir(parents=True, exist_ok=True)
    sample_a.write_text("from PIL import ImageMath\n", encoding="utf-8")

    sample_b = tmp_path / "solidwriting" / "math_b.py"
    sample_b.write_text("import PIL.ImageMath\n", encoding="utf-8")

    findings, _scanned = check_security.scan_paths(tmp_path, ["solidwriting"])
    imagemath_hits = [f for f in findings if f.code == "pillow-imagemath"]
    assert len(imagemath_hits) == 2

    repo_findings, _ = check_security.scan_paths(REPO_ROOT)
    assert not any(f.code == "pillow-imagemath" for f in repo_findings)
