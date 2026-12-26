# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""It exercises nearly the full OOXML feature surface (TOC, fields, content controls
complex/merged + cross-page tables, images, lists, footnotes, bookmarks, hidden text,
headers/footers, shapes, equations) so a first-time visitor sees how much the editor
supports. Built as plain model data - the same ``Document`` the editor/exporter/collab
consume."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Literal

from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    Block,
    BookmarkRange,
    CellBorder,
    CellBorders,
    CellMargin,
    CharStyle,
    Document,
    EquationBlock,
    FieldDef,
    FieldSpec,
    FieldSpecDate,
    FieldSpecIf,
    FieldSpecPage,
    FieldSpecPageRef,
    FieldSpecRef,
    IfOp,
    ImageAnchor,
    ImageBlock,
    ImageCrop,
    LineNumbering,
    NoteBlock,
    PageMargins,
    ParaBorders,
    Paragraph,
    ParaListRef,
    ParaStyle,
    PathClose,
    PathLineTo,
    PathMoveTo,
    RowHeight,
    RowProps,
    Run,
    RunLang,
    SectionBreak,
    SectionPatch,
    SectionProps,
    ShapeBlock,
    ShapeFill,
    ShapeFillNone,
    ShapeFillSolid,
    ShapeGeometry,
    ShapeGroup,
    ShapeGroupChild,
    ShapePath,
    ShapePreset,
    ShapeStroke,
    ShapeStrokeNone,
    ShapeStrokeSolid,
    ShapeTextBody,
    SymbolGlyph,
    TableBlock,
    TableBorders,
    TableCell,
    TableRow,
)
from solidwriting.model.field_eval import build_instruction, evaluate_if, format_field_date
from solidwriting.model.lists import (
    DEFAULT_BULLET_LIST_ID,
    DEFAULT_NUMBER_LIST_ID,
    default_list_definition,
)
from solidwriting.model.position import DocPosition
from solidwriting.model.sdt import SdtListItem, SdtProps
from solidwriting.model.stylesheet import NamedStyle, default_stylesheet
from solidwriting.model.toc import TocOptions, build_toc_paragraphs

__all__ = [
    "BODY",
    "PARA",
    "TILE_PNG",
    "STAR_PATH",
    "MATH_QUADRATIC",
    "MATH_SUM",
    "MATH_INTEGRAL",
    "MATH_EULER",
    "MATH_MATRIX",
    "LOREM",
    "GroupChild",
    "bookmarks",
    "cell",
    "cell_para",
    "cropped_image",
    "date_field",
    "dir_cell",
    "dir_cell_para",
    "endnotes",
    "eq",
    "fields",
    "field_run",
    "footnotes",
    "heading",
    "id",
    "if_field",
    "image",
    "inline_eq",
    "mathml_source",
    "page_field",
    "para",
    "run",
    "sdt_id",
    "sdt_run",
    "sample_doc",
    "sdts",
    "shape",
    "shape_group",
    "sym_run",
    "toc_items",
]

BODY: CharStyle = DEFAULT_CHAR_STYLE
PARA: ParaStyle = DEFAULT_PARA_STYLE

_next_id = 0
_fld_n = 0
_sdt_n = 0

fields: dict[str, FieldDef] = {}
sdts: dict[str, SdtProps] = {}
footnotes: dict[str, tuple[NoteBlock, ...]] = {}
endnotes: dict[str, tuple[NoteBlock, ...]] = {}
bookmarks: dict[str, BookmarkRange] = {}
toc_items: list[dict[str, Any]] = []


def id() -> str:
    global _next_id
    _next_id += 1
    return f"b{_next_id - 1}"


def run(text: str, patch: dict[str, Any] | None = None) -> Run:
    return Run(text=text, style=replace(BODY, **(patch or {})))


def para(runs: Sequence[Run], patch: dict[str, Any] | None = None) -> Paragraph:
    return Paragraph(
        id=id(),
        revision=0,
        runs=tuple(runs),
        style=replace(PARA, **(patch or {})),
    )


def field_run(spec: FieldSpec, text: str, patch: dict[str, Any] | None = None) -> Run:
    r"""
    An inline field: a fieldId-tagged result run + a registered builtin FieldDef.
    """
    global _fld_n
    fid = f"fld{_fld_n}"
    _fld_n += 1
    fields[fid] = FieldDef(
        kind="builtin",
        id=fid,
        instruction=build_instruction(spec),
        name=spec.type,
        spec=spec,
    )
    return Run(text=text, style=replace(BODY, **{**(patch or {}), "field_id": fid}))


def page_field() -> Run:
    return field_run(FieldSpecPage(), "{page}")


def date_field(fmt: str) -> Run:
    return field_run(FieldSpecDate(format=fmt), format_field_date(datetime.now(), fmt))


def if_field(a: str, op: IfOp, b: str, t: str, f: str) -> Run:
    spec = FieldSpecIf(
        operand_a=a,
        op=op,
        operand_b=b,
        true_runs=(run(t),),
        false_runs=(run(f),),
    )
    return field_run(spec, "".join(r.text for r in evaluate_if(spec)))


def sdt_id(props: SdtProps) -> str:
    global _sdt_n
    sid = f"sdt{_sdt_n}"
    _sdt_n += 1
    sdts[sid] = props
    return sid


def sdt_run(props: SdtProps, text: str, patch: dict[str, Any] | None = None) -> Run:
    return Run(
        text=text,
        style=replace(BODY, **{**(patch or {}), "sdt_path": (sdt_id(props),)}),
    )


def heading(text: str, level: Literal[1, 2, 3]) -> Paragraph:
    h = para(
        [
            run(
                text,
                {
                    "bold": True,
                    "font_size_px": 24.0 if level == 1 else 19.0 if level == 2 else 16.0,
                    "color": "#1a1a2e",
                },
            )
        ],
        {
            "named_style": f"Heading{level}",
            "outline_level": level - 1,
            "space_before_px": 18.0,
            "space_after_px": 8.0,
        },
    )
    toc_items.append({"id": h.id, "text": text, "level": level})
    return h


# --- images --------------------------------------------------------------------
# A tiny raster PNG (a #1a73e8 → #9c27b0 diagonal gradient tile), embedded as a
# data URI. Deliberately a PNG, not an SVG: the PDF exporter only decodes
# PNG/JPEG, so an SVG data URI throws `image-format-unsupported` and renders as a
# gray placeholder box in the export. Stretched to each image box below. General
# SVG-in-export support is tracked in .
TILE_PNG = (
    "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAPAAAACgCAIAAAC9uXYyAAAEU0lEQVR42u3cQW7jRgBFwdY/Rq6ZS+cWzEKWLY+MWUyAAHoorwSqabLlgtEQmu/219//nHNu55zrnHPdzsfP7Xq8ONfLkXPOda7zNfhx+uPd8/Tu9XLkPv5p8Ncv/3Hwdb+FPzv9nOv7nd/HX9+OXI9Jfc3l6f5/OP23k71+e62n018ud718zudc17eJf1zuT0//ZfDLZH/8s/5HFf8nqtFMc0bzOWc005zRfDtnNNOc0XzOGc00ZzQ/lhw005zQfLvOaKY5o/m+5KCZ5ojmc67RTHNG8+18Ljlopvn9NT+WHDTTnNB8rjOaac5oflpy0Ezz+2t+/ZaDZprfWPM5ZzTTnNF8O9dopjmj+VxnNNOc0fy5l4Nmmgua799y0ExzRPO574emmeaG5u/bR2mm+c01P+/loJnmt9f860OyNNP81pq/PSRLM83vrvnrIVmaaQ5o/nhIlmaaG5o/90PTTPNpJIdGM80ZzR//oWmmORPQGs00l3Jwo5nmUg5uNNNcysGNZppLObjRTHMpBzeaaS7l4EYzzaUc3GimuZSDG800l3Jwo5nmUg5uNNNcysGNZppLObjRTHMpBzeaaS7l4EYzzaUc3GimuZSDG800l3Jwo5nmUg5uNNNcysGNZppLObjRTHMpBzeaaS7l4EYzzaUc3GimuZSDG800l3Jwo5nmUg5uNNNcysGNZppLObjRTHMpBzeaaS7l4EYzzaUc3GimuZSDG800l3Jwo5nmUg5uNNNcysGNZppLObjRTHMpBzeaaS7l4EYzzaUc3GimuZSDG800l3Jwo5nmUg5uNNNcysGNZppLObjRTHMpBzeaaS7l4EYzzaUc3GimuZSDG800l3Jwo5nmUg5uNNNcysGNZppLObjRTHMpBzeaaS7l4EYzzaUc3GimuZSDG800l3Jwo5nmUg5uNNNcysGNZppLObjRTHMpBzeaaS7l4EYzzaUc3GimuZSDG800l3Jwo5nmUg5uNNNcysGNZppLObjRTHMpBzeaaS7l4EYzzaUc3GimuZSDG800l3Jwo5nmUg5uNNNcysGNZppLObjRTHMpBzeaaS7l4EYzzaUc3GimuZSDG800l3Jwo5nmUg5uNNNcysGNZppLObjRTHMpBzeaaS7l4EYzzaUc3GimuZSDG800l3Jwo5nmUg5uNNNcysGNZppLObjRTHMpBzeaaS7l4EYzzaUc3GimuZSDG800l3Jwo5nmUg5uNNNcysGNZppLObjRTHMpBzeaaS7l4EYzzaUc3GimuZSDG800l3Jwo5nmUg5uNNNcysGNZppLObjRTHMpBzeaaS7l4EYzzaUc3GimuZSDG800l3Jwo5nmUg5uNNNcysGNZppLObjRTHMpBzeaaS7l4EYzzaUc3GimuZSDG800l3Jwo5nmUg5uNNNcysGNZppLObjRTHMpBzeaaS7l4EYzzaUc3GimuZSDG800l3Jwo5nmUg5uNNNcysH9C3YjxNIK1Tm9AAAAAElFTkSuQmCC"
)


def image(
    w: float,
    h: float,
    align: Literal["left", "center", "right"],
    wrap: Literal["block", "square"] | None = None,
    rotation: float | None = None,
) -> ImageBlock:
    return ImageBlock(
        id=id(),
        revision=0,
        src=TILE_PNG,
        width_px=w,
        height_px=h,
        align=align,
        wrap=wrap if wrap else None,
        rotation=rotation if rotation else None,
    )


