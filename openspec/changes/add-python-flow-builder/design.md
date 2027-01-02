# Design

## Context

See [proposal.md](proposal.md) for motivation and scope. `DocpipeFlowManager` already accepts authoring dictionaries, compiles them with `AuthoringCompiler`, and exposes `validate()`/`execute()`. `AuthoringFlow` and `AuthoringOperator` are dataclasses that validate graph authoring structure. The compiler owns UUID generation, `operator.branch` references, and merge input-link generation. Reuse these contracts. Where this design differs from [Issue #447](https://github.com/docling-project/docling-pipelines/issues/447), the issue wins.

Current gaps are concrete:

- `validate_config_from_metadata()` checks presence, nested objects, and selected provider keys; it does not fully enforce scalar types, ranges, or enums.
- `FlowValidator` constructs operators with `validating_flow=True`. Some custom parameter checks are then skipped by `should_validate_field()`, while constructors can load models or instantiate adapters.
- Filesystem source config validation checks path existence; static schema reuse therefore needs a pure mode, not unconditional use of the existing validators.
- `AuthoringFlow.to_dict()` currently omits its optional flow ID. Round-trip support needs to preserve it without changing generated runtime-ID semantics.
- The actual registry on `origin/main` has 24 classes: 23 public components (including `KeywordCountOperator` / `keyword_count` and `EntityStoreOperator` / `entity_store`, and `PIIAndHAPAnnotator`, whose short name is `pii_and_hap_extract_redact`) plus internal `doc_id_hash`. The issue says 21 public built-ins; the difference is exactly `keyword_count` and `entity_store`, added after the issue was written. Do not expose the internal class merely to match registry size.

Relevant existing tests include `tests/unit/test_docpipe_flow_manager*.py`, authoring model/compiler tests under `tests/unit/core/assets_management/`, and `tests/unit/utils/operators/test_config_validation.py`. Active source/extraction/vector-store proposals overlap some provider config files (see Cross-change ordering in [proposal.md](proposal.md)); this change adds schemas for current behavior only.

## Goals / Non-Goals

**Goals:** One authoring representation, one set of parameter contracts, explicit graph wiring, offline authoring/validation, and execution through the existing manager. Preserve valid documented configurations and identify stricter validation failures clearly.

**Non-Goals:** New processing algorithms, adapter implementations, scheduling semantics, general workflow loops, first-match routing, frontend redesign, a warning-only validation mode, or global cleanup of legacy validation code.

## Decisions

### 1. A small public flow API over the authoring model

Expose `Flow` and `OperatorSpec` from `docpipe`, and stable configuration classes from `docpipe.config`. Put the facade in `src/docpipe/lib/flow.py`, report types in the library layer, and all pure operator and reused provider schemas/services under the dependency-light `src/docpipe/core/operators/configuration/` package (for example, `src/docpipe/core/operators/configuration/providers/`), which imports only standard library modules and Pydantic. Never import `docpipe.core.operators.<op>` packages from `configuration/` because operator package `__init__.py` modules (such as `vectordb/__init__.py`) eagerly import concrete operator classes, `data_processing`, or PyArrow. Existing adapter config modules (such as `core/operators/vectordb/adapters/outbound/weaviate/config.py`) import and re-export, or extend for runtime checks, these pure schemas so adapter import paths stay backward-compatible without breaking lazy imports. Top-level `docpipe` exports must be lazy: importing `docpipe` or `docpipe.config` (including reused provider schemas such as `WeaviateConfig`) must not load the flow engine, operator registry, data_processing, PyArrow, job management, or optional provider packages. A fresh-interpreter test asserts a denylist of these modules is absent from `sys.modules`.

Public shape, matching the issue's examples (provider configuration may be a plain mapping, and typed provider models are accepted as an optional alternative):

```python
from docpipe import Flow
from docpipe import config as cfg

flow = Flow(
    name="prepare-documents",
    global_config={"doc_column": "content"},
)
flow.add(
    name="source",
    operator=cfg.Ingest(
        provider="filesystem",
        provider_config={
            "paths": ["./documents"],
            "recursive": True,
            "file_extensions": [".pdf", ".docx"],
        },
        max_files=200,
    ),
)
flow.add(
    name="extract",
    operator=cfg.Extract(
        text_extraction={
            "provider": "docling_library",
            "provider_config": {"ocr": {"enabled": True, "engine": "rapidocr"}},
        },
    ),
)
flow.add(
    name="chunk",
    operator=cfg.Chunker(chunk_type="hybrid", chunk_size=512, chunk_overlap_percentage=10),
)
flow.add(
    name="output",
    operator=cfg.StorageOutput(
        mode="processed_content",
        destination_config={
            "provider": "filesystem",
            "provider_config": {"root_path": "./output"},
        },
        output_format={"content_format": "md"},
    ),
)
flow.connect_chain(nodes=["source", "extract", "chunk", "output"])  # unknown names fail here, before any edge is added
report = flow.validate()
report.raise_for_errors()
definition = flow.to_dict()  # existing portable authoring format
result = flow.execute()      # existing compiler/manager/runtime
```

`Flow` also accepts optional `description`, `flow_id`, `custom_operator_packages`, and `enable_custom_operators` keywords. Also support `Flow.from_dict(data=...)` and `execute()` keyword options corresponding to current manager job IDs, reporting, and logging controls. Preserve metadata/log access through facade methods delegating to the most recent manager. Keep `DocpipeFlowManager` unchanged as a supported public entrypoint.

`add`, `connect`, and `connect_chain` return the flow for optional fluent usage. They validate candidate mutations before committing them, so invalid batch connections cannot leave partial state. Complete-flow constraints are deferred to `validate()`; intermediate flows can be incomplete. Unknown names and outputs, repeated edges, self-edges, and cycles fail immediately. Nodes are referenced by the unique names passed to `add`, as in the issue, not by handles. Preserve current graph semantics for non-merge dependencies rather than introducing new implicit aggregation rules.

Naming. The issue fixes the public names `Flow`, `cfg.Branch`, and `OperatorSpec`. An internal domain model `docpipe.core.assets.flows.domain.models.flow.Flow` already exists. It stays internal and is never re-exported from `docpipe`; implementation imports of the domain model in code shared with the facade use a module alias so tracebacks and reviews can tell them apart, and the public `Flow` docstring states that it is the authoring facade. `cfg.Branching` (the executable operator) and `cfg.Branch` (a nested rule inside `Branching.branches`) are one word apart by design in the issue; passing a `Branching` where a `Branch` is expected fails with a type diagnostic naming both classes, and documentation always pairs them.

Alternative: directly instantiate existing operator classes as Haystack components. Rejected because their constructors take runtime dictionaries and can initialize resources; configuration objects give autocomplete without those side effects. A fluent-only pipeline chain is insufficient for branching.

### 2. Explicit public configuration classes with a shared schema registry

Use existing Pydantic v2 without a new dependency. Define explicit models and annotated fields rather than generating anonymous classes from incomplete metadata. Use strict scalar types, constrained numeric fields, enums, and validators for declared cross-field relationships. Reject bool-as-int. Closed authored objects forbid extra keys; provider-declared passthrough remains open where currently supported, notably LiteLLM. Retain existing aliases and normalization rather than imposing byte-for-byte string strictness on valid aliases. Provider models that currently declare `extra="ignore"` (for example `SingleStoreConfig`) become closed in the shared schema unless a passthrough is explicitly declared.

Typed coverage for all 23 public built-ins (the issue's 21 plus `keyword_count` and `entity_store`):

| Public model | Operator short name | Issue's 21? |
| --- | --- | --- |
| Ingest | ingest_source | yes |
| Extract | extract_operator | yes |
| ACL | acl_operator | yes |
| DocumentClassifier | document_classifier | yes |
| DocQuality | doc_quality | yes |
| LanguageDetect | lang_detect | yes |
| Readability | readability | yes |
| Redaction | redaction | yes |
| PIIAndHAP | pii_and_hap_extract_redact | yes |
| ExactDedup | ededup | yes |
| MLEnrichment | ml_enrichment | yes |
| SQLFilter | sql_filter | yes |
| Chunker | chunker | yes |
| Embeddings | embeddings | yes |
| EntityCuration | entity_curation | yes |
| Branching | branching | yes |
| Merge | merge | yes |
| Noop | noop | yes |
| VectorDB | vectordb | yes |
| DocumentSet | document_set | yes |
| StorageOutput | storage_output | yes |
| KeywordCount | keyword_count | no, added after the issue |
| EntityStore | entity_store | no, added after the issue |

`doc_id_hash` is the 24th registry class and stays internal. `Branch` is a nested configuration model, not an executable operator. `KeywordCount` aligns with `openspec/specs/backend/keyword-count-operator/spec.md`, and `Chunker` reuses the shared per-chunk-type `chunk_size` range constants defined by `fix-chunk-size-range-validation` (#449: Simple 500-5000 characters, Hybrid 100-2048 tokens, Semantic not range-checked) rather than maintaining a duplicate copy.

Provider schemas reused or added as pure models (each listed explicitly so none is skipped):

- Ingest sources: filesystem, web, S3 (including the IBM COS alias), Google Drive, SharePoint, OneDrive, Box, Dropbox, Slack, plus custom sources.
- Destinations (`StorageOutput`): filesystem, S3 (including IBM COS), SharePoint (including OneDrive alias), Google Drive, Box. Dropbox is a source only.
- Vector stores (`VectorDB`): OpenSearch, Milvus, Weaviate, and SingleStore. `SingleStoreConfig` keeps its declared cross-field rule (`ssl_mode="disable"` is rejected when a `password` is configured) as a pure validator, treats `password` as secret-bearing, and keeps resource and credential checks at execution.
- Embeddings: LiteLLM (open passthrough), Watsonx, HuggingFace.
- Extraction text/entity providers, document-classification providers, and PII/HAP providers, as listed in tasks.

Existing provider config models are reused by extracting pure schemas into `src/docpipe/core/operators/configuration/providers/` and re-exporting them from adapter modules (including OpenSearch, Milvus, `WeaviateConfig`, and `SingleStoreConfig` for pure static validation without live server connections or eager `vectordb` package imports). The public `FilesystemSource` and `FilesystemDestination` models are pure; path existence stays in the runtime `FilesystemSourceConfig` and is checked at execution. Nested mappings are accepted and parsed by provider-specific schemas; model instances can be accepted too and serialize to the same dictionary. Preserve extraction's text/entity blocks, PII/HAP independent provider selection, chunker summarization, vector feature mappings, and output-format/structure settings.

Schema registration associates the selected operator class identity with its pure model and optional static feature resolver. Do not key extension schemas only by short name: overrides can have different contracts. Add an optional schema hook to the operator contract with a backward-compatible default of no schema; providers register their schema classes without adapter instantiation. Runtime factories keep priority resolution. Use lazy imports for schema discovery and optional providers.

Alternative: infer everything from `get_metadata()`. Rejected because hand-maintained metadata lacks several parameter and relationship constraints. Generate representable parameter metadata from schemas and preserve existing display/feature metadata as overlays; test consistency rather than maintaining two separate constraint sets.

### 3. Validate explicit settings first, effective settings in flow context

Models retain which fields users explicitly supplied. `to_dict()` exports detached explicit values, including an explicitly supplied default, so omitted defaults do not overwrite global inheritance. Typed construction checks local values and relationships with all known operands; flow validation merges recognized globals, node overrides, and defaults before checking contextual relationships. At execution time, the effective configuration follows the existing runtime merge in `AbstractOrchestrator.create_executor()`, which this change does not alter: flow `global_config` < top-level job and job-run `configuration` entries (already merged into the global settings) < saved node `config` < node-scoped job-run entries keyed by node name, node id, or operator type (`params[node_name]`). Only node-scoped entries override saved node configuration; top-level entries are masked by an explicit saved node value. Parameter preflight validates this final merged result, and node validation is extended to receive node-scoped overrides (`FlowValidator._validate_node()` currently ignores them). The same effective-config function serves dictionary, Elyra, Python, and execution paths.

Separate known flow-wide settings and compiler/runtime envelope fields from strict authored operator keys. Validate authored node dictionaries before injecting fields such as available features and generated merge links. Internally generated fields are an explicit trusted set, not a blanket exemption for unknown authored keys. Flow-global extension keys are allowed only when claimed by a selected extension; do not let arbitrary globals bypass typo detection.

Deferred secret references use the existing supported syntax, represented by a schema-level reference type without resolving their values. Static validation reuses the existing offline Vault reference policy checks (`inspect_node_references`, `SECRET_FIELDS`, `allowed_paths`, `allowed_destinations`) without contacting Vault, so permitted credential references pass while references in non-secret fields (such as `index_name`) or disallowed paths fail statically. Validate literal fields normally; defer only checks depending on references. Resolve through the existing environment/vault path and revalidate the resolved effective config before use. After resolution, secret-bearing fields hold the existing `SecretValue` from `docpipe.integrations.secrets.secret_value` (delivered by the archived `add-secret-management` change); this change reuses that existing type rather than defining a new wrapper, and revalidation accepts it for those fields without coercing it to `str`. Length and pattern constraints are not checked on secret-bearing fields, because `SecretValue` does not expose its contents.

Redaction. Secret-bearing fields on typed configuration models (matching `SECRET_FIELDS`) redact literal secret values in `repr()`, `str()`, and log formatting, rendering a fixed placeholder such as `"***"`, so `print(cfg.VectorDB(...))` and notebook display never leak passwords, tokens, or API keys. Redaction applies to nested values as well: a secret inside `provider_config` is redacted whether it was supplied as a mapping or as a typed provider model, and a secret inside a node's stored configuration is redacted when the `Flow` itself is displayed. Safe unresolved references such as `${ENV_VAR}` or `vault:...` stay visible, and `to_dict()` stays intact for serialization and execution. Never include raw input values in secret-related diagnostics.

Alternative: materialize every default on model construction. Rejected because that would silently override inherited `doc_column` and other global settings. Blind Pydantic coercion would also hide user mistakes.

### 4. Separate static validation from runtime checks

Introduce a pure configuration validation service and an explicit static path in flow validation. Keep feature propagation on normalized dictionaries and static feature descriptors/resolvers, not operator instances. Migrate public built-in feature checks needed for the builder to pure functions; invoke existing runtime validation hooks only during execution. Legacy custom components without a pure schema/resolver receive a coverage warning and retain their runtime validation hooks. Missing runtime dependencies are reported separately from parameter validity.

Stages:

1. Typed construction: validate known authored values without resource access.
2. `Flow.validate()`, manager validation, CLI validation, REST validation: validate effective schemas, structural rules, and known input/output features without runtime constructors. The parameter rules are identical on every surface; there is no per-surface or per-environment severity.
3. Execution: existing cancellation check first, pure parameter preflight on the final merged effective settings (including job-run overrides) next, secret resolution and deferred/environment checks before affected resources, then existing orchestrator execution. A parameter violation always fails the run, including for saved flows and flows with `disable_validation=True`, which bypasses graph validation only.

Job-run `configuration` is typed `dict[str, str]` in `JobModel` / `JobRunConfigurationModel` (for example `{"batch_size": "100"}`), so existing `POST /api/v1/job_runs` callers send top-level overrides as strings. The strict no-coercion rule applies to typed Python models and authoring JSON. At the job-run override boundary only, preflight applies schema-driven canonical decoding of those string values for scalar fields (integer, float, `true`/`false` boolean, string) before validation, so existing callers keep working. Strings that do not decode to the declared type (for example `"large"` for an integer field) are rejected with node and field diagnostics, and no other coercion is introduced. Node-scoped override entries keep the native types the caller supplied and are validated strictly.

Filesystem source existence, destination access, model availability, vector index compatibility, and network credentials remain execution concerns. Existing provider validators that perform these checks must be split or supplied with an explicit pure context that does not probe resources. Existing execution checks are retained. Do not promise that static success proves credentials or remote index compatibility.

Diagnostics. Reports use a lightweight typed value with `valid`, `errors`, `warnings`, and `raise_for_errors()`. Do not add a new error formatter. Pydantic field errors are rendered with the existing shared `format_pydantic_errors` in `docpipe.utils.infrastructure.exception_sanitizer`, which omits Pydantic input, context, and URL diagnostics. Report entries convert to the existing `ValidationAlert` / `FlowValidationException` types in `docpipe.exceptions`, so `raise_for_errors()` raises `FlowValidationException` and console output uses the existing `ErrorFormatter` in `docpipe.utils.infrastructure.error_formatter`. Diagnostics carry stable code, node name, and dotted parameter path; existing manager dictionaries, API DTO envelopes, and known codes such as `INGEST_PROVIDER_MISSING` are preserved through adapters. Warnings do not invalidate a report. Feature enrichment (`POST /api/v1/validation/enrich_flow_features`) explicitly selects partial-flow tolerance and retains the editor's live VectorDB/OpenSearch index schema lookup (`metadata_fetcher` / `FlowEnrichmentService`) to populate field mappings for existing indices, while `POST /api/v1/validation/validate_flow` remains offline and succeeds when OpenSearch is down.

Alternative: call `manager.validate()` unchanged from the builder. Rejected because it currently instantiates operators and skips some checks in flow-validation mode.

### 5. Reuse branch/merge authoring semantics

`cfg.Branching(branches={"english": cfg.Branch(filter_criteria_list=["lang_name = 'en'"])})` serializes to the current branch dictionary. `connect(source="route", output="english", target="chunk_en")` serializes as `depends_on=["route.english"]`. The compiler generates runtime branch IDs and input links. No runtime IDs leak into the Python API.

Conditional branches are independent filters; no first-match or implicit else behavior. Empty branches are unconditional copies. Branch predicates can leave rows unmatched. Row merging concatenates distinct IDs and retains runtime duplicate rejection; column merging joins on `id`, preserving current duplicate-column suffix behavior and nested-column handling. Recommend distinct embedding column names. Static checks catch missing join keys and known incompatible schemas, but data-dependent duplicates remain runtime errors. Separate output leaves require no merge. Preserve current terminal warnings.

Serialization round trips authoring semantics, not generated runtime UUIDs. Preserve an explicit flow ID and deterministic authoring node/edge order. `Flow.execute()` passes a deep copy to the manager because the existing compilation path mutates the input with `flow_source`. Keep the original flow and user's dictionaries untouched.

Alternative: implicit branching from an overloaded `>>` operator and automatic merges. Rejected to keep table routing and recombination visible and consistent with the visual/JSON representation.

### 6. Preserve architectural boundaries

Flow domain dataclasses remain framework-free and do not import concrete adapters or Pydantic configuration models. The library/application facade converts typed configs into plain authoring dictionaries. Pure configuration services receive schema/feature providers wired by factories. Runtime resource access stays in existing adapter ports and execution services. No changes to operator transform signatures, table schemas, or metrics are required.

No new REST routes or DTO shape changes. Existing metadata/validation service adapters consume shared schema results. No frontend components, Redux actions, BFF routes, or SCSS changes are involved; only `frontend/public/parameterDefs/*.json` data is checked and corrected for schema conformance.

## Documentation matrix

Every public operator gets a verified Python example in the `docs/guides/PYTHON_API_GUIDE.md` catalog and in its operator README under `docs/operators/` (added inside the existing Examples section, not as a new section), and its parameters in `docs/reference/OPERATORS.md` are checked against the schema. Examples are exercised by schema-only fixtures. Task IDs refer to [tasks.md](tasks.md).

| Operator | Operator README | Documentation tasks |
| --- | --- | --- |
| ingest_source | `docs/operators/ingest/ingest_source_readme.md` | 2.18, 2.19 |
| extract_operator | `docs/operators/extract/extract_operator_readme.md` | 2.18, 2.19 |
| acl_operator | `docs/operators/extract/acl_readme.md` | 2.18, 2.19 |
| branching | `docs/operators/functional/branching_operator_readme.md` | 3.24, 3.26 |
| chunker | `docs/operators/functional/chunker_readme.md` | 3.24, 3.26 |
| embeddings | `docs/operators/functional/embeddings_readme.md` | 3.24, 3.26 |
| entity_curation | `docs/operators/functional/entity_curation_readme.md` | 3.24, 3.26 |
| keyword_count | `docs/operators/functional/keyword_count_readme.md` | 3.24, 3.26 |
| merge | `docs/operators/functional/merge_readme.md` | 3.24, 3.26 |
| noop | `docs/operators/functional/noop_readme.md` | 3.24, 3.26 |
| doc_quality | `docs/operators/quality/doc_quality_readme.md` | 3.25, 3.27 |
| document_classifier | `docs/operators/quality/document_classifier_readme.md` | 3.25, 3.27 |
| ededup | `docs/operators/quality/ededup_readme.md` | 3.25, 3.27 |
| lang_detect | `docs/operators/quality/language_detection_readme.md` | 3.25, 3.27 |
| ml_enrichment | `docs/operators/quality/ml_enrichment_readme.md` | 3.25, 3.27 |
| pii_and_hap_extract_redact | `docs/operators/quality/pii_and_hap_extract_redact_readme.md` | 3.25, 3.27 |
| readability | `docs/operators/quality/readability_readme.md` | 3.25, 3.27 |
| redaction | `docs/operators/quality/redaction_readme.md` | 3.25, 3.27 |
| sql_filter | `docs/operators/quality/sql_filter_readme.md` | 3.25, 3.27 |
| vectordb (OpenSearch, Milvus, Weaviate, SingleStore) | `docs/operators/vectordb/vectordb_readme.md`, `opensearch.md`, `milvus.md` | 4.14 |
| document_set | `docs/operators/storage/document_set_readme.md` | 4.15 |
| entity_store | `docs/operators/storage/entity_store_operator_readme.md` | 4.15 |
| storage_output | `docs/operators/storage/storage_output_readme.md` | 4.15 |

The guide-level scenarios (linear, conditional with row merge, dual-embedding with column merge) are tasks 7.9 and 7.10 (type-checked by task 7.7); the migration and validation notes are task 6.10 and the stored-flow upgrade checklist is task 6.11.

## Rollout for already-saved flows

Strict validation changes the outcome for flows that exist today: a flow stored in the local, DuckDB, or PostgreSQL asset repositories, authored in the Elyra editor, or shipped under `sample_flows/` with a currently ignored key or a malformed scalar starts failing. The rollout stays inside the issue's constraint of one strict, cross-surface-identical rule set. It adds no warning-only phase, no strict-mode toggle, no opt-out, and no new CLI command or route.

**Identifying and checking stored flows without executing them.** Stored flows are read through the existing flow-listing and flow-detail routes (or exported to files) and submitted to the existing read-only `POST /api/v1/validation/validate_flow` route or `docling-pipelines --flow-file <path> --validate`. Both run the shared pure validation path: they do not execute operators, persist anything, or probe services, and they report every violation by node and field. The stored-flow tests (tasks 6.8 and 8.4) run legacy flows from each asset repository fixture through this path, and the migration guide (task 6.11) documents the same loop as an upgrade checklist. Nothing is rewritten, migrated, or deleted automatically, and validation never modifies a stored flow.

**What users see when a saved flow fails.** The same sanitized diagnostics on every surface: stable code, node name, and dotted parameter path (secret values never included). `validate_flow` and `--validate` return them before any run. If a failing flow is run anyway, the job run fails during parameter preflight, after the cancellation check and before any operator or adapter is initialized, with those diagnostics as the failure reason (task 6.9). `disable_validation=True` no longer lets such a flow through; it still bypasses graph validation only.

**How a flow is fixed.** The author corrects or removes the flagged field in the flow (edit in the editor, update through the existing flow update route, or edit the JSON file), then re-checks it with the same route or option. The migration guide lists the rejected categories (unknown keys, invalid scalar types, out-of-range values) with a corrected example for each. Documented aliases, provider passthrough, global inheritance, and secret references are not rejected.

**Ordering of release steps.**

1. Land the pure schemas, registries, and provider re-exports (sections 1 to 4). They change no behavior because nothing consumes them yet.
2. Land the conformance sweeps of `sample_flows/` and `frontend/public/parameterDefs/` (tasks 8.5 and 8.6) so shipped examples and the editor pass the strict schemas before enforcement exists.
3. Land the shared static validation service and metadata (section 5) and the documentation, including the migration guide and the upgrade checklist.
4. Land the entrypoint and execution integration (section 6) in one change so Python, CLI, REST, and execution all enforce the same rules at the same time. There is no release in which only some surfaces are strict.
5. Land the public `Flow` API (section 7).
6. Release with a release note that states the compatibility change and links the upgrade checklist. Maintainers add the note to `CHANGELOG.md` at release time; agents do not edit it.
7. Deployers run the checklist against their stored flows before resuming scheduled runs on the new version, for example against a copy or staging environment, and fix flagged flows.

**Incomplete editor flows.** Drafts saved from the editor with unfinished nodes are not rejected on save. `POST /api/v1/validation/enrich_flow_features` keeps its tolerance for partial flows (warnings, partial enrichment, request deep copy) and its live OpenSearch index lookup. Strict required-field and graph completeness checks apply to `validate_flow`, `--validate`, and execution, not to feature enrichment, so a draft that fails validation is still enriched and displayed in the editor.

## Risks / Trade-offs

- Stricter checks reject formerly ignored fields, including in already-saved flows -> No warning period or toggle; instead, one identical rule set on every surface, explicit breaking-change and `disable_validation` notes in the migration documentation, rejected categories listed with corrected examples, existing `--validate` and `validate_flow` reporting every violation by node and field, validated sample flows and editor parameter definitions, documented aliases and provider passthrough; do not silently drop unknown settings.
- Provider/schema drift and evolving extraction/vector-store features -> Schema-to-metadata tests, a registry-driven provider coverage test, cross-change ordering in [proposal.md](proposal.md); never implement their planned features here.
- Optional imports initialize resources -> Lazy schema imports and tests that fail if constructors, network, downloads, storage opens, or path probes are used during static operations.
- Inheritance/reference handling changes behavior -> Differential tests for omitted fields, explicit defaults, nested references, node overrides, and JSON/Elyra parity.
- Static feature extraction cannot prove dynamic extension behavior -> Explicit coverage warnings; retain runtime extension hooks and avoid falsely advertising full validation.
- Large catalog migration -> Implement operator families in small tasks with fixture parity before enabling the shared service across entrypoints.

## Migration Plan

Implement pure contracts and registry coverage first, then integrate validation and metadata, then expose `Flow`. Keep existing file/dictionary manager entrypoints and authoring JSON shape. Run focused compatibility tests, and validate documented examples, `sample_flows/`, and `frontend/public/parameterDefs/` against the schemas, before enabling strict checks on any entrypoint. Follow the [rollout](#rollout-for-already-saved-flows) steps and document corrected invalid configurations and the `disable_validation` behavior (graph-validation bypass only; parameter checks always apply) in `docs/guides/PYTHON_API_GUIDE.md` and `docs/reference/` migration/validation docs; do not modify CHANGELOG.md.

The stricter validation is a compatibility change for stored and file-based flows alike: a flow that carried an ignored malformed field fails validation and execution with the node and field named. Remediation is to correct or remove the flagged field. Rollback consists of reverting the new validation/builder integration; previously stored valid authoring dictionaries and runtime outputs remain usable. No database schema migration is needed. No dependency changes are planned; if implementation genuinely requires one, regenerate `uv.lock` and sync the venv according to repository policy.
