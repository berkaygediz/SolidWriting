# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Intermediate records shared by the DOCX reader and writer."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol

from unified_libs.math.math_ast import MathRow

from solidwriting.formats.docx.units import TwipsBox
from solidwriting.model.document import Document, FieldDef, ShapePath
from solidwriting.model.missing import MISSING, MissingType

__all__ = [
    "BandRefs",
    "BookmarkMarker",
    "CommentMarker",
    "RevisionMarker",
    "FromWorker",
    "FromWorkerDone",
    "FromWorkerError",
    "FromWorkerProgress",
    "IRAnchorFloat",
    "IRBlock",
    "IRBorders",
    "IRCellMargin",
    "IRColumnEntry",
    "IRColumns",
    "IRCrop",
    "IRDocGrid",
    "IRDocument",
    "IRInline",
    "IRInlineBreak",
    "IRInlineImage",
    "IRInlineMath",
    "IRInlinePict",
    "IRInlineRun",
    "IRInlineRuby",
    "IRInlineShape",
    "IRLang",
    "IREastAsianLayout",
    "IRListDefinition",
    "IRListLevel",
    "IRLineNumbering",
    "IRMath",
    "IRPageBorderEdge",
    "IRPageBorders",
    "IRParaBorders",
    "IRParaListRef",
    "IRParaProps",
    "IRParagraph",
    "IRPreferredWidth",
    "IRPreferredWidthAbs",
    "IRPreferredWidthPct",
    "IRRawBorder",
    "IRRunProps",
    "IRSdtListItem",
    "IRSdtProps",
    "IRSdtStateSymbol",
    "IRSection",
    "IRSectionPgSize",
    "IRShapeChild",
    "IRShapeFill",
    "IRShapeFillNone",
    "IRShapeFillSolid",
    "IRShapeGroup",
    "IRShapeStroke",
    "IRShapeStrokeNone",
    "IRWatermark",
    "IRShapeStrokeSolid",
    "IRSymbol",
    "IRTable",
    "IRTableCell",
    "IRTableFloat",
    "IRTableLook",
    "IRTableRow",
    "IRTableRowProps",
    "IRTabStop",
    "ImportError",
    "ImportErrorCode",
    "ImportMedia",
    "ImportPhase",
    "ImportResult",
    "ImportWarning",
    "MediaCollector",
    "RunImportOpts",
    "ToWorker",
    "WarningSink",
]

# ---------------------------------------------------------------------------


ImportPhase = Literal["unzip", "styles", "parse", "map"]

# UNSUPPORTED_DOC: the bytes ARE a compound-file container but not a Word 97+
# document this importer understands (broken FIB / piece table / non-Word OLE).
# The importer accepts ``.doc`` separately, so this code covers only broken
# Word 97+ files.
ImportErrorCode = Literal[
    "NOT_ZIP", "ENCRYPTED", "NO_DOCUMENT_PART", "MALFORMED_XML", "UNSUPPORTED_DOC"
]


class ImportError(Exception):

    def __init__(self, code: ImportErrorCode, message: str) -> None:
        super().__init__(message)
        self.name = "ImportError"
        self.code = code


@dataclass(frozen=True, slots=True)
class ImportWarning:

    code: str
    message: str


class WarningSink:
    """Deduplicating warning collector - a 70-page doc with 400 tabs should say
    (append-only from the outside); ``seen`` is the private ``Set``."""

    __slots__ = ("_seen", "list")

    def __init__(self) -> None:
        self.list: list[ImportWarning] = []
        self._seen: set[str] = set()

    def add(self, code: str, message: str) -> None:
        if code in self._seen:
            return
        self._seen.add(code)
        self.list.append(ImportWarning(code=code, message=message))


@dataclass(frozen=True, slots=True)
class ImportMedia:

    # The synthetic src the mapper put on the ImageBlock (e.g. "sw-media:0").
    src: str
    bytes: bytes
    mime: str


@dataclass(frozen=True, slots=True)
class ImportResult:

    doc: Document
    # Every lossy mapping decision - surfaced, not swallowed.
    warnings: tuple[ImportWarning, ...]
    # Session image URLs created for embedded media; caller revokes when discarded.
    media_urls: tuple[str, ...]
    # Raw embedded image bytes, populated only when run_import is called with
    # collect_media_bytes=True - the collector path, which content-addresses
    # them into its own media store instead of minting session image URLs.
    # Each `src` matches the ImageBlock.src the mapper assigned, so the caller
    # can swap in a media_id. Empty (and media_urls carry session image URLs)
    # in the direct path.
    media: tuple[ImportMedia, ...]
    # TOC entries refreshed automatically while opening the document.
    toc_changed: int = 0


class MediaCollector(Protocol):
    """
    Sink the media store routes raw image bytes to instead of creating a
    session image URL. Returns the src string to stamp on the ImageBlock.
    """

    def add(self, bytes: bytes, mime: str) -> str: ...


@dataclass(frozen=True, slots=True)
class RunImportOpts:

    on_progress: Callable[[ImportPhase, float], None] | None = None
    # Collect raw image bytes (and skip session image URL creation) for
    # callers that content-address media themselves.
    collect_media_bytes: bool | None = None


@dataclass(frozen=True, slots=True)
class ToWorker:

    id: int
    buf: bytes


@dataclass(frozen=True, slots=True)
class FromWorkerProgress:

    id: int
    phase: ImportPhase
    pct: float
    type: Literal["progress"] = "progress"


@dataclass(frozen=True, slots=True)
class FromWorkerDone:

    id: int
    result: ImportResult
    type: Literal["done"] = "done"


@dataclass(frozen=True, slots=True)
class FromWorkerError:

    id: int
    code: ImportErrorCode
    message: str
    type: Literal["error"] = "error"


FromWorker = FromWorkerProgress | FromWorkerDone | FromWorkerError

# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class IRLang:

    val: str | None = None
    east_asia: str | None = None
    bidi: str | None = None


@dataclass(frozen=True, slots=True)
class IREastAsianLayout:

    # w:eastAsianLayout - East-Asian run typography, kept per attribute; every
    # field is None when the source does not state it.
    id: int | None = None
    combine: bool | None = None
    combine_brackets: str | None = None
    vert: bool | None = None
    vert_compress: bool | None = None


@dataclass(frozen=True, slots=True)
class IRSymbol:

    font: str
    char: str


@dataclass(frozen=True, slots=True)
class IRRawBorder:

    # w:val - "single", "double", "dashed", "nil"/"none", …
    val: str
    # w:sz - eighths of a point.
    size_eighth_pt: float | None = None
    # w:color - hex without '#', or "auto".
    color: str | None = None
    # w:space - points of clearance between a paragraph border and the text
    # (w:pBdr only; no other border source carries the attribute).
    space_pt: float | None = None