def cropped_image(w: float, h: float, crop: ImageCrop) -> ImageBlock:
    return ImageBlock(
        id=id(),
        revision=0,
        src=TILE_PNG,
        width_px=w,
        height_px=h,
        align="left",
        crop=crop,
    )


# --- drawing shapes (DrawingML wps:wsp) ----------------------------------------
def shape(
    preset: ShapePreset,
    w: float,
    h: float,
    align: Literal["left", "center", "right"],
    fill: ShapeFill | None = None,
    stroke: ShapeStroke | None = None,
    rotation: float | None = None,
    adjust: dict[str, float] | None = None,
    text: Sequence[str] | None = None,
    extra: dict[str, Any] | None = None,
) -> ShapeBlock:
    if extra is not None and extra.get("custom") is not None:
        geometry = ShapeGeometry(preset=preset, custom=extra["custom"])
    elif adjust is not None:
        geometry = ShapeGeometry(preset=preset, adjust=adjust)
    else:
        geometry = ShapeGeometry(preset=preset)
    return ShapeBlock(
        id=id(),
        revision=0,
        geometry=geometry,
        width_px=w,
        height_px=h,
        align=align,
        fill=fill if fill else None,
        stroke=stroke if stroke else None,
        rotation=rotation if rotation else None,
        text=(
            ShapeTextBody(blocks=tuple(para([run(line)]) for line in text))
            if text is not None
            else None
        ),
        wrap=extra["wrap"] if extra is not None and extra.get("wrap") else None,
        anchor=extra["anchor"] if extra is not None and extra.get("anchor") else None,
    )


# A five-pointed star traced as a freeform path (OOXML a:custGeom) - outer/inner
# vertices in normalized box coords (0-1), demonstrating the custom-geometry
# round-trip.
STAR_PATH = ShapePath(
    segments=(
        PathMoveTo(x=0.5, y=0.0),
        PathLineTo(x=0.6176, y=0.3382),
        PathLineTo(x=0.9755, y=0.3455),
        PathLineTo(x=0.6902, y=0.5618),
        PathLineTo(x=0.7939, y=0.9045),
        PathLineTo(x=0.5, y=0.7),
        PathLineTo(x=0.2061, y=0.9045),
        PathLineTo(x=0.3098, y=0.5618),
        PathLineTo(x=0.0245, y=0.3455),
        PathLineTo(x=0.3824, y=0.3382),
        PathClose(),
    )
)


@dataclass(frozen=True, slots=True)
class GroupChild:

    preset: ShapePreset
    x_px: float
    y_px: float
    w: float
    h: float
    fill: ShapeFill | None = None
    stroke: ShapeStroke | None = None
    rotation: float | None = None
    text: tuple[str, ...] | None = None


def shape_group(
    w: float,
    h: float,
    align: Literal["left", "center", "right"],
    kids: Sequence[GroupChild],
) -> ShapeBlock:
    group_id = id()
    children: list[ShapeGroupChild] = []
    for c in kids:
        child_shape = ShapeBlock(
            id=id(),
            revision=0,
            geometry=ShapeGeometry(preset=c.preset),
            width_px=c.w,
            height_px=c.h,
            align="left",
            fill=c.fill if c.fill else None,
            stroke=c.stroke if c.stroke else None,
            rotation=c.rotation if c.rotation else None,
            text=(
                ShapeTextBody(blocks=tuple(para([run(line)]) for line in c.text))
                if c.text is not None
                else None
            ),
        )
        children.append(ShapeGroupChild(x_px=c.x_px, y_px=c.y_px, shape=child_shape))
    return ShapeBlock(
        id=group_id,
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=w,
        height_px=h,
        align=align,
        group=ShapeGroup(
            children=tuple(children),
            child_offset_x_px=0.0,
            child_offset_y_px=0.0,
            child_extent_x_px=w,
            child_extent_y_px=h,
        ),
    )


# --- symbols (w:sym) -----------------------------------------------------------
def sym_run(font: str, char_hex: str) -> Run:
    r"""
    Parse the leading hexadecimal run of ``char_hex``; a non-hex tail is
    ignored and a value with no leading hex digits falls back to U+FFFD.
    """
    m = re.match(r"\s*[+-]?[0-9a-fA-F]+", char_hex)
    cp = int(m.group(0), 16) if m is not None else 0
    text = chr(cp) if cp > 0 and cp <= 0x10FFFF else "�"
    return Run(
        text=text,
        style=replace(
            BODY,
            font_family=f"{font}, sans-serif",
            font_size_px=18.0,
            symbol=SymbolGlyph(font=font, char=char_hex.upper()),
        ),
    )


# --- equations (MathML) --------------------------------------------------------
def eq(
    mathml: str,
    align: Literal["left", "center", "right"] = "center",
    scale: float | None = None,
) -> EquationBlock:
    from unified_libs.math.mathml.parse import parse_mathml

    return EquationBlock(
        id=id(),
        revision=0,
        equation=replace(parse_mathml(mathml), display=True),
        align=align,
        scale=scale,
    )


def mathml_source(xml: str) -> Run:
    return run(
        xml,
        {"font_family": "Consolas, monospace", "font_size_px": 11.0, "color": "#5f6368"},
    )


def inline_eq(xml: str) -> Run:
    from unified_libs.math.mathml.parse import parse_mathml

    return Run(
        text="￼",
        style=replace(BODY, equation=replace(parse_mathml(xml), display=False)),
    )


# --- tables --------------------------------------------------------------------
def cell_para(
    text: str,
    patch: dict[str, Any] | None = None,
    runs: Sequence[Run] | None = None,
) -> Paragraph:
    return Paragraph(
        id=id(),
        revision=0,
        runs=(
            tuple(runs)
            if runs is not None
            else (run(text, {"font_size_px": 14.0, **(patch or {})}),)
        ),
        style=replace(PARA, line_height=1.35, space_after_px=0.0),
    )


def cell(
    text: str,
    patch: dict[str, Any] | None = None,
    opts: dict[str, Any] | None = None,
) -> TableCell:
    return TableCell(
        id=id(),
        blocks=(cell_para(text, patch),),
        **(opts or {}),
    )


def merged_table() -> TableBlock:
    return TableBlock(
        id=id(),
        revision=0,
        rows=(
            TableRow(
                cells=(
                    cell(
                        "Merged header spanning all three columns",
                        {"bold": True, "color": "#fff"},
                        {"col_span": 3, "shading": "#1a73e8"},
                    ),
                )
            ),
            TableRow(
                cells=(
                    cell(
                        "Spans\n2 rows",
                        {"bold": True},
                        {"row_span": 2, "shading": "#e8f0fe"},
                    ),
                    cell("B1"),
                    cell("C1"),
                )
            ),
            TableRow(cells=(cell("B2"), cell("C2", {"color": "#188038"}))),
        ),
    )


def v_align_table() -> TableBlock:
    return TableBlock(
        id=id(),
        revision=0,
        col_fractions=(0.4, 0.2, 0.2, 0.2),
        rows=(
            TableRow(
                cells=(
                    cell("vAlign", {"bold": True, "color": "#fff"}, {"shading": "#1a73e8"}),
                    cell("top", {"bold": True, "color": "#fff"}, {"shading": "#1a73e8"}),
                    cell("center", {"bold": True, "color": "#fff"}, {"shading": "#1a73e8"}),
                    cell("bottom", {"bold": True, "color": "#fff"}, {"shading": "#1a73e8"}),
                )
            ),
            TableRow(
                cells=(
                    cell(
                        "This tall cell holds several lines of text so the row grows well "
                        "past the height of a single line - making the vertical position of "
                        "its short neighbours visible.\nLine two.\nLine three.\nLine four."
                    ),
                    cell("top", {"color": "#188038"}, {"v_align": "top"}),
                    cell("center", {"color": "#188038"}, {"v_align": "center"}),
                    cell("bottom", {"color": "#188038"}, {"v_align": "bottom"}),
                )
            ),
        ),
    )


def advanced_props_table() -> TableBlock:
    return TableBlock(
        id=id(),
        revision=0,
        col_fractions=(0.4, 0.2, 0.2, 0.2),
        indent_px=36.0,
        bidi_visual=True,
        overlap="never",
        caption="Leaderboard",
        description="A right-to-left, indented table demonstrating table properties.",
        rows=(
            TableRow(
                cells=(
                    cell(
                        "Standings",
                        {"bold": True, "color": "#fff"},
                        {"shading": "#9c27b0", "text_direction": "tbRl"},
                    ),
                    cell(
                        "Rank 1",
                        {"bold": True, "color": "#fff"},
                        {"shading": "#9c27b0", "no_wrap": True},
                    ),
                    cell(
                        "Rank 2",
                        {"bold": True, "color": "#fff"},
                        {"shading": "#9c27b0", "no_wrap": True},
                    ),
                    cell(
                        "Rank 3",
                        {"bold": True, "color": "#fff"},
                        {"shading": "#9c27b0", "no_wrap": True},
                    ),
                )
            ),
            TableRow(
                cells=(
                    cell("Points", {"bold": True}),
                    cell("980", {"color": "#188038"}, {"hide_mark": True}),
                    cell("845", {"color": "#188038"}, {"hide_mark": True}),
                    cell("712", {"color": "#188038"}, {"hide_mark": True}),
                )
            ),
        ),
    )


def vertical_text_table() -> TableBlock:
    return TableBlock(
        id=id(),
        revision=0,
        width_mode="autofitContents",
        rows=(
            TableRow(
                cells=(
                    cell(
                        "Top→bottom (tbRl)",
                        {"bold": True, "color": "#fff"},
                        {"shading": "#00897b", "text_direction": "tbRl"},
                    ),
                    cell("North"),
                    cell("South"),
                    cell("East"),
                )
            ),
            TableRow(
                cells=(
                    cell(
                        "Bottom→top (btLr)",
                        {"bold": True, "color": "#fff"},
                        {"shading": "#00897b", "text_direction": "btLr"},
                    ),
                    cell("120"),
                    cell("96"),
                    cell("141"),
                )
            ),
        ),
    )


def dir_cell_para(runs: Sequence[Run], direction: Literal["rtl"] | None = None) -> Paragraph:
    patch: dict[str, Any] = {
        "line_height": 1.35,
        "space_after_px": 0.0,
        **({"direction": direction} if direction else {}),
    }
    return Paragraph(
        id=id(),
        revision=0,
        runs=tuple(runs),
        style=replace(PARA, **patch),
    )


