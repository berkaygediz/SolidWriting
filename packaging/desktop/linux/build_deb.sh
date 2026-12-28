#!/usr/bin/env bash
# Build a Debian (.deb) package from dist/SolidWriting/.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
if [[ ! -f "${REPO_ROOT}/VERSION" ]]; then
  echo "error: root VERSION file is missing" >&2
  exit 1
fi
VERSION="$(tr -d '\r\n' < "${REPO_ROOT}/VERSION")"
if [[ -z "${VERSION}" ]]; then
  echo "error: root VERSION file is empty" >&2
  exit 1
fi
SOURCE_DIR="${REPO_ROOT}/dist/SolidWriting"
if [[ ! -d "${SOURCE_DIR}" ]]; then
  echo "error: ${SOURCE_DIR} is missing; build the canonical frozen bundle first" >&2
  exit 1
fi
LEGAL_FILES=(LICENSE NOTICE THIRD_PARTY_NOTICES.md COPYING COPYING.LESSER LICENSE.PYTHON VERSION)
for legal in "${LEGAL_FILES[@]}"; do
  if [[ ! -f "${REPO_ROOT}/${legal}" ]]; then
    echo "error: missing legal file ${legal}" >&2
    exit 1
  fi
done
QT_OFFER="${REPO_ROOT}/QT_LGPL_SOURCE_OFFER.md"
if [[ ! -f "${QT_OFFER}" ]]; then
  echo "error: missing Qt LGPL source offer QT_LGPL_SOURCE_OFFER.md" >&2
  exit 1
fi
if [[ ! -f "${REPO_ROOT}/branding/icon.svg" || ! -f "${REPO_ROOT}/branding/icon.png" ]]; then
  echo "error: missing branding icon assets (icon.svg / RGBA icon.png)" >&2
  exit 1
fi
if command -v python3 >/dev/null 2>&1; then
  python3 - "${REPO_ROOT}/branding/icon.png" <<'PY'
import struct
import sys
from pathlib import Path

data = Path(sys.argv[1]).read_bytes()
if (
    data[:8] != b"\x89PNG\r\n\x1a\n"
    or data[12:16] != b"IHDR"
    or data[24] != 8
    or data[25] != 6
):
    raise SystemExit("error: branding/icon.png must be an 8-bit RGBA PNG")
width, height = struct.unpack(">II", data[16:24])
if (width, height) != (512, 512):
    raise SystemExit("error: branding/icon.png must be 512x512 RGBA")
PY
fi
TTF_COUNT="$(find "${SOURCE_DIR}" -name '*.ttf' -type f | wc -l | tr -d ' ')"
LICENSE_COUNT="$(find "${SOURCE_DIR}" -path '*/fonts/*' -name '*-LICENSE.txt' -type f | wc -l | tr -d ' ')"
if [[ "${TTF_COUNT}" != "42" || "${LICENSE_COUNT}" != "15" ]]; then
  echo "error: frozen bundle font payload must be 42 TTF / 15 licenses (got ${TTF_COUNT}/${LICENSE_COUNT})" >&2
  exit 1
fi

PKG_ROOT="${REPO_ROOT}/dist/solidwriting_${VERSION}_amd64"
rm -rf -- "${PKG_ROOT}"
mkdir -p \
  "${PKG_ROOT}/DEBIAN" \
  "${PKG_ROOT}/opt/solidwriting" \
  "${PKG_ROOT}/usr/local/bin" \
  "${PKG_ROOT}/usr/share/applications" \
  "${PKG_ROOT}/usr/share/icons/hicolor/scalable/apps" \
  "${PKG_ROOT}/usr/share/icons/hicolor/512x512/apps" \
  "${PKG_ROOT}/usr/share/mime/packages" \
  "${PKG_ROOT}/usr/share/metainfo" \
  "${PKG_ROOT}/usr/share/doc/solidwriting"

cp -r "${SOURCE_DIR}/." "${PKG_ROOT}/opt/solidwriting/"
for legal in "${LEGAL_FILES[@]}"; do
  cp "${REPO_ROOT}/${legal}" "${PKG_ROOT}/opt/solidwriting/${legal}"
done
cp "${QT_OFFER}" "${PKG_ROOT}/opt/solidwriting/QT_LGPL_SOURCE_OFFER.md"
ln -sf /opt/solidwriting/SolidWriting "${PKG_ROOT}/usr/local/bin/solidwriting"
cp "${REPO_ROOT}/packaging/desktop/linux/io.github.berkaygediz.solidwriting.desktop" \
  "${PKG_ROOT}/usr/share/applications/"
cp "${REPO_ROOT}/branding/icon.svg" \
  "${PKG_ROOT}/usr/share/icons/hicolor/scalable/apps/io.github.berkaygediz.solidwriting.svg"
cp "${REPO_ROOT}/branding/icon.png" \
  "${PKG_ROOT}/usr/share/icons/hicolor/512x512/apps/io.github.berkaygediz.solidwriting.png"
cp "${REPO_ROOT}/packaging/desktop/linux/solidwriting-mime.xml" "${PKG_ROOT}/usr/share/mime/packages/"
cp "${REPO_ROOT}/packaging/desktop/linux/io.github.berkaygediz.solidwriting.metainfo.xml" \
  "${PKG_ROOT}/usr/share/metainfo/"
for legal in "${LEGAL_FILES[@]}"; do
  cp "${REPO_ROOT}/${legal}" "${PKG_ROOT}/usr/share/doc/solidwriting/${legal}"
done
cp "${QT_OFFER}" "${PKG_ROOT}/usr/share/doc/solidwriting/QT_LGPL_SOURCE_OFFER.md"
cp "${REPO_ROOT}/packaging/desktop/linux/copyright" "${PKG_ROOT}/usr/share/doc/solidwriting/copyright"

cat > "${PKG_ROOT}/DEBIAN/control" << EOF
Package: solidwriting
Version: ${VERSION}
Section: editors
Priority: optional
Architecture: amd64
Maintainer: Berkay Gediz
Depends: libc6 (>= 2.31), libstdc++6, libxcb1, libxcb-cursor0, libgl1, libegl1,
 libfontconfig1, libxkbcommon0, libxkbcommon-x11-0, libdbus-1-3
Description: Desktop and mobile word processor.
 SolidWriting is a desktop and mobile word processor for DOCX, DOC, DOCM,
 ODT/OTT/FODT, RTF, Markdown and HTML files, with PDF export.
EOF

cat > "${PKG_ROOT}/DEBIAN/postinst" << 'EOF'
#!/bin/sh
set -e
if command -v update-mime-database >/dev/null 2>&1; then
  update-mime-database /usr/share/mime >/dev/null 2>&1 || true
fi
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database /usr/share/applications >/dev/null 2>&1 || true
fi
exit 0
EOF

cat > "${PKG_ROOT}/DEBIAN/prerm" << 'EOF'
#!/bin/sh
set -e
exit 0
EOF
chmod 0755 "${PKG_ROOT}/DEBIAN/postinst" "${PKG_ROOT}/DEBIAN/prerm"

dpkg-deb --build "${PKG_ROOT}" "${REPO_ROOT}/dist/solidwriting_${VERSION}_amd64.deb"
(
  cd "${REPO_ROOT}/dist"
  sha256sum "solidwriting_${VERSION}_amd64.deb" > "solidwriting_${VERSION}_amd64.deb.sha256"
)
