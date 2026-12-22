#!/usr/bin/env bash
# Register SolidWriting document MIME types and meshranium:// handler on Linux desktops.
set -euo pipefail

DESKTOP_ID="io.github.berkaygediz.solidwriting.desktop"
MIME_TYPES=(
  application/vnd.openxmlformats-officedocument.wordprocessingml.document
  application/msword
  application/vnd.oasis.opendocument.text
  application/vnd.oasis.opendocument.text-template
  application/vnd.oasis.opendocument.text-flat-xml
  x-scheme-handler/meshranium
)

if ! command -v xdg-mime >/dev/null 2>&1; then
  echo "error: xdg-mime is required to register SolidWriting file types" >&2
  exit 1
fi
for mime in "${MIME_TYPES[@]}"; do
  xdg-mime default "${DESKTOP_ID}" "${mime}"
done

if command -v update-mime-database >/dev/null 2>&1; then
  update-mime-database "${HOME}/.local/share/mime" >/dev/null 2>&1 || true
fi
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "${HOME}/.local/share/applications" >/dev/null 2>&1 || true
fi
