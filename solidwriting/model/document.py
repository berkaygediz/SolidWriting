# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The document model root and its block tree."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, Literal

from unified_libs.ooxml.chart_writer import ChartPayload
from unified_libs.ooxml.diagrams import DiagramPayload
from unified_libs.ooxml.shapes import (
    PathClose,
    PathCubicBezierTo,
    PathLineTo,
    PathMoveTo,
    ShapePath,
    ShapePathSegment,
)

from solidwriting.model.missing import MISSING, MissingType
from solidwriting.model.units import pt_to_px
from solidwriting.model.versioned_dict import VersionedDict

if TYPE_CHECKING:
    from unified_libs.math.math_ast import MathEquation

    from solidwriting.model.lists import ListDefinition
    from solidwriting.model.position import DocPosition
    from solidwriting.model.sdt import SdtProps
    from solidwriting.model.stylesheet import Stylesheet
    from solidwriting.model.table_styles import TableStyle

__all__ = [
    "SOFT_LINE_BREAK",
    "UnderlineStyle",
    "EmphasisMark",
    "CombineBrackets",
    "RunLang",
    "EastAsianLayout",
    "SymbolGlyph",
    "CharStyle",
    "ParaListRef",
    "SectionBreak",
    "TocEntry",
    "TabAlign",
    "TabLeader",
    "TabStop",
    "TAB_POS_EPS_PX",
    "TAB_POS_MIN_PX",
    "TAB_POS_MAX_PX",
    "MAX_TAB_STOPS",
    "ParaBorders",
    "AUTO_PARA_SPACING_PX",
    "ParaStyle",
    "Run",
    "Paragraph",
    "ImageCrop",
    "ImageAnchor",
    "DrawingId",
    "InlineImage",
    "ImageBlock",
    "ChartPayload",
    "DiagramPayload",
    "ShapePreset",
    "ShapeDash",
    "PathMoveTo",
    "PathLineTo",
    "PathCubicBezierTo",
    "PathClose",
    "ShapePathSegment",
    "ShapePath",
    "ShapeTextBody",
    "ShapeFillSolid",
    "ShapeFillNone",
    "ShapeFill",
    "ShapeStrokeSolid",
    "ShapeStrokeNone",
    "ShapeStroke",
    "ShapeGeometry",
    "ShapeGroupChild",
    "ShapeGroup",
    "ShapeBlock",
    "CellBorder",
    "CellBorders",
    "TableBorders",
    "CellMargin",
    "CellPreferredWidth",
    "TableCell",
    "RowHeight",
    "RowProps",
    "TableRow",
    "TableCondOverrides",
    "TableFloat",
    "TablePreferredWidth",
    "TableBlock",
    "EquationBlock",
    "CustomBlock",
    "Block",
    "PageNumFmt",
    "IfOp",
    "FieldSpecPage",
    "FieldSpecNumPages",
    "FieldSpecDate",
    "FieldSpecTime",
    "FieldSpecIf",
    "FieldSpecRef",
    "FieldSpecPageRef",
    "FieldSpecFormula",
    "FieldSpec",
    "FieldDef",
    "BandContainer",
    "BAND_CONTAINERS",
    "ColumnEntry",
    "ColumnsSpec",
    "PageBorderEdge",
    "PageBorders",
    "SectionBreakType",
    "LineNumbering",
    "SectionPatch",
    "PageMargins",
    "SectionProps",
    "CompatSetting",
    "DocProperties",
    "Document",
    "BookmarkRange",
    "CommentDef",
    "RevisionDef",
    "Watermark",
]


# Model text uses a Unicode line separator for an explicit inline line break.
# A literal LF remains ordinary whitespace in normal white-space mode.
SOFT_LINE_BREAK: Final = "\u2028"

# ---------------------------------------------------------------------------
# Literal unions

UnderlineStyle = Literal[
    "single", "double", "thick", "dotted", "dash", "dotDash", "dotDotDash", "wave"
]
EmphasisMark = Literal["dot", "comma", "circle", "underDot"]
# w:eastAsianLayout/@w:combineBrackets (ST_CombineBrackets) - brackets for a
# two-lines-in-one box.
CombineBrackets = Literal["none", "round", "square", "angle", "curly"]
TabAlign = Literal["left", "center", "right", "decimal"]
TabLeader = Literal["none", "dot", "dash", "underscore"]
SectionBreakType = Literal["nextPage", "evenPage", "oddPage", "continuous", "nextColumn"]
PageNumFmt = Literal["arabic", "roman", "Roman", "alpha", "Alpha"]
IfOp = Literal["=", "<>", "<", ">", "<=", ">="]
BandContainer = Literal[
    "header", "footer", "headerFirst", "headerEven", "footerFirst", "footerEven"
]


@dataclass(frozen=True, slots=True)
class RunLang:

    # w:lang/@w:val - Latin/Western language (BCP-47, e.g. "en-US").
    val: str | None = None
    # w:lang/@w:eastAsia - East-Asian language.
    east_asia: str | None = None
    # w:lang/@w:bidi - complex-script (bidi) language.
    bidi: str | None = None


@dataclass(frozen=True, slots=True)
class EastAsianLayout:

    # w:eastAsianLayout - East-Asian run typography (two-lines-in-one / horizontal
    # text in a vertical line), kept verbatim per attribute. Layout does not apply
    # it; each attribute is None when the source does not state it.
    # w:eastAsianLayout/@w:id - run id (xsd:int).
    id: int | None = None
    # w:eastAsianLayout/@w:combine - show the run as two lines in one (warichu).
    combine: bool | None = None
    # w:eastAsianLayout/@w:combineBrackets - bracket style for warichu.
    combine_brackets: CombineBrackets | None = None
    # w:eastAsianLayout/@w:vert - show the run horizontal-in-vertical (tate-chu-yoko).
    vert: bool | None = None
    # w:eastAsianLayout/@w:vertCompress - compress tate-chu-yoko to the line height.
    vert_compress: bool | None = None


@dataclass(frozen=True, slots=True)
class SymbolGlyph:

    font: str
    # UPPER-CASE hex code point OOXML stores (usually Private-Use, e.g. "F0E0").
    char: str


@dataclass(frozen=True, slots=True)
class CellBorder:

    color: str
    # Line width in px (OOXML w:sz is eighths of a point → px).
    width_px: float
    # Default "single". "none" is expressed by omitting the edge entirely.
    style: Literal["single", "double", "dashed", "dotted"] | None = None
    # Paragraph border clearance (w:space in points). None leaves the
    # clearance unspecified; zero explicitly requests no gap.
    space_px: float | None = None


