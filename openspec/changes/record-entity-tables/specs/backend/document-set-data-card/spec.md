# Spec Delta

## ADDED Requirements

### Requirement: Entity tables of a run
The entry of a listed `entity_store` node SHALL carry a `derivative_store` whose `name` is the backend and whose `entities` hold the `name` and `path` of every entity table that the documents of the set are written to. The `path` SHALL be the table name, preceded by the schema for PostgreSQL. No host, file path or credential SHALL be recorded. For a vector index, and for a card recorded before this field existed, `entities` SHALL be null.

#### Scenario: Invoices with line items
- **WHEN** a flow curates entities for `Invoice` and `Invoice_line_items`, stores them in DuckDB and writes the documents to a set
- **THEN** the `entity_store` entry has a derivative store with name `duckdb` and the entities `entity_Invoice` and `entity_Invoice_line_items`

#### Scenario: Entities not available to the document set
- **WHEN** the documents that the set receives have no entities column
- **THEN** the `entity_store` entry is listed with an empty `entities` list

#### Scenario: Batches with different document types
- **WHEN** one batch of a run holds invoices and a later batch holds contracts
- **THEN** the run lists the tables of both batches

### Requirement: Entity store after the document set
A recorded run's `operators` SHALL also list every `entity_store` node downstream of the `document_set` node, through any number of other nodes.

#### Scenario: Entity store is the last node
- **WHEN** the flow is ingest, extract, entity curation, document set, then entity store
- **THEN** the run lists the entity store after the other operators, with its tables
