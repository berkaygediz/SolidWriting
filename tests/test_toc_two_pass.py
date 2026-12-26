# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the TOC's TWO layout passes really matter.

:func:`solidwriting.formats.recalc.generate_toc_docx.generate_toc_in_docx` lays the document
out TWICE:
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

import pymupdf
import pytest
from docx_fixture import simple_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.export_pipeline import run_export
from solidwriting.formats.recalc.generate_toc_docx import generate_toc_in_docx
from solidwriting.formats.recalc.recalc_toc import page_of_block_map, recalc_toc
from solidwriting.formats.recalc.zip_sync import unzip_sync
from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import (
    BookmarkRange,
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.position import DocPosition
from solidwriting.model.text import text_of_runs

#: Entries the fixture generates - the count every leg iterates over.
N_ENTRIES = 40

#: Filler paragraphs between the empty TOC field and the first heading; this is
#: what makes the generated TOC long enough to shift the body by a page.
N_FILLER = 40

#: Words further right than this are the TOC's right-aligned page number (the
#: body's headings and the filler all start at the left margin, x ≈ 72).
_RIGHT_EDGE = 500.0

#: Same y within this many px ⇒ same visual line (the line step here is 17.25).
_Y_TOL = 1.0

_TOC_FIELD = (
    '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
    '<w:r><w:instrText xml:space="preserve"> TOC \\o "1-3" \\h \\z \\u </w:instrText></w:r>'
    '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
    "<w:r><w:t>Press F9</w:t></w:r>"
    '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
)


def _heading(name: str, text: str, page_break: bool = False) -> str:
    """One bookmarked ``Heading1`` paragraph (``page_break`` is the k == 2 leg)."""
    br = "<w:pageBreakBefore/>" if page_break else ""
    i = re.sub(r"[^0-9]", "", name) or "1"
    return (
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/><w:outlineLvl w:val="0"/>'
        + br
        + "</w:pPr>"
        + f'<w:bookmarkStart w:id="{i}" w:name="{name}"/>'
        + f"<w:r><w:t>{text}</w:t></w:r>"
        + f'<w:bookmarkEnd w:id="{i}"/></w:p>'
    )


def _filler(count: int) -> str:
    """Short paragraphs BETWEEN the empty TOC field and the first heading."""
    return "".join(
        f"<w:p><w:r><w:t>filler paragraph text here {k}</w:t></w:r></w:p>"
        for k in range(count)
    )


def _body() -> str:
    """Empty TOC field + ``N_FILLER`` paragraphs + ``N_ENTRIES`` bookmarked headings."""
    body = _TOC_FIELD + _filler(N_FILLER)
    for k in range(1, N_ENTRIES + 1):
        body += _heading(f"_Toc{k}", f"Chapter {k}", page_break=(k == 2))
    return body


def _pages_of(docx_bytes: bytes) -> dict[str, int]:
    """Bookmark → first page its target block appears on (ONE layout pass)."""
    doc = run_import(docx_bytes).doc
    page_of_block = page_of_block_map(create_layout_engine().layout(doc))
    pages: dict[str, int] = {}
    for name, rng in (doc.bookmarks or {}).items():
        page = page_of_block.get(rng.start.block_id)
        if page is not None:
            pages[name] = page
    return pages


def _cached_numbers(document_xml: str) -> dict[str, int]:
    """``_TocN`` → the cached ``<w:t>`` digit that follows its PAGEREF field."""
    numbers: dict[str, int] = {}
    for k in range(1, N_ENTRIES + 1):
        anchor = f"_Toc{k}"
        # Trailing space: "PAGEREF _Toc1 " must not match "PAGEREF _Toc10 ".
        i = document_xml.find(f"PAGEREF {anchor} ")
        assert i >= 0, f"no PAGEREF for {anchor}"
        m = re.search(r"<w:t[^>]*>([0-9]+)</w:t>", document_xml[i:])
        assert m is not None, f"no cached digit for {anchor}"
        numbers[anchor] = int(m.group(1))
    return numbers


def _split_lines(doc: pymupdf.Document) -> tuple[dict[str, str], list[str]]:
    """Group every page's words into visual lines.

    Returns ``(TOC label → painted page number, body heading labels)``. A line
    whose rightmost word sits past ``_RIGHT_EDGE`` is a TOC entry (dot leader +
    right-aligned number); a ``Chapter …`` line without one is a body heading;
    anything else (the filler) is ignored.
    """
    toc: dict[str, str] = {}
    body: list[str] = []
    for pno in range(doc.page_count):
        page = doc[pno]
        words = sorted(
            ((x0, y0, w) for x0, y0, _x1, _y1, w, *_ in page.get_text("words")),
            key=lambda t: (t[1], t[0]),
        )
        line: list[tuple[float, str]] = []
        y: float | None = None
        for x0, y0, word in words:
            if y is None or abs(y0 - y) <= _Y_TOL:
                y = y0 if y is None else y
                line.append((x0, word))
                continue
            _classify(line, toc, body)
            y, line = y0, [(x0, word)]
        _classify(line, toc, body)
    return toc, body


def _classify(line: list[tuple[float, str]], toc: dict[str, str], body: list[str]) -> None:
    """Record one visual line as a TOC entry or a body heading."""
    if not line:
        return
    label = " ".join(word for x0, word in line if x0 <= _RIGHT_EDGE)
    # Leaders are period glyphs of the entry font (OOXML draws them the same
    # way), so the extracted label ends in a dotted run that is not text.
    label = re.sub(r"(?:\s*\.)+\s*$", "", label)
    if not label.startswith("Chapter "):
        return  # filler
    right = [word for x0, word in line if x0 > _RIGHT_EDGE]
    if right:
        assert len(right) == 1, f"more than one number on the {label!r} line"
        assert re.fullmatch(r"[0-9]+", right[0]) is not None, right[0]
        toc[label] = right[0]
    else:
        body.append(label)


@dataclass(frozen=True)
class _TwoPass:
    """Everything the four legs share (built once - two layout passes + a PDF)."""

    #: ``generate_toc_in_docx(src).bytes`` - the generated TOC document.
    out: bytes
    #: Bookmark → page from laying the SOURCE out (the one-pass answer).
    one_pass: dict[str, int]
    #: Bookmark → cached PAGEREF digit in the generated XML (the two-pass answer).
    cached: dict[str, int]
    #: Bookmark → page from laying the GENERATED bytes out (pass 2's own layout).
    relayout: dict[str, int]


@pytest.fixture(scope="module", autouse=True)
def _before_all() -> None:
    """Layout measures text - the same barrier every export suite installs."""
    install_measure_host()


@pytest.fixture(scope="module")
def two_pass() -> _TwoPass:
    """Build the fixture once and run the generation's two passes over it."""
    src = simple_docx(_body())
    out = generate_toc_in_docx(src)
    assert out.generated == N_ENTRIES
    xml = unzip_sync(out.bytes)["word/document.xml"].decode("utf-8")
    return _TwoPass(
        out=out.bytes,
        one_pass=_pages_of(src),
        cached=_cached_numbers(xml),
        relayout=_pages_of(out.bytes),
    )


def test_one_pass_page_numbers_disagree_with_the_generated_cache(two_pass: _TwoPass) -> None:
    """Two-pass - a single pass would write the pre-generation pages."""
    # The empty field still says "Press F9" (one line), so the source layout
    # puts Chapter 1 on page 1 and everything else on page 2 …
    assert two_pass.one_pass["_Toc1"] == 1
    assert two_pass.one_pass["_Toc2"] == 2
    assert two_pass.one_pass["_Toc40"] == 2
    # … while the generated TOC occupies ~2 pages and pushes every heading down.
    assert two_pass.cached["_Toc1"] == 3
    assert two_pass.cached["_Toc2"] == 4
    assert two_pass.cached["_Toc40"] == 4
    agreed = [
        k
        for k in range(1, N_ENTRIES + 1)
        if two_pass.one_pass[f"_Toc{k}"] == two_pass.cached[f"_Toc{k}"]
    ]
    assert agreed == [], f"one-pass agreed with the cache for entries {agreed}"


def test_the_cached_numbers_are_a_fixed_point_of_a_re_layout(two_pass: _TwoPass) -> None:
    """Two-pass - laying the GENERATED doc out reproduces the cache."""
    drifted = [
        k
        for k in range(1, N_ENTRIES + 1)
        if two_pass.relayout[f"_Toc{k}"] != two_pass.cached[f"_Toc{k}"]
    ]
    assert drifted == [], f"pass 2's numbers are not stable for entries {drifted}"


def test_regenerating_from_the_output_rewrites_the_same_numbers(two_pass: _TwoPass) -> None:
    """Two-pass - regeneration is idempotent (drift-free re-run)."""
    again = generate_toc_in_docx(two_pass.out)
    assert again.generated == N_ENTRIES
    xml = unzip_sync(again.bytes)["word/document.xml"].decode("utf-8")
    assert _cached_numbers(xml) == two_pass.cached


def test_the_pdf_pairs_each_toc_label_with_its_layout_page_number(
    two_pass: _TwoPass,
) -> None:
    """Two-pass - the exported PDF prints label + page number per entry."""
    pdf = run_export(run_import(two_pass.out).doc, "pdf")
    doc = pymupdf.open(stream=pdf.bytes, filetype="pdf")
    try:
        toc_lines, body_headings = _split_lines(doc)
    finally:
        doc.close()

    assert len(body_headings) == N_ENTRIES  # the headings themselves: no number
    assert sorted(toc_lines) == sorted(f"Chapter {k}" for k in range(1, N_ENTRIES + 1))
    for k in range(1, N_ENTRIES + 1):
        anchor = f"_Toc{k}"
        want = str(two_pass.cached[anchor])
        got = toc_lines[f"Chapter {k}"]
        assert got == want, f"entry {k} painted {got!r}, cache says {want!r}"
        # …and it is the number the layout really gives that heading, not just
        # a copy of whatever the XML happened to cache.
        assert int(want) == two_pass.relayout[anchor]


# ---------------------------------------------------------------------------
# The F9 route - compute_toc_edits over the MODEL
#
# Overlap check (run BEFORE writing): grepped the two planned names
# ``test_recalc_edits_converge_after_the_content_shifted_the_pages`` and
# ``test_the_pdf_paints_the_recalculated_numbers`` across ``tests/*.py``
# - 0 hits.

_RECALC_SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
_RECALC_CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
_RECALC_PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)

