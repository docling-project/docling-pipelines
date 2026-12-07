# Spec Delta

## ADDED Requirements

### Requirement: Disabled mode locks mutations while keeping table inspection usable
When `disabled` is true, `ListInput` SHALL disable the text input, the Add button, and every row's remove control so items cannot be added or removed, while keeping the committed-items table and pagination controls interactive for inspection.

#### Scenario: Adding and removing items blocked when disabled
- **WHEN** `ListInput` is rendered with `disabled` set to true and existing committed items
- **THEN** the text input, the Add button, and every row's remove button are disabled and cannot add or delete items

#### Scenario: Pagination remains usable when disabled
- **WHEN** `ListInput` is rendered with `disabled` set to true and more committed items than fit on one page
- **THEN** the pagination controls remain enabled so the user can browse all committed items
