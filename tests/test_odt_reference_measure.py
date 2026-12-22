# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Unit tests for the owned ODT reference measurement harness."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from tools import odt_reference_measure as harness


def test_odt_reference_harness_fixture_categories_and_bands_are_separate() -> None:
    fixtures = harness.fixtures()
    assert set(fixtures) == {
        "font",
        "bands",
        "table_and_image",
        "equation",
        "shapes_and_textbox",
        "floating_images",
        "lists_and_notes",
    }
    assert fixtures["font"].section.header is None
    assert fixtures["bands"].section.header is not None
    assert fixtures["bands"].section.footer is not None
    assert fixtures["font"].blocks[0].runs[0].style.font_family == harness.REQUESTED_FONT
    assert len(harness.fixture_images()) == 1


def test_odt_reference_harness_pdf_markers_and_fonts(monkeypatch) -> None:
    class FakePdf:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def __iter__(self):
            span = {
                "text": harness.FONT_MARKER,
                "bbox": (1, 2, 30, 40),
                "font": "ActualFace",
                "size": 12,
                "origin": (1, 32),
            }
            mismatch = {
                "text": "Mismatch marker",
                "bbox": (2, 3, 20, 10),
                "font": None,
                "size": 9,
            }
            page = SimpleNamespace(
                rect=SimpleNamespace(width=612, height=792),
                get_text=lambda _: {"blocks": [{"lines": [{"spans": [span, mismatch]}]}]},
                get_image_info=lambda: [{"bbox": (72.0, 100.0, 144.0, 148.0)}],
            )
            return iter([page])

    monkeypatch.setattr(harness.fitz, "open", lambda **kwargs: FakePdf())
    result = harness.inspect_pdf(
        b"not rendered", (harness.FONT_MARKER, "missing", "Mismatch marker")
    )
    assert result["pages"] == [{"width_pt": 612, "height_pt": 792}]
    assert result["images"] == [{"page": 1, "bbox_pt": [72.0, 100.0, 144.0, 148.0]}]
    assert result["markers"]["missing"] == []
    assert result["marker_status"] == {
        harness.FONT_MARKER: "found",
        "missing": "missing_or_split",
        "Mismatch marker": "found",
    }
    assert result["markers"][harness.FONT_MARKER][0]["actual_pdf_font"] == "ActualFace"
    assert result["markers"][harness.FONT_MARKER][0]["bbox_pt"] == [1, 2, 30, 40]
    assert result["markers"][harness.FONT_MARKER][0]["width_pt"] == 29
    assert result["markers"][harness.FONT_MARKER][0]["origin_pt"] == [1, 32]
    assert result["markers"][harness.FONT_MARKER][0]["font_name_status"] == "different_pdf_name"
    assert result["markers"][harness.FONT_MARKER][0]["font_size_status"] == "matches_requested"
    assert result["markers"]["Mismatch marker"][0]["font_name_status"] == "unknown"
    assert result["markers"]["Mismatch marker"][0]["font_size_status"] == "different"
    assert result["markers"]["Mismatch marker"][0]["origin_pt"] is None


def test_odt_reference_harness_collector_retains_bytes_by_content_address() -> None:
    collector = harness.MediaCollector()
    src = collector.add(b"image", "image/png")
    assert src == f"synthetic-media:{harness.sha256(b'image')}"
    assert collector.images[src] == b"image"


def test_odt_reference_harness_records_routes_in_distinct_runs(tmp_path, monkeypatch) -> None:
    profiles = []
    versions = iter(["Reference Office test", ""])
    real_run = harness.subprocess.run

    def fake_process(command, **kwargs):
        if isinstance(command, str):
            return real_run(command, **kwargs)
        if "--version" in command:
            return SimpleNamespace(stdout=next(versions), stderr="")
        profiles.append(next(arg for arg in command if arg.startswith("-env:")))
        outdir = Path(command[command.index("--outdir") + 1])
        (outdir / (Path(command[-1]).stem + ".pdf")).write_bytes(b"reference pdf")
        return SimpleNamespace(stdout="converted", stderr="")

    monkeypatch.setattr(harness.subprocess, "run", fake_process)
    monkeypatch.setattr(
        harness,
        "run_export",
        lambda doc, fmt, **kwargs: SimpleNamespace(bytes=b"odt", warnings=()),
    )
    monkeypatch.setattr(
        harness,
        "run_odt_import",
        lambda data, media_collector: SimpleNamespace(doc=object(), warnings=()),
    )
    monkeypatch.setattr(
        harness,
        "run_pdf_export",
        lambda doc, images: SimpleNamespace(bytes=b"sw pdf", warnings=()),
    )
    monkeypatch.setattr(
        harness, "inspect_pdf", lambda data, markers: {"markers": list(markers)}
    )
    monkeypatch.setattr(
        harness,
        "compare_pdf_pixels",
        lambda sw, reference: {"dpi": 150, "status": "ok", "pages": []},
    )
    first = harness.measure(tmp_path / "reference-cli", tmp_path / "output")
    second = harness.measure(tmp_path / "reference-cli", tmp_path / "output")
    assert first != second
    assert len(set(profiles)) == 14
    report = json.loads(first.read_text(encoding="utf-8"))
    assert report["reference_version"] == "Reference Office test"
    assert report["reference_version_status"] == "reported"
    empty_version_report = json.loads(second.read_text(encoding="utf-8"))
    assert empty_version_report["reference_version_status"] == "empty"
    assert report["fixtures"]["font"]["measurement_kind"] == "font"
    assert report["fixtures"]["bands"]["measurement_kind"] == "band_geometry"
    assert (
        report["fixtures"]["table_and_image"]["measurement_kind"]
        == "table_and_image_geometry"
    )
    assert report["fixtures"]["equation"]["measurement_kind"] == "equation_geometry"
    assert report["fixtures"]["font"]["pixel_comparison"]["status"] == "ok"
    font = report["fixtures"]["font"]
    assert font["input_sha256"] == harness.sha256(b"odt")
    assert font["routes"]["solidwriting"]["pdf_sha256"] == harness.sha256(b"sw pdf")
    assert font["routes"]["reference"]["pdf_sha256"] == harness.sha256(b"reference pdf")
    assert font["odt_import_warnings"] == []
