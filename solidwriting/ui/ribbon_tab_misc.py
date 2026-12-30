# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
# ruff: noqa: E501 - moved lines keep the widths they had in
# ``solidwriting.ui.ribbon_commands``.

"""The smaller tab mixins: Layout (page setup), Table (cell commands and the width
menu), View (rulers, grid, navigation) and Developer (content controls)."""

from __future__ import annotations

from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING, Any, Literal, cast

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDoubleSpinBox, QGridLayout, QLabel, QWidget

from solidwriting.editor.commands import (
    TablePropsPatch,
    apply_page_setup,
    delete_cells_cmd,
    delete_table_cmd,
    delete_table_column_cmd,
    delete_table_row_cmd,
    distribute_columns_cmd,
    distribute_rows_cmd,
    formula_table_cmd,
    insert_column_break,
    insert_table_column_cmd,
    insert_table_row_cmd,
    merge_cells_cmd,
    page_setup_at,
    selected_row_range,
    set_alignment,
    set_cell_text_direction_cmd,
    set_cell_v_align_cmd,
    set_cells_borders_cmd,
    set_cells_shading_cmd,
    set_para_props,
    set_row_height_at_selection_cmd,
    set_row_props_cmd,
    set_table_align_at_selection_cmd,
    set_table_defaults_at_selection_cmd,
    set_table_preferred_width_at_selection_cmd,
    set_table_width_mode_at_selection_cmd,
    sort_table_cmd,
    split_cells_cmd,
    suggested_formula,
    table_at_selection,
    unmerge_cell_cmd,
)
from solidwriting.editor.state import Transaction
from solidwriting.model.document import (
    CellBorder,
    ColumnsSpec,
    LineNumbering,
    RowHeight,
    TableBorders,
    TableCondOverrides,
    TablePreferredWidth,
)
from solidwriting.model.ops import SetTableStyleRefOp
from solidwriting.model.units import pt_to_px, px_to_pt
from solidwriting.ui.icons import ICONS
from solidwriting.ui.ribbon_widgets import GRID_SPACINGS, ONLINE, MenuItem, _class_with, text_value
from solidwriting.ui.table_formula_dialog import (
    TableFormulaDialogOptions,
    show_table_formula_dialog,
)
from solidwriting.ui.table_properties import (
    ALL_FLAGS,
    INSIDE_FLAGS,
    OUTSIDE_FLAGS,
    BorderEdgeFlags,
)
from solidwriting.ui.table_sort_dialog import TableSortDialogOptions, show_table_sort_dialog
from solidwriting.ui.table_split_dialog import (
    TableSplitDialogOptions,
    show_table_split_dialog,
)
from solidwriting.ui.units import cm_to_px, px_to_cm


