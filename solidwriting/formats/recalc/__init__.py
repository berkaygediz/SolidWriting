# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Field recalculation and table-of-contents page updates."""

from solidwriting.formats.recalc.generate_toc_docx import (
    GenerateTocResult,
    generate_toc_in_docx,
)
from solidwriting.formats.recalc.patch_toc_docx import (
    PatchResult,
    page_by_bookmark,
    patch_toc_from_layout,
    patch_toc_page_numbers,
)
from solidwriting.formats.recalc.recalc_toc import (
    TocEdit,
    TocRecalcResult,
    TocRefreshResult,
    compute_toc_edits,
    compute_toc_edits_with_layout,
    page_of_block_map,
    recalc_toc,
    refresh_toc,
    refresh_toc_entries,
    toc_edits_to_ops,
    toc_entry_candidates,
    toc_refresh_notice,
)
from solidwriting.formats.recalc.zip_sync import unzip_sync, zip_sync

__all__ = [
    "GenerateTocResult",
    "PatchResult",
    "TocEdit",
    "TocRecalcResult",
    "TocRefreshResult",
    "compute_toc_edits",
    "compute_toc_edits_with_layout",
    "generate_toc_in_docx",
    "page_by_bookmark",
    "page_of_block_map",
    "patch_toc_from_layout",
    "patch_toc_page_numbers",
    "recalc_toc",
    "refresh_toc",
    "refresh_toc_entries",
    "toc_edits_to_ops",
    "toc_entry_candidates",
    "toc_refresh_notice",
    "unzip_sync",
    "zip_sync",
]
