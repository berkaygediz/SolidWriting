# solidwriting.ui

The Qt shell: the application window, the ribbon, panes, dialogs, and the canvas that
paints the document. This is the only package that imports PySide6 for real work.

Key modules from the directory listing (78 files), by area:

- Canvas, the heart: `scene.py` (`PaintView`), `paint_layer.py`, `renderer.py`
  (`paint_page()`), `qt_canvas.py` (`QPainterPaintSurface`, `qt_measure_context()`),
  `record_ctx.py`, `decorations.py`.
- Shell: `main_window.py` (`mount_editor()`), `editor_panes.py`, `ribbon.py`,
  `ribbon_commands.py`, `context_menu.py`, `format_context_menu.py`.
- Support: `native_theme.py`, `icons.py`, `theme.py`, `config.py`, `image_registry.py`,
  `search_engine.py`, `current_format.py`.
- Dialogs and tools: `dialog_shell.py`, `settings_window.py`, `paragraph_dialog.py`,
  `font_dialog.py`, `style_manager.py`, `symbol_picker.py`, `equation_editor.py`,
  `sdt_inspector.py`.

Entry points: `mount_editor()`, `PaintView`, `paint_page()`,
`qt_measure_context()`, `resolve_image()` in `image_registry.py`.

Invariant: Qt lives here and nowhere else, and the canvas is the heart. The painting
pipeline (`scene.py`, `paint_layer.py`, `renderer.py`, `qt_canvas.py`) is not
restructured without explicit approval.
