# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The field type picker and per-type field forms."""
from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, cast

from PySide6.QtGui import QFont, QPalette
from PySide6.QtWidgets import (
    QBoxLayout,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from solidwriting.model.document import (
    CharStyle,
    FieldSpec,
    FieldSpecDate,
    FieldSpecFormula,
    FieldSpecIf,
    FieldSpecNumPages,
    FieldSpecPage,
    FieldSpecPageRef,
    FieldSpecRef,
    FieldSpecTime,
    IfOp,
    PageNumFmt,
    Run,
)
from solidwriting.model.field_eval import evaluate_if, format_field_date
from solidwriting.ui.dialog_shell import (
    DialogShell,
    DialogShellOptions,
    create_dialog_shell,
    dialog_viewport_size,
)
from solidwriting.ui.mobile_sheet import is_mobile_viewport
from solidwriting.ui.native_theme import ThemeName, palette_with
from solidwriting.ui.ui_tokens import accent_button_palette, tokens_for

__all__ = [
    "DATE_PRESETS",
    "FIELD_TYPES",
    "FieldConstructorHandle",
    "FieldConstructorOptions",
    "FieldFormWidgets",
    "IF_OPS",
    "NUM_FMTS",
    "TIME_PRESETS",
    "show_field_constructor",
]

FieldType = Literal["PAGE", "NUMPAGES", "DATE", "TIME", "IF", "REF", "PAGEREF"]

FIELD_TYPES: tuple[tuple[FieldType, str], ...] = (
    ("PAGE", "Page number (PAGE)"),
    ("NUMPAGES", "Total pages (NUMPAGES)"),
    ("DATE", "Date (DATE)"),
    ("TIME", "Time (TIME)"),
    ("IF", "Conditional (IF)"),
    ("REF", "Cross-reference: text (REF)"),
    ("PAGEREF", "Cross-reference: page (PAGEREF)"),
)

NUM_FMTS: tuple[tuple[PageNumFmt, str], ...] = (
    ("arabic", "1, 2, 3"),
    ("roman", "i, ii, iii"),
    ("Roman", "I, II, III"),
    ("alpha", "a, b, c"),
    ("Alpha", "A, B, C"),
)

IF_OPS: tuple[IfOp, ...] = ("=", "<>", "<", ">", "<=", ">=")

DATE_PRESETS: tuple[str, ...] = ("M/d/yyyy", "MMMM d, yyyy", "dddd, MMMM d, yyyy", "yyyy-MM-dd")

TIME_PRESETS: tuple[str, ...] = ("h:mm AM/PM", "HH:mm", "h:mm:ss AM/PM")


def _label_hex(theme: ThemeName) -> str:
    """Field-label text, from the theme's muted ink token."""
    return tokens_for(theme).ink_muted


def _right_palette(theme: ThemeName) -> QPalette:
    """The right-hand fill as a palette.

    The light half is a near-white alternate surface; the other themes
    take their subtle surface so the two columns stay distinguishable.
    """
    if theme == "light":
        fill = "#fbfbfc"
    elif theme == "dark":
        fill = "#1e1f22"
    else:
        fill = tokens_for(theme).surface_subtle
    return palette_with(theme, {QPalette.ColorRole.Window: fill})


def _preview_palette() -> QPalette:
    """The field preview: a white page with a light grey border.

    The fill is the same in both themes because the preview shows the
    document's own ink on a white page.
    """
    return palette_with(
        "light",
        {
            QPalette.ColorRole.Window: "#ffffff",
            QPalette.ColorRole.Light: "#dadce0",
            QPalette.ColorRole.Dark: "#dadce0",
        },
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class FieldConstructorOptions:

    base_style: CharStyle
    on_apply: Callable[[FieldSpec], None]
    initial: FieldSpec | None = None
    bookmarks: tuple[str, ...] = ()
    now: datetime | None = None
    render_result: Callable[[QWidget, tuple[Run, ...]], None] | None = None
    on_close: Callable[[], None] | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class FieldFormWidgets:
    """Qt seam: the controls of the currently mounted form."""

    num_fmt: QComboBox | None = None
    date_input: QLineEdit | None = None
    chips: tuple[QPushButton, ...] = ()
    if_a: QLineEdit | None = None
    if_op: QComboBox | None = None
    if_b: QLineEdit | None = None
    if_true: QLineEdit | None = None
    if_false: QLineEdit | None = None
    bookmark: QComboBox | None = None
    bookmark_hint: QLabel | None = None


@dataclass(frozen=True, slots=True)
class FieldConstructorHandle:

    shell: DialogShell
    type_sel: QComboBox
    preview: QWidget
    preview_label: QLabel | None
    note: QLabel
    cancel: QPushButton
    apply: QPushButton
    read: Callable[[], FieldSpec]
    refresh: Callable[[], None]
    form: Callable[[], FieldFormWidgets]

    @property
    def dialog(self) -> QDialog:
        """The modal dialog."""
        return self.shell.dialog

    def close(self) -> None:
        """Close the dialog once; repeated calls are no-ops."""
        self.shell.close()


def _clear(layout: QVBoxLayout | None, retired: deque[QWidget]) -> None:
    if layout is None:
        return
    while layout.count():
        item = layout.takeAt(0)
        if item is None:
            break
        w = item.widget()
        if w is not None:
            w.setParent(None)
            retired.append(w)  # freed by a later rebuild


def _field(label_text: str, control: QWidget, *, theme: ThemeName) -> QWidget:
    wrap = QWidget()
    wrap.setObjectName("sw-fc-field")
    lay = QVBoxLayout(wrap)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    label = QLabel(label_text)
    # Text stays verbatim; no CSS-style uppercasing.
    font = label.font()
    font.setCapitalization(QFont.Capitalization.AllUppercase)
    label.setFont(font)
    label.setPalette(palette_with(theme, {QPalette.ColorRole.WindowText: _label_hex(theme)}))
    lay.addWidget(label)
    lay.addWidget(control)
    return wrap


def show_field_constructor(
    o: FieldConstructorOptions, *, theme: ThemeName = "light"
) -> FieldConstructorHandle:
    now = o.now if o.now is not None else datetime.now()  
    editing = o.initial is not None  

    shell = create_dialog_shell(  
        DialogShellOptions(
            prefix="sw-fc",
            title="Edit field" if editing else "Insert field",
            width=720,
            head_gap=10,
            foot_gap=8,
            on_close=o.on_close,
            theme=theme,
        )
    )
    shell.foot_layout.setContentsMargins(16, 11, 16, 11)

    # body columns
    field_view_w, field_view_h = dialog_viewport_size(shell.dialog)
    field_compact = is_mobile_viewport(
        field_view_w, field_view_h, shell.dialog
    ) or (0 < field_view_w < 560)
    body_row = QHBoxLayout()
    if field_compact:
        body_row.setDirection(QBoxLayout.Direction.TopToBottom)
    body_row.setContentsMargins(0, 0, 0, 0)
    body_row.setSpacing(0)
    left = QWidget()  # Left column.
    left.setObjectName("sw-fc-left")
    left.setMinimumWidth(0)
    left_lay = QVBoxLayout(left)
    left_lay.setContentsMargins(16, 14, 16, 14)
    left_lay.setSpacing(12)
    right = QWidget()  # Right column.
    right.setObjectName("sw-fc-right")
    right.setAutoFillBackground(True)  # the near-white column fill
    right.setPalette(_right_palette(theme))
    right_lay = QVBoxLayout(right)
    right_lay.setContentsMargins(16, 14, 16, 14)
    right_lay.setSpacing(8)
    if field_compact:
        right.setMinimumWidth(0)
        right.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    else:
        right.setFixedWidth(240)
    body_row.addWidget(left, 1)
    body_row.addWidget(right, 0 if not field_compact else 1)

    # type picker
    type_sel = QComboBox()
    for value, label in FIELD_TYPES:
        type_sel.addItem(label, value)
    wanted = o.initial.type if o.initial is not None else "PAGE"  
    start = type_sel.findData(wanted)
    type_sel.setCurrentIndex(start if start >= 0 else 0)
    left_lay.addWidget(_field("Field type", type_sel, theme=theme))  

    form_host = QWidget()  # Field host.
    form_host.setObjectName("sw-fc-field")
    form_lay = QVBoxLayout(form_host)
    form_lay.setContentsMargins(0, 0, 0, 0)
    form_lay.setSpacing(4)
    left_lay.addWidget(form_host)

    # preview column
    prev_title = QLabel("Preview")  # Preview title.
    prev_title.setObjectName("sw-fc-prev-title")
    tfont = prev_title.font()
    tfont.setCapitalization(QFont.Capitalization.AllUppercase)
    prev_title.setFont(tfont)
    prev_title.setPalette(
        palette_with(theme, {QPalette.ColorRole.WindowText: _label_hex(theme)})
    )
    prev = QFrame()  # The border needs a frame.
    prev.setObjectName("sw-fc-prev")
    prev.setAutoFillBackground(True)
    # Raised box: Qt paints the outer line from ``Light`` and the inner from
    # ``Dark``, so both set to ``#dadce0`` read as the 1px border.
    prev.setFrameStyle(QFrame.Shape.Box | QFrame.Shadow.Raised)
    prev.setPalette(_preview_palette())
    prev_lay = QVBoxLayout(prev)
    prev_lay.setContentsMargins(12, 10, 12, 10)
    prev_lay.setSpacing(0)
    prev.setMinimumHeight(48)
    preview_label: QLabel | None = None
    if o.render_result is None:  # clear the previous result
        preview_label = QLabel()
        prev_lay.addWidget(preview_label)
    note = QLabel()
    note.setObjectName("sw-fc-note")
    note.setWordWrap(True)
    note.setPalette(palette_with(theme, {QPalette.ColorRole.WindowText: _label_hex(theme)}))
    right_lay.addWidget(prev_title)
    right_lay.addWidget(prev)
    right_lay.addWidget(note)

    cancel = QPushButton("Cancel")  
    cancel.setObjectName("sw-fc-btn")
    apply_btn = QPushButton("Apply" if editing else "Insert")  
    apply_btn.setObjectName("sw-fc-btn")
    apply_btn.setProperty("primary", True)
    apply_btn.setPalette(accent_button_palette(theme))
    shell.foot_layout.addWidget(cancel)
    shell.foot_layout.addWidget(apply_btn)

    # state
    read_holder: list[Callable[[], FieldSpec]] = [
        lambda: FieldSpecPage(num_fmt="arabic")  # default
    ]
    form_holder: list[FieldFormWidgets] = [FieldFormWidgets()]
    # inactive form widgets, kept alive across rebuilds.
    retired: deque[QWidget] = deque(maxlen=4)

    def result_runs(spec: FieldSpec) -> tuple[Run, ...]:
        base = o.base_style  # CharStyle is frozen, so copy it.
        if isinstance(spec, FieldSpecPage):  
            return (Run(text="1", style=base),)
        if isinstance(spec, FieldSpecNumPages):  
            return (Run(text="12", style=base),)
        if isinstance(spec, (FieldSpecDate, FieldSpecTime)):  
            text = format_field_date(now, spec.format) or "(empty format)"
            return (Run(text=text, style=base),)
        if isinstance(spec, FieldSpecRef):  
            return (Run(text=spec.bookmark or "(no bookmark)", style=base),)
        if isinstance(spec, FieldSpecPageRef):  
            text = "1" if spec.bookmark else "(no bookmark)"
            return (Run(text=text, style=base),)
        if isinstance(spec, FieldSpecFormula):
            # A preview pane has no table to read, so a formula shows exactly
            # what the editor would show it without an anchor: its cached result.
            return (Run(text=spec.result, style=base),)
        runs = evaluate_if(spec)  # The IF field.
        return runs if runs else (Run(text="(empty)", style=base),)

    def refresh() -> None:
        spec = read_holder[0]()
        runs = result_runs(spec)
        if o.render_result is not None:  # The preview host is reused.
            o.render_result(prev, runs)
        elif preview_label is not None:  
            preview_label.setText("".join(r.text for r in runs) or "(empty)")
        st = spec.type
        if st == "PAGE":
            note.setText("Live: resolves to the current page per page (i, I, a, A per format).")
        elif st == "NUMPAGES":
            note.setText("Live: resolves to the document's total page count.")
        elif st in ("DATE", "TIME"):  
            note.setText("Materialized now; refresh with Update Field.")
        elif st == "REF":  
            note.setText("Shows the bookmarked text; refresh with Update Field.")
        elif st == "PAGEREF":  
            note.setText("Shows the bookmark's page number; refresh with Update Field.")
        else:  
            note.setText("Materialized from the comparison; refresh with Update Field.")
        # - a cross-reference with no target bookmark can't be inserted.
        no_target = isinstance(spec, (FieldSpecRef, FieldSpecPageRef)) and spec.bookmark == ""
        apply_btn.setEnabled(not no_target)

    # per-type form builders

    def num_fmt_form(t: Literal["PAGE", "NUMPAGES"]) -> Callable[[], FieldSpec]:
        sel = QComboBox()
        for value, label in NUM_FMTS:
            sel.addItem(label, value)
        init = o.initial
        want: PageNumFmt = "arabic"  # Fall back to arabic.
        if (
            isinstance(init, (FieldSpecPage, FieldSpecNumPages))
            and init.num_fmt is not None
        ):
            want = init.num_fmt
        idx = sel.findData(want)
        sel.setCurrentIndex(idx if idx >= 0 else 0)
        sel.currentIndexChanged.connect(lambda _i=0: refresh())
        form_lay.addWidget(_field("Number format", sel, theme=theme))
        form_holder[0] = FieldFormWidgets(num_fmt=sel)

        def read() -> FieldSpec:
            fmt = cast(PageNumFmt, sel.currentData())
            return FieldSpecPage(num_fmt=fmt) if t == "PAGE" else FieldSpecNumPages(num_fmt=fmt)

        return read

    def date_form(t: Literal["DATE", "TIME"]) -> Callable[[], FieldSpec]:
        line = QLineEdit()
        init = o.initial
        if isinstance(init, (FieldSpecDate, FieldSpecTime)) and init.format:
            value = init.format
        else:
            value = "M/d/yyyy" if t == "DATE" else "h:mm AM/PM"
        line.setText(value)
        line.textChanged.connect(lambda _t="": refresh())

        def set_format(text: str) -> None:
            line.blockSignals(True)
            line.setText(text)
            line.blockSignals(False)
            refresh()

        presets = QWidget()  # Preset chips host.
        presets.setObjectName("sw-fc-presets")
        grid = QGridLayout(presets)  # wraps at 4 columns
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        chips: list[QPushButton] = []
        for i, preset in enumerate(DATE_PRESETS if t == "DATE" else TIME_PRESETS):  
            chip = QPushButton(preset)  # One chip per preset.
            chip.setObjectName("sw-fc-chip")
            chip.clicked.connect(lambda _c=False, p=preset: set_format(p))  
            grid.addWidget(chip, i // 4, i % 4)
            chips.append(chip)
        form_lay.addWidget(_field("Format (date/time \\@ picture)", line, theme=theme))  
        form_lay.addWidget(presets)
        form_holder[0] = FieldFormWidgets(date_input=line, chips=tuple(chips))

        def read() -> FieldSpec:  
            text = line.text()
            return FieldSpecDate(format=text) if t == "DATE" else FieldSpecTime(format=text)

        return read

    def if_form() -> Callable[[], FieldSpec]:
        a = QLineEdit()  
        a.setPlaceholderText("e.g. 1")
        op_sel = QComboBox()  
        for op in IF_OPS:
            op_sel.addItem(op, op)
        b = QLineEdit()  
        b.setPlaceholderText("e.g. 1")
        t_in = QLineEdit()  
        t_in.setPlaceholderText("shown when true")
        f_in = QLineEdit()  
        f_in.setPlaceholderText("shown when false")
        init = o.initial  
        if isinstance(init, FieldSpecIf):  
            a.setText(init.operand_a)
            op_idx = op_sel.findData(init.op)
            op_sel.setCurrentIndex(op_idx if op_idx >= 0 else 0)  
            b.setText(init.operand_b)
            t_in.setText("".join(r.text for r in init.true_runs))  
            f_in.setText("".join(r.text for r in init.false_runs))  
        for edit in (a, b, t_in, f_in):  # The four edits.
            edit.textChanged.connect(lambda _t="": refresh())
        op_sel.currentIndexChanged.connect(lambda _i=0: refresh())  # Repopulate on change.

        row = QWidget()  # One row per field.
        row.setObjectName("sw-fc-row")
        row_lay = QHBoxLayout(row)
        row_lay.setContentsMargins(0, 0, 0, 0)
        row_lay.setSpacing(8)
        for label_text, control in (("If", a), ("Is", op_sel), ("Than", b)):  
            row_lay.addWidget(_field(label_text, control, theme=theme), 1)
        form_lay.addWidget(row)
        form_lay.addWidget(_field("Then show", t_in, theme=theme))  
        form_lay.addWidget(_field("Otherwise show", f_in, theme=theme))
        form_holder[0] = FieldFormWidgets(
            if_a=a, if_op=op_sel, if_b=b, if_true=t_in, if_false=f_in
        )

        def read() -> FieldSpec:  
            return FieldSpecIf(
                operand_a=a.text(),
                op=cast(IfOp, op_sel.currentData()),
                operand_b=b.text(),
                true_runs=(Run(text=t_in.text(), style=o.base_style),),
                false_runs=(Run(text=f_in.text(), style=o.base_style),),
            )

        return read

    def ref_form(t: Literal["REF", "PAGEREF"]) -> Callable[[], FieldSpec]:
        sel = QComboBox()
        for name in o.bookmarks:
            sel.addItem(name, name)
        init = o.initial
        prior = (
            init.bookmark if isinstance(init, (FieldSpecRef, FieldSpecPageRef)) else None
        )  
        if prior is not None and prior in o.bookmarks:  
            sel.setCurrentIndex(sel.findData(prior))
        elif prior is not None:  # - the target was deleted/renamed
            label = "(no target)" if prior == "" else f"{prior} (missing)"
            sel.insertItem(0, label, "")
            sel.setCurrentIndex(0)
        sel.setEnabled(len(o.bookmarks) != 0)  
        sel.currentIndexChanged.connect(lambda _i=0: refresh())  # Repopulate on change.
        form_lay.addWidget(_field("Bookmark", sel, theme=theme))  
        hint: QLabel | None = None
        if not o.bookmarks:  
            hint = QLabel(
                "No bookmarks in this document yet. Add one from Navigator ▸ Marks, "
                "then reference it here."
            )
            hint.setObjectName("sw-fc-note")
            hint.setWordWrap(True)
            hint.setPalette(
                palette_with(theme, {QPalette.ColorRole.WindowText: _label_hex(theme)})
            )
            form_lay.addWidget(hint)
        form_holder[0] = FieldFormWidgets(bookmark=sel, bookmark_hint=hint)

        def read() -> FieldSpec:  
            value = str(sel.currentData() or "")
            return FieldSpecRef(bookmark=value) if t == "REF" else FieldSpecPageRef(bookmark=value)

        return read

    def rebuild_form() -> None:
        _clear(form_lay, retired)  
        t = cast(FieldType, type_sel.currentData())
        if t in ("PAGE", "NUMPAGES"):
            read_holder[0] = num_fmt_form(cast(Literal["PAGE", "NUMPAGES"], t))
        elif t in ("DATE", "TIME"):
            read_holder[0] = date_form(cast(Literal["DATE", "TIME"], t))
        elif t in ("REF", "PAGEREF"):
            read_holder[0] = ref_form(cast(Literal["REF", "PAGEREF"], t))
        else:
            read_holder[0] = if_form()
        form_host.update()
        refresh()  

    # wiring
    type_sel.currentIndexChanged.connect(lambda _i=0: rebuild_form())  # Rebuild on type change.
    type_sel.setEnabled(not editing)  # Disabled while editing.

    body_row_widget = QWidget()  # Holds the two columns.
    body_row_widget.setObjectName("sw-fc-body")
    holder_lay = QVBoxLayout(body_row_widget)
    holder_lay.setContentsMargins(0, 0, 0, 0)
    holder_lay.setSpacing(0)
    holder_lay.addLayout(body_row)
    shell.body_layout.addWidget(body_row_widget)

    def apply_clicked() -> None:
        o.on_apply(read_holder[0]())
        shell.close()

    cancel.clicked.connect(shell.close)  
    apply_btn.clicked.connect(apply_clicked)

    rebuild_form()  
    shell.show()
    return FieldConstructorHandle(
        shell=shell,
        type_sel=type_sel,
        preview=prev,
        preview_label=preview_label,
        note=note,
        cancel=cancel,
        apply=apply_btn,
        read=lambda: read_holder[0](),
        refresh=refresh,
        form=lambda: form_holder[0],
    )
