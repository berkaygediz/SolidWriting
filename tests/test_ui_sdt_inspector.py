# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for solidwriting.ui.sdt_inspector - the content-control inspector."""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtGui import QFont, QKeyEvent, QPalette
from PySide6.QtWidgets import QGridLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from solidwriting.model.document import Block, Paragraph, ParaStyle
from solidwriting.model.sdt import SdtListItem, SdtProps
from solidwriting.ui import sdt_inspector
from solidwriting.ui.paragraph_dialog import _BorderFrame
from solidwriting.ui.sdt_inspector import (
    MIME_BY_SUFFIX,
    SDT_TYPE_LABEL,
    SdtInspectorData,
    SdtInspectorEditor,
    SdtInspectorHandle,
    SdtInspectorOptions,
    SdtPropRow,
    show_sdt_inspector,
)
from solidwriting.ui.surface_manager import close_top_surface, has_open_surface

#: ``flex:0 0 300px`` - the properties column's fixed width.
_LEFT_WIDTH = 300


_PREVIEW_MIN_HEIGHT = 120


# --- fixtures ----------------------------------------------------------------


def _drain() -> None:
    """Close every open surface (bounded - a runaway stack is a test failure)."""
    n = 0
    while close_top_surface():
        n += 1
        assert n < 50, "surface stack failed to drain"


@pytest.fixture(autouse=True)
def _clean_surface_stack() -> Iterator[None]:
    """Each test starts and ends with an empty surface stack."""
    _drain()
    yield
    _drain()


# --- test scaffolding --------------------------------------------------------

#: / - a paragraph the child editor hands back through ``get_blocks``.
_PARA = Paragraph(
    id="p1",
    revision=1,
    runs=(),
    style=ParaStyle(
        align="left",
        line_height=1.15,
        space_before_px=0.0,
        space_after_px=8.0,
        indent_first_line_px=0.0,
        indent_left_px=0.0,
    ),
)


def _data(
    props: SdtProps | None = None,
    *,
    text: str = "Hello world",
    paragraphs: int = 1,
    chars: int = 11,
    cid: str = "sdt-42",
) -> SdtInspectorData:
    """``SdtInspectorData`` with the host's numbers."""
    return SdtInspectorData(
        id=cid,
        props=props if props is not None else SdtProps(type="richText"),
        text=text,
        paragraph_count=paragraphs,
        char_count=chars,
    )


def _open(
    data: SdtInspectorData | None = None,
    opts: SdtInspectorOptions | None = None,
    *,
    closes: list[str] | None = None,
) -> SdtInspectorHandle:
    """Open the inspector ( ``showSdtInspector(data, opts)``)."""
    if closes is not None and opts is None:
        opts = SdtInspectorOptions(on_close=lambda: closes.append("closed"))
    return show_sdt_inspector(data if data is not None else _data(), opts)


def _cells(handle: SdtInspectorHandle) -> dict[str, tuple[QLabel, QWidget]]:
    """``label → (dt, dd)`` of the ``.sw-sdt-props`` grid ."""
    lay = handle.dl.layout()
    assert isinstance(lay, QGridLayout)
    rows: dict[int, dict[int, QWidget]] = {}
    for i in range(lay.count()):
        row, col, _, _ = lay.getItemPosition(i)
        widget = lay.itemAt(i).widget()
        assert widget is not None
        rows.setdefault(row, {})[col] = widget
    out: dict[str, tuple[QLabel, QWidget]] = {}
    for cols in rows.values():
        dt, dd = cols[0], cols[1]
        assert isinstance(dt, QLabel)
        out[dt.text()] = (dt, dd)
    return out


def _foot_items(handle: SdtInspectorHandle) -> list[QWidget | None]:
    """The foot's children in order; ``None`` marks the shell's spacer (stretch)."""
    lay = handle.shell.foot_layout
    return [lay.itemAt(i).widget() for i in range(lay.count())]


def _foot_labels(handle: SdtInspectorHandle) -> list[str | None]:
    return [w.text() if isinstance(w, QPushButton) else None for w in _foot_items(handle)]


def _pill_labels(dd: QWidget) -> list[QLabel]:
    """The ``.sw-sdt-pill`` labels of a ``listItems`` cell ."""
    lay = dd.layout()
    assert isinstance(lay, QGridLayout)
    out: list[QLabel] = []
    for i in range(lay.count()):
        pill = lay.itemAt(i).widget()
        assert isinstance(pill, QLabel)
        out.append(pill)
    return out


