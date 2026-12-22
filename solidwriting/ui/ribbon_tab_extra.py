# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Draw and Help ribbon tab mixins."""

from __future__ import annotations

from functools import partial
from typing import Any

from PySide6.QtWidgets import QWidget

from solidwriting.editor.commands import set_shape_props
from solidwriting.model.document import ShapeStrokeSolid
from solidwriting.model.ops import ShapePropsPatch
from solidwriting.ui.icons import ICONS
from solidwriting.ui.ribbon_widgets import SHAPE_STROKE_WIDTHS, MenuItem

__all__ = [
    "DrawTabMixin",
    "HelpTabMixin",
]


class DrawTabMixin:
    """The Draw tab: selection, pen, highlighter, eraser, shapes, and canvas."""

    def build_draw_tab(self: Any, panel: QWidget) -> None:
        app = self.app
        self.group(panel, "Drawing Tools")
        def select_tool() -> None:
            if getattr(app, "_selected_object", None) is not None:
                app.select_object(None)
            if app.runtime.selection is None:
                app._ensure_paragraph_selection()
            app.focus_editor()

        def insert_pen_stroke() -> None:
            self._insert_shape("line", "Line")
            shape_id = self._selected_obj_id()
            shape = self.selected_shape()
            if shape_id is not None and shape is not None:
                dash = getattr(shape.stroke, "dash", None)
                self._dispatch(
                    set_shape_props(
                        shape_id,
                        ShapePropsPatch(
                            stroke=ShapeStrokeSolid(
                                color=self._draw_color,
                                width_pt=self._draw_width_pt,
                                dash=dash,
                            )
                        ),
                    )
                )

        def apply_highlighter() -> None:
            app.set_char_style({"highlight_color": "#fff59d"})
            app.flash_status("Highlighter applied")
            self.focus_editor()

        self.big_btn(
            ICONS["select"],
            "Select",
            "Select text or clear drawing selection",
            select_tool,
        )
        self.big_btn(
            ICONS["clearFormat"],
            "Eraser",
            "Remove highlight or delete the selected drawing object",
            self._draw_eraser_action,
        )
        self.big_btn(
            ICONS["stylePencil"],
            "Pen",
            "Insert a drawing line stroke",
            insert_pen_stroke,
        )
        self.big_btn(
            ICONS["highlight"],
            "Highlighter",
            "Apply yellow highlight to the selected text",
            apply_highlighter,
        )
        add_shape_btn: Any = None
        add_shape_btn = self.big_btn(
            ICONS["shapes"],
            "Add\nShape",
            "Insert a shape",
            lambda: self.shapes_popover(add_shape_btn),
            caret=True,
        )
        prev = self.begin_col(spacing=2)

        def apply_stroke_color(hex_c: str) -> None:
            self._draw_color = hex_c
            shape_id = self._selected_obj_id()
            shape = self.selected_shape()
            if shape_id is not None and shape is not None:
                prev_stroke = shape.stroke
                width = float(getattr(prev_stroke, "width_pt", self._draw_width_pt) or 1.5)
                dash = getattr(prev_stroke, "dash", None)
                self._dispatch(
                    set_shape_props(
                        shape_id,
                        ShapePropsPatch(
                            stroke=ShapeStrokeSolid(color=hex_c, width_pt=width, dash=dash)
                        ),
                    )
                )
            else:
                app.set_char_style({"highlight_color": hex_c})
            app.flash_status(f"Draw colour: {hex_c}")
            self.focus_editor()

        def apply_stroke_width(pt: float) -> None:
            self._draw_width_pt = pt
            shape_id = self._selected_obj_id()
            shape = self.selected_shape()
            if shape_id is None or shape is None:
                return
            prev_stroke = shape.stroke
            color = str(getattr(prev_stroke, "color", None) or self._draw_color)
            dash = getattr(prev_stroke, "dash", None)
            self._dispatch(
                set_shape_props(
                    shape_id,
                    ShapePropsPatch(stroke=ShapeStrokeSolid(color=color, width_pt=pt, dash=dash)),
                )
            )
            app.flash_status(f"Stroke thickness: {pt} pt")
            self.focus_editor()

        self.menu_btn(
            ICONS["shading"],
            "Color",
            "Change selected shape stroke or text highlight colour",
            lambda: [
                MenuItem(label="Black", on_click=lambda: apply_stroke_color("#111827")),
                MenuItem(label="Blue", on_click=lambda: apply_stroke_color("#2b579a")),
                MenuItem(label="Red", on_click=lambda: apply_stroke_color("#c00000")),
                MenuItem(label="Gold", on_click=lambda: apply_stroke_color("#fff59d")),
                MenuItem(
                    label="More Colours\u2026",
                    on_click=lambda: self.pick_color("#2b579a", apply_stroke_color),
                ),
            ],
            big=False,
        )
        thick_btn = self.menu_btn(
            ICONS["lineSpacing"],
            "Thickness",
            "Change selected shape stroke width (pt)",
            lambda: [
                MenuItem(label=f"{w} pt", on_click=partial(apply_stroke_width, float(w)))
                for w in SHAPE_STROKE_WIDTHS
            ],
            big=False,
        )
        self.enable(thick_btn, lambda f: f.shape_selected, "select a shape first")
        self.end_col(prev)

        self.group(panel, "Canvas")
        self.big_btn(
            ICONS["group"],
            "Drawing\nCanvas",
            "Fit selected shapes inside a drawing canvas or insert a shape",
            self._draw_canvas_action,
        )
        prev = self.begin_col()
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
        prev = self.begin_col()
        grp_btn = self.small_btn(
            ICONS["group"],
            "Group Shapes",
            "Group selected drawing shapes",
            self._group_selected_shapes,
        )
        self.end_col(prev)
        self.enable(
            bring_btn,
            lambda f: f.shape_selected or f.image_selected or f.group_selected,
            "select a drawing object first",
        )
        self.enable(
            send_btn,
            lambda f: f.shape_selected or f.image_selected or f.group_selected,
            "select a drawing object first",
        )
        self.enable(
            grp_btn,
            lambda f: f.multiple_shapes_selected,
            "select two or more shapes to group",
        )

    def _draw_eraser_action(self: Any) -> None:
        selected = getattr(self.app, "_selected_object", None)
        if selected is not None:
            self.app.delete_selected_object()
            return
        self.app.set_char_style({"highlight_color": None})
        self.focus_editor()

    def _draw_canvas_action(self: Any) -> None:
        selected = self.app.all_selected_object_ids()
        if selected:
            self.app.fit_drawing_canvas()
            return
        self._insert_shape("rect", "Rectangle")


class HelpTabMixin:
    """The Help tab: user guide, shortcuts, commands, diagnostics, and about."""

    def build_help_tab(self: Any, panel: QWidget) -> None:
        app = self.app
        self.group(panel, "Help & Tools")
        self.big_btn(
            ICONS["toc"],
            "User\nGuide",
            "Read the SolidWriting user guide",
            lambda: app.open_about_guide_dialog(initial_tab="guide"),
        )
        self.big_btn(
            ICONS["wordCount"],
            "Shortcuts",
            "View keyboard shortcuts (Ctrl+/)",
            app.open_shortcuts_cheatsheet,
        )
        self.big_btn(
            ICONS["devtools"],
            "Commands",
            "Open the Command Palette (Ctrl+K)",
            self._open_palette,
        )
        self.big_btn(
            ICONS["outline"],
            "About",
            "About SolidWriting and version details",
            lambda: app.open_about_guide_dialog(initial_tab="about"),
        )
        self.big_btn(
            ICONS["devtools"],
            "Export\nDiagnostics",
            "Preview and save redacted local diagnostics",
            app.export_diagnostics,
        )
