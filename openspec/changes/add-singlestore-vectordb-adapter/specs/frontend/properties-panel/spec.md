# frontend/properties-panel Specification

## Purpose

Extends the VectorDB properties panel to support the SingleStore vector database provider (`singlestore`).

## MODIFIED Requirements

### Requirement: VectorDB feature mapping and backend configuration
The VectorDB custom panel SHALL support database backend selection (OpenSearch / Milvus / SingleStore), index/collection/table naming, Milvus Lite binary vector restriction warnings, similarity metric selection including binary metrics (`HAMMING`, `JACCARD`) for Milvus and vector distance metrics (`DOT_PRODUCT`, `EUCLIDEAN_DISTANCE`) for SingleStore, and a feature mapping tearsheet that manages embeddings-to-field bindings and calls the feature enrichment endpoint.

#### Scenario: Backend selection displays relevant configuration fields
- **WHEN** the user selects "OpenSearch" or "Milvus" as the vector database provider
- **THEN** provider-specific connection and index settings are displayed

#### Scenario: Feature mapping tearsheet manages embedding field bindings
- **WHEN** the user opens the feature mapping tearsheet
- **THEN** upstream embedding features and document metadata can be mapped to vector database payload fields

#### Scenario: Binary similarity metric selection for binary embeddings
- **WHEN** the user configures a Milvus vector database with an upstream `vector_binary` feature
- **THEN** binary similarity metrics (`HAMMING`, `JACCARD`) are available in the similarity metric selection dropdown with localized descriptive labels

#### Scenario: Milvus Lite binary vector restriction warning
- **WHEN** the user selects `auth_type: "lite"` in Milvus provider configuration and an upstream node provides `vector_binary` features
- **THEN** an inline warning notification is displayed in the properties panel explaining that Milvus Lite does not support binary vectors

#### Scenario: OpenSearch binary vector restriction warning
- **WHEN** the user selects OpenSearch provider configuration and an upstream node provides `vector_binary` features
- **THEN** an inline warning notification is displayed in the properties panel explaining that OpenSearch does not support binary vectors

#### Scenario: SingleStore provider selection
- **WHEN** the user selects `singlestore` as the vector database provider in the VectorDB node properties panel
- **THEN** the panel renders SingleStore connection controls for Host, Port (default 3306), Database, Table Name, User, Password, SSL mode, and Index options

#### Scenario: SingleStore connection validation gates tearsheet
- **WHEN** required connection fields (`database` or `table_name`) are empty or invalid
- **THEN** the panel displays inline validation errors and prevents opening the feature mapping tearsheet until valid connection parameters are entered

#### Scenario: SingleStore feature mapping tearsheet
- **WHEN** the user opens the feature mapping tearsheet for a SingleStore node
- **THEN** the tearsheet displays available database tables, column type mappings, vector dimension indicators, and distance metrics (`DOT_PRODUCT`, `EUCLIDEAN_DISTANCE`)
