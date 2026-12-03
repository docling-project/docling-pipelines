# Tasks

## 1. ACL metadata

- [x] 1.1 Tag `allowed_users` as mandatory in `ACLOperator.get_metadata()` and verify the metadata and mandatory-feature lookup in the ACL operator unit tests.

## 2. Output-drop enforcement

- [x] 2.1 Use the existing strict output-drop propagation for feature enrichment, validation, and execution without a preview exception.
- [x] 2.2 Verify against the real enrichment and validation endpoints that a drop of `allowed_users` fails with `MANDATORY_FEATURES_DROPPED` and that dropping only optional `metadata` still succeeds.

## 3. Verification

- [x] 3.1 Run the affected unit tests, Ruff, mypy, strict OpenSpec validation, and branch-scoped pre-commit hooks.
