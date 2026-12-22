# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Measure owned synthetic ODT fixtures with a reference word processor and SolidWriting.

Run ``python -m tools.odt_reference_measure --reference-cli PATH --output DIR``.
On Windows, point ``--reference-cli`` at a ``.com`` console launcher so
console output, including the version, is available to the subprocess.
Each invocation creates a new directory containing its inputs, PDFs and report.
This is a scoped measurement, not an interoperability or parity certification.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import struct
import subprocess
import tempfile
import zlib
from dataclasses import asdict, replace
from pathlib import Path

import pymupdf as fitz
from unified_libs.math.mathml.parse import parse_mathml

from solidwriting.formats.export_pipeline import run_export
from solidwriting.formats.odt import run_odt_import
from solidwriting.formats.pdf.render_pdf import run_pdf_export
from solidwriting.model.document import (
    CharStyle,
    Document,
    EquationBlock,
    ImageAnchor,
    ImageBlock,
    InlineImage,
    PageMargins,
    Paragraph,
    ParaListRef,
    ParaStyle,
    Run,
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
from solidwriting.model.lists import bullet_list_definition

REQUESTED_FONT = "Georgia"
REQUESTED_SIZE_PT = 12.0
FONT_MARKER = "Font sample Hamburg 0123456789"
BAND_MARKERS = ("Header marker", "Body marker", "Footer marker")
TABLE_IMAGE_MARKERS = ("Table header", "Table cell", "After inline image")
EQUATION_MARKERS = ("Before equation", "After equation")
SHAPE_MARKERS = ("Custom shape body", "After shape")
FLOATING_IMAGE_MARKERS = ("Floating image context",)
LIST_NOTE_MARKERS = ("Bullet item one", "Bullet item two", "Linked text")
ROUTE_SOLID = "owned ODT -> SolidWriting ODT import -> SolidWriting PDF"
ROUTE_REFERENCE = "owned ODT -> reference writer PDF"


def _synthetic_png(width: int = 72, height: int = 48) -> bytes:
    """Create a deterministic solid-color RGB PNG without external libraries."""
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    row = b"\x00" + bytes((40, 120, 200)) * width
    raw = zlib.compress(row * height)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", raw)
        + chunk(b"IEND", b"")
    )


def _paragraph(name: str, text: str) -> Paragraph:
    char = CharStyle(
        font_family=REQUESTED_FONT,
        font_size_px=16,
        bold=False,
        italic=False,
        underline=False,
        strikethrough=False,
        color="#000",
    )
    para = ParaStyle(
        align="left",
        line_height=1.2,
        space_before_px=0,
        space_after_px=0,
        indent_first_line_px=0,
        indent_left_px=0,
    )
    return Paragraph(id=name, revision=0, runs=(Run(text, char),), style=para)


