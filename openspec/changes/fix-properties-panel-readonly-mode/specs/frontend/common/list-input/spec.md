# Spec Delta

## ADDED Requirements

### Requirement: Read-only and disabled modes lock mutations while keeping table inspection usable
When `readOnly` or `disabled` is true, `ListInput` SHALL prevent adding or removing items while keeping the committed-items table and pagination controls interactive for inspection. When `readOnly` is true, `ListInput` SHALL hide the text input, the `Add` button, and row remove buttons (rendering `-` when there are no committed items).

#### Scenario: Read-only mode hides entry and remove controls while keeping pagination usable
- **WHEN** `ListInput` is rendered with `readOnly` set to true and more committed items than fit on one page
- **THEN** the text input, `Add` button, and row remove buttons are not rendered, the committed items table is displayed, and pagination controls remain enabled so the user can browse all items

#### Scenario: Read-only mode with empty list shows dash placeholder
- **WHEN** `ListInput` is rendered with `readOnly` set to true and an empty `items` array
- **THEN** no text input, `Add` button, or table is rendered, and `-` is displayed

#### Scenario: Disabled mode locks controls while keeping pagination usable
- **WHEN** `ListInput` is rendered with `disabled` set to true and committed items
- **THEN** the text input, the `Add` button, and every row's remove button are disabled and cannot add or delete items, while pagination remains interactive
