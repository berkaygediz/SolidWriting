# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Write ``settings.xml`` with the document-level settings the model round-trips: distinct
even/odd headers and footers, mirrored inside/outside margins, background-shape display (so
OOXML paints the page colour), a non-default tab interval (``w:defaultTabStop``), any
``w:compat`` flags, and an optional ``w:updateFields`` flag that asks OOXML to refresh fields
on open.

Unmodeled children are captured VERBATIM on import (``capture_settings_children``) when the
CT_Settings catalog allows it and re-emitted in schema order (``SETTINGS_CATALOG``); anything
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from unified_libs.xml.emitter import stringify_verbatim
from unified_libs.xml.model import XmlNode
from unified_libs.xml.write import WML_NS, XML_DECL, el

from solidwriting.formats.docx.types import WarningSink
from solidwriting.formats.docx.xml import parse_xml, root_el
from solidwriting.formats.export_units import px_to_twips

__all__ = ["CompatSetting", "SETTINGS_CATALOG", "SettingsXmlOptions", "settings_xml"]

_WORD_NS = WML_NS["xmlns:w"]
_MATH_NS = WML_NS["xmlns:m"]
_SCHEMA_LIBRARY_NS = "http://schemas.openxmlformats.org/schemaLibrary/2006/main"
_W15_GUID_RE = re.compile(
    r"^\{?[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}\}?$"
)
_W14_HEX_RE = re.compile(r"^[0-9A-Fa-f]{8}$")


def _emit_doc_id(doc_id: str | None, captured: tuple[str, ...]) -> tuple[int, str] | None:
    """Emit ``w15:docId`` only for valid ST_Guid values; fall back to ``w14:docId``."""
    if not doc_id:
        return None
    if _W15_GUID_RE.match(doc_id):
        return (_DOC_ID_RANK, el("w15:docId", {"w15:val": doc_id}))
    if _W14_HEX_RE.match(doc_id):
        if any("docId" in frag and "w14" in frag for frag in captured):
            return None
        return (_CATALOG_RANK[(_W14_NS, "docId")], el("w14:docId", {"w14:val": doc_id}))
    return None
_W15_NS = "http://schemas.microsoft.com/office/word/2012/wordml"
_W14_NS = WML_NS["xmlns:w14"]
_RELATIONSHIPS_NS = WML_NS["xmlns:r"]
_XML_NS = "http://www.w3.org/XML/1998/namespace"

