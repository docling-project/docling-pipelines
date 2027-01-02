# Spec Delta

## Purpose

Provide consistent, typed configuration contracts for document pipeline operators and providers, so authoring tools can reject invalid parameters before runtime resources are initialized.

## ADDED Requirements

### Requirement: Cover the public built-in catalog
The public `docpipe.config` namespace SHALL provide named configuration models for every public built-in operator. Models SHALL use existing authoring parameter names, defaults, supported aliases, and nested structures. Internal `doc_id_hash` SHALL remain excluded from the public catalog.

#### Scenario: Catalog coverage
- **WHEN** the baseline built-in registry is compared to public configuration exports
- **THEN** typed coverage exists for each of the 23 public operators: ingest_source, extract_operator, acl_operator, document_classifier, doc_quality, lang_detect, readability, redaction, pii_and_hap_extract_redact, ededup, ml_enrichment, sql_filter, chunker, embeddings, entity_curation, branching, merge, noop, vectordb, document_set, storage_output, keyword_count, and entity_store
- **AND** the first 21 match the operators listed in Issue #447, while `keyword_count` and `entity_store` were added to the registry afterwards

#### Scenario: Provider coverage
- **WHEN** provider directories under the ingest sources, storage destinations, and vector-store outbound adapters are compared to registered pure schemas
- **THEN** every provider, including OpenSearch, Milvus, Weaviate, and SingleStore, has a pure schema, and a newly added provider without one fails the coverage test

#### Scenario: Optional dependencies absent
- **WHEN** configuration models are imported with optional model/provider packages absent
- **THEN** configurations can still be authored and serialized while runtime availability remains separately reportable

### Requirement: Roll out strict validation to already-saved flows
Stored flows, editor-authored flows, and shipped sample flows SHALL be checkable against the strict schemas without being executed, persisted, or rewritten, using the existing read-only validation entrypoints. The rollout SHALL NOT add a warning-only mode, a strict-mode toggle, an opt-out, or a new CLI command or route.

#### Scenario: Checking stored flows without executing them
- **WHEN** a flow stored in the local, DuckDB, or PostgreSQL asset repository contains a previously ignored unknown key or an invalid scalar type and is submitted to `POST /api/v1/validation/validate_flow` or checked with `--validate`
- **THEN** the shared diagnostics name the node and field, no operator is executed, and the stored flow is not modified

#### Scenario: Saved flow fails at run time
- **WHEN** a job run starts for a stored flow that fails strict validation
- **THEN** the run fails before any operator or adapter is initialized with the same sanitized node and field diagnostics, even when `disable_validation` is true

#### Scenario: Incomplete editor draft
- **WHEN** an incomplete flow saved from the editor is submitted to `POST /api/v1/validation/enrich_flow_features`
- **THEN** it is still enriched with its existing partial-flow tolerance and is not rejected by strict validation

#### Scenario: Fixing a rejected flow
- **WHEN** the author removes or corrects the flagged field and re-checks the flow
- **THEN** the same entrypoint accepts it with no residual diagnostics

### Requirement: Keyword count configuration
The public catalog SHALL include `cfg.KeywordCount` for the `keyword_count` operator, using the existing parameter names (`keywords`, `match_mode`, `language`, `lemmatizer_model`, `case_sensitive`, `whole_word`, `unicode_normalization`, `allow_overlapping`, inherited `doc_column`) and the rules of `openspec/specs/backend/keyword-count-operator/spec.md`.

#### Scenario: Keyword count validated statically
- **WHEN** a `keyword_count` configuration has an invalid `match_mode`, an empty or duplicate keyword list, or an unknown key
- **THEN** static validation rejects it with the node and field named, without loading any spaCy model, while lemmatizer installation checks remain deferred to execution

### Requirement: Validate authored values strictly
Configuration validation SHALL reject unknown authored keys, wrong scalar/container types, invalid enum values, missing required fields, out-of-range values, and invalid cross-field combinations. Booleans SHALL NOT satisfy integer fields. Error details SHALL identify a parameter path without exposing secret values.

#### Scenario: Typo and type errors
- **WHEN** a chunker is configured with `chunk_szie` or `chunk_size="large"`
- **THEN** validation identifies the unknown key or incorrect type instead of ignoring or coercing it

#### Scenario: Cross-field constraint
- **WHEN** chunk overlap violates the active chunker's declared relationship with chunk size
- **THEN** validation rejects the combination before an operator is instantiated

#### Scenario: Multiple errors
- **WHEN** a dictionary contains multiple invalid fields
- **THEN** flow validation reports all schema errors with node and field paths rather than stopping at the first field

