# frontend/properties-panel Specification

## Purpose
The properties-panel capability is the operator configuration flyout that opens when a node is selected on the canvas. It renders the operator's icon, type label, an editable display name, a description, and three tabs: Configuration (operator-specific fields), Input (upstream features flowing into the node), and Output (the union of the node's own output features and the passthrough input features, representing everything a downstream node would receive). For the `merge` operator the Output tab shows only the node's own output features, because the backend already writes the full union into `output_features` directly. It is the primary surface through which users configure individual pipeline operators before saving or running a flow.

## Requirements

### Requirement: Three-tab structure
The panel SHALL always render three tabs — Configuration, Input, and Output — for every selected node.

#### Scenario: Configuration tab is default
- **WHEN** the user opens the panel by selecting a node
- **THEN** the Configuration tab is active and the operator-specific form is visible

#### Scenario: Input tab shows upstream features
- **WHEN** the user selects the Input tab
- **THEN** the features flowing into the selected node from upstream operators are displayed

#### Scenario: Output tab shows downstream features
- **WHEN** the user selects the Output tab
- **THEN** the combined set of features the node will emit to downstream operators is displayed

### Requirement: Editable display name
The panel SHALL allow the user to rename the node's display label inline via an edit icon.

#### Scenario: Edit mode activates on icon click
- **WHEN** the user clicks the edit icon next to the display name
- **THEN** the display name field becomes editable and receives focus

#### Scenario: Name saved on blur
- **WHEN** the user finishes editing and clicks away
- **THEN** the edited display name is persisted to the canvas model

### Requirement: Save button disabled when required params are missing
The Save button — owned by Elyra's `CommonProperties` flyout, not rendered by this panel — SHALL be disabled whenever any required operator parameter has no value. The panel controls this by calling `controller.setSaveButtonDisable(true/false)` after evaluating the current property values against the operator's required attribute metadata.

#### Scenario: Save disabled on missing required field
- **WHEN** a required configuration field is empty
- **THEN** the Save button is disabled

#### Scenario: Save enabled when all required fields have values
- **WHEN** all required configuration fields are filled
- **THEN** the Save button is enabled

### Requirement: Operator-specific configuration panel
The Configuration tab SHALL render the operator-specific form registered for the selected operator type. When no panel is registered for an operator, a placeholder message SHALL be shown.

#### Scenario: Known operator shows its form
- **WHEN** the selected node is a known operator (e.g. ingest_source, chunker)
- **THEN** the operator's custom configuration form is rendered in the Configuration tab

#### Scenario: Unknown operator shows placeholder
- **WHEN** the selected node has no registered configuration panel
- **THEN** a placeholder message is shown in the Configuration tab

### Requirement: General operator configuration lifecycle
The properties panel SHALL execute a unified 5-step lifecycle for all operator nodes: reading metadata from controller `appData`, loading persisted property values via `controller.getPropertyValue()`, rendering metadata-driven fields, evaluating required fields to toggle save readiness via `controller.setSaveButtonDisable()`, and writing modifications back via `controller.updatePropertyValue()`.

#### Scenario: Form loaded with initial node data
- **WHEN** an operator node is selected on the canvas
- **THEN** the panel retrieves its existing configuration from the canvas controller and populates the active inputs

#### Scenario: Value changes update canvas controller property
- **WHEN** the user updates a form field
- **THEN** the change is validated against operator schema and written to the canvas controller property cache

### Requirement: VectorDB feature mapping and backend configuration
The VectorDB custom panel SHALL support database backend selection (OpenSearch / Milvus), index/collection naming, Milvus Lite binary vector restriction warnings, similarity metric selection including binary metrics (`HAMMING`, `JACCARD`) for Milvus, and a feature mapping tearsheet that manages embeddings-to-field bindings and calls the feature enrichment endpoint.

#### Scenario: Backend selection displays relevant configuration fields
- **WHEN** the user selects "OpenSearch" or "Milvus" as the vector database provider
- **THEN** provider-specific connection and index settings are displayed

#### Scenario: Feature mapping tearsheet manages embedding field bindings
- **WHEN** the user opens the feature mapping tearsheet
- **THEN** upstream embedding features and document metadata can be mapped to vector database payload fields

#### Scenario: Binary similarity metric selection for binary embeddings
- **WHEN** the user configures a Milvus vector database with an upstream `vector_binary` feature
- **THEN** binary similarity metrics (`HAMMING`, `JACCARD`) are available in the similarity metric selection dropdown with localized descriptive labels

