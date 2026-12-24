# -*- mode: python ; coding: utf-8 -*-
"""Production PyInstaller one-folder specification for SolidWriting desktop.

Version metadata (A26) is read from the root ``VERSION`` file. The canonical
frozen output is ``dist/SolidWriting/SolidWriting.exe`` with the six root legal
files, ``VERSION`` and the Qt LGPL source offer staged beside the executable;
fonts ship as 29 TTF + 11 license files. 2.1.0 non-Store artifacts are
unsigned (A35).
"""

import shutil
import tempfile
from pathlib import Path

ROOT = Path(SPECPATH).resolve().parents[2]
LEGAL_ROOT_FILES = (
    "LICENSE",
    "LICENSE.PYTHON",
    "NOTICE",
    "THIRD_PARTY_NOTICES.md",
    "COPYING",
    "COPYING.LESSER",
)
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
VERSION_PARTS = tuple(int(part) for part in VERSION.split(".")) + (0,)
FONT_DIR = ROOT / "solidwriting" / "assets" / "fonts"

datas = [
    (str(FONT_DIR), "solidwriting/assets/fonts"),
    (str(ROOT / "solidwriting" / "assets" / "icon.png"), "solidwriting/assets"),
    (str(ROOT / "branding" / "icon.ico"), "branding"),
    (str(ROOT / "branding" / "icon.png"), "branding"),
    (str(ROOT / "branding" / "icon.svg"), "branding"),
    (str(ROOT / "VERSION"), "."),
    (str(ROOT / "QT_LGPL_SOURCE_OFFER.md"), "."),
]
for legal_name in LEGAL_ROOT_FILES:
    datas.append((str(ROOT / legal_name), "."))

version_file = Path(tempfile.gettempdir()) / f"solidwriting-{VERSION}-version.txt"
version_file.write_text(
    """VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=%r,
    prodvers=%r,
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '040904B0',
        [
          StringStruct('CompanyName', 'Berkay Gediz'),
          StringStruct(
              'FileDescription',
              'Local-first desktop and mobile word processor for DOCX, ODT, RTF, Markdown, HTML and PDF.',
          ),
          StringStruct('FileVersion', %r),
          StringStruct('InternalName', 'SolidWriting'),
          StringStruct('LegalCopyright', 'Copyright 2026 Berkay Gediz and SolidWriting contributors'),
          StringStruct('OriginalFilename', 'SolidWriting.exe'),
          StringStruct('ProductName', 'SolidWriting'),
          StringStruct('ProductVersion', %r),
        ]
      )
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
    % (VERSION_PARTS, VERSION_PARTS, VERSION, VERSION),
    encoding="utf-8",
)

block_cipher = None

a = Analysis(
    [str(ROOT / "run_solidwriting.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=[
        "unified_libs.xml",
        "unified_libs.xml.nodes",
        "unified_libs.cfb",
        "unified_libs.odttf",
        "unified_libs.table_formula",
        "unified_libs.unicode_text",
        "unified_libs.math",
        "unified_libs.math.mathml",
        "unified_libs.textprep",
        "unified_libs.hyphenation",
        "unified_libs.msdoc",
        "unified_libs.ooxml",
        "unified_libs.ooxml.wml",
        "unified_libs.opc",
        "solidwriting.formats.doc",
        "solidwriting.formats.docx",
        "solidwriting.formats.odt",
        "solidwriting.formats.rtf",
        "solidwriting.formats.markdown",
        "solidwriting.formats.html",
        "solidwriting.formats.pdf",
        "unified_libs.ooxml_crypto",
        "solidwriting.formats.builder",
        "solidwriting.formats.recalc",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "pytest",
        "mypy",
        "ruff",
        "numpy",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SolidWriting",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=True,
    icon=str(ROOT / "branding" / "icon.ico"),
    version=str(version_file),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    name="SolidWriting",
)
# PyInstaller 6 puts datas under _internal; stage the legal root files and
# VERSION beside SolidWriting.exe for the installer and package audit contract.
_dist_root = Path(DISTPATH) / "SolidWriting"
for legal_name in LEGAL_ROOT_FILES:
    shutil.copy2(ROOT / legal_name, _dist_root / legal_name)
shutil.copy2(ROOT / "VERSION", _dist_root / "VERSION")
shutil.copy2(
    ROOT / "QT_LGPL_SOURCE_OFFER.md",
    _dist_root / "QT_LGPL_SOURCE_OFFER.md",
)
