# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Android packaging manifest/spec, lifecycle bridge, intent, and platform guard tests."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest
from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import (
    QEventPoint,
    QInputMethodEvent,
    QKeyEvent,
    QPointingDevice,
    QTouchEvent,
)
from PySide6.QtWidgets import QApplication, QToolButton

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.integrations.meshranium.policy import MeshraniumConsentStore
from solidwriting.integrations.meshranium.protocol import (
    MeshraniumEnvelope,
    MeshraniumResponse,
    build_meshranium_url,
)
from solidwriting.integrations.meshranium.server import MeshraniumIpcServer
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.android_entry import (
    install_android_bridge,
    is_android_environment,
    poll_pending_intent,
    stage_content_uri,
    write_path_or_content_uri,
)
from solidwriting.ui.platform_profile import ANDROID_PROFILE, DESKTOP_PROFILE
from solidwriting.ui.preference_store import (
    MemoryPreferenceStore,
    preference_store,
    set_preference_store,
)
from solidwriting.ui.speech_engine import build_speech_command

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_android_manifest_and_pysidedeploy_spec_are_valid() -> None:
    manifest_path = REPO_ROOT / "packaging" / "android" / "AndroidManifest.xml"
    root = ET.fromstring(manifest_path.read_text(encoding="utf-8"))
    assert root.attrib["package"] == "io.github.berkaygediz.solidwriting"
    manifest_text = manifest_path.read_text(encoding="utf-8")
    for token in (
        "android.intent.action.MAIN",
        "android.intent.action.VIEW",
        "android.intent.action.SEND",
        'android:windowSoftInputMode="adjustResize"',
        'android:allowBackup="false"',
        'android:dataExtractionRules="@xml/data_extraction_rules"',
        'android:fullBackupContent="@xml/backup_rules"',
        'android:targetSdkVersion="36"',
    ):
        assert token in manifest_text
    android_ns = "{http://schemas.android.com/apk/res/android}"
    permissions = [
        el.attrib[f"{android_ns}name"] for el in root.findall("uses-permission")
    ]
    assert permissions == ["android.permission.INTERNET"]
    activity = root.find("application/activity")
    assert activity is not None
    filters = activity.findall("intent-filter")
    data_elements = [el for flt in filters for el in flt.findall("data")]
    schemes = {
        el.attrib.get(f"{android_ns}scheme")
        for el in data_elements
        if f"{android_ns}scheme" in el.attrib
    }
    assert schemes == {"content", "meshranium"}
    assert "file" not in schemes
    mime_types = {
        el.attrib[f"{android_ns}mimeType"]
        for el in data_elements
        if f"{android_ns}mimeType" in el.attrib
    }
    for mime in (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/vnd.ms-word.document.macroEnabled.12",
        "application/vnd.oasis.opendocument.text",
        "application/vnd.oasis.opendocument.text-template",
        "application/vnd.oasis.opendocument.text-flat-xml",
        "application/msword",
        "application/rtf",
        "text/markdown",
        "text/html",
    ):
        assert mime in mime_types, mime
    browsable_filters = [
        flt
        for flt in filters
        if any(
            cat.attrib.get(f"{android_ns}name") == "android.intent.category.BROWSABLE"
            for cat in flt.findall("category")
        )
    ]
    assert len(browsable_filters) == 1
    mesh_data = browsable_filters[0].findall("data")
    assert {el.attrib.get(f"{android_ns}scheme") for el in mesh_data} == {"meshranium"}
    assert {el.attrib.get(f"{android_ns}host") for el in mesh_data} == {"solidwriting"}
    assert {
        el.attrib.get(f"{android_ns}pathPattern") for el in mesh_data
    } == {"/documentize", "/share_word_to_solidwriting"}
    for flt in filters:
        if flt is browsable_filters[0]:
            continue
        assert not any(
            cat.attrib.get(f"{android_ns}name") == "android.intent.category.BROWSABLE"
            for cat in flt.findall("category")
        )

    for legacy in (
        "pysidedeploy.spec",
        "build_fedora_android.sh",
        "py311_bundle.py",
    ):
        assert not (REPO_ROOT / "packaging" / "android" / legacy).exists()

    win_ps1 = (
        REPO_ROOT / "packaging" / "android" / "build_windows_android.ps1"
    ).read_text(encoding="utf-8")
    assert "adb.exe" in win_ps1
    assert "build_windows_native_apk.py" in win_ps1
    assert "--pdf-runtime" in win_ps1
    assert "build_fedora_android.sh" not in win_ps1
    assert "WslDistro" not in win_ps1


