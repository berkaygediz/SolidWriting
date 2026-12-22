"""Generate the layout fixture documents used by the render and paint tests.

Each fixture is a serialized document written with the symmetric codec. The
committed JSON under ``tools/fixtures/layout`` is data; rerun this script only
when a fixture deliberately changes.
"""

# ruff: noqa: E402

from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from unified_libs.math.mathml import parse_mathml

from solidwriting.model.document import (
    Block,
    CharStyle,
    Document,
    EquationBlock,
    ImageBlock,
    PageMargins,
    Paragraph,
    ParaListRef,
    ParaStyle,
    RowHeight,
    RowProps,
    Run,
    SectionBreak,
    SectionPatch,
    SectionProps,
    ShapeBlock,
    ShapeFillSolid,
    ShapeGeometry,
    ShapeTextBody,
    TableBlock,
    TableCell,
    TableRow,
    TabStop,
)
from solidwriting.model.lists import default_list_definition
from solidwriting.model.persist_serialize import to_json

HERE = Path(__file__).resolve().parent
FIXTURE_DIR = HERE / "layout"

# --- shared builders ---------------------------------------------------------

CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
PARA = ParaStyle(
    align="left",
    line_height=1,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)
SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
# content box: 816-192 = 624 wide, 1056-192 = 864 tall; 16px chars at the
# deterministic half-size shim = 8px -> ~78 chars/line, 16px lines -> ~54 lines/page.

_seq = 0


def _id(prefix: str = "b") -> str:
    global _seq
    _seq += 1
    return f"{prefix}{_seq}"


def para(
    text: str = "",
    *,
    style: dict[str, object] | None = None,
    char: dict[str, object] | None = None,
    runs: tuple[Run, ...] | None = None,
    block_id: str | None = None,
) -> Paragraph:
    """One-run paragraph (multi-run: pass ``runs=`` explicitly)."""
    if runs is None:
        runs = (Run(text=text, style=replace(CHAR, **(char or {}))),)  # type: ignore[arg-type]
    return Paragraph(
        id=block_id or _id(),
        revision=0,
        runs=runs,
        style=replace(PARA, **(style or {})),  # type: ignore[arg-type]
    )


def cell(text: str = "", *, blocks: tuple[Block, ...] | None = None, **extra: object) -> TableCell:
    return TableCell(
        id=_id("c"),
        blocks=blocks if blocks is not None else (para(text),),  # type: ignore[arg-type]
        **extra,  # type: ignore[arg-type]
    )


def row(cells: tuple[TableCell, ...], props: RowProps | None = None) -> TableRow:
    return TableRow(cells=cells, props=props)


def table(rows: tuple[TableRow, ...], **extra: object) -> TableBlock:
    return TableBlock(id=_id("t"), revision=0, rows=rows, **extra)  # type: ignore[arg-type]


def heading(text: str, size_px: float, outline: int, **style: object) -> Paragraph:
    return para(
        text,
        style={
            "keep_with_next": True,
            "outline_level": outline,
            "space_before_px": 14,
            "space_after_px": 6,
            **style,
        },
        char={"bold": True, "font_size_px": size_px},
    )


def image(
    width_px: float,
    height_px: float,
    align: str = "left",
    **extra: object,
) -> ImageBlock:
    return ImageBlock(
        id=_id("img"),
        revision=0,
        src="sw-image:fixture",
        width_px=width_px,
        height_px=height_px,
        align=align,  # type: ignore[arg-type]
        **extra,  # type: ignore[arg-type]
    )


# --- deterministic word pools ------------------------------------------------

_EN = (
    "alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima mike "
    "november oscar papa quebec romeo sierra tango uniform victor whiskey xray "
    "yankee zulu".split()
)
_AR = (
    "مرحبا بالعالم هذا نص عربي طويل نختبر فيه التفاف السطور ومواقع الكلمات "
    "وعلامات الترقيم ثم نتابع الكتابة بعناية لعرض السطر التالي".split()
)
_HE = (
    "שלום עולם זהו טקסט ארוך לבדיקת מעבר השורות והמיקום של המילים בקצה "
    "השורה ולאחריה נמשיך בכתיבה עוד שורה ועוד מילה".split()
)


def words(n: int, start: int = 0, pool: tuple[str, ...] = _EN) -> str:
    """``n`` filler words from a fixed pool (deterministic, wrap-friendly)."""
    return " ".join(pool[(start + i) % len(pool)] for i in range(n))


