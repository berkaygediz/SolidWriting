# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Both themes of the content-control inspector, painted from the palette.

The inspector once wore a stylesheet whose sheet shipped no dark half, so over
dark chrome the dialog rendered a white box. native theming inactive the sheet: the
dialog builds its colours from :func:`solidwriting.ui.native_theme.build_palette`
and these tests pin the exact hexes the two themes paint, with no stylesheet
anywhere.

Harness: session ``qapp`` (tests/conftest.py), the shared ``build`` fixture."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from e2e_helpers import CHAR, PARA, SECTION, place_caret, press_caret
from e2e_helpers import build as build
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QWidget

from solidwriting.model.document import Document, Paragraph, Run
from solidwriting.model.sdt import SdtProps

PROPS_ID = "insert.controls.content-control-properties-content"


def _hex(widget: QWidget, role: QPalette.ColorRole) -> str:
    """One palette role of ``widget`` as ``#rrggbb`` (the active group)."""
    return widget.palette().color(QPalette.ColorGroup.Active, role).name()


def _control_doc() -> Document:
    """A check-box control with text, so the inspector has something to show."""
    tagged = replace(CHAR, sdt_path=("cb",))
    return Document(
        section=SECTION,
        blocks=(
            Paragraph(
                id="p0",
                revision=0,
                runs=(
                    Run(text="tick ", style=CHAR),
                    Run(text="\N{BALLOT BOX}", style=tagged),
                    Run(text=" done", style=CHAR),
                ),
                style=PARA,
            ),
        ),
        sdts={"cb": SdtProps(type="checkbox", checked=False, alias="Tick me")},
    )


def _open_inspector(editor: Any) -> Any:
    """The real user path: Insert ▸ Controls ▸ Properties at a caret inside a
    control. Returns the inspector handle."""
    editor.ribbon.button("insert").click()
    controller = editor._ribbon_ctl
    press_caret(editor)
    place_caret(editor, "p0", 6)  # inside the check box (offsets 5-6)
    controller.sync_toolbar()
    assert controller.items_by_id[PROPS_ID].widget.isEnabled()
    controller.items_by_id[PROPS_ID].run()
    handle = controller._sdt_inspector
    assert handle is not None, "the Properties button opened no inspector"
    return handle


# ===========================================================================
# the mounted dialog, themed end-to-end
# ===========================================================================


def test_a_dark_mount_paints_the_content_control_dialog_dark(build: Any) -> None:
    """A dark window opens the inspector through the ribbon and gets the dark
    half of the inactive sheet - the ``#26282c`` modal ground the source never
    ships - painted from the palette instead of a sheet."""
    editor = build(doc=_control_doc(), theme_name="dark")
    handle = _open_inspector(editor)

    dialog = handle.shell.dialog
    assert dialog.styleSheet() == "", "a dark mount must wear no sheet"
    assert _hex(dialog, QPalette.ColorRole.Window) == "#1e1f22"
    # The badge's dark twin rides the palette too (``#1e3a5f``/``#a8c7fa``).
    assert _hex(handle.badge, QPalette.ColorRole.Window) == "#2e436e"
    assert _hex(handle.badge, QPalette.ColorRole.WindowText) == "#a9c7ff"

    handle.close()


def test_a_light_mount_keeps_the_expected_light_content_control_dialog(build: Any) -> None:
    """The light half kept its colours, so a light window paints the white
    modal ground and the light badge - from the palette, with no sheet."""
    editor = build(doc=_control_doc())
    handle = _open_inspector(editor)

    dialog = handle.shell.dialog
    assert dialog.styleSheet() == "", "the light mount must wear no sheet"
    assert _hex(dialog, QPalette.ColorRole.Window) == "#f7f7f5"
    assert _hex(handle.badge, QPalette.ColorRole.Window) == "#e8f0fe"
    assert _hex(handle.badge, QPalette.ColorRole.WindowText) == "#1e3a8a"

    handle.close()
