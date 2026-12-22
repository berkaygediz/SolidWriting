# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Local format parity measurement harness.

Runs owned synthetic fixtures through SolidWriting's layout/PDF pipeline and compares
page counts and 150 DPI rendered pages against:
- Reference word processor A COM automation (for ``.docx`` and ``.doc``)
- Reference word processor B headless CLI (for ``.odt``)

Usage:
    python tools/parity_measure.py
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.formats.docx import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.formats.odt import run_odt_import, write_odt
from solidwriting.formats.pdf import run_pdf_export
from solidwriting.model.document import Document


@dataclass(frozen=True, slots=True)
class ParityRow:
    fixture: str
    fmt: str
    reference: str
    sw_pages: int
    ref_pages: int | None
    mean_diff_pct: float | None
    note: str = ""


def _build_synthetic_suite() -> list[tuple[str, Document]]:
    # 1. Styled prose + headings + bold/italic
    b1 = DocumentBuilder.create()
    b1.paragraph("Quarterly Review", style={"bold": True, "font_size_px": 22.0})
    b1.paragraph("Standard body paragraph measuring line wrap, metrics, and paragraph spacing.")
    b1.paragraph(
        "Second paragraph with italic emphasis and consistent vertical rhythm across renderers.",
        style={"italic": True},
    )

    # 2. Multi-column table with header row
    b2 = DocumentBuilder.create()
    b2.paragraph("Regional Summary Table", style={"bold": True, "font_size_px": 18.0})
    b2.table(
        [
            ["Region", "Q1", "Q2", "Q3", "Q4"],
            ["North America", "120", "135", "142", "158"],
            ["Europe", "98", "104", "111", "119"],
            ["Asia Pacific", "84", "91", "99", "108"],
        ]
    )

    # 3. Multi-page document with explicit page breaks
    b3 = DocumentBuilder.create()
    b3.paragraph("Page One Title", style={"bold": True, "font_size_px": 20.0})
    b3.paragraph("Content belonging strictly to the first page.")
    b3.page_break()
    b3.paragraph("Page Two Title", style={"bold": True, "font_size_px": 20.0})
    b3.paragraph("Content belonging strictly to the second page.")

    return [
        ("01_styled_prose", b1.build()),
        ("02_table_grid", b2.build()),
        ("03_multipage_break", b3.build()),
    ]


def _find_soffice() -> str | None:
    found = shutil.which("soffice")
    if found:
        return found
    for cand in (
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    ):
        if Path(cand).is_file():
            return cand
    return None


def _pdf_page_count_and_diff(sw_pdf: Path, ref_pdf: Path) -> tuple[int, int, float | None]:
    import fitz

    d_sw = fitz.open(sw_pdf)
    d_ref = fitz.open(ref_pdf)
    try:
        n_sw = len(d_sw)
        n_ref = len(d_ref)
        common = min(n_sw, n_ref)
        if common == 0:
            return n_sw, n_ref, None
        diffs: list[float] = []
        mat = fitz.Matrix(150 / 72, 150 / 72)
        for i in range(common):
            p1 = d_sw[i].get_pixmap(matrix=mat, colorspace=fitz.csGRAY)
            p2 = d_ref[i].get_pixmap(matrix=mat, colorspace=fitz.csGRAY)
            w = min(p1.width, p2.width)
            h = min(p1.height, p2.height)
            b1 = p1.samples
            b2 = p2.samples
            s1 = p1.stride
            s2 = p2.stride
            changed = 0
            total = w * h
            for y in range(h):
                r1 = b1[y * s1 : y * s1 + w]
                r2 = b2[y * s2 : y * s2 + w]
                for a, b in zip(r1, r2, strict=False):
                    if abs(a - b) > 16:
                        changed += 1
            diffs.append(100.0 * changed / max(1, total))
        return n_sw, n_ref, sum(diffs) / len(diffs)
    finally:
        d_sw.close()
        d_ref.close()


