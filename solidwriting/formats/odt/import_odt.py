# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Compatibility facade for OpenDocument Text import."""

from __future__ import annotations

from solidwriting.formats.odt._import_impl.blocks import (
    _column_nodes as _column_nodes,
)
from solidwriting.formats.odt._import_impl.blocks import (
    _parse_blocks as _parse_blocks,
)
from solidwriting.formats.odt._import_impl.blocks import (
    _parse_list as _parse_list,
)
from solidwriting.formats.odt._import_impl.blocks import (
    _positive_span as _positive_span,
)
from solidwriting.formats.odt._import_impl.blocks import (
    _row_nodes as _row_nodes,
)
from solidwriting.formats.odt._import_impl.blocks import (
    _table as _table,
)
from solidwriting.formats.odt._import_impl.blocks import (
    _table_cell_properties as _table_cell_properties,
)
from solidwriting.formats.odt._import_impl.blocks import (
    _table_column_fractions as _table_column_fractions,
)
from solidwriting.formats.odt._import_impl.blocks import (
    _table_properties as _table_properties,
)
from solidwriting.formats.odt._import_impl.blocks import (
    _table_row_properties as _table_row_properties,
)
from solidwriting.formats.odt._import_impl.frames import (
    _in_flow_custom_shape as _in_flow_custom_shape,
)
from solidwriting.formats.odt._import_impl.frames import (
    _math_object_block as _math_object_block,
)
from solidwriting.formats.odt._import_impl.frames import (
    _text_frame_paragraph_blocks as _text_frame_paragraph_blocks,
)
from solidwriting.formats.odt._import_impl.frames import (
    _text_frame_shape as _text_frame_shape,
)
from solidwriting.formats.odt._import_impl.frames import (
    _word_fitted_empty_text_frame_width as _word_fitted_empty_text_frame_width,
)
from solidwriting.formats.odt._import_impl.frames import (
    _word_fitted_text_frame_width as _word_fitted_text_frame_width,
)
from solidwriting.formats.odt._import_impl.images import (
    _character_image_anchor as _character_image_anchor,
)
from solidwriting.formats.odt._import_impl.images import (
    _flat_data_uri_picture as _flat_data_uri_picture,
)
from solidwriting.formats.odt._import_impl.images import (
    _image_frame_block as _image_frame_block,
)
from solidwriting.formats.odt._import_impl.images import (
    _image_frame_image_node as _image_frame_image_node,
)
from solidwriting.formats.odt._import_impl.images import (
    _is_simple_as_char_image_frame as _is_simple_as_char_image_frame,
)
from solidwriting.formats.odt._import_impl.images import (
    _max_base64_length as _max_base64_length,
)
from solidwriting.formats.odt._import_impl.images import (
    _page_image_anchor as _page_image_anchor,
)
from solidwriting.formats.odt._import_impl.images import (
    _paragraph_image_anchor as _paragraph_image_anchor,
)
from solidwriting.formats.odt._import_impl.images import (
    _picture_mime as _picture_mime,
)
from solidwriting.formats.odt._import_impl.images import (
    _safe_picture_path as _safe_picture_path,
)
from solidwriting.formats.odt._import_impl.package import (
    _FLAT_DOCUMENT_TAG_RE as _FLAT_DOCUMENT_TAG_RE,
)
from solidwriting.formats.odt._import_impl.package import (
    _read_flat_math_objects as _read_flat_math_objects,
)
from solidwriting.formats.odt._import_impl.package import (
    _read_flat_picture_nodes as _read_flat_picture_nodes,
)
from solidwriting.formats.odt._import_impl.package import (
    _read_math_object_parts as _read_math_object_parts,
)
from solidwriting.formats.odt._import_impl.package import (
    _read_picture_parts as _read_picture_parts,
)
from solidwriting.formats.odt._import_impl.package import (
    _strip_xml_prefix as _strip_xml_prefix,
)
from solidwriting.formats.odt._import_impl.package import is_odt_package, run_odt_import
from solidwriting.formats.odt._import_impl.paragraphs import (
    _image_only_paragraph as _image_only_paragraph,
)
from solidwriting.formats.odt._import_impl.paragraphs import (
    _node_text as _node_text,
)
from solidwriting.formats.odt._import_impl.paragraphs import (
    _note_marker as _note_marker,
)
from solidwriting.formats.odt._import_impl.paragraphs import (
    _paragraph as _paragraph,
)
from solidwriting.formats.odt._import_impl.section import (
    _odt_additive_paragraph_spacing as _odt_additive_paragraph_spacing,
)
from solidwriting.formats.odt._import_impl.section import (
    _parse_page_section as _parse_page_section,
)
from solidwriting.formats.odt._import_impl.state import (
    _CHARACTER_IMAGE_GRAPHIC_PROPERTIES as _CHARACTER_IMAGE_GRAPHIC_PROPERTIES,
)
from solidwriting.formats.odt._import_impl.state import (
    _CHARACTER_IMAGE_IGNORED_PROPERTIES as _CHARACTER_IMAGE_IGNORED_PROPERTIES,
)
from solidwriting.formats.odt._import_impl.state import (
    _CHARACTER_PAGE_IMAGE_GRAPHIC_PROPERTIES as _CHARACTER_PAGE_IMAGE_GRAPHIC_PROPERTIES,
)
from solidwriting.formats.odt._import_impl.state import (
    _MATH_OBJECT_NAME_RE as _MATH_OBJECT_NAME_RE,
)
from solidwriting.formats.odt._import_impl.state import (
    _MAX_MATH_OBJECT_PART_BYTES as _MAX_MATH_OBJECT_PART_BYTES,
)
from solidwriting.formats.odt._import_impl.state import (
    _MAX_MATH_OBJECT_PARTS as _MAX_MATH_OBJECT_PARTS,
)
from solidwriting.formats.odt._import_impl.state import (
    _MAX_MATH_OBJECT_TOTAL_BYTES as _MAX_MATH_OBJECT_TOTAL_BYTES,
)
from solidwriting.formats.odt._import_impl.state import (
    _MAX_PICTURE_PART_BYTES as _MAX_PICTURE_PART_BYTES,
)
from solidwriting.formats.odt._import_impl.state import (
    _MAX_PICTURE_PARTS as _MAX_PICTURE_PARTS,
)
from solidwriting.formats.odt._import_impl.state import (
    _MAX_PICTURE_TOTAL_BYTES as _MAX_PICTURE_TOTAL_BYTES,
)
from solidwriting.formats.odt._import_impl.state import (
    _MAX_REPEAT as _MAX_REPEAT,
)
from solidwriting.formats.odt._import_impl.state import (
    _NUMBER_RE as _NUMBER_RE,
)
from solidwriting.formats.odt._import_impl.state import (
    _PAGE_IMAGE_FRAME_PROPERTIES as _PAGE_IMAGE_FRAME_PROPERTIES,
)
from solidwriting.formats.odt._import_impl.state import (
    _PAGE_IMAGE_GRAPHIC_PROPERTIES as _PAGE_IMAGE_GRAPHIC_PROPERTIES,
)
from solidwriting.formats.odt._import_impl.state import (
    _PAGE_IMAGE_PROPERTIES as _PAGE_IMAGE_PROPERTIES,
)
from solidwriting.formats.odt._import_impl.state import (
    _ImportState as _ImportState,
)
from solidwriting.formats.odt._import_impl.state import (
    _safe_math_object_path as _safe_math_object_path,
)
from solidwriting.formats.odt._import_impl.state import (
    _Style as _Style,
)
from solidwriting.formats.odt._import_impl.styles import (
    _FONT_FAMILY_KEY as _FONT_FAMILY_KEY,
)
from solidwriting.formats.odt._import_impl.styles import (
    _FONT_NAME_KEY as _FONT_NAME_KEY,
)
from solidwriting.formats.odt._import_impl.styles import (
    _char_style as _char_style,
)
from solidwriting.formats.odt._import_impl.styles import (
    _clean_font_family as _clean_font_family,
)
from solidwriting.formats.odt._import_impl.styles import (
    _collect_font_faces as _collect_font_faces,
)
from solidwriting.formats.odt._import_impl.styles import (
    _collect_list_styles as _collect_list_styles,
)
from solidwriting.formats.odt._import_impl.styles import (
    _collect_styles as _collect_styles,
)
from solidwriting.formats.odt._import_impl.styles import (
    _font_size as _font_size,
)
from solidwriting.formats.odt._import_impl.styles import (
    _length as _length,
)
from solidwriting.formats.odt._import_impl.styles import (
    _normalise_properties as _normalise_properties,
)
from solidwriting.formats.odt._import_impl.styles import (
    _para_style as _para_style,
)
from solidwriting.formats.odt._import_impl.styles import (
    _parse_odf_border as _parse_odf_border,
)
from solidwriting.formats.odt._import_impl.styles import (
    _property as _property,
)
from solidwriting.formats.odt._import_impl.styles import (
    _resolved_style as _resolved_style,
)
from solidwriting.formats.odt._import_impl.styles import (
    _symmetric_text_frame_padding as _symmetric_text_frame_padding,
)
from solidwriting.formats.odt._import_impl.styles import (
    _text_frame_graphic as _text_frame_graphic,
)
from solidwriting.formats.odt._import_impl.styles import (
    _text_frame_insets as _text_frame_insets,
)
from solidwriting.formats.odt._import_impl.xml_helpers import (
    _attr as _attr,
)
from solidwriting.formats.odt._import_impl.xml_helpers import (
    _descendants as _descendants,
)
from solidwriting.formats.odt._import_impl.xml_helpers import (
    _elements as _elements,
)
from solidwriting.formats.odt._import_impl.xml_helpers import (
    _find_child as _find_child,
)
from solidwriting.formats.odt._import_impl.xml_helpers import (
    _find_descendant as _find_descendant,
)
from solidwriting.formats.odt._import_impl.xml_helpers import (
    _first_node as _first_node,
)
from solidwriting.formats.odt._import_impl.xml_helpers import (
    _in_namespace as _in_namespace,
)
from solidwriting.formats.odt._import_impl.xml_helpers import (
    _int_attr as _int_attr,
)
from solidwriting.formats.odt._import_impl.xml_helpers import (
    _is as _is,
)
from solidwriting.formats.odt._import_impl.xml_helpers import (
    _local as _local,
)
from solidwriting.formats.odt._import_impl.xml_helpers import (
    _namespaces as _namespaces,
)
from solidwriting.formats.odt._import_impl.xml_helpers import (
    _only_known_attributes as _only_known_attributes,
)
from solidwriting.formats.odt._import_impl.xml_helpers import (
    _parse_xml as _parse_xml,
)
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

__all__ = ["is_odt_package", "run_odt_import"]