def _hex(widget: QWidget, role: QPalette.ColorRole) -> str:
    """One palette role of ``widget`` as ``#rrggbb`` (the active group)."""
    return widget.palette().color(QPalette.ColorGroup.Active, role).name()


def _mounted(hosts: list[QWidget]) -> Callable[[QWidget], SdtInspectorEditor]:
    """A ``mount_editor`` that records the host it was handed ."""

    def _mount(host: QWidget) -> SdtInspectorEditor:
        hosts.append(host)
        return SdtInspectorEditor(
            get_blocks=lambda: (_PARA,),
            insert_image=lambda _b, _m: None,
        )

    return _mount


# --- constants -----------------------------------------------------


def test_the_sdt_inspector_wears_no_stylesheet_and_paints_from_the_palette() -> None:
    """The inactive literal is gone; every colour it spelled out is a role.

    Both themes are probed on the same surfaces the inactive sheet styled: the
    modal ground, the type badge, a property label, a ``code`` value cell, the
    italic dash, the properties column, a plain footer button (rest + hover
    ground) and the primary button.
    """
    for theme in ("light", "dark"):
        handle = show_sdt_inspector(
            _data(SdtProps(type="dropDown", alias="Pick one", tag="pick")),
            theme=theme,
        )
        assert handle.dialog.styleSheet() == "", f"{theme}: the dialog wears a sheet"
        modal = "#f7f7f5" if theme == "light" else "#1e1f22"
        assert _hex(handle.dialog, QPalette.ColorRole.Window) == modal

        badge_fill, badge_ink = (
            ("#e8f0fe", "#1e3a8a") if theme == "light" else ("#2e436e", "#a9c7ff")
        )
        assert _hex(handle.badge, QPalette.ColorRole.Window) == badge_fill
        assert _hex(handle.badge, QPalette.ColorRole.WindowText) == badge_ink

        cells = _cells(handle)
        label_ink = "#52525b" if theme == "light" else "#c4c9d2"
        assert _hex(cells["Type"][0], QPalette.ColorRole.WindowText) == label_ink

        code_fill, code_ink = (
            ("#f1f1ee", "#18181b") if theme == "light" else ("#18191c", "#dfe1e5")
        )
        assert _hex(cells["Tag"][1], QPalette.ColorRole.Window) == code_fill
        assert _hex(cells["Tag"][1], QPalette.ColorRole.WindowText) == code_ink
        assert _hex(cells["Title (alias)"][1], QPalette.ColorRole.Window) == code_fill
        # The ``Locks`` cell is the italic dash here (no locks on this control).
        assert _hex(cells["Locks"][1], QPalette.ColorRole.WindowText) == (
            "#18181b" if theme == "light" else "#dfe1e5"
        )

        left_fill = "#ffffff" if theme == "light" else "#25272c"
        assert _hex(handle.left, QPalette.ColorRole.Window) == left_fill

        # The preview keeps its 1px edge and 8px radius as a frame, not a sheet.
        assert isinstance(handle.preview, _BorderFrame)
        edge = "#d4d4d8" if theme == "light" else "#3c4049"
        assert handle.preview.border_spec == f"1px solid {edge}"
        assert handle.preview.styleSheet() == ""

        btn_fill, btn_text, btn_hover = (
            ("#ffffff", "#18181b", "#ecece8")
            if theme == "light"
            else ("#30333b", "#dfe1e5", "#3b3f49")
        )
        assert _hex(handle.copy_btn, QPalette.ColorRole.Button) == btn_fill
        assert _hex(handle.copy_btn, QPalette.ColorRole.ButtonText) == btn_text
        primary = handle.content_close_btn
        assert primary is not None
        primary_fill = "#1d4ed8" if theme == "light" else "#548af7"
        primary_text = "#ffffff" if theme == "light" else "#0b1220"
        assert _hex(primary, QPalette.ColorRole.Button) == primary_fill
        assert _hex(primary, QPalette.ColorRole.ButtonText) == primary_text

        QCoreApplication.sendEvent(handle.copy_btn, QEvent(QEvent.Type.Enter))
        assert _hex(handle.copy_btn, QPalette.ColorRole.Button) == btn_hover
        QCoreApplication.sendEvent(handle.copy_btn, QEvent(QEvent.Type.Leave))
        assert _hex(handle.copy_btn, QPalette.ColorRole.Button) == btn_fill
        handle.close()


def test_the_type_label_table_is_the_expected_object_literal() -> None:
    """Every ``SdtProps.type`` label, verbatim."""
    assert SDT_TYPE_LABEL == {
        "richText": "Rich Text",
        "plainText": "Plain Text",
        "checkbox": "Check Box",
        "dropDown": "Drop-Down List",
        "comboBox": "Combo Box",
        "date": "Date Picker",
    }