@dataclass(frozen=True, slots=True)
class CharStyle:

    font_family: str
    font_size_px: float
    bold: bool
    italic: bool
    underline: bool
    strikethrough: bool
    color: str
    # OOXML w:rFonts/@w:cs - complex-script typeface; layout/paint use font_family.
    font_family_complex_script: str | None = None
    # OOXML w:rFonts/@w:eastAsia - CJK typeface; layout/paint use font_family.
    font_family_east_asia: str | None = None
    # Proofing/typographic language (w:lang) - round-trip only; absent = inherit.
    lang: RunLang | None = None
    # Underline style (w:u/@w:val) - only when underline; absent ⇒ "single".
    underline_style: UnderlineStyle | None = None
    # Explicit underline color; absent ⇒ the run's text color (OOXML's "auto").
    underline_color: str | None = None
    # Hidden text (w:vanish): never laid out/painted/reachable, survives Select-All→Delete.
    hidden: bool | None = None
    # Proofing and web-view metadata; neither changes the paginated display.
    no_proof: bool | None = None
    web_hidden: bool | None = None
    # East-Asian run typography (w:eastAsianLayout); round-trip only.
    east_asian_layout: EastAsianLayout | None = None
    letter_spacing_px: float | None = None
    # Background highlight (OOXML's text highlight). None = absent/inherited.
    highlight_color: str | None = None
    # Explicit "no highlight" override (w:highlight w:val="none", ):
    # clears a style highlight; ignored when highlight_color is set.
    highlight_cleared: bool | None = None
    # Sub/superscript: measured at 0.65× size, baseline-shifted at paint time.
    vertical_align: Literal["sub", "super"] | None = None
    # Hyperlink target; linked runs paint blue+underlined, Ctrl+click opens.
    link: str | None = None
    # Footnote reference: this run IS the marker; points into Document.footnotes.
    footnote_ref: str | None = None
    # Endnote reference: like footnote_ref but the body lives in Document.endnotes.
    endnote_ref: str | None = None
    # Inline content-control ancestry (w:sdt), outermost→innermost. Treat as
    # IMMUTABLE (always replace, never mutate); None (never ()) = no control.
    sdt_path: tuple[str, ...] | None = None
    # Inline-field membership: contiguous runs sharing a field_id are one field's RESULT.
    field_id: str | None = None
    # Character-style reference (w:rStyle) - reference only; formatting stays concrete.
    char_style_id: str | None = None
    # Inline equation payload (inline m:oMath) - a single U+FFFC in `text`.
    equation: MathEquation | None = None
    # Inline image payload - the run consists of one U+FFFC.
    inline_image: InlineImage | None = None
    # Explicit right-to-left run (w:rPr/w:rtl); absent = resolve from characters.
    rtl: bool | None = None
    # Double strikethrough (w:dstrike) - independent of `strikethrough`.
    double_strikethrough: bool | None = None
    # Baseline raise/lower in px (w:position, signed); POSITIVE raises.
    position_px: float | None = None
    # Kerning threshold in px (w:kern); absent = no explicit threshold.
    kerning_min_px: float | None = None
    # OpenType ligatures mode (w14:ligatures/@w14:val); absent = default.
    ligatures: str | None = None
    # Character width scaling % (w:w, 1..600; 100 = normal). Absent = 100.
    width_scale_pct: float | None = None
    # Emphasis marks over each character (w:em). Absent = none.
    emphasis_mark: EmphasisMark | None = None
    # Outlined text effect (w:outline) - degrades to normal text in paint.
    outline: bool | None = None
    # Drop-shadow text effect (w:shadow) - degrades to normal text.
    shadow: bool | None = None
    # Embossed text effect (w:emboss) - degrades to normal text.
    emboss: bool | None = None
    # Imprinted/engraved text effect (w:imprint) - degrades to normal text.
    imprint: bool | None = None
    # Run border box (w:bdr) - reuses the table CellBorder value type.
    run_border: CellBorder | None = None
    # Fit-text target width in px (w:fitText); degrades to natural width.
    fit_text_px: float | None = None
    # All-caps display (w:caps) - model text unchanged, painters uppercase.
    caps: bool | None = None
    # Small capitals (w:smallCaps) - takes precedence over `caps` when both set.
    small_caps: bool | None = None
    # Run-level w:snapToGrid; OOXML default ON, explicit False opts out. Absent = ON.
    snap_to_grid: bool | None = None
    # Symbol-font glyph (w:sym); fontFamily is set to `font` on import.
    symbol: SymbolGlyph | None = None
    # Format revision (w:rPrChange) - the PREVIOUS w:rPr, held verbatim as the
    # serialized subtree and re-emitted unchanged on export. Round-trip only,
    # and verbatim rather than typed for the same reason as
    # ``ParaStyle.para_change_xml``: OOXML records only what it changed.
    run_change_xml: str | None = None
    # Complex-script font size (w:szCs) - only when it differs from `font_size_px`;
    # absent = export re-emits the Latin size, like OOXML does.
    font_size_cs_px: float | None = None
    # Complex-script bold (w:bCs) - independent of `bold`; absent = OOXML default False.
    bold_cs: bool | None = None
    # Complex-script italic (w:iCs) - independent of `italic`; absent = OOXML default False.
    italic_cs: bool | None = None
    # Japanese/Chinese ruby annotation (w:ruby) - kept VERBATIM as the serialized
    # subtree and re-emitted unchanged on export. The layout engine has no ruby
    # inline yet; the annotation structure round-trips instead of dissolving.
    ruby_xml: str | None = None
    # VML horizontal rule (w:pict wrapping a v:shape element with o:hr="t") -
    # kept VERBATIM as the serialized subtree and re-emitted unchanged on
    # export. Not modeled or painted; the run takes no layout space. OOXML is
    # the ground truth for how the rule looks.
    pict_xml: str | None = None


@dataclass(frozen=True, slots=True)
class ParaListRef:

    list_id: str
    # Level 0..8.
    level: int
    # ``w:numberingChange``: the list marker BEFORE a tracked renumbering, kept
    # as a verbatim XML subtree - same rule as ``ParaStyle.para_change_xml``.
    numbering_change_xml: str | None = None


@dataclass(frozen=True, slots=True)
class TocEntry:

    target_id: str
    level: int


@dataclass(frozen=True, slots=True)
class TabStop:

    # Position from the start content edge, after the start indent.
    pos_px: float
    # Text alignment at the stop (absent = "left").
    align: TabAlign | None = None
    # Filler drawn from the previous content to the stop (absent = "none").
    leader: TabLeader | None = None
    # Explicit clear (w:tab w:val="clear") - removes an inherited stop.
    cleared: bool | None = None


# Tab stops are stored in px, but OOXML states its tolerances and its
# limits in points (a half-point epsilon and a 1584-point bound). Convert once here so
# the command, the Tabs dialog and the ruler all share ONE tolerance - the
# reference deliberately replaced four hardcoded ``0.5``s with this constant.
TAB_POS_EPS_PX: Final[float] = pt_to_px(0.5)
# ``para.tabs`` clamps the document's default interval into [1, 1584] points.
TAB_POS_MIN_PX: Final[float] = pt_to_px(1.0)
TAB_POS_MAX_PX: Final[float] = pt_to_px(1584.0)
# A paragraph keeps at most this many stops.
MAX_TAB_STOPS: Final[int] = 64


@dataclass(frozen=True, slots=True)
class ParaBorders:

    top: CellBorder | None = None
    right: CellBorder | None = None
    bottom: CellBorder | None = None
    left: CellBorder | None = None
    # Inter-paragraph rule (drawn like an inner bottom edge).
    between: CellBorder | None = None


AUTO_PARA_SPACING_PX: Final[float] = 14.0


