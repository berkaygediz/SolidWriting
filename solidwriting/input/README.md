# solidwriting.input

The input layer: keyboard, pointer, IME and clipboard. It is Qt-free by contract, so
the tests drive it with plain records.

Key modules from the directory listing (7 files):

- `keymap.py` - `KeyEventLike`, `parse_chord()`, `create_keymap_handler()` and chord
  resolution against the command bindings.
- `selection_controller.py` - `SelectionController` and
  `create_selection_controller()`: click pacing, drag selection, shift extension,
  caret steps, hover affordances, object grab and move.
- `ime_proxy.py` - composition preview and commit without a widget toolkit.
- `clipboard.py` - `DocFragment`, `extract_fragment()`, HTML and plain flavours.
- `object_controller.py` - resize handles, rotate drag and crop sessions.
- `band_hover_controller.py` - hover bands on table columns, rows and links.

Entry points: `create_selection_controller()`, `create_keymap_handler()`,
`parse_chord()`, `extract_fragment()`, `advance_visible_stop()`.

Invariant: events become commands only. This package interprets input and hands an
intent upward; it never mutates the document and it never imports Qt.
