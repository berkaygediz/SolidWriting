# Architecture

SolidWriting separates editing state from pagination and presentation, so the
same model runs on desktop and in the Android packaging pipeline.

## Layers

- `solidwriting.model` defines blocks, runs, styles, and document operations.
- `solidwriting.layout` measures text, lays out pages, tables, lists, and
  equations, and produces page trees for rendering.
- `solidwriting.io` imports and exports DOCX, ODT, RTF, HTML, Markdown, and PDF,
  and owns recalculation helpers.
- `solidwriting.editor` dispatches commands, tracks undo/redo state, and exposes
  editor state to the shell.
- `solidwriting.input` maps keys, selection, IME composition, and clipboard
  actions to editor commands.
- `solidwriting.ui` contains the Qt application shell, ribbon, panes, dialogs,
  and canvas painting pipeline.
- `solidwriting.integrations` contains the Meshranium MCP integration and its
  policy and consent handling.

## Shared libraries

Standard-library-only helpers live in the sibling `unified-libs` repository and
import as `unified_libs`. The package provides text segmentation, XML tree query
helpers, compound-file, font obfuscation, crypto, formula, hyphenation, text
preparation, math, legacy binary document (`msdoc`), OOXML units/schema/theme plus
WordprocessingML IR and decoders (`ooxml`), and Open Packaging Convention (`opc`)
modules. No module depends on Qt. Lower-level format libraries may depend one-way
on base packages such as `unified_libs.xml`; dependencies are acyclic and
documented in the `unified-libs` README. Application adapters in
`solidwriting.formats` map neutral library records onto the SolidWriting document
model.

## Data flow

1. The importer loads a document into the model.
2. The layout engine measures blocks and emits a pending page tree. Large
   documents lay out progressively and report progress to the UI.
3. The canvas adapter renders the current page window from the scene and paint
   layer. Only visible pages are mounted.
4. Editor commands mutate the model and mark affected blocks or pages dirty.
5. Exporters consume the model and layout output without depending on Qt.

## Dependency boundaries

`model`, `layout`, `editor`, `input`, and `io` do not import `solidwriting.ui`
or PySide6. `formats` code is pure Python. The UI layer may depend on all lower
layers. `tools/check_architecture.py` checks for import cycles and boundary
violations.

## Threading

Long-running PDF export and background work run outside the UI thread and report
progress through Qt signals or a cancellable callback. Only the UI thread mutates
the document model, unless a command explicitly works on an isolated copy.
