# Design

## Context

In `Canvas.tsx`, `canEditFlow = canModifyAsset(currentFlow?.created_by)` determines whether the current user may edit the flow (`admin`, or `editor` who owns the flow or when `created_by` is unset). `Canvas.tsx` already passes `readOnly: !canEditFlow` in `propertiesInfo.appData` and `readOnly={!canEditFlow}` to `CommonPropertiesWrapper`.

Inside `CommonPropertiesPanel`:
- `isReadOnly` is derived from `appData.readOnly === true`.
- Currently, `<ConfigureComponent key={currentNodeId} controller={controller} />` is wrapped in `<fieldset disabled={isReadOnly}>`, while `OutputFeaturesTab` has no read-only guard at all.
- Carbon Design System interactive components (`FilterableMultiSelect`, `Dropdown`, `ComboBox`, `Toggle`, `NumberInput`, `TagInput` chips) use custom `<div>` wrappers, buttons, or React state that ignore ancestor `<fieldset disabled>`, leaving them interactive or visually active. Conversely, `<fieldset disabled>` disables `<button>` triggers for purely read-only inspection tearsheets (`CriteriaFullViewTearsheet`, `Merging` preview tearsheet) and prevents users from inspecting full node settings.
- Additionally, `MergingPanelBody` calls `controller.setSaveButtonDisable(false)` directly, which can race with read-only Save button gating.

## Goals / Non-Goals

**Goals:**
- Replace `<fieldset disabled>` with an explicit React read-only contract (`PropertiesPanelContext` + explicit `readOnly`/`disabled` props) across `CommonPropertiesPanel`, feature tabs, shared form inputs, and all 21 custom operator panels.
- Visually and functionally disable all editable Carbon/composite controls and mutating actions in read-only mode, preventing any `controller.updatePropertyValue`, `controller.setSaveButtonDisable(false)`, or `applyPropertyChanges` mutation.
- Keep all read-only inspection controls (`Tabs`, `AccordionItem` expand/collapse, `CriteriaFullViewTearsheet`, `Merging` preview tearsheet and preview-mode selector, `InputFeaturesTab`/`OutputFeaturesTab` expanded tearsheets, table search/pagination) fully interactive.
- Surface clear permission explanations for disabled Save/mutating controls without changing `admin` or owner `editor` behavior.

**Non-Goals:**
- Changing Elyra's `@elyra/canvas` library internals.
- Modifying `LinkConditionTearsheet` or `ReadOnlyCanvas`.
- Changing backend APIs, Redux state shape, or `/ui` routing.

## Decisions

### 1. Explicit Read-Only Propagation via `PropertiesPanelContext` + Explicit Component Props

We introduce `PropertiesPanelContext` (`frontend/src/components/PropertiesPanel/PropertiesPanelContext.tsx`) exporting `PropertiesPanelProvider` and `usePropertiesPanelReadOnly(controller?: ElyraController): { readOnly: boolean; readOnlyReason: string | null }`.

- `CommonPropertiesPanel` wraps its tabs/content in `<PropertiesPanelProvider readOnly={isReadOnly} readOnlyReason={resolvedReadOnlyReason}>` and removes `<fieldset disabled={isReadOnly}>`.
- `PropertiesPanelProvider` MUST wrap its context value `{ readOnly, readOnlyReason }` in `useMemo` (ESLint enforces `react/jsx-no-constructed-context-values` as an error, and memoizing prevents all 21 custom panels from re-rendering unnecessarily on parent updates).
- `CommonPropertiesPanel` also adds `if (isReadOnly) { return; }` guards inside `handleEditLabel` and `handleLabelChange` as defense-in-depth alongside hiding the inline edit `IconButton`.
- Shared reusable components (`ProviderFieldsForm`, `JsonTextArea`, `ListInput`, `VaultInput`, `TagInput`, `OutputFeaturesTab`, `ConditionBuilderTearsheet`, `VectorDBSummaryTable`, `VectorDBFeatureMappingTearsheet`, `VectorDBFeatureMappingTable`, `AddFeatureMappingModal`) accept explicit `readOnly?: boolean` / `disabled?: boolean` props so they stay decoupled from `PropertiesPanelContext` and remain reusable outside `PropertiesPanel` (e.g., `LinkConditionTearsheet`, `CreateProjectTearsheet`, standalone unit tests).
- Custom panel bodies (`*PanelBody`) call `const { readOnly, readOnlyReason } = usePropertiesPanelReadOnly(controller)` (and optionally accept a `readOnly?: boolean` prop override for isolated unit tests). When rendered outside `PropertiesPanelProvider`, `usePropertiesPanelReadOnly(controller)` falls back to `controller?.getAppData?.()?.readOnly === true` and `readOnlyReason` from `appData` (or `null`).
- **Alternative considered**: Passing `readOnly` solely through `OPERATOR_PANEL_MAP` props (`<ConfigureComponent controller={controller} readOnly={isReadOnly} />`). Using `usePropertiesPanelReadOnly(controller)` with optional prop/appData fallback avoids breaking any existing direct panel mounts in tests that only pass `{ controller }`, while still letting shared form inputs take explicit props.

