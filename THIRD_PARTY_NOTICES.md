# Third-Party Notices

This file lists third-party components that SolidWriting depends on or
bundles, together with their licenses. It is part of the project's
provenance documentation; see the project license and notice files for how each component
is incorporated and what its distribution implications are.

Nothing in this file grants rights beyond those granted by each component's
own license. SolidWriting's own license is in `LICENSE`.

Installed by extras:
- `gui` (PySide6 desktop shell): `PySide6-Essentials>=6.12.1` and `fontTools>=4.69.1`.
- `pdf` (PDF export stack): `reportlab>=5.1.3`, `Pillow>=13.0.0`
  (pulled in by reportlab), `fontTools>=4.69.1`, `uharfbuzz>=0.57.0`, and
  `charset-normalizer>=3.5.3` (pulled in by reportlab).
- Core package: `unified-libs[all]>=2.1.1`, a standard-library-only runtime
  dependency maintained in the sibling `unified-libs` repository.
- Windows setup installer: NSIS (zlib/libpng license, no commercial restrictions).
- Native Windows artifacts additionally include Python's runtime components, OpenSSL,
  `libffi`, and Microsoft VC++/UCRT forwarders that are linked into the selected
  interpreter and PySide6 build. The notices below cover those components.

## 1. Unicode Character Database (UCD)

SolidWriting derives or computes text-processing tables from the Unicode
Character Database (Unicode 17.0.0, see `UNICODE_VERSION` in `python -c
"from unified_libs.unicode_text._segdata import UNICODE_VERSION; print(UNICODE_VERSION)"`
and `../unified-libs/tools/unicode_text/gen_segdata.py`), used for segmentation and bidi/line-break analysis.
The tables are generated and/or verified by the tools documented in `tools/`.

Copyright (c) 1991-2026 Unicode, Inc. The Unicode Character Database is used under the following license, reproduced verbatim:

---

UNICODE LICENSE V3

COPYRIGHT AND PERMISSION NOTICE

Copyright © 1991-2026 Unicode, Inc.

NOTICE TO USER: Carefully read the following legal agreement. BY
DOWNLOADING, INSTALLING, COPYING OR OTHERWISE USING DATA FILES, AND/OR
SOFTWARE, YOU UNEQUIVOCALLY ACCEPT, AND AGREE TO BE BOUND BY, ALL OF THE
TERMS AND CONDITIONS OF THIS AGREEMENT. IF YOU DO NOT AGREE, DO NOT
DOWNLOAD, INSTALL, COPY, DISTRIBUTE OR USE THE DATA FILES OR SOFTWARE.

Permission is hereby granted, free of charge, to any person obtaining a
copy of data files and any associated documentation (the "Data Files") or
software and any associated documentation (the "Software") to deal in the
Data Files or Software without restriction, including without limitation
the rights to use, copy, modify, merge, publish, distribute, and/or sell
copies of the Data Files or Software, and to permit persons to whom the
Data Files or Software are furnished to do so, provided that either (a)
this copyright and permission notice appear with all copies of the Data
Files or Software, or (b) this copyright and permission notice appear in
associated Documentation.

THE DATA FILES AND SOFTWARE ARE PROVIDED "AS IS", WITHOUT WARRANTY OF ANY
KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT OF
THIRD PARTY RIGHTS.

IN NO EVENT SHALL THE COPYRIGHT HOLDER OR HOLDERS INCLUDED IN THIS NOTICE
BE LIABLE FOR ANY CLAIM, OR ANY SPECIAL INDIRECT OR CONSEQUENTIAL DAMAGES,
OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS,
WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION,
ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THE DATA
FILES OR SOFTWARE.

Except as contained in this notice, the name of a copyright holder shall
not be used in advertising or otherwise to promote the sale, use or other
dealings in these Data Files or Software without prior written
authorization of the copyright holder.

---

## 2. Bundled fonts (SIL Open Font License v1.1)

