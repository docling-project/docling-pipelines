# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for text extraction adapter configuration."""

from collections.abc import Callable
from typing import Any

import pytest
from docling.datamodel.pipeline_options import VlmConvertOptions

from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.extract.adapters.outbound.factories.text_extraction_adapter_factory import (
    TextExtractionAdapterFactory,
)
from docpipe.core.operators.extract.domain.models import TextExtractionMode


def _build_config(provider_config: dict[str, object] | None = None) -> dict[str, object]:
    text_extraction_config = {}
    if provider_config is not None:
        text_extraction_config[OperatorConstants.Config.PROVIDER_CONFIG] = provider_config
    return TextExtractionAdapterFactory.build_adapter_config(
        mode=TextExtractionMode.DOCLING_LIBRARY,
        text_extraction_config=text_extraction_config,
    )


def test_pipeline_blocks_omitted() -> None:
    result = _build_config()

    assert result[OperatorConstants.Config.USE_VLM_PIPELINE] is False
    assert result[OperatorConstants.Config.USE_ASR_PIPELINE] is False


def test_empty_pipeline_blocks_enable_defaults() -> None:
    result = _build_config(
        {
            OperatorConstants.Config.VLM_PIPELINE: {},
            OperatorConstants.Config.ASR_PIPELINE: {},
        }
    )

    assert result[OperatorConstants.Config.USE_VLM_PIPELINE] is True
    preset = result[OperatorConstants.Config.VLM_PRESET]
    assert preset == OperatorConstants.Config.VLM_PRESET_DEFAULT
    assert isinstance(preset, str)
    VlmConvertOptions.from_preset(preset)
    assert result[OperatorConstants.Config.VLM_ENGINE_TYPE] == OperatorConstants.Config.VLM_ENGINE_TRANSFORMERS
    assert result[OperatorConstants.Config.VLM_PROVIDER_CONFIG] is None
    assert result[OperatorConstants.Config.USE_ASR_PIPELINE] is True
    assert result[OperatorConstants.Config.ASR_MODEL_NAME] == OperatorConstants.Config.ASR_MODEL_DEFAULT


def test_null_pipeline_blocks_are_disabled() -> None:
    result = _build_config(
        {
            OperatorConstants.Config.VLM_PIPELINE: None,
            OperatorConstants.Config.ASR_PIPELINE: None,
        }
    )

    assert result[OperatorConstants.Config.USE_VLM_PIPELINE] is False
    assert result[OperatorConstants.Config.USE_ASR_PIPELINE] is False


def test_populated_pipeline_blocks_preserve_values() -> None:
    engine_options = {"api_base": "https://example.com", "model_id": "example-model"}
    result = _build_config(
        {
            OperatorConstants.Config.VLM_PIPELINE: {
                OperatorConstants.Config.PRESET: "custom",
                OperatorConstants.Config.ENGINE: "api_openai",
                OperatorConstants.Config.ENGINE_OPTIONS: engine_options,
            },
            OperatorConstants.Config.ASR_PIPELINE: {
                OperatorConstants.Config.MODEL_ID: "whisper_small",
            },
        }
    )

    assert result[OperatorConstants.Config.USE_VLM_PIPELINE] is True
    assert result[OperatorConstants.Config.VLM_PRESET] == "custom"
    assert result[OperatorConstants.Config.VLM_ENGINE_TYPE] == "api_openai"
    assert result[OperatorConstants.Config.VLM_PROVIDER_CONFIG] == engine_options
    assert result[OperatorConstants.Config.USE_ASR_PIPELINE] is True
    assert result[OperatorConstants.Config.ASR_MODEL_NAME] == "whisper_small"


def _build_docling_serve_config(provider_config: dict[str, Any] | None = None) -> dict[str, Any]:
    text_extraction_config: dict[str, Any] = {}
    if provider_config is not None:
        text_extraction_config[OperatorConstants.Config.PROVIDER_CONFIG] = provider_config
    return TextExtractionAdapterFactory.build_adapter_config(
        mode=TextExtractionMode.DOCLING_SERVE,
        text_extraction_config=text_extraction_config,
    )


