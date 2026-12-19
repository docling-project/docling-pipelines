# Design

## Context

See `proposal.md` for motivation. Backend behavior that drives the UX decisions below:

- **Block shape.** `ocr` is `{enabled, engine, mode, engine_options}` and is identical for both providers. Operator metadata supplies the descriptions, the engine and mode `valid_values`, and the defaults.
- **Partial and empty blocks.** A non-empty `ocr` block is a usable OCR block, even when partial: the backend fills in the missing keys with its defaults. `null`, absent and `{}` are not usable.
- **VLM replaces OCR.** For both providers, OCR settings are ignored while `vlm_pipeline` is set, including an empty `{}` object (`null` and absent mean no VLM).
- **Deprecated `docling_serve` fields.** `do_ocr`, `ocr_engine` and `ocr_languages` are still applied by the backend when there is no usable OCR block, and are ignored when there is one. This does not change.
- **`engine_options`.** Keys depend on the engine. `docling_serve` honors only `lang`. For `docling_library`, a key the selected engine does not support makes OCR fall back to defaults with only a log warning, and nothing rejects it beforehand.

## Decisions

### D1. One shared, metadata-driven OCR section

The Extract panel renders one OCR section for either provider. It is props-driven (the displayed values, the metadata `ocr` node and one `onChange`), has no provider branching, and reuses Carbon `Toggle` and `Dropdown`, `DefinitionTooltip` and `JsonTextArea`. It contains no provider-specific configuration or persistence logic; provider-specific helper text is passed in as props. It follows the properties panel's existing read-only conventions, like the other Extract controls, and defines no read-only behavior of its own.

Tooltips (`description`), dropdown items (`valid_values`, raw strings) and defaults all come from the metadata, which is used when configuration values are absent. There are no hardcoded engine or mode lists. If the active provider's metadata has no `ocr` schema, the section is not rendered, and there is no separate degraded state. A defensive fallback value is added only where a concrete need exists, following how the panel already falls back for other metadata defaults. Labels and helper text stay in `Extract.messages.ts`.

The UI resolves OCR values only from the canonical `ocr` block and the metadata defaults. It does not consider the deprecated `docling_serve` keys (`do_ocr`, `ocr_engine`, `ocr_languages`), which are not read, used to derive values, migrated or removed, and the backend keeps supporting them. A `docling_serve` node that only has deprecated keys can therefore run with different settings than the section displays, until an OCR block is persisted. That block then takes precedence over the deprecated keys.

### D2. Persistence through the panel's controller refs

Every OCR edit calls one panel-level function that persists `{ ...textExtractionRef.current, provider_config: next }` with a single `update(ATTR.TEXT_EXTRACTION, ...)`, like the existing toggles. A new pure helper only computes the next `provider_config` (no React, no writes), so the persisted shape is unit testable.

An edit changes only the edited key of `provider_config.ocr`, whether or not the block exists yet (D4). Other `provider_config` keys and other `ocr` keys are preserved, and clearing `engine_options` removes the key.

### D3. VLM gating applies to both providers

The OCR section is hidden while `provider_config.vlm_pipeline` is configured, for either provider, because OCR settings have no effect then. "Configured" means not null or absent, so an empty `{}` object counts for both providers. This does not depend on the panel having a VLM control: the serve panel has none, but a saved serve flow can still contain `vlm_pipeline`. The stored `ocr` block is not modified. The library VLM toggle's description gains a sentence stating that it replaces OCR.

### D4. Metadata defaults as display fallbacks

The same rules apply to both providers, and the OCR section behaves like the other metadata-driven Extract controls.

- **Display.** Stored `ocr` values are shown as they are. Any key that is not set shows its metadata default as a fallback, including every key when the node has no usable block (`null`, absent or `{}`). The dependent controls follow the toggle as usual.
- **Persistence.** An edit sets the edited key in `provider_config.ocr` through the normal panel update (D2). If the block does not exist yet, it is created holding the edited key, with no special handling and no extra keys written. A non-empty block with missing keys is valid, and the backend fills them with its own defaults (see Context).

### D5. `engine_options` is a plain JSON editor

`engine_options` uses `JsonTextArea` and persists only valid JSON objects. Changing the engine keeps it, so the user's input is not discarded silently. The helper text states that the keys depend on the engine, advises reviewing them when changing the engine, and notes that `docling_serve` only uses `lang`.

## Risks / Trade-offs

- **Retained `engine_options` can be incompatible with a newly selected engine.** On `docling_library`, OCR then silently falls back to defaults. The UI does not validate keys per engine and only advises reviewing them in the helper text. Accepted because the editor is free-form by design.