SolidWriting ships the following font families in
`solidwriting/assets/fonts/`. Each font ships alongside an
`*-LICENSE.txt` file containing the full license text. The SIL Open Font
License v1.1 text is reproduced here in full, followed by the per-family
copyright notices and reserved font names.

---
SIL OPEN FONT LICENSE Version 1.1 - 26 February 2007

PREAMBLE
The goals of the Open Font License (OFL) are to stimulate worldwide
development of collaborative font projects, to support the font creation
efforts of academic and linguistic communities, and to provide a free and
open framework in which fonts may be shared and improved in partnership
with others.

The OFL allows the licensed fonts to be used, studied, modified and
redistributed freely as long as they are not sold by themselves. The
fonts, including any derivative works, can be bundled, embedded,
redistributed and/or sold with any software provided that any reserved
names are not used by derivative works. The fonts and derivatives,
however, cannot be released under any other type of license. The
requirement for fonts to remain under this license does not apply
to any document created using the fonts or their derivatives.

DEFINITIONS
"Font Software" refers to the set of files released by the Copyright
Holder(s) under this license and clearly marked as such. This may
include source files, build scripts and documentation.

"Reserved Font Name" refers to any names specified as such after the
copyright statement(s).

"Original Version" refers to the collection of Font Software components as
distributed by the Copyright Holder(s).

"Modified Version" refers to any derivative made by adding to, deleting,
or substituting -- in part or in whole -- any of the components of the
Original Version, by changing formats or by porting the Font Software to a
new environment.

"Author" refers to any designer, engineer, programmer, technical
writer or other person who contributed to the Font Software.

PERMISSION & CONDITIONS
Permission is hereby granted, free of charge, to any person obtaining
a copy of the Font Software, to use, study, copy, merge, embed, modify,
redistribute, and sell modified and unmodified copies of the Font
Software, subject to the following conditions:

1) Neither the Font Software nor any of its individual components,
in Original or Modified Versions, may be sold by itself.

2) Original or Modified Versions of the Font Software may be bundled,
redistributed and/or sold with any software, provided that each copy
contains the above copyright notice and this license. These can be
included either as stand-alone text files, human-readable headers or
in the appropriate machine-readable metadata fields within text or
binary files as long as those fields can be easily viewed by the user.

3) No Modified Version of the Font Software may use the Reserved Font
Name(s) unless explicit written permission is granted by the corresponding
Copyright Holder. This restriction only applies to the primary font name as
presented to the users.

4) The name(s) of the Copyright Holder(s) or the Author(s) of the Font
Software shall not be used to promote, endorse or advertise any
Modified Version, except to acknowledge the contribution(s) of the
Copyright Holder(s) and the Author(s) or with their explicit written
permission.

5) The Font Software, modified or unmodified, in part or in whole,
must be distributed entirely under this license, and must not be
distributed under any other license. The requirement for fonts to
remain under this license does not apply to any document created
using the Font Software.

TERMINATION
This license becomes null and void if any of the above conditions are
not met.

DISCLAIMER
THE FONT SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO ANY WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT
OF COPYRIGHT, PATENT, TRADEMARK, OR OTHER RIGHT. IN NO EVENT SHALL THE
COPYRIGHT HOLDER BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY,
INCLUDING ANY GENERAL, SPECIAL, INDIRECT, INCIDENTAL, OR CONSEQUENTIAL
DAMAGES, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
FROM, OUT OF THE USE OR INABILITY TO USE THE FONT SOFTWARE OR FROM
OTHER DEALINGS IN THE FONT SOFTWARE.

---

Bundled OFL fonts and their license file paths:

