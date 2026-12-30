# SolidWriting RPM spec for the 2.5.0 x86_64 release package.
# Built by packaging/desktop/linux/build_rpm.py with:
#   rpmbuild -bb --define "_topdir <topdir>" \
#     --define "solidwriting_version <VERSION>" solidwriting.spec
# Staged payload carries LICENSE, NOTICE, THIRD_PARTY_NOTICES.md, COPYING,
# COPYING.LESSER, LICENSE.PYTHON, VERSION and QT_LGPL_SOURCE_OFFER.md plus the
# 42 bundled TTFs / 15 font license files under /opt/solidwriting. Icons are
# installed from branding/icon.svg and RGBA branding/icon.png.
%{!?solidwriting_version:%global solidwriting_version 2.5.0}

%global appid io.github.berkaygediz.solidwriting
%global debug_package %{nil}
%global _build_id_links none
%global __brp_strip %{nil}
%global __brp_strip_static_archive %{nil}
%global __brp_strip_comment_note %{nil}
%global __brp_check_rpaths %{nil}

Name:           solidwriting
Version:        %{solidwriting_version}
Release:        1
Summary:        Desktop and mobile word processor.
License:        Apache-2.0
URL:            https://github.com/berkaygediz/solidwriting
BuildArch:      x86_64
AutoReqProv:    no
Requires:       libX11, libxcb, libxkbcommon, libxkbcommon-x11, xcb-util-cursor
Requires:       fontconfig, freetype, libglvnd-glx, libglvnd-egl, dbus-libs

%description
SolidWriting is a desktop and mobile word processor for DOCX, DOC, DOCM, ODT/OTT/FODT,
RTF, Markdown and HTML files, with PDF export.

%prep
# Payload is staged by build_rpm.py in %{_sourcedir}/SolidWriting and
# %{_sourcedir}/usr/share/... with all legal files, fonts and Qt LGPL offer.

%build
# Frozen bundle: nothing to compile.

%install
rm -rf %{buildroot}
install -d %{buildroot}/opt/solidwriting
cp -a %{_sourcedir}/SolidWriting/. %{buildroot}/opt/solidwriting/
install -d %{buildroot}/usr/bin
ln -sf /opt/solidwriting/SolidWriting %{buildroot}/usr/bin/solidwriting
for path in usr/share/applications usr/share/icons usr/share/mime \
  usr/share/metainfo usr/share/doc/solidwriting; do
  install -d "%{buildroot}/${path}"
  cp -a "%{_sourcedir}/${path}/." "%{buildroot}/${path}/"
done

%post
if command -v update-mime-database >/dev/null 2>&1; then
  update-mime-database /usr/share/mime >/dev/null 2>&1 || :
fi
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database /usr/share/applications >/dev/null 2>&1 || :
fi

%postun
if command -v update-mime-database >/dev/null 2>&1; then
  update-mime-database /usr/share/mime >/dev/null 2>&1 || :
fi
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database /usr/share/applications >/dev/null 2>&1 || :
fi

%files
/opt/solidwriting
/usr/bin/solidwriting
/usr/share/applications/io.github.berkaygediz.solidwriting.desktop
/usr/share/icons/hicolor/scalable/apps/io.github.berkaygediz.solidwriting.svg
/usr/share/icons/hicolor/512x512/apps/io.github.berkaygediz.solidwriting.png
/usr/share/mime/packages/solidwriting-mime.xml
/usr/share/metainfo/io.github.berkaygediz.solidwriting.metainfo.xml
/usr/share/doc/solidwriting
