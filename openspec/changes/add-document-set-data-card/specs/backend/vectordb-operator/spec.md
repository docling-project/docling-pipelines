# Spec Delta

## ADDED Requirements

### Requirement: Optional connection name
The VectorDB operator SHALL accept an optional string `connection` parameter that names the logical connection the node writes to (for example `opensearch-prod`), declared in its metadata as an optional string attribute. The operator SHALL NOT use it to build the client or to choose a host, credential, or index, and SHALL report a non-string value as a validation error.

#### Scenario: Connection name accepted
- **WHEN** a VectorDB node sets `connection` to `opensearch-prod` and the flow is validated
- **THEN** validation reports no error for `connection`

#### Scenario: Connection name not used to connect
- **WHEN** two otherwise identical VectorDB nodes differ only in `connection`
- **THEN** both build the same client from the same `provider_config` and index into the same target

#### Scenario: Connection name optional
- **WHEN** a VectorDB node sets no `connection`
- **THEN** the operator behaves exactly as it did before the parameter existed

#### Scenario: Non-string connection rejected
- **WHEN** a VectorDB node sets `connection` to a number or an object
- **THEN** validation reports an error for `connection`
