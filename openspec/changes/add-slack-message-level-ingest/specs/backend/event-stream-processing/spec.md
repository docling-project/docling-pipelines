# Spec Delta

## MODIFIED Requirements

### Requirement: Existing event contract and direct routing

The listener SHALL retain the existing five-field `InputEvent` contract, whose `operation` is `create`, `update`, or
`delete`, and its JSON Schema validation. `EventDispatchService` SHALL resolve routing keys case-insensitively through
`EventMappingService`, load and compile the mapped saved flow from `FlowService`, and invoke
`StreamingOrchestrator.execute()` in process for `create` and `update` events. Event execution SHALL NOT require
`DOCPIPE_API_BASE_URL`, submit an HTTP job run, or interpret a job-run response.

#### Scenario: Mapping dispatches directly in process
- **WHEN** a valid event maps to a saved authoring or Elyra flow
- **THEN** its mapped saved flow executes synchronously in process without an HTTP job-run submission

#### Scenario: API URL is absent
- **WHEN** event streaming runs without `DOCPIPE_API_BASE_URL`
- **THEN** file events execute directly in process without an API URL dependency

## ADDED Requirements

### Requirement: Delete events purge indexed content
A `delete` event SHALL remove the content it references from every vector database target of the mapped flow, resolved with the same event-derived configuration as other events. A delete event SHALL NOT run ingestion, extraction, chunking, or embedding. Purging content that is already absent SHALL succeed.

#### Scenario: Delete of indexed content
- **WHEN** a `delete` event references content that was previously indexed
- **THEN** its stored rows are removed from the flow's vector database target and the event is committed

#### Scenario: Repeated or early delete
- **WHEN** a `delete` event references content that is not indexed
- **THEN** the attempt succeeds and writes nothing

#### Scenario: Target cannot purge
- **WHEN** the flow's vector database provider does not support purging by source
- **THEN** the attempt fails with an error naming the provider and follows the normal retry and dead-letter path

### Requirement: Update events reconcile a message's stored rows
An `update` event that references a Slack message SHALL first remove every stored row of that message (all rows sharing its `message_ts`) from the flow's vector database targets, resolved with the same event-derived configuration, and then run the flow so the message's current text and files are indexed. A message whose edit leaves no ingestible content SHALL end with no stored rows, even though the flow produces zero rows for it.

#### Scenario: File removed from a message
- **WHEN** a message with a text row and one file row is edited to remove the file and an `update` event is processed
- **THEN** the file row is gone and the text row reflects the edited text

#### Scenario: Edit leaves no content
- **WHEN** a message is edited so that nothing ingestible remains and an `update` event is processed
- **THEN** all rows of that message are removed and the attempt succeeds

#### Scenario: Update on a never-indexed message
- **WHEN** an `update` event references a message with no stored rows
- **THEN** the removal step removes nothing and the flow indexes the message

#### Scenario: Failure after removal
- **WHEN** the flow fails after the removal step succeeded
- **THEN** the attempt fails and is retried, and the repeated attempt leaves the message fully indexed or fully absent, never partially duplicated

### Requirement: Flows without a purgeable target reject delete events
A `delete` event routed to a flow that has no vector database node SHALL fail the attempt with an explicit error rather than succeeding silently.

#### Scenario: Flow has no vector database node
- **WHEN** a `delete` event maps to a flow with no vector database node
- **THEN** the attempt fails and the error names the flow
