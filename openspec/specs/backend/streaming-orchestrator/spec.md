# backend/streaming-orchestrator Specification

## Purpose

Execute one event-referenced document through a saved flow's existing operators with in-memory intermediates,
isolated attempt state, and synchronous outcome signalling without creating a tracked job run.

## Requirements

### Requirement: Saved flow formats and freshness

Streaming execution SHALL load the selected saved flow for each event and support its authoring and Elyra formats.
It SHALL prepare an isolated runtime definition without modifying the saved flow. Unsupported formats and missing
flows SHALL fail explicitly before document processing.

#### Scenario: Authoring and Elyra flows execute
- **WHEN** events select equivalent saved authoring and Elyra flows
- **THEN** both flows compile and execute their configured operators without modifying the saved definitions

#### Scenario: Saved definition changes between events
- **WHEN** a flow is updated after an event completes and before the next event selects it
- **THEN** the next event loads and executes the updated definition without requiring a listener restart

#### Scenario: Flow cannot be prepared
- **WHEN** the selected flow is absent or its format is unsupported
- **THEN** processing fails before an operator runs

### Requirement: Runtime integrity without full per-event validation

Before document processing, streaming preparation SHALL convert the saved format and check a nonempty DAG, valid node
UUIDs and operator names, unique node IDs, valid edge endpoints, acyclicity via topological sort, one ingest root, and
branch/merge link consistency. These checks SHALL run independently of full flow/operator validation and SHALL NOT be
bypassed by `disable_validation`. Unknown operator names SHALL fail explicitly during execution before downstream
nodes run.

#### Scenario: Invalid executable graph
- **WHEN** a saved graph is empty or contains an invalid node ID/operator name, duplicate node identity, unknown edge
  endpoint, cycle, multiple roots, non-ingest root, or inconsistent branch/merge links
- **THEN** preparation fails before document processing rather than executing a partial graph

#### Scenario: Required operator is unavailable
- **WHEN** a flow references an operator unavailable through configured operator discovery
- **THEN** execution fails explicitly with operator context before running downstream nodes

#### Scenario: Saved validation setting does not disable integrity checks
- **WHEN** a saved flow sets `disable_validation=true` and contains a cycle or invalid edge
- **THEN** preparation fails before document processing

### Requirement: Feature-propagation preparation

Each execution preparation SHALL deep-copy the compiled flow and compute per-node `available_features` via
`FlowValidator.propagate_features_per_node()`, injecting resolved feature metadata into isolated node configurations
without modifying the input flow definition or running full operator validation.

#### Scenario: Preparation populates downstream feature metadata
- **WHEN** streaming prepares a valid saved flow
- **THEN** it computes downstream `available_features` metadata and injects it into the isolated graph node
  configurations without mutating the original flow dictionary

### Requirement: One document bound through the configured provider

Each event SHALL pass its validated `input_event` and `force_ingest=true` to `ingest_source` so the configured source
adapter binds the single file reference and forces reprocessing for both create and update operations. Stored
credentials, filters, and provider configuration SHALL be preserved, and Vault references SHALL be resolved in stored
configuration before merging literal runtime event parameters.

#### Scenario: Create and update bind the referenced document
- **WHEN** create and update events supply an `input_event`
- **THEN** each attempt passes `input_event` and `force_ingest=true` to `ingest_source` while preserving stored node
  and global configuration

#### Scenario: Runtime event parameters are not treated as secret references
- **WHEN** stored flow configuration contains Vault references and `input_event.file_reference` contains a literal or
  `vault://`-prefixed string
- **THEN** stored configuration resolves through the secret provider while runtime `params` values remain literal

### Requirement: Existing operator discovery and configuration

Streaming execution SHALL discover operators through the Python `OperatorFactory` and honor configuration precedence:
flow `global_config`, node `config`, `global_config` overrides keyed by node name, node ID, or operator type, and then
runtime `params`.

#### Scenario: Override precedence is preserved
- **WHEN** a flow defines `global_config`, node-level `config`, and overrides by operator type, node ID, and node name
- **THEN** the effective configuration applies precedence `global_config < node.config < operator type override < node ID override < node name override < runtime params`

### Requirement: Arrow table and metadata contract

Operator inputs and outputs SHALL retain the Arrow table schemas required and produced by the configured operators.
Non-branching nodes SHALL produce a single output table for downstream consumers. Branching nodes SHALL expose route
selections via `metadata["branches"][branch_id]["result_index"]` pointing to a valid integer table index.

#### Scenario: Single-table output passes downstream
- **WHEN** a non-branching operator returns one Arrow table and metadata dictionary
- **THEN** its downstream consumer receives that Arrow table

#### Scenario: Branch output metadata is inconsistent
- **WHEN** a requested route has no valid `result_index` or refers outside the branching operator's output tables
- **THEN** execution fails with `FlowExecutionFailedException` identifying the node and branch error