#### Scenario: Milvus Lite binary vector restriction warning
- **WHEN** the user selects `auth_type: "lite"` in Milvus provider configuration and an upstream node provides `vector_binary` features
- **THEN** an inline warning notification is displayed in the properties panel explaining that Milvus Lite does not support binary vectors

#### Scenario: OpenSearch binary vector restriction warning
- **WHEN** the user selects OpenSearch provider configuration and an upstream node provides `vector_binary` features
- **THEN** an inline warning notification is displayed in the properties panel explaining that OpenSearch does not support binary vectors

### Requirement: AnnotationFilter SQL condition builder
The AnnotationFilter custom panel SHALL render an interactive SQL-like condition builder supporting dual storage formats (`criteria_list` for UI state and `criteria_json` for engine execution) with tearsheets for condition creation and full query inspection.

#### Scenario: Condition builder creates structured filter rules
- **WHEN** the user adds filter criteria (column, operator, comparison value)
- **THEN** the panel renders the rule in the condition builder and serializes it to both list and JSON formats

#### Scenario: Criteria full view tearsheet displays complete filter logic
- **WHEN** the user clicks to view the full criteria
- **THEN** the criteria full view tearsheet opens, rendering the complete composed query expression

### Requirement: Merging operator live feature enrichment and preview
The Merging operator panel SHALL trigger live `enrichFlowFeatures()` API requests on strategy or input changes and provide an interactive preview tearsheet with Venn diagrams illustrating incoming stream feature resolution.

#### Scenario: Strategy change triggers live feature enrichment
- **WHEN** the user alters the merge strategy or input stream mapping
- **THEN** the panel calls the enrichment API to compute the merged output feature schema

#### Scenario: Preview tearsheet displays Venn diagram representation
- **WHEN** the user opens the merge preview tearsheet
- **THEN** an interactive SVG Venn diagram displays the feature union and collision resolution across incoming streams

### Requirement: StorageOutput multi-provider backend configuration
The StorageOutput panel SHALL dynamically render connection and credential fields tailored to the selected storage provider (Filesystem, S3, Box, SharePoint, Google Drive), enforcing required credentials before enabling panel save.

#### Scenario: Provider change renders appropriate backend fields
- **WHEN** the user switches between storage providers (e.g. Filesystem to S3)
- **THEN** the panel updates the configuration form with the provider's specific connection and bucket parameters

#### Scenario: Credentials are edited only in provider fields
- **WHEN** the user configures a storage provider
- **THEN** the panel renders no separate Credentials field and the provider's credential inputs write to `destination_config.provider_config`

#### Scenario: Legacy credentials migrate into provider fields on open
- **WHEN** the panel opens a node whose `destination_config.credentials` is a non-empty object
- **THEN** each non-blank value is copied into `provider_config`, replacing the same key there
- **AND** a Box `credentials_json_path` is written as `credentials_path`
- **AND** the `credentials` key is removed from the node parameters once the user saves

#### Scenario: Cancelling keeps the stored credentials
- **WHEN** the user closes the panel without saving after the migration ran
- **THEN** the saved node parameters, including `credentials`, are unchanged

#### Scenario: Whole-object credentials reference shows a warning
- **WHEN** the panel opens a node whose `destination_config.credentials` is a non-empty string, such as a whole-object `vault://` reference
- **THEN** the panel shows a warning that whole-object credentials references are no longer supported and asks for one `vault://` reference per provider field
- **AND** the string is removed from the node parameters once the user saves, because a resolved secret cannot be read or split in the UI
- **AND** closing the panel without saving keeps the stored value, so the warning shows again on the next open

### Requirement: Embeddings dynamic model resolution
The Embeddings custom panel SHALL fetch available models dynamically from the provider API endpoint when a provider (Ollama, WatsonX) is selected, populating the model dropdown with available options.

#### Scenario: Dynamic model list loaded on provider change
- **WHEN** the user selects an embedding provider
- **THEN** the panel queries the provider models endpoint and updates the model selection dropdown

### Requirement: Chunker Docling Serve hybrid mode coupling
The Chunker panel SHALL enforce hybrid chunking strategy when Docling Serve is selected as the upstream parser, disabling conflicting strategy choices.

#### Scenario: Docling Serve locks chunking strategy to hybrid
- **WHEN** the upstream pipeline uses Docling Serve parser
- **THEN** the chunker strategy selection is locked to hybrid mode with an informational helper message

### Requirement: Branching read-only configuration state
The Branching panel SHALL render as an informational read-only view in the properties flyout, explaining that branch conditions are configured directly on output canvas links rather than within the node properties panel.

