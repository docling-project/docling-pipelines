# Spec Delta

## MODIFIED Requirements

### Requirement: Editable display name
The panel SHALL allow an authorized user (`readOnly` is false) to rename the node's display label inline via an edit icon. When `readOnly` is true, the edit icon SHALL NOT be rendered and the display label SHALL be rendered as non-editable read-only text.

#### Scenario: Edit mode activates on icon click
- **WHEN** `readOnly` is false and the user clicks the edit icon next to the display name
- **THEN** the display name field becomes editable and receives focus

#### Scenario: Name saved on blur
- **WHEN** `readOnly` is false and the user finishes editing and clicks away
- **THEN** the edited display name is persisted to the canvas model

#### Scenario: Display name is non-editable in read-only mode
- **WHEN** the panel opens with `readOnly` set to true (for a `viewer` or non-owner `editor`)
- **THEN** the inline edit icon is not rendered and the display label cannot be edited

## ADDED Requirements

### Requirement: Explicit read-only propagation and hidden Save/Cancel footer
When `appData.readOnly` is true, `CommonPropertiesPanel` SHALL propagate read-only state via React context/props instead of `<fieldset disabled>` without rendering an in-panel `InlineNotification` banner, while `Canvas` SHALL hide editing toolbar items and show a centered `"Read-only"` capsule badge, and `CommonPropertiesWrapper` SHALL hide Elyra's `Cancel`/`Save` footer (`applyOnBlur = true`), render a Close-only bottom footer, and ignore `applyPropertyChanges`.

#### Scenario: Permission notice and hidden footer in read-only mode
- **WHEN** a `viewer` or non-owner `editor` opens an operator properties panel on `/flows/:flow_id/canvas`
- **THEN** the canvas hides editing toolbar items and displays a centered `"Read-only"` capsule badge with the permission reason tooltip, the properties panel shows a Close-only bottom footer (with no `Save` button and no in-panel `InlineNotification`), and no panel interaction or blur calls `canvasController.setNodeParameters` or marks the flow dirty

#### Scenario: Informational-only panels avoid stacked notifications in read-only mode
- **WHEN** a `viewer` or non-owner `editor` opens an operator panel that normally renders a "No configuration required" `InlineNotification` (`DocQuality` or `Ededup`)
- **THEN** only the single read-only permission `InlineNotification` is displayed in the panel and the operator's "No configuration required" explanation is rendered as plain informational text rather than a second `InlineNotification`

#### Scenario: Merging panel does not re-enable Save in read-only mode
- **WHEN** the `merge` operator panel is mounted or unmounted while `readOnly` is true
- **THEN** the panel does not call `controller.setSaveButtonDisable(false)`

