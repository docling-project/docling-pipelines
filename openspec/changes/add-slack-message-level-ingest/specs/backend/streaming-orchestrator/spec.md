# Spec Delta

## MODIFIED Requirements

### Requirement: Empty routes resolve independently
When a non-root node receives an empty input table (`num_rows == 0`), execution SHALL skip that node and propagate an empty table with `COMPLETED` base metadata, and branch entries pointing to `result_index: 0` for branching nodes, so populated sibling routes and merges continue independently. An operator class that sets `run_on_empty_input` to true SHALL instead run on the empty table, and the table, including its schema metadata, SHALL reach it unchanged by the skipped nodes before it.

#### Scenario: Empty branch rejoins a populated branch
- **WHEN** one branch receives zero rows and a sibling branch produces rows for their merge
- **THEN** the empty branch skips operator execution with valid route metadata while the populated sibling and merge complete

#### Scenario: Ingest produces no eligible rows
- **WHEN** ingestion returns an empty table and reports no failed document
- **THEN** downstream operators skip execution and the attempt completes without raising

#### Scenario: Operator flagged to run on empty input
- **WHEN** ingestion returns an empty table whose schema metadata carries purge predicates and the vector database node sets `run_on_empty_input`
- **THEN** the extract, chunker, and embeddings nodes are skipped, the vector database node runs on the empty table with its metadata intact, and the attempt completes

#### Scenario: Flag not set
- **WHEN** an operator class does not set `run_on_empty_input`
- **THEN** it is skipped on an empty table exactly as before
