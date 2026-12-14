# Spec Delta

## ADDED Requirements

### Requirement: Resolved target name validation
When a vector database target name (index or collection) is produced by event placeholder resolution, the operator SHALL validate the resolved name against its provider's naming rules before connecting or writing. For Milvus the rule is a letter or underscore followed by letters, digits, or underscores, up to 255 characters. Save-time validation SHALL accept a name that contains an unresolved event placeholder. An invalid resolved name SHALL fail the attempt without writing to any other target.

#### Scenario: Valid resolved name
- **WHEN** a placeholder resolves to a name that satisfies the provider's rules
- **THEN** the operator writes only to that target

#### Scenario: Invalid resolved name
- **WHEN** a placeholder resolves to a name the provider rejects
- **THEN** the attempt fails, nothing is written, and the error names the invalid value

#### Scenario: Flow saved with a placeholder name
- **WHEN** a flow whose target name contains `{{event.channel_id}}` is validated at save time
- **THEN** validation accepts the unresolved name and defers name checks to runtime

### Requirement: Race-safe target creation
When two operator instances, possibly in different processes, create the same absent target at the same time, both SHALL complete successfully and exactly one target SHALL exist afterward with the expected schema. A creation conflict SHALL NOT be reported as a document failure. A Milvus target SHALL be loaded for use immediately after creation, and an instance that lost the race SHALL wait a bounded time for the winner's target to become usable before validating it.

#### Scenario: Concurrent first writes
- **WHEN** two workers receive their first event for the same channel at the same moment
- **THEN** one creates the collection, the other treats the already-existing collection as ready after validating its schema, and both write their documents

#### Scenario: Winner is still building the collection
- **WHEN** the losing worker finds the collection present but not yet loaded
- **THEN** it waits within a bounded time, then validates and writes, and fails the attempt for retry if the collection never becomes usable

#### Scenario: Existing target with incompatible schema
- **WHEN** a concurrent creator produced a collection whose schema is incompatible
- **THEN** the second worker fails the batch with the schema validation error