@dataclass(frozen=True, slots=True)
class IRRunProps:

    # w:rStyle reference - recorded now, resolved when StyleResolver lands.
    style_id: str | None = None
    # w:rPr/w:rPrChange - the format revision this run carries, kept VERBATIM
    # (serialized with entity encoding) rather than decoded: it holds the
    # PREVIOUS rPr, which Word writes with only the properties it changed, so
    # decoding it would mean inventing the rest. Round-trip-only, like
    # suppress_auto_hyphens on the paragraph side.
    run_change_xml: str | None = None
    bold: bool | None = None
    italic: bool | None = None
    underline: bool | None = None
    # Raw w:u/@w:val ("single", "double", "dotted", "dash", "wave", …) when the
    # underline is on and not a plain single line.
    underline_style: str | None = None
    # Raw w:u/@w:color: hex without '#' ("FF0000") or "auto".
    underline_color: str | None = None
    # w:u/@w:themeColor - theme color slot for the underline ("accent1", …).
    underline_color_theme: str | None = None
    strikethrough: bool | None = None
    # Raw w:color value: hex without '#' ("FF0000") or "auto".
    color: str | None = None
    # w:sz - half-points.
    size_half_points: float | None = None
    # w:szCs - complex-script half-points; absent on the source = Word uses w:sz.
    sz_cs_half_points: float | None = None
    # w:bCs w:iCs - complex-script bold/italic.
    b_cs: bool | None = None
    i_cs: bool | None = None
    # w:spacing w:val - character tracking (inter-glyph spacing) in twips
    # (twentieths of a point); negative = condensed. Maps to letterSpacingPx.
    letter_spacing_twips: float | None = None
    # w:rFonts w:ascii.
    font_ascii: str | None = None
    # w:rFonts w:asciiTheme - theme font slot ("minorHAnsi", "majorHAnsi", …).
    font_theme_ascii: str | None = None
    # w:rFonts w:hAnsi / w:hAnsiTheme - high-ANSI (Latin) slot. Falls back to
    # the ascii slot for the model's single Latin `fontFamily`.
    font_h_ansi: str | None = None
    font_theme_h_ansi: str | None = None
    # w:rFonts w:cs / w:cstheme - complex-script slot (→ fontFamilyComplexScript).
    font_cs: str | None = None
    font_theme_cs: str | None = None
    # w:rFonts w:eastAsia / w:eastAsiaTheme - East-Asian (CJK) slot.
    font_east_asia: str | None = None
    font_theme_east_asia: str | None = None
    # w:color w:themeColor - theme color slot ("accent1", "text1", …).
    color_theme: str | None = None
    # w:color w:themeTint - hex byte ("00".."FF"); lightens toward white.
    color_theme_tint: str | None = None
    # w:color w:themeShade - hex byte ("00".."FF"); darkens toward black.
    color_theme_shade: str | None = None
    # w:highlight w:val - named highlight color ("yellow", "green", …), tri-state
    #: a color name, None for an explicit w:val="none" (clears a
    # highlight inherited from a character style), or MISSING (inherit). The
    # None flows through mergeRun/mergeProps to override an inherited color.
    highlight: str | None | MissingType = MISSING
    # w:vertAlign w:val - "superscript" | "subscript" | "baseline".
    vert_align: str | None = None
    # w:vanish - hidden text (Word shows it only with ¶ marks on).
    vanish: bool | None = None
    no_proof: bool | None = None
    web_hidden: bool | None = None
    # w:caps - all-caps display toggle.
    caps: bool | None = None
    # w:smallCaps - small-capitals display toggle.
    small_caps: bool | None = None
    # w:rtl - explicit right-to-left run direction.
    rtl: bool | None = None
    # w:dstrike - double strikethrough.
    double_strikethrough: bool | None = None
    # w:position/@w:val - signed baseline raise/lower in half-points (+ raises).
    position_half_points: float | None = None
    # w:kern/@w:val - kerning min font size in half-points.
    kerning_half_points: float | None = None
    # w:w/@w:val - character width scaling as a percentage (1..600).
    width_scale_pct: float | None = None
    # w:em/@w:val - emphasis-mark style ("dot", "comma", "circle", "underDot", "none").
    emphasis_mark: str | None = None
    # w:outline - outlined text effect.
    outline: bool | None = None
    # w:shadow - drop-shadow text effect.
    shadow: bool | None = None
    # w:emboss - embossed text effect.
    emboss: bool | None = None
    # w:imprint - imprinted/engraved text effect.
    imprint: bool | None = None
    # w:snapToGrid - snap glyph advances to the document grid
    # (Word default ON; explicit "0" = off).
    snap_to_grid: bool | None = None
    # w:lang - proofing language (@w:val/@w:eastAsia/@w:bidi); at least one attr present.
    lang: IRLang | None = None
    # w:eastAsianLayout - East-Asian run typography; at most five attrs
    # (@w:id/@w:combine/@w:combineBrackets/@w:vert/@w:vertCompress).
    east_asian_layout: IREastAsianLayout | None = None
    # w:bdr - raw run border (mapped to a CellBorder in map_to_model).
    run_border: IRRawBorder | None = None
    # w:fitText/@w:val - fit-text target width in twips.
    fit_text_twips: float | None = None
    # w:sym - a symbol-font glyph: the font name + the hex code point Word
    # stores. map_to_model sets CharStyle.symbol (+ fontFamily) and the run text
    # to the glyph.
    symbol: IRSymbol | None = None
    # Hyperlink membership (set on runs inside a w:hyperlink). Resolved to a URL
    # in map_to_model: relId via the part's rels (external target), or anchor for
    # an in-document bookmark (kept as "#name").
    link_rel_id: str | None = None
    link_anchor: str | None = None
    # w:footnoteReference w:id - this run is a footnote marker. map_to_model sets
    # the run text to the sequential note number and CharStyle.footnoteRef.
    footnote_id: str | None = None
    # w:endnoteReference w:id - this run is an endnote marker. map_to_model sets
    # the run text to the sequential note number and CharStyle.endnoteRef.
    endnote_id: str | None = None


@dataclass(frozen=True, slots=True)
class IRSdtListItem:
    display: str
    value: str


@dataclass(frozen=True, slots=True)
class IRSdtStateSymbol:
    font: str
    val: str


@dataclass(frozen=True, slots=True)
class IRSdtProps:
    """
    ``map_to_model`` turns these into the model's ``SdtProps``; runs inside
    the control carry the ``sdt_path``.
    """

    type: Literal["richText", "plainText", "checkbox", "dropDown", "comboBox", "date"]
    alias: str | None = None
    tag: str | None = None
    # w:showingPlcHdr - the content is currently the gray placeholder.
    placeholder: bool | None = None
    list_items: tuple[IRSdtListItem, ...] | None = None
    date_format: str | None = None
    checked: bool | None = None
    # w14:checkedState / w14:uncheckedState - the checked/unchecked glyph
    # (font + UPPER-CASE hex code point). Preserved so the checkbox
    # round-trips its marks.
    checked_symbol: IRSdtStateSymbol | None = None
    unchecked_symbol: IRSdtStateSymbol | None = None
    lock_content: bool | None = None
    lock_control: bool | None = None


@dataclass(frozen=True, slots=True)
class IRInlineRun:

    text: str
    props: IRRunProps
    kind: Literal["run"] = "run"
    sdt_path: tuple[str, ...] | None = None
    field_id: str | None = None


@dataclass(frozen=True, slots=True)
class IRInlineRuby:
    """
    w:ruby - Japanese/Chinese ruby annotation (base text + phonetic gloss).
    The model has no ruby inline yet, so the subtree is kept VERBATIM and
    mapped to a Run carrying the raw XML on CharStyle.ruby_xml, which the
    writer re-emits unchanged. `xml` is the serialized <w:ruby> element.
    """

    xml: str
    kind: Literal["ruby"] = "ruby"


@dataclass(frozen=True, slots=True)
class IRInlinePict:
    """
    w:pict - a VML picture island we do not model. Today only VML horizontal
    rules (a v:shape family element with o:hr="t") are captured here; the
    subtree is kept VERBATIM and mapped to a Run carrying the raw XML on
    CharStyle.pict_xml, which the writer re-emits unchanged. `xml` is the
    serialized <w:pict> element. Not rendered; Word is the ground truth for
    its appearance.
    """

    xml: str
    kind: Literal["pict"] = "pict"


@dataclass(frozen=True, slots=True)
class IRInlineMath:
    """
    Inline equation (w:p-level m:oMath) - becomes a single-U+FFFC run carrying
    the MathML on CharStyle.equation. ``props`` carries run-like metadata the
    w:hyperlink backfill tags on (linkRelId/linkAnchor) so a linked equation
    keeps its hyperlink.
    """

    root: MathRow
    kind: Literal["mathInline"] = "mathInline"
    props: IRRunProps | None = None


