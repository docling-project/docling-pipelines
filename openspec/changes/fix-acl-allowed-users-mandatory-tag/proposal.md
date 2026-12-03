# Proposal

## Why

Issue #813 asks that a flow designer cannot drop the ACL column. `SQLFilterOperator` already rejects
dropping `allowed_users`, but the operator's Output features tab still lets the designer untick it because the
`allowed_users` feature published by `ACLOperator` lacks the `mandatory` tag that the Output tab and output-drop
validation key off. `chunked_content` carries the tag and is already locked.

## What Changes

- Tag the `allowed_users` feature in `ACLOperator.get_metadata()` with `mandatory`. The existing Output tab then shows
  it checked and disabled.
- Use the existing mandatory output-drop rule for feature enrichment, validation, and execution.
- **Layer**: backend operator metadata only. No frontend or API schema change.

## Non-goals

- Compatibility exceptions, migration, or in-designer repair for saved flows that drop `allowed_users`.
- A centralised protected-columns registry (the stretch item in the issue).
- Changes to `SQLFilterOperator` protected-column checks or to its separate `features_to_drop` handling.
- Rename validation (`RENAMING_MANDATORY_FEATURES`).
- Adding `primary` or `internal_feature` tags to `allowed_users`.

## Capabilities

### New Capabilities
- `backend/acl-operator`: Feature metadata contract of the ACL operator, specifically that `allowed_users` is published as a mandatory feature.

## Impact

- Backend code: `src/docpipe/core/operators/acl/acl_operator.py`.
- Tests: ACL metadata and API coverage for optional and mandatory output drops.
- Existing flows that drop `allowed_users` now fail feature enrichment, validation, and execution until the drop is removed.
