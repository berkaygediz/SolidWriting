# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Inline Markdown parser producing styled document runs."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import replace

from solidwriting.model.document import CharStyle, InlineImage, Run

from ._shared import _is_safe_image_src, _is_safe_link

_AUTOLINK_RE = re.compile(r"^(?:[A-Za-z][A-Za-z0-9+.-]*:[^\s<>]+|[^@\s<>]+@[^@\s<>]+)$")
_BARE_URL_RE = re.compile(r"https?://[^\s<>]+")


def _parse_inline(
    text: str,
    base_style: CharStyle,
    refs: Mapping[str, str] | None = None,
) -> tuple[Run, ...]:
    runs: list[Run] = []

    def append(segment: str, style: CharStyle) -> None:
        if not segment:
            return
        if runs and runs[-1].style == style:
            runs[-1] = Run(text=runs[-1].text + segment, style=style)
        else:
            runs.append(Run(text=segment, style=style))

    def find_closer(source: str, marker: str, start: int) -> int:
        pos = start
        while True:
            found = source.find(marker, pos)
            if found == -1:
                return -1
            backslashes = 0
            walk = found - 1
            while walk >= 0 and source[walk] == "\\":
                backslashes += 1
                walk -= 1
            if backslashes % 2 == 1:
                pos = found + len(marker)
                continue
            if marker == "*":
                if (found + 1 < len(source) and source[found + 1] == "*") or (
                    found > 0 and source[found - 1] == "*"
                ):
                    pos = found + 1
                    continue
            return found

    def emit_link(label: str, href: str, style: CharStyle) -> None:
        safe = _is_safe_link(href)
        parse(label, replace(style, underline=True, link=safe) if safe else style)

    def parse(source: str, style: CharStyle) -> None:
        index = 0
        buf: list[str] = []

        def flush() -> None:
            if buf:
                append("".join(buf), style)
                buf.clear()

        while index < len(source):
            ch = source[index]
            if source.startswith("\\\n", index):
                flush()
                append("\n", style)
                index += 2
                continue
            if ch == "\\" and index + 1 < len(source):
                buf.append(source[index + 1])
                index += 2
                continue
            if ch == "`":
                end = source.find("`", index + 1)
                if end != -1:
                    flush()
                    append(
                        source[index + 1 : end],
                        replace(style, font_family="Courier New"),
                    )
                    index = end + 1
                    continue
            if source.startswith(("***", "___"), index):
                marker = source[index : index + 3]
                end = find_closer(source, marker, index + 3)
                if end != -1 and end > index + 3:
                    flush()
                    parse(source[index + 3 : end], replace(style, bold=True, italic=True))
                    index = end + 3
                    continue
            if source.startswith(("**", "__"), index):
                marker = source[index : index + 2]
                end = find_closer(source, marker, index + 2)
                if end != -1 and end > index + 2:
                    flush()
                    parse(source[index + 2 : end], replace(style, bold=True))
                    index = end + 2
                    continue
            if source.startswith("~~", index):
                end = find_closer(source, "~~", index + 2)
                if end != -1 and end > index + 2:
                    flush()
                    parse(source[index + 2 : end], replace(style, strikethrough=True))
                    index = end + 2
                    continue
            if ch in ("*", "_"):
                end = find_closer(source, ch, index + 1)
                if end != -1 and end > index + 1:
                    flush()
                    parse(source[index + 1 : end], replace(style, italic=True))
                    index = end + 1
                    continue
            if ch == "!" and index + 1 < len(source) and source[index + 1] == "[":
                close = source.find("]", index + 2)
                if close != -1 and close + 1 < len(source) and source[close + 1] == "(":
                    end_paren = source.find(")", close + 2)
                    if end_paren != -1:
                        src = source[close + 2 : end_paren].strip()
                        if _is_safe_image_src(src):
                            flush()
                            alt = source[index + 2 : close]
                            image_style = replace(
                                style,
                                inline_image=InlineImage(
                                    src=src,
                                    width_px=100.0,
                                    height_px=100.0,
                                    alt_text=alt or None,
                                ),
                            )
                            append("\ufffc", image_style)
                            index = end_paren + 1
                            continue
            if ch == "<":
                close = source.find(">", index + 1)
                if close != -1:
                    inner = source[index + 1 : close]
                    lowered = inner.lower()
                    if lowered in ("br", "br/", "br /"):
                        flush()
                        append("\n", style)
                        index = close + 1
                        continue
                    if _AUTOLINK_RE.match(inner):
                        href = _is_safe_link(inner)
                        if "@" in inner and ":" not in inner:
                            href = _is_safe_link(f"mailto:{inner}")
                        flush()
                        if href is not None:
                            append(
                                inner,
                                replace(style, underline=True, link=href),
                            )
                        else:
                            append(inner, style)
                        index = close + 1
                        continue
                    if re.match(r"^/?[A-Za-z][A-Za-z0-9-]*(?:\s[^>]*)?/?$", inner):
                        flush()
                        index = close + 1
                        continue
            if (
                style.link is None
                and source.startswith(("http://", "https://"), index)
                and (index == 0 or source[index - 1].isspace() or source[index - 1] in "([{")
            ):
                match = _BARE_URL_RE.match(source, index)
                if match:
                    url = match.group(0)
                    while url and url[-1] in ".,;:!?":
                        url = url[:-1]
                    while url.endswith(")") and url.count(")") > url.count("("):
                        url = url[:-1]
                    if url:
                        flush()
                        append(
                            url,
                            replace(style, underline=True, link=_is_safe_link(url)),
                        )
                        index += len(url)
                        continue
            if ch == "[":
                close = source.find("]", index + 1)
                if close != -1:
                    label = source[index + 1 : close]
                    if close + 1 < len(source) and source[close + 1] == "(":
                        end_paren = source.find(")", close + 2)
                        if end_paren != -1:
                            flush()
                            emit_link(
                                label,
                                source[close + 2 : end_paren].strip(),
                                style,
                            )
                            index = end_paren + 1
                            continue
                    if close + 1 < len(source) and source[close + 1] == "[":
                        ref_close = source.find("]", close + 2)
                        if ref_close != -1:
                            ref_key = source[close + 2 : ref_close].strip().lower()
                            if not ref_key:
                                ref_key = label.strip().lower()
                            href = (refs or {}).get(ref_key)
                            if href is not None:
                                flush()
                                emit_link(label, href, style)
                                index = ref_close + 1
                                continue
                    href = (refs or {}).get(label.strip().lower())
                    if href is not None:
                        flush()
                        emit_link(label, href, style)
                        index = close + 1
                        continue
            buf.append(ch)
            index += 1
        flush()

    parse(text, base_style)
    if not runs:
        runs.append(Run(text="", style=base_style))
    return tuple(runs)
