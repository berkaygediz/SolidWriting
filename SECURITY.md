# Security Policy

## Supported versions

Security fixes are provided for the current 2.0.x release line.

## Reporting a vulnerability

Please report security issues privately through GitHub Security Advisories at
https://github.com/berkaygediz/SolidWriting/security/advisories/new.

Do not open a public issue for an unpatched vulnerability. Include the affected
version, a minimal reproduction, and the impact you observed. You can expect an
initial acknowledgement within a few days.

## Scope

SolidWriting processes untrusted document files locally. Relevant reports include
parser memory safety, unsafe file extraction, cross-site scripting in exported
HTML, privilege or path traversal issues in packaging, and mistakes that disclose
local document data. Vulnerabilities in third-party packages should also be
reported upstream.
