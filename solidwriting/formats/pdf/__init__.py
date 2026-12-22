# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""PDF export backend.

The reportlab/fontTools stack is optional. Importing this package must not
fail on an installation without the ``pdf`` extra, so every re-export is
resolved lazily the first time it is accessed.
"""

from typing import Any

_LAZY_IMPORTS = {
    "PdfPaintContext": ".canvas_to_pdf",
    "parse_font": ".canvas_to_pdf",
    "render_custom_block_pdf": ".canvas_to_pdf",
    "FALLBACK_FILE": ".font_resolver",
    "SINGLE_FACE_FILES": ".font_resolver",
    "FontFace": ".font_resolver",
    "FontLayout": ".font_resolver",
    "ResolvedFont": ".font_resolver",
    "builtins_registered": ".font_resolver",
    "clear_custom_font_bytes": ".font_resolver",
    "fonts_dir": ".font_resolver",
    "fonts_loaded": ".font_resolver",
    "register_builtin_fonts": ".font_resolver",
    "register_custom_font_bytes": ".font_resolver",
    "register_font": ".font_resolver",
    "resolve_font": ".font_resolver",
    "segment_by_face": ".font_resolver",
    "PdfMeasureContext": ".measure_context",
    "PdfMeasureMetrics": ".measure_context",
    "parse_font_file": ".measure_context",
    "paint_block": ".paint_block",
    "PT": ".units",
    "PdfDocument": ".pdf_document",
    "create_document": ".backend",
    "run_pdf_export": ".render_pdf",
}


def __getattr__(name: str) -> Any:
    module_path = _LAZY_IMPORTS.get(name)
    if module_path is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import importlib

    if name == "parse_font_file":
        module = importlib.import_module(module_path, __name__)
        value = module.parse_font
    else:
        module = importlib.import_module(module_path, __name__)
        value = getattr(module, name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_LAZY_IMPORTS))


__all__ = [
    "FALLBACK_FILE",
    "PT",
    "SINGLE_FACE_FILES",
    "PdfPaintContext",
    "FontFace",
    "FontLayout",
    "PdfMeasureContext",
    "PdfMeasureMetrics",
    "PdfDocument",
    "create_document",
    "ResolvedFont",
    "builtins_registered",
    "clear_custom_font_bytes",
    "fonts_dir",
    "fonts_loaded",
    "paint_block",
    "parse_font",
    "parse_font_file",
    "register_builtin_fonts",
    "register_custom_font_bytes",
    "register_font",
    "render_custom_block_pdf",
    "resolve_font",
    "run_pdf_export",
    "segment_by_face",
]
