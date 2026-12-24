# Testing

Tests run with the offscreen Qt platform and do not need a display.

## Commands

```bash
uv run python -m pytest
uv run python -m pytest tests/test_layout_incremental.py
uv run python -m ruff check .
uv run python -m mypy solidwriting
```

Set `SOLIDWRITING_RUN_SLOW=1` only when you intentionally want the slow
performance suite. Performance budget tests keep their documented environment
guards.

## Layout of the suite

- `tests/test_model_*.py` and `tests/test_layout_*.py` cover document state,
  pagination, tables, lists, and geometry.
- `tests/test_formats_*.py` cover import and export round trips.
- `tests/test_ui_*.py` cover the Qt shell, ribbon, dialogs, themes, and mobile
  layout behavior.
- `tests/test_packaging_*.py` cover manifests, release scripts, and legal files.
- `tests/test_*.py` integration tests cover end-to-end editing flows.

Library-level tests (including the `msdoc`, `ooxml`, `opc`, `xml`, and other
`unified_libs` packages) run in that repository:

```bash
cd ../unified-libs
uv run pytest
```

SolidWriting keeps the adapter and round-trip integration tests under `tests/`.

## Writing tests

Prefer a regression test that fails before the change and passes after it.
Search existing test names before adding a new one. Use temporary directories for
files and avoid assertions that depend on host performance unless a documented
guard protects the test.
