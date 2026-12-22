# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Install the text measurement host used during PDF export."""

from __future__ import annotations

from solidwriting.layout import metrics as _metrics
from solidwriting.layout.metrics import set_measure_context

__all__ = ["install_measure_host", "measure_host_installed"]

_installed = False


def measure_host_installed() -> bool:
    """True once :func:`install_measure_host` has run."""
    return _installed


def install_measure_host() -> None:
    global _installed
    if _installed:
        return
    # First install only: pin the deterministic context the layout suites
    # expect. ``None`` = "no host context", which resolves to
    # solidwriting.layout.metrics._DEFAULT_CTX. An already-installed host
    # context (``_injected_ctx is not None``) is left in place.
    if _metrics._injected_ctx is None:
        set_measure_context(None)
    _installed = True
