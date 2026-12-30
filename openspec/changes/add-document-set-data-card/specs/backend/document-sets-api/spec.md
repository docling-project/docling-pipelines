# Spec Delta

## ADDED Requirements

### Requirement: Get document set data card
`GET /api/v1/document-sets/{document_set_id}/data-card` SHALL return the data card of the document set as a `DataCardResponse` with status 200. A document set that has no card SHALL return 200 with every descriptive field null and `flows` empty. An unknown `document_set_id` SHALL return 404. An invalid UUID format SHALL return 400.

#### Scenario: Card returned
- **WHEN** `GET /api/v1/document-sets/{document_set_id}/data-card` is called for a document set that has recorded runs
- **THEN** the response is 200 with the descriptive fields and the `flows` list of the card

#### Scenario: Document set without a card
- **WHEN** the endpoint is called for a document set that no run has written to
- **THEN** the response is 200, every descriptive field is null, and `flows` is an empty list

#### Scenario: Unknown ID returns 404
- **WHEN** the endpoint is called with an unknown document set ID
- **THEN** the response is 404

#### Scenario: Malformed UUID returns 400
- **WHEN** `GET /api/v1/document-sets/not-a-uuid/data-card` is called
- **THEN** the response is 400

### Requirement: Flow names refreshed on read
When a flow listed in the card still exists, `GET .../data-card` SHALL return its current flow name in place of the name recorded at run time. When the flow no longer exists, or the flow lookup fails, the recorded name SHALL be returned and the request SHALL still succeed. Reading SHALL NOT modify the stored card.

#### Scenario: Flow renamed
- **WHEN** a flow recorded as `old-name` has since been renamed to `new-name` and the card is read
- **THEN** the response shows `new-name` and the stored card still holds `old-name`

#### Scenario: Flow deleted
- **WHEN** a flow listed in the card has been deleted
- **THEN** the response shows the name recorded at run time

### Requirement: Update document set data card descriptive fields
`PATCH /api/v1/document-sets/{document_set_id}/data-card` SHALL update `purpose`, `summary`, `curator`, `language`, `collection_criteria`, and `propagate_source_acls`. A field that is omitted SHALL be left unchanged. An explicit null SHALL clear `purpose`, `summary`, `curator`, `language`, or `collection_criteria`. On success, the response SHALL be 200 with the complete updated `DataCardResponse` (including refreshed flow names). An unknown `document_set_id` SHALL return 404.

#### Scenario: Purpose updated, rest unchanged
- **WHEN** the endpoint is called with only `{"purpose": "Support knowledge base"}`
- **THEN** the response is 200, `purpose` is updated, and every other field including `flows` is unchanged

#### Scenario: Descriptive field cleared
- **WHEN** the endpoint is called with `{"summary": null}` and the card holds a summary
- **THEN** the response is 200, `summary` is null, and every field not in the body is unchanged

#### Scenario: Cleared language is detected again
- **WHEN** `language` is cleared through the endpoint and a later run with a detected language is recorded
- **THEN** the card takes the detected language

#### Scenario: Card created on first update
- **WHEN** the endpoint is called for a document set that has no card
- **THEN** the response is 200 with a card holding the supplied fields and an empty `flows` list

#### Scenario: Unknown ID returns 404
- **WHEN** the endpoint is called with an unknown document set ID
- **THEN** the response is 404

#### Scenario: Survives later runs
- **WHEN** `purpose` is set through the endpoint and a later pipeline run records itself
- **THEN** the card still holds the `purpose` that was set

### Requirement: Access-control flag cannot be lowered or cleared by update
`PATCH` SHALL accept `propagate_source_acls` only as true or false. A true value SHALL always be accepted. A false value SHALL be accepted when the stored value is null or false. A null value SHALL be rejected with 400, and lowering a stored true to false SHALL be rejected with 409, with the card unchanged. This is the same never-lower rule that applies when a run is recorded.

#### Scenario: Declaring a legacy set unprotected
- **WHEN** the stored `propagate_source_acls` is null and the endpoint is called with `{"propagate_source_acls": false}`
- **THEN** the response is 200 and the value is false

