# Spec Delta

## ADDED Requirements

### Requirement: Extract panel OCR configuration section
The Extract panel SHALL render one shared OCR section for both the `docling_library` and `docling_serve` text extraction providers, with an enabled toggle, engine and mode dropdowns, and an `engine_options` JSON object editor, all reading and writing `text_extraction.provider_config.ocr`. Dropdown items SHALL be exactly the provider's `ocr` metadata `valid_values`, shown as raw strings, and metadata defaults SHALL be used when configuration values are absent.

#### Scenario: Section not rendered without an ocr schema
- **WHEN** the active provider's operator metadata has no `ocr` schema
- **THEN** the OCR section is not rendered

#### Scenario: Section replaces the serve-only OCR controls
- **WHEN** the selected text extraction provider is `docling_serve`
- **THEN** the shared OCR section is rendered and the serve-only OCR toggle, free-text engine input and languages input are no longer rendered

#### Scenario: Dependent controls follow the enabled toggle
- **WHEN** the OCR enabled toggle is off
- **THEN** the toggle stays visible, the engine, mode and engine options controls are hidden, and their stored values are kept

#### Scenario: Engine options cleared
- **WHEN** the user clears the engine options editor
- **THEN** the `engine_options` key is removed from the saved block and the other block keys are retained

### Requirement: OCR block persisted inside text_extraction.provider_config
The `ocr` block SHALL be saved as the `ocr` key of `text_extraction.provider_config`, never as a top-level key of `text_extraction`. An edit to an existing block SHALL change only the edited key. When there is no usable block (`null`, absent or `{}`), the new block SHALL preserve the effective OCR settings the section was showing, so saving changes nothing except the edit.

#### Scenario: First edit preserves effective settings
- **WHEN** the user changes the engine to `easyocr` on a node with no usable OCR block
- **THEN** `provider_config.ocr` is saved with `engine` `easyocr` and the other effective settings unchanged

#### Scenario: Other provider_config keys preserved
- **WHEN** the user edits any OCR control while `provider_config` also contains keys such as `additional_formats`, `standard_pipeline` or `base_url`
- **THEN** those keys are unchanged in the saved `provider_config`

### Requirement: OCR section hidden while a VLM pipeline is configured
The OCR configuration section SHALL be hidden when a VLM pipeline is active for either text extraction provider. Existing OCR configuration values SHALL be preserved.

#### Scenario: VLM turned on and off
- **WHEN** the user turns the `docling_library` VLM pipeline on and later off again
- **THEN** the OCR section is hidden while it is on, `provider_config.ocr` is unchanged, and the stored values are shown again when it is off

#### Scenario: Saved flow with VLM and OCR
- **WHEN** a node of either provider whose `provider_config` has both `vlm_pipeline` and `ocr` is opened
- **THEN** the OCR section is not rendered and nothing is written

### Requirement: Legacy docling_serve OCR fields honored and migrated
For `docling_serve` without a usable OCR block, the OCR section SHALL display the effective values derived from the legacy `do_ocr`, `ocr_engine` and `ocr_languages` fields (`do_ocr` defaulting to on) without writing. The first OCR edit SHALL save the `ocr` block built from those values plus the edit and remove the three legacy keys in the same update. A non-empty `ocr` block SHALL take precedence, and the legacy keys SHALL then be neither read nor modified.

#### Scenario: Legacy values displayed without a write
- **WHEN** a serve node has `do_ocr: true`, `ocr_engine: "easyocr"` and `ocr_languages: ["en", "fr"]` and no `ocr` block is opened
- **THEN** the toggle is on, the engine shows `easyocr`, the engine options editor shows `{"lang": ["en", "fr"]}`, and no update is made

#### Scenario: Legacy OCR disabled
- **WHEN** a serve node with no `ocr` block has `do_ocr: false` and `ocr_engine: "tesseract"` and is opened
- **THEN** the toggle is off, the engine, mode and engine options controls are hidden, and no update is made

#### Scenario: Full migration on first edit
- **WHEN** a serve node has `do_ocr: true`, `ocr_engine: "tesseract"` and `ocr_languages: ["eng"]`, and the user changes the mode to `full_page`
- **THEN** one update saves `ocr` with `enabled` `true`, `engine` `tesseract`, `engine_options` `{"lang": ["eng"]}` and `mode` `full_page`, and `do_ocr`, `ocr_engine` and `ocr_languages` are no longer present

#### Scenario: Migration from disabled legacy OCR
- **WHEN** the user turns the toggle on for the `do_ocr: false`, `ocr_engine: "tesseract"` node
- **THEN** one update saves `ocr` with `enabled` `true` and `engine` `tesseract`, and the three legacy keys are no longer present

#### Scenario: Non-empty ocr block takes precedence
- **WHEN** a serve node has `ocr: {"mode": "full_page"}` and legacy fields
- **THEN** `enabled` and `engine` show the metadata defaults, not the legacy values, and the legacy keys are not modified

### Requirement: Unsupported legacy docling_serve engine fallback is communicated
When a `docling_serve` node has no usable OCR block and a legacy `ocr_engine` outside the engine `valid_values`, the OCR section SHALL leave the engine dropdown unselected and show a warning notification that the metadata default engine will be used if no supported engine is selected. Opening the node or editing other Extract properties SHALL NOT migrate the OCR configuration. An unset legacy engine SHALL NOT trigger the warning.

#### Scenario: Unsupported legacy engine
- **WHEN** a serve node with no usable OCR block, `do_ocr` on and `ocr_engine` set to an unsupported legacy engine is opened
- **THEN** the warning is shown, the engine dropdown has no selection, the OCR controls are enabled, and no update is made

#### Scenario: Unsupported legacy engine with OCR disabled
- **WHEN** such a node has `do_ocr: false`
- **THEN** the warning is still shown, and turning the toggle on migrates with the metadata default engine

#### Scenario: Unrelated Extract edit does not migrate
- **WHEN** the user edits an Extract property outside the OCR section on such a node
- **THEN** `ocr_engine` and the other legacy keys are unchanged and no `ocr` block is saved

#### Scenario: OCR edit without an engine choice uses the default engine
- **WHEN** the user changes the mode on such a node without selecting an engine
- **THEN** one update saves the `ocr` block with the metadata default engine and the legacy-derived values plus the new mode, removes the three legacy keys, and the notification remains with a message stating that the default engine has been applied

#### Scenario: Explicit engine choice
- **WHEN** the user selects a supported engine on such a node, before or after an OCR edit applied the default engine
- **THEN** the saved `ocr` block has that engine, the three legacy keys are removed, and the notification is no longer shown

#### Scenario: Non-empty ocr block bypasses the warning
- **WHEN** the node has a non-empty `ocr` block and an unsupported legacy `ocr_engine`
- **THEN** no warning is shown, because the legacy key is ignored
