# Spec Delta

## Purpose

Replays dead-lettered ingest events from `${KAFKA_INPUT_TOPIC}.dlq` back to the input topic without resurrecting
content that a later event has already changed or deleted, and alerts on dead-lettered deletes.

## ADDED Requirements

### Requirement: Replay of dead-lettered ingest events
The replay consumer SHALL read the ingest dead-letter topic with its own consumer group and, for each eligible record, produce the record's value unchanged to the input topic under the original key, then commit its offset only after that delivery is confirmed. It SHALL use Kafka clients and the contracts package only and SHALL NOT import docpipe.

#### Scenario: Eligible record is replayed
- **WHEN** a dead-lettered event has no later record for the same key on the input topic
- **THEN** its value is produced unchanged to the input topic under the same key and its offset is committed after delivery

#### Scenario: Produce fails
- **WHEN** delivery to the input topic fails
- **THEN** the dead-letter offset is not committed and the record is read again

### Requirement: Placeholder records are never replayed
The replay consumer SHALL skip any record whose `x-dlq-placeholder` header is `true`. It SHALL count and log it with its coordinates and original routing key, without its raw bytes, and commit past it.

#### Scenario: Placeholder for an undecodable message
- **WHEN** the consumer reads a record with `x-dlq-placeholder` set to `true`
- **THEN** nothing is produced to the input topic, the skip is counted, and the offset is committed

### Requirement: Superseded records are dropped
Before replaying a record, the replay consumer SHALL check the input-topic partition recorded in `x-source-partition` for any record with the same key at an offset greater than `x-source-offset`. When one exists the dead-lettered record SHALL be dropped and counted, because a later event for that message already carries newer state.

#### Scenario: Create overtaken by a delete
- **WHEN** a dead-lettered `create` has a later `delete` for the same key on the input topic
- **THEN** the `create` is dropped and not replayed

#### Scenario: Edit overtaken by a later edit
- **WHEN** a dead-lettered `update` has a later record with the same key
- **THEN** the `update` is dropped

#### Scenario: No later record
- **WHEN** no later record has the key
- **THEN** the record is replayed

### Requirement: Replay is bounded and paced
The replay consumer SHALL add an `x-replay-count` header that increases on each replay and SHALL stop replaying a record whose count reaches a configured maximum, leaving it counted for operators. It SHALL pace production to a configured rate.

#### Scenario: Record keeps failing
- **WHEN** a replayed record is dead-lettered again until its `x-replay-count` reaches the maximum
- **THEN** the consumer no longer replays it and the count is exposed for alerting

#### Scenario: Large backlog
- **WHEN** many records are waiting
- **THEN** production does not exceed the configured rate

### Requirement: Dead-lettered deletes are surfaced
The replay consumer SHALL expose a metric of dead-lettered `delete` events not yet replayed and SHALL log each with its coordinates, because content for a failed delete stays searchable until it is replayed.

#### Scenario: Delete lands in the dead-letter topic
- **WHEN** a `delete` event is dead-lettered
- **THEN** the metric increases and the event is replayed like any other eligible record

#### Scenario: Delete replayed
- **WHEN** the dead-lettered delete is replayed successfully
- **THEN** the metric decreases
