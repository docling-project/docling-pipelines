# Spec Delta

## ADDED Requirements

### Requirement: Milvus authentication type default
The Milvus adapter SHALL treat a `provider_config` without `auth_type` as `standalone`, in the adapter connection, the Milvus resource metadata fetch and the published provider configuration schema. An explicitly provided `auth_type` SHALL NOT be replaced, and an explicitly empty or unsupported `auth_type` SHALL still be rejected when the connection parameters are validated.

#### Scenario: Missing auth_type resolves to standalone
- **WHEN** the Milvus adapter or the Milvus resource metadata fetch receives a `provider_config` without `auth_type`
- **THEN** the Milvus client is created with `auth_type="standalone"`

#### Scenario: Provider schema documents the default
- **WHEN** the operator metadata is requested for the Milvus provider
- **THEN** the `auth_type` property reports the default `standalone`

#### Scenario: Explicit auth_type is preserved
- **WHEN** `provider_config` sets `auth_type` to `standalone`, `grpc`, `uri`, `token` or `lite`
- **THEN** that value is passed to the Milvus client unchanged

#### Scenario: Empty or invalid auth_type is rejected
- **WHEN** `provider_config` sets `auth_type` to an empty string or an unsupported value
- **THEN** connection parameter validation fails with an `auth_type` error and no default is applied
