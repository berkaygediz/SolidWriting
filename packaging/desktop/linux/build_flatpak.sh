#!/usr/bin/env bash
# Build the Flatpak bundle from io.github.berkaygediz.solidwriting.yml;
# manifest validation enforces legal files (LICENSE, NOTICE,
# THIRD_PARTY_NOTICES.md, COPYING, COPYING.LESSER, LICENSE.PYTHON, VERSION,
# QT_LGPL_SOURCE_OFFER.md), RGBA icons and bundled fonts/licenses.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
exec python3 "${REPO_ROOT}/packaging/desktop/linux/build_flatpak.py" "$@"