def doc_of(*blocks: Block, lists: dict[str, object] | None = None, **section: object) -> Document:
    return Document(
        section=replace(SECTION, **section),  # type: ignore[arg-type]
        blocks=tuple(blocks),
        lists=lists,  # type: ignore[arg-type]
    )


# --- fixtures ---------------------------------------------------------------


def fx_plain_wrapping() -> Document:
    """Multi-page plain paragraphs exercising wrapping + all four alignments."""
    return doc_of(
        para(words(400)),
        para(words(150), style={"align": "center"}),
        para(words(250), style={"align": "justify"}),
        para(words(100), style={"align": "right"}),
        para(words(400)),
        para(
            words(350),
            style={"space_before_px": 12, "space_after_px": 12, "indent_first_line_px": 36},
        ),
    )


def fx_lists_nested() -> Document:
    """Nested numbered + bulleted lists (levels 0-2, marker + hanging indents)."""

    def li(text: str, list_id: str, level: int) -> Paragraph:
        return para(text, style={"list": ParaListRef(list_id=list_id, level=level)})

    blocks: list[Block] = [para(words(30))]
    for i in range(6):
        blocks.append(li(f"Numbered top-level item {i + 1} {words(18, i)}", "numbers", 0))
        blocks.append(li(f"Sub item under {i + 1} {words(12, i + 3)}", "numbers", 1))
        blocks.append(li(f"Deep numbered item {words(8, i + 7)}", "numbers", 2))
    blocks.append(para(words(20)))
    for i in range(8):
        blocks.append(li(f"Bullet item {words(14, i * 2)}", "bullets", i % 2))
    for i in range(4):
        blocks.append(li(f"Continuing numbered item {words(16, i + 5)}", "numbers", 0))
    return doc_of(
        *blocks,
        lists={
            "numbers": default_list_definition("decimal"),
            "bullets": default_list_definition("bullet"),
        },
    )


def fx_arabic_rtl() -> Document:
    """Arabic paragraphs: explicit w:bidi rtl + one first-strong auto-detect."""
    return doc_of(
        para(
            "مقدمة: " + words(10, 3, _AR),
            style={"direction": "rtl"},
            char={"bold": True, "font_size_px": 24},
        ),
        para(words(60, 0, _AR), style={"direction": "rtl"}),
        para(words(90, 5, _AR), style={"direction": "rtl", "align": "justify"}),
        # No explicit direction: base level comes from the first strong char (P2/P3).
        para(words(120, 11, _AR)),
        para(words(40, 7, _AR), style={"direction": "rtl", "align": "center"}),
        para(
            "مقطع لاتيني Latin text داخل فقرة عربية " + words(50, 2, _AR),
            style={"direction": "rtl"},
        ),
        para(
            words(160, 13, _AR),
            style={"direction": "rtl", "indent_first_line_px": 24, "space_after_px": 6},
        ),
    )


def fx_hebrew_rtl() -> Document:
    """Hebrew paragraphs: explicit rtl + digits/Latin mixed into RTL lines."""
    return doc_of(
        para(
            "פתיחה: " + words(8, 2, _HE),
            style={"direction": "rtl"},
            char={"bold": True, "font_size_px": 22},
        ),
        para(words(70, 0, _HE), style={"direction": "rtl"}),
        para(words(100, 4, _HE), style={"direction": "rtl", "align": "justify"}),
        para(words(130, 9, _HE)),  # auto base direction from first strong char
        para(
            "שנה 2024 עם ספרות ו-Latin בתוך שורה עברית " + words(60, 6, _HE),
            style={"direction": "rtl"},
        ),
        para(words(45, 12, _HE), style={"direction": "rtl", "align": "center"}),
    )


def fx_bidi_mixed() -> Document:
    """Mixed LTR/RTL: embedded scripts both ways + a long justified mix."""
    mix = " ".join(
        ["English", "العربية", "עברית", "42", "mixed", "نص", "טקסט", "words"]
        * 40
    )
    return doc_of(
        para(
            "English lead word followed by العربية in the middle of the line "
            "and back to English text again."
        ),
        para(
            "HTTP requests قابلة للقراءة even when an RTL paragraph starts with Latin.",
            style={"direction": "rtl"},
        ),
        para(
            "Mixed שלום עולם with Hebrew words inside an LTR paragraph, plus 42 and 1987."
        ),
        para(mix, style={"direction": "rtl", "align": "justify"}),
        para(
            "Trailing Arabic: مرحبا بالجميع ثم يعود الإنجليزية في آخر سطر.",
            style={"direction": "rtl"},
        ),
        para("Ends with RTL: مرحبا بالجميع " + words(30)),
    )


