# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Editor color theme - the resolved per-instance palette the paint layer reads."""

from __future__ import annotations

from dataclasses import dataclass

from solidwriting.layout.paint_style import (
    ACCENT_BLUE,
    COLUMN_SEPARATOR_COLOR,
    DEFAULT_GRID_COLOR,
    EXTERNAL_LINK_COLOR,
    FOOTNOTE_RULE_COLOR,
    FORMATTING_MARK_COLOR,
    IMAGE_PLACEHOLDER_COLOR,
    TOC_LEADER_COLOR,
)

__all__ = [
    "DEFAULT_THEME",
    "DARK_CANVAS_THEME",
    "HIGH_CONTRAST_CANVAS_THEME",
    "AQUA_CANVAS_THEME",
    "FRUTIGER_AERO_CANVAS_THEME",
    "LUNA_CANVAS_THEME",
    "WIN98_CANVAS_THEME",
    "EditorTheme",
    "ResolvedTheme",
    "RulerTheme",
    "RulerThemeResolved",
    "canvas_theme_for",
    "dark_canvas_theme",
    "resolve_theme",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class RulerTheme:
    """Ruler band styling (the strip the horizontal + vertical rulers paint).

    omit to keep the built-in value).
    """

    #: Band fill behind the ticks.
    bg: str | None = None
    #: The lighter "content area" portion of the band (within the margins).
    content: str | None = None
    #: Tick + boundary line color.
    line: str | None = None
    #: Number label color.
    label: str | None = None
    font: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class RulerThemeResolved:
    """Fully populated ruler styling.

    """

    bg: str
    content: str
    line: str
    label: str
    font: str


@dataclass(frozen=True, slots=True, kw_only=True)
class EditorTheme:
    """Editor color theme - every field optional; omit to keep the built-in value.

    editor only (exported PDFs keep the built-in look).
    """

    #: Gray gutter behind the pages (the scroll area + ruler troughs).
    canvas_background: str | None = None
    #: Native table gridlines when a cell carries no explicit border.
    grid: str | None = None
    #: Drawing-grid overlay mesh (the dotted snap grid).
    grid_mesh: str | None = None
    #: External hyperlink color.
    external_link: str | None = None
    #: UI accent (band-edit boundary and similar chrome affordances).
    accent: str | None = None
    #: Footnote separator rule.
    footnote_rule: str | None = None
    #: Non-printing formatting marks (space dots, tab arrows, pilcrows).
    formatting_mark: str | None = None
    #: TOC dot-leader color.
    toc_leader: str | None = None
    #: Placeholder fill for an image whose bitmap hasn't loaded.
    image_placeholder: str | None = None
    #: Rule between newspaper columns.
    column_separator: str | None = None
    #: Blinking text caret color.
    caret: str | None = None
    #: Find-highlight color.
    search_highlight: str | None = None
    #: Comment pin fill once its thread is resolved.
    review_pin_resolved: str | None = None
    #: Comment pin stroke.
    review_pin_stroke: str | None = None
    #: Gap (px) between stacked pages.
    page_gap_px: float | None = None
    #: Ruler band styling (nested merge in :func:`resolve_theme`).
    ruler: RulerTheme | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedTheme:
    """Fully-populated theme (no optional fields) - what the renderer/rulers read.

    """

    canvas_background: str
    grid: str
    grid_mesh: str
    external_link: str
    accent: str
    footnote_rule: str
    formatting_mark: str
    toc_leader: str
    image_placeholder: str
    column_separator: str
    caret: str
    search_highlight: str
    review_pin_resolved: str
    review_pin_stroke: str
    page_gap_px: float
    ruler: RulerThemeResolved
    screen_paper: str = "#fff"
    screen_paper_ink: str | None = None


#: The library's built-in theme. Seeded from the default paint style (kept in lockstep
#: with the PDF painter) plus the editor-chrome colors.
DEFAULT_THEME: ResolvedTheme = ResolvedTheme(
    canvas_background="#e8eaed",
    grid=DEFAULT_GRID_COLOR,
    grid_mesh="rgba(0,0,0,0.08)",
    external_link=EXTERNAL_LINK_COLOR,
    accent=ACCENT_BLUE,
    footnote_rule=FOOTNOTE_RULE_COLOR,
    formatting_mark=FORMATTING_MARK_COLOR,
    toc_leader=TOC_LEADER_COLOR,
    image_placeholder=IMAGE_PLACEHOLDER_COLOR,
    column_separator=COLUMN_SEPARATOR_COLOR,
    caret="#1a1a2e",
    search_highlight="rgba(251, 188, 4, 0.45)",
    review_pin_resolved="#9aa0a6",
    review_pin_stroke="#fff",
    page_gap_px=24.0,
    ruler=RulerThemeResolved(
        bg="#c7cdd6",
        content="#ffffff",
        line="#6f7782",
        label="#605e5c",
        font="9px 'Segoe UI', sans-serif",
    ),
)

#: A ready-made dark-canvas theme (darkens the chrome/gutter; pages stay white
#: for print fidelity). Spread + tweak it for your own theme.
dark_canvas_theme: EditorTheme = EditorTheme(
    canvas_background="#1e1f22",
    ruler=RulerTheme(
        bg="#26282e",
        content="#30333b",
        line="#8a93a2",
        label="#dfe1e5",
    ),
)

#: Alias honouring the SCREAMING_SNAKE convention for the preset constant
DARK_CANVAS_THEME: EditorTheme = dark_canvas_theme

HIGH_CONTRAST_CANVAS_THEME: EditorTheme = EditorTheme(
    canvas_background="#000000",
    ruler=RulerTheme(
        bg="#141414",
        content="#262626",
        line="#ffffff",
        label="#f59e0b",
    ),
)

FRUTIGER_AERO_CANVAS_THEME: EditorTheme = EditorTheme(
    canvas_background="#b9dae9",
    ruler=RulerTheme(
        bg="#d0eefa",
        content="#e8f5fc",
        line="#3f7896",
        label="#123750",
    ),
)

WIN98_CANVAS_THEME: EditorTheme = EditorTheme(
    canvas_background="#808080",
    ruler=RulerTheme(
        bg="#c0c0c0",
        content="#ffffff",
        line="#808080",
        label="#000000",
    ),
)

LUNA_CANVAS_THEME: EditorTheme = EditorTheme(
    canvas_background="#cbc6b4",
    ruler=RulerTheme(
        bg="#f3f1e4",
        content="#ffffff",
        line="#6b6550",
        label="#000000",
    ),
)

AQUA_CANVAS_THEME: EditorTheme = EditorTheme(
    canvas_background="#c9cdd6",
    ruler=RulerTheme(
        bg="#e0e4ec",
        content="#fafafc",
        line="#626b7a",
        label="#141923",
    ),
)


def canvas_theme_for(theme: str) -> ResolvedTheme:
    """Return the resolved canvas & ruler theme matching ``theme``."""
    mapping: dict[str, EditorTheme | None] = {
        "light": None,
        "dark": dark_canvas_theme,
        "high_contrast": HIGH_CONTRAST_CANVAS_THEME,
        "frutiger_aero": FRUTIGER_AERO_CANVAS_THEME,
        "win98": WIN98_CANVAS_THEME,
        "luna": LUNA_CANVAS_THEME,
        "aqua": AQUA_CANVAS_THEME,
    }
    return resolve_theme(mapping.get(theme))


def _keep(value: object, default: object) -> object:
    return default if value is None else value


def resolve_theme(t: EditorTheme | None = None) -> ResolvedTheme:
    """Merge a partial theme over the built-in default (nested ``ruler`` merges too).

    ``None`` (no argument) returns the shared DEFAULT_THEME instance; an explicit
    ``None`` per field behaves like an omitted key.
    """
    if t is None:
        return DEFAULT_THEME
    d = DEFAULT_THEME
    r = t.ruler
    return ResolvedTheme(
        canvas_background=_keep(t.canvas_background, d.canvas_background),  # type: ignore[arg-type]
        grid=_keep(t.grid, d.grid),  # type: ignore[arg-type]
        grid_mesh=_keep(t.grid_mesh, d.grid_mesh),  # type: ignore[arg-type]
        external_link=_keep(t.external_link, d.external_link),  # type: ignore[arg-type]
        accent=_keep(t.accent, d.accent),  # type: ignore[arg-type]
        footnote_rule=_keep(t.footnote_rule, d.footnote_rule),  # type: ignore[arg-type]
        formatting_mark=_keep(t.formatting_mark, d.formatting_mark),  # type: ignore[arg-type]
        toc_leader=_keep(t.toc_leader, d.toc_leader),  # type: ignore[arg-type]
        image_placeholder=_keep(t.image_placeholder, d.image_placeholder),  # type: ignore[arg-type]
        column_separator=_keep(t.column_separator, d.column_separator),  # type: ignore[arg-type]
        caret=_keep(t.caret, d.caret),  # type: ignore[arg-type]
        search_highlight=_keep(t.search_highlight, d.search_highlight),  # type: ignore[arg-type]
        review_pin_resolved=_keep(t.review_pin_resolved, d.review_pin_resolved),  # type: ignore[arg-type]
        review_pin_stroke=_keep(t.review_pin_stroke, d.review_pin_stroke),  # type: ignore[arg-type]
        page_gap_px=_keep(t.page_gap_px, d.page_gap_px),  # type: ignore[arg-type]
        ruler=RulerThemeResolved(
            bg=_keep(r.bg, d.ruler.bg) if r is not None else d.ruler.bg,  # type: ignore[arg-type]
            content=_keep(r.content, d.ruler.content) if r is not None else d.ruler.content,  # type: ignore[arg-type]
            line=_keep(r.line, d.ruler.line) if r is not None else d.ruler.line,  # type: ignore[arg-type]
            label=_keep(r.label, d.ruler.label) if r is not None else d.ruler.label,  # type: ignore[arg-type]
            font=_keep(r.font, d.ruler.font) if r is not None else d.ruler.font,  # type: ignore[arg-type]
        ),
    )
