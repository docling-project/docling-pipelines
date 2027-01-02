# Spec Delta

## MODIFIED Requirements

### Requirement: Validate a flow definition
`POST /api/v1/validation/validate_flow` SHALL validate an authoring or Elyra flow definition without persisting it, returning a 200 response with a `FlowValidationResponse` body containing status, errors, and warnings. Validation SHALL apply the same built-in parameter contracts as Python authoring to both authoring and Elyra inputs. Schema errors SHALL retain the existing HTTP 200 validation response envelope, identify node and parameter paths, and return FAILED without persisting the flow or initializing runtime resources.

#### Scenario: Valid authoring flow returns SUCCEEDED
- **WHEN** `POST /api/v1/validation/validate_flow` is called with a structurally valid authoring-format flow
- **THEN** the response is 200 with `status="SUCCEEDED"`, `errors=[]`, and `warnings=[]`

#### Scenario: Invalid flow returns FAILED with error details
- **WHEN** `POST /api/v1/validation/validate_flow` is called with a flow referencing an unknown operator
- **THEN** the response is 200 with `status="FAILED"` and `errors` containing an entry with `code="OPERATOR_NOT_FOUND"`

#### Scenario: Flow with warnings returns SUCCEEDED_WITH_WARNINGS
- **WHEN** `POST /api/v1/validation/validate_flow` is called with a flow that has non-fatal issues
- **THEN** the response is 200 with `status="SUCCEEDED_WITH_WARNINGS"` and a non-empty `warnings` list

#### Scenario: Elyra format accepted when is_elyra=true
- **WHEN** `POST /api/v1/validation/validate_flow?is_elyra=true` is called with a valid Elyra pipeline JSON
- **THEN** the response is 200 with `status="SUCCEEDED"`

#### Scenario: Malformed request body returns 400
- **WHEN** `POST /api/v1/validation/validate_flow` is called with an empty body or missing required fields
- **THEN** the response is 400

#### Scenario: Equivalent invalid input formats
- **WHEN** authoring and Elyra flows contain the same chunker parameter typo
- **THEN** both return HTTP 200 with FAILED and diagnostics identifying the same node and invalid parameter

#### Scenario: Previously ignored field now rejected
- **WHEN** a flow contains an unknown authored key that was previously ignored
- **THEN** the response is 200 with FAILED and a diagnostic naming the node and field, with no warning-only variant

#### Scenario: Missing provider contract retained
- **WHEN** an ingest provider is absent, null, empty, or whitespace-only
- **THEN** existing INGEST_PROVIDER_MISSING diagnostics and provider-selection guidance remain intact

#### Scenario: Offline configuration validation
- **WHEN** a schema-valid flow references an unavailable or unreachable vector service (such as OpenSearch when OpenSearch is down)
- **THEN** validation does not fail solely because the service cannot be reached

### Requirement: Enrich flow with feature metadata
`POST /api/v1/validation/enrich_flow_features` SHALL accept an Elyra pipeline JSON and return an enriched copy with `available_features`, `input_features`, and `output_features` merged into each node's parameters, tolerating incomplete flows with warnings. It SHALL continue to tolerate incomplete editor flows without general operator runtime initialization, and SHALL retain the editor's live VectorDB/OpenSearch index schema lookup used to populate field mappings when an existing index is selected. Strict execution validation SHALL NOT make feature enrichment a persistence operation or a hard failure solely for missing configuration.

#### Scenario: Each node enriched with feature metadata
- **WHEN** `POST /api/v1/validation/enrich_flow_features` is called with a valid Elyra pipeline
- **THEN** the response is 200 with the input JSON enriched with `available_features`, `input_features`, and `output_features` in each node's `parameters`

#### Scenario: Partial flow tolerated (warnings-only)
- **WHEN** `POST /api/v1/validation/enrich_flow_features` is called with an incomplete flow that would only produce warnings
- **THEN** the response is 200 with feature metadata enriched for the nodes that are valid

#### Scenario: Original body not mutated
- **WHEN** `POST /api/v1/validation/enrich_flow_features` is called
- **THEN** the returned JSON is a deep copy; the original request payload is not modified in place

#### Scenario: Empty body returns 400
- **WHEN** `POST /api/v1/validation/enrich_flow_features` is called with an empty `{}`
- **THEN** the response is 400

#### Scenario: Incomplete editor node
- **WHEN** a flow contains a partially configured node during feature enrichment
- **THEN** the service preserves supported enrichment and warning behavior without mutating the request body or creating operator resources

#### Scenario: Existing OpenSearch index schema lookup
- **WHEN** the editor submits a flow with a VectorDB node selecting an existing OpenSearch index to `POST /api/v1/validation/enrich_flow_features`
- **THEN** feature enrichment retains the live index schema lookup used to populate field mappings without persisting the flow or mutating the request body

## ADDED Requirements

### Requirement: Parameter metadata agrees with shared schemas
`GET /api/v1/operators/metadata` SHALL expose existing parameter names, types, defaults, requiredness, provider choices, and representable constraints consistently with shared configuration schemas. Labels, categories, availability flags, internal-feature filtering, and response shape SHALL remain compatible.

#### Scenario: Schema and metadata agreement
- **WHEN** metadata describes a configurable built-in operator
- **THEN** its declared types, defaults, and required fields agree with static parameter validation
