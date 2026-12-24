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
The VectorDB custom panel SHALL support database backend selection (OpenSearch, Milvus, Weaviate, SingleStore) from operator metadata, provider-specific connection and authentication settings, metric selection, and a feature-mapping tearsheet for embeddings-to-field bindings. For SingleStore, the panel SHALL provide connection controls, distance metric selection, and full-text search settings. Invalid connection or credential configurations SHALL block opening the feature-mapping tearsheet.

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

#### Scenario: Clear connection choices
- **WHEN** the Weaviate connection selector is displayed
- **THEN** its choices are Custom endpoint and Weaviate Cloud, with visible accessible help explaining that the former uses a host and HTTP/gRPC ports for a local or remote instance and the latter uses the cluster URL from the Weaviate Cloud console
- **AND** these choices write the API values `custom` and `cloud`, respectively
- **AND WHEN** an unsupported connection value is configured
- **THEN** the selector shows an inline error and opening feature mappings is blocked until a supported value is selected
- **AND** a saved `on-prem` configuration is not migrated automatically; selecting Custom endpoint writes `custom` while retaining the existing HTTP and gRPC settings

#### Scenario: Weaviate offered when the backend lists it
- **WHEN** operator metadata lists `weaviate` among the `provider_config` providers
- **THEN** the provider dropdown offers "Weaviate" together with the other listed providers, and selecting it displays Weaviate connection, authentication, and collection settings rather than the OpenSearch settings

#### Scenario: Provider list fallback unchanged
- **WHEN** operator metadata does not include any provider information
- **THEN** the provider dropdown offers only OpenSearch and Milvus

#### Scenario: Custom versus cloud connection
- **WHEN** the user selects "Custom endpoint"
- **THEN** host, HTTP port, HTTP TLS, gRPC host, gRPC port, and gRPC TLS controls are displayed and the cluster URL control is not
- **AND WHEN** the user selects the "cloud" connection type
- **THEN** only the cluster URL control is displayed, and the saved `provider_config` no longer contains custom endpoint keys

#### Scenario: gRPC settings inherit from HTTP
- **WHEN** the user leaves the gRPC host empty and the gRPC TLS control on "Same as HTTP"
- **THEN** the saved `provider_config` contains neither `grpc_host` nor `grpc_secure`, so the backend inherits the HTTP values
- **AND WHEN** the user enters a gRPC host or chooses an explicit gRPC TLS setting
- **THEN** the saved `provider_config` contains exactly that value

#### Scenario: Authentication method changes credential fields
- **WHEN** the user selects the Weaviate authentication method "API key" or "Bearer token"
- **THEN** only the credential inputs of that method are displayed, each offering the same Vault toggle as the OpenSearch credential inputs; the API key and bearer token are masked by default
- **AND WHEN** the user switches to another method
- **THEN** the previous method's credentials are removed from the saved `provider_config` in the same update that writes the new `auth_type`

#### Scenario: Username/password is not offered in the UI
- **WHEN** a Weaviate node's authentication selector is opened
- **THEN** only None, API key, and Bearer token are offered, and no username/password inputs are rendered
- **AND WHEN** the configuration already uses the backend's `client_password` method
- **THEN** the selector requests a supported UI method without automatically rewriting the stored configuration; selecting another method clears the old credentials through the existing method-switch behavior
- **AND WHEN** saved username/password credentials are missing or invalid and the user attempts to open feature mappings
- **THEN** the tearsheet stays closed, and the authentication selector receives focus and announces an inline error explaining how to correct the configuration or switch methods

#### Scenario: Credentials accept literals, environment references, and Vault references
- **WHEN** the user enters a literal value, `$WEAVIATE_API_KEY`, or `${WEAVIATE_API_KEY}` in a credential input, or turns on the Vault toggle and enters a provider and path
- **THEN** the value is stored unchanged (a Vault reference is stored with the `vault://` prefix) and satisfies the required-credential check

#### Scenario: Empty Vault reference blocked
- **WHEN** a credential is `vault://` with no provider and path after the prefix, for example after the user turns the Vault toggle on and enters nothing
- **THEN** an inline error is displayed on that field, the feature-mapping tearsheet is not opened, enrichment is not requested, and keyboard focus moves to that field

#### Scenario: Malformed Vault reference blocked
- **WHEN** a credential is a `vault://` reference that the backend would reject: an empty or `.`/`..` path segment, an empty `#` key or more than one `#`, or any whitespace or control character (including a trailing space)
- **THEN** the same inline error, blocked open, and focus behavior as for an empty Vault reference apply

