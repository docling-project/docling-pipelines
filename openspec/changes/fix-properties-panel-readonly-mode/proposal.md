# Proposal

## Why

In frontend auth and RBAC, `CommonPropertiesPanel` currently gates operator configuration by wrapping the custom panel body in `<fieldset disabled={!canEditFlow}>` (via `appData.readOnly === true`) and calling `controller.setSaveButtonDisable(true)`.

While saving to the canvas model is blocked in `CommonPropertiesWrapper`, relying solely on native `<fieldset disabled>` has two defects:

1. **Non-native Carbon and composite controls remain interactive or unstyled**: Carbon widgets (`FilterableMultiSelect`, `Dropdown`, `ComboBox`, `Toggle`, `NumberInput`, `TagInput`) and custom composite inputs (`ProviderFieldsForm`, `JsonTextArea`, `ListInput`, `VaultInput`) rely on React `disabled`/`readOnly` props rather than an enclosing `<fieldset disabled>`. For example, `TagInput` renders dismissible `<Tag filter>` chips without gating removal when `disabled` is true, `OutputFeaturesTab` renders "Downstream use" `<Checkbox>` controls outside the `<fieldset>` entirely, `MergingPanelBody` directly calls `controller.setSaveButtonDisable(false)` on option changes/unmount, and table/modal mutators (`AnnotationFilter` Add/Update Criteria and delete row buttons, `VectorDB` Add/Remove/Edit triggers and tearsheet Save) are not uniformly gated.
2. **Legitimate read-only inspection controls are disabled**: `<fieldset disabled>` indiscriminately disables read-only inspection actions that viewers and non-owner editors should still be able to use — such as opening `CriteriaFullViewTearsheet` in `AnnotationFilter`, opening `Merging`'s preview tearsheet and switching its preview-type dropdown, expanding `AccordionItem` sections, and paging/searching read-only tables.

## What Changes

Layers affected: **frontend-only** (React / Carbon / Elyra `CommonProperties` UI components; no backend API, routing under `/ui`, BFF proxy, or Redux state slice changes).

- **Explicit read-only contract**: Replace `<fieldset disabled={isReadOnly}>` in `CommonPropertiesPanel` with an explicit `PropertiesPanelContext` (`readOnly` and `readOnlyReason`) and explicit `readOnly`/`disabled` prop propagation across `CommonPropertiesPanel`, `OutputFeaturesTab`, shared inputs, and all 21 custom operator panels under `frontend/src/components/PropertiesPanel/CustomPanels/`.
- **Canvas permission reason propagation**: Pass `readOnlyReason` (derived from `canEdit` / flow ownership via `usePermissionReason` or Canvas messages) into `appData` alongside `readOnly: !canEditFlow` so read-only notices and `PermissionTooltip` wrappers display the accurate role or ownership explanation.
- **Shared form & composite inputs**:
  - Thread `readOnly` / `disabled` through `ProviderFieldsForm` (including `NullableNumberInput`), `JsonTextArea`, `ListInput`, `VaultInput`, and `TagInput`.
  - Fix `TagInput` so `disabled` suppresses chip dismissal (`filter={!disabled}`) and ignores keyboard/blur commits.
  - Update `ListInput` so `disabled` disables the `TextInput`, `Add` button, and row remove `IconButton`s while keeping the `Table` and `Pagination` controls usable for inspecting committed items.
  - Update `JsonTextArea` to accept `disabled`/`readOnly` and suppress edits while preserving scrollable/selectable text inspection.
- **All 21 custom operator panels & feature tabs**:
  - Pass explicit `disabled={isReadOnly}` / `readOnly={isReadOnly}` to every editable Carbon control (`FilterableMultiSelect`, `Dropdown`, `ComboBox`, `Toggle`, `TextInput`, `TextArea`, `NumberInput`, `Checkbox`, `RadioButton`, `TagInput`) and custom composite control.
  - Disable or hide mutating triggers (`AnnotationFilter` Add/Update Criteria and row delete `TrashCan`, `VectorDB` empty-state Add and `VectorDBSummaryTable` batch `Remove`, `ConditionBuilderTearsheet` Save, `AddFeatureMappingModal` Save) with `PermissionTooltip` explanations where appropriate, while allowing read-only inspection of `VectorDBFeatureMappingTearsheet` (relabeled as `View feature mappings` with a Close-only footer and all fields/actions disabled).
  - Guard `MergingPanelBody` so it never calls `controller.setSaveButtonDisable(false)` when `readOnly` is true.
  - Gate `OutputFeaturesTab` "Downstream use" checkboxes (`disabled={isMandatory || isReadOnly}`) and switch its expanded tearsheet footer to a non-mutating close action in read-only mode.
  - Keep purely informational / inspection controls enabled (`Tabs` switching, `AccordionItem` expand/collapse, `CriteriaFullViewTearsheet` trigger and table search/pagination, `Merging` preview tearsheet and preview-mode `Dropdown`, `InputFeaturesTab` and `OutputFeaturesTab` expand tearsheet + search, `VectorDBSummaryTable` search).
  - Avoid stacked `InlineNotification` banners on no-configuration panels (`DocQuality`, `Ededup`) in read-only mode by rendering their `"No configuration required"` explanation as plain informational text when the panel-level read-only permission banner is shown.
