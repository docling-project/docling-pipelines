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

The Extract panel renders one OCR section for either provider. It is props-driven (the displayed values, the metadata `ocr` node, `readOnly`, and one `onChange`), has no provider branching, and reuses Carbon `Toggle` and `Dropdown`, `DefinitionTooltip`, `ReadOnlyFieldValue`, `InlineNotification`, and `JsonTextArea`. It contains no provider-specific configuration or persistence logic; provider-specific helper text is passed in as props.

In read-only mode, the section aligns with the existing read-only pattern in `Extract.tsx`: it receives `readOnly: boolean`, displays non-editable values using `ReadOnlyFieldValue` for fields (enabled state, engine, mode), and passes `readOnly` to `JsonTextArea`.

Tooltips (`description`) for enabled, engine, and mode, dropdown items (`valid_values`), and defaults all come from the metadata, which is used when configuration values are absent. There are no hardcoded engine or mode lists. Dropdown items display localized labels defined in `Extract.messages.ts` (providing clean formatting for values such as `pdf_aware_layout_regions`), falling back to the raw string if no translation message exists, while persisting the original metadata string value. Dependent controls (engine, mode, engine options) are rendered within `common.subSection` when OCR is enabled, consistent with the VLM, ASR, and Standard pipeline sections. As a targeted exception, `engine_options` tooltip and placeholder are localized per provider in `Extract.messages.ts` (see D5). If the active provider's metadata has no `ocr` schema, the section is not rendered, and there is no separate degraded state. A defensive fallback value is added only where a concrete need exists, following how the panel already falls back for other metadata defaults. Labels and helper text stay in `Extract.messages.ts`.

The UI resolves OCR values only from the canonical `ocr` block and the metadata defaults. It does not consider the deprecated `docling_serve` keys (`do_ocr`, `ocr_engine`, `ocr_languages`), which are not read, used to derive values, migrated or removed, and the backend keeps supporting them. A `docling_serve` node that only has deprecated keys can therefore run with different settings than the section displays, until an OCR block is persisted. That block then takes precedence over the deprecated keys.

### D2. Persistence through the panel's controller refs

Every OCR edit calls one panel-level function that persists `{ ...textExtractionRef.current, provider_config: next }` with a single `update(ATTR.TEXT_EXTRACTION, ...)`, like the existing toggles. A new pure helper only computes the next `provider_config` (no React, no writes), so the persisted shape is unit testable.

An edit changes only the edited key of `provider_config.ocr`, whether or not the block exists yet (D4). Other `provider_config` keys and other `ocr` keys are preserved. Explicitly entering `{}` in `engine_options` persists an empty object (`engine_options: {}`), whereas clearing the input removes the `engine_options` key entirely.

### D3. VLM gating applies to both providers

The OCR controls are hidden while `provider_config.vlm_pipeline` is configured, for either provider, because OCR settings have no effect then. "Configured" means not null or absent, so an empty `{}` object counts for both providers. In their place, an informational Carbon `InlineNotification` (`kind="info"`, low contrast, no close button) is rendered with the message: *"OCR settings are not applicable when a VLM pipeline is configured."* This explains the hidden state explicitly.

The stored `ocr` block is not modified. The library VLM toggle's description gains a sentence stating that it replaces OCR.

### D4. Metadata defaults as display fallbacks

The same rules apply to both providers, and the OCR section behaves like the other metadata-driven Extract controls.

- **Display.** Stored `ocr` values are shown as they are. Any key that is not set shows its metadata default as a fallback, including every key when the node has no usable block (`null`, absent or `{}`). The dependent controls follow the toggle as usual. The OCR section introduces no additional mount-time writes beyond the existing provider default-seeding mechanism (`useProviderConfigDefaults`).
- **Persistence.** An edit sets the edited key in `provider_config.ocr` through the normal panel update (D2). If the block does not exist yet, it is created holding the edited key, with no special handling and no extra keys written. A non-empty block with missing keys is valid, and the backend fills them with its own defaults (see Context).