| Family | Files (`solidwriting/assets/fonts/`) | License file | Copyright (from shipped `*-LICENSE.txt`) | Reserved Font Name |
|---|---|---|---|---|
| Arimo | `Arimo-Regular.ttf`, `Arimo-Bold.ttf`, `Arimo-Italic.ttf`, `Arimo-BoldItalic.ttf` | `Arimo-LICENSE.txt` | Copyright 2026 The Arimo Project Authors (https://github.com/googlefonts/arimo) | - |
| Tinos | `Tinos-Regular.ttf`, `Tinos-Bold.ttf`, `Tinos-Italic.ttf`, `Tinos-BoldItalic.ttf` | `Tinos-LICENSE.txt` | Copyright 2026 The Tinos Project Authors (https://github.com/googlefonts/tinos) | - |
| Cousine | `Cousine-Regular.ttf`, `Cousine-Bold.ttf`, `Cousine-Italic.ttf`, `Cousine-BoldItalic.ttf` | `Cousine-LICENSE.txt` | Copyright 2026 The Cousine Project Authors (https://github.com/googlefonts/cousine) | - |
| Carlito | `Carlito-Regular.ttf`, `Carlito-Bold.ttf`, `Carlito-Italic.ttf`, `Carlito-BoldItalic.ttf` | `Carlito-LICENSE.txt` | Copyright 2013 The Carlito Project Authors (https://github.com/googlefonts/carlito) | `Carlito` |
| Caladea | `Caladea-Regular.ttf`, `Caladea-Bold.ttf`, `Caladea-Italic.ttf`, `Caladea-BoldItalic.ttf` | `Caladea-LICENSE.txt` | Copyright 2012 The Caladea Project Authors (https://github.com/huertatipografica/Caladea) | - |
| Gelasio | `Gelasio-Regular.ttf`, `Gelasio-Bold.ttf`, `Gelasio-Italic.ttf`, `Gelasio-BoldItalic.ttf` | `Gelasio-LICENSE.txt` | Copyright 2022 The Gelasio Project Authors (https://github.com/SorkinType/Gelasio) | - |
| Noto Sans Arabic | `NotoSansArabic-Regular.ttf` | `NotoSansArabic-LICENSE.txt` | Copyright 2022 The Noto Project Authors (https://github.com/notofonts/arabic) | - |
| Noto Sans Hebrew | `NotoSansHebrew-Regular.ttf` | `NotoSansHebrew-LICENSE.txt` | Copyright 2022 The Noto Project Authors (https://github.com/notofonts/hebrew) | - |
| Noto Sans SC | `NotoSansSC-Regular.ttf` | `NotoSansSC-LICENSE.txt` | Copyright 2014-2021 Adobe (http://www.adobe.com/) | `Source` |
| Noto Sans KR (instanced static derivative, see note below) | `NotoSansKR-Regular.ttf` | `NotoSansKR-LICENSE.txt` | Copyright 2014-2021 Adobe (http://www.adobe.com/) | `Source` |
| STIX Two Math | `StixTwoMath-Regular.ttf` | `StixTwoMath-LICENSE.txt` | Copyright 2001-2021 The STIX Fonts Project Authors (https://github.com/stipub/stixfonts). STIX Fonts™ is a trademark of The Institute of Electrical and Electronics Engineers, Inc. | `TM Math` |
| Source Serif 4 | `SourceSerif4-Regular.ttf`, `SourceSerif4-Bold.ttf`, `SourceSerif4-Italic.ttf`, `SourceSerif4-BoldItalic.ttf` | `SourceSerif4-LICENSE.txt` | Copyright 2014-2024 Adobe (http://www.adobe.com/), with Reserved Font Name `Source`. | `Source` |
| Inter | `Inter-Regular.ttf`, `Inter-Bold.ttf`, `Inter-Italic.ttf`, `Inter-BoldItalic.ttf` | `Inter-LICENSE.txt` | Copyright 2016 The Inter Project Authors (https://github.com/rsms/inter) | - |
| Noto Sans Symbols 2 | `NotoSansSymbols2-Regular.ttf` | `NotoSansSymbols2-LICENSE.txt` | Copyright 2010, 2012-2020 Google Inc. / Google LLC (https://github.com/notofonts/symbols) | - |
| DejaVu Sans (Bitstream Vera / Public Domain) | `DejaVuSans-Regular.ttf`, `DejaVuSans-Bold.ttf`, `DejaVuSans-Italic.ttf`, `DejaVuSans-BoldItalic.ttf` | `DejaVuSans-LICENSE.txt` | Copyright (c) 2003 by Bitstream, Inc. All Rights Reserved. DejaVu changes are in public domain. | `Bitstream`, `Vera` |

Where a reserved name applies, SolidWriting does not use it for any modified
or renamed derivative.

Noto Sans KR specifics: `NotoSansKR-Regular.ttf` is a static Regular instance
of the upstream variable font `NotoSansKR[wght].ttf` (v2.004) as distributed by
google/fonts (itself a repackaged build of notofonts/noto-cjk `Sans2.004`,
commit `523d033d`), generated with fontTools `instancer` - a permitted OFL
modification. The derivation is byte-reproducible from that upstream file; the
family name does not use the Reserved Font Name `Source`. See `the project license and notice files`.

### Additional SIL OFL 1.1 font license records

The following font families are recorded here for license and provenance
completeness. They are not bundled in the current 2.1.0
repository payload (`solidwriting/assets/fonts/` contains only the
families listed in the table above). The full SIL Open Font License v1.1 text
reproduced at the start of this section applies to each record.

| Family | Copyright (from upstream OFL license) | Reserved Font Name | Status |
|---|---|---|---|
| Source Sans 3 | Copyright 2010-2024 Adobe (http://www.adobe.com/), with Reserved Font Name `Source`. Source is a trademark of Adobe in the United States and/or other countries. | `Source` | License record only; not bundled |
| JetBrains Mono | Copyright 2020 The JetBrains Mono Project Authors (https://github.com/JetBrains/JetBrainsMono) | - | License record only; not bundled |

Where a reserved name applies, SolidWriting does not use it for any modified
or renamed derivative.

## 3. Qt / PySide6 (GUI dependency, LGPL-3.0)

SolidWriting's `gui` extra resolves `PySide6-Essentials>=6.12.1` (locked to 6.12.0 in `uv.lock`).
PySide6, PySide6-Essentials, and shiboken6 are available under the GNU
Lesser General Public License v3.0 (or, alternatively, the GPL v2/v3 or a
commercial license from The Qt Company).

Copyright (C) 2026 The Qt Company Ltd. and other Qt contributors.

SolidWriting carries the complete GNU GPL v3 (`COPYING`) and GNU LGPL v3
(`COPYING.LESSER`) texts in this distribution. SolidWriting uses Qt with
dynamic linking; it does not modify Qt. Under the LGPL you must be able to
relink the application against a compatible version of the Qt libraries,
which dynamic linking satisfies. The LGPL incorporates the GPL v3 terms for
its conditions. For questions or for applications where LGPL terms do
not fit, contact The Qt Company: https://www.qt.io/licensing .

SolidWriting does not use QtWebEngine. The `gui` extra resolves
`PySide6-Essentials`, which does not include WebEngine.

Native Windows audits of release candidates enumerate the exact Qt modules,
libraries and plugins included in the artifact. The current Qt6 basis comprises
Qt6Core, Qt6Gui, Qt6Widgets, Qt6Network and Qt6Svg; QtNetwork is bundled by
the selected PySide6-Essentials/Python runtime layout and is not a public
network feature of SolidWriting. The artifacts also include PySide6/Shiboken6
extensions and Qt platform, image-format, icon-engine, style, TLS and (where
configured) platform-input-context plugins. Each release candidate must carry
its artifact file manifest and notices corresponding to what it actually ships;
no artifact is release-ready until that has been verified.

## 4. Optional PDF-extra dependencies

Installed only with the `pdf` extra (`pip install solidwriting[pdf]`); they
are not required to import the package or to export DOCX.

- **reportlab 5.1.0** - BSD-style license, copyright (c) 2000-2025 ReportLab
  Inc. "This software is distributed under a BSD license; see the license
  file for details." Upstream: https://www.reportlab.com/software/ .
- **fontTools 4.68.0** - MIT license, copyright (c) Just van Rossum and
  contributors. https://github.com/fonttools/fonttools .
- **Pillow 13.0.0** (pulled in by reportlab) - MIT-CMU license, copyright (c)
  Alex Clark and contributors and the Pillow contributors.
  https://github.com/python-pillow/Pillow .
- **charset-normalizer 3.5.3** (pulled in by reportlab) - MIT license,
  copyright (c) 2020-2026 Ahmed R. TAHRI and contributors.
  https://github.com/jawah/charset_normalizer .
- **uharfbuzz 0.57.0** - Apache License, Version 2.0, copyright UHARFBuzz contributors.
  https://github.com/trufont/uharfbuzz . It packages HarfBuzz for text shaping.
- **HarfBuzz** (bundled in uharfbuzz) - the HarfBuzz "Old MIT" license, copyright:
  2010-2022 Google, Inc.; 2015-2020 Ebrahim Byagowi; 2019,2020 Facebook, Inc.; 2012,2015
  Mozilla Foundation; 2011 Codethink Limited; 2008,2010 Nokia Corporation and/or its
  subsidiary(-ies); 2009 Keith Stribley; 2011 Martin Hosken and SIL International; 2007
  Chris Wilson; 2005,2006,2020,2021,2022,2023 Behdad Esfahbod; 2004,2007,2008,2009,2010,
  2013,2021,2022,2023 Red Hat, Inc.; 1998-2005 David Turner and Werner Lemberg; 2016 Igalia
  S.L.; 2022 Matthias Clasen; 2018,2021 Khaled Hosny; 2018,2019,2020 Adobe, Inc.; 2013-2015
  Alexei Podtelezhnikov. https://github.com/harfbuzz/harfbuzz .

HarfBuzz "Old MIT" permission text:

Permission is hereby granted, without written agreement and without license or royalty
fees, to use, copy, modify, and distribute this software and its documentation for any
purpose, provided that the above copyright notice and the following two paragraphs appear in
all copies of this software.

IN NO EVENT SHALL THE COPYRIGHT HOLDER BE LIABLE TO ANY PARTY FOR DIRECT, INDIRECT,
SPECIAL, INCIDENTAL, OR CONSEQUENTIAL DAMAGES ARISING OUT OF THE USE OF THIS SOFTWARE AND
ITS DOCUMENTATION, EVEN IF THE COPYRIGHT HOLDER HAS BEEN ADVISED OF THE POSSIBILITY OF
SUCH DAMAGE.

THE COPYRIGHT HOLDER SPECIFICALLY DISCLAIMS ANY WARRANTIES, INCLUDING, BUT NOT LIMITED TO,
THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE. THE
SOFTWARE PROVIDED HEREUNDER IS ON AN "AS IS" BASIS, AND THE COPYRIGHT HOLDER HAS NO
OBLIGATION TO PROVIDE MAINTENANCE, SUPPORT, UPDATES, ENHANCEMENTS, OR MODIFICATIONS.

### 4.1 ReportLab embedded Bitstream Vera fonts

ReportLab 5.1.0 embeds the Bitstream Vera font files `Vera.ttf`, `VeraBd.ttf`,
`VeraIt.ttf`, and `VeraBI.ttf` under `reportlab/fonts/`. These files are
distributed with the optional `pdf` extra and are not part of SolidWriting's
own OFL font directory. The following complete license and notice text applies:

```text
Bitstream Vera Fonts Copyright

The fonts have a generous copyright, allowing derivative works (as
long as "Bitstream" or "Vera" are not in the names), and full
redistribution (so long as they are not *sold* by themselves). They
can be be bundled, redistributed and sold with any software.

The fonts are distributed under the following copyright:

Copyright
=========

Copyright (c) 2003 by Bitstream, Inc. All Rights Reserved. Bitstream
Vera is a trademark of Bitstream, Inc.

Permission is hereby granted, free of charge, to any person obtaining
a copy of the fonts accompanying this license ("Fonts") and associated
documentation files (the "Font Software"), to reproduce and distribute
the Font Software, including without limitation the rights to use,
copy, merge, publish, distribute, and/or sell copies of the Font
Software, and to permit persons to whom the Font Software is furnished
to do so, subject to the following conditions:

The above copyright and trademark notices and this permission notice
shall be included in all copies of one or more of the Font Software
typefaces.

The Font Software may be modified, altered, or added to, and in
particular the designs of glyphs or characters in the Fonts may be
modified and additional glyphs or characters may be added to the
Fonts, only if the fonts are renamed to names not containing either
the words "Bitstream" or the word "Vera".

This License becomes null and void to the extent applicable to Fonts
or Font Software that has been modified and is distributed under the
"Bitstream Vera" names.

The Font Software may be sold as part of a larger software package but
no copy of one or more of the Font Software typefaces may be sold by
itself.

THE FONT SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO ANY WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT
OF COPYRIGHT, PATENT, TRADEMARK, OR OTHER RIGHT. IN NO EVENT SHALL
BITSTREAM OR THE GNOME FOUNDATION BE LIABLE FOR ANY CLAIM, DAMAGES OR
OTHER LIABILITY, INCLUDING ANY GENERAL, SPECIAL, INDIRECT, INCIDENTAL,
OR CONSEQUENTIAL DAMAGES, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF THE USE OR INABILITY TO USE THE FONT
SOFTWARE OR FROM OTHER DEALINGS IN THE FONT SOFTWARE.

Except as contained in this notice, the names of Gnome, the Gnome
Foundation, and Bitstream Inc., shall not be used in advertising or
otherwise to promote the sale, use or other dealings in this Font
Software without prior written authorization from the Gnome Foundation
or Bitstream Inc., respectively. For further information, contact:
fonts at gnome dot org.
```

The upstream `reportlab/fonts/bitstream-vera-license.txt` also carries the
Bitstream Vera copyright FAQ; the complete upstream file is retained in the
installed `reportlab` dependency.

### 4.2 ReportLab embedded DarkGarden font

ReportLab 5.1.0 embeds the DarkGardenMK Type 1 font components
`DarkGardenMK.afm`, `DarkGardenMK.pfb`, and the source file `DarkGarden.sfd`
under `reportlab/fonts/` (with its accompanying `DarkGarden-readme.txt`,
`DarkGarden-copying.txt`, and `DarkGarden-copying-gpl.txt` records). These
files are distributed with the optional `pdf` extra and are separate from
SolidWriting's OFL font directory. DarkGarden is licensed under GNU GPL v2 or
later with the following special font-embedding exception:

```text
Copyright (C) 1999, 2000, 2004 Michal Kosmulski
<mkosmul@users.sourceforge.net>

This font is free software; you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation; either version 2 of the License, or
(at your option) any later version.

This font is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with this font; if not, write to the Free Software
Foundation, Inc., 675 Mass Ave, Cambridge, MA 02139, USA.

As a special exception, if you create a document which uses
this font, and embed this font or unaltered portions of this font into
the document, this font does not by itself cause the resulting
document to be covered by the GNU General Public License.  This
exception does not however invalidate any other reasons why the
document might be covered by the GNU General Public License.  If you
modify this font, you may extend this exception to your version of the
font, but you are not obligated to do so. If you do not wish to do so,
delete this exception statement from your version.
```

The GNU General Public License v2 text is present in the installed ReportLab
package as `reportlab/fonts/DarkGarden-copying-gpl.txt`; this distribution
also carries the GNU GPL v3 text as `COPYING`, which satisfies the
"version 2 or any later version" grant. The DarkGarden embedding exception
means documents embedding unaltered portions of the font are not themselves
covered by the GPL solely because of that embedding.

## 5. Python runtime and native components in artifacts

Native Windows builds bundle the selected CPython runtime, its extension modules,
and selected native dependencies used by that runtime or by PySide6. These files
are third-party components, even when they are present as PE binaries rather
than as Python wheels.

### 5.1 CPython / Python Software Foundation

- **Python 3.14.6** (platform-resolved and locked in `uv.lock`/build environment)
  - Python Software Foundation License Version 2, incorporated upstream components
  remain under their respective licenses in `LICENSE.PYTHON`.
- Copyright 2001-2026 Python Software Foundation and the individual contributors;
  Python is distributed under the Python Software Foundation License; see LICENSE.PYTHON.
- Source: https://github.com/python/cpython and https://www.python.org/ .
- `LICENSE.PYTHON` ships in the distribution and this notice.

### 5.2 OpenSSL

- **OpenSSL 3.5.7** (Windows Python runtime OpenSSL libraries observed in the
  audited artifacts) - Apache-2.0, copyright The OpenSSL Project Authors and
  contributors.
- Source: https://github.com/openssl/openssl and https://www.openssl.org/ .
- The Apache-2.0 text in `LICENSE` applies for the license terms; OpenSSL notices
  and upstream copyright statements credit The OpenSSL Project.

### 5.3 libffi

- **libffi 8** (Windows runtime library used by `_ctypes`) - MIT license,
  copyright 1998-2025 The libffi contributors.
- Source: https://github.com/libffi/libffi .

### 5.4 Microsoft VC++ and Universal CRT

- **Microsoft Visual C++ runtime libraries**, Microsoft VC++ redistributable
  components, Universal C Runtime, and associated `api-ms-win-*` / `api-ms-win-crt-*`
  Windows forwarder DLLs included in native Windows artifacts - Microsoft
  Redistributable terms, copyright Microsoft Corporation and the Windows
  specification contributors.
- SolidWriting does not modify these components. Native artifacts report their
  target Windows version, and Windows 10/11 compatibility must be verified on a
  clean target machine before public release.
- Microsoft's redistribution terms are available from
  https://www.microsoft.com/open .

## 6. Moby Hyphenator II (public domain)

`../unified-libs/src/unified_libs/hyphenation/hyph_data.py` is generated by
`../unified-libs/tools/hyphenation/gen_hyphdata.py` from Grady Ward's Moby Hyphenator II word list, which the
author released into the public domain and which Project Gutenberg distributes as
e-text 3204. The generator turns the file's syllable-boundary marker into numeric
break offsets and compresses the result; no copyright notice or attribution is
required, and this section records the source for provenance only.

## 7. No third-party source attribution for application code

SolidWriting's application code is not an excerpt of any other project's
source. Documents and examples shipped for testing are either owned synthetic
fixtures or, where present, private local corpora that are not part of the
distribution; no third-party document is included in public releases.

## 8. Bootstrap Icons (MIT license record)

Bootstrap Icons is not bundled in the current 2.1.0 repository payload;
SolidWriting's own icons are original inline SVG assets in
`solidwriting/ui/icons.py` and `branding/icon.svg`. The following MIT notice is
recorded here (decision A12b) so the terms accompany any use of Bootstrap Icons
in SolidWriting or shared Meshranium Connect assets.

Copyright (c) 2019-2024 The Bootstrap Authors

Upstream: https://github.com/twbs/icons

MIT License

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

## 9. PyJNIus (MIT license, Android builds)

Android builds bundle PyJNIus 1.9.0 (`jnius` Python package and its
`cp314-cp314-android_24_arm64_v8a` / `x86_64` native extensions) as the JNI
bridge for Android Keystore-backed recovery encryption. PyJNIus is distributed
under the MIT License:

Copyright (c) 2010-2023 Kivy Team and other contributors

Upstream: https://github.com/kivy/pyjnius

MIT License

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