def fixtures() -> dict[str, Document]:
    """Build font, page-band, and table/inline-image geometry samples."""
    section = SectionProps(
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
    )
    font = Document(section=section, blocks=(_paragraph("font", FONT_MARKER),))
    bands = Document(
        section=replace(
            section,
            header_distance_px=40,
            footer_distance_px=40,
            header=(_paragraph("header", BAND_MARKERS[0]),),
            footer=(_paragraph("footer", BAND_MARKERS[2]),),
        ),
        blocks=(_paragraph("body", BAND_MARKERS[1]),),
    )
    png = _synthetic_png()
    src = f"synthetic-media:{sha256(png)}"
    img_char = CharStyle(
        font_family=REQUESTED_FONT,
        font_size_px=16,
        bold=False,
        italic=False,
        underline=False,
        strikethrough=False,
        color="#000",
        inline_image=InlineImage(src=src, width_px=96.0, height_px=64.0),
    )
    img_para = Paragraph(
        id="inline_img",
        revision=0,
        runs=(Run("\uFFFC", img_char),),
        style=ParaStyle(
            align="left",
            line_height=1.15,
            space_before_px=0,
            space_after_px=8,
            indent_first_line_px=0,
            indent_left_px=0,
            text_alignment="top",
        ),
    )
    table = TableBlock(
        id="tbl",
        revision=0,
        col_fractions=(0.5, 0.5),
        rows=(
            TableRow(
                cells=(
                    TableCell(
                        id="c00",
                        blocks=(_paragraph("th0", TABLE_IMAGE_MARKERS[0]),),
                    ),
                    TableCell(
                        id="c01",
                        blocks=(_paragraph("th1", "Column B"),),
                    ),
                ),
            ),
            TableRow(
                cells=(
                    TableCell(
                        id="c10",
                        blocks=(_paragraph("td0", TABLE_IMAGE_MARKERS[1]),),
                    ),
                    TableCell(
                        id="c11",
                        blocks=(_paragraph("td1", "Value B"),),
                    ),
                ),
            ),
        ),
    )
    table_and_image = Document(
        section=section,
        blocks=(
            table,
            img_para,
            _paragraph("after_img", TABLE_IMAGE_MARKERS[2]),
        ),
    )
    equation_doc = Document(
        section=section,
        blocks=(
            _paragraph("eq_before", EQUATION_MARKERS[0]),
            EquationBlock(
                id="eq0",
                revision=0,
                equation=parse_mathml(
                    '<math xmlns="http://www.w3.org/1998/Math/MathML" display="block">'
                    "<mfrac><mrow><mi>a</mi><mo>+</mo><mi>b</mi></mrow><mi>c</mi></mfrac>"
                    "</math>"
                ),
            ),
            _paragraph("eq_after", EQUATION_MARKERS[1]),
        ),
    )
    shapes_and_textbox = Document(
        section=section,
        blocks=(
            ShapeBlock(
                id="cs0",
                revision=0,
                geometry=ShapeGeometry("rect"),
                width_px=216.0,
                height_px=96.0,
                align="left",
                fill=ShapeFillSolid("#d9ead3"),
                stroke=ShapeStrokeSolid("#38761d", 1.5),
                text=ShapeTextBody(
                    blocks=(_paragraph("csp0", SHAPE_MARKERS[0]),),
                    vertical_anchor="t",
                    insets_px=(14.4, 9.6, 14.4, 9.6),
                ),
                space_before_px=0.0,
                space_after_px=12.0,
            ),
            _paragraph("after_shape", SHAPE_MARKERS[1]),
        ),
    )
    floating_images = Document(
        section=section,
        blocks=(
            ImageBlock(
                id="fimg_page",
                revision=0,
                src=src,
                width_px=96.0,
                height_px=64.0,
                align="left",
                wrap="square",
                anchor=ImageAnchor(
                    behind=False,
                    offset_x_px=288.0,
                    offset_y_px=192.0,
                    rel_from_h="page",
                    rel_from_v="page",
                ),
            ),
            _paragraph("fimg_ctx", FLOATING_IMAGE_MARKERS[0]),
        ),
    )
    list_style = ParaStyle(
        align="left",
        line_height=1.2,
        space_before_px=0,
        space_after_px=4,
        indent_first_line_px=0,
        indent_left_px=0,
        list=ParaListRef(list_id="bullets", level=0),
    )
    link_char = CharStyle(
        font_family=REQUESTED_FONT,
        font_size_px=16,
        bold=False,
        italic=False,
        underline=True,
        strikethrough=False,
        color="#1155cc",
        link="https://example.invalid/solidwriting",
    )
    list_char = CharStyle(REQUESTED_FONT, 16, False, False, False, False, "#000")
    lists_and_notes = Document(
        section=section,
        blocks=(
            Paragraph("li1", 0, (Run(LIST_NOTE_MARKERS[0], list_char),), list_style),
            Paragraph("li2", 0, (Run(LIST_NOTE_MARKERS[1], list_char),), list_style),
            Paragraph(
                "lnk",
                0,
                (Run(LIST_NOTE_MARKERS[2], link_char),),
                ParaStyle("left", 1.2, 0, 0, 0, 0),
            ),
        ),
        lists={"bullets": bullet_list_definition("bullets", "•")},
    )
    return {
        "font": font,
        "bands": bands,
        "table_and_image": table_and_image,
        "equation": equation_doc,
        "shapes_and_textbox": shapes_and_textbox,
        "floating_images": floating_images,
        "lists_and_notes": lists_and_notes,
    }