# CT_Settings xsd:sequence (ECMA-376 Transitional, as published in
# python-openxml/python-docx ``src/docx/oxml/settings.py`` ``_tag_seq``, verified
# 2026-11-18 @ master; 98 entries). Rank = index (emission order). The
# ``w15:docId`` is modeled separately and emitted after retained extensions.
SETTINGS_CATALOG: tuple[str, ...] = (
    "w:writeProtection",            # 0
    "w:view",                       # 1
    "w:zoom",                       # 2
    "w:removePersonalInformation",  # 3
    "w:removeDateAndTime",          # 4
    "w:doNotDisplayPageBoundaries",  # 5
    "w:displayBackgroundShape",     # 6
    "w:printPostScriptOverText",    # 7
    "w:printFractionalCharacterWidth",  # 8
    "w:printFormsData",             # 9
    "w:embedTrueTypeFonts",         # 10
    "w:embedSystemFonts",           # 11
    "w:saveSubsetFonts",            # 12
    "w:saveFormsData",              # 13
    "w:mirrorMargins",              # 14
    "w:alignBordersAndEdges",       # 15
    "w:bordersDoNotSurroundHeader",  # 16
    "w:bordersDoNotSurroundFooter",  # 17
    "w:gutterAtTop",                # 18
    "w:hideSpellingErrors",         # 19
    "w:hideGrammaticalErrors",      # 20
    "w:activeWritingStyle",         # 21
    "w:proofState",                 # 22
    "w:formsDesign",                # 23
    "w:attachedTemplate",           # 24
    "w:linkStyles",                 # 25
    "w:stylePaneFormatFilter",      # 26
    "w:stylePaneSortMethod",        # 27
    "w:documentType",               # 28
    "w:mailMerge",                  # 29
    "w:revisionView",               # 30
    "w:trackRevisions",             # 31
    "w:doNotTrackMoves",            # 32
    "w:doNotTrackFormatting",       # 33
    "w:documentProtection",         # 34
    "w:autoFormatOverride",         # 35
    "w:styleLockTheme",             # 36
    "w:styleLockQFSet",             # 37
    "w:defaultTabStop",             # 38
    "w:autoHyphenation",            # 39
    "w:consecutiveHyphenLimit",     # 40
    "w:hyphenationZone",            # 41
    "w:doNotHyphenateCaps",         # 42
    "w:showEnvelope",               # 43
    "w:summaryLength",              # 44
    "w:clickAndTypeStyle",          # 45
    "w:defaultTableStyle",          # 46
    "w:evenAndOddHeaders",          # 47
    "w:bookFoldRevPrinting",        # 48
    "w:bookFoldPrinting",           # 49
    "w:bookFoldPrintingSheets",     # 50
    "w:drawingGridHorizontalSpacing",  # 51
    "w:drawingGridVerticalSpacing",  # 52
    "w:displayHorizontalDrawingGridEvery",  # 53
    "w:displayVerticalDrawingGridEvery",  # 54
    "w:doNotUseMarginsForDrawingGridOrigin",  # 55
    "w:drawingGridHorizontalOrigin",  # 56
    "w:drawingGridVerticalOrigin",  # 57
    "w:doNotShadeFormData",         # 58
    "w:noPunctuationKerning",       # 59
    "w:characterSpacingControl",    # 60
    "w:printTwoOnOne",              # 61
    "w:strictFirstAndLastChars",    # 62
    "w:noLineBreaksAfter",          # 63
    "w:noLineBreaksBefore",         # 64
    "w:savePreviewPicture",         # 65
    "w:doNotValidateAgainstSchema",  # 66
    "w:saveInvalidXml",             # 67
    "w:ignoreMixedContent",         # 68
    "w:alwaysShowPlaceholderText",  # 69
    "w:doNotDemarcateInvalidXml",   # 70
    "w:saveXmlDataOnly",            # 71
    "w:useXSLTWhenSaving",          # 72
    "w:saveThroughXslt",            # 73
    "w:showXMLTags",                # 74
    "w:alwaysMergeEmptyNamespace",  # 75
    "w:updateFields",               # 76
    "w:hdrShapeDefaults",           # 77
    "w:footnotePr",                 # 78
    "w:endnotePr",                  # 79
    "w:compat",                     # 80
    "w:docVars",                    # 81
    "w:rsids",                      # 82
    "m:mathPr",                     # 83
    "w:attachedSchema",             # 84
    "w:themeFontLang",              # 85
    "w:clrSchemeMapping",           # 86
    "w:doNotIncludeSubdocsInStats",  # 87
    "w:doNotAutoCompressPictures",  # 88
    "w:forceUpgrade",               # 89
    "w:captions",                   # 90
    "w:readModeInkLockDown",        # 91
    "w:smartTagType",               # 92
    "sl:schemaLibrary",             # 93
    "w:shapeDefaults",              # 94
    "w:doNotEmbedSmartTags",        # 95
    "w:decimalSymbol",              # 96
    "w:listSeparator",              # 97
)

# ``w15:docId`` is modeled separately from the standard settings sequence.

_PREFIX_NS = {
    "w": _WORD_NS,
    "m": _MATH_NS,
    "sl": _SCHEMA_LIBRARY_NS,
    "w15": _W15_NS,
}

_TAG_RANK = {tag: index for index, tag in enumerate(SETTINGS_CATALOG)}

# (namespace, local) -> rank. Standard ranks correspond to catalog indices.
_CATALOG_RANK: dict[tuple[str, str], int] = {}
for _tag in SETTINGS_CATALOG:
    _prefix, _, _local = _tag.partition(":")
    _CATALOG_RANK[(_PREFIX_NS[_prefix], _local)] = _TAG_RANK[_tag]

