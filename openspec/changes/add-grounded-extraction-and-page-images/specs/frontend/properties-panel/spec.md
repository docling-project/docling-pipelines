# Spec Delta

## ADDED Requirements

### Requirement: Extract panel entity extraction limits
When an LLM entity provider is selected, the Extract panel SHALL offer a numeric field for `entity_extraction.max_input_tokens`, in place of `max_doc_chars`, and one for `entity_extraction.max_pages`. Defaults SHALL come from operator metadata. Opening a node SHALL NOT change its saved values.

#### Scenario: New node
- **WHEN** the user selects the `litellm` provider on a new Extract node
- **THEN** the panel shows 4096 for max input tokens and 1000 for max pages

#### Scenario: Node saved with max_doc_chars
- **WHEN** a node with `max_doc_chars` or `entity_max_doc_chars` and no `max_input_tokens` is opened
- **THEN** the panel shows a message that the old setting is deprecated and still in effect, and the saved value is unchanged until the user edits the limit

#### Scenario: Old setting replaced
- **WHEN** the user enters 4096 for max input tokens on that node and saves
- **THEN** the node contains `max_input_tokens: 4096` and neither `max_doc_chars` nor `entity_max_doc_chars`

#### Scenario: Docling entity provider
- **WHEN** the `docling` entity provider is selected
- **THEN** neither field is shown

### Requirement: Extract panel limit validation and accessibility
Both limit fields SHALL accept only integers >= 1, show inline errors and disable Save while invalid. They SHALL have visible labels, be reachable by keyboard, and announce errors to assistive technology.

#### Scenario: Invalid value
- **WHEN** the user enters 0
- **THEN** the field shows an error that is linked to the input, and Save is disabled

#### Scenario: Keyboard use
- **WHEN** the user moves through the entity section with Tab
- **THEN** both fields receive focus in visual order and can be changed with the arrow keys

### Requirement: Extract panel page image switch
The Extract panel SHALL offer a switch for `text_extraction.page_images` for the `docling_library` and `docling_serve` text providers. It SHALL be off by default, have a visible label and a description, and be operable by keyboard. Changing it SHALL NOT change `page_images_options`.

#### Scenario: Turn page images on
- **WHEN** the user turns the switch on and saves
- **THEN** the node contains `page_images: true`

#### Scenario: Options from flow JSON are kept
- **WHEN** a node has `page_images_options.scale: 1.5` and the user turns the switch off and on, then saves
- **THEN** the node still contains `scale: 1.5`

#### Scenario: Keyboard use of the switch
- **WHEN** the switch has focus and the user presses Space
- **THEN** its state changes and the new state is announced
