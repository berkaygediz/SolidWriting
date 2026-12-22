# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Persistent layout caches must identify the active font metrics and bytes."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace
from typing import Any

import pytest
from e2e_helpers import build as build  # noqa: F401 - fixture re-export
from e2e_helpers import doc_of

from solidwriting.formats.pdf import font_resolver
from solidwriting.layout import page_cache
from solidwriting.layout.custom_registry import (
    CustomFontDef,
    CustomFontFaces,
    FontsConfig,
    FontSizing,
    active_font_registry,
    create_font_registry,
    set_active_font_registry,
)
from solidwriting.layout.engine import create_layout_engine


@pytest.fixture
def restore_active_font_registry() -> Any:
    """Keep this module's active registry from leaking into other tests."""
    previous = active_font_registry()
    yield
    set_active_font_registry(previous)


def _custom_font(source: str, *, ascent: float = 0.9, descent: float = 0.25) -> CustomFontDef:
    return CustomFontDef(
        family="Metric Font",
        faces=CustomFontFaces(regular=source),
        sizing=FontSizing(ascent=ascent, descent=descent),
    )


def _custom_font_document(text: str = "cached custom-font metrics") -> Any:
    document = doc_of(text)
    paragraph = document.blocks[0]
    run = paragraph.runs[0]
    styled_run = replace(
        run,
        style=replace(run.style, font_family="Metric Font"),
    )
    return replace(
        document,
        blocks=(replace(paragraph, runs=(styled_run,)),),
    )


def _first_line(editor: Any) -> Any:
    placed = next(block for block in editor.tree.pages[0].blocks if block.block_id == "p0")
    return placed.lines[0]


def _line_signature(editor: Any) -> tuple[tuple[Any, ...], ...]:
    placed = next(block for block in editor.tree.pages[0].blocks if block.block_id == "p0")
    return tuple(
        (
            line.height,
            line.ascent,
            tuple(
                (fragment.start_offset, fragment.end_offset, fragment.width)
                for fragment in line.fragments
            ),
        )
        for line in placed.lines
    )


def test_page_cache_environment_tracks_registry_metrics_and_rejects_both_stores(
    build: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    restore_active_font_registry: None,
) -> None:
    """A same-document registry metric change must miss page and engine caches."""
    monkeypatch.setattr(page_cache, "cache_directory", lambda: tmp_path)
    registry = create_font_registry()
    font_path = font_resolver.fonts_dir() / "Arimo-Regular.ttf"
    registry.register(
        # The editor's resolver currently falls back to Arimo until custom bytes
        # are registered; sizing still controls its actual custom line metrics.
        FontsConfig(fonts=(_custom_font(str(font_path)),))
    )
    set_active_font_registry(registry)
    document = _custom_font_document()

    first_editor = build(doc=document)
    environment_before = first_editor._page_cache_environment()
    assert first_editor._page_cache_environment() == environment_before
    line_before = _first_line(first_editor)
    assert page_cache.write_page_cache(
        document,
        environment=environment_before,
        pages=first_editor.tree.pages,
    ) is not None
    engine_stub = SimpleNamespace(
        **{name: {"sentinel": name} for name in page_cache.ENGINE_CACHE_TIERS}
    )
    assert page_cache.write_engine_cache(
        document,
        environment=environment_before,
        engine=engine_stub,
    ) is not None

    with pytest.warns(UserWarning, match="redefined with different faces/sizing"):
        registry.register(
            FontsConfig(fonts=(_custom_font(str(font_path), ascent=0.7, descent=0.2),))
        )
    environment_after = first_editor._page_cache_environment()
    assert environment_after != environment_before
    assert page_cache.open_page_cache(document, environment=environment_after) is None
    assert page_cache.read_engine_cache(document, environment=environment_after) is None

    second_editor = build(doc=document)
    assert second_editor._cache_env == environment_after
    assert not second_editor._cache_tree_installed
    line_after = _first_line(second_editor)
    assert (line_after.height, line_after.ascent) != (line_before.height, line_before.ascent)

    fresh_tree = create_layout_engine().layout(document)
    fresh_line = next(
        block for block in fresh_tree.pages[0].blocks if block.block_id == "p0"
    ).lines[0]
    assert (line_after.height, line_after.ascent) == (fresh_line.height, fresh_line.ascent)