# Office extensions follow the standard settings sequence. These are retained
# as opaque XML; their application behavior is not modeled.
_CATALOG_RANK[(_W14_NS, "docId")] = len(SETTINGS_CATALOG)
_CATALOG_RANK[(_W14_NS, "defaultImageDpi")] = len(SETTINGS_CATALOG) + 1
_CATALOG_RANK[(_W15_NS, "chartTrackingRefBased")] = len(SETTINGS_CATALOG) + 2
_DOC_ID_RANK = len(SETTINGS_CATALOG) + 3

# CT_Compat's legacy on/off children, in schema order. These are retained for
# OOXML; only the separately modeled HTML-spacing flag affects layout here.
COMPAT_LEGACY_FLAGS = (
    "useSingleBorderforContiguousCells", "wpJustification", "noTabHangInd", "noLeading",
    "spaceForUL", "noColumnBalance", "balanceSingleByteDoubleByteWidth", "noExtraLineSpacing",
    "doNotLeaveBackslashAlone", "ulTrailSpace", "doNotExpandShiftReturn",
    "spacingInWholePoints", "lineWrapLikeWord6", "printBodyTextBeforeHeader", "printColBlack",
    "wpSpaceWidth", "showBreaksInFrames", "subFontBySize", "suppressBottomSpacing",
    "suppressTopSpacing", "suppressSpacingAtTopOfPage", "suppressTopSpacingWP",
    "suppressSpBfAfterPgBrk", "swapBordersFacingPages", "convMailMergeEsc",
    "truncateFontHeightsLikeWP6", "mwSmallCaps", "usePrinterMetrics",
    "doNotSuppressParagraphBorders", "wrapTrailSpaces", "footnoteLayoutLikeWW8",
    "shapeLayoutLikeWW8", "alignTablesRowByRow", "forgetLastTabAlignment",
    "adjustLineHeightInTable", "autoSpaceLikeWord95", "noSpaceRaiseLower",
    "doNotUseHTMLParagraphAutoSpacing", "layoutRawTableWidth", "layoutTableRowsApart",
    "useWord97LineBreakRules", "doNotBreakWrappedTables", "doNotSnapToGridInCell",
    "selectFldWithFirstOrLastChar", "applyBreakingRules", "doNotWrapTextWithPunct",
    "doNotUseEastAsianBreakRules", "useWord2002TableStyleRules", "growAutofit",
    "useFELayout", "useNormalStyleForList", "doNotUseIndentAsNumberingTabStop",
    "useAltKinsokuLineBreakRules", "allowSpaceOfSameStyleInTable", "doNotSuppressIndentation",
    "doNotAutofitConstrainedTables", "autofitToFirstFixedWidthCell", "underlineTabInNumList",
    "displayHangulFixedWidth", "splitPgBreakAndParaMark", "doNotVertAlignCellWithSp",
    "doNotBreakConstrainedForcedTable", "doNotVertAlignInTxbx", "useAnsiKerningPairs",
    "cachedColBalance",
)


def _catalog_rank(tag: str) -> int:
    return _TAG_RANK.get(tag, len(SETTINGS_CATALOG))


# Class A - modeled children: decoded on import and re-emitted from the model.
# They are never verbatim-captured. (The five children that would ride the
# narrow retained-settings allowlist - ``w:view``/``w:zoom``/``w:proofState``/
# ``w:removePersonalInformation``/``w:removeDateAndTime`` - are catalog members
# and now round-trip through the verbatim capture like every other catalog
# child; they have no model of their own.)
_CLASS_A_KEYS = frozenset(
    {
        (_WORD_NS, local)
        for local in (
            "displayBackgroundShape",
            "embedTrueTypeFonts",
            "mirrorMargins",
            "documentProtection",
            "defaultTabStop",
            "autoHyphenation",
            "consecutiveHyphenLimit",
            "hyphenationZone",
            "doNotHyphenateCaps",
            "evenAndOddHeaders",
            "updateFields",
            "compat",
        )
    }
    | {(_W15_NS, "docId")}
)
# The former nonstandard element name, still accepted by the evenAndOddHeaders
# decode shim. Skipped without a warning (the flag re-emits as evenAndOddHeaders).
_LEGACY_EVEN_ODD_KEY = (_WORD_NS, "evenAndOddHeadersAndFooters")


