# Tasks

Each tracked task is scoped to at most two hours; anything larger is split. Tests and documentation land with the corresponding behavior. No frontend component work or new dependency is planned. Task 6.8 and the documentation tasks (2.14, 2.15, 3.18-3.20, 4.14, 7.7-7.9) follow the [documentation matrix](design.md#documentation-matrix).

## 1. Pure configuration foundations

- [ ] 1.1 [backend] Add strict configuration primitives and reference-aware field types; verify unit tests reject bool-as-int, coercion, unknown keys, and report multiple invalid fields with parameter paths. (2h)
- [ ] 1.2 [backend] Add redaction of secret-bearing fields (matching `SECRET_FIELDS`) in `repr()`, `str()`, and log formatting, including nested `provider_config` values supplied as mappings or typed models; verify `print(cfg.VectorDB(...))`, a displayed `Flow`, and diagnostics show `"***"` for literal secrets, keep `${ENV_VAR}`/`vault:` references visible, and leave `to_dict()` intact. (1h)
- [ ] 1.3 [backend] Add detached explicit-field serialization and effective-config merging for recognized globals and node overrides; verify omitted defaults, explicitly supplied defaults, nested copies, and unknown-global-key tests. (2h)
- [ ] 1.4 [backend] Add pure schema/feature registration hooks and resolution by selected operator identity, preserving existing factory priority; verify custom overrides, disabled custom loading, and schema-less warnings with registry tests. (2h)
- [ ] 1.5 [backend] Make top-level `docpipe` exports lazy; verify with a fresh-interpreter test that `import docpipe` and `import docpipe.config` leave the flow engine, operator registry, operator packages, `data_processing`, PyArrow, job management, and optional provider SDKs absent from `sys.modules`. (1h)
- [ ] 1.6 [backend] Create the dependency-light `docpipe.core.operators.configuration` package and the re-export pattern for adapter config modules (existing import paths keep working); verify the same fresh-interpreter denylist for reused provider schemas such as `WeaviateConfig`, OpenSearch/Milvus, and source/destination configs. (2h)
- [ ] 1.7 [backend] Document schema extension, provider passthrough, inheritance, and deferred-reference rules in a focused section of the custom-operator guide; verify examples against fixture schemas and all relative links. (1h)

## 2. Source and extraction configuration contracts

- [ ] 2.1 [backend] Add Ingest top-level configuration and pure filesystem/web source validation, moving path availability checks to execution; verify invalid fields fail statically while absent local paths can be authored. (2h)
- [ ] 2.2 [backend] Adapt the S3 source schema (including the IBM COS alias) without constructing adapters; verify required parameters, aliases, literal errors alongside references, and runtime credential checks. (2h)
- [ ] 2.3 [backend] Adapt the Google Drive source schema without constructing adapters; verify required parameters, credentials/reference handling, and literal errors alongside references. (2h)
- [ ] 2.4 [backend] Adapt the SharePoint source schema and pure discovery; verify nested configuration errors and valid existing fixtures. (1h)
- [ ] 2.5 [backend] Adapt the OneDrive source schema and pure discovery; verify nested configuration errors, alias handling versus SharePoint, and valid existing fixtures. (1h)
- [ ] 2.6 [backend] Adapt the Box source schema; verify current aliases, nested credentials/references, and no network/path probes during authoring. (1h)
- [ ] 2.7 [backend] Adapt the Dropbox source schema; verify current aliases, nested credentials/references, and no network/path probes during authoring. (1h)
- [ ] 2.8 [backend] Adapt existing custom source configuration contracts and pure schema discovery; verify extension behavior and no network/path probes during authoring. (1h)
- [ ] 2.9 [backend] Add Slack source configuration (`provider="slack"`, `SlackSourceConfig` contract in `ingest/adapters/outbound/sources/slack/config.py`, following whatever `add-slack-message-level-ingest` has landed); verify valid and invalid provider settings, nested credentials/references, that strict `Ingest` validation accepts `provider="slack"` flows, and no network access during authoring. (2h)
- [ ] 2.10 [backend] Add Extract text configuration covering current Docling library/serve options, OCR, formats, and provider selection; verify parity with current extraction fixtures and no converter initialization. (2h)
- [ ] 2.11 [backend] Add pure schemas for current standard/VLM/ASR extraction options and declared incompatible combinations; verify existing option fixtures and no model imports/downloads. (2h)
- [ ] 2.12 [backend] Add Extract entity configuration and current provider contracts; verify nested provider errors, output options, references, and existing entity extraction examples. (2h)
- [ ] 2.13 [backend] Add ACL configuration and document the source-metadata dependency; verify boolean validation and static required-feature checks using fixtures. (1h)
- [ ] 2.14 [backend] Update `docs/reference/OPERATORS.md` ingestion, extraction, and ACL parameter sections to match the shared schemas; verify documented keys and aliases using schema-only tests without accessing sources. (1h)
- [ ] 2.15 [backend] Add verified Python (`docpipe.config`) examples for `ingest_source`, `extract_operator`, and `acl_operator` to their operator READMEs and the guide catalog; verify each example builds offline and its parameters round-trip through `to_dict()`. (1h)

## 3. Functional and quality configuration contracts

- [ ] 3.1 [backend] Add Chunker configuration for simple/hybrid modes reusing the shared per-chunk-type `chunk_size` range constants from `fix-chunk-size-range-validation` (#449: Simple 500-5000 characters, Hybrid 100-2048 tokens, Semantic not range-checked) and pure size/overlap relationships; verify boundary, enum, inheritance, and bool-as-int tests against existing chunker semantics. (2h)
- [ ] 3.2 [backend] Add semantic chunker and summarization nested configuration; verify thresholds, provider options, references, and no model initialization. (2h)
- [ ] 3.3 [backend] Add Embeddings configuration and the pure LiteLLM provider contract (open passthrough); verify passthrough, required provider settings, output-column naming, and current embedding fixtures. (2h)
- [ ] 3.4 [backend] Add pure Watsonx and HuggingFace embedding provider contracts; verify required provider settings, closed-provider typo rejection, and no model loading or downloads. (1h)
- [ ] 3.5 [backend] Add Branching and `cfg.Branch` configurations in authoring format; verify predicates, empty fan-out branches, a clear type diagnostic when `Branching` is passed where `Branch` is expected, and compiler-generated branch-reference compatibility. (2h)
- [ ] 3.6 [backend] Add Merge configuration; verify row/column merge choices, `inner_join`/`full_outer`, and compiler-generated input-link compatibility. (1h)
- [ ] 3.7 [backend] Add Noop and EntityCuration configurations and keep DocIdHash internal; verify schema exports, known parameter errors, and entity-schema dependencies using fixtures. (1h)
- [ ] 3.8 [backend] Add KeywordCount configuration (`keywords`, `match_mode`, `language`, `lemmatizer_model`, `case_sensitive`, `whole_word`, `unicode_normalization`, `allow_overlapping`, inherited `doc_column`) matching `openspec/specs/backend/keyword-count-operator/spec.md`; verify keyword count/length/padding checks and literal-mode duplicate and stem-mode collision checks statically, with no spaCy model loaded; lemma-mode normalization collisions (`LemmaMatcher`) and `lemmatizer_model` installation checks remain deferred to execution. (1h)
- [ ] 3.9 [backend] Add DocumentClassifier configuration and pure provider selection; verify confidence range, document-type mapping/list forms, and current classification examples. (2h)
- [ ] 3.10 [backend] Add PIIAndHAP configuration (`pii_and_hap_extract_redact`) including independent PII/HAP providers and redaction settings; verify provider fallback, threshold boundaries, Presidio restrictions, and current fixtures. (2h)
- [ ] 3.11 [backend] Add DocQuality configuration; verify actual source defaults and supported metric choices statically. (1h)
- [ ] 3.12 [backend] Add LanguageDetect configuration; verify supported provider choices and static validation without language-model initialization. (1h)
- [ ] 3.13 [backend] Add Readability configuration; verify supported metric choices and static validation without runtime state. (1h)
- [ ] 3.14 [backend] Add Redaction configuration; verify regex/pattern errors, required features, and legacy unsupported-key rejection. (1h)
- [ ] 3.15 [backend] Add ExactDedup configuration; verify required features, legacy unsupported-key rejection, and static validation without runtime state. (1h)
- [ ] 3.16 [backend] Add MLEnrichment configuration; verify required features, legacy unsupported-key rejection, and no NLTK downloads during authoring. (1h)
- [ ] 3.17 [backend] Add SQLFilter configuration; verify filter expression checks and static validation without runtime state. (1h)
- [ ] 3.18 [backend] Update `docs/reference/OPERATORS.md` functional parameter sections (chunker, embeddings, branching, merge, noop, entity curation, keyword count) and schema-only example fixtures; verify documented parameters and defaults agree with the new schemas. (1h)
- [ ] 3.19 [backend] Update `docs/reference/OPERATORS.md` quality parameter sections (classifier, doc quality, ededup, language detection, ML enrichment, PII/HAP, readability, redaction, SQL filter); verify documented parameters and defaults agree with the new schemas. (1h)
- [ ] 3.20 [backend] Add verified Python (`docpipe.config`) examples for every functional and quality operator to their operator READMEs and the guide catalog; verify each example builds offline and round-trips through `to_dict()`. (2h)

## 4. Destination configuration contracts and catalog coverage

- [ ] 4.1 [backend] Add VectorDB top-level configuration and OpenSearch provider configuration including mappings and provider resource settings; verify required index configuration and static validation without a client or index operation. (2h)
- [ ] 4.2 [backend] Add Milvus provider configuration and supported aliases using existing schema contracts; verify collection settings, passthrough policy, and existing vector-store fixtures. (2h)
- [ ] 4.3 [backend] Extract the pure `WeaviateConfig` schema into `src/docpipe/core/operators/configuration/providers/` and re-export it from `core/operators/vectordb/adapters/outbound/weaviate/config.py`; verify Python, CLI, and REST accept valid Weaviate settings and flag the same invalid fields without connecting to a server or importing `vectordb/__init__.py`. (2h)
- [ ] 4.4 [backend] Extract the pure `SingleStoreConfig` schema (`core/operators/vectordb/adapters/outbound/singlestore/config.py`) into the shared providers package and re-export it; make it closed (it currently ignores unknown keys), keep the `ssl_mode="disable"` with password rule, identifier and range checks, and mark `password` secret-bearing; verify Python, CLI, and REST accept valid SingleStore settings and flag the same invalid fields without connecting to a server or loading the SingleStore client. (2h)
- [ ] 4.5 [backend] Add DocumentSet configuration; verify current required fields and table-column prerequisites. (1h)
- [ ] 4.6 [backend] Add StorageOutput mode/format/structure configurations; verify current mode-required fields and table-column prerequisites. (2h)
- [ ] 4.7 [backend] Add EntityStore configuration (`data_backend`, `database_path`, `schema`, `table_prefix`) matching the operator's constructor checks, including rejection of PostgreSQL connection settings in operator configuration; verify the backend enum and table-prefix pattern statically, with no database opened. (2h)
- [ ] 4.8 [backend] Adapt the filesystem destination schema for pure inspection; verify destination path checks remain deferred to execution. (1h)
- [ ] 4.9 [backend] Adapt the S3 destination schema (including IBM COS) for pure inspection; verify credential references and runtime checks remain deferred. (1h)
- [ ] 4.10 [backend] Adapt the SharePoint destination schema (including the OneDrive alias); verify alias-specific schema selection and nested errors using current fixtures. (1h)
- [ ] 4.11 [backend] Adapt the Google Drive destination schema; verify nested errors, references, and no network probes during authoring. (1h)
- [ ] 4.12 [backend] Adapt the Box destination schema (Dropbox is a source only; no Dropbox destination exists); verify nested errors and no network/path probes during authoring. (1h)
- [ ] 4.13 [backend] Expose lightweight `docpipe.config` imports and add the registry-driven coverage test: every public registry class (23 today, including `keyword_count`, `entity_store`, and `pii_and_hap_extract_redact`) has a typed model, every provider directory under `core/operators/ingest/.../sources`, `storage/.../destinations`, and `vectordb/.../outbound` has a registered pure schema (so new providers fail until covered), optional runtime packages can be absent, and `doc_id_hash` has no public typed export. (2h)
- [ ] 4.14 [backend] Update `docs/reference/OPERATORS.md` storage/vector-store sections and add verified Python examples for `vectordb` (OpenSearch, Milvus, Weaviate, SingleStore), `document_set`, `entity_store`, and `storage_output` to their operator READMEs and the guide catalog; verify schema-only fixture parity and links without updating CHANGELOG.md. (2h)

## 5. Shared static validation and metadata

- [ ] 5.1 [backend] Add the pure flow parameter validation service with normalized diagnostic aggregation and partial-editor mode; render Pydantic errors with the existing `format_pydantic_errors` and convert to the existing `ValidationAlert`/`FlowValidationException` types without adding a new formatter; verify effective settings, multi-error aggregation, and no runtime constructors using spies. (2h)
- [ ] 5.2 [backend] Reuse the existing offline Vault policy checks (`inspect_node_references`, `SECRET_FIELDS`, `allowed_paths`, `allowed_destinations`) in the pure service; verify permitted password references pass while Vault references in `index_name` or disallowed paths fail, without contacting Vault. (1h)
- [ ] 5.3 [backend] Extract pure input/output feature resolution for ingestion and extraction; verify propagation fixtures match current metadata, including configured column names. (2h)
- [ ] 5.4 [backend] Extract pure input/output feature resolution for embeddings and chunking; verify propagation fixtures match current metadata, including configured column names. (1h)
- [ ] 5.5 [backend] Extract pure branch/merge feature checks; verify missing filter columns, join keys, merge schema compatibility, and overlapping branch fixtures. (2h)
- [ ] 5.6 [backend] Extract pure quality/functional feature checks; verify required-column and produced-column fixtures for each quality and functional operator. (2h)
- [ ] 5.7 [backend] Extract pure storage/vector/ACL feature checks and wire the static path through FlowValidator; verify existing DAG constraints, terminal warnings, and custom coverage warnings without constructing operators. (2h)
- [ ] 5.8 [backend] Derive representable parameter metadata from shared schemas while preserving labels/features and availability; verify existing metadata DTO shape, internal filtering, provider defaults, and schema agreement tests. (2h)
- [ ] 5.9 [backend] Document static versus execution validation and custom coverage limits in the reference; verify examples demonstrate warnings separately from errors and preserve existing message codes. (1h)

## 6. Entrypoint and execution integration

- [ ] 6.1 [backend] Route manager and CLI validation (`--validate`) through the pure service while preserving existing result dictionaries and exit behavior; verify focused manager/CLI tests, offline paths, and missing-provider diagnostics. (2h)
- [ ] 6.2 [backend] Integrate shared schemas into REST `validate_flow` for authoring and Elyra inputs; verify HTTP 200 envelopes, node/field errors, no persistence, offline behavior when OpenSearch is down, and equivalent Python/JSON/Elyra fixtures. (2h)
- [ ] 6.3 [backend] Integrate shared schemas into the operators metadata service (`GET /api/v1/operators/metadata`); verify response shape, labels, categories, availability flags, and schema agreement. (2h)
- [ ] 6.4 [backend] Preserve feature-enrichment tolerance for incomplete editor flows and retain the editor's live OpenSearch/VectorDB index schema lookup in `FlowEnrichmentService`; verify warnings, partial enrichment, live schema lookup behavior, and request deep-copy tests. (2h)
- [ ] 6.5 [backend] Add parameter preflight on the final merged settings (saved flow plus job-run overrides) after the cancellation check and before runtime resource initialization, failing always (no warn mode or toggle) and not bypassed by `disable_validation`; verify rejection before operators or adapters are initialized, graph-validation bypass retaining parameter checks, existing runtime precedence (top-level job-run values masked by explicit saved node values), and cancelled runs skipping preflight. (2h)
- [ ] 6.6 [backend] Pass node-scoped job-run overrides to node validation and add schema-driven canonical decoding of stringified REST `configuration` values; verify `{"batch_size": "100"}` is accepted, `"large"` for an integer field is rejected with node and field diagnostics, and node-scoped native values are validated strictly. (2h)
- [ ] 6.7 [backend] Revalidate resolved references, accepting `SecretValue` in secret-bearing fields without `str` coercion, and retain resource availability/runtime checks; verify referenced type errors, redacted failures, missing-source runtime errors, and schema-less custom hooks. (2h)
- [ ] 6.8 [backend] Update validation and migration documentation (`docs/guides/` and `docs/reference/`) for the stricter behavior as a compatibility change: list the rejected categories (unknown keys, invalid scalar types, out-of-range values), corrected examples, the `disable_validation` behavior (graph validation only), and remediation through `--validate` and `validate_flow`, applying equally to saved flows; verify documented CLI/REST cases against entrypoint tests. (1h)

## 7. Public Python flow authoring

- [ ] 7.1 [backend] Add `Flow`/`OperatorSpec` node storage and lightweight public exports with detached configuration snapshots, keeping the domain `Flow` model unexported and aliased where both are imported; verify duplicate names, optional imports, fluent returns, and caller-mutation isolation. (2h)
- [ ] 7.2 [backend] Implement atomic `connect`/`connect_chain` with named-output and graph checks; verify unknown nodes/outputs, duplicate edges, cycles, self-edges, and failed-chain rollback. (2h)
- [ ] 7.3 [backend] Implement authoring dictionary import/export and preserve explicit flow IDs through AuthoringFlow; verify JSON round trips, references, deterministic order, inheritance, and compiler branch/merge links. (2h)
- [ ] 7.4 [backend] Add the validation report and `raise_for_errors()` (raising `FlowValidationException`) and connect `Flow.validate()` to the static services; verify error aggregation, warning-only validity, missing features, and no runtime resource access. (2h)
- [ ] 7.5 [backend] Delegate execution and metadata/log retrieval to DocpipeFlowManager with existing options and custom packages; verify manager call arguments, deep copies, micro-batching defaults/overrides, and repeated execution isolation. (2h)
- [ ] 7.6 [backend] Add generic custom-component authoring through `OperatorSpec` with selected schema resolution; verify custom built-in overrides, schema-less coverage warnings, disabled-custom behavior, and factory priority. (2h)
- [ ] 7.7 [backend] Restructure `docs/guides/PYTHON_API_GUIDE.md` as the primary Python authoring and execution guide (leading with `Flow` and `docpipe.config`, retaining `DocpipeFlowManager` file/dictionary usage), and document the division of responsibilities with `docs/guides/FLOW_AUTHORING_FORMAT.md` (portable JSON/dict format) and `docs/reference/OPERATORS.md` (per-operator parameters) with cross-links; verify links and that `DocIdHash` is excluded from the public catalog. (2h)
- [ ] 7.8 [backend] Add the linear output/vector-store and conditional branch/row-merge examples to the guide; verify the examples compile and offline test fixtures exercise each graph. (2h)
- [ ] 7.9 [backend] Add the dual-embedding/column-merge example, link the guide from existing documentation, and note the issue's proposed API versus delivered API; verify the fixture exercises both column join modes offline. (1h)

## 8. Integration verification

- [ ] 8.1 [backend] Run differential `Flow`-versus-dictionary execution tests using local fixtures and stubbed expensive services; verify equivalent table schemas/content/metadata, independent branch matches, duplicate-ID row rejection, both column join modes, and separate output leaves. (2h)
- [ ] 8.2 [backend] Run cross-surface validation parity tests across public schemas, metadata, CLI, manager, REST, and Elyra; verify literal/reference combinations, globals, aliases, provider passthrough, Weaviate and SingleStore parity, and partial editor flows. (2h)
- [ ] 8.3 [backend] Run resource-side-effect tests across construction, serialization, and static validation; verify no model loading, downloads, database opens, path-existence checks, service probes, or filesystem writes, and the configuration import denylist. (2h)
- [ ] 8.4 [backend] Sweep `sample_flows/` (every JSON flow, including `advanced`, `custom_operators`, `operators`, `quickstart`, `storage_output`, `use_cases`, and `vectordb`) through the strict schemas; verify each flow validates offline and correct any flow that carried an ignored malformed field, listing each fix. (2h)
- [ ] 8.5 [backend] Sweep `frontend/public/parameterDefs/*.json` against the shared schemas with a conformance test comparing parameter names, types, defaults, choices, and requiredness; verify the editor still loads its definitions and edit only JSON data that disagrees with the schemas (no component, Redux, BFF, or SCSS changes). (2h)
- [ ] 8.6 [backend] Activate the venv and run focused existing manager/compiler/config/operator/API tests plus affected backend regressions; verify failures introduced by strict validation are corrected or documented without changing runtime algorithms. (2h)
- [ ] 8.7 [backend] Statically type-check all public `Flow` and `docpipe.config` examples (all 23 public components plus linear, branch/merge, and dual-embedding flows) with `mypy` (and `pyright` when available); verify keyword-argument autocomplete/inference and that parameter typos or invalid scalar types are flagged statically. (2h)
- [ ] 8.8 [backend] Run required backend Ruff/mypy checks and a wheel build using the existing project tooling; verify public imports and guide examples from the built package and record unrelated baseline failures separately. (2h)
- [ ] 8.9 [backend] Run `openspec validate add-python-flow-builder --strict`, verify documentation links and catalog coverage, and review the final diff for scope; verify no main specs, archived changes, frontend component files, or CHANGELOG.md were modified. (1h)

## Workflow follow-up

- Review the planning artifacts before explicitly starting the apply workflow.
- After implementation review and tests pass, archive through the OpenSpec archive workflow; do not edit main specs directly.
- If committing/pushing is subsequently requested, use signed-off commits and the prescribed branch-diff pre-commit checks; do not run pre-commit with `--all-files`.