@dataclass(frozen=True, slots=True)
class IRInlineBreak:
    """
    w:br / w:cr - a soft break is represented by SOFT_LINE_BREAK in a model run.
    page=True for w:br w:type="page" (→ pageBreakBefore on the follower);
    column=True for w:br w:type="column" (→ columnBreakBefore).
    """

    kind: Literal["break"] = "break"
    page: bool | None = None
    column: bool | None = None
    props: IRRunProps | None = None
    sdt_path: tuple[str, ...] | None = None
    field_id: str | None = None


@dataclass(frozen=True, slots=True)
class IRCrop:
    """
    a:srcRect crop insets, each a 0..1 fraction of the source trimmed off that
    edge (OOXML stores 1/1000 of a percent; the parser normalizes to a fraction).
    """

    left: float
    top: float
    right: float
    bottom: float


@dataclass(frozen=True, slots=True)
class IRAnchorFloat:
    """
    Set for wrapNone anchors (the drawing sits behind/in-front of text, not in
    the flow). Maps to ImageBlock.anchor/ShapeBlock.anchor - positioned
    absolutely, no flow height, no text reflow. EMU offsets stay OOXML units
    (the model's ImageAnchor carries px).
    """

    behind: bool
    offset_x_emu: float
    offset_y_emu: float
    rel_from_h: Literal["page", "margin", "column", "leftMargin", "rightMargin", "character"]
    rel_from_v: Literal["page", "margin", "paragraph", "line", "topMargin", "bottomMargin"]
    decorative: bool | None = None
    # wp:anchor @relativeHeight - stacking order within the layer.
    z: int | None = None


@dataclass(frozen=True, slots=True)
class IRInlineImage:
    """
    Image referenced by a drawing or pict element in a run.
    """

    rel_id: str
    anchored: bool
    kind: Literal["image"] = "image"
    drawing_inline: bool = False
    width_emu: float | None = None
    height_emu: float | None = None
    crop: IRCrop | None = None
    # pic spPr a:xfrm@rot in degrees (OOXML stores 60000ths) → ImageBlock.rotation.
    rotation_deg: float | None = None
    # For wp:anchor: square = text wraps around (maps to ImageBlock.wrap);
    # block = wrap mode the model can't express (none/topAndBottom).
    anchor_wrap: Literal["square", "block"] | None = None
    # wp:positionH/wp:align when present.
    anchor_align: Literal["left", "right", "center"] | None = None
    # wp:positionV/wp:align (or VML mso-position-vertical:center) when present.
    anchor_valign: Literal["top", "center", "bottom"] | None = None
    # wp14:anchorId / wp14:editId on the wp:inline|wp:anchor container - Word's
    # persistent drawing ids, preserved verbatim → ImageBlock.drawingId.
    anchor_id: str | None = None
    edit_id: str | None = None
    alt_text: str | None = None
    anchor_float: IRAnchorFloat | None = None
    # Verbatim `wp:wrap*` child of a `wp:anchor`, when present. Re-emitted
    # verbatim by the writer so wrap sides (wrapText) and polygons
    # (wrapTight/wrapThrough) survive the round trip. None keeps the
    # default emission path.
    wrap_xml: str | None = None
    # Relationship to the SVG companion of the fallback blip, in the same part.
    svg_rel_id: str | None = None
    props: IRRunProps | None = None
    sdt_path: tuple[str, ...] | None = None
    field_id: str | None = None


@dataclass(frozen=True, slots=True)
class IRShapeFillSolid:

    color: str


@dataclass(frozen=True, slots=True)
class IRShapeFillNone:

    none: Literal[True] = True


IRShapeFill = IRShapeFillSolid | IRShapeFillNone


@dataclass(frozen=True, slots=True)
class IRShapeStrokeSolid:

    color: str
    width_pt: float
    # a:ln a:prstDash - raw OOXML name (unlike the model's ShapeDash literal).
    dash: str | None = None


@dataclass(frozen=True, slots=True)
class IRShapeStrokeNone:

    none: Literal[True] = True


IRShapeStroke = IRShapeStrokeSolid | IRShapeStrokeNone


@dataclass(frozen=True, slots=True)
class IRShapeGroup:
    """
    The group's child coordinate space (a:chOff/a:chExt, EMU) and its member
    drawings. Maps to ShapeBlock.group.
    """

    child_off_x_emu: float
    child_off_y_emu: float
    child_ext_x_emu: float
    child_ext_y_emu: float
    children: tuple[IRShapeChild, ...]


@dataclass(frozen=True, slots=True)
class IRShapeChild:
    """
    A shape at its local rect (a:xfrm a:off/a:ext in the child coordinate
    space), which may itself be a nested group.
    """

    # a:off x/y in the child coordinate space (EMU).
    x_emu: float
    y_emu: float
    preset: str
    # a:ext cx/cy in the child coordinate space (EMU).
    width_emu: float | None
    height_emu: float | None
    # a:avLst → a:gd (name → the numeric value of its `val N` formula).
    adjust: dict[str, float] | None = None
    # a:custGeom freeform path (normalized) when this member is a custom shape.
    custom: ShapePath | None = None
    rotation_deg: float | None = None
    fill: IRShapeFill | None = None
    stroke: IRShapeStroke | None = None
    # Verbatim `<a:gradFill>` / `<a:pattFill>` child of a:spPr (capture-only;
    # the painter does not render it yet). Re-emitted in place of a modeled
    # fill by the writer. Mutually exclusive with `fill` - when this is set,
    # `fill` MUST be None.
    fill_extra_xml: str | None = None
    # Verbatim `<a:effectLst>` / `<a:effectDag>` child of a:spPr (capture-only;
    # no effect rendering yet). Re-emitted after a:ln by the writer.
    effect_extra_xml: str | None = None
    # Relationship id of the `<a:blipFill>` picture fill's image part (the
    # `r:embed`/`r:link` on its `a:blip`), when the shape carries one. The
    # mapper resolves it through the media store; the raw rId does not survive
    # re-export.
    fill_image_rel_id: str | None = None
    # True only for a plain `<a:stretch><a:fillRect/></a:stretch>` without
    # source-rectangle cropping or tile mode.
    fill_image_stretch: bool = False
    text: tuple[IRBlock, ...] | None = None
    text_vertical_anchor: Literal["t", "ctr", "b"] | None = None
    text_insets_emu: tuple[float | None, float | None, float | None, float | None] | None = None
    # True when wps:bodyPr carries `<a:spAutoFit/>`: the box grows to its text.
    text_auto_fit: bool | None = None
    # True when wps:bodyPr carries wrap='none': the text body never wraps.
    text_wrap_none: bool | None = None
    # Set when this member is itself a nested group.
    group: IRShapeGroup | None = None


