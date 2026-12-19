# Tasks

Layer: frontend only. All paths are under `frontend/` unless stated. Behavior is defined in `design.md` and `specs/`.

## 1. Helper

- [ ] 1.1 Add OCR key constants to `src/components/PropertiesPanel/CustomPanels/Extract/constants.ts` and a pure function that derives the displayed OCR values for a provider: the stored values, with the metadata default for any key that is not set (all keys when the block is `null`, absent or `{}`). Verify it reads only the `ocr` block and the metadata, and is identical for both providers
- [ ] 1.2 In the same module, add a pure function that computes the next `text_extraction.provider_config` for an OCR edit: it sets only the edited key of `ocr`, whether or not the block exists, and changes no other `provider_config` key. Verify it never writes and drops `engine_options` when cleared

## 2. Component and messages

- [ ] 2.1 Create the shared OCR section (Carbon `Toggle`, `Dropdown`, `JsonTextArea`) driven only by props: displayed values, the metadata `ocr` node, provider-specific helper text, and one `onChange`. It contains no provider-specific configuration or persistence logic. Verify the section renders nothing without an `ocr` schema
- [ ] 2.2 Add the messages to `Extract.messages.ts`, extend `vlmPipelineDescription` to say it replaces OCR, regenerate `src/i18n/messages_en.json`, and remove the unused `serveDoOcr*`, `serveOcrEngine*` and `serveOcrLanguages*` messages. Verify no unused message IDs remain

## 3. Panel integration

- [ ] 3.1 In `Extract.tsx`, add one OCR update function that calls the helpers with `textExtractionRef.current` and `textProviderConfigRef.current` and persists with a single `update(ATTR.TEXT_EXTRACTION, ...)`. Render the section for both providers, hidden while `provider_config.vlm_pipeline` is configured (compute this for serve too), and pass the provider-specific helper text. Remove the serve-only OCR controls (`do_ocr` toggle, `ocr_engine` input, `ocr_languages` input) and their derived values. Verify no unused exports remain

## 4. Tests

JSON parsing and invalid-input handling are covered by `JsonTextArea.test.tsx` and are not repeated.

- [ ] 4.1 Helper tests in `tests/unit/components/PropertiesPanel/CustomPanels/Extract/` (table-driven): displayed values for each source (full block, partial block, `null`, absent and `{}`, including a serve node with deprecated keys), and the next `provider_config` (edit with no block creates `{<edited key>}`, edit of an existing block changes only the edited key, other keys preserved, `engine_options` cleared)
- [ ] 4.2 Section component tests: items equal metadata `valid_values`, not rendered without an `ocr` schema, and dependent controls hidden when disabled
- [ ] 4.3 In `Extract.test.tsx`, replace the serve OCR cases (`serve_do_ocr`, `serve_ocr_engine`) and update "renders docling_serve OCR and PDF backend fields": section shown for both providers and hidden when `vlm_pipeline` is set, `ocr` persisted inside `provider_config`, metadata defaults shown without a write on open (including a serve node with deprecated keys), and an OCR edit written as one `updatePropertyValue` call that sets only the edited key

## 5. Validation

- [ ] 5.1 Run the frontend lint, typecheck and Extract unit tests, then `openspec validate add-extract-ocr-config-ui --strict`. Verify there are no new warnings
- [ ] 5.2 Manually verify in the browser: both providers; VLM on and off for library; turning OCR off and on again keeps its settings; opening a node with no `ocr` block shows metadata defaults and leaves it unchanged; a serve flow with deprecated keys shows metadata defaults; read-only mode disables the new controls like the other Extract controls; and the saved flow JSON shape
