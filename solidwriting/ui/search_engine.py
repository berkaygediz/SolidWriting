# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The find and replace engine behind the find bar."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from unified_libs.unicode_text.utf16 import u16_len, u16_offset

from solidwriting.editor.commands import tr
from solidwriting.editor.state import Command, EditorState, Transaction
from solidwriting.layout.geometry import Rect, selection_rects
from solidwriting.layout.layout_tree import LayoutTree
from solidwriting.model.document import BAND_CONTAINERS, Document
from solidwriting.model.ops import DeleteRangeOp, InsertTextOp, Op
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.text import band_paragraphs, paragraphs_of, text_of_runs
from solidwriting.ui.main_window import SearchBackend, SearchResult

__all__ = [
    "EditorSearch",
    "SearchDeps",
    "SearchMatch",
    "create_search_backend",
    "is_word_char",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class SearchMatch:
    """``start``/``end`` are converted from the code-point index
    ``run_search`` found so every consumer (ops, selections, layout queries)
    speaks the model's UTF-16 coordinates."""

    block_id: str
    start: int
    end: int


@dataclass(frozen=True, slots=True, kw_only=True)
class SearchDeps:
    """The live editor the engine reads and writes through.
    Every member is a callable so the engine can be handed the half-built
    ``EditorApp`` (its attributes are read at call time, never captured)."""

    document: Callable[[], Document]
    tree: Callable[[], LayoutTree]
    get_selection: Callable[[], DocSelection | None]
    set_selection: Callable[[DocSelection | None], None]
    dispatch: Callable[[Command], None]
    ensure_visible: Callable[[Rect], None]
    paint_rects: Callable[[Sequence[Rect]], None]


def is_word_char(ch: str | None) -> bool:
    if ch is None:
        return False
    return ch.isalpha() or ch.isnumeric()


class EditorSearch:
    """The find & replace engine.
    closures. Implements :class:`solidwriting.ui.main_window.SearchBackend`."""

    def __init__(self, deps: SearchDeps) -> None:
        self._deps = deps
        self._query: tuple[str, bool, bool, bool] | None = None
        self._matches: tuple[SearchMatch, ...] = ()
        self._match_index = -1

    # run_search

    def _run_search(self) -> None:
        matches: list[SearchMatch] = []
        self._matches = ()
        if self._query is None:
            return
        q, match_case, whole_word, regex = self._query
        if len(q) == 0:
            return
        if regex:
            self._run_search_regex(q, match_case, whole_word)
            return
        needle = q if match_case else q.lower()
        doc = self._deps.document()
        # Body + cell paragraphs; band stories are excluded (their selection needs
        # story scope - find lands in the body, like OOXML's default scope).
        band_ids = {
            p.id for band in BAND_CONTAINERS for p in band_paragraphs(doc, band)
        }
        for p in paragraphs_of(doc):
            if p.id in band_ids:
                continue
            text = text_of_runs(p.runs)
            hay = text if match_case else text.lower()
            needle_len = len(needle)
            start_at = 0
            while True:
                i = hay.find(needle, start_at)
                if i < 0:
                    break
                ok = not whole_word or (
                    not is_word_char(text[i - 1] if i > 0 else None)
                    and not is_word_char(
                        text[i + needle_len] if i + needle_len < len(text) else None
                    )
                )
                if ok:
                    # code-point index → the model's UTF-16 offsets.
                    matches.append(
                        SearchMatch(
                            block_id=p.id,
                            start=u16_offset(text, i),
                            end=u16_offset(text, i + needle_len),
                        )
                    )
                start_at = i + max(1, needle_len)
        self._matches = tuple(matches)

    def _run_search_regex(
        self, q: str, match_case: bool, whole_word: bool
    ) -> None:
        """The opt-in regex mode (the bar's ``.*`` toggle).
        An invalid pattern behaves like no matches (OOXML's stance); zero-width
        matches are skipped and ``whole_word`` checks the same character
        neighbourhood the literal walk does. Replacement stays LITERAL."""
        try:
            flags = 0 if match_case else re.IGNORECASE
            pattern = re.compile(q, flags)
        except re.error:
            return
        matches: list[SearchMatch] = []
        doc = self._deps.document()
        band_ids = {
            p.id for band in BAND_CONTAINERS for p in band_paragraphs(doc, band)
        }
        for p in paragraphs_of(doc):
            if p.id in band_ids:
                continue
            text = text_of_runs(p.runs)
            for m in pattern.finditer(text):
                i, j = m.start(), m.end()
                if i >= j:
                    continue
                if whole_word and (
                    is_word_char(text[i - 1] if i > 0 else None)
                    or is_word_char(text[j] if j < len(text) else None)
                ):
                    continue
                matches.append(
                    SearchMatch(
                        block_id=p.id,
                        start=u16_offset(text, i),
                        end=u16_offset(text, j),
                    )
                )
        self._matches = tuple(matches)

    # Painting the search state

    _MAX_PAINTED_MATCHES = 400

    def _paint_search(self) -> None:
        rects: list[Rect] = []
        tree = self._deps.tree()
        total = len(self._matches)
        if total > self._MAX_PAINTED_MATCHES:
            center = max(0, self._match_index)
            half = self._MAX_PAINTED_MATCHES // 2
            start = max(0, min(center - half, total - self._MAX_PAINTED_MATCHES))
            end = min(total, start + self._MAX_PAINTED_MATCHES)
            window = self._matches[start:end]
            self._painted_window = (start, end)
        else:
            window = self._matches
            self._painted_window = (0, total)
        for m in window:
            rects.extend(
                selection_rects(
                    tree,
                    DocSelection(
                        anchor=DocPosition(block_id=m.block_id, offset=m.start),
                        focus=DocPosition(block_id=m.block_id, offset=m.end),
                    ),
                )
            )
        self._deps.paint_rects(rects)

    def _state(self) -> SearchResult:
        return SearchResult(index=self._match_index + 1, total=len(self._matches))

    # gotoMatch

    def _goto_match(self, i: int) -> None:
        if len(self._matches) == 0:
            self._match_index = -1
            return
        n = len(self._matches)
        self._match_index = ((i % n) + n) % n
        if n > self._MAX_PAINTED_MATCHES:
            win = getattr(self, "_painted_window", None)
            if win is None or not (win[0] <= self._match_index < win[1]):
                self._paint_search()
        m = self._matches[self._match_index]
        self._deps.set_selection(
            DocSelection(
                anchor=DocPosition(block_id=m.block_id, offset=m.start),
                focus=DocPosition(block_id=m.block_id, offset=m.end),
            )
        )
        tree = self._deps.tree()
        caret = selection_rects(
            tree,
            DocSelection(
                anchor=DocPosition(block_id=m.block_id, offset=m.start),
                focus=DocPosition(block_id=m.block_id, offset=m.start),
            ),
        )
        if caret:
            self._deps.ensure_visible(caret[0])

    # search / searchNav

    def search(
        self,
        query: str,
        *,
        match_case: bool,
        whole_word: bool,
        regex: bool = False,
    ) -> SearchResult:
        self._query = (query, match_case, whole_word, regex)
        self._run_search()
        self._match_index = -1
        self._paint_search()
        if len(self._matches) > 0:
            self._goto_match(0)
        return self._state()

    def search_nav(self, delta: int) -> SearchResult:
        if len(self._matches) > 0:
            self._goto_match(self._match_index + delta)
        return self._state()

    def rerun(self) -> None:
        self._run_search()

    # replace

    def _replace_match_tr(self, m: SearchMatch, replacement: str) -> Command:
        ops: list[Op] = [DeleteRangeOp(block_id=m.block_id, start=m.start, end=m.end)]
        if len(replacement) > 0:
            ops.append(
                InsertTextOp(
                    at=DocPosition(block_id=m.block_id, offset=m.start),
                    text=replacement,
                )
            )

        def cmd(_state: EditorState) -> Transaction:
            return tr(
                ops,
                DocSelection(
                    anchor=DocPosition(block_id=m.block_id, offset=m.start),
                    focus=DocPosition(
                        block_id=m.block_id,
                        offset=m.start + u16_len(replacement),
                    ),
                ),
                "command",
            )

        return cmd

    def search_replace_current(self, text: str) -> SearchResult:
        if self._match_index < 0 or self._match_index >= len(self._matches):
            return self._state()
        self._deps.dispatch(self._replace_match_tr(self._matches[self._match_index], text))
        # The mutation re-ran the search; land on the match now nearest that spot
        if len(self._matches) > 0:
            self._goto_match(min(self._match_index, len(self._matches) - 1))
        return self._state()

    def search_replace_all(self, text: str) -> int:
        if len(self._matches) == 0:
            return 0
        count = len(self._matches)
        # Back-to-front so earlier offsets stay valid - ONE transaction, one undo.
        all_matches = tuple(reversed(self._matches))
        selection_after = self._deps.get_selection()

        def cmd(_state: EditorState) -> Transaction:
            ops: list[Op] = []
            for m in all_matches:
                ops.append(DeleteRangeOp(block_id=m.block_id, start=m.start, end=m.end))
                if len(text) > 0:
                    ops.append(
                        InsertTextOp(
                            at=DocPosition(block_id=m.block_id, offset=m.start),
                            text=text,
                        )
                    )
            return tr(ops, selection_after, "command")

        self._deps.dispatch(cmd)
        return count

    def search_clear(self) -> None:
        self._query = None
        self._matches = ()
        self._match_index = -1
        self._deps.paint_rects(())

    # --- SearchBackend: the paint half ---------------------------------------

    def search_rects(self) -> Sequence[Rect]:
        """Page-local match highlights for the ``paint_search`` seam."""
        rects: list[Rect] = []
        tree = self._deps.tree()
        for m in self._matches:
            rects.extend(
                selection_rects(
                    tree,
                    DocSelection(
                        anchor=DocPosition(block_id=m.block_id, offset=m.start),
                        focus=DocPosition(block_id=m.block_id, offset=m.end),
                    ),
                )
            )
        return tuple(rects)

    # test/diagnostic accessors

    @property
    def matches(self) -> tuple[SearchMatch, ...]:
        """The current match list."""
        return self._matches

    @property
    def match_index(self) -> int:
        """The selected match index, -1 when none."""
        return self._match_index

    @property
    def query(self) -> tuple[str, bool, bool, bool] | None:
        """The active ``(query, match_case, whole_word, regex)`` quadruple."""
        return self._query


def _u16_len(s: str) -> int:
    """UTF-16 length of ``s`` - the width every ``DocPosition.offset`` counts in."""
    from unified_libs.unicode_text.utf16 import u16_len

    return u16_len(s)


def create_search_backend(deps: SearchDeps) -> SearchBackend:
    """Build the :class:`SearchBackend` the find bar runs against."""
    return EditorSearch(deps)
