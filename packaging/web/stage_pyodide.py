# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Stage the self-hosted Pyodide/site payload for SolidWriting Web (A25/A42).

The script downloads the pinned minimal Pyodide core and self-hosted Python package
wheels, verifies every pinned SHA-256 hash (and package hashes in the Pyodide lock
file), extracts the full third-party license payload, injects SRI attributes into
index.html, writes ``asset-manifest.json`` and embeds that manifest's SHA-256 into
worker.js so the browser verifies every fetched asset before use. Any mismatch or
missing file exits non-zero; generated files live under packaging/web/site and are
not committed.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import re
import shutil
import sys
import tarfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path

PYODIDE_VERSION = "314.0.8"
PYODIDE_PYTHON_VERSION = "3.14.2"
PYODIDE_CORE_URL = (
    "https://github.com/pyodide/pyodide/releases/download/314.0.8/"
    "pyodide-core-314.0.8.tar.bz2"
)
PYODIDE_CORE_SHA256 = "ff3e5f9d9bc8e98ff30b99515535fc24d375994f47a978c61975d653e162ca37"
PYODIDE_CORE_FILES = (
    "pyodide.mjs",
    "pyodide.asm.mjs",
    "pyodide.asm.wasm",
    "python_stdlib.zip",
    "pyodide-lock.json",
)
PYODIDE_PACKAGE_BASE_URL = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/"
PYODIDE_PACKAGE_FILES: dict[str, str] = {
    "micropip-0.11.1-py3-none-any.whl": (
        "e2d52886594fd4cd0d0847110a1c34ae0134d3a970eb4496d3b5eb31ee2d8af6"
    ),
    "packaging-26.1-py3-none-any.whl": (
        "565acbbea54da30348b6d68b6a54373e6f777987db9f1db6966b4b3a5060d303"
    ),
    "pillow-12.2.0-cp314-cp314-pyemscripten_2026_0_wasm32.whl": (
        "e29838b7a756e4ee0f27a9cfa9a387ee0dfa2e9dd44be2dd595130b9f9d93ac3"
    ),
}
PDF_WHEELS: dict[str, dict[str, str]] = {
    "reportlab-5.1.3-py3-none-any.whl": {
        "url": (
            "https://files.pythonhosted.org/packages/a7/83/"
            "2aad21e8b33e2a3e04e20cf2b3d59bbd5951fce9e35a7818618f0b0a65ae/"
            "reportlab-5.1.3-py3-none-any.whl"
        ),
        "sha256": "1e2f6879aa1c62c329620f2658204a2bf48dd4203d03d2b221b43aa466deb372",
        "license_prefix": "REPORTLAB",
    },
    "fonttools-4.69.1-py3-none-any.whl": {
        "url": (
            "https://files.pythonhosted.org/packages/43/ef/"
            "3575cacafe63d7d78b639e815bb3637cd0a66c6365efc5aed636a92cdb12/"
            "fonttools-4.69.1-py3-none-any.whl"
        ),
        "sha256": "20e9dfac71694d9eeae48bb53c877bdf43b914794d69a769940728a1929cc835",
        "license_prefix": "FONTTOOLS",
    },
    "charset_normalizer-3.5.3-py3-none-any.whl": {
        "url": (
            "https://files.pythonhosted.org/packages/d2/0d/"
            "07ab8eb9b7015274353eac2add4067bde1ab1b51912bbae505392905eedd/"
            "charset_normalizer-3.5.3-py3-none-any.whl"
        ),
        "sha256": "96e268b0cbda016ac519513294fcd17032264085b600abaac58b93049477e132",
        "license_prefix": "CHARSET_NORMALIZER",
    },
}
PYODIDE_PACKAGE_LICENSE_PREFIXES: dict[str, str] = {
    "micropip-0.11.1-py3-none-any.whl": "MICROPIP",
    "packaging-26.1-py3-none-any.whl": "PACKAGING",
    "pillow-12.2.0-cp314-cp314-pyemscripten_2026_0_wasm32.whl": "PILLOW",
}
PYODIDE_LICENSE = {
    "filename": "PYODIDE-LICENSE",
    "url": "https://raw.githubusercontent.com/pyodide/pyodide/314.0.8/LICENSE",
    "sha256": "1f256ecad192880510e84ad60474eab7589218784b9a50bc7ceee34c2b91f1d5",
}
CPYTHON_LICENSE = {
    "filename": "CPYTHON-LICENSE",
    "url": "https://raw.githubusercontent.com/python/cpython/v3.14.2/LICENSE",
    "sha256": "b0e25a78cffb43f4d92de8b61ccfa1f1f98ecbc22330b54b5251e7b6ba010231",
}
LEGAL_FILES = (
    "LICENSE",
    "NOTICE",
    "THIRD_PARTY_NOTICES.md",
    "COPYING",
    "COPYING.LESSER",
    "LICENSE.PYTHON",
)
SHELL_FILES = (
    "index.html",
    "worker.js",
    "sw.js",
    "manifest.webmanifest",
    "bridge.py",
    "_headers",
    "icon.svg",
)
SRC_FILES = (
    "templates.js",
    "settings.js",
    "core.js",
    "renderer.js",
    "app.js",
    "styles.css",
)
MANIFEST_NAME = "asset-manifest.json"
WORKER_PLACEHOLDER = "__ASSET_MANIFEST_SHA256__"
MIN_WHEEL_PYTHON = "3.14"


