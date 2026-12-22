# solidwriting.editor

The editor runtime: command dispatch, undo and redo, editor state and the mode gates.
It is Qt-free by contract; paint, layout and widgets reach it only through seams.

Key modules from the directory listing (6 files):

- `commands.py` - the command constructors, for example `insert_text()` and
  `split_paragraph()`.
- `runtime.py` - `EditorRuntime`, `dispatch()`, the `RuntimeSeams` host surface, mode
  gates and the change recorder.
- `undo.py` - `UndoEntry`, `UndoManager` and the typing-run coalescing buffer.
- `state.py` - the layer-5 records: selection, cell selection, pending style, mode.
- `intercept.py` - the suggest-mode commit boundary that rewrites incoming edits.
- `__init__.py` - the ASCII-sorted export surface of the four modules above.

Entry points: `EditorRuntime`, `dispatch()`, `RuntimeSeams`, `UndoManager`,
`UndoEntry`.

Invariant: every mutation is a command with exact undo. One command produces one undo
entry that carries its ops and the selection before and after, so a replay restores
the exact state. Paint, layout and host effects stay behind injected seams, and the
runtime defaults those seams to no-ops so it is constructible with no host at all.
