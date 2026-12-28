#!/usr/bin/env bash
# macOS .app bundle and external .dmg packager for SolidWriting.
# Minimum macOS 12.0, universal2 (arm64 + x64), six root legal files, VERSION
# and Qt LGPL source offer staged. Info.plist/entitlements are tracked inputs;
# Developer ID signing and notarytool notarization credentials come only from
# the environment at release gate; no certificates, keys or passwords are
# stored in this repository.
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

DIST_DIR="${REPO_ROOT}/dist"
APP_BUNDLE="${DIST_DIR}/SolidWriting.app"
DMG_OUT="${DIST_DIR}/SolidWriting-${VERSION}-macOS-universal.dmg"
PLIST_SRC="${REPO_ROOT}/packaging/desktop/macos/Info.plist"
ENTITLEMENTS="${REPO_ROOT}/packaging/desktop/macos/entitlements.plist"
ICON_PNG="${REPO_ROOT}/branding/icon.png"
ICNS_FALLBACK="${REPO_ROOT}/packaging/desktop/macos/SolidWriting.icns"
ICONSET_DIR="${DIST_DIR}/SolidWriting.iconset"
ICNS_PATH="${DIST_DIR}/SolidWriting.icns"
LEGAL_FILES=(LICENSE NOTICE THIRD_PARTY_NOTICES.md COPYING COPYING.LESSER LICENSE.PYTHON VERSION)
QT_OFFER="${REPO_ROOT}/QT_LGPL_SOURCE_OFFER.md"

for legal in "${LEGAL_FILES[@]}"; do
  if [[ ! -f "${REPO_ROOT}/${legal}" ]]; then
    echo "error: missing legal file ${legal}" >&2
    exit 1
  fi
done
if [[ ! -f "${QT_OFFER}" ]]; then
  echo "error: missing QT_LGPL_SOURCE_OFFER.md" >&2
  exit 1
fi
for metadata in "${PLIST_SRC}" "${ENTITLEMENTS}"; do
  if [[ ! -f "${metadata}" ]]; then
    echo "error: missing macOS metadata file ${metadata}" >&2
    exit 1
  fi
done
if ! command -v pyinstaller >/dev/null 2>&1; then
  echo "error: pyinstaller is required on PATH" >&2
  exit 1
fi

mkdir -p "${DIST_DIR}"
if command -v sips >/dev/null 2>&1 && command -v iconutil >/dev/null 2>&1; then
  rm -rf "${ICONSET_DIR}"
  mkdir -p "${ICONSET_DIR}"
  for sz in 16 32 128 256 512; do
    sips -z "${sz}" "${sz}" "${ICON_PNG}" --out "${ICONSET_DIR}/icon_${sz}x${sz}.png" >/dev/null
    dbl=$((sz * 2))
    sips -z "${dbl}" "${dbl}" "${ICON_PNG}" --out "${ICONSET_DIR}/icon_${sz}x${sz}@2x.png" >/dev/null
  done
  iconutil -c icns "${ICONSET_DIR}" -o "${ICNS_PATH}"
fi
if [[ ! -f "${ICNS_PATH}" && -f "${ICNS_FALLBACK}" ]]; then
  cp "${ICNS_FALLBACK}" "${ICNS_PATH}"
fi
if [[ ! -f "${ICNS_PATH}" ]]; then
  echo "error: SolidWriting.icns is missing; run tools/build_assets.py or build on macOS with iconutil" >&2
  exit 1
fi

