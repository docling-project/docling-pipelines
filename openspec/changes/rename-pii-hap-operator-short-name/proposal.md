# Proposal

## Why

Issue [#709](https://github.com/docling-project/docling-pipelines/issues/709) asks for the `short_name` of `PIIAndHAPAnnotator` to change from `pii_and_hap` to `pii_and_hap_extract_redact`. The operator both detects (extracts) PII and HAP spans and masks (redacts) them when `expected_redactions` asks for it, so the new name describes what a flow author gets. The current name is also easy to confuse with the `redaction` operator, which only masks spans that an earlier operator already annotated.

The repository is already half-way through the rename. `OperatorConstants.PIIHAP.PII_AND_HAP_EXTRACT_REDACT = "pii_and_hap_extract_redact"` exists in `src/docpipe/core/constants/operator_constants.py` but nothing reads it, while `OperatorConstants.Operators.PII_AND_HAP = "pii_and_hap"` holds the old value. Two constants for one operator name will drift unless the rename is finished and the duplicate is removed.

## What Changes

- **BREAKING**: Change `PIIAndHAPAnnotator.short_name` to `pii_and_hap_extract_redact`. This is a clean break (Option 2 in the issue discussion): the old value `pii_and_hap` is not kept as an alias, so a flow JSON with `"type": "pii_and_hap"` fails flow validation with the existing `Operator '<name>' is not available` error. No deprecation window and no runtime warning are added.
- Reconcile the constants. Replace `OperatorConstants.Operators.PII_AND_HAP` with `OperatorConstants.Operators.PII_AND_HAP_EXTRACT_REDACT = "pii_and_hap_extract_redact"` and remove the unused duplicate `OperatorConstants.PIIHAP.PII_AND_HAP_EXTRACT_REDACT`, so `Operators` is the single source of the operator name.
- Frontend: rename `NodeOperator.PII_AND_HAP` to `NodeOperator.PII_AND_HAP_EXTRACT_REDACT` with the value `pii_and_hap_extract_redact` in `frontend/src/constants/operators.ts`, and update every consumer: `operatorPalette.json` (`id`, `op`, port ids), `operatorLabels.ts`, `nodeSuggestion.ts`, `paletteEnhancer.tsx`, `CommonPropertiesPanel.tsx`, `useProviderConfigDefaults.ts`, the `PiiAndHap` panel and its tests. Panel directory and component names (`PiiAndHap`) stay.
- Update the sample flows `sample_flows/operators/pii_hap_detection.json`, `sample_flows/use_cases/local_redacted_indexing.json` and `sample_flows/advanced/multi_stage_enrichment.json`, plus the sample flow index in `sample_flows/README.md`.
- Rename the operator readme `docs/operators/quality/pii_and_hap_readme.md` to `docs/operators/quality/pii_and_hap_extract_redact_readme.md`, because `docs/guides/DOCUMENTATION_STYLE_GUIDE.md` names operator readmes `<operator_name>_readme.md`, and fix every live link to it (`README.md`, `ARCHITECTURE.md`, `docs/reference/OPERATORS.md`, `examples/notebooks/05_quality_operators.ipynb`).
- Update documentation and examples that show the operator `type` or short name: the renamed readme, `docs/reference/OPERATORS.md`, `README.md`, `ARCHITECTURE.md`, `AGENTS.md` (operator registry row), `docs/guides/SLIM_VARIANT.md`, `docs/guides/SECRETS_GUIDE.md`, `docs/guides/SECURITY_BEST_PRACTICES.md`, `docs/guides/UNIFIED_LLM_ARCHITECTURE_GUIDE.md`, `examples/notebooks/05_quality_operators.ipynb`, and the operator-name comments in `pyproject.toml`, `slim/pyproject.toml` and code docstrings.
- Update tests that key on the operator short name: `tests/unit/core/operators/test_secret_field_inventory.py`, `tests/unit/secrets_conformance/catalog.py`, and the frontend `PiiAndHap.test.tsx`. Add a registry test that asserts the new short name resolves and the old one does not.
- Add an upgrade note with a `jq` one-liner for existing flow files to the operator readme, because users with saved flows must edit them (see design D4).
- Layer affected: backend and frontend. No REST route, DTO, storage schema or operator parameter changes. Python module paths (`docpipe.core.operators.quality.pii_and_hap`), the class name `PIIAndHAPAnnotator`, and operator parameters and output columns are unchanged.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `backend/pii-and-hap-operator`: the operator is registered and selected in flows under `pii_and_hap_extract_redact`; the old `pii_and_hap` name is rejected as an unknown operator. The three requirements whose scenarios name the operator by short name are modified to use the new name, and one requirement is added for operator identity. The `## Purpose` paragraph of the main spec still says `pii_and_hap`; `openspec archive` does not rewrite it, so a maintainer fixes that single line by hand when archiving.

## Non-goals

- Keeping `pii_and_hap` working through an alias, a deprecation warning, or a flow-JSON migration shim. This was considered and rejected in favor of a clean break (design D1).
- Renaming the Python package `quality/pii_and_hap/`, the class `PIIAndHAPAnnotator`, or the frontend directory `PropertiesPanel/CustomPanels/PiiAndHap/`. They are not part of the flow contract, and keeping them leaves import paths and mock-patch targets stable.
- Changing operator behavior, parameters, output columns, metadata keys or provider capabilities.
- Rewriting archived changes under `openspec/changes/archive/` or the in-flight `add-slim-pii-hap-extras` change, which refer to the operator and its readme path by the old names. The in-flight change should adopt the new name and path when it is next edited.
- Updating `CHANGELOG.md`. Maintainers write it at release time (see `AGENTS.md`).
- Migrating flows already persisted through the Flows API. Operators of a deployment edit those flows themselves (design D4).

## Impact

- Modified backend: `src/docpipe/core/operators/quality/pii_and_hap/pii_and_hap_annotator.py` (`short_name`), `src/docpipe/core/constants/operator_constants.py`, docstring mentions in `src/docpipe/core/adapters/llm_adapter_factory.py` and the adapter `config.py` files under `src/docpipe/core/operators/quality/pii_and_hap/adapters/outbound/`.
- Modified frontend: `frontend/src/constants/operators.ts`, `operatorLabels.ts`, `nodeSuggestion.ts`, `frontend/src/data/operatorPalette.json`, `frontend/src/utils/paletteEnhancer.tsx`, `frontend/src/hooks/useProviderConfigDefaults.ts`, `frontend/src/components/PropertiesPanel/CommonPropertiesPanel.tsx`, `frontend/src/components/PropertiesPanel/CustomPanels/PiiAndHap/` and its test.
- Modified samples, docs and notebook: see What Changes.
- Modified tests: `tests/unit/core/operators/test_secret_field_inventory.py`, `tests/unit/secrets_conformance/catalog.py`, `frontend/tests/unit/components/PropertiesPanel/CustomPanels/PiiAndHap/PiiAndHap.test.tsx`; new registry test. # pragma: allowlist secret
- Compatibility: existing flow JSON files, saved flows, scripts and notebooks that use `"type": "pii_and_hap"` stop validating until edited. `GET /api/v1/operators/metadata` now returns the operator under `pii_and_hap_extract_redact`, so API clients that look it up by the old key must change. This departs from `docs/guides/DEPRECATION_POLICY.md`, which asks for both names to be accepted for 2 MINOR releases when a flow JSON field is renamed; maintainer sign-off is a precondition for merging (design D4, Risks).
- Dependencies: none. `uv.lock` does not change.
