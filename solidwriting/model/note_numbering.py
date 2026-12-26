# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Typed model for the note-numbering configuration of a section: the ``w:numFmt`` /
``w:numStart`` / ``w:numRestart`` / ``w:pos`` children of a ``<w:footnotePr>`` /
``<w:endnotePr>`` element.

The import captures those elements VERBATIM (``SectionProps.footnote_pr_xml`` /
``SectionProps.endnote_pr_xml``) so a round-trip stays byte-identical; this module is the
typed READ side of the same fragments. Nothing here re-emits anything - the writer keeps using
the verbatim subtree.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final, Literal, cast

__all__ = [
    "KNOWN_NUM_FORMATS",
    "NoteNumberFormat",
    "absolute_note_number",
    "first_note_numbering",
    "format_note_number",
    "parse_note_numbering",
]

# w:numFmt @w:val tokens solidwriting understands. The OOXML ST_NumberFormat
# enumeration is wider; anything outside this allowlist is treated as decimal
# by format_note_number (the raw token is kept on the dataclass so the
# importer can warn once).
KNOWN_NUM_FORMATS: Final[frozenset[str]] = frozenset(
    {
        "decimal",
        "decimalZero",
        "lowerLetter",
        "upperLetter",
        "lowerRoman",
        "upperRoman",
        "hebrew",
        "asterisk",
        "numberInDash",
        "numberInCircle",
    }
)

_RESTARTS: Final[frozenset[str]] = frozenset({"continuous", "eachSect", "eachPage"})
_POSITIONS: Final[frozenset[str]] = frozenset({"beneathText", "belowText"})

# The 22 Hebrew alphabet letters, without final forms (OOXML's numeral
# convention uses the regular series).
_HEBREW_ALPHABET: Final[str] = "אבגדהוזחטיכלמנסעפצקרשת"

# OOXML's symbolic asterisk footnote cycle. The sixth glyph is the double
# vertical bar; OOXML's exact sixth symbol varies by version, the first five
# are the widely used sequence.
_ASTERISK_CYCLE: Final[tuple[str, ...]] = ("*", "†", "‡", "§", "¶", "‖")

_W_NS: Final[str] = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


@dataclass(frozen=True, slots=True)
class NoteNumberFormat:
    """

    The typed view of a ``<w:footnotePr>`` / ``<w:endnotePr>`` fragment.
    ``None`` fields mean the source stated nothing. ``num_fmt`` keeps the
    RAW token exactly as the file wrote it (including unknown tokens);
    consumers that need a guaranteed value use :func:`format_note_number`,
    which maps unknown tokens to decimal.
    """

    num_fmt: str | None = None
    num_start: int | None = None
    num_restart: Literal["continuous", "eachSect", "eachPage"] | None = None
    pos: Literal["beneathText", "belowText"] | None = None


def _local_name(tag: object) -> str:
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        return tag.rsplit("}", 1)[-1]
    return tag.split(":", 1)[-1]


def _attr_local(node: ET.Element, name: str) -> str | None:
    for key, value in node.attrib.items():
        if _local_name(key) == name:
            return value
    return None


def parse_note_numbering(xml_fragment: str | None) -> NoteNumberFormat | None:
    """

    Parse a verbatim ``<w:footnotePr>`` / ``<w:endnotePr>`` fragment.

    ``None`` input (or an empty fragment) is "the file said nothing" and
    yields the all-``None`` default. A fragment that fails to parse, or that
    carries no note-property element, yields ``None`` so the caller falls
    back to decimal silently.
    """

    if xml_fragment is None:
        return NoteNumberFormat()
    text = xml_fragment.strip()
    if not text:
        return NoteNumberFormat()
    wrapped = f'<w:wrap xmlns:w="{_W_NS}">{text}</w:wrap>'
    try:
        root = ET.fromstring(wrapped)
    except ET.ParseError:
        return None
    note_pr: ET.Element | None = None
    for child in root:
        if _local_name(child.tag) in ("footnotePr", "endnotePr"):
            note_pr = child
            break
    if note_pr is None:
        return None

    num_fmt: str | None = None
    num_start: int | None = None
    num_restart: Literal["continuous", "eachSect", "eachPage"] | None = None
    pos: Literal["beneathText", "belowText"] | None = None
    for child in note_pr:
        local = _local_name(child.tag)
        value = _attr_local(child, "val")
        if local == "numFmt":
            if num_fmt is None and value is not None:
                token = value.strip()
                num_fmt = token if token else None
        elif local == "numStart":
            if num_start is None and value is not None:
                try:
                    num_start = int(value.strip(), 10)
                except ValueError:
                    num_start = None
        elif local == "numRestart":
            if num_restart is None and value is not None and value.strip() in _RESTARTS:
                num_restart = cast(Literal["continuous", "eachSect", "eachPage"], value.strip())
        elif local == "pos":
            if pos is None and value is not None and value.strip() in _POSITIONS:
                pos = cast(Literal["beneathText", "belowText"], value.strip())
    return NoteNumberFormat(
        num_fmt=num_fmt,
        num_start=num_start,
        num_restart=num_restart,
        pos=pos,
    )


