# solidwriting.model

The document model. It owns blocks, runs, styles, positions, operations, review data
and the persist codec, and it imports no Qt.

Key modules from the directory listing:

- `document.py` - `Document`, the `Block` union, `ParaStyle`, `CharStyle`.
- `ops.py` - the 40 operations, `apply_op()`, inverses and position mapping.
- `text.py` - paragraph access, locations, caret stepping over UTF-16 offsets.
- `position.py` - the frozen `DocPosition` and `DocSelection` records.
- `missing.py` - the `MISSING` sentinel that keeps tri-state patches honest.
- `utf16.py` - `u16_len()`, `u16_slice()` and the rest of the code-unit helpers.
- `stylesheet.py`, `lists.py`, `table_styles.py`, `sections.py`, `toc.py`, `sdt.py`,
  `fields.py`, `math.py` - the data each feature reads.
- `review_*.py` - track changes and comments; `persist_serialize.py` and
  `persist_media.py` - the symmetric codec and media addressing.
- `segmenter.py` - UAX#29 word and grapheme segmentation; `query.py` - read APIs.

Entry points: `Document`, `apply_op()`, `DocPosition` and `DocSelection`, `u16_len()`
and `u16_slice()`, `to_json()` and `from_json()` in `persist_serialize.py`.

Invariant: offsets are UTF-16 code units wherever they cross the docx boundary and in
the wire format. Model text is measured through `solidwriting/model/utf16.py` only, never with a
bare `len()`.
