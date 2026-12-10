# Design

## Context

See `proposal.md` for motivation and scope. Currently in `src/docpipe/core/operators/extract/`:
- `DoclingLibraryConfig` defines `vlm_pipeline: VlmPipelineConfig | None` and delegates VLM setup to `VlmPipelineOptionsProviderFactory`, whereas `DoclingServeConfig` only defines `ocr`, `pdf_backend`, `table_mode`, and `image_export_mode`.
- `DoclingServeAdapter` builds `self.processing_options` and calls `DoclingServeClient.submit_document()`, which sends `form_data=data` via `RestClient.call_rest_multipart()`. Because `requests` encodes `dict` values in `data=` as key-only form fields rather than JSON strings, any nested dict such as `vlm_pipeline_model_api` would be dropped or malformed unless serialized to JSON.
- In `docling_library`, `OpenAIPipelineOptionsProvider` sets `params={"model_name": vlm_model_name}` instead of `"model"`, while `_converter_cache_key()` on `main` already delegates to `options_fingerprint()` in `src/docpipe/integrations/docling/converter_pool.py`.

## Goals / Non-Goals

**Goals:**
- Allow `docling_serve` users (via CLI, REST service, or Python lib) to select `docling-serve`'s VLM pipeline (`pipeline="vlm"`) using either a server-side preset (`vlm_pipeline_preset`) or a per-request remote VLM endpoint (`vlm_pipeline_model_api` + `enable_remote_services=True`), enabling Chandra OCR 2 (`chandra_ocr2`) running in a separate VLM pod.
- Expose the new `vlm_pipeline` schema cleanly through `ExtractOperator.get_metadata()` and `ExtractOperator.validate()` via `DoclingServeConfig`.
- Add `OperatorConstants.Config.MODEL` (`"model"`) for `OpenAIPipelineOptionsProvider` and `OllamaPipelineOptionsProvider`, and add VLM regression tests for `_converter_cache_key()` (`options_fingerprint()`).

**Non-Goals:**
- No frontend Properties Panel UI changes.
- No changes to upstream `docling-serve` or container images.
- No `allow_external_plugins` / `BaseOcrModel` plugin changes.

## Decisions

### 1. DDD / Hexagonal Layer Boundaries in `extract`
- **Config Schema (`adapters/outbound/text_extraction/docling_serve_config.py`)**: Add `DoclingServeVlmApiConfig` and `DoclingServeVlmPipelineConfig`, attached as `vlm_pipeline: DoclingServeVlmPipelineConfig | None = None` on `DoclingServeConfig`. `ExtractOperator` (`_get_text_extraction_provider_schemas()`) reads `DoclingServeConfig.model_json_schema()` directly, so `GET /api/v1/operators/metadata` and `POST /api/v1/validation/validate_flow` expose and validate the fields with zero route or domain-port changes.
- **Factory (`adapters/outbound/factories/text_extraction_adapter_factory.py`)**: `build_adapter_config()` validates `provider_config.vlm_pipeline` (type check + `DoclingServeVlmPipelineConfig.model_validate(...)`) and forwards it into `docling_serve_config["vlm_pipeline"]`.
- **Outbound Adapter (`adapters/outbound/text_extraction/docling_serve_adapter.py`)**: `DoclingServeAdapter._init_adapter_config()` translates `vlm_pipeline` into `self.processing_options` (`pipeline`, `vlm_pipeline_preset`, `enable_remote_services`, `vlm_pipeline_model_api`) and omits standard `do_ocr` / `ocr_*` options when `vlm_pipeline` is active.
- **Integration Client (`integrations/docling/client.py`)**: `DoclingServeClient._build_options()` preserves `default_options` for standard runs, removes/skips `do_ocr` when `pipeline == "vlm"` if not explicitly needed, and serializes any `dict` values in the final options dict via `json.dumps(v)` so `RestClient.call_rest_multipart()` sends valid JSON form fields.

*Alternative considered:* Adding a separate `vlm_serve` text extraction provider. Rejected because `docling_serve` is the single remote Docling service endpoint and `vlm_pipeline` mirrors `docling_library`'s existing `provider_config.vlm_pipeline` structure.