### Requirement: Select nested schemas by provider
Nested provider dictionaries SHALL be validated against the schema selected by the corresponding provider field. Existing aliases SHALL resolve consistently. Provider-declared passthrough settings SHALL be retained; unknown keys for closed providers SHALL fail. Provider discovery for static validation SHALL NOT instantiate adapters.

#### Scenario: Required provider parameter missing
- **WHEN** an OpenSearch configuration omits its required resource name
- **THEN** validation identifies the missing provider parameter before creating a vector-store adapter

#### Scenario: Explicit passthrough
- **WHEN** a LiteLLM provider accepts additional request options under its documented passthrough policy
- **THEN** those options survive validation and serialization

#### Scenario: Closed provider typo
- **WHEN** a closed provider configuration contains an undeclared parameter
- **THEN** validation reports the nested path and rejects the configuration

#### Scenario: SingleStore settings
- **WHEN** a `vectordb` node selects the `singlestore` provider with an undeclared key, or with `ssl_mode="disable"` and a `password`
- **THEN** validation rejects the configuration statically, naming the nested field, without connecting to a SingleStore server

### Requirement: Report diagnostics with the existing shared formatting
Parameter diagnostics SHALL render Pydantic field errors through the existing shared formatter (`format_pydantic_errors`) and SHALL convert to the existing validation alert and `FlowValidationException` types. No additional error formatter SHALL be introduced, and Pydantic input, context, and URL diagnostics SHALL NOT appear in messages.

#### Scenario: Wrong scalar type
- **WHEN** a chunker is configured with `chunk_size="large"`
- **THEN** the diagnostic reads in the existing `<path>: <message>` form with the node name and omits the rejected input

### Requirement: Static validation has no resource side effects
Configuration construction, schema inspection, serialization, and static validation SHALL NOT load models, download resources, open databases, probe remote services, inspect path existence, or write files. Environment-dependent checks SHALL run during execution preflight or existing runtime checks.

#### Scenario: Author on a different machine
- **WHEN** a filesystem source is configured with a syntactically valid path absent locally
- **THEN** configuration construction succeeds and path availability is checked only for execution

#### Scenario: Inspect model settings offline
- **WHEN** extraction and embedding configurations are created without models installed
- **THEN** no model loading or downloads occur

### Requirement: Preserve deferred secret references
Existing environment and vault reference syntax SHALL survive static validation and serialization unchanged. Static validation SHALL reuse the existing offline Vault field, path, and destination policy checks without contacting Vault. Checks requiring resolved values SHALL be deferred and repeated after existing secret resolution. A reference SHALL defer only dependent checks, not validation of unrelated literal fields.

#### Scenario: Reference credentials
- **WHEN** a provider credential field (such as `password`) holds `${OPENSEARCH_PASSWORD}` or a permitted vault reference within allowed paths
- **THEN** static validation retains the reference and passes without contacting its resolver

#### Scenario: Vault reference in non-secret field rejected offline
- **WHEN** a Vault reference is supplied in a non-secret field such as `index_name`
- **THEN** static validation rejects it using the existing secret-field policy (`VAULT_FIELD_NOT_SECRET_CAPABLE`) without contacting Vault

#### Scenario: Vault reference to disallowed path rejected offline
- **WHEN** a permitted secret field such as `password` holds a Vault reference outside `secrets.vault.allowed_paths`
- **THEN** static validation rejects it using the existing path policy (`VAULT_PATH_NOT_PERMITTED`) without contacting Vault

#### Scenario: Invalid literal alongside reference
- **WHEN** a provider has referenced credentials and a literal port with an invalid type
- **THEN** validation still reports the invalid port

#### Scenario: Resolved secret revalidated
- **WHEN** a secret-bearing field resolves to a `SecretValue`
- **THEN** revalidation accepts the wrapper without coercing it to `str`, skips length and pattern constraints on its contents, and diagnostics do not display its value

#### Scenario: Secret-bearing fields redacted in repr and str
- **WHEN** a typed configuration model is instantiated with a literal secret (such as `cfg.VectorDB(...)` with a literal password) and formatted via `repr()`, `str()`, or logging
- **THEN** the secret-bearing field value is redacted (e.g., `"***"`) rather than displaying the raw secret, while `to_dict()` preserves the configured value for execution

#### Scenario: Nested secrets redacted
- **WHEN** a secret is nested inside `provider_config`, supplied either as a mapping or as a typed provider model, and the configuration or the containing `Flow` is formatted via `repr()`, `str()`, or logging
- **THEN** the nested secret is redacted while safe references such as `${OPENSEARCH_PASSWORD}` remain visible

