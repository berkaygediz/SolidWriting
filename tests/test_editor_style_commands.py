# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for named styles + lists."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import fields, replace
from typing import Any

from solidwriting.editor.commands import (
    NamedStyleSpec,
    ParaSnapshot,
    StyleInstanceRange,
    apply_char_style,
    apply_named_style,
    delete_list_definition,
    delete_named_style,
    has_direct_formatting_at,
    merge_duplicate_styles,
    rename_named_style,
    restore_paragraphs_cmd,
    set_default_style,
    style_instance_ranges,
    upsert_list_definition,
    upsert_named_style,
)
from solidwriting.editor.state import Command, EditorState
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    ShapeBlock,
    ShapeGeometry,
    ShapeTextBody,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.lists import bullet_list_definition, number_list_definition
from solidwriting.model.ops import Op, apply_op, locate_shape
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.stylesheet import (
    NamedStyle,
    Stylesheet,
    descendants_of,
    merge_duplicate_named_styles,
    style_by_id,
    style_type,
    would_cycle,
)

# --- builders ---------------------------

CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=14,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.35,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)
SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)

_n = 0


def p(text: str, named_style: str | None = None) -> Paragraph:
    global _n
    pid = f"p{_n}"
    _n += 1
    style = replace(PARA, named_style=named_style) if named_style else replace(PARA)
    return Paragraph(id=pid, revision=0, runs=(Run(text=text, style=replace(CHAR)),), style=style)


def char_fields(style: CharStyle) -> dict[str, Any]:
    return {f.name: getattr(style, f.name) for f in fields(style)}


def p_run(text: str, run_style: Mapping[str, Any], named_style: str | None = None) -> Paragraph:
    global _n
    pid = f"pr{_n}"
    _n += 1
    style = replace(PARA, named_style=named_style) if named_style else replace(PARA)
    return Paragraph(
        id=pid, revision=0, runs=(Run(text=text, style=replace(CHAR, **run_style)),), style=style
    )


SHEET = Stylesheet(
    default_style_id="Normal",
    styles=(
        NamedStyle(
            id="Normal",
            name="Normal",
            type="paragraph",
            char={"color": "#202124", "font_size_px": 16},
            para={"align": "left"},
        ),
        NamedStyle(
            id="Heading1",
            name="Heading 1",
            type="paragraph",
            based_on="Normal",
            char={"bold": True, "font_size_px": 24},
            para={"space_before_px": 12},
        ),
    ),
)


def doc_of(sheet: Stylesheet, *ps: Paragraph) -> Document:
    return Document(section=SECTION, blocks=tuple(ps), stylesheet=sheet)


def styles_of(doc: Document) -> Stylesheet:
    sheet = doc.stylesheet
    assert sheet is not None, "fixture document has no stylesheet"
    return sheet


def run(state: EditorState, cmd: Command) -> tuple[Document, list[Op]]:
    trn = cmd(state)
    assert trn is not None, "command produced no transaction"
    doc = state.doc
    inverses: list[Op] = []
    for op in trn.ops:
        res = apply_op(doc, op)
        doc = res.doc
        inverses.append(res.inverse)
    return doc, inverses


def undo(res: tuple[Document, list[Op]]) -> Document:
    doc, inverses = res
    for i in range(len(inverses) - 1, -1, -1):
        doc = apply_op(doc, inverses[i]).doc
    return doc


def sel(b: Paragraph) -> DocSelection:
    return DocSelection(
        anchor=DocPosition(block_id=b.id, offset=0),
        focus=DocPosition(block_id=b.id, offset=1),
    )


def sel_at(b: Paragraph, start: int, end: int) -> DocSelection:
    return DocSelection(
        anchor=DocPosition(block_id=b.id, offset=start),
        focus=DocPosition(block_id=b.id, offset=end),
    )




