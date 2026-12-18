# frontend/properties-panel Specification

## Purpose

Extends the VectorDB properties panel to support the SingleStore vector database provider (`singlestore`).

## MODIFIED Requirements

### Requirement: VectorDB feature mapping and backend configuration
The VectorDB custom panel SHALL support database backend selection (OpenSearch / Milvus / Weaviate / SingleStore), index/collection/table naming, Milvus Lite binary vector restriction warnings, similarity metric selection including binary metrics (`HAMMING`, `JACCARD`) for Milvus, distance metrics for SingleStore (`DOT_PRODUCT`, `EUCLIDEAN_DISTANCE`), and a feature mapping tearsheet that manages embeddings-to-field bindings and calls the feature enrichment endpoint. The provider list SHALL come from operator metadata. Each provider SHALL be rendered with its own connection, authentication, naming, and similarity configuration; an unknown provider MUST NOT silently render another provider's fields. For SingleStore, the panel SHALL provide connection controls (host, port, database, table name, user, password, SSL mode dropdown, and CA bundle path), a distance metric selector, and full-text/BM25 toggle. Invalid SingleStore connection or credential configuration SHALL block opening the feature-mapping tearsheet and enrichment. Every new user-facing string SHALL be localizable, and every new control SHALL be keyboard operable with accessible labels and error messages. OpenSearch, Milvus, and Weaviate behavior SHALL be unchanged.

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