#### Scenario: Required connection and credential fields
- **WHEN** a Weaviate field required for the current connection type or authentication method is empty or invalid, such as a missing host, a port outside 1-65535, a missing cluster URL, or a missing credential
- **THEN** an inline error message is displayed on that field, attached to it for assistive technology, and the feature-mapping tearsheet is not opened

#### Scenario: Authenticated plaintext connection blocked
- **WHEN** the Weaviate connection type is `custom`, the authentication method is not `none`, and either HTTP TLS or effective gRPC TLS is off
- **THEN** an error alert explains that both HTTP and gRPC must use TLS when authentication is configured, the controls involved are marked invalid, and the feature-mapping tearsheet is not opened and enrichment is not requested

#### Scenario: Blocked open moves focus
- **WHEN** the user activates "Add / Edit feature mappings" while the Weaviate configuration is invalid
- **THEN** keyboard focus moves to the first invalid field and its error is announced

#### Scenario: Advanced JSON preserved
- **WHEN** the user has entered additional keys in the Advanced `provider_config` JSON and then changes the connection type or authentication method
- **THEN** only the keys belonging to the inactive mode or method are removed, and all other keys remain

#### Scenario: Index parameters stay in Advanced JSON
- **WHEN** a Weaviate node's `provider_config` contains `index_type` or `index_parameters`
- **THEN** both keys remain visible and editable in the Advanced JSON, are preserved when the node is saved and reopened, and are omitted from enrichment requests

#### Scenario: Collection name rule for Weaviate
- **WHEN** the user enters a new Weaviate collection name in the tearsheet
- **THEN** the names below are accepted or rejected as listed, each rejection shows the Weaviate naming message, saving is blocked while the name is invalid, and the input placeholder is a valid example name

| Collection name | Result |
|---|---|
| `DocumentChunks` | accepted |
| `Docs_2025` | accepted |
| `A` | accepted |
| `documentChunks` | rejected |
| `2Docs` | rejected |
| `Doc-Chunks` | rejected |
| `Doc Chunks` | rejected |
| `(empty)` | rejected |

#### Scenario: Distance metric without engine selector
- **WHEN** the tearsheet is opened for a Weaviate node
- **THEN** a distance metric selector offers the metrics the backend publishes (cosine, dot, l2-squared, manhattan, hamming), no engine selector is displayed, and the selected metric is saved as `distance_metric`
- **AND WHEN** an existing collection reports a stored metric
- **THEN** that metric is selected and shown read-only, including `l2-squared`, and an unrecognized value is shown unlabeled rather than hidden

#### Scenario: BM25 option driven by provider capability
- **WHEN** the tearsheet is opened for a provider that supports sparse retrieval and the selected resource is supported
- **THEN** a BM25 checkbox is displayed, labeled "Enable sparse (BM25) keyword retrieval" for Weaviate, which names both terms Weaviate uses for this feature and does not describe stored sparse vectors
- **AND WHEN** the provider does not support sparse retrieval
- **THEN** the checkbox is not displayed

#### Scenario: BM25 option explained by a delayed tooltip
- **WHEN** the BM25 checkbox is displayed for Weaviate
- **THEN** no separate info icon or button is rendered, and a tooltip is attached to the checkbox and its text
- **AND WHEN** the pointer moves onto the option text
- **THEN** the tooltip is not shown immediately; it appears only after the pointer has rested there for a short delay, and moving off before the delay elapses shows nothing, so crossing the option to click the checkbox does not flash the tip
- **AND** the tooltip explains that Weaviate calls this keyword search (also known as sparse vector search), that no separate sparse vector is stored, that the text of the column mapped to content is indexed and scored with BM25, that it can be combined with dense embeddings for hybrid search, and that the choice is saved as `add_sparse_vector`
- **AND WHEN** the checkbox receives keyboard focus
- **THEN** the tooltip is shown at once, Escape closes it, and the same text is the checkbox's accessible description, so assistive technology announces it without waiting for the delay
- **AND WHEN** the provider defines no tooltip for the option, as for Milvus
- **THEN** no tooltip is attached and the existing Milvus label is unchanged

#### Scenario: BM25 option for an eligible unsupported collection
- **WHEN** a Weaviate node's selected collection is reported unsupported with `sparse_eligible` true and BM25 is unchecked
- **THEN** the unsupported reason and the BM25 checkbox are both displayed, and checking it re-requests enrichment, which then reports the collection as supported