def test_the_mime_table_covers_every_extension_the_file_dialog_offers() -> None:
    """``file.type`` stand-in for the ``accept`` extensions."""
    assert MIME_BY_SUFFIX == {
        "png": "image/png",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "gif": "image/gif",
        "bmp": "image/bmp",
        "webp": "image/webp",
    }


# --- shell, badge, title ------------------------------------------


def test_the_title_is_the_trimmed_alias_or_the_type_label() -> None:
    """The title is the trimmed alias or the type label.

NATIVE TITLE BAR: the computed title now rides ``windowTitle`` (the OS
    title bar) instead of the inactive in-dialog title label."""
    with_alias = _open(_data(SdtProps(type="dropDown", alias="  Pick one  ")))
    assert with_alias.dialog.windowTitle() == "Pick one"  # trimmed
    assert with_alias.badge.text() == "Drop-Down List"  # - badge is the TYPE
    with_alias.close()

    blank = _open(_data(SdtProps(type="plainText", alias="   ")))
    assert blank.dialog.windowTitle() == "Plain Text"  # whitespace → falls through
    blank.close()

    none = _open(_data(SdtProps(type="comboBox")))
    assert none.dialog.windowTitle() == "Combo Box"  # ``None or label``
    none.close()


def test_the_badge_rides_alone_in_the_extras_head() -> None:
    """``headExtras: [badge]``.

NATIVE TITLE BAR: the head holds only the badge content row now - the
    title label that would grow (flex:1) and the close button with its
    ``Close (Esc)`` tooltip are inactive frameless-era chrome. The head
    spacing/padding of the old sheet still ride the extras layout."""
    handle = _open()
    head = handle.shell.head_layout
    assert head is not None
    assert head.count() == 1  # no title, no × - badge only
    assert head.itemAt(0).widget() is handle.badge  # ``headExtras: [badge]``
    assert handle.badge.objectName() == "sw-sdt-badge"  
    assert handle.shell.title_el is None
    assert handle.shell.close_btn is None
    assert head.spacing() == 10  # reference ``gap:10px``
    margins = head.contentsMargins()
    assert (margins.left(), margins.top(), margins.right(), margins.bottom()) == (16, 13, 16, 13)
    handle.close()


# --- body scaffold ------------------------------------------------


def test_the_body_is_two_columns_properties_then_content() -> None:
    """``body.append(left, right)``."""
    handle = _open()
    lay = handle.shell.body_layout
    assert lay.count() == 2
    left, right = lay.itemAt(0).widget(), lay.itemAt(1).widget()
    assert left is handle.left and right is not None
    assert left.objectName() == "sw-sdt-left"  
    assert right.objectName() == "sw-sdt-right"  
    assert left.minimumWidth() == left.maximumWidth() == _LEFT_WIDTH  # styling
    assert left.layout() is not None and handle.dl in _child_widgets(left.layout())
    assert right.layout() is not None
    right_lay = right.layout()
    assert isinstance(right_lay, QVBoxLayout)
    assert right_lay.itemAt(0).widget() is handle.content_title  
    assert right_lay.itemAt(1).widget() is handle.preview
    handle.close()


def _child_widgets(lay: QVBoxLayout | QGridLayout) -> list[QWidget]:
    return [w for i in range(lay.count()) if (w := lay.itemAt(i).widget()) is not None]


def test_the_section_titles_are_upper_cased_at_paint_time() -> None:
    """The section titles are upper cased at paint time."""
    handle = _open()
    caps = QFont.Capitalization.AllUppercase
    props_title = handle.left.layout().itemAt(0).widget()
    assert isinstance(props_title, QLabel)
    assert props_title.text() == "Properties"  
    assert props_title.font().capitalization() == caps
    assert props_title.objectName() == "sw-sdt-section-title"  
    assert isinstance(handle.content_title, QWidget)
    assert handle.content_title.objectName() == "sw-sdt-section-title"  
    content = handle.content_title.layout()
    assert content is not None and content.spacing() == 8  # reference ``gap:8px``
    label = content.itemAt(0).widget()
    assert isinstance(label, QLabel) and label.text() == "Content"  
    assert label.font().capitalization() == caps
    assert content.itemAt(1).widget() is handle.hint  
    handle.close()


