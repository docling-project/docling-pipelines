# Proposal

## Why

Issue datasift-tracker#6511 asks that a flow designer cannot drop the ACL column. `SQLFilterOperator` already rejects
dropping `allowed_users`, but the operator's Output features tab still lets the designer untick it, because the
`allowed_users` feature published by `ACLOperator` lacks the `mandatory` tag that the Output tab and output-drop
validation key off. `chunked_content` carries the tag and is already locked.

Adding the tag has a side effect: flows already saved with `output_features_to_drop: ["allowed_users"]` make
`POST /api/v1/validation/enrich_flow_features` fail with HTTP 400 (it returned 200 before). `Canvas.tsx` then replaces
the whole feature map with `{}`, so the Output tab shows nothing for those flows. The failure is shared with any
mandatory feature, but this change newly exposes it for saved ACL flows.

## What Changes

- Tag the `allowed_users` feature in `ACLOperator.get_metadata()` with `mandatory`. The existing Output tab then shows
  it checked and disabled.
- Make enrichment, and only enrichment, ignore mandatory names in `output_features_to_drop`: the endpoint returns 200,
  keeps the mandatory feature in the downstream preview, still applies the other drops, and leaves the saved drop list
  untouched. This is an opt-in flag, `tolerate_mandatory_output_drops`, that only the enrichment service passes.
- Strict validation, execution and the streaming flow builder keep rejecting mandatory output drops. Tolerant calls
  never read or write the per-node feature cache used by strict callers.
- **Layer**: backend only. No frontend, route, DTO or response-shape change.

## Non-goals

- Any frontend change, including a warning or in-designer repair of stale drop lists. A legacy flow opens with its
  features visible, but its definition must be fixed before it will validate or run; repair is a separate future feature.
- Rewriting the saved `output_features_to_drop`, on load or on save.
- A centralised protected-columns registry (the stretch item in the issue).
- Changes to `SQLFilterOperator` protected-column checks or to its separate `features_to_drop` handling.
- Rename validation (`RENAMING_MANDATORY_FEATURES`).
- Adding `primary` or `internal_feature` tags to `allowed_users`.

## Capabilities

### New Capabilities
- `backend/acl-operator`: Feature metadata contract of the ACL operator, specifically that `allowed_users` is published as a mandatory feature.

### Modified Capabilities
- `backend/operators-api`: `enrich_flow_features` ignores mandatory features listed in `output_features_to_drop` instead of failing.

## Impact

- Backend code: `src/docpipe/core/operators/acl/acl_operator.py`,
  `src/docpipe/core/orchestration/feature_propagation/features_propagator.py`,
  `src/docpipe/core/orchestration/flow_validator.py` (`propagate_features_per_node` flag and cache bypass),
  `src/docpipe/core/assets/flows/application/services/flow_enrichment_service.py`.
- Tests: ACL operator, propagator, validator cache isolation, enrichment service, and a same-flow API regression
  (SharePoint ingest, ACL, downstream node) across the enrichment and strict validation endpoints.
- Behavior: `allowed_users` becomes non-removable in the Output tab and is rejected by strict output-drop validation.
  Flows saved with it dropped now fail strict validation and execution (intended) but still open in the designer.
