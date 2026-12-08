# Tasks

## 1. Read-only contract & wrapper gating

- [ ] 1.1 [frontend] Add `readOnlyReason?: string` to `ElyraAppData` in `frontend/src/types/elyra.ts` and pass `readOnlyReason` from `Canvas.tsx` (`openNodePanel`) alongside `readOnly: !canEditFlow`.
- [ ] 1.2 [frontend] Create `PropertiesPanelContext` (`frontend/src/components/PropertiesPanel/PropertiesPanelContext.tsx`) providing a `useMemo`-memoized `{ readOnly, readOnlyReason }` value (`PropertiesPanelProvider`) and exporting `usePropertiesPanelReadOnly(controller?: ElyraController)` with `appData.readOnly` fallback for isolated panel renders.
- [ ] 1.3 [frontend] Update `CommonPropertiesPanel.tsx` (+ `.messages.ts`, `.module.scss`) to remove `<fieldset disabled={isReadOnly}>`, provide `PropertiesPanelContext`, display a localized read-only permission explanation notice when `isReadOnly` is true, add `if (isReadOnly) { return; }` guards in `handleEditLabel` and `handleLabelChange`, pass `readOnly={isReadOnly}` to `OutputFeaturesTab`, and keep `Tabs` and `displayLabel` read-only behavior intact.
- [ ] 1.4 [frontend] Update `CommonPropertiesWrapper.tsx` to wrap `propertiesConfig` and `callbacks` passed to `<CommonProperties>` in `useMemo`, and verify it keeps `setSaveButtonDisable(true)` in `controllerHandler` and `propertyListener` and blocks `applyPropertyChanges` in read-only mode (including for fallback/parameter-def-driven panels).

## 2. Shared form inputs & FeatureTabs

- [ ] 2.1 [frontend] Update `JsonTextArea.tsx` to accept `disabled?: boolean` and `readOnly?: boolean`, pass them to Carbon `TextArea`, and guard `handleChange`.
- [ ] 2.2 [frontend] Update `ListInput.tsx` to accept `disabled?: boolean`, disable `TextInput`, the `Add` button, and row remove `IconButton`s, and guard `commit`/`handleRemove` while keeping `Table` and `Pagination` interactive.
- [ ] 2.3 [frontend] Update `TagInput.tsx` so `disabled` suppresses chip removal (`filter={!disabled}` on Carbon `Tag`) and guards `handleKeyDown`/`handleBlur`/`handleRemove`.
- [ ] 2.4 [frontend] Verify `VaultInput.tsx` guards `handleToggle` and `onChange` when `disabled` is true.
- [ ] 2.5 [frontend] Update `ProviderFieldsForm.tsx` to accept `readOnly?: boolean` and pass `disabled={readOnly}` / `readOnly={readOnly}` to `VaultInput`, `NullableNumberInput` (`Toggle` + `NumberInput`), `Toggle`, `NumberInput`, `ListInput`, `JsonTextArea`, and `TextInput`.
- [ ] 2.6 [frontend] Update `OutputFeaturesTab.tsx` (+ `.messages.ts`) to accept `readOnly?: boolean`, disable "Downstream use" checkboxes (`disabled={isMandatory || readOnly}`), guard `toggleFeature`, and use a close-only tearsheet action in read-only mode while keeping search and `Maximize` expansion enabled.

## 3. Custom operator panels (all 21 panels)