class StageError(RuntimeError):
    """A pinned asset, hash, wheel contract, or site invariant failed."""


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha384_sri(data: bytes) -> str:
    return "sha384-" + base64.b64encode(hashlib.sha384(data).digest()).decode("ascii")


def _urlopen_bytes(url: str) -> bytes:
    request = urllib.request.Request(
        url, headers={"User-Agent": "solidwriting-web-stager/1.0"}
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:  # noqa: S310
            return bytes(response.read())
    except urllib.error.HTTPError as exc:
        raise StageError(f"download failed for {url}: HTTP {exc.code}") from exc
    except Exception as exc:  # noqa: BLE001 - network failure must be explicit
        raise StageError(f"download failed for {url}: {exc}") from exc


def fetch_verified(
    url: str,
    expected_sha256: str,
    cache_dir: Path,
    fetcher: Callable[[str], bytes] | None = None,
) -> bytes:
    """Return bytes matching ``expected_sha256``, using a content-addressed cache."""
    expected = expected_sha256.lower()
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise StageError(f"invalid pinned SHA-256 for {url}: {expected_sha256!r}")
    cache_dir.mkdir(parents=True, exist_ok=True)
    basename = Path(urllib.parse.urlparse(url).path).name or "asset"
    cache_path = cache_dir / f"{expected[:16]}-{basename}"
    if cache_path.is_file():
        cached = cache_path.read_bytes()
        actual = sha256_hex(cached)
        if actual != expected:
            raise StageError(
                f"cached asset hash mismatch for {url}: expected {expected}, got {actual}"
            )
        return cached
    data = (fetcher or _urlopen_bytes)(url)
    if not isinstance(data, (bytes, bytearray)):
        raise StageError(f"fetcher returned non-bytes for {url}")
    payload = bytes(data)
    actual = sha256_hex(payload)
    if actual != expected:
        raise StageError(
            f"SHA-256 mismatch for {url}: expected {expected}, got {actual}"
        )
    tmp = cache_path.with_suffix(cache_path.suffix + ".tmp")
    tmp.write_bytes(payload)
    tmp.replace(cache_path)
    return payload


def read_pyodide_core_archive(archive_bytes: bytes) -> dict[str, bytes]:
    """Read only the pinned minimal core files from the Pyodide release archive."""
    archive_sha = sha256_hex(archive_bytes)
    if archive_sha != PYODIDE_CORE_SHA256:
        raise StageError(
            f"Pyodide core archive SHA-256 mismatch: expected {PYODIDE_CORE_SHA256}, "
            f"got {archive_sha}"
        )
    found: dict[str, bytes] = {}
    package_json: bytes | None = None
    with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:bz2") as archive:
        for member in archive.getmembers():
            if not member.isfile():
                continue
            name = member.name.replace("\\", "/")
            if not name.startswith("pyodide/"):
                continue
            base = name.rsplit("/", 1)[-1]
            if base == "package.json":
                extracted = archive.extractfile(member)
                if extracted is not None:
                    package_json = extracted.read()
                continue
            if base not in PYODIDE_CORE_FILES:
                continue
            extracted = archive.extractfile(member)
            if extracted is None:
                continue
            found[base] = extracted.read()
    missing = [name for name in PYODIDE_CORE_FILES if name not in found]
    if missing:
        raise StageError("Pyodide core archive is missing: " + ", ".join(missing))
    if package_json is None:
        raise StageError("Pyodide core archive is missing package.json")
    try:
        package_meta = json.loads(package_json.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise StageError(f"invalid package.json in core archive: {exc}") from exc
    if package_meta.get("version") != PYODIDE_VERSION:
        raise StageError(
            f"Pyodide core archive version mismatch: expected {PYODIDE_VERSION}, "
            f"got {package_meta.get('version')}"
        )
    try:
        lock = json.loads(found["pyodide-lock.json"].decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise StageError(f"invalid pyodide-lock.json in core archive: {exc}") from exc
    info = lock.get("info", {})
    info_version = info.get("version")
    if (info_version is not None and info_version != PYODIDE_VERSION) or info.get(
        "python"
    ) != PYODIDE_PYTHON_VERSION:
        raise StageError(
            "Pyodide lock metadata mismatch: expected "
            f"{PYODIDE_VERSION}/Python {PYODIDE_PYTHON_VERSION}, got "
            f"{info_version}/{info.get('python')}"
        )
    packages = lock.get("packages", {})
    for filename, expected_hash in PYODIDE_PACKAGE_FILES.items():
        matches = [
            entry
            for entry in packages.values()
            if isinstance(entry, dict) and entry.get("file_name") == filename
        ]
        if not matches:
            raise StageError(f"Pyodide lock file does not list {filename}")
        if matches[0].get("sha256", "").lower() != expected_hash:
            raise StageError(f"Pyodide lock hash disagrees with pinned hash for {filename}")
    return found


def _validate_web_wheel(wheel_name: str, wheel_bytes: bytes, repo_root: Path) -> None:
    version = (repo_root / "VERSION").read_text(encoding="utf-8").strip()
    expected_name = f"solidwriting_web-{version}-py3-none-any.whl"
    if wheel_name != expected_name:
        raise StageError(f"expected web wheel {expected_name}, got {wheel_name}")
    try:
        with zipfile.ZipFile(io.BytesIO(wheel_bytes)) as wheel:
            metadata_name = f"solidwriting_web-{version}.dist-info/METADATA"
            if metadata_name not in wheel.namelist():
                raise StageError(f"web wheel is missing {metadata_name}")
            metadata = wheel.read(metadata_name).decode("utf-8")
            names = set(wheel.namelist())
    except zipfile.BadZipFile as exc:
        raise StageError(f"invalid web wheel: {exc}") from exc
    lines = metadata.splitlines()

    def field(name: str) -> str:
        prefix = name + ":"
        for line in lines:
            if line.startswith(prefix):
                return line[len(prefix) :].strip()
        return ""

    if field("Name") != "solidwriting-web" or field("Version") != version:
        raise StageError("web wheel METADATA name/version mismatch")
    requires_python = field("Requires-Python")
    if requires_python != f">={MIN_WHEEL_PYTHON}":
        raise StageError(
            f"web wheel Requires-Python must be >={MIN_WHEEL_PYTHON}, got {requires_python!r}"
        )
    if not any(name.startswith("solidwriting/assets/fonts/") for name in names):
        raise StageError("web wheel is missing bundled PDF font assets")


def _wheel_license_files(wheel_bytes: bytes, prefix: str) -> dict[str, bytes]:
    """Extract dist-info license files from a verified wheel with a stable prefix."""
    out: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(wheel_bytes)) as wheel:
        for name in sorted(wheel.namelist()):
            parts = name.split("/")
            if ".dist-info" not in name:
                continue
            dist_index = next(i for i, part in enumerate(parts) if part.endswith(".dist-info"))
            tail = parts[dist_index + 1 :]
            if not tail:
                continue
            if tail[0] == "licenses" and len(tail) == 2:
                license_name = tail[1]
            elif len(tail) == 1 and tail[0].upper().startswith("LICENSE"):
                license_name = tail[0]
            else:
                continue
            out[f"{prefix}-{license_name}"] = wheel.read(name)
    if not out:
        raise StageError(f"no license file found in wheel for {prefix}")
    return out


def _third_party_notices() -> bytes:
    text = f"""# Web runtime third-party notices

The self-hosted site payload bundles the following pinned components. Full license
texts are in this directory next to this notice.

- Pyodide {PYODIDE_VERSION} (Mozilla Public License 2.0) - `PYODIDE-LICENSE`
- CPython {PYODIDE_PYTHON_VERSION} (PSF License and included licenses) - `CPYTHON-LICENSE`
- micropip 0.11.1 (Mozilla Public License 2.0) - `MICROPIP-LICENSE`
- packaging 26.1 (Apache-2.0 or BSD-2-Clause) - `PACKAGING-LICENSE*`
- Pillow 12.2.0 (HPND, Pyodide wasm wheel) - `PILLOW-LICENSE`
- charset-normalizer 3.5.3 (MIT) - `CHARSET_NORMALIZER-LICENSE`
- reportlab 5.1.3 (BSD) - `REPORTLAB-LICENSE`
- fontTools 4.69.1 (MIT and external notices) - `FONTTOOLS-LICENSE*`

SolidWriting itself is Apache-2.0; its notices and the six root legal files are in
`../../legal/` and inside the web wheel dist-info.

The web runtime installs reportlab with its dependency resolver disabled because
Pyodide 314.0.8's official package index provides Pillow 12.2.0 (the latest wasm
build) while reportlab 5.1.3 metadata asks for Pillow 13; SolidWriting's PDF path
uses only Pillow APIs present in 12.2.0, verified by the Pyodide smoke test.
"""
    return text.encode("utf-8")


def _copy_tree_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)


def _inject_sri(index_html: str, site_dir: Path) -> str:
    def add_integrity(tag: str, attr: str) -> str:
        url = attr.strip()
        if re.match(r"^(?:[a-z]+:)?//", url, re.IGNORECASE):
            raise StageError(f"external asset is forbidden by self-host policy: {url}")
        if url.startswith("data:") or url.startswith("#"):
            return tag
        rel = url.lstrip("./") if url.startswith("./") else url
        target = (site_dir / rel).resolve()
        site_root = site_dir.resolve()
        if site_root not in target.parents and target != site_root:
            raise StageError(f"asset path escapes site directory: {url}")
        if not target.is_file():
            raise StageError(f"local asset referenced by index.html is missing: {url}")
        tag = re.sub(r'\s+integrity="[^"]*"', "", tag)
        tag = re.sub(r'\s+crossorigin="[^"]*"', "", tag)
        sri = sha384_sri(target.read_bytes())
        if tag.endswith("/>"):
            return f'{tag[:-2]} integrity="{sri}" />'
        if tag.endswith(">"):
            return f'{tag[:-1]} integrity="{sri}">'
        return tag

    html = index_html
    if re.search(r"<style\b", html, re.IGNORECASE):
        raise StageError("index.html must not contain inline <style> under CSP style-src 'self'")
    if re.search(r"\sstyle\s*=", html, re.IGNORECASE):
        raise StageError("index.html must not contain inline style attributes under CSP")
    if re.search(r"<script\b[^>]*>(?!\s*</script>)", html, re.IGNORECASE):
        raise StageError("index.html must not contain inline scripts under CSP script-src 'self'")

    def script_repl(match: re.Match[str]) -> str:
        tag = match.group(1)
        src_match = re.search(r'\bsrc="([^"]+)"', tag)
        if src_match is None:
            return match.group(0)
        return add_integrity(tag, src_match.group(1)) + match.group(2)

    def style_repl(match: re.Match[str]) -> str:
        tag = match.group(1)
        if not re.search(r'\brel="stylesheet"', tag, re.IGNORECASE):
            return match.group(0)
        href_match = re.search(r'\bhref="([^"]+)"', tag)
        if href_match is None:
            return match.group(0)
        return match.group(0).replace(tag, add_integrity(tag, href_match.group(1)))

    html = re.sub(
        r'(<script\b[^>]*\bsrc="[^"]+"[^>]*>)(\s*</script>)', script_repl, html
    )
    html = re.sub(r"(<link\b[^>]*\bhref=\"[^\"]+\"[^>]*/?>)", style_repl, html)
    return html


def stage_site_payload(
    repo_root: Path,
    site_dir: Path,
    *,
    wheel_name: str,
    wheel_bytes: bytes,
    core_files: dict[str, bytes],
    package_wheels: dict[str, bytes],
    pdf_wheels: dict[str, bytes],
    pyodide_license: bytes,
    cpython_license: bytes,
) -> dict[str, object]:
    """Write a complete deterministic self-hosted site payload and return its summary."""
    site_root = site_dir.resolve()
    repo_resolved = repo_root.resolve()
    if site_root == repo_resolved or site_root in repo_resolved.parents:
        raise StageError(f"refusing to stage over repository path: {site_root}")
    _validate_web_wheel(wheel_name, wheel_bytes, repo_root)
    for name in PYODIDE_CORE_FILES:
        if name not in core_files:
            raise StageError(f"missing Pyodide core file: {name}")
    missing_packages = [name for name in PYODIDE_PACKAGE_FILES if name not in package_wheels]
    if missing_packages:
        raise StageError("missing Pyodide packages: " + ", ".join(missing_packages))
    missing_pdf = [name for name in PDF_WHEELS if name not in pdf_wheels]
    if missing_pdf:
        raise StageError("missing PDF runtime wheels: " + ", ".join(missing_pdf))
    # The lock metadata was validated when the archive was unpacked; verify package hashes here too.
    for name, expected in PYODIDE_PACKAGE_FILES.items():
        actual = sha256_hex(package_wheels[name])
        if actual != expected:
            raise StageError(f"package wheel hash mismatch for {name}: {actual}")
    for name, spec in PDF_WHEELS.items():
        actual = sha256_hex(pdf_wheels[name])
        if actual != spec["sha256"].lower():
            raise StageError(f"PDF wheel hash mismatch for {name}: {actual}")

    if site_dir.exists():
        shutil.rmtree(site_dir)
    site_dir.mkdir(parents=True)
    web_root = repo_root / "solidwriting-web"

    try:
        index_source = (web_root / "index.html").read_text(encoding="utf-8")
    except OSError as exc:
        raise StageError(f"missing web shell source: {exc}") from exc
    worker_source = (web_root / "worker.js").read_text(encoding="utf-8")
    if worker_source.count(WORKER_PLACEHOLDER) != 1:
        raise StageError("worker.js must contain exactly one manifest placeholder")
    sw_source = (web_root / "sw.js").read_text(encoding="utf-8")
    if sw_source.count(WORKER_PLACEHOLDER) != 1:
        raise StageError("sw.js must contain exactly one manifest placeholder")

    for name in ("index.html", "manifest.webmanifest", "bridge.py", "_headers", "icon.svg"):
        _copy_tree_file(web_root / name, site_dir / name)
    for name in SRC_FILES:
        _copy_tree_file(web_root / "src" / name, site_dir / "src" / name)
    _copy_tree_file(web_root / "vendor" / "README.md", site_dir / "vendor" / "README.md")

    site_index = _inject_sri(index_source, site_dir)
    (site_dir / "index.html").write_text(site_index, encoding="utf-8", newline="\n")

    (site_dir / "dist").mkdir(parents=True, exist_ok=True)
    (site_dir / "dist" / wheel_name).write_bytes(wheel_bytes)

    for name in LEGAL_FILES:
        src = repo_root / name
        if not src.is_file():
            raise StageError(f"missing root legal file: {name}")
        _copy_tree_file(src, site_dir / "legal" / name)

    pyodide_dir = site_dir / "vendor" / "pyodide"
    pyodide_dir.mkdir(parents=True, exist_ok=True)
    for name in PYODIDE_CORE_FILES:
        (pyodide_dir / name).write_bytes(core_files[name])
    for name, data in sorted(package_wheels.items()):
        (pyodide_dir / name).write_bytes(data)

    wheels_dir = site_dir / "vendor" / "wheels"
    wheels_dir.mkdir(parents=True, exist_ok=True)
    for name, data in sorted(pdf_wheels.items()):
        (wheels_dir / name).write_bytes(data)

    legal_dir = site_dir / "vendor" / "legal"
    legal_dir.mkdir(parents=True, exist_ok=True)
    license_payload: dict[str, bytes] = {
        str(PYODIDE_LICENSE["filename"]): pyodide_license,
        str(CPYTHON_LICENSE["filename"]): cpython_license,
    }
    for name, data in package_wheels.items():
        prefix = PYODIDE_PACKAGE_LICENSE_PREFIXES[name]
        license_payload.update(_wheel_license_files(data, prefix))
    for name, data in pdf_wheels.items():
        prefix = PDF_WHEELS[name]["license_prefix"]
        license_payload.update(_wheel_license_files(data, prefix))
    for name, data in sorted(license_payload.items()):
        (legal_dir / name).write_bytes(data)
    (legal_dir / "THIRD_PARTY_WEB.md").write_bytes(_third_party_notices())

    manifest = build_manifest(
        site_dir,
        wheel_name=wheel_name,
    )
    manifest_bytes = (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode("utf-8")
    (site_dir / MANIFEST_NAME).write_bytes(manifest_bytes)
    manifest_digest = sha256_hex(manifest_bytes)
    staged_worker = worker_source.replace(WORKER_PLACEHOLDER, manifest_digest)
    (site_dir / "worker.js").write_text(staged_worker, encoding="utf-8", newline="\n")
    staged_sw = sw_source.replace(WORKER_PLACEHOLDER, manifest_digest)
    (site_dir / "sw.js").write_text(staged_sw, encoding="utf-8", newline="\n")

    # Self-check staged manifest before returning.
    verify_staged_manifest(site_dir)
    if WORKER_PLACEHOLDER in (site_dir / "worker.js").read_text(encoding="utf-8"):
        raise StageError("staged worker.js still contains the manifest placeholder")
    if WORKER_PLACEHOLDER in (site_dir / "sw.js").read_text(encoding="utf-8"):
        raise StageError("staged sw.js still contains the manifest placeholder")
    return {
        "site_dir": str(site_dir),
        "manifest_sha256": manifest_digest,
        "files": len(manifest["files"]) + 3,
        "manifest_files": manifest["files"],
    }


def build_manifest(site_dir: Path, *, wheel_name: str) -> dict[str, object]:
    files: dict[str, dict[str, object]] = {}
    for path in sorted(site_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(site_dir).as_posix()
        if rel in (MANIFEST_NAME, "worker.js", "sw.js"):
            continue
        data = path.read_bytes()
        files[rel] = {"sha256": sha256_hex(data), "size": len(data)}
    return {
        "schema": 1,
        "pyodide": {
            "version": PYODIDE_VERSION,
            "python": PYODIDE_PYTHON_VERSION,
            "base": "vendor/pyodide/",
        },
        "wheel": f"dist/{wheel_name}",
        "pdf_wheels": [f"vendor/wheels/{name}" for name in sorted(PDF_WHEELS)],
        "files": files,
    }


def verify_staged_manifest(site_dir: Path) -> None:
    manifest_path = site_dir / MANIFEST_NAME
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes.decode("utf-8"))
    files = manifest.get("files")
    if not isinstance(files, dict):
        raise StageError("staged manifest has no files map")
    for rel, entry in files.items():
        target = site_dir / rel
        if not target.is_file():
            raise StageError(f"staged manifest file is missing: {rel}")
        data = target.read_bytes()
        if sha256_hex(data) != entry.get("sha256") or len(data) != entry.get("size"):
            raise StageError(f"staged manifest verification failed for {rel}")
    worker_text = (site_dir / "worker.js").read_text(encoding="utf-8")
    expected_digest = sha256_hex(manifest_bytes)
    if expected_digest not in worker_text:
        raise StageError("staged worker.js does not embed the asset manifest SHA-256")
    sw_text = (site_dir / "sw.js").read_text(encoding="utf-8")
    if expected_digest not in sw_text:
        raise StageError("staged sw.js does not embed the asset manifest SHA-256")
    if "manifest.webmanifest" not in files:
        raise StageError("staged manifest is missing manifest.webmanifest")


def stage_pyodide_site(
    repo_root: Path,
    site_dir: Path,
    wheel_path: Path,
    cache_dir: Path,
    *,
    fetcher: Callable[[str], bytes] | None = None,
) -> dict[str, object]:
    """Download/verify all pinned inputs and stage the complete site."""
    if not wheel_path.is_file():
        raise StageError(f"web wheel not found: {wheel_path}")
    wheel_bytes = wheel_path.read_bytes()
    _validate_web_wheel(wheel_path.name, wheel_bytes, repo_root)
    core_archive = fetch_verified(
        PYODIDE_CORE_URL, PYODIDE_CORE_SHA256, cache_dir, fetcher
    )
    core_files = read_pyodide_core_archive(core_archive)
    package_wheels = {
        name: fetch_verified(
            PYODIDE_PACKAGE_BASE_URL + name, expected, cache_dir, fetcher
        )
        for name, expected in PYODIDE_PACKAGE_FILES.items()
    }
    pdf_wheels = {
        name: fetch_verified(spec["url"], spec["sha256"], cache_dir, fetcher)
        for name, spec in PDF_WHEELS.items()
    }
    pyodide_license = fetch_verified(
        str(PYODIDE_LICENSE["url"]),
        str(PYODIDE_LICENSE["sha256"]),
        cache_dir,
        fetcher,
    )
    cpython_license = fetch_verified(
        str(CPYTHON_LICENSE["url"]),
        str(CPYTHON_LICENSE["sha256"]),
        cache_dir,
        fetcher,
    )
    return stage_site_payload(
        repo_root,
        site_dir,
        wheel_name=wheel_path.name,
        wheel_bytes=wheel_bytes,
        core_files=core_files,
        package_wheels=package_wheels,
        pdf_wheels=pdf_wheels,
        pyodide_license=pyodide_license,
        cpython_license=cpython_license,
    )


def main(argv: list[str] | None = None) -> int:
    repo_root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description="Stage the self-hosted SolidWriting Web site.")
    parser.add_argument(
        "--site-dir",
        type=Path,
        default=repo_root / "packaging" / "web" / "site",
        help="output directory for the assembled site payload",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=repo_root / "packaging" / "web" / ".cache",
        help="download cache directory for pinned archives/wheels",
    )
    parser.add_argument(
        "--wheel",
        type=Path,
        default=None,
        help="built solidwriting_web-<version>-py3-none-any.whl",
    )
    args = parser.parse_args(argv)
    version = (repo_root / "VERSION").read_text(encoding="utf-8").strip()
    wheel_path = args.wheel
    if wheel_path is None:
        wheel_path = repo_root / "solidwriting-web" / "dist" / (
            f"solidwriting_web-{version}-py3-none-any.whl"
        )
    try:
        summary = stage_pyodide_site(
            repo_root, args.site_dir, wheel_path, args.cache_dir
        )
    except StageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(
        "Staged SolidWriting Web site: "
        f"{summary['site_dir']} ({summary['files']} files, "
        f"manifest sha256 {summary['manifest_sha256']})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