@dataclass(frozen=True, slots=True)
class IRInlineShape:
    """
    w:drawing → …/wordprocessingShape → wps:wsp - a DrawingML preset shape.
    Becomes a block-level ShapeBlock through the shape mapper. Recognized
    presets map through; unknown presets are still parsed (the mapper maps them
    to rect and warns).
    """

    # a:prstGeom@prst - the raw preset name (rect/ellipse/roundRect/…). Falls
    # back to "rect" when the shape carries custom geometry (a:custGeom) with
    # no preset.
    preset: str
    kind: Literal["shape"] = "shape"
    # a:avLst → a:gd (name → the numeric value of its `val N` formula).
    adjust: dict[str, float] | None = None
    # a:custGeom → a:pathLst/a:path parsed into a normalized (0-1) path - maps
    # to ShapeBlock.geometry.custom. Absent = a preset geometry.
    custom: ShapePath | None = None
    width_emu: float | None = None
    height_emu: float | None = None
    # a:xfrm@rot in degrees (OOXML stores 60000ths of a degree).
    rotation_deg: float | None = None
    # spPr's direct a:solidFill (color) / a:noFill (none); absent = default.
    fill: IRShapeFill | None = None
    # a:ln: a solid stroke (color + point width, optional a:prstDash) or an
    # explicit no-outline.
    stroke: IRShapeStroke | None = None
    # Verbatim `<a:gradFill>` / `<a:pattFill>` child of a:spPr (capture-only;
    # the painter does not render it yet). Re-emitted in place of a modeled
    # fill by the writer. Mutually exclusive with `fill` - when this is set,
    # `fill` MUST be None.
    fill_extra_xml: str | None = None
    # Verbatim `<a:effectLst>` / `<a:effectDag>` child of a:spPr (capture-only;
    # no effect rendering yet). Re-emitted after a:ln by the writer.
    effect_extra_xml: str | None = None
    # Relationship id of the `<a:blipFill>` picture fill's image part (the
    # `r:embed`/`r:link` on its `a:blip`), when the shape carries one. The
    # mapper resolves it through the media store; the raw rId does not survive
    # re-export.
    fill_image_rel_id: str | None = None
    # True only for a plain `<a:stretch><a:fillRect/></a:stretch>` without
    # source-rectangle cropping or tile mode.
    fill_image_stretch: bool = False
    # wps:txbx → w:txbxContent block flow (the text box body) - mapped to
    # ShapeBlock.text (paragraphs only). Absent = no text box.
    text: tuple[IRBlock, ...] | None = None
    text_vertical_anchor: Literal["t", "ctr", "b"] | None = None
    text_insets_emu: tuple[float | None, float | None, float | None, float | None] | None = None
    # True when wps:bodyPr carries `<a:spAutoFit/>`: the box grows to its text.
    text_auto_fit: bool | None = None
    # True when wps:bodyPr carries wrap='none': the text body never wraps.
    text_wrap_none: bool | None = None
    # wpg:wgp group container - the member drawings in their child coordinate
    # space. Maps to ShapeBlock.group through the shape mapper. Absent = a leaf shape.
    group: IRShapeGroup | None = None
    # True when the shape lives in a wp:anchor (out-of-flow), False for wp:inline.
    anchored: bool | None = None
    # For wp:anchor: square = text wraps around (maps to ShapeBlock.wrap);
    # block = a wrap mode the model can't express (none/topAndBottom).
    anchor_wrap: Literal["square", "block"] | None = None
    # wp:positionH/wp:align when present.
    anchor_align: Literal["left", "right", "center"] | None = None
    # wp:positionV/wp:align (or VML mso-position-vertical:center) when present.
    anchor_valign: Literal["top", "center", "bottom"] | None = None
    anchor_float: IRAnchorFloat | None = None
    # Verbatim `wp:wrap*` child of a `wp:anchor`, when present. Re-emitted
    # verbatim by the writer so wrap sides (wrapText) and polygons
    # (wrapTight/wrapThrough) survive the round trip. None keeps the
    # default emission path.
    wrap_xml: str | None = None
    # wp14:anchorId / wp14:editId on the wp:inline|wp:anchor container - preserved verbatim.
    anchor_id: str | None = None
    edit_id: str | None = None
    alt_text: str | None = None


IRInline = (
    IRInlineRun
    | IRInlineMath
    | IRInlineBreak
    | IRInlineImage
    | IRInlineShape
    | IRInlineRuby
    | IRInlinePict
)


@dataclass(frozen=True, slots=True)
class IRWatermark:
    """
    Word's Design > Watermark - a VML text shape (``v:textpath``) a header part
    carries behind the page. Detected while walking a header's ``w:pict`` runs
    and hoisted OUT of the block stream (Word's watermark is document-wide, not a
    body shape), then mapped to ``Document.watermark``.
    """

    # v:textpath@string - the watermark's text (never blank when detected).
    text: str
    # v:textpath style font-family, or Word's default body font.
    font: str = "Calibri"
    # The shape's fillcolor, normalized to ``#RRGGBB``.
    color_hex: str = "#C0C0C0"
    # The shape is turned (rotation != 0) -> drawn corner-to-corner.
    diagonal: bool = True
    # v:fill has opacity < 1 -> drawn semitransparent.
    semitransparent: bool = True


@dataclass(frozen=True, slots=True)
class IRTabStop:

    pos_twips: float
    # val/leader are raw OOXML names.
    val: str | None = None
    leader: str | None = None


@dataclass(frozen=True, slots=True)
class IRParaListRef:

    num_id: str
    level: int
    # ``w:numberingChange``: the list marker BEFORE a tracked renumbering, kept
    # as a verbatim XML subtree - same rule as ``IRParaProps.para_change_xml``.
    numbering_change_xml: str | None = None


@dataclass(frozen=True, slots=True)
class IRColumnEntry:

    w_twips: float
    space_twips: float


@dataclass(frozen=True, slots=True)
class IRColumns:

    # Only count > 1 is meaningful.
    count: int
    space_twips: float | None = None
    # A separator line.
    sep: bool | None = None
    # Explicit per-column widths (w:equalWidth="0").
    cols: tuple[IRColumnEntry, ...] | None = None


@dataclass(frozen=True, slots=True)
class IRSectionPgSize:

    w: float
    h: float


@dataclass(frozen=True, slots=True)
class IRLineNumbering:
    """Line numbering from ``w:lnNumType``.

    ``count_by`` and ``start`` are plain counts, ``distance`` is twips and
    ``restart`` is the raw OOXML enum. Mapped to the model's ``LineNumbering``.
    """

    count_by: int | None = None
    start: int | None = None
    restart: Literal["continuous", "newPage", "newSection"] | None = None
    distance_twips: float | None = None


@dataclass(frozen=True, slots=True)
class IRDocGrid:
    """The section's ``w:docGrid`` (the document/character grid).

    ``type`` is the ST_DocGrid enumeration: ``default`` (the file states a
    grid element but no grid), ``lines`` (line pitch only), ``linesAndChars``
    (line pitch plus character spacing) and ``snapToGrid`` (East-Asian
    snap-to-grid document). ``line_pitch_twips`` (``w:linePitch``) and
    ``char_space_twips`` (``w:charSpace``) stay in twips so the values a
    file carries round-trip without unit loss. ``present`` encodes that the
    element existed: a bare ``<w:docGrid/>`` states nothing yet still belongs
    to the file.
    """

    type: Literal["default", "lines", "linesAndChars", "snapToGrid"] = "default"
    line_pitch_twips: float | None = None
    char_space_twips: float | None = None
    present: bool = True


@dataclass(frozen=True, slots=True)
class IRPageBorderEdge:
    """One page-border edge: ``w:sz`` in eighth-points and ``w:space`` in points."""

    style: str
    sz: float | None = None
    space: float | None = None
    color: str | None = None


@dataclass(frozen=True, slots=True)
class IRPageBorders:

    top: IRPageBorderEdge | None = None
    right: IRPageBorderEdge | None = None
    bottom: IRPageBorderEdge | None = None
    left: IRPageBorderEdge | None = None
    offset_from: Literal["page", "text"] | None = None


@dataclass(frozen=True, slots=True)
class IRParaBorders:
    """
    Mirrors IRBorders but carries the inter-paragraph `between` edge instead
    of the table inside edges.
    """

    top: IRRawBorder | None = None
    left: IRRawBorder | None = None
    bottom: IRRawBorder | None = None
    right: IRRawBorder | None = None
    between: IRRawBorder | None = None


