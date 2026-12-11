# Design

## Context

`PIIAndHAPAnnotator.short_name` is `"pii_and_hap"`. The short name is the join key between four things: the flow JSON `type` value, the operator registry (`OperatorFactory` resolves `short_name` to a class), the `GET /api/v1/operators/metadata` response, and the frontend, which keys the palette, node labels, suggestion rules, properties panels and `operatorMetadata` lookups by the same string. Changing it therefore touches both stacks even though no behavior changes.

Current state found in the repository:

- `src/docpipe/core/operators/quality/pii_and_hap/pii_and_hap_annotator.py:116` sets the literal `short_name: str = "pii_and_hap"`.
- `OperatorConstants.Operators.PII_AND_HAP = "pii_and_hap"` (`operator_constants.py:67`) has no readers. A second constant, `OperatorConstants.PIIHAP.PII_AND_HAP_EXTRACT_REDACT = "pii_and_hap_extract_redact"` (`operator_constants.py:978`), also has no readers and sits in a class meant for PII/HAP settings, not operator names.
- `frontend/src/constants/operators.ts:102` defines `NodeOperator.PII_AND_HAP = 'pii_and_hap'`, read by 6 other source files. `frontend/src/data/operatorPalette.json` hard-codes the string as the node `id`, `op` and port id prefixes.
- Three sample flows, the secret-field inventory tests and about ten documents use the literal.
- `flow_validator.py` already reports an unknown `type` as `Operator '<name>' is not available. Please check operator name and registration.`, and `backend/flow-execution-engine` already specifies that a flow with an unknown operator raises `FlowValidationException` before any operator runs.

## Goals / Non-Goals

**Goals**

- Flows select the operator with `pii_and_hap_extract_redact`, and only with that name, in the backend, the REST metadata, the frontend and all shipped samples and docs.
- One constant per stack owns the name, and no leftover references to the old name remain outside archived changes.
- The failure for an old flow is immediate, deterministic and names the offending value.

**Non-Goals**

- Backward compatibility with the old name (D1).
- Renaming Python packages, classes or frontend directories (D3).
- Any change to operator parameters, output columns or provider behavior.

## Decisions

### D1: Clean break, no alias

Register only `pii_and_hap_extract_redact`. Do not add an alias map to `OperatorFactory`, a deprecated second `short_name`, or a flow-JSON rewrite step.

- Why: the user chose this explicitly (Option 2 in the issue discussion). It keeps one name per operator in the registry, the metadata API and the palette, and avoids carrying alias plumbing through `get_docpipe_operators()`, `FlowValidator`, the frontend metadata lookup and custom operator providers.
- Alternative: an alias in `OperatorFactory` that resolves `pii_and_hap` to the new class and logs a deprecation warning, as `docs/guides/DEPRECATION_POLICY.md` prescribes for flow JSON renames. Rejected by the user. It would need a second name in the metadata (or a hidden one), and the alias would have to be removed in a later change.
- Consequence: old flows fail with the existing unknown-operator error. That error does not say what the new name is. D4 mitigates this in documentation rather than by adding code, because a special-case message for one retired name would be the alias plumbing this decision avoids.

### D2: One constant per stack, in the namespace that already holds operator names

Backend: rename `OperatorConstants.Operators.PII_AND_HAP` to `OperatorConstants.Operators.PII_AND_HAP_EXTRACT_REDACT` with the value `"pii_and_hap_extract_redact"`. Delete `OperatorConstants.PIIHAP.PII_AND_HAP_EXTRACT_REDACT`.

- Why: `OperatorConstants.Operators` is the nested class for operator short names, so the value belongs there. The `PIIHAP` copy is unused, sits among payload and configuration keys, and would let two constants disagree. Removing it, not re-pointing it, leaves one definition.
- Verified by `grep`: neither constant has a reader today, so the deletion cannot break an import. The task list re-runs the search before deleting.
- `PIIAndHAPAnnotator.short_name` becomes `OperatorConstants.Operators.PII_AND_HAP_EXTRACT_REDACT`. Most registered operators already read their name from `OperatorConstants.Operators` (for example `chunker`, `redaction`, `sql_filter`, `embeddings`); the annotator and a few others use a literal. Reading the constant ties the operator to the single definition, and the registry test in task 1.3 asserts the final value, so the two cannot drift.

Frontend: rename the key `NodeOperator.PII_AND_HAP` to `NodeOperator.PII_AND_HAP_EXTRACT_REDACT` and change its value. Renaming the key, not only the value, keeps the TypeScript identifier and the string consistent (as for the other `NodeOperator` members), and the compiler then lists every missed consumer.

### D3: Rename the flow-visible name and its documentation file; keep code identifiers

Rename the operator readme to `docs/operators/quality/pii_and_hap_extract_redact_readme.md` (with `git mv`, so history follows), as `docs/guides/DOCUMENTATION_STYLE_GUIDE.md` requires operator readmes to be named `<operator_name>_readme.md`. Update every live link to it. Keep the Python package `quality/pii_and_hap/`, the class `PIIAndHAPAnnotator`, the frontend directory `CustomPanels/PiiAndHap/` and the component `PiiAndHapPanelBody`.

