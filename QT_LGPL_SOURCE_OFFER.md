# Qt / PySide6 LGPL-3.0 source offer and relink notice

SolidWriting's own code is licensed under Apache-2.0 (`LICENSE`). The desktop
application dynamically links PySide6-Essentials / Qt6 and shiboken6 under
GNU LGPL v3.0 (alternatively GPL v2/v3 or a commercial Qt license from The Qt
Company). SolidWriting does not modify Qt.

Every shipped artifact includes:

- `COPYING` (GNU GPL v3 text), `COPYING.LESSER` (GNU LGPL v3 text),
  `THIRD_PARTY_NOTICES.md` (Qt copyright and license notice), `NOTICE`,
  `LICENSE`, `LICENSE.PYTHON`;
- this notice in the legal staging folder and About > Licenses.

## Relink / replace right

The Qt libraries are shipped as separate dynamic libraries next to the
application. You may replace the bundled Qt/PySide6 libraries with a compatible
version of your own build. The application uses dynamic linking and does not
embed or modify the Qt binaries; no reverse engineering is required to relink.
Platform plugin selection follows standard Qt plugin paths.

## Written source offer

The corresponding source for the exact PySide6/Shiboken6 and Qt version used by
a release, together with the SolidWriting source at the same release tag, is
available from the public repository:

`https://github.com/berkaygediz/SolidWriting`

No private key, account token or unpublished personal path is included in the
offer. Upstream Qt source is available from `https://www.qt.io/` and the
PySide6 source from `https://code.qt.io/cgit/pyside/pyside-setup.git/`.

For any licensing question, use the public issue tracker
(`https://github.com/berkaygediz/SolidWriting/issues`). This is an engineering
compliance note, not legal advice.
