# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
from dataclasses import replace

from unified_libs.textprep.layout_core import (
    clear_cache,
    measure_natural_width,
    prepare_with_segments,
)

from solidwriting.formats.pdf import font_resolver
from solidwriting.formats.pdf.measure_context import PdfMeasureContext
from solidwriting.layout import metrics, prepare_cache
from solidwriting.layout.clones import HANGUL_FONT_FAMILY
from solidwriting.layout.custom_registry import (
    CustomFontDef,
    CustomFontFaceBytes,
    CustomFontFaces,
    FontsConfig,
    FontSizing,
    active_font_registry,
    create_font_registry,
    set_active_font_registry,
)
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import Paragraph, Run


def test_prepare_cache_tracks_hangul_context_and_style_lifetime(monkeypatch):
    monkeypatch.setattr(prepare_cache, "_active_hangul_fallback", None)
    previous = metrics.swap_measure_context(None)
    prepare_cache._SEG_MEMO.clear()
    try:
        style = replace(DEFAULT_CHAR_STYLE, font_family="Arial", caps=True)
        paragraph = Paragraph(
            id="dependency", revision=0, runs=(Run("left 한 right", style),),
            style=DEFAULT_PARA_STYLE,
        )
        cache = prepare_cache.PrepareCache()
        no_fallback = cache.get(paragraph)
        assert any(entry[1][0] is style for entry in prepare_cache._SEG_MEMO.values())
        prepare_cache.set_active_hangul_fallback(HANGUL_FONT_FAMILY)
        fallback = cache.get(paragraph)
        assert len(fallback[0].runs) > len(no_fallback[0].runs)
        assert prepare_cache.PrepareCache().get(paragraph) == fallback
        prepare_cache.set_active_hangul_fallback(None)
        assert cache.get(paragraph) == no_fallback

        plain = replace(paragraph, runs=(Run("WiWiWi broad thin letters", style),))
        old = cache.get(plain)
        metrics.set_measure_context(PdfMeasureContext())
        changed = cache.get(plain)
        assert changed == prepare_cache.PrepareCache().get(plain)
        assert changed[0].prepared.items[0].natural_width != old[0].prepared.items[0].natural_width
    finally:
        metrics.set_measure_context(previous)
        prepare_cache._SEG_MEMO.clear()


def test_pdf_measure_cache_tracks_script_and_custom_faces(monkeypatch):
    monkeypatch.setattr(prepare_cache, "_active_hangul_fallback", None)
    registry_before = active_font_registry()
    try:
        context = PdfMeasureContext()
        context.font = "400 16px Arimo"
        without = context.measure_text("한").width
        prepare_cache.set_active_hangul_fallback(HANGUL_FONT_FAMILY)
        with_fallback = context.measure_text("한").width
        assert with_fallback != without
        assert with_fallback == _context_with_font(context.font).measure_text("한").width
        prepare_cache.set_active_hangul_fallback(None)
        assert context.measure_text("한").width == without

        family = "PrepareDependencyFont"
        config = FontsConfig(fonts=(
            CustomFontDef(family, CustomFontFaces("memory.ttf"), FontSizing(0.8, 0.2)),
        ))
        widths = []
        for filename in ("Arimo-Regular.ttf", "Cousine-Regular.ttf"):
            registry = create_font_registry()
            registry.register(config)
            set_active_font_registry(registry)
            face = CustomFontFaceBytes(
                family, "Regular", (font_resolver.fonts_dir() / filename).read_bytes()
            )
            font_resolver.register_custom_font_bytes((face,))
            context.font = f"400 16px {family}"
            widths.append(context.measure_text("WiWiWiWi").width)
            assert widths[-1] == _context_with_font(context.font).measure_text("WiWiWiWi").width
        assert widths[0] != widths[1]
        face = CustomFontFaceBytes(
            family, "Regular", (font_resolver.fonts_dir() / "Arimo-Regular.ttf").read_bytes()
        )
        font_resolver.register_custom_font_bytes((face,))
        assert context.measure_text("WiWiWiWi").width == widths[0]
    finally:
        set_active_font_registry(registry_before)


def _context_with_font(font):
    context = PdfMeasureContext()
    context.font = font
    return context


def test_face_byte_changes_invalidate_preparation_without_context_swap():
    previous_context = metrics.swap_measure_context(PdfMeasureContext())
    previous_registry = active_font_registry()
    registry = create_font_registry()
    family = "PrepareReplacementFace"
    registry.register(FontsConfig(fonts=(
        CustomFontDef(family, CustomFontFaces("memory.ttf"), FontSizing(0.8, 0.2)),
    )))
    set_active_font_registry(registry)
    style = replace(DEFAULT_CHAR_STYLE, font_family=family, font_size_px=16)
    paragraph = Paragraph(
        id="replace-face", revision=0, runs=(Run("WiWiWiWi", style),),
        style=DEFAULT_PARA_STYLE,
    )
    spec = f"400 16px {family}"
    try:
        fonts = font_resolver.fonts_dir()
        arimo = (fonts / "Arimo-Regular.ttf").read_bytes()
        cousine = (fonts / "Cousine-Regular.ttf").read_bytes()
        font_resolver.register_custom_font_bytes((CustomFontFaceBytes(family, "Regular", arimo),))
        cache = prepare_cache.PrepareCache()
        old = cache.get(paragraph)[0].prepared.items[0].natural_width
        old_low = measure_natural_width(prepare_with_segments("WiWiWiWi", spec))
        generation = metrics.measure_context_generation()
        font_resolver.register_custom_font_bytes((CustomFontFaceBytes(family, "Regular", arimo),))
        assert metrics.measure_context_generation() == generation

        font_resolver.register_custom_font_bytes((CustomFontFaceBytes(family, "Regular", cousine),))
        changed = cache.get(paragraph)[0].prepared.items[0].natural_width
        fresh = prepare_cache.PrepareCache().get(paragraph)[0].prepared.items[0].natural_width
        changed_low = measure_natural_width(prepare_with_segments("WiWiWiWi", spec))
        assert changed != old
        assert changed == fresh
        assert changed_low != old_low
        assert changed_low == changed

        generation = metrics.measure_context_generation()
        font_resolver.clear_custom_font_bytes(registry)
        assert metrics.measure_context_generation() > generation
        assert cache.get(paragraph)[0].prepared.items[0].natural_width != changed
    finally:
        font_resolver.clear_custom_font_bytes(registry)
        set_active_font_registry(previous_registry)
        metrics.set_measure_context(previous_context)


