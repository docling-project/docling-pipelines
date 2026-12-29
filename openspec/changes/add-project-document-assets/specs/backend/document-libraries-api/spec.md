# Spec Delta

## ADDED Requirements

### Requirement: A library can belong to a project
`POST` and `PATCH /api/v1/document-libraries` SHALL accept an optional `container_id`, the UUID of a project. Every library response SHALL contain `container_id`, which is null for a library without a project. A malformed value SHALL return 400.

#### Scenario: Library created in a project
- **WHEN** a library is created with a `container_id`
- **THEN** the response and later reads contain that `container_id`

#### Scenario: Existing library moved into a project
- **WHEN** a library without a project gets a PATCH with a `container_id`
- **THEN** it belongs to that project and its other fields are unchanged

### Requirement: List the libraries of a project
`GET /api/v1/document-libraries` SHALL accept an optional `container_id` and then return only the libraries of that project. `limit` and `offset` SHALL apply to the filtered list.

#### Scenario: Libraries of other projects left out
- **WHEN** the list is requested with the `container_id` of one project
- **THEN** libraries of other projects and libraries without a project are not returned

#### Scenario: Malformed project ID returns 400
- **WHEN** the list is requested with `container_id=not-a-uuid`
- **THEN** the response is 400