def fixture_images() -> dict[str, bytes]:
    """Return image bytes referenced by the owned synthetic fixtures."""
    png = _synthetic_png()
    return {f"synthetic-media:{sha256(png)}": png}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def inspect_pdf(data: bytes, markers: tuple[str, ...]) -> dict:
    """Collect page sizes and exact marker spans in PDF points.

    Width is the span bounding-box width, not glyph advance. Origin is the PDF
    text origin (baseline). Missing or split markers remain visible as empty
    results; no coordinates are silently inferred from unrelated text.
    """
    pages = []
    images: list[dict] = []
    found: dict[str, list[dict]] = {marker: [] for marker in markers}
    with fitz.open(stream=data, filetype="pdf") as pdf:
        for index, page in enumerate(pdf):
            pages.append({"width_pt": page.rect.width, "height_pt": page.rect.height})
            if hasattr(page, "get_image_info"):
                for img in page.get_image_info():
                    images.append(
                        {
                            "page": index + 1,
                            "bbox_pt": list(img["bbox"]),
                        }
                    )
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    for span in line["spans"]:
                        for marker in markers:
                            if marker in span["text"]:
                                bbox = list(span["bbox"])
                                font = span.get("font")
                                size = span.get("size")
                                # PDF subset prefixes and aliases make this a name
                                # comparison, not proof of font identity.
                                font_name = font.split("+", 1)[-1] if font else None
                                font_status = (
                                    "unknown"
                                    if not font_name
                                    else "matches_requested_name"
                                    if font_name.casefold() == REQUESTED_FONT.casefold()
                                    else "different_pdf_name"
                                )
                                size_status = (
                                    "unknown"
                                    if size is None
                                    else "matches_requested"
                                    if abs(size - REQUESTED_SIZE_PT) <= 0.01
                                    else "different"
                                )
                                found[marker].append(
                                    {
                                        "page": index + 1,
                                        "text": span["text"],
                                        "bbox_pt": bbox,
                                        "width_pt": bbox[2] - bbox[0],
                                        "origin_pt": list(span["origin"])
                                        if span.get("origin") is not None
                                        else None,
                                        "actual_pdf_font": font,
                                        "font_name_status": font_status,
                                        "font_size_pt": size,
                                        "font_size_status": size_status,
                                    }
                                )
    return {
        "page_count": len(pages),
        "pages": pages,
        "images": images,
        "markers": found,
        "marker_status": {
            marker: "found" if spans else "missing_or_split"
            for marker, spans in found.items()
        },
    }


def compare_pdf_pixels(
    solid_pdf: bytes,
    reference_pdf: bytes,
    *,
    dpi: int = 150,
    channel_tolerance: int = 8,
) -> dict:
    """Compare rendered RGB pixels page-by-page at matched DPI."""
    try:
        sw_doc = fitz.open(stream=solid_pdf, filetype="pdf")
        ref_doc = fitz.open(stream=reference_pdf, filetype="pdf")
    except Exception as exc:
        return {"dpi": dpi, "status": f"unavailable:{type(exc).__name__}", "pages": []}
    with sw_doc, ref_doc:
        if len(sw_doc) != len(ref_doc):
            return {
                "dpi": dpi,
                "status": "page_count_mismatch",
                "solidwriting_pages": len(sw_doc),
                "reference_pages": len(ref_doc),
                "pages": [],
            }
        pages: list[dict] = []
        for idx, (sw_page, ref_page) in enumerate(zip(sw_doc, ref_doc, strict=True)):
            sw_pix = sw_page.get_pixmap(dpi=dpi, colorspace=fitz.csRGB)
            ref_pix = ref_page.get_pixmap(dpi=dpi, colorspace=fitz.csRGB)
            if (sw_pix.width, sw_pix.height) != (ref_pix.width, ref_pix.height):
                pages.append(
                    {
                        "page": idx + 1,
                        "status": "size_mismatch",
                        "solidwriting_px": [sw_pix.width, sw_pix.height],
                        "reference_px": [ref_pix.width, ref_pix.height],
                    }
                )
                continue
            total = sw_pix.width * sw_pix.height
            a = sw_pix.samples
            b = ref_pix.samples
            diff = 0
            for offset in range(0, len(a), 3):
                if (
                    abs(a[offset] - b[offset]) > channel_tolerance
                    or abs(a[offset + 1] - b[offset + 1]) > channel_tolerance
                    or abs(a[offset + 2] - b[offset + 2]) > channel_tolerance
                ):
                    diff += 1
            pages.append(
                {
                    "page": idx + 1,
                    "status": "compared",
                    "width_px": sw_pix.width,
                    "height_px": sw_pix.height,
                    "total_pixels": total,
                    "differing_pixels": diff,
                    "differing_pct": round((diff / total) * 100.0, 4) if total else 0.0,
                }
            )
        return {"dpi": dpi, "status": "ok", "pages": pages}


class MediaCollector:
    """Keep imported image bytes keyed by the src returned to the importer."""

    def __init__(self) -> None:
        self.images: dict[str, bytes] = {}

    def add(self, bytes: bytes, mime: str) -> str:
        src = f"synthetic-media:{sha256(bytes)}"
        self.images[src] = bytes
        return src


