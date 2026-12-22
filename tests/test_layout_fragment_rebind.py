# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Fast fragment rebinding must preserve every other layout field."""

from dataclasses import dataclass, replace

from e2e_helpers import doc_of

import solidwriting.layout.engine as engine_module
from solidwriting.layout.layout_tree import InlineFragment, LineLeader, TabArrow


def test_fragment_rebind_preserves_all_fields() -> None:
    line = engine_module.create_layout_engine()._get_lines(doc_of("hello").blocks[0], 600)[0]
    fragment = replace(
        line.fragments[0], word_spacing_px=1.25, offset_map=(0, 1), level=3,
    )
    changed = engine_module._rebind_fragment(fragment, "target")
    assert changed == replace(fragment, block_id="target")
    rich_line = replace(
        line, empty_offset=2, leaders=(LineLeader(1, 5, "dot", "#fff", 12),),
        tab_arrows=(TabArrow(2, 7),), paragraph_end=True, line_break=True,
    )
    assert engine_module._rebind_line(rich_line, (changed,)) == replace(
        rich_line, fragments=(changed,)
    )


def test_fragment_rebind_falls_back_for_changed_shape(monkeypatch) -> None:
    line = engine_module.create_layout_engine()._get_lines(doc_of("hello").blocks[0], 600)[0]
    fragment = line.fragments[0]
    monkeypatch.setattr(engine_module, "_FAST_REBIND_FIELDS", False)
    assert engine_module._rebind_fragment(fragment, "target") == replace(
        fragment, block_id="target"
    )
    assert engine_module._rebind_line(line, (fragment,)) == replace(line, fragments=(fragment,))

    @dataclass(frozen=True, slots=True)
    class ExtendedFragment(InlineFragment):
        extra: str = "preserved"

    extra = ExtendedFragment(
        fragment.block_id, fragment.start_offset, fragment.end_offset, fragment.text,
        fragment.style, fragment.x, fragment.width,
    )
    monkeypatch.setattr(engine_module, "_FAST_REBIND_FIELDS", True)
    assert engine_module._rebind_fragment(extra, "target") == replace(extra, block_id="target")
