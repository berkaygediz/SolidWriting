# Deployment

SolidWriting keeps a single source of version truth in `VERSION`, checked by
`tools/check_version.py`. The technical version is `2.1.0`; derived values are
the tag `v2.1.0`, MSIX version `2.1.0.0`, and Android version code `2010000`.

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
- Store identity values come only from environment variables at release time;
  no private identity is committed.

## Linux and macOS

- `packaging/desktop/linux/build_deb.sh`, `AppImageBuilder.yml`, and the Flatpak
  manifest stage the application, desktop entry, icons, and Qt source offer.
- `packaging/desktop/macos/build_macos_dmg.sh` stages the app bundle and legal
  files for a DMG image.

## Android

`packaging/android/build_windows_android.ps1` drives the native builder in
`packaging/android/windows_native/build_windows_native_apk.py`. The build
requires the Android SDK, NDK, a prepared PySide6 Android wheel cache, and, for
PDF export, the native PDF module directory. The application ID is
`io.github.berkaygediz.solidwriting`.

## GitHub Actions release settings

The release workflow runs on `v*.*.*` tag pushes and on manual dispatch with a
`tag` input. Configure optional release jobs in
`Settings > Secrets and variables > Actions`.

### Variables

- `ENABLE_LINUX_RELEASE`: set to `true` to run the Linux package job.
- `ENABLE_MACOS_RELEASE`: set to `true` to run the macOS DMG job.
- `ENABLE_ANDROID_RELEASE`: set to `true` to run the signed Android AAB job.
- `REQUIRE_SIGNED_TAG`: set to `true` only when the release tag is GPG-signed.
  Leave it unset or `false` for unsigned annotated tags such as `v2.1.0`.

### Secrets

- Android signing: `ANDROID_KEYSTORE_BASE64`,
  `SOLIDWRITING_ANDROID_KEYSTORE_PASSWORD`, `SOLIDWRITING_ANDROID_KEY_ALIAS`,
  and `SOLIDWRITING_ANDROID_KEY_PASSWORD`.
- Microsoft Store identity: `SOLIDWRITING_STORE_IDENTITY_NAME`,
  `SOLIDWRITING_STORE_PUBLISHER`,
  `SOLIDWRITING_STORE_PUBLISHER_DISPLAY_NAME`, `SOLIDWRITING_STORE_PFN`, and
  `SOLIDWRITING_STORE_ID`. When all five are absent, the Windows job skips the
  unsigned MSIX and still builds the portable ZIP and Inno Setup installer.
  Partial identity values fail with a clear error.
- macOS signing and notarization: `MACOS_SIGN_IDENTITY`,
  `MACOS_NOTARY_APPLE_ID`, `MACOS_NOTARY_TEAM_ID`, and
  `MACOS_NOTARY_PASSWORD`.
- Cloudflare Pages deployment: `CLOUDFLARE_API_TOKEN` and
  `CLOUDFLARE_ACCOUNT_ID`.
- Microsoft Store submission: `MSSTORE_TENANT_ID`, `MSSTORE_CLIENT_ID`, and
  `MSSTORE_CLIENT_SECRET`.

The `release`, `cloudflare-production`, and `microsoft-store` environments can
require manual approval before artifacts are published or uploaded.

To rerun the release for an existing tag, open `Actions > Release > Run
workflow`, select `main`, and enter `v2.1.0` as the `tag` input. Pushing a new
tag also starts the workflow.

## Release checklist

1. Update `VERSION` and derived metadata when the version changes.
2. Run all quality gates and the packaging tests.
3. Build desktop and Android artifacts from a clean working tree.
4. Verify package manifests with `tools/verify_package_manifest.py`.
5. Publish only after reviewing the generated artifacts and legal notices.
