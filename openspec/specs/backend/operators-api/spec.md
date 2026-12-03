# backend/operators-api Specification

## Purpose

The operators-api capability is the REST API surface for operator introspection and flow validation. It exposes three endpoints: one to retrieve metadata for all registered operators (categories, features, parameters), one to validate a flow definition without persisting it, and one to enrich an Elyra flow definition with feature propagation metadata for each node. Together these endpoints power the UI palette, the node properties panel, and the real-time validation notification bar.

## Requirements

### Requirement: Get all operator metadata
`GET /api/v1/operators/metadata` SHALL return a cached singleton dictionary keyed by operator `short_name`, providing metadata (labels, categories, features, attributes, availability) for all registered operators while excluding internal features.

#### Scenario: All registered operators returned
- **WHEN** `GET /api/v1/operators/metadata` is called
- **THEN** the response is 200 with a dict containing one entry per registered operator, keyed by `short_name`

#### Scenario: Internal features excluded
- **WHEN** `GET /api/v1/operators/metadata` is called
- **THEN** no internal features (e.g. `doc_id_hash`) appear in any operator's `features` dict

#### Scenario: Attribute defaults and types included
- **WHEN** `GET /api/v1/operators/metadata` is called for an operator with configurable attributes
- **THEN** each attribute entry includes `type`, `description`, `required`, and `default` (when defined)

#### Scenario: Unavailable operator flagged
- **WHEN** an operator's `is_available()` returns `False`
- **THEN** `is_operator_available` is `False` for that operator in the response

### Requirement: Validate a flow definition
`POST /api/v1/validation/validate_flow` SHALL validate an authoring or Elyra flow definition without persisting it, returning a 200 response with a `FlowValidationResponse` body containing status, errors, and warnings.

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

### Requirement: Enrich flow with feature metadata
`POST /api/v1/validation/enrich_flow_features` SHALL accept an Elyra pipeline JSON and return an enriched copy with `available_features`, `input_features`, and `output_features` merged into each node's parameters, tolerating incomplete flows with warnings.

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

### Requirement: Missing ingest provider produces an actionable alert
The validation endpoint SHALL return HTTP 200 with status FAILED and an INGEST_PROVIDER_MISSING message code for ingest sources whose provider is absent, null, empty, or whitespace-only. The error SHALL identify the ingest node and instruct the user to select a provider in both authoring and Elyra formats, including validation invoked after a Canvas save.

#### Scenario: Authoring flow missing provider
- **WHEN** an authoring flow with a missing ingest provider is submitted for validation
- **THEN** the response contains the provider-selection error and ingest node identification

#### Scenario: Elyra flow missing provider
- **WHEN** an Elyra flow with a missing ingest provider is submitted for validation
- **THEN** the response contains the provider-selection error and ingest node identification

### Requirement: Standardized Pydantic configuration error rendering
The shared formatter SHALL render Pydantic configuration errors without retrieving Pydantic's input, context, or URL diagnostics. `sanitize_exception` and the VectorDB, Weaviate, Hugging Face HAP, Presidio, and Watsonx configuration-error handlers SHALL use the shared formatter when presenting Pydantic field errors. Provider-specific error selection SHALL remain unchanged.

#### Scenario: Missing field
- **WHEN** the formatter receives an error for a required field
- **THEN** the message is `<field_path> is not provided`

#### Scenario: Nested field or list index
- **WHEN** the error location is `("connection_params", "paths", 0)`
- **THEN** the message starts with `connection_params.paths[0]: ` followed by the error message

#### Scenario: Model-level or custom error
- **WHEN** an error has no location and the caller supplies no configuration prefix
- **THEN** the formatter returns the message body without an empty path or label
- **AND** custom error wording is preserved without adding diagnostic context

#### Scenario: Standard value-error prefix
- **WHEN** a `value_error` message begins with `Value error, `
- **THEN** the formatter renders the prefix as `Value error: `

#### Scenario: Configuration prefix
- **WHEN** the caller supplies a configuration key as a prefix
- **THEN** the formatter joins it to the field path with a dot, or uses it as the path for a model-level error

### Requirement: Configuration errors do not repeat URL or credential-reference input
The Web source and Weaviate credential-reference validators SHALL identify the offending entry or field without including the rejected URL or environment-reference text in the validator-authored message.

#### Scenario: Unsupported Web source URL scheme
- **WHEN** a Web source URL uses an unsupported scheme
- **THEN** the message identifies the URL list entry by index without repeating the URL

#### Scenario: Unresolved Weaviate environment reference
- **WHEN** a Weaviate API key, bearer token, username, or password references an unset environment variable
- **THEN** the message names the credential field without repeating the reference or the value

### Requirement: Known configuration-error boundaries omit Pydantic input diagnostics
The flow validator SHALL use the existing sanitizer for unexpected operator construction and validation failures. Box and Google Drive lazy fetch, Docling OCR option construction, ACL adapter construction, and SharePoint ACL request setup SHALL render a direct Pydantic configuration error without printing its original traceback. Other runtime failures retain existing behavior.

#### Scenario: Operator construction or validation raises a Pydantic error
- **WHEN** operator construction or `validate()` raises a `ValidationError` while a flow is being validated
- **THEN** the `OPERATOR_VALIDATION_FAILED` alert identifies the field or constraint without the rejected input
- **AND** validation warning handling is unchanged

#### Scenario: Lazy fetch or OCR option construction rejects configuration
- **WHEN** Box or Google Drive lazy fetch, or Docling OCR option construction, handles a direct `ValidationError`
- **THEN** the emitted diagnostic does not contain the rejected input or the original traceback
- **AND** the existing return value or fallback is unchanged

#### Scenario: ACL adapter constructor or SharePoint request setup rejects configuration
- **WHEN** either boundary encounters a direct `ValidationError`
- **THEN** the log and replacement exception omit Pydantic's rejected input
- **AND** the replacement retains the boundary's existing exception type and error code without chaining the original validation error
