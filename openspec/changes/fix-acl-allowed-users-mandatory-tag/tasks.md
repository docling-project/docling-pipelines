# Tasks

## 1. Backend

- [x] 1.1 [backend] Add `OperatorConstants.Misc.TAGS: [OperatorConstants.Misc.MANDATORY]` to the `allowed_users` feature in `ACLOperator.get_metadata()` (`src/docpipe/core/operators/acl/acl_operator.py`); verify `ACLOperator.get_metadata()` returns the tag.
- [x] 1.2 [backend] Extend `test_get_metadata_features` in `tests/unit/operators/acl/test_acl_operator.py` to assert the `mandatory` tag; add a test that `OperatorUtils.get_mandatory_features` returns `allowed_users` for the ACL metadata features; verify with `pytest tests/unit/operators/acl/test_acl_operator.py -v`.

## 2. Validation

- [x] 2.1 [backend] Run `pytest tests/unit/operators/acl tests/unit/operators/filter/test_sql_filter.py` and the wider unit suite for feature propagation; verify no regressions.
- [x] 2.2 [backend] Run `pre-commit run --from-ref origin/main --to-ref HEAD` and `openspec validate fix-acl-allowed-users-mandatory-tag --strict`; verify both pass.
