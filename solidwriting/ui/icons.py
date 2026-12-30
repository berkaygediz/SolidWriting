# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Qt confinement: none - Qt-free data, ``import solidwriting.ui`` needs no PySide6."""
# ruff: noqa: E501

from __future__ import annotations

from typing import Final, Literal

__all__ = ["FILLED_TEMPLATE", "ICONS", "IconName", "SVG_TEMPLATE", "filled", "svg"]

#: Outline glyph source (stroked path).
SVG_TEMPLATE: Final = (
    '<svg viewBox="0 0 16 16" xmlns="http://www.w3.org/2000/svg" fill="none" '
    'stroke="currentColor" stroke-width="1.3" stroke-linecap="round" '
    'stroke-linejoin="round">${body}</svg>'
)
#: Solid glyph source (filled path).
FILLED_TEMPLATE: Final = '<svg viewBox="0 0 16 16" xmlns="http://www.w3.org/2000/svg" fill="currentColor">${body}</svg>'


def svg(body: str) -> str:
    return SVG_TEMPLATE.replace("${body}", body)


def filled(body: str) -> str:
    return FILLED_TEMPLATE.replace("${body}", body)


ICONS: Final[dict[str, str]] = {
    'settings': svg(
        '<circle cx="8" cy="8" r="2.1"/><path d="M8 1.5v1.8M8 12.7v1.8M14.5 8h-1.8M3.3 '
        '8H1.5M12.6 3.4l-1.3 1.3M4.7 11.3l-1.3 1.3M12.6 12.6l-1.3-1.3M4.7 4.7 3.4 '
        '3.4"/>'
    ),
    'bookmark': svg('<path d="M4 2.5h8v11l-4-3-4 3z"/>'),
    'comment': svg('<path d="M2.5 3.5h11v8H7l-3 2.5V11.5H2.5z"/>'),
    'undo': svg('<path d="M5.5 3.5 2.5 6.5l3 3"/><path d="M2.5 6.5h7a4 4 0 0 1 0 8H6"/>'),
    'redo': svg('<path d="M10.5 3.5l3 3-3 3"/><path d="M13.5 6.5h-7a4 4 0 0 0 0 8H10"/>'),
    'painter': svg('<path d="M3 2.5h8v3H3z"/><path d="M11 4h2.5v3.5H7V10"/><path d="M6 10h2v4H6z"/>'),
    'open': svg('<path d="M1.5 4.5v8h11l2-5H4l-1.5 5"/><path d="M1.5 4.5l1-2h4l1 2h5v2"/>'),
    'save': svg('<path d="M2.5 2.5h9l2 2v9h-11z"/><path d="M5 2.5v3.5h5V2.5"/><path d="M4.5 13.5V9h7v4.5"/>'),
    'link': svg(
        '<path d="M6.5 9.5 9.5 6.5"/><path d="M7.5 4.5 9 3a2.8 2.8 0 0 1 4 4l-1.5 '
        '1.5"/><path d="M8.5 11.5 7 13a2.8 2.8 0 0 1-4-4l1.5-1.5"/>'
    ),
    'share': svg(
        '<circle cx="12" cy="3.5" r="1.7"/><circle cx="4" cy="8" r="1.7"/><circle '
        'cx="12" cy="12.5" r="1.7"/><path d="M10.5 4.4 5.5 7.1"/><path d="M5.5 8.9l5 '
        '2.7"/>'
    ),
    'activity': svg('<circle cx="8" cy="8" r="6"/><path d="M8 4.5V8l2.6 1.5"/>'),
    'devtools': svg('<path d="M6 5.5 3 8l3 2.5"/><path d="M10 5.5 13 8l-3 2.5"/><path d="M9 3.5 7 12.5"/>'),
    'highlight': svg('<path d="M3 13.5h4"/><path d="M5.5 11 11 4.5l2 2L7.5 13l-2.5.5z"/><path d="M10 5.5l2 2"/>'),
    'bullets': filled(
        '<circle cx="3" cy="4" r="1.2"/><circle cx="3" cy="8" r="1.2"/><circle cx="3" '
        'cy="12" r="1.2"/><rect x="6" y="3.4" width="8" height="1.2" rx=".6"/><rect '
        'x="6" y="7.4" width="8" height="1.2" rx=".6"/><rect x="6" y="11.4" width="8" '
        'height="1.2" rx=".6"/>'
    ),
    'numbering': filled(
        '<text x="1.4" y="5.4" font-size="5" font-family="Arial" stroke="none">1</text>'
        '<text x="1.4" y="9.6" font-size="5" font-family="Arial" stroke="none">2</text>'
        '<text x="1.4" y="13.8" font-size="5" font-family="Arial" stroke="none">'
        '3</text><rect x="6" y="3.4" width="8" height="1.2" rx=".6"/><rect x="6" '
        'y="7.6" width="8" height="1.2" rx=".6"/><rect x="6" y="11.8" width="8" '
        'height="1.2" rx=".6"/>'
    ),
    'alignLeft': filled(
        '<rect x="2" y="3" width="12" height="1.2" rx=".6"/><rect x="2" y="6" '
        'width="8" height="1.2" rx=".6"/><rect x="2" y="9" width="12" height="1.2" '
        'rx=".6"/><rect x="2" y="12" width="8" height="1.2" rx=".6"/>'
    ),
    'alignCenter': filled(
        '<rect x="2" y="3" width="12" height="1.2" rx=".6"/><rect x="4" y="6" '
        'width="8" height="1.2" rx=".6"/><rect x="2" y="9" width="12" height="1.2" '
        'rx=".6"/><rect x="4" y="12" width="8" height="1.2" rx=".6"/>'
    ),
    'alignRight': filled(
        '<rect x="2" y="3" width="12" height="1.2" rx=".6"/><rect x="6" y="6" '
        'width="8" height="1.2" rx=".6"/><rect x="2" y="9" width="12" height="1.2" '
        'rx=".6"/><rect x="6" y="12" width="8" height="1.2" rx=".6"/>'
    ),
    'alignJustify': filled(
        '<rect x="2" y="3" width="12" height="1.2" rx=".6"/><rect x="2" y="6" '
        'width="12" height="1.2" rx=".6"/><rect x="2" y="9" width="12" height="1.2" '
        'rx=".6"/><rect x="2" y="12" width="12" height="1.2" rx=".6"/>'
    ),
    'lineSpacing': svg(
        '<path d="M3.5 3v10"/><path d="M2 4.5 3.5 3 5 4.5"/><path d="M2 11.5 3.5 13 5 '
        '11.5"/><path d="M8 4h6"/><path d="M8 8h6"/><path d="M8 12h6"/>'
    ),
    'image': svg(
        '<rect x="2" y="3" width="12" height="10" rx="1"/><circle cx="5.5" cy="6.5" '
        'r="1.2"/><path d="M2 11l3.5-3 3 2.5L11 8l3 3"/>'
    ),
# Arc-arrow (rotation): a ~300° clockwise arc with an arrowhead at the top - the
# object rotate handle glyph.
    'rotate': svg('<path d="M12.5 5.2A5 5 0 1 0 13.4 9"/><path d="M13.7 2.8 12.7 5.6l-2.9-.7"/>'),
    'shapes': svg('<rect x="1.5" y="8" width="6" height="6" rx=".8"/><circle cx="11" cy="5" r="3.5"/>'),
    'shapeRect': svg('<rect x="2" y="4" width="12" height="8" rx="1"/>'),
    'shapeRoundRect': svg('<rect x="2" y="4" width="12" height="8" rx="3"/>'),
    'shapeEllipse': svg('<ellipse cx="8" cy="8" rx="6" ry="4.5"/>'),
    'shapeTriangle': svg('<path d="M8 2.5 14 13.5H2z"/>'),
    'shapeDiamond': svg('<path d="M8 2.5 14 8 8 13.5 2 8z"/>'),
    'shapeRightArrow': svg('<path d="M2 6h7V3.5L14 8 9 12.5V10H2z"/>'),
    'shapeLeftArrow': svg('<path d="M14 6H7V3.5L2 8l5 4.5V10h7z"/>'),
    'shapeLine': svg('<path d="M2.5 13.5 13.5 2.5"/>'),
    'shapePentagon': svg('<path d="M8 2 14 7 11.7 14 4.3 14 2 7z"/>'),
    'shapeHexagon': svg('<path d="M5 2 11 2 14 8 11 14 5 14 2 8z"/>'),
    'shapeStar5': svg('<path d="M8 2 9.4 6.1 13.7 6.2 10.3 8.7 11.5 12.9 8 10.4 4.5 12.9 5.7 8.7 2.3 6.2 6.6 6.1z"/>'),
    'shapeParallelogram': svg('<path d="M5 3 14 3 11 13 2 13z"/>'),
    'shapeTrapezoid': svg('<path d="M5 3 11 3 14 13 2 13z"/>'),
    'shapeUpArrow': svg('<path d="M8 2 13 7 10 7 10 14 6 14 6 7 3 7z"/>'),
    'shapeDownArrow': svg('<path d="M8 14 13 9 10 9 10 2 6 2 6 9 3 9z"/>'),
    'shapeTextBox': svg('<rect x="2" y="4" width="12" height="8" rx="1"/><path d="M5 7h6M5 9.3h4"/>'),
# Group: two overlapping shapes bound by corner selection ticks. Ungroup: the same
# pair pulled apart for object authoring.
    'group': svg(
        '<rect x="4.5" y="4.5" width="7" height="7" rx="1"/><path d="M1.5 '
        '3.5v-2h2M12.5 1.5h2v2M14.5 12.5v2h-2M3.5 14.5h-2v-2"/>'
    ),
    'ungroup': svg(
        '<rect x="1.5" y="6" width="6" height="6" rx="1"/><rect x="8.5" y="2" '
        'width="6" height="6" rx="1"/>'
    ),
    'shapeFill': svg(
        '<path d="M6 2.5 12.5 9 8 13.5a2 2 0 0 1-2.8 0L2.5 10.8a2 2 0 0 1 0-2.8z"/>'
        '<path d="M12.5 11.5c1 1.2 1.5 2 1.5 2.6a1.2 1.2 0 0 1-2.4 0c0-.6.5-1.4 '
        '1.4-2.6z" fill="currentColor" stroke="none"/>'
    ),
    'table': svg(
        '<rect x="2" y="2.5" width="12" height="11" rx="1"/><path d="M2 6h12"/><path '
        'd="M2 9.7h12"/><path d="M6.5 2.5v11"/><path d="M10.7 2.5v11"/>'
    ),
    'pageBreak': svg(
        '<path d="M3 2.5h10v4H3z"/><path d="M3 13.5h10v-4H3z" /><path d="M2 8h2.4M6 '
        '8h1.6M9.6 8h1.6M13 8h1"/>'
    ),
    'sectionBreak': svg(
        '<path d="M3 4h10"/><path d="M3 12h10"/><path d="M2 8h2.4M6 8h1.6M9.6 8h1.6M13 '
        '8h1"/><path d="M6 1.5h4M6 14.5h4"/>'
    ),
    'columns': svg(
        '<rect x="2" y="3" width="5" height="10" rx=".8"/><rect x="9" y="3" width="5" '
        'height="10" rx=".8"/>'
    ),
    'toc': filled(
        '<rect x="2" y="3" width="7" height="1.2" rx=".6"/><rect x="11.5" y="3" '
        'width="2.5" height="1.2" rx=".6"/><rect x="3.5" y="7" width="5.5" '
        'height="1.2" rx=".6"/><rect x="11.5" y="7" width="2.5" height="1.2" rx=".6"/>'
        '<rect x="2" y="11" width="7" height="1.2" rx=".6"/><rect x="11.5" y="11" '
        'width="2.5" height="1.2" rx=".6"/>'
    ),
    'organizePages': svg(
        '<rect x="1.5" y="3" width="6" height="10" rx="1"/><rect x="8.5" y="3" '
        'width="6" height="10" rx="1"/><path d="M6 8h4"/><path d="M8.5 6.5 10 8 8.5 '
        '9.5"/>'
    ),
    'pageSetup': svg(
        '<rect x="3" y="2" width="10" height="12" rx="1"/><path d="M3 5h10"/><path '
        'd="M5.5 8h5M5.5 10.5h5"/>'
    ),
    'tocRefresh': svg('<path d="M13 8a5 5 0 1 1-1.6-3.7"/><path d="M13 2.2V5h-2.8"/>'),
    'rowAbove': svg(
        '<rect x="2" y="8" width="12" height="6" rx="1"/><path d="M8 8v6M2 11h12"/>'
        '<path d="M8 5.5V1.5"/><path d="M6 3.5 8 1.5l2 2"/>'
    ),
    'rowBelow': svg(
        '<rect x="2" y="2" width="12" height="6" rx="1"/><path d="M8 2v6M2 5h12"/>'
        '<path d="M8 10.5v4"/><path d="M6 12.5l2 2 2-2"/>'
    ),
    'colLeft': svg(
        '<rect x="8" y="2" width="6" height="12" rx="1"/><path d="M8 8h6M11 2v12"/>'
        '<path d="M5.5 8h-4"/><path d="M3.5 6 1.5 8l2 2"/>'
    ),
    'colRight': svg(
        '<rect x="2" y="2" width="6" height="12" rx="1"/><path d="M2 8h6M5 2v12"/>'
        '<path d="M10.5 8h4"/><path d="M12.5 6l2 2-2 2"/>'
    ),
    'deleteRow': svg(
        '<rect x="2" y="5" width="12" height="6" rx="1"/><path d="M6.2 5v6M9.8 5v6"/>'
        '<path d="M11 1.5l3 3M14 1.5l-3 3"/>'
    ),
    'deleteCol': svg(
        '<rect x="5" y="2" width="6" height="12" rx="1"/><path d="M5 6.2h6M5 9.8h6"/>'
        '<path d="M11.5 11.5l3 3M14.5 11.5l-3 3"/>'
    ),
    'deleteTable': svg(
        '<rect x="2" y="2.5" width="12" height="11" rx="1"/><path d="M2 6h12M6.5 '
        '2.5v11"/><path d="M9 9l4 4M13 9l-4 4"/>'
    ),
    'mergeCells': svg(
        '<rect x="2" y="3" width="12" height="10" rx="1"/><path d="M5.5 8h5"/><path '
        'd="M8.5 6.5 10.5 8l-2 1.5"/><path d="M2 3v10M14 3v10"/>'
    ),
    'unmergeCells': svg(
        '<rect x="2" y="3" width="12" height="10" rx="1"/><path d="M8 3v10"/><path '
        'd="M6.5 6.5 4.5 8l2 1.5"/><path d="M9.5 6.5 11.5 8l-2 1.5"/>'
    ),
    'wrapSquare': svg('<rect x="2" y="5" width="5" height="5" rx=".8"/><path d="M2 2.5h12M9 5.5h5M9 8h5M2 12.5h12"/>'),
    'wrapInline': svg('<rect x="5" y="5" width="6" height="5" rx=".8"/><path d="M2 2.5h12M2 12.5h12"/>'),
# Bring-to-front: a solid square lifted above an outlined one (z-order up).
    'bringFront': svg(
        '<rect x="2.5" y="2.5" width="7" height="7" rx="1" fill="currentColor" '
        'stroke="none"/><rect x="6.5" y="6.5" width="7" height="7" rx="1"/>'
    ),
# Send-to-back: an outlined square dropped behind a solid one (z-order down).
    'sendBack': svg(
        '<rect x="6.5" y="6.5" width="7" height="7" rx="1" fill="currentColor" '
        'stroke="none"/><rect x="2.5" y="2.5" width="7" height="7" rx="1"/>'
    ),
# Move-behind-text: a receded (dashed) shape with the text lines running in front.
    'behindText': svg(
        '<rect x="5.5" y="4" width="8" height="8" rx="1" stroke-dasharray="2.3 1.5"/>'
        '<path d="M2 6.5h10M2 9.5h8.5"/>'
    ),
# Move-in-front-of-text: a solid shape covering the text lines behind it.
    'inFrontText': svg(
        '<path d="M2 6.5h6M2 9.5h6"/><rect x="5.5" y="4" width="8" height="8" rx="1" '
        'fill="currentColor" stroke="none"/>'
    ),
    'sdtText': svg('<rect x="1.5" y="3.5" width="13" height="9" rx="1.5"/><path d="M5 6.2h6"/><path d="M8 6.2v4"/>'),
    'sdtCheckbox': svg('<rect x="1.5" y="3.5" width="13" height="9" rx="1.5"/><path d="M5.5 8l1.8 1.8L10.8 6"/>'),
    'sdtDropdown': svg(
        '<rect x="1.5" y="3.5" width="13" height="9" rx="1.5"/><path d="M10.5 3.5v9"/>'
        '<path d="M11.6 7l1.2 1.4L14 7"/><path d="M3.5 7h4.5"/>'
    ),
    'sdtDate': svg(
        '<rect x="2" y="3" width="12" height="11" rx="1.5"/><path d="M2 6.5h12"/><path '
        'd="M5 1.8v2.4M11 1.8v2.4"/><path d="M4.5 9.5h2M9.5 9.5h2M4.5 12h2"/>'
    ),
    'sdtRemove': svg(
        '<rect x="1.5" y="3.5" width="13" height="9" rx="1.5" stroke-dasharray="2.5 '
        '1.8"/><path d="M6 6l4 4M10 6l-4 4"/>'
    ),
    'sdtProps': svg('<rect x="1.5" y="3.5" width="13" height="9" rx="1.5"/><path d="M8 6.2v.2"/><path d="M8 8v2.3"/>'),
    'find': svg('<circle cx="7" cy="7" r="4.5"/><path d="M10.5 10.5 14 14"/>'),
    'stylePencil': svg('<path d="M3 13l.8-3L10.5 3.3a1.5 1.5 0 0 1 2.2 2.2L6 12.2 3 13z"/><path d="M9.5 4.5l2 2"/>'),
    'styleNew': svg('<path d="M8 3v10M3 8h10"/>'),
    'cut': svg(
        '<circle cx="4" cy="11.5" r="2"/><circle cx="12" cy="11.5" r="2"/><path '
        'd="M5.4 10.1 13 2.5M10.6 10.1 3 2.5"/>'
    ),
    'copy': svg('<rect x="5" y="5" width="8" height="9" rx="1"/><path d="M3 11V2.5h7"/>'),
    'paste': svg('<rect x="3" y="3" width="10" height="11" rx="1"/><path d="M5.5 3V2h5v1"/><path d="M6 3h4"/>'),
    'clearFormat': svg(
        '<path d="M5 13h7"/><path d="M9.5 3.5 6 13"/><path d="M3.5 3.5h8"/><path '
        'd="M11 9.5l3 3M14 9.5l-3 3"/>'
    ),
    'indentIncrease': filled(
        '<path d="M2 3.5h12v1.2H2zM6 6.7h8v1.2H6zM6 9.9h8v1.2H6zM2 13.1h12v1.2H2z" '
        'stroke="none"/><path d="M2 6.4l2.6 2.1L2 10.6z" stroke="none"/>'
    ),
    'indentDecrease': filled(
        '<path d="M2 3.5h12v1.2H2zM6 6.7h8v1.2H6zM6 9.9h8v1.2H6zM2 13.1h12v1.2H2z" '
        'stroke="none"/><path d="M4.6 6.4 2 8.5l2.6 2.1z" stroke="none"/>'
    ),
    'sort': svg('<path d="M4 3v10M2.3 11l1.7 2 1.7-2"/><path d="M8 4h6M8 7h4M8 10h2"/>'),
    'shading': svg(
        '<path d="M6 2.5 12.5 9 8 13.5a2 2 0 0 1-2.8 0L2.5 10.8a2 2 0 0 1 0-2.8z"/>'
        '<path d="M12.5 11.5c1 1.2 1.5 2 1.5 2.6a1.2 1.2 0 0 1-2.4 0c0-.6.5-1.4 '
        '1.4-2.6z" fill="currentColor" stroke="none"/>'
    ),
    'borders': svg('<rect x="2" y="2.5" width="12" height="11" rx=".5"/><path d="M2 8h12M8 2.5v11"/>'),
    'replace': svg('<path d="M2.5 4.5h7l-2-2M9.5 4.5l-2 2"/><path d="M13.5 11.5h-7l2-2M6.5 11.5l2 2"/>'),
    'select': svg(
        '<path d="M2.5 2.5h3M10.5 2.5h3M2.5 13.5h3M10.5 13.5h3M2.5 2.5v3M2.5 '
        '10.5v3M13.5 2.5v3M13.5 10.5v3"/><path d="M6.5 8h3M8 6.5v3"/>'
    ),
    'multilevel': filled(
        '<path d="M2 3.4h2v1.2H2zM5.5 3.4h8.5v1.2H5.5zM4 7.4h2v1.2H4zM7.5 '
        '7.4h6.5v1.2H7.5zM6 11.4h2v1.2H6zM9.5 11.4h4.5v1.2H9.5z" stroke="none"/>'
    ),
    'marks': svg('<path d="M11.5 3.5H7a2.5 2.5 0 0 0 0 5h1.5"/><path d="M9 3.5v9M11.5 3.5v9"/>'),
    'textEffects': svg(
        '<path d="M4 12.5 7 4l3 8.5M5 9.5h4"/><path d="M11.5 4.5l.7 1.4 1.4.2-1 1 .2 '
        '1.4-1.3-.7-1.3.7.2-1.4-1-1 1.4-.2z" fill="currentColor" stroke="none"/>'
    ),
    'outline': svg(
        '<rect x="2" y="2.5" width="12" height="11" rx="1"/><path d="M6 2.5v11"/><path '
        'd="M8 5.5h4M8 8h4M8 10.5h3"/>'
    ),
    'ruler': svg('<rect x="1.5" y="5" width="13" height="6" rx="1"/><path d="M4 5v2.2M6.5 5v3M9 5v2.2M11.5 5v3"/>'),
    'rulerV': svg('<rect x="5" y="1.5" width="6" height="13" rx="1"/><path d="M5 4h2.2M5 6.5h3M5 9h2.2M5 11.5h3"/>'),
    'grid': svg(
        '<rect x="2.5" y="2.5" width="11" height="11" rx="1"/><path d="M6 2.5v11M10 '
        '2.5v11M2.5 6h11M2.5 10h11"/>'
    ),
    'snap': svg('<path d="M4 2.5v5a4 4 0 0 0 8 0v-5"/><path d="M4 2.5h2.5v5M12 2.5H9.5v5"/>'),
    'trash': svg(
        '<path d="M3 4.5h10"/><path d="M5.5 4.5V3h5v1.5"/><path d="M4 4.5l.8 '
        '9h6.4l.8-9"/><path d="M6.5 7v4M9.5 7v4"/>'
    ),
    'filter': svg('<path d="M2.5 3.5h11l-4.2 5v4l-2.6 1.3v-5.3z"/>'),
    'symbol': svg('<path d="M2.5 13h4v-1.5a4.5 4.5 0 1 1 3 0V13h4"/>'),
    # Line and Page Breaks: two paragraph bars
    # linked so the pair cannot be split across a page.
    'keepNext': svg('<path d="M3 3h10M3 6h10M3 10h10M3 13h10"/><path d="M6.6 7.5h2.8"/>'),
    # A bracket clamping every line of one paragraph together.
    'keepLines': svg('<path d="M5 3H3.5v10H5"/><path d="M6.5 4.2h6M6.5 8h6M6.5 11.8h6"/>'),
    # Two full lines plus a dotted one: the widow/orphan held back.
    'widowControl': svg('<path d="M3 4h10M3 7.5h10"/><path d="M3 12h5" stroke-dasharray="2.2 1.6"/>'),
    # Picture Tools ▸ Crop: the two opposite
    # corner marks a crop drag grabs.
    'crop': svg('<path d="M1 5v10h10"/><path d="M5 1h10v10"/>'),
    'newDoc': svg('<path d="M3.5 2h6l3 3v9h-9z"/><path d="M9.5 2v3h3"/>'),
    'equation': svg('<path d="M3 4.5h10M5.8 4.5v7.5M10.2 4.5v6c0 1 .6 1.5 1.5 1.5"/>'),
    'goTo': svg('<path d="M3 8h9M8.5 4.5L12 8l-3.5 3.5"/><path d="M13.5 3.5v9"/>'),
    'wordCount': svg('<path d="M3 4h10M3 7.5h7M3 11h4"/><circle cx="11.5" cy="11" r="2.2"/>'),
    'dateTime': svg(
        '<rect x="2.5" y="3.5" width="11" height="10" rx="1.5"/><path d="M2.5 '
        '6.5h11M5.5 2v2.5M10.5 2v2.5"/>'
    ),
    'focusView': svg('<path d="M2.5 5.5v-3h3M13.5 5.5v-3h-3M2.5 10.5v3h3M13.5 10.5v3h-3"/>'),
    'home': svg('<path d="M2.5 7.5L8 2.8l5.5 4.7"/><path d="M4.2 6.8v6.2h2.6V9.8h2.4V13h2.6V6.8"/>'),
    'chevronUp': svg('<path d="M3.5 10.2 8 5.8l4.5 4.4"/>'),
    'chevronDown': svg('<path d="M3.5 5.8 8 10.2l4.5-4.4"/>'),
    'splitCells': svg(
        '<rect x="2" y="3" width="12" height="10" rx="1"/><path d="M8 3v10M5.5 '
        '8H3.8M4.6 7l-1 1 1 1M10.5 8h1.7M11.4 7l1 1-1 1"/>'
    ),
    'splitTable': svg(
        '<rect x="2" y="2" width="12" height="4.5" rx="0.8"/><rect x="2" y="9.5" '
        'width="12" height="4.5" rx="0.8"/><path d="M5 8h6"/>'
    ),
    'distributeRows': svg('<rect x="2.5" y="2.5" width="11" height="11" rx="1"/><path d="M2.5 6.2h11M2.5 9.8h11"/>'),
    'distributeCols': svg('<rect x="2.5" y="2.5" width="11" height="11" rx="1"/><path d="M6.2 2.5v11M9.8 2.5v11"/>'),
    'repeatHeader': svg(
        '<rect x="2.5" y="2.5" width="11" height="11" rx="1"/><path d="M2.5 5.8h11M2.5 '
        '9.5h11"/><rect x="3" y="3" width="10" height="2.4" fill="currentColor" '
        'stroke="none" opacity="0.35"/>'
    ),
    'convertToText': svg(
        '<rect x="2" y="3" width="6" height="10" rx="0.8"/><path d="M2 6.5h6M9.5 '
        '5h4.5M9.5 8h4.5M9.5 11h3.5"/>'
    ),
    'openLink': svg(
        '<path d="M9.5 2.5h4v4M13.5 2.5L7.5 8.5"/><path d="M12 9v3.5a1 1 0 0 1-1 '
        '1H3.5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1H7"/>'
    ),
    'removeLink': svg(
        '<path d="M6.5 9.5l3-3M3 3l10 10"/><path d="M7.5 4.8l1.2-1.2a2.5 2.5 0 0 1 3.5 '
        '3.5L11 8.3M8.5 11.2l-1.2 1.2a2.5 2.5 0 0 1-3.5-3.5L5 7.7"/>'
    ),
    'plus': svg('<path d="M8 3v10M3 8h10"/>'),
    'minus': svg('<path d="M3 8h10"/>'),
    'zoomIn': svg(
        '<circle cx="7" cy="7" r="4.5"/><path d="M10.5 10.5l3 3M7 4.8v4.4M4.8 7h4.4"/>'
    ),
    'zoomOut': svg(
        '<circle cx="7" cy="7" r="4.5"/><path d="M10.5 10.5l3 3M4.8 7h4.4"/>'
    ),
    'check': svg('<path d="M3.2 8.4L6.4 11.6L12.8 4.8"/>'),
    'shield': svg(
        '<path d="M8 2l5 2v3.7c0 3.2-2.1 5.4-5 6.3-2.9-.9-5-3.1-5-6.3V4l5-2z"/>'
        '<path d="M5.8 8.2l1.6 1.6 3-3.2"/>'
    ),
    'bug': svg(
        '<rect x="5" y="5" width="6" height="7" rx="3"/>'
        '<path d="M6 5a2 2 0 0 1 4 0M2.5 7.5H5M11 7.5h2.5M3 11l2-1M11 10l2 1M3 4.5l2 1.2M13 4.5l-2 1.2"/>'
    ),
    'github': svg(
        '<path fill="currentColor" stroke="none" '
        'd="M8 1.5a6.5 6.5 0 0 0-2.06 12.67c.33.06.45-.14.45-.31v-1.1c-1.82.4-2.2-.87-2.2-.87'
        '-.3-.76-.73-.96-.73-.96-.6-.4.04-.4.04-.4.66.05 1 .68 1 .68.59 1 1.54.72 1.92.55'
        '.06-.42.23-.71.42-.88-1.45-.16-2.98-.73-2.98-3.23 0-.71.26-1.3.68-1.76'
        '-.07-.16-.29-.83.06-1.73 0 0 .55-.18 1.8.67a6.3 6.3 0 0 1 3.28 0c1.25-.85 1.8-.67 1.8-.67'
        '.35.9.13 1.57.06 1.73.42.46.68 1.05.68 1.76 0 2.51-1.53 3.07-2.99 3.23'
        '.23.2.44.6.44 1.2v1.78c0 .17.12.38.45.31A6.5 6.5 0 0 0 8 1.5z"/>'
    ),
    'externalLink': svg(
        '<path d="M9.5 2.5h4v4M13.5 2.5L7.5 8.5"/>'
        '<path d="M12 9v3.5a1 1 0 0 1-1 1H3.5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1H7"/>'
    ),
    'close': svg('<path d="M4 4l8 8M12 4l-8 8"/>'),
    'chart': svg(
        '<path d="M2.5 13.5h11"/><rect x="3.2" y="7.8" width="2.2" height="5.7" rx=".4"/>'
        '<rect x="6.9" y="4.2" width="2.2" height="9.3" rx=".4"/>'
        '<rect x="10.6" y="6" width="2.2" height="7.5" rx=".4"/>'
    ),
    'diagram': svg(
        '<rect x="5.5" y="2" width="5" height="3.2" rx=".7"/>'
        '<rect x="1.8" y="10.5" width="4.4" height="3.2" rx=".7"/>'
        '<rect x="9.8" y="10.5" width="4.4" height="3.2" rx=".7"/>'
        '<path d="M8 5.2v2.6M4 10.5V7.8h8v2.7"/>'
    ),
    'play': svg('<polygon points="5,3 13,8 5,13" fill="currentColor" stroke="none"/>'),
    'pause': svg(
        '<rect x="4" y="3" width="2.8" height="10" rx=".6" fill="currentColor" stroke="none"/>'
        '<rect x="9.2" y="3" width="2.8" height="10" rx=".6" fill="currentColor" stroke="none"/>'
    ),
    'skipPrev': svg(
        '<path d="M4 3.5v9"/>'
        '<polygon points="12.5,3.5 6,8 12.5,12.5" fill="currentColor" stroke="none"/>'
    ),
    'skipNext': svg(
        '<path d="M12 3.5v9"/>'
        '<polygon points="3.5,3.5 10,8 3.5,12.5" fill="currentColor" stroke="none"/>'
    ),
    'readAloud': svg(
        '<path d="M2.5 6.2h2.6L8.5 3.5v9L5.1 9.8H2.5z"/>'
        '<path d="M11 5.6a3.2 3.2 0 0 1 0 4.8M12.9 3.8a5.6 5.6 0 0 1 0 8.4"/>'
    ),
}

