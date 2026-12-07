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

We introduce `PropertiesPanelContext` (`frontend/src/components/PropertiesPanel/PropertiesPanelContext.tsx`) exporting `PropertiesPanelProvider` and `usePropertiesPanelReadOnly(): { readOnly: boolean; readOnlyReason: string | null }`.

- `CommonPropertiesPanel` wraps its tabs/content in `<PropertiesPanelProvider readOnly={isReadOnly} readOnlyReason={resolvedReadOnlyReason}>` and removes `<fieldset disabled={isReadOnly}>`.
- Shared reusable components (`ProviderFieldsForm`, `JsonTextArea`, `ListInput`, `VaultInput`, `TagInput`, `OutputFeaturesTab`, `ConditionBuilderTearsheet`, `VectorDBSummaryTable`, `VectorDBFeatureMappingTearsheet`, `VectorDBFeatureMappingTable`, `AddFeatureMappingModal`) accept explicit `readOnly?: boolean` / `disabled?: boolean` props so they stay decoupled from `PropertiesPanelContext` and remain reusable outside `PropertiesPanel` (e.g., `LinkConditionTearsheet`, `CreateProjectTearsheet`, standalone unit tests).
- Custom panel bodies (`*PanelBody`) read `const { readOnly, readOnlyReason } = usePropertiesPanelReadOnly()` (and optionally accept `readOnly?: boolean` prop override for isolated unit tests), falling back to `controller.getAppData()?.readOnly === true` if mounted without a provider.
- **Alternative considered**: Passing `readOnly` solely through `OPERATOR_PANEL_MAP` props (`<ConfigureComponent controller={controller} readOnly={isReadOnly} />`). Reading via `usePropertiesPanelReadOnly()` with optional prop/appData fallback avoids breaking any existing direct panel mounts in tests that only pass `{ controller }`, while still letting shared form inputs take explicit props.

### 2. Component Hierarchy & Carbon Controls Affected

