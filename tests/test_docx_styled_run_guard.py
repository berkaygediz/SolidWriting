# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Contract and dispatch checks for the styled DOCX run fast path.

Expected results are explicit, not derived from the implementation under test.
The profiling check is deliberately red until the optimization is implemented."""

from __future__ import annotations

import sys

import pytest
from docx_fixture import document_xml, footer_part_xml, header_part_xml
from unified_libs.xml.model import XmlNode

from solidwriting.formats.docx import document_parser as parser
from solidwriting.formats.docx.types import IRInlineBreak, IRInlineRun, WarningSink


def _node(tag, *children):
    return XmlNode(tag, {}, children)


def _ctx():
    return parser._new_ctx(WarningSink(), False, {}, False)


def _styled(text="hello"):
    return _node("w:r", _node("w:rPr", _node("w:b")), _node("w:t", text))


class _NodeSubclass(XmlNode):
    pass


class _OutputList(list):
    def __init__(self, *args):
        super().__init__(*args)
        self.events = []

    def __len__(self):
        self.events.append("len")
        return super().__len__()

    def append(self, item):
        self.events.append("append")
        super().append(item)

    def __setitem__(self, index, item):
        self.events.append("set")
        super().__setitem__(index, item)


class _HookTag(str):
    def __new__(cls, value, events):
        obj = super().__new__(cls, value)
        obj.events = events
        return obj

    def __eq__(self, other):
        self.events.append((str(self), other))
        return super().__eq__(other)

    __hash__ = str.__hash__


class _HookText(str):
    def __new__(cls, value, action):
        obj = super().__new__(cls, value)
        obj.action = action
        return obj

    def __radd__(self, other):
        self.action()
        return other + str(self)


def _run_profiled(run, out, ctx, field):
    calls = []
    previous = sys.getprofile()

    def profile(frame, event, arg):
        if event == "call" and frame.f_code.co_qualname.endswith("parse_run.<locals>.walk_content"):
            calls.append(frame.f_code.co_name)

    sys.setprofile(profile)
    try:
        parser.parse_run(run, out, ctx, field)
    finally:
        sys.setprofile(previous)
    return calls


def test_styled_run_guard_regression():
    """Check observable results, state and side effects against fixed expectations."""
    ctx = _ctx()
    ctx.inline_sdt_stack[:] = ["outer", "inner"]
    field = parser.FieldState(pageref_anchor="heading", result_field_id="field9")
    before = IRInlineRun(text="existing", props=parser._EMPTY_RUN_PROPS)
    out = _OutputList([before])
    parser.parse_run(_styled("cached"), out, ctx, field)
    assert out.events == ["len", "len", "append", "len", "set"]
    assert out[0] is before
    assert out[1].text == "cached"
    assert out[1].props.bold is True
    assert out[1].props.link_anchor == "heading"
    assert out[1].field_id == "field9"
    assert out[1].sdt_path == ("outer", "inner")

    # Text evaluation can mutate the field and the SDT stack. The anchor is
    # read at flush time; the SDT path was snapshotted before text evaluation.
    ctx = _ctx()
    ctx.inline_sdt_stack.append("original")
    field = parser.FieldState()
    effects = []

    def mutate():
        effects.append("text")
        field.pageref_anchor = "late-anchor"
        field.result_field_id = "late-field"
        ctx.inline_sdt_stack.append("late")

    out = []
    parser.parse_run(_styled(_HookText("value", mutate)), out, ctx, field)
    assert effects == ["text"]
    assert (out[0].text, out[0].props.link_anchor, out[0].field_id, out[0].sdt_path) == (
        "value", "late-anchor", "late-field", ("original",)
    )
    assert ctx.inline_sdt_stack == ["original", "late"]

    # Suppression must avoid evaluating text entirely, including its hooks.
    effects.clear()
    out = []
    parser.parse_run(_styled(_HookText("hidden", mutate)), out, _ctx(),
                     parser.FieldState(suppress_result=True))
    assert out == []
    assert effects == []

    out = []
    parser.parse_run(_styled(""), out, _ctx(), parser.FieldState())
    assert out == []

    # An explicit hyperlink takes precedence over a PAGEREF anchor; an empty
    # field identifier is normalized to None.
    linked_props = _node("w:rPr", _node("w:rStyle"))
    linked_run = _node("w:r", linked_props, _node("w:t", "x"))
    # Inject link metadata through the documented decode boundary rather than
    # depending on a particular XML run-property encoding for hyperlinks.
    from dataclasses import replace
    from unittest.mock import patch

    props = replace(parser._EMPTY_RUN_PROPS, link_rel_id="rId1")
    out = []
    from solidwriting.formats.docx._parser import runs as parser_runs

    with patch.object(parser_runs, "decode_run_props", return_value=props):
        parser.parse_run(linked_run, out, _ctx(),
                         parser.FieldState(pageref_anchor="ignored", result_field_id=""))
    assert out[0].props is props
    assert out[0].props.link_anchor is None
    assert out[0].field_id is None

    # Non-element children are ignored; only direct text children contribute.
    run = _node("w:r", "ignored", _node("w:rPr", _node("w:b")), "ignored",
                _node("w:t", "A", _node("nested", "ignored"), "B"))
    out = []
    parser.parse_run(run, out, _ctx(), parser.FieldState())
    assert len(out) == 1 and out[0].text == "AB" and out[0].props.bold is True

    # Multi-content runs retain the flush order and capture break properties.
    run = _node("w:r", _node("w:rPr"), _node("w:t", "a"), _node("w:br"),
                _node("w:t", "b"))
    out = []
    parser.parse_run(run, out, _ctx(), parser.FieldState())
    assert isinstance(out[0], IRInlineRun) and out[0].text == "a"
    assert isinstance(out[1], IRInlineBreak) and out[1].props is not None
    assert isinstance(out[2], IRInlineRun) and out[2].text == "b"

    # Tag equality is observable for str subclasses; guard comparisons must not
    # introduce extra __eq__ calls before the normal walk.
    events = []
    run = _node("w:r", _node(_HookTag("w:rPr", events)),
                _node(_HookTag("w:t", events), "x"))
    out = []
    parser.parse_run(run, out, _ctx(), parser.FieldState())
    assert out[0].text == "x"
    assert events == [("w:rPr", "w:rPr"), ("w:rPr", "w:t"),
                      ("w:rPr", "w:tab"), ("w:rPr", "w:ptab"),
                      ("w:rPr", "w:br"), ("w:rPr", "w:cr"),
                      ("w:rPr", "w:noBreakHyphen"), ("w:rPr", "w:sym"),
                      ("w:rPr", "w:drawing"), ("w:rPr", "w:pict"),
                      ("w:rPr", "w:object"), ("w:rPr", "w:instrText"),
                      ("w:rPr", "w:fldChar"), ("w:rPr", "mc:AlternateContent"),
                      ("w:rPr", "w:footnoteReference"),
                      ("w:rPr", "w:endnoteReference"), ("w:t", "w:t")]

    def fail():
        raise ValueError("text hook failed")

    out = [before]
    with pytest.raises(ValueError, match="text hook failed"):
        parser.parse_run(_styled(_HookText("x", fail)), out, _ctx(), parser.FieldState())
    assert out == [before]

    class BadLen(list):
        def __len__(self):
            raise LookupError("output length failed")

    effects.clear()
    with pytest.raises(LookupError, match="output length failed"):
        parser.parse_run(_styled(_HookText("x", lambda: effects.append("text"))),
                         BadLen(), _ctx(), parser.FieldState())
    assert effects == []

    class BadTag(str):
        def __eq__(self, other):
            raise ArithmeticError("tag comparison failed")

        __hash__ = str.__hash__

    out = [before]
    with pytest.raises(ArithmeticError, match="tag comparison failed"):
        parser.parse_run(_node("w:r", _node("w:rPr"), _node(BadTag("w:t"), "x")),
                         out, _ctx(), parser.FieldState())
    assert out == [before]


@pytest.mark.parametrize(
    ("run", "suppressed", "expected_walks"),
    [
        (_styled(), False, 0),
        (_styled(""), False, 0),
        (_styled(), True, 0),
        (_node("w:r", _node("w:t", "x")), False, 1),
        (_node("w:r", _node("w:t", "x"), _node("w:rPr")), False, 1),
        (_node("w:r", _node("w:rPr"), _node("w:t", "x"), _node("w:tab")), False, 1),
        (_node("w:r", _NodeSubclass("w:rPr", {}, ()), _node("w:t", "x")), False, 1),
        (_node("w:r", _node("w:rPr"), _NodeSubclass("w:t", {}, ("x",))), False, 1),
        (_node("w:r", _node(_HookTag("w:rPr", [])), _node("w:t", "x")), False, 1),
        (_node("w:r", _node("w:rPr"), _node(_HookTag("w:t", []), "x")), False, 1),
    ],
)
def test_styled_run_guard_fast_path(run, suppressed, expected_walks):
    """Only the exact two-element shape bypasses the content walker."""
    calls = _run_profiled(run, [], _ctx(), parser.FieldState(suppress_result=suppressed))
    assert len(calls) == expected_walks

    # Output subclasses and hook-bearing *text* do not disqualify an otherwise
    # exact node/tag pair. Their effects still occur in the regular flush path.
    if expected_walks == 0 and not suppressed:
        effects = []
        out = _OutputList()
        calls = _run_profiled(_styled(_HookText("x", lambda: effects.append("text"))),
                              out, _ctx(), parser.FieldState())
        assert not calls
        assert effects == ["text"]
        assert out[0].text == "x"


@pytest.mark.parametrize("part", ["document", "header", "footer", "footnote", "endnote"])
def test_styled_run_public_entry_points(part):
    """Styled text, CDATA, comments and empty text survive each public story path."""
    para = ("<w:p><w:r><w:rPr><w:b/></w:rPr>"
            "<w:t>A<![CDATA[<B>]]><!-- ignored -->C</w:t></w:r>"
            "<w:r><w:rPr><w:i/></w:rPr><w:t/></w:r></w:p>")
    warnings = WarningSink()
    if part == "document":
        blocks = parser.parse_document_xml(document_xml(para), "word/document.xml", warnings).blocks
    elif part in ("header", "footer"):
        xml = header_part_xml(para) if part == "header" else footer_part_xml(para)
        blocks = parser.parse_header_footer_xml(xml, f"word/{part}.xml", warnings)
    else:
        xml = f'<w:{part}s><w:{part} w:id="7">{para}</w:{part}></w:{part}s>'
        parse = parser.parse_footnotes_xml if part == "footnote" else parser.parse_endnotes_xml
        blocks = parse(xml, f"word/{part}s.xml", warnings)["7"]
    inlines = blocks[0].inlines
    assert len(inlines) == 1
    assert inlines[0].text == "A<B>C"
    assert inlines[0].props.bold is True
