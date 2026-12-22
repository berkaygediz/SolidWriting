# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""
Bakes on a COPY, so the existing docx/PDF writers (which are review-blind) emit
a plain file. Isomorphic (used by the editor's exportDocx AND the backend
export route). Default bakes "reject" (the original baseline: insertions
removed, deletions kept); "accept" yields the final text. Comments aren't
written by the core writers, so they need no baking.
"""

from __future__ import annotations

from typing import Literal

from solidwriting.model.document import Document
from solidwriting.model.ops import apply_op
from solidwriting.model.review_model import ReviewLayer
from solidwriting.model.review_resolve import accept_all_suggestions, reject_all_suggestions

__all__ = ["BakeMode", "bake_review"]

BakeMode = Literal["accept", "reject"]


def bake_review(doc: Document, review: ReviewLayer, mode: BakeMode = "reject") -> Document:
    """Bake the review layer into the document.

    Reject (the default) removes insertions and keeps deletions, restoring the
    original baseline. Accept keeps insertions and removes deletions, leaving
    the final text.
    """
    if not review.suggestions:
        return doc
    res = (
        accept_all_suggestions(doc, review)
        if mode == "accept"
        else reject_all_suggestions(doc, review)
    )
    # resolveAll emits ops back-to-front in document order, so applying them in
    # sequence keeps every op's coordinates valid (later edits don't shift earlier).
    out = doc
    for op in res.ops:
        out = apply_op(out, op).doc
    return out
