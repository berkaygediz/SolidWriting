# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Desktop word processor entry point for SolidWriting."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

# After the sys.path bootstrap (E402): the loader's return annotation.
from solidwriting.model.document import Document  # noqa: E402

if TYPE_CHECKING:  # noqa: E402 - after the bootstrap, annotation-only import
    from PySide6.QtGui import QIcon

    from solidwriting.ui.main_window import ViewOptions
    from solidwriting.ui.native_theme import ThemeName


def _preferred_theme_name(saved_theme: str | None, cli_theme: str | None) -> ThemeName:
    """Resolve the startup palette: explicit CLI pick, saved palette, then OS system theme."""
    from solidwriting.ui.native_theme import resolve_theme_name

    return resolve_theme_name(cli_theme or saved_theme or "system")


def _load_document(path: Path) -> tuple[Document, dict[str, bytes]]:
    """Read a document and its media, reporting import warnings to stderr."""
    from solidwriting.formats.document_input import load_document_bytes

    result = load_document_bytes(path.read_bytes(), path.name)
    for warning in result.warnings:
        print(f"[import:{warning.code}] {warning.message}", file=sys.stderr)
    return result.doc, {medium.src: medium.bytes for medium in result.media}


_SAVE_FORMATS_BY_SUFFIX = {
    ".docx": "docx",
    ".docm": "docm",
    ".odt": "odt",
    ".ott": "ott",
}


def _attach_initial_document(editor: Any, path: Path) -> None:
    """Point the mounted editor at the document supplied on the command line."""
    from solidwriting.ui.start_screen import record_recent_document

    editor.set_doc_title(path.name)
    save_format = _SAVE_FORMATS_BY_SUFFIX.get(path.suffix.lower())
    if save_format is None:
        editor._save_path = None
        editor._save_format = None
    else:
        editor._save_path = path
        editor._save_format = save_format
    record_recent_document(path)


def _register_imported_media(media: dict[str, bytes]) -> None:
    """Register collected DOCX media in the shell registry (solidwriting.ui.image_registry).

    ``PaintView`` wires :func:`solidwriting.ui.image_registry.resolve_image` into the paint
    layer as its ``image_resolver`` at construction, so binding the bytes is
    all that is needed: the ``sw-media:N`` srcs the importer minted decode at
    paint time, and any src WITHOUT registered bytes answers ``None`` - the
    placeholder the app painted before, so nothing else changes.
    """
    from solidwriting.ui.image_registry import register_image

    for src, blob in media.items():
        register_image(src, blob)


def _load_failure(path: Path, error: BaseException) -> tuple[str, str]:
    code = getattr(error, "code", type(error).__name__)
    detail = getattr(error, "message", str(error))
    title = "SolidWriting couldn't open the file"
    text = (
        f"SolidWriting could not open {path.name}.\n\n"
        f"{code}: {detail}\n\n"
        "Choose another supported file or fix the document and try again."
    )
    return title, text


def _show_load_failure(path: Path, error: BaseException) -> None:
    title, text = _load_failure(path, error)
    print(f"{title}: {text}", file=sys.stderr)
    if sys.platform != "win32":
        return

    import ctypes

    ctypes.windll.user32.MessageBoxW(None, text, title, 0x00000010)  # MB_ICONERROR


def _window_icon() -> QIcon:
    """Load the tracked application icon from the packaged asset directory."""
    from PySide6.QtGui import QIcon

    from solidwriting.resources import icon_path

    return QIcon(str(icon_path()))


def _view_options() -> ViewOptions:
    """The startup view state for the standalone launcher.
    ``ViewOptions.outline`` defaults to ``True`` to match the startup view
    contract, but the launcher opens on a document the user
    has not shaped yet - an empty drawer standing over the page. It starts
    closed and is opened on demand (View menu, ``toggle_outline``)."""
    from solidwriting.ui.main_window import ViewOptions

    return ViewOptions(outline=False)


def main(argv: list[str] | None = None) -> int:
    from solidwriting.diagnostics import install_crash_hooks

    install_crash_hooks()
    parser = argparse.ArgumentParser(
        prog="solidwriting",
        description="Open the SolidWriting editor on a .doc/.docx/.odt/.json file "
        "(or an empty document).",
    )
    parser.add_argument(
        "file",
        nargs="?",
        default=None,
        help="a .doc/.docx/.odt to import or a .json persist snapshot to load",
    )
    parser.add_argument(
        "--readonly",
        action="store_true",
        help="mount the editor read-only",
    )
    from solidwriting.ui.native_theme import THEME_NAMES

    parser.add_argument(
        "--theme",
        default=None,
        choices=(*THEME_NAMES, "system"),
        help="editor theme (default: last saved theme or OS system theme)",
    )
    parser.add_argument(
        "--no-start",
        action="store_true",
        help="skip the Start Screen when launching without a file",
    )
    parser.add_argument(
        "--new-instance",
        action="store_true",
        help="launch a dedicated window without forwarding to a running instance",
    )
    args = parser.parse_args(argv)

    from solidwriting.ui.preference_store import (
        JsonPreferenceStore,
        preference_directory,
        preference_store,
        set_preference_store,
    )

    previous = preference_store()
    set_preference_store(JsonPreferenceStore(preference_directory() / "preferences.json"))
    try:
        from solidwriting.ui.i18n import INTERFACE_LANGUAGE_KEY, load_interface_locale

        store = preference_store()
        if store.get_item(INTERFACE_LANGUAGE_KEY) is None:
            store.set_item(INTERFACE_LANGUAGE_KEY, load_interface_locale())
        return _run_editor(args)
    finally:
        set_preference_store(previous)


