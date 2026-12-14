# Spec Delta

## MODIFIED Requirements

### Requirement: Stale chunk cleanup failures are reported
When removing stale chunks of a re-ingested document fails for some chunks, the operator SHALL log a warning with the number of chunks that were not removed and SHALL still write the new chunks, except in streaming execution, where the failed cleanup SHALL fail the attempt as stated in "Idempotent replacement of a source's rows in streaming execution".

#### Scenario: Some stale chunks cannot be deleted
- **WHEN** the provider reports 2 failed deletions among the stale chunks of a re-ingested document in a batch run
- **THEN** a warning states that 2 stale chunks were not removed, and the new chunks are still written

#### Scenario: Some stale chunks cannot be deleted in streaming
- **WHEN** the provider reports failed deletions among the stale chunks of a source in streaming execution
- **THEN** the attempt fails so the event is retried, and the new chunks are not reported as a success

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
- **THEN** the attempt fails so the event is retried, and no success is reported

#### Scenario: First write to a new target
- **WHEN** the target was created moments earlier by the same attempt
- **THEN** the strict cleanup succeeds without an error about an unloaded collection

### Requirement: Purge by source selector
The operator SHALL support removing all rows that match a source selector, a stored field and a value, from its target, and SHALL report an explicit error when the provider does not support it or the target lacks the selector field. Removing zero rows SHALL succeed, including when the target does not exist. A connection or authorization failure SHALL fail the purge and SHALL NOT be treated as an absent target. The selector value SHALL be validated and escaped before it is used in a filter.

#### Scenario: Purge by message timestamp
- **WHEN** a purge is requested with field `message_ts` and a value present on three rows
- **THEN** those three rows are removed and no other row changes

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

#### Scenario: Selector value with quote characters
- **WHEN** the selector value contains a quote or backslash
- **THEN** the value is rejected or escaped so the filter cannot match rows outside the selector

### Requirement: Purge works on a collection that is not loaded
A purge on a Milvus collection SHALL load the collection before deleting, so a purge issued in a fresh process succeeds.

#### Scenario: Purge in a fresh worker
- **WHEN** a purge targets an existing collection that is not loaded in the new process
- **THEN** the collection is loaded and the matching rows are removed