### 2. Component Hierarchy & Carbon Controls Affected

```text
Canvas.tsx (passes appData.readOnly, appData.readOnlyReason)
└── CommonPropertiesWrapper (readOnly prop: gates controllerHandler, propertyListener, applyPropertyChanges; sets propertiesConfig.buttonLabels secondary="Close" in readOnly)
    └── CommonProperties (@elyra/canvas — owns rightFlyout + Save/Cancel buttons, or Save/Close in readOnly)
        └── CommonPropertiesPanelWrapper
            └── CommonPropertiesPanel
                ├── InlineNotification (single permission notice banner when isReadOnly)
                ├── TextInput (displayLabel — readOnly={!isEditingLabel}; Edit IconButton hidden when isReadOnly)
                └── PropertiesPanelProvider (readOnly, readOnlyReason)
                    └── Tabs (Configuration | Input | Output — always interactive)
                        ├── TabPanel [Configuration]
                        │   └── <ConfigureComponent /> (one of 21 CustomPanels — NO <fieldset disabled>)
                        │       ├── Carbon inputs: Dropdown, FilterableMultiSelect, ComboBox, Toggle,
                        │       │   TextInput, TextArea, NumberInput, Checkbox, RadioButton → disabled={readOnly}
                        │       ├── Accordion / AccordionItem → always interactive
                        │       ├── Shared inputs:
                        │       │   ├── ProviderFieldsForm (readOnly)
                        │       │   │   ├── VaultInput (disabled) → Toggle, PasswordInput/TextArea, TextInput
                        │       │   │   ├── NullableNumberInput (disabled) → Toggle, NumberInput
                        │       │   │   ├── ListInput (disabled) → TextInput, Add Button, Row Remove IconButton (Table/Pagination stay enabled)
                        │       │   │   ├── JsonTextArea (disabled/readOnly) → TextArea
                        │       │   │   └── TextInput / NumberInput / Toggle (disabled)
                        │       │   └── TagInput (disabled) → Tag (filter={!disabled}), TextInput (disabled)
                        │       ├── AnnotationFilter
                        │       │   ├── Criteria SharedDataTable search + Maximize Button → enabled
                        │       │   ├── CriteriaFullViewTearsheet → enabled (read-only inspection)
                        │       │   ├── Row Delete Button & Add/Update Criteria Button → disabled + PermissionTooltip
                        │       │   └── ConditionBuilderTearsheet (if opened) → readOnly (Save & inputs gated)
                        │       ├── Merging
                        │       │   ├── RadioButton & column_option Dropdown → disabled={readOnly}
                        │       │   ├── Preview Button & Preview Tearsheet (incl. preview Dropdown) → enabled
                        │       │   └── controller.setSaveButtonDisable(false) → skipped when readOnly
                        │       ├── VectorDB
                        │       │   ├── Provider/Auth Dropdowns, TextInputs, Toggles, VaultInputs, TextArea → disabled={readOnly}
                        │       │   ├── VectorDBEmptyState Add & VectorDBSummaryTable batch Remove → disabled + PermissionTooltip
                        │       │   ├── VectorDBSummaryTable → search enabled; "Edit feature mappings" relabeled "View feature mappings" → opens Tearsheet in readOnly
                        │       │   └── VectorDBFeatureMappingTearsheet (readOnly) → ComboBox, TextInput, Dropdown, Checkbox, Add/Remove disabled; Close-only footer
                        │       └── DocQuality / Ededup (no-config panels)
                        │           └── Plain informational text when readOnly (avoids stacking a second InlineNotification under the top permission banner); existing InlineNotification preserved when editable
                        ├── TabPanel [Input]
                        │   └── InputFeaturesTab (always read-only; search + Maximize Tearsheet enabled)
                        └── TabPanel [Output]
                            └── OutputFeaturesTab (readOnly)
                                ├── Downstream use Checkboxes (panel & tearsheet) → disabled={isMandatory || readOnly}
                                └── Search + Maximize Tearsheet → enabled (Close action in readOnly)
```

