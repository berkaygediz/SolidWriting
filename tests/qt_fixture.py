# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Layout fixture loader shared by render and DPR tests."""

from __future__ import annotations

import json
from pathlib import Path

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.layout_tree import LayoutTree
from solidwriting.layout.metrics import set_measure_context
from solidwriting.model.persist_serialize import deserialize_document, from_json

ROOT = Path(__file__).resolve().parent.parent
FIXTURE_DIR = ROOT / "tools" / "fixtures" / "layout"


def load_fixture_tree(fixture: str) -> LayoutTree:
    """Decode a shared layout fixture and lay it out deterministically."""
    set_measure_context(None)
    snapshot = from_json(
        json.loads((FIXTURE_DIR / f"{fixture}.json").read_text(encoding="utf-8"))
    )
    return create_layout_engine().layout(deserialize_document(snapshot))
