# Spec Delta

## MODIFIED Requirements

### Requirement: Runtime integrity without full per-event validation

Before document processing, streaming preparation SHALL convert the saved format and check a nonempty DAG, valid node
UUIDs and operator names, unique node IDs, valid edge endpoints, acyclicity via topological sort, one ingest root, and
branch/merge link consistency. The only permitted non-ingest root SHALL be the sole node of a one-node delete flow, as
specified in "One-node vector database delete flow". These checks SHALL run independently of full flow/operator
validation and SHALL NOT be bypassed by `disable_validation`. Unknown operator names SHALL fail explicitly during
execution before downstream nodes run.

#### Scenario: Invalid executable graph
- **WHEN** a saved graph is empty or contains an invalid node ID/operator name, duplicate node identity, unknown edge
  endpoint, cycle, multiple roots, non-ingest root other than a one-node delete flow, or inconsistent branch/merge links
- **THEN** preparation fails before document processing rather than executing a partial graph

#### Scenario: Required operator is unavailable
- **WHEN** a flow references an operator unavailable through configured operator discovery
- **THEN** execution fails explicitly with operator context before running downstream nodes

#### Scenario: Saved validation setting does not disable integrity checks
- **WHEN** a saved flow sets `disable_validation=true` and contains a cycle or invalid edge
- **THEN** preparation fails before document processing

## ADDED Requirements

### Requirement: One-node vector database delete flow
Streaming preparation SHALL accept a flow whose only node is a `vectordb` node with effective `operation` `delete`, as a delete flow with that node as root. Every other flow whose root is not `ingest_source` SHALL be rejected. For a delete flow the event SHALL be passed to the root node as the `input_event` runtime parameter, and the node SHALL run on an empty input table.

#### Scenario: Delete flow prepared
- **WHEN** a saved flow holds one `vectordb` node with `operation` `delete`
- **THEN** preparation succeeds and the event's `input_event` reaches that node as a runtime parameter

#### Scenario: Vector database root in write mode
- **WHEN** a flow's only node is a `vectordb` node without `operation` `delete`
- **THEN** preparation fails with an error naming the root node and its operator

#### Scenario: Delete-mode node in a larger flow
- **WHEN** a flow has a delete-mode `vectordb` root with a downstream node, or a delete-mode `vectordb` node that is not the root
- **THEN** preparation fails before document processing

#### Scenario: Other non-ingest root
- **WHEN** a flow's root is any operator other than `ingest_source` and is not a delete-mode `vectordb` node
- **THEN** preparation fails as before this change
