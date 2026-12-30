# Spec Delta

## MODIFIED Requirements

### Requirement: Stale chunk cleanup failures are reported
When removing stale chunks of a re-ingested document fails for some chunks, the operator SHALL log a warning with the number of chunks that were not removed and SHALL still write the new chunks, except in streaming execution, where the failed cleanup SHALL fail the attempt as stated in "Idempotent replacement of a source's rows in streaming execution".

#### Scenario: Some stale chunks cannot be deleted
- **WHEN** the provider reports 2 failed deletions among the stale chunks of a re-ingested document in a batch run
- **THEN** a warning states that 2 stale chunks were not removed, and the new chunks are still written

#### Scenario: Some stale chunks cannot be deleted in streaming
- **WHEN** the provider reports failed deletions among the stale chunks of a source in streaming execution
- **THEN** the attempt fails and no success is reported, so the listener dead-letters the event

## ADDED Requirements

### Requirement: Idempotent replacement of a source's rows in streaming execution
In streaming execution, after the operator processes a source, the target SHALL contain exactly the new chunk set for that source: unchanged chunks SHALL NOT be duplicated by redelivery, changed chunks SHALL replace their predecessors, and chunks that no longer exist SHALL be removed. A failure to remove stale rows SHALL fail the attempt instead of being logged and ignored. A newly created target SHALL be ready for that cleanup without error.

#### Scenario: Same event processed twice
- **WHEN** the same event is processed twice with unchanged content
- **THEN** the row count for that source is the same after the second run and no row is duplicated

#### Scenario: Content edited
- **WHEN** a source is processed again with changed text
- **THEN** rows for the old text are gone and rows for the new text exist

#### Scenario: Stale cleanup fails
- **WHEN** removing stale rows fails in streaming execution
- **THEN** the attempt fails and no success is reported, so the listener dead-letters the event

#### Scenario: First write to a new target
- **WHEN** the target was created moments earlier by the same attempt
- **THEN** the strict cleanup succeeds without an error about an unloaded collection

### Requirement: Purge by stored selector fields
The operator SHALL support removing all rows that match a list of predicates, each a set of stored field and value pairs, from its target. It SHALL report an explicit error when the provider does not support purging or a predicate names a field the target does not store. Removing zero rows SHALL succeed, including when the target does not exist. A connection or authorization failure SHALL fail the purge and SHALL NOT be treated as an absent target.

#### Scenario: Purge by message identity
- **WHEN** a purge is requested with `channel_id` `C0123` and `message_ts` `1700000000.000100` matching three rows
- **THEN** those three rows are removed and no row of another channel or message changes

#### Scenario: Same timestamp in another channel
- **WHEN** two channels hold a row with the same `message_ts` and a purge names one channel
- **THEN** only that channel's rows are removed

#### Scenario: Selector field not stored
- **WHEN** a purge names a field the target does not store
- **THEN** the purge fails with an error naming the field

#### Scenario: Unsupported provider
- **WHEN** the configured provider has no purge implementation
- **THEN** the purge fails with an error naming the provider

#### Scenario: Target does not exist yet
- **WHEN** a purge is requested and the target collection has not been created
- **THEN** the purge succeeds with zero rows removed

#### Scenario: Server unreachable
- **WHEN** the vector database cannot be reached during a purge
- **THEN** the purge fails with a connection error instead of reporting zero rows removed

### Requirement: Purge values are validated and escaped
Before a purge value is used in a filter, the operator SHALL validate identifier-shaped values and escape all others. A `channel_id` SHALL match `^[CG][A-Z0-9]+$` and a `message_ts` SHALL be a Slack timestamp. A value that fails validation SHALL fail the purge without running any filter.

#### Scenario: Value with quote characters
- **WHEN** a purge value contains a quote or backslash
- **THEN** the value is rejected or escaped so the filter cannot match rows outside the predicate

#### Scenario: Malformed channel identifier
- **WHEN** a purge predicate carries a `channel_id` that does not match the pattern
- **THEN** the purge fails and no filter is run

### Requirement: Purge works on a collection that is not loaded
A purge on a Milvus collection SHALL load the collection before deleting, so a purge issued in a fresh process succeeds.

#### Scenario: Purge in a fresh worker
- **WHEN** a purge targets an existing collection that is not loaded in the new process
- **THEN** the collection is loaded and the matching rows are removed

### Requirement: Delete mode purges by the event reference
In streaming execution, a node configured with `operation` `delete` and `reference_scheme` `slack` SHALL derive purge predicates from the event's `file_reference`, purge the matching rows, and write nothing, needing no embeddings, feature mappings, or upstream node. A message reference yields a `channel_id` and `message_ts` predicate, a file reference a `source_id` predicate, and any other reference fails the attempt.

#### Scenario: Delete of a message
- **WHEN** the event's reference is `slack://C0123/message/1700000000.000100` and the node is in delete mode with `reference_scheme` `slack`
- **THEN** the predicate is `{"channel_id": "C0123", "message_ts": "1700000000.000100"}`, the text row and the file rows of that message are removed, and nothing is written

#### Scenario: Delete of a file
- **WHEN** the event's reference is `slack://C0123/file/F0456`
- **THEN** the predicate is `{"source_id": "slack://C0123/file/F0456"}` and only that file's rows are removed

#### Scenario: Message never indexed
- **WHEN** the event references a message with no stored rows, or the collection does not exist
- **THEN** the attempt succeeds with zero rows removed

#### Scenario: Thread or malformed reference
- **WHEN** the reference is a thread reference or does not parse
- **THEN** the attempt fails and no filter is run

#### Scenario: Purge fails
- **WHEN** the purge fails, including a connection error
- **THEN** the attempt fails so the listener dead-letters the event

#### Scenario: Edit followed by update
- **WHEN** a message with a text row and a file row is edited to drop the file, and the delete flow runs before the update is ingested
- **THEN** the old text and file rows are removed first and only the edited text row exists after the ingest flow writes it

#### Scenario: Write mode does not purge by message
- **WHEN** a node without `operation` writes the rows of one source
- **THEN** it removes only that source's stale rows and no other rows of the same message

### Requirement: Race-safe target creation
When two operator instances, possibly in different processes, create the same absent target at the same time, both SHALL complete successfully and exactly one target SHALL exist afterward with the expected schema. A creation conflict SHALL NOT be reported as a document failure. A Milvus target SHALL be loaded for use immediately after creation, and an instance that lost the race SHALL wait a bounded time for the winner's target to become usable before validating it.

#### Scenario: Concurrent first writes
- **WHEN** two workers receive their first event for the same collection at the same moment
- **THEN** one creates the collection, the other treats the existing collection as ready after validating its schema, and both write their documents

#### Scenario: Winner is still building the collection
- **WHEN** the losing worker finds the collection present but not yet loaded
- **THEN** it waits within a bounded time, then validates and writes, and fails the attempt if the collection never becomes usable

#### Scenario: Existing target with incompatible schema
- **WHEN** a concurrent creator produced a collection whose schema is incompatible
- **THEN** the second worker fails the batch with the schema validation error

#### Scenario: Losing worker never drops the collection
- **WHEN** a worker did not create the collection and a later step fails
- **THEN** the worker does not drop the collection