def test_styletype_defaults_untyped_styles_to_paragraph() -> None:
    """
    "styleType defaults untyped styles to paragraph"
    """
    assert style_type(NamedStyle(id="X", name="X", char={}, para={})) == "paragraph"
    typed = NamedStyle(id="X", name="X", type="character", char={}, para={})
    assert style_type(typed) == "character"


def test_descendantsof_collects_the_transitive_children() -> None:
    """
    "descendantsOf collects the transitive children"
    """
    sheet = Stylesheet(
        default_style_id="A",
        styles=(
            NamedStyle(id="A", name="A", char={}, para={}),
            NamedStyle(id="B", name="B", based_on="A", char={}, para={}),
            NamedStyle(id="C", name="C", based_on="B", char={}, para={}),
        ),
    )
    assert descendants_of(sheet, "A") == {"B", "C"}
    assert descendants_of(sheet, "C") == set()


def test_wouldcycle_rejects_self_and_descendants() -> None:
    """
    "wouldCycle rejects self and descendants"
    """
    assert would_cycle(SHEET, "Normal", "Heading1") is True  # Heading1 is Normal's child
    assert would_cycle(SHEET, "Heading1", "Heading1") is True
    assert would_cycle(SHEET, "Heading1", "Normal") is False
    assert would_cycle(SHEET, "Heading1", None) is False




def test_creates_a_new_paragraph_style_and_applies_it_to_the_selection() -> None:
    """
    "creates a new paragraph style and applies it to the selection"
    """
    a = p("hello")
    state = EditorState(doc=doc_of(SHEET, a), selection=sel(a))
    spec = NamedStyleSpec(
        name="My Style",
        type="paragraph",
        char={"color": "#ff0000"},
        para={"align": "center"},
    )
    doc = run(state, upsert_named_style(spec))[0]
    created = style_by_id(styles_of(doc), "MyStyle")
    assert created is not None
    assert created.char["color"] == "#ff0000"
    para = doc.blocks[0]
    assert isinstance(para, Paragraph)
    assert para.style.named_style == "MyStyle"
    assert para.style.align == "center"
    assert para.runs[0].style.color == "#ff0000"  # baked onto the run


def test_updating_a_style_rebakes_every_referencing_paragraph() -> None:
    """
    "updating a style re-bakes every referencing paragraph"
    """
    a = p("title", "Heading1")
    b = p("body", "Normal")
    state = EditorState(doc=doc_of(SHEET, a, b), selection=sel(a))
    spec = NamedStyleSpec(
        id="Heading1",
        name="Heading 1",
        type="paragraph",
        based_on="Normal",
        char={"bold": True, "font_size_px": 24, "color": "#0000ff"},
        para={"space_before_px": 12},
    )
    doc = run(state, upsert_named_style(spec))[0]
    title, body = doc.blocks[0], doc.blocks[1]
    assert isinstance(title, Paragraph) and isinstance(body, Paragraph)
    assert title.runs[0].style.color == "#0000ff"  # Heading1 paragraph re-baked
    assert body.runs[0].style.color != "#0000ff"  # Normal paragraph untouched


def test_rejects_a_basedon_cycle_no_op() -> None:
    """
    "rejects a based-on cycle (no-op)"
    """
    a = p("x", "Normal")
    state = EditorState(doc=doc_of(SHEET, a), selection=sel(a))
    # Normal based on Heading1 (its own descendant) → cycle.
    spec = NamedStyleSpec(
        id="Normal",
        name="Normal",
        type="paragraph",
        based_on="Heading1",
        char={},
        para={},
    )
    assert upsert_named_style(spec)(state) is None


def test_create_undo_restores_the_original_stylesheet_and_paragraph() -> None:
    """
    "create + undo restores the original stylesheet and paragraph"
    """
    a = p("hello")
    state = EditorState(doc=doc_of(SHEET, a), selection=sel(a))
    spec = NamedStyleSpec(name="Temp", type="paragraph", char={"color": "#abcdef"}, para={})
    res = run(state, upsert_named_style(spec))
    back = undo(res)
    assert style_by_id(styles_of(back), "Temp") is None
    para = back.blocks[0]
    assert isinstance(para, Paragraph)
    assert para.style.named_style is None



