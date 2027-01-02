# Proposal

## Why

In frontend auth and RBAC, `CommonPropertiesPanel` currently gates operator configuration by wrapping the custom panel body in `<fieldset disabled={!canEditFlow}>` (via `appData.readOnly === true`) and calling `controller.setSaveButtonDisable(true)`.

Relying on native `<fieldset disabled>` or simply disabling form inputs has three defects:

1. **Non-native Carbon and composite controls remain interactive or unstyled**: Carbon widgets (`FilterableMultiSelect`, `Dropdown`, `ComboBox`, `Toggle`, `NumberInput`, `TagInput`) and custom composite inputs (`ProviderFieldsForm`, `JsonTextArea`, `ListInput`, `VaultInput`) rely on React props rather than an enclosing `<fieldset disabled>`. For example, `TagInput` renders dismissible `<Tag filter>` chips, `OutputFeaturesTab` renders "Downstream use" `<Checkbox>` controls outside the `<fieldset>` entirely, `MergingPanelBody` directly calls `controller.setSaveButtonDisable(false)` on option changes/unmount, and table/modal mutators (`AnnotationFilter` Add/Update Criteria and delete row buttons, `VectorDB` Add/Remove/Edit triggers and tearsheet Save) are not uniformly gated.
2. **Legitimate read-only inspection controls are disabled**: `<fieldset disabled>` indiscriminately disables read-only inspection actions that viewers and non-owner editors should still be able to use — such as opening `CriteriaFullViewTearsheet` in `AnnotationFilter`, opening `Merging`'s preview tearsheet and switching its preview-type dropdown, expanding `AccordionItem` sections, and paging/searching read-only tables.
3. **Greyed-out disabled inputs hurt readability**: Simply disabling form controls renders low-contrast greyed-out dropdowns, toggles, radio groups, and text boxes alongside a disabled `Save` footer. For read-only inspection, users need a clean, high-contrast **read-only properties view** where each field displays its tooltip label and human-readable value as crisp plain text (e.g., `watsonx.ai`, `On`, `Off`, `Standard`, `-` when empty) and the `Cancel` / `Save` footer is hidden.

## What Changes

Layers affected: **frontend-only** (React / Carbon / Elyra `CommonProperties` UI components; no backend API, routing under `/ui`, BFF proxy, or Redux state slice changes).

- **Explicit read-only contract**: Replace `<fieldset disabled={isReadOnly}>` in `CommonPropertiesPanel` with an explicit `PropertiesPanelContext` (`readOnly` and `readOnlyReason`) and explicit `readOnly` prop propagation across `CommonPropertiesPanel`, `OutputFeaturesTab`, shared inputs, and all 22 custom operator panels under `frontend/src/components/PropertiesPanel/CustomPanels/` (including `KeywordCount` and `VectorDB` Weaviate).
- **Read-only label + value presentation**:
  - Introduce a shared `ReadOnlyFieldValue` display component (under `frontend/src/components/PropertiesPanel/CustomPanels/shared/`) that renders high-contrast, selectable plain-text values beneath each field's `DefinitionTooltip` / `RequiredParamTooltip` label:
    - Single-select dropdowns, radio groups, strings, and numbers render their localized display label or value, or `-` when unset/empty.
    - Booleans (`Toggle`, `Checkbox`) render localized `On` / `Off`.
    - Multi-selects (`FilterableMultiSelect`) and `TagInput` render comma-separated readable values or non-dismissible read-only tags (`-` when empty).
    - `JsonTextArea` and advanced JSON blocks render a read-only formatted code/JSON block (`-` when empty).
    - `ListInput` hides the text input, `Add +` button, and row `Remove` column in read-only mode while keeping the paginated read-only `Table` interactive for browsing committed items (or `-` when empty).
    - `VaultInput` / sensitive fields display `vault://...` references in plain text for inspection, mask non-vault raw secrets as `••••••••`, and display `-` when empty.
- **Hide Save/Cancel footer in read-only mode**:
  - In `CommonPropertiesWrapper`, set `propertiesConfig.applyOnBlur = true` when `readOnly` is true so Elyra's `<CommonProperties>` hides its `Cancel` / `Save` footer buttons, and render a Close-only bottom footer (`Close` button calling `onClose`) while `handleApplyPropertyChanges` returns early and `setSaveButtonDisable(true)` remains enforced as defense-in-depth.
  - Display a single compact top-level `InlineNotification` (`kind="info"`) in `CommonPropertiesPanel` explaining why the flow is read-only (`readOnlyReason` from `Canvas.tsx` via `usePermissionReason`).
  - Avoid stacked `InlineNotification` banners on no-configuration panels (`DocQuality`, `Ededup`) in read-only mode by rendering their `"No configuration required"` explanation as plain informational text.