def test_lazy_builtin_face_load_does_not_invalidate_measurements(monkeypatch, tmp_path):
    data = (font_resolver.fonts_dir() / "Arimo-Regular.ttf").read_bytes()
    (tmp_path / "lazy.ttf").write_bytes(data)
    monkeypatch.setattr(font_resolver, "_LOADED", {})
    monkeypatch.setattr(font_resolver, "_RESOLVE_MEMO", {})
    monkeypatch.setattr(font_resolver, "fonts_dir", lambda: tmp_path)
    generation = metrics.measure_context_generation()
    font_resolver._ensure("lazy.ttf")
    assert metrics.measure_context_generation() == generation


def test_registry_switch_remeasures_identically_named_faces():
    previous_context = metrics.swap_measure_context(PdfMeasureContext())
    previous_registry = active_font_registry()
    family = "PrepareRegistrySwitch"
    spec = f"400 16px {family}"
    registries = []
    try:
        for filename in ("Arimo-Regular.ttf", "Cousine-Regular.ttf"):
            registry = create_font_registry()
            registry.register(FontsConfig(fonts=(
                CustomFontDef(family, CustomFontFaces("memory.ttf"), FontSizing(0.8, 0.2)),
            )))
            set_active_font_registry(registry)
            data = (font_resolver.fonts_dir() / filename).read_bytes()
            face = CustomFontFaceBytes(family, "Regular", data)
            font_resolver.register_custom_font_bytes((face,))
            registries.append(registry)
        widths = []
        for registry in (registries[0], registries[1], registries[0]):
            set_active_font_registry(registry)
            widths.append(measure_natural_width(prepare_with_segments("WiWiWiWi", spec)))
        assert widths[0] != widths[1]
        assert widths[2] == widths[0]
    finally:
        for registry in registries:
            font_resolver.clear_custom_font_bytes(registry)
        set_active_font_registry(previous_registry)
        metrics.set_measure_context(previous_context)


def test_active_registry_definition_change_invalidates_prepared_measurement():
    previous_context = metrics.swap_measure_context(PdfMeasureContext())
    previous_registry = active_font_registry()
    registry = create_font_registry()
    family = "PrepareRegistryDefinition"
    spec = f"400 16px {family}"
    set_active_font_registry(registry)
    try:
        data = (font_resolver.fonts_dir() / "Cousine-Regular.ttf").read_bytes()
        font_resolver.register_custom_font_bytes((CustomFontFaceBytes(family, "Regular", data),))
        before = measure_natural_width(prepare_with_segments("WiWiWiWi", spec))
        registry.register(FontsConfig(fonts=(
            CustomFontDef(family, CustomFontFaces("memory.ttf"), FontSizing(0.8, 0.2)),
        )))
        after = measure_natural_width(prepare_with_segments("WiWiWiWi", spec))
        assert after != before
    finally:
        font_resolver.clear_custom_font_bytes(registry)
        set_active_font_registry(previous_registry)
        metrics.set_measure_context(previous_context)


def test_namespaced_prepared_cache_retains_safe_registry_entries():
    previous_context = metrics.swap_measure_context(PdfMeasureContext())
    previous_registry = active_font_registry()
    first = create_font_registry()
    second = create_font_registry()
    try:
        set_active_font_registry(first)
        initial = prepare_with_segments("WiWiWi", "400 16px Arimo")
        set_active_font_registry(second)
        other = prepare_with_segments("WiWiWi", "400 16px Arimo")
        set_active_font_registry(first)
        reused = prepare_with_segments("WiWiWi", "400 16px Arimo")
        assert reused.widths is initial.widths
        assert other.widths is not initial.widths
        clear_cache()
        fresh = prepare_with_segments("WiWiWi", "400 16px Arimo")
        assert reused == fresh
    finally:
        set_active_font_registry(previous_registry)
        metrics.set_measure_context(previous_context)


def test_prepared_measurement_changes_with_fallback_switch():
    previous_context = metrics.swap_measure_context(PdfMeasureContext())
    previous_fallback = prepare_cache.active_fallback_for("hangul")
    try:
        prepare_cache.set_active_hangul_fallback(None)
        plain = prepare_with_segments("한", "400 16px Arimo")
        prepare_cache.set_active_hangul_fallback(HANGUL_FONT_FAMILY)
        fallback = prepare_with_segments("한", "400 16px Arimo")
        assert measure_natural_width(plain) != measure_natural_width(fallback)
        prepare_cache.set_active_hangul_fallback(None)
        assert prepare_with_segments("한", "400 16px Arimo") == plain
        prepare_cache.set_active_hangul_fallback(HANGUL_FONT_FAMILY)
        assert prepare_with_segments("한", "400 16px Arimo") == fallback
    finally:
        prepare_cache.set_active_hangul_fallback(previous_fallback)
        metrics.set_measure_context(previous_context)
