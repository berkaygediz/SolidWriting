# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The tag scanner must preserve quote-aware XML splitting semantics."""

from __future__ import annotations

import random

import pytest

from solidwriting.formats.docx.xml import _tag_end, iter_body_children


def _reference_tag_end(text: str, start: int) -> int:
    quote = ""
    for i in range(start + 1, len(text)):
        ch = text[i]
        if quote:
            if ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch == ">":
            return i
    return -1


def test_tag_end_matches_reference_across_quoted_inputs() -> None:
    rng = random.Random(1359)
    samples = [
        '<w:p>',
        '<x a="1>2"/>',
        "<x a='a>b' b=\"q>z\">",
        '<x q="unfinished>',
        '<x a="double \' >" b=\'single " >\'>',
    ]
    samples.extend(
        '<' + ''.join(rng.choice('ab>\'"/= ') for _ in range(rng.randrange(100)))
        for _ in range(20_000)
    )
    for sample in samples:
        text = 'prefix' + sample
        assert _tag_end(text, 6) == _reference_tag_end(text, 6), repr(text)


def test_body_splitter_preserves_quoted_and_special_sections() -> None:
    paragraph = (
        '<w:p a="a>b" b=\'c>d\'>'
        '<!-- <x a=">"> -->'
        '<w:r><![CDATA[<x a=">">]]></w:r>'
        '<?pi data="<x>"?>'
        '</w:p>'
    )
    table = "<w:tbl a='>'><w:tr/></w:tbl>"
    assert list(iter_body_children('<w:body>' + paragraph + table + '</w:body>')) == [
        ('w:p', paragraph), ('w:tbl', table)
    ]
    for suffix in ('<w:p a="unterminated>', '<![CDATA[unfinished', '<?unfinished'):
        with pytest.raises(ValueError):
            list(iter_body_children('<w:body>' + suffix))
