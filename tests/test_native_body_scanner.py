# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The optional scanner must agree with the pure Python implementation."""

from __future__ import annotations

import random

import pytest

from solidwriting.formats.docx import xml


def _outcome(scanner: object, text: str) -> tuple[list[tuple[str, str]], object]:
    rows: list[tuple[str, str]] = []
    try:
        rows.extend(scanner(text))  # type: ignore[operator]
    except ValueError as error:
        return rows, (type(error), str(error))
    return rows, None


def test_body_scanner_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(xml, "_native_body_child", None)
    text = '<w:body><w:p a="1>2">text</w:p><w:tbl/></w:body>'
    assert list(xml.iter_body_children(text)) == list(xml._iter_body_children_python(text))


def test_native_body_scanner_matches_python() -> None:
    if xml._native_body_child is None:
        pytest.skip("optional native body scanner not installed")
    tokens = [
        '<w:p>', '</w:p>', '<w:p/>', '<x>', '</x>', '<x a="a>b"/>',
        '<!--abc-->', '<!--', '<![CDATA[a<b]]>', '<![CDATA[', '<?pi x?>', '<?pi',
        '<!DOCTYPE x>', '<broken', '<x a="a>b', '</w:body>', '</wrong>',
        'text', '😀', 'ı', '\ud800', '<w:body>', '<w:body/>',
    ]
    rng = random.Random(20261109)
    samples = ['<w:body>' + ''.join(rng.choices(tokens, k=rng.randrange(30)))
               for _ in range(50_000)]
    samples.extend([
        '<w:body></w:body>', '<w:body/>', '<w:body>', '<w:body a="',
        '<w:body><!--', '<w:body><![CDATA[', '<w:body><?', '<w:body><x',
        '<w:body></wrong>',
    ])
    for text in samples:
        assert _outcome(xml.iter_body_children, text) == _outcome(
            xml._iter_body_children_python, text
        )


def test_native_body_scanner_rejects_invalid_positions() -> None:
    if xml._native_body_child is None:
        pytest.skip("optional native body scanner not installed")
    for pos in (-1, 100):
        with pytest.raises(ValueError, match="invalid scanner position"):
            xml._native_body_child("x", pos)
    with pytest.raises(TypeError):
        xml._native_body_child(b"not unicode", 0)