- Why the file is renamed: the readme's name is part of the documented convention and is derived from the operator name, so leaving it would create a standing style-guide violation. The cost is small: four live documents link to it (`README.md`, `ARCHITECTURE.md`, `docs/reference/OPERATORS.md`, and the notebook, whose link is already broken).
- Why the code identifiers stay: they are not part of the flow contract. Moving them would change import paths and `unittest.mock.patch` targets across 16 test files (`docpipe.core.operators.quality.pii_and_hap...`) and widen the review without helping flow authors.
- Consequence: links in the in-flight `add-slim-pii-hap-extras` change and in archived changes point at the old path. Archived changes are a historical record and are not edited. `add-slim-pii-hap-extras` is an unarchived change whose tasks already completed, so its text is left alone, but its authors must use the new path for any further doc edit (see Risks).
- Anchors inside the page (for example `#hugging-face-provider_config`, linked from `OPERATORS.md`) are headings, not filenames, and do not change.

### D4: Migration is documented, not coded

Add an "Upgrading" note to `docs/operators/quality/pii_and_hap_extract_redact_readme.md` with a one-line `jq` command that rewrites `type` in an existing flow file:

```bash
jq '(.flow[] | select(.type == "pii_and_hap") | .type) = "pii_and_hap_extract_redact"' flow.json > flow.new.json
```

and tell operators of a deployment that flows saved through the Flows API need the same edit (export, rewrite, re-save). The node `name` values are free text and are not rewritten.

- Why: it gives affected users the exact fix without code that must later be removed.
- Departure from policy: `docs/guides/DEPRECATION_POLICY.md` requires both names to be accepted for 2 MINOR releases for a flow JSON rename, and only allows early removal for security or licensing reasons. This change takes the user's clean-break decision as an explicit exception. The PR description must state the exception, and a maintainer must approve it before merge. `CHANGELOG.md` is written at release time (per `AGENTS.md`), so the release notes author must list this under `Breaking`.

### D5: Test the contract, not the rename

Add a unit test next to the registry tests that asserts: `get_docpipe_operators()` contains a class with `short_name == "pii_and_hap_extract_redact"` and none with `short_name == "pii_and_hap"`; the class attribute equals `OperatorConstants.Operators.PII_AND_HAP_EXTRACT_REDACT`; and `FlowValidator` rejects a three-node flow (`ingest_source` -> `extract_operator` -> `"type": "pii_and_hap"`) with an error that names that value. Update the existing secret-field inventory and conformance catalog keys to the new name. These keys are matched against registered operators, so the existing tests already fail if a key goes stale.

### D6: Frontend identifiers are strings from the backend

The palette JSON and `operatorMetadata` are keyed by backend short names. The palette `id`, `op` and port ids (`pii_and_hap_inPort`, `pii_and_hap_outPort`) change together with `NodeOperator`. After the change, a text search of `frontend/src` and `frontend/tests` for `pii_and_hap\b` must return only paths that refer to the directory names kept by D3.

## Risks / Trade-offs

- **Existing flows break at validation.** Affects every saved flow, script, notebook and CI job that uses `"type": "pii_and_hap"`. Mitigations: the sample flows and notebooks in the repository are updated here; the readme upgrade note (D4); the failure happens at validation, before any document is processed, and names the offending value.
- **Policy deviation.** See D4. Not merging without maintainer approval is the control.
- **Metadata API consumers.** Clients that read `GET /api/v1/operators/metadata` and look up `pii_and_hap` get no entry. Documented as a breaking change in the PR description. The `backend/operators-api` spec is unaffected because it requires metadata for all registered operators, whatever their names.
- **Frontend and backend version skew.** A new frontend against an old backend (or the reverse) shows or sends a name the other side does not know. Both ship in one repository and one release, so no compatibility layer is added.
- **Missed references.** Mitigated by TypeScript compile errors for the renamed `NodeOperator` key, the registry test (D5), and a final repository-wide search (task 5.2). Matches in `openspec/changes/archive/` and `add-slim-pii-hap-extras` are intentionally left alone.
- **Stale spec `## Purpose` line.** `openspec archive` merges requirements but does not edit the Purpose paragraph, so a maintainer updates that one line by hand at archive time.
- **In-flight change.** `add-slim-pii-hap-extras` still names the operator `pii_and_hap` in its text. It only describes providers and docs, so it does not conflict with this change in code. It should adopt the new name before it is archived; the second change to merge rebases its doc edits (`SLIM_VARIANT.md` and the operator readme, which this change renames to `pii_and_hap_extract_redact_readme.md`).

## Migration Plan

1. Land the backend, frontend, samples, docs and tests in one PR so the repository is never in a mixed state.
2. In the PR description, mark the change as breaking, include the D4 `jq` command, and link issue #709.
3. At release, the changelog author lists the rename under `Breaking`.
4. Rollback is a revert of the PR. No data migration exists, because persisted flows only change if their owners edit them.

## Open Questions

- Does a maintainer approve the exception to the 2-MINOR-release window in `DEPRECATION_POLICY.md`? The task list treats approval as a precondition for merge, not for implementation.
