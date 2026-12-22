# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Dictionary lookup and local proofreading ranges for paragraph text."""

from __future__ import annotations

import re
from collections.abc import Set
from dataclasses import dataclass
from pathlib import Path

_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*", re.UNICODE)


@dataclass(frozen=True, slots=True)
class ProofingIssue:
    start: int
    end: int
    kind: str


def load_dictionary(directory: str, language: str, custom: str) -> tuple[frozenset[str], bool]:
    custom_words = frozenset(word.casefold() for word in _WORD.findall(custom))
    if not directory:
        return custom_words, False
    for filename in (f"{language}.dic", f"{language.split('_', 1)[0]}.dic"):
        path = Path(directory) / filename
        try:
            with path.open(encoding="utf-8-sig", errors="replace") as stream:
                words = {
                    re.split(r"[/\s]", line.strip(), maxsplit=1)[0].casefold()
                    for line in stream if line.strip() and not line.strip().isdigit()
                }
        except OSError:
            continue
        if words:
            return frozenset(words) | custom_words, True
    return custom_words, False


def proofing_issues(
    text: str,
    dictionary: Set[str],
    *,
    spelling: bool,
    grammar: bool,
    ignore_uppercase: bool,
) -> tuple[ProofingIssue, ...]:
    if not spelling and not grammar:
        return ()
    issues: list[ProofingIssue] = []
    previous = ""
    last_end = 0
    for match in _WORD.finditer(text):
        word = match.group()
        folded = word.casefold()
        start, end = match.span()
        if grammar and folded == previous and text[last_end:start].isspace():
            issues.append(ProofingIssue(start, end, "grammar"))
        elif spelling and folded not in dictionary and not (ignore_uppercase and word.isupper()):
            issues.append(ProofingIssue(start, end, "spelling"))
        previous, last_end = folded, end
    return tuple(issues)