def test_docling_serve_vlm_pipeline_omitted_or_null() -> None:
    omitted = _build_docling_serve_config()
    assert OperatorConstants.Config.VLM_PIPELINE not in omitted[OperatorConstants.Config.DOCLING_SERVE_CONFIG]

    null_cfg = _build_docling_serve_config({OperatorConstants.Config.VLM_PIPELINE: None})
    assert OperatorConstants.Config.VLM_PIPELINE not in null_cfg[OperatorConstants.Config.DOCLING_SERVE_CONFIG]


def test_docling_serve_vlm_pipeline_empty_uses_default_preset() -> None:
    result = _build_docling_serve_config({OperatorConstants.Config.VLM_PIPELINE: {}})
    vlm_cfg = result[OperatorConstants.Config.DOCLING_SERVE_CONFIG][OperatorConstants.Config.VLM_PIPELINE]
    assert vlm_cfg["preset"] == "granite_docling"
    assert vlm_cfg["api"] is None


def test_docling_serve_vlm_pipeline_preset_and_api_forwarded() -> None:
    result = _build_docling_serve_config(
        {
            OperatorConstants.Config.VLM_PIPELINE: {
                "preset": "chandra_ocr2",
                "api": {
                    "url": "http://chandra-vllm:8000",
                    "model": "datalab-to/chandra-ocr-2",
                    "api_key": "secret",  # pragma: allowlist secret
                    "timeout": 300,
                },
            }
        }
    )
    vlm_cfg = result[OperatorConstants.Config.DOCLING_SERVE_CONFIG][OperatorConstants.Config.VLM_PIPELINE]
    assert vlm_cfg["preset"] == "chandra_ocr2"
    assert vlm_cfg["api"]["url"] == "http://chandra-vllm:8000"
    assert vlm_cfg["api"]["model"] == "datalab-to/chandra-ocr-2"
    assert vlm_cfg["api"]["api_key"] == "secret"  # pragma: allowlist secret
    assert vlm_cfg["api"]["timeout"] == 300


@pytest.mark.parametrize(
    "invalid_vlm",
    [
        "chandra_ocr2",
        123,
        {"api": "http://chandra-vllm:8000"},
        {"api": {}},
        {"api": {"url": ""}},
        {"api": {"url": "   "}},
        {"api": {"url": "ftp://vllm:8000"}},
        {"api": {"url": "file:///tmp/model"}},
        {"api": {"url": "http://"}},
        {"preset": ""},
        {"preset": "   "},
        {"preset": "granite_docling", "engine": "vllm"},
        {"api": {"url": "http://vllm:8000", "response_fromat": "markdown"}},
        {"api": {"url": "http://vllm:8000", "response_format": "xml"}},
        {"api": {"url": "http://vllm:8000", "timeout": 0}},
        {"api": {"url": "http://vllm:8000", "timeout": -1}},
        {"api": {"url": "http://vllm:8000", "concurrency": 0}},
        {"api": {"url": "http://vllm:8000", "concurrency": -2}},
    ],
)
def test_docling_serve_vlm_pipeline_invalid_raises(invalid_vlm: object) -> None:
    with pytest.raises(ValueError):
        _build_docling_serve_config({OperatorConstants.Config.VLM_PIPELINE: invalid_vlm})


@pytest.mark.parametrize("build", [_build_config, _build_docling_serve_config])
def test_keep_page_headers_footers_reaches_the_adapter(build: Callable) -> None:
    key = OperatorConstants.Extraction.KEEP_PAGE_HEADERS_FOOTERS

    assert build({key: True})[key] is True
    assert build({})[key] is False
    with pytest.raises(ValueError, match="must be true or false"):
        build({key: "false"})