### 2. `DoclingServeVlmPipelineConfig` & Remote API Mapping
```python
class DoclingServeVlmApiConfig(BaseModel):
    url: str  # Required; normalized to append /v1/chat/completions if absent
    model: str | None = None  # Convenience; mapped to params["model"] if not already set
    api_key: str | None = None  # Convenience; mapped to headers["Authorization"] = "Bearer ..." if absent
    headers: dict[str, str] = Field(default_factory=dict)
    params: dict[str, Any] = Field(default_factory=dict)
    timeout: int = 90
    prompt: str | None = None
    response_format: Literal[
        "doctags", "doclang", "markdown", "deepseekocr_markdown",
        "html", "otsl", "plaintext", "chandra_html", "dots_json",
    ] | None = None
    concurrency: int | None = None

class DoclingServeVlmPipelineConfig(BaseModel):
    preset: str = "granite_docling"
    api: DoclingServeVlmApiConfig | None = None
```
- **Preset-only mode** (`api is None`): Sets `pipeline="vlm"` and `vlm_pipeline_preset=preset`. When `preset == "chandra_ocr2"` and the `docling-serve` instance has `chandra_ocr2` configured, `docling-serve` handles prompt/response format (`CHANDRA_HTML`) and `parse_chandra_html()` natively.
- **Remote API mode** (`api is not None`): Sets `pipeline="vlm"`, `enable_remote_services=True`, and `vlm_pipeline_model_api={...}` (without `vlm_pipeline_preset`, since `docling-serve` rejects mixing `vlm_pipeline_preset` and `vlm_pipeline_model_api`) with normalized `url`, merged `params`/`headers`, `timeout`, defaulted `response_format` (`"chandra_html"` when `preset == "chandra_ocr2"`, `"doctags"` when `preset == "granite_docling"`, else `"markdown"`), and any optional `prompt`/`concurrency` fields.

*Alternative considered:* Reusing `VlmPipelineConfig` (`engine` + untyped `engine_options`) from `docling_library`. Rejected because `docling-serve` does not accept `docling_library` local engine types (`transformers`, `mlx`); a dedicated `DoclingServeVlmApiConfig` makes required fields (`url`) and optional overrides explicit in the JSON schema.

### 3. `OperatorConstants.Config.MODEL` & `_converter_cache_key()` Regression Coverage
- **`OperatorConstants.Config.MODEL` (`operator_constants.py`)**: Add `MODEL: Final[str] = "model"` and use it in `OpenAIPipelineOptionsProvider` (`vlm_pipeline_options_provider.py`), `OllamaPipelineOptionsProvider`, and `DoclingServeAdapter._build_vlm_model_api()` (`docling_serve_adapter.py`).
- **`_converter_cache_key()` (`operator_utils.py` / `converter_pool.py`)**: Already delegates to `options_fingerprint()`, which hashes `pipeline_cls` and serialized `pipeline_options` recursively; add unit tests in `test_docling_converter_pool_reuse.py` locking distinct keys for `chandra_ocr2` vs `granite_docling` and `VlmPipeline` vs `StandardPdfPipeline`.

## Risks / Trade-offs

- **[Risk] `docling-serve` version differences around `vlm_pipeline_model_api` vs `vlm_pipeline_preset`** → Upstream `docling-serve` deprecated `vlm_pipeline_model_api` in newer releases in favor of `vlm_pipeline_preset` + server-side `custom_vlm_presets` / `vlm_pipeline_custom_config`, while older releases require `vlm_pipeline_model_api`. Supporting both `preset` (standalone) and `api` (`vlm_pipeline_model_api` + `enable_remote_services=True`) covers both deployment styles; users can omit `api` when using server-side presets.
- **[Risk] `requests` multipart/form-data dropping nested dicts** → Handled centrally in `DoclingServeClient._build_options()` by `json.dumps()`-ing `dict` values before returning the form-data dict.
- **[Risk] Local macOS Podman testing without CUDA** → Verified locally via both CLI (`docling-pipelines`) and 3-hop FastAPI REST service (`uvicorn docpipe.api.main:app`) using Podman (`quay.io/docling-project/docling-serve-cpu:main` with `DOCLING_SERVE_ENABLE_REMOTE_SERVICES=true`) calling `http://host.containers.internal:8080/v1/chat/completions` backed by a lightweight OpenAI-compatible mock Chandra server.
