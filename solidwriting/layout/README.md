# solidwriting.layout

The layout engine: measurement, bidi reordering, line breaking, the layout tree,
pagination and hit-test geometry. It is Qt-free by contract, like `solidwriting.model`.

Key modules from the directory listing:

- `engine.py` - `create_layout_engine()` and the layout pass itself.
- `layout_tree.py` - the placed-block tree every consumer paints or exports from.
- `pages.py`, `page_groups.py` - page queries and page ordering.
- `geometry.py` - caret rects, hit testing, selection rects, cluster advances.
- `metrics.py` - the measure context seam and the clone metric tables.
- `clones.py` - font family matching and char style to font mapping.
- `bidi.py`, `prepare_cache.py` - reordering and the per-paragraph prepare pass.
- `block_registry.py`, `custom_registry.py`, `paint_style.py` - registries the engine
  reads for custom blocks, custom fonts and paint symbols.
- `textprep/` - UAX#9 bidi, UAX#14 line breaking and rich inline flow.
- `math/` - the equation typesetter.

Entry points: `create_layout_engine()`, `set_measure_context()` and
`swap_measure_context()` in `metrics.py`, `deterministic_context()`.

Invariant: geometry equals paint, because layout and paint read the same seated
measure context. Anything that changes measurement has to change both or neither.
