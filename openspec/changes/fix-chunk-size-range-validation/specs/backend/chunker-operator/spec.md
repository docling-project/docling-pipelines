## ADDED Requirements

### Requirement: Chunk size range validation is scoped to the chunk type
The chunker validator SHALL apply the 500-5000 character `chunk_size` range only when `chunk_type` is Simple. Hybrid chunking SHALL be validated against its own 100-2048 token range, and Semantic chunking SHALL NOT range-check `chunk_size`.

#### Scenario: Hybrid chunk size below the Simple minimum
- **WHEN** the chunk type is Hybrid and the chunk size is between 100 and 499
- **THEN** validation reports no chunk size error

#### Scenario: Hybrid chunk size above the maximum
- **WHEN** the chunk type is Hybrid and the chunk size is 2049
- **THEN** validation reports that the Hybrid chunk size must be between 100 and 2048

#### Scenario: Semantic chunking ignores chunk size
- **WHEN** the chunk type is Semantic and the chunk size is outside 500-5000
- **THEN** validation reports no chunk size range error

#### Scenario: Simple chunk size out of range
- **WHEN** the chunk type is Simple and the chunk size is outside 500-5000
- **THEN** validation reports a chunk size range error
