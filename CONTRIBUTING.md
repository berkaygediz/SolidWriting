# Contributing

Thanks for helping improve SolidWriting.

## Development setup

Keep `SolidWriting` and `unified-libs` in sibling directories, then run:

```bash
uv sync --all-extras
uv run python -m pytest
uv run python -m ruff check .
uv run python -m mypy solidwriting
uv run python tools/check_docs.py --check
uv run python tools/check_version.py --check
```

New Python files use the project license header:

```text
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
```

## Pull requests

- Keep changes focused and add a regression test for every behavior change.
- Search `tests/` before adding a test so names do not collide.
- Do not weaken performance budgets. Use documented environment guards for
  load-sensitive wall-clock measurements.
- Keep the document model, layout, IO, and editor layers importable without a
  Qt display.
- Describe code in plain English. Avoid historical comparisons in comments.

## Commits

Use one clear imperative sentence of about 72 characters, without emoji,
conventional-commit prefixes, or AI trailers. A short body may explain the
reason, the change, and the gate results. Push, tags, signing, and publishing
are separate owner-approved actions.

## License

By contributing, you agree that your contributions are licensed under
Apache-2.0.