def _run_editor(args: argparse.Namespace) -> int:
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from solidwriting.ui.android_entry import install_android_bridge, is_android_environment
    from solidwriting.ui.native_theme import apply_native_theme
    from solidwriting.ui.preference_store import preference_store
    from solidwriting.ui.single_instance import FileOpenEventFilter, SingleInstanceGuard
    from solidwriting.ui.start_screen import STARTUP_PREF_KEY, build_starter_document

    saved_theme = preference_store().get_item("sw-theme")
    chosen_theme = _preferred_theme_name(saved_theme, args.theme)

    app = QApplication.instance()
    if not isinstance(app, QApplication):
        app = QApplication(sys.argv)
    if is_android_environment():
        base_font = app.font()
        if base_font.pixelSize() > 13 or (
            base_font.pixelSize() <= 0 and base_font.pointSizeF() > 10.5
        ):
            base_font.setPointSizeF(9.75)
            app.setFont(base_font)

    use_single_instance = (
        not getattr(args, "new_instance", False)
        and not is_android_environment()
        and os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen"
    )
    if use_single_instance:
        probe_guard = SingleInstanceGuard(parent=app)
        forward_paths = [Path(args.file).resolve()] if args.file is not None else []
        if probe_guard.try_forward(forward_paths):
            return 0

    app.setWindowIcon(_window_icon())
    # - the whole widget tree resolves its palette through this default
    # the editor window additionally stamps its own copy at mount.
    apply_native_theme(app, chosen_theme)

    media: dict[str, bytes] = {}
    initial_path: Path | None = None
    if args.file is not None:
        path = Path(args.file)
        initial_path = path
        from solidwriting.formats.docx.types import ImportError as DocumentImportError
        try:
            document, media = _load_document(path)
        except (
            ImportError,
            DocumentImportError,
            OSError,
            ValueError,
            json.JSONDecodeError,
        ) as error:
            _show_load_failure(path, error)
            return 1
    else:
        document = build_starter_document("blank")

    import time

    from solidwriting.ui.main_window import mount_editor

    _t_mount = time.monotonic()
    editor = mount_editor(
        document,
        readonly=args.readonly,
        ribbon=True,
        theme_name=chosen_theme,
        view=_view_options(),
        # PROGRESSIVE LAYOUT - the interactive CLI shows the first block prefix
        # immediately instead of freezing in __init__; tests and the sweep keep
        # the synchronous default.
        complete_layout=False,
        desktop_services=True,
    )
    if is_android_environment():
        print(f"[boot-timing] mount_editor_ms={(time.monotonic() - _t_mount) * 1000:.1f}")
    if media:
        _register_imported_media(media)
    if initial_path is not None:
        _attach_initial_document(editor, initial_path)

    def _activate_window() -> None:
        editor.window.show()
        editor.window.raise_()
        editor.window.activateWindow()

    def _open_external_path(incoming: Path) -> None:
        from solidwriting.formats.docx.types import ImportError as DocumentImportError

        try:
            doc, incoming_media = _load_document(incoming)
        except (
            ImportError,
            DocumentImportError,
            OSError,
            ValueError,
            json.JSONDecodeError,
        ) as error:
            _show_load_failure(incoming, error)
            return
        if incoming_media:
            _register_imported_media(incoming_media)
        editor.open_document_from_meshranium(doc, incoming.name)
        _attach_initial_document(editor, incoming)

    file_open_filter = FileOpenEventFilter(_open_external_path, parent=app)
    app.installEventFilter(file_open_filter)
    if use_single_instance:
        instance_guard = SingleInstanceGuard(
            on_open_file=_open_external_path,
            on_activate=_activate_window,
            parent=app,
        )
        instance_guard.listen()
        app.aboutToQuit.connect(instance_guard.close)

    startup_pref = preference_store().get_item(STARTUP_PREF_KEY)
    start_on_start_screen = (
        args.file is None
        and not args.no_start
        and not args.readonly
        and startup_pref != "blank"
    )
    if start_on_start_screen:
        _t_start = time.monotonic()
        editor.enter_no_document_state()
        editor.open_start_screen(page="home")
        if is_android_environment():
            print(f"[boot-timing] open_start_ms={(time.monotonic() - _t_start) * 1000:.1f}")

    install_android_bridge(editor, app)

    editor.show_window()
    maybe_notice = getattr(editor, "maybe_show_first_run_notice", None)
    if callable(maybe_notice):
        QTimer.singleShot(0, maybe_notice)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