emph_style = NamedStyle(
    id="Emph",
    name="Emphasis",
    type="character",
    char={"italic": True, "color": "#ff0000"},
    para={},
)
char_sheet = Stylesheet(
    styles=(*SHEET.styles, emph_style),
    default_style_id=SHEET.default_style_id,
)


def test_bakes_the_resolved_char_over_the_selected_runs_and_tags_charstyleid() -> None:
    """
    "bakes the resolved char over the selected runs and tags charStyleId, \
leaving the paragraph alone"
    """
    a = p("hello world", "Normal")
    state = EditorState(doc=doc_of(char_sheet, a), selection=sel_at(a, 0, 5))
    doc = run(state, apply_char_style("Emph"))[0]
    para = doc.blocks[0]
    assert isinstance(para, Paragraph)
    first = para.runs[0]
    assert first.style.char_style_id == "Emph"
    assert first.style.italic is True
    assert first.style.color == "#ff0000"
    assert para.style.named_style == "Normal"  # paragraph style untouched
    # The unselected tail keeps no character style.
    assert not any("world" in r.text and r.style.char_style_id for r in para.runs)


def test_is_a_noop_on_a_collapsed_caret_or_a_paragraph_style() -> None:
    """
    "is a no-op on a collapsed caret or a paragraph style"
    """
    a = p("x", "Normal")
    collapsed = EditorState(doc=doc_of(char_sheet, a), selection=sel_at(a, 0, 0))
    assert apply_char_style("Emph")(collapsed) is None
    ranged = EditorState(doc=doc_of(char_sheet, a), selection=sel_at(a, 0, 1))
    assert apply_char_style("Heading1")(ranged) is None  # not a character style


def test_updating_a_character_style_rebakes_only_its_tagged_runs() -> None:
    """
    "updating a character style re-bakes only its tagged runs"
    """
    a = p("tagged", "Normal")
    # Tag the run first.
    state = EditorState(doc=doc_of(char_sheet, a), selection=sel_at(a, 0, 6))
    tagged = run(state, apply_char_style("Emph"))[0]
    spec = NamedStyleSpec(
        id="Emph",
        name="Emphasis",
        type="character",
        char={"italic": True, "color": "#00ff00"},
        para={},
    )
    doc = run(EditorState(doc=tagged, selection=None), upsert_named_style(spec))[0]
    para = doc.blocks[0]
    assert isinstance(para, Paragraph)
    assert para.runs[0].style.color == "#00ff00"




def test_collapses_styles_identical_except_name_the_default_survives() -> None:
    """
    "collapses styles identical except name; the default survives"
    """
    sheet = Stylesheet(
        default_style_id="Normal",
        styles=(
            NamedStyle(
                id="Normal",
                name="Normal",
                type="paragraph",
                char={"color": "#111"},
                para={"align": "left"},
            ),
            NamedStyle(
                id="BodyA",
                name="Body A",
                type="paragraph",
                char={"color": "#111"},
                para={"align": "left"},
            ),
            NamedStyle(
                id="BodyB",
                name="Body B",
                type="paragraph",
                char={"color": "#111"},
                para={"align": "left"},
            ),
        ),
    )
    result = merge_duplicate_named_styles(sheet)
    assert [s.id for s in result.sheet.styles] == ["Normal"]  # BodyA/BodyB folded into Normal
    assert result.remap["BodyA"] == "Normal"
    assert result.remap["BodyB"] == "Normal"


