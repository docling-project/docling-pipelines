# Tasks

Layer: frontend only. All paths are under `frontend/` unless stated. Behavior is defined in `design.md` and `specs/`.

## 1. Helper and Shared Input

- [ ] 1.1 Add optional `helperText?: string` prop to `JsonTextArea` in `src/components/common/JsonTextArea/JsonTextArea.tsx` and forward it to Carbon's `TextArea`.
- [ ] 1.2 Add OCR key constants to `src/components/PropertiesPanel/CustomPanels/Extract/constants.ts` and a pure function in a helper module that derives the displayed OCR values for a provider: the stored values, with the metadata default for any key that is not set (all keys when the block is `null`, absent or `{}`). Verify it reads only the `ocr` block and the metadata, and is identical for both providers
- [ ] 1.3 In the same helper module, add a pure function that computes the next `text_extraction.provider_config` for an OCR edit: it sets only the edited key of `ocr`, whether or not the block exists, preserves explicitly entered empty `{}` for `engine_options`, drops `engine_options` when cleared to empty string/null, and changes no other `provider_config` key. Verify it never writes

## 2. Default Seeding, Component, and Messages

- [ ] 2.1 In `src/hooks/useProviderConfigDefaults.ts` within `seedNested`, add a targeted exclusion after `buildDefaults(schema.properties)`: when `parentKey === TEXT_EXTRACTION` and `activeProvider === 'docling_serve'`, exclude `do_ocr`, `ocr_engine`, and `ocr_languages` from the generated defaults dictionary before persisting. Verify `buildDefaults` and other providers/operators remain unaffected
- [ ] 2.2 Create the shared OCR section (Carbon `Toggle`, `Dropdown`, `ReadOnlyFieldValue`, `InlineNotification`, `JsonTextArea` with `rows={3}`) driven by props: displayed values, the metadata `ocr` node, `readOnly: boolean`, provider-specific helper text, provider-specific `engine_options` tooltip and placeholder, and one `onChange`. Render dependent controls inside `common.subSection`. When `readOnly` is true, render non-editable values using `ReadOnlyFieldValue` for fields and pass `readOnly` to `JsonTextArea`. Verify the section renders nothing without an `ocr` schema
- [ ] 2.3 Add the messages to `Extract.messages.ts`: display labels for known OCR engines and modes (with raw-string fallback), provider-specific `engine_options` tooltips (`libraryEngineOptionsTooltip`, `serveEngineOptionsTooltip`), valid JSON placeholder (`{"lang": ["en", "fr"]}`), VLM inline notification message ("OCR settings are not applicable when a VLM pipeline is configured."), extend `vlmPipelineDescription` to say it replaces OCR, regenerate `src/i18n/messages_en.json`, and remove the unused `serveDoOcr*`, `serveOcrEngine*` and `serveOcrLanguages*` messages. Verify no unused message IDs remain

## 3. Panel integration

- [ ] 3.1 In `Extract.tsx`, add one OCR update function that calls the helpers with `textExtractionRef.current` and `textProviderConfigRef.current` and persists with a single `update(ATTR.TEXT_EXTRACTION, ...)`. Render the section for both providers with `readOnly={readOnly}`; when `provider_config.vlm_pipeline` is configured (computed for both providers), hide the OCR controls and render an informational `InlineNotification` in their place. Pass provider-specific helper text, tooltips, and placeholders. Remove the serve-only OCR controls (`do_ocr` toggle, `ocr_engine` input, `ocr_languages` input) and their derived values. Verify no unused exports remain

## 4. Tests

JSON parsing and invalid-input handling are covered by `JsonTextArea.test.tsx` and are not repeated (the UI validates valid JSON object syntax but does not perform property-level type validation).

- [ ] 4.1 In `tests/unit/components/common/JsonTextArea.test.tsx`, add tests verifying `helperText` is forwarded to Carbon's `TextArea` and `readOnly` prop is passed through
- [ ] 4.2 In `tests/unit/hooks/useProviderConfigDefaults.test.ts`, add regression tests verifying `do_ocr`, `ocr_engine`, and `ocr_languages` are excluded when seeding `TEXT_EXTRACTION` defaults for `docling_serve`, and verifying other operators and providers remain unaffected
- [ ] 4.3 Helper tests in `tests/unit/components/PropertiesPanel/CustomPanels/Extract/` (table-driven): displayed values for each source (full block, partial block, `null`, absent and `{}`, including a serve node with deprecated keys), and the next `provider_config` (edit with no block creates `{<edited key>}`, edit of an existing block changes only the edited key, other keys preserved, `{}` preserved for `engine_options`, and `engine_options` key removed when cleared)
- [ ] 4.4 Section component tests: items derived from metadata `valid_values`, localized labels used with raw-string fallback, original metadata values persisted, metadata tooltips used for `enabled`/`engine`/`mode`, provider-specific tooltip and JSON placeholder used for `engine_options`, dependent controls visible when enabled and hidden when disabled, and read-only rendering using `ReadOnlyFieldValue` and read-only `JsonTextArea`
- [ ] 4.5 In `Extract.test.tsx`, replace the serve OCR cases (`serve_do_ocr`, `serve_ocr_engine`) and update "renders docling_serve OCR and PDF backend fields": section rendered for both providers, OCR controls hidden and informational inline notification rendered when `vlm_pipeline` is configured (for library and serve), `ocr` persisted inside `provider_config`, metadata defaults shown without a write on open (including a serve node with deprecated keys), and an OCR edit written as one `updatePropertyValue` call that sets only the edited key

## 5. Validation

- [ ] 5.1 Run the frontend lint, typecheck and unit tests, then `openspec validate add-extract-ocr-config-ui --strict`. Verify there are no new warnings
- [ ] 5.2 Manually verify in the browser: both providers; VLM on and off for library (verifying OCR controls are hidden and the inline notification renders when VLM is on); turning OCR off and on again keeps its settings; opening a node with no `ocr` block shows metadata defaults and leaves it unchanged; a serve flow with deprecated keys shows metadata defaults; read-only mode renders non-editable values via `ReadOnlyFieldValue` and read-only `JsonTextArea` like the other Extract controls; and the saved flow JSON shape