### Requirement: Share validation across authoring surfaces
Equivalent built-in configurations SHALL have the same parameter acceptance and rejection rules in typed Python, authoring JSON, CLI validation, and REST authoring/Elyra validation. Runtime graph fields and recognized global settings SHALL be separated from authored operator parameters before strict checking.

#### Scenario: Consistent invalid chunk size
- **WHEN** equivalent flows specify an invalid chunk size through each supported authoring surface
- **THEN** all surfaces reject that field with equivalent node and parameter identification

#### Scenario: Stricter validation applies to saved flows
- **WHEN** a flow saved earlier contains a previously ignored unknown key or an invalid scalar type
- **THEN** validation and execution reject it with the node and field named, with no warning-only mode and no opt-out

#### Scenario: Runtime-injected metadata
- **WHEN** compiled nodes contain generated link data or injected available-feature metadata
- **THEN** strict authored-key validation does not reject those recognized runtime fields

#### Scenario: Consistent Weaviate validation across surfaces
- **WHEN** equivalent Python, CLI, and REST flows configure the Weaviate vector-store provider with valid settings or the same invalid fields
- **THEN** all three surfaces accept the valid settings and flag the same invalid fields without connecting to a Weaviate server

#### Scenario: Slack ingest source accepted
- **WHEN** a flow configures `ingest_source` with `provider="slack"` and valid `SlackSourceConfig` settings
- **THEN** strict `Ingest` validation accepts it, and invalid Slack settings are reported by node and field without contacting Slack

### Requirement: Existing examples and editor definitions conform to the schemas
Every flow under `sample_flows/` and every parameter definition under `frontend/public/parameterDefs/` SHALL conform to the shared schemas, so that shipped examples and the visual editor do not author configurations the strict validation rejects.

#### Scenario: Sample flows validate
- **WHEN** each JSON flow under `sample_flows/` is validated offline with the shared schemas
- **THEN** none is rejected for an unknown key, invalid scalar type, or out-of-range value

#### Scenario: Editor parameter definitions agree
- **WHEN** the parameter names, types, defaults, choices, and requiredness in `frontend/public/parameterDefs/*.json` are compared to the shared schemas
- **THEN** they agree, and any disagreement fails the conformance test

### Requirement: Preserve global inheritance and overrides
Validation SHALL use the effective configuration formed by recognized global settings and node overrides. Explicit node values SHALL take precedence. Schema defaults SHALL NOT accidentally mask inherited values. Unknown operator keys SHALL NOT be hidden by moving them into global configuration.

#### Scenario: Inherited content column
- **WHEN** the flow declares a custom global content column and the node omits its column setting
- **THEN** validation and execution use the inherited column

#### Scenario: Explicit node override
- **WHEN** a node explicitly declares its content column
- **THEN** that value overrides the global setting in both validation and execution

### Requirement: Preserve declared configuration on export
Configuration export SHALL preserve supplied values and supported aliases without mutating caller dictionaries. It SHALL distinguish omitted fields from explicitly supplied defaults when inheritance depends on that distinction. Exported nested values SHALL be JSON-compatible.

#### Scenario: Default-valued override
- **WHEN** a user explicitly supplies an operator default that differs from the inherited global value
- **THEN** export retains that explicit override

### Requirement: Extend schemas without hard-coded provider switches
Registered custom operators and providers SHALL be able to supply pure configuration schemas. Schema resolution SHALL follow the same operator/provider selection as execution. An extension without a schema SHALL retain legacy execution validation and receive a static coverage warning.

#### Scenario: Custom override schema
- **WHEN** a selected custom operator uses a built-in short name and declares a different schema
- **THEN** its own schema validates the generic configuration

### Requirement: Keep metadata aligned with validation
Public parameter descriptions, defaults, choices, and required-field metadata SHALL be derived from or checked against the same configuration contracts used for validation. Existing labels, categories, feature descriptors, and internal-feature filtering SHALL be preserved.

#### Scenario: Shared declared constraint
- **WHEN** a chunker parameter declares a supported set of choices
- **THEN** introspection and validation agree about those choices

### Requirement: Preserve processing contracts
Configuration modernization SHALL NOT change built-in PyArrow input/output column contracts or transform metadata counters. Tables SHALL remain the inter-operator data format, and transformation results SHALL retain `tuple[list[pa.Table], dict]` semantics.

#### Scenario: Existing valid flow
- **WHEN** an existing valid flow uses the new shared configuration checks
- **THEN** its required columns, output columns, and execution metadata remain compatible with the existing operator contract