@dataclass(frozen=True, slots=True)
class IRParaProps:

    # w:pStyle reference - recorded now, resolved when StyleResolver lands.
    style_id: str | None = None
    align: Literal["left", "center", "right", "justify"] | None = None
    space_before_twips: float | None = None
    space_after_twips: float | None = None
    # w:spacing/@w:beforeAutospacing / @w:afterAutospacing - Word's
    # "automatic" paragraph spacing (Word's paragraph-spacing behavior); when set, Word
    # ignores the explicit w:before/@w:after and computes the spacing itself.
    space_before_auto: bool | None = None
    space_after_auto: bool | None = None
    # Multiplier - only set when line_rule is "auto" (or absent).
    line_height: float | None = None
    # w:lineRule. "auto" pairs with `line_height` (a 240ths multiplier);
    # "exact"/"atLeast" pair with `line_exact_twips` (w:line as a twips
    # height). An explicit "auto" is kept (not just left absent) so it
    # OVERRIDES an inherited fixed rule through the field-stripping style
    # cascade (mergeProps).
    line_rule: Literal["auto", "exact", "atLeast"] | None = None
    # Fixed line spacing in twips (w:line under line_rule exact/atLeast).
    line_exact_twips: float | None = None
    indent_left_twips: float | None = None
    # w:ind/@w:right|@w:end - right-edge indent.
    indent_right_twips: float | None = None
    # Negative = hanging indent (w:hanging).
    indent_first_line_twips: float | None = None
    # w:keepNext - maps onto ParaStyle.keepWithNext.
    keep_with_next: bool | None = None
    # w:keepLines - maps onto ParaStyle.keepLinesTogether.
    keep_lines_together: bool | None = None
    # w:contextualSpacing - maps onto ParaStyle.contextualSpacing.
    contextual_spacing: bool | None = None
    # w:pPr/w:tabs - raw tab stops (pos in twips; val/leader raw OOXML names).
    tab_stops: tuple[IRTabStop, ...] | None = None
    # w:pPr/w:pPrChange - the format revision this paragraph carries, kept
    # VERBATIM (serialized with entity encoding) rather than decoded: it holds
    # the PREVIOUS pPr, which Word writes with only the properties it changed,
    # so decoding it into IRParaProps would mean inventing the rest. This is a
    # round-trip-only field like suppress_auto_hyphens - it changes nothing
    # about layout, but dropping it silently erased a reviewer's formatting
    # history.
    para_change_xml: str | None = None
    # w:page_break_before - this paragraph starts a new page.
    page_break_before: bool | None = None
    # w:outlineLvl - 0-8. Heading styles set it; drives TOC `\u`/heading detection.
    outline_level: int | None = None
    # w:numPr - list membership. numId "0" / None = explicitly NOT a list
    # (overrides an inherited list from the paragraph style); MISSING = absent.
    list: IRParaListRef | None | MissingType = MISSING
    # w:pPr/w:sectPr - this paragraph ENDS a section. "page" (nextPage/odd/even)
    # implies the following content starts a new page; "continuous" doesn't.
    section_break: Literal["page", "continuous"] | None = None
    # The exact w:sectPr/w:type of the ending section's FOLLOWING section start -
    # "evenPage"/"oddPage" force its first page onto an even/odd page number;
    # "nextColumn" never starts a page - it advances to the next newspaper
    # column (or to the top of the next page when the section is single-column
    # / the break sits in the last column).
    # Absent (or "nextPage") = a plain next-page break.
    section_break_type: (
        Literal["nextPage", "evenPage", "oddPage", "continuous", "nextColumn"] | None
    ) = None
    # The ending section's w:sectPr/w:lnNumType (line numbering), raw OOXML units.
    section_line_numbering: IRLineNumbering | None = None
    # The ending section's page size (twips), when its w:sectPr declares pgSz.
    # A "page" break only forces a new page when this differs from the document's
    # page size - geometry-preserving breaks flow instead of leaving half-empty
    # pages, matching Word.
    section_pg_size: IRSectionPgSize | None = None
    # The ending section's margins (twips) - for a SectionPatch when geometry differs.
    section_margin_twips: TwipsBox | None = None
    # The ending section's newspaper columns (count > 1).
    section_columns: IRColumns | None = None
    # The ending section's w:pgNumType w:start (page-number restart).
    section_page_number_start: int | None = None
    # The ending section's w:pgNumType w:fmt (numbering style), verbatim.
    section_page_number_format: str | None = None
    # The ending section carried a bare <w:pgNumType/> that stated nothing.
    section_page_number_set: bool = False
    # The ending section's w:pgMar header/footer band distances (twips).
    section_header_dist_twips: float | None = None
    section_footer_dist_twips: float | None = None
    # The ending section's w:pgMar/@w:gutter (twips) - the binding margin.
    section_gutter_twips: float | None = None
    # The ending section's w:formProt (forms mode, tri-state like IRSection).
    section_form_prot: bool | None = None
    # The ending section's w:textDirection (verbatim OOXML value).
    section_text_direction: str | None = None
    # The ending section's w:vAlign (verbatim OOXML value: "center", "both",
    # "bottom"; absent = "top").
    section_valign: str | None = None
    # The ending section's w:pgBorders (raw, mapped downstream).
    section_pg_borders: IRPageBorders | None = None
    # The ending section's w:docGrid (the document grid), raw OOXML units.
    section_doc_grid: IRDocGrid | None = None
    # w:sectPr/w:footnotePr - footnote config, verbatim (note-number format,
    # start, restart, position). None when the source sectPr had none.
    section_footnote_pr_xml: str | None = None
    # The ending section's w:endnotePr - same treatment for endnotes.
    section_endnote_pr_xml: str | None = None
    # w:sectPr children we do not model but refuse to drop: verbatim subtrees
    # in source order (bidi, rtlGutter, noEndnote, chapStyle, chapSep,
    # paperSrc, printerSettings, and a w:docGrid whose w:type is not one of
    # the ST_DocGrid spellings). The writer re-emits them.
    section_extra_xml: tuple[str, ...] = ()
    # The ending section's sectPr declares its own header/footer references.
    section_has_bands: bool | None = None
    section_header_refs: BandRefs | None = None
    section_footer_refs: BandRefs | None = None
    section_title_pg: bool | None = None
    # w:pPr/w:rPr - the paragraph MARK's run formatting. Word styles empty
    # paragraphs (and the ¶ itself) with this; we use it for empty-run style.
    mark_run_props: IRRunProps | None = None
    # w:bidi - paragraph base direction is RTL.
    direction: Literal["ltr", "rtl"] | None = None
    # w:pPr/w:pBdr - paragraph border edges (raw, mapped downstream).
    borders: IRParaBorders | None = None
    # A w:pBdr element is present - even if it declares no drawable edge (empty
    # or all-nil), the paragraph EXPLICITLY declares its borders ("no box"),
    # which clears a border box an inherited paragraph style provides.
    # Mirrors IRTableCell/IRTable.bordersSpecified.
    borders_specified: bool | None = None
    # string when the element carries a real fill, None when the element is
    # PRESENT but empty (Word's "Shading → No Color": an explicit override that
    # CLEARS shading inherited from a named style), and MISSING when there's no
    # w:shd at all (inherit from the cascade). The None flows through
    # mergeProps and so overrides an inherited fill, unlike an absent prop.
    shd: str | None | MissingType = MISSING
    # w:widowControl - widow/orphan control (Word default ON; explicit "0" = off).
    widow_control: bool | None = None
    # w:suppressLineNumbers - exclude this paragraph from line numbering.
    suppress_line_numbers: bool | None = None
    # w:textAlignment - vertical line alignment (top/center/bottom/baseline).
    text_alignment: Literal["top", "center", "bottom", "baseline"] | None = None
    # w:mirrorIndents - symmetric indents under mirrored section margins.
    mirror_indents: bool | None = None
    # w:adjustRightInd - auto-adjust the right indent to the document grid.
    adjust_right_ind: bool | None = None
    # w:snapToGrid - snap glyphs to the document grid (Word default ON; explicit "0" = off).
    snap_to_grid: bool | None = None
    # w:suppressAutoHyphens - disable automatic hyphenation.
    suppress_auto_hyphens: bool | None = None
    # w:kinsoku - East-Asian line-break (kinsoku shori) on/off toggle (Word default ON).
    kinsoku: bool | None = None
    # w:overflowPunct - allow punctuation to hang past the margin (Word default ON).
    overflow_punct: bool | None = None
    # w:wordWrap - allow mid-word Latin breaks (Word default ON; explicit "0" = break anywhere).
    word_wrap: bool | None = None
    # w:topLinePunct - compress punctuation at line start (East-Asian).
    top_line_punct: bool | None = None
    # w:autoSpaceDE - auto-space between East-Asian and Latin text (Word default ON).
    auto_space_de: bool | None = None
    # w:autoSpaceDN - auto-space between East-Asian text and numbers (Word default ON).
    auto_space_dn: bool | None = None


