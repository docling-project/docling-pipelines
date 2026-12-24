# Changelog

All notable changes to `docling-pipelines` will be documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versioning follows [Semantic Versioning 2.0.0](https://semver.org/).

---

## [Unreleased]

---

## [2.2.0] - 2026-12-21

### Added

- Node-level failure resumption (`enable_failed_doc_resumption`) to resume failed documents from stored intermediate node outputs and report exhausted retries (#540, #541)
- Slack ingest source provider (`SlackIngestProvider`) in `IngestSourceOperator` and reference Slack RAG bot application (#880, #929)
- `KeywordCountOperator` (`keyword_count`) functional operator for document keyword frequency counting, with UI palette entry and properties panel (#732, #941, #954)
- Vision-Language Model (VLM) extraction support for the `docling_serve` provider in `ExtractOperator` (#892)
- PostgreSQL advisory locks and `portalocker` cross-process file locking for distributed storage coordination (#691)
- OpenTelemetry Docker Compose stack with Jaeger, Prometheus, and Grafana (#777)
- OpenLineage Docker Compose stack with Marquez (#785)
- All-in-one distributed Docker deployment configuration (#889, #904)
- `after_batch_complete` lifecycle event in flow orchestration (#881)
- Weaviate provider configuration in the VectorDB UI properties panel (#718)
- UI run-level error reporting and node empty-state inspection (#901)
- Exposed index type and algorithm selection in the VectorDB feature mapping tearsheet (#739)

### Changed

- **Breaking:** Renamed PII & HAP operator `short_name` from `pii_and_hap` to `pii_and_hap_extract_redact` (#890)
- Decentralized feature propagation logic from orchestrator into individual operators (#648, #654)
- Established Redux as the single source of truth for operator metadata across UI panels (#905, #954)
- Reorganized repository deployment artifacts into `deployments/docker/` and `deployments/kubernetes/standalone/` (#956)
- Unified feature stack Dockerfiles using the `EXTRAS` build argument (#970)
- Replaced IBM copyright headers with standard SPDX license identifiers (#958)
- Upgraded DuckDB table conversions from deprecated `fetch_arrow_table` to `to_arrow_table` (#827)

### Fixed

- Sanitized and masked credentials in logged/raised REST client URLs and nested parentheses (#749)
- Prevented LiteLLM API keys and base URLs from leaking into global process state (#878)
- Enforced session validation on BFF proxy and blocked unauthenticated `/api/v1` fallthrough (#875)
- Preserved job run `user_id` across execution startup (#856)
- Rejected empty OIDC subjects and refreshed YAML role mapping cache on reload (#863)
- Fixed Milvus adapter querying unloaded collections and silently ignoring query failures (#773)
- Persisted default `auth_type` for Milvus and skipped binary vector features without explicit dimensions (#789, #847)
- Validated Weaviate custom endpoint settings and documented TLS / hybrid search (#781, #942)
- Standardized Pydantic validation error rendering and closed configuration error leaks (#627)
- Corrected OpenLineage branch/merge node inputs and terminal events for skipped nodes (#830)
- Corrected duplicate flow name validation across Create and Edit dialogs (#748)
- Handled whitespace-only and empty `base_dir` configurations gracefully in incremental metadata and assets (#872, #874, #886)
- Preserved `ConnectionError` and `TimeoutError` exceptions in Ollama batch embeddings (#884)
- Tagged `allowed_users` as a mandatory feature in `ACLOperator` and rejected malformed SharePoint bearer tokens (#812, #814)
- Hardened Google Drive and SharePoint runtime diagnostic logging (#814)
- Removed obsolete credentials field from `StorageOutputOperator` (#735)
- Documented class member ordering standards and exceptions for project codebase (#666, #733)
- Dependency updates including `google-re2` 1.1.20261208, `pydantic-settings` 2.16.4, `sqlalchemy` 2.1.10, `filelock` 4.3.3, `weaviate-client` 4.25.1, `openai` 3.61.0, `pymilvus` 3.0.4, `lxml` 6.2.1, and frontend packages (#757, #792, #808, #809, #810, #834–#844, #858, #909–#917)

---

## [2.1.1] - 2026-11-30

### Added

- Backend and frontend authentication and role-based access control (RBAC) with session cookies, `Role` permissions, ownership enforcement, and audit logging (#591, #594)
- Weaviate vector store adapter in `VectorDBOperator` with projected mappable features, sparse vector exclusion, and required BM25 content mapping (#549, #643, #719)
- Milvus GPU index support (`vector_mode` and opt-in CPU fallback), binary vector indexes, embedding quantization, and frontend Milvus binary vector and GPU metric configuration (#452, #507, #559, #641)
- Graph execution engine and streaming orchestrator integrated with the Kafka listener, operator cleanup, and streaming branch routing (#523, #525, #530)
- Support for additional Docling file formats in `ExtractOperator` (#555)
- Local Hugging Face HAP detection provider in `PIIAndHAPAnnotator` (#613)
- `presidio` and `huggingface` optional extras in `docling-pipelines-slim` with clearer install hints (#746)
- Slim Docker build profile (`BUILD_PROFILE=slim`) for Docling Serve and event-streaming deployments (#722)
- Secrets Guide (`docs/guides/SECRETS_GUIDE.md`) and Vault sample flows (#646)

### Changed

- **Breaking:** Authentication is enabled by default for the REST API and bundled UI; `JWT_SECRET_KEY` is required on startup, or set `DOCPIPE_AUTH_ENABLED=false` for local unauthenticated use (#595)
- **Breaking:** Custom operators are disabled by default and load only when `DOCPIPE_ENABLE_CUSTOM_OPERATORS=true` (or `enable_custom_operators=True`); all `/api/v1/custom_operators` routes require authentication (#572)
- Hardened `PIIAndHAPAnnotator` WatsonX detection client extraction and configuration defaults (`WatsonxPIIAndHAPConfig`) (#557, #571, #624)
- Centralized BFF proxy error handling, path segment encoding, and upstream error logging (#547)
- Kept `AbstractOperator` imports lightweight for isolated worker startup (#604)

### Fixed

- OpenLineage job and intermediate dataset naming aligned with the OpenLineage standard (#737, #738)
- OpenTelemetry `record_exception` now sets `ERROR` status when given a span (#714)
- Fixed retention of deleted documents to keep vector store synchronization accurate (#478)
- Qualified PostgreSQL schema and used atomic `ON CONFLICT` upserts in incremental metadata tracking (#729)
- Percent-encoded `#`, `?`, and `%XX` in filesystem source URLs (#653), escaped Google Drive folder names and guarded log helpers against missing files/unknown types (#686), and compared resolved log file paths (#734)
- Matched OneDrive SharePoint URL detection during ingestion (#751)
- Accepted `credentials_path` in the Box destination adapter (#608) and pointed Box install hints to `box-sdk-gen` (#754)
- Listed ingest-skipped documents and preserved CRLF line endings in job run reports (#769)
- Wrote chunk text to the Milvus `content` field when content is unmapped (#621)
- Retried only HTTP 404 responses in Docling, detected format errors precisely, and preserved `additional_formats` (#716)
- Flow validation fixes: used `Path.is_relative_to` for `base_dir` checks (#679), reported conversion errors as structured validation failures (#688), and aligned last-operator warnings with Vector DB / Storage palette labels (#694)
- Job management fixes: preserved topological node ordering in job stats/status responses (#528) and reported total matching job runs beyond the current page (#414)
- Docker deployment fixes: fixed BFF and all-in-one deployment (#715) and forwarded `DOCPIPE_INGEST_ALLOWED_PATHS` to the all-in-one `docpipe` container (#740)
- Frontend fixes: live duration display for in-progress flow runs (#545), run completion/failure notifications (#619), Elyra `RunStatusTopPanel` Redux store provider (#744), node suggestion panel open/close behavior (#574), and TypeScript compilation fixes in frontend and BFF (#506, #651)
- Fixed keys and arguments in API documentation examples (#742)
- Security and dependency updates across backend, `slim`, and `frontend`, including `pyarrow` 26.0.1, `fastapi` 0.150.0, `transformers` 5.24.1, `cryptography` 50.0.2, `oauthlib` 4.0.1, and `follow-redirects` 1.16.2 (#535, #550, #561–#570, #578, #593, #626–#638, #696–#705, #720, #758–#767)

### Security

- Secret management hardening: `SecretValue` and secret-capable field declarations, shared scoped `resolve_node_config` resolver (moving ingest credentials out of `global_config`), adapter-entry credential reveal, fail-closed Vault client on malformed references, and non-resolving reference handling in validation, enrichment, and lineage (#579, #587, #588, #589, #590, #617)
- Per-run `SecretRegistry`, log and sink scrubbing filters, secret resolution audit trail, sanitized third-party exception messages at secret-bearing catch sites, and stopped persisting SharePoint/OneDrive credentials in document metadata (#582, #583, #596, #600)
- Untrusted custom operator isolation: trust-class tagging with AST metadata inspection, isolated worker execution with declared secret handoff, dotenv loading blocked in isolated workers, uploader-restricted writes when secrets are in use, and `docpipe.audit` logging for custom operator changes (#585, #601, #603, #605, #606, #712)
- Hardened `SQLFilterOperator` DuckDB configuration and cached OIDC discovery metadata (#730)

---

## [2.1.0] - 2026-11-04

### Added

- File event support (`created`, `modified`, `deleted`) in the Box (#347), Dropbox (#348), SharePoint (#453), Google Drive (#398), and OneDrive (#482) ingest source adapters
- Kafka event streaming integration, routing-key event mapping REST API (`/api/v1/event_mappings`), persistent mapping storage, and Docker Compose deployment with Kafka (#162, #233, #234)
- `EntityStoreOperator` (`entity_store`) for storing curated entities in DuckDB or PostgreSQL, with upserts and automatic schema evolution (#184)
- PostgreSQL repositories for document library and document set assets (#185)
- Filesystem ingestion of top-level ZIP, TAR, TAR.GZ, TGZ, and GZ archives (#217)
- Local Presidio PII detection provider (`pii_provider: "presidio"`) and capability-based detection port split in `PIIAndHAPAnnotator` (#187)
- VLM-based entity extraction from binary documents (#287)
- `DocumentClassProvider` port and static implementation (#285)
- CPU and GPU Docker build support (`COMPUTE_BACKEND` build arg) (#216)
- OpenSpec specification files covering backend and frontend capabilities (#155)
- Unified `Commit Verification` workflow (`.github/workflows/commit-verification.yml`) enforcing DCO sign-off, GPG verification, and PR template completeness on every PR; replaces `dco-advisor.yml` (#188, #189, #275, #308, #332)
- Project `CODE_OF_CONDUCT.md` (#325) and `dependabot.yml` configuration (#206)

### Changed

- **Breaking:** `VectorDBOperator` manages index creation and validation automatically; the legacy `create_index` option is ignored with a warning (#328)
- Cross-document embedding sub-batching in `EmbeddingsOperator` for higher embedding throughput (#191)
- Enhanced `EdedupOperator` with persistent deduplication registry storage (#270)
- Reuse Docling converters across documents and batches through a bounded process-wide pool (#190)
- Load Vault configuration through the shared configuration loader (#247)
- Hoisted hot-path imports in `ExtractOperator` (#142)
- Migrated regular expression matching from `re` to `google-re2` across operator hot-paths for ReDoS hardening (#240)
- Replaced `TagInput` with explicit Add button and table for provider list fields in the frontend (#273)
- Migrated hard-coded user-facing strings in frontend components and pages (#208, #251)
- Updated repository references from `IBM` to `docling-project` (#249)
- `sample_flows/README.md` — synchronized existing JSON flow catalog and storage output examples (#228, #237)

### Fixed

- Report missing `provider` in `IngestSourceOperator` during flow validation (#364)
- Retry `watsonx` embedding requests up to 3 times with jittered backoff (#350)
- Custom operator loader now properly loads discovered package operators (#327)
- Corrected OpenSearch image tag and Ollama healthcheck in the all-in-one Docker Compose file (#335)
- `docling-pipelines-slim` packaging fixes: added `dropbox`, `milvus-lite`, and `python-multipart` to base dependencies (#281) and included parent `src/docpipe` sources in wheel builds (#235, #274)
- LDAP authentication security hardening (#186)
- Replaced non-ASCII characters in logger messages (#232) and enforced lazy formatting in language detection adapters (#245)
- Security and dependency updates across backend, `slim`, and `frontend` (#236, #252, #269, #310–#336)

---

## [2.0.1] - 2026-10-09

### Added

- `docs/integrations/openlineage/OPENLINEAGE_GUIDE.md` — new integration guide covering OpenLineage support: installation, enabling, configuration reference (all env vars, HTTP and File transport), emission modes (flow vs operator), Marquez integration and architecture, event catalog by mode, custom facets reference, and a step-by-step guide for adding a custom lineage client (#178, #212)
- UI beta/experimental notice across the web application and documentation (#214)
- CI notebook validation with `nbQA` (#203)

### Changed

- Bumped `docling` and `docling-slim` from `2.130.0` to `2.132.0` (#204, #205)
- Reduced cognitive complexity in flow validation and converters (#199)

### Fixed

- Flow run report generation fix (#220)
- Empty `vlm_pipeline` and `asr_pipeline` objects enable their respective pipelines with defaults; omitted or `null` blocks keep them disabled. The default VLM preset is `granite_docling` (#123)

---

## [2.0.0] - 2026-10-07

### Added

- `SummarizationOperator` — standalone document-level LLM summarization with sentence-aware map-reduce support (#114)
- `docs/integrations/openlineage/OPENLINEAGE_GUIDE.md` — new integration guide covering OpenLineage support: installation, enabling, configuration reference (all env vars, HTTP and File transport), emission modes (flow vs operator), Marquez integration and architecture, event catalog by mode, custom facets reference, and a step-by-step guide for adding a custom lineage client.
- React frontend UI with Elyra-based pipeline canvas, per-operator properties panels, project/flow management, and Node.js BFF layer; bundled into the wheel and served at `/ui/` (#58)
- `StorageOutputOperator` — writes processed documents to a configurable destination with `processed_content`, `refetch_original`, and `comprehensive_export` modes (#58)
- `S3DestinationAdapter` — writes to S3 / IBM COS / MinIO with env-var credentials and bucket pre-flight validation (#58)
- `SharePointDestinationAdapter` — writes to SharePoint document libraries via Microsoft Graph API (#58)
- `GoogleDriveDestinationAdapter` — writes to Google Drive with resumable uploads and Service Account / OAuth2 auth (#58)
- `onedrive` provider alias for `SharePointDestinationAdapter` (#58)
- `ibm_cos` provider alias for `S3DestinationAdapter` (#58)
- Hierarchical multi-source path namespacing when `ingest_source` is configured with multiple `paths` (#58)
- Dropbox ingest source adapter with OAuth2 auth, cursor pagination, and extension/size filters (#44)
- Milvus Lite support (`auth_type: "lite"`) for container-free local vector storage in `VectorDBOperator` (#56)
- Full OCR engine exposure — `ocr.engine`, `ocr.mode`, `ocr.enabled`, and `ocr.engine_options` in `ExtractOperator` provider config (#58)
- GPU acceleration for `ExtractOperator` via `standard_pipeline.accelerator` in `provider_config` (#58)
- DocLang auto-transcoding support across extraction, redaction, and vector DB operators (#60)
- HashiCorp Vault integration — `vault://` URI scheme for resolving secrets in flow configs at runtime (#58)
- OpenLineage dependencies, domain models, port interfaces, application service, adapters, and orchestrator wiring (#62, #112)
- Kafka event streaming setup with JSON Schema support (#156)
- Cascade deletion of associated job runs when a flow is deleted (#158)
- `progress_timestamp` field on `JobStats`, DTOs, mappers, and storage adapters (#67)
- `docling-pipelines-slim` package variant excluding heavyweight operator dependencies (#58)
- Docker and Docker Compose configurations for API and UI deployment (#173, #200, #201)
- Comprehensive Vitest unit test suite for the frontend (149 files, 2155+ tests) (#81)
- Flow execution defaults `enable_micro_batching` to `true` when not set in the flow (#58)
- Deprecation policy (`docs/guides/DEPRECATION_POLICY.md`) and migration guide template (#58)
- Release process documentation (`RELEASE_PROCESS.md`) (#58)

### Changed

* **Breaking:** `IngestSourceOperator` migrated from `connection_params` + `credentials` to unified `provider_config`; all 8 source adapters and all sample flows updated (#152)
* `PIIAndHAPAnnotator` provider selection replaced with decorator-based `PIIAndHAPDetectionFactory` registry (#76)
* 33 self-free instance methods converted to `@staticmethod` across `FlowValidator`, `AuthoringCompiler`, `FlowExecutionReporter`, `MetadataAggregator`, and `IncrementalUpdateService` (#139)
* 18 self-free per-document hot-path methods converted to `@staticmethod` across `ReadabilityMetrics`, `JobReportGenerator`, `EmbeddingsOperator`, and `DuckDBTableStorage` (#139)

### Fixed
- Empty `vlm_pipeline` and `asr_pipeline` objects enable their respective pipelines with defaults; omitted or `null` blocks keep them disabled. The default VLM preset is `granite_docling` (#123).
- Storage output now accepts cloud destination credentials and S3 `key_prefix` saved by the UI, resolves environment variables for `endpoint_url` and `region` (#176), retains support for separate `credentials` and legacy S3 `prefix`, and reads ingest source paths from normalized `provider_config`
- Separated `flow_id` from `flow_name` in `JobStats` (#179)
- Exposed numeric field constraints in operator metadata and enforced them in the provider-specific config UI (#137)
- Auto-applied `provider_config` defaults on node drop and panel open (#90)
- Updated JupyterLab to 4.6.4 in the full and slim notebooks extras to resolve security alerts (#51, #168)
- Notification panel now propagates `action_type` from backend validation and fixes stale alert detection (#91)
- Markdown chunking: send extracted content with `.md` filename to preserve source name in chunk metadata (#148)
- Job runs list response now populates the actual flow name instead of a blank value (#118)
- VectorDB enrichment: hydrate connection defaults into `provider_config` before API call (#80)
- Milvus auth fields, validation messages, `auth_type` persistence, advanced JSON validation, and SSL default corrected (#80, #175)
- Frontend wheel build is now mandatory; UI included in the distributed package (#125)
- `PII and HAP` operator validates `provider_config` and `model_id` during flow validation (#105)
- Node execution logs aligned with DAG pipeline order; active duration calculation fixed (#107)
- `scripts/test_examples.py --dry-run` skips prerequisites before probing Ollama or environment (#31)
- S3 benchmark flows use configured prefix and `max_files` without embedding a corpus-wide exclusion list

---

## [1.0.1] - 2026-09-07

### Fixed

* **`docling-pipelines-api` console command** — The entry point previously pointed at the FastAPI `app` object (`docpipe.api.main:app`), causing a `TypeError` on invocation. A `run()` launcher function has been added to `src/docpipe/api/main.py` and `pyproject.toml` now registers `docpipe.api.main:run` as the entry point. Running `docling-pipelines-api` now correctly starts a Uvicorn server on `127.0.0.1:8080`.

* **Ruff PTH123 compliance** — Replaced `open()` calls with `Path.open()` across the codebase.

### Changed

* Bumped vulnerable dependencies flagged by Dependabot.

---

## [1.0.0] - 2026-08-28

### Added

* Modular operator-based data processing framework for building document curation pipelines
* **Extract operators**: `ExtractOperator` with support for Docling document extraction, entity extraction, and multiple output modes
* **Ingest operators**: `IngestLocalOperator`, `IngestSourceOperator` with support for local filesystem, S3, Azure Blob, Google Cloud Storage, and Box
* **ACL operators**: `ACLOperator` for access control list management
* **Functional operators**: `ChunkerOperator`, `EmbeddingsOperator`, `BranchingOperator`, `NOOPOperator`, `MergeOperator`, `EntityCurationOperator`, `DocIdHashOperator`
* **Quality operators**: `EdedupOperator`, `RedactionOperator`, `LanguageDetect`, `SQLFilterOperator`, `DocumentClassifierOperator`, `ReadabilityOperator`, `PIIAndHAPAnnotator`, `MLEnrichmentOperator`, `DocQuality`
* **Storage operators**: `DocumentSetOperator` for document set management
* **VectorDB operators**: `VectorDBOperator` with OpenSearch adapter
* DAG-based flow execution model defined via JSON flow configuration files
* Prefect orchestration layer for parallel execution and task dependency management
* FastAPI REST service with OpenAPI / Swagger documentation
* CLI entry point (`docling-pipelines`) for flow execution, validation, and operator listing
* Python library interface via `DocpipeFlowManager`
* PyArrow table format for all inter-operator data transfer
* JSON structured logging (`DS_LOG_JSON=True`) via `ConditionalFormatter`
* Sensitive data sanitisation (`sanitize_sensitive_data()`) in REST API calls
* Job run tracking with metadata aggregation
* `detect-secrets` pre-commit hook integration
* SonarQube, ruff, mypy, and Mend CI quality gates
* Comprehensive documentation under `docs/`

[Unreleased]: https://github.com/docling-project/docling-pipelines/compare/v2.1.1...HEAD
[2.1.1]: https://github.com/docling-project/docling-pipelines/compare/v2.1.0...v2.1.1
[2.1.0]: https://github.com/docling-project/docling-pipelines/compare/v2.0.1...v2.1.0
[2.0.1]: https://github.com/docling-project/docling-pipelines/compare/v2.0.0...v2.0.1
[2.0.0]: https://github.com/docling-project/docling-pipelines/compare/v1.0.1...v2.0.0
[1.0.1]: https://github.com/docling-project/docling-pipelines/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/docling-project/docling-pipelines/releases/tag/v1.0.0
