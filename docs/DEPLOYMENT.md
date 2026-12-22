# Deployment

SolidWriting uses a single source of version truth in `VERSION` and
`tools/check_version.py`. The technical version is `2.0.0`; derived values are
the tag `v2.0.0`, MSIX version `2.0.0.0`, and Android version code `2000000`.

## Preflight

```bash
uv sync --all-extras
uv run python tools/check_version.py --check
uv run python tools/check_docs.py --check
uv run python -m pytest
```

Packaging also requires `unified-libs` in the sibling directory, the Android SDK
and NDK for Android builds, and the platform packaging tools for desktop
artifacts.

## Windows desktop

- `packaging/desktop/windows/stage_msix.py` stages the application and legal
  files for MSIX packaging.
- `packaging/desktop/windows/build_msix.py` invokes MakeAppx and checks the
  resulting block map.
- `packaging/desktop/windows/solidwriting.spec` builds the PyInstaller bundle.
- `build_release.py` and the Inno Setup script produce installer artifacts.
- Store identity values are supplied only through environment variables at
  release time; no private identity is committed.

## Linux and macOS

- `packaging/desktop/linux/build_deb.sh`, `AppImageBuilder.yml`, and the Flatpak
  manifest stage the application, desktop entry, icons, and Qt source offer.
- `packaging/desktop/macos/build_macos_dmg.sh` stages the app bundle and legal
  files for a DMG image.

## Android

`packaging/android/build_windows_android.ps1` drives the native builder in
`packaging/android/windows_native/build_windows_native_apk.py`. The build
requires the Android SDK, NDK, a prepared PySide6 Android wheel cache, and the
native PDF module directory when PDF export is required. The application ID is
`io.github.berkaygediz.solidwriting`.

## Release checklist

1. Update `VERSION` and derived metadata when the version changes.
2. Run all quality gates and the packaging tests.
3. Build desktop and Android artifacts from a clean working tree.
4. Verify package manifests with `tools/verify_package_manifest.py`.
5. Publish only after reviewing the generated artifacts and legal notices.
