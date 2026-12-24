# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Compatibility facade for OpenDocument Text export."""

from __future__ import annotations

from solidwriting.formats.odt._export_impl.blocks import (
    _supports_in_flow_custom_shape as _supports_in_flow_custom_shape,
)
from solidwriting.formats.odt._export_impl.blocks import (
    _supports_text_frame as _supports_text_frame,
)
from solidwriting.formats.odt._export_impl.blocks import (
    _write_anchored_objects as _write_anchored_objects,
)
from solidwriting.formats.odt._export_impl.blocks import _write_blocks as _write_blocks
from solidwriting.formats.odt._export_impl.blocks import _write_image as _write_image
from solidwriting.formats.odt._export_impl.blocks import (
    _write_image_frame as _write_image_frame,
)
from solidwriting.formats.odt._export_impl.blocks import (
    _write_in_flow_custom_shape as _write_in_flow_custom_shape,
)
from solidwriting.formats.odt._export_impl.blocks import (
    _write_text_frame as _write_text_frame,
)
from solidwriting.formats.odt._export_impl.common import (
    _IMAGE_TYPES as _IMAGE_TYPES,
)
from solidwriting.formats.odt._export_impl.common import (
    _TEXT_FRAME_BASE_STYLE as _TEXT_FRAME_BASE_STYLE,
)
from solidwriting.formats.odt._export_impl.common import (
    _append_data as _append_data,
)
from solidwriting.formats.odt._export_impl.common import (
    _append_text as _append_text,
)
from solidwriting.formats.odt._export_impl.common import (
    _centimeters as _centimeters,
)
from solidwriting.formats.odt._export_impl.common import (
    _character_properties as _character_properties,
)
from solidwriting.formats.odt._export_impl.common import _image_data as _image_data
from solidwriting.formats.odt._export_impl.common import _image_mime as _image_mime
from solidwriting.formats.odt._export_impl.common import _is_hex_color as _is_hex_color
from solidwriting.formats.odt._export_impl.common import _odf_border as _odf_border
from solidwriting.formats.odt._export_impl.common import (
    _odf_underline as _odf_underline,
)
from solidwriting.formats.odt._export_impl.common import (
    _package_image as _package_image,
)
from solidwriting.formats.odt._export_impl.common import _points as _points
from solidwriting.formats.odt._export_impl.common import _q as _q
from solidwriting.formats.odt._export_impl.common import (
    _supports_character_image_anchor as _supports_character_image_anchor,
)
from solidwriting.formats.odt._export_impl.common import (
    _supports_page_image_anchor as _supports_page_image_anchor,
)
from solidwriting.formats.odt._export_impl.common import (
    _supports_paragraph_image_anchor as _supports_paragraph_image_anchor,
)
from solidwriting.formats.odt._export_impl.common import (
    _warn_char_style as _warn_char_style,
)
from solidwriting.formats.odt._export_impl.common import (
    _warn_para_style as _warn_para_style,
)
from solidwriting.formats.odt._export_impl.common import (
    _warn_section as _warn_section,
)
from solidwriting.formats.odt._export_impl.common import (
    _warn_table_cell as _warn_table_cell,
)
from solidwriting.formats.odt._export_impl.package import (
    _write_odt_package as _write_odt_package,
)
from solidwriting.formats.odt._export_impl.package import write_fodt, write_odt, write_ott
from solidwriting.formats.odt._export_impl.parts import _ZIP_EPOCH as _ZIP_EPOCH
from solidwriting.formats.odt._export_impl.parts import (
    _build_odt_parts as _build_odt_parts,
)
from solidwriting.formats.odt._export_impl.parts import (
    _flat_document_root as _flat_document_root,
)
from solidwriting.formats.odt._export_impl.parts import (
    _manifest_xml as _manifest_xml,
)
from solidwriting.formats.odt._export_impl.parts import _styles_xml as _styles_xml
from solidwriting.formats.odt._export_impl.parts import _xml_bytes as _xml_bytes
from solidwriting.formats.odt._export_impl.parts import _zip_info as _zip_info
from solidwriting.formats.odt._export_impl.runs import (
    _write_annotation as _write_annotation,
)
from solidwriting.formats.odt._export_impl.runs import (
    _write_paragraph as _write_paragraph,
)
from solidwriting.formats.odt._export_impl.runs import (
    _write_paragraph_runs as _write_paragraph_runs,
)
from solidwriting.formats.odt._export_impl.runs import _write_run as _write_run
from solidwriting.formats.odt._export_impl.styles import _NoteBook as _NoteBook
from solidwriting.formats.odt._export_impl.styles import _StyleBook as _StyleBook
from solidwriting.formats.odt._namespaces import (
    _DC as _DC,
)
from solidwriting.formats.odt._namespaces import (
    _DRAW as _DRAW,
)
from solidwriting.formats.odt._namespaces import (
    _FLAT_ODT_MIMETYPES as _FLAT_ODT_MIMETYPES,
)
from solidwriting.formats.odt._namespaces import (
    _FO as _FO,
)
from solidwriting.formats.odt._namespaces import (
    _MANIFEST as _MANIFEST,
)
from solidwriting.formats.odt._namespaces import (
    _ODT_MIMETYPES as _ODT_MIMETYPES,
)
from solidwriting.formats.odt._namespaces import (
    _OFFICE as _OFFICE,
)
from solidwriting.formats.odt._namespaces import (
    _STYLE as _STYLE,
)
from solidwriting.formats.odt._namespaces import (
    _SVG as _SVG,
)
from solidwriting.formats.odt._namespaces import (
    _TABLE as _TABLE,
)
from solidwriting.formats.odt._namespaces import (
    _TEXT as _TEXT,
)
from solidwriting.formats.odt._namespaces import (
    _XLINK as _XLINK,
)
from solidwriting.formats.odt._namespaces import (
    ODT_MIMETYPE as ODT_MIMETYPE,
)
from solidwriting.formats.odt._namespaces import (
    ODT_TEMPLATE_MIMETYPE as ODT_TEMPLATE_MIMETYPE,
)

__all__ = ["write_fodt", "write_odt", "write_ott"]