IconName = Literal[
    "settings",
    "bookmark",
    "comment",
    "undo",
    "redo",
    "painter",
    "open",
    "save",
    "link",
    "share",
    "activity",
    "devtools",
    "highlight",
    "bullets",
    "numbering",
    "alignLeft",
    "alignCenter",
    "alignRight",
    "alignJustify",
    "lineSpacing",
    "image",
    "rotate",
    "shapes",
    "shapeRect",
    "shapeRoundRect",
    "shapeEllipse",
    "shapeTriangle",
    "shapeDiamond",
    "shapeRightArrow",
    "shapeLeftArrow",
    "shapeLine",
    "shapePentagon",
    "shapeHexagon",
    "shapeStar5",
    "shapeParallelogram",
    "shapeTrapezoid",
    "shapeUpArrow",
    "shapeDownArrow",
    "shapeTextBox",
    "group",
    "ungroup",
    "shapeFill",
    "table",
    "pageBreak",
    "sectionBreak",
    "columns",
    "toc",
    "organizePages",
    "pageSetup",
    "tocRefresh",
    "rowAbove",
    "rowBelow",
    "colLeft",
    "colRight",
    "deleteRow",
    "deleteCol",
    "deleteTable",
    "mergeCells",
    "unmergeCells",
    "wrapSquare",
    "wrapInline",
    "bringFront",
    "sendBack",
    "behindText",
    "inFrontText",
    "sdtText",
    "sdtCheckbox",
    "sdtDropdown",
    "sdtDate",
    "sdtRemove",
    "sdtProps",
    "find",
    "stylePencil",
    "styleNew",
    "cut",
    "copy",
    "paste",
    "clearFormat",
    "indentIncrease",
    "indentDecrease",
    "sort",
    "shading",
    "borders",
    "replace",
    "select",
    "multilevel",
    "marks",
    "textEffects",
    "outline",
    "ruler",
    "rulerV",
    "grid",
    "snap",
    "trash",
    "filter",
    "symbol",
    "keepNext",
    "keepLines",
    "widowControl",
    "crop",
    "newDoc",
    "equation",
    "goTo",
    "wordCount",
    "dateTime",
    "focusView",
    "home",
    "chevronUp",
    "chevronDown",
    "splitCells",
    "splitTable",
    "distributeRows",
    "distributeCols",
    "repeatHeader",
    "convertToText",
    "openLink",
    "removeLink",
    "plus",
    "minus",
    "zoomIn",
    "zoomOut",
    "check",
    "shield",
    "bug",
    "github",
    "externalLink",
    "close",
    "chart",
    "diagram",
    "play",
    "pause",
    "skipPrev",
    "skipNext",
    "readAloud",
]
