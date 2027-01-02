# Design

## Context

In `Canvas.tsx`, `canEditFlow = canModifyAsset(currentFlow?.created_by)` determines whether the current user may edit the flow (`admin`, or `editor` who owns the flow or when `created_by` is unset). `Canvas.tsx` passes `readOnly: !canEditFlow` and `readOnlyReason` in `propertiesInfo.appData` and `readOnly={!canEditFlow}` to `CommonPropertiesWrapper`.

Previously, `CommonPropertiesPanel` wrapped `<ConfigureComponent />` in `<fieldset disabled={isReadOnly}>`, which left Carbon widgets interactive while disabling inspection triggers. Merely passing `disabled={true}` to Carbon form inputs improves safety, but yields a low-contrast, cluttered UI full of greyed-out dropdowns, toggles, radio groups, and text boxes plus a disabled `Save` footer. Instead, read-only mode should render a dedicated, high-contrast **read-only properties presentation** (label with tooltip + readable value text, no `Save`/`Cancel` footer), matching the Carbon / watsonx read-only panel pattern while preserving full inspection capabilities.

## Goals / Non-Goals

**Goals:**
- Replace `<fieldset disabled>` with an explicit React read-only contract (`PropertiesPanelContext` + explicit `readOnly` props) across `CommonPropertiesPanel`, feature tabs, shared form inputs, and all 22 custom operator panels.
- Render every configuration field in read-only mode as clean, high-contrast, selectable **label (with tooltip) + formatted value** text (e.g., `watsonx.ai`, `On`, `Off`, `Standard`, `-` when empty) rather than greyed-out disabled inputs.
- Replace Elyra's `Cancel` / `Save` footer in read-only mode (by setting `propertiesConfig.applyOnBlur = true` to hide Elyra's buttons and rendering a Close-only bottom footer button) while guarding `applyPropertyChanges` and all mutation callbacks as defense-in-depth.
- Mask raw secret values in `VaultInput` / sensitive fields as `••••••••` while displaying `vault://...` references in plain text for inspection.
- Keep all read-only inspection controls (`Tabs`, `AccordionItem` expand/collapse, `DefinitionTooltip`, `ListInput` pagination, `CriteriaFullViewTearsheet`, `Merging` preview tearsheet and preview-mode selector, `VectorDB` `View feature mappings` tearsheet, `InputFeaturesTab`/`OutputFeaturesTab` expanded tearsheets, table search) fully interactive.
- Preserve `admin` and owner `editor` editable behavior completely unchanged.

**Non-Goals:**
- Changing Elyra's `@elyra/canvas` library internals.
- Modifying `LinkConditionTearsheet` or `ReadOnlyCanvas`.
- Changing backend APIs, Redux state shape, or `/ui` routing.

## Decisions

### 1. Explicit Read-Only Propagation via `PropertiesPanelContext` + Explicit Component Props

We introduce `PropertiesPanelContext` (`frontend/src/components/PropertiesPanel/PropertiesPanelContext.tsx`) exporting `PropertiesPanelProvider` and `usePropertiesPanelReadOnly(controller?: ElyraController): { readOnly: boolean; readOnlyReason: string | null }`.

- `CommonPropertiesPanel` wraps its tabs/content in `<PropertiesPanelProvider readOnly={isReadOnly} readOnlyReason={resolvedReadOnlyReason}>` and removes `<fieldset disabled={isReadOnly}>`.
- `PropertiesPanelProvider` MUST wrap its context value `{ readOnly, readOnlyReason }` in `useMemo` (ESLint enforces `react/jsx-no-constructed-context-values` as an error, and memoizing prevents all 22 custom panels from re-rendering unnecessarily on parent updates).
- `CommonPropertiesPanel` keeps the node display name as plain non-editable text (hiding the inline edit `IconButton`) and guards `handleEditLabel` and `handleLabelChange` with `if (isReadOnly) { return; }`.
- Shared reusable components (`ReadOnlyFieldValue`, `ProviderFieldsForm`, `JsonTextArea`, `ListInput`, `VaultInput`, `TagInput`, `OutputFeaturesTab`, `ConditionBuilderTearsheet`, `VectorDBSummaryTable`, `VectorDBFeatureMappingTearsheet`, `VectorDBFeatureMappingTable`, `AddFeatureMappingModal`) accept explicit `readOnly?: boolean` / `disabled?: boolean` props so they remain decoupled from `PropertiesPanelContext`.
- Custom panel bodies (`*PanelBody`) call `const { readOnly, readOnlyReason } = usePropertiesPanelReadOnly(controller)`. When rendered outside `PropertiesPanelProvider` (e.g., isolated unit tests), `usePropertiesPanelReadOnly(controller)` falls back to `controller?.getAppData?.()?.readOnly === true` and `readOnlyReason` from `appData` (or `null`).

### 2. Shared `ReadOnlyFieldValue` Presentation Pattern