- **Save button, Close label & Elyra fallback**:
  - Keep Elyra's Save button disabled (`controller.setSaveButtonDisable(true)`) and `applyPropertyChanges` blocked in `CommonPropertiesWrapper` when `readOnly` is true, relabel Elyra's secondary footer button from `"Cancel"` to `"Close"` via `propertiesConfig.buttonLabels` (since there are no unsaved changes to discard), and show a localized permission notice/explanation inside the properties panel so users understand why Save and editing are unavailable.
- **Testing & verification**:
  - Add Vitest + React Testing Library unit tests for `CommonPropertiesPanel`, `CommonPropertiesWrapper`, `PropertiesPanelContext`, shared form inputs (`ProviderFieldsForm`, `JsonTextArea`, `ListInput`, `VaultInput`, `TagInput`), `OutputFeaturesTab`, and representative custom panels (`ACL`, `AnnotationFilter`, `DocumentClassifier`, `Embeddings`, `Extract`, `IngestSource`, `Merging`, `PiiAndHap`, `Readability`, `StorageOutput`, `VectorDB`), plus manual browser verification for `viewer`, non-owner `editor`, owner `editor`, and `admin` sessions.

### Relevant Carbon Design System Components & Patterns

- `@carbon/react`: `Tabs`, `TabList`, `Tab`, `TabPanels`, `TabPanel`, `Accordion`, `AccordionItem`, `Dropdown`, `FilterableMultiSelect`, `ComboBox`, `Toggle`, `TextInput`, `TextArea`, `NumberInput`, `Checkbox`, `RadioButton`, `Tag`, `Button`, `IconButton`, `InlineNotification`, `Tooltip`, `DataTable`, `Pagination`, `Modal`, `ComposedModal`.
- `@carbon/ibm-products`: `Tearsheet`, `NoDataEmptyState`.
- App patterns: `PermissionTooltip` (`@/components/common/PermissionTooltip`), `SharedDataTable`, `SharedTearsheet`, `ProviderFieldsForm`, `JsonTextArea`, `ListInput`, `VaultInput`, `TagInput`.

## Non-goals

- Changing backend RBAC enforcement or REST API endpoints (`/api/v1/flows/*`, `/api/v1/operators/*`).
- Modifying `ReadOnlyCanvas` (execution run viewer) or `LinkConditionTearsheet` (which already implements `isReadOnly`).
- Refactoring operator business logic, parameter schemas (`*_paramDef.json`), or Redux state slices (`authSlice`, `flowSlice`).
- Introducing new routes under `/ui` or changing BFF proxy configuration.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `frontend/properties-panel`: explicit read-only mode contract across `CommonPropertiesPanel`, `CommonPropertiesWrapper`, `OutputFeaturesTab`, shared form inputs (`ProviderFieldsForm`, `JsonTextArea`, `TagInput`), and all custom operator panels — disabling editable Carbon/composite widgets and mutating actions with permission explanations while keeping read-only inspection controls usable.
- `frontend/common/list-input`: disabled/read-only mode disables item addition and removal while keeping committed-item table viewing and pagination usable.
- `frontend/common/vault-input`: disabled/read-only mode disables the Use Vault toggle and value/path input and prevents `onChange` mutations.

## Impact

- **Affected Layer**: Frontend only (`frontend/src/` and `frontend/tests/unit/`).
- **Affected Files**:
  - `frontend/src/pages/Canvas/Canvas.tsx` (pass `readOnlyReason` in `appData`).
  - `frontend/src/types/elyra.ts` (`readOnlyReason?: string` on `ElyraAppData`).
  - `frontend/src/components/PropertiesPanel/PropertiesPanelContext.tsx` (new context/hook), `CommonPropertiesPanel.tsx`, `CommonPropertiesPanel.messages.ts`, `CommonPropertiesPanel.module.scss`, `CommonPropertiesWrapper.tsx`, `CommonPropertiesWrapper.messages.ts`.
  - `frontend/src/components/PropertiesPanel/FeatureTabs/OutputFeaturesTab.tsx`, `OutputFeaturesTab.messages.ts`.
  - `frontend/src/components/common/JsonTextArea/JsonTextArea.tsx`, `ListInput/ListInput.tsx`, `VaultInput/VaultInput.tsx`, `TagInput/TagInput.tsx`.
  - `frontend/src/components/PropertiesPanel/CustomPanels/shared/ProviderFieldsForm.tsx` and custom panels under `frontend/src/components/PropertiesPanel/CustomPanels/`.
  - `frontend/src/i18n/messages_en.json` (extracted i18n strings for any new permission messages/tooltips).
  - Unit tests under `frontend/tests/unit/`.
- **Routing / BFF / Redux**: No changes to `/ui` routes, Express BFF proxy, or Redux slices.
