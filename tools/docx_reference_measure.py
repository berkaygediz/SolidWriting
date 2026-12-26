# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Reference word-processor COM measurement harness for owned synthetic DOCX/DOC fixtures.

Safety invariants:
- Never touches AutoRecovery (.asd) directories or user documents.
- Never kills or enumerates existing word-processor processes.
- Opens only newly created temporary synthetic fixtures with ReadOnly=True and
  AddToRecentFiles=False, exports PDF via ExportAsFixedFormat, and closes only
  the document and COM instance it created (SaveChanges=0).
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import platform
import subprocess
import tempfile
from dataclasses import asdict, replace
from pathlib import Path

from unified_libs.math.mathml.parse import parse_mathml

from solidwriting.formats.docx.pipeline import RunImportOpts, run_import
from solidwriting.formats.export_pipeline import run_export
from solidwriting.formats.pdf.render_pdf import run_pdf_export
from solidwriting.model.document import (
    CharStyle,
    Document,
    EquationBlock,
    ImageAnchor,
    ImageBlock,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionBreak,
    SectionProps,
    ShapeBlock,
    ShapeFillSolid,
    ShapeGeometry,
    ShapeStrokeSolid,
    ShapeTextBody,
    TableBlock,
    TableCell,
    TableRow,
)
from tools.odt_reference_measure import (
    _synthetic_png,
    compare_pdf_pixels,
    inspect_pdf,
)

ROUTE_SOLID_DOCX = "owned DOCX -> SolidWriting DOCX import -> SolidWriting PDF"
ROUTE_REFERENCE_DOCX = "owned DOCX -> reference writer COM PDF"
ROUTE_SOLID_DOC = "reference-saved DOC -> SolidWriting DOC import -> SolidWriting PDF"

_REFERENCE_COM_PS = r"""
param(
    [Parameter(Mandatory=$true)][string]$ComProgId,
    [Parameter(Mandatory=$true)][string]$InputPath,
    [Parameter(Mandatory=$true)][string]$PdfPath,
    [string]$DocOutPath = ""
)
$ErrorActionPreference = "Stop"
$app = $null
$doc = $null
try {
    $app = New-Object -ComObject $ComProgId
    $app.Visible = $false
    $app.DisplayAlerts = 0
    $ver = "$($app.Version) (Build $($app.Build))"
    $doc = $app.Documents.Open($InputPath, $false, $true, $false)
    $doc.ExportAsFixedFormat($PdfPath, 17)
    if ($DocOutPath -ne "") {
        $doc.SaveAs([ref]$DocOutPath, [ref]0)
    }
    Write-Output "REFERENCE_VERSION=$ver"
} finally {
    if ($doc -ne $null) {
        try { $doc.Close(0) } catch {}
    }
    if ($app -ne $null) {
        try {
            $sc = 0
            $app.Quit([ref]$sc)
        } catch {}
    }
}
"""


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _para(pid: str, text: str, *, font: str = "Calibri", size_px: float = 16.0) -> Paragraph:
    return Paragraph(
        id=pid,
        revision=0,
        runs=(
            Run(
                text,
                CharStyle(
                    font_family=font,
                    font_size_px=size_px,
                    bold=False,
                    italic=False,
                    underline=False,
                    strikethrough=False,
                    color="#000000",
                ),
            ),
        ),
        style=ParaStyle(
            align="left",
            line_height=1.15,
            space_before_px=0.0,
            space_after_px=8.0,
            indent_first_line_px=0.0,
            indent_left_px=0.0,
        ),
    )