@dataclass(frozen=True, slots=True)
class ParaStyle:

    align: Literal["left", "center", "right", "justify"]
    # Multiplier (used when line_rule is absent/"auto").
    line_height: float
    space_before_px: float
    space_after_px: float
    indent_first_line_px: float
    indent_left_px: float
    # Base writing direction (w:pPr/w:bidi). Absent = "ltr".
    direction: Literal["ltr", "rtl"] | None = None
    # Fixed line-spacing rule (w:lineRule). Absent = line_height is a multiplier.
    line_rule: Literal["exact", "atLeast"] | None = None
    # Fixed line height in px - meaningful only alongside line_rule.
    line_height_px: float | None = None
    # OOXML's automatic paragraph spacing (w:beforeAutospacing) - export-only flags;
    # space_before_px/space_after_px hold the BAKED auto value.
    space_before_auto: bool | None = None
    space_after_auto: bool | None = None
    # Right-edge indent (w:ind/@w:right|@w:end). Absent = 0.
    indent_right_px: float | None = None
    # Never leave this block as the last on a page (headings).
    keep_with_next: bool | None = None
    # Never split this paragraph across pages/columns (w:keepLines).
    keep_lines_together: bool | None = None
    # Suppress before/after spacing between SAME-style paragraphs (w:contextualSpacing).
    contextual_spacing: bool | None = None
    # This paragraph starts a new page (Ctrl+Enter; w:page_break_before).
    page_break_before: bool | None = None
    # List membership (w:numPr): definition ref + level 0..8. Explicitly optional
    # so a setParaStyle patch can REMOVE it.
    list: ParaListRef | None = None
    # Explicit "remove numbering" override (w:numId w:val="0", ):
    # distinct from absent `list` so the opt-out survives a round-trip.
    # Ignored when `list` is set.
    list_cleared: bool | None = None
    # Resolved through the Stylesheet cascade, e.g. "heading1".
    named_style: str | None = None
    # Effective outline level (w:outlineLvl), 0-8 = TOC levels 1-9. Absent = body text.
    outline_level: int | None = None
    # This paragraph ENDS a section; `props` describes the section being terminated.
    section_break: SectionBreak | None = None
    # Ctrl+Shift+Enter: start the next newspaper column (no-op when single-column).
    column_break_before: bool | None = None
    # TOC entry pointing at a heading; page number is PAINT-ONLY (never stored).
    toc_entry: TocEntry | None = None
    # Explicit tab stops (w:tabs), sorted by pos_px.
    tab_stops: tuple[TabStop, ...] | None = None
    # Paragraph borders (w:pBdr). Absent edges draw no line. None = absent/inherit.
    borders: ParaBorders | None = None
    # Explicit "no border box" override (empty w:pBdr, ) - distinct from
    # absent `borders`; ignored when `borders` has edges.
    borders_cleared: bool | None = None
    shading: str | None = None
    # Explicit "no shading" override (w:shd w:val="clear", ) - ignored
    # when `shading` is set (a concrete fill wins).
    shading_cleared: bool | None = None
    # Widow/orphan control (w:widowControl). OOXML default ON; absent = ON.
    widow_control: bool | None = None
    # Exclude this paragraph from line numbering (w:suppressLineNumbers). Absent = off.
    suppress_line_numbers: bool | None = None
    # Glyph vertical alignment on each line (w:textAlignment); "baseline" == absent.
    text_alignment: Literal["top", "center", "bottom", "baseline"] | None = None
    # Mirrored indents for facing-page layouts (w:mirrorIndents). Absent = off.
    mirror_indents: bool | None = None
    # Auto-adjust the right indent to the document grid (w:adjustRightInd). Absent = off.
    adjust_right_ind: bool | None = None
    # Paragraph-level w:snapToGrid (inter-line grid adherence); absent = default ON.
    snap_to_grid: bool | None = None
    # Format revision (w:pPrChange) - the PREVIOUS w:pPr, held verbatim as the
    # serialized subtree and re-emitted unchanged on export. It is round-trip
    # only (no layout effect), and it has to be verbatim rather than a typed
    # structure because OOXML writes only the properties it actually changed:
    # decoding the rest would be inventing defaults the file never stated.
    para_change_xml: str | None = None
    # Disable automatic hyphenation (w:suppressAutoHyphens). Absent = off.
    suppress_auto_hyphens: bool | None = None
    # Kinsoku shori toggle (w:kinsoku); absent = default ON (round-trips only).
    kinsoku: bool | None = None
    # Instruction-only paragraph (field code begin..separate with no result
    # text) - layout skips it so the field's own code takes no line
    #.
    mark_hidden: bool | None = None
    # Allow punctuation to hang past the right margin (w:overflowPunct); absent = ON.
    overflow_punct: bool | None = None
    # Allow a Latin word to break at ANY character (w:wordWrap); absent = ON.
    word_wrap: bool | None = None
    # Compress punctuation at line start (w:topLinePunct). Absent = off.
    top_line_punct: bool | None = None
    # Auto spacing between East-Asian and Latin text (w:autoSpaceDE); absent = ON.
    auto_space_de: bool | None = None
    # Auto spacing between East-Asian text and numbers (w:autoSpaceDN); absent = ON.
    auto_space_dn: bool | None = None


@dataclass(frozen=True, slots=True)
class SectionBreak:

    # OOXML w:sectPr/w:type of the FOLLOWING section.
    type: SectionBreakType
    # Describes the section being terminated.
    props: SectionPatch


@dataclass(frozen=True, slots=True, weakref_slot=True)
class Run:
    """
    ``weakref_slot`` supports the table-style provenance cache.
    """

    text: str
    style: CharStyle


@dataclass(frozen=True, slots=True, weakref_slot=True)
class Paragraph:
    """
    ``weakref_slot`` supports the table-style provenance cache.
    """

    # Stable - layout cache & undo key on this, never on index.
    id: str
    # Bumped by ops; invalidates the prepare cache.
    revision: int
    runs: tuple[Run, ...]
    style: ParaStyle
    kind: Literal["paragraph"] = "paragraph"
    # Block-level field result membership (Document.fields); absent = ordinary content.
    field_id: str | None = None
    # Block-level content-control ancestry (w:sdt), outer→inner. Treat as IMMUTABLE;
    # None (never ()) = not in a control.
    sdt_path: tuple[str, ...] | None = None
    # OOXML's persistent paragraph identity (w14:paraId) - 8 hex digits; absent on new.
    para_id: str | None = None
    # Companion to para_id (w14:textId).
    text_id: str | None = None


@dataclass(frozen=True, slots=True)
class ImageCrop:

    # Each a 0..1 fraction of the source image trimmed off that edge.
    left: float
    top: float
    right: float
    bottom: float


@dataclass(frozen=True, slots=True)
class ImageAnchor:

    behind: bool
    offset_x_px: float
    offset_y_px: float
    rel_from_h: Literal[
        "page", "margin", "column", "leftMargin", "rightMargin", "character"
    ]
    rel_from_v: Literal["page", "margin", "paragraph", "line", "topMargin", "bottomMargin"]
    decorative: bool | None = None
    # Stacking order among anchored images in the SAME layer; higher paints on top.
    z: int | None = None
    # wp:positionH/@wp:align - OOXML writes EITHER this or the offset, never
    # both. Kept apart from ImageBlock.align because that slot doubles as the
    # paragraph alignment when no anchor align was written; only THIS one may
    # reposition the box inside its reference frame.
    align: Literal["left", "right", "center"] | None = None
    # wp:positionV/@wp:align (or VML mso-position-vertical) - the vertical twin
    # of `align`: OOXML centers a full-page picture watermark inside the MARGIN
    # frame (reference engine: Left/Top = -999995 = wdShapeCenter, relH/relV = margin),
    # which lands it at the page top, not at the header distance.
    valign: Literal["top", "center", "bottom"] | None = None


@dataclass(frozen=True, slots=True)
class DrawingId:

    anchor_id: str | None = None
    edit_id: str | None = None


@dataclass(frozen=True, slots=True)
class InlineImage:
    """Image data for a single inline object replacement character."""

    src: str
    width_px: float
    height_px: float
    media_id: str | None = None
    external_src: str | None = None
    svg_src: str | None = None
    svg_media_id: str | None = None
    alt_text: str | None = None
    crop: ImageCrop | None = None
    rotation: float | None = None
    drawing_id: DrawingId | None = None


@dataclass(frozen=True, slots=True)
class ImageBlock:

    id: str
    revision: int
    # Runtime image URL (session-local sw-image: or data:); not portable - persistence
    # addresses bytes by `media_id` and rehydrates `src` on load.
    src: str
    width_px: float
    height_px: float
    align: Literal["left", "center", "right"]
    kind: Literal["image"] = "image"
    # Content address of the image bytes (sha256 hex) - the portable handle.
    media_id: str | None = None
    # "Link to File" target URL (a:blip r:link) - the portable handle for linked images.
    external_src: str | None = None
    crop: ImageCrop | None = None
    # Clockwise rotation in degrees - paint-only, occupies its axis-aligned box.
    rotation: float | None = None
    # "block": occupies vertical space; "square": text wraps around it.
    # None is retained for older/synthetic snapshots with unspecified flow.
    # Orthogonal to `anchor`: an anchored object may still wrap (wp:anchor +
    # wp:wrapSquare), and an unanchored one floats at its flow position.
    wrap: Literal["block", "square"] | None = None
    anchor: ImageAnchor | None = None
    field_id: str | None = None
    sdt_path: tuple[str, ...] | None = None
    # OOXML's persistent drawing identity (wp14:anchorId/editId); absent = new image.
    drawing_id: DrawingId | None = None
    # Verbatim `wp:wrap*` child of `wp:anchor`; writer re-emits it so wrap
    # sides/polygons survive the round trip. Paint behavior keys off `wrap`.
    wrap_xml: str | None = None
    # Optional vector companion to the displayed fallback image. The source is
    # session-local; svg_media_id is the portable content address.
    svg_src: str | None = None
    svg_media_id: str | None = None
    alt_text: str | None = None


