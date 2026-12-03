# Design

## Context

The Output features tab disables the checkbox for features tagged `mandatory`. Feature enrichment, validation, and
execution use the same mandatory tags to reject `output_features_to_drop` entries with `MANDATORY_FEATURES_DROPPED`.
`ACLOperator` omitted this tag for `allowed_users`, so the checkbox stayed editable and the propagator accepted the drop.

## Decision

Add `OperatorConstants.Misc.TAGS: [OperatorConstants.Misc.MANDATORY]` to the `allowed_users` entry in
`ACLOperator.get_metadata()`, matching `ChunkerOperator` and `DocIdHashOperator`. Leave the shared propagator,
validation cache, and frontend unchanged. Optional output drops still apply as before.

## Trade-off

Flows that already drop `allowed_users` will receive HTTP 400 from feature enrichment and fail validation and
execution until the drop is removed. No preview exception or saved-flow migration is needed.