### 3. Redux / Controller / API Data Flow

This feature introduces **no new Redux actions, thunks, or API client calls**. All interactions write to or are blocked from writing to the Elyra `CommonPropertiesController` and `CanvasController`:

| User Interaction | Editable Mode (`readOnly=false`) | Read-Only Mode (`readOnly=true`) |
|---|---|---|
| Change field in custom panel / `ProviderFieldsForm` / `JsonTextArea` / `ListInput` / `VaultInput` / `TagInput` | Calls `controller.updatePropertyValue(...)` | Control is disabled; handler guards prevent `updatePropertyValue(...)` |
| Toggle "Downstream use" checkbox in `OutputFeaturesTab` | Calls `controller.updatePropertyValue({ name: 'output_features_to_drop' }, dropList)` | Checkbox is `disabled`; `toggleFeature` is a no-op |
| Select option in `MergingPanelBody` | Updates local state, triggers `enrichFlowFeatures` if changed, calls `controller.setSaveButtonDisable(false)` | Controls disabled; `setSaveButtonDisable(false)` is never called |
| Click Save in Elyra `CommonProperties` flyout | Triggers `CommonPropertiesWrapper.handleApplyPropertyChanges` → `canvasController.setNodeParameters` + `setIsDirty(true)` | Save button disabled (`setSaveButtonDisable(true)`); `handleApplyPropertyChanges` returns early |
| Switch `Tabs`, expand `AccordionItem`, open `CriteriaFullViewTearsheet`, open `Merging` preview tearsheet, expand `InputFeaturesTab`/`OutputFeaturesTab` tearsheet | Updates local React UI state (`selectedTab`, `isExpanded`, `isFullViewOpen`, `isTearsheetOpen`) | Identical — local inspection state works normally without touching `controller` |

### 4. Save Button Permission Explanation, Close Label & Elyra Fallback