def dir_cell(
    runs: Sequence[Run],
    direction: Literal["rtl"] | None = None,
    opts: dict[str, Any] | None = None,
) -> TableCell:
    return TableCell(
        id=id(),
        blocks=(dir_cell_para(runs, direction),),
        **(opts or {}),
    )


def bidi_cjk_table() -> TableBlock:
    header = {"bold": True, "font_size_px": 14.0, "color": "#fff"}
    return TableBlock(
        id=id(),
        revision=0,
        rows=(
            TableRow(
                cells=(
                    dir_cell(
                        [run("العربية (RTL)", header)],
                        "rtl",
                        {"shading": "#1a73e8"},
                    ),
                    dir_cell(
                        [run("日本語 (CJK)", header)],
                        None,
                        {"shading": "#1a73e8"},
                    ),
                    dir_cell(
                        [run("Control + field", header)],
                        None,
                        {"shading": "#1a73e8"},
                    ),
                )
            ),
            TableRow(
                cells=(
                    dir_cell(
                        [
                            run(
                                "نص عربي داخل خلية، يُحاذى إلى اليمين تلقائيًا.",
                                {"font_size_px": 14.0},
                            )
                        ],
                        "rtl",
                    ),
                    dir_cell(
                        [
                            run(
                                "日本語のセル。スペースなしで折り返し、禁則処理も働きます。",
                                {"font_size_px": 14.0},
                            )
                        ],
                    ),
                    dir_cell(
                        [
                            sdt_run(
                                SdtProps(type="plainText", alias="RTL value"),
                                "قيمة قابلة للتحرير",
                                {"font_size_px": 14.0},
                            ),
                            run(" · ص ", {"font_size_px": 14.0}),
                            page_field(),
                        ],
                        "rtl",
                    ),
                )
            ),
        ),
    )


def tall_table() -> TableBlock:
    return TableBlock(
        id=id(),
        revision=0,
        rows=(
            TableRow(
                cells=(
                    cell("#", {"bold": True}),
                    cell("Feature", {"bold": True}),
                    cell("Status", {"bold": True}),
                )
            ),
            *(
                TableRow(
                    cells=(
                        cell(str(i + 1)),
                        cell(
                            f"Demonstrated capability number {i + 1} that keeps the table "
                            "running past the bottom of the page"
                        ),
                        cell("✓ supported", {"color": "#188038"}),
                    )
                )
                for i in range(22)
            ),
        ),
    )


def row_props_table() -> TableBlock:

    def head(text: str) -> TableCell:
        return cell(text, {"bold": True, "color": "#fff"}, {"shading": "#1a73e8"})

    header_props = RowProps(repeat_header=True)
    return TableBlock(
        id=id(),
        revision=0,
        col_fractions=(0.1, 0.6, 0.3),
        rows=(
            TableRow(cells=(head("#"), head("Row property"), head("Effect")), props=header_props),
            TableRow(
                cells=(
                    cell("0"),
                    cell("trHeight - exact 44px"),
                    cell("forced to exactly 44px tall", {"color": "#188038"}),
                ),
                props=RowProps(height=RowHeight(value=44.0, rule="exact")),
            ),
            *(
                TableRow(
                    cells=(
                        cell(str(i + 1)),
                        cell(f"cantSplit data row {i + 1} - kept whole across a page break"),
                        cell("✓", {"color": "#188038"}),
                    ),
                    props=RowProps(cant_split=True),
                )
                for i in range(20)
            ),
        ),
    )


def autofit_table() -> TableBlock:
    return TableBlock(
        id=id(),
        revision=0,
        width_mode="autofitContents",
        rows=(
            TableRow(
                cells=(
                    cell("ID", {"bold": True}),
                    cell("Name", {"bold": True}),
                    cell("Notes", {"bold": True}),
                )
            ),
            TableRow(cells=(cell("1"), cell("Ada Lovelace"), cell("first programmer"))),
            TableRow(cells=(cell("2"), cell("Grace Hopper"), cell("compiler pioneer"))),
            TableRow(cells=(cell("3"), cell("Linus Torvalds"), cell("kernel maintainer"))),
        ),
    )


def table_defaults_table() -> TableBlock:
    rule = CellBorder(color="#1a73e8", width_px=1.0)
    fill = "#eef5ff"
    pad = CellMargin(top=6.0, right=10.0, bottom=6.0, left=10.0)

    # Uniform border box (same rule on every edge) - the cascade of the table-level
    # default onto each cell, so the canvas renderer draws the blue grid.
    def c(text: str, patch: dict[str, Any] | None = None) -> TableCell:
        return cell(
            text,
            patch,
            {
                "shading": fill,
                "margin": pad,
                "borders": CellBorders(top=rule, right=rule, bottom=rule, left=rule),
            },
        )

    return TableBlock(
        id=id(),
        revision=0,
        default_borders=TableBorders(
            top=rule,
            right=rule,
            bottom=rule,
            left=rule,
            inside_h=rule,
            inside_v=rule,
        ),
        default_shading=fill,
        default_cell_margin=pad,
        rows=(
            TableRow(
                cells=(
                    c("Table-level default", {"bold": True}),
                    c("OOXML carrier (tblPr)", {"bold": True}),
                )
            ),
            TableRow(cells=(c("Borders (outer + interior)"), c("w:tblBorders"))),
            TableRow(cells=(c("Shading fill"), c("w:shd"))),
            TableRow(cells=(c("Cell margins / padding"), c("w:tblCellMar"))),
            # A cell that explicitly CLEARS the table default shading -
            # OOXML's "No Color". It stays unshaded (white) among its shaded siblings and
            # re-emits <w:shd w:val="clear" w:fill="auto"/> so the clear round-trips.
            TableRow(
                cells=(
                    c('Explicit clear ("No Color")'),
                    cell(
                        "w:shd val=clear fill=auto",
                        {},
                        {
                            "shading_cleared": True,
                            "margin": pad,
                            "borders": CellBorders(top=rule, right=rule, bottom=rule, left=rule),
                        },
                    ),
                )
            ),
        ),
    )


# MathML sources for the equations demo (Presentation MathML, the W3C standard).
MATH_QUADRATIC = (
    "<math><mi>x</mi><mo>=</mo><mfrac><mrow><mo>-</mo><mi>b</mi><mo>±</mo>"
    "<msqrt><mrow><msup><mi>b</mi><mn>2</mn></msup><mo>-</mo><mn>4</mn><mi>a</mi><mi>c</mi></mrow></msqrt>"
    "</mrow><mrow><mn>2</mn><mi>a</mi></mrow></mfrac></math>"
)
MATH_SUM = (
    "<math><munderover><mo>∑</mo><mrow><mi>n</mi><mo>=</mo><mn>1</mn></mrow><mo>∞</mo></munderover>"
    "<mfrac><mn>1</mn><msup><mi>n</mi><mn>2</mn></msup></mfrac><mo>=</mo>"
    "<mfrac><msup><mi>π</mi><mn>2</mn></msup><mn>6</mn></mfrac></math>"
)
MATH_INTEGRAL = (
    "<math><munderover><mo>∫</mo><mrow><mo>-</mo><mi>∞</mi></mrow><mo>∞</mo></munderover>"
    "<msup><mi>e</mi><mrow><mo>-</mo><msup><mi>x</mi><mn>2</mn></msup></mrow></msup>"
    '<mspace width="0.2em"/><mi>d</mi><mi>x</mi><mo>=</mo><msqrt><mi>π</mi></msqrt></math>'
)
MATH_EULER = (
    "<math><msup><mi>e</mi><mrow><mi>i</mi><mi>π</mi></mrow></msup>"
    "<mo>+</mo><mn>1</mn><mo>=</mo><mn>0</mn></math>"
)
MATH_MATRIX = (
    '<math><mfenced open="[" close="]"><mtable>'
    "<mtr><mtd><mn>1</mn></mtd><mtd><mn>0</mn></mtd></mtr>"
    "<mtr><mtd><mn>0</mn></mtd><mtd><mn>1</mn></mtd></mtr></mtable></mfenced></math>"
)

LOREM = (
    "Lorem ipsum dolor sit amet, consectetur adipiscing elit, sed do eiusmod tempor "
    "incididunt ut labore et dolore magna aliqua. Ut enim ad minim veniam, quis nostrud "
    "exercitation ullamco laboris nisi ut aliquip ex ea commodo consequat. "
)