#### Scenario: Protection raised
- **WHEN** the stored value is false and the endpoint is called with `{"propagate_source_acls": true}`
- **THEN** the response is 200 and the value is true

#### Scenario: Lowering refused
- **WHEN** the stored value is true and the endpoint is called with `{"propagate_source_acls": false}`
- **THEN** the response is 409 and the stored value is still true

#### Scenario: Clearing refused
- **WHEN** the endpoint is called with `{"propagate_source_acls": null}`
- **THEN** the response is 400 and the stored value is unchanged

### Requirement: Data card updates are audited
Every `PATCH` of a data card that reaches the update, that is one that passed request validation and the `editor` role check, SHALL be written to the audit log with the caller's username, the action `document_set.data_card.update`, and the document set ID as target. A success SHALL be logged as `success`. A failure such as 404 SHALL be logged as `failed` with its status code. The audit entry SHALL NOT contain any field value from the request body.

#### Scenario: Successful update audited
- **WHEN** an editor updates `purpose` through the endpoint
- **THEN** an audit entry records the user, `document_set.data_card.update`, the document set ID, and the outcome `success`

#### Scenario: Unknown ID audited
- **WHEN** the endpoint is called with an unknown document set ID
- **THEN** the response is 404 and an audit entry records the outcome `failed` with status 404

#### Scenario: Refused lowering audited
- **WHEN** an editor sets `propagate_source_acls` to false on a card where it is true
- **THEN** the response is 409 and an audit entry records the outcome `failed` with status 409

#### Scenario: Rejected before the update is not audited by this entry
- **WHEN** the endpoint is called with an unknown field, or by a caller without the `editor` role
- **THEN** the response is 400 or 403 and no `document_set.data_card.update` entry is written

#### Scenario: Field values not logged
- **WHEN** an editor updates `purpose` with the text `confidential note`
- **THEN** the audit entry does not contain `confidential note`

### Requirement: Data card flows are read-only over the API
The update endpoint SHALL NOT accept the `flows` section or any other unknown field. A request body that contains one SHALL return 400 and change nothing.

#### Scenario: Flows rejected
- **WHEN** the endpoint is called with a body that contains `flows`
- **THEN** the response is 400 and the stored card is unchanged

#### Scenario: Unknown field rejected
- **WHEN** the endpoint is called with a body that contains a field the card does not define
- **THEN** the response is 400 and the stored card is unchanged

### Requirement: Data card field limits
The request SHALL reject values that exceed these limits with status 400: `purpose`, `summary`, and `collection_criteria` up to 10000 characters each, `language` up to 64 characters, and `curator.id` and `curator.type` up to 256 characters each.

#### Scenario: Overlong purpose
- **WHEN** the endpoint is called with a `purpose` longer than 10000 characters
- **THEN** the response is 400 and the stored card is unchanged

### Requirement: Existing document set responses unchanged
Adding the data card routes SHALL NOT change the request or response shape of any existing document set route. `DocumentSetResponse` SHALL NOT include the data card.

#### Scenario: Get document set unchanged
- **WHEN** `GET /api/v1/document-sets/{document_set_id}` is called for a set that has a card
- **THEN** the response has the same fields as before and does not contain `data_card`

### Requirement: Data card roles
`GET /api/v1/document-sets/{document_set_id}/data-card` SHALL be available to every authenticated role, including `viewer`. `PATCH /api/v1/document-sets/{document_set_id}/data-card` SHALL require the `editor` role. When authentication is enabled and no valid session is sent, both routes SHALL return 401.

#### Scenario: Viewer reads the card
- **WHEN** a caller with only the `viewer` role reads the data card of a document set
- **THEN** the response is 200

#### Scenario: Viewer cannot update the card
- **WHEN** a caller with only the `viewer` role calls `PATCH .../data-card`
- **THEN** the response is 403 and the stored card is unchanged

#### Scenario: Editor updates the card
- **WHEN** a caller with the `editor` role calls `PATCH .../data-card` with `{"purpose": "Support knowledge base"}`
- **THEN** the response is 200 and `purpose` is updated

#### Scenario: Unauthenticated caller
- **WHEN** authentication is enabled and a caller sends no session to either route
- **THEN** the response is 401