def first_note_numbering(xml_fragments: Iterable[str | None]) -> NoteNumberFormat:
    """

    Resolve the document-global configuration from an iterable of verbatim
    fragments in effective-section order. The first fragment that declares a
    note-property element wins (a bare ``<w:footnotePr/>`` declares one and
    resets to defaults, like OOXML); corrupt fragments are skipped, and when
    nothing declares one the all-``None`` decimal default is returned.
    """

    for fragment in xml_fragments:
        if not isinstance(fragment, str):
            continue
        cfg = parse_note_numbering(fragment)
        if cfg is not None:
            return cfg
    return NoteNumberFormat()


def absolute_note_number(ordinal: int, cfg: NoteNumberFormat) -> int:
    """

    The absolute 1-based note number for the ``ordinal``-th note of its kind,
    applying ``numStart`` (ordinal 1 maps to ``numStart`` when the source
    declares one).
    """

    start = cfg.num_start if cfg.num_start is not None else 1
    return start + ordinal - 1


def _bijective_letters(n: int, alphabet: str) -> str:
    base = len(alphabet)
    out: list[str] = []
    rest = n
    while rest > 0:
        rest, rem = divmod(rest - 1, base)
        out.append(alphabet[rem])
    return "".join(reversed(out))


_ROMAN_TABLE: Final[tuple[tuple[int, str], ...]] = (
    (1000, "m"),
    (900, "cm"),
    (500, "d"),
    (400, "cd"),
    (100, "c"),
    (90, "xc"),
    (50, "l"),
    (40, "xl"),
    (10, "x"),
    (9, "ix"),
    (5, "v"),
    (4, "iv"),
    (1, "i"),
)


def _roman_numeral(n: int) -> str | None:
    if n < 1 or n > 3999:
        return None
    rest = n
    out: list[str] = []
    for value, symbol in _ROMAN_TABLE:
        while rest >= value:
            out.append(symbol)
            rest -= value
    return "".join(out)


def format_note_number(n: int, num_fmt: str | None) -> str:
    """

    The marker string for the note whose absolute 1-based number is ``n``,
    rendered with the ``numFmt`` token from the source (or decimal when the
    token is absent, unknown, or the number is out of range). ``n`` is the
    already-offset number: callers add ``numStart`` with
    :func:`absolute_note_number`.
    """

    if n < 1:
        return str(n)
    if num_fmt == "decimal" or num_fmt is None or num_fmt not in KNOWN_NUM_FORMATS:
        return str(n)
    if num_fmt == "decimalZero":
        return f"{n:02d}"
    if num_fmt == "lowerLetter":
        return _bijective_letters(n, "abcdefghijklmnopqrstuvwxyz")
    if num_fmt == "upperLetter":
        return _bijective_letters(n, "ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    if num_fmt == "lowerRoman":
        roman = _roman_numeral(n)
        return roman if roman is not None else str(n)
    if num_fmt == "upperRoman":
        roman = _roman_numeral(n)
        return roman.upper() if roman is not None else str(n)
    if num_fmt == "hebrew":
        return _bijective_letters(n, _HEBREW_ALPHABET)
    if num_fmt == "asterisk":
        idx = (n - 1) % len(_ASTERISK_CYCLE)
        return _ASTERISK_CYCLE[idx] * ((n - 1) // len(_ASTERISK_CYCLE) + 1)
    if num_fmt == "numberInDash":
        return f"-{n}-"
    if num_fmt == "numberInCircle":
        # The circled-digit glyphs need a font with the full range; fall back
        # to parenthesized decimal.
        return f"({n})"
    return str(n)
