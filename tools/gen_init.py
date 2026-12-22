# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regenerate solidwriting/model/__init__.py from each submodule's __all__."""

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1] / "solidwriting" / "model"

MODULES = [
    "change",
    "defaults",
    "document",
    "document_editor",
    "field_eval",
    "fields",
    "highlight",
    "ids",
    "lists",
    "math",
    "merge",
    "mime",
    "missing",
    "ops",
    "persist_media",
    "persist_serialize",
    "position",
    "protocol",
    "query",
    "replay",
    "review_bake",
    "review_model",
    "review_ops",
    "review_rebase",
    "review_rehydrate",
    "review_resolve",
    "review_serialize",
    "sdt",
    "sections",
    "shape_announce",
    "stylesheet",
    "table_grid",
    "table_styles",
    "text",
    "toc",
    "transform",
    "units",
    "utf16",
]

DOCSTRING = '''"""solidwriting.model - the model layer (document, styles, lists, ops).

Primitives (UTF-16, sentinel, positions); the shared model dataclasses and
helpers - document/defaults/stylesheet/lists/table_styles/sdt/math/sections/
highlight/table_grid/fields; text: the paragraph space, locations, and
caret-stepping helpers; ops: the apply_op switch (40 ops, exact inverses,
position mappers).
"""
'''

EXISTING = [
    "MISSING",
    "MissingType",
    "is_missing",
    "DocPosition",
    "DocSelection",
    "u16_len",
    "u16_slice",
    "u16_index",
    "u16_offset",
    "u16_char_width",
]


def get_all(name: str) -> list[str]:
    tree = ast.parse((ROOT / f"{name}.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "__all__":
                    return [elt.value for elt in node.value.elts]
    raise SystemExit(f"no __all__ in {name}")


def sort_key(n: str) -> tuple[int, str]:
    if n.isupper():
        return (0, n.lower())
    if n[0].isupper():
        return (1, n.lower())
    return (2, n.lower())


def main() -> None:
    parts = [DOCSTRING + "\n"]
    emitted: set[str] = set()
    for mod in MODULES:
        # A name re-exported by several modules (e.g. a fields re-export) is
        # imported once - duplicate `from` lines would trip ruff F811.
        names = [n for n in sorted(get_all(mod), key=sort_key) if n not in emitted]
        emitted.update(names)
        if not names:
            continue
        single = f"from solidwriting.model.{mod} import " + ", ".join(names)
        if len(single) <= 100:
            parts.append(single)
        else:
            inner = "\n".join(f"    {n}," for n in names)
            parts.append(f"from solidwriting.model.{mod} import (\n{inner}\n)")

    all_names = list(EXISTING)
    for mod in MODULES:
        for n in get_all(mod):
            if n not in all_names:
                all_names.append(n)

    body = "\n".join(parts)
    body += "\n\n__all__ = [\n"
    body += "".join(f'    "{n}",\n' for n in all_names)
    body += "]\n"
    (ROOT / "__init__.py").write_text(body, encoding="utf-8")
    print(f"written {len(all_names)} exports")


if __name__ == "__main__":
    main()
