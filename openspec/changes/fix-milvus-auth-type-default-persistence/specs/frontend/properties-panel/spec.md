# Spec Delta

## ADDED Requirements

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
