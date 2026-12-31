# Proposal

## Why

The operator metadata has a canonical OCR block, `text_extraction.provider_config.ocr`, for both the `docling_library` and `docling_serve` text extraction providers. The block is `{enabled, engine, mode, engine_options}`. The Extract properties panel does not expose it:

- `docling_library` has no OCR controls at all, so the block cannot be set from the UI.
- `docling_serve` still edits only the deprecated flat fields `do_ocr`, `ocr_engine` (free text) and `ocr_languages`. It cannot set the OCR mode or engine options.

## What Changes

Layer affected: **frontend only** (`frontend/src/components/PropertiesPanel/CustomPanels/Extract/`, `frontend/src/components/common/JsonTextArea/`, `frontend/src/hooks/useProviderConfigDefaults.ts`, and i18n). No backend, API, BFF, or Redux changes.

- One shared OCR section component renders the OCR controls for both providers, because both read and write the same `provider_config.ocr` block.
- The section reuses existing common inputs: a Carbon `Toggle` for enabled, `Dropdown`s for engine and mode (displaying localized labels with raw-string fallback), and a compact `JsonTextArea` (`rows={3}`, extended with an optional `helperText?: string` prop forwarded to Carbon's `TextArea`) for `engine_options`.
- Dependent OCR controls are rendered within `common.subSection`, consistent with the existing VLM, ASR, and Standard pipeline sections.
- In read-only mode, the OCR section aligns with the existing read-only pattern in `Extract.tsx`: it receives `readOnly`, uses `ReadOnlyFieldValue` for field values, and passes `readOnly` to `JsonTextArea`.
- Field descriptions (tooltips) for enabled, engine, and mode, as well as the engine and mode `valid_values` and defaults, come from operator metadata without hardcoded lists. Known engine and mode dropdown values display localized labels with a raw-string fallback, and original metadata values are persisted. As a targeted exception, `engine_options` uses provider-specific localized tooltips and valid JSON placeholders (e.g. `{"lang": ["en", "fr"]}`) in `Extract.messages.ts` to avoid invalid Python dict syntax and unconsumed options in the UI.
- All writes go through the Extract panel's existing controller-based path: the `textExtractionRef` and `textProviderConfigRef` refs and a single `update(ATTR.TEXT_EXTRACTION, ...)`, so `ocr` is persisted as a property of `provider_config`.
- For both providers, the OCR controls are hidden while `vlm_pipeline` is configured, since VLM replaces OCR. In their place, an informational Carbon `InlineNotification` is rendered stating that OCR settings are not applicable when a VLM pipeline is configured. Stored OCR values are kept.
- The section follows the standard metadata-driven behavior: stored values are shown as they are, and the metadata default is displayed as a fallback for any key that is not set, including when the node has no usable OCR block (`null`, absent or `{}`). The OCR section introduces no additional mount-time writes beyond the existing provider default-seeding mechanism (`useProviderConfigDefaults`). An OCR edit sets the edited key in `provider_config.ocr` through the normal panel update, with no special handling when the block does not exist yet. An explicitly entered empty object (`{}`) for `engine_options` is preserved, while clearing the input removes the property.
- When `useProviderConfigDefaults` seeds defaults for an empty `docling_serve` `text_extraction.provider_config`, a targeted exclusion prevents the deprecated keys (`do_ocr`, `ocr_engine`, `ocr_languages`) from being seeded.
- The existing serve-only OCR controls for the deprecated fields (`do_ocr`, `ocr_engine`, `ocr_languages`) are replaced by the shared section.
- Unit and regression tests cover both providers, persistence, defaults, read-only mode, `useProviderConfigDefaults` exclusion, and conditional rendering.

## Non-goals

- Refactoring unrelated provider configuration controls (VLM, ASR, accelerator, additional formats, serve connection fields).
- Adding `vlm_pipeline` or `additional_formats` controls for `docling_serve`.
- Engine-specific `engine_options` form fields or property-level schema validation (it is a JSON object editor; backend property-level validation is tracked as a potential follow-up enhancement).
- Remote `docling_serve` instance engine discovery or pre-execution engine availability validation.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `frontend/properties-panel`: adds requirements for the Extract panel OCR configuration section.

## Impact

- **Affected files**:
  - `frontend/src/components/PropertiesPanel/CustomPanels/Extract/`: `Extract.tsx`, `constants.ts`, `Extract.messages.ts`, a new shared OCR section component, and a new pure helper module that derives display values and computes the next `provider_config`.
  - `frontend/src/components/common/JsonTextArea/JsonTextArea.tsx`: optional `helperText?: string` prop forwarded to Carbon's `TextArea`.
  - `frontend/src/hooks/useProviderConfigDefaults.ts`: targeted exclusion of deprecated `docling_serve` keys (`do_ocr`, `ocr_engine`, `ocr_languages`) in `seedNested`.
  - `frontend/src/i18n/messages_en.json`: regenerated string catalog with OCR messages added and deprecated serve OCR keys removed.
- **Tests**:
  - `frontend/tests/unit/components/PropertiesPanel/CustomPanels/Extract/`: OCR helper and section unit tests; updated `Extract.test.tsx` replacing deprecated serve OCR cases (`serve_do_ocr`, `serve_ocr_engine`).
  - `frontend/tests/unit/components/common/JsonTextArea.test.tsx`: test coverage for `helperText` prop forwarding and `readOnly` support.
  - `frontend/tests/unit/hooks/useProviderConfigDefaults.test.ts`: regression tests for excluding deprecated `docling_serve` keys when seeding `TEXT_EXTRACTION` defaults while leaving other providers and operators unaffected.