def test_keeps_genuinely_different_styles_and_rewrites_basedon_through_the_remap() -> None:
    """
    "keeps genuinely different styles and rewrites basedOn through the remap"
    """
    blue = NamedStyle(id="Blue", name="Blue", type="paragraph", char={"color": "#00f"}, para={})
    child = NamedStyle(
        id="Child",
        name="Child",
        type="paragraph",
        based_on="BlueDup",
        char={"bold": True},
        para={},
    )
    sheet = Stylesheet(
        default_style_id="Normal",
        styles=(
            NamedStyle(id="Normal", name="Normal", type="paragraph", char={}, para={}),
            blue,
            replace(blue, id="BlueDup", name="Blue Dup"),
            child,
        ),
    )
    result = merge_duplicate_named_styles(sheet)
    assert result.remap["BlueDup"] == "Blue"
    merged_child = style_by_id(result.sheet, "Child")
    assert merged_child is not None
    assert merged_child.based_on == "Blue"  # rebased off the merged style
    assert style_by_id(result.sheet, "Blue") is not None


def test_never_merges_across_kinds_paragraph_vs_character() -> None:
    """
    "never merges across kinds (paragraph vs character)"
    """
    sheet = Stylesheet(
        default_style_id="Normal",
        styles=(
            NamedStyle(id="Normal", name="Normal", type="paragraph", char={"bold": True}, para={}),
            NamedStyle(id="Strong", name="Strong", type="character", char={"bold": True}, para={}),
        ),
    )
    assert len(merge_duplicate_named_styles(sheet).remap) == 0



dup_sheet = Stylesheet(
    default_style_id="Normal",
    styles=(
        NamedStyle(
            id="Normal",
            name="Normal",
            type="paragraph",
            char={"color": "#202124", "font_size_px": 16},
            para={"align": "left"},
        ),
        NamedStyle(
            id="Heading1",
            name="Heading 1",
            type="paragraph",
            based_on="Normal",
            char={"bold": True, "font_size_px": 24},
            para={"space_before_px": 12},
        ),
        NamedStyle(
            id="Heading1b",
            name="Heading 1 (copy)",
            type="paragraph",
            based_on="Normal",
            char={"bold": True, "font_size_px": 24},
            para={"space_before_px": 12},
        ),
        NamedStyle(
            id="Emph", name="Emphasis", type="character", char={"italic": True}, para={}
        ),
        NamedStyle(
            id="Emph2", name="Emphasis 2", type="character", char={"italic": True}, para={}
        ),
    ),
)


def test_remaps_paragraph_run_references_to_the_survivor_and_drops_the_duplicates() -> None:
    """
    "remaps paragraph + run references to the survivor and drops the duplicates"
    """
    a = p("title", "Heading1b")
    b = p("body", "Normal")
    body_run = Run(text="body", style=replace(CHAR, italic=True, char_style_id="Emph2"))
    b = replace(b, runs=(body_run,))
    state = EditorState(doc=doc_of(dup_sheet, a, b), selection=sel(a))
    doc = run(state, merge_duplicate_styles())[0]
    sheet = styles_of(doc)
    # Duplicates gone; survivors kept.
    assert style_by_id(sheet, "Heading1b") is None
    assert style_by_id(sheet, "Emph2") is None
    assert style_by_id(sheet, "Heading1") is not None
    # References remapped.
    first, second = doc.blocks[0], doc.blocks[1]
    assert isinstance(first, Paragraph) and isinstance(second, Paragraph)
    assert first.style.named_style == "Heading1"
    assert second.runs[0].style.char_style_id == "Emph"


def test_is_a_noop_when_there_are_no_duplicates() -> None:
    """
    "is a no-op when there are no duplicates"
    """
    a = p("x", "Normal")
    state = EditorState(doc=doc_of(replace(SHEET), a), selection=sel(a))
    assert merge_duplicate_styles()(state) is None


def test_undo_restores_the_duplicate_styles_and_references() -> None:
    """
    "undo restores the duplicate styles and references"
    """
    a = p("title", "Heading1b")
    res = run(
        EditorState(doc=doc_of(dup_sheet, a), selection=sel(a)), merge_duplicate_styles()
    )
    back = undo(res)
    assert style_by_id(styles_of(back), "Heading1b") is not None
    para = back.blocks[0]
    assert isinstance(para, Paragraph)
    assert para.style.named_style == "Heading1b"




