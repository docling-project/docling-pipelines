# Proposal

## Why

Issue datasift-tracker#6511 asks that a flow designer cannot drop the ACL column. `SQLFilterOperator` already rejects
dropping `allowed_users`, but the operator's Output features tab still lets the designer untick it, because the
`allowed_users` feature published by `ACLOperator` lacks the `mandatory` tag that the UI, feature propagation, and
drop/rename validation all key off. `chunked_content` carries the tag and is already locked.

## What Changes

- Tag the `allowed_users` feature in `ACLOperator.get_metadata()` with `mandatory`.
- Add a spec for the ACL operator's feature metadata contract so the tag is a stated requirement.
- **Layer**: backend-only. The frontend `OutputFeaturesTab` already disables checkboxes for `mandatory` features; no
  frontend code, Redux slice, route, or BFF change.

## Non-goals

- A centralised protected-columns registry (the stretch item in the issue).
- Changes to `SQLFilterOperator` protected-column checks (already cover `allowed_users` and `chunked_content`).
- Changes to `OutputFeaturesTab.tsx` or any other frontend code.
- Adding `primary` or `internal_feature` tags to `allowed_users`.

## Capabilities

### New Capabilities
- `backend/acl-operator`: Feature metadata contract of the ACL operator, specifically that `allowed_users` is published as a mandatory feature.

### Modified Capabilities
<!-- None: no existing spec covers the ACL operator. -->

## Impact

- Modified code: `src/docpipe/core/operators/acl/acl_operator.py` (`get_metadata()` feature entry).
- Tests: `tests/unit/operators/acl/test_acl_operator.py`.
- Behavior: `allowed_users` becomes non-removable in the Output tab; feature propagation and drop/rename validation
  (`DROPPING_MANDATORY_FEATURES`, `RENAMING_MANDATORY_FEATURES`, `MANDATORY_FEATURES_DROPPED`) now treat it as mandatory
  for downstream nodes. Flows that previously dropped or renamed `allowed_users` downstream of `acl_operator` will now
  fail validation.
