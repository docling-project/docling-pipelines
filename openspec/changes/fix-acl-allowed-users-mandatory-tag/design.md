# Design

## Context

- `OutputFeaturesTab.tsx` sets `_isMandatory` from `f.tags?.includes('mandatory')` and disables the checkbox. `chunked_content` is locked because `ChunkerOperator.get_metadata()` tags it; `ACLOperator.get_metadata()` omits `tags` for `allowed_users`.
- `OperatorUtils.get_mandatory_features`, `features_propagator`, and `FeatureMetadata.get_mandatory_features` all read the same `mandatory` tag, so one metadata change covers UI, validation, and propagation.
- `SQLFilterOperator` already blocks dropping `allowed_users` and `chunked_content` at validation and runtime; unchanged.

## Decision

Add `OperatorConstants.Misc.TAGS: [OperatorConstants.Misc.MANDATORY]` to the `allowed_users` entry in `ACLOperator.get_metadata()`, matching the pattern used by `ChunkerOperator` and `DocIdHashOperator`. No new constant, no DDD layer change, no frontend change.

## Risks and trade-offs

- Existing flows that drop or rename `allowed_users` downstream of `acl_operator` will start failing validation. This is the intended outcome of the issue; dropping the column silently disabled access control.
- Serialization: `tags` is already part of the operator feature DTO (`OPERATOR_FEATURE_TAGS_DESC`), so no API schema change.
- The centralised protected-columns registry stays out of scope to keep the fix minimal.
