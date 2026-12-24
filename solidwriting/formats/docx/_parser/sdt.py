# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Content-control property decoding for the DOCX parser."""

from __future__ import annotations

from typing import Any

from solidwriting.formats.docx.types import IRSdtListItem, IRSdtProps, IRSdtStateSymbol
from solidwriting.formats.docx.xml import XmlNode, attr, el, els


def parse_sdt_pr(pr: XmlNode | None) -> IRSdtProps | None:
    """
    w:sdtPr → IRSdtProps. Returns ``None`` when there are no properties at all
    (some producers emit bare w:sdt wrappers - those just unwrap).
    """
    if pr is None:
        return None
    kwargs: dict[str, Any] = {"type": "richText"}
    alias = el(pr, "w:alias")
    alias_val = attr(alias, "w:val") if alias is not None else None
    if alias_val:
        kwargs["alias"] = alias_val
    tag = el(pr, "w:tag")
    tag_val = attr(tag, "w:val") if tag is not None else None
    if tag_val:
        kwargs["tag"] = tag_val
    if el(pr, "w:text") is not None:
        kwargs["type"] = "plainText"
    lst = el(pr, "w:dropDownList")
    if lst is None:
        lst = el(pr, "w:comboBox")
    if lst is not None:
        kwargs["type"] = "dropDown" if lst.tagName == "w:dropDownList" else "comboBox"
        items: list[IRSdtListItem] = []
        for li in els(lst, "w:listItem"):
            display = attr(li, "w:displayText")
            if display is None:
                display = attr(li, "w:value")
            if display is None:
                display = ""
            value = attr(li, "w:value")
            if value is None:
                value = attr(li, "w:displayText")
            if value is None:
                value = ""
            items.append(IRSdtListItem(display=display, value=value))
        kwargs["list_items"] = tuple(items)
    date = el(pr, "w:date")
    if date is not None:
        kwargs["type"] = "date"
        fmt = el(date, "w:dateFormat")
        fmt_val = attr(fmt, "w:val") if fmt is not None else None
        if fmt_val:
            kwargs["date_format"] = fmt_val
    checkbox = el(pr, "w14:checkbox")
    if checkbox is not None:
        kwargs["type"] = "checkbox"
        checked = el(checkbox, "w14:checked")
        v = attr(checked, "w14:val") if checked is not None else None
        kwargs["checked"] = v == "1" or v == "true"

        def state_sym(name: str) -> IRSdtStateSymbol | None:
            s = el(checkbox, name)
            font = attr(s, "w14:font") if s is not None else None
            sym_val = attr(s, "w14:val") if s is not None else None
            return IRSdtStateSymbol(font=font, val=sym_val.upper()) if font and sym_val else None

        checked_sym = state_sym("w14:checkedState")
        if checked_sym is not None:
            kwargs["checked_symbol"] = checked_sym
        unchecked_sym = state_sym("w14:uncheckedState")
        if unchecked_sym is not None:
            kwargs["unchecked_symbol"] = unchecked_sym
    if el(pr, "w:showingPlcHdr") is not None:
        kwargs["placeholder"] = True
    lock = el(pr, "w:lock")
    lock_val = attr(lock, "w:val") if lock is not None else None
    if lock_val in ("contentLocked", "sdtContentLocked"):
        kwargs["lock_content"] = True
    if lock_val in ("sdtLocked", "sdtContentLocked"):
        kwargs["lock_control"] = True
    return IRSdtProps(**kwargs)