- **All 22 custom operator panels & feature tabs**:
  - Render read-only label + value views in place of editable inputs across all 22 custom panels (`ACL`, `AnnotationFilter`, `Branching`, `Chunker`, `DocQuality`, `DocumentClassifier`, `DocumentSet`, `Ededup`, `Embeddings`, `EntityCuration`, `Extract`, `IngestSource`, `KeywordCount`, `LanguageDetect`, `Merging`, `MlEnrichment`, `Noop`, `PiiAndHap`, `Readability`, `Redaction`, `StorageOutput`, `VectorDB`), while guarding all mutation handlers (`controller.updatePropertyValue`, `controller.setSaveButtonDisable(false)`).
  - Hide or gate mutating triggers (`AnnotationFilter` Add/Update Criteria and row delete `TrashCan`, `VectorDB` empty-state Add and `VectorDBSummaryTable` batch `Remove`, `ConditionBuilderTearsheet` Save, `AddFeatureMappingModal` Save), while allowing read-only inspection of `VectorDBFeatureMappingTearsheet` (relabeled as `View feature mappings` with a Close-only footer and read-only field values).
  - Gate `OutputFeaturesTab` "Downstream use" controls in read-only mode and switch its expanded tearsheet footer to a Close-only action.
  - Keep purely informational / inspection controls enabled (`Tabs` switching, `AccordionItem` expand/collapse, `DefinitionTooltip` hover/focus, `ListInput` pagination, `CriteriaFullViewTearsheet` trigger and table search/pagination, `Merging` preview tearsheet and preview-mode `Dropdown`, `InputFeaturesTab` and `OutputFeaturesTab` expand tearsheet + search, `VectorDBSummaryTable` search).
- **Testing & verification**:
  - Update Vitest + React Testing Library unit tests for `CommonPropertiesPanel`, `CommonPropertiesWrapper`, `PropertiesPanelContext`, `ReadOnlyFieldValue`, shared form inputs (`ProviderFieldsForm`, `JsonTextArea`, `ListInput`, `VaultInput`, `TagInput`), `OutputFeaturesTab`, and representative custom panels across all 22 operators, plus manual browser verification for `viewer`, non-owner `editor`, owner `editor`, and `admin` sessions.

### Relevant Carbon Design System Components & Patterns

- `@carbon/react`: `Tabs`, `TabList`, `Tab`, `TabPanels`, `TabPanel`, `Accordion`, `AccordionItem`, `DefinitionTooltip`, `InlineNotification`, `DataTable`, `Pagination`, `Tag`, `Button`, `IconButton`, `Dropdown`, `FilterableMultiSelect`, `ComboBox`, `Toggle`, `TextInput`, `TextArea`, `NumberInput`, `Checkbox`, `RadioButton`, `Modal`, `ComposedModal`.
- `@carbon/ibm-products`: `Tearsheet`, `NoDataEmptyState`.
- App patterns: `ReadOnlyFieldValue`, `PermissionTooltip`, `SharedDataTable`, `SharedTearsheet`, `ProviderFieldsForm`, `JsonTextArea`, `ListInput`, `VaultInput`, `TagInput`.

## Non-goals

- Changing backend RBAC enforcement or REST API endpoints (`/api/v1/flows/*`, `/api/v1/operators/*`).
- Modifying `ReadOnlyCanvas` (execution run viewer) or `LinkConditionTearsheet` (which already implements `isReadOnly`).
- Refactoring operator business logic, parameter schemas (`*_paramDef.json`), or Redux state slices (`authSlice`, `flowSlice`).
- Introducing new routes under `/ui` or changing BFF proxy configuration.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `frontend/properties-panel`: explicit read-only mode contract across `CommonPropertiesPanel`, `CommonPropertiesWrapper`, `OutputFeaturesTab`, shared form inputs (`ReadOnlyFieldValue`, `ProviderFieldsForm`, `JsonTextArea`, `TagInput`), and all 22 custom operator panels — rendering high-contrast read-only label + value displays, hiding the `Save`/`Cancel` footer, and keeping read-only inspection controls usable.
- `frontend/common/list-input`: read-only/disabled mode suppresses item addition and removal (hiding entry/remove chrome in read-only mode) while keeping committed-item table viewing and pagination usable.
- `frontend/common/vault-input`: read-only/disabled mode renders `vault://` references in plain text, masks raw secrets as `••••••••` (or `-` when empty), and prevents `onChange` mutations.

## Impact

- **Affected Layer**: Frontend only (`frontend/src/` and `frontend/tests/unit/`).
- **Affected Files**:
  - `frontend/src/pages/Canvas/Canvas.tsx` (pass `readOnlyReason` in `appData`).
  - `frontend/src/types/elyra.ts` (`readOnlyReason?: string` on `ElyraAppData`).
  - `frontend/src/components/PropertiesPanel/PropertiesPanelContext.tsx`, `CommonPropertiesPanel.tsx`, `CommonPropertiesPanel.messages.ts`, `CommonPropertiesPanel.module.scss`, `CommonPropertiesWrapper.tsx`.
  - `frontend/src/components/PropertiesPanel/CustomPanels/shared/ReadOnlyFieldValue.tsx`, `ReadOnlyFieldValue.module.scss`, `ProviderFieldsForm.tsx`.
  - `frontend/src/components/PropertiesPanel/FeatureTabs/OutputFeaturesTab.tsx`, `OutputFeaturesTab.messages.ts`.
  - `frontend/src/components/common/JsonTextArea/JsonTextArea.tsx`, `ListInput/ListInput.tsx`, `VaultInput/VaultInput.tsx`, `TagInput/TagInput.tsx`.
  - All 22 custom operator panels under `frontend/src/components/PropertiesPanel/CustomPanels/`.
  - `frontend/src/i18n/messages_en.json`.
  - Unit tests under `frontend/tests/unit/`.
- **Routing / BFF / Redux**: No changes to `/ui` routes, Express BFF proxy, or Redux slices.
