## MODIFIED Requirements

### Requirement: Enrich flow with feature metadata
`POST /api/v1/validation/enrich_flow_features` SHALL accept an Elyra pipeline JSON and return an enriched copy with `available_features`, `input_features`, and `output_features` merged into each node's parameters, tolerating incomplete flows with warnings. A mandatory feature named in `output_features_to_drop` SHALL be ignored in this preview, not rejected. Strict validation and execution MUST NOT adopt this tolerance.

#### Scenario: Each node enriched with feature metadata
- **WHEN** `POST /api/v1/validation/enrich_flow_features` is called with a valid Elyra pipeline
- **THEN** the response is 200 with the input JSON enriched with `available_features`, `input_features`, and `output_features` in each node's `parameters`

#### Scenario: Partial flow tolerated (warnings-only)
- **WHEN** `POST /api/v1/validation/enrich_flow_features` is called with an incomplete flow that would only produce warnings
- **THEN** the response is 200 with feature metadata enriched for the nodes that are valid

#### Scenario: Original body not mutated
- **WHEN** `POST /api/v1/validation/enrich_flow_features` is called
- **THEN** the returned JSON is a deep copy; the original request payload is not modified in place

#### Scenario: Empty body returns 400
- **WHEN** `POST /api/v1/validation/enrich_flow_features` is called with an empty `{}`
- **THEN** the response is 400

#### Scenario: Stale mandatory output drop does not fail enrichment
- **WHEN** the endpoint is called with an `acl_operator` node whose `output_features_to_drop` contains `allowed_users`
- **THEN** the response is 200 and `allowed_users` remains in the downstream nodes' `input_features`

#### Scenario: Valid drops still apply alongside a mandatory one
- **WHEN** a node's `output_features_to_drop` contains a mandatory feature and a droppable feature
- **THEN** the droppable feature is excluded from the downstream `input_features` and the mandatory one is retained

#### Scenario: Submitted drop list is left unchanged
- **WHEN** the endpoint ignores a mandatory name in `output_features_to_drop`
- **THEN** the node's `parameters.output_features_to_drop` in the response equals the submitted list

#### Scenario: Same flow still fails strict validation
- **WHEN** the same flow is submitted to `POST /api/v1/validation/validate_flow`
- **THEN** validation fails with `MANDATORY_FEATURES_DROPPED` even though enrichment returned 200