#: The F9-route labels - single words, so the PDF line grouping below can tell
#: an entry (label + tab-jumped digit) from a bare body heading (label alone).
_RECALC_LABELS = ("Alpha", "Beta", "Gamma")


def _recalc_doc() -> Document:
    """A baked TOC whose digits are stale + three bookmarked headings.

    The entries were baked when every block sat on page 1 (all digits are
    ``1``); the headings now start on pages 2/3 (the first two carry
    ``pageBreakBefore`` - the "content shifted ahead of the TOC" drift the
    recalc exists for), so each number disagrees with the current layout until
    :func:`solidwriting.formats.recalc.recalc_toc.recalc_toc` runs.
    """
    blocks: list[Paragraph] = []
    bookmarks: dict[str, BookmarkRange] = {}
    for k, label in enumerate(_RECALC_LABELS, start=1):
        blocks.append(
            Paragraph(
                id=f"toc{k}",
                revision=0,
                runs=(
                    Run(text=label, style=replace(_RECALC_CHAR, link=f"#_Toc{k}")),
                    Run(text="\t1", style=_RECALC_CHAR),
                ),
                style=_RECALC_PARA,
            )
        )
    for k, label in enumerate(_RECALC_LABELS, start=1):
        blocks.append(
            Paragraph(
                id=f"h{k}",
                revision=0,
                runs=(Run(text=label, style=replace(_RECALC_CHAR, bold=True)),),
                style=replace(
                    _RECALC_PARA,
                    named_style="heading1",
                    page_break_before=k <= 2,
                ),
            )
        )
        bookmarks[f"_Toc{k}"] = BookmarkRange(
            start=DocPosition(block_id=f"h{k}", offset=0),
            end=DocPosition(block_id=f"h{k}", offset=len(label)),
        )
    return Document(
        section=_RECALC_SECTION,
        blocks=tuple(blocks),
        bookmarks=bookmarks,
    )


