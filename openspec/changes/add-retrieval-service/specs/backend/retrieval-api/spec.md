# Spec Delta

## Purpose

The HTTP contract of the retrieval service: synchronous and asynchronous search over a document set or a document library, result polling, liveness and readiness probes, the feature gate, queue and result limits, roles, and error behaviour. The request and response shape is compatible with the `retrieval-v2` query API. Which stores are searched, and how, is defined by `backend/retrieval-engine`.

## ADDED Requirements

### Requirement: Synchronous search
The service SHALL accept `POST /v1/retrieval/search` and `POST /v1/retrieval/advanced/search` with a JSON body holding a non-blank `query` (length bounded between 1 and 2,048 characters) and exactly one target: `document_library_id`, `document_set_id`, or `asset_id` with `asset_type` of `document_library` or `document_set`. It SHALL return `200` with a `QueryResponse`. Optional fields are `disable_cache`, and `search_config` (alias `searchConfig`), which holds `limit`.

#### Scenario: Successful search
- **WHEN** an authenticated viewer posts a valid query for an existing document library
- **THEN** the service returns `200` with `request_id`, `results`, `status`, and `execution_time`

#### Scenario: Alias path
- **WHEN** the same body is posted to `/v1/retrieval/advanced/search`
- **THEN** the response is the same as for `/v1/retrieval/search`

#### Scenario: Unknown target
- **WHEN** the target library or document set does not exist
- **THEN** the service returns `404`

#### Scenario: Invalid request
- **WHEN** the query is blank, no target is given, or more than one target is given
- **THEN** the service returns `400`

#### Scenario: Limit bounds
- **WHEN** `search_config.limit` is below 1 or above 100
- **THEN** the service returns `400`, and when it is omitted `retrieval.default_limit` applies

### Requirement: Compatibility fields are ignored
The search routes SHALL accept `container_id`, `container_type`, `search_inference_config`, and `evaluate` and SHALL ignore them. Unknown additional fields SHALL be ignored.

#### Scenario: Ignored compatibility fields
- **WHEN** the body includes `container_id`, `container_type`, `search_inference_config`, or `evaluate`
- **THEN** the request is processed as if they were absent

### Requirement: Asynchronous submit and poll
The service SHALL accept `POST /v2/retrieval/search` and `POST /v2/retrieval/advanced/search` with the same body as the synchronous route and return `202` with `query_id` (a UUID) and `status` `pending`. It SHALL accept `GET /v2/retrieval/search/result/{query_id}` and `GET /v2/retrieval/advanced/search/result/{query_id}` and return `202` while pending, `200` with the `QueryResponse` when done, `500` with a generic error when the job failed, and `404` when the id is unknown or expired.

#### Scenario: Submit
- **WHEN** a viewer submits a valid query
- **THEN** the service returns `202` with a `query_id` and status `pending`

#### Scenario: Poll pending and done
- **WHEN** the owner polls a running job, then polls again after it finished
- **THEN** the first poll returns `202` and the second returns `200` with the `QueryResponse`

#### Scenario: Failed job
- **WHEN** the owner polls a job that failed
- **THEN** the service returns `500` with a generic message that contains no host, path, credential, or driver text

#### Scenario: Another user's job
- **WHEN** a user polls a `query_id` submitted by a different user
- **THEN** the service returns `404`

### Requirement: Async job bounds
The service SHALL discard a finished job 900 seconds after completion, retain at most 2,048 finished jobs, and reject a submission with `503` when 100 jobs are pending.

#### Scenario: Expired result
- **WHEN** a client polls a `query_id` more than 900 seconds after the job finished
- **THEN** the service returns `404`

#### Scenario: Full queue
- **WHEN** 100 jobs are pending and a new query is submitted
- **THEN** the service returns `503` and starts no search

### Requirement: Feature gate
Retrieval SHALL be disabled by default. While `retrieval.enabled` is false, every search and polling route SHALL return `503` with error code `retrieval_disabled`, `/v2/retrieval/healthz` SHALL return `200`, and `/v2/retrieval/readyz` SHALL return `503`. An invalid `retrieval` configuration SHALL keep retrieval disabled in the same way.

#### Scenario: Disabled search
- **WHEN** `retrieval.enabled` is false and a client posts a search
- **THEN** the service returns `503` with error code `retrieval_disabled`

