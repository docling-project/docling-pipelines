## ADDED Requirements

### Requirement: Candidate Record Schema
Each product increment candidate SHALL be recorded with an id, title, target user, problem, evidence references, success metric, risk, effort, scope-fit and status.

#### Scenario: Complete record is accepted
- **WHEN** a candidate includes all required fields, including at least one evidence reference
- **THEN** the record is valid and its status is `verified`

#### Scenario: Missing required field
- **WHEN** a candidate lacks evidence, a target user or a success metric
- **THEN** its status is `unverified`
- **AND** it is excluded from ranking

### Requirement: Evidence Gate
A candidate SHALL be eligible for ranking only if its evidence references point to files or revisions that exist in the verified repository.

#### Scenario: Unverifiable evidence
- **WHEN** an evidence reference cannot be found in the checked-out repository
- **THEN** the candidate is marked `unverified`

#### Scenario: Recalled memory alone
- **WHEN** a candidate cites only recalled memory entries
- **THEN** the memory is treated as untrusted and the candidate is marked `unverified`

### Requirement: Scope Guard
A candidate that changes scope, public contracts, data schemas or cross-project dependencies SHALL be marked `deferred` and MUST NOT be selected.

#### Scenario: Breaking contract change
- **WHEN** a candidate requires a breaking contract change or schema migration
- **THEN** its status is `deferred`
- **AND** it is not ranked

#### Scenario: Cross-project coupling
- **WHEN** a candidate requires coupling to another project
- **THEN** its status is `deferred`

### Requirement: Deterministic Selection Rubric
The system SHALL score each `verified` candidate on value, risk and effort and SHALL select at most 2 candidates.

#### Scenario: Ranking with ties
- **WHEN** two verified candidates have equal total scores
- **THEN** the one with lower risk ranks first
- **AND** if risk is equal, the one with lower effort ranks first

#### Scenario: More than two verified candidates
- **WHEN** three or more candidates are `verified`
- **THEN** only the top 2 receive status `selected`

#### Scenario: No verified candidates
- **WHEN** no candidate has status `verified`
- **THEN** no candidate is selected
- **AND** the reason is recorded

### Requirement: Documentation-Only Increment
The increment SHALL consist only of documentation under `openspec/` and MUST NOT modify product code, public interfaces, data schemas or dependencies.

#### Scenario: Change footprint check
- **WHEN** the change is reviewed
- **THEN** all added files are under `openspec/`
- **AND** no runtime dependency is added

#### Scenario: Strict validation
- **WHEN** `openspec validate --strict` is run on the change
- **THEN** it reports zero errors and zero requirement-length warnings