ShapePreset = Literal[
    "rect",
    "roundRect",
    "ellipse",
    "triangle",
    "diamond",
    "rightArrow",
    "leftArrow",
    "line",
    "pentagon",
    "hexagon",
    "star5",
    "parallelogram",
    "trapezoid",
    "upArrow",
    "downArrow",
]
ShapeDash = Literal["solid", "dash", "dot", "dashDot", "lgDash"]


@dataclass(frozen=True, slots=True)
class ShapeTextBody:

    blocks: tuple[Paragraph, ...]
    vertical_anchor: Literal["t", "ctr", "b"] = "ctr"
    insets_px: tuple[float | None, float | None, float | None, float | None] | None = None
    #: ``a:spAutoFit`` - resize the shape box to fit its text when laying out.
    auto_fit: bool = False
    #: ``wps:bodyPr@wrap="none"`` - the text body never wraps to the box width.
    wrap_none: bool = False


@dataclass(frozen=True, slots=True)
class ShapeFillSolid:

    color: str


@dataclass(frozen=True, slots=True)
class ShapeFillNone:

    none: Literal[True] = True


ShapeFill = ShapeFillSolid | ShapeFillNone


@dataclass(frozen=True, slots=True)
class ShapeStrokeSolid:

    color: str
    width_pt: float
    dash: ShapeDash | None = None


@dataclass(frozen=True, slots=True)
class ShapeStrokeNone:

    none: Literal[True] = True


ShapeStroke = ShapeStrokeSolid | ShapeStrokeNone


@dataclass(frozen=True, slots=True)
class ShapeGeometry:

    preset: ShapePreset
    # a:avLst guide values (name → number) verbatim; absent = preset defaults.
    # Copy-on-construct; treat as immutable.
    adjust: dict[str, float] | None = None
    # Freeform path (a:custGeom) - when set, painters/export ignore the preset.
    custom: ShapePath | None = None

    def __post_init__(self) -> None:
        if self.adjust is not None:
            object.__setattr__(self, "adjust", VersionedDict(self.adjust))


@dataclass(frozen=True, slots=True)
class ShapeGroupChild:

    # a:off x/y in the child coordinate space (px).
    x_px: float
    y_px: float
    # The member drawing - leaf shape, or nested group when its own `group` is set.
    shape: ShapeBlock


@dataclass(frozen=True, slots=True)
class ShapeGroup:

    # The member drawings, in the child coordinate space (paint/z order).
    children: tuple[ShapeGroupChild, ...]
    # a:chOff - the origin of the child coordinate space (px).
    child_offset_x_px: float
    child_offset_y_px: float
    # a:chExt - the extent of the child coordinate space (px).
    child_extent_x_px: float
    child_extent_y_px: float


@dataclass(frozen=True, slots=True)
class ShapeBlock:

    id: str
    revision: int
    geometry: ShapeGeometry
    # The single layout lever - the box the path is drawn into.
    width_px: float
    height_px: float
    align: Literal["left", "center", "right"]
    kind: Literal["shape"] = "shape"
    # GROUP container (wpg:wgp): draws children under the group transform instead
    # of `geometry`'s path; geometry.preset stays set but is not painted.
    group: ShapeGroup | None = None
    # Interior fill; absent ⇒ theme-neutral default.
    fill: ShapeFill | None = None
    # Outline; absent ⇒ default outline.
    stroke: ShapeStroke | None = None
    # Text box body (wps:txbx), laid out read-only inside the shape box.
    text: ShapeTextBody | None = None
    # Clockwise rotation in degrees (a:xfrm@rot). Absent ⇒ no rotation.
    rotation: float | None = None
    # "block" (default) / "square" (text wraps). Orthogonal to `anchor`, exactly
    # as wp:wrapSquare is to wp:anchor in OOXML.
    wrap: Literal["block", "square"] | None = None
    # Absolutely-positioned anchored shape (wp:anchor); reuses ImageBlock.anchor.
    anchor: ImageAnchor | None = None
    # OOXML's persistent drawing identity (wp14:anchorId/editId).
    drawing_id: DrawingId | None = None
    field_id: str | None = None
    sdt_path: tuple[str, ...] | None = None
    # Verbatim `wp:wrap*` child of `wp:anchor`; writer re-emits it so wrap
    # sides/polygons survive the round trip. Paint behavior keys off `wrap`.
    wrap_xml: str | None = None
    # Verbatim `<a:gradFill>` / `<a:pattFill>` child of a:spPr. Capture-only;
    # the painter does not render it yet. Mutually exclusive with `fill` -
    # when this is set, `fill` is None.
    fill_extra_xml: str | None = None
    # Verbatim `<a:effectLst>` / `<a:effectDag>` child of a:spPr. Capture-only;
    # no effect rendering yet. Emitted after a:ln by the writer.
    effect_extra_xml: str | None = None
    # Picture fill (`<a:blipFill>`) painting the shape's interior from an
    # embedded image part. Only the plain stretch/fillRect form is rendered;
    # other fill modes remain captured without paint semantics.
    # `fill_image_src` is the session-local URL of the bytes; `fill_image_media_id`
    # is the portable content address (sha256 hex). Export rebuilds the
    # `a:blipFill` with a fresh relationship id - the source's rId is not kept.
    # Mutually exclusive with `fill` and `fill_extra_xml`.
    fill_image_src: str | None = None
    fill_image_media_id: str | None = None
    # The source fill is exactly `<a:stretch><a:fillRect/></a:stretch>`, with
    # no `<a:srcRect>` or `<a:tile>`. Cropping and tiling are not modeled.
    fill_image_stretch: bool = False
    # Explicit vertical flow margins from an enclosing inline paragraph (e.g.
    # ODF as-char custom shapes); when set, layout uses them instead of the
    # generic atomic gap.
    space_before_px: float | None = None
    space_after_px: float | None = None
    alt_text: str | None = None
    # Preserved/editable OOXML chart parts for lossless round-trip and live editing.
    chart: ChartPayload | None = None
    # Preserved/editable OOXML diagram parts for lossless round-trip and live editing.
    diagram: DiagramPayload | None = None


@dataclass(frozen=True, slots=True)
class CellBorders:

    top: CellBorder | None = None
    right: CellBorder | None = None
    bottom: CellBorder | None = None
    left: CellBorder | None = None


@dataclass(frozen=True, slots=True)
class TableBorders(CellBorders):

    # Interior horizontal edge between vertically-adjacent cells (w:insideH).
    inside_h: CellBorder | None = None
    # Interior vertical edge between horizontally-adjacent cells (w:insideV).
    inside_v: CellBorder | None = None


@dataclass(frozen=True, slots=True)
class CellMargin:

    top: float
    right: float
    bottom: float
    left: float


@dataclass(frozen=True, slots=True)
class CellPreferredWidth:

    px: float
    type: Literal["abs", "pct"]