def test_upserts_a_list_definition_and_undo_restores() -> None:
    """
    "upserts a list definition (and undo restores)"
    """
    a = p("x")
    def_ = bullet_list_definition("custom-1", "◆")
    res = run(
        EditorState(doc=doc_of(SHEET, a), selection=sel(a)), upsert_list_definition(def_)
    )
    doc = res[0]
    assert doc.lists is not None
    assert doc.lists["custom-1"].levels[0].bullet_char == "◆"
    back = undo(res)
    assert back.lists is None or "custom-1" not in back.lists


def test_replaces_an_existing_definition_and_deletes_one() -> None:
    """
    "replaces an existing definition and deletes one"
    """
    a = p("x")
    doc = Document(
        section=SECTION,
        blocks=(a,),
        stylesheet=SHEET,
        lists={"custom-1": bullet_list_definition("custom-1", "•")},
    )
    upsert = upsert_list_definition(number_list_definition("custom-1", "decimal", "."))
    doc = run(EditorState(doc=doc, selection=None), upsert)[0]
    assert doc.lists is not None
    assert doc.lists["custom-1"].levels[0].format == "decimal"
    doc = run(EditorState(doc=doc, selection=None), delete_list_definition("custom-1"))[0]
    assert doc.lists is None or "custom-1" not in doc.lists




def test_deletes_a_style_repointing_referencing_paragraphs_to_its_base_and_rebaking() -> None:
    """
    "deletes a style, re-pointing referencing paragraphs to its base and re-baking"
    """
    a = p("title", "Heading1")
    state = EditorState(doc=doc_of(SHEET, a), selection=sel(a))
    doc = run(state, delete_named_style("Heading1"))[0]
    assert style_by_id(styles_of(doc), "Heading1") is None
    para = doc.blocks[0]
    assert isinstance(para, Paragraph)
    assert para.style.named_style == "Normal"  # fell back to basedOn (same type)


def test_cannot_delete_the_default_style() -> None:
    """
    "cannot delete the default style"
    """
    a = p("x", "Normal")
    state = EditorState(doc=doc_of(SHEET, a), selection=sel(a))
    assert delete_named_style("Normal")(state) is None


def test_reparents_a_child_whose_basedon_is_deleted() -> None:
    """
    "reparents a child whose basedOn is deleted"
    """
    # Add a grandchild Heading2 → Heading1 → Normal; delete Heading1.
    heading2 = NamedStyle(
        id="Heading2",
        name="Heading 2",
        type="paragraph",
        based_on="Heading1",
        char={},
        para={},
    )
    sheet = Stylesheet(default_style_id=SHEET.default_style_id, styles=(*SHEET.styles, heading2))
    a = p("x", "Normal")
    doc = run(
        EditorState(doc=doc_of(sheet, a), selection=sel(a)), delete_named_style("Heading1")
    )[0]
    reparented = style_by_id(styles_of(doc), "Heading2")
    assert reparented is not None
    assert reparented.based_on == "Normal"


def test_renames_name_only_id_preserved_and_sets_default() -> None:
    """
    "renames (name only, id preserved) and sets default"
    """
    a = p("x", "Heading1")
    renamed = run(
        EditorState(doc=doc_of(SHEET, a), selection=None),
        rename_named_style("Heading1", "Big Heading"),
    )[0]
    heading = style_by_id(styles_of(renamed), "Heading1")
    assert heading is not None
    assert heading.name == "Big Heading"
    default_doc = run(
        EditorState(doc=renamed, selection=None), set_default_style("Heading1")
    )[0]
    assert styles_of(default_doc).default_style_id == "Heading1"