cd "${REPO_ROOT}"
export MACOSX_DEPLOYMENT_TARGET="${MACOSX_DEPLOYMENT_TARGET:-12.0}"
PYINSTALLER_ARGS=(
  --noconfirm --clean --windowed --name "SolidWriting"
  --target-arch universal2
  --add-data "solidwriting/assets/fonts:solidwriting/assets/fonts"
  --add-data "solidwriting/assets/icon.png:solidwriting/assets"
  --add-data "branding/icon.png:branding"
  --hidden-import unified_libs.xml --hidden-import unified_libs.xml.nodes
  --hidden-import unified_libs.cfb --hidden-import unified_libs.odttf
  --hidden-import unified_libs.table_formula --hidden-import unified_libs.unicode_text
  --hidden-import unified_libs.math --hidden-import unified_libs.math.mathml
  --hidden-import unified_libs.textprep --hidden-import unified_libs.hyphenation
  --hidden-import unified_libs.msdoc --hidden-import unified_libs.ooxml
  --hidden-import unified_libs.ooxml.wml --hidden-import unified_libs.ooxml.diagrams
  --hidden-import unified_libs.ooxml.chart_writer --hidden-import unified_libs.opc
  --hidden-import unified_libs.ooxml_crypto --hidden-import unified_libs.svg
  --hidden-import unified_libs.metafile
  --hidden-import solidwriting.formats.doc --hidden-import solidwriting.formats.docx
  --hidden-import solidwriting.formats.odt --hidden-import solidwriting.formats.rtf
  --hidden-import solidwriting.formats.markdown --hidden-import solidwriting.formats.html
  --hidden-import solidwriting.formats.pdf --hidden-import solidwriting.formats.builder
  --hidden-import solidwriting.formats.recalc
  --exclude-module pytest --exclude-module mypy --exclude-module ruff
  --exclude-module numpy --exclude-module PySide6.QtWebEngineCore
  --exclude-module PySide6.QtWebEngineWidgets
)
for legal in "${LEGAL_FILES[@]}"; do
  PYINSTALLER_ARGS+=(--add-data "${legal}:.")
done
PYINSTALLER_ARGS+=(--add-data "QT_LGPL_SOURCE_OFFER.md:.")
pyinstaller "${PYINSTALLER_ARGS[@]}" run_solidwriting.py

if [[ ! -d "${APP_BUNDLE}" ]]; then
  echo "error: PyInstaller did not create ${APP_BUNDLE}" >&2
  exit 1
fi

cp "${PLIST_SRC}" "${APP_BUNDLE}/Contents/Info.plist"
if [[ -f "${ICNS_PATH}" ]]; then
  mkdir -p "${APP_BUNDLE}/Contents/Resources"
  cp "${ICNS_PATH}" "${APP_BUNDLE}/Contents/Resources/SolidWriting.icns"
fi
for legal in "${LEGAL_FILES[@]}"; do
  cp "${REPO_ROOT}/${legal}" "${APP_BUNDLE}/Contents/Resources/${legal}"
done
cp "${QT_OFFER}" "${APP_BUNDLE}/Contents/Resources/QT_LGPL_SOURCE_OFFER.md"

# Optional Developer ID signing/notarization: enabled only when all credential
# environment variables are supplied by the release environment.
if [[ -n "${MACOS_SIGN_IDENTITY:-}" ]]; then
  if [[ -z "${MACOS_NOTARY_APPLE_ID:-}" || -z "${MACOS_NOTARY_TEAM_ID:-}" || -z "${MACOS_NOTARY_PASSWORD:-}" ]]; then
    echo "error: MACOS_SIGN_IDENTITY requires MACOS_NOTARY_APPLE_ID, MACOS_NOTARY_TEAM_ID and MACOS_NOTARY_PASSWORD" >&2
    exit 1
  fi
  echo "Signing ${APP_BUNDLE} with hardened runtime..."
  codesign --force --deep --options runtime --timestamp \
    --sign "${MACOS_SIGN_IDENTITY}" \
    --entitlements "${ENTITLEMENTS}" "${APP_BUNDLE}"
  codesign --verify --deep --strict --verbose=2 "${APP_BUNDLE}"
fi

hdiutil create -volname "SolidWriting" -srcfolder "${APP_BUNDLE}" -ov -format UDZO "${DMG_OUT}"

if [[ -n "${MACOS_SIGN_IDENTITY:-}" ]]; then
  echo "Signing ${DMG_OUT} with Developer ID..."
  codesign --force --options runtime --timestamp \
    --sign "${MACOS_SIGN_IDENTITY}" "${DMG_OUT}"
  codesign --verify --verbose=2 "${DMG_OUT}"
  echo "Submitting ${DMG_OUT} for notarization..."
  xcrun notarytool submit "${DMG_OUT}" \
    --apple-id "${MACOS_NOTARY_APPLE_ID}" \
    --team-id "${MACOS_NOTARY_TEAM_ID}" \
    --password "${MACOS_NOTARY_PASSWORD}" \
    --wait
  xcrun stapler staple "${DMG_OUT}"
  xcrun stapler validate "${DMG_OUT}"
  hdiutil verify "${DMG_OUT}"
else
  echo "warning: MACOS_SIGN_IDENTITY is not set; producing unsigned local DMG" \
    "(release gate requires Developer ID + notarization)" >&2
fi
echo "Created ${DMG_OUT}"