#### Scenario: BM25 option hidden for an ineligible collection
- **WHEN** the selected collection is reported unsupported and neither `sparse_eligible` nor `mapping_error` is true
- **THEN** only the unsupported state is displayed and the BM25 checkbox is not

#### Scenario: Incompatible Weaviate mapping remains editable
- **WHEN** an existing Weaviate collection is reported unsupported with `mapping_error: true`, including when a draft mapping is checked during a BM25 toggle
- **THEN** the tearsheet displays the reason and keeps the mapping editor and BM25 checkbox visible
- **AND WHEN** the user attempts to save
- **THEN** the tearsheet revalidates the draft and saves only if enrichment confirms the collection is supported with those mappings; cancelling discards any pending save
- **AND** if enrichment returns no mappings, the tearsheet keeps the draft editable and shows a retryable error rather than saving defaults

#### Scenario: Saved BM25 state preserved
- **WHEN** a node was saved with BM25 enabled and the user reopens the tearsheet
- **THEN** the checkbox is checked, any missing BM25 mapping supplied by enrichment is shown, and toggling the checkbox re-requests enrichment with the new setting while discarding any superseded response

#### Scenario: Enrichment states for Weaviate
- **WHEN** the tearsheet requests enrichment for a Weaviate node
- **THEN** a loading indicator is shown while the request is pending, an empty list of collections shows an empty state, and a collection reported as unsupported without `mapping_error` shows the unsupported state with its reason
- **AND** closing the tearsheet before the response arrives cancels the update without error

#### Scenario: Enrichment failure shown
- **WHEN** the enrichment response carries `is_docpipe_supported_resource.error`, or the enrichment request throws
- **THEN** an error message with that reason is displayed, distinct from the empty-collections state, and the node is not shown as an unsupported collection

#### Scenario: Failed refresh scoped to Weaviate
- **WHEN** a Weaviate collection change or BM25 toggle fails, either because the response carries `is_docpipe_supported_resource.error` or because the request throws
- **THEN** the tearsheet restores the last collection and BM25 flag whose enrichment completed, keeps their mappings, and shows the error
- **AND** while a Weaviate collection change or BM25 toggle is pending, the distance metric control is disabled, so a failed refresh cannot save a metric chosen for a collection that was not applied
- **AND** when a BM25 toggle supersedes a collection change, the saved distance metric is the one reported for the displayed collection, while a BM25 toggle on a new collection keeps the metric the user chose
- **AND** for OpenSearch and Milvus a failed refresh keeps the user's selection exactly as before this change, and a sparse toggle leaves the distance metric untouched

#### Scenario: Keyboard operation and focus
- **WHEN** the user operates the panel and the tearsheet with the keyboard only
- **THEN** every new control is reachable in visual order, dropdowns operate with arrow keys and Enter, the credential visibility toggle is operable, the tearsheet keeps focus inside while open, and Escape closes it

#### Scenario: Localized strings
- **WHEN** the panel renders a new Weaviate label, helper text, option label, or error message
- **THEN** the text comes from the localization catalogue, which is generated by the message-extraction script rather than edited by hand

#### Scenario: OpenSearch and Milvus unchanged
- **WHEN** the user opens a node with provider OpenSearch or Milvus, configures it, and saves it
- **THEN** the displayed fields, the engine and similarity controls, the sparse option (Milvus only), the Advanced JSON handling, and the saved `provider_config` are the same as before this change

#### Scenario: SingleStore provider selection
- **WHEN** the user selects `singlestore` as the vector database provider in the VectorDB node properties panel
- **THEN** the panel renders SingleStore connection controls for Host, Port (default 3306), Database, Table Name, User, Password (via VaultInput), SSL mode dropdown (`disable`, `require`, `verify_ca`, `verify_identity`), and CA bundle path (`ssl_ca`)

#### Scenario: SingleStore connection validation gates tearsheet
- **WHEN** required connection fields (`database` or `table_name`) are empty or invalid, or password is provided with `ssl_mode: "disable"`
- **THEN** the panel displays inline validation errors and prevents opening the feature mapping tearsheet until valid connection parameters are entered

#### Scenario: SingleStore feature mapping tearsheet
- **WHEN** the user opens the feature mapping tearsheet for a SingleStore node
- **THEN** the tearsheet displays available database tables, column type mappings, vector dimension indicators, and distance metrics (`DOT_PRODUCT`, `EUCLIDEAN_DISTANCE`)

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
For Milvus and OpenSearch, `index_type` and `algorithm`, respectively, SHALL be managed by the tearsheet and SHALL NOT be shown in the Advanced JSON field. A value already present in a saved flow SHALL pre-populate the control with no data loss.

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