# Regression: a text box nested INSIDE a table cell is read-only - its
# paragraphs must NOT enter the editable paragraph space, or a paragraphs_of-
# iterating editor (deleting a character style here, like find/replace) would
# emit an op for a paragraph no content op can locate and throw.
def test_deleting_a_character_style_over_a_cellnested_text_box_does_not_throw() -> None:
    """
    "deleting a character style over a cell-nested text box does not throw (and \
leaves it untouched)"
    """
    char_sheet = Stylesheet(
        default_style_id="Normal",
        styles=(
            NamedStyle(id="Normal", name="Normal", type="paragraph", char={}, para={}),
            NamedStyle(
                id="Emph", name="Emphasis", type="character", char={"italic": True}, para={}
            ),
        ),
    )

    def with_cs(text: str, block_id: str) -> Paragraph:
        return Paragraph(
            id=block_id,
            revision=0,
            runs=(Run(text=text, style=replace(CHAR, char_style_id="Emph")),),
            style=replace(PARA),
        )

    # A text box nested in a table cell, whose run references the char style.
    cell_shape = ShapeBlock(
        id="cellbox",
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=200,
        height_px=90,
        align="left",
        text=ShapeTextBody(blocks=(with_cs("boxed", "boxpar"),)),
    )
    table = TableBlock(
        id="tbl",
        revision=0,
        rows=(TableRow(cells=(TableCell(id="c0", blocks=(p("cell"), cell_shape)),)),),
    )
    top_par = with_cs("top-level", "toppar")
    doc = Document(section=SECTION, blocks=(top_par, table), stylesheet=char_sheet)

    doc_after = run(
        EditorState(doc=doc, selection=sel(top_par)), delete_named_style("Emph")
    )[0]
    # The TOP-LEVEL paragraph had its now-dangling char-style ref stripped…
    top = doc_after.blocks[0]
    assert isinstance(top, Paragraph)
    assert top.runs[0].style.char_style_id is None
    # …while the cell-nested text box run is left untouched (read-only sub-flow).
    table_after = doc_after.blocks[1]
    assert isinstance(table_after, TableBlock)
    box_shape = table_after.rows[0].cells[0].blocks[1]
    assert isinstance(box_shape, ShapeBlock)
    assert box_shape.text is not None
    box_run = box_shape.text.blocks[0].runs[0]
    assert box_run.style.char_style_id == "Emph"


# Regression: Enter on a cell-nested text box is a no-op - the interactive
# enter path gates on locate_shape(...).kind == "top", so a cell-nested shape is
# refused. This pins the location kind the gate reads.
def test_a_text_box_inside_a_table_cell_is_a_cellnested_shape_enter_refuses_it() -> None:
    """
    "a text box inside a table cell is a cell-nested shape (Enter refuses it)"
    """
    cell_shape = ShapeBlock(
        id="cellbox",
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=200,
        height_px=90,
        align="left",
        text=ShapeTextBody(blocks=(p("boxed"),)),
    )
    top_shape = ShapeBlock(
        id="topbox",
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=200,
        height_px=90,
        align="left",
        text=ShapeTextBody(blocks=(p("boxed"),)),
    )
    table = TableBlock(
        id="tbl",
        revision=0,
        rows=(TableRow(cells=(TableCell(id="c0", blocks=(cell_shape,)),)),),
    )
    doc = Document(section=SECTION, blocks=(top_shape, table), stylesheet=SHEET)
    cell_loc = locate_shape(doc, "cellbox")
    assert cell_loc is not None and cell_loc.kind == "cell"  # refused by the top-only gate
    top_loc = locate_shape(doc, "topbox")
    assert top_loc is not None and top_loc.kind == "top"  # accepted


CHAR_SHEET = Stylesheet(
    default_style_id="Normal",
    styles=(
        NamedStyle(
            id="Normal",
            name="Normal",
            type="paragraph",
            char={"color": "#202124", "font_size_px": 16},
            para={"align": "left"},
        ),
        NamedStyle(
            id="Heading1",
            name="Heading 1",
            type="paragraph",
            based_on="Normal",
            char={"bold": True, "font_size_px": 24},
            para={"space_before_px": 12},
        ),
        NamedStyle(
            id="Emph",
            name="Emphasis",
            type="character",
            char={"italic": True, "color": "#c00"},
            para={},
        ),
    ),
)

