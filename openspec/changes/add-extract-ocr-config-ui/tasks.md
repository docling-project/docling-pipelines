# Tasks

Layer: frontend only. All paths are under `frontend/` unless stated. Behavior is defined in `design.md` and `specs/`.

## 1. Helper

- [ ] 1.1 Add OCR key constants to `src/components/PropertiesPanel/CustomPanels/Extract/constants.ts` and a pure function that derives the effective OCR settings for a provider: the usable block, else (`docling_serve` only) the legacy fields, with metadata defaults for anything absent. It also reports whether the legacy engine is unsupported. Verify an absent `do_ocr` is on (the old serve toggle defaulted to off) and `docling_library` never uses the legacy fallback
- [ ] 1.2 In the same module, add a pure function that computes the next `text_extraction.provider_config` for an OCR edit from the effective settings, including the legacy migration (default engine when the legacy engine is unsupported, no change to other `provider_config` keys). Verify it never writes and drops `engine_options` when cleared

## 2. Component and messages

- [ ] 2.1 Create the shared OCR section (Carbon `Toggle`, `Dropdown`, `JsonTextArea`, `InlineNotification` like `Embeddings`) driven only by props: effective settings, the metadata `ocr` node, a `legacyEngineUnsupported` flag, provider-specific helper text, and one `onChange`. It contains no provider-specific configuration or persistence logic. Keep the "default engine applied" flag in the section's own `useState`. Verify the section renders nothing without an `ocr` schema
- [ ] 2.2 Add the messages to `Extract.messages.ts`, extend `vlmPipelineDescription` to say it replaces OCR, regenerate `src/i18n/messages_en.json`, and remove the unused `serveDoOcr*`, `serveOcrEngine*` and `serveOcrLanguages*` messages. Verify no unused message IDs remain

## 3. Panel integration

- [ ] 3.1 In `Extract.tsx`, add one OCR update function that calls the helpers with `textExtractionRef.current` and `textProviderConfigRef.current` and persists with a single `update(ATTR.TEXT_EXTRACTION, ...)`. Render the section for both providers with `key={textProvider}`, hidden while `provider_config.vlm_pipeline` is configured (compute this for serve too), and pass the provider-specific helper text. Remove the serve-only OCR controls and their derived values. Verify no unused exports remain. The "applied" flag needs no extra reset logic: Save, Cancel and node switches already unmount the section, and the key covers provider switches

## 4. Tests

JSON parsing and invalid-input handling are covered by `JsonTextArea.test.tsx` and are not repeated.

- [ ] 4.1 Helper tests in `tests/unit/components/PropertiesPanel/CustomPanels/Extract/` (table-driven): effective settings for each source (usable block, legacy fields, defaults, `null`, absent and `{}`), the unsupported-engine flag (falsy unset, exact `valid_values` entry supported, any other truthy value unsupported), and the next `provider_config` (edit, first-edit preservation, other keys preserved, `engine_options` cleared, legacy migration, default engine for an unsupported engine)
- [ ] 4.2 Section component tests: items equal metadata `valid_values`, not rendered without an `ocr` schema, dependent controls hidden when disabled, and the notification (shown with an unselected engine, also with OCR disabled, stays with the "applied" message after an OCR edit, removed by choosing an engine)
- [ ] 4.3 In `Extract.test.tsx`, replace the serve OCR cases (`serve_do_ocr`, `serve_ocr_engine`) and update "renders docling_serve OCR and PDF backend fields": section shown for both providers and hidden when `vlm_pipeline` is set, `ocr` persisted inside `provider_config`, legacy values shown without a write on open, and a legacy migration written as one `updatePropertyValue` call that removes the three legacy keys

## 5. Validation

- [ ] 5.1 Run the frontend lint, typecheck and Extract unit tests, then `openspec validate add-extract-ocr-config-ui --strict`. Verify there are no new warnings
- [ ] 5.2 Manually verify in the browser: both providers; VLM on and off for library; turning OCR off and on again keeps its settings; a serve flow with legacy fields; an unsupported legacy engine (Save persists the migration, Cancel leaves the legacy keys unchanged, the "applied" notice does not survive switching nodes or providers); read-only mode disables the new controls like the other Extract controls; and the saved flow JSON shape