def fx_cjk() -> Document:
    """CJK text: kinsoku line-breaking, CJK+Latin mixing, long wrapped runs."""
    ja = (
        "日本語のテキストは行の途中で折り返されることがあります。"
        "句読点は行頭に来ないのが基本です。"
    )
    zh = "中文文本也会在任意位置换行，标点符号不能出现在行首，这是排版的基本规则。"
    mix = "これはASCII textと日本語が混在する段落です。改行規則を検証します。"
    return doc_of(
        para("長い段落：" + ja * 14),
        para(zh * 14, style={"align": "justify"}),
        para(mix * 12),
        para("短い日本語の文章です。" * 30 + "終わり。"),
        para("Word and 日本語と Englishが混ざる長い行の折り返しテストです。" * 10),
    )


def fx_table_spans() -> Document:
    """Table with colSpan/rowSpan + repeated header spilling across pages."""
    exact = RowProps(height=RowHeight(value=40, rule="exact"))
    rows: list[TableRow] = [
        row(
            (
                cell("Quarterly summary North and South merged header", col_span=2),
                cell("Owner"),
                cell("Status"),
            ),
            props=RowProps(repeat_header=True, height=RowHeight(value=40, rule="exact")),
        ),
        row(
            (
                cell("Merged side", row_span=2),
                cell(words(10, 1)),
                cell("on track", shading="#d9ead3"),
                cell("q1"),
            ),
            props=exact,
        ),
        # rowSpan continuation: the merged grid column is simply omitted here.
        row(
            (
                cell(words(12, 5)),
                cell("blocked", shading="#f4cccc"),
                cell("n/a"),
            ),
            props=exact,
        ),
    ]
    for i in range(21):
        rows.append(
            row(
                (
                    cell(f"row {i} name"),
                    cell(words(14, i)),
                    cell("ok" if i % 3 else "review", shading="#fff2cc"),
                    cell(words(6, i + 2)),
                ),
                props=exact,
            )
        )
    return doc_of(
        para("Report body before the table.", style={"space_after_px": 8}),
        table(tuple(rows)),
        para("Closing paragraph after the table.", style={"space_before_px": 8}),
    )


def fx_rtl_table() -> Document:
    """RTL 3-column table (w:bidiVisual, unequal colFractions).
    The unequal mirrored grid is the column-boundary math area - the engine-
    built   expectation reads exactly this
    colWidths shape (boundary 1 at gridWidth - (w0 + w1))."""
    t = table(
        (
            row((cell("Header א"), cell("Header ب"), cell("Header C"))),
            row(
                (
                    cell("שורה ראשונה עם טקסט ארוך"),
                    cell("صف أول نص طويل"),
                    cell("third row with considerably more text to force wrapping"),
                )
            ),
            row((cell("a"), cell("b"), cell("c"))),
            row(
                (
                    cell("שתיים"),
                    cell("ثاني"),
                    cell(words(24, 4)),
                ),
                props=RowProps(height=RowHeight(value=60, rule="atLeast")),
            ),
        ),
        width_mode="fixed",
        col_fractions=(0.2, 0.3, 0.5),
        bidi_visual=True,
    )
    return doc_of(
        para(words(20)),
        t,
        para(words(24, 3), style={"direction": "rtl"}),
    )


def fx_headings_sections() -> Document:
    """Headings (keepWithNext/outline) + nextPage/oddPage breaks + page break.

    The first break's props carry an explicit margin override (the terminated
    section keeps its own geometry), the second restarts page numbering.
    """
    return doc_of(
        heading("Section One Heading", 28, 0),
        para(words(160)),
        para(words(120)),
        heading("Subheading Under One", 22, 1),
        para(words(140)),
        para(words(90), style={"page_break_before": True}),
        para(
            words(60),
            style={
                "section_break": SectionBreak(
                    type="nextPage",
                    props=SectionPatch(
                        margin_px=PageMargins(top=144, right=144, bottom=144, left=144)
                    ),
                )
            },
        ),
        heading("Section Two Heading", 28, 0),
        para(words(200)),
        para(
            words(60),
            style={
                "section_break": SectionBreak(
                    type="oddPage",
                    props=SectionPatch(page_number_start=3),
                )
            },
        ),
        para(words(80)),
    )


