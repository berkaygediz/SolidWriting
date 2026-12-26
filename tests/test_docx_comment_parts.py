# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Comment bodies and companion parts round trip verbatim.

OOXML stores a comment as word/comments.xml, where the body can be formatted
(bold, hyperlinks, paragraph ids), plus three companion parts
(word/commentsExtended.xml, word/commentsIds.xml, word/commentsExtensible.xml)
pairing the bodies by w14:paraId, plus the part's own relationships
(word/_rels/comments.xml.rels) holding the r:ids a comment body references.
None of this is modeled semantically; the whole group is captured as raw
subtrees and re-emitted on save, the same rule as the docDefaults, latentStyles,
people and theme passes.
"""

from __future__ import annotations

import io
import zipfile

from docx_fixture import RelSpec, make_docx, rels_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx

_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
_W14 = 'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml"'
_W15 = 'xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml"'
_W16CID = 'xmlns:w16cid="http://schemas.microsoft.com/office/word/2016/wordml"'
_W16SE = 'xmlns:w16se="http://schemas.microsoft.com/office/word/2015/wordml/symex"'

_COMMENTS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    f"<w:comments {_W} {_W14}>"
    '<w:comment w:id="1" w:author="Ceyda" w:date="2026-11-17T08:00:00Z">'
    '<w:p w14:paraId="AAAABBBB">'
    "<w:r><w:rPr><w:b/></w:rPr><w:t>bold body</w:t></w:r>"
    "</w:p>"
    "</w:comment>"
    "</w:comments>"
)
_COMMENTS_EXTENDED = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    f"<w:commentsEx {_W} {_W15}>"
    '<w15:commentEx w15:paraId="AAAABBBB" w15:paraIdExt="CCCC0001" w15:done="1"/>'
    "</w:commentsEx>"
)
_COMMENTS_IDS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    f"<w:commentsIds {_W} {_W16SE}>"
    '<w16se:commentId w16se:paraId="AAAABBBB" w16se:durableId="DDDD0002"/>'
    "</w:commentsIds>"
)
_COMMENTS_EXTENSIBLE = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    f"<w:commentsExtensible {_W} {_W16CID}>"
    '<w16cid:commentExt w16cid:paraId="AAAABBBB" w16cid:dateUtc="2026-11-17T08:00:01Z"/>'
    "</w:commentsExtensible>"
)
_COMMENTS_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId100" Type="http://schemas.openxmlformats.org/'
    'officeDocument/2006/relationships/hyperlink" Target="https://example.test/" '
    'TargetMode="External"/>'
    "</Relationships>"
)

_RH = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml"
_BODY = (
    '<w:p><w:commentRangeStart w:id="7"/><w:r><w:t>text</w:t></w:r>'
    '<w:commentRangeEnd w:id="7"/><w:r><w:rPr>'
    '<w:rStyle w:val="CommentReference"/></w:rPr>'
    '<w:commentReference w:id="7"/></w:r></w:p>'
)


def _doc(
    comments: str | None = _COMMENTS,
    comments_extended: str | None = _COMMENTS_EXTENDED,
    comments_ids: str | None = _COMMENTS_IDS,
    comments_extensible: str | None = _COMMENTS_EXTENSIBLE,
    comments_rels: str | None = _COMMENTS_RELS,
) -> bytes:
    parts: dict[str, str] = {}
    ct = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.'
        'wordprocessingml.document.main+xml"/>'
    )
    body_rels: list[RelSpec] = []
    for kind, rel_type, content_type, name in (
        ("comments", f"{_RH}/comments", f"{_CT}.comments+xml", "word/comments.xml"),
        (
            "commentsExtended",
            f"{_RH}/commentsExtended",
            f"{_CT}.commentsExtended+xml",
            "word/commentsExtended.xml",
        ),
        ("commentsIds", f"{_RH}/commentsIds", f"{_CT}.commentsIds+xml", "word/commentsIds.xml"),
        (
            "commentsExtensible",
            f"{_RH}/commentsExtensible",
            f"{_CT}.commentsExtensible+xml",
            "word/commentsExtensible.xml",
        ),
    ):
        flags = {
            "comments": comments,
            "commentsExtended": comments_extended,
            "commentsIds": comments_ids,
            "commentsExtensible": comments_extensible,
        }[kind]
        if flags is not None:
            parts[name] = flags
            ct += f'<Override PartName="/{name}" ContentType="{content_type}"/>'
            body_rels.append(
                RelSpec(id=f"rId-{kind}", type=rel_type, target=name.split("/", 1)[1])
            )
    parts["[Content_Types].xml"] = ct + "</Types>"
    parts["word/document.xml"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<w:document {_W}><w:body>{_BODY}</w:body></w:document>'
    )
    parts["word/_rels/document.xml.rels"] = rels_xml(body_rels)
    if comments is not None and comments_rels is not None:
        parts["word/_rels/comments.xml.rels"] = comments_rels
    return make_docx(parts)


def test_comment_parts_survive_the_round_trip() -> None:
    doc = run_import(_doc()).doc
    comment = next(iter((doc.comments or {}).values()))
    assert comment.body_xml is not None
    assert "<w:b" in comment.body_xml  # the formatting is not flattened to text
    assert 'w14:paraId="AAAABBBB"' in comment.body_xml
    assert doc.comments_extended_xml is not None
    assert doc.comments_ids_xml is not None
    assert doc.comments_extensible_xml is not None
    assert doc.comments_rels_xml is not None
    out = write_docx(doc)
    for name, marker in (
        ("word/comments.xml", 'w14:paraId="AAAABBBB"'),
        ("word/comments.xml", "<w:b"),
        ("word/commentsExtended.xml", 'w15:done="1"'),
        ("word/commentsIds.xml", 'w16se:durableId="DDDD0002"'),
        ("word/commentsExtensible.xml", 'w16cid:dateUtc="2026-11-17T08:00:01Z"'),
        ("word/_rels/comments.xml.rels", "rId100"),
    ):
        raw = _read(out.bytes, name)
        assert raw is not None, name
        assert marker in raw, (name, marker)
    ct = _read(out.bytes, "[Content_Types].xml")
    rels = _read(out.bytes, "word/_rels/document.xml.rels")
    assert ct is not None and "commentsExtended+xml" in ct
    assert ct is not None and "commentsIds+xml" in ct
    assert ct is not None and "commentsExtensible+xml" in ct
    assert rels is not None and "commentsExtended" in rels
    assert rels is not None and "commentsIds" in rels
    assert rels is not None and "commentsExtensible" in rels


def test_absent_comment_parts_stay_absent() -> None:
    doc = run_import(
        _doc(
            comments=None,
            comments_extended=None,
            comments_ids=None,
            comments_extensible=None,
            comments_rels=None,
        )
    ).doc
    assert doc.comments is None
    assert doc.comments_extended_xml is None
    assert doc.comments_ids_xml is None
    assert doc.comments_extensible_xml is None
    assert doc.comments_rels_xml is None
    out = write_docx(doc)
    assert _read(out.bytes, "word/comments.xml") is None
    assert _read(out.bytes, "word/commentsExtended.xml") is None
    assert _read(out.bytes, "word/commentsIds.xml") is None
    assert _read(out.bytes, "word/commentsExtensible.xml") is None
    assert _read(out.bytes, "word/_rels/comments.xml.rels") is None
    ct = _read(out.bytes, "[Content_Types].xml")
    assert ct is not None and "commentsExtended+xml" not in ct


def test_malformed_comments_extended_is_dropped() -> None:
    raw = _doc(comments_extended="<w:commentsEx><w15:commentEx>")
    doc = run_import(raw).doc
    assert doc.comments_extended_xml is None
    out = write_docx(doc)
    assert _read(out.bytes, "word/commentsExtended.xml") is None
    ct = _read(out.bytes, "[Content_Types].xml")
    assert ct is not None and "commentsExtended+xml" not in ct


def _read(data: bytes, name: str) -> str | None:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        try:
            return zf.read(name).decode("utf-8")
        except KeyError:
            return None