# (``pRun`` itself is defined at module top next to ``p`` - Python has no block scope.)




def test_applynamedstyle_carries_the_requested_transaction_origin_transient_no_undo() -> None:
    """
    "apply_named_style carries the requested transaction origin (transient = no undo)"
    """
    a = p("hello", "Normal")
    state = EditorState(doc=doc_of(SHEET, a), selection=sel(a))
    trn = apply_named_style("Heading1")(state)
    assert trn is not None
    assert trn.origin == "command"
    preview = apply_named_style("Heading1", "transient")(state)
    assert preview is not None
    assert preview.origin == "transient"


def test_restoreparagraphscmd_reverts_a_transient_preview_to_the_exact_prior_state() -> None:
    """
    "restoreParagraphsCmd reverts a transient preview to the exact prior state"
    """
    a = p("hello", "Normal")  # run: bold false, size 14
    snap = (ParaSnapshot(id=a.id, style=a.style, runs=a.runs),)
    state = EditorState(doc=doc_of(SHEET, a), selection=sel(a))
    # Preview Heading1 (bold, size 24, named_style Heading1) transiently…
    previewed = run(state, apply_named_style("Heading1", "transient"))[0]
    pv = previewed.blocks[0]
    assert isinstance(pv, Paragraph)
    assert pv.style.named_style == "Heading1"
    assert pv.runs[0].style.bold is True
    # …then restore.
    restored = run(
        EditorState(doc=previewed, selection=sel(a)), restore_paragraphs_cmd(snap)
    )[0]
    rp = restored.blocks[0]
    assert isinstance(rp, Paragraph)
    assert rp.style.named_style == "Normal"
    assert rp.runs[0].style.bold is False
    assert rp.runs[0].style.font_size_px == 14


def test_styleinstanceranges_finds_every_paragraph_using_a_paragraph_style() -> None:
    """
    "styleInstanceRanges finds every paragraph using a paragraph style"
    """
    a = p("aaa", "Heading1")
    b = p("bbb", "Normal")
    c = p("ccc", "Heading1")
    doc = doc_of(SHEET, a, b, c)
    assert style_instance_ranges(doc, "Heading1") == (
        StyleInstanceRange(block_id=a.id, start=0, end=3),
        StyleInstanceRange(block_id=c.id, start=0, end=3),
    )


def test_styleinstanceranges_finds_run_ranges_for_a_character_style() -> None:
    """
    "styleInstanceRanges finds run ranges for a character style"
    """
    emph = Run(
        text="emph",
        style=replace(CHAR, italic=True, color="#c00", char_style_id="Emph"),
    )
    para = Paragraph(
        id="cp",
        revision=0,
        style=replace(PARA),
        runs=(
            Run(text="plain ", style=replace(CHAR)),
            emph,
            Run(text=" tail", style=replace(CHAR)),
        ),
    )
    doc = Document(section=SECTION, blocks=(para,), stylesheet=CHAR_SHEET)
    assert style_instance_ranges(doc, "Emph") == (
        StyleInstanceRange(block_id="cp", start=6, end=10),
    )


def test_hasdirectformattingat_flags_a_run_that_overrides_its_named_style() -> None:
    """
    "hasDirectFormattingAt flags a run that overrides its named style, not one that matches"
    """
    # A run matching Normal's resolved char exactly → no override.
    base = char_fields(DEFAULT_CHAR_STYLE) | {"color": "#202124", "font_size_px": 16}
    clean = p_run("clean", base, "Normal")
    clean_doc = Document(section=SECTION, blocks=(clean,), stylesheet=SHEET)
    assert has_direct_formatting_at(clean_doc, DocPosition(block_id=clean.id, offset=1)) is False
    # Same, but locally bolded → override.
    bolded = p_run("bold", base | {"bold": True}, "Normal")
    bold_doc = Document(section=SECTION, blocks=(bolded,), stylesheet=SHEET)
    assert has_direct_formatting_at(bold_doc, DocPosition(block_id=bolded.id, offset=1)) is True