@dataclass(frozen=True, slots=True)
class BookmarkMarker:
    """
    Its w:id (pairs start↔end, possibly across paragraphs), w:name (start
    only), and the position within the paragraph text where it sits.
    """

    id: str
    kind: Literal["start", "end"]
    offset: int
    name: str | None = None
    # Count of paragraph inlines emitted BEFORE this marker (its position in
    # XML order). Lets map_to_model shift the offset past only the zero-width
    # inlines (footnote/endnote references, inline equations) that genuinely
    # precede the marker - a distinction the offset alone can't make, since a
    # marker sitting just before such a 0-width inline shares its offset with
    # one sitting just after it. Block-level markers (start of the next
    # paragraph) are 0.
    inline_index: int | None = None


@dataclass(frozen=True, slots=True)
class CommentMarker:
    """
    ``w:commentRangeStart`` / ``w:commentRangeEnd`` - the comment counterpart of
    :class:`BookmarkMarker`, with the same offset/inlineIndex convention so the
    range resolves through the very same zero-width-inline shift.

    There is no name: the id is the OOXML ``w:id`` and it keys the entry in
    ``word/comments.xml``.
    """

    id: str
    kind: Literal["start", "end"]
    # UTF-16 code-unit offset within the paragraph text (see BookmarkMarker).
    offset: int
    # Count of paragraph inlines emitted BEFORE this marker - see BookmarkMarker
    # for why the offset alone is ambiguous. Block-level markers are 0.
    inline_index: int | None = None


@dataclass(frozen=True, slots=True)
class RevisionMarker:
    """
    ``w:ins`` / ``w:del`` / ``w:moveTo`` / ``w:moveFrom`` - one tracked change
    anchored in a paragraph.

    An insertion (or a moved-in span) brackets its text with a ``start``/``end``
    pair exactly like a comment range (the text IS in the paragraph). A deletion
    (or a moved-out span) carries ``kind="point"``: its text is NOT in the
    paragraph (import treats the document as if the change were rejected), so
    one marker at the removal point holds the verbatim text for the writer to
    restore in place.
    """

    id: str
    kind: Literal["start", "end", "point"]
    # UTF-16 code-unit offset within the paragraph text (see BookmarkMarker).
    offset: int
    # ``"ins"``/``"del"``/``"moveTo"``/``"moveFrom"`` - the OOXML element that
    # carried the marker. ``w:moveFrom`` reuses the ``del`` payload shape but
    # emits ``w:t`` (its runs stay CT_R), not ``w:delText``.
    tag: Literal["ins", "del", "moveTo", "moveFrom"] = "ins"
    # Count of paragraph inlines emitted BEFORE this marker - see BookmarkMarker.
    inline_index: int | None = None
    # Point payload: the removed text, verbatim (point markers only).
    text: str = ""
    # ECMA-376 CT_TrackChange attribution, verbatim from the source element.
    author: str = ""
    date: str | None = None
    # ``w:moveFromRangeStart``/``w:moveToRangeStart`` id of the range this move
    # sits inside. Word writes the range
    # markers as SIBLINGS of the move element and pairs them on their own id;
    # several moves may share one range, so the id is carried, not the pair.
    range_id: str | None = None


@dataclass(frozen=True, slots=True)
class IRParagraph:

    props: IRParaProps
    inlines: tuple[IRInline, ...]
    kind: Literal["paragraph"] = "paragraph"
    # w:bookmarkStart names anchored in this paragraph (TOC/cross-ref heuristics).
    bookmarks: tuple[str, ...] | None = None
    # Start/end markers with offsets - resolved to model ranges in map_to_model.
    bookmark_markers: tuple[BookmarkMarker, ...] | None = None
    # w:commentRangeStart/End markers with offsets - resolved to model comment
    # ranges in map_to_model (same shift logic as bookmark markers).
    comment_markers: tuple[CommentMarker, ...] | None = None
    # w:ins / w:del markers with offsets - resolved to model revisions in
    # map_to_model (same shift logic as bookmark/comment markers).
    revision_markers: tuple[RevisionMarker, ...] | None = None
    # Custom-field result membership - mapped onto Block.field_id.
    field_id: str | None = None
    # Block-level content-control ancestry (outer→inner) - mapped onto Block.sdt_path.
    sdt_path: tuple[str, ...] | None = None
    # Set when this paragraph holds a `TOC` field - its verbatim instrText. Lets
    # a headless render anchor a freshly-built TOC at this exact block
    # (map_to_model records the resulting block id), instead of fragile ordinal
    # counting.
    toc_field: str | None = None
    # w14:paraId / w14:textId - Word's persistent paragraph ids, preserved
    # verbatim. map_to_model puts them on the FIRST model block this paragraph
    # produces.
    para_id: str | None = None
    text_id: str | None = None
    # A paragraph that ended up empty because its whole content was field
    # instruction code (begin..separate with no result text). Layout skips
    # these so the field's own code paragraphs take no line (
    # quiet_marks / para.mark.hidden).
    mark_hidden: bool | None = None


@dataclass(frozen=True, slots=True)
class IRBorders:

    top: IRRawBorder | None = None
    left: IRRawBorder | None = None
    bottom: IRRawBorder | None = None
    right: IRRawBorder | None = None
    # Interior horizontal/vertical edges (w:tblBorders only).
    inside_h: IRRawBorder | None = None
    inside_v: IRRawBorder | None = None


@dataclass(frozen=True, slots=True)
class IRCellMargin:
    """
    Cell margins in twips, per side. Any side may be absent (inherits the next
    level of the cascade: cell → table → Word default). w:tcMar / w:tblCellMar.
    """

    top: float | None = None
    right: float | None = None
    bottom: float | None = None
    left: float | None = None


@dataclass(frozen=True, slots=True)
class IRPreferredWidthAbs:
    twips: float
    type: Literal["abs"] = "abs"


@dataclass(frozen=True, slots=True)
class IRPreferredWidthPct:
    # 0..1 fraction of the table width (w:w is fiftieths of a percent).
    frac: float
    type: Literal["pct"] = "pct"


IRPreferredWidth = IRPreferredWidthAbs | IRPreferredWidthPct


