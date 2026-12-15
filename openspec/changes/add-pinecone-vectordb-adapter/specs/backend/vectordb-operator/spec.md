# backend/vectordb-operator Specification Delta

## Purpose
Extends the `backend/vectordb-operator` specification to include `pinecone` as a supported vector database provider alongside OpenSearch, Milvus, and Weaviate.

## ADDED Requirements

### Requirement: Supported vector database providers
The `VectorDBOperator` SHALL support `pinecone` as a valid provider option, routing vector indexing operations to the Pinecone outbound adapter.

#### Scenario: Pinecone provider selection
- **WHEN** a `vectordb` node is configured with `provider: "pinecone"`
- **THEN** the operator creates and delegates operations to the `PineconeAdapter` instance loaded via `VectorStoreFactory`

### Requirement: Operator metadata and provider enumeration
The `VectorDBOperator.get_metadata()` SHALL include `pinecone` in the list of valid provider values and expose the Pinecone provider configuration schema.

#### Scenario: Operator metadata provider schema
- **WHEN** `VectorDBOperator.get_metadata()` is invoked
- **THEN** the `provider` attribute includes `pinecone` in its valid values
- **AND** `provider_config.providers.pinecone` exposes the Pydantic JSON schema derived from `PineconeConfig`