### D5. `engine_options` is a plain JSON editor

`engine_options` uses `JsonTextArea` (configured with `rows={3}` for a compact layout) and persists only valid JSON objects. `JsonTextArea` accepts an optional `helperText?: string` prop forwarded to Carbon's `TextArea` to display field guidance.

Tooltip and placeholder (targeted exception to metadata-driven descriptions):
- Rather than rendering `ocr.engine_options.description` verbatim from operator metadata, the panel uses provider-specific localized tooltips and valid JSON placeholders (e.g. `{"lang": ["en", "fr"]}`) in `Extract.messages.ts`.
- This avoids two issues in the raw metadata description: its examples use single-quoted Python dictionary syntax (invalid JSON if pasted into `JsonTextArea`), and it lists `docling_library`-specific options (e.g. `use_gpu`, `psm`) when viewing `docling_serve`, which only consumes `lang`.
- All other OCR field tooltips (`enabled`, `engine`, `mode`) continue to be derived directly from operator metadata. Supporting provider-specific descriptions in backend metadata can be evaluated as a follow-up enhancement.

Changing the engine keeps the entered options, so the user's input is not discarded silently. The persistent helper text provides provider-specific guidance:
- For `docling_library`: states that supported options depend on the selected OCR engine and advises reviewing options after changing engines, as incompatible options may cause defaults to be used.
- For `docling_serve`: clarifies that the serve backend only consumes the `lang` key (e.g. `{"lang": ["en"]}`).

Persisted shape:
- Explicitly entering an empty object (`{}`) is preserved as `engine_options: {}`.
- Clearing the editor (empty string / `null`) removes the `engine_options` key from `provider_config.ocr`.
- Both backend providers treat an empty object, `null`, and an absent property equivalently. Existing JSON object validation requirements remain unchanged.

### D6. Excluding deprecated docling_serve keys during default seeding

`useProviderConfigDefaults` seeds schema defaults when `provider_config` is empty on node mount or provider switch. To prevent newly configured `docling_serve` nodes from persisting obsolete keys, a targeted exclusion is applied in `seedNested` right after `buildDefaults(schema.properties)`:
- When `parentKey` is `TEXT_EXTRACTION` and `activeProvider` is `docling_serve`, the deprecated keys `do_ocr`, `ocr_engine`, and `ocr_languages` are stripped from the generated defaults dictionary before persisting.
- `buildDefaults` remains completely generic and operator metadata is not modified.
- Previously persisted configurations and other providers (e.g. `docling_library`) or operators remain unaffected.
- As a potential follow-up enhancement, structured deprecation metadata in operator schemas could allow `useProviderConfigDefaults` to filter deprecated parameters generically rather than through targeted provider checks.

## Risks / Trade-offs

- **Remote server engine availability for `docling_serve` is not validated before execution.** The UI derives available OCR engines from metadata-provided `valid_values`. Instance-specific engine availability is not validated before execution. If the remote server rejects the selected engine, the failure is handled through the existing extraction error-handling mechanism. Instance-specific engine discovery and validation are outside the current UI scope.
- **Property-level validation for `engine_options` is not performed by the UI.** The UI validates that `engine_options` is a valid JSON object (via `JsonTextArea`) but does not validate individual property names or types. For `docling_serve`, the backend forwards any truthy `lang` value as `ocr_languages` without validating that it is a list of strings. The provider-specific helper text and JSON placeholder (`{"lang": ["en", "fr"]}`) guide users on the expected format. Backend property-level validation is outside the current UI scope and tracked as a potential follow-up enhancement.
- **Retained `engine_options` can be incompatible with a newly selected engine.** On `docling_library`, OCR then silently falls back to defaults. The UI does not validate keys per engine and only advises reviewing them in the helper text. Accepted because the editor is free-form by design.
