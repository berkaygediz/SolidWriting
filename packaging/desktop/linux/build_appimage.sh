#!/usr/bin/env bash
# Build the AppImage from AppImageBuilder.yml; payload validation enforces
# legal files (LICENSE, NOTICE, THIRD_PARTY_NOTICES.md, COPYING,
# COPYING.LESSER, LICENSE.PYTHON, VERSION, QT_LGPL_SOURCE_OFFER.md), RGBA
# icons and the 29 TTF / 11 font license payload.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
exec python3 "${REPO_ROOT}/packaging/desktop/linux/build_appimage.py" "$@"