def test_the_content_hint_reflects_the_editable_flag() -> None:
    """``editable ? "- editable…": "- read-only"``."""
    read_only = _open()
    assert read_only.hint.text() == "read-only"
    assert read_only.hint.objectName() == "hint"  
    read_only.close()

    hosts: list[QWidget] = []
    editable = _open(
        _data(),
        SdtInspectorOptions(editable=True, on_save=lambda _b: True, mount_editor=_mounted(hosts)),
    )
    assert editable.hint.text() == "editable; Save to apply"
    editable.close()


def test_the_preview_host_carries_the_editable_class_only_when_editable() -> None:
    """``sw-sdt-preview`` (+ ``editable``)."""
    read_only = _open()
    assert read_only.preview.objectName() == "sw-sdt-preview"
    # reference ``min-height:120px`` - Qt's content-box adds the rule's own
    # ``padding:14px`` and ``border:1px``: 150 = 120 + 2*14 + 2*1.
    assert read_only.preview.minimumHeight() == _PREVIEW_MIN_HEIGHT + 2 * 14 + 2 * 1
    read_only.close()

    hosts: list[QWidget] = []
    editable = _open(
        _data(),
        SdtInspectorOptions(editable=True, on_save=lambda _b: True, mount_editor=_mounted(hosts)),
    )
    assert editable.preview.objectName() == "sw-sdt-preview"
    assert editable.preview.property("editable") is True
    assert editable.preview.minimumHeight() == _PREVIEW_MIN_HEIGHT + 2 * 14 + 2 * 1
    editable.close()


# --- the property table -------------------------------------------


def test_the_property_rows_follow_the_expected_table_for_a_rich_text_control() -> None:
    """The rows a bare ``richText`` control gets."""
    handle = _open(_data(paragraphs=2, chars=48))
    cells = _cells(handle)
    assert list(cells) == [
        "Type",
        "Title (alias)",
        "Tag",
        "Locks",
        "Placeholder",
        "Spans",
        "Control id",
    ]
    assert cells["Type"][1].text() == "Rich Text"  
    assert cells["Spans"][1].text() == "2 paragraphs · 48 chars"  
    assert cells["Control id"][1].text() == "sdt-42"  
    assert [
        (r.label, r.value, r.kind) for r in handle.rows()
    ] == [
        ("Type", "Rich Text", "text"),
        ("Title (alias)", "—", "italic"),
        ("Tag", "—", "italic"),
        ("Locks", "none", "italic"),
        ("Placeholder", "no", "italic"),
        ("Spans", "2 paragraphs · 48 chars", "text"),
        ("Control id", "sdt-42", "code"),
    ]
    handle.close()


def test_the_spans_row_is_singular_for_one_paragraph() -> None:
    """The spans row is singular for one paragraph."""
    one = _open(_data(paragraphs=1, chars=7))
    assert _cells(one)["Spans"][1].text() == "1 paragraph · 7 chars"
    one.close()
    many = _open(_data(paragraphs=0, chars=0))
    assert _cells(many)["Spans"][1].text() == "0 paragraphs · 0 chars"
    many.close()


def test_the_alias_and_tag_rows_use_code_when_present_and_italic_dash_when_absent() -> None:
    """``codeEl(v): italic("-")``."""
    present = _open(_data(SdtProps(type="richText", alias="Cover", tag="cover-page")))
    alias_dt, alias_dd = _cells(present)["Title (alias)"]
    assert alias_dd.text() == "Cover"
    assert alias_dd.objectName() == "code"  # ``codeEl``
    tag_dd = _cells(present)["Tag"][1]
    assert tag_dd.text() == "cover-page" and tag_dd.objectName() == "code"
    # The re-rooted ``dd code`` rule is now a palette role.
    assert _hex(alias_dd, QPalette.ColorRole.Window) == "#f1f1ee"  # reference ground
    present.close()

    absent = _open(_data(SdtProps(type="richText")))
    alias_dd = _cells(absent)["Title (alias)"][1]
    assert alias_dd.text() == "—"  # - the italic dash, not a value
    assert _hex(alias_dd, QPalette.ColorRole.WindowText) == "#18181b"
    tag_dd = _cells(absent)["Tag"][1]
    assert tag_dd.text() == "—"
    assert _hex(tag_dd, QPalette.ColorRole.WindowText) == "#18181b"
    absent.close()


def test_the_checked_row_only_appears_for_a_checkbox() -> None:
    """The checked row only appears for a checkbox."""
    yes = _open(_data(SdtProps(type="checkbox", checked=True)))
    cells = _cells(yes)
    assert "Checked" in cells and cells["Checked"][1].text() == "Yes"
    assert "Date format" not in cells
    yes.close()

    no = _open(_data(SdtProps(type="checkbox", checked=False)))
    assert _cells(no)["Checked"][1].text() == "No"
    no.close()

    plain = _open(_data(SdtProps(type="richText", checked=True)))
    assert "Checked" not in _cells(plain)  # the gate is the TYPE, not the flag
    plain.close()