#### Scenario: Invalid configuration
- **WHEN** `retrieval.enabled` is true but a vector store block is malformed
- **THEN** search routes return `503` and `/v2/retrieval/readyz` returns `503`

### Requirement: Probes
`GET /v2/retrieval/healthz` SHALL return `200` with `{"status": "ok"}` whenever the process runs. `GET /v2/retrieval/readyz` SHALL return `200` only when retrieval is enabled and fully initialized, and `503` otherwise. Neither SHALL require authentication.

#### Scenario: Liveness
- **WHEN** a client calls `/v2/retrieval/healthz` without credentials
- **THEN** the service returns `200` with `{"status": "ok"}`

#### Scenario: Readiness before initialization
- **WHEN** retrieval is enabled but not yet initialized
- **THEN** `/v2/retrieval/readyz` returns `503`

### Requirement: Query response
A `QueryResponse` SHALL contain `request_id`, `generated_text` (null when no answer was produced), `results`, `additional_info`, `status` (`success`, `partial`, or `error`), and `execution_time` in whole milliseconds. Each vector result SHALL have `source` `vector`, a `data` list of hits with `document_id`, `document_name`, `text`, and `score`, and `metadata` with the `document_set_id`. Other result sources are defined by later capabilities.

#### Scenario: Required fields
- **WHEN** any search completes
- **THEN** the body has a non-empty `request_id` and a non-negative integer `execution_time`

### Requirement: Responses disclose no infrastructure
Responses SHALL NOT contain connection settings, store names, index or collection names, or driver error text. `additional_info` SHALL carry only generic note codes.

#### Scenario: Notes are generic
- **WHEN** a store is skipped or fails
- **THEN** `additional_info` holds a note code such as `connection_not_configured` and no store, host, or path

#### Scenario: Unexpected failure
- **WHEN** a synchronous search fails for any reason other than an unknown target
- **THEN** the service returns `500` with a generic message, and neither the response nor the log holds the error text

#### Scenario: Partial status
- **WHEN** at least one store succeeded and at least one was skipped or failed
- **THEN** `status` is `partial` and the successful results are returned

#### Scenario: Notes that leave nothing out
- **WHEN** every store that could be searched succeeded and the only notes are `no_vector_store` or `embedding_conflict`
- **THEN** `status` is `success`

#### Scenario: All stores failed
- **WHEN** every attempted store failed
- **THEN** `status` is `error`, `results` is empty, and the HTTP status is still `200` on the synchronous route

#### Scenario: Zero stores attempted and stores skipped
- **WHEN** zero stores are attempted and all candidate stores are skipped
- **THEN** `status` is `partial`, `results` is empty, `additional_info` carries `no_stores_attempted`, and the response is not cached

#### Scenario: Empty library
- **WHEN** a document library contains no document sets or no derivative stores
- **THEN** `status` is `success`, `results` is empty, and `additional_info` carries `no_stores_found`

### Requirement: Authentication and role
Every search and polling route SHALL require authentication and at least the `viewer` role, declared on the route itself, because the routes are outside `/api/v1`. Only the two probes SHALL be open. The service SHALL pass the caller's identity to the engine for ACL filtering. It SHALL NOT provide per-library or per-document-set authorization: any viewer may query any library or document set.

#### Scenario: Viewer may search and poll
- **WHEN** a caller holding only the `viewer` role searches and polls their own job
- **THEN** the requests are processed and the service does not return `403`

#### Scenario: Unauthenticated search
- **WHEN** authentication is enabled and a client calls a search or polling route without a valid token
- **THEN** the service returns `401` and no store is queried

#### Scenario: Authentication disabled
- **WHEN** authentication is disabled and a client searches without credentials
- **THEN** the request is processed with the reserved local principal as the caller

#### Scenario: Any viewer may query any library
- **WHEN** a viewer queries a library created by another user
- **THEN** the request is processed

### Requirement: Routes are not shadowed
The retrieval routes SHALL be reachable on the API service and SHALL NOT be handled by the `/api/{path}` proxy or the `/ui/{path}` single-page-app fallback.

#### Scenario: Route reachable
- **WHEN** a client posts to `/v1/retrieval/search` on the API service
- **THEN** the retrieval handler responds, not the proxy or the UI fallback
