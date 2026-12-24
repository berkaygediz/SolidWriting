# UI and UX Specification

SolidWriting is a local-first desktop and mobile word processor with a
document-first desktop UI and a compact mobile shell for touch screens.

## Workspace themes

Seven palettes ship in 2.1.0: Light, Dark, High Contrast, Frutiger Aero, Classic
98, Luna, and Aqua. Every theme defines the same semantic tokens, including
surface, text, accent, border, and focus colors. Contrast tests verify readable
combinations in each palette.

## Shell layout

- The title bar hosts the application mark, quick navigation, and mobile actions.
- The ribbon groups document, formatting, insert, layout, review, and view tools.
- The Backstage rail exposes Start, New, Open, Info, Recover, Export, Print, and
  Settings pages.
- The canvas centers pages when they fit and anchors them to the viewport edge
  when zoomed wider than the available space.
- The status bar reports page, word, language, and save state.

## Dialogs and panels

Dialogs use single-column layouts on narrow widths and two-column layouts on
wide screens. Primary actions are placed on the right in wide action bars and
stack vertically in compact layouts. Command palettes size themselves to their
visible results and keep keyboard focus stable.

## Mobile behavior

On Android the application uses a single title bar with Home and Commands
actions, large touch targets, scrollable ribbon strips, and a reduced-motion
profile when the platform requests it.

## Accessibility

All controls have accessible names and tooltips. Focus rings stay visible in
every theme. Touch targets remain at least 36 pixels in the mobile shell and
keyboard navigation covers every dialog.