def docx_fixtures() -> dict[str, tuple[Document, tuple[str, ...]]]:
    """Owned synthetic DOCX fixtures for reference word-processor COM comparison."""
    section = SectionProps(
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
    )
    png = _synthetic_png()
    src = f"synthetic-media:{sha256(png)}"

    typography = Document(
        section=section,
        blocks=(
            _para("t1", "Typography line one Calibri 12pt 0123456789"),
            _para("t2", "Typography line two Arial 12pt 0123456789", font="Arial"),
        ),
    )
    table_doc = Document(
        section=section,
        blocks=(
            TableBlock(
                id="wtbl",
                revision=0,
                col_fractions=(0.5, 0.5),
                rows=(
                    TableRow(
                        cells=(
                            TableCell(id="wc00", blocks=(_para("wp00", "Header A"),)),
                            TableCell(id="wc01", blocks=(_para("wp01", "Header B"),)),
                        )
                    ),
                    TableRow(
                        cells=(
                            TableCell(id="wc10", blocks=(_para("wp10", "Cell A1"),)),
                            TableCell(id="wc11", blocks=(_para("wp11", "Cell B1"),)),
                        )
                    ),
                ),
            ),
            _para("wafter", "After reference table"),
        ),
    )
    equation_doc = Document(
        section=section,
        blocks=(
            _para("weq_pre", "Quadratic formula:"),
            EquationBlock(
                id="weq0",
                revision=0,
                equation=parse_mathml(
                    '<math xmlns="http://www.w3.org/1998/Math/MathML" display="block">'
                    "<mi>x</mi><mo>=</mo>"
                    "<mfrac><mrow><mo>-</mo><mi>b</mi><mo>\u00b1</mo>"
                    "<msqrt><mrow><msup><mi>b</mi><mn>2</mn></msup>"
                    "<mo>-</mo><mn>4</mn><mi>a</mi><mi>c</mi></mrow></msqrt>"
                    "</mrow><mrow><mn>2</mn><mi>a</mi></mrow></mfrac>"
                    "</math>"
                ),
            ),
            _para("weq_post", "End of formula."),
        ),
    )
    shape_doc = Document(
        section=section,
        blocks=(
            ShapeBlock(
                id="wsh0",
                revision=0,
                geometry=ShapeGeometry("rect"),
                width_px=216.0,
                height_px=96.0,
                align="left",
                fill=ShapeFillSolid("#d9ead3"),
                stroke=ShapeStrokeSolid("#38761d", 1.5),
                text=ShapeTextBody(
                    blocks=(_para("wsp0", "WPS textbox body"),),
                    vertical_anchor="ctr",
                    insets_px=(14.4, 9.6, 14.4, 9.6),
                ),
            ),
            _para("wsh_post", "After WPS textbox."),
        ),
    )
    floating_doc = Document(
        section=section,
        blocks=(
            ImageBlock(
                id="wimg0",
                revision=0,
                src=src,
                width_px=96.0,
                height_px=64.0,
                align="left",
                wrap="square",
                anchor=ImageAnchor(
                    behind=False,
                    offset_x_px=288.0,
                    offset_y_px=144.0,
                    rel_from_h="page",
                    rel_from_v="page",
                ),
            ),
            _para("wimg_post", "Floating image anchor paragraph."),
        ),
    )
    section_mid = Document(
        section=replace(
            section,
            header_distance_px=40,
            footer_distance_px=40,
            header=(_para("wh_s1", "SECTION 1 HEADER"),),
            footer=(_para("wf_s1", "SECTION 1 FOOTER"),),
        ),
        blocks=(
            Paragraph(
                id="ws1_p1",
                revision=0,
                runs=(
                    Run(
                        "Section 1 body",
                        CharStyle("Calibri", 16, False, False, False, False, "#000000"),
                    ),
                ),
                style=ParaStyle(
                    align="left",
                    line_height=1.15,
                    space_before_px=0,
                    space_after_px=8,
                    indent_first_line_px=0,
                    indent_left_px=0,
                    section_break=SectionBreak(
                        type="nextPage",
                        props=replace(
                            section,
                            header_distance_px=40,
                            footer_distance_px=40,
                            header=(_para("wh_s2", "SECTION 2 HEADER"),),
                            footer=(_para("wf_s2", "SECTION 2 FOOTER"),),
                        ),
                    ),
                ),
            ),
            _para("ws2_p1", "Section 2 body"),
        ),
    )
    return {
        "typography": (typography, ("Typography line one", "Typography line two")),
        "table": (table_doc, ("Header A", "Cell A1", "After reference table")),
        "equation": (equation_doc, ("Quadratic formula:", "End of formula.")),
        "shape": (shape_doc, ("WPS textbox body", "After WPS textbox.")),
        "floating_image": (floating_doc, ("Floating image anchor paragraph.",)),
        "mid_section_bands": (
            section_mid,
            ("SECTION 1 HEADER", "SECTION 2 HEADER", "Section 1 body", "Section 2 body"),
        ),
    }


def docx_fixture_images() -> dict[str, bytes]:
    png = _synthetic_png()
    return {f"synthetic-media:{sha256(png)}": png}


