# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Android mobile entry bridge: touch auto-enable, soft keyboard inset, back stack & intents."""

from __future__ import annotations

import json
import logging
import os
import sys
from collections.abc import Mapping
from pathlib import Path
from tempfile import mkstemp
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit
from uuid import uuid4

from PySide6.QtCore import (
    QEvent,
    QFile,
    QFileDevice,
    QIODeviceBase,
    QMimeDatabase,
    QObject,
    QStandardPaths,
    Qt,
    QUrl,
)
from PySide6.QtGui import QDesktopServices, QGuiApplication, QKeyEvent
from PySide6.QtWidgets import QApplication

__all__ = [
    "AndroidLifecycleBridge",
    "SUPPORTED_IMAGE_EXTENSIONS",
    "content_uri_display_name",
    "content_uri_size",
    "install_android_bridge",
    "is_android_environment",
    "move_android_task_to_background",
    "open_meshranium_mobile",
    "poll_pending_intent",
    "stage_content_uri",
    "stage_image_content_uri",
    "write_path_or_content_uri",
]

SUPPORTED_INTENT_EXTENSIONS = frozenset(
    {
        ".docx",
        ".docm",
        ".odt",
        ".ott",
        ".fodt",
        ".doc",
        ".rtf",
        ".md",
        ".markdown",
        ".html",
        ".htm",
        ".txt",
    }
)
SUPPORTED_IMAGE_EXTENSIONS = frozenset(
    {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}
)
_IMAGE_EXTENSION_MIME_TYPES: dict[str, frozenset[str]] = {
    ".png": frozenset({"image/png"}),
    ".jpg": frozenset({"image/jpeg"}),
    ".jpeg": frozenset({"image/jpeg"}),
    ".gif": frozenset({"image/gif"}),
    ".bmp": frozenset({"image/bmp", "image/x-bmp", "image/x-ms-bmp"}),
    ".webp": frozenset({"image/webp"}),
}
_IMAGE_KIND_BY_EXTENSION = {
    ".png": "png",
    ".jpg": "jpeg",
    ".jpeg": "jpeg",
    ".gif": "gif",
    ".bmp": "bmp",
    ".webp": "webp",
}
_GENERIC_CONTENT_TYPES = frozenset(
    {"", "application/octet-stream", "binary/octet-stream"}
)
_EXECUTABLE_CONTENT_TYPES = frozenset(
    {
        "application/x-msdownload",
        "application/x-dosexec",
        "application/x-elf",
        "application/x-executable",
        "application/x-sharedlib",
        "application/vnd.microsoft.portable-executable",
        "application/vnd.android.package-archive",
        "application/x-msi",
        "application/x-sh",
        "application/x-shellscript",
        "text/x-shellscript",
    }
)
MAX_STAGED_URI_BYTES = 64 * 1024 * 1024
MAX_MESHRANIUM_URL_LENGTH = 256 * 1024
MAX_STAGED_NAME_LENGTH = 180
MESHRANIUM_DEEP_LINK_HOST = "solidwriting"
MESHRANIUM_DEEP_LINK_ACTIONS = frozenset(
    {"documentize", "share_word_to_solidwriting"}
)
MESHRANIUM_DEEP_LINK_SOURCE_APP = "scheme"
STAGED_INTENT_DIR_ENV = "SOLIDWRITING_STAGED_INTENT_DIR"
INTENT_ERROR_ENV = "SOLIDWRITING_INTENT_ERROR"
ANDROID_ACTIVITY_CLASS = "io.github.berkaygediz.solidwriting.SolidWritingActivity"

_log = logging.getLogger(__name__)


def _sanitize_staged_name(raw_name: str) -> str:
    """Return a safe cache basename from a provider or URL supplied name."""
    cleaned = "".join(ch for ch in raw_name if ch >= " " and ch != "\x7f")
    cleaned = cleaned.replace("\\", "/").rsplit("/", 1)[-1].strip()
    for bad in '<>:"|?*':
        cleaned = cleaned.replace(bad, "_")
    cleaned = cleaned.strip(" .")
    if not cleaned or cleaned in {".", ".."}:
        return "document"
    if len(cleaned) > MAX_STAGED_NAME_LENGTH:
        stem, dot, ext = cleaned.rpartition(".")
        if dot and len(ext) < MAX_STAGED_NAME_LENGTH - 1:
            cleaned = f"{stem[: MAX_STAGED_NAME_LENGTH - len(ext) - 1]}.{ext}"
        else:
            cleaned = cleaned[:MAX_STAGED_NAME_LENGTH]
    return cleaned


def _path_is_within(path: Path, root: Path) -> bool:
    try:
        resolved_path = path.expanduser().resolve()
        resolved_root = root.expanduser().resolve()
    except OSError:
        return False
    return resolved_path == resolved_root or resolved_root in resolved_path.parents


def _setting_text(editor: Any, key: str, default: str = "") -> str:
    getter = getattr(editor, "setting_value", None)
    if callable(getter):
        try:
            value = getter(key, default)
            if isinstance(value, str):
                return value
        except Exception:  # noqa: BLE001 - fall back to the preference store
            pass
    try:
        from solidwriting.ui.preference_store import preference_store

        stored = preference_store().get_item(key)
    except Exception:  # noqa: BLE001 - settings are optional for lightweight hosts
        stored = None
    return stored if isinstance(stored, str) else default


def _meshranium_enabled(editor: Any) -> bool:
    if _setting_text(editor, "sw-meshranium-enabled", "off").strip().lower() == "on":
        return True
    bridge = getattr(editor, "_meshranium_bridge", None)
    return bool(bridge is not None and getattr(bridge, "enabled", False))