@dataclass(frozen=True, slots=True)
class TableCell:

    id: str
    blocks: tuple[Block, ...]
    # Horizontal merge: covers N columns (default 1).
    col_span: int | None = None
    # Vertical merge: covers N rows; the cell lives in its TOP row (a row span).
    row_span: int | None = None
    # Resolved background fill (w:shd). Absent = no fill.
    shading: str | None = None
    # Explicit "No Color" override (w:shd w:val="clear", ) - distinct
    # from absent `shading`; ignored when `shading` is set.
    shading_cleared: bool | None = None
    # Per-edge borders. Absent = renderer's default light grid; present = draw
    # exactly these edges (omitted edge = no border on that side).
    borders: CellBorders | None = None
    # Inner padding (px) from the w:tcMar/w:tblCellMar cascade. Absent = engine default.
    margin: CellMargin | None = None
    # Preferred cell width (w:tcW), consulted only in autofit modes.
    # In fixed mode, a table whose every cell carries the same finite width is
    # honored as a whole; conflicting
    # widths/spans fall through to the shared col_fractions grid.
    preferred_width: CellPreferredWidth | None = None
    # Vertical alignment of content (w:vAlign). Absent = "top".
    v_align: Literal["top", "center", "bottom"] | None = None
    # Text flow direction (w:textDirection). Absent = "lrTb"; round-tripped only.
    text_direction: Literal["lrTb", "tbRl", "btLr", "lrTbV", "tbRlV", "tbLrV"] | None = None
    # Suppress wrapping (w:noWrap): in autofit the cell widens rather than wraps.
    no_wrap: bool | None = None
    # Fit text to width by inter-character spacing (w:tcFitText). Absent = off.
    fit_text: bool | None = None
    # Ignore end-of-cell mark for min row height (w:hideMark). Absent = off.
    hide_mark: bool | None = None
    # ``w:tcPrChange``: the cell properties BEFORE a tracked change, kept as a
    # verbatim XML subtree - same rule as ``ParaStyle.para_change_xml``.
    cell_change_xml: str | None = None
    # w:cellIns / w:cellDel / w:cellMerge (tracked cell insertion/deletion
    # marks), kept verbatim as one subtree in CT_TcPr order - same rule as
    # ``cell_change_xml``. The writer emits it before ``cell_change_xml``.
    cell_mark_xml: str | None = None
    # w:cnfStyle -- conditional-formatting style id for this cell (e.g.
    # "firstRow", "lastColumn"). Verbatim only; the attribute is a space-
    # separated list OOXML authors itself. Same rule as ``cell_change_xml``.
    cnf_style: str | None = None


@dataclass(frozen=True, slots=True)
class RowHeight:

    value: float
    rule: Literal["atLeast", "exact"]


@dataclass(frozen=True, slots=True)
class RowProps:

    height: RowHeight | None = None
    # Keep the whole row on one page (w:cantSplit).
    cant_split: bool | None = None
    # Repeat as header at every page break (w:tblHeader) - leading rows only.
    repeat_header: bool | None = None
    # ``w:trPrChange``: the row properties BEFORE a tracked change, kept as a
    # verbatim XML subtree - same rule as ``ParaStyle.para_change_xml``.
    row_change_xml: str | None = None
    # ``w:tr/w:tblPrEx``: the TABLE properties this row overrides (ECMA-376
    # §17.4.61), kept as a verbatim XML subtree so width/align/indent/layout/
    # margins we do not model still round-trip - same rule as above.
    tbl_prex_xml: str | None = None


@dataclass(frozen=True, slots=True)
class TableRow:

    cells: tuple[TableCell, ...]
    # Row-level properties (w:trPr). Absent = none.
    props: RowProps | None = None
    # w:gridBefore / w:gridAfter - a leading/trailing span of EMPTY grid
    # columns this row does not occupy (ECMA-376, CT_Tr). Absent = the row
    # starts at column 0 and ends at the last populated column. OOXML lets
    # rows legally be short; keeping the gap verbatim is what round-trips it.
    grid_before: int | None = None
    grid_after: int | None = None
    # w:wBefore / w:wAfter - the width of the leading/trailing empty columns.
    grid_before_width: TablePreferredWidth | None = None
    grid_after_width: TablePreferredWidth | None = None


@dataclass(frozen=True, slots=True)
class TableCondOverrides:

    first_row: bool | None = None
    last_row: bool | None = None
    first_col: bool | None = None
    last_col: bool | None = None
    band_rows: bool | None = None
    band_cols: bool | None = None


@dataclass(frozen=True, slots=True)
class TableFloat:
    """Floating-table placement (w:tblpPr).

    Presence makes the table float: the table is anchored against its frame
    (``page``/``margin``/``text`` horizontally, ``text`` = flow position or
    absolute ``page``/``margin`` vertically) and a centre exclusion is
    registered so paragraphs yield around it. Row-span cells and tables too
    tall to sit under their anchor fall back to the in-flow chunked path.
    """

    # "column" is accepted for compatibility with existing nonstandard files.
    horz_anchor: Literal["margin", "page", "text", "column"] | None = None
    # w:vertAnchor: "text" | "margin" | "page". Absent = "text".
    vert_anchor: Literal["text", "margin", "page"] | None = None
    # w:tblpX explicit horizontal offset, px. Superseded per axis by left_align.
    left_offset_px: float | None = None
    # w:tblpXSpec: horizontal alignment keyword. Supersedes left_offset_px.
    left_align: Literal["left", "center", "right", "inside", "outside"] | None = None
    # w:tblpY explicit vertical offset, px. Superseded per axis by top_align.
    top_offset_px: float | None = None
    # w:tblpYSpec: vertical alignment keyword. Supersedes top_offset_px.
    top_align: Literal["top", "center", "bottom", "inside", "outside"] | None = None
    # w:leftFromText / w:rightFromText / w:topFromText / w:bottomFromText, px.
    left_from_text_px: float | None = None
    right_from_text_px: float | None = None
    top_from_text_px: float | None = None
    bottom_from_text_px: float | None = None


@dataclass(frozen=True, slots=True)
class TablePreferredWidth:

    type: Literal["pct", "px"]
    value: float


@dataclass(frozen=True, slots=True)
class TableBlock:

    id: str
    revision: int
    rows: tuple[TableRow, ...]
    kind: Literal["table"] = "table"
    # Column widths as fractions of the content width (sum = 1). Absent = equal.
    col_fractions: tuple[float, ...] | None = None
    # Column sizing strategy (w:tblLayout). Absent = "fixed" (historical behavior).
    width_mode: Literal["fixed", "autofitContents", "autofitWindow"] | None = None
    # Preferred TOTAL table width (w:tblW), honored in "fixed" mode only.
    preferred_width: TablePreferredWidth | None = None
    # Horizontal alignment within the content width (w:jc). Absent = "left".
    align: Literal["left", "center", "right"] | None = None
    # Table indent from the leading content edge (w:tblInd), px. Absent = 0.
    indent_px: float | None = None
    # Render columns right-to-left (w:bidiVisual). Absent = left-to-right.
    bidi_visual: bool | None = None
    # Floating-table anchor and position (w:tblpPr). Absent = in-flow table.
    float_props: TableFloat | None = None
    # Floating-table overlap behavior (w:tblOverlap). Absent = "overlap".
    overlap: Literal["never", "overlap"] | None = None
    # Table caption/title (w:tblCaption) - accessibility metadata.
    caption: str | None = None
    # Table description/alt text (w:tblDescription) - accessibility metadata.
    description: str | None = None
    # Table-level default borders (w:tblBorders), including interior edges.
    default_borders: TableBorders | None = None
    # Table-level default fill (w:tblPr/w:shd) applied unless a cell overrides it.
    default_shading: str | None = None
    # Table-level default cell margins (w:tblCellMar); absent = OOXML's defaults.
    default_cell_margin: CellMargin | None = None
    # Table-style reference (w:tblStyle → Document.table_styles); cells stay concrete.
    style_id: str | None = None
    # Which conditional bands of the referenced style are active (w:tblLook).
    cond_overrides: TableCondOverrides | None = None
    # ``w:tblPrChange``: the table properties BEFORE a tracked change, kept as
    # a verbatim XML subtree - same rule as ``ParaStyle.para_change_xml``.
    tbl_change_xml: str | None = None
    field_id: str | None = None
    sdt_path: tuple[str, ...] | None = None


@dataclass(frozen=True, slots=True)
class EquationBlock:

    id: str
    revision: int
    # The equation as a Presentation-MathML AST (the canonical form).
    equation: MathEquation
    kind: Literal["equation"] = "equation"
    # Horizontal placement. Absent ⇒ "center" (OOXML display math).
    align: Literal["left", "center", "right"] | None = None
    # Uniform size multiplier, default 1; `.docx` round-trips it as run font size.
    scale: float | None = None
    field_id: str | None = None
    sdt_path: tuple[str, ...] | None = None


@dataclass(frozen=True, slots=True)
class CustomBlock:

    id: str
    revision: int
    # The registered block-type key (see `registerBlockType({ type })`).
    custom_type: str
    # Arbitrary JSON-serializable payload the type's measure/paint consume.
    data: Any
    kind: Literal["custom"] = "custom"
    field_id: str | None = None
    sdt_path: tuple[str, ...] | None = None