class LayoutTabMixin:
    """The Layout tab: page setup commands."""

    # ------------------------------------------------------------------
    # - Layout tab
    # ------------------------------------------------------------------

    def build_layout_tab(self: Any, panel: QWidget) -> None:
        self.group(panel, "Page Setup")
        self.big_btn(
            ICONS["pageSetup"],
            "Page\nLayout",
            "Page layout (size, orientation, margins, columns, header/footer "
            "distance, page color & borders; applies to the caret's section)",
            self.open_page_layout,
        )
        self.big_btn(
            ICONS["columns"],
            "Columns\nDialog",
            "Configure multi-column section layout and column spacing",
            self.app.open_columns_dialog,
        )
        self.big_btn(
            ICONS.get("hyphenation", ICONS["pageSetup"]),
            "Hyphen-\nation",
            "Configure automatic hyphenation, zone, uppercase rules, and consecutive limit",
            self.app.open_hyphenation_dialog,
        )
        self._build_layout_geometry()
        self._build_layout_paragraph(panel)
        self.group(panel, "Arrange")
        prev = self.begin_col(spacing=1)
        bring_btn = self.small_btn(
            ICONS["bringFront"],
            "Bring Forward",
            "Bring selected shape or image forward",
            lambda: self._reorder_shape(front=True),
        )
        send_btn = self.small_btn(
            ICONS["sendBack"],
            "Send Backward",
            "Send selected shape or image backward",
            lambda: self._reorder_shape(front=False),
        )
        self.end_col(prev)
        prev = self.begin_col(spacing=1)
        self.small_btn(
            ICONS["outline"],
            "Selection Pane",
            "Show Selection Pane to inspect and reorder objects",
            self.app.open_selection_pane,
        )
        self.end_col(prev)
        self.enable(
            bring_btn,
            lambda f: f.shape_selected or f.image_selected or f.group_selected,
            "select an object first",
        )
        self.enable(
            send_btn,
            lambda f: f.shape_selected or f.image_selected or f.group_selected,
            "select an object first",
        )
        if self.app.config.organize_pages:
            self.group(panel, "Pages")
            self.big_btn(
                ICONS["organizePages"],
                "Organize\nPages",
                "Organize pages: drag page thumbnails to reorder whole sections "
                "(never splits content)",
                self.open_organize_pages,
            )

    # ------------------------------------------------------------------
    # Quick geometry presets beside the page dialog; Layout tab
    # exposes every one of them directly. Everything lands in the EXISTING
    # ``layout.page-setup`` group: a new group on this tab would land ahead
    # of the Picture groups and disturb the ribbon order.
    # ------------------------------------------------------------------

    def _build_layout_geometry(self: Any) -> None:
        """Margins / orientation / size / columns / line numbers / column break."""
        # Deferred: editor_panes pulls in the whole widget stack and this module
        # is imported while the ribbon controller is still being assembled.
        from solidwriting.ui.editor_panes import (
            PL_MARGINS,
            PL_MIRROR_MARGIN_PRESET,
            PL_SIZES,
        )

        app = self.app
        combos: dict[str, Any] = {}

        def geometry() -> Any:
            return page_setup_at(app.runtime.state())

        def apply(mut: Any, *, mirror: bool | None = None) -> None:
            app.runtime.dispatch(
                apply_page_setup(mut(geometry()), mirror_margins=mirror)
            )
            self.sync_layout_controls()

        def on_margins(value: Any) -> None:
            if value is None or value == "custom":
                return  # "Custom" is display-only.
            name = str(value)
            margins = PL_MARGINS.get(name)
            if margins is None:
                return
            # Margins and the document's mirror flag move together, in one undo
            # step.
            apply(
                lambda g: replace(g, margin_px=margins),
                mirror=(name == PL_MIRROR_MARGIN_PRESET),
            )

        def on_orientation(value: Any) -> None:
            want_landscape = value == "landscape"

            def mut(g: Any) -> Any:
                if want_landscape == (g.page_width_px > g.page_height_px):
                    return g
                return replace(
                    g,
                    page_width_px=g.page_height_px,
                    page_height_px=g.page_width_px,
                )

            apply(mut)

        def on_size(value: Any) -> None:
            dims = PL_SIZES.get(str(value))
            if dims is None:
                return  # "Custom" is display-only.
            width, height = dims

            def mut(g: Any) -> Any:
                if g.page_width_px > g.page_height_px:
                    return replace(g, page_width_px=height, page_height_px=width)
                return replace(g, page_width_px=width, page_height_px=height)

            apply(mut)

        def on_columns(value: Any) -> None:
            if value is None or value == "custom":
                return  # "Custom" is display-only.
            count = int(value)

            def mut(g: Any) -> Any:
                if count == 1:
                    return replace(g, columns=None)
                prev = g.columns
                gap = float(prev.gap_px) if prev is not None and prev.gap_px else 36.0
                sep = bool(prev.sep) if prev is not None else None
                return replace(g, columns=ColumnsSpec(count=count, gap_px=gap, sep=sep))

            apply(mut)

        # ``w:lnNumType``'s absent restart means continuous, which is what the
        # control reads back as.
        line_restarts: dict[str, Literal["continuous", "newPage", "newSection"] | None] = {
            "off": None,
            "newPage": "newPage",
            "continuous": None,
            "newSection": "newSection",
        }

        def on_line_numbers(value: Any) -> None:
            if value is None:
                return
            key = str(value)
            if key not in line_restarts:
                return

            def mut(g: Any) -> Any:
                if key == "off":
                    return replace(g, line_numbering=None)
                restart = line_restarts[key]
                prev = g.line_numbering
                return replace(
                    g,
                    line_numbering=LineNumbering(
                        count_by=prev.count_by if prev is not None else None,
                        start=prev.start if prev is not None else None,
                        restart=restart,
                        distance_px=prev.distance_px if prev is not None else None,
                    ),
                )

            apply(mut)

        def add_menu(
            key: str,
            icon: str,
            caption: str,
            title: str,
            *,
            big: bool = True,
            extra_items: Any = None,
        ) -> Any:
            box = self.select_menu(
                icon,
                caption,
                title,
                big=big,
                extra_items=extra_items,
            )
            combos[key] = box
            return box

        def watch(box: Any, handler: Any) -> None:
            box.currentIndexChanged.connect(
                lambda _index, box=box, handler=handler: handler(box.currentData())
            )

        margins_box = add_menu(
            "margins",
            ICONS["pageSetup"],
            "Margins",
            "Margins",
            big=True,
            extra_items=lambda: [MenuItem(label="Custom Margins\u2026", on_click=self.open_page_layout)],
        )
        for name in PL_MARGINS:
            self.opt(margins_box, name, name)
        self.opt(margins_box, "custom", "Custom")
        watch(margins_box, on_margins)

        orientation_box = add_menu(
            "orientation",
            ICONS["rotate"],
            "Orientation",
            "Orientation",
            big=True,
        )
        self.opt(orientation_box, "portrait", "Portrait")
        self.opt(orientation_box, "landscape", "Landscape")
        watch(orientation_box, on_orientation)

        size_box = add_menu(
            "size",
            ICONS["organizePages"],
            "Size",
            "Size",
            big=True,
            extra_items=lambda: [MenuItem(label="More Paper Sizes\u2026", on_click=self.open_page_layout)],
        )
        for name in PL_SIZES:
            self.opt(size_box, name, name)
        self.opt(size_box, "custom", "Custom")
        watch(size_box, on_size)

        columns_box = add_menu(
            "columns",
            ICONS["columns"],
            "Columns",
            "Columns",
            big=True,
            extra_items=lambda: [MenuItem(label="More Columns\u2026", on_click=self.app.open_columns_dialog)],
        )
        for count in (1, 2, 3):
            label = f"{count} column" if count == 1 else f"{count} columns"
            self.opt(columns_box, str(count), label)
        self.opt(columns_box, "custom", "Custom")
        watch(columns_box, on_columns)

        prev = self.begin_col(spacing=2)
        line_box = add_menu(
            "line",
            ICONS["numbering"],
            "Line Numbers",
            "Line Numbers",
            big=False,
        )
        self.opt(line_box, "off", "None")
        self.opt(line_box, "newPage", "Restart each page")
        self.opt(line_box, "continuous", "Continuous")
        self.opt(line_box, "newSection", "Restart each section")
        watch(line_box, on_line_numbers)

        self.small_btn(
            ICONS["sectionBreak"],
            "Column Break",
            "Column break (start the next column on the caret's line here)",
            lambda: app.runtime.dispatch(insert_column_break()),
        )
        self.end_col(prev)

        self._layout_combos = combos
        self.sync_layout_controls()

    def sync_layout_controls(self: Any) -> None:
        """Point every geometry control at the caret's section."""
        combos: dict[str, Any] | None = getattr(self, "_layout_combos", None)
        if not combos:
            return
        from solidwriting.ui.editor_panes import (
            PL_MARGINS,
            PL_MIRROR_MARGIN_PRESET,
            PL_SIZES,
        )

        geometry = page_setup_at(self.app.runtime.state())

        def near(a: float, b: float) -> bool:
            return abs(a - b) < 0.5

        # ``margins_preset_at``: a preset matches only when its whole margin box
        # fits AND its mirror polarity matches the document's (Mirrored needs
        # mirror margins on, every other one needs them off).
        mirror_on = self.app.runtime.state().doc.mirror_margins
        margins = geometry.margin_px
        margin_key = "custom"
        for name, preset in PL_MARGINS.items():
            if (name == PL_MIRROR_MARGIN_PRESET) != mirror_on:
                continue
            if all(
                near(getattr(margins, edge), getattr(preset, edge))
                for edge in ("top", "right", "bottom", "left")
            ):
                margin_key = name
                break

        landscape = geometry.page_width_px > geometry.page_height_px
        orientation_key = "landscape" if landscape else "portrait"

        size_key = "custom"
        for name, dims in PL_SIZES.items():
            width, height = dims
            if landscape:
                width, height = height, width
            if near(geometry.page_width_px, width) and near(geometry.page_height_px, height):
                size_key = name
                break

        columns = geometry.columns
        # ``columns is None`` IS the one-column default, not an unmatched preset.
        column_key = "1" if columns is None else str(int(columns.count))
        if column_key not in {"1", "2", "3"}:
            column_key = "custom"

        line_numbering = geometry.line_numbering
        if line_numbering is None:
            line_key = "off"
        else:
            line_key = line_numbering.restart or "continuous"

        self._layout_set_current(combos["margins"], margin_key)
        self._layout_set_current(combos["orientation"], orientation_key)
        self._layout_set_current(combos["size"], size_key)
        self._layout_set_current(combos["columns"], column_key)
        self._layout_set_current(combos["line"], line_key)

    def _build_layout_paragraph(self: Any, panel: QWidget) -> None:
        self.group(panel, "Paragraph")
        grid_host = QWidget(self.controls)
        grid = QGridLayout(grid_host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(2)

        def make_header(text: str) -> QLabel:
            lbl = QLabel(text, grid_host)
            lbl.setObjectName("rib-label")
            font = lbl.font()
            font.setPixelSize(10)
            font.setBold(True)
            lbl.setFont(font)
            return lbl

        def make_field_lbl(text: str) -> QLabel:
            lbl = QLabel(text, grid_host)
            font = lbl.font()
            font.setPixelSize(11)
            lbl.setFont(font)
            return lbl

        def make_spin(
            name: str,
            suffix: str,
            width: int,
            lo: float,
            hi: float,
            step: float,
            prop: str,
            to_px: Any,
        ) -> QDoubleSpinBox:
            spin = QDoubleSpinBox(grid_host)
            spin.setObjectName(name)
            spin.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
            spin.setRange(lo, hi)
            spin.setSingleStep(step)
            spin.setDecimals(2 if suffix == " cm" else 0)
            spin.setSuffix(suffix)
            spin.setFixedWidth(width)
            spin.setFixedHeight(22)
            spin.valueChanged.connect(
                lambda val, key=prop, conv=to_px: self.app.runtime.dispatch(
                    set_para_props({key: float(conv(val))})
                )
            )
            return spin

        spins: dict[str, QDoubleSpinBox] = {
            "indent_left_px": make_spin(
                "sw-layout-indent-left", " cm", 104, -5.0, 20.0, 0.25, "indent_left_px", cm_to_px
            ),
            "indent_right_px": make_spin(
                "sw-layout-indent-right", " cm", 104, -5.0, 20.0, 0.25, "indent_right_px", cm_to_px
            ),
            "space_before_px": make_spin(
                "sw-layout-space-before", " pt", 84, 0.0, 200.0, 2.0, "space_before_px", pt_to_px
            ),
            "space_after_px": make_spin(
                "sw-layout-space-after", " pt", 84, 0.0, 200.0, 2.0, "space_after_px", pt_to_px
            ),
        }
        grid.addWidget(make_header("Indent"), 0, 0, 1, 2)
        grid.addWidget(make_header("Spacing"), 0, 2, 1, 2)
        labels = (
            ("Left:", "indent_left_px", 1, 0),
            ("Right:", "indent_right_px", 2, 0),
            ("Before:", "space_before_px", 1, 2),
            ("After:", "space_after_px", 2, 2),
        )
        for text, key, r, c in labels:
            grid.addWidget(make_field_lbl(text), r, c)
            grid.addWidget(spins[key], r, c + 1)
        self.controls.layout().addWidget(grid_host)
        self._layout_para_spins = spins
        self.sync_layout_paragraph_controls()

    def sync_layout_paragraph_controls(self: Any) -> None:
        spins: dict[str, QDoubleSpinBox] | None = getattr(self, "_layout_para_spins", None)
        if not spins:
            return
        style = self.app.current_para_style()
        values = {
            "indent_left_px": px_to_cm(float(getattr(style, "indent_left_px", 0.0) or 0.0)),
            "indent_right_px": px_to_cm(float(getattr(style, "indent_right_px", 0.0) or 0.0)),
            "space_before_px": px_to_pt(float(getattr(style, "space_before_px", 0.0) or 0.0)),
            "space_after_px": px_to_pt(float(getattr(style, "space_after_px", 0.0) or 0.0)),
        }
        for key, spin in spins.items():
            if spin.hasFocus():
                continue
            target_val = round(values[key], spin.decimals())
            if abs(spin.value() - target_val) > 1e-3:
                spin.blockSignals(True)
                spin.setValue(target_val)
                spin.blockSignals(False)

    @staticmethod
    def _layout_set_current(box: Any, value: Any) -> None:
        index = box.findData(value)
        if index < 0 or index == box.currentIndex():
            return
        box.blockSignals(True)
        box.setCurrentIndex(index)
        box.blockSignals(False)


class TableTabMixin:
    """The Table tab: cell commands and the width menu."""
    if TYPE_CHECKING:
        # facade members (generated for mypy)
        # Declared here so the mixin type-checks on its own; the facade
        # supplies the real implementations (see ribbon_commands.py).
        def _dispatch(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def btn(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def group(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def group_rows(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def menu(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def open_pop(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def swatch(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def toggle(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def txt_btn(self, *args: Any, **kwargs: Any) -> Any:
            ...
        app: Any
    # ------------------------------------------------------------------
    # - Table Design contextual tab
    # ------------------------------------------------------------------

    def build_table_design_tab(self: Any, panel: QWidget) -> None:
        """Build the Table Design tab: style options, presets, shading & borders."""
        app = self.app

        def toggle_cond(field_name: str) -> None:
            def run(state: Any) -> Transaction | None:
                tbl = table_at_selection(state)
                if tbl is None:
                    return None
                cur_cond = tbl.cond_overrides or TableCondOverrides()
                cur_val = bool(getattr(cur_cond, field_name, False))
                next_cond = replace(cur_cond, **{field_name: not cur_val})
                return Transaction(
                    ops=[
                        SetTableStyleRefOp(
                            table_id=tbl.id,
                            style_id=tbl.style_id,
                            cond_overrides=next_cond,
                        )
                    ],
                    selection_after=state.selection,
                    origin="command",
                )

            self._dispatch(run)

        def cond_active(field_name: str) -> Any:
            def pred(_fmt: Any) -> bool:
                tbl = table_at_selection(app.runtime.state())
                if tbl is None or tbl.cond_overrides is None:
                    return False
                return bool(getattr(tbl.cond_overrides, field_name, False))

            return pred

        open_opts = self.group_rows(panel, "Table Style Options")
        open_opts()
        for field_name, label in (
            ("first_row", "Header Row"),
            ("last_row", "Total Row"),
            ("band_rows", "Banded Rows"),
        ):
            btn = self.txt_btn(
                label,
                f"Toggle {label.lower()} formatting",
                partial(toggle_cond, field_name),
                style="",
                caret=False,
            )
            self.toggle(btn, cond_active(field_name))
        open_opts()
        for field_name, label in (
            ("first_col", "First Column"),
            ("last_col", "Last Column"),
            ("band_cols", "Banded Columns"),
        ):
            btn = self.txt_btn(
                label,
                f"Toggle {label.lower()} formatting",
                partial(toggle_cond, field_name),
                style="",
                caret=False,
            )
            self.toggle(btn, cond_active(field_name))

        # --- Table Styles presets ---
        self.group(panel, "Table Styles")

        def _uniform_borders(color: str, width_px: float = 1.0) -> TableBorders:
            edge = CellBorder(color=color, width_px=width_px, style="single")
            return TableBorders(
                top=edge, right=edge, bottom=edge, left=edge, inside_h=edge, inside_v=edge
            )

        def apply_preset(borders: TableBorders | None, shading: str | None) -> None:
            self._dispatch(
                set_table_defaults_at_selection_cmd(
                    TablePropsPatch(default_borders=borders, default_shading=shading)
                )
            )

        def open_presets() -> None:
            self.open_pop(
                presets_btn,
                self.menu(
                    [
                        MenuItem(
                            label="Plain Grid",
                            on_click=lambda: apply_preset(_uniform_borders("#b8bec6", 1.0), None),
                        ),
                        MenuItem(
                            label="Light Shading",
                            on_click=lambda: apply_preset(_uniform_borders("#d0d5dd", 1.0), "#f7f9fc"),
                        ),
                        MenuItem(
                            label="Accent Grid",
                            on_click=lambda: apply_preset(_uniform_borders("#4a80c4", 1.0), "#edf4fc"),
                        ),
                        MenuItem(
                            label="Warm Grid",
                            on_click=lambda: apply_preset(_uniform_borders("#d4a373", 1.0), "#fdf6ee"),
                        ),
                        MenuItem(
                            label="Borderless",
                            on_click=lambda: apply_preset(None, None),
                        ),
                    ]
                ),
            )

        presets_btn = self.txt_btn(
            "Table Styles",
            "Apply a visual table border and shading preset",
            open_presets,
            style="",
            caret=True,
        )

        def open_manage_styles() -> None:
            tbl = table_at_selection(app.runtime.state())
            sel = ("table", tbl.style_id) if (tbl is not None and tbl.style_id) else None
            app.open_style_manager(sel)

        self.btn(
            ICONS["stylePencil"],
            "Manage table styles",
            open_manage_styles,
        )

        # --- Shading & Borders ---
        self.group(panel, "Shading & Borders")
        self.swatch(
            face=ICONS["shading"],
            initial="#eef4fb",
            title="Cell shading",
            apply=lambda color: self._dispatch(set_cells_shading_cmd(color)),
            clear_label="No shading",
            on_clear=lambda: self._dispatch(set_cells_shading_cmd(None)),
        )

        def apply_borders(spec: CellBorder | None, flags: BorderEdgeFlags) -> None:
            self._dispatch(set_cells_borders_cmd(spec, flags))

        default_edge = CellBorder(color="#323130", width_px=1.0, style="single")

        def open_borders_menu() -> None:
            self.open_pop(
                borders_btn,
                self.menu(
                    [
                        MenuItem(label="All Borders", on_click=lambda: apply_borders(default_edge, ALL_FLAGS)),
                        MenuItem(label="Outside Borders", on_click=lambda: apply_borders(default_edge, OUTSIDE_FLAGS)),
                        MenuItem(label="Inside Borders", on_click=lambda: apply_borders(default_edge, INSIDE_FLAGS)),
                        MenuItem(
                            label="Top Border",
                            on_click=lambda: apply_borders(
                                default_edge, BorderEdgeFlags(top=True)
                            ),
                        ),
                        MenuItem(
                            label="Bottom Border",
                            on_click=lambda: apply_borders(
                                default_edge, BorderEdgeFlags(bottom=True)
                            ),
                        ),
                        MenuItem(
                            label="Left Border",
                            on_click=lambda: apply_borders(
                                default_edge, BorderEdgeFlags(left=True)
                            ),
                        ),
                        MenuItem(
                            label="Right Border",
                            on_click=lambda: apply_borders(
                                default_edge, BorderEdgeFlags(right=True)
                            ),
                        ),
                        MenuItem(label="No Border", on_click=lambda: apply_borders(None, ALL_FLAGS)),
                    ]
                ),
            )

        borders_btn = self.txt_btn(
            "Borders",
            "Apply or clear cell borders",
            open_borders_menu,
            style="",
            caret=True,
        )

    # ------------------------------------------------------------------
    # - Table Layout contextual tab
    # ------------------------------------------------------------------

    def build_table_tab(self: Any, panel: QWidget) -> None:
        self.group(panel, "Table")

        def _select_table_part(scope: Literal["cell", "column", "row", "table"]) -> None:
            from solidwriting.editor.state import CellCoord, CellSelection

            state = self.app.runtime.state()
            tbl = table_at_selection(state)
            if tbl is None or not tbl.rows:
                return
            n_rows = len(tbl.rows)
            n_cols = max(1, max(len(r.cells) for r in tbl.rows))
            cur_r, cur_c = 0, 0
            if state.cell_selection is not None and state.cell_selection.table_id == tbl.id:
                cur_r = state.cell_selection.focus.row
                cur_c = state.cell_selection.focus.col
            elif state.selection is not None:
                from solidwriting.model.text import CellLocation, locate_paragraph

                loc = locate_paragraph(state.doc, state.selection.focus.block_id)
                if isinstance(loc, CellLocation):
                    cur_r, cur_c = loc.ri, loc.ci
            if scope == "cell":
                a, f = CellCoord(cur_r, cur_c), CellCoord(cur_r, cur_c)
            elif scope == "row":
                a, f = CellCoord(cur_r, 0), CellCoord(cur_r, n_cols - 1)
            elif scope == "column":
                a, f = CellCoord(0, cur_c), CellCoord(n_rows - 1, cur_c)
            else:
                a, f = CellCoord(0, 0), CellCoord(n_rows - 1, n_cols - 1)
            self.app.runtime.cell_selection = CellSelection(table_id=tbl.id, anchor=a, focus=f)
            self.app.runtime.selection = None
            self.app._seam_refresh_selection_visuals(self.app.runtime.state())
            self.app._seam_notify_change()

        def open_select_menu() -> None:
            self.open_pop(
                select_btn,
                self.menu(
                    [
                        MenuItem(label="Select Cell", on_click=lambda: _select_table_part("cell")),
                        MenuItem(label="Select Column", on_click=lambda: _select_table_part("column")),
                        MenuItem(label="Select Row", on_click=lambda: _select_table_part("row")),
                        MenuItem(label="Select Table", on_click=lambda: _select_table_part("table")),
                    ]
                ),
            )

        select_btn = self.txt_btn(
            "Select",
            "Select current cell, column, row, or entire table",
            open_select_menu,
            style="",
            caret=True,
        )
        grid_btn = self.btn(
            ICONS["grid"],
            "View Table Gridlines",
            lambda: self.app.view.layer.set_show_grid(not self.app.view.layer.get_show_grid()),
        )
        self.toggle(grid_btn, lambda _f: bool(self.app.view.layer.get_show_grid()))

        self.group(panel, "Rows & Columns")
        self.btn(
            ICONS["rowAbove"],
            "Insert row above",
            lambda: self._dispatch(insert_table_row_cmd("above")),
        )
        self.btn(
            ICONS["rowBelow"],
            "Insert row below",
            lambda: self._dispatch(insert_table_row_cmd("below")),
        )
        self.btn(
            ICONS["colLeft"],
            "Insert column left",
            lambda: self._dispatch(insert_table_column_cmd("left")),
        )
        self.btn(
            ICONS["colRight"],
            "Insert column right",
            lambda: self._dispatch(insert_table_column_cmd("right")),
        )
        self.btn(
            ICONS["deleteRow"], "Delete row", lambda: self._dispatch(delete_table_row_cmd())
        )
        self.btn(
            ICONS["deleteCol"],
            "Delete column",
            lambda: self._dispatch(delete_table_column_cmd()),
        )
        self.btn(
            ICONS["deleteTable"], "Delete table", lambda: self._dispatch(delete_table_cmd())
        )
        self.txt_btn(
            "Del Cells",
            "Delete selected cells and shift remaining cells left",
            lambda: self._dispatch(delete_cells_cmd()),
            style="",
            caret=False,
        )
        self.group(panel, "Merge")
        self.btn(
            ICONS["mergeCells"],
            "Merge cells (select across cells in one row)",
            lambda: self._dispatch(merge_cells_cmd()),
        )
        self.btn(
            ICONS["unmergeCells"], "Unmerge cell", lambda: self._dispatch(unmerge_cell_cmd())
        )

        def open_split() -> None:

            def submit(cols: int, rows: int) -> None:
                self._dispatch(split_cells_cmd(cols=cols, rows=rows))

            show_table_split_dialog(
                TableSplitDialogOptions(
                    title="Split Cells",
                    on_submit=submit,
                    theme=self.app.theme_name,
                )
            )

        self.btn(
            ICONS["splitCells"],
            "Split Cells",
            open_split,
        )

        def _split_table_here() -> None:
            from solidwriting.editor.commands import split_table_at_row

            self._dispatch(split_table_at_row())

        self.btn(
            ICONS["splitTable"],
            "Split Table at current row",
            _split_table_here,
        )
        self.group(panel, "Size")

        def open_autofit() -> None:
            self.open_pop(autofit_btn, self.menu(self._autofit_items()))

        autofit_btn = self.txt_btn(
            "AutoFit",
            "AutoFit columns to contents or window, or use fixed widths",
            open_autofit,
            style="",
            caret=True,
        )
        self.btn(
            ICONS["distributeRows"],
            "Distribute rows evenly",
            lambda: self._dispatch(distribute_rows_cmd()),
        )
        self.btn(
            ICONS["distributeCols"],
            "Distribute columns evenly",
            lambda: self._dispatch(distribute_columns_cmd()),
        )

        def open_row_height() -> None:
            self.open_pop(
                row_h_btn,
                self.menu(
                    [
                        MenuItem(
                            label="Auto height",
                            on_click=lambda: self._dispatch(set_row_height_at_selection_cmd(None)),
                        ),
                        MenuItem(
                            label="Compact (24 px)",
                            on_click=lambda: self._dispatch(
                                set_row_height_at_selection_cmd(RowHeight(rule="atLeast", value=24.0))
                            ),
                        ),
                        MenuItem(
                            label="Normal (36 px)",
                            on_click=lambda: self._dispatch(
                                set_row_height_at_selection_cmd(RowHeight(rule="atLeast", value=36.0))
                            ),
                        ),
                        MenuItem(
                            label="Tall (54 px)",
                            on_click=lambda: self._dispatch(
                                set_row_height_at_selection_cmd(RowHeight(rule="atLeast", value=54.0))
                            ),
                        ),
                        MenuItem(
                            label="Extra Tall (72 px)",
                            on_click=lambda: self._dispatch(
                                set_row_height_at_selection_cmd(RowHeight(rule="atLeast", value=72.0))
                            ),
                        ),
                    ]
                ),
            )

        row_h_btn = self.txt_btn(
            "Row Height",
            "Set minimum height for selected table rows",
            open_row_height,
            style="",
            caret=True,
        )

        self.group(panel, "Alignment")

        def apply_cell_align(
            v_align: Literal["top", "center", "bottom"],
            h_align: Literal["left", "center", "right"],
        ) -> None:
            self._dispatch(set_cell_v_align_cmd(v_align))
            self._dispatch(set_alignment(h_align))

        def open_cell_align() -> None:
            from PySide6.QtCore import Qt
            from PySide6.QtWidgets import QGridLayout, QPushButton, QWidget

            from solidwriting.ui.ui_tokens import tokens_for

            tok = tokens_for(self.app.theme_name)
            grid_host = QWidget()
            grid_host.setObjectName("sw-table-align-grid")
            glay = QGridLayout(grid_host)
            glay.setContentsMargins(6, 6, 6, 6)
            glay.setSpacing(4)
            cell_qss = (
                f"QPushButton {{ background: {tok.surface_subtle}; color: {tok.ink_primary}; "
                f"border: 1px solid {tok.border_subtle}; border-radius: 4px; "
                "font-size: 11px; padding: 2px; }"
                f"QPushButton:hover {{ background: {tok.accent_subtle}; "
                f"border-color: {tok.accent_fill}; }}"
            )
            positions: tuple[
                tuple[
                    int,
                    int,
                    Literal["top", "center", "bottom"],
                    Literal["left", "center", "right"],
                    str,
                    str,
                ],
                ...,
            ] = (
                (0, 0, "top", "left", "↖", "Align Top Left"),
                (0, 1, "top", "center", "↑", "Align Top Center"),
                (0, 2, "top", "right", "↗", "Align Top Right"),
                (1, 0, "center", "left", "←", "Align Center Left"),
                (1, 1, "center", "center", "•", "Align Center"),
                (1, 2, "center", "right", "→", "Align Center Right"),
                (2, 0, "bottom", "left", "↙", "Align Bottom Left"),
                (2, 1, "bottom", "center", "↓", "Align Bottom Center"),
                (2, 2, "bottom", "right", "↘", "Align Bottom Right"),
            )
            for r_i, c_i, v_a, h_a, glyph, tip in positions:
                tile = QPushButton(glyph, grid_host)
                tile.setObjectName(f"sw-cell-align-{v_a}-{h_a}")
                tile.setFixedSize(36, 36)
                tile.setCursor(Qt.CursorShape.PointingHandCursor)
                tile.setToolTip(tip)
                tile.setAccessibleName(tip)
                tile.setStyleSheet(cell_qss)

                def _pick(_checked: bool = False, va: Any = v_a, ha: Any = h_a) -> None:
                    apply_cell_align(va, ha)
                    close_fn = getattr(self, "close_pop", None)
                    if callable(close_fn):
                        close_fn()

                tile.clicked.connect(_pick)
                glay.addWidget(tile, r_i, c_i)
            self.open_pop(align_btn, grid_host)

        align_btn = self.txt_btn(
            "Cell Align",
            "Align cell content vertically and horizontally (9 positions)",
            open_cell_align,
            style="",
            caret=True,
        )

        def open_text_dir() -> None:
            self.open_pop(
                dir_btn,
                self.menu(
                    [
                        MenuItem(
                            label="Horizontal (Left to Right)",
                            on_click=lambda: self._dispatch(set_cell_text_direction_cmd("lrTb")),
                        ),
                        MenuItem(
                            label="Rotate 90\u00b0 (Top to Bottom)",
                            on_click=lambda: self._dispatch(set_cell_text_direction_cmd("tbRl")),
                        ),
                        MenuItem(
                            label="Rotate 270\u00b0 (Bottom to Top)",
                            on_click=lambda: self._dispatch(set_cell_text_direction_cmd("btLr")),
                        ),
                    ]
                ),
            )

        dir_btn = self.txt_btn(
            "Text Dir",
            "Change cell text orientation",
            open_text_dir,
            style="",
            caret=True,
        )

        self.group(panel, "Data")

        def toggle_repeat_header() -> None:
            rr = selected_row_range(self.app.runtime.state())
            row = (
                rr.table.rows[rr.r0]
                if rr is not None and 0 <= rr.r0 < len(rr.table.rows)
                else None
            )
            row_props = row.props if row is not None else None
            cur = bool(row_props is not None and row_props.repeat_header)
            self._dispatch(set_row_props_cmd({"repeat_header": not cur}))

        self.btn(
            ICONS["repeatHeader"],
            "Repeat header rows across page breaks",
            toggle_repeat_header,
        )

        def open_sort() -> None:
            found = table_at_selection(self.app.runtime.state())
            if found is None:
                return
            table = found
            props = table.rows[0].props if table.rows else None
            repeat_header = bool(props is not None and props.repeat_header)
            column_count = max(1, len(table.rows[0].cells) if table.rows else 1)

            def submit(column: int, descending: bool, header: bool) -> None:
                self._dispatch(
                    sort_table_cmd(column=column, descending=descending, header=header)
                )

            show_table_sort_dialog(
                TableSortDialogOptions(
                    title="Sort",
                    column_count=column_count,
                    on_submit=submit,
                    header=repeat_header,
                    theme=self.app.theme_name,
                )
            )

        self.txt_btn(
            "Sort",
            "Sort the table's rows by a column ",
            open_sort,
            style="",
            caret=False,
        )

        def open_formula() -> None:
            found = table_at_selection(self.app.runtime.state())
            if found is None:
                return

            def submit(formula: str) -> None:
                self._dispatch(formula_table_cmd(formula))

            show_table_formula_dialog(
                TableFormulaDialogOptions(
                    title="Formula",
                    formula=suggested_formula(self.app.runtime.state()),
                    on_submit=submit,
                    theme=self.app.theme_name,
                )
            )

        self.txt_btn(
            "Formula",
            "Insert a formula into the table",
            open_formula,
            style="",
            caret=False,
        )
        def open_properties() -> None:
            from solidwriting.ui.format_context_menu import _table_properties_click

            found = table_at_selection(self.app.runtime.state())
            if found is None:
                return
            _table_properties_click(self.app, found)()

        self.txt_btn(
            "Properties",
            "Open Table Properties",
            open_properties,
            style="",
            caret=False,
        )

    def _autofit_items(self: Any) -> list[MenuItem]:
        state = self.app.runtime.state()
        table = table_at_selection(state)
        current = (getattr(table, "width_mode", None) or "fixed") if table else "fixed"
        preferred = getattr(table, "preferred_width", None) if table else None
        align = (getattr(table, "align", None) or "left") if table else "left"

        def width_mode_cmd(mode: str) -> Any:
            return set_table_width_mode_at_selection_cmd(
                cast(Literal["fixed", "autofitContents", "autofitWindow"], mode)
            )

        def pct_width_cmd(value: int | None) -> Any:
            return set_table_preferred_width_at_selection_cmd(
                None if value is None else TablePreferredWidth("pct", float(value))
            )

        def table_align_cmd(a: str) -> Any:
            return set_table_align_at_selection_cmd(cast(Any, a))

        def fit(text: str, mode: str) -> MenuItem:
            ticked = current == mode
            return MenuItem(
                label=f"{text}  \u2713" if ticked else text,
                on_click=self._menu_dispatch(partial(width_mode_cmd, mode)),
            )

        def width_item(text: str, value: int | None) -> MenuItem:
            if value is None:
                ticked = preferred is None
            else:
                ticked = (
                    preferred is not None
                    and getattr(preferred, "type", None) == "pct"
                    and round(float(getattr(preferred, "value", 0))) == value
                )
            return MenuItem(
                label=f"{text}  \u2713" if ticked else text,
                on_click=self._menu_dispatch(partial(pct_width_cmd, value)),
            )

        def align_item(text: str, a: str) -> MenuItem:
            return MenuItem(
                label=f"{text}  \u2713" if align == a else text,
                on_click=self._menu_dispatch(partial(table_align_cmd, a)),
            )

        return [
            fit("AutoFit to Contents", "autofitContents"),
            fit("AutoFit to Window", "autofitWindow"),
            fit("Fixed Column Width", "fixed"),
            width_item("Width: 25%", 25),
            width_item("Width: 50%", 50),
            width_item("Width: 75%", 75),
            width_item("Width: Full page", None),
            align_item("Align Left", "left"),
            align_item("Align Center", "center"),
            align_item("Align Right", "right"),
        ]


class ViewTabMixin:
    """The View tab: rulers, grid and navigation toggles."""
    if TYPE_CHECKING:
        # facade members (generated for mypy)
        # Declared here so the mixin type-checks on its own; the facade
        # supplies the real implementations (see ribbon_commands.py).
        app: Any
        marks_buttons: Any

        def _on_grid_spacing(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def _note_unavailable(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def _toggle_marks(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def begin_col(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def big_btn(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def btn(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def check_box(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def end_col(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def group(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def marks_toggle_btn(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def opt(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def select(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def set_theme_row_pref(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def small_btn(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def txt_btn(self, *args: Any, **kwargs: Any) -> Any:
            ...
    # ------------------------------------------------------------------
    # - the View tab
    # ------------------------------------------------------------------

    def build_view_tab(self: Any, panel: QWidget) -> None:
        app = self.app
        layer = app.view.layer

        self.group(panel, "Views")
        self.big_btn(ICONS["outline"], "Read\nMode", "Read Mode", app.toggle_read_mode)

        ctl: Any = self

        def to_print_layout() -> None:
            if getattr(app, "_read_mode_active", False):
                app.toggle_read_mode(False)
            if getattr(app, "_focus_view", False):
                app.toggle_focus_view()
            overlay = getattr(app, "_markdown_overlay", None)
            if overlay is not None and not overlay.isHidden():
                app.toggle_markdown_source(False)
            ctl.sync_view_toggles()
            app.focus_editor()

        print_btn = self.big_btn(
            ICONS["pageSetup"],
            "Print\nLayout",
            "Return to standard Print Layout editing view",
            to_print_layout,
        )
        self._view_print_layout_btn = print_btn

        prev = self.begin_col(spacing=1)

        def on_focus_view() -> None:
            app.toggle_focus_view()
            ctl.sync_view_toggles()

        focus_btn = self.small_btn(
            ICONS["focusView"],
            "Focus View",
            "Toggle distraction-free reading and focus mode",
            on_focus_view,
        )
        self._view_focus_btn = focus_btn
        ctl.sync_view_toggles()
        self.small_btn(
            ICONS["devtools"],
            "Markdown Source",
            "Markdown Source",
            app.toggle_markdown_source,
        )
        self.end_col(prev)

        self.group(panel, "Show")
        prev = self.begin_col(spacing=1)

        def on_ruler(want: bool) -> None:
            if want != app.show_h_ruler:
                app.toggle_ruler()
            _class_with(ruler_btn, "active", app.show_h_ruler)

        ruler_btn = self.check_box("Ruler", "Horizontal ruler", app.show_h_ruler, on_ruler)
        _class_with(ruler_btn, "active", app.show_h_ruler)

        def on_vruler(want: bool) -> None:
            if want != app.show_v_ruler:
                app.toggle_vruler()
            _class_with(vruler_btn, "active", app.show_v_ruler)

        vruler_btn = self.check_box(
            "Vertical Ruler", "Vertical ruler", app.show_v_ruler, on_vruler
        )
        _class_with(vruler_btn, "active", app.show_v_ruler)
        self.end_col(prev)

        prev = self.begin_col(spacing=1)

        def on_grid(want: bool) -> None:
            if want != layer.get_show_grid():
                app.toggle_grid()
            _class_with(grid_btn, "active", layer.get_show_grid())

        grid_btn = self.check_box(
            "Gridlines", "Show alignment grid", layer.get_show_grid(), on_grid
        )
        _class_with(grid_btn, "active", layer.get_show_grid())

        def on_snap(want: bool) -> None:
            if want != layer.get_snap_to_grid():
                app.toggle_snap()
            _class_with(snap_btn, "active", layer.get_snap_to_grid())

        snap_btn = self.check_box(
            "Snap to Grid", "Snap objects to grid", layer.get_snap_to_grid(), on_snap
        )
        _class_with(snap_btn, "active", layer.get_snap_to_grid())
        self.end_col(prev)

        prev = self.begin_col(spacing=1)
        nav_cb = self.check_box(
            "Navigation",
            "Navigator (headings, pages, objects, bookmarks)",
            not app.outline.isHidden(),
            lambda want: app.set_outline_open(want),
        )
        self._view_nav_btn = nav_cb

        def on_marks(want: bool) -> None:
            if want != layer.get_show_formatting_marks():
                self._toggle_marks()

        marks_cb = self.check_box(
            "Formatting Marks",
            "Show/hide formatting marks (spaces, tabs, paragraph ends, line breaks)",
            layer.get_show_formatting_marks(),
            on_marks,
        )
        _class_with(marks_cb, "active", layer.get_show_formatting_marks())
        self.marks_buttons.append(marks_cb)
        self.end_col(prev)

        self._view_ruler_btn = ruler_btn
        self._view_vruler_btn = vruler_btn
        self._view_grid_btn = grid_btn
        self._view_snap_btn = snap_btn

        prev = self.begin_col(spacing=3)
        self.small_btn(ICONS["bookmark"], "Bookmarks", "Bookmarks", app.toggle_bookmarks)
        spacing_sel = self.select("Grid spacing", 104)
        for px, label in GRID_SPACINGS:
            self.opt(spacing_sel, text_value(px), label)
        spacing_sel.setCurrentIndex(spacing_sel.findData(text_value(layer.get_grid_spacing())))
        spacing_sel.currentIndexChanged.connect(
            lambda index, combo=spacing_sel: self._on_grid_spacing(combo.itemData(index))
        )
        if ONLINE:
            self.small_btn(
                ICONS["activity"],
                "Activity",
                "Activity: who created/edited this document and when",
                lambda: self._note_unavailable("online", "activity panel"),
            )
        self.end_col(prev)

        self.group(panel, "Dark Mode")

        def toggle_app_theme() -> None:
            from solidwriting.ui.native_theme import is_dark_theme

            next_theme = "light" if is_dark_theme(app.theme_name) else "dark"
            self.set_theme_row_pref(next_theme)
            _class_with(theme_btn, "active", is_dark_theme(next_theme))

        theme_btn = self.big_btn(
            ICONS["settings"],
            "Switch\nModes",
            "Switch interface between Light and Dark themes",
            toggle_app_theme,
        )
        theme_btn.setObjectName("sw-view-theme-toggle")
        from solidwriting.ui.native_theme import is_dark_theme

        _class_with(theme_btn, "active", is_dark_theme(app.theme_name))

        def toggle_dark_page() -> None:
            is_dark_page = app.setting_value("sw-dark-paper", "off") == "on"
            next_val = "off" if is_dark_page else "on"
            app.set_editor_setting("sw-dark-paper", next_val)
            _class_with(dark_page_btn, "active", next_val == "on")

        dark_page_btn = self.big_btn(
            ICONS["pageBreak"],
            "Dark\nPage",
            "Invert document page to dark paper on screen",
            toggle_dark_page,
        )
        dark_page_btn.setObjectName("sw-view-dark-page")
        _class_with(dark_page_btn, "active", app.setting_value("sw-dark-paper", "off") == "on")
        self._view_dark_page_btn = dark_page_btn


class DeveloperTabMixin:
    """The Developer tab: content-control commands."""

    def build_developer_tab(self: Any, panel: QWidget) -> None:
        """Working Developer tab: Document Tree Inspector & Python Builder export."""
        self.group(panel, "Inspect")
        self.big_btn(
            ICONS["devtools"],
            "Document\nTree",
            "Open the Document-tree inspector: browse the parsed model, "
            "highlight nodes on the page, and inspect generated builder code",
            lambda: self.app.open_document_tree_inspector(),
        )
        self.big_btn(
            ICONS["save"],
            "Export\nBuilder",
            "Generate and export Python builder code that reconstructs this document",
            lambda: self.app.export_document_builder_code(),
        )
