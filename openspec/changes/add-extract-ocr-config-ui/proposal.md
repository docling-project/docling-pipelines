# Proposal

## Why

The operator metadata has a canonical OCR block, `text_extraction.provider_config.ocr`, for both the `docling_library` and `docling_serve` text extraction providers. The block is `{enabled, engine, mode, engine_options}`. The Extract properties panel does not expose it:

- `docling_library` has no OCR controls at all, so the block cannot be set from the UI.
- `docling_serve` still edits only the deprecated flat fields `do_ocr`, `ocr_engine` (free text) and `ocr_languages`. It cannot set the OCR mode or engine options.

## What Changes

Layer affected: **frontend only** (`frontend/src/components/PropertiesPanel/CustomPanels/Extract/` and i18n). No backend, API, BFF, or Redux changes.

- One shared OCR section component renders the OCR controls for both providers, because both read and write the same `provider_config.ocr` block.
- The section reuses existing common inputs: a Carbon `Toggle` for enabled, `Dropdown`s for engine and mode, and `JsonTextArea` for `engine_options`.
- Field descriptions (tooltips), the engine and mode `valid_values`, and the defaults come from operator metadata only, with no hardcoded lists.
- All writes go through the Extract panel's existing controller-based path: the `textExtractionRef` and `textProviderConfigRef` refs and a single `update(ATTR.TEXT_EXTRACTION, ...)`, so `ocr` is persisted as a property of `provider_config`.
- For both providers, the section is hidden while `vlm_pipeline` is configured, since VLM replaces OCR. Stored OCR values are kept.
- `docling_serve` legacy fields (`do_ocr`, `ocr_engine`, `ocr_languages`) stay supported: they are displayed as a fallback while no `ocr` block exists, and migrated into the `ocr` block on the first OCR edit. The `ocr` block always takes precedence. A legacy `ocr_engine` that is not a supported engine is shown with a warning that the default engine will be used if no supported engine is selected.
- The existing serve-only OCR controls are replaced by the shared section.
- Unit tests cover both providers, persistence, defaults, backward compatibility and conditional rendering.

## Non-goals

- Refactoring unrelated provider configuration controls (VLM, ASR, accelerator, additional formats, serve connection fields).
- Adding `vlm_pipeline` or `additional_formats` controls for `docling_serve`.
- Engine-specific `engine_options` form fields (it is a JSON object editor).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `frontend/properties-panel`: adds requirements for the Extract panel OCR configuration section.

## Impact

- **Affected files** under `frontend/src/components/PropertiesPanel/CustomPanels/Extract/`: `Extract.tsx`, `constants.ts`, `Extract.messages.ts`, a new shared OCR section component and a new pure helper that only computes the next `provider_config` (the panel persists it), plus `frontend/src/i18n/messages_en.json`.
- **Tests**: `frontend/tests/unit/components/PropertiesPanel/CustomPanels/Extract/`. The existing cases that drive the legacy serve controls (`serve_do_ocr`, `serve_ocr_engine`) are replaced.
- **Persisted flows**: existing flows keep working. Flows using legacy serve fields render correctly and are only rewritten when the user edits OCR settings.
- **Related change**: `fix-properties-panel-readonly-mode` lists the Extract panel. The new controls follow whatever read-only convention that change establishes.