Block = Paragraph | ImageBlock | TableBlock | EquationBlock | CustomBlock | ShapeBlock
NoteBlock = Paragraph | ImageBlock


@dataclass(frozen=True, slots=True)
class FieldSpecPage:

    type: Literal["PAGE"] = "PAGE"
    num_fmt: PageNumFmt | None = None


@dataclass(frozen=True, slots=True)
class FieldSpecNumPages:

    type: Literal["NUMPAGES"] = "NUMPAGES"
    num_fmt: PageNumFmt | None = None


@dataclass(frozen=True, slots=True)
class FieldSpecDate:

    format: str
    type: Literal["DATE"] = "DATE"


@dataclass(frozen=True, slots=True)
class FieldSpecTime:

    format: str
    type: Literal["TIME"] = "TIME"


@dataclass(frozen=True, slots=True)
class FieldSpecIf:

    operand_a: str
    op: IfOp
    operand_b: str
    true_runs: tuple[Run, ...]
    false_runs: tuple[Run, ...]
    type: Literal["IF"] = "IF"


@dataclass(frozen=True, slots=True)
class FieldSpecRef:

    bookmark: str
    type: Literal["REF"] = "REF"


@dataclass(frozen=True, slots=True)
class FieldSpecPageRef:

    bookmark: str
    type: Literal["PAGEREF"] = "PAGEREF"


@dataclass(frozen=True, slots=True)
class FieldSpecFormula:

    # The whole field instruction OOXML stores for a table formula - the formula
    # itself plus its optional ``\#`` numeric picture, e.g. ``=SUM(ABOVE)`` or
    # ``=A1*2 \# "0.00"``. OOXML's "field keyword" for it is the formula, so the
    # first instruction token already starts with ``=``.
    formula: str
    # The result OOXML cached for the field, kept so a field that has no table to
    # read (imported before it reached the editor, or moved out of one) still
    # shows what OOXML showed instead of going blank.
    result: str = ""
    type: Literal["FORMULA"] = "FORMULA"


FieldSpec = (
    FieldSpecPage
    | FieldSpecNumPages
    | FieldSpecDate
    | FieldSpecTime
    | FieldSpecIf
    | FieldSpecRef
    | FieldSpecPageRef
    | FieldSpecFormula
)


@dataclass(frozen=True, slots=True)
class FieldDef:

    # kind discriminator.
    kind: Literal["builtin", "custom"]
    id: str
    # Verbatim w:instrText (e.g. ` MYCHART "sales-2026" `), re-emitted on export.
    instruction: str
    # Field keyword, uppercased - the first instruction token.
    name: str
    # Parsed spec for built-ins the editor understands; absent for opaque custom fields.
    spec: FieldSpec | None = None
    # w:dirty from the field's BEGIN marker: the cached result is stale, so
    # OOXML refreshes it on open. Cleared by computing a new result.
    dirty: bool = False


BAND_CONTAINERS: Final[tuple[BandContainer, ...]] = (
    "header",
    "footer",
    "headerFirst",
    "headerEven",
    "footerFirst",
    "footerEven",
)


@dataclass(frozen=True, slots=True)
class ColumnEntry:

    width_px: float
    # Gap to the NEXT column (ignored on the last entry).
    space_after_px: float


@dataclass(frozen=True, slots=True)
class ColumnsSpec:

    count: int
    gap_px: float
    # Draws a separator line between columns.
    sep: bool | None = None
    # Overrides the equal-width division with explicit per-column widths.
    cols: tuple[ColumnEntry, ...] | None = None


@dataclass(frozen=True, slots=True)
class PageBorderEdge:

    style: Literal["single", "double", "dashed", "dotted", "thick", "none"]
    # w:sz is eighth-points (px = sz / 6 at 96 dpi).
    width_px: float
    # "#rrggbb"; OOXML "auto" maps to "#000000".
    color: str
    # w:space (points) - offset from the page edge / text, converted to px.
    space_px: float | None = None


@dataclass(frozen=True, slots=True)
class PageBorders:

    top: PageBorderEdge | None = None
    right: PageBorderEdge | None = None
    bottom: PageBorderEdge | None = None
    left: PageBorderEdge | None = None
    # w:pgBorders/@w:offsetFrom - "page" (page edge) or "text" (margin).
    offset_from: Literal["page", "text"] | None = None


@dataclass(frozen=True, slots=True)
class LineNumbering:

    # w:countBy - print every Nth line number (default 1 = every line).
    count_by: int | None = None
    # w:start - the first line's number (default 1).
    start: int | None = None
    # w:restart - counter reset policy; absent = "newPage" (OOXML's default).
    restart: Literal["continuous", "newPage", "newSection"] | None = None
    # w:distance - gap (px) between the numbers and the text edge.
    distance_px: float | None = None


@dataclass(frozen=True, slots=True)
class DocGrid:
    """
    w:docGrid - the section's document (character) grid.

    The units are the file's OOXML twips, kept verbatim so a round-trip is
    exact; layout divides by 15 for px. ``type`` is the ST_DocGrid
    enumeration: ``default`` (an element that states no grid), ``lines``
    (line pitch only), ``linesAndChars`` (line pitch plus character spacing)
    and ``snapToGrid`` (East-Asian snap-to-grid document). ``present``
    records that the element existed - a bare ``<w:docGrid/>`` states
    nothing yet still belongs to the file; ``present=False`` is a handcrafted
    "no element" marker the writer honours by emitting nothing.
    """

    type: Literal["default", "lines", "linesAndChars", "snapToGrid"] = "default"
    # w:linePitch - line pitch in twips. Absent = the file said nothing.
    line_pitch_twips: float | None = None
    # w:charSpace - inter-character spacing in twips. Absent = the file said nothing.
    char_space_twips: float | None = None
    # The element was present in the source (a bare <w:docGrid/> included).
    present: bool = True


@dataclass(frozen=True, slots=True)
class SectionPatch:

    page_width_px: float | None = None
    page_height_px: float | None = None
    margin_px: PageMargins | None = None
    # TRI-STATE, the one place this unit uses
    # MISSING (README contract #2): MISSING = absent (inherit base),
    columns: ColumnsSpec | None | MissingType = MISSING
    # Restart page numbering (absent = continue counting) - OWN property, never inherited.
    page_number_start: int | None = None
    # w:pgNumType w:fmt - the numbering style (decimal, lowerRoman, ...), kept
    # verbatim. OWN property, never inherited - like the restart above.
    page_number_format: str | None = None
    # The file carried a <w:pgNumType/> element that states nothing at all:
    # write it back rather than normalising it away.
    page_number_set: bool = False
    # w:background/@w:color - page fill ("#rrggbb").
    page_color_hex: str | None = None
    # w:sectPr/w:pgBorders - page border box.
    page_borders: PageBorders | None = None
    # w:pgMar/@w:header - distance (px) from page TOP to the header's top edge.
    header_distance_px: float | None = None
    # w:pgMar/@w:footer - distance (px) from page BOTTOM to the footer's bottom edge.
    footer_distance_px: float | None = None
    # w:pgMar/@w:gutter - the binding margin (px) added to the page's inside edge.
    gutter_px: float | None = None
    # w:formProt - forms mode for a section break (TRI-STATE: None = the file
    # said nothing, so the base section's value stands).
    form_prot: bool | None = None
    # w:textDirection - which way the section's text runs (verbatim OOXML).
    text_direction: str | None = None
    # w:vAlign - the section's vertical alignment (verbatim OOXML: "center",
    # "both", "bottom"). Absent (None) = the base section's value stands.
    valign: str | None = None
    # w:sectPr/w:lnNumType - OWN property (like page-number restart), never inherited.
    line_numbering: LineNumbering | None = None
    header: tuple[Block, ...] | None = None
    footer: tuple[Block, ...] | None = None
    header_first: tuple[Block, ...] | None = None
    header_even: tuple[Block, ...] | None = None
    footer_first: tuple[Block, ...] | None = None
    footer_even: tuple[Block, ...] | None = None
    # w:sectPr/w:titlePg -- the file declared a separate first page, even when
    # no first-page band exists in the package. None = the file said nothing.
    title_pg: bool | None = None
    # w:sectPr/w:footnotePr - footnote config, kept VERBATIM (note-number format,
    # start, restart, position). None = the source section had none.
    footnote_pr_xml: str | None = None
    # The section's w:endnotePr - same treatment for endnotes.
    endnote_pr_xml: str | None = None
    # w:sectPr/w:docGrid - the document grid (typed). None = the source
    # section had none; for layout the patch falls back to the base section.
    doc_grid: DocGrid | None = None
    # w:sectPr children with no model home (w:paperSrc, ...) - kept as
    # verbatim XML subtrees, re-emitted by the writer. Never semantically modeled.
    extra_children: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PageMargins:

    top: float
    right: float
    bottom: float
    left: float