- [ ] 3.1 [frontend] Thread `readOnly` into simple and provider-backed panels: `ACL`, `Chunker`, `DocumentClassifier`, `DocumentSet`, `Embeddings`, `EntityCuration`, `IngestSource`, `LanguageDetect`, `MlEnrichment`, `Noop`, `PiiAndHap`, `Readability`, `Redaction` — passing explicit `disabled`/`readOnly` to all Carbon widgets (`FilterableMultiSelect`, `Dropdown`, `Toggle`, `TextInput`, `TextArea`, `NumberInput`) and shared components (`ProviderFieldsForm`, `JsonTextArea`) while keeping `Accordion` controls enabled.
- [ ] 3.2 [frontend] Thread `readOnly` into `Extract` and `StorageOutput`, disabling all `Dropdown`, `Toggle`, `TextInput`, `TextArea`, `Checkbox`, `NumberInput`, `VaultInput`, `JsonTextArea`, and `TagInput` controls while keeping `Accordion` sections expandable.
- [ ] 3.3 [frontend] Update `AnnotationFilter.tsx`, `ConditionBuilderTearsheet.tsx`, and `ConditionBuilder.tsx`: disable `Add/Update Criteria` and row delete buttons with `PermissionTooltip`, support `readOnly` inside `ConditionBuilderTearsheet` (disabling tabs-discard/inputs/`Save`), and keep `Maximize` + `CriteriaFullViewTearsheet` (and its table search/pagination) enabled.
- [ ] 3.4 [frontend] Update `Merging.tsx`: disable `RadioButton` and `column_option` `Dropdown` in read-only mode, guard all `controller.setSaveButtonDisable(false)` calls when `readOnly` is true, and keep the `Preview merge` button and preview `Tearsheet` (including its preview-mode `Dropdown`) enabled.
- [ ] 3.5 [frontend] Update `VectorDB.tsx`, `VectorDBSummaryTable.tsx`, `VectorDBSummaryTable.messages.ts`, `VectorDBFeatureMappingTearsheet.tsx`, `VectorDBFeatureMappingTable.tsx`, and `AddFeatureMappingModal.tsx`: disable all connection/auth/provider/advanced JSON controls in read-only mode, disable `VectorDBEmptyState` Add and `VectorDBSummaryTable` batch `Remove` with `PermissionTooltip`, relabel `Edit feature mappings` to `View feature mappings` in read-only mode to open `VectorDBFeatureMappingTearsheet` with a Close-only footer, keep `VectorDBSummaryTable` search enabled, and propagate `readOnly` into `VectorDBFeatureMappingTearsheet` (`ComboBox`, `TextInput`, `Dropdown`, `Checkbox`, `Add`/`Remove`, and `Save`).
- [ ] 3.6 [frontend] Verify informational-only panels (`Branching`, `DocQuality`, `Ededup`) remain readable with no interactive mutators.
- [ ] 3.7 [frontend] Run `npm run extract:messages` in `frontend/` if new i18n messages were added, and verify `messages_en.json` is updated.

## 4. Unit tests, build checks & browser verification

- [ ] 4.1 [frontend] Add/update unit tests under `frontend/tests/unit/` for `JsonTextArea`, `ListInput`, `VaultInput`, `TagInput`, `ProviderFieldsForm`, `CommonPropertiesPanel`, `CommonPropertiesWrapper`, and `OutputFeaturesTab` verifying read-only vs. editable behavior.
- [ ] 4.2 [frontend] Add unit tests for representative custom panels (`DocumentClassifier`, `PiiAndHap`, `IngestSource`, `Readability`, `AnnotationFilter`, `Merging`, `VectorDB`, `Extract`, `StorageOutput`, `ACL`) asserting editable Carbon/composite widgets are disabled, inspection controls (`CriteriaFullViewTearsheet`, `Merging` preview tearsheet, `Tabs`, `Accordion`) stay usable, and no `updatePropertyValue` / `setSaveButtonDisable(false)` calls occur in read-only mode.
- [ ] 4.3 [frontend] Run `cd frontend && npm test && npm run lint && npm run build` and verify all tests, ESLint, TypeScript compilation, and Vite build pass.
- [ ] 4.4 [frontend] Run `openspec validate fix-properties-panel-readonly-mode --strict` and verify strict validation passes.
- [ ] 4.5 [frontend] Perform manual browser verification on `/flows/:flow_id/canvas` for `viewer`, non-owner `editor`, owner `editor`, and `admin` roles across representative operator panels (including `FilterableMultiSelect`, `Dropdown`, `ComboBox`, `Toggle`, `NumberInput`, `TagInput`, `JsonTextArea`, `ListInput`, `VaultInput`, `AnnotationFilter` `CriteriaFullViewTearsheet`, `Merging` preview, `VectorDB`, and `Output` tab).