#### Scenario: Branching panel shows link condition configuration instructions
- **WHEN** a branching node is selected
- **THEN** the panel displays read-only instructions directing the user to configure condition expressions on outgoing connection links

### Requirement: Properties panel accessibility and keyboard tab navigation
The properties panel SHALL support full keyboard navigation across the three tabs (Configuration, Input, Output) via Left/Right Arrow keys, ensure all input controls have associated accessible labels, and trap focus within modal tearsheets when open.

#### Scenario: Arrow keys switch active tab
- **WHEN** focus is on a properties tab header and the user presses the Right Arrow key
- **THEN** focus and active selection move to the adjacent tab header

#### Scenario: Form controls contain accessible labels
- **WHEN** operator fields are rendered
- **THEN** every input, select, and toggle element possesses an accessible name linked via `htmlFor` or `aria-label`

### Requirement: Embeddings quantization configuration
The Embeddings custom panel SHALL expose a `Quantization` configuration option in its Advanced section allowing users to choose between standard float embeddings (`None`) and 1-bit packed binary embeddings (`Binary`), persisting the choice as `quantization` on the node.

#### Scenario: Default quantization is None
- **WHEN** an Embeddings operator node is opened without a persisted `quantization` attribute
- **THEN** the Quantization dropdown defaults to `None` and outputs standard dense float embeddings

#### Scenario: Selecting binary quantization
- **WHEN** the user selects `Binary (1-bit packed)` in the Quantization dropdown
- **THEN** `quantization="binary"` is saved to the node configuration and the downstream `embeddings` feature is typed as `vector_binary`

### Requirement: Milvus GPU mode similarity metric filtering
The VectorDB feature mapping tearsheet SHALL restrict the Milvus similarity metric options to `L2` and `IP` when the index family selected in the form is GPU. Before an index type is selected in the form, GPU mode SHALL be taken from the provider configuration: `vector_mode` is `gpu`, or `vector_mode` is unset and `index_type` starts with `GPU_`.

#### Scenario: GPU vector mode limits dense metric options
- **WHEN** the Milvus provider configuration has `vector_mode: "gpu"` and the mapped features are dense vectors
- **THEN** the similarity metric dropdown offers only `L2` and `IP`, and neither `COSINE` nor `BM25` is offered

#### Scenario: GPU index type implies GPU mode
- **WHEN** the Milvus provider configuration has no `vector_mode` and `index_type` is `GPU_CAGRA`
- **THEN** the similarity metric dropdown offers only `L2` and `IP`

#### Scenario: GPU index selected in the form
- **WHEN** the user selects a `GPU_*` index type in the tearsheet for a new collection
- **THEN** the similarity metric dropdown offers only `L2` and `IP` immediately, regardless of the saved provider configuration

#### Scenario: Selected metric no longer valid after GPU filtering
- **WHEN** a new collection is being created, GPU mode is active, and the current metric is `COSINE`
- **THEN** the metric is reset to the first offered option

#### Scenario: Non-GPU configuration is unchanged
- **WHEN** the Milvus provider configuration has no GPU `vector_mode` or `index_type`
- **THEN** the similarity metric options are the same as before this change, except that `BM25` is no longer offered for the dense field

#### Scenario: Binary-only features keep binary metrics
- **WHEN** GPU mode is active and only `vector_binary` features are mapped
- **THEN** the dropdown offers `HAMMING` and `JACCARD` as it does for any Milvus binary collection

#### Scenario: Mixed dense, binary and sparse features in GPU mode
- **WHEN** GPU mode is active and dense, `vector_binary` and sparse vector features are all mapped
- **THEN** the dropdown offers only `L2` and `IP`, because the metric configures the dense field

### Requirement: Vector index type selection in the feature mapping tearsheet
The VectorDB feature mapping tearsheet SHALL provide a control to select the Milvus `index_type` or the OpenSearch `algorithm`. Its options, label and default SHALL come from operator metadata, with static values used only as a fallback when metadata is unavailable.

#### Scenario: Select an index type for a new Milvus collection
- **WHEN** the user creates a new Milvus collection in the tearsheet
- **THEN** an index type dropdown is shown, preselected with the metadata default, and the chosen value is saved to `provider_config.index_type` without using Advanced JSON

#### Scenario: Select an algorithm for a new OpenSearch index
- **WHEN** the user creates a new OpenSearch index in the tearsheet
- **THEN** an algorithm dropdown is shown and the chosen value is saved to `provider_config.algorithm`

