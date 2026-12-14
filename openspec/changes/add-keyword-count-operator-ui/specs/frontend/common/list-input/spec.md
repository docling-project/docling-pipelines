# Spec Delta

## MODIFIED Requirements

### Requirement: Values are committed only on explicit action
The component SHALL hold typed or pasted text in its input until the user commits it by pressing Enter, pressing comma (when `commitOnComma` is not `false`, default `true`), or activating the Add button. When `trimOnCommit` is not `false` (default `true`), leading/trailing whitespace and trailing commas SHALL be stripped before committing; when `trimOnCommit` is `false`, the raw input string SHALL be passed as-is to validation and commit. Losing focus SHALL NOT commit, alter, or clear the pending text.

#### Scenario: Blur keeps pending text
- **WHEN** the user pastes a folder path into the input and moves focus to another window or control
- **THEN** no value is added and the pasted text is still in the input when focus returns, so the user can append to it

#### Scenario: Enter commits pending text
- **WHEN** the user types a value and presses Enter
- **THEN** the value (trimmed when `trimOnCommit` is `true`, raw when `false`) is added to the list and the input is cleared

#### Scenario: Comma commits pending text
- **WHEN** `commitOnComma` is omitted or `true` and the user types a value and presses the comma key
- **THEN** the value is added without the comma and the input is cleared

#### Scenario: Comma treated as literal character when commitOnComma is false
- **WHEN** `commitOnComma` is `false` and the user types `"Smith, Jr."`
- **THEN** pressing `,` inserts a comma into the input text instead of committing early

#### Scenario: Add button commits pending text
- **WHEN** the user types a value and activates the Add button
- **THEN** the value is added to the list and the input is cleared

## ADDED Requirements

### Requirement: Optional pre-commit item validation
When a `validateItem` callback is provided, the component SHALL invoke it with the candidate value and current `items` list before committing. If `validateItem` returns a non-empty error string, the component SHALL NOT commit the value, SHALL retain the typed text, and SHALL display the returned error string as the input's invalid state until the user edits the input.

#### Scenario: Custom validator rejects candidate item
- **WHEN** `validateItem` returns an error message for the pending input (for example, leading/trailing whitespace or length overflow)
- **THEN** the list is unchanged, the typed text stays in the input, and the input displays the returned error message in its invalid state

#### Scenario: Editing clears custom validation error
- **WHEN** the user modifies the input text after `validateItem` rejected a value
- **THEN** the invalid state and error message are cleared

---

### Requirement: Optional maximum item capacity
When `maxItems` is provided and `items.length >= maxItems`, the component SHALL disable the text input and Add button, display `maxItemsHelperText` (when provided), and reject any commit attempt while keeping row Remove buttons interactive so the user can delete existing entries.

#### Scenario: Capacity reached disables entry but allows removal
- **WHEN** `maxItems` is `20` and `items` contains 20 entries
- **THEN** the text input and Add button are disabled and `maxItemsHelperText` is shown
- **AND** clicking Remove on any row removes that item and re-enables the text input and Add button
