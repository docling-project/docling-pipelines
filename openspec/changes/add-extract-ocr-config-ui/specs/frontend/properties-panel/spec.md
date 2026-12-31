# Spec Delta

## ADDED Requirements

### Requirement: Extract panel OCR configuration section
The Extract panel SHALL render one shared OCR section for both text extraction providers (`docling_library` and `docling_serve`), editing `text_extraction.provider_config.ocr`. Dropdown items SHALL match provider metadata `valid_values`, rendered with localized labels and a raw-string fallback, and persisting the original metadata value.

#### Scenario: Section not rendered without an ocr schema
- **WHEN** the active provider's operator metadata has no `ocr` schema
- **THEN** the OCR section is not rendered

#### Scenario: Section replaces the serve-only OCR controls
- **WHEN** the selected text extraction provider is `docling_serve`
- **THEN** the shared OCR section is rendered and the serve-only OCR toggle, free-text engine input and languages input are no longer rendered

#### Scenario: Dropdown display labels with raw string fallback
- **WHEN** engine or mode dropdown items are rendered from metadata `valid_values`
- **THEN** known values display localized user-readable labels, values without a message fall back to the raw string, and selecting an item persists the original metadata string value

#### Scenario: Dependent controls follow the enabled toggle
- **WHEN** the OCR enabled toggle is off
- **THEN** the toggle stays visible, the engine, mode and engine options controls are hidden, and their stored values are kept

#### Scenario: Engine options cleared
- **WHEN** the user clears the engine options editor (empty string)
- **THEN** the `engine_options` key is removed from the saved block and the other block keys are retained

#### Scenario: Explicit empty object in engine options
- **WHEN** the user enters `{}` in the engine options editor
- **THEN** `provider_config.ocr` retains `engine_options: {}`

#### Scenario: Provider-specific engine options tooltip and placeholder
- **WHEN** the OCR section is rendered for `docling_library` or `docling_serve`
- **THEN** `engine_options` displays a provider-specific localized tooltip and a valid JSON placeholder, while `enabled`, `engine`, and `mode` tooltips are derived from metadata

#### Scenario: Read-only mode
- **WHEN** the Extract properties panel is in read-only mode (`readOnly` is `true`)
- **THEN** the OCR section renders non-editable values using `ReadOnlyFieldValue` for field values and passes `readOnly` to `JsonTextArea`

### Requirement: Provider configuration default seeding excludes deprecated docling_serve keys
When `useProviderConfigDefaults` seeds defaults for `text_extraction` with `docling_serve`, the deprecated keys `do_ocr`, `ocr_engine`, and `ocr_languages` SHALL be excluded from the seeded defaults dictionary before persistence.

#### Scenario: Seeding defaults on empty docling_serve node
- **WHEN** a new or empty `docling_serve` node seeds `text_extraction.provider_config` defaults
- **THEN** the generated defaults do not contain `do_ocr`, `ocr_engine`, or `ocr_languages`, while canonical keys and other metadata defaults are seeded normally

#### Scenario: Other providers and operators unaffected
- **WHEN** defaults are seeded for `docling_library` or any other operator/provider
- **THEN** all schema default properties are seeded without exclusion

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

### Requirement: OCR controls hidden and replaced by inline notification when VLM pipeline is configured
The OCR configuration controls SHALL be hidden and an informational inline notification stating that OCR settings are not applicable SHALL be rendered in their place when a VLM pipeline is active for either text extraction provider. Existing OCR configuration values SHALL be preserved.

#### Scenario: VLM turned on and off
- **WHEN** the user turns the `docling_library` VLM pipeline on and later off again
- **THEN** the OCR controls are hidden and the informational inline notification is rendered while VLM is on, `provider_config.ocr` is unchanged, and the stored OCR controls/values are shown again when VLM is off

#### Scenario: Saved flow with VLM and OCR
- **WHEN** a node of either provider whose `provider_config` has both `vlm_pipeline` and `ocr` is opened
- **THEN** the OCR controls are hidden, the informational inline notification is rendered, stored OCR values are preserved, and nothing is written

### Requirement: Metadata defaults shown as fallbacks
For either provider, the OCR section SHALL resolve its values only from `text_extraction.provider_config.ocr` and the operator metadata: stored values are shown as they are and the metadata default is shown for any key that is not set, including every key when the block is `null`, absent or `{}`. The OCR section itself SHALL introduce no additional mount-time writes beyond the existing provider default-seeding mechanism (`useProviderConfigDefaults`).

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