def run_reference_com_export(
    input_path: Path,
    pdf_path: Path,
    *,
    doc_out_path: Path | None = None,
    com_prog_id: str | None = None,
) -> str:
    """Export one temporary fixture to PDF (and optional .doc) via isolated reference COM."""
    import os

    prog_id = (com_prog_id or os.environ.get("SOLIDWRITING_REFERENCE_COM_PROGID", "")).strip()
    if not prog_id:
        raise ValueError(
            "Pass --reference-com-progid or set SOLIDWRITING_REFERENCE_COM_PROGID."
        )
    script_path = input_path.parent / "reference_com_export.ps1"
    script_path.write_text(_REFERENCE_COM_PS, encoding="utf-8")
    cmd = [
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(script_path),
        "-ComProgId",
        prog_id,
        "-InputPath",
        str(input_path),
        "-PdfPath",
        str(pdf_path),
    ]
    if doc_out_path is not None:
        cmd.extend(["-DocOutPath", str(doc_out_path)])
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=120)
    for line in proc.stdout.splitlines():
        if line.startswith("REFERENCE_VERSION="):
            return line.split("=", 1)[1].strip()
    return ""


def measure(
    output: Path,
    *,
    include_doc_binary: bool = False,
    com_prog_id: str | None = None,
) -> Path:
    """Run all synthetic DOCX fixtures through reference COM and SolidWriting."""
    output.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="docx-reference-", dir=output)).resolve()
    images = docx_fixture_images()
    report: dict = {
        "scope": "Owned synthetic DOCX/DOC fixtures only; not a general parity claim.",
        "platform": platform.platform(),
        "reference_version": "",
        "fixtures": {},
    }
    for name, (doc, markers) in docx_fixtures().items():
        folder = run / name
        folder.mkdir()
        exported = run_export(doc, "docx", images=images)
        docx_path = folder / f"{name}.docx"
        docx_path.write_bytes(exported.bytes)
        reference_pdf_path = folder / f"{name}_reference.pdf"
        doc_out_path = (
            (folder / f"{name}.doc")
            if include_doc_binary and name in ("typography", "table")
            else None
        )
        export_kwargs: dict = {"doc_out_path": doc_out_path}
        if com_prog_id is not None:
            export_kwargs["com_prog_id"] = com_prog_id
        reference_ver = run_reference_com_export(
            docx_path, reference_pdf_path, **export_kwargs
        )
        if reference_ver and not report["reference_version"]:
            report["reference_version"] = reference_ver
        reference_pdf = reference_pdf_path.read_bytes()

        imp = run_import(exported.bytes, opts=RunImportOpts(collect_media_bytes=True))
        sw_images = dict(images)
        for m in imp.media:
            sw_images[m.src] = m.bytes
        for b in getattr(imp.doc, "blocks", ()):
            src_val = getattr(b, "src", None)
            if isinstance(src_val, str) and src_val.startswith("data:") and ";base64," in src_val:
                sw_images[src_val] = base64.b64decode(src_val.split(";base64,", 1)[1])
        sw_pdf = run_pdf_export(imp.doc, images=sw_images).bytes
        (folder / f"{name}_solidwriting.pdf").write_bytes(sw_pdf)

        entry: dict = {
            "input_sha256": sha256(exported.bytes),
            "docx_export_warnings": [asdict(w) for w in exported.warnings],
            "docx_import_warnings": [asdict(w) for w in imp.warnings],
            "pixel_comparison": compare_pdf_pixels(sw_pdf, reference_pdf),
            "routes": {
                "solidwriting": {
                    "route": ROUTE_SOLID_DOCX,
                    "pdf_sha256": sha256(sw_pdf),
                    "measurement": inspect_pdf(sw_pdf, markers),
                },
                "reference": {
                    "route": ROUTE_REFERENCE_DOCX,
                    "pdf_sha256": sha256(reference_pdf),
                    "measurement": inspect_pdf(reference_pdf, markers),
                },
            },
        }
        if doc_out_path is not None and doc_out_path.exists():
            doc_bytes = doc_out_path.read_bytes()
            doc_imp = run_import(doc_bytes)
            doc_sw_pdf = run_pdf_export(doc_imp.doc, images=sw_images).bytes
            (folder / f"{name}_doc_solidwriting.pdf").write_bytes(doc_sw_pdf)
            entry["doc_binary"] = {
                "doc_sha256": sha256(doc_bytes),
                "doc_import_warnings": [asdict(w) for w in doc_imp.warnings],
                "pixel_comparison": compare_pdf_pixels(doc_sw_pdf, reference_pdf),
                "measurement": inspect_pdf(doc_sw_pdf, markers),
            }
        report["fixtures"][name] = entry

    report_path = run / "report.json"
    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return report_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--include-doc-binary", action="store_true")
    parser.add_argument("--reference-com-progid", default=None)
    args = parser.parse_args(argv)
    print(
        measure(
            args.output,
            include_doc_binary=args.include_doc_binary,
            com_prog_id=args.reference_com_progid,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
