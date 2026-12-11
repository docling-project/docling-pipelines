# Spec Delta

## ADDED Requirements

### Requirement: Disabled mode locks toggle and secret input
When `disabled` is true, `VaultInput` SHALL disable both the "Use Vault" toggle and the active plaintext/password/textarea or vault path input, and SHALL NOT emit `onChange` mutations.

#### Scenario: Direct and vault controls are disabled
- **WHEN** `VaultInput` is rendered with `disabled` set to true
- **THEN** the "Use Vault" toggle and the active input (`PasswordInput`, `TextArea`, or vault path `TextInput`) are disabled and cannot be toggled or edited
