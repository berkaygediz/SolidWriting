# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Write ``numbering.xml`` from ``Document.lists``.

Each list becomes one ``w:abstractNum`` plus a ``w:num`` that maps an
integer numId onto it. ``listIdMap`` gives OOXML-valid integer numIds and is
shared with the document's ``w:numPr`` references.

No Qt, no I/O.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from unified_libs.xml.write import WML_NS, XML_DECL, el

from solidwriting.formats.docx.style_props import partial_r_pr_xml
from solidwriting.formats.export_units import px_to_twips
from solidwriting.model.lists import ListDefinition, ListLevel
from solidwriting.model.ordered_mapping import ordered_items

__all__ = ["numbering_xml"]


def _level_xml(lvl: ListLevel, i: int) -> str:
    c = [
        el("w:start", {"w:val": lvl.start}),
        el("w:numFmt", {"w:val": "bullet" if lvl.format == "bullet" else lvl.format}),
    ]
    if lvl.restart_after_level is not None:
        c.append(el("w:lvlRestart", {"w:val": lvl.restart_after_level}))
    if lvl.legal_view:
        c.append(el("w:isLgl"))
    if lvl.suffix is not None:
        c.append(el("w:suff", {"w:val": lvl.suffix}))
    c.append(
        el(
            "w:lvlText",
            {
                "w:val": (lvl.bullet_char if lvl.bullet_char is not None else "")
                if lvl.format == "bullet"
                else lvl.text
            },
        )
    )
    if lvl.jc is not None:
        c.append(el("w:lvlJc", {"w:val": lvl.jc}))
    c.append(
        el(
            "w:pPr",
            None,
            el(
                "w:ind",
                {
                    "w:left": px_to_twips(lvl.indent_left_px),
                    "w:hanging": px_to_twips(lvl.hanging_px),
                },
            ),
        )
    )
    if lvl.marker_style is not None:
        rpr = partial_r_pr_xml(lvl.marker_style)
        if rpr:
            c.append(rpr)
    return el("w:lvl", {"w:ilvl": i}, "".join(c))


def numbering_xml(
    lists: Mapping[str, ListDefinition],
    list_id_map: Mapping[str, int],
) -> str:
    abstracts: list[str] = []
    nums: list[str] = []
    abs_id = 0
    group_ids: dict[str, int] = {}
    for list_id, defn in ordered_items(lists):
        num_id = list_id_map.get(list_id)
        if num_id is None:
            continue
        group = defn.counter_group if defn.counter_group is not None else list_id
        if group in group_ids:
            current_abs_id = group_ids[group]
        else:
            current_abs_id = abs_id
            group_ids[group] = current_abs_id
            abs_id += 1
            levels = "".join(
                _level_xml(lvl, i)
                for i, lvl in enumerate(defn.base_levels or defn.levels)
            )
            # CT_AbstractNum order: styleLink, numStyleLink, then the levels.
            head = (
                (el("w:styleLink", {"w:val": defn.style_link}) if defn.style_link else "")
                + (
                    el("w:numStyleLink", {"w:val": defn.num_style_link})
                    if defn.num_style_link
                    else ""
                )
            )
            abstracts.append(
                el("w:abstractNum", {"w:abstractNumId": current_abs_id}, head + levels)
            )
        overrides: list[str] = []
        if defn.base_levels is not None:
            starts = dict(defn.start_overrides)
            for i, lvl in enumerate(defn.levels):
                base = defn.base_levels[i] if i < len(defn.base_levels) else None
                start = starts.get(i)
                content = el("w:startOverride", {"w:val": start}) if start is not None else ""
                if base is None or replace(lvl, start=base.start) != base:
                    content += _level_xml(lvl, i)
                if content:
                    overrides.append(el("w:lvlOverride", {"w:ilvl": i}, content))
        nums.append(
            el(
                "w:num",
                {"w:numId": num_id},
                el("w:abstractNumId", {"w:val": current_abs_id}) + "".join(overrides),
            )
        )
    return XML_DECL + el("w:numbering", WML_NS, "".join(abstracts) + "".join(nums))