@dataclass(frozen=True, slots=True)
class IRTableCell:

    # Full block content: paragraphs, images (inside paragraphs), nested tables.
    blocks: tuple[IRBlock, ...]
    # w:gridSpan - columns this cell covers (1 = normal). Maps to TableCell.col_span.
    grid_span: int
    # w:vMerge continuation - this cell is swallowed by the cell above.
    v_merge_continue: bool
    # w:tcPr/w:tcBorders.
    borders: IRBorders | None = None
    # A w:tcBorders element is present - even if empty (all edges
    # nil/absent), the author explicitly chose this cell's borders, so it must
    # NOT fall back to the renderer's default grid.
    borders_specified: bool | None = None
    # w:tcPr/w:shd -> cell shading, tri-state like the paragraph path: None
    # is an explicit "No Color" clear of a fill inherited from the table or
    # table style, and
    # MISSING when there's no w:shd (inherit through the cell → table →
    # table-style cascade).
    shd: str | None | MissingType = MISSING
    # w:tcPr/w:tcMar - per-side inner padding override (twips).
    margin_twips: IRCellMargin | None = None
    # w:tcPr/w:tcW - preferred cell width. Consulted only in autofit modes
    # (→ TableCell.preferred_width).
    preferred_width: IRPreferredWidth | None = None
    # w:tcPr/w:vAlign - vertical alignment (→ TableCell.v_align).
    # Absent (or "top") = top-aligned, the default.
    v_align: Literal["top", "center", "bottom"] | None = None
    # w:tcPr/w:textDirection - text flow direction (→ TableCell.text_direction).
    # Absent (or "lrTb") = normal horizontal text.
    text_direction: Literal["lrTb", "tbRl", "btLr", "lrTbV", "tbRlV", "tbLrV"] | None = None
    # w:tcPr/w:noWrap - suppress content wrapping (→ TableCell.no_wrap).
    no_wrap: bool | None = None
    # w:tcPr/w:tcFitText - fit text to width (→ TableCell.fit_text).
    fit_text: bool | None = None
    # w:tcPr/w:hideMark - ignore the end-of-cell mark for row height (→ TableCell.hide_mark).
    hide_mark: bool | None = None
    # w:tcPr/w:tcPrChange - the cell properties BEFORE a tracked change,
    # kept as a serialized subtree (same rule as IRParaProps.para_change_xml).
    cell_change_xml: str | None = None
    # w:cellIns / w:cellDel / w:cellMerge - tracked cell insertion/deletion/merge
    # marks, kept as ONE verbatim subtree in TCPR order (the writer's string-based
    # order_children ranks the blob by its first tag, cellIns, which sits exactly
    # here). Absence is not preserved — no marks is no blob.
    cell_mark_xml: str | None = None
    # w:hMerge - legacy horizontal merge (still produced by LibreOffice and by
    # Word when the file was saved from it). Absent / "continue" swallows the
    # cell into the one before it; "restart" begins a new merge group.
    h_merge: str | None = None
    # w:cnfStyle -- conditional-formatting style id, verbatim (e.g. "firstRow").
    # Ranked before w:tcW by the writer's TCPR order.
    cnf_style: str | None = None


@dataclass(frozen=True, slots=True)
class IRTableRowProps:
    height_twips: float | None = None
    height_rule: Literal["atLeast", "exact"] | None = None
    # w:cantSplit - the row may not break across pages.
    cant_split: bool | None = None
    # w:tblHeader - repeat the row as a header on each page.
    tbl_header: bool | None = None
    # w:trPr/w:trPrChange - the row properties BEFORE a tracked change,
    # kept as a serialized subtree (same rule as IRParaProps.para_change_xml).
    row_change_xml: str | None = None
    # w:tr/w:tblPrEx (CT_TblPrEx, ECMA-376 §17.4.61) - the TABLE properties this
    # row overrides. Kept as a serialized subtree so width/align/indent/layout/
    # margins we do not model still round-trip (same rule as row_change_xml).
    tbl_prex_xml: str | None = None
    # The same bag's w:tblBorders, decoded so the row's borders win over the
    # table's for this row's cells (the one exception we render).
    row_borders: IRBorders | None = None


@dataclass(frozen=True, slots=True)
class IRTableRow:

    cells: tuple[IRTableCell, ...]
    # w:trPr row properties (→ TableRow.props). height_twips/height_rule from
    # w:trHeight; cant_split from w:cantSplit; tbl_header from w:tblHeader.
    props: IRTableRowProps | None = None
    # w:gridBefore / w:gridAfter - a leading/trailing span of EMPTY grid
    # columns this row does not occupy (ECMA-376, CT_Tr). Kept verbatim on
    # the row so the export can re-emit the row as short as the source.
    grid_before: int | None = None
    grid_after: int | None = None
    # w:wBefore / w:wAfter - the width of the leading/trailing empty columns.
    grid_before_width: IRPreferredWidth | None = None
    grid_after_width: IRPreferredWidth | None = None


@dataclass(frozen=True, slots=True)
class IRTableFloat:
    """
    w:tblpPr - table floating position relative to the anchor frame.
    Presence makes the table float. Sizes in twips (dxa); absent fields
    inherit Word's float defaults (column anchor, text vertical anchor).
    horz_anchor may carry the non-conforming token "column" (LibreOffice and
    Word both emit it); it round-trips verbatim.
    """

    horz_anchor: Literal["margin", "page", "column"] | None = None
    vert_anchor: Literal["text", "margin", "page"] | None = None
    # w:tblpX / w:tblpY - explicit signed offsets (twips).
    left_offset_twips: float | None = None
    top_offset_twips: float | None = None
    # w:tblpXSpec / w:tblpYSpec - alignment hint; supersedes the offset on the same axis.
    left_align: Literal["left", "center", "right", "inside", "outside"] | None = None
    top_align: Literal["top", "center", "bottom", "inside", "outside"] | None = None
    # w:leftFromText / w:rightFromText / w:topFromText / w:bottomFromText -
    # distances (twips, unsigned) kept free of flowing text.
    left_from_text_twips: float | None = None
    right_from_text_twips: float | None = None
    top_from_text_twips: float | None = None
    bottom_from_text_twips: float | None = None


@dataclass(frozen=True, slots=True)
class IRTableLook:

    first_row: bool | None = None
    last_row: bool | None = None
    first_col: bool | None = None
    last_col: bool | None = None
    band_rows: bool | None = None
    band_cols: bool | None = None


@dataclass(frozen=True, slots=True)
class IRTable:

    rows: tuple[IRTableRow, ...]
    kind: Literal["table"] = "table"
    # w:tblGrid/w:gridCol widths - become TableBlock.col_fractions.
    col_widths_twips: tuple[float, ...] | None = None
    # w:tblPr/w:tblLayout + w:tblW → column-sizing strategy. Absent = fixed.
    width_mode: Literal["fixed", "autofitContents", "autofitWindow"] | None = None
    # w:tblPr/w:tblW preferred TOTAL width on a fixed-layout table (→
    # TableBlock.preferred_width). preferred_width_twips = absolute dxa;
    # preferred_width_pct = 0..100 percent.
    preferred_width_twips: float | None = None
    preferred_width_pct: float | None = None
    # w:tblPr/w:jc → table alignment within the content width (→ TableBlock.align).
    align: Literal["left", "center", "right"] | None = None
    # w:tblPr/w:tblInd preferred indent in twips (dxa) (→ TableBlock.indent_px).
    indent_twips: float | None = None
    # w:tblPr/w:bidiVisual → render columns right-to-left (→ TableBlock.bidi_visual).
    bidi_visual: bool | None = None
    # w:tblPr/w:tblOverlap → floating-table overlap behavior (→ TableBlock.overlap).
    # w:tblPr/w:tblpPr - the table floats. Capture-only for layout until the
    # floating-tables layout phase lands; kept for round-trip fidelity.
    float_props: IRTableFloat | None = None
    # w:tblPr/w:tblOverlap - floating-table overlap behavior.
    overlap: Literal["never", "overlap"] | None = None
    # w:tblPr/w:tblCaption → table title/caption (→ TableBlock.caption).
    caption: str | None = None
    # w:tblPr/w:tblDescription → table alt text (→ TableBlock.description).
    description: str | None = None
    # w:tblPr/w:tblStyle - table style id (its borders/shd are the cascade base).
    style_id: str | None = None
    # w:tblPr/w:tblLook - which conditional bands of the table style are active.
    look: IRTableLook | None = None
    # w:tblPr/w:tblBorders.
    borders: IRBorders | None = None
    # A w:tblBorders element is present - even if empty, the table explicitly
    # declares its borders (e.g. "no borders"), suppressing the default grid.
    borders_specified: bool | None = None
    # w:tblPr/w:shd → cell shading applied to every cell unless overridden,
    # (a table-level clear of a fill inherited from the table style), or
    # MISSING (inherit).
    shd: str | None | MissingType = MISSING
    # w:tblPr/w:tblCellMar - table-wide cell-margin default (twips), the base
    # each cell's own w:tcMar overrides per side.
    cell_margin_twips: IRCellMargin | None = None
    # Custom-field result membership - mapped onto Block.field_id.
    field_id: str | None = None
    # Block-level content-control ancestry (outer→inner) - mapped onto Block.sdt_path.
    sdt_path: tuple[str, ...] | None = None
    # w:tblPr/w:tblPrChange - the table properties BEFORE a tracked change,
    # kept as a serialized subtree (same rule as IRParaProps.para_change_xml).
    tbl_change_xml: str | None = None