#### Scenario: Existing resource shows its stored index type read-only
- **WHEN** the user selects an existing collection or index whose `stored_resource_metadata.index_type` is not `null`
- **THEN** the stored value is shown in a read-only field and cannot be edited

#### Scenario: Existing resource with unknown index type
- **WHEN** the user selects an existing resource whose `stored_resource_metadata.index_type` is `null`
- **THEN** the index type is not editable and the saved `index_type` / `algorithm` value is left unchanged

#### Scenario: Metadata unavailable
- **WHEN** operator metadata carries no `valid_values` or `applicability` for the index key
- **THEN** the control uses the fallback values and the form remains usable

### Requirement: Context-aware index type options
The tearsheet SHALL offer only the index types that are valid for the current context, derived from the `applicability` metadata, and SHALL NOT offer sparse index types.

#### Scenario: Milvus Lite
- **WHEN** the Milvus `auth_type` is `lite`
- **THEN** the dropdown offers `FLAT` only and preselects it

#### Scenario: Binary-only features
- **WHEN** every mapped vector feature is of type `vector_binary` and `auth_type` is not `lite`
- **THEN** the dropdown offers `BIN_FLAT` and `BIN_IVF_FLAT` only

#### Scenario: Dense features with or without sparse
- **WHEN** a dense `vector` feature is mapped, with the sparse vector option on or off, and `auth_type` is not `lite`
- **THEN** the dropdown offers the CPU dense and GPU index types, and never `SPARSE_INVERTED_INDEX` or `SPARSE_WAND`

#### Scenario: OpenSearch algorithm follows the engine
- **WHEN** the user selects an OpenSearch engine
- **THEN** the algorithm dropdown offers only the algorithms the `applicability` map allows for that engine

#### Scenario: Engine change invalidates the algorithm
- **WHEN** the user changes the engine to one that does not allow the selected algorithm
- **THEN** the algorithm is reset to the first allowed option

#### Scenario: Explicit vector mode limits the options
- **WHEN** the saved `provider_config` sets `vector_mode` to `dense`, `gpu` or `binary`
- **THEN** the dropdown offers only the index types of that mode (`dense`: CPU dense; `gpu`: GPU; `binary`: `BIN_*`), unless that would leave no option for the mapped features, in which case the `vector_mode` filter is not applied

#### Scenario: Selection invalidated by context change
- **WHEN** a context change such as a new `auth_type` or mapped feature set makes the selected index type unavailable
- **THEN** the selection is reset to the first offered option for a new resource

### Requirement: Metric options follow the selected index family
The tearsheet SHALL derive the Milvus similarity metric options from the index family selected in the form, not from the saved provider configuration, and SHALL NOT offer `BM25` for the dense vector field.

#### Scenario: CPU dense index
- **WHEN** a CPU dense index type is selected
- **THEN** the metric dropdown offers `L2`, `IP` and `COSINE`

#### Scenario: GPU index
- **WHEN** a GPU index type is selected
- **THEN** the metric dropdown offers `L2` and `IP`

#### Scenario: Binary index
- **WHEN** a `BIN_*` index type is selected
- **THEN** the metric dropdown offers `HAMMING` and `JACCARD`

#### Scenario: Metric updates before saving
- **WHEN** the user changes the index type to a family that does not allow the current metric
- **THEN** the metric options update immediately, before the tearsheet is saved, and the metric is reset to the first valid option

#### Scenario: Sparse vector enabled with a dense feature
- **WHEN** the sparse vector option is on and the mapped features include a dense vector
- **THEN** the metric dropdown does not include `BM25`

#### Scenario: Sparse vector enabled with binary features only
- **WHEN** the sparse vector option is on and every mapped vector feature is `vector_binary`
- **THEN** the metric dropdown offers `HAMMING`, `JACCARD` and `BM25`, because no dense field is indexed with the configured metric

### Requirement: Index type is managed by the tearsheet
`index_type` and `algorithm` SHALL be managed by the tearsheet and SHALL NOT be shown in the Advanced JSON field. A value already present in a saved flow SHALL pre-populate the control with no data loss.

#### Scenario: Saved value pre-populates the control
- **WHEN** a flow saved with `index_type: "IVF_FLAT"` in Advanced JSON is opened and the tearsheet is shown
- **THEN** the dropdown shows `IVF_FLAT` and saving without changes keeps that value

#### Scenario: Saved value not in the offered options
- **WHEN** the saved `index_type` is not among the offered options for the current context
- **THEN** the control shows the value as invalid with an inline message, the value is not silently dropped, and the user must pick a valid option before saving

