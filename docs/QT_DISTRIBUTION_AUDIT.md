# Qt Distribution Audit

SolidWriting links dynamically to PySide6-Essentials, Qt 6 libraries, and
shiboken6. Those components are distributed under the GNU Lesser General Public
License version 3.

## Compliance points

- Dynamic linking keeps Qt replaceable by the user.
- The application ships the license texts required by the third-party notices.
- The Qt LGPL source offer and relink notice is included as
  [QT_LGPL_SOURCE_OFFER.md](../QT_LGPL_SOURCE_OFFER.md) and staged by every
  desktop packaging script.
- Source download and relink information is available from the public project
  page at https://github.com/berkaygediz/SolidWriting.
- Android packaging includes the same legal files under the application assets.

## Verification

Packaging tests inspect the Linux, Windows, macOS, MSIX, and Android staging
scripts for the legal files and the source offer. Run the packaging tests after
changing any staging script or manifest. This audit is an engineering compliance
note, not legal advice.