def _expanded_name(
    name: str, namespaces: dict[str, str], *, attribute: bool = False
) -> tuple[str, str]:
    prefix, sep, local = name.partition(":")
    if sep:
        return namespaces.get(prefix, ""), local
    return ("" if attribute else namespaces.get("", "")), prefix


def _root_namespaces(root: XmlNode) -> dict[str, str]:
    namespaces = {
        key[6:]: value
        for key, value in root.attributes.items()
        if key.startswith("xmlns:")
    }
    namespaces[""] = root.attributes.get("xmlns", "")
    return namespaces


def _namespace_map(root: XmlNode, child: XmlNode) -> dict[str, str]:
    namespaces = {
        key[6:]: value
        for key, value in (root.attributes | child.attributes).items()
        if key.startswith("xmlns:")
    }
    namespaces[""] = child.attributes.get("xmlns", root.attributes.get("xmlns", ""))
    return namespaces


def _writer_root_attributes() -> dict[str, str]:
    """The declarations the writer's ``<w:settings>`` root binds.

    A captured subtree may rely on these bindings (they are emitted on the
    root), on bindings declared inside the subtree itself (they ride in the
    verbatim bytes) - or on nothing, which is exactly what fails at capture.
    """
    ns = dict(WML_NS)
    ns["xmlns:w15"] = _W15_NS
    return ns


def _writer_seed() -> dict[str, str]:
    seed = {
        key[6:]: value
        for key, value in _writer_root_attributes().items()
        if key.startswith("xmlns:")
    }
    seed["xml"] = _XML_NS
    return seed


def _binding_problem(
    prefix: str,
    scope: dict[str, str],
    local: set[str],
    seed: dict[str, str],
) -> bool:
    """True when the prefix's binding would not survive emission."""
    if prefix == "xml":
        return False  # built in, needs no declaration
    if prefix in local:
        # Declared inside the captured subtree; the declaration rides in the
        # emitted bytes, so any non-empty URI is consistent at both ends.
        return not bool(scope.get(prefix))
    relied_on = scope.get(prefix)
    if relied_on is None:
        # Unnamespaced at both ends (unprefixed attribute, or unprefixed
        # element with no default namespace anywhere) is fine; a prefix that
        # only resolved via the original root's declarations is not.
        return prefix != ""
    return seed.get(prefix) != relied_on


def _subtree_problems(
    node: XmlNode,
    scope: dict[str, str],
    local: set[str],
    seed: dict[str, str],
) -> list[str]:
    """Collect capture-blocking problems in a candidate Class B subtree.

    ``scope`` tracks bindings visible at this level (the original root's, then
    each subtree declaration); ``local`` tracks the prefixes declared inside the
    captured subtree. Returns ``"relationship"`` for an attribute in the office
    relationships namespace and ``"declaration"`` for a prefix whose binding
    would not survive emission.
    """
    scope = dict(scope)
    local = set(local)
    for key, value in node.attributes.items():
        if key == "xmlns":
            scope[""] = value
            local.add("")
        elif key.startswith("xmlns:"):
            prefix = key[6:]
            scope[prefix] = value if value.strip() else ""
            local.add(prefix)
    problems: list[str] = []
    prefix, sep, _ = node.tagName.partition(":")
    if _binding_problem(prefix if sep else "", scope, local, seed):
        problems.append("declaration")
    for key in node.attributes:
        if key == "xmlns" or key.startswith("xmlns:"):
            continue
        attr_prefix, attr_sep, _ = key.partition(":")
        if not attr_sep:
            continue  # unprefixed attributes are never namespaced
        if scope.get(attr_prefix) == _RELATIONSHIPS_NS:
            problems.append("relationship")
            continue
        if _binding_problem(attr_prefix, scope, local, seed):
            problems.append("declaration")
    for child in node.children:
        if isinstance(child, XmlNode):
            problems.extend(_subtree_problems(child, scope, local, seed))
    return problems


