# Tasks

## 1. ACL operator tag (done)

- [x] 1.1 [backend] Add `OperatorConstants.Misc.TAGS: [OperatorConstants.Misc.MANDATORY]` to the `allowed_users` feature in `ACLOperator.get_metadata()` (`src/docpipe/core/operators/acl/acl_operator.py`); verify `ACLOperator.get_metadata()` returns the tag.
- [x] 1.2 [backend] Extend `test_get_metadata_features` in `tests/unit/operators/acl/test_acl_operator.py` to assert the `mandatory` tag; add a test that `OperatorUtils.get_mandatory_features` returns `allowed_users` for the ACL metadata features; verify with `pytest tests/unit/operators/acl/test_acl_operator.py -v`.

## 2. Backend: tolerant enrichment

- [x] 2.1 [backend] Add keyword-only `tolerate_mandatory_output_drops: bool = False` to `FeaturePropagator.propagate_features`: when true, filter mandatory names out of the drop list and still drop the rest; verify strict behaviour is unchanged.
- [x] 2.2 [backend] Thread the flag through `FlowValidator._build_node_feature_result` and `propagate_features_per_node`, bypassing `_node_features_cache` for tolerant calls; verify `FlowExecutor` and `flow_builder` callers stay strict.
- [x] 2.3 [backend] Pass `tolerate_mandatory_output_drops=True` from `FlowEnrichmentService` only, leaving `output_features_to_drop` unchanged; verify with the enrichment unit tests.

## 3. Backend tests

- [x] 3.1 [backend] Add propagator tests (strict raises, tolerant keeps the mandatory feature, mixed list still drops the optional one) and validator cache-isolation tests (tolerant then strict still raises; tolerant ignores a populated strict cache).
- [x] 3.2 [backend] Add an enrichment service test for the tolerant flag and an API regression test using a SharePoint ingest, ACL and downstream node: enrichment returns 200, retains `allowed_users` downstream, applies the optional drop, and `validate_flow` still fails with `MANDATORY_FEATURES_DROPPED`.

## 4. Validation

- [ ] 4.1 [backend] Run pytest on touched areas, ruff, mypy, `openspec validate fix-acl-allowed-users-mandatory-tag --strict` and `pre-commit run --from-ref origin/main --to-ref HEAD`; verify no new failures beyond the 6 baseline ones.
