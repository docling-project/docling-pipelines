# Spec Delta

## ADDED Requirements

### Requirement: Optional connection label
The `vectordb` operator SHALL accept an optional top-level string parameter `connection`, a non-secret label that names the configured cluster the index lives on (for example `opensearch-prod`). The operator SHALL NOT use the label to select the host it writes to, and a node without the parameter SHALL behave exactly as before. The label SHALL NOT be a secret-capable field, so a `vault://` reference in it is rejected by flow validation. The operator's parameter metadata SHALL describe the label.

#### Scenario: Label accepted and ignored for writing
- **WHEN** a `vectordb` node sets `connection` to `opensearch-prod` and a `provider_config` that names a host
- **THEN** the operator writes to the host in `provider_config` and the label changes nothing about the write

#### Scenario: Node without a label unchanged
- **WHEN** a `vectordb` node sets no `connection`
- **THEN** validation and execution behave as before

#### Scenario: Reference in the label rejected
- **WHEN** a `vectordb` node sets `connection` to a `vault://` reference
- **THEN** flow validation reports an error naming the `connection` key

#### Scenario: Label listed in parameter metadata
- **WHEN** the operator's parameter metadata is requested
- **THEN** it lists `connection` as an optional string with a description