def _meshranium_source_file_path(envelope: Any) -> str | None:
    payload = envelope.payload
    raw_src = payload.get("source")
    source: dict[str, Any] = raw_src if isinstance(raw_src, dict) else payload
    for container in (source, payload):
        raw_file = container.get("file")
        if isinstance(raw_file, dict):
            candidate = raw_file.get("path")
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
    return None


def is_android_environment(
    env: Mapping[str, str] | None = None,
    *,
    platform: str | None = None,
) -> bool:
    """Return True when running inside an Android Python runtime."""
    plat = platform or sys.platform
    if plat == "android":
        return True
    mapping = os.environ if env is None else env
    return bool(mapping.get("ANDROID_ARGUMENT") or mapping.get("ANDROID_ROOT"))


def move_android_task_to_background() -> bool:
    """Move the SolidWriting Android task to the background without finishing it.

    Prefers the public static helper on :class:`SolidWritingActivity`, which
    calls ``Activity.moveTaskToBack(true)`` with the live activity instance.
    Falls back to ``QtNative.activity()`` for builds that expose the Qt host
    activity instead. Returns True only after the platform accepted the move.
    """
    if not is_android_environment():
        return False
    try:
        from jnius import autoclass  # type: ignore[import-not-found]
    except Exception:  # noqa: BLE001 - jnius is only available on Android
        return False
    try:
        activity_cls = autoclass(ANDROID_ACTIVITY_CLASS)
        if bool(activity_cls.moveTaskToBackground()):
            return True
    except Exception as exc:  # noqa: BLE001 - fall back to the Qt host bridge
        _log.debug("SolidWritingActivity.moveTaskToBackground failed: %s", exc)
    try:
        qt_native = autoclass("org.qtproject.qt.android.QtNative")
        activity = qt_native.activity()
        if activity is not None and bool(activity.moveTaskToBack(True)):
            return True
    except Exception as exc:  # noqa: BLE001 - platform bridge unavailable
        _log.debug("QtNative.activity().moveTaskToBack failed: %s", exc)
    return False


