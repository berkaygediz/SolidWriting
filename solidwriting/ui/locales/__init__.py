# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Interface string catalogs shipped with SolidWriting."""

from __future__ import annotations

from typing import Final

from solidwriting.ui.locales import (
    az,
    de,
    el,
    en,
    es,
    fr,
    ja,
    ko,
    pt_BR,
    ru,
    rw,
    tr,
    zh_CN,
)

# Native display names for locales whose complete catalogs ship here.
LOCALE_NAMES: Final[dict[str, str]] = {
    "az": "Az\u0259rbaycanca",
    "de": "Deutsch",
    "el": "\u0395\u03bb\u03bb\u03b7\u03bd\u03b9\u03ba\u03ac",
    "en": "English",
    "es": "Espa\u00f1ol",
    "fr": "Fran\u00e7ais",
    "ja": "\u65e5\u672c\u8a9e",
    "ko": "\ud55c\uad6d\uc5b4",
    "pt_BR": "Portugu\u00eas (Brasil)",
    "ru": "\u0420\u0443\u0441\u0441\u043a\u0438\u0439",
    "rw": "Kinyarwanda",
    "tr": "T\u00fcrk\u00e7e",
    "zh_CN": "\u4e2d\u6587",
}

CATALOGS: Final[dict[str, dict[str, str]]] = {
    "az": az.STRINGS,
    "de": de.STRINGS,
    "el": el.STRINGS,
    "en": en.STRINGS,
    "es": es.STRINGS,
    "fr": fr.STRINGS,
    "ja": ja.STRINGS,
    "ko": ko.STRINGS,
    "pt_BR": pt_BR.STRINGS,
    "ru": ru.STRINGS,
    "rw": rw.STRINGS,
    "tr": tr.STRINGS,
    "zh_CN": zh_CN.STRINGS,
}

__all__ = ["CATALOGS", "LOCALE_NAMES"]
