# backend/ingest-source-operator

## ADDED Requirements

### Requirement: File size of each document

The ingest output table SHALL have a `size` column of type `int64` with the file size in bytes as the source reports it. The value SHALL be null when the source reports no size or a size of 0. A document SHALL NOT be removed from the flow because its size is null.

#### Scenario: Source reports the size
- **WHEN** a file of 2270 bytes is ingested from the filesystem
- **THEN** its `size` is 2270

#### Scenario: Source does not know the size
- **WHEN** a source reports a size of 0 or none for a document
- **THEN** its `size` is null and the next operators receive the document

#### Scenario: No size is known in the whole run
- **WHEN** no document of a run has a known size
- **THEN** the `size` column still has the type `int64`

#### Scenario: Total size of a document set
- **WHEN** a flow writes ingested documents to a document set
- **THEN** the total size of the set is the sum of the known sizes
