# Proposal

## Why

Deployments running `docling-pipelines` as a service alongside `docling-serve` and a dedicated VLM OCR pod (such as Chandra OCR 2 served via vLLM) currently cannot invoke `docling-serve`'s Vision-Language Model (VLM) pipeline (`pipeline="vlm"`), because `DoclingServeConfig`, `DoclingServeAdapter`, and `DoclingServeClient` only forward standard PDF/OCR parameters. In addition, two `docling_library` VLM bugs prevent OpenAI-compatible VLM servers from receiving the standard `"model"` parameter and cause thread-local `DocumentConverter` instances to collide across distinct pipeline configurations.

## What Changes

- **Layers Affected: Backend-only** (no frontend UI, routing, BFF proxy, or Redux changes).
- **`docling_serve` VLM pipeline configuration & forwarding**:
  - Add a typed `vlm_pipeline` configuration block (`DoclingServeVlmPipelineConfig` and `DoclingServeVlmApiConfig`) to `DoclingServeConfig` supporting both:
    1. **Preset mode**: `vlm_pipeline.preset` mapped to `pipeline="vlm"` and `vlm_pipeline_preset=<preset>` (e.g., `"granite_docling"`, `"chandra_ocr2"`, or a server-defined custom preset).
    2. **Per-request remote VLM API mode**: `vlm_pipeline.api` mapped to `pipeline="vlm"`, `enable_remote_services=True`, and `vlm_pipeline_model_api` (`url`, `params`, `headers`, `timeout`, `response_format`, optional `prompt`, `concurrency`), omitting `vlm_pipeline_preset` (since `docling-serve` forbids mixing legacy `vlm_pipeline_model*` and `vlm_pipeline_preset`). When `response_format` (a `Literal` of supported Docling formats) is omitted, it defaults to `"chandra_html"` for `chandra_ocr2`, `"doctags"` for `granite_docling`, and `"markdown"` otherwise.
  - Omit standard OCR parameters when `vlm_pipeline` is active (VLM replaces standard OCR, matching `docling_library`).
  - Update `DoclingServeClient._build_options()` to JSON-serialize nested dict values (such as `vlm_pipeline_model_api`) for multipart/form-data submission.
- **`docling_library` VLM fixes & constants**:
  - Add `OperatorConstants.Config.MODEL = "model"` and update `OpenAIPipelineOptionsProvider.create_pipeline_options()` (plus `OllamaPipelineOptionsProvider` and `DoclingServeAdapter`) to use it instead of `"model_name"` or literal `"model"`.
  - Add VLM regression tests confirming `_converter_cache_key()` (which delegates to `options_fingerprint()` in `converter_pool.py` on `main`) ensures distinct VLM presets and `VlmPipeline` vs `StandardPdfPipeline` never collide.

## Non-goals

- Frontend Properties Panel UI updates for `docling_serve` VLM configuration (`frontend/src/components/PropertiesPanel/CustomPanels/Extract/`).
- Modifying upstream `docling-serve` itself or adding custom VLM presets inside `docling-serve` container images.
- Adding an inline `vllm` engine provider to `docling_library` (remote vLLM pods are accessed via `api` / `api_openai` or via `docling_serve`).
- Exposing `allow_external_plugins` or `BaseOcrModel` custom OCR plugins in `DoclingAdapter`.
- Adding `asr_pipeline` or `standard_pipeline.accelerator` support to `docling_serve`.

## Capabilities

### New Capabilities
<!-- None: backend/extract-operator already exists under openspec/specs/. -->

### Modified Capabilities
- `backend/extract-operator`: `ExtractOperator` text extraction provider contracts, including `docling_serve` VLM pipeline (`preset` and remote `vlm_pipeline_model_api`) configuration/forwarding, `docling_library` OpenAI VLM parameter mapping, and thread-local `DocumentConverter` cache isolation.

## Impact

- **Operators**: `ExtractOperator` (`src/docpipe/core/operators/extract/extract_operator.py`) — schema exposure and validation via `DoclingServeConfig`.
- **REST API routes**: `GET /api/v1/operators/metadata` and `POST /api/v1/validation/validate_flow` automatically reflect the updated `DoclingServeConfig` JSON schema without route handler edits.
- **Adapters & Factories**: `DoclingServeConfig` (`docling_serve_config.py`), `TextExtractionAdapterFactory` (`text_extraction_adapter_factory.py`), `DoclingServeAdapter` (`docling_serve_adapter.py`).
- **Integration Clients & Utils**: `DoclingServeClient` (`src/docpipe/integrations/docling/client.py`), `OpenAIPipelineOptionsProvider` (`src/docpipe/integrations/docling/vlm_pipeline_options_provider.py`), `OperatorUtils` (`src/docpipe/core/operators/operator_utils.py`), `OperatorConstants` (`src/docpipe/core/constants/operator_constants.py`).
- **Storage**: No DuckDB/Postgres or PyArrow schema changes.
- **Documentation & Tests**: Unit tests for config validation, adapter mapping, multipart serialization, OpenAI VLM params, and converter cache keys; operator docs in `docs/operators/extract/extract_operator_readme.md` and `docs/reference/OPERATORS.md` (using Granite Docling V2 `ibm-granite/granite-docling-v2-2b` with `doclang` as the canonical remote VLM example); curated sample flow `sample_flows/operators/docling_serve_vlm_extraction.json` registered in `sample_flows/README.md`.