def fx_tabs() -> Document:
    """Tab stops: left/right/center + leaders + default stops + RTL tabs."""
    return doc_of(
        para(
            "Left\tRight",
            style={
                "tab_stops": (
                    TabStop(pos_px=200),
                    TabStop(pos_px=500, align="right", leader="dot"),
                )
            },
        ),
        para(
            "Chapter\t42",
            style={"tab_stops": (TabStop(pos_px=560, align="right", leader="dot"),)},
        ),
        para(
            "Name\tScore\tGrade",
            style={
                "tab_stops": (
                    TabStop(pos_px=180),
                    TabStop(pos_px=360, align="center", leader="underscore"),
                    TabStop(pos_px=540, align="right"),
                )
            },
        ),
        para("\t" + words(80)),
        para("א\tב", style={"direction": "rtl", "tab_stops": (TabStop(pos_px=200),)}),
        para(
            words(40) + "\tfinal value",
            style={"tab_stops": (TabStop(pos_px=600, align="right", leader="dash"),)},
        ),
    )


def fx_shape_image() -> Document:
    """Float image + block image + text shape (overflow) + plain shape."""
    float_img = image(200, 120, align="left", wrap="square")
    block_img = image(160, 120, align="center")
    text_shape = ShapeBlock(
        id=_id("sh"),
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=240,
        height_px=80,
        align="center",
        fill=ShapeFillSolid(color="#ddebf7"),
        text=ShapeTextBody(blocks=(para(words(40)), para(words(40)))),
    )
    tiny_shape = ShapeBlock(
        id=_id("sh"),
        revision=0,
        geometry=ShapeGeometry(preset="ellipse"),
        width_px=80,
        height_px=60,
        align="left",
    )
    return doc_of(
        para(words(60), style={"align": "justify"}),
        float_img,
        para(words(120), style={"align": "justify"}),
        block_img,
        para(words(30)),
        text_shape,
        tiny_shape,
        para(words(30)),
    )


def fx_equation() -> Document:
    """Display equation block + inline equation run (pure MathML-derived data)."""
    display = replace(
        parse_mathml(
            '<math display="block"><mrow><mi>x</mi><mo>+</mo>'
            "<msup><mi>y</mi><mn>2</mn></msup><mo>=</mo><mi>z</mi></mrow></math>"
        ),
        display=True,
    )
    inline = parse_mathml(
        "<math><mrow><msub><mi>a</mi><mi>n</mi></msub><mo>+</mo><mn>1</mn></mrow></math>"
    )
    inline_para = para(
        runs=(
            Run(text="Inline math ", style=CHAR),
            Run(text="￼", style=replace(CHAR, equation=inline)),  # U+FFFC
            Run(text=" continues in the same line.", style=CHAR),
        )
    )
    return doc_of(
        para(words(40)),
        EquationBlock(id=_id("eq"), revision=0, equation=display, align="center"),
        inline_para,
        para(words(60)),
    )


FIXTURES: tuple[tuple[str, object], ...] = (
    ("01_plain_wrapping", fx_plain_wrapping),
    ("02_lists_nested", fx_lists_nested),
    ("03_arabic_rtl", fx_arabic_rtl),
    ("04_hebrew_rtl", fx_hebrew_rtl),
    ("05_bidi_mixed", fx_bidi_mixed),
    ("06_cjk", fx_cjk),
    ("07_table_spans", fx_table_spans),
    ("08_rtl_table", fx_rtl_table),
    ("09_headings_sections", fx_headings_sections),
    ("10_tabs", fx_tabs),
    ("11_shape_image", fx_shape_image),
    ("12_equation", fx_equation),
)


def main() -> None:
    global _seq
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    for name, builder in FIXTURES:
        _seq = 0
        doc = builder()  # type: ignore[operator]
        payload = to_json(doc)
        path = FIXTURE_DIR / f"{name}.json"
        path.write_text(json.dumps(payload, indent=1) + "\n", encoding="utf-8")
        print(f"wrote {path.relative_to(HERE)}  ({path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
