#!/usr/bin/env bash
# Build the complete Linux x86_64 package set from the canonical frozen bundle.
# Requires dist/SolidWriting plus Python, dpkg-deb, appimage-builder, rpmbuild,
# snapcraft, flatpak-builder and flatpak on the release runner.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
cd "${REPO_ROOT}"

python3 packaging/desktop/linux/build_tar_gz.py
bash packaging/desktop/linux/build_deb.sh
python3 packaging/desktop/linux/build_appimage.py
python3 packaging/desktop/linux/build_rpm.py
python3 packaging/desktop/linux/build_snap.py
python3 packaging/desktop/linux/build_flatpak.py