def test_android_document_allowlists_include_html_and_mime_mapping() -> None:
    from solidwriting.ui.android_entry import SUPPORTED_INTENT_EXTENSIONS

    for extension in (".html", ".htm"):
        assert extension in SUPPORTED_INTENT_EXTENSIONS
    java = (
        REPO_ROOT
        / "packaging"
        / "android"
        / "windows_native"
        / "templates"
        / "SolidWritingActivity.java"
    ).read_text(encoding="utf-8")
    bootstrap = (
        REPO_ROOT
        / "packaging"
        / "android"
        / "windows_native"
        / "bootstrap_android.py"
    ).read_text(encoding="utf-8")
    assert '".html", ".htm"' in java
    assert 'case "text/html":' in java
    assert 'return ".html";' in java
    assert '".html", ".htm"' in bootstrap


def test_android_lifecycle_bridge_touch_keyboard_back_pause_and_intents(
    build: Any,
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert is_android_environment({"ANDROID_ARGUMENT": "1"}, platform="linux") is True
    assert is_android_environment({}, platform="android") is True
    assert is_android_environment({}, platform="win32") is False

    editor = build(doc=doc_of("Android mobile baseline"), ribbon=True)
    bridge = install_android_bridge(editor, qapp, force=True, recovery_dir=tmp_path)
    assert bridge is not None
    assert editor.touch_simulation_enabled() is True

    # Soft keyboard inset adjusts viewport bottom margin so caret stays visible.
    assert bridge.apply_keyboard_inset(280) == 280
    assert editor.view.viewportMargins().bottom() == 280
    assert bridge.apply_keyboard_inset(0) == 0
    assert editor.view.viewportMargins().bottom() == 0

    # Back navigation pops backstage -> drawer -> exit cleanly.
    editor.open_start_screen()
    assert editor._backstage_surface is not None
    back_ev = QKeyEvent(QEvent.Type.KeyPress, int(Qt.Key.Key_Back), Qt.KeyboardModifier.NoModifier)
    assert bridge.eventFilter(editor.window, back_ev) is True
    assert editor._backstage_surface is None

    editor.toggle_outline()
    assert editor.outline_open() is True
    assert bridge.handle_back_pressed() == "drawer"
    assert editor.outline_open() is False
    assert bridge.handle_back_pressed() == "exit"

    # onPause persists an encrypted AutoRecovery snapshot.
    saved = bridge.on_pause()
    assert bridge.pause_count == 1
    assert saved is not None and saved.is_file()
    assert saved.suffix == ".sw-recovery"

    # ACTION_SEND and protocol Meshranium handoff intents insert/open cleanly.
    assert bridge.dispatch_intent("android.intent.action.SEND", text=" SharedSnippet") is True
    all_text = " ".join(
        r.text for blk in editor.runtime.doc.blocks for r in getattr(blk, "runs", ())
    )
    assert "SharedSnippet" in all_text
    handoff = MeshraniumEnvelope(
        v=1,
        id="android-meshranium-handoff",
        origin="mobile",
        app="solidwriting",
        action="documentize",
        payload={
            "source": {
                "title": "MeshNote",
                "content": "Meshranium handoff content",
            }
        },
    )
    previous_preferences = preference_store()
    memory_preferences = MemoryPreferenceStore()
    memory_preferences.set_item("sw-meshranium-enabled", "on")
    memory_preferences.set_item(
        "sw-meshranium-permissions",
        json.dumps({"allowed_apps": {"scheme": True}}),
    )
    set_preference_store(memory_preferences)
    monkeypatch.setenv("SOLIDWRITING_CONFIG_HOME", str(tmp_path / "config"))
    try:
        MeshraniumConsentStore().grant("scheme")
        assert bridge.dispatch_intent(
            "android.intent.action.VIEW", url=build_meshranium_url(handoff)
        ) is True
    finally:
        set_preference_store(previous_preferences)
    handoff_text = " ".join(
        r.text for blk in editor.runtime.doc.blocks for r in getattr(blk, "runs", ())
    )
    assert "Meshranium handoff content" in handoff_text

    # ACTION_VIEW opens a .docx document cleanly.
    sample_doc = DocumentBuilder.create().paragraph("Intent DOCX Loaded").build()
    res = write_docx(sample_doc)
    docx_bytes = res.bytes if hasattr(res, "bytes") else bytes(res)
    sample_path = tmp_path / "mobile_intent.docx"
    sample_path.write_bytes(docx_bytes)
    assert bridge.dispatch_intent("android.intent.action.VIEW", path=sample_path) is True
    assert editor.runtime.doc.blocks[0].runs[0].text == "Intent DOCX Loaded"


def test_android_platform_guards_for_speech_and_meshranium(monkeypatch: Any) -> None:
    assert build_speech_command(1.0, platform="android") is None
    monkeypatch.setenv("ANDROID_ARGUMENT", "1")
    srv = MeshraniumIpcServer(
        lambda env: MeshraniumResponse(id=env.id, status="ok"),
    )
    srv.start()
    assert srv.running is False


def test_native_windows_apk_manifest_libs_xml_and_package(tmp_path: Path) -> None:
    import importlib.util
    import zipfile

    script_path = (
        REPO_ROOT / "packaging" / "android" / "windows_native" / "build_windows_native_apk.py"
    )
    spec = importlib.util.spec_from_file_location("sw_win_apk_builder", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    assert mod.strip_lib_prefix_suffix("libQt6Core_arm64-v8a.so") == "Qt6Core_arm64-v8a"
    assert mod.strip_lib_prefix_suffix("libshiboken6.abi3.so") == "shiboken6.abi3"

    libs_xml = mod.generate_libs_xml(
        ["libc++_shared.so", "libQt6Core_arm64-v8a.so"],
        ["libpython3.14.so", "libshiboken6.abi3.so"],
    )
    libs_root = ET.fromstring(libs_xml)
    arrays = {
        el.attrib["name"]: [child.text for child in el.findall("item")]
        for el in libs_root.findall("array")
    }
    assert arrays["qt_libs"] == ["arm64-v8a;c++_shared", "arm64-v8a;Qt6Core_arm64-v8a"]
    assert arrays["bundled_libs"] == ["arm64-v8a;python3.14", "arm64-v8a;shiboken6.abi3"]

    manifest_src = REPO_ROOT / "packaging" / "android" / "AndroidManifest.xml"
    manifest_xml = mod.generate_manifest_xml(manifest_src)
    assert "io.github.berkaygediz.solidwriting.SolidWritingActivity" in manifest_xml
    manifest_root = ET.fromstring(manifest_xml)
    assert "package" not in manifest_root.attrib
    assert manifest_root.find("uses-sdk") is None
    assert "extractNativeLibs" not in manifest_xml
    assert 'android:name="android.app.lib_name" android:value="solidwriting"' in manifest_xml

    app_zip = tmp_path / "solidwriting_app.zip"
    mod.package_solidwriting_zip(REPO_ROOT, app_zip)
    with zipfile.ZipFile(app_zip) as zf:
        names = set(zf.namelist())
        assert "solidwriting/__main__.py" in names
        assert "solidwriting/ui/android_entry.py" in names
        for legal_name in (
            "LICENSE",
            "NOTICE",
            "THIRD_PARTY_NOTICES.md",
            "COPYING",
            "COPYING.LESSER",
            "LICENSE.PYTHON",
        ):
            assert legal_name in names
        assert "unified_libs/__init__.py" in names
        for package in mod.UNIFIED_LIBS_ROOT_PACKAGES:
            assert f"unified_libs/{package}/__init__.py" in names
        for rel in mod.REQUIRED_UNIFIED_LIBS_FILES:
            assert f"unified_libs/{rel}" in names
        assert "unified_libs/xml/nodes.py" in names
        assert "unified_libs/ooxml/wml/__init__.py" in names
        assert not any(n.endswith(".pyc") for n in names)
        assert not any(n.endswith(".c") for n in names)


def test_native_windows_apk_rejects_incomplete_unified_libs(tmp_path: Path) -> None:
    import importlib.util

    script_path = (
        REPO_ROOT / "packaging" / "android" / "windows_native" / "build_windows_native_apk.py"
    )
    spec = importlib.util.spec_from_file_location(
        "sw_win_apk_builder_unified_libs", script_path
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    package_root = tmp_path / "unified-libs" / "src" / "unified_libs"
    package_root.mkdir(parents=True)
    (package_root / "__init__.py").write_text("", encoding="utf-8")
    repo_root = tmp_path / "repo"
    (repo_root / "solidwriting").mkdir(parents=True)
    (repo_root / "solidwriting" / "__init__.py").write_text("", encoding="utf-8")
    dest = tmp_path / "solidwriting_app.zip"
    with pytest.raises(RuntimeError, match="missing required files"):
        mod.package_solidwriting_zip(repo_root, dest)
    assert not dest.exists()


def test_native_windows_apk_disables_android_style_extraction() -> None:
    import importlib.util

    script_path = (
        REPO_ROOT / "packaging" / "android" / "windows_native" / "build_windows_native_apk.py"
    )
    spec = importlib.util.spec_from_file_location("sw_win_apk_builder_style", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    manifest_src = REPO_ROOT / "packaging" / "android" / "AndroidManifest.xml"
    manifest_xml = mod.generate_manifest_xml(manifest_src)
    assert (
        'android:name="android.app.extract_android_style" android:value="none"'
        in manifest_xml
    )


def test_android_legacy_fedora_build_path_removed() -> None:
    android_dir = REPO_ROOT / "packaging" / "android"
    assert not (android_dir / "build_fedora_android.sh").exists()
    assert not (android_dir / "py311_bundle.py").exists()
    assert not (android_dir / "pysidedeploy.spec").exists()
    ps1 = (android_dir / "build_windows_android.ps1").read_text(encoding="utf-8")
    assert "Fedora" not in ps1
    assert "WSL" not in ps1.upper()
    assert "windows_native\\build_windows_native_apk.py" in ps1


def test_android_bridge_dispatch_startup_env(
    build: Any, qapp: QApplication, tmp_path: Path
) -> None:
    editor = build(doc=doc_of("Startup env test"), ribbon=True)
    bridge = install_android_bridge(editor, qapp, force=True, recovery_dir=tmp_path)
    assert bridge is not None

    sample_doc = DocumentBuilder.create().paragraph("Env Path Opened").build()
    res = write_docx(sample_doc)
    docx_bytes = res.bytes if hasattr(res, "bytes") else bytes(res)
    sample_path = tmp_path / "startup.docx"
    sample_path.write_bytes(docx_bytes)

    assert bridge.dispatch_startup_env({"SOLIDWRITING_OPEN_PATH": str(sample_path)}) is True
    assert editor.runtime.doc.blocks[0].runs[0].text == "Env Path Opened"
    assert (
        bridge.dispatch_startup_env(
            {
                "SOLIDWRITING_OPEN_PATH": str(sample_path),
                "SOLIDWRITING_SHARED_TEXT": " IgnoredWait",
            },
            skip_file_path=True,
        )
        is True
    )


def test_android_touch_tap_double_tap_and_handle_drag(
    build: Any, qapp: QApplication, tmp_path: Path
) -> None:
    editor = build(doc=doc_of("Hello Android World"), ribbon=True)
    editor.window.resize(1000, 700)
    editor.window.show()
    qapp.processEvents()
    install_android_bridge(editor, qapp, force=True, recovery_dir=tmp_path)

    # Locate the middle of "Android" in viewport coordinates.
    block = editor.runtime.doc.blocks[0]
    rect = editor._seam_caret_rect(DocPosition(block_id=block.id, offset=8))
    assert rect is not None
    xy = editor._page_to_viewport_xy(rect.page_index, rect.x, rect.y + rect.height / 2.0)
    assert xy is not None
    tap_pt = QPointF(xy[0], xy[1])

    dev = QPointingDevice(
        "touchscreen",
        2,
        QPointingDevice.DeviceType.TouchScreen,
        QPointingDevice.PointerType.Finger,
        QPointingDevice.Capability.Position,
        10,
        3,
    )
    p_down = QEventPoint(0, QEventPoint.State.Pressed, tap_pt, tap_pt)
    p_up = QEventPoint(0, QEventPoint.State.Released, tap_pt, tap_pt)
    ctrl = editor._touch_controller
    assert ctrl.handle_event(
        QTouchEvent(QEvent.Type.TouchBegin, dev, Qt.KeyboardModifier.NoModifier, [p_down])
    )
    assert ctrl.handle_event(
        QTouchEvent(QEvent.Type.TouchEnd, dev, Qt.KeyboardModifier.NoModifier, [p_up])
    )
    assert editor.runtime.selection is not None
    assert editor.runtime.selection.focus.offset > 0

    # A real second touch tap within the double-tap window selects the word
    # "Android" (offsets 6..13) instead of letting the previous tap's timing
    # window or synthetic double press escalate to a paragraph selection.
    p_down2 = QEventPoint(0, QEventPoint.State.Pressed, tap_pt, tap_pt)
    p_up2 = QEventPoint(0, QEventPoint.State.Released, tap_pt, tap_pt)
    assert ctrl.handle_event(
        QTouchEvent(QEvent.Type.TouchBegin, dev, Qt.KeyboardModifier.NoModifier, [p_down2])
    )
    assert ctrl.handle_event(
        QTouchEvent(QEvent.Type.TouchEnd, dev, Qt.KeyboardModifier.NoModifier, [p_up2])
    )
    sel = editor.runtime.selection
    assert sel is not None and not sel.is_collapsed and sel.focus.offset == 13

    # Dragging the end handle extends selection toward the end of the line.
    end_rect = editor._seam_caret_rect(DocPosition(block_id=block.id, offset=18))
    assert end_rect is not None
    end_xy = editor._page_to_viewport_xy(
        end_rect.page_index, end_rect.x, end_rect.y + end_rect.height / 2.0
    )
    assert end_xy is not None
    editor._on_touch_handle_drag("end", QPoint(round(end_xy[0]), round(end_xy[1])))
    sel_after = editor.runtime.selection
    assert sel_after is not None and sel_after.focus.offset > sel.focus.offset


def test_paint_view_ime_query_and_backspace_replacement(
    build: Any, qapp: QApplication, tmp_path: Path
) -> None:
    editor = build(doc=doc_of("Abcd"), ribbon=True)
    install_android_bridge(editor, qapp, force=True, recovery_dir=tmp_path)

    assert editor.view.testAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled) is True
    assert editor.view.inputMethodQuery(Qt.InputMethodQuery.ImEnabled) is True
    editor.readonly = True
    assert editor.view.inputMethodQuery(Qt.InputMethodQuery.ImEnabled) is False
    editor.readonly = False

    block = editor.runtime.doc.blocks[0]
    pos = DocPosition(block_id=block.id, offset=4)
    editor.set_selection(DocSelection(anchor=pos, focus=pos))
    assert editor.view.inputMethodQuery(Qt.InputMethodQuery.ImSurroundingText) == "Abcd"
    assert editor.view.inputMethodQuery(Qt.InputMethodQuery.ImCursorPosition) == 4
    editor.set_selection(
        DocSelection(anchor=DocPosition(block_id=block.id, offset=1), focus=pos)
    )
    assert editor.view.inputMethodQuery(Qt.InputMethodQuery.ImCurrentSelection) == "bcd"
    editor.set_selection(DocSelection(anchor=pos, focus=pos))

    ev = QInputMethodEvent("", [])
    ev.setCommitString("Z", -1, 1)
    editor.ime.handle(ev)
    assert editor.runtime.doc.blocks[0].runs[0].text == "AbcZ"

    # Portrait tablet mobile profile hides vertical ruler & zoom slider.
    pstate = editor.apply_responsive_layout(
        753, 1204, platform_profile=ANDROID_PROFILE
    )
    assert pstate.viewport_class == "tablet_portrait"
    assert editor.vruler.isHidden() is True
    assert editor.zoom_slider.isHidden() is True
    assert editor.toolbar.minimumWidth() == 0
    assert editor.statusbar.minimumWidth() == 0


def test_android_content_uri_stage_and_write(tmp_path: Path) -> None:
    src = tmp_path / "sample.docx"
    src.write_bytes(b"PK-test")
    assert stage_content_uri(src) == src

    out = tmp_path / "written.bin"
    write_path_or_content_uri(out, b"hello-bytes")
    assert out.read_bytes() == b"hello-bytes"

    # Non-existent content:// URIs fail cleanly with OSError instead of mangling paths.
    try:
        stage_content_uri("content://org.example.missing/doc/1", cache_dir=tmp_path)
    except OSError as exc:
        assert "content://" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("Expected OSError for unreadable content URI")


def test_native_windows_apk_generates_splash_and_theme() -> None:
    import importlib.util

    script_path = (
        REPO_ROOT / "packaging" / "android" / "windows_native" / "build_windows_native_apk.py"
    )
    spec = importlib.util.spec_from_file_location("sw_win_apk_builder_splash", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    splash_xml = mod.generate_splash_xml()
    styles_xml = mod.generate_styles_xml()
    manifest_xml = mod.generate_manifest_xml(
        REPO_ROOT / "packaging" / "android" / "AndroidManifest.xml"
    )
    assert "@mipmap/ic_launcher" in splash_xml
    assert "Theme.SolidWriting.Splash" in styles_xml
    assert "@drawable/splash_background" in styles_xml
    assert 'android:theme="@style/Theme.SolidWriting.Splash"' in manifest_xml


def test_android_bridge_polls_pending_intent_json(
    build: Any, qapp: QApplication, tmp_path: Path
) -> None:
    import json

    editor = build(doc=doc_of("Hot intent baseline"), ribbon=True)
    bridge = install_android_bridge(editor, qapp, force=True, recovery_dir=tmp_path)
    assert bridge is not None

    bundle_dir = tmp_path / "pybundle"
    bundle_dir.mkdir(parents=True, exist_ok=True)
    pending_file = bundle_dir / "pending_intent.json"
    pending_file.write_text(
        json.dumps({"action": "android.intent.action.SEND", "text": " FromMeshranium"}),
        encoding="utf-8",
    )

    assert poll_pending_intent(bridge, bundle_dir=bundle_dir) is True
    assert not pending_file.exists()
    text_now = " ".join(
        r.text for blk in editor.runtime.doc.blocks for r in getattr(blk, "runs", ())
    )
    assert "FromMeshranium" in text_now


def test_phone_portrait_narrow_hides_rulers_and_compacts_statusbar_and_start_screen(
    build: Any, qapp: QApplication
) -> None:
    editor = build(doc=doc_of("Phone portrait responsive"), ribbon=True)
    state = editor.apply_responsive_layout(
        384, 832, platform_profile=ANDROID_PROFILE
    )
    editor.window.resize(384, 832)
    editor.window.show()
    qapp.processEvents()
    assert editor.window.width() == 384

    assert state.profile_9 == "phone_portrait_narrow"
    assert not editor.ruler_row.isVisible()
    assert not editor.vruler.isVisible()
    assert not editor.ruler_corner.isVisible()
    assert not editor.zoom_slider.isVisible()
    assert not editor.focus_view_btn.isVisible()

    # Re-applying ruler visibility after opening/switching documents must still
    # respect the phone portrait profile.
    editor._apply_ruler_visibility()
    assert not editor.ruler_row.isVisible()
    assert not editor.vruler.isVisible()

    editor.open_start_screen()
    qapp.processEvents()
    assert editor._backstage is not None
    assert editor._backstage._compact_rail is True
    assert editor._backstage.template_rows == 2
    editor.close_start_screen()


def test_narrow_phone_ribbon_tabs_scroll_instead_of_clipping(
    build: Any, qapp: QApplication
) -> None:
    editor = build(doc=doc_of("Narrow phone ribbon"), ribbon=True)
    editor.window.resize(384, 832)
    editor.window.show()
    editor.apply_responsive_layout(384, 832, platform_profile=ANDROID_PROFILE)
    qapp.processEvents()

    buttons = list(editor.toolbar._buttons.values())
    clipped = [b for b in buttons if bool(b.property("narrow_clipped"))]
    visible = [b for b in buttons if not b.isHidden()]
    assert len(visible) >= 5
    assert clipped == [], "mobile tabs must stay on a horizontally scrollable strip"
    assert editor.toolbar.header_review.isHidden()
    assert all(
        b.width() >= b.fontMetrics().horizontalAdvance(b.text()) for b in visible
    )
    assert all(b.height() >= 44 for b in visible)
    assert editor.toolbar._tab_scroll.horizontalScrollBar().maximum() > 0
    overflow = editor._ribbon_ctl._overflow_btn
    assert overflow is not None and not overflow.isVisible()

    # A narrow desktop window still clips tabs into the overflow menu.
    editor.apply_responsive_layout(
        384, 832, touch_sim=False, platform_profile=DESKTOP_PROFILE
    )
    qapp.processEvents()
    desktop_clipped = [
        b for b in buttons if bool(b.property("narrow_clipped"))
    ]
    assert desktop_clipped, "desktop narrow strip should keep clipping"
    assert editor.toolbar._tab_scroll.horizontalScrollBar().maximum() == 0

    # Restoring desktop width restores all clipped tabs back onto the strip.
    editor.apply_responsive_layout(
        1280, 800, touch_sim=False, platform_profile=DESKTOP_PROFILE
    )
    editor.window.resize(1280, 800)
    qapp.processEvents()
    assert not editor.toolbar.header_review.isHidden()
    assert not any(bool(b.property("narrow_clipped")) for b in buttons)
    assert all(not b.isHidden() for b in desktop_clipped)


def test_mobile_ribbon_phone_tabs_and_bodies_scroll_without_overlap(
    build: Any, qapp: QApplication
) -> None:
    editor = build(doc=doc_of("Phone ribbon overflow"), ribbon=True)
    try:
        for width, height in ((360, 640), (390, 844)):
            editor.window.resize(width, height)
            editor.window.show()
            editor.apply_responsive_layout(
                width, height, platform_profile=ANDROID_PROFILE
            )
            qapp.processEvents()
            qapp.processEvents()
            toolbar = editor.toolbar
            viewport = toolbar._tab_scroll.viewport()
            visible_tabs = [b for b in toolbar._buttons.values() if b.isVisibleTo(toolbar)]
            assert len(visible_tabs) >= 5
            first_tab = visible_tabs[0]
            first_pos = first_tab.mapTo(viewport, QPoint(0, 0))
            assert 0 <= first_pos.x() and first_pos.x() + first_tab.width() <= viewport.width() + 1
            for button in visible_tabs:
                assert button.width() >= button.fontMetrics().horizontalAdvance(
                    button.text()
                )
                assert button.height() >= 44
                assert button.width() <= viewport.width(), "each tab must fit the strip"
            tab_bar = toolbar._tab_scroll.horizontalScrollBar()
            assert tab_bar.maximum() > 0
            tab_bar.setValue(tab_bar.maximum())
            qapp.processEvents()
            last_tab = visible_tabs[-1]
            last_pos = last_tab.mapTo(viewport, QPoint(0, 0))
            assert last_pos.x() >= 0
            assert last_pos.x() + last_tab.width() <= viewport.width() + 1
            tab_bar.setValue(0)
            overflow = editor._ribbon_ctl._overflow_btn
            assert overflow is not None and not overflow.isVisible()
            qat = toolbar._qat_slot
            assert qat.isVisibleTo(toolbar)
            assert all(
                b.isVisibleTo(toolbar)
                for b in qat.findChildren(QToolButton)
                if b.objectName() == "sw-qat-btn"
            )
            assert (
                toolbar._bodies_scroll.horizontalScrollBarPolicy()
                == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            )
            hbar = toolbar._bodies_scroll.horizontalScrollBar()
            assert hbar.maximum() > 0
            assert toolbar._bodies_scroll.height() >= toolbar._bodies.height() - 1
            assert toolbar._bodies_scroll.verticalScrollBar().maximum() == 0
            assert toolbar.mobile_focus_btn.isVisibleTo(editor.window) is False
            for hidden_btn in (
                toolbar.mobile_back_btn,
                toolbar.mobile_documents_btn,
                toolbar.mobile_background_btn,
            ):
                assert hidden_btn.isVisibleTo(editor.window) is False
            assert toolbar.title_status_label.width() > 0

        # A narrow desktop window keeps the desktop ribbon behavior.
        editor.apply_responsive_layout(
            360, 640, platform_profile=DESKTOP_PROFILE
        )
        qapp.processEvents()
        assert editor.toolbar.mobile_back_btn.isVisibleTo(editor.window) is False
        assert editor.toolbar._bodies_scroll.horizontalScrollBarPolicy() == (
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
    finally:
        editor.destroy()


def test_android_system_back_pops_focus_read_drawer_backstage_dialog_and_root(
    build: Any, qapp: QApplication, tmp_path: Path
) -> None:
    from PySide6.QtWidgets import QLabel

    from solidwriting.ui.android_entry import install_android_bridge
    from solidwriting.ui.dialog_shell import DialogShellOptions, create_dialog_shell
    from solidwriting.ui.surface_manager import has_open_surface

    editor = build(doc=doc_of("Android back history"), ribbon=True)
    try:
        editor.set_platform_profile(ANDROID_PROFILE)
        editor.window.resize(360, 640)
        editor.window.show()
        qapp.processEvents()
        bridge = install_android_bridge(editor, qapp, force=True, recovery_dir=tmp_path)
        assert bridge is not None

        def send_back(target: Any) -> QKeyEvent:
            event = QKeyEvent(
                QEvent.Type.KeyPress,
                int(Qt.Key.Key_Back),
                Qt.KeyboardModifier.NoModifier,
            )
            QApplication.sendEvent(target, event)
            qapp.processEvents()
            return event

        assert editor.mobile_toggle_focus_fullscreen() is True
        assert editor._focus_view is True
        focus_back = send_back(editor.view.viewport())
        assert focus_back.isAccepted()
        assert editor._focus_view is False

        assert editor.toggle_read_mode(True) is True
        read_back = send_back(editor.view)
        assert read_back.isAccepted()
        assert editor._read_mode_active is False

        editor.set_outline_open(True)
        qapp.processEvents()
        assert editor.outline_open() is True
        drawer_back = send_back(editor.view.viewport())
        assert drawer_back.isAccepted()
        assert editor.outline_open() is False

        editor.open_start_screen()
        qapp.processEvents()
        assert editor._backstage_surface is not None
        backstage_back = send_back(editor.view)
        assert backstage_back.isAccepted()
        assert editor._backstage_surface is None
        assert editor.root_stack.currentWidget() is editor.editor_shell

        shell = create_dialog_shell(
            DialogShellOptions(prefix="sw-backtest", title="Back Test", width=300)
        )
        shell.body_layout.addWidget(QLabel("sheet body", shell.body))
        shell.show()
        qapp.processEvents()
        assert has_open_surface()
        dialog_back = send_back(editor.view)
        assert dialog_back.isAccepted()
        assert not has_open_surface()

        # At the root the bridge reports exit and leaves the key to Android so
        # the task moves to the background instead of closing the process.
        assert bridge.handle_back_pressed() == "exit"
        root_event = QKeyEvent(
            QEvent.Type.KeyPress,
            int(Qt.Key.Key_Back),
            Qt.KeyboardModifier.NoModifier,
        )
        assert bridge.eventFilter(editor.view, root_event) is False
    finally:
        editor.destroy()


def test_mobile_background_action_uses_android_task_bridge_and_desktop_minimizes(
    build: Any, qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    from solidwriting.ui import android_entry

    mobile = build(
        doc=doc_of("Mobile background action"), ribbon=True, platform_profile=ANDROID_PROFILE
    )
    try:
        mobile.window.resize(360, 640)
        mobile.window.show()
        qapp.processEvents()
        calls: list[str] = []
        monkeypatch.setattr(android_entry, "is_android_environment", lambda *a, **k: True)
        monkeypatch.setattr(
            android_entry,
            "move_android_task_to_background",
            lambda: calls.append("native") or True,
        )
        assert mobile.mobile_background_or_minimize() == "background"
        assert calls == ["native"]
        assert mobile.window.isMinimized() is False
        monkeypatch.setattr(
            android_entry, "move_android_task_to_background", lambda: False
        )
        assert mobile.mobile_background_or_minimize() == "background_failed"
    finally:
        mobile.destroy()

    desktop = build(
        doc=doc_of("Desktop minimize unchanged"), ribbon=True, platform_profile=DESKTOP_PROFILE
    )
    try:
        desktop.window.resize(800, 600)
        desktop.window.show()
        qapp.processEvents()

        def _unexpected() -> bool:
            raise AssertionError("desktop minimize must not call the Android bridge")

        monkeypatch.setattr(android_entry, "move_android_task_to_background", _unexpected)
        assert desktop.mobile_background_or_minimize() == "minimized"
        assert desktop.window.isMinimized() is True
        desktop.window.showNormal()
    finally:
        desktop.destroy()
