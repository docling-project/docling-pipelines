# Spec Delta

## ADDED Requirements

### Requirement: List the document sets of a project
`GET /api/v1/document-sets` SHALL accept an optional `container_id`, the UUID of a project, and then return only the sets whose data card names at least one current flow of that project. `limit` and `offset` SHALL apply to the filtered list. A malformed value SHALL return 400.

#### Scenario: Set written by a flow of the project
- **WHEN** a flow of the project has written a document set and the list is requested with that project
- **THEN** the set is returned

#### Scenario: Set written by flows of two projects
- **WHEN** flows of two projects have written the same document set
- **THEN** the set is returned for both projects

#### Scenario: Set without a flow in the project
- **WHEN** a set has no data card, or its card names only flows of other projects
- **THEN** it is not returned for the project