def test_page_cache_environment_tracks_loaded_custom_font_byte_replacement(
    build: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Valid face bytes swapped at one registry key invalidate both persisted caches."""
    monkeypatch.setattr(page_cache, "cache_directory", lambda: tmp_path)
    previous_registry = active_font_registry()
    registry = create_font_registry()
    face_path = font_resolver.fonts_dir() / "Arimo-Regular.ttf"
    definition = _custom_font(str(face_path))
    registry.register(FontsConfig(fonts=(definition,)))
    set_active_font_registry(registry)
    face_key = registry.face_key("Metric Font", "Regular")
    sentinel = object()
    previous_face = font_resolver._LOADED.get(face_key, sentinel)
    previous_resolve_memo = dict(font_resolver._RESOLVE_MEMO)
    equivalent_face_key: str | None = None
    equivalent_previous_face: object = sentinel
    document = _custom_font_document("WWWWiiii MMMM wwww " * 100)
    editors: list[Any] = []
    original_definitions = registry.all()
    original_state = registry.font_state

    try:
        arimo_bytes = face_path.read_bytes()
        tinos_bytes = (font_resolver.fonts_dir() / "Tinos-Regular.ttf").read_bytes()
        font_resolver.register_font(face_key, arimo_bytes, overwrite=True)
        first_editor = build(doc=document)
        editors.append(first_editor)
        environment_before = first_editor._cache_env
        assert str(face_path) not in environment_before
        before_signature = _line_signature(first_editor)
        assert registry.all() == original_definitions
        assert registry.font_state == original_state
        assert page_cache.write_page_cache(
            document,
            environment=environment_before,
            pages=first_editor.tree.pages,
        ) is not None
        assert page_cache.write_engine_cache(
            document,
            environment=environment_before,
            engine=first_editor.engine,
        ) is not None

        equivalent_registry = create_font_registry()
        equivalent_registry.register(FontsConfig(fonts=(definition,)))
        equivalent_face_key = equivalent_registry.face_key("Metric Font", "Regular")
        equivalent_previous_face = font_resolver._LOADED.get(equivalent_face_key, sentinel)
        font_resolver.register_font(
            equivalent_face_key, arimo_bytes, overwrite=True
        )
        set_active_font_registry(equivalent_registry)
        equivalent_environment = first_editor._page_cache_environment()
        assert equivalent_environment == environment_before
        equivalent_store = page_cache.open_page_cache(
            document,
            environment=equivalent_environment,
        )
        assert equivalent_store is not None
        equivalent_store.close()
        assert page_cache.read_engine_cache(
            document,
            environment=equivalent_environment,
        ) is not None
        set_active_font_registry(registry)

        font_resolver.register_font(face_key, tinos_bytes, overwrite=True)
        environment_after = first_editor._page_cache_environment()
        assert environment_after != environment_before
        assert registry.all() == original_definitions
        assert registry.font_state == original_state
        assert page_cache.open_page_cache(document, environment=environment_after) is None
        assert page_cache.read_engine_cache(document, environment=environment_after) is None

        second_editor = build(doc=document)
        editors.append(second_editor)
        assert second_editor._cache_env == environment_after
        assert not second_editor._cache_tree_installed
        after_signature = _line_signature(second_editor)
        fresh_tree = create_layout_engine().layout(document)
        fresh_signature = tuple(
            (
                line.height,
                line.ascent,
                tuple(
                    (fragment.start_offset, fragment.end_offset, fragment.width)
                    for fragment in line.fragments
                ),
            )
            for placed in fresh_tree.pages[0].blocks
            if placed.block_id == "p0"
            for line in placed.lines
        )
        assert after_signature == fresh_signature
        assert after_signature != before_signature
    finally:
        for editor in editors:
            editor.destroy()
        for key, previous in (
            (face_key, previous_face),
            (equivalent_face_key, equivalent_previous_face),
        ):
            if key is None:
                continue
            if previous is sentinel:
                font_resolver._LOADED.pop(key, None)
            else:
                font_resolver._LOADED[key] = previous
        font_resolver._RESOLVE_MEMO.clear()
        font_resolver._RESOLVE_MEMO.update(previous_resolve_memo)
        set_active_font_registry(previous_registry)


def test_page_cache_environment_hashes_custom_face_bytes_at_the_same_path(
    build: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    restore_active_font_registry: None,
) -> None:
    """A local font replacement changes the environment even at an unchanged path."""
    font_path = tmp_path / "local-face.ttf"
    font_path.write_bytes(b"first face bytes")
    registry = create_font_registry()
    registry.register(FontsConfig(fonts=(_custom_font(str(font_path)),)))
    set_active_font_registry(registry)
    editor = build(doc=doc_of("local custom font"))

    before = editor._page_cache_environment()
    assert editor._page_cache_environment() == before
    font_path.write_bytes(b"different face bytes at the same path")
    after = editor._page_cache_environment()

    assert after != before
    loaded_face = SimpleNamespace(data=b"resolved custom bytes one")
    monkeypatch.setitem(
        font_resolver._LOADED,
        registry.face_key("Metric Font", "Regular"),
        loaded_face,
    )
    loaded_before = editor._page_cache_environment()
    monkeypatch.setattr(loaded_face, "data", b"resolved custom bytes two")
    assert editor._page_cache_environment() != loaded_before


def test_page_cache_environment_hashes_lazy_bundled_font_assets(
    build: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    restore_active_font_registry: None,
) -> None:
    """Bundled files are fingerprinted before lazy resolver loading reaches them."""
    editor = build(doc=doc_of("bundled font fingerprint"))
    assets_before = tmp_path / "font-assets-before"
    assets_after = tmp_path / "font-assets-after"
    assets_before.mkdir()
    assets_after.mkdir()
    for assets in (assets_before, assets_after):
        (assets / "Arimo-Regular.ttf").write_bytes(b"bundled regular")
    (assets_before / "NotoSansSC-Regular.ttf").write_bytes(b"lazy fallback one")
    (assets_after / "NotoSansSC-Regular.ttf").write_bytes(b"lazy fallback two")
    monkeypatch.setattr(font_resolver, "fonts_dir", lambda: assets_before)
    monkeypatch.setattr(font_resolver, "_LOADED", {})

    before = editor._page_cache_environment()
    monkeypatch.setattr(font_resolver, "fonts_dir", lambda: assets_after)
    after = editor._page_cache_environment()

    assert after != before


def test_font_resolver_digest_snapshot_is_safe_during_concurrent_registration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Registration waits for a stable resolver-face digest snapshot."""
    snapshot_paused = Event()
    continue_snapshot = Event()
    writer_started = Event()
    writer_finished = Event()

    class PausingItemsDict(dict[str, Any]):
        def items(self) -> Any:
            source = super().items()

            def paused_items() -> Any:
                iterator = iter(source)
                first = next(iterator, None)
                if first is None:
                    return
                yield first
                snapshot_paused.set()
                if not continue_snapshot.wait(timeout=2):
                    raise TimeoutError("test did not release the face snapshot")
                yield from iterator

            return paused_items()

    loaded = PausingItemsDict(
        {"existing.ttf": SimpleNamespace(content_digest="existing", data=b"face")}
    )
    monkeypatch.setattr(font_resolver, "_LOADED", loaded)
    monkeypatch.setattr(
        font_resolver,
        "FontFace",
        lambda file, data: SimpleNamespace(
            file=file,
            data=data,
            content_digest="new",
        ),
    )

    digest_result: list[tuple[tuple[str, str], ...]] = []
    errors: list[BaseException] = []

    def read_digests() -> None:
        try:
            digest_result.append(font_resolver.loaded_face_digests())
        except BaseException as error:  # capture worker errors for the test thread
            errors.append(error)

    def register_face() -> None:
        try:
            writer_started.set()
            font_resolver._register_font(
                "new.ttf",
                b"new face",
                True,
                invalidate=False,
            )
            writer_finished.set()
        except BaseException as error:  # capture worker errors for the test thread
            errors.append(error)

    reader = Thread(target=read_digests)
    writer = Thread(target=register_face)
    reader.start()
    try:
        assert snapshot_paused.wait(timeout=2)
        writer.start()
        assert writer_started.wait(timeout=2)
        assert not writer_finished.wait(timeout=0.05)
    finally:
        continue_snapshot.set()
        reader.join(timeout=2)
        if writer.ident is not None:
            writer.join(timeout=2)

    assert not reader.is_alive()
    assert not writer.is_alive()
    assert not errors
    assert digest_result == [(("existing.ttf", "existing"),)]
    assert writer_finished.is_set()
    assert loaded["new.ttf"].content_digest == "new"


def test_page_cache_environment_does_not_reuse_unresolvable_custom_sources(
    build: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    restore_active_font_registry: None,
) -> None:
    """Opaque custom URLs receive mount-local cache identities."""
    monkeypatch.setattr(page_cache, "cache_directory", lambda: tmp_path)
    registry = create_font_registry()
    registry.register(
        FontsConfig(fonts=(_custom_font("https://fonts.invalid/metric.ttf"),))
    )
    set_active_font_registry(registry)
    document = doc_of("opaque custom font")
    first_editor = build(doc=document)
    first_environment = first_editor._page_cache_environment()
    assert "https://fonts.invalid/metric.ttf" not in first_environment
    assert first_editor._page_cache_environment() == first_environment
    assert first_editor._validated_cache_environment() is None
    assert page_cache.write_page_cache(
        document,
        environment=first_environment,
        pages=first_editor.tree.pages,
    ) is not None

    second_editor = build(doc=document)
    second_environment = second_editor._page_cache_environment()
    assert second_environment != first_environment
    assert page_cache.open_page_cache(document, environment=second_environment) is None


def test_page_cache_environment_uses_editor_layout_options_not_global_fallback_state(
    build: Any,
    monkeypatch: pytest.MonkeyPatch,
    restore_active_font_registry: None,
) -> None:
    """Editor fallback and locale options are stable cache dependencies."""
    editor = build(doc=doc_of("editor fallback options"))
    base = editor._page_cache_environment()
    from solidwriting.layout import prepare_cache

    monkeypatch.setattr(prepare_cache, "_active_cjk_fallback", "transient global")
    assert editor._page_cache_environment() == base
    monkeypatch.setattr(editor.engine, "_cjk_fallback", "Noto Sans SC")
    assert editor._page_cache_environment() != base


def test_same_shell_skips_persistence_after_font_registry_mutation(
    build: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    restore_active_font_registry: None,
) -> None:
    """A new layout in this shell cannot be written under its mount-time key."""
    monkeypatch.setattr(page_cache, "cache_directory", lambda: tmp_path)
    registry = create_font_registry()
    font_path = font_resolver.fonts_dir() / "Arimo-Regular.ttf"
    registry.register(FontsConfig(fonts=(_custom_font(str(font_path)),)))
    set_active_font_registry(registry)
    document = _custom_font_document()
    editor = build(doc=document)
    old_line = _first_line(editor)

    with pytest.warns(UserWarning, match="redefined with different faces/sizing"):
        registry.register(
            FontsConfig(fonts=(_custom_font(str(font_path), ascent=0.7, descent=0.2),))
        )
    editor.tree = editor.engine.layout(document)
    editor.view.layer.set_tree(editor.tree)
    new_line = _first_line(editor)
    assert (new_line.height, new_line.ascent) != (old_line.height, old_line.ascent)

    editor._start_engine_cache_read()
    assert editor._engine_cache_load is None
    editor._persist_page_cache()
    editor._persist_engine_cache()

    assert list(tmp_path.iterdir()) == []
