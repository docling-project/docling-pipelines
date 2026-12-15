# Spec Delta

## MODIFIED Requirements

### Requirement: Editable display name
The panel SHALL allow an authorized user (`readOnly` is false) to rename the node's display label inline via an edit icon. When `readOnly` is true, the edit icon SHALL NOT be rendered and the display label input SHALL remain read-only.

#### Scenario: Edit mode activates on icon click
- **WHEN** `readOnly` is false and the user clicks the edit icon next to the display name
- **THEN** the display name field becomes editable and receives focus

#### Scenario: Name saved on blur
- **WHEN** `readOnly` is false and the user finishes editing and clicks away
- **THEN** the edited display name is persisted to the canvas model

#### Scenario: Display name edit hidden in read-only mode
- **WHEN** the panel opens with `readOnly` set to true (for a `viewer` or non-owner `editor`)
- **THEN** the inline edit icon is not rendered and the display label input remains read-only

## ADDED Requirements

### Requirement: Explicit read-only propagation and Save gating
When `appData.readOnly` is true, `CommonPropertiesPanel` SHALL propagate read-only state via explicit React context/props instead of `<fieldset disabled>`, display a single panel-level permission notice (without stacking a second informational `InlineNotification` on no-configuration panels), and keep Save disabled while `CommonPropertiesWrapper` relabels the secondary footer button to `Close` via `propertiesConfig.buttonLabels` and ignores `applyPropertyChanges`.

#### Scenario: Permission notice, disabled Save, and Close button in read-only mode
- **WHEN** a `viewer` or non-owner `editor` opens an operator properties panel on `/flows/:flow_id/canvas`
- **THEN** the panel displays a permission explanation notice, the Save button remains disabled, the secondary footer button is labeled `Close` instead of `Cancel`, and no panel interaction calls `canvasController.setNodeParameters` or marks the flow dirty

#### Scenario: Informational-only panels avoid stacked notifications in read-only mode
- **WHEN** a `viewer` or non-owner `editor` opens an operator panel that normally renders a "No configuration required" `InlineNotification` (`DocQuality` or `Ededup`)
- **THEN** only the single read-only permission `InlineNotification` is displayed in the panel and the operator's "No configuration required" explanation is rendered as plain informational text rather than a second `InlineNotification`

#### Scenario: Merging panel does not re-enable Save in read-only mode
- **WHEN** the `merge` operator panel is mounted or unmounted while `readOnly` is true
- **THEN** the panel does not call `controller.setSaveButtonDisable(false)` and the Save button stays disabled

#### Scenario: Fallback / Elyra-driven panel Save remains disabled
- **WHEN** `CommonPropertiesWrapper` is rendered with `readOnly` set to true for any operator (including an unregistered operator showing the placeholder or an Elyra parameter-def-driven control)
- **THEN** `controllerHandler` and `propertyListener` keep the Save button disabled, the secondary footer button is labeled `Close`, and `applyPropertyChanges` is a no-op

#### Scenario: Owner or admin editing behavior unchanged
- **WHEN** an `admin` or the flow's owner `editor` opens an operator properties panel (`readOnly` is false)
- **THEN** no read-only permission notice is displayed, the secondary footer button retains the default `Cancel` label, no-configuration panels (`DocQuality`, `Ededup`) retain their existing "No configuration required" `InlineNotification`, and all editable controls and Save validation behave as before

### Requirement: Editable Carbon and composite controls disabled in read-only mode
In read-only mode, all editable Carbon widgets and shared composite inputs across every custom operator panel SHALL receive explicit `disabled` or `readOnly` props so they render disabled styling and cannot mutate node parameters.

#### Scenario: Carbon selection and toggle widgets are non-interactive in read-only mode
- **WHEN** a user opens panels containing `FilterableMultiSelect`, `Dropdown`, `ComboBox`, `Toggle`, `NumberInput`, or `RadioButton` (such as `DocumentClassifier`, `PiiAndHap`, `IngestSource`, `Readability`, `Embeddings`, `Merging`, `VectorDB`) in read-only mode
- **THEN** each control is rendered with disabled state/styling and user interactions do not alter values or call `controller.updatePropertyValue`

#### Scenario: TagInput chips and input are locked in read-only mode
- **WHEN** a panel containing `TagInput` (such as `Extract` or `StorageOutput`) is rendered in read-only mode with existing tags
- **THEN** the text input is disabled, typing or blurring cannot add tags, and existing tag chips render without a dismissible close button