def _entry_text(doc: Document, k: int) -> str:
    """Flat text of TOC entry ``k`` (``"<label>\\t<digit>"``)."""
    block = next(
        b for b in doc.blocks if isinstance(b, Paragraph) and b.id == f"toc{k}"
    )
    return text_of_runs(block.runs)


def test_recalc_edits_converge_after_the_content_shifted_the_pages() -> None:
    """Two-pass (F9 route).

    Pass 1 rewrites every stale entry to its heading's CURRENT page (what
    ``computeTocEditsWithLayout``'s ``page_of_block_map`` says); pass 2 over
    the result computes ZERO edits - a fixed point, no oscillation - and the
    baked digits equal ``page_of_block_map`` of the FINAL layout.
    """
    doc = _recalc_doc()

    stale_pages = page_of_block_map(create_layout_engine().layout(doc))
    assert [stale_pages[f"h{k}"] for k in (1, 2, 3)] == [2, 3, 3]
    assert [_entry_text(doc, k) for k in (1, 2, 3)] == [
        "Alpha\t1",
        "Beta\t1",
        "Gamma\t1",
    ]

    out = recalc_toc(doc)  # pass 1 - compute + apply
    assert out.changed == 3

    final_pages = page_of_block_map(create_layout_engine().layout(out.doc))
    for k, label in enumerate(_RECALC_LABELS, start=1):
        assert _entry_text(out.doc, k) == f"{label}\t{final_pages[f'h{k}']}"

    again = recalc_toc(out.doc)  # pass 2 - already current: same doc back
    assert again.changed == 0
    assert again.doc is out.doc


