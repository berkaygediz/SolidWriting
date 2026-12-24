# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Internal package implementing the DOCX ``word/document.xml`` writer.

The implementation is split by responsibility. The public compatibility facade
is :mod:`solidwriting.formats.docx.document_xml`. No Qt, no I/O.
"""

