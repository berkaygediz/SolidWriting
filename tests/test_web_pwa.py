# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Web PWA offline manifest/Service Worker, wheel packaging, and encrypted open tests."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from types import ModuleType

import pytest
from unified_libs.ooxml_crypto import encrypt_odt, encrypt_ooxml_agile

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.formats.odt import write_odt

REPO_ROOT = Path(__file__).resolve().parents[1]
WEB_ROOT = REPO_ROOT / "solidwriting-web"


def _load_module(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _zip_bytes(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in sorted(entries.items()):
            zf.writestr(name, data)
    return buf.getvalue()


def _synthetic_stage_inputs(stage: ModuleType) -> dict[str, object]:
    lock_packages = {}
    for filename, sha in stage.PYODIDE_PACKAGE_FILES.items():
        name = filename.split("-", 1)[0]
        lock_packages[name] = {"file_name": filename, "sha256": sha}
    core_files = {}
    for name in stage.PYODIDE_CORE_FILES:
        if name == "pyodide-lock.json":
            core_files[name] = json.dumps(
                {
                    "info": {
                        "version": stage.PYODIDE_VERSION,
                        "python": stage.PYODIDE_PYTHON_VERSION,
                    },
                    "packages": lock_packages,
                }
            ).encode("utf-8")
        else:
            core_files[name] = f"core bytes for {name}".encode()
    package_wheels: dict[str, bytes] = {}
    package_hashes: dict[str, str] = {}
    for filename in stage.PYODIDE_PACKAGE_FILES:
        dist = filename.split("-", 1)[0].replace("-", "_")
        entries: dict[str, bytes] = {
            f"{dist}.dist-info/licenses/LICENSE": f"license for {filename}".encode(),
            f"{dist}.dist-info/METADATA": b"Metadata-Version: 2.1\n",
        }
        if filename.startswith("packaging-"):
            entries[f"{dist}.dist-info/licenses/LICENSE.APACHE"] = b"apache"
            entries[f"{dist}.dist-info/licenses/LICENSE.BSD"] = b"bsd"
        data = _zip_bytes(entries)
        package_wheels[filename] = data
        package_hashes[filename] = hashlib.sha256(data).hexdigest()
    pdf_wheels: dict[str, bytes] = {}
    pdf_specs: dict[str, dict[str, str]] = {}
    for filename, spec in stage.PDF_WHEELS.items():
        dist = filename.split("-", 1)[0].replace("-", "_")
        data = _zip_bytes(
            {
                f"{dist}.dist-info/licenses/LICENSE": f"license for {filename}".encode(),
                f"{dist}.dist-info/licenses/LICENSE.external": b"external notices",
                f"{dist}.dist-info/METADATA": b"Metadata-Version: 2.1\n",
            }
        )
        pdf_wheels[filename] = data
        pdf_specs[filename] = {
            "url": spec["url"],
            "sha256": hashlib.sha256(data).hexdigest(),
            "license_prefix": spec["license_prefix"],
        }
    version = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
    wheel_name = f"solidwriting_web-{version}-py3-none-any.whl"
    wheel_bytes = _zip_bytes(
        {
            f"solidwriting_web-{version}.dist-info/METADATA": (
                "Metadata-Version: 2.4\n"
                "Name: solidwriting-web\n"
                f"Version: {version}\n"
                "Requires-Python: >=3.14\n"
            ).encode(),
            "solidwriting/assets/fonts/Arimo-Regular.ttf": b"fontdata",
            "solidwriting/__init__.py": b"",
        }
    )
    return {
        "wheel_name": wheel_name,
        "wheel_bytes": wheel_bytes,
        "core_files": core_files,
        "package_wheels": package_wheels,
        "package_hashes": package_hashes,
        "pdf_wheels": pdf_wheels,
        "pdf_specs": pdf_specs,
        "pyodide_license": b"MPL license",
        "cpython_license": b"PSF license",
    }


def test_web_pwa_manifest_and_service_worker_csp_contract() -> None:
    manifest_path = WEB_ROOT / "manifest.webmanifest"
    assert manifest_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["name"] == "SolidWriting Web"
    assert manifest["start_url"] == "./"
    assert manifest["scope"] == "./"
    assert manifest["display"] == "standalone"
    assert any(icon.get("src") == "./icon.svg" for icon in manifest.get("icons", []))

    index_text = (WEB_ROOT / "index.html").read_text(encoding="utf-8")
    assert 'rel="manifest" href="./manifest.webmanifest"' in index_text

    sw_text = (WEB_ROOT / "sw.js").read_text(encoding="utf-8")
    assert "__ASSET_MANIFEST_SHA256__" in sw_text
    assert "crypto.subtle.digest" in sw_text
    assert "url.origin !== self.location.origin" in sw_text
    assert "eval(" not in sw_text
    assert "cdn.jsdelivr.net" not in sw_text

    app_text = (WEB_ROOT / "src" / "app.js").read_text(encoding="utf-8")
    assert 'register("./sw.js"' in app_text
    assert 'msg.type === "password_required"' in app_text

    worker_text = (WEB_ROOT / "worker.js").read_text(encoding="utf-8")
    assert "password_required" in worker_text
    assert "_in_password" in worker_text


def test_web_pwa_staging_embeds_sw_manifest_hash_and_offline_cache_smoke(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stage = _load_module("stage_pyodide_pwa", REPO_ROOT / "packaging" / "web" / "stage_pyodide.py")
    inputs = _synthetic_stage_inputs(stage)
    monkeypatch.setattr(stage, "PYODIDE_PACKAGE_FILES", inputs["package_hashes"])
    monkeypatch.setattr(stage, "PDF_WHEELS", inputs["pdf_specs"])

    site_dir = tmp_path / "site"
    summary = stage.stage_site_payload(
        REPO_ROOT,
        site_dir,
        wheel_name=inputs["wheel_name"],
        wheel_bytes=inputs["wheel_bytes"],
        core_files=inputs["core_files"],
        package_wheels=inputs["package_wheels"],
        pdf_wheels=inputs["pdf_wheels"],
        pyodide_license=inputs["pyodide_license"],
        cpython_license=inputs["cpython_license"],
    )
    manifest = json.loads((site_dir / "asset-manifest.json").read_text(encoding="utf-8"))
    assert "manifest.webmanifest" in manifest["files"]
    assert "sw.js" not in manifest["files"]
    assert "worker.js" not in manifest["files"]

    staged_sw = (site_dir / "sw.js").read_text(encoding="utf-8")
    assert "__ASSET_MANIFEST_SHA256__" not in staged_sw
    assert summary["manifest_sha256"] in staged_sw
    stage.verify_staged_manifest(site_dir)

    # Tampering sw.js must be caught by verify_staged_manifest.
    (site_dir / "sw.js").write_text("tampered", encoding="utf-8")
    with pytest.raises(stage.StageError, match="sw.js"):
        stage.verify_staged_manifest(site_dir)
    (site_dir / "sw.js").write_text(staged_sw, encoding="utf-8")

    # Execute staged sw.js in a minimal Node harness to smoke-test install + offline fetch.
    node = shutil.which("node")
    if node is None:
        return
    harness = tmp_path / "sw_smoke.mjs"
    harness.write_text(
        f"""
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";

const siteDir = {json.dumps(str(site_dir))};
const origin = "https://solidwriting.example";
const listeners = {{}};
const store = new Map();
let online = true;

class FakeCache {{
  constructor(map) {{ this.map = map; }}
  async put(req, res) {{
    const key = typeof req === "string" ? req : req.url;
    this.map.set(key, res);
  }}
  async match(req) {{
    const key = typeof req === "string" ? req : req.url;
    return this.map.get(key);
  }}
}}

const caches = {{
  async open(name) {{
    if (!store.has(name)) store.set(name, new Map());
    return new FakeCache(store.get(name));
  }},
  async keys() {{ return Array.from(store.keys()); }},
  async delete(name) {{ return store.delete(name); }},
}};

const fetchImpl = async (input) => {{
  if (!online) throw new Error("offline");
  const url = new URL(typeof input === "string" ? input : input.url);
  if (url.origin !== origin) throw new Error("cross-origin blocked");
  let rel = url.pathname.replace(/^\\//, "");
  if (!rel) rel = "index.html";
  const filePath = path.join(siteDir, rel);
  if (!fs.existsSync(filePath)) return new Response("not found", {{ status: 404 }});
  return new Response(fs.readFileSync(filePath), {{ status: 200 }});
}};

const sandbox = {{
  URL,
  Headers,
  Response,
  TextDecoder,
  Uint8Array,
  Promise,
  Object,
  Array,
  Error,
  RegExp,
  JSON,
  crypto: globalThis.crypto,
  caches,
  fetch: fetchImpl,
  location: new URL(origin + "/sw.js"),
  skipWaiting: async () => undefined,
  clients: {{ claim: async () => undefined }},
  addEventListener: (type, fn) => {{ listeners[type] = fn; }},
}};
sandbox.self = sandbox;
sandbox.globalThis = sandbox;

vm.runInNewContext(fs.readFileSync(path.join(siteDir, "sw.js"), "utf8"), sandbox);

let waitPromise = null;
listeners.install({{ waitUntil: (p) => {{ waitPromise = p; }} }});
await waitPromise;

// Add a stale cache and ensure activate removes it.
store.set("solidwriting-web-v1-stale0000000", new Map());
listeners.activate({{ waitUntil: (p) => {{ waitPromise = p; }} }});
await waitPromise;

// Switch offline and serve index.html + manifest.webmanifest from Cache Storage.
online = false;
let respPromise = null;
listeners.fetch({{
  request: {{ method: "GET", url: origin + "/manifest.webmanifest", mode: "cors" }},
  respondWith: (p) => {{ respPromise = p; }},
}});
const manifestResp = await respPromise;
const manifestText = await manifestResp.text();

let navPromise = null;
listeners.fetch({{
  request: {{ method: "GET", url: origin + "/subpage", mode: "navigate" }},
  respondWith: (p) => {{ navPromise = p; }},
}});
const navResp = await navPromise;
const navText = await navResp.text();

console.log(JSON.stringify({{
  caches: Array.from(store.keys()),
  manifestStatus: manifestResp.status,
  hasName: manifestText.includes("SolidWriting Web"),
  navStatus: navResp.status,
  hasTitle: navText.includes("<title>SolidWriting Web</title>"),
}}));
""",
        encoding="utf-8",
    )
    completed = subprocess.run(
        [node, str(harness)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr + "\n" + completed.stdout
    result = json.loads(completed.stdout.strip().splitlines()[-1])
    assert len(result["caches"]) == 1
    assert result["caches"][0].startswith("solidwriting-web-v1-")
    assert result["manifestStatus"] == 200
    assert result["hasName"] is True
    assert result["navStatus"] == 200
    assert result["hasTitle"] is True


def test_web_pwa_wheel_includes_phase2_unified_libs_modules() -> None:
    builder = _load_module("build_wheel_pwa", WEB_ROOT / "build_wheel.py")
    collected = {arc for _, arc in builder.collect_unified_libs_files(REPO_ROOT)}
    for required in (
        "unified_libs/ooxml_crypto/_aes.py",
        "unified_libs/ooxml_crypto/_odt.py",
        "unified_libs/hyphenation/languages.py",
        "unified_libs/ooxml/symbol_fonts.py",
        "unified_libs/textprep/arabic.py",
    ):
        assert required in collected


def test_web_bridge_encrypted_docx_and_odt_password_flow() -> None:
    bridge = _load_module("solidwriting_web_bridge_pwa", WEB_ROOT / "bridge.py")

    doc = DocumentBuilder.create().paragraph("Gizli Türkçe içerik — Şifreli Belge").build()
    docx_bytes = write_docx(doc).bytes
    enc_docx = encrypt_ooxml_agile(docx_bytes, "Parola-2026!")

    with pytest.raises(bridge.WebPasswordRequiredError) as exc_missing:
        bridge.open_bytes("secret.docx", enc_docx)
    assert exc_missing.value.retry is False
    assert str(exc_missing.value).startswith("PASSWORD_REQUIRED:")

    with pytest.raises(bridge.WebPasswordRequiredError) as exc_wrong:
        bridge.open_bytes("secret.docx", enc_docx, password="wrong")
    assert exc_wrong.value.retry is True
    assert str(exc_wrong.value).startswith("INVALID_PASSWORD:")

    opened_docx = json.loads(bridge.open_bytes("secret.docx", enc_docx, password="Parola-2026!"))
    assert "Gizli Türkçe içerik" in json.dumps(opened_docx, ensure_ascii=False)

    odt_raw = write_odt(doc)
    odt_bytes = odt_raw.bytes if hasattr(odt_raw, "bytes") else odt_raw
    enc_odt = encrypt_odt(odt_bytes, "Odt-Parola-2026!")

    with pytest.raises(bridge.WebPasswordRequiredError) as odt_missing:
        bridge.open_bytes("secret.odt", enc_odt)
    assert odt_missing.value.retry is False

    with pytest.raises(bridge.WebPasswordRequiredError) as odt_wrong:
        bridge.open_bytes("secret.odt", enc_odt, password="bad")
    assert odt_wrong.value.retry is True

    opened_odt = json.loads(bridge.open_bytes("secret.odt", enc_odt, password="Odt-Parola-2026!"))
    assert "Gizli Türkçe içerik" in json.dumps(opened_odt, ensure_ascii=False)


def test_web_pwa_worker_wheel_version_sync_and_encrypted_export(tmp_path: Path) -> None:
    from unified_libs.ooxml_crypto import is_encrypted_odt, is_encrypted_ooxml

    from tools.check_version import check_repository

    assert check_repository(REPO_ROOT) == []

    # Copy minimal version-checked tree and verify worker.js wheel drift is caught.
    repo = tmp_path / "repo"
    for rel in (
        "VERSION",
        "pyproject.toml",
        "setup.py",
        "packaging/desktop/windows/AppxManifest.xml",
        "packaging/desktop/windows/solidwriting.nsi",
        "packaging/desktop/macos/Info.plist",
        "packaging/desktop/linux/build_deb.sh",
        "packaging/desktop/linux/AppImageBuilder.yml",
        "packaging/desktop/linux/snapcraft.yaml",
        "packaging/desktop/linux/solidwriting.spec",
        "packaging/desktop/linux/io.github.berkaygediz.solidwriting.metainfo.xml",
        "solidwriting-web/build_wheel.py",
        "solidwriting-web/worker.js",
    ):
        dst = repo / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / rel, dst)

    worker_copy = repo / "solidwriting-web/worker.js"
    worker_copy.write_text(
        worker_copy.read_text(encoding="utf-8").replace("2.1.1", "2.1.0"),
        encoding="utf-8",
    )
    errors = check_repository(repo)
    assert any("EXPECTED_WHEEL_BASENAME" in err for err in errors)

    # Verify bridge.export_bytes encrypts DOCX/ODT and rejects unsupported formats.
    bridge = _load_module("solidwriting_web_bridge_export_enc", WEB_ROOT / "bridge.py")
    doc = DocumentBuilder.create().paragraph("Web şifreli kaydetme: ğüşıöç").build()
    bridge.open_bytes("plain.docx", write_docx(doc).bytes)

    enc_docx = bridge.export_bytes("docx", password="WebExport-2026!")
    assert is_encrypted_ooxml(enc_docx)
    reopened_docx = json.loads(bridge.open_bytes("enc.docx", enc_docx, password="WebExport-2026!"))
    assert "Web şifreli kaydetme" in json.dumps(reopened_docx, ensure_ascii=False)

    enc_odt = bridge.export_bytes("odt", password="WebOdt-2026!")
    assert is_encrypted_odt(enc_odt)
    reopened_odt = json.loads(bridge.open_bytes("enc.odt", enc_odt, password="WebOdt-2026!"))
    assert "Web şifreli kaydetme" in json.dumps(reopened_odt, ensure_ascii=False)

    with pytest.raises(bridge.WebExportError, match="Password encryption"):
        bridge.export_bytes("txt", password="nope")