def _recalc_classify(line: list[str], toc: dict[str, str], body: list[str]) -> None:
    """Record one visual line as a TOC entry (label + digit) or a body heading.

    The label and the tab-jumped digit can come back as TWO words (``"Alpha"``
    + ``"2"``) or as ONE merged token when the tab stop overlaps the label's
    last glyph (``"Gamma3"``) - MuPDF's word segmentation decides, so the
    parser splits the first token on the label prefix instead.
    """
    if not line:
        return
    head = line[0]
    label = next((lb for lb in _RECALC_LABELS if head.startswith(lb)), None)
    if label is None:
        return  # filler / anything foreign
    rest = head[len(label) :] + " " + " ".join(line[1:])
    rest = rest.strip()
    if rest == "":
        body.append(label)
    elif rest.isdigit():
        toc[label] = rest
    else:
        raise AssertionError(f"unexpected words after {label!r}: {line[1:]!r}")


def _recalc_lines(doc: pymupdf.Document) -> tuple[dict[str, str], list[str]]:
    """Group every page's words into visual lines (same y-step as ``_split_lines``).

    Returns ``(entry label → painted digit, body heading labels)``. The entry's
    number sits past a tab jump, so it groups onto the label's line whatever
    gap MuPDF reports (``"Alpha 2"``, or one token ``"Alpha2"`` when the gap
    closes - ``" ".join`` after the label strip reads both the same).
    """
    toc: dict[str, str] = {}
    body: list[str] = []
    for pno in range(doc.page_count):
        page = doc[pno]
        words = sorted(
            ((x0, y0, w) for x0, y0, _x1, _y1, w, *_ in page.get_text("words")),
            key=lambda t: (t[1], t[0]),
        )
        line: list[str] = []
        y: float | None = None
        for _x0, y0, word in words:
            if y is None or abs(y0 - y) <= _Y_TOL:
                y = y0 if y is None else y
                line.append(word)
                continue
            _recalc_classify(line, toc, body)
            y, line = y0, [word]
        _recalc_classify(line, toc, body)
    return toc, body


def test_the_pdf_paints_the_recalculated_numbers() -> None:
    """Two-pass (F9 route). the exported PDF shows the UPDATED digits.

    OOXML-level extraction (MuPDF ``get_text("words")``, y-grouped) reads each
    TOC line as ``<label> <digit>`` and each body heading as the bare label -
    the digits pass 1 wrote, not the stale ``1``s, and nothing foreign.
    """
    out = recalc_toc(_recalc_doc())
    pdf = run_export(out.doc, "pdf")
    doc = pymupdf.open(stream=pdf.bytes, filetype="pdf")
    try:
        toc, body = _recalc_lines(doc)
    finally:
        doc.close()
    assert toc == {"Alpha": "2", "Beta": "3", "Gamma": "3"}
    assert sorted(body) == ["Alpha", "Beta", "Gamma"]