#### Scenario: Saved value the backend rejects on an existing resource
- **WHEN** an existing resource is selected and the saved `index_type` is a value the backend no longer accepts at all (for example a legacy `SPARSE_INVERTED_INDEX`)
- **THEN** the tearsheet shows a notice that the value is unsupported and will be removed on save, and saving removes that key from `provider_config` while keeping every other key

#### Scenario: Valid saved value on an existing resource is kept
- **WHEN** an existing resource is selected and the saved `index_type` is a value the backend accepts
- **THEN** no removal notice is shown and saving leaves the saved `index_type` unchanged

#### Scenario: Unrelated Advanced JSON keys preserved
- **WHEN** the tearsheet saves an index type selection
- **THEN** all other `provider_config` keys, including `index_parameters`, are preserved unless cleared by the index parameters requirement

#### Scenario: Existing flows run unchanged
- **WHEN** an existing flow that never touched the index control is loaded, saved and run
- **THEN** its saved configuration and behavior are unchanged

### Requirement: Index parameters on index type change
When the user changes the selected index type, the tearsheet SHALL clear `index_parameters` or warn that existing parameters may not apply. Editing the parameters SHALL remain in Advanced JSON.

#### Scenario: Index type changed with parameters present
- **WHEN** `index_parameters` is non-empty and the user selects a different index type
- **THEN** `index_parameters` is cleared on save, and an inline notice tells the user the parameters were reset

#### Scenario: No parameters present
- **WHEN** `index_parameters` is empty and the user changes the index type
- **THEN** no notice is shown

### Requirement: Mixed dense and binary collection note
When dense and binary vector features are mapped for a Milvus collection, the tearsheet SHALL show a note that the selected index applies to the fields it fits and the other fields use default indexes.

#### Scenario: Mixed features mapped
- **WHEN** both a `vector` and a `vector_binary` feature are mapped
- **THEN** an inline note states that the other vector field falls back to `HNSW` with `L2`, or to `BIN_FLAT` with `HAMMING`

#### Scenario: Single kind of vector feature
- **WHEN** only dense or only binary features are mapped
- **THEN** the note is not shown

### Requirement: Index type control accessibility and localization
The index type and algorithm controls SHALL be operable by keyboard, have accessible labels, and take every user-visible string from localizable message definitions.

#### Scenario: Keyboard operation
- **WHEN** the user navigates the tearsheet with the keyboard
- **THEN** the index type control can be focused, opened, navigated and selected without a pointer, and focus order matches visual order

#### Scenario: Accessible label and invalid state
- **WHEN** the control is rendered, including in the invalid or read-only state
- **THEN** it has an associated label and the invalid message is programmatically associated with the control

#### Scenario: Localized strings
- **WHEN** the tearsheet is rendered in any supported locale
- **THEN** the control label, option labels, notices and error messages come from the message catalogue

### Requirement: Milvus authentication type default persistence
The VectorDB custom panel SHALL persist the Milvus `auth_type` shown in the Auth Type dropdown (the saved value, or `standalone` when none is saved) into `provider_config` whenever the user edits a Milvus Host, Port, Database, Secure or credential field, or saves the feature mappings. The panel SHALL NOT write `provider_config` on mount, and SHALL NOT change an explicitly saved `auth_type`.

#### Scenario: Default standalone is displayed without a write
- **WHEN** a Milvus node with no saved `auth_type` is opened
- **THEN** the Auth Type dropdown shows `standalone` and no property value is written

#### Scenario: Connection field edit persists the default
- **WHEN** the user edits Host, Port, Database or Secure on a Milvus node with no saved `auth_type`
- **THEN** the written `provider_config` contains the edited value and `auth_type: "standalone"`

#### Scenario: Feature mapping save persists the default
- **WHEN** the user saves the feature mappings on a Milvus node with no saved `auth_type`
- **THEN** the written `provider_config` contains `auth_type: "standalone"` together with the collection name and similarity metric

#### Scenario: Existing authentication type is preserved
- **WHEN** a Milvus node has a saved `auth_type` of `grpc`, `uri`, `token` or `lite` and the user edits a connection field or saves the feature mappings
- **THEN** the written `provider_config` keeps the saved `auth_type`

#### Scenario: OpenSearch configuration is unchanged
- **WHEN** the user edits an OpenSearch field or saves OpenSearch feature mappings
- **THEN** no `auth_type` key is added to `provider_config`