We introduce a lightweight shared component `ReadOnlyFieldValue` (`frontend/src/components/PropertiesPanel/CustomPanels/shared/ReadOnlyFieldValue.tsx` + `.module.scss`) used across custom panels and shared inputs whenever `readOnly` is true:

| Field / Widget Type | Editable Mode (`readOnly=false`) | Read-Only Mode (`readOnly=true`) |
|---|---|---|
| Text / Number (`TextInput`, `NumberInput`) | Carbon input | Plain text value (`$text-primary`), or `-` (`$text-secondary`) when empty/unset |
| Nullable number (`NullableNumberInput`) | Toggle + `NumberInput` | Numeric value when set, or localized `No limit` when null |
| Single-select (`Dropdown`, `ComboBox`, `RadioButton`) | Carbon selector | Localized display label of selected option, or `-` when empty |
| Boolean (`Toggle`, `Checkbox`) | Carbon `Toggle` / `Checkbox` | Localized `On` / `Off` |
| Multi-select (`FilterableMultiSelect`) | Carbon multiselect | Comma-separated localized labels (or read-only non-dismissible tags), or `-` when empty |
| Tags (`TagInput`) | Input + dismissible `<Tag filter>` | Non-dismissible `<Tag filter={false}>` chips (or `-` when empty), no text input |
| JSON (`JsonTextArea`, VectorDB Advanced JSON) | Carbon `TextArea` | Read-only formatted `<pre>` code block (scrollable & selectable), or `-` when empty |
| Lists (`ListInput`) | Input + `Add +` + Table with `Remove` | Input, `Add +`, and `Remove` column hidden; paginated read-only `Table` stays interactive (or `-` when empty) |
| Sensitive fields (`VaultInput`) | `Use Vault` toggle + `PasswordInput`/`TextInput` | If `vault://...`, displays the vault reference string in plain text; if a non-empty inline credential is stored, renders `••••••••`; if empty, renders `-` | <!-- pragma: allowlist secret -->

- Each field keeps its existing `DefinitionTooltip` / `RequiredParamTooltip` label above `ReadOnlyFieldValue`, so users can still hover/focus labels to read parameter descriptions.
- `Accordion` / `AccordionItem` wrappers remain mounted and expandable/collapsible in read-only mode so users can inspect advanced/nested settings.

### 3. Component Hierarchy & Footer Hiding

```text
Canvas.tsx (passes appData.readOnly, appData.readOnlyReason)
└── CommonPropertiesWrapper (readOnly prop: sets propertiesConfig.applyOnBlur=true to hide Elyra Save/Cancel footer and renders a Close-only bottom footer; keeps setSaveButtonDisable(true) & guards applyPropertyChanges)
    └── CommonProperties (@elyra/canvas — rightFlyout; Elyra Save/Cancel footer hidden when readOnly)
        └── CommonPropertiesPanelWrapper
            └── CommonPropertiesPanel
                ├── InlineNotification (single permission notice banner when isReadOnly)
                ├── Display label (plain non-editable text when isReadOnly; Edit IconButton hidden)
                └── PropertiesPanelProvider (readOnly, readOnlyReason)
                    └── Tabs (Configuration | Input | Output — always interactive)
                        ├── TabPanel [Configuration]
                        │   └── <ConfigureComponent /> (one of 22 CustomPanels — NO <fieldset disabled>)
                        │       ├── Fields → DefinitionTooltip / RequiredParamTooltip + ReadOnlyFieldValue
                        │       ├── Accordion / AccordionItem → always expandable
                        │       ├── Shared inputs: ProviderFieldsForm, JsonTextArea, ListInput, VaultInput, TagInput
                        │       ├── AnnotationFilter → read-only criteria table + Maximize (CriteriaFullViewTearsheet); Add/Delete hidden or disabled
                        │       ├── Merging → read-only merge config + Preview Tearsheet (interactive preview dropdown); skips setSaveButtonDisable(false)
                        │       ├── VectorDB → read-only provider/connection/auth/advanced JSON (OpenSearch, Milvus, Weaviate) + Summary table with "View feature mappings" → Tearsheet (readOnly, Close-only footer)
                        │       └── DocQuality / Ededup → plain "No configuration required" text when readOnly (no stacked InlineNotification)
                        ├── TabPanel [Input]
                        │   └── InputFeaturesTab (always read-only; search + Maximize Tearsheet enabled)
                        └── TabPanel [Output]
                            └── OutputFeaturesTab (readOnly)
                                ├── Downstream-use column → read-only status / disabled checkboxes (no mutation)
                                └── Search + Maximize Tearsheet → enabled (Close-only footer)
```

### 4. Hiding the Elyra Footer & Single Permission Notice