@dataclass(frozen=True, slots=True)
class SectionProps:

    page_width_px: float
    page_height_px: float
    margin_px: PageMargins
    # Newspaper columns; absent = single column. `sep` draws a separator line.
    columns: ColumnsSpec | None = None
    # Restart page numbering at this section's first page. Absent = continue.
    page_number_start: int | None = None
    # w:pgNumType w:fmt - the numbering style, verbatim. Absent = the file said
    # nothing (decimal stays implicit, exactly like OOXML's default).
    page_number_format: str | None = None
    # The file carried a <w:pgNumType/> element that states nothing at all, so
    # it is written back rather than dropped.
    page_number_set: bool = False
    # w:background/@w:color - export reads it only from Document.section.
    page_color_hex: str | None = None
    # w:sectPr/w:pgBorders - absent = no border.
    page_borders: PageBorders | None = None
    # w:pgMar/@w:header - absent = center the band in the top margin.
    header_distance_px: float | None = None
    # w:pgMar/@w:footer - absent = center the band in the bottom margin.
    footer_distance_px: float | None = None
    # w:pgMar/@w:gutter - the binding margin OOXML adds to the page's INSIDE
    # edge (0 = no gutter). Mirrored pages put it on the other side.
    gutter_px: float = 0.0
    # w:formProt - forms mode for this section (None = the file said nothing).
    # Round-tripped only: solidwriting has no document-protection subsystem.
    form_prot: bool | None = None
    # w:textDirection - which way the section's text runs (None = the file said
    # nothing, so the horizontal default applies).
    text_direction: str | None = None
    # w:vAlign - the section's vertical alignment (ST_VerticalJc): "center",
    # "both" (OOXML's "Justified"), or "bottom". Absent (None) = "top", the
    # default, which is written as nothing (the same rule as a cell's v_align).
    # Round-tripped only for now; layout does not yet shift the page's body.
    valign: str | None = None
    # w:lnNumType - absent = no line numbers.
    line_numbering: LineNumbering | None = None
    # w:type of the FINAL (body) section's start; absent ⇒ "nextPage".
    break_type: SectionBreakType | None = None
    # ``w:sectPrChange``: the section properties BEFORE a tracked change, kept
    # as a verbatim XML subtree - same rule as ``ParaStyle.para_change_xml``.
    sect_change_xml: str | None = None
    # Header/footer are full block stories laid out into the margin bands.
    header: tuple[Block, ...] | None = None
    footer: tuple[Block, ...] | None = None
    header_first: tuple[Block, ...] | None = None
    header_even: tuple[Block, ...] | None = None
    footer_first: tuple[Block, ...] | None = None
    footer_even: tuple[Block, ...] | None = None
    # w:sectPr/w:titlePg -- the file declared a separate first page for the
    # section (with or without actual first-page band parts). None = the
    # file said nothing, so the export keeps the band-derived default.
    title_pg: bool | None = None
    # w:sectPr/w:footnotePr - footnote config, kept VERBATIM (note-number format,
    # start, restart, position). None = the source section had none.
    footnote_pr_xml: str | None = None
    # The body section's w:endnotePr - same treatment for endnotes.
    endnote_pr_xml: str | None = None
    # w:sectPr/w:docGrid - the document grid (typed). None = the source
    # section had none.
    doc_grid: DocGrid | None = None
    # w:sectPr children with no model home (w:paperSrc, ...) - kept as
    # verbatim XML subtrees, re-emitted by the writer. Never semantically modeled.
    extra_children: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CompatSetting:

    name: str
    uri: str
    val: str


@dataclass(frozen=True, slots=True)
class Watermark:
    """OOXML's Design > Watermark - a VML text shape (``v:textpath``) that a header part carries
    behind the page's text (ECMA-376 Part 4, VML). The model keeps the five properties OOXML's
    own watermark shape encodes, so an imported watermark survives a save instead of being
    dropped as an unmodelled ``w:pict`` (the pre-existing behaviour).

    A ``Document.watermark`` is document-wide: OOXML draws the same watermark on every page,
    and stores it in each header part. On export it is re-emitted as a VML shape at the start
    of every header (matching how OOXML writes it). The canvas renderers do not draw it yet
    """

    # The watermark text (v:textpath@string); blank text is never stored.
    text: str
    # v:textpath style font-family; OOXML's default body font when absent.
    font: str = "Calibri"
    # The shape's fillcolor (#RRGGBB); OOXML's grey when absent.
    color_hex: str = "#C0C0C0"
    # The shape is turned (rotation != 0) -> drawn corner-to-corner.
    diagonal: bool = True
    # v:fill has opacity < 1 -> drawn semitransparent.
    semitransparent: bool = True


@dataclass(frozen=True, slots=True)
class DocProperties:
    """Package document properties - ``docProps/core.xml``, the panel OOXML shows under File >
    Info > Properties. Everything is text in OOXML, so nothing here is normalized: a date
    rides along as its W3CDTF string, verbatim.

    ``None`` means "the package had no such element", and an all-``None`` value writes no part
    at all - a producer that never wrote properties keeps not writing them (byte-stable
    exports).
    """

    title: str | None = None
    subject: str | None = None
    creator: str | None = None
    keywords: str | None = None
    description: str | None = None
    last_modified_by: str | None = None
    revision: str | None = None
    created: str | None = None
    modified: str | None = None
    category: str | None = None
    content_status: str | None = None
    version: str | None = None
    # Raw ``docProps/app.xml`` part text, verbatim (see the docstring).
    app_xml: str | None = None
    # Raw custom document properties; values are not interpreted by the editor.
    custom_xml: str | None = None


_DOCUMENT_RECORDS: Final[tuple[str, ...]] = (
    "lists",
    "table_styles",
    "footnotes",
    "endnotes",
    "sdts",
    "bookmarks",
    "fields",
    "comments",
    "revisions",
)