- Elyra's `<CommonProperties>` owns and renders the flyout footer primary (`Save`) and secondary (`Cancel`) buttons internally. Its `CommonPropertiesController` only exposes `setSaveButtonDisable(boolean)` (not a Save button tooltip prop), while `propertiesConfig.buttonLabels` (`{ primary: string; secondary: string }`) allows customizing the footer button labels.
- To ensure users always see why Save and editing are unavailable and see accurate button terminology when `isReadOnly` is true:
  1. `CommonPropertiesPanel` renders a compact low-contrast `InlineNotification` (`kind="info"`, `hideCloseButton`) at the top of the panel explaining the read-only reason (`readOnlyReason`, e.g., `"You need the editor role to do this"` for `viewer` or `"Only the owner or an administrator can change this"` for a non-owner `editor`, matching `usePermissionReason`).
  2. **No stacked notifications on informational-only panels (`DocQuality`, `Ededup`)**: Even for operators without configuration parameters, `CommonPropertiesPanel` still locks the node display name, `Output` tab "Downstream use" checkboxes, and the `Save` button, so the single top-level read-only `InlineNotification` remains stationary across all three tabs (avoiding tab-bar layout shifts and hardcoded operator allowlists). To prevent rendering two stacked `InlineNotification` banners on the Configuration tab, `DocQuality` and `Ededup` read `usePropertiesPanelReadOnly(controller)` and render their `"No configuration required"` explanation as plain informational text (using Carbon typography/theme tokens, consistent with `Branching`'s body copy) when `readOnly` is true, while preserving their existing `InlineNotification` in editable mode. (`Branching` already renders a summary table or plain text without an `InlineNotification`.)
  3. Mutating action buttons inside custom panels (e.g., `AnnotationFilter` Add/Update Criteria & delete row buttons, `VectorDB` Add and batch Remove triggers) are wrapped with `PermissionTooltip` (`reason={readOnly ? readOnlyReason : null}`) when disabled for permissions.
  4. `CommonPropertiesWrapper` keeps `setSaveButtonDisable(true)` in `controllerHandler` and `propertyListener` when `readOnly` is true, covering both custom panels and any Elyra parameter-def-driven fallback controls.
  5. When `readOnly` is true, `CommonPropertiesWrapper` includes `buttonLabels: { primary: intl.formatMessage(messages.saveButton), secondary: intl.formatMessage(messages.closeButton) }` (localized `"Save"` and `"Close"`; both keys are required by `@elyra/canvas`'s `CommonPropertiesConfig['buttonLabels']` type) in its memoized `propertiesConfig`, so the secondary footer button reads `"Close"` instead of `"Cancel"` when there are no unsaved changes to discard. When `readOnly` is false, `buttonLabels` is omitted to retain Elyra's default `"Save"` / `"Cancel"` labels.

### 5. VectorDB Feature Mapping Inspection vs. Mutation Trade-off

- In `VectorDBSummaryTable`, the search bar and mapped rows (`feature`, `column`) are visible on the main panel, while `similarityMetric`, `engine`, and `addSparseVector` are only displayed inside `VectorDBFeatureMappingTearsheet`.
- Decision: Keep `Add feature mappings` (in `VectorDBEmptyState` and inside the tearsheet) and batch `Remove` (in `VectorDBSummaryTable` and inside the tearsheet) disabled with `PermissionTooltip` when `readOnly` is true, while relabeling `Edit feature mappings` in `VectorDBSummaryTable` to `View feature mappings` so read-only users can open `VectorDBFeatureMappingTearsheet` for full inspection. Inside `VectorDBFeatureMappingTearsheet`, `readOnly` disables all editable controls (`ComboBox`, `TextInput`, `Dropdown`, `Checkbox`, column `TextInput`s, `Add`, batch `Remove`) and replaces the `Save`/`Cancel` footer with a Close-only action.
- This preserves full read-only visibility into `similarityMetric`, `engine`, `addSparseVector`, and resource selection while guaranteeing no mutation can be initiated from either the summary table or the tearsheet.

### 6. Styling & SCSS Tokens

- No new hard-coded `px` or hex colors are introduced. Any new layout styling (e.g., spacing for the read-only permission notice in `CommonPropertiesPanel.module.scss`) uses Carbon SCSS spacing and theme tokens (`$spacing-05`, `$spacing-03`, etc.).
- Carbon components (`FilterableMultiSelect`, `Dropdown`, `ComboBox`, `Toggle`, `NumberInput`, `TextInput`, `TextArea`, `Checkbox`, `RadioButton`, `Button`) automatically apply Carbon's disabled styling when passed `disabled={true}`.
- `TagInput` passes `filter={!disabled}` (plus disabled styling class if needed via Carbon tokens) so read-only tags have no interactive close button.

## Risks / Trade-offs

- **21 panels to audit thoroughly**: Missing even one Carbon widget (e.g. an inner `AccordionItem`'s `Toggle` or `FilterableMultiSelect`) leaves that control interactive in read-only mode.
  - *Mitigation*: Maintain an explicit checklist in `tasks.md` covering every custom panel and shared component, and add unit tests for representative panels plus a grep/audit check that every Carbon input inside `CustomPanels/` and `FeatureTabs/` receives `disabled`/`readOnly`.
- **Direct panel tests without `CommonPropertiesPanel`**: Existing or new tests might render `<SomePanelBody controller={mockController} />` without `PropertiesPanelProvider`.
  - *Mitigation*: `usePropertiesPanelReadOnly(controller?: ElyraController)` checks the React context first and falls back to `controller?.getAppData?.()?.readOnly === true` (and `readOnlyReason` from `appData`) when rendered without a provider. Both `CommonPropertiesPanel`-wrapped panels and standalone `<PanelBody controller={mockController} />` renders behave consistently.
- **Browser verification dependency**: Full E2E verification across `viewer` and non-owner `editor` roles requires a running backend + frontend auth setup (`DOCPIPE_AUTH_ENABLED=true`).
  - *Mitigation*: Pair comprehensive Vitest/RTL unit tests (covering all widget types and permission states) with manual browser verification checklist items in `tasks.md`.