```text
Canvas.tsx (passes appData.readOnly, appData.readOnlyReason)
└── CommonPropertiesWrapper (readOnly prop: gates controllerHandler, propertyListener, applyPropertyChanges)
    └── CommonProperties (@elyra/canvas — owns rightFlyout + Save/Cancel buttons)
        └── CommonPropertiesPanelWrapper
            └── CommonPropertiesPanel
                ├── InlineNotification (permission notice banner when isReadOnly)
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
                        │       └── VectorDB
                        │           ├── Provider/Auth Dropdowns, TextInputs, Toggles, VaultInputs, TextArea → disabled={readOnly}
                        │           ├── VectorDBSummaryTable → search enabled; Edit/Remove gated or Tearsheet opened in readOnly mode
                        │           └── VectorDBFeatureMappingTearsheet (if opened) → readOnly (ComboBox, TextInput, Dropdown, Checkbox, Add/Remove, Save disabled)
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

### 4. Save Button Permission Explanation & Elyra Fallback

- Elyra's `<CommonProperties>` owns and renders the flyout footer `Save` and `Cancel` buttons internally and its `CommonPropertiesController` only exposes `setSaveButtonDisable(boolean)` (not a Save button tooltip prop).
- To ensure users always see why Save and editing are unavailable when `isReadOnly` is true:
  1. `CommonPropertiesPanel` renders a compact low-contrast `InlineNotification` (`kind="info"`, `hideCloseButton`) at the top of the panel explaining the read-only reason (`readOnlyReason`, e.g., `"You need the editor role to do this"` for `viewer` or `"Only the owner or an administrator can change this"` for a non-owner `editor`, matching `usePermissionReason`).
  2. Mutating action buttons inside custom panels (e.g., `AnnotationFilter` Add/Update Criteria & delete row buttons, `VectorDB` Add/Edit/Remove triggers) are wrapped with `PermissionTooltip` (`reason={readOnly ? readOnlyReason : null}`) when disabled for permissions.
  3. `CommonPropertiesWrapper` keeps `setSaveButtonDisable(true)` in `controllerHandler` and `propertyListener` when `readOnly` is true, covering both custom panels and any Elyra parameter-def-driven fallback controls.

### 5. VectorDB Feature Mapping Inspection vs. Mutation Trade-off

- In `VectorDBSummaryTable`, the search bar and mapped rows (`feature`, `column`) are already visible on the main panel. However, `similarityMetric`, `engine`, and `addSparseVector` live inside `VectorDBFeatureMappingTearsheet`.
- Decision: Gate mutating actions (`Add feature mappings` in empty state, batch `Remove` in `VectorDBSummaryTable`, `Add feature mappings` / `Remove` / column `TextInput` / `Save` inside `VectorDBFeatureMappingTearsheet`) while supporting `readOnly` inside `VectorDBFeatureMappingTearsheet` (converting its primary Save button into disabled or Close-only, and disabling `ComboBox`, `TextInput`, `Dropdown`, `Checkbox`). In `VectorDBSummaryTable` / `VectorDBEmptyState`, mutating `Add` and batch `Remove` buttons are disabled with `PermissionTooltip`; the `Edit feature mappings` button can either be disabled with `PermissionTooltip` (preventing mutation entry while summary table shows mappings) or relabeled as read-only inspection (`View feature mappings`) opening the tearsheet in read-only mode.Wait: disabling `Add` / `Remove` / `Edit` triggers with `PermissionTooltip` directly satisfies gating modal/tearsheet edit triggers, while passing `readOnly` into `VectorDBFeatureMappingTearsheet` guarantees defense-in-depth if opened. Let's specify the tearsheet's own controls (`ComboBox`, `Dropdown`, `TextInput`, `Checkbox`, `Save`) as disabled in `readOnly` mode AND gate the mutating triggers (`Add`, `Remove`, `Edit` or `Add/Update Criteria`) with `PermissionTooltip`.

### 6. Styling & SCSS Tokens

- No new hard-coded `px` or hex colors are introduced. Any new layout styling (e.g., spacing for the read-only permission notice in `CommonPropertiesPanel.module.scss`) uses Carbon SCSS spacing and theme tokens (`$spacing-05`, `$spacing-03`, etc.).
- Carbon components (`FilterableMultiSelect`, `Dropdown`, `ComboBox`, `Toggle`, `NumberInput`, `TextInput`, `TextArea`, `Checkbox`, `RadioButton`, `Button`) automatically apply Carbon's disabled styling when passed `disabled={true}`.
- `TagInput` passes `filter={!disabled}` (plus disabled styling class if needed via Carbon tokens) so read-only tags have no interactive close button.

## Risks / Trade-offs

- **21 panels to audit thoroughly**: Missing even one Carbon widget (e.g. an inner `AccordionItem`'s `Toggle` or `FilterableMultiSelect`) leaves that control interactive in read-only mode.
  - *Mitigation*: Maintain an explicit checklist in `tasks.md` covering every custom panel and shared component, and add unit tests for representative panels plus a grep/audit check that every Carbon input inside `CustomPanels/` and `FeatureTabs/` receives `disabled`/`readOnly`.
- **Direct panel tests without `CommonPropertiesPanel`**: Existing or new tests might render `<SomePanelBody controller={mockController} />` without `PropertiesPanelProvider`.
  - *Mitigation*: `usePropertiesPanelReadOnly()` falls back cleanly when `readOnly` is not provided by context, and `CommonPropertiesPanel` also inspects `appData.readOnly`. Wait: if `usePropertiesPanelReadOnly()` is only a React context hook, a panel rendered directly in a test with `appData: { readOnly: true }` wouldn't see the context unless `CommonPropertiesPanel` wraps it OR each panel resolves `readOnly` from context OR `appData.readOnly`. Even cleaner: `PropertiesPanelContext` default or a small helper `usePanelReadOnly(controller)` can check `context.readOnly || controller?.getAppData?.()?.readOnly === true`! That way BOTH `CommonPropertiesPanel` context AND standalone `<PanelBody controller={mockControllerWithReadOnlyAppData} />` work seamlessly!
- **Browser verification dependency**: Full E2E verification across `viewer` and non-owner `editor` roles requires a running backend + frontend auth setup (`DOCPIPE_AUTH_ENABLED=true`).
  - *Mitigation*: Pair comprehensive Vitest/RTL unit tests (covering all widget types and permission states) with manual browser verification checklist items in `tasks.md`.