def test_the_date_format_row_only_appears_for_a_date() -> None:
    """The date format row only appears for a date."""
    with_fmt = _open(_data(SdtProps(type="date", date_format="M/d/yyyy")))
    cells = _cells(with_fmt)
    assert cells["Date format"][1].text() == "M/d/yyyy"
    assert cells["Date format"][1].objectName() == "code"
    with_fmt.close()

    default = _open(_data(SdtProps(type="date")))
    dd = _cells(default)["Date format"][1]
    assert dd.text() == "default"  # italic
    assert _hex(dd, QPalette.ColorRole.WindowText) == "#18181b"
    default.close()

    not_date = _open(_data(SdtProps(type="dropDown", date_format="M/d/yyyy")))
    assert "Date format" not in _cells(not_date)
    not_date.close()


def test_the_list_items_row_is_a_pill_grid_with_values_in_parentheses() -> None:
    """One pill per item, ``display (value)``."""
    items = (
        SdtListItem(display="Alpha", value="a"),
        SdtListItem(display="Beta", value="Beta"),  # ``value !== display``
        SdtListItem(display="Gamma", value="g"),
    )
    handle = _open(_data(SdtProps(type="dropDown", list_items=items)))
    cells = _cells(handle)
    assert list(cells) == [
        "Type",
        "Title (alias)",
        "Tag",
        "List items (3)",
        "Locks",
        "Placeholder",
        "Spans",
        "Control id",
    ]
    dd = cells["List items (3)"][1]
    pills = _pill_labels(dd)
    assert [p.text() for p in pills] == ["Alpha (a)", "Beta", "Gamma (g)"]  
    assert all(p.objectName() == "sw-sdt-pill" for p in pills)  
    lay = dd.layout()
    assert isinstance(lay, QGridLayout)
    assert [lay.getItemPosition(i)[:2] for i in range(3)] == [(0, 0), (0, 1), (0, 2)]
    assert lay.columnStretch(4) == 1  # the slack sits right of the four columns
    assert lay.horizontalSpacing() == 4 and lay.verticalSpacing() == 4  # styling
    rows = handle.rows()
    assert [r for r in rows if r.kind == "pills"] == [
        SdtPropRow(label="List items (3)", value="", kind="pills", pills=(
            "Alpha (a)",
            "Beta",
            "Gamma (g)",
        ))
    ]
    handle.close()


def test_the_pills_wrap_onto_a_second_row_after_four() -> None:
    """The inline-block flow wraps per row of four."""
    items = tuple(SdtListItem(display=f"Item {i}", value=str(i)) for i in range(5))
    handle = _open(_data(SdtProps(type="dropDown", list_items=items)))
    dd = _cells(handle)["List items (5)"][1]
    lay = dd.layout()
    assert isinstance(lay, QGridLayout)
    assert lay.count() == 5
    assert [lay.getItemPosition(i)[:2] for i in range(5)] == [
        (0, 0),
        (0, 1),
        (0, 2),
        (0, 3),
        (1, 0),
    ]
    handle.close()


def test_the_locks_row_joins_both_locks_with_a_semicolon() -> None:
    """``locks.join("; ")`` or italic ``none``."""
    both = _open(_data(SdtProps(type="richText", lock_content=True, lock_control=True)))
    assert _cells(both)["Locks"][1].text() == "Content can't be edited; Control can't be deleted"
    both.close()

    content_only = _open(_data(SdtProps(type="richText", lock_content=True)))
    assert _cells(content_only)["Locks"][1].text() == "Content can't be edited"
    content_only.close()

    control_only = _open(_data(SdtProps(type="richText", lock_control=True)))
    assert _cells(control_only)["Locks"][1].text() == "Control can't be deleted"
    control_only.close()

    none = _open(_data(SdtProps(type="richText")))
    dd = _cells(none)["Locks"][1]
    assert dd.text() == "none"  # italic
    assert _hex(dd, QPalette.ColorRole.WindowText) == "#18181b"
    none.close()


