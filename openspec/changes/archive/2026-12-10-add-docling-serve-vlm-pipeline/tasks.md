# Tasks

## 1. Config Schema & Constants

- [x] 1.1 [backend] Add `DoclingServeVlmApiConfig` and `DoclingServeVlmPipelineConfig` and attach `vlm_pipeline: DoclingServeVlmPipelineConfig | None = None` to `DoclingServeConfig` in `src/docpipe/core/operators/extract/adapters/outbound/text_extraction/docling_serve_config.py`, plus `MODEL` and VLM keys in `src/docpipe/core/constants/operator_constants.py`. Verify `DoclingServeConfig.model_json_schema()` includes `vlm_pipeline` (`preset`, `api`) and `ExtractOperator.get_metadata()` exposes them.
- [x] 1.2 [backend] Update `TextExtractionAdapterFactory.build_adapter_config()` in `src/docpipe/core/operators/extract/adapters/outbound/factories/text_extraction_adapter_factory.py` to validate and forward `provider_config.vlm_pipeline` for `TextExtractionMode.DOCLING_SERVE`, and add unit tests in `tests/unit/operators/extract/adapters/outbound/text_extraction/test_text_extraction_adapter_factory.py` verifying valid preset/API configs and rejection of invalid `vlm_pipeline` or missing `api.url`.

## 2. Docling Serve Adapter & Multipart Client

- [x] 2.1 [backend] Update `DoclingServeAdapter._init_adapter_config()` in `src/docpipe/core/operators/extract/adapters/outbound/text_extraction/docling_serve_adapter.py` to map `vlm_pipeline` into `self.processing_options` (`pipeline="vlm"` + `vlm_pipeline_preset` when `api` is omitted, or `enable_remote_services=True` + `vlm_pipeline_model_api` with normalized `/v1/chat/completions` URL, `params`, `headers`, `timeout`, defaulted `response_format`, and optional `prompt`/`concurrency` without mixing `vlm_pipeline_preset`) while omitting standard OCR fields when VLM is active; add unit tests in `tests/unit/operators/extract/adapters/outbound/text_extraction/test_docling_serve_adapter.py`.
- [x] 2.2 [backend] Update `DoclingServeClient._build_options()` in `src/docpipe/integrations/docling/client.py` to omit `do_ocr` when `pipeline == "vlm"` and JSON-serialize nested `dict` values (such as `vlm_pipeline_model_api`) for multipart/form-data; add unit tests in `tests/unit/common/clients/test_docling_serve_client.py` verifying multipart payload serialization.

## 3. Docling Library VLM Fixes

- [x] 3.1 [backend] Fix `OpenAIPipelineOptionsProvider.create_pipeline_options()` in `src/docpipe/integrations/docling/vlm_pipeline_options_provider.py` to use `OperatorConstants.Config.MODEL` (`"model"`) instead of `MODEL_NAME` (`"model_name"`), align `OllamaPipelineOptionsProvider` to use `OperatorConstants.Config.MODEL`, and verify with unit tests in `tests/unit/common/clients/test_vlm_pipeline_options_provider.py` and `tests/unit/integrations/docling/test_vlm_pipeline_options_provider.py`.
- [x] 3.2 [backend] Verify `_converter_cache_key()` in `src/docpipe/core/operators/operator_utils.py` delegates to `options_fingerprint()` in `src/docpipe/integrations/docling/converter_pool.py`, and add unit tests in `tests/unit/operators/extract/test_docling_converter_pool_reuse.py` verifying distinct cache keys for different VLM presets (`chandra_ocr2` vs `granite_docling`) and VLM vs standard pipelines.

## 4. Documentation & End-to-End Verification

- [x] 4.1 [backend] Document `docling_serve` `vlm_pipeline` configuration (using Granite Docling V2 `ibm-granite/granite-docling-v2-2b` with `doclang` as the canonical remote VLM example, plus `chandra_ocr2` support) in `docs/operators/extract/extract_operator_readme.md` and `docs/reference/OPERATORS.md`, add `sample_flows/operators/docling_serve_vlm_extraction.json` (and register it in `sample_flows/README.md`), and verify via `.venv/bin/docling-pipelines --flow-file sample_flows/operators/docling_serve_vlm_extraction.json --validate`.
- [x] 4.2 [backend] Run `uv run pytest`, `uv run ruff check --fix .`, and `uv run mypy .` to confirm all backend tests, lints, and type checks pass.
- [x] 4.3 [backend] Run CLI and 3-hop FastAPI REST service (`uvicorn docpipe.api.main:app`) E2E smoke tests against Podman `docling-serve` (`quay.io/docling-project/docling-serve-cpu:main`, `DOCLING_SERVE_ENABLE_REMOTE_SERVICES=true`) and a host mock Chandra OCR 2 server (`http://host.containers.internal:8080/v1/chat/completions`), verifying extracted markdown output and job run completion.