@dataclass(frozen=True, slots=True)
class IRMath:

    root: MathRow
    display: bool
    kind: Literal["math"] = "math"
    # m:oMathParaPr/m:jc - mapped onto EquationBlock.align.
    align: Literal["left", "center", "right"] | None = None
    # Uniform size multiplier from the equation paragraph's run font size
    # (w:pPr/w:rPr/w:sz relative to the base display size) - mapped onto
    # EquationBlock.scale. Absent when the equation is at its default size.
    scale: float | None = None
    # Paragraph style is used for unsized display math when the equation does
    # not carry explicit size formatting.
    paragraph_style_id: str | None = None
    inherit_default_size: bool = False
    # Custom-field result membership - mapped onto Block.field_id.
    field_id: str | None = None
    # Block-level content-control ancestry - mapped onto Block.sdt_path.
    sdt_path: tuple[str, ...] | None = None


IRBlock = IRParagraph | IRTable | IRMath

# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class IRListLevel:

    # Raw w:numFmt w:val ("decimal", "bullet", "lowerRoman", "none", …).
    format: str
    # Raw w:lvlText w:val - "%1." pattern, or the bullet glyph for bullets.
    lvl_text: str
    start: int
    indent_left_twips: float | None = None
    hanging_twips: float | None = None
    # w:lvl/w:rPr - marker glyph styling (esp. the bullet font).
    marker_run_props: IRRunProps | None = None
    # w:lvlRestart w:val - this level restarts counting after level N.
    restart: int | None = None
    # w:isLgl - Word's "legal view": render this field during a legal-number display.
    is_legal: bool = False
    # w:lvlJc w:val - marker justification ("start" / "center" / "end").
    jc: str | None = None
    suffix: str | None = None


@dataclass(frozen=True, slots=True)
class IRListDefinition:

    # numId (the id space paragraphs reference via w:numPr/w:numId).
    id: str
    levels: tuple[IRListLevel | None, ...]
    # w:abstractNum/w:styleLink w:val - paragraph style this abstract num
    # definition belongs to, verbatim. Kept as a raw style id; None when the
    # source had none. Round-trip-only.
    style_link: str | None = None
    # w:abstractNum/w:numStyleLink w:val - same treatment.
    num_style_link: str | None = None
    counter_group: str | None = None
    base_levels: tuple[IRListLevel | None, ...] | None = None
    start_overrides: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True, slots=True)
class IRSection:

    page_width_twips: float | None = None
    page_height_twips: float | None = None
    # inlines { top, right, bottom, left } here - see TwipsBox note above.
    margin_twips: TwipsBox | None = None
    # w:pgMar/@w:header and @w:footer - band distances from the page edges (twips).
    header_dist_twips: float | None = None
    footer_dist_twips: float | None = None
    # w:pgMar/@w:gutter - the binding margin (twips) Word adds to the inside edge.
    gutter_twips: float | None = None
    # w:headerReference / w:footerReference by type - r:id into the document
    # part's rels; the referenced parts are parsed separately. Variants are
    # gated downstream (first by w:titlePg, even by settings evenAndOdd).
    header_refs: BandRefs | None = None
    footer_refs: BandRefs | None = None
    # w:titlePg - this section has a distinct first-page header/footer.
    title_pg: bool | None = None
    # w:formProt - forms-mode for this section (TRI-STATE: None = absent, True =
    # bare <w:formProt/>, False = w:val="0"). Round-tripped only; solidwriting
    # has no document-protection subsystem to enforce it with.
    form_prot: bool | None = None
    # w:textDirection - which way the section's text runs. Kept verbatim (the
    # six OOXML spellings) so an explicit "lrTb" survives; the vertical ones
    # turn the text area, headers and footers stay horizontal.
    text_direction: str | None = None
    # w:vAlign - the section's vertical alignment (verbatim OOXML: "center",
    # "both" = Word's "Justified", "bottom"). Absent (None) = "top".
    valign: str | None = None
    # w:cols - newspaper columns (only count > 1 is meaningful). sep = a
    # separator line; cols = explicit per-column widths (w:equalWidth="0").
    columns: IRColumns | None = None
    # w:pgNumType w:start - restart page numbering at this value.
    page_number_start: int | None = None
    # w:pgNumType w:fmt - the numbering style, verbatim (decimal, lowerRoman...).
    page_number_format: str | None = None
    # A <w:pgNumType/> element was present but stated nothing at all.
    page_number_set: bool = False
    # w:pgBorders - page border box (raw twips/eighth-points, mapped downstream).
    page_borders: IRPageBorders | None = None
    # w:lnNumType - line numbering (raw OOXML units, mapped downstream).
    line_numbering: IRLineNumbering | None = None
    # w:sectPr/w:docGrid (the document grid), raw OOXML units.
    doc_grid: IRDocGrid | None = None
    # w:sectPr/w:type on the BODY section - an even/odd page-parity start for
    # the final section. Absent (or "nextPage") = a plain next-page start.
    break_type: Literal["nextPage", "evenPage", "oddPage", "continuous", "nextColumn"] | None = None
    # ``w:sectPrChange``: the section properties BEFORE a tracked change, kept
    # as a verbatim XML subtree - same rule as ``IRParaProps.para_change_xml``.
    sect_change_xml: str | None = None
    # w:sectPr/w:footnotePr - footnote config, verbatim (note-number format,
    # start, restart, position). None when the source sectPr had none.
    footnote_pr_xml: str | None = None
    # The body section's w:endnotePr - same treatment for endnotes.
    endnote_pr_xml: str | None = None
    # w:sectPr children with no model home (w:paperSrc, ...) kept
    # as verbatim XML subtrees - the writer re-emits them. Never semantically
    # modeled; byte preservation only. A w:docGrid whose w:type is not one of
    # the ST_DocGrid spellings lands here too.
    extra_xml: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class BandRefs:

    default: str | None = None
    first: str | None = None
    even: str | None = None


@dataclass(frozen=True, slots=True)
class IRDocument:

    blocks: tuple[IRBlock, ...]
    section: IRSection | None
    # Content controls found in the body (header/footer parsing extends it -
    sdts: dict[str, IRSdtProps]
    # Custom (non-built-in) complex fields captured in the body, keyed by id.
    fields: dict[str, FieldDef] | None = None
    # w:document/w:background @w:color - document-global page fill ("RRGGBB").
    page_color_hex: str | None = None