def test_the_placeholder_row_reports_the_flag() -> None:
    """``placeholder ? "Showing placeholder text": italic("no")``."""
    set_flag = _open(_data(SdtProps(type="richText", placeholder=True)))
    dd = _cells(set_flag)["Placeholder"][1]
    assert dd.text() == "Showing placeholder text"
    # A plain cell carries no ink of its own: it wears the dialog's.
    assert _hex(dd, QPalette.ColorRole.WindowText) == _hex(
        set_flag.dialog, QPalette.ColorRole.WindowText
    )
    set_flag.close()

    cleared = _open(_data(SdtProps(type="richText", placeholder=False)))
    dd = _cells(cleared)["Placeholder"][1]
    assert dd.text() == "no"
    assert _hex(dd, QPalette.ColorRole.WindowText) == "#18181b"  # the italic dash
    cleared.close()


def test_every_dt_carries_the_re_rooted_dt_rule() -> None:
    """Every dt carries the re rooted dt rule."""
    handle = _open(_data(SdtProps(type="richText", alias="A", tag="B")))
    for dt, _dd in _cells(handle).values():
        assert _hex(dt, QPalette.ColorRole.WindowText) == "#52525b"
    handle.close()


# --- footer -------------------------------------------------------


def test_the_read_only_foot_is_copy_then_spacer_then_close() -> None:
    """``append(copyBtn, spacer)`` + ``Close``."""
    handle = _open()
    assert _foot_labels(handle) == ["Copy Text", None, "Close"]
    copy_btn, _spacer, close_btn = _foot_items(handle)
    assert copy_btn is handle.copy_btn
    assert close_btn is handle.content_close_btn
    assert handle.save_btn is None and handle.cancel_btn is None  # ``else``
    assert handle.image_btn is None  # requires ``editable``
    primary = handle.content_close_btn
    assert primary is not None
    assert primary.objectName() == "sw-sdt-btn" and primary.property("primary") is True  
    assert handle.copy_btn.objectName() == "sw-sdt-btn"
    assert handle.shell.foot_layout.spacing() == 8  # reference ``gap:8px``
    foot_margins = handle.shell.foot_layout.contentsMargins()
    assert (foot_margins.left(), foot_margins.top()) == (16, 11)  # styling
    handle.close()


def test_the_editable_foot_is_copy_image_cancel_and_save() -> None:
    """``append(copyBtn, spacer)``, ``imgBtn``, ``close, save``."""
    hosts: list[QWidget] = []
    handle = _open(
        _data(),
        SdtInspectorOptions(
            editable=True,
            allow_images=True,
            on_save=lambda _b: True,
            mount_editor=_mounted(hosts),
        ),
    )
    assert _foot_labels(handle) == ["Copy Text", None, "Insert Image…", "Cancel", "Save Changes"]
    assert handle.image_btn is not None and handle.image_btn.text() == "Insert Image…"  
    assert handle.cancel_btn is not None and handle.cancel_btn.text() == "Cancel"  
    assert handle.save_btn is not None and handle.save_btn.text() == "Save Changes"  
    assert handle.content_close_btn is None
    assert handle.save_btn.objectName() == "sw-sdt-btn"
    assert handle.save_btn.property("primary") is True
    handle.close()


def test_the_insert_image_button_requires_both_editable_and_allow_images() -> None:
    """``if (editable && opts.allowImages)``."""
    hosts: list[QWidget] = []
    mount = _mounted(hosts)

    editable_no_images = _open(
        _data(),
        SdtInspectorOptions(editable=True, on_save=lambda _b: True, mount_editor=mount),
    )
    assert editable_no_images.image_btn is None
    editable_no_images.close()

    images_but_not_editable = _open(
        _data(),
        SdtInspectorOptions(allow_images=True, mount_editor=mount),
    )
    assert images_but_not_editable.image_btn is None
    images_but_not_editable.close()


# --- the editable gate --------------------------------------------


def test_editable_needs_the_flag_and_both_callbacks() -> None:
    """Editable needs the flag and both callbacks."""
    host: list[QWidget] = []
    mount = _mounted(host)

    def _save(_b: tuple[Block, ...]) -> bool:
        return True

    none_set = _open(_data(), SdtInspectorOptions(mount_editor=mount))
    assert none_set.editable is False
    none_set.close()

    flag_only = _open(_data(), SdtInspectorOptions(editable=True, mount_editor=mount))
    assert flag_only.editable is False  # ``on_save`` missing
    flag_only.close()

    flag_and_save = _open(_data(), SdtInspectorOptions(editable=True, on_save=_save))
    assert flag_and_save.editable is False  # ``mount_editor`` missing
    flag_and_save.close()

    all_set = _open(_data(), SdtInspectorOptions(editable=True, on_save=_save, mount_editor=mount))
    assert all_set.editable is True
    all_set.close()


