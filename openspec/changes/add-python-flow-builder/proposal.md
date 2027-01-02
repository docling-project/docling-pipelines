# Proposal

Feature tracking: [Issue #447](https://github.com/docling-project/docling-pipelines/issues/447). This PR introduces planning artifacts for review; implementation starts only after the OpenSpec review is complete. Merging the planning PR does not complete the feature issue. Where this change and the issue differ, the issue is the authority.

## Why

Python users can execute dictionaries through `DocpipeFlowManager`, but must manually author operator dictionaries and dependency strings without parameter autocomplete or consistent early validation. A typed Python flow API will make Docling-based document preparation and delivery to vector stores or output destinations usable directly from applications and notebooks.

## What Changes

- Add `Flow`, exported from `docpipe`, with `add(name=, operator=)`, `connect(source=, target=, output=)`, `connect_chain(nodes=)`, `validate()`, `to_dict()`, and `execute()`, plus named branch outputs, merge inputs, authoring-dictionary import/export, validation reports (`report.raise_for_errors()`), and execution through the existing manager/compiler/runtime.
- Add `docpipe.config` (imported as `cfg`) with keyword-based configuration models for every public built-in operator, the nested `cfg.Branch` model, and nested provider settings. Retain existing JSON parameter names, defaults, provider aliases, and documented passthrough settings.
- Add `OperatorSpec` for registered custom operators, preserving factory priority and optional custom schemas. Keep internal `doc_id_hash` unavailable as a public component.
- Share pure parameter validation across Python, CLI/JSON, REST validation, and execution preflight. Separate schema errors from upstream-feature checks and environment-dependent checks; construction and serialization perform no model loading, network access, path-existence checks, or filesystem writes. Diagnostics reuse the existing shared Pydantic error formatter and `FlowValidationException` types.
- Preserve conditional multi-match branches, unconditional fan-out, row concatenation with duplicate-ID rejection, and column merges on `id`. Generate branch identifiers and merge input links automatically.
- **BREAKING (compatibility change):** Static validation is strict and identical across Python, JSON, CLI, and REST, and execution revalidates the resolved effective values. Previously ignored malformed fields now fail: unknown authored operator keys, invalid scalar types, and out-of-range values. This also applies to flows already saved in the local, DuckDB, or PostgreSQL asset repositories. There is no warning-only mode and no opt-out: `disable_validation` continues to bypass only graph validation. Explicit provider passthrough fields, supported aliases, unresolved secret references, and runtime-injected settings remain supported. The migration notes list the rejected categories and tell users to fix flagged fields using the existing `--validate` CLI option and `POST /api/v1/validation/validate_flow`, which report every violation by node and field. The rollout for already-saved flows is read-only and uses those existing entrypoints: stored flows are listed through the existing flow routes and checked with `validate_flow` or `--validate` without executing them, nothing is rewritten automatically, a failing flow reports the same diagnostics at run time, and incomplete editor drafts keep their feature-enrichment tolerance. See [design.md](design.md#rollout-for-already-saved-flows) for the release ordering and upgrade checklist.
- Extend `docs/guides/PYTHON_API_GUIDE.md` with programmatic `Flow` and `docpipe.config` authoring alongside verified parameter examples for all public built-ins (including linear, conditional, and dual-embedding flows), and cross-link `docs/guides/FLOW_AUTHORING_FORMAT.md` and `docs/reference/OPERATORS.md` so the guides stay cleanly scoped without overlap. The per-operator documentation matrix is in [design.md](design.md#documentation-matrix).
- Sweep `sample_flows/` and the frontend operator parameter definitions (`frontend/public/parameterDefs/*.json`) so existing examples and editor definitions conform to the stricter schemas.

## Public operator count

The issue lists 21 public built-ins. `origin/main` registers 24 operator classes: 23 public components plus internal `doc_id_hash`. The two additions beyond the issue's 21 are `keyword_count` (`KeywordCountOperator`) and `entity_store` (`EntityStoreOperator`), both added after the issue was written. This change plans typed coverage for all 23 and lists each explicitly in [design.md](design.md#2-explicit-public-configuration-classes-with-a-shared-schema-registry) and the `operator-configuration` delta so none is omitted. Whether `keyword_count` and `entity_store` stay in scope is a decision for the issue owner; dropping either removes one model, its configuration task (`keyword_count` or `entity_store`), and one docs-matrix row.

## Capabilities

### New Capabilities

- `backend/python-flow-authoring`: Python construction, connection, serialization, validation, and execution of document ingestion flows.
- `backend/operator-configuration`: Shared typed operator/provider schemas, catalog coverage, configuration diagnostics, and static validation without runtime initialization.

### Modified Capabilities

- `backend/flow-execution-engine`: Shared parameter preflight before operator initialization while preserving cancellation, graph-validation controls, and runtime table contracts.
- `backend/operators-api`: Schema-consistent operator metadata and parameter diagnostics through existing REST validation and metadata routes.

## Impact

Backend, plus documentation, examples, and conformance fixes to existing sample flows and frontend parameter-definition JSON data. Likely implementation areas are `src/docpipe/lib/`, package exports, operator configuration/metadata services, `FlowValidator`, `FlowExecutor`, provider config models, and existing CLI/API validation services. Existing routes affected are `GET /api/v1/operators/metadata` and `POST /api/v1/validation/validate_flow`; no new routes are needed. Feature enrichment must continue tolerating incomplete editor flows.

No changes to `/ui` routing, BFF routes, Redux slices, Carbon components, or SCSS; frontend edits are limited to `frontend/public/parameterDefs/*.json` data files that disagree with the shared schemas. No new vector-store/source adapters or dependency upgrades are required; Pydantic is already installed. Existing adapter schemas need pure-validation wrappers where they currently inspect the environment.

### Cross-change ordering

Several in-flight OpenSpec changes touch the same configuration surfaces. Land order matters because each pure schema must describe current behavior:

- `fix-chunk-size-range-validation` (#449) defines the shared per-chunk-type `chunk_size` constants that `Chunker` reuses; it should be archived before the Chunker configuration task starts.
- `add-docling-chunker-upgrades` and `move-feature-propagation-into-operators` change chunker options and feature-propagation ownership; re-read both before the Chunker and feature-resolution tasks and rebase the schemas on whatever has landed.
- `add-chroma-vectordb-adapter`, `add-pinecone-vectordb-adapter`, and `add-singlestore-vectordb-frontend` add or extend vector-store providers; each lands its own pure schema under `core/operators/configuration/providers/` rather than waiting on this change, and the registry-driven coverage test in the catalog-coverage task enumerates providers from the registry so newly landed providers fail the test until covered.
- `add-slack-message-level-ingest` extends the Slack source; the Slack source task follows whatever Slack configuration has landed.
- `add-slim-pii-hap-extras` and `rename-pii-hap-operator-short-name` affect PII/HAP configuration; the PII/HAP configuration task follows the landed short name and provider options.

This change does not implement any of those features.

## Non-goals

- General-purpose agent workflows, cyclic graphs, first-match routing, new scheduling/distribution semantics, or changes to document processing algorithms.
- Replacing Docling extraction, changing operator `transform()` signatures, changing PyArrow schemas/metadata, or implementing a second execution engine.
- Automatically deduplicating row merges, arbitrary join keys, automatic graph rewrites, or changing existing terminal-output warnings into errors.
- A warning-only or opt-out validation mode, a stored-flow audit command, or any new CLI option.
- Publishing internal operators as public components, introducing a new visual editor, or modifying unrelated active OpenSpec changes.
