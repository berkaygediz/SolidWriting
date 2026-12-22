# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Field instructions and field result records."""


from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

__all__ = [
    "ParsedFieldInstruction",
    "is_builtin_field",
    "parse_field_instruction",
    "is_custom_field_instruction",
]


@dataclass(frozen=True, slots=True)
class ParsedFieldInstruction:

    # Field keyword, uppercased (e.g. "TOC", "MYCHART"); "" when blank.
    name: str
    # Whitespace/quote-delimited tokens after the keyword (switches verbatim).
    args: tuple[str, ...]
    # The instruction exactly as given (untrimmed).
    raw: str


BUILTIN_FIELDS: Final[frozenset[str]] = frozenset(
    {
        "TOC",
        "PAGE",
        "NUMPAGES",
        "PAGEREF",
        "HYPERLINK",
        "REF",
        "SEQ",
        "STYLEREF",
        "DATE",
        "TIME",
        "CREATEDATE",
        "SAVEDATE",
        "PRINTDATE",
        "EDITTIME",
        "FILENAME",
        "FILESIZE",
        "AUTHOR",
        "LASTSAVEDBY",
        "TITLE",
        "SUBJECT",
        "KEYWORDS",
        "COMMENTS",
        "NUMWORDS",
        "NUMCHARS",
        "TOA",
        "INDEX",
        "XE",
        "TC",
        "TA",
        "RD",
        "FORMTEXT",
        "FORMCHECKBOX",
        "FORMDROPDOWN",
        "SYMBOL",
        "QUOTE",
        "IF",
        "DOCPROPERTY",
        "DOCVARIABLE",
        "MERGEFIELD",
        "ADDRESSBLOCK",
        "GREETINGLINE",
        "FILLIN",
        "ASK",
        "SET",
        "GOTOBUTTON",
        "MACROBUTTON",
        "EQ",
        "LISTNUM",
        "BIBLIOGRAPHY",
        "CITATION",
        "SECTION",
        "SECTIONPAGES",
        "AUTONUM",
        "AUTONUMLGL",
        "AUTONUMOUT",
        "INCLUDETEXT",
        "INCLUDEPICTURE",
        "LINK",
        "NOTEREF",
    }
)

_FIELD_TOKEN_RE = re.compile(r'"([^"]*)"|(\S+)')


def is_builtin_field(name: str) -> bool:
    return name.strip().upper() in BUILTIN_FIELDS


def _tokenize_field(instr: str) -> tuple[str, ...]:
    out: list[str] = []
    for match in _FIELD_TOKEN_RE.finditer(instr):
        quoted, bare = match.group(1), match.group(2)
        out.append(quoted if quoted is not None else (bare if bare is not None else ""))
    return tuple(out)


def parse_field_instruction(instr: str) -> ParsedFieldInstruction:
    tokens = _tokenize_field(instr)
    name = tokens[0].upper() if tokens else ""
    return ParsedFieldInstruction(name=name, args=tokens[1:], raw=instr)


def is_custom_field_instruction(instr: str) -> bool:
    if instr.lstrip().startswith("="):
        # A table formula's "keyword" is the formula itself, so it never matches
        # BUILTIN_FIELDS - but it is a built-in FORMULA field, not a custom one.
        return False
    name = parse_field_instruction(instr).name
    return name != "" and not is_builtin_field(name)