# --- mount step ---------------------------------------------------


def test_an_empty_read_only_control_renders_the_empty_marker() -> None:
    """An empty read only control renders the empty marker."""
    handle = _open(_data(text="   \n  "))
    layout = handle.preview.layout()
    assert isinstance(layout, QVBoxLayout)
    assert layout.count() == 1
    marker = layout.itemAt(0).widget()
    assert isinstance(marker, QLabel)
    assert marker.text() == "(empty)"
    assert marker.objectName() == "sw-sdt-empty"  # styling
    assert marker.styleSheet() == ""  # no inline colour, and no sheet at all
    assert _hex(marker, QPalette.ColorRole.WindowText) == "#52525b"  # reference ink
    handle.close()


def test_a_non_empty_read_only_control_paints_through_render_preview() -> None:
    """A non empty read only control paints through render preview."""
    hosts: list[QWidget] = []
    handle = _open(_data(), SdtInspectorOptions(render_preview=hosts.append))
    assert hosts == [handle.preview]  # the host widget, not an element
    layout = handle.preview.layout()
    assert isinstance(layout, QVBoxLayout) and layout.count() == 0
    handle.close()


def test_render_preview_is_skipped_when_the_content_is_empty_and_read_only() -> None:
    """The empty branch wins over the ``else``."""
    hosts: list[QWidget] = []
    handle = _open(_data(text=""), SdtInspectorOptions(render_preview=hosts.append))
    assert hosts == []
    handle.close()


def test_mount_editor_receives_the_preview_host_and_is_the_only_child_path() -> None:
    """``child_editor = opts.mount_editor(preview)``."""
    hosts: list[QWidget] = []
    handle = _open(
        _data(),
        SdtInspectorOptions(editable=True, on_save=lambda _b: True, mount_editor=_mounted(hosts)),
    )
    assert hosts == [handle.preview]
    assert handle.child_editor is not None
    assert handle.child_editor.get_blocks() == (_PARA,)
    layout = handle.preview.layout()
    assert isinstance(layout, QVBoxLayout) and layout.count() == 0  # nothing else mounted
    handle.close()


def test_mount_editor_wins_over_render_preview_when_editable() -> None:
    """``else if`` chain: editor first, paint last."""
    hosts: list[QWidget] = []
    painted: list[QWidget] = []
    handle = _open(
        _data(),
        SdtInspectorOptions(
            editable=True,
            on_save=lambda _b: True,
            mount_editor=_mounted(hosts),
            render_preview=painted.append,
        ),
    )
    assert hosts == [handle.preview] and painted == []
    handle.close()


def test_mount_editor_is_not_used_when_the_control_is_read_only() -> None:
    """``editable && opts.mount_editor`` both required."""
    hosts: list[QWidget] = []
    handle = _open(_data(), SdtInspectorOptions(mount_editor=_mounted(hosts)))
    assert hosts == [] and handle.child_editor is None
    handle.close()


# --- save ---------------------------------------------------------


def test_save_hands_the_child_blocks_to_on_save_and_stays_open() -> None:
    """``on_save(get_blocks)`` → "Saved ✓" + 450ms close."""
    calls: list[tuple[Block, ...]] = []
    hosts: list[QWidget] = []

    def _save(blocks: tuple[Block, ...]) -> bool:
        calls.append(blocks)
        return True

    handle = _open(
        _data(),
        SdtInspectorOptions(editable=True, on_save=_save, mount_editor=_mounted(hosts)),
    )
    assert handle.save_btn is not None
    handle.save_btn.click()  # ``saveBtn.listener("click", …)``
    assert calls == [(_PARA,)]  # ``opts.on_save!(child_editor.get_blocks)``
    assert handle.save_btn.text() == "Saved ✓"  
    # the 450ms close timer never fires without an event loop.
    assert handle.dialog.isVisible() is True
    handle.close()


def test_a_failed_save_says_so_and_keeps_the_dialog_open() -> None:
    """``!ok`` → "Couldn't save" + 1600ms label revert."""
    hosts: list[QWidget] = []
    handle = _open(
        _data(),
        SdtInspectorOptions(
            editable=True,
            on_save=lambda _b: False,
            mount_editor=_mounted(hosts),
        ),
    )
    assert handle.save_btn is not None
    handle.save_btn.click()
    assert handle.save_btn.text() == "Couldn't save"  
    # the 1600ms revert never fires without an event loop.
    assert handle.save_btn.text() != "Save Changes"
    assert handle.dialog.isVisible() is True
    handle.close()


# --- copy ---------------------------------------------------------