### Requirement: Keyword Count operator configuration panel
The properties panel SHALL provide a custom configuration body for the `keyword_count` operator that renders keyword entry, matching strategy controls, and advanced normalization settings. Opening an existing node with pre-existing invalid parameters SHALL display inline error feedback and disable Save without silently mutating the node's saved properties on open.

#### Scenario: Keyword count operator node selected
- **WHEN** the user selects a `keyword_count` node on the canvas and opens the properties flyout
- **THEN** the panel renders the `ListInput` for `keywords`, the `match_mode` dropdown, mode-dependent controls, and the advanced options accordion (`unicode_normalization`, `allow_overlapping`, `doc_column`)

#### Scenario: Initial configuration loaded from canvas node
- **WHEN** an existing `keyword_count` node with saved properties is opened
- **THEN** the panel populates the keyword list, selected matching mode, and active parameters from the node's saved property values

#### Scenario: Pre-existing invalid node configuration opened
- **WHEN** an existing `keyword_count` node loaded from flow JSON contains an invalid configuration (such as more than 20 keywords, a whitespace-padded keyword, or a malformed `lemmatizer_model`)
- **THEN** the panel displays inline validation feedback without silently mutating the stored parameters on open
- **AND** the flyout Save button remains disabled until the user resolves the invalid values

---

### Requirement: Keyword Count match mode field gating
The Keyword Count panel SHALL dynamically adapt visible fields based on `match_mode` (`literal`, `stem`, `lemma`) and SHALL apply backend-safe parameter transitions on mode changes: clearing `lemmatizer_model` to `undefined` (never `""`) when leaving `lemma`, resetting `case_sensitive` to `false` and `whole_word` to `true` (never `null`) when entering `stem` or `lemma`, and ensuring `language` is set to a valid Snowball language (default `english`) when entering `stem`.

#### Scenario: Literal mode renders case-sensitivity and whole-word toggles
- **WHEN** `match_mode` is set to `literal`
- **THEN** the panel renders `case_sensitive` (default: `false`) and `whole_word` (default: `true`) toggles
- **AND** `language` and `lemmatizer_model` fields are hidden

#### Scenario: Stem mode renders Snowball language selector
- **WHEN** `match_mode` is set to `stem`
- **THEN** the panel renders a `language` dropdown listing the 15 supported Snowball languages (`arabic`, `danish`, `dutch`, `english`, `finnish`, `french`, `german`, `hungarian`, `italian`, `norwegian`, `portuguese`, `romanian`, `russian`, `spanish`, `swedish`; default: `english`)
- **AND** `case_sensitive`, `whole_word`, and `lemmatizer_model` fields are hidden

#### Scenario: Lemma mode renders lemmatizer model input and operational note
- **WHEN** `match_mode` is set to `lemma`
- **THEN** the panel renders a required `lemmatizer_model` text input and an inline informational notice explaining that the spaCy model package must be pre-installed and noting micro-batching memory overhead
- **AND** `language`, `case_sensitive`, and `whole_word` fields are hidden

#### Scenario: Switching from lemma to literal clears lemmatizer model safely
- **WHEN** the user switches `match_mode` from `lemma` to `literal`
- **THEN** `lemmatizer_model` is cleared to `undefined` (not `""`) in the parameter state
- **AND** `case_sensitive` (`false`) and `whole_word` (`true`) toggles are displayed with valid boolean values

#### Scenario: Switching from literal to stem or lemma resets literal-only booleans
- **WHEN** the user has `match_mode` set to `literal` with `case_sensitive: true` and `whole_word: false`, and switches `match_mode` to `stem` or `lemma`
- **THEN** `case_sensitive` is reset to `false` and `whole_word` is reset to `true` (not `null`)
- **AND** when switching to `stem`, `language` is set to `'english'` if not already a valid Snowball language

---

### Requirement: Keyword list boundary validation
The panel SHALL enforce 1–20 keywords, at most 50 Unicode code points per keyword and 1,000 combined code points (before and after selected Unicode normalization), no empty or whitespace-padded items, literal comma preservation, exact duplicate rejection in all modes, and case-insensitive/normalized duplicate rejection in case-insensitive `literal` mode.

#### Scenario: Whitespace padding rejected
- **WHEN** the user attempts to add a keyword with leading or trailing whitespace (such as `" contract"`)
- **THEN** the input displays an inline validation error without trimming or committing the value

