/* SolidWriting Web persisted settings.
 *
 * Theme names and palette metadata mirror the desktop semantic tokens; every
 * setting here is backed by a real effect in the web shell and persisted in
 * localStorage (with safe fallbacks when storage is unavailable).
 */
(function (global) {
  "use strict";

  const STORAGE_KEY = "solidwriting-web-settings-v1";

  const THEMES = [
    { id: "light", label: "Light", description: "White pages on light grey." },
    { id: "dark", label: "Dark", description: "Dark chrome with white pages." },
    { id: "warm_paper", label: "Warm Paper", description: "Parchment tones and sepia accents." },
    { id: "slate", label: "Slate", description: "Blue-slate chrome with white pages." },
    { id: "high_contrast", label: "High Contrast", description: "Black background with gold accents." },
  ];
  const THEME_IDS = THEMES.map((theme) => theme.id);

  const DEFAULT_SETTINGS = Object.freeze({
    theme: "light",
    animations: true,
    smoothZoom: true,
    caretBlink: true,
    caretGlide: true,
    autosave: true,
    autosaveDelay: 1100,
    showStatusBar: true,
    ribbonDensity: "comfortable",
  });

  function defaultSettings(prefersReducedMotion) {
    const base = Object.assign({}, DEFAULT_SETTINGS);
    if (prefersReducedMotion) {
      base.animations = false;
      base.smoothZoom = false;
      base.caretBlink = false;
      base.caretGlide = false;
    }
    return base;
  }

  function isThemeId(value) {
    return typeof value === "string" && THEME_IDS.includes(value);
  }

  function normalizeTheme(value, fallback) {
    return isThemeId(value) ? value : isThemeId(fallback) ? fallback : "light";
  }

  function sanitizeSettings(raw, fallback) {
    const base = Object.assign({}, DEFAULT_SETTINGS, fallback || {});
    base.theme = normalizeTheme(base.theme, "light");
    if (!raw || typeof raw !== "object") return base;
    const out = Object.assign({}, base);
    out.theme = normalizeTheme(raw.theme, base.theme);
    for (const key of ["animations", "smoothZoom", "caretBlink", "caretGlide", "autosave", "showStatusBar"]) {
      if (typeof raw[key] === "boolean") out[key] = raw[key];
    }
    if (raw.ribbonDensity === "comfortable" || raw.ribbonDensity === "compact") {
      out.ribbonDensity = raw.ribbonDensity;
    }
    if (typeof raw.autosaveDelay === "number" && Number.isFinite(raw.autosaveDelay)) {
      out.autosaveDelay = Math.round(Math.max(300, Math.min(10000, raw.autosaveDelay)));
    }
    return out;
  }

  function loadSettings(storage, prefersReducedMotion, key) {
    const defaults = defaultSettings(Boolean(prefersReducedMotion));
    const store = storage || (typeof localStorage !== "undefined" ? localStorage : null);
    if (!store || typeof store.getItem !== "function") return defaults;
    try {
      const text = store.getItem(key || STORAGE_KEY);
      if (!text) return defaults;
      return sanitizeSettings(JSON.parse(text), defaults);
    } catch (_err) {
      return defaults;
    }
  }

  function saveSettings(settings, storage, key) {
    const store = storage || (typeof localStorage !== "undefined" ? localStorage : null);
    if (!store || typeof store.setItem !== "function") return false;
    const clean = sanitizeSettings(settings, DEFAULT_SETTINGS);
    try {
      store.setItem(key || STORAGE_KEY, JSON.stringify(clean));
      return true;
    } catch (_err) {
      return false;
    }
  }

  function resetSettings() {
    return Object.assign({}, DEFAULT_SETTINGS);
  }

  function themeMeta(id) {
    return THEMES.find((theme) => theme.id === id) || THEMES[0];
  }

  function animationsActive(settings) {
    return Boolean(settings && settings.animations);
  }

  const api = {
    STORAGE_KEY,
    THEMES,
    THEME_IDS,
    DEFAULT_SETTINGS,
    defaultSettings,
    sanitizeSettings,
    loadSettings,
    saveSettings,
    resetSettings,
    normalizeTheme,
    isThemeId,
    themeMeta,
    animationsActive,
  };

  global.SolidWritingSettings = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
