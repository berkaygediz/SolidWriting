# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Migrated 2026-11-18 into ``tests/test_docx_settings_verbatim.py``.

The narrow ``retained_settings`` API this file pinned was replaced by
``Document.settings_extra_xml`` (catalog-driven verbatim capture, see
``docs/SETTINGS_VERBATIM_DESIGN_2026-11-18.md``). Its assertions and fixtures
live on in ``test_docx_settings_verbatim.py``; this module is left as a pointer
because removing files is outside this change's tooling.
"""
