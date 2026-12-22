# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for ID generation."""

from __future__ import annotations

from solidwriting.model.ids import (
    configure_ids,
    create_id_generator,
    current_site_id,
    fresh_id,
)

# ---------------------------------------------------------------------------


def test_mints_sitenamespaced_monotonic_base36_ids() -> None:
    g = create_id_generator("a3f9c1")
    assert g.next() == "a3f9c1-0"
    assert g.next() == "a3f9c1-1"
    assert g.count() == 2


def test_resumes_from_a_starting_counter() -> None:
    g = create_id_generator("zz", 40)
    assert g.next() == "zz-14"  # 40 in base36


def test_two_sites_never_collide() -> None:
    a = create_id_generator("siteA")
    b = create_id_generator("siteB")
    ids: set[str] = set()
    for _ in range(1000):
        ids.add(a.next())
        ids.add(b.next())
    assert len(ids) == 2000


def test_the_default_generator_is_reconfigurable() -> None:
    configure_ids("sess1")
    assert current_site_id() == "sess1"
    assert fresh_id() == "sess1-0"
    assert fresh_id() == "sess1-1"
    configure_ids("sess2", 5)
    assert fresh_id() == "sess2-5"