def measure(reference_cli: Path, output: Path) -> Path:
    """Write one isolated run and return the report path."""
    output.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="odt-reference-", dir=output)).resolve()
    version = subprocess.run(
        [str(reference_cli), "--version"], capture_output=True, text=True, check=True, timeout=60
    )
    report: dict = {
        "scope": "Synthetic fixtures only; measurements do not establish parity.",
        "platform": platform.platform(),
        "reference_version": version.stdout.strip(),
        "reference_version_status": "reported" if version.stdout.strip() else "empty",
        "reference_version_note": (
            "If version output is empty on Windows, use the .com console shim "
            "instead of the .exe launcher."
        ),
        "version_stderr": version.stderr,
        "requested_font": REQUESTED_FONT,
        "requested_size_pt": REQUESTED_SIZE_PT,
        "font_caveat": (
            "PDF font names are reported by PyMuPDF and may be subset or alias names; "
            "font substitution and differing glyph metrics confound geometry. "
            "Span width is bounding-box width, not advance width. A different PDF "
            "name does not prove substitution; matching names do not "
            "prove identical font files. Geometry is not a font-independent verdict."
        ),
        "fixtures": {},
    }
    export_images = fixture_images()
    for name, doc in fixtures().items():
        folder = run / name
        folder.mkdir()
        source = (
            run_export(doc, "odt", images=export_images)
            if name in ("table_and_image", "floating_images")
            else run_export(doc, "odt")
        )
        odt = folder / f"{name}.odt"
        odt.write_bytes(source.bytes)
        profile = folder / "lo-profile"
        reference_dir = folder / "reference"
        reference_dir.mkdir()
        command = [
            str(reference_cli),
            f"-env:UserInstallation={profile.as_uri()}",
            "--headless",
            "--convert-to",
            "pdf",
            "--outdir",
            str(reference_dir),
            str(odt),
        ]
        conversion = subprocess.run(
            command, capture_output=True, text=True, check=True, timeout=120
        )
        reference_pdf = (reference_dir / f"{name}.pdf").read_bytes()
        collector = MediaCollector()
        imported = run_odt_import(source.bytes, media_collector=collector)
        solid = run_pdf_export(imported.doc, images=collector.images)
        (folder / "solidwriting.pdf").write_bytes(solid.bytes)
        marker_map: dict[str, tuple[str, ...]] = {
            "font": (FONT_MARKER,),
            "bands": BAND_MARKERS,
            "table_and_image": TABLE_IMAGE_MARKERS,
            "equation": EQUATION_MARKERS,
            "shapes_and_textbox": SHAPE_MARKERS,
            "floating_images": FLOATING_IMAGE_MARKERS,
            "lists_and_notes": LIST_NOTE_MARKERS,
        }
        kind_map: dict[str, str] = {
            "font": "font",
            "bands": "band_geometry",
            "table_and_image": "table_and_image_geometry",
            "equation": "equation_geometry",
            "shapes_and_textbox": "shape_geometry",
            "floating_images": "floating_image_geometry",
            "lists_and_notes": "list_and_link_geometry",
        }
        markers = marker_map[name]
        measurement_kind = kind_map[name]
        report["fixtures"][name] = {
            "requested_font": REQUESTED_FONT,
            "input_sha256": sha256(source.bytes),
            "input_file": str(odt.relative_to(run)),
            "odt_export_warnings": [asdict(w) for w in source.warnings],
            "odt_import_warnings": [asdict(w) for w in imported.warnings],
            "solidwriting_pdf_warnings": [asdict(w) for w in solid.warnings],
            "reference_stdout": conversion.stdout,
            "reference_stderr": conversion.stderr,
            "measurement_kind": measurement_kind,
            "pixel_comparison": compare_pdf_pixels(solid.bytes, reference_pdf),
            "routes": {
                "solidwriting": {
                    "route": ROUTE_SOLID,
                    "pdf_sha256": sha256(solid.bytes),
                    "pdf_file": f"{name}/solidwriting.pdf",
                    "measurement": inspect_pdf(solid.bytes, markers),
                },
                "reference": {
                    "route": ROUTE_REFERENCE,
                    "pdf_sha256": sha256(reference_pdf),
                    "pdf_file": f"{name}/reference/{name}.pdf",
                    "measurement": inspect_pdf(reference_pdf, markers),
                },
            },
        }
    report_path = run / "report.json"
    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return report_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--reference-cli",
        type=Path,
        required=True,
        help=(
            "Path to the reference office-suite headless CLI executable "
            "(use the .com console shim on Windows)"
        ),
    )
    parser.add_argument(
        "--output", type=Path, required=True, help="Parent for unique run directory"
    )
    args = parser.parse_args()
    print(measure(args.reference_cli.resolve(), args.output))


if __name__ == "__main__":
    main()
