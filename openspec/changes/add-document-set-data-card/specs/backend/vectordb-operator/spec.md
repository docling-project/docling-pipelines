# Spec Delta

## ADDED Requirements

### Requirement: Optional connection label
The `vectordb` operator SHALL accept an optional top-level string parameter `connection`, a non-secret label naming the cluster the index lives on (for example `opensearch-prod`). It SHALL match `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`, and flow validation SHALL report an error naming the `connection` key for any other value. It SHALL NOT select the host written to, and a node without it SHALL behave as before. The parameter metadata SHALL describe it.

#### Scenario: Label accepted and ignored for writing
- **WHEN** a `vectordb` node sets `connection` to `opensearch-prod` and a `provider_config` that names a host
- **THEN** the operator writes to the host in `provider_config` and the label changes nothing about the write

#### Scenario: Node without a label unchanged
- **WHEN** a `vectordb` node sets no `connection`
- **THEN** validation and execution behave as before

#### Scenario: Reference in the label rejected
- **WHEN** a `vectordb` node sets `connection` to a `vault://` reference
- **THEN** flow validation reports an error naming the `connection` key

#### Scenario: URL or placeholder in the label rejected
- **WHEN** a `vectordb` node sets `connection` to `https://user:pass@host:9200` or `${SECRET_HOST}` <!-- pragma: allowlist secret -->
- **THEN** flow validation reports an error naming the `connection` key and the value is not echoed

#### Scenario: Label listed in parameter metadata
- **WHEN** the operator's parameter metadata is requested
- **THEN** it lists `connection` as an optional string with a description
