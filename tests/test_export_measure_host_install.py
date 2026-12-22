# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for installing the export measurement host."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from solidwriting.formats import export_measure_host
from solidwriting.formats.pdf.measure_context import PdfMeasureContext
from solidwriting.layout import metrics
from solidwriting.layout.metrics import measure_context_is_deterministic


@pytest.fixture()
def fresh_install(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Reset the install flag and the measure context around one test."""
    monkeypatch.setattr(export_measure_host, "_installed", False)
    previous = metrics.swap_measure_context(None)
    try:
        yield
    finally:
        metrics.swap_measure_context(previous)


def test_a_fresh_install_pins_the_deterministic_context(fresh_install: None) -> None:
    """A fresh install selects the deterministic context for export."""
    export_measure_host.install_measure_host()

    assert measure_context_is_deterministic() is True
    assert export_measure_host.measure_host_installed() is True


def test_install_preserves_an_already_injected_context(fresh_install: None) -> None:
    """An injected host context survives the install and later calls."""
    ctx = PdfMeasureContext()
    metrics.set_measure_context(ctx)

    export_measure_host.install_measure_host()
    export_measure_host.install_measure_host()

    assert metrics.current_measure_context() is ctx
    assert export_measure_host.measure_host_installed() is True