#### Scenario: JsonTextArea and ProviderFieldsForm inputs are locked in read-only mode
- **WHEN** a panel containing `JsonTextArea` or `ProviderFieldsForm` (such as `ACL`, `Chunker`, `DocumentClassifier`, `IngestSource`, `PiiAndHap`, `StorageOutput`) is rendered in read-only mode
- **THEN** the `JsonTextArea` and every field inside `ProviderFieldsForm` (`TextInput`, `NumberInput`, `NullableNumberInput` toggle and number input, `Toggle`, `VaultInput`, `ListInput`, `JsonTextArea`) are disabled/read-only and ignore change events

### Requirement: Mutating panel actions gated with permission tooltip
In read-only mode, mutating action buttons, row delete triggers, modal/tearsheet edit triggers, and modal/tearsheet Save actions inside custom panels SHALL be disabled or hidden with an explanatory permission tooltip.

#### Scenario: AnnotationFilter mutating actions are disabled with permission tooltip
- **WHEN** the `sql_filter` (`AnnotationFilter`) panel is opened in read-only mode with saved criteria
- **THEN** the `Add/Update Criteria` button and each row's delete button are disabled with a permission tooltip, and if `ConditionBuilderTearsheet` is opened in read-only mode its inputs and `Save` action are disabled

#### Scenario: VectorDB tearsheet and summary table mutators are gated in read-only mode
- **WHEN** the `vectordb` (`VectorDB`) panel is opened in read-only mode
- **THEN** all provider, connection, authentication, and advanced JSON inputs are disabled, mutating `Add` and batch `Remove` controls are disabled with a permission tooltip, and `VectorDBFeatureMappingTearsheet` opens in read-only mode with its `ComboBox`, `TextInput`, `Dropdown`, `Checkbox`, `Add`/`Remove` actions disabled and a Close-only footer

### Requirement: Inspection and navigation controls remain usable in read-only mode
In read-only mode, purely informational, tab-switching, accordion-expanding, search/pagination, and read-only tearsheet inspection controls SHALL remain enabled and keyboard-accessible so users can inspect the full node configuration.

#### Scenario: Tabs and accordions remain interactive in read-only mode
- **WHEN** a `viewer` opens a node properties panel containing `AccordionItem` sections (such as `VectorDB`, `Extract`, `Embeddings`, `Chunker`, `StorageOutput`, `DocumentClassifier`, `IngestSource`, `PiiAndHap`)
- **THEN** the user can switch between Configuration, Input, and Output tabs (via click or Left/Right Arrow keys) and expand or collapse any accordion section

#### Scenario: CriteriaFullViewTearsheet opens in read-only mode
- **WHEN** a `viewer` opens the `AnnotationFilter` panel that has saved criteria and clicks the `Maximize` toolbar button
- **THEN** `CriteriaFullViewTearsheet` opens and the viewer can search, paginate, and close the tearsheet

#### Scenario: Merging preview tearsheet works in read-only mode
- **WHEN** a `viewer` opens the `Merging` panel and clicks `Preview merge`
- **THEN** the preview tearsheet opens and the viewer can switch between merge preview options (`Merge rows`, `Inner join`, `Full outer join`) using the preview dropdown

#### Scenario: VectorDB feature mapping tearsheet opens for read-only inspection
- **WHEN** a `viewer` or non-owner `editor` opens a configured `VectorDB` panel and clicks `View feature mappings`
- **THEN** `VectorDBFeatureMappingTearsheet` opens in read-only mode so the user can inspect the selected resource, similarity metric, engine, sparse vector setting, and mapped fields with a Close-only footer

#### Scenario: Input and Output feature tearsheets open in read-only mode
- **WHEN** a `viewer` clicks the expand (`Maximize`) button on the `Input` or `Output` tab
- **THEN** the corresponding feature details tearsheet opens with search and description columns accessible

### Requirement: Output features downstream-use gating in read-only mode
When `readOnly` is true, `OutputFeaturesTab` SHALL disable all "Downstream use" checkboxes in both the panel table and expanded tearsheet, SHALL NOT mutate `output_features_to_drop`, and SHALL present a non-mutating close action in its tearsheet.

#### Scenario: Downstream-use checkboxes are disabled in read-only mode
- **WHEN** a `viewer` or non-owner `editor` switches to the `Output` tab (or opens its expanded tearsheet)
- **THEN** every "Downstream use" checkbox is disabled and clicking it does not modify `output_features_to_drop`
