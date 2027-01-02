# Spec Delta

## MODIFIED Requirements

### Requirement: List document libraries with pagination and filtering
`GET /api/v1/document-libraries` SHALL return a list of library responses (not wrapped in a paginated envelope). Query parameters `limit` (default 100, max 1000), `offset` (default 0), and `name` (partial match) SHALL filter results. The `name` filter SHALL be a case-insensitive substring match applied before pagination.

#### Scenario: All libraries returned
- **WHEN** `GET /api/v1/document-libraries` is called with no filters
- **THEN** the response is 200 with a JSON array of `DocumentLibraryResponse` objects up to the default limit

#### Scenario: Name filter narrows results
- **WHEN** `GET /api/v1/document-libraries?name=Research` is called
- **THEN** only libraries whose name contains "Research" are returned

#### Scenario: Name filter is case-insensitive and applied before pagination
- **WHEN** `GET /api/v1/document-libraries?name=research&limit=1&offset=1` is called and more than one library name contains "research" ignoring case
- **THEN** the response contains the second matching library, not a slice of the unfiltered list

#### Scenario: Empty result returns empty array
- **WHEN** `GET /api/v1/document-libraries` is called and no libraries exist
- **THEN** the response is 200 with an empty array `[]`

### Requirement: List document sets in a library
`GET /api/v1/document-libraries/{library_id}/document-sets` SHALL return a `DocumentSetsRetrieved` response containing metadata for all document sets associated with the library, or an empty list if none are linked. For a set with stored documents, each entry's `documents` object SHALL contain `count` (total documents) and `size` (total size in bytes).

#### Scenario: Document set metadata returned for each associated set
- **WHEN** `GET /api/v1/document-libraries/{library_id}/document-sets` is called for a library with associated sets
- **THEN** the response is 200 with full metadata for each document set including document counts and `documents.size`

#### Scenario: Library with no associations returns empty array
- **WHEN** `GET /api/v1/document-libraries/{library_id}/document-sets` is called for a library with no sets
- **THEN** the response is 200 with an empty `document_sets` array

#### Scenario: documents field is null for sets with no stored documents
- **WHEN** `GET /api/v1/document-libraries/{library_id}/document-sets` includes a set with `total_documents = 0`
- **THEN** the `documents` field for that entry is `null`

#### Scenario: Unknown library returns 404
- **WHEN** `GET /api/v1/document-libraries/{unknown_id}/document-sets` is called
- **THEN** the response is 404
