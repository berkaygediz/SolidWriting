# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Write ODT, OTT, and FODT documents from the document model."""

from __future__ import annotations

import io
import zipfile

from solidwriting.formats.export_types import ExportResult, ImageBytes
from solidwriting.formats.odt._export_impl.parts import (
    _build_odt_parts,
    _flat_document_root,
    _manifest_xml,
    _xml_bytes,
    _zip_info,
)
from solidwriting.formats.odt._namespaces import ODT_MIMETYPE, ODT_TEMPLATE_MIMETYPE
from solidwriting.model.document import Document


def _write_odt_package(
    doc: Document,
    images: ImageBytes | None,
    mimetype: str,
) -> ExportResult:
    image_bytes = {} if images is None else images
    content_root, styles_root, warnings, media = _build_odt_parts(
        doc, image_bytes, flat=False
    )

    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr(_zip_info("mimetype", zipfile.ZIP_STORED), mimetype)
        archive.writestr(
            _zip_info("content.xml", zipfile.ZIP_DEFLATED), _xml_bytes(content_root)
        )
        archive.writestr(
            _zip_info("styles.xml", zipfile.ZIP_DEFLATED), _xml_bytes(styles_root)
        )
        archive.writestr(
            _zip_info("META-INF/manifest.xml", zipfile.ZIP_DEFLATED),
            _xml_bytes(_manifest_xml(media, mimetype=mimetype)),
        )
        for path, (data, _) in sorted(media.items()):
            archive.writestr(_zip_info(path, zipfile.ZIP_DEFLATED), data)
    return ExportResult(bytes=output.getvalue(), warnings=warnings.list())


def write_odt(doc: Document, images: ImageBytes | None = None) -> ExportResult:
    """Write a deterministic ODT package for the supported document subset."""
    return _write_odt_package(doc, images, ODT_MIMETYPE)


def write_ott(doc: Document, images: ImageBytes | None = None) -> ExportResult:
    """Write a deterministic OTT text-template package for the supported subset."""
    return _write_odt_package(doc, images, ODT_TEMPLATE_MIMETYPE)


def write_fodt(doc: Document, images: ImageBytes | None = None) -> ExportResult:
    """Write a deterministic flat FODT XML document for the supported subset."""
    image_bytes = {} if images is None else images
    content_root, styles_root, warnings, _ = _build_odt_parts(
        doc, image_bytes, flat=True
    )
    flat_root = _flat_document_root(content_root, styles_root)
    return ExportResult(bytes=_xml_bytes(flat_root), warnings=warnings.list())