#### Scenario: Fallback / Elyra-driven panel never persists changes in read-only mode
- **WHEN** `CommonPropertiesWrapper` is rendered with `readOnly` set to true for any operator (including an unregistered operator showing the placeholder or an Elyra parameter-def-driven control)
- **THEN** `propertiesConfig.applyOnBlur` is true (hiding Elyra's `Cancel` / `Save` footer), a Close-only bottom footer button is rendered, `controllerHandler` and `propertyListener` keep Save disabled, and `applyPropertyChanges` is a no-op

#### Scenario: Owner or admin editing behavior unchanged
- **WHEN** an `admin` or the flow's owner `editor` opens an operator properties panel (`readOnly` is false)
- **THEN** no read-only permission notice is displayed, the `Cancel` / `Save` footer is shown with default labels, no-configuration panels (`DocQuality`, `Ededup`) retain their existing "No configuration required" `InlineNotification`, and all editable controls and Save validation behave as before

### Requirement: Read-only label and value presentation across all custom panels
In read-only mode, configuration fields across all 22 custom operator panels and shared form components SHALL render as high-contrast, selectable label (with tooltip) and formatted value text instead of editable or greyed-out form inputs, and SHALL NOT mutate node parameters.

#### Scenario: Selection, toggle, text, and numeric fields render as readable values
- **WHEN** a user opens an operator panel containing `Dropdown`, `FilterableMultiSelect`, `ComboBox`, `Toggle`, `NumberInput`, `TextInput`, `TextArea`, or `RadioButton` fields in read-only mode
- **THEN** each field displays its tooltip label and its current human-readable value (localized option label, `On` / `Off` for booleans, comma-separated values for multi-selects, or `-` when empty) rather than an editable form widget, and no `controller.updatePropertyValue` calls occur

#### Scenario: TagInput renders non-dismissible read-only tags
- **WHEN** a panel containing `TagInput` (such as `Extract` or `StorageOutput`) is rendered in read-only mode
- **THEN** no text input is rendered, existing tags render without a dismissible close button (or `-` when empty), and tags cannot be added or removed

#### Scenario: JsonTextArea and ProviderFieldsForm render read-only values
- **WHEN** a panel containing `JsonTextArea` or `ProviderFieldsForm` (such as `ACL`, `Chunker`, `DocumentClassifier`, `IngestSource`, `PiiAndHap`, `StorageOutput`) is rendered in read-only mode
- **THEN** `JsonTextArea` renders a scrollable, selectable formatted JSON block (or `-` when empty), and every field in `ProviderFieldsForm` renders its formatted read-only value (`On`/`Off`, number or `No limit`, read-only list table, masked secret or `vault://` reference, plain text, or `-`)

### Requirement: Mutating panel actions hidden or gated in read-only mode
In read-only mode, mutating action buttons, row delete triggers, modal/tearsheet edit triggers, and modal/tearsheet Save actions inside custom panels SHALL be hidden or disabled so no mutation can be initiated.

#### Scenario: AnnotationFilter mutating actions are gated in read-only mode
- **WHEN** the `sql_filter` (`AnnotationFilter`) panel is opened in read-only mode with saved criteria
- **THEN** `Add/Update Criteria` and row delete actions cannot mutate criteria (hidden or disabled with a permission tooltip), and if `ConditionBuilderTearsheet` is opened in read-only mode its fields are read-only and `Save` is hidden or disabled

#### Scenario: VectorDB panel and feature mapping tearsheet are read-only
- **WHEN** the `vectordb` (`VectorDB`) panel is opened in read-only mode (for OpenSearch, Milvus, or Weaviate)
- **THEN** provider, connection, authentication, and advanced JSON fields render as read-only label + value displays (with secrets masked unless `vault://`), mutating `Add` and batch `Remove` actions are hidden or disabled with a permission tooltip, and `VectorDBFeatureMappingTearsheet` opens in read-only mode with read-only field values and a Close-only footer

### Requirement: Inspection and navigation controls remain usable in read-only mode
In read-only mode, purely informational, tab-switching, accordion-expanding, search/pagination, and read-only tearsheet inspection controls SHALL remain enabled and keyboard-accessible so users can inspect the full node configuration.

#### Scenario: Tabs and accordions remain interactive in read-only mode
- **WHEN** a `viewer` or non-owner `editor` opens a node properties panel containing `AccordionItem` sections (such as `VectorDB`, `Extract`, `Embeddings`, `Chunker`, `KeywordCount`, `StorageOutput`, `DocumentClassifier`, `IngestSource`, `PiiAndHap`)
- **THEN** the user can switch between Configuration, Input, and Output tabs (via click or Left/Right Arrow keys) and expand or collapse any accordion section

#### Scenario: CriteriaFullViewTearsheet opens in read-only mode
- **WHEN** a `viewer` opens the `AnnotationFilter` panel that has saved criteria and clicks the `Maximize` toolbar button
- **THEN** `CriteriaFullViewTearsheet` opens and the viewer can search, paginate, and close the tearsheet

#### Scenario: Merging preview tearsheet works in read-only mode
- **WHEN** a `viewer` opens the `Merging` panel and clicks `Preview merge`
- **THEN** the preview tearsheet opens and the viewer can switch between merge preview options (`Merge rows`, `Inner join`, `Full outer join`) using the preview dropdown

#### Scenario: VectorDB feature mapping tearsheet opens for read-only inspection
- **WHEN** a `viewer` or non-owner `editor` opens a configured `VectorDB` panel and clicks `View feature mappings`
- **THEN** `VectorDBFeatureMappingTearsheet` opens in read-only mode so the user can inspect the selected resource, similarity metric, engine, index type, sparse/BM25 setting, and mapped fields with a Close-only footer

#### Scenario: Input and Output feature tearsheets open in read-only mode
- **WHEN** a `viewer` clicks the expand (`Maximize`) button on the `Input` or `Output` tab
- **THEN** the corresponding feature details tearsheet opens with search and description columns accessible

### Requirement: Output features downstream-use gating in read-only mode
When `readOnly` is true, `OutputFeaturesTab` SHALL render downstream-use state as read-only (non-interactive) in both the panel table and expanded tearsheet, SHALL NOT mutate `output_features_to_drop`, and SHALL present a Close-only action in its tearsheet.

#### Scenario: Downstream-use cannot be modified in read-only mode
- **WHEN** a `viewer` or non-owner `editor` switches to the `Output` tab (or opens its expanded tearsheet)
- **THEN** downstream-use state is visible for inspection but cannot be toggled and does not modify `output_features_to_drop`