class AndroidLifecycleBridge(QObject):
    """Coordinate Android soft-keyboard insets, back navigation, pause autosave, and intents."""

    def __init__(
        self,
        editor: Any,
        app: QGuiApplication | None = None,
        *,
        recovery_dir: Path | None = None,
        staged_intent_dir: Path | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.editor = editor
        self.app = app
        self._recovery_dir = recovery_dir
        self._staged_intent_dir = staged_intent_dir
        self._pause_recovery_id = uuid4().hex
        self._paused = False
        self._keyboard_inset_px: int = 0
        self.pause_count: int = 0
        self.last_recovery_path: Path | None = None
        self.last_error: str | None = None
        self._shut_down = False

        set_touch = getattr(editor, "set_touch_simulation", None)
        if callable(set_touch):
            set_touch(True)

        self._watched_objects: list[QObject] = []
        if app is not None:
            input_method = app.inputMethod()
            if input_method is not None:
                input_method.keyboardRectangleChanged.connect(self._on_keyboard_rect_changed)
            app.applicationStateChanged.connect(self._on_application_state_changed)
        # Filter application-level key events and the editor's own focus
        # widgets: the canvas, a ribbon button or a sheet may own focus while
        # Android delivers Key_Back, so a filter on the main window alone
        # misses the system back gesture.
        candidates: list[QObject | None] = [app]
        win = getattr(editor, "window", None)
        candidates.extend(
            [
                win,
                getattr(editor, "root", None),
                getattr(editor, "view", None),
                getattr(getattr(editor, "view", None), "viewport", lambda: None)(),
            ]
        )
        seen: set[int] = set()
        for candidate in candidates:
            if candidate is None or id(candidate) in seen:
                continue
            seen.add(id(candidate))
            candidate.installEventFilter(self)
            self._watched_objects.append(candidate)

    def shutdown(self) -> None:
        """Detach event filters and timers before the editor shell is torn down."""
        if self._shut_down:
            return
        self._shut_down = True
        for watched in self._watched_objects:
            try:
                watched.removeEventFilter(self)
            except RuntimeError:
                pass
        self._watched_objects.clear()
        timer = getattr(self, "_intent_poll_timer", None)
        if timer is not None:
            try:
                timer.stop()
            except RuntimeError:
                pass
        if getattr(self.editor, "_android_bridge", None) is self:
            self.editor._android_bridge = None

    def move_task_to_background(self) -> bool:
        """Send the Android task to the background while keeping its state."""
        return move_android_task_to_background()

    @property
    def keyboard_inset_px(self) -> int:
        return self._keyboard_inset_px

    def apply_keyboard_inset(self, height_px: int) -> int:
        """Reserve bottom padding on the viewport so the virtual keyboard keeps focus clear."""
        clamped = max(0, int(height_px))
        if clamped == self._keyboard_inset_px:
            return clamped
        self._keyboard_inset_px = clamped
        view = getattr(self.editor, "view", None)
        if view is not None and hasattr(view, "setViewportMargins"):
            prev_guard = getattr(self.editor, "_in_keyboard_inset_resize", False)
            self.editor._in_keyboard_inset_resize = True
            try:
                view.setViewportMargins(0, 0, 0, clamped)
            finally:
                self.editor._in_keyboard_inset_resize = prev_guard
            ensure = getattr(self.editor, "ensure_caret_visible", None)
            if clamped > 0 and callable(ensure):
                ensure()
        return clamped

    def _on_keyboard_rect_changed(self) -> None:
        if self.app is None:
            return
        im = self.app.inputMethod()
        if im is None:
            return
        rect = im.keyboardRectangle()
        dpr = max(1.0, float(self.app.devicePixelRatio()))
        height_px = round(rect.height() / dpr) if im.isVisible() else 0
        self.apply_keyboard_inset(height_px)

    def _on_application_state_changed(self, state: Qt.ApplicationState) -> None:
        if state == Qt.ApplicationState.ApplicationActive:
            self._paused = False
            return
        if state in (
            Qt.ApplicationState.ApplicationSuspended,
            Qt.ApplicationState.ApplicationInactive,
        ):
            if self._paused:
                return
            self._paused = True
            self.on_pause()

    def on_pause(self) -> Path | None:
        """Persist an encrypted AutoRecovery snapshot when Android suspends the activity."""
        self.pause_count += 1
        if self._recovery_dir is not None:
            return self._save_pause_snapshot(self._recovery_dir)
        save_hook = getattr(self.editor, "save_recovery_snapshot", None)
        if callable(save_hook):
            try:
                saved = save_hook()
            except Exception as exc:  # noqa: BLE001
                self.last_error = f"AutoRecovery snapshot failed: {exc}"
                _log.warning("AutoRecovery pause snapshot failed", exc_info=exc)
                return None
            if isinstance(saved, (str, os.PathLike)):
                self.last_recovery_path = Path(saved)
                self.last_error = None
                return self.last_recovery_path
            return None
        return None

    def _save_pause_snapshot(self, directory: Path) -> Path | None:
        runtime = getattr(self.editor, "runtime", None)
        if runtime is None:
            return None
        try:
            from solidwriting.model.recovery import RecoveryStore

            store = RecoveryStore(directory)
            title_fn = getattr(self.editor, "active_document_title", None)
            title = str(title_fn()) if callable(title_fn) else "Recovered document"
            if not title:
                title = "Recovered document"
            media: dict[str, bytes] = {}
            try:
                from solidwriting.formats.export_images import collect_image_srcs
                from solidwriting.ui.image_registry import registered_images

                images = registered_images()
                media = {
                    src: images[src]
                    for src in collect_image_srcs(runtime.doc)
                    if src in images
                }
            except Exception:  # noqa: BLE001 - media is best-effort
                media = {}
            review = getattr(runtime, "review", None)
            if review is not None:
                store.save(
                    self._pause_recovery_id, title, runtime.doc, media, review=review
                )
            else:
                store.save(self._pause_recovery_id, title, runtime.doc, media)
            out_path = directory / f"{self._pause_recovery_id}.sw-recovery"
            self.last_recovery_path = out_path
            self.last_error = None
            return out_path
        except Exception as exc:  # noqa: BLE001
            self.last_error = f"AutoRecovery snapshot failed: {exc}"
            _log.warning("AutoRecovery pause snapshot failed", exc_info=exc)
            return None

    def _notify_user_error(self, message: str) -> None:
        """Surface an intent/protocol error in the app and remember it for diagnostics."""
        self.last_error = message
        _log.warning("Android intent rejected: %s", message)
        emit = getattr(self.editor, "emit_event", None)
        if callable(emit):
            try:
                emit("notice", {"message": message, "kind": "error"})
            except Exception:  # noqa: BLE001
                pass
        flash = getattr(self.editor, "flash_status", None)
        if callable(flash):
            try:
                flash(message, ms=12000)
            except TypeError:
                try:
                    flash(message)
                except Exception:  # noqa: BLE001
                    pass
            except Exception:  # noqa: BLE001
                pass

    def handle_back_pressed(self) -> str:
        """Consume Android Back as UI history, returning "exit" only at root.

        Topmost dialog/sheet, side drawer, Focus, Read Mode and Backstage are
        dismissed before the caller lets Qt move the task to the background.
        """
        history = getattr(self.editor, "_mobile_history_back_layer", None)
        if callable(history):
            layer = str(history())
            return "exit" if layer == "root" else layer

        popup = QApplication.activePopupWidget()
        if popup is not None and popup.isVisible():
            popup.close()
            return "dialog"
        modal = QApplication.activeModalWidget()
        if modal is not None:
            modal.close()
            return "dialog"

        # Side drawers / panes
        for checker, closer in (
            ("inspector_open", "set_inspector_open"),
            ("review_open", "set_review_open"),
            ("outline_open", "set_outline_open"),
        ):
            is_open_fn = getattr(self.editor, checker, None)
            set_open_fn = getattr(self.editor, closer, None)
            if callable(is_open_fn) and callable(set_open_fn) and is_open_fn():
                set_open_fn(False)
                return "drawer"

        if getattr(self.editor, "_focus_view", False):
            toggle_focus = getattr(self.editor, "toggle_focus_view", None)
            if callable(toggle_focus):
                toggle_focus()
                return "focus"

        if getattr(self.editor, "_read_mode_active", False):
            toggle_read = getattr(self.editor, "toggle_read_mode", None)
            if callable(toggle_read):
                toggle_read(False)
                return "read_mode"

        # Start screen / Backstage
        start_screen = getattr(self.editor, "_start_screen", None)
        backstage_surface = getattr(self.editor, "_backstage_surface", None)
        close_start = getattr(self.editor, "close_start_screen", None)
        if (start_screen is not None or backstage_surface is not None) and callable(close_start):
            close_start()
            return "backstage"

        return "exit"

    def dispatch_intent(
        self,
        action: str,
        *,
        path: str | Path | None = None,
        text: str | None = None,
        url: str | None = None,
    ) -> bool:
        """Handle Android ACTION_VIEW, ACTION_SEND, or meshranium:// intents cleanly."""
        act = str(action or "").upper()
        if url:
            lowered_url = url.lower()
            if lowered_url.startswith("meshranium:"):
                return self._handle_meshranium_url(url)
            if lowered_url.startswith("file:"):
                self._notify_user_error(
                    "Local file:// links are not accepted. Open the document from the "
                    "file picker or a content:// provider."
                )
                return False
            if act.endswith("VIEW"):
                self._notify_user_error(f"Unsupported link: {url}")
                return False

        if act.endswith("VIEW") and path is not None:
            return self._open_intent_path(path, require_root=False)

        if act.endswith("SEND"):
            if path is not None:
                return self._open_intent_path(path, require_root=False)
            if text:
                runtime = getattr(self.editor, "runtime", None)
                if (
                    runtime is not None
                    and getattr(runtime, "mode", None) == "edit"
                    and getattr(runtime, "selection", None) is not None
                ):
                    from solidwriting.editor.commands import insert_text

                    runtime.dispatch(insert_text(text))
                    return True
                try:
                    from solidwriting.formats.document_input import load_document_bytes

                    res = load_document_bytes(text.encode("utf-8"), "shared.txt")
                    open_doc = getattr(self.editor, "open_document_from_meshranium", None)
                    if callable(open_doc):
                        open_doc(res.doc, "Shared Note.txt")
                        return True
                except Exception as exc:  # noqa: BLE001
                    self._notify_user_error(f"Could not open shared text: {exc}")
        return False

    def _allowed_intent_roots(self) -> tuple[Path, ...]:
        roots: list[Path] = []
        if self._staged_intent_dir is not None:
            roots.append(self._staged_intent_dir)
        raw_root = os.environ.get(STAGED_INTENT_DIR_ENV, "").strip()
        if raw_root:
            roots.append(Path(raw_root))
        if not roots and is_android_environment():
            cache = QStandardPaths.writableLocation(
                QStandardPaths.StandardLocation.CacheLocation
            )
            if cache:
                roots.append(Path(cache) / "opened")
        resolved: list[Path] = []
        for root in roots:
            try:
                candidate = root.expanduser().resolve()
            except OSError:
                continue
            if candidate not in resolved:
                resolved.append(candidate)
        return tuple(resolved)

    def _check_intent_path(self, target: Path, *, require_root: bool) -> str | None:
        roots = self._allowed_intent_roots()
        if roots:
            if not any(_path_is_within(target, root) for root in roots):
                return "The selected document is outside the app's staged intent cache."
        elif require_root or is_android_environment():
            return "The selected document is outside the app's staged intent cache."
        return None

    def _open_intent_path(self, path_value: str | Path, *, require_root: bool) -> bool:
        raw = str(path_value)
        if raw.lower().startswith("file:"):
            self._notify_user_error(
                "Local file:// links are not accepted. Open the document from the "
                "file picker or a content:// provider."
            )
            return False
        if raw.startswith("content://"):
            try:
                target = stage_content_uri(raw)
            except Exception as exc:  # noqa: BLE001
                self._notify_user_error(f"Could not open document: {exc}")
                return False
        else:
            target = Path(path_value)
            problem = self._check_intent_path(target, require_root=require_root)
            if problem is not None:
                self._notify_user_error(problem)
                return False
        if target.suffix.lower() not in SUPPORTED_INTENT_EXTENSIONS:
            self._notify_user_error(f"Unsupported document type: {target.name or target}")
            return False
        try:
            if not target.is_file():
                raise FileNotFoundError(f"Document not found: {target.name}")
            size = target.stat().st_size
            if size <= 0:
                raise OSError("The selected document is empty.")
            if size > MAX_STAGED_URI_BYTES:
                raise OSError("The selected document exceeds the 64 MB limit.")
            from solidwriting.formats.document_input import load_document_bytes
            from solidwriting.ui.image_registry import register_image

            result = load_document_bytes(target.read_bytes(), target.name)
            for medium in getattr(result, "media", ()):
                register_image(medium.src, medium.bytes)
            open_doc = getattr(self.editor, "open_document_from_meshranium", None)
            if not callable(open_doc):
                raise RuntimeError("The editor cannot open documents from intents.")
            open_doc(result.doc, target.name)
            return True
        except Exception as exc:  # noqa: BLE001
            self._notify_user_error(f'Could not open "{target.name}": {exc}')
            return False

    def _handle_meshranium_url(self, url: str) -> bool:
        if not isinstance(url, str):
            self._notify_user_error("Invalid Meshranium link.")
            return False
        if len(url) > MAX_MESHRANIUM_URL_LENGTH:
            self._notify_user_error("Meshranium link is too large.")
            return False
        try:
            parts = urlsplit(url)
        except ValueError:
            self._notify_user_error("Invalid Meshranium link.")
            return False
        if parts.scheme.lower() != "meshranium":
            self._notify_user_error("Only meshranium:// links are accepted.")
            return False
        if parts.fragment:
            self._notify_user_error("Meshranium links cannot contain fragments.")
            return False
        if (
            parts.username is not None
            or parts.password is not None
            or parts.port is not None
        ):
            self._notify_user_error("Meshranium link authority is invalid.")
            return False
        host = (parts.hostname or "").lower()
        if host != MESHRANIUM_DEEP_LINK_HOST:
            self._notify_user_error(
                f"Unsupported Meshranium host {host or '(missing)'!r}; expected "
                f"{MESHRANIUM_DEEP_LINK_HOST!r}."
            )
            return False
        action = parts.path.strip("/")
        if not action or "/" in action or action not in MESHRANIUM_DEEP_LINK_ACTIONS:
            self._notify_user_error(
                f"Unsupported Meshranium action: {action or '(missing)'}"
            )
            return False
        if parts.path != f"/{action}":
            self._notify_user_error("Meshranium link path is invalid.")
            return False
        qs = parse_qs(parts.query, keep_blank_values=True)
        has_inline = set(qs) == {"d"} and len(qs.get("d", ())) == 1 and bool(qs["d"][0])
        has_request_id = (
            set(qs) == {"request_id"}
            and len(qs.get("request_id", ())) == 1
            and bool(qs["request_id"][0])
        )
        if not has_inline and not has_request_id:
            self._notify_user_error(
                "Meshranium links must contain only the protocol d= or request_id= parameter."
            )
            return False
        try:
            from solidwriting.integrations.ipc_security import normalize_path
            from solidwriting.integrations.meshranium.handlers import (
                build_documentize_doc,
            )
            from solidwriting.integrations.meshranium.policy import (
                MeshraniumConsentStore,
                MeshraniumPolicy,
            )
            from solidwriting.integrations.meshranium.protocol import (
                SUPPORTED_VERSIONS,
                parse_meshranium_request_id,
                parse_meshranium_url,
            )
            from solidwriting.integrations.meshranium.relay import (
                RELAY_PORT,
                pull_stashed_request,
            )

            if has_request_id:
                parsed_req = parse_meshranium_request_id(url)
                if parsed_req is None:
                    self._notify_user_error("Invalid Meshranium request_id link.")
                    return False
                if not _meshranium_enabled(self.editor):
                    self._notify_user_error(
                        "Meshranium links are disabled. Turn on Meshranium in Settings "
                        "before opening shared links."
                    )
                    return False
                raw_port = os.environ.get("SOLIDWRITING_MESHRANIUM_RELAY_PORT", "").strip()
                relay_port = int(raw_port) if raw_port else RELAY_PORT
                envelope = pull_stashed_request(parsed_req[2], port=relay_port)
            else:
                envelope = parse_meshranium_url(url)
        except Exception as exc:  # noqa: BLE001 - malformed base64/json/envelope/stash
            self._notify_user_error(f"Invalid Meshranium link: {exc}")
            return False
        if envelope.v not in SUPPORTED_VERSIONS:
            self._notify_user_error(
                f"Unsupported Meshranium protocol version: {envelope.v}"
            )
            return False
        if envelope.app.strip().lower() != MESHRANIUM_DEEP_LINK_HOST:
            self._notify_user_error(
                f"Meshranium link targets unsupported app {envelope.app!r}."
            )
            return False
        if envelope.action != action or action not in MESHRANIUM_DEEP_LINK_ACTIONS:
            self._notify_user_error(
                f"Meshranium link action mismatch: {envelope.action!r}."
            )
            return False
        if not _meshranium_enabled(self.editor):
            self._notify_user_error(
                "Meshranium links are disabled. Turn on Meshranium in Settings "
                "before opening shared links."
            )
            return False

        source_app = MESHRANIUM_DEEP_LINK_SOURCE_APP
        policy = MeshraniumPolicy.from_json(
            _setting_text(self.editor, "sw-meshranium-permissions", "")
        )
        policy.consent_store = MeshraniumConsentStore()
        live_bridge = getattr(self.editor, "_meshranium_bridge", None)
        live_policy = getattr(live_bridge, "policy", None) if live_bridge is not None else None
        if not isinstance(live_policy, MeshraniumPolicy):
            live_policy = None
        allowed = policy.is_allowed(envelope, source_app=source_app)[0]
        live_allowed = (
            live_policy.is_allowed(envelope, source_app=source_app)[0]
            if live_policy is not None
            else False
        )
        if not allowed and not live_allowed:
            self._notify_user_error(
                "Meshranium links from this source are blocked by your permission settings."
            )
            return False
        if live_allowed and not allowed:
            policy.set_app_allowed(source_app, True)

        raw_file_path = _meshranium_source_file_path(envelope)
        consent_path: str | None = None
        if raw_file_path is not None:
            try:
                resolved = normalize_path(raw_file_path)
            except Exception as exc:  # noqa: BLE001 - invalid path payload
                self._notify_user_error(f"Invalid local file path in Meshranium link: {exc}")
                return False
            path_allowed = policy.is_path_allowed(source_app, resolved)
            live_path_allowed = (
                live_policy.is_path_allowed(source_app, resolved)
                if live_policy is not None
                else False
            )
            if not path_allowed and not live_path_allowed:
                self._notify_user_error(
                    "Meshranium links cannot open arbitrary local files; use the file picker."
                )
                return False
            if live_path_allowed and not path_allowed:
                policy.allow_path(source_app, resolved)
            consent_path = str(resolved)

        has_consent = policy.has_consent(source_app, consent_path)
        if not has_consent and live_policy is not None:
            if live_policy.has_consent(source_app, consent_path):
                has_consent = True
                policy.consent_store = live_policy.consent_store
        if not has_consent:
            self._notify_user_error(
                "Meshranium links require your consent before opening shared content. "
                "Allow this source and approve the transfer in Meshranium settings."
            )
            return False
        try:
            doc, title = build_documentize_doc(
                envelope, policy=policy, source_app=source_app
            )
        except PermissionError:
            if raw_file_path is not None:
                self._notify_user_error(
                    "Meshranium links cannot open arbitrary local files; use the file picker."
                )
            else:
                self._notify_user_error(
                    "Meshranium link was denied by your permission or consent settings."
                )
            return False
        except Exception as exc:  # noqa: BLE001
            self._notify_user_error(f"Invalid Meshranium link payload: {exc}")
            return False
        open_doc = getattr(self.editor, "open_document_from_meshranium", None)
        if not callable(open_doc):
            self._notify_user_error("The editor cannot open Meshranium documents.")
            return False
        try:
            open_doc(doc, title or "Meshranium Handoff")
        except Exception as exc:  # noqa: BLE001
            self._notify_user_error(f"Could not open Meshranium document: {exc}")
            return False
        return True

    def dispatch_startup_env(
        self,
        env: Mapping[str, str] | None = None,
        *,
        skip_file_path: bool = False,
    ) -> bool:
        """Consume ``SOLIDWRITING_*`` startup intent env vars set by SolidWritingActivity."""
        mapping = os.environ if env is None else env
        error = mapping.get(INTENT_ERROR_ENV, "").strip()
        if error:
            self._notify_user_error(error)
            return False
        url = mapping.get("SOLIDWRITING_INTENT_URL", "").strip()
        if url:
            return self.dispatch_intent("android.intent.action.VIEW", url=url)
        if not skip_file_path:
            open_path = mapping.get("SOLIDWRITING_OPEN_PATH", "").strip()
            if open_path:
                return self._open_intent_path(open_path, require_root=False)
        shared_text = mapping.get("SOLIDWRITING_SHARED_TEXT", "").strip()
        if shared_text:
            return self.dispatch_intent("android.intent.action.SEND", text=shared_text)
        return False

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        del watched
        if self._shut_down or getattr(self.editor, "_torn_down", False):
            return False
        if event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            if event.key() == int(Qt.Key.Key_Back):
                outcome = self.handle_back_pressed()
                if outcome != "exit":
                    event.accept()
                    return True
        return False


def _normalize_content_type(content_type: str | None) -> str:
    if not content_type:
        return ""
    return str(content_type).split(";", 1)[0].strip().lower()


def _mime_type_for_bytes(data: bytes) -> str:
    try:
        detected = QMimeDatabase().mimeTypeForData(data)
        return str(detected.name() or "").strip().lower()
    except Exception:  # noqa: BLE001 - MIME sniffing is best-effort
        return ""


def _content_type_matches(content_type: str | None, allowed: frozenset[str]) -> bool:
    normalized = _normalize_content_type(content_type)
    if normalized in _GENERIC_CONTENT_TYPES:
        return True
    if normalized in allowed:
        return True
    if normalized.endswith("/*"):
        prefix = normalized[:-1]
        return any(mime.startswith(prefix) for mime in allowed)
    return False


def _detect_image_extension(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if len(data) >= 14 and data.startswith(b"BM"):
        return ".bmp"
    if (
        len(data) >= 12
        and data[:4] == b"RIFF"
        and data[8:12] == b"WEBP"
    ):
        return ".webp"
    return None


def _validate_image_content(
    raw: str,
    safe_name: str,
    blob: bytes,
    *,
    suffix: str,
    content_type: str | None,
) -> str:
    def _reject() -> OSError:
        return OSError(f"Unsupported content URI image type for {raw}: {safe_name}")

    detected_ext = _detect_image_extension(blob)
    if suffix:
        allowed = _IMAGE_EXTENSION_MIME_TYPES[suffix]
        expected_kind = _IMAGE_KIND_BY_EXTENSION[suffix]
        if detected_ext is None or _IMAGE_KIND_BY_EXTENSION[detected_ext] != expected_kind:
            raise _reject()
        final_suffix = suffix
    else:
        if detected_ext is None:
            raise _reject()
        allowed = _IMAGE_EXTENSION_MIME_TYPES[detected_ext]
        final_suffix = detected_ext
        safe_name = f"{safe_name}{final_suffix}"
    if not _content_type_matches(content_type, allowed):
        raise _reject()
    sniffed = _mime_type_for_bytes(blob)
    if sniffed not in _GENERIC_CONTENT_TYPES and sniffed not in allowed:
        raise _reject()
    return safe_name


def _validate_document_content(
    raw: str,
    safe_name: str,
    blob: bytes,
    *,
    content_type: str | None,
) -> None:
    def _reject() -> OSError:
        return OSError(f"Unsupported content URI document type for {raw}: {safe_name}")

    normalized = _normalize_content_type(content_type)
    if normalized in _EXECUTABLE_CONTENT_TYPES:
        raise _reject()
    sniffed = _mime_type_for_bytes(blob)
    if sniffed in _EXECUTABLE_CONTENT_TYPES:
        raise _reject()
    suffix = Path(safe_name).suffix.lower()
    if suffix not in {".txt", ".md", ".markdown"} and (
        blob.startswith(b"MZ") or blob.startswith(b"\x7fELF")
    ):
        raise _reject()


def _read_content_uri_blob(raw: str, *, label: str) -> bytes:
    qf = QFile(raw)
    if not qf.open(QIODeviceBase.OpenModeFlag.ReadOnly):
        raise OSError(f"Cannot open content URI {raw}: {qf.errorString()}")
    try:
        try:
            reported = int(qf.size())
        except Exception:  # noqa: BLE001 - providers may not report metadata
            reported = 0
        if reported > MAX_STAGED_URI_BYTES:
            raise OSError(
                f"Content URI {label} is too large ({reported} bytes): {raw}"
            )
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = qf.read(1 << 20)
            data = bytes(chunk.data())
            if not data:
                break
            total += len(data)
            if total > MAX_STAGED_URI_BYTES:
                raise OSError(
                    f"Content URI {label} exceeds {MAX_STAGED_URI_BYTES} bytes: {raw}"
                )
            chunks.append(data)
        blob = b"".join(chunks)
    finally:
        qf.close()
    if not blob:
        raise OSError(f"Content URI {label} is empty: {raw}")
    return blob


def _write_staged_content_uri(
    safe_name: str,
    blob: bytes,
    cache_dir: Path | None,
) -> Path:
    base_cache = cache_dir
    if base_cache is None:
        loc = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation)
        base_cache = Path(loc or ".") / "content_cache"
    base_cache.mkdir(parents=True, exist_ok=True)
    dest = base_cache / safe_name
    dest.write_bytes(blob)
    return dest


def stage_content_uri(
    uri_or_path: str | Path,
    *,
    cache_dir: Path | None = None,
    content_type: str | None = None,
) -> Path:
    """Copy an Android ``content://`` document URI into a local cache file."""
    raw = str(uri_or_path)
    if not raw.startswith("content://"):
        return Path(uri_or_path)

    safe_name = _sanitize_staged_name(content_uri_display_name(raw))
    if "." not in safe_name:
        safe_name = f"{safe_name}.docx"
    if Path(safe_name).suffix.lower() not in SUPPORTED_INTENT_EXTENSIONS:
        raise OSError(
            f"Unsupported content URI document type for {raw}: {safe_name}"
        )
    blob = _read_content_uri_blob(raw, label="document")
    _validate_document_content(raw, safe_name, blob, content_type=content_type)
    return _write_staged_content_uri(safe_name, blob, cache_dir)


def stage_image_content_uri(
    uri_or_path: str | Path,
    *,
    cache_dir: Path | None = None,
    content_type: str | None = None,
) -> Path:
    """Copy an Android ``content://`` image URI into a local cache file after validation."""
    raw = str(uri_or_path)
    if not raw.startswith("content://"):
        return Path(uri_or_path)

    safe_name = _sanitize_staged_name(content_uri_display_name(raw))
    suffix = Path(safe_name).suffix.lower() if "." in safe_name else ""
    if suffix and suffix not in SUPPORTED_IMAGE_EXTENSIONS:
        raise OSError(
            f"Unsupported content URI image type for {raw}: {safe_name}"
        )
    blob = _read_content_uri_blob(raw, label="image")
    final_name = _validate_image_content(
        raw, safe_name, blob, suffix=suffix, content_type=content_type
    )
    return _write_staged_content_uri(final_name, blob, cache_dir)


def _remembered_content_uri_name(uri: str) -> str:
    names_path = os.environ.get("SOLIDWRITING_CONTENT_URI_NAMES", "")
    if not names_path:
        return ""
    try:
        mapping = json.loads(Path(names_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    value = mapping.get(uri) if isinstance(mapping, dict) else None
    if not isinstance(value, str):
        return ""
    return value.replace("\\", "/").rsplit("/", 1)[-1].strip()


def content_uri_display_name(uri_or_path: str | Path) -> str:
    """Return the provider file name embedded in a ``content://`` URI."""
    raw = str(uri_or_path)
    if not raw.startswith("content://"):
        return Path(raw).name or "document"
    remembered = _remembered_content_uri_name(raw)
    if remembered:
        return remembered
    decoded = unquote(urlsplit(raw).path).rstrip("/")
    name = decoded.rsplit("/", 1)[-1].strip() if decoded else ""
    return name or "document"


def content_uri_size(uri_or_path: str | Path) -> int:
    """Stat a content URI by reopening it read-only and counting actual bytes."""
    raw = str(uri_or_path)
    if not raw.startswith("content://"):
        target = Path(raw)
        return target.stat().st_size if target.is_file() else 0
    qf = QFile(raw)
    if not qf.open(QIODeviceBase.OpenModeFlag.ReadOnly):
        raise OSError(f"Cannot read content URI {raw}: {qf.errorString()}")
    try:
        try:
            reported = int(qf.size())
        except Exception:  # noqa: BLE001 - providers may not report metadata
            reported = 0
        if reported > 0:
            return reported
        total = 0
        while True:
            chunk = qf.read(1 << 20)
            data = bytes(chunk.data())
            if not data:
                break
            total += len(data)
        return total
    finally:
        qf.close()


def _verify_local_file_size(path: Path, expected: int) -> int:
    try:
        actual = path.stat().st_size
    except OSError as exc:
        raise OSError(f"Cannot stat written file {path}: {exc}") from exc
    if actual <= 0:
        raise OSError(f"Write verification failed for {path}: wrote 0 bytes")
    if actual != expected:
        raise OSError(
            f"Write verification failed for {path}: expected {expected} bytes, found {actual}"
        )
    return actual


def _atomic_write_local_file(path: Path, data: bytes) -> None:
    if not data:
        raise OSError(f"Refusing to write an empty file: {path}")
    parent = path.parent if str(path.parent) else Path(".")
    fd, tmp_name = mkstemp(prefix=f".{path.name}.", suffix=".part", dir=str(parent))
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        with open(tmp, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        _verify_local_file_size(tmp, len(data))
        os.replace(tmp, path)
        _verify_local_file_size(path, len(data))
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:  # a stuck temp must not mask the real failure
            pass
        raise


def _write_content_uri(raw: str, data: bytes) -> None:
    if not data:
        raise OSError(f"Refusing to write 0 bytes to content URI {raw}")
    qf = QFile(raw)
    flags = QIODeviceBase.OpenModeFlag.WriteOnly | QIODeviceBase.OpenModeFlag.Truncate
    if not qf.open(flags):
        raise OSError(f"Cannot write content URI {raw}: {qf.errorString()}")
    try:
        view = memoryview(data)
        offset = 0
        while offset < len(data):
            chunk = bytes(view[offset : offset + (1 << 20)])
            written = qf.write(chunk)
            if not isinstance(written, int) or written <= 0:
                raise OSError(f"Short write to {raw}: {offset}/{len(data)} bytes")
            offset += written
        flushed = qf.flush()
        error = qf.error()
        if flushed is False or error != QFileDevice.FileError.NoError:
            raise OSError(f"Flush failed for content URI {raw}: {qf.errorString()}")
    finally:
        qf.close()

    # Reopen the provider document and stat/read it back: a provider that
    # truncated the payload or silently wrote 0 bytes must fail, not succeed.
    observed = content_uri_size(raw)
    if observed <= 0:
        raise OSError(f"Write verification failed for content URI {raw}: provider reports 0 bytes")
    if observed != len(data):
        raise OSError(
            f"Write verification failed for content URI {raw}: "
            f"expected {len(data)} bytes, provider reports {observed}"
        )


def write_path_or_content_uri(path_or_uri: str | Path, data: bytes) -> None:
    """Write exported bytes atomically to a file path or to an Android ``content://`` URI.

    Every write is verified after it lands. Local files use a sibling temp +
    fsync + ``os.replace`` so a failure leaves the previous file intact.
    Content URIs are written in chunks, flushed, closed, then reopened and
    measured so a 0-byte or partial provider write raises instead of being
    reported as a successful export.
    """
    raw = str(path_or_uri)
    payload = bytes(data)
    if not payload:
        raise OSError(f"Refusing to write an empty file to {raw}")
    if raw.startswith("content://"):
        _write_content_uri(raw, payload)
        return
    _atomic_write_local_file(Path(path_or_uri), payload)


def _android_bundle_dir() -> Path | None:
    raw = os.environ.get("SOLIDWRITING_BUNDLE_DIR", "").strip()
    if raw:
        return Path(raw)
    arg = os.environ.get("ANDROID_ARGUMENT", "").strip()
    if arg:
        return Path(arg) / "pybundle"
    return None


def poll_pending_intent(
    bridge: AndroidLifecycleBridge,
    *,
    bundle_dir: Path | None = None,
) -> bool:
    """Consume ``pybundle/pending_intent.json`` written by ``SolidWritingActivity.onNewIntent``."""
    base = bundle_dir if bundle_dir is not None else _android_bundle_dir()
    if base is None:
        return False
    pending_file = base / "pending_intent.json"
    if not pending_file.is_file():
        return False
    try:
        raw_text = pending_file.read_text(encoding="utf-8")
        pending_file.unlink(missing_ok=True)
        payload = json.loads(raw_text)
    except Exception:  # noqa: BLE001
        return False
    if not isinstance(payload, dict):
        return False
    error = payload.get("error")
    if error:
        bridge._notify_user_error(str(error))
        return False
    action_value = payload.get("action")
    if action_value is not None and not isinstance(action_value, str):
        bridge._notify_user_error("Invalid Android intent action.")
        return False
    action = str(action_value or "android.intent.action.VIEW")
    url = payload.get("url")
    path = payload.get("path")
    text = payload.get("text")
    for key, value in (("url", url), ("path", path), ("text", text)):
        if value is not None and not isinstance(value, str):
            bridge._notify_user_error(f"Invalid Android intent {key} value.")
            return False
    if path:
        raw_path = path.strip()
        if raw_path.lower().startswith(("file:", "content:")):
            bridge._notify_user_error(
                "Pending intents must reference a staged document file."
            )
            return False
        target = Path(raw_path)
        problem = bridge._check_intent_path(target, require_root=True)
        if problem is not None:
            bridge._notify_user_error(problem)
            return False
    return bridge.dispatch_intent(
        action,
        path=path if path else None,
        text=text if text else None,
        url=url if url else None,
    )


def open_meshranium_mobile(url: str = "meshranium://") -> bool:
    """Launch Meshranium Mobile companion app on Android via ``meshranium://`` deep link."""
    return bool(QDesktopServices.openUrl(QUrl(url)))


def install_android_bridge(
    editor: Any,
    app: QGuiApplication | None = None,
    *,
    force: bool = False,
    recovery_dir: Path | None = None,
    staged_intent_dir: Path | None = None,
) -> AndroidLifecycleBridge | None:
    """Attach :class:`AndroidLifecycleBridge` when running on Android or ``force=True``."""
    if not force and not is_android_environment():
        return None
    bridge = AndroidLifecycleBridge(
        editor,
        app,
        recovery_dir=recovery_dir,
        staged_intent_dir=staged_intent_dir,
        parent=app or editor,
    )
    editor._android_bridge = bridge
    if hasattr(editor, "view"):
        editor.view.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, True)
    if hasattr(editor, "auto_fit"):
        editor.auto_fit = True
    if app is not None:
        import time

        import shiboken6
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication

        if isinstance(app, QApplication):
            base_font = app.font()
            if base_font.pixelSize() > 13 or (
                base_font.pixelSize() <= 0 and base_font.pointSizeF() > 10.5
            ):
                base_font.setPointSizeF(9.75)
                app.setFont(base_font)

        _android_boot_t0 = time.monotonic()

        def _resync_geometry() -> None:
            if not shiboken6.isValid(bridge) or getattr(editor, "_torn_down", False):
                return
            win = getattr(editor, "window", None)
            apply_fn = getattr(editor, "apply_responsive_layout", None)
            if win is not None and shiboken6.isValid(win) and callable(apply_fn):
                apply_fn(win.width(), win.height())

        def _sync_initial_android_layout() -> None:
            if not shiboken6.isValid(bridge) or getattr(editor, "_torn_down", False):
                return
            _resync_geometry()
            bundle = _android_bundle_dir()
            if bundle is not None:
                try:
                    bundle.mkdir(parents=True, exist_ok=True)
                    (bundle / "ui_ready.flag").write_text("1", encoding="utf-8")
                    print(
                        f"[boot-timing] ui_ready_since_bridge_ms="
                        f"{(time.monotonic() - _android_boot_t0) * 1000:.1f}"
                    )
                except OSError:
                    pass
            if (
                os.environ.get("SOLIDWRITING_INTENT_URL")
                or os.environ.get("SOLIDWRITING_SHARED_TEXT")
                or os.environ.get(INTENT_ERROR_ENV)
            ):
                bridge.dispatch_startup_env(skip_file_path=True)
            QTimer.singleShot(350, bridge, _resync_geometry)

        QTimer.singleShot(0, bridge, _sync_initial_android_layout)

        if _android_bundle_dir() is not None:
            intent_timer = QTimer(bridge)
            intent_timer.setInterval(600)
            intent_timer.timeout.connect(lambda: poll_pending_intent(bridge))
            intent_timer.start()
            bridge._intent_poll_timer = intent_timer  # type: ignore[attr-defined]
    return bridge