def _word_convert(src: Path, dst_pdf: Path, dst_doc: Path | None = None) -> bool:
    ps = (
        "$w = New-Object -ComObject Word.Application; "
        "$w.Visible = $false; $w.DisplayAlerts = 0; "
        "try { "
        f"$d = $w.Documents.Open('{str(src)}', $false, $true); "
        f"$d.ExportAsFixedFormat('{str(dst_pdf)}', 17); "
        + (f"$d.SaveAs2('{str(dst_doc)}', 0); " if dst_doc is not None else "")
        + "$d.Close($false); "
        "} finally { $w.Quit(); }"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return proc.returncode == 0 and dst_pdf.is_file()


def _soffice_pdf(soffice: str, src: Path, out_dir: Path) -> Path | None:
    proc = subprocess.run(
        [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(out_dir), str(src)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    pdf_path = out_dir / (src.stem + ".pdf")
    return pdf_path if proc.returncode == 0 and pdf_path.is_file() else None


def measure_all() -> list[ParityRow]:
    rows: list[ParityRow] = []
    soffice = _find_soffice()
    with tempfile.TemporaryDirectory(prefix="sw_parity_") as td:
        tmp = Path(td)
        for name, doc in _build_synthetic_suite():
            # --- DOCX via Reference Writer A COM ---
            docx_path = tmp / f"{name}.docx"
            docx_res = write_docx(doc)
            docx_bytes = docx_res.bytes if hasattr(docx_res, "bytes") else docx_res
            docx_path.write_bytes(docx_bytes)
            rt_docx = run_import(docx_bytes).doc
            sw_docx_pdf = tmp / f"{name}_sw_docx.pdf"
            pdf_res = run_pdf_export(rt_docx)
            sw_docx_pdf.write_bytes(pdf_res.bytes if hasattr(pdf_res, "bytes") else pdf_res)

            ref_docx_pdf = tmp / f"{name}_word_docx.pdf"
            doc_path = tmp / f"{name}.doc"
            ok_word = _word_convert(docx_path, ref_docx_pdf, dst_doc=doc_path)
            if ok_word:
                n_sw, n_ref, diff = _pdf_page_count_and_diff(sw_docx_pdf, ref_docx_pdf)
                rows.append(ParityRow(name, "docx", "Reference Writer A (COM)", n_sw, n_ref, diff))
            else:
                rows.append(
                    ParityRow(
                        name,
                        "docx",
                        "Reference Writer A (COM)",
                        0,
                        None,
                        None,
                        "COM unavailable",
                    )
                )

            # --- DOC via Reference Writer A COM ---
            if doc_path.is_file():
                rt_doc = run_import(doc_path.read_bytes()).doc
                sw_doc_pdf = tmp / f"{name}_sw_doc.pdf"
                pdf_res2 = run_pdf_export(rt_doc)
                sw_doc_pdf.write_bytes(pdf_res2.bytes if hasattr(pdf_res2, "bytes") else pdf_res2)
                n_sw, n_ref, diff = _pdf_page_count_and_diff(sw_doc_pdf, ref_docx_pdf)
                rows.append(ParityRow(name, "doc", "Reference Writer A (COM)", n_sw, n_ref, diff))

            # --- ODT via Reference Writer B ---
            odt_path = tmp / f"{name}.odt"
            odt_res = write_odt(doc)
            odt_bytes = odt_res.bytes if hasattr(odt_res, "bytes") else odt_res
            odt_path.write_bytes(odt_bytes)
            rt_odt = run_odt_import(odt_bytes).doc
            sw_odt_pdf = tmp / f"{name}_sw_odt.pdf"
            pdf_res3 = run_pdf_export(rt_odt)
            sw_odt_pdf.write_bytes(pdf_res3.bytes if hasattr(pdf_res3, "bytes") else pdf_res3)
            if soffice is not None:
                lo_out = tmp / f"lo_{name}"
                lo_out.mkdir(exist_ok=True)
                ref_odt_pdf = _soffice_pdf(soffice, odt_path, lo_out)
                if ref_odt_pdf is not None:
                    n_sw, n_ref, diff = _pdf_page_count_and_diff(sw_odt_pdf, ref_odt_pdf)
                    rows.append(ParityRow(name, "odt", "Reference Writer B", n_sw, n_ref, diff))
                else:
                    rows.append(
                        ParityRow(
                            name,
                            "odt",
                            "Reference Writer B",
                            0,
                            None,
                            None,
                            "reference CLI failed",
                        )
                    )
            else:
                rows.append(
                    ParityRow(
                        name,
                        "odt",
                        "Reference Writer B",
                        0,
                        None,
                        None,
                        "reference CLI not found",
                    )
                )
    return rows


def main() -> None:
    rows = measure_all()
    print("| Fixture | Format | Reference | SW Pages | Ref Pages | 150 DPI Diff % | Note |")
    print("| --- | --- | --- | ---: | ---: | ---: | --- |")
    for r in rows:
        ref_p = "-" if r.ref_pages is None else str(r.ref_pages)
        diff_s = "-" if r.mean_diff_pct is None else f"{r.mean_diff_pct:.2f}%"
        print(
            f"| {r.fixture} | {r.fmt} | {r.reference} "
            f"| {r.sw_pages} | {ref_p} | {diff_s} | {r.note} |"
        )


if __name__ == "__main__":
    main()
