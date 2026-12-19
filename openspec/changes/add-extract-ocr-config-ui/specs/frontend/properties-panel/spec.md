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
The `ocr` block SHALL be saved as the `ocr` key of `text_extraction.provider_config`, never as a top-level key of `text_extraction`, through the panel's normal update. An OCR edit SHALL set only the edited key of the block, whether or not the block already exists.

#### Scenario: Edit on a node with no OCR block
- **WHEN** the user changes the engine to `easyocr` on a node with no usable OCR block (`null`, absent or `{}`)
- **THEN** `provider_config.ocr` is saved as `{"engine": "easyocr"}`

#### Scenario: Edit of an existing block changes only the edited key
- **WHEN** the user changes the mode on a node whose `ocr` block is `{"enabled": false, "engine": "tesseract"}`
- **THEN** the saved block keeps `enabled` `false` and `engine` `tesseract` and adds the new `mode`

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

### Requirement: Metadata defaults shown as fallbacks
For either provider, the OCR section SHALL resolve its values only from `text_extraction.provider_config.ocr` and the operator metadata: stored values are shown as they are and the metadata default is shown for any key that is not set, including every key when the block is `null`, absent or `{}`.

#### Scenario: No OCR block
- **WHEN** a node of either provider with no `ocr` block (`null`, absent or `{}`) is opened
- **THEN** the section shows the metadata defaults and no update is made

#### Scenario: Existing values preserved
- **WHEN** a node whose `ocr` block is `{"enabled": true, "engine": "easyocr", "mode": "full_page", "engine_options": {"lang": ["en"]}}` is opened
- **THEN** the section shows exactly those values and no update is made

#### Scenario: Partial block
- **WHEN** a node whose `ocr` block is `{"mode": "full_page"}` is opened
- **THEN** the section shows `mode` `full_page` and the metadata defaults for the other keys, and no update is made

#### Scenario: Deprecated serve fields not considered
- **WHEN** a serve node with no usable `ocr` block has `do_ocr: false` and `ocr_engine: "tesseract"` and is opened
- **THEN** the section shows the metadata defaults and no update is made

#### Scenario: Unrelated Extract edit does not create an OCR block
- **WHEN** the user edits an Extract property outside the OCR section on a node with no usable OCR block
- **THEN** no `ocr` block is saved