def sample_doc() -> Document:
    # Footnote body referenced by a marker run below.
    footnotes["fn1"] = (
        para(
            [
                run(
                    "Footnotes lay out at the bottom of their page, with a separator rule "
                    "- just like OOXML.",
                    {"font_size_px": 12.0},
                )
            ],
            {"space_after_px": 0.0},
        ),
    )
    # Endnote body referenced by a marker run below - collected at the document end.
    endnotes["en1"] = (
        para(
            [
                run(
                    "Endnotes collect at the very end of the document, under their own "
                    "separator rule - OOXML's “end of document” placement.",
                    {"font_size_px": 12.0},
                )
            ],
            {"space_after_px": 0.0},
        ),
    )

    # --- body content (headings register themselves for the TOC) -----------------
    fields_heading = heading("Fields", 1)
    fields_para = para(
        [
            run(
                "Fields are first-class objects you can insert and edit (right-click → "
                "Insert Field). Today is "
            ),
            date_field("MMMM d, yyyy"),
            run(", this is page "),
            page_field(),
            run(". A conditional (IF) field can branch: "),
            if_field("2", ">", "1", "the condition held", "it did not"),
            run(". Each is outlined like a content control and recomputes on Update Field."),
        ]
    )

    cc_heading = heading("Content controls", 1)
    cc_para = para(
        [
            run("Every Word content-control kind round-trips: "),
            sdt_run(SdtProps(type="richText", alias="Rich text"), "rich text"),
            run(", "),
            sdt_run(SdtProps(type="plainText", alias="Plain text"), "plain text"),
            run(", a dropdown "),
            sdt_run(
                SdtProps(
                    type="dropDown",
                    alias="Choice",
                    list_items=(
                        SdtListItem(display="One", value="1"),
                        SdtListItem(display="Two", value="2"),
                    ),
                ),
                "One",
            ),
            run(", a combo box "),
            sdt_run(
                SdtProps(
                    type="comboBox",
                    alias="Combo",
                    list_items=(
                        SdtListItem(display="Alpha", value="a"),
                        SdtListItem(display="Beta", value="b"),
                        SdtListItem(display="Gamma", value="g"),
                    ),
                ),
                "Alpha",
            ),
            run(", a date picker "),
            sdt_run(
                SdtProps(type="date", alias="Pick a date", date_format="M/d/yyyy"),
                "6/16/2026",
            ),
            run(", and a checkbox "),
            sdt_run(SdtProps(type="checkbox", checked=True), "☒"),
            run("."),
        ]
    )

    # Nested controls: an outer control wrapping an inner one (runs share a path
    # prefix). And a block-level "section" control wrapping a whole paragraph + a
    # table whose value cell holds its own inner control (the report-style pattern).
    cc_outer = sdt_id(SdtProps(type="richText", alias="Outer control"))
    cc_inner = sdt_id(SdtProps(type="richText", alias="Inner control"))
    cc_nested_para = para(
        [
            run("Controls can also nest: here an "),
            run("outer control wraps ", {"sdt_path": (cc_outer,)}),
            run("an inner control", {"sdt_path": (cc_outer, cc_inner)}),
            run(" and trailing text", {"sdt_path": (cc_outer,)}),
            run("."),
        ]
    )

    cc_section = sdt_id(SdtProps(type="richText", alias="Section (block-level control)"))
    cc_fee = sdt_id(SdtProps(type="richText", alias="Appraisal Fee"))
    cc_section_intro = replace(
        para(
            [
                run(
                    "A block-level control can wrap whole paragraphs and tables - this "
                    "paragraph and the table below are one control, with an inner control "
                    "around just the value:"
                )
            ],
            {"space_after_px": 6.0},
        ),
        sdt_path=(cc_section,),
    )
    cc_section_table = TableBlock(
        id=id(),
        revision=0,
        sdt_path=(cc_section,),
        rows=(
            TableRow(cells=(cell("Field", {"bold": True}), cell("Value", {"bold": True}))),
            TableRow(
                cells=(
                    cell("Appraisal Fee", {}),
                    TableCell(
                        id=id(),
                        blocks=(
                            cell_para(
                                "",
                                {},
                                [run("$200.00", {"font_size_px": 14.0, "sdt_path": (cc_fee,)})],
                            ),
                        ),
                    ),
                )
            ),
        ),
    )

    tables_heading = heading("Tables", 1)
    field_in_cell_table = TableBlock(
        id=id(),
        revision=0,
        rows=(
            TableRow(cells=(cell("Metric", {"bold": True}), cell("Value", {"bold": True}))),
            TableRow(
                cells=(
                    cell("Rendered on", {}),
                    TableCell(id=id(), blocks=(cell_para("", {}, [date_field("yyyy-MM-dd")]),)),
                )
            ),
            TableRow(
                cells=(
                    cell("Page", {}),
                    TableCell(
                        id=id(),
                        blocks=(
                            cell_para(
                                "",
                                {},
                                [run("p. ", {"font_size_px": 14.0}), page_field()],
                            ),
                        ),
                    ),
                )
            ),
        ),
    )

    rich_heading = heading("Rich text, lists & images", 1)

    body_blocks: list[Block] = [
        fields_heading,
        fields_para,
        para(
            [
                run("Footnotes", {"bold": True}),
                run(" are supported too"),
                run("1", {"footnote_ref": "fn1", "vertical_align": "super", "font_size_px": 11.0}),
                run(". So is "),
                run("hidden metadata", {"hidden": True}),
                run("bookmarked text", {}),
                run(" and inline formatting: "),
                run("bold", {"bold": True}),
                run(", "),
                run("italic", {"italic": True}),
                run(", "),
                run("underline", {"underline": True}),
                run(", "),
                run("strike", {"strikethrough": True}),
                run(", "),
                run("highlight", {"highlight_color": "#fff3a3"}),
                run(", "),
                run("x", {}),
                run("2", {"vertical_align": "super", "font_size_px": 11.0}),
                run(", and a "),
                run(
                    "hyperlink",
                    {
                        "link": "https://github.com/berkaygediz/SolidWriting",
                        "color": "#0b57d0",
                        "underline": True,
                    },
                ),
                run("."),
            ]
        ),
        # Cross-references give bookmarks a consumer: REF echoes the bookmarked
        # text, PAGEREF resolves its page. Both are real REF/PAGEREF fields - right-click
        # Use Update Field to refresh; the hyperlink dialog can link "#sample" too.
        para(
            [
                run("Cross-reference - the "),
                run(
                    "bookmarked text",
                    {"italic": True, "link": "#sample", "color": "#0b57d0", "underline": True},
                ),
                run(" above is now referable: "),
                field_run(
                    FieldSpecRef(bookmark="sample"),
                    "bookmarked text",
                    {"italic": True},
                ),
                run(" (REF) on page "),
                field_run(FieldSpecPageRef(bookmark="sample"), "1"),
                run(" (PAGEREF)."),
            ]
        ),
        # Underline styles + colors (w:u val + color) - double/dotted/dashed/wave/thick.
        para(
            [
                run("Underlines carry a "),
                run("style", {"italic": True}),
                run(" and an optional "),
                run("color", {"italic": True}),
                run(": "),
                run("double", {"underline": True, "underline_style": "double"}),
                run(", "),
                run("dotted", {"underline": True, "underline_style": "dotted"}),
                run(", "),
                run("dashed", {"underline": True, "underline_style": "dash"}),
                run(", "),
                run("dot-dash", {"underline": True, "underline_style": "dotDash"}),
                run(", "),
                run("thick", {"underline": True, "underline_style": "thick"}),
                run(", "),
                run(
                    "a red wavy",
                    {"underline": True, "underline_style": "wave", "underline_color": "#d93025"},
                ),
                run(", and "),
                run(
                    "a blue double",
                    {"underline": True, "underline_style": "double", "underline_color": "#1a73e8"},
                ),
                run(" - each round-trips through OOXML's w:u (style + color)."),
            ]
        ),
        # Minor run typography & effects (w:rPr extras): dstrike, position, w:w scaling,
        # kern, emphasis, outline/shadow/emboss/imprint, run border (w:bdr), fitText.
        para(
            [
                run("Minor run effects: "),
                run("double strike", {"double_strikethrough": True}),
                run(", "),
                run("raised", {"position_px": 4.0}),
                run(" and "),
                run("lowered", {"position_px": -4.0}),
                run(" text, "),
                run("w i d e", {"width_scale_pct": 180.0}),
                run(" and "),
                run("narrow", {"width_scale_pct": 66.0}),
                run(" scaling, "),
                run("kerned", {"kerning_min_px": 12.0}),
                run(", "),
                run("emphasis", {"emphasis_mark": "dot"}),
                run(", "),
                run("outline", {"outline": True}),
                run(", "),
                run("shadow", {"shadow": True}),
                run(", "),
                run("emboss", {"emboss": True}),
                run(", "),
                run("imprint", {"imprint": True}),
                run(", a "),
                run("bordered", {"run_border": CellBorder(color="#1a73e8", width_px=1.0)}),
                run(" run, a "),
                run("grid-snap-off", {"snap_to_grid": False}),
                run(" run (w:snapToGrid), a "),
                run("French-tagged", {"lang": RunLang(val="fr-FR")}),
                run(" run (w:lang), and "),
                run("fitText", {"fit_text_px": 60.0}),
                run(" - all round-trip through OOXML's w:rPr."),
            ]
        ),
        # Case transforms (w:caps / w:smallCaps): the model text stays as typed; only the
        # rendered glyphs are uppercased (small caps additionally shrinks the lowercase ones).
        para(
            [
                run("Case transforms: "),
                run("all caps", {"caps": True}),
                run(" (w:caps) and "),
                run("Small Caps", {"small_caps": True}),
                run(" (w:smallCaps) - both render UPPERCASED, "),
                run("while the underlying text stays exactly as authored."),
            ],
            {"space_before_px": 4.0},
        ),
        cc_heading,
        cc_para,
        cc_nested_para,
        cc_section_intro,
        cc_section_table,
        tables_heading,
        para(
            [run("Merged cells (column- and row-spanning), shading and borders:")],
            {"space_after_px": 6.0},
        ),
        merged_table(),
        para(
            [
                run(
                    "Cell vertical alignment (w:vAlign) - short labels sit top, centered and "
                    "bottom within a tall row:"
                )
            ],
            {"space_before_px": 10.0, "space_after_px": 6.0},
        ),
        v_align_table(),
        para(
            [
                run(
                    "Minor & advanced table props (w:tblInd indent, w:bidiVisual right-to-left "
                    "columns, w:textDirection / w:noWrap cells, plus caption/description "
                    "alt text):"
                )
            ],
            {"space_before_px": 10.0, "space_after_px": 6.0},
        ),
        advanced_props_table(),
        para(
            [
                run(
                    "Vertical cell text (w:textDirection) - the first column's headers are "
                    "rotated 90°: tbRl (top→bottom, clockwise) and btLr (bottom→top, "
                    "counter-clockwise). AutoFit keeps the rotated column narrow while its "
                    "row grows tall:"
                )
            ],
            {"space_before_px": 10.0, "space_after_px": 6.0},
        ),
        vertical_text_table(),
        para(
            [run("Fields work inside table cells too:")],
            {"space_before_px": 10.0, "space_after_px": 6.0},
        ),
        field_in_cell_table,
        para(
            [run("And a table tall enough to paginate across pages - rows break cleanly:")],
            {"space_before_px": 10.0, "space_after_px": 6.0},
        ),
        tall_table(),
        para(
            [
                run(
                    "Row properties (w:trPr) - a repeating header row (re-drawn atop each "
                    "page), an exact-height row, and cant-split data rows kept whole:"
                )
            ],
            {"space_before_px": 10.0, "space_after_px": 6.0},
        ),
        row_props_table(),
        para(
            [
                run(
                    "AutoFit to Contents - columns are solved from cell content so the table "
                    "shrinks to fit (Table → AutoFit, or drag a border to pin it back to "
                    "fixed widths):"
                )
            ],
            {"space_before_px": 10.0, "space_after_px": 6.0},
        ),
        autofit_table(),
        para(
            [
                run(
                    "Table-level defaults - borders, a shading fill and cell padding set once "
                    "on the table (w:tblBorders / w:shd / w:tblCellMar) and round-tripped at "
                    "that level instead of being baked onto every cell:"
                )
            ],
            {"space_before_px": 10.0, "space_after_px": 6.0},
        ),
        table_defaults_table(),
        rich_heading,
        para([run("An inline block image:")], {"space_after_px": 6.0}),
        image(360.0, 110.0, "center", "block"),
        para([run("A square-wrapped image floats and text flows around it. " + LOREM * 3)]),
        image(150.0, 110.0, "left", "square"),
        para(
            [
                run(
                    "A rotated image (18°) - the rotate handle spins it and a:xfrm@rot "
                    "round-trips:"
                )
            ],
            {"space_before_px": 6.0, "space_after_px": 4.0},
        ),
        image(150.0, 110.0, "center", "block", 18.0),
        # --- Drawing shapes (DrawingML wps:wsp) ------------------------------------
        heading("Drawing shapes", 2),
        para(
            [
                run(
                    "Vector preset shapes (OOXML wps:wsp / a:prstGeom) draw in the flow like "
                    "an image - selectable, drag-resizable, and round-tripping losslessly to "
                    ".docx. Fill and outline (colour, width, dash) are editable from the "
                    "shape's floating toolbar and the ribbon Shape group."
                )
            ],
            {"space_after_px": 6.0},
        ),
        para(
            [
                run(
                    "The preset gallery - Lines, Basic Shapes (rectangle, rounded rectangle, "
                    "ellipse, triangle, diamond, pentagon, hexagon, 5-point star, "
                    "parallelogram, trapezoid) and Block Arrows (right/left/up/down), each "
                    "with its own fill + outline:"
                )
            ],
            {"space_after_px": 4.0},
        ),
        shape(
            "rect",
            150.0,
            80.0,
            "left",
            ShapeFillSolid(color="#bcd6ef"),
            ShapeStrokeSolid(color="#41719c", width_pt=1.5),
        ),
        shape(
            "roundRect",
            150.0,
            80.0,
            "left",
            ShapeFillSolid(color="#d9ead3"),
            ShapeStrokeSolid(color="#38761d", width_pt=1.5),
            0.0,
            {"adj": 18000.0},
        ),
        shape(
            "ellipse",
            150.0,
            90.0,
            "left",
            ShapeFillSolid(color="#f4cccc"),
            ShapeStrokeSolid(color="#cc4125", width_pt=1.0),
        ),
        shape(
            "triangle",
            130.0,
            90.0,
            "center",
            ShapeFillSolid(color="#fce5cd"),
            ShapeStrokeSolid(color="#e69138", width_pt=1.5),
        ),
        shape(
            "diamond",
            130.0,
            90.0,
            "center",
            ShapeFillSolid(color="#d9d2e9"),
            ShapeStrokeSolid(color="#674ea7", width_pt=1.5),
        ),
        shape(
            "pentagon",
            120.0,
            100.0,
            "center",
            ShapeFillSolid(color="#d0e0e3"),
            ShapeStrokeSolid(color="#134f5c", width_pt=1.5),
        ),
        shape(
            "hexagon",
            140.0,
            90.0,
            "center",
            ShapeFillSolid(color="#fff2cc"),
            ShapeStrokeSolid(color="#bf9000", width_pt=1.5),
        ),
        shape(
            "star5",
            120.0,
            120.0,
            "center",
            ShapeFillSolid(color="#ffe599"),
            ShapeStrokeSolid(color="#bf9000", width_pt=1.5),
        ),
        shape(
            "parallelogram",
            150.0,
            80.0,
            "left",
            ShapeFillSolid(color="#d9d2e9"),
            ShapeStrokeSolid(color="#674ea7", width_pt=1.5),
        ),
        shape(
            "trapezoid",
            150.0,
            80.0,
            "left",
            ShapeFillSolid(color="#c9daf8"),
            ShapeStrokeSolid(color="#3d85c6", width_pt=1.5),
        ),
        shape(
            "rightArrow",
            180.0,
            70.0,
            "right",
            ShapeFillSolid(color="#c9daf8"),
            ShapeStrokeSolid(color="#3d6ea5", width_pt=1.5),
        ),
        shape(
            "leftArrow",
            180.0,
            70.0,
            "right",
            ShapeFillSolid(color="#ead1dc"),
            ShapeStrokeSolid(color="#a64d79", width_pt=1.5),
        ),
        shape(
            "upArrow",
            80.0,
            120.0,
            "center",
            ShapeFillSolid(color="#d9ead3"),
            ShapeStrokeSolid(color="#38761d", width_pt=1.5),
        ),
        shape(
            "downArrow",
            80.0,
            120.0,
            "center",
            ShapeFillSolid(color="#f4cccc"),
            ShapeStrokeSolid(color="#cc4125", width_pt=1.5),
        ),
        para(
            [run("Outline styles - solid, dash, dot, dash-dot and a thick long-dash:")],
            {"space_before_px": 8.0, "space_after_px": 4.0},
        ),
        shape(
            "rect",
            150.0,
            56.0,
            "left",
            ShapeFillSolid(color="#eeeeee"),
            ShapeStrokeSolid(color="#333333", width_pt=1.5),
        ),
        shape(
            "rect",
            150.0,
            56.0,
            "left",
            ShapeFillSolid(color="#eeeeee"),
            ShapeStrokeSolid(color="#333333", width_pt=1.5, dash="dash"),
        ),
        shape(
            "rect",
            150.0,
            56.0,
            "left",
            ShapeFillSolid(color="#eeeeee"),
            ShapeStrokeSolid(color="#333333", width_pt=1.5, dash="dot"),
        ),
        shape(
            "rect",
            150.0,
            56.0,
            "left",
            ShapeFillSolid(color="#eeeeee"),
            ShapeStrokeSolid(color="#333333", width_pt=1.5, dash="dashDot"),
        ),
        shape(
            "rect",
            150.0,
            56.0,
            "left",
            ShapeFillSolid(color="#eeeeee"),
            ShapeStrokeSolid(color="#333333", width_pt=3.0, dash="lgDash"),
        ),
        para(
            [
                run(
                    "Fill variants - a stroke-only diagonal line (no fill) and an "
                    "outline-only rectangle (no fill):"
                )
            ],
            {"space_before_px": 8.0, "space_after_px": 4.0},
        ),
        shape(
            "line",
            200.0,
            60.0,
            "left",
            ShapeFillNone(),
            ShapeStrokeSolid(color="#38761d", width_pt=2.0),
        ),
        shape(
            "rect",
            160.0,
            70.0,
            "left",
            ShapeFillNone(),
            ShapeStrokeSolid(color="#674ea7", width_pt=1.0),
        ),
        para(
            [
                run(
                    "A rotated rectangle (20°) and a rotated arrow - a:xfrm@rot round-trips:"
                )
            ],
            {"space_before_px": 8.0, "space_after_px": 4.0},
        ),
        shape(
            "rect",
            150.0,
            90.0,
            "center",
            ShapeFillSolid(color="#fff2cc"),
            ShapeStrokeSolid(color="#bf9000", width_pt=1.5),
            20.0,
        ),
        shape(
            "rightArrow",
            170.0,
            80.0,
            "center",
            ShapeFillSolid(color="#d0e0e3"),
            ShapeStrokeSolid(color="#134f5c", width_pt=1.5),
            -15.0,
        ),
        para(
            [
                run(
                    "A text box - a shape carrying a body of text (OOXML wps:txbx). "
                    "Double-click (or select it and press Enter) to type inside; Escape "
                    "pops back out. Edits round-trip losslessly:"
                )
            ],
            {"space_before_px": 8.0, "space_after_px": 4.0},
        ),
        shape(
            "rect",
            300.0,
            96.0,
            "center",
            ShapeFillSolid(color="#fff2cc"),
            ShapeStrokeSolid(color="#bf9000", width_pt=1.0),
            None,
            None,
            (
                "Editable text box",
                "Double-click to edit this text, then click away to commit.",
            ),
        ),
        para(
            [
                run(
                    "A freeform custom geometry (OOXML a:custGeom) - a five-pointed star "
                    "traced as a path of line segments rather than a preset. The path is "
                    "stored in normalized box coordinates and round-trips losslessly "
                    "to .docx:"
                )
            ],
            {"space_before_px": 8.0, "space_after_px": 4.0},
        ),
        shape(
            "rect",
            120.0,
            120.0,
            "center",
            ShapeFillSolid(color="#ffe599"),
            ShapeStrokeSolid(color="#bf9000", width_pt=1.5),
            None,
            None,
            None,
            {"custom": STAR_PATH},
        ),
        # --- Shape positioning: wrap / float anchor / z-order ----------
        heading("Shape positioning - wrap, float & z-order", 3),
        para(
            [
                run(
                    "A square-wrapped shape floats at the margin and the paragraph text "
                    "flows around it, exactly like a square-wrapped image:"
                )
            ],
            {"space_before_px": 6.0, "space_after_px": 4.0},
        ),
        shape(
            "ellipse",
            130.0,
            100.0,
            "left",
            ShapeFillSolid(color="#d9ead3"),
            ShapeStrokeSolid(color="#38761d", width_pt=1.25),
            None,
            None,
            None,
            {"wrap": "square"},
        ),
        para(
            [
                run(
                    "Square wrap lifts the shape out of the block flow and registers a float "
                    "so following text re-breaks beside it. " + LOREM * 4
                )
            ]
        ),
        para(
            [
                run(
                    "Below, two absolutely-anchored shapes overlap: the second has a higher "
                    "z-order so it paints on top. A third shape sits BEHIND this text (a soft "
                    "background tint) while text stays selectable, and a fourth sits IN FRONT "
                    "of it."
                )
            ],
            {"space_before_px": 8.0, "space_after_px": 4.0},
        ),
        # Overlapping anchored shapes - same layer, different z (higher paints on top).
        shape(
            "rect",
            150.0,
            90.0,
            "left",
            ShapeFillSolid(color="#c9daf8"),
            ShapeStrokeSolid(color="#3d85c6", width_pt=1.0),
            None,
            None,
            None,
            {
                "anchor": ImageAnchor(
                    behind=False,
                    offset_x_px=20.0,
                    offset_y_px=0.0,
                    rel_from_h="margin",
                    rel_from_v="paragraph",
                    z=1,
                )
            },
        ),
        shape(
            "ellipse",
            150.0,
            90.0,
            "left",
            ShapeFillSolid(color="#fce5cd"),
            ShapeStrokeSolid(color="#e69138", width_pt=1.0),
            None,
            None,
            None,
            {
                "anchor": ImageAnchor(
                    behind=False,
                    offset_x_px=90.0,
                    offset_y_px=30.0,
                    rel_from_h="margin",
                    rel_from_v="paragraph",
                    z=2,
                )
            },
        ),
        # Behind-text tint (selectable text stays on top) + an in-front-of-text accent.
        shape(
            "rect",
            260.0,
            70.0,
            "left",
            ShapeFillSolid(color="#fff2cc"),
            ShapeStrokeNone(),
            None,
            None,
            None,
            {
                "anchor": ImageAnchor(
                    behind=True,
                    offset_x_px=0.0,
                    offset_y_px=120.0,
                    rel_from_h="margin",
                    rel_from_v="paragraph",
                    z=-1,
                )
            },
        ),
        shape(
            "ellipse",
            80.0,
            80.0,
            "left",
            ShapeFillSolid(color="#ead1dc"),
            ShapeStrokeSolid(color="#a64d79", width_pt=1.0),
            None,
            None,
            None,
            {
                "anchor": ImageAnchor(
                    behind=False,
                    offset_x_px=230.0,
                    offset_y_px=110.0,
                    rel_from_h="margin",
                    rel_from_v="paragraph",
                    z=3,
                )
            },
        ),
        para(
            [
                run(
                    "Anchored shapes do not occupy vertical flow space, so this line follows "
                    "the previous paragraph directly while the shapes float over/under it. "
                    + LOREM * 2
                )
            ],
            {"space_before_px": 4.0},
        ),
        para(
            [
                run(
                    "A grouped drawing (OOXML wpg:wgp) bundles several shapes into one "
                    "object - selecting, moving or resizing the group transforms every "
                    "member together. This group is a small flow diagram: two labelled "
                    "boxes joined by an arrow."
                )
            ],
            {"space_before_px": 8.0, "space_after_px": 4.0},
        ),
        shape_group(
            360.0,
            96.0,
            "center",
            [
                GroupChild(
                    preset="roundRect",
                    x_px=0.0,
                    y_px=20.0,
                    w=130.0,
                    h=56.0,
                    fill=ShapeFillSolid(color="#d9ead3"),
                    stroke=ShapeStrokeSolid(color="#38761d", width_pt=1.5),
                    text=("Input",),
                ),
                GroupChild(
                    preset="rightArrow",
                    x_px=140.0,
                    y_px=36.0,
                    w=80.0,
                    h=24.0,
                    fill=ShapeFillSolid(color="#fff2cc"),
                    stroke=ShapeStrokeSolid(color="#bf9000", width_pt=1.0),
                ),
                GroupChild(
                    preset="roundRect",
                    x_px=230.0,
                    y_px=20.0,
                    w=130.0,
                    h=56.0,
                    fill=ShapeFillSolid(color="#c9daf8"),
                    stroke=ShapeStrokeSolid(color="#3d85c6", width_pt=1.5),
                    text=("Output",),
                ),
            ],
        ),
        para(
            [run("Multilevel numbered list:")],
            {"space_before_px": 8.0, "space_after_px": 4.0},
        ),
        para(
            [run("Model - invertible ops")],
            {"list": ParaListRef(list_id=DEFAULT_NUMBER_LIST_ID, level=0), "space_after_px": 2.0},
        ),
        para(
            [run("Layout - page flow")],
            {"list": ParaListRef(list_id=DEFAULT_NUMBER_LIST_ID, level=0), "space_after_px": 2.0},
        ),
        para(
            [run("line caches keyed by (revision, width)")],
            {"list": ParaListRef(list_id=DEFAULT_NUMBER_LIST_ID, level=1), "space_after_px": 2.0},
        ),
        para(
            [run("Paint - one text run per fragment")],
            {"list": ParaListRef(list_id=DEFAULT_NUMBER_LIST_ID, level=0), "space_after_px": 2.0},
        ),
        para([run("Bulleted list:")], {"space_before_px": 8.0, "space_after_px": 4.0}),
        para(
            [run("markers are paint-only")],
            {"list": ParaListRef(list_id=DEFAULT_BULLET_LIST_ID, level=0), "space_after_px": 2.0},
        ),
        para(
            [run("so caches survive renumbering")],
            {"list": ParaListRef(list_id=DEFAULT_BULLET_LIST_ID, level=1), "space_after_px": 2.0},
        ),
        para(
            [
                run(
                    "A fully justified, multi-page paragraph exercises line-level "
                    "pagination. " + LOREM * 12
                )
            ],
            {"align": "justify"},
        ),
        # --- Paragraph borders & shading (w:pBdr / paragraph w:shd) -----------------
        heading("Paragraph borders & shading", 1),
        para(
            [
                run(
                    "A whole paragraph can carry a border box and a background fill - OOXML's "
                    "w:pBdr and paragraph-level w:shd. The box hugs the paragraph between "
                    "its indents and round-trips to .docx and PDF."
                )
            ],
            {
                "space_before_px": 6.0,
                "borders": ParaBorders(
                    top=CellBorder(color="#1a73e8", width_px=1.0),
                    bottom=CellBorder(color="#1a73e8", width_px=1.0),
                    left=CellBorder(color="#1a73e8", width_px=1.0),
                    right=CellBorder(color="#1a73e8", width_px=1.0),
                ),
                "shading": "#eef4ff",
            },
        ),
        para(
            [
                run(
                    "Borders and shading are independent: this indented paragraph combines a "
                    "warm shading fill with a single thick double-ruled accent on its left "
                    "edge only - each edge of the box is configured on its own."
                )
            ],
            {
                "space_before_px": 6.0,
                "indent_left_px": 24.0,
                "indent_right_px": 24.0,
                "shading": "#fff3e0",
                "borders": ParaBorders(
                    left=CellBorder(color="#e8710a", width_px=3.0, style="double")
                ),
            },
        ),
        # Explicit "No Color" over a shaded named style. The "Callout" style
        # carries a green fill; the first paragraph inherits it, the second CLEARS it with
        # OOXML's "Shading → No Color" (w:shd w:val="clear" w:fill="auto") so the fill can't
        # silently return on the next save.
        para(
            [
                run(
                    "This paragraph uses the Callout style and inherits its green shading fill."
                )
            ],
            {"space_before_px": 6.0, "named_style": "Callout", "shading": "#d9ead3"},
        ),
        para(
            [
                run(
                    "This paragraph also uses Callout but explicitly clears the shading "
                    "(No Color) - the style's fill is overridden and stays cleared through a "
                    ".docx round-trip."
                )
            ],
            {"space_before_px": 6.0, "named_style": "Callout", "shading_cleared": True},
        ),
        # --- Contextual spacing: same-style runs sit tight (w:contextualSpacing) ---
        para(
            [
                run(
                    "Contextual spacing - each verse line below carries 12px after-spacing, "
                    "yet w:contextualSpacing collapses the gaps between adjacent same-style "
                    "paragraphs (OOXML's list-style default); only the run's outer edges keep "
                    "their space:"
                )
            ],
            {"space_before_px": 10.0, "space_after_px": 4.0},
        ),
        para([run("Roses are red,")], {"contextual_spacing": True, "space_after_px": 12.0}),
        para([run("violets are blue,")], {"contextual_spacing": True, "space_after_px": 12.0}),
        para(
            [run("contextual spacing keeps these lines tight,")],
            {"contextual_spacing": True, "space_after_px": 12.0},
        ),
        para(
            [run("the way OOXML's list paragraphs do.")],
            {"contextual_spacing": True, "space_after_px": 12.0},
        ),
        # Automatic paragraph spacing: OOXML's w:beforeAutospacing/afterAutospacing
        # attributes round-trip. The spacing is baked to an approximate auto value,
        # so a web-sourced doc's paragraphs don't collapse together.
        para(
            [
                run(
                    "This paragraph uses OOXML's automatic before/after spacing "
                    "(w:beforeAutospacing / w:afterAutospacing) rather than an explicit "
                    "value - common in documents converted from HTML."
                )
            ],
            {
                "space_before_auto": True,
                "space_after_auto": True,
                "space_before_px": 14.0,
                "space_after_px": 14.0,
            },
        ),
        # --- Minor paragraph properties -------------------------------
        heading("Minor paragraph properties", 1),
        para(
            [
                run(
                    "Lower-frequency w:pPr settings round-trip too. This paragraph turns OFF "
                    "widow/orphan control (w:widowControl), is excluded from line numbering "
                    "(w:suppressLineNumbers), and carries mirrored indents (w:mirrorIndents) "
                    "plus right-indent adjustment (w:adjustRightInd) - each preserved through "
                    "a .docx save and reopen. It also carries the unmodeled East-Asian / "
                    "hyphenation toggles (w:snapToGrid, w:suppressAutoHyphens, w:kinsoku, "
                    "w:overflowPunct, w:wordWrap, w:topLinePunct, w:autoSpaceDE, "
                    "w:autoSpaceDN), which survive the round-trip without any layout "
                    "behavior."
                )
            ],
            {
                "space_before_px": 6.0,
                "widow_control": False,
                "suppress_line_numbers": True,
                "mirror_indents": True,
                "adjust_right_ind": True,
                "snap_to_grid": False,
                "suppress_auto_hyphens": True,
                "kinsoku": False,
                "overflow_punct": True,
                "word_wrap": False,
                "top_line_punct": True,
                "auto_space_de": False,
                "auto_space_dn": False,
            },
        ),
        para(
            [
                run("And with extra line spacing, "),
                run("bottom", {"bold": True}),
                run(
                    " vertical line alignment (w:textAlignment) drops the text onto the "
                    "lower edge of each tall line box - set it to top, center or baseline "
                    "to move where the glyphs ride."
                ),
            ],
            {"space_before_px": 6.0, "line_height": 2.0, "text_alignment": "bottom"},
        ),
        # --- Miscellaneous OOXML round-trip: symbols, image crop, tab stop ----------
        heading("Miscellaneous OOXML - symbols, image crop & tab stops", 1),
        para(
            [
                run("Symbol-font glyphs (OOXML's "),
                run("w:sym", {"font_family": "Consolas, monospace", "font_size_px": 13.0}),
                run(
                    ") carry their font and code point, so they survive a round-trip instead "
                    "of becoming stray characters: "
                ),
                sym_run("Wingdings", "F04A"),
                run("  "),
                sym_run("Wingdings", "F0FC"),
                run("  "),
                sym_run("Wingdings", "F0E0"),
                run("  "),
                sym_run("Webdings", "F069"),
                run(" - each is a glyph from a symbol font, not text."),
            ],
            {"space_after_px": 8.0},
        ),
        para(
            [
                run(
                    "Image cropping (a:srcRect) trims the source to a window - here the same "
                    "tile is shown whole, then center-cropped:"
                )
            ],
            {"space_after_px": 6.0},
        ),
        image(150.0, 110.0, "left", "block"),
        cropped_image(
            150.0,
            110.0,
            ImageCrop(left=0.25, top=0.2, right=0.25, bottom=0.2),
        ),
        para(
            [
                run(
                    "Tab stops honor the document's default interval (w:defaultTabStop): "
                    "columns\tline up\tat\teach default tab."
                )
            ],
            {"space_before_px": 8.0},
        ),
        # --- Run-level typography: tracking, theme tints & script fonts ------------
        heading("Run-level typography - tracking, theme tints & script fonts", 1),
        para(
            [
                run(
                    "These run-level details survive a full .docx round-trip (import → edit "
                    "→ export), matching what OOXML stores on every run."
                )
            ],
            {"space_after_px": 8.0},
        ),
        para(
            [run("Character tracking", {"bold": True, "color": "#1a1a2e"})],
            {"space_before_px": 6.0, "space_after_px": 2.0},
        ),
        para(
            [
                run("Tracking (OOXML w:spacing) widens or tightens inter-letter spacing: "),
                run("w i d e   t r a c k i n g", {"letter_spacing_px": 3.0}),
                run(", normal tracking, and "),
                run("tightened", {"letter_spacing_px": -0.5}),
                run(" - each value re-imports exactly."),
            ]
        ),
        para(
            [run("Theme tint & shade", {"bold": True, "color": "#1a1a2e"})],
            {"space_before_px": 8.0, "space_after_px": 2.0},
        ),
        para(
            [
                run(
                    "On import, a theme color with a tint or shade (w:themeTint / "
                    "w:themeShade) resolves to its actual lighter/darker shade rather than "
                    "flattening to the flat base hue. These are the resolved shades of the "
                    "Office accent blue "
                ),
                run("#4472C4", {"color": "#4472c4", "bold": True}),
                run(" - a lighter "),
                run("60% tint", {"color": "#8faadc", "bold": True}),
                run(" and a darker "),
                run("50% shade", {"color": "#223962", "bold": True}),
                run(
                    ". (The model stores concrete colors, so the import resolution itself is "
                    "covered by the round-trip tests.)"
                ),
            ]
        ),
        para(
            [
                run(
                    "Complex-script & East-Asian font slots",
                    {"bold": True, "color": "#1a1a2e"},
                )
            ],
            {"space_before_px": 8.0, "space_after_px": 2.0},
        ),
        para(
            [
                run(
                    "Runs preserve their complex-script (w:cs) and East-Asian (w:eastAsia) "
                    "typefaces: the Arabic phrase "
                ),
                run("مرحبا", {"font_family_complex_script": "Scheherazade New, serif"}),
                run(" carries a complex-script face and the Japanese phrase "),
                run("日本語", {"font_family_east_asia": "Yu Mincho, serif"}),
                run(
                    " an East-Asian one - both round-trip independently of the Latin font."
                ),
            ]
        ),
        # --- International text: CJK + bidirectional (RTL) -------------------------
        heading("International text - CJK & bidirectional", 1),
        para(
            [
                run(
                    "East-Asian and right-to-left scripts lay out the way OOXML does - "
                    "measured on canvas, with Unicode line-breaking and the bidirectional "
                    "algorithm (UAX #9), rather than an HTML editing surface."
                )
            ],
            {"space_after_px": 8.0},
        ),
        para(
            [run("日本語 - CJK line-breaking & kinsoku", {"bold": True, "color": "#1a1a2e"})],
            {"space_before_px": 6.0, "space_after_px": 2.0},
        ),
        para(
            [
                run(
                    "日本語の文章は単語の間にスペースを入れません。それでもエンジンは文字単位で行を折り返し、"
                    "句読点が行頭に来ないように禁則処理（kinsoku）を行います。「角括弧」のような約物も正しく扱われ、"
                    "長い段落でもページをまたいで自然に流れます。"
                )
            ]
        ),
        para(
            [run("العربية - right-to-left", {"bold": True, "color": "#1a1a2e"})],
            {"space_before_px": 8.0, "space_after_px": 2.0},
        ),
        para(
            [
                run(
                    "اللغة العربية تُكتب من اليمين إلى اليسار. يعيد المحرّر ترتيب النص بصريًا "
                    "وفق خوارزمية يونيكود ثنائية الاتجاه، ويحاذي الفقرة إلى اليمين تلقائيًا، "
                    "ويضع المؤشر في المكان الصحيح عند الكتابة والتحديد."
                )
            ],
            {"direction": "rtl"},
        ),
        para(
            [run("עברית - right-to-left", {"bold": True, "color": "#1a1a2e"})],
            {"space_before_px": 8.0, "space_after_px": 2.0},
        ),
        para(
            [
                run(
                    "עברית נכתבת מימין לשמאל. העורך מסדר מחדש את הרצף החזותי, מיישר את "
                    "הפסקה לימין כברירת מחדל, וממשיך לתמוך בעימוד מרובה עמודים."
                )
            ],
            {"direction": "rtl"},
        ),
        para(
            [run("Nested bidi - numbers & Latin inside RTL", {"bold": True, "color": "#1a1a2e"})],
            {"space_before_px": 8.0, "space_after_px": 2.0},
        ),
        para(
            [
                run(
                    "المنتج «SolidWriting» متوفر بسعر 1,299 درهمًا منذ عام 2026 - تبقى الأرقام "
                    "والكلمات اللاتينية بترتيبها الصحيح من اليسار إلى اليمين داخل النص العربي."
                )
            ],
            {"direction": "rtl"},
        ),
        para(
            [
                run("And the reverse, inside this left-to-right line: an embedded Hebrew phrase "),
                run("שלום עולם"),
                run(" and an Arabic one "),
                run("مرحبا بالعالم"),
                run(
                    " each reorder on their own while the English keeps reading "
                    "left-to-right - caret, selection, and arrow keys follow the visual order."
                ),
            ]
        ),
        para(
            [
                run(
                    "Tables, content controls & fields - in CJK / RTL",
                    {"bold": True, "color": "#1a1a2e"},
                )
            ],
            {"space_before_px": 10.0, "space_after_px": 4.0},
        ),
        para(
            [
                run(
                    "Direction composes with every other feature. This table mixes a "
                    "right-to-left Arabic column with a Japanese one, and its last cell "
                    "holds a content control plus a live page field:"
                )
            ],
            {"space_after_px": 6.0},
        ),
        bidi_cjk_table(),
        para(
            [
                run("A content control with a right-to-left value: "),
                sdt_run(
                    SdtProps(type="richText", alias="RTL rich text"),
                    "نصٌّ غنيٌّ قابل للتحرير",
                ),
                run(" - and one with Japanese: "),
                sdt_run(SdtProps(type="richText", alias="日本語"), "編集可能なテキスト"),
                run("."),
            ],
            {"space_before_px": 10.0},
        ),
        para(
            [
                run("وحقول ديناميكية داخل فقرة عربية: هذه هي الصفحة رقم "),
                page_field(),
                run("، أُنشئت بتاريخ "),
                date_field("yyyy-MM-dd"),
                run(" - تُعاد حسابتها تلقائيًا عند التحديث."),
            ],
            {"direction": "rtl"},
        ),
        para(
            [run("RTL lists & justification", {"bold": True, "color": "#1a1a2e"})],
            {"space_before_px": 10.0, "space_after_px": 4.0},
        ),
        para(
            [run("قائمة نقطية بالعربية، والعلامة تتدلّى على اليمين")],
            {
                "direction": "rtl",
                "list": ParaListRef(list_id=DEFAULT_BULLET_LIST_ID, level=0),
                "space_after_px": 2.0,
            },
        ),
        para(
            [run("العنصر الثاني في القائمة")],
            {
                "direction": "rtl",
                "list": ParaListRef(list_id=DEFAULT_BULLET_LIST_ID, level=0),
                "space_after_px": 2.0,
            },
        ),
        para(
            [run("مستوى متداخل داخل القائمة")],
            {
                "direction": "rtl",
                "list": ParaListRef(list_id=DEFAULT_BULLET_LIST_ID, level=1),
                "space_after_px": 2.0,
            },
        ),
        para(
            [
                run(
                    "وفقرة عربية مضبوطة (justify) تمتد على عدة أسطر: تُوزَّع المسافات بين "
                    "الكلمات حتى يمتلئ كل سطر من الحافة إلى الحافة، مع إعادة الترتيب البصري "
                    "للكلمات والأرقام - تمامًا كما يفعل OOXML مع النص ثنائي الاتجاه. " * 3
                )
            ],
            {"direction": "rtl", "align": "justify", "space_before_px": 6.0},
        ),
        # --- Mathematics: MathML equations ----------------------------------------
        heading("Mathematics - MathML equations", 1),
        para(
            [
                run("Equations are first-class objects. They are stored as "),
                run("MathML", {"bold": True}),
                run(
                    " (the W3C standard), typeset by the very same layout engine that "
                    "paginates these pages - fractions, radicals, scripts, "
                    "summation/integral limits and matrices are all measured on the canvas "
                    "- and they round-trip through "
                ),
                run(".docx", {"font_family": "Consolas, monospace", "font_size_px": 14.0}),
                run(" as "),
                run("OMML", {"bold": True}),
                run(
                    ", the math format OOXML itself uses. They typeset with the STIX Two Math "
                    "font (real math glyphs, growing delimiters and big operators), and you "
                    "can author them by typing "
                ),
                run("LaTeX", {"bold": True}),
                run(" - Insert → Equation, e.g. "),
                run(
                    r"\frac{-b\pm\sqrt{b^2-4ac}}{2a}",
                    {"font_family": "Consolas, monospace", "font_size_px": 13.0},
                ),
                run(". A few display equations, rendered live below:"),
            ],
            {"space_after_px": 10.0},
        ),
        para(
            [
                run("Equations also flow "),
                run("inline", {"italic": True}),
                run(
                    " inside a sentence and sit on the text baseline - for example the "
                    "Pythagorean identity "
                ),
                inline_eq(
                    "<math><msup><mi>a</mi><mn>2</mn></msup><mo>+</mo>"
                    "<msup><mi>b</mi><mn>2</mn></msup><mo>=</mo>"
                    "<msup><mi>c</mi><mn>2</mn></msup></math>"
                ),
                run(", or a quick fraction "),
                inline_eq("<math><mfrac><mn>1</mn><mn>2</mn></mfrac></math>"),
                run(" - right-click either one to edit it (in LaTeX or MathML)."),
            ],
            {"space_before_px": 6.0, "space_after_px": 8.0},
        ),
        para(
            [
                run(
                    "The quadratic formula - nested radicals, a fraction and a ± operator. "
                    "Its MathML source is shown beneath the rendered result:",
                    {"color": "#3c4043"},
                )
            ],
            {"space_before_px": 6.0, "space_after_px": 6.0},
        ),
        eq(MATH_QUADRATIC),
        para([mathml_source(MATH_QUADRATIC)], {"space_before_px": 2.0, "space_after_px": 10.0}),
        para(
            [
                run(
                    "A convergent series, with limits set above and below the summation sign "
                    "(Basel problem):",
                    {"color": "#3c4043"},
                )
            ],
            {"space_before_px": 6.0, "space_after_px": 6.0},
        ),
        eq(MATH_SUM),
        para(
            [
                run(
                    "The Gaussian integral - super/subscript bounds on the integral and a "
                    "nested exponential:",
                    {"color": "#3c4043"},
                )
            ],
            {"space_before_px": 10.0, "space_after_px": 6.0},
        ),
        eq(MATH_INTEGRAL),
        para(
            [
                run(
                    "Euler's identity - the most beautiful equation in mathematics, shown "
                    "enlarged (select it and drag a handle to resize like an image):",
                    {"color": "#3c4043"},
                )
            ],
            {"space_before_px": 10.0, "space_after_px": 6.0},
        ),
        eq(MATH_EULER, "center", 1.5),
        para(
            [
                run(
                    "A delimited matrix, laid out as a grid (the 2×2 identity):",
                    {"color": "#3c4043"},
                )
            ],
            {"space_before_px": 10.0, "space_after_px": 6.0},
        ),
        eq(MATH_MATRIX),
        # Endnotes (w:endnoteReference) - the marker run points into Document.endnotes;
        # the body lays out at the very end of the document under a separator rule.
        para(
            [
                run("Endnotes", {"bold": True}),
                run(" round-trip too"),
                run("1", {"endnote_ref": "en1", "vertical_align": "super", "font_size_px": 11.0}),
                run(" - like footnotes, but parked at the document end."),
            ],
            {"space_before_px": 6.0},
        ),
        # --- Fixed line spacing (w:lineRule exact/atLeast) -------------------------
        heading("Fixed line spacing", 1),
        para(
            [
                run("Line spacing is usually a "),
                run("multiplier", {"bold": True}),
                run(" of the font size (single, 1.5×, double). OOXML also supports "),
                run("fixed", {"bold": True}),
                run(" point spacing via "),
                run("w:lineRule", {"font_family": "Consolas, monospace", "font_size_px": 14.0}),
                run(": "),
                run("exact", {"font_family": "Consolas, monospace", "font_size_px": 14.0}),
                run(
                    " pins each line to a height in points (taller glyphs are clipped), "
                    "while "
                ),
                run("atLeast", {"font_family": "Consolas, monospace", "font_size_px": 14.0}),
                run(
                    " sets a floor that grows for a taller line. Both round-trip through "
                    ".docx and drive pagination."
                ),
            ],
            {"space_after_px": 8.0},
        ),
        para(
            [
                run(
                    "This paragraph uses EXACT 28px line spacing - every line box is exactly "
                    "28px tall regardless of the text. OOXML stores it as w:spacing "
                    'w:line="420" w:lineRule="exact". Notice the lines sit tight at a '
                    "constant pitch even though this run is long enough to wrap across "
                    "several lines on the page."
                )
            ],
            {"line_rule": "exact", "line_height_px": 28.0, "space_after_px": 8.0},
        ),
        para(
            [
                run(
                    "This paragraph uses AT-LEAST 24px line spacing - lines are at least "
                    "24px tall but a line with a larger glyph, "
                ),
                run("like this 30px word", {"font_size_px": 30.0}),
                run(
                    ", grows to fit it. OOXML stores it as w:spacing "
                    'w:line="360" w:lineRule="atLeast".'
                ),
            ],
            {"line_rule": "atLeast", "line_height_px": 24.0, "space_after_px": 10.0},
        ),
        # --- Section breaks & line numbering (w:sectPr/w:type, w:lnNumType) ---------
        heading("Section breaks & line numbering", 1),
        # This paragraph ENDS the main flow as its own section; the next (line-numbered)
        # section follows. A plain Next Page break - geometry inherited from the body.
        para(
            [
                run(
                    "OOXML sections can force their first page onto an odd or even page "
                    "number, and print a number beside every line in the margin. The section "
                    "that follows demonstrates both: it starts on an odd page (a blank "
                    "filler page is inserted when the running page count is even) and "
                    "numbers every line via w:lnNumType."
                )
            ],
            {
                "space_after_px": 6.0,
                "section_break": SectionBreak(type="nextPage", props=SectionPatch()),
            },
        ),
        heading("A line-numbered section, starting on an odd page", 2),
        para(
            [
                run(
                    "Every line below carries a small margin line number. Counting restarts "
                    "on each new page (OOXML's default), and the numbers round-trip to .docx "
                    "and PDF. This justified, multi-line paragraph makes the per-line "
                    "numbering easy to see: " + LOREM * 6
                )
            ],
            {"align": "justify", "space_after_px": 6.0},
        ),
        # This paragraph ENDS the line-numbered section: its w:type is oddPage and its
        # sectPr carries the w:lnNumType that numbers every line of this section.
        para(
            [
                run(
                    "Line numbering is a per-section property - the closing line beneath "
                    "this one belongs to the final (unnumbered) section, so its lines are "
                    "not numbered."
                )
            ],
            {
                "section_break": SectionBreak(
                    type="oddPage",
                    props=SectionPatch(
                        line_numbering=LineNumbering(count_by=1, restart="newPage")
                    ),
                )
            },
        ),
        para(
            [run("- a tour of SolidWriting -", {"italic": True, "color": "#5f6368"})],
            {"align": "center", "space_before_px": 20.0},
        ),
    ]

    # Bookmark the literal "bookmarked text" run inside the footnotes/formatting
    # paragraph (body_blocks[2]); it sits at offset 51..66 of that paragraph's text
    # ("Footnotes" + " are supported too" + "1" + ". So is " + "hidden metadata").
    bookmarks["sample"] = BookmarkRange(
        start=DocPosition(block_id=body_blocks[2].id, offset=51),
        end=DocPosition(block_id=body_blocks[2].id, offset=66),
    )

    # --- Table of Contents (generated from the registered headings) --------------
    toc_host_doc = Document(
        section=SectionProps(
            page_width_px=816.0,
            page_height_px=1056.0,
            margin_px=PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0),
        ),
        blocks=tuple(body_blocks),
    )
    toc_entries = build_toc_paragraphs(
        toc_host_doc, TocOptions(title=None, max_level=3, leader="dot")
    )

    blocks = (
        para(
            [
                run(
                    "SolidWriting",
                    {
                        "font_family": "Arial, sans-serif",
                        "font_size_px": 32.0,
                        "bold": True,
                        "color": "#1a1a2e",
                    },
                )
            ],
            {"align": "center", "space_after_px": 4.0, "named_style": "Title"},
        ),
        para(
            [
                run(
                    "a canvas-rendered, page-accurate OOXML editor - feature showcase",
                    {"italic": True, "color": "#5f6368"},
                )
            ],
            {"align": "center", "space_after_px": 24.0, "named_style": "Subtitle"},
        ),
        para(
            [run("Table of Contents", {"bold": True, "font_size_px": 20.0, "color": "#1a1a2e"})],
            {"space_after_px": 8.0},
        ),
        *toc_entries,
        *body_blocks,
    )

    # Extend the starter gallery with a shaded "Callout" paragraph style so the
    # paragraph-shading section can demonstrate an explicit clear against it.
    stylesheet = default_stylesheet()
    stylesheet = replace(
        stylesheet,
        styles=(*stylesheet.styles, NamedStyle(
            id="Callout",
            name="Callout",
            type="paragraph",
            based_on="Normal",
            char={},
            para={"shading": "#d9ead3", "space_before_px": 8.0, "space_after_px": 8.0},
        )),
    )

    return Document(
        stylesheet=stylesheet,
        lists={
            DEFAULT_BULLET_LIST_ID: default_list_definition("bullet"),
            DEFAULT_NUMBER_LIST_ID: default_list_definition("decimal"),
        },
        section=SectionProps(
            page_width_px=816.0,
            page_height_px=1056.0,
            margin_px=PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0),
            header=(
                para(
                    [
                        run(
                            "SolidWriting",
                            {
                                "font_family": "Arial, sans-serif",
                                "font_size_px": 11.0,
                                "bold": True,
                                "color": "#5f6368",
                            },
                        ),
                        run(
                            "  ·  feature showcase",
                            {
                                "font_family": "Arial, sans-serif",
                                "font_size_px": 11.0,
                                "color": "#9aa0a6",
                            },
                        ),
                    ],
                    {"space_after_px": 0.0},
                ),
            ),
            footer=(
                para(
                    [
                        run(
                            "Page {page} of {pages}",
                            {
                                "font_family": "Arial, sans-serif",
                                "font_size_px": 11.0,
                                "color": "#9aa0a6",
                            },
                        )
                    ],
                    {"align": "center", "space_after_px": 0.0},
                ),
            ),
        ),
        blocks=blocks,
        fields=fields,
        sdts=sdts,
        footnotes=footnotes,
        endnotes=endnotes,
        bookmarks=bookmarks,
        toc_instruction=' TOC \\o "1-3" \\h \\z ',
        # Document-level default tab interval (w:defaultTabStop) - 0.75in instead of the
        # engine's 0.5in fallback, so the tab-stop demo above visibly honors it.
        default_tab_stop_px=72.0,
    )