def _fragment_ranks(fragments: tuple[str, ...]) -> list[int]:
    """Rank each captured fragment by re-parsing one wrapper document."""
    if not fragments:
        return []
    decls = " ".join(f'{key}="{value}"' for key, value in _writer_root_attributes().items())
    try:
        wrapped = f"<w:settings {decls}>{''.join(fragments)}</w:settings>"
        root = root_el(parse_xml(wrapped, "word/settings.xml"), "w:settings")
        ranks: list[int] = []
        if root is not None:
            for child in root.children:
                if isinstance(child, XmlNode):
                    namespaces = _namespace_map(root, child)
                    ranks.append(
                        _CATALOG_RANK.get(
                            _expanded_name(child.tagName, namespaces), len(SETTINGS_CATALOG)
                        )
                    )
        if len(ranks) == len(fragments):
            return ranks
    except Exception:
        pass
    # Defensive: an invalid fragment (hand-built options) still emits, last.
    return [len(SETTINGS_CATALOG)] * len(fragments)


def capture_settings_children(
    root: XmlNode, warnings: WarningSink | None = None
) -> tuple[str, ...]:
    """Classify ``<w:settings>`` children and return captured Class B bytes.

    Class A (modeled) children pass through untouched; Class B (catalog member,
    no ``r``-namespace attributes, resolvable namespace bindings) are kept as
    XML fragments. Inherited declarations are added when needed; Class C
    (unknown tag or ``r``-namespace attribute) and Class D (duplicates) are
    dropped with a warning. Comments are not preserved.
    """

    def warn(code: str, message: str) -> None:
        if warnings is not None:
            warnings.add(code, message)

    children = [child for child in root.children if isinstance(child, XmlNode)]
    # Count occurrences of catalog (Class A or B) tags so duplicates drop with
    # one warning each.
    counts: dict[tuple[str, str], int] = {}
    for child in children:
        namespaces = _namespace_map(root, child)
        key = _expanded_name(child.tagName, namespaces)
        if key in _CATALOG_RANK or key in _CLASS_A_KEYS:
            counts[key] = counts.get(key, 0) + 1
    seed = _writer_seed()
    root_scope = _root_namespaces(root)
    captured: list[tuple[int, str]] = []
    for child in children:
        tag = child.tagName
        namespaces = _namespace_map(root, child)
        key = _expanded_name(tag, namespaces)
        if key == _LEGACY_EVEN_ODD_KEY:
            # Legacy aliases; the modeled decode re-emits the value in its
            # canonical element name evenAndOddHeaders.
            continue
        if key == (_W15_NS, "docId") and (
            tag != "w15:docId" or not child.attributes.get("w15:val")
        ):
            # The modeled decoder currently recognizes only these literal names.
            warn(
                f"settings-dropped: {tag}",
                f"Dropped <{tag}> from settings.xml: its docId cannot be decoded.",
            )
            continue
        if key in _CLASS_A_KEYS:
            if counts.get(key, 0) > 1:
                warn(
                    f"settings-dropped: {tag}",
                    f"Dropped duplicate <{tag}> from settings.xml: the first occurrence wins.",
                )
            continue
        rank = _CATALOG_RANK.get(key)
        if rank is None:
            warn(
                f"settings-dropped: {tag}",
                f"Dropped <{tag}> from settings.xml: not in the CT_Settings catalog.",
            )
            continue
        problems = _subtree_problems(child, root_scope, set(), seed)
        if "relationship" in problems:
            warn(
                f"settings-dropped: {tag}",
                f"Dropped <{tag}> from settings.xml: carries an r: relationship attribute.",
            )
            continue
        if counts.get(key, 0) > 1:
            warn(
                f"settings-dropped: {tag}",
                f"Dropped duplicate <{tag}> from settings.xml: never emitted.",
            )
            continue
        if "declaration" in problems:
            # Carry inherited bindings on the fragment itself when the writer's
            # root does not provide them. Include unused inherited declarations
            # too: prefixes can also occur in QName-valued attributes.
            declarations = {
                ("xmlns:" + prefix if prefix else "xmlns"): uri
                for prefix, uri in root_scope.items()
                if uri and seed.get(prefix) != uri
                and ("xmlns:" + prefix if prefix else "xmlns") not in child.attributes
            }
            candidate = XmlNode(child.tagName, child.attributes | declarations, child.children)
            remaining = _subtree_problems(candidate, root_scope, set(), seed)
            if "declaration" not in remaining:
                captured.append((_CATALOG_RANK[key], stringify_verbatim(candidate)))
                continue
            warn(
                f"settings-unreadable-declaration: {tag}",
                f"Dropped <{tag}> from settings.xml: namespace binding "
                "not resolvable at import.",
            )
            continue
        captured.append((_CATALOG_RANK[key], stringify_verbatim(child)))
    captured.sort(key=lambda item: item[0])  # stable: catalog order
    return tuple(xml for _, xml in captured)


