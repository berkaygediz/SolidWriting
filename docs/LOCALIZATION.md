# Localization

SolidWriting ships thirteen complete interface catalogs: English, Azerbaijani,
German, Greek, Spanish, French, Japanese, Korean, Brazilian Portuguese, Russian,
Kinyarwanda, Turkish, and Simplified Chinese.

## Catalog layout

- Locale modules live in `solidwriting/ui/locales/`.
- Every catalog exposes the same keys and the same native display name.
- `solidwriting/ui/locales/__init__.py` selects the active catalog.
- Changing the language updates the open window without restarting.

## Rules

- Never concatenate translated fragments; use a complete message key.
- Keep mnemonic ampersands and keyboard accelerators intact.
- Format numbers and dates through locale-aware helpers.
- Escape document content before inserting it into translated rich text.
- Add new keys to every catalog in the same change.
- Turkish, German, and Greek strings are checked for length so buttons do not
  clip in compact layouts.

## Testing

Localization tests verify key parity, native display names, missing-key fallbacks,
and live language switching. Run the localization tests after touching any
locale file:

```bash
uv run python -m pytest tests/test_localization_and_meshranium_ui.py
```
