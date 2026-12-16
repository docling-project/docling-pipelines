# Spec Delta

## ADDED Requirements

### Requirement: Read-only and disabled modes protect secrets and block mutations
When `readOnly` is true, `VaultInput` SHALL render a non-editable read-only display instead of the "Use Vault" toggle and input controls: `vault://` references SHALL be displayed as plain text, non-vault non-empty secrets SHALL be masked as `••••••••`, and empty values SHALL display `-`. When `disabled` is true, `VaultInput` SHALL disable both the "Use Vault" toggle and the active input and SHALL NOT emit `onChange` mutations.

#### Scenario: Read-only mode displays vault reference in plain text
- **WHEN** `VaultInput` is rendered with `readOnly` set to true and a `vault://...` reference value
- **THEN** no toggle or input control is rendered, and the `vault://...` reference string is displayed as readable text

#### Scenario: Read-only mode masks raw secrets
- **WHEN** `VaultInput` is rendered with `readOnly` set to true and a non-empty non-vault secret value
- **THEN** no toggle or input control is rendered, the raw secret is not present in the DOM, and `••••••••` is displayed

#### Scenario: Read-only mode displays dash when empty
- **WHEN** `VaultInput` is rendered with `readOnly` set to true and an empty value
- **THEN** `-` is displayed

#### Scenario: Disabled mode locks toggle and secret input
- **WHEN** `VaultInput` is rendered with `disabled` set to true
- **THEN** the "Use Vault" toggle and the active input (`PasswordInput`, `TextArea`, or vault path `TextInput`) are disabled and cannot be toggled or edited