@dataclass(frozen=True, slots=True)
class CompatSetting:
    """One ``w:compatSetting`` entry in ``SettingsXmlOptions``."""

    name: str
    uri: str
    val: str


@dataclass(frozen=True, slots=True)
class SettingsXmlOptions:
    """Options for ``settings.xml``; compatibility entries arrive as a tuple."""

    even_and_odd: bool
    mirror_margins: bool = False
    display_background_shape: bool | None = None
    default_tab_stop_px: float | None = None
    compat_settings: tuple[CompatSetting, ...] = ()
    compat_do_not_use_html_paragraph_auto_spacing: bool | None = None
    compat_legacy_flags: tuple[tuple[str, str | None], ...] = ()
    # w:autoHyphenation and its companions; the zone is px like every measurement.
    auto_hyphenation: bool = False
    hyphenation_zone_px: float | None = None
    consecutive_hyphen_limit: int | None = None
    do_not_hyphenate_caps: bool = False
    doc_id: str | None = None
    # w:documentProtection, verbatim (settings.xml's own bytes, re-emitted).
    document_protection_xml: str | None = None
    # w:updateFields - ask OOXML/ODF to refresh fields on open. Used
    # for live-TOC exports so the TOC and PAGEREF values are current.
    update_fields: bool | None = None
    # w:embedTrueTypeFonts - OOXML treats embedded odttf parts as installable
    # faces. Set by Axis B only when the package actually carries fonts.
    embed_fonts: bool = False
    # Verbatim bytes of catalog children we do not model, captured on import,
    # re-emitted in CT_Settings schema order.
    settings_extra_xml: tuple[str, ...] = ()


