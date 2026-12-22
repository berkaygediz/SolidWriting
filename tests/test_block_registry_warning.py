# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Verify the registry's intentional duplicate-registration warning."""

import pytest

from solidwriting.layout.block_registry import CustomBlockSize, CustomBlockType, register_block_type


def test_block_registry_duplicate_emits_warning() -> None:
    definition = CustomBlockType(
        type="duplicate-warning-regression",
        measure=lambda _data, _ctx: CustomBlockSize(height=10.0),
        paint=lambda _ctx, _box, _data: None,
    )
    dispose_first = register_block_type(definition)
    try:
        with pytest.warns(UserWarning, match="overwriting existing block type"):
            dispose_second = register_block_type(definition)
        dispose_second()
    finally:
        dispose_first()
