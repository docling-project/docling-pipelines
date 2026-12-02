# Design

## Context

- `OutputFeaturesTab.tsx` sets `_isMandatory` from `f.tags?.includes('mandatory')` and disables the checkbox.
  `chunked_content` is locked because `ChunkerOperator.get_metadata()` tags it; `ACLOperator.get_metadata()` omitted
  `tags` for `allowed_users`.
- `FeaturePropagator.propagate_features` raises `FlowValidationException` (`MANDATORY_FEATURES_DROPPED`) when
  `output_features_to_drop` names a mandatory feature. The same code serves strict validation
  (`FlowValidator.validate_dag`, `FlowExecutor`, streaming flow builder) and enrichment
  (`FlowValidator.propagate_features_per_node`, called by `FlowEnrichmentService`).
- `propagate_features_per_node` memoizes its result in `_node_features_cache`, a single instance attribute that is not
  keyed by any argument. A tolerant result stored there could be returned to a later strict caller on the same validator.
- On enrichment failure `Canvas.tsx` sets `nodeFeatureMap` to `{}`, so the Output tab has no rows.

## Decisions

### D1. Tag `allowed_users` as mandatory
Add `OperatorConstants.Misc.TAGS: [OperatorConstants.Misc.MANDATORY]` to the `allowed_users` entry in
`ACLOperator.get_metadata()`, matching `ChunkerOperator` and `DocIdHashOperator`.

### D2. Tolerance is a keyword-only flag, exclusive to enrichment
`FeaturePropagator.propagate_features(..., tolerate_mandatory_output_drops: bool = False)` and
`FlowValidator.propagate_features_per_node(..., tolerate_mandatory_output_drops: bool = False)`. Only
`FlowEnrichmentService` passes `True`. The default keeps `validate_dag`, `FlowExecutor` and the streaming builder strict
with no call-site changes. The flag affects only `output_features_to_drop`.

When true and `output_features_to_drop` contains mandatory names, those names are filtered out of the drop list: the
mandatory features stay in `feature_metadata` and propagate downstream, and the remaining names are still dropped and
recorded in `OutputFeaturesToDrop`.

### D3. Cache isolation
A tolerant call neither reads nor writes `_node_features_cache`. Strict calls keep current memoization, so a strict call
after a tolerant one on the same validator recomputes and raises as before.

### D4. No response or saved-flow change
The response shape is unchanged. The submitted `output_features_to_drop` is returned as is; nothing rewrites it. A
legacy flow therefore opens with its features visible (the tag renders `allowed_users` checked and disabled) but still
fails `validate_flow` and execution until its definition is fixed.

## Risks and trade-offs

- Flows that drop `allowed_users` downstream of `acl_operator` fail strict validation and execution. This is the intended
  outcome of the issue; the designer can open them, but repairing the drop list in the UI is a separate future feature.
- Skipping the cache in tolerant mode costs one extra DAG traversal per enrichment call; enrichment already builds a new
  validator per call, so no reuse is lost.
- Enrichment ignoring a mandatory drop is a preview only and is not itself a validator, which keeps the safety property.