#### Scenario: Keyword length limit enforced in Unicode code points
- **WHEN** the user attempts to add a keyword exceeding 50 Unicode code points (before or after the selected Unicode normalization)
- **THEN** the input displays an inline validation error indicating the 50-character limit and does not commit the value

#### Scenario: Combined code-point budget enforced
- **WHEN** adding a keyword or changing `unicode_normalization` causes the combined normalized length of keywords to exceed 1,000 Unicode code points
- **THEN** adding the keyword is rejected with an inline validation error (or an inline list error is shown if caused by a normalization change) and Save is disabled

#### Scenario: Duplicate and literal case-insensitive collisions rejected
- **WHEN** the user attempts to commit an exact duplicate keyword, or commits a keyword that collides case-insensitively/after normalization while `match_mode` is `literal` and `case_sensitive` is `false` (such as `"contract"` when `"Contract"` is already listed)
- **THEN** the input displays an inline validation error and does not commit the value

#### Scenario: Toggling case-sensitivity flags existing collisions
- **WHEN** `match_mode` is `literal` with `case_sensitive: true` and keywords `["Contract", "contract"]`, and the user toggles `case_sensitive` to `false`
- **THEN** the panel displays an inline error identifying the collision and disables Save until resolved

#### Scenario: Comma inside a keyword phrase is preserved
- **WHEN** the user types `"Smith, Jr."` and commits via Enter or the Add button
- **THEN** the single keyword `"Smith, Jr."` is added intact rather than splitting on the comma

#### Scenario: Total keyword capacity reached
- **WHEN** the keyword list contains 20 committed entries
- **THEN** the keyword text input and Add button are disabled with helper text indicating the 20-keyword capacity limit
- **AND** the Remove buttons on committed rows remain enabled so the user can delete entries

---

### Requirement: Keyword Count save readiness gating
Save readiness for `keyword_count` SHALL be registered in shared `saveValidation.ts` (`OPERATOR_VALUE_VALIDATORS`) and SHALL disable Save whenever `keywords` is empty or invalid, `match_mode` is `lemma` with a blank or non-identifier `lemmatizer_model` (`^[A-Za-z_][A-Za-z0-9_]*$`), `doc_column` is blank, or the panel is read-only.

#### Scenario: Empty keyword list blocks saving
- **WHEN** a `keyword_count` node has zero committed keywords
- **THEN** the flyout Save button is disabled

#### Scenario: Missing or malformed lemmatizer model in lemma mode blocks saving
- **WHEN** `match_mode` is `lemma` and `lemmatizer_model` is empty, whitespace-only, or fails `^[A-Za-z_][A-Za-z0-9_]*$` (such as `./models/en` or `https://example.com/model`)
- **THEN** the panel marks the model field invalid with an explanatory message and disables the flyout Save button

#### Scenario: Blank document column blocks saving
- **WHEN** `doc_column` is cleared to an empty or whitespace-only string
- **THEN** the panel marks the document column field invalid and disables the flyout Save button

#### Scenario: Valid configuration enables saving in edit mode
- **WHEN** the panel is in edit mode, at least 1 valid keyword is committed without collisions, `doc_column` is non-blank, and all mode-specific constraints are satisfied
- **THEN** the flyout Save button is enabled

#### Scenario: Read-only mode keeps controls and Save disabled
- **WHEN** a `keyword_count` node with a valid configuration is opened with `readOnly: true`
- **THEN** the configuration controls are disabled and the flyout Save button remains disabled

---

### Requirement: Keyword Count accessibility and localization
Every control in the Keyword Count panel SHALL be keyboard-operable, expose an accessible label, programmatically associate inline validation messages with its control, and resolve all user-visible labels, option names, tooltips, notices, and validation errors from `KeywordCount.messages.ts` (using `src.components.PropertiesPanel.CustomPanels.KeywordCount.*` message IDs with ICU placeholders extracted to `frontend/src/i18n/messages_en.json`).

#### Scenario: Accessible labels and invalid states
- **WHEN** the Keyword Count panel renders in valid, invalid, or read-only states
- **THEN** every input, dropdown, toggle, and button has an accessible name and any invalid field exposes its validation message via Carbon `invalid`/`invalidText`

#### Scenario: Localized strings via message catalogue
- **WHEN** the Keyword Count panel renders
- **THEN** all labels, helper texts, dropdown option labels, notices, and error messages come from `KeywordCount.messages.ts` via `intl.formatMessage` and exist in `frontend/src/i18n/messages_en.json`