def settings_xml(opts: SettingsXmlOptions) -> str:
    """
    Mirrors the importer's acceptance rules so export never writes settings
    that a re-import would immediately discard (a builder/hand-built doc could
    set either): compat entries need a non-empty name, and the tab stop must be
    a positive number.
    """
    compat_settings = [c for c in opts.compat_settings if len(c.name) > 0]
    default_tab_stop_px = (
        opts.default_tab_stop_px
        if opts.default_tab_stop_px is not None
        and math.isfinite(opts.default_tab_stop_px)
        and opts.default_tab_stop_px > 0
        else None
    )
    # w:displayBackgroundShape makes OOXML actually paint w:background (the page color).
    legacy = dict(opts.compat_legacy_flags)
    legacy.pop("doNotUseHTMLParagraphAutoSpacing", None)
    if opts.compat_do_not_use_html_paragraph_auto_spacing is not None:
        legacy["doNotUseHTMLParagraphAutoSpacing"] = (
            None if opts.compat_do_not_use_html_paragraph_auto_spacing else "0"
        )
    legacy_xml = "".join(
        el("w:" + name, {"w:val": legacy[name]} if legacy[name] is not None else None)
        for name in COMPAT_LEGACY_FLAGS
        if name in legacy and legacy[name] in (None, "0", "1", "true", "false", "on", "off")
    )
    compat = (
        el(
            "w:compat",
            None,
            legacy_xml
            + "".join(
                el(
                    "w:compatSetting",
                    {"w:name": c.name, "w:uri": c.uri, "w:val": c.val},
                )
                for c in compat_settings
            ),
        )
        if compat_settings or legacy_xml
        else ""
    )
    doc_id = opts.doc_id if opts.doc_id and len(opts.doc_id) > 0 else None
    # CT_Settings is an xsd:sequence; OOXML rejects out-of-order children. Modeled
    # children carry their catalog rank; captured children are ranked by their
    # tag. w15:docId follows the captured Office extensions. The
    # merged emission is stable-sorted by rank.
    display_bg = (
        el(
            "w:displayBackgroundShape",
            None if opts.display_background_shape else {"w:val": "false"},
        )
        if opts.display_background_shape is not None
        else ""
    )
    embed_fonts = el("w:embedTrueTypeFonts") if opts.embed_fonts else ""
    mirror = el("w:mirrorMargins") if opts.mirror_margins else ""
    # w:documentProtection arrives as the file's own bytes (verbatim, like
    # w:pPrChange).
    protection = opts.document_protection_xml or ""
    tab_stop = (
        el("w:defaultTabStop", {"w:val": px_to_twips(default_tab_stop_px)})
        if default_tab_stop_px is not None
        else ""
    )
    even_odd = el("w:evenAndOddHeaders") if opts.even_and_odd else ""
    # Automatic hyphenation (w:autoHyphenation and its three companions). The
    # zone is stored in px like every other measurement and written back in twips.
    hyphenation = el("w:autoHyphenation") if opts.auto_hyphenation else ""
    hyphen_limit = (
        el("w:consecutiveHyphenLimit", {"w:val": opts.consecutive_hyphen_limit})
        if opts.consecutive_hyphen_limit is not None
        else ""
    )
    hyphen_zone = (
        el("w:hyphenationZone", {"w:val": px_to_twips(opts.hyphenation_zone_px)})
        if opts.hyphenation_zone_px is not None
        and math.isfinite(opts.hyphenation_zone_px)
        and opts.hyphenation_zone_px > 0
        else ""
    )
    hyphen_caps = el("w:doNotHyphenateCaps") if opts.do_not_hyphenate_caps else ""
    update_fields = (
        el("w:updateFields", {"w:val": "true" if opts.update_fields else "false"})
        if opts.update_fields is not None
        else ""
    )
    # w15:docId (Office 2013+) requires ST_Guid ({...}); 8-hex w14:docId stays in w14.
    doc_id_entry = _emit_doc_id(doc_id, opts.settings_extra_xml)
    ranked: list[tuple[int, str]] = []

    def _add(rank: int, xml: str) -> None:
        if xml:
            ranked.append((rank, xml))

    _add(_catalog_rank("w:displayBackgroundShape"), display_bg)
    _add(_catalog_rank("w:embedTrueTypeFonts"), embed_fonts)
    _add(_catalog_rank("w:mirrorMargins"), mirror)
    _add(_catalog_rank("w:documentProtection"), protection)
    _add(_catalog_rank("w:defaultTabStop"), tab_stop)
    _add(_catalog_rank("w:autoHyphenation"), hyphenation)
    _add(_catalog_rank("w:consecutiveHyphenLimit"), hyphen_limit)
    _add(_catalog_rank("w:hyphenationZone"), hyphen_zone)
    _add(_catalog_rank("w:doNotHyphenateCaps"), hyphen_caps)
    _add(_catalog_rank("w:evenAndOddHeaders"), even_odd)
    _add(_catalog_rank("w:updateFields"), update_fields)
    _add(_catalog_rank("w:compat"), compat)
    if doc_id_entry is not None:
        _add(doc_id_entry[0], doc_id_entry[1])
    captured = opts.settings_extra_xml
    if captured:
        ranks = _fragment_ranks(captured)
        ranked.extend(zip(ranks, captured, strict=True))
    ranked.sort(key=lambda item: item[0])  # stable; ties impossible by design
    body = "".join(xml for _, xml in ranked)
    ns = {
        **_writer_root_attributes(),
        "mc:Ignorable": "w14 w15",
    }
    return XML_DECL + el("w:settings", ns, body)
