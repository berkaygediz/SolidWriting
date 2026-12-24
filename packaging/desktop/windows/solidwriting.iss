; SolidWriting Windows Installer (Inno Setup 7.1.1) - canonical non-Store lane
; Requires ISCC 7.1.1 or newer; build/version checks live in build_inno.py.
; Build the PyInstaller one-folder bundle first via:
;   pyinstaller --noconfirm --clean packaging/desktop/windows/solidwriting.spec
;
; Decision A35: 2.1.0 non-Store Inno EXE and portable EXE are unsigned. No
; SignTool or debug signing configuration is shipped; SignPath is considered
; only for later releases after acceptance.
; Decision A3/A17a: initial associations cover proven open routes only
; (.docx, .doc, .docm, .odt, .ott, .fodt, .rtf, .md, .html) plus the meshranium:// argv handler.
; MyAppVersion default is checked against root VERSION by tools/check_version.py;
; CI may override it with /DMyAppVersion=X.Y.Z at build time (A26).

#ifndef MyAppVersion
  #define MyAppVersion "2.1.0"
#endif
#define MyAppName "SolidWriting"
#define MyAppPublisher "Berkay Gediz"
#define MyAppExeName "SolidWriting.exe"
#define MyAppProgId "SolidWriting.Document.1"
#define RepoRoot "..\..\.."
#ifndef BundleDir
  #define BundleDir "..\..\..\dist\SolidWriting"
#endif

[Setup]
AppId={{8D6B5E8B-4B9A-4B24-9C4A-3B7D9E1C2A10}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL=https://github.com/berkaygediz/SolidWriting
AppSupportURL=https://github.com/berkaygediz/solidwriting/issues
AppUpdatesURL=https://github.com/berkaygediz/solidwriting/releases
VersionInfoVersion={#MyAppVersion}.0
VersionInfoProductVersion={#MyAppVersion}
VersionInfoTextVersion={#MyAppVersion}
VersionInfoCompany={#MyAppPublisher}
VersionInfoCopyright=Copyright 2026 Berkay Gediz and SolidWriting contributors
VersionInfoProductName={#MyAppName}
VersionInfoDescription=Local-first desktop and mobile word processor for DOCX, ODT, RTF, Markdown, HTML and PDF.
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
SetupIconFile={#RepoRoot}\branding\icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName} {#MyAppVersion}
OutputDir={#RepoRoot}\dist
OutputBaseFilename=SolidWriting-Setup-{#MyAppVersion}
LicenseFile={#RepoRoot}\LICENSE
InfoAfterFile={#RepoRoot}\NOTICE
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ChangesAssociations=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no
CloseApplicationsFilter=*.exe,*.dll

[Files]
; The canonical spec stages the six root legal files beside SolidWriting.exe:
; LICENSE, NOTICE, THIRD_PARTY_NOTICES.md, COPYING, COPYING.LESSER, LICENSE.PYTHON.
Source: "{#BundleDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional icons:"
Name: "assocdocs"; Description: "Associate documents (.docx, .doc, .docm, .odt, .ott, .fodt, .rtf, .md, .html)"; \
  GroupDescription: "File associations:"
Name: "meshranium"; Description: "Register the meshranium:// protocol handler"; \
  GroupDescription: "Protocols:"; Flags: unchecked

[Registry]
; Document associations (gated by assocdocs).
Root: HKCU; Tasks: assocdocs; Subkey: "Software\Classes\{#MyAppProgId}"; ValueType: string; ValueName: ""; \
  ValueData: "SolidWriting Document"; Flags: uninsdeletekey
Root: HKCU; Tasks: assocdocs; Subkey: "Software\Classes\{#MyAppProgId}\DefaultIcon"; ValueType: string; \
  ValueName: ""; ValueData: "{app}\{#MyAppExeName},0"
Root: HKCU; Tasks: assocdocs; Subkey: "Software\Classes\{#MyAppProgId}\shell\open\command"; ValueType: string; \
  ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""
Root: HKCU; Tasks: assocdocs; Subkey: "Software\Classes\.docx\OpenWithProgids"; ValueType: string; \
  ValueName: "{#MyAppProgId}"; ValueData: ""; Flags: uninsdeletevalue
Root: HKCU; Tasks: assocdocs; Subkey: "Software\Classes\.doc\OpenWithProgids"; ValueType: string; \
  ValueName: "{#MyAppProgId}"; ValueData: ""; Flags: uninsdeletevalue
Root: HKCU; Tasks: assocdocs; Subkey: "Software\Classes\.docm\OpenWithProgids"; ValueType: string; \
  ValueName: "{#MyAppProgId}"; ValueData: ""; Flags: uninsdeletevalue
Root: HKCU; Tasks: assocdocs; Subkey: "Software\Classes\.odt\OpenWithProgids"; ValueType: string; \
  ValueName: "{#MyAppProgId}"; ValueData: ""; Flags: uninsdeletevalue
Root: HKCU; Tasks: assocdocs; Subkey: "Software\Classes\.ott\OpenWithProgids"; ValueType: string; \
  ValueName: "{#MyAppProgId}"; ValueData: ""; Flags: uninsdeletevalue
Root: HKCU; Tasks: assocdocs; Subkey: "Software\Classes\.fodt\OpenWithProgids"; ValueType: string; \
  ValueName: "{#MyAppProgId}"; ValueData: ""; Flags: uninsdeletevalue
Root: HKCU; Tasks: assocdocs; Subkey: "Software\Classes\.rtf\OpenWithProgids"; ValueType: string; \
  ValueName: "{#MyAppProgId}"; ValueData: ""; Flags: uninsdeletevalue
Root: HKCU; Tasks: assocdocs; Subkey: "Software\Classes\.md\OpenWithProgids"; ValueType: string; \
  ValueName: "{#MyAppProgId}"; ValueData: ""; Flags: uninsdeletevalue
Root: HKCU; Tasks: assocdocs; Subkey: "Software\Classes\.html\OpenWithProgids"; ValueType: string; \
  ValueName: "{#MyAppProgId}"; ValueData: ""; Flags: uninsdeletevalue

; Meshranium URL protocol handler (gated by optional meshranium task).
Root: HKCU; Tasks: meshranium; Subkey: "Software\Classes\meshranium"; ValueType: string; ValueName: ""; \
  ValueData: "URL:Meshranium Protocol"; Flags: uninsdeletekey
Root: HKCU; Tasks: meshranium; Subkey: "Software\Classes\meshranium"; ValueType: string; ValueName: "URL Protocol"; \
  ValueData: ""
Root: HKCU; Tasks: meshranium; Subkey: "Software\Classes\meshranium\shell\open\command"; ValueType: string; \
  ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent
