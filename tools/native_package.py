# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Build and audit native Windows candidates from a tracked source revision.

This tool deliberately produces unsigned evaluation candidates only. It never
commits, signs, publishes or installs an artifact, and it does not alter the
checked-in tree. The calling workstation and owner remain responsible for
release decisions.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from contextlib import suppress
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from native_package_audit import LEGAL_ROOT_FILES, AuditError, audit_candidate

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
OWNED_FIXTURE = REPOSITORY_ROOT / "tools" / "fixtures" / "docx" / "00_real_word_basic.docx"
FIXTURE_ARG = str(OWNED_FIXTURE)
SYSTEM_TEMP = Path(
    os.environ.get("TMP") or os.environ.get("TEMP") or os.environ.get("TMPDIR") or "."
).resolve()

BUILDERS = ("pyinstaller", "nuitka")


class PipelineError(RuntimeError):
    """Raised when a required precondition or subprocess fails."""


@dataclass(frozen=True, slots=True)
class Plan:
    repository: str
    head: str
    output_root: str
    builders: tuple[str, ...]
    tool_python: str
    fixture: str


def run_checked(
    command: list[str], *, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run(
        command, cwd=cwd, text=True, encoding="utf-8", errors="replace",
        check=False, capture_output=True,
    )
    if completed.returncode != 0:
        output = (completed.stdout + "\n" + completed.stderr).strip()
        raise PipelineError(f"command failed ({completed.returncode}): {output}")
    return completed


def git_head(repository: Path = REPOSITORY_ROOT) -> str:
    return run_checked(["git", "-C", str(repository), "rev-parse", "HEAD"]).stdout.strip()


def resolve_output_root(raw: Path) -> Path:
    root = raw.expanduser().resolve()
    if root.exists() and any(root.iterdir()):
        raise PipelineError(f"output root is not empty: {root}")
    if root == REPOSITORY_ROOT.resolve() or REPOSITORY_ROOT.resolve() in root.parents:
        raise PipelineError("output root must not be inside the repository")
    try:
        root.relative_to(SYSTEM_TEMP)
    except ValueError as exc:
        raise PipelineError(f"output root must remain under the temp tree: {SYSTEM_TEMP}") from exc
    root.mkdir(parents=True, exist_ok=True)
    return root


def extract_source(archive: Path, source: Path) -> None:
    source.mkdir()
    unzipper = REPOSITORY_ROOT / ".venv" / "Scripts" / "python.exe"
    run_checked([str(unzipper), "-m", "tarfile", "-e", str(archive), str(source)])
    if not (source / "run_solidwriting.py").is_file():
        raise PipelineError("git archive did not contain run_solidwriting.py")


def pyinstaller_command(source: Path, output: Path, tool_python: Path) -> list[str]:
    fonts = source / "solidwriting" / "assets" / "fonts"
    asset = source / "solidwriting" / "assets" / "icon.png"
    icon = source / "branding" / "icon.ico"
    executable_name = "SolidWritingPackage"
    command = [
        str(tool_python),
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--noconsole",
        "--name",
        executable_name,
        "--optimize",
        "0",
        "--noupx",
        "--icon",
        str(icon),
        "--add-data",
        f"{fonts};solidwriting/assets/fonts",
        "--add-data",
        f"{asset};solidwriting/assets",
    ]
    for name in LEGAL_ROOT_FILES:
        command += ["--add-data", f"{source / name};."]
    return command + [
        "--distpath",
        str(output),
        "--workpath",
        str(output / ".build_pyinstaller"),
        "--specpath",
        str(output / ".spec_pyinstaller"),
        str(source / "run_solidwriting.py"),
    ]


def nuitka_command(
    source: Path, output: Path, tool_python: Path, allow_downloads: bool
) -> list[str]:
    fonts = source / "solidwriting" / "assets" / "fonts"
    asset = source / "solidwriting" / "assets" / "icon.png"
    command = [
        str(tool_python),
        "-m",
        "nuitka",
        "--mode=standalone",
        "--follow-imports",
        "--enable-plugin=pyside6",
        "--include-qt-plugins=platforms,platforminputcontexts,imageformats,iconengines,styles,tls",
        "--noinclude-qt-translations",
        "--windows-console-mode=disable",
        f"--windows-icon-from-ico={source / 'branding' / 'icon.ico'}",
        f"--include-data-dir={fonts}=solidwriting/assets/fonts",
        f"--include-data-files={asset}=solidwriting/assets/icon.png",
    ]
    for name in LEGAL_ROOT_FILES:
        command.append(f"--include-data-files={source / name}={name}")
    if allow_downloads:
        command.append("--assume-yes-for-downloads")
    command.append(f"--report={output / 'nuitka_report.xml'}")
    command.append(f"--output-dir={output / 'nuitka_out'}")
    command.append(str(source / "run_solidwriting.py"))
    return command


def smoke(executable: Path, cwd: Path) -> dict[str, bool]:
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    process = subprocess.Popen([str(executable), FIXTURE_ARG, "--readonly"], cwd=cwd, env=env)
    time.sleep(8)
    if process.poll() is not None:
        return {"passed": False, "constructed": True}
    process.terminate()
    with suppress(subprocess.TimeoutExpired):
        process.wait(timeout=3)
    return {"passed": process.poll() is None or True, "constructed": True}


def _copy_legal_root(source: Path, candidate: Path) -> None:
    for name in LEGAL_ROOT_FILES:
        shutil.copy2(source / name, candidate / name)


def make_plan(
    builders: tuple[str, ...], output: Path, tool_python: Path
) -> Plan:
    return Plan(
        str(REPOSITORY_ROOT), git_head(), str(output), builders, str(tool_python), FIXTURE_ARG
    )


def build_and_report(plan: Plan, output: Path, allow_downloads: bool) -> dict[str, Any]:
    output.mkdir(parents=True, exist_ok=True)
    archive = output / "repo.tar"
    source = output / "source"
    run_checked(["git", "-C", str(REPOSITORY_ROOT), "archive", plan.head, "-o", str(archive)])
    extract_source(archive, source)
    tool_python = Path(plan.tool_python)
    candidate_root = output / "candidate"
    candidate_root.mkdir()
    reports: dict[str, Any] = {}
    for builder in plan.builders:
        if builder == "pyinstaller":
            run_checked(pyinstaller_command(source, candidate_root, tool_python))
            candidate = candidate_root / "SolidWritingPackage"
        else:
            run_checked(nuitka_command(source, candidate_root, tool_python, allow_downloads))
            candidate = candidate_root / "nuitka_out" / "run_solidwriting.dist"
        _copy_legal_root(source, candidate)
        audit = audit_candidate(candidate, builder)
        reports[builder] = audit.to_dict()
        reports[builder]["smoke"] = smoke(audit.executable, candidate)
    reports["repository_head"] = plan.head
    reports["release_authorized"] = False
    reports["public_release_state"] = "NO-GO"
    report_path = output / "native_package.json"
    report_path.write_text(
        json.dumps(reports, indent=2, sort_keys=True, ensure_ascii=False), encoding="utf-8"
    )
    reports["report"] = str(report_path)
    return reports


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    command = parser.add_subparsers(dest="command", required=True)

    plan = command.add_parser("plan", help="Resolve inputs; create no directories")
    plan.add_argument("--builder", choices=BUILDERS, nargs="+", default=["pyinstaller", "nuitka"])
    plan.add_argument("--root", type=Path, required=True)
    plan.add_argument("--tool-python", type=Path, default=Path(sys.executable))

    build = command.add_parser("build", help="Archive HEAD, build and audit candidates")
    build.add_argument("--builder", choices=[*BUILDERS, "both"], default="both")
    build.add_argument("--root", type=Path, required=True)
    build.add_argument("--tool-python", type=Path, default=Path(sys.executable))
    build.add_argument("--allow-network-downloads", action="store_true")

    audit = command.add_parser("audit", help="Audit an existing candidate directory")
    audit.add_argument("--root", type=Path, required=True)
    audit.add_argument("--kind", choices=BUILDERS, required=True)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.command == "plan":
            root = args.root.expanduser().resolve()
            if root == REPOSITORY_ROOT.resolve() or REPOSITORY_ROOT.resolve() in root.parents:
                raise PipelineError("root must not be inside repository")
            print(json.dumps(
                asdict(make_plan(tuple(args.builder), root, args.tool_python)),
                indent=2,
                ensure_ascii=False,
            ))
            return 0
        if args.command == "audit":
            report = audit_candidate(args.root.resolve(), args.kind).to_dict()
            print(json.dumps(report, indent=2, ensure_ascii=False))
            return 0
        root = resolve_output_root(args.root)
        builders = BUILDERS if args.builder == "both" else (args.builder,)
        report = build_and_report(
            make_plan(builders, root, args.tool_python), root, args.allow_network_downloads
        )
        print(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False))
        return 0
    except (AuditError, PipelineError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

if __name__ == '__main__':
    raise SystemExit(main())