- Elyra's `<CommonProperties>` hides its `Cancel` / `Save` footer bar natively when `propertiesConfig.applyOnBlur` is `true` alongside `rightFlyout: true` (`displayFooterButtons = showPropertiesButtons && !applyOnBlur`).
- When `readOnly` is `true`:
  1. `CommonPropertiesWrapper` sets `applyOnBlur: true` in its memoized `propertiesConfig` (hiding Elyra's `Cancel` / `Save` buttons) and renders a pinned Close-only bottom footer (`Button kind="secondary"`, localized `Close`, invoking `handleClosePropertiesDialog`).
  2. `CommonPropertiesWrapper` still guards `handleApplyPropertyChanges` (early return when `readOnly` is true) and calls `setSaveButtonDisable(true)` in `controllerHandler` and `propertyListener` as defense-in-depth (so `applyOnBlur` can never write to `canvasController` or mark the flow dirty, even for fallback Elyra parameter-def panels).
  3. `CommonPropertiesPanel` renders a single compact low-contrast `InlineNotification` (`kind="info"`, `hideCloseButton`) at the top of the panel explaining `readOnlyReason` (role vs. ownership).
  4. Informational-only no-configuration panels (`DocQuality`, `Ededup`) render their `"No configuration required"` explanation as plain informational text when `readOnly` is true so only the single top-level read-only banner is displayed (preserving their existing `InlineNotification` in editable mode).
- When `readOnly` is `false`, `applyOnBlur` is omitted (`false`), preserving Elyra's standard `Cancel` / `Save` footer.

### 5. VectorDB & AnnotationFilter Inspection vs. Mutation

- **VectorDB**: Connection and authentication fields (OpenSearch, Milvus, Weaviate) render via `ReadOnlyFieldValue` (with `VaultInput` showing `vault://` references in plain text and masking raw secrets as `••••••••`). `VectorDBEmptyState` omits/disables the `Add feature mappings` mutator; `VectorDBSummaryTable` keeps search enabled, disables/hides row selection and batch `Remove`, and relabels `Edit feature mappings` to `View feature mappings` to open `VectorDBFeatureMappingTearsheet` in read-only mode (Close-only footer, read-only resource/metric/engine/index-type/sparse values and non-editable mapping rows).
- **AnnotationFilter**: Hides or disables `Add/Update Criteria` and row delete controls while keeping the criteria table, search, and `Maximize` (`CriteriaFullViewTearsheet`) fully interactive.

### 6. Styling & SCSS Tokens

- `ReadOnlyFieldValue.module.scss` uses Carbon typography and theme tokens (`$text-primary`, `$text-secondary`, `$layer-01`, `$border-subtle-01`, `$spacing-02`, `$spacing-03`, `@include type.type-style('body-compact-01')`, `@include type.type-style('code-01')`) — no hard-coded hex colors or `px` values.
- Supports both light and dark Carbon themes automatically via theme tokens.

## Risks / Trade-offs

- **22 panels to update cleanly**: Converting inputs to read-only label + value views across 22 panels touches many JSX blocks.
  - *Mitigation*: Centralize formatting in `ReadOnlyFieldValue` + shared inputs (`ProviderFieldsForm`, `JsonTextArea`, `ListInput`, `VaultInput`, `TagInput`), maintain an explicit per-panel checklist in `tasks.md`, and cover all 22 panels in unit tests asserting no editable inputs are rendered and no `updatePropertyValue` calls occur in read-only mode.
- **Secret exposure risk in read-only text**: Rendering raw passwords, API keys, or URL credentials as plain text would leak secrets on screen.
  - *Mitigation*: `VaultInput` in read-only mode strictly checks `isVaultReference(value)` — only `vault://...` paths are shown as text and any other non-empty string is rendered as `••••••••`. `JsonTextArea` applies deny-by-default `maskSensitiveJsonValues` (masking non-vault strings, primitives, and nested leaves under sensitive keys such as `api_key`, `clientSecret`, `Authorization`, `credentials`, while allow-listing harmless config knobs like `max_tokens` and `token_limit`). `ReadOnlyFieldValue` and read-only `ListInput` redact embedded URL userinfo (`https://<user>:<pass>@host` -> `https://••••••••@host`), and read-only `ListInput` also masks sensitive fields in non-string object items.
- **Unseeded operator defaults in read-only mode**: `useProviderConfigDefaults` skips controller mutations when `readOnly` is true so opening a panel never dirties flow state.
  - *Mitigation*: `ProviderFieldsForm` falls back to operator metadata defaults (`properties[key].default`) for read-only display when no `provider_config` values have been persisted yet, while panels without schema defaults display persisted values (or `-` when unset).
- **Direct panel tests without `CommonPropertiesPanel`**: Standalone tests render `<SomePanelBody controller={mockController} />` without `PropertiesPanelProvider`.
  - *Mitigation*: `usePropertiesPanelReadOnly(controller)` falls back to `controller?.getAppData?.()?.readOnly === true` so standalone and wrapped renders behave identically.
