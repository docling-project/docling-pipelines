# Spec Delta

## ADDED Requirements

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
