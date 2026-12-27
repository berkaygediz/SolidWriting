# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Parse ODF ``office:chart`` parts into ``unified_libs.ooxml.charts.ChartSpec``."""

from __future__ import annotations

import re
from typing import Literal

from unified_libs.ooxml.charts import (
    ChartAxis,
    ChartKind,
    ChartSeries,
    ChartSpec,
    LegendPosition,
)
from unified_libs.xml.fastparse import parse_with_expat
from unified_libs.xml.model import XmlNode

__all__ = ["is_odf_chart_xml", "parse_odf_chart_xml"]

_CELL_ADDR_RE = re.compile(r"\$?([A-Za-z]+)\$?(\d+)")

_CLASS_TO_KIND: dict[str, ChartKind] = {
    "bar": "col",
    "line": "line",
    "area": "area",
    "circle": "pie",
    "ring": "doughnut",
    "scatter": "scatter",
    "radar": "radar",
    "filled-radar": "radar",
    "stock": "line",
    "bubble": "scatter",
}


def _local(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    if ":" in tag:
        return tag.rsplit(":", 1)[1]
    return tag


def _attr(node: XmlNode, local_name: str) -> str | None:
    for k, v in node.attributes.items():
        if _local(k) == local_name:
            return v
    return None


def _iter_elements(node: XmlNode) -> list[XmlNode]:
    out: list[XmlNode] = []
    stack: list[XmlNode] = [node]
    while stack:
        cur = stack.pop()
        out.append(cur)
        for ch in reversed(cur.children):
            if isinstance(ch, XmlNode):
                stack.append(ch)
    return out


def _text_of(node: XmlNode) -> str:
    parts: list[str] = []
    for ch in node.children:
        if isinstance(ch, str):
            parts.append(ch)
        else:
            parts.append(_text_of(ch))
    return "".join(parts).strip()


def _col_to_index(letters: str) -> int:
    acc = 0
    for ch in letters.upper():
        acc = acc * 26 + (ord(ch) - ord("A") + 1)
    return acc - 1


def _parse_range(addr: str | None) -> tuple[int, int, int, int] | None:
    """Parse ``local-table.$B$2:.$B$5`` -> ``(c0, r0, c1, r1)`` 0-indexed."""
    if not addr:
        return None
    parts = addr.split(":", 1)
    m0 = _CELL_ADDR_RE.search(parts[0])
    if not m0:
        return None
    c0 = _col_to_index(m0.group(1))
    r0 = int(m0.group(2)) - 1
    if len(parts) == 2:
        m1 = _CELL_ADDR_RE.search(parts[1])
        if m1:
            c1 = _col_to_index(m1.group(1))
            r1 = int(m1.group(2)) - 1
            return min(c0, c1), min(r0, r1), max(c0, c1), max(r0, r1)
    return c0, r0, c0, r0


def is_odf_chart_xml(xml: str) -> bool:
    """Quick check whether an embedded ODF object ``content.xml`` is a chart."""
    return "<chart:chart" in xml or "<office:chart" in xml


def _parse_local_table(chart_node: XmlNode) -> list[list[tuple[str, float | None]]]:
    """Return 2D grid of ``(display_text, numeric_value_or_None)`` from ``table:table``."""
    table_node = next(
        (el for el in _iter_elements(chart_node) if _local(el.tagName) == "table"),
        None,
    )
    if table_node is None:
        return []
    grid: list[list[tuple[str, float | None]]] = []
    for el in _iter_elements(table_node):
        if _local(el.tagName) != "table-row":
            continue
        row: list[tuple[str, float | None]] = []
        for cell in el.children:
            if not isinstance(cell, XmlNode) or _local(cell.tagName) != "table-cell":
                continue
            rep_raw = _attr(cell, "number-columns-repeated")
            rep = min(64, int(rep_raw)) if (rep_raw and rep_raw.isdigit()) else 1
            val_raw = _attr(cell, "value")
            num: float | None = None
            if val_raw is not None:
                try:
                    num = float(val_raw)
                except ValueError:
                    num = None
            txt = _text_of(cell)
            if num is None and txt:
                try:
                    num = float(txt)
                except ValueError:
                    num = None
            for _ in range(rep):
                row.append((txt, num))
        if row:
            grid.append(row)
    return grid


def _cell_at(
    grid: list[list[tuple[str, float | None]]], r: int, c: int
) -> tuple[str, float | None]:
    if 0 <= r < len(grid) and 0 <= c < len(grid[r]):
        return grid[r][c]
    return "", None


def parse_odf_chart_xml(xml: str) -> ChartSpec | None:
    """Parse an ODF ``office:chart`` ``content.xml`` into a :class:`ChartSpec`."""
    if not is_odf_chart_xml(xml):
        return None
    nodes = parse_with_expat(xml)
    if not nodes:
        return None
    root = next((n for n in nodes if isinstance(n, XmlNode)), None)
    if root is None:
        return None
    all_els = _iter_elements(root)
    chart_node = next(
        (
            el
            for el in all_els
            if _local(el.tagName) == "chart"
            and (
                _attr(el, "class") is not None
                or any(
                    isinstance(c, XmlNode) and _local(c.tagName) == "plot-area"
                    for c in el.children
                )
            )
        ),
        None,
    )
    if chart_node is None:
        return None

    # Index style colors (draw:fill-color, svg:stroke-color) and chart properties.
    style_colors: dict[str, str] = {}
    style_vertical: dict[str, bool] = {}
    style_stacked: dict[str, bool] = {}
    style_pct: dict[str, bool] = {}
    for el in all_els:
        if _local(el.tagName) != "style":
            continue
        sname = _attr(el, "name")
        if not sname:
            continue
        for ch in el.children:
            if not isinstance(ch, XmlNode):
                continue
            loc = _local(ch.tagName)
            if loc == "graphic-properties":
                fc = _attr(ch, "fill-color") or _attr(ch, "stroke-color")
                if fc and re.fullmatch(r"#[0-9a-fA-F]{6}", fc):
                    style_colors[sname] = fc
            elif loc == "chart-properties":
                if _attr(ch, "vertical") == "true":
                    style_vertical[sname] = True
                if _attr(ch, "stacked") == "true":
                    style_stacked[sname] = True
                if _attr(ch, "percentage") == "true":
                    style_pct[sname] = True

    raw_class = (_attr(chart_node, "class") or "chart:bar").split(":")[-1].lower()
    kind: ChartKind = _CLASS_TO_KIND.get(raw_class, "col")

    # Title
    title: str | None = None
    for ch in chart_node.children:
        if isinstance(ch, XmlNode) and _local(ch.tagName) == "title":
            t = _text_of(ch)
            if t:
                title = t

    # Legend
    legend_pos: LegendPosition = "none"
    for ch in chart_node.children:
        if isinstance(ch, XmlNode) and _local(ch.tagName) == "legend":
            pos_raw = (_attr(ch, "legend-position") or "end").lower()
            pos_map: dict[str, LegendPosition] = {
                "top": "t",
                "bottom": "b",
                "start": "l",
                "end": "r",
                "top-end": "tr",
            }
            legend_pos = pos_map.get(pos_raw, "r")

    plot_area = next(
        (
            ch
            for ch in chart_node.children
            if isinstance(ch, XmlNode) and _local(ch.tagName) == "plot-area"
        ),
        None,
    )
    if plot_area is None:
        return None
    pa_style = _attr(plot_area, "style-name") or ""
    if kind == "col" and style_vertical.get(pa_style):
        kind = "bar"
    grouping: Literal["clustered", "stacked", "percentStacked", "standard"] = "clustered"
    if style_pct.get(pa_style):
        grouping = "percentStacked"
    elif style_stacked.get(pa_style):
        grouping = "stacked"
    elif kind in ("line", "area"):
        grouping = "standard"

    grid = _parse_local_table(chart_node)

    # Extract categories & axes.
    categories: list[str] = []
    has_y_grid = False
    for el in _iter_elements(plot_area):
        loc = _local(el.tagName)
        if loc == "categories":
            rng = _parse_range(_attr(el, "cell-range-address"))
            if rng is not None:
                c0, r0, c1, r1 = rng
                for r in range(r0, r1 + 1):
                    for c in range(c0, c1 + 1):
                        categories.append(_cell_at(grid, r, c)[0])
        elif loc == "axis" and _attr(el, "dimension") == "y":
            for sub in el.children:
                if isinstance(sub, XmlNode) and _local(sub.tagName) == "grid":
                    has_y_grid = True

    if not categories and len(grid) > 1:
        categories = [grid[r][0][0] for r in range(1, len(grid))]

    # Extract series.
    series_list: list[ChartSeries] = []
    series_nodes = [
        ch
        for ch in plot_area.children
        if isinstance(ch, XmlNode) and _local(ch.tagName) == "series"
    ]
    for idx, snode in enumerate(series_nodes):
        s_style = _attr(snode, "style-name") or ""
        color = style_colors.get(s_style)
        lbl_rng = _parse_range(_attr(snode, "label-cell-address"))
        name = ""
        if lbl_rng is not None:
            name = _cell_at(grid, lbl_rng[1], lbl_rng[0])[0]
        elif grid and (idx + 1) < len(grid[0]):
            name = grid[0][idx + 1][0]

        val_rng = _parse_range(_attr(snode, "values-cell-range-address"))
        vals: list[float] = []
        if val_rng is not None:
            c0, r0, c1, r1 = val_rng
            for r in range(r0, r1 + 1):
                for c in range(c0, c1 + 1):
                    num = _cell_at(grid, r, c)[1]
                    vals.append(num if num is not None else 0.0)
        elif len(grid) > 1 and (idx + 1) < len(grid[0]):
            for r in range(1, len(grid)):
                num = _cell_at(grid, r, idx + 1)[1]
                vals.append(num if num is not None else 0.0)

        if vals:
            series_list.append(
                ChartSeries(
                    name=name or f"Series {idx + 1}",
                    values=tuple(vals),
                    fill_color=color,
                    stroke_color=color,
                )
            )

    if not series_list:
        return None

    return ChartSpec(
        kind=kind,
        grouping=grouping,
        title=title,
        categories=tuple(categories),
        series=tuple(series_list),
        legend_pos=legend_pos,
        cat_axis=ChartAxis(kind="cat", position="b", has_line=True),
        val_axis=ChartAxis(
            kind="val", position="l", show_gridlines=has_y_grid, has_line=True
        ),
    )