def test_copy_text_writes_the_plain_text_through_the_clipboard_seam(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``clipboard.writeText(data.text)`` → "Copied ✓"."""
    written: list[str] = []
    monkeypatch.setattr(sdt_inspector, "write_clipboard", written.append)
    handle = _open(_data(text="body text"))
    handle.copy_btn.click()  
    assert written == ["body text"]  # - the plain text, not the HTML
    assert handle.copy_btn.text() == "Copied ✓"  # fulfilled branch
    # the 1400ms revert never fires without an event loop.
    assert handle.copy_btn.text() != "Copy Text"
    handle.close()


def test_a_failing_clipboard_reports_copy_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The rejected branch of ``writeText``."""

    def _deny(_text: str) -> None:
        raise RuntimeError("denied")

    monkeypatch.setattr(sdt_inspector, "write_clipboard", _deny)
    handle = _open()
    handle.copy_btn.click()
    assert handle.copy_btn.text() == "Copy failed"
    # 's revert is still armed (it sits outside the ``then``).
    assert handle.copy_btn.text() != "Copy Text"
    handle.close()


# --- close (,, ) ------------------------------------------------


def test_cancel_and_close_close_the_dialog_and_fire_on_close_once() -> None:
    """Both close buttons route to ``shell.close``."""
    closes: list[str] = []
    read_only = _open(closes=closes)
    assert closes == []
    assert read_only.content_close_btn is not None
    read_only.content_close_btn.click()  
    assert closes == ["closed"]
    assert read_only.dialog.isVisible() is False
    assert not has_open_surface()
    read_only.close()  # ``closed`` guard
    assert closes == ["closed"]

    hosts: list[QWidget] = []
    editable_closes: list[str] = []
    editable = _open(
        _data(),
        SdtInspectorOptions(
            editable=True,
            on_save=lambda _b: True,
            mount_editor=_mounted(hosts),
            on_close=lambda: editable_closes.append("closed"),
        ),
    )
    assert editable.cancel_btn is not None
    editable.cancel_btn.click()  
    assert editable_closes == ["closed"]
    assert editable.dialog.isVisible() is False
    editable.close()
    assert editable_closes == ["closed"]


def test_escape_closes_the_inspector() -> None:
    """DialogShell - Escape → the shell's close."""
    closes: list[str] = []
    handle = _open(closes=closes)
    assert has_open_surface()
    handle.dialog.keyPressEvent(
        QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    )
    assert handle.dialog.isVisible() is False
    assert closes == ["closed"]
    assert not has_open_surface()


def test_the_handle_exposes_the_dialog_the_rows_and_close() -> None:
    handle: SdtInspectorHandle = _open()
    assert handle.dialog is handle.shell.dialog
    assert isinstance(handle.badge, QLabel)
    assert isinstance(handle.left, QWidget)
    assert isinstance(handle.dl, QWidget)
    assert isinstance(handle.preview, QWidget)
    assert callable(handle.rows)
    assert all(isinstance(r, SdtPropRow) for r in handle.rows())
    handle.close()
    assert not has_open_surface()
    handle.close()  # idempotent
    assert not has_open_surface()


def test_the_inspector_dialog_wears_no_stylesheet_at_all() -> None:
    """No stylesheet option is handed to the shell and none is applied.

    The inactive sheet's selectors (``sw-sdt-preview``, ``sw-sdt-empty``,
    ``sw-sdt-btn``) are palette-painted now, so nothing reaches the dialog
    sheet - the modal ground comes from the theme instead.
    """
    handle = _open()
    assert handle.dialog.styleSheet() == ""
    assert handle.left.styleSheet() == ""
    assert handle.preview.styleSheet() == ""
    assert handle.copy_btn.styleSheet() == ""
    assert _hex(handle.dialog, QPalette.ColorRole.Window) == "#f7f7f5"
    handle.close()

    dark = show_sdt_inspector(_data(), theme="dark")
    assert dark.dialog.styleSheet() == ""
    assert _hex(dark.dialog, QPalette.ColorRole.Window) == "#1e1f22"
    dark.close()


def test_the_dialog_shell_options_match_the_expected_metrics() -> None:
    """The dialog shell options match the expected style metrics."""
    handle = _open()
    assert handle.dialog.objectName() == "sw-sdt-modal"
    assert handle.dialog.minimumWidth() == handle.dialog.maximumWidth() == 960  # styling
    assert handle.shell.foot_layout.spacing() == 8  # reference ``gap:8px``
    assert handle.dialog.property("role") == "dialog"  # the shell sets the role
    handle.close()