### Requirement: Feature metadata and output transformations

Streaming execution SHALL supply the feature metadata required by downstream operators and sinks, including
`available_features`. Configured output feature drops (`output_features_to_drop`) and renames (`updated_features`) SHALL
apply to every output table before downstream processing, preserving empty-branch table schemas on rename.

#### Scenario: Output features are dropped and renamed
- **WHEN** a node configures output feature drops or renames, including when a branch table has zero rows
- **THEN** every output table reflects the drops and renames before downstream nodes execute

### Requirement: Sequential dependency order

Operators SHALL execute sequentially in topological dependency order regardless of node list order in the flow
definition. An operator failure SHALL stop all remaining execution in that attempt.

#### Scenario: Nodes stored out of order
- **WHEN** a valid saved graph lists downstream operators before their upstream dependencies
- **THEN** upstream operators execute first and downstream nodes run only after their inputs resolve

#### Scenario: Failure stops the attempt
- **WHEN** an operator fails while other graph nodes remain pending
- **THEN** none of those pending nodes execute in that attempt

### Requirement: Branch and merge route identities

Branch output selection SHALL use the declared `branch_id` and corresponding `result_index` metadata. Multi-input
merges SHALL receive resolved inputs keyed by their declared `input_links` `link_name` values.

#### Scenario: Distinct branch outputs merge
- **WHEN** two branches produce different output tables and feed a merge
- **THEN** each branch consumes its selected table and the merge receives inputs under the saved link identities

### Requirement: Empty routes resolve independently

When a non-root node receives an empty input table (`num_rows == 0`), execution SHALL skip that node and propagate an
empty table with `COMPLETED` base metadata (and branch entries pointing to `result_index: 0` for branching nodes) so
populated sibling routes and merges continue independently.

#### Scenario: Empty branch rejoins a populated branch
- **WHEN** one branch receives zero rows and a sibling branch produces rows for their merge
- **THEN** the empty branch skips operator execution with valid route metadata while the populated sibling and merge
  complete

#### Scenario: Ingest produces no eligible rows
- **WHEN** ingestion returns an empty table and reports no failed document
- **THEN** downstream operators skip execution and the attempt completes without raising

### Requirement: Fresh attempt state and cleanup

Each attempt SHALL construct fresh operator instances and maintain an attempt-local `OutputBuffer`. On success and
failure, a `finally` block SHALL clear buffered tables and invoke `cleanup()` on every constructed operator. Cleanup
errors SHALL be logged without replacing the processing outcome or preventing cleanup of remaining operators.

#### Scenario: Attempt ends on success or failure
- **WHEN** an attempt succeeds or fails, including when an operator `cleanup()` hook raises
- **THEN** buffered tables are cleared, `cleanup()` is called for every constructed operator, and the original
  processing outcome is preserved

### Requirement: In-memory intermediates and no tracked job runs

Streaming execution SHALL hold intermediate Arrow tables in an in-memory `OutputBuffer` and SHALL NOT create jobs, job
runs, job snapshots, or batch finalization records. Explicitly configured sinks SHALL retain their persistence behavior.

#### Scenario: Sink completes without a tracked run
- **WHEN** a streaming flow executes to completion
- **THEN** intermediate tables stay in memory, configured sinks persist outputs, and no job-run history is created

### Requirement: Synchronous terminal outcome

`StreamingOrchestrator.execute()` SHALL return `None` only after all applicable operators and sinks finish. Raised
exceptions and metadata reporting failed status (`FAILED`, `COMPLETED_WITH_ERRORS`), `FAILED_DOCS_COUNT > 0`, or
non-empty `FAILED_DOCS` SHALL raise `FlowExecutionFailedException` with node context.

#### Scenario: Operator reports failure without raising
- **WHEN** ingestion or another operator returns normally with failed status or failed-document metadata
- **THEN** execution raises `FlowExecutionFailedException` rather than reporting successful completion

#### Scenario: All applicable work completes
- **WHEN** every applicable operator and sink completes without a reported failure
- **THEN** `execute()` returns `None` without returning document tables or a job-run identifier

### Requirement: Downstream lazy-fetch ingest context propagation
During streaming flow preparation, `FlowBuilder` SHALL inject non-secret `ingest_source` facts and the unresolved `flow_definition` into downstream operator configurations (matching batch orchestration) so downstream operators such as `extract_operator` can lazily fetch external or Slack attachments.

#### Scenario: Downstream extract node receives ingest_source facts in streaming mode
- **WHEN** `FlowBuilder` prepares a compiled streaming graph whose root node is `ingest_source`
- **THEN** each node's runtime config includes non-secret `ingest_source` facts and `flow_definition` without exposing resolved secret values from `ingest_source`