@dataclass(frozen=True, slots=True, weakref_slot=True)
class Document:
    """
    ``weakref_slot`` supports the paragraph indexes in
    :mod:`solidwriting.model.text`: they key on document identity and must not
    keep the document alive.
    """

    section: SectionProps
    blocks: tuple[Block, ...]
    # Named styles (OOXML's style gallery) - see model/stylesheet.py.
    stylesheet: Stylesheet | None = None
    # List definitions keyed by id (docx numId space) - see model/lists.py.
    lists: dict[str, ListDefinition] | None = None
    # Table styles keyed by id (docx styleId space) - see model/table_styles.py.
    table_styles: dict[str, TableStyle] | None = None
    # Footnote bodies keyed by ref id (docx footnotes.xml space).
    footnotes: dict[str, tuple[NoteBlock, ...]] | None = None
    # Endnote bodies keyed by ref id (docx endnotes.xml space).
    endnotes: dict[str, tuple[NoteBlock, ...]] | None = None
    # Content-control properties keyed by sdt id (every id on any path has an entry).
    sdts: dict[str, SdtProps] | None = None
    # Bookmark name → its character RANGE (may span paragraphs).
    bookmarks: dict[str, BookmarkRange] | None = None
    # The document's `TOC` field instruction, captured on import (absent = no TOC).
    toc_instruction: str | None = None
    # Block id of the paragraph holding the (empty/placeholder) `TOC` field.
    toc_anchor_block_id: str | None = None
    # Generic custom fields keyed by id (blocks carry membership via `field_id`).
    fields: dict[str, FieldDef] | None = None
    # Default tab interval in px; absent = the engine's OOXML default (0.5in = 48px).
    default_tab_stop_px: float | None = None
    # w:settings/w:mirrorMargins - inside/outside margins swap on even pages so
    # the binding edge stays consistent (OOXML's Page Setup > Mirror margins).
    mirror_margins: bool = False
    # w:settings/w:evenAndOddHeaders - even-page header/footer bands apply.
    # Kept on the model so a source that declared the flag without any even
    # band still round-trips it; the export ORs this with the band scan.
    even_and_odd_headers: bool = False
    # Compatibility settings verbatim from settings.xml (w:compatSetting triples).
    compat_settings: tuple[CompatSetting, ...] | None = None
    # Legacy paragraph spacing compatibility flag; None means absent.
    compat_do_not_use_html_paragraph_auto_spacing: bool | None = None
    # w:settings/w:autoHyphenation - OOXML breaks a word at a syllable boundary
    # with a trailing hyphen when it does not fit the line. Off when absent.
    auto_hyphenation: bool = False
    # w:settings/w:hyphenationZone (twips -> px): how far the word may reach into
    # the right margin before OOXML hyphenates instead of wrapping. None = unset.
    hyphenation_zone_px: float | None = None
    # w:settings/w:consecutiveHyphenLimit - how many lines in a row may end in a
    # hyphen; None = OOXML's default of 2.
    consecutive_hyphen_limit: int | None = None
    # w:settings/w:doNotHyphenateCaps - leave all-capitalised words whole.
    do_not_hyphenate_caps: bool = False
    compat_legacy_flags: tuple[tuple[str, str | None], ...] = ()
    # Whether OOXML should refresh fields when opening the document.
    update_fields_on_open: bool | None = None
    # The OOXML setting controlling whether the document background is displayed.
    display_background_shape: bool | None = None
    # Persistent document identity GUID (w15:docId); absent = we don't mint one.
    doc_id: str | None = None
    # Restrict Editing's lock (w:documentProtection), kept as a VERBATIM subtree
    # - the same rule as ``Section.sect_change_xml``. There is no protection
    # subsystem to decode it into, but
    # regenerating settings.xml without it would silently unlock a protected
    # file on save. None = the file said nothing.
    document_protection_xml: str | None = None
    # Package document properties (docProps/core.xml + app.xml); absent = the
    # source package had none, and none are written back.
    properties: DocProperties | None = None
    # Package comments (word/comments.xml) keyed by their w:comment id; absent =
    # the source package had none. Kept on the DOCUMENT (not the review layer)
    # so a plain open/save cycle cannot drop them.
    comments: dict[str, CommentDef] | None = None
    # Package-level person presence info (word/people.xml), verbatim. OOXML
    # writes this part when comments are saved with presence info; the reader
    # has no reasons to interpret it (it is presence metadata, not content), so
    # the raw subtree is kept byte-for-byte and re-emitted on save.
    people_xml: str | None = None
    # Comment companion parts (word/commentsExtended.xml, word/commentsIds.xml,
    # word/commentsExtensible.xml) and the comments part's own relationships
    # (word/_rels/comments.xml.rels, which carries the r:ids a comment body can
    # reference - hyperlinks, drawings). Captured verbatim on import and
    # re-emitted on save; the pairings inside them carry no editing semantics.
    comments_extended_xml: str | None = None
    comments_ids_xml: str | None = None
    comments_extensible_xml: str | None = None
    comments_rels_xml: str | None = None
    # OOXML theme part (word/theme/theme1.xml), verbatim. Round-tripped so a
    # theme authored in OOXML keeps its font/colour scheme across save; the
    # reader only consults it for style resolution, not for export.
    theme_xml: str | None = None
    # Tracked changes (w:ins / w:del) keyed by their OOXML w:id; absent = the
    # source package carried none. Kept on the DOCUMENT for the same reason as
    # `comments`: a plain open/save cycle must not silently accept or drop the
    # reviewer's markup.
    revisions: dict[str, RevisionDef] | None = None
    # OOXML's Design > Watermark: a VML text shape the header parts carry behind
    # the page. Kept on the DOCUMENT (like `comments`) so a plain open/save cycle
    # cannot drop it; the canvas renderers do not draw it yet (frozen render
    # pipeline), but the round trip preserves it.
    watermark: Watermark | None = None
    # Footnote pseudo-note entries (``w:type="separator"`` / ``continuationSeparator``,
    # typically ``w:id="-1"`` / ``w:id="0"``) captured VERBATIM from the source
    # ``word/footnotes.xml`` on import - the same rule as ``people_xml``. Never
    # semantically modeled; the note writer re-emits them instead of the
    # synthesized minimal separator entries when present. Empty = the source part
    # carried none (or capture failed and the import fell back to the drop).
    footnote_pseudo_notes_xml: tuple[str, ...] = ()
    # The same treatment for the pseudo-note entries in ``word/endnotes.xml``.
    endnote_pseudo_notes_xml: tuple[str, ...] = ()
    # Unmodeled children of ``word/settings.xml`` captured VERBATIM on import
    # (the exact bytes of each ``<w:settings>`` child the reader does not model,
    # keeping their original prefixes and declarations). Re-emitted on export
    # in CT_Settings schema order. Children that are relationship-bearing, not
    # in the CT_Settings catalog, or carry an unresolvable namespace binding are
    # dropped at import with a warning and never reach this tuple. Empty = the
    # source part carried none.
    settings_extra_xml: tuple[str, ...] = ()
    # Opaque package parts: path, content type, and base64-encoded bytes.
    custom_xml_parts: tuple[tuple[str, str, str], ...] = ()
    # Main-document relationship type and resolved target part.
    custom_xml_roots: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        # Copy registries so their in-place edits invalidate derived fingerprints.
        for name in _DOCUMENT_RECORDS:
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, VersionedDict(value))


@dataclass(frozen=True, slots=True)
class BookmarkRange:

    start: DocPosition
    end: DocPosition


@dataclass(frozen=True, slots=True)
class CommentDef:
    """
    A package comment (``word/comments.xml``) as the DOCUMENT carries it.

    The key in ``Document.comments`` is the OOXML ``w:comment`` id, so the
    writer can pair ``commentRangeStart``/``commentRangeEnd`` back to the same
    record. Author/date/initials come through verbatim (ECMA-376 CT_Comments);
    ``body`` is the comment's paragraph text joined with ``\\n``.
    """

    author: str = ""
    initials: str | None = None
    # W3CDTF stamp exactly as the package wrote it - never re-formatted.
    date: str | None = None
    body: str = ""
    # The comment's body paragraphs, kept verbatim (markup and all) so a
    # load/save round-trip preserves inline formatting - the same rule as
    # ``docDefaults``/``people_xml`` capture. The writer re-emits this instead
    # of reconstructing paragraphs from ``body``. Absent for model-built comments.
    body_xml: str | None = None
    start: DocPosition | None = None
    end: DocPosition | None = None


@dataclass(frozen=True, slots=True)
class RevisionDef:
    """One tracked change (``w:ins`` / ``w:del`` / ``w:moveTo`` / ``w:moveFrom``) as the DOCUMENT
    carries it.

    The key in ``Document.revisions`` is the OOXML ``w:id``, so the writer can pair the
    element back to the same record. An insertion (or a moved-in span) keeps its text in the
    live document, so ``start``/``end`` bracket the range that must be re-wrapped; a deletion
    (or a moved-out span) keeps its text OUT of the live document (the baseline shows the
    document as if the change were rejected), so ``text`` holds it verbatim and
    """

    kind: Literal["ins", "del", "moveTo", "moveFrom"]
    author: str = ""
    date: str | None = None
    text: str = ""
    start: DocPosition | None = None
    end: DocPosition | None = None
    # ``w:moveFromRangeStart``/``w:moveToRangeStart`` id of the range this move
    # sits inside - the pair OOXML writes as SIBLINGS of the move element so an
    # accept/reject can tell which move a paragraph belonged to. Several moves
    # may share one range, so only the id is carried and the writer re-emits the
    # two markers around the move span.
    range_id: str | None = None
