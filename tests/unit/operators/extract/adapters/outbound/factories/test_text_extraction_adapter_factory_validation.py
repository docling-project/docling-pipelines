# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for TextExtractionAdapterFactory registry, config building and config validation.

Covers the public factory API: the adapter registry (``register_text_extraction_adapter``,
``list_adapters``), ``get_supported_modes``, the OCR block handling in ``build_adapter_config``
and the validation that ``create_adapter`` runs before it builds an adapter.
"""

import re
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest

from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.extract.adapters.outbound.factories.text_extraction_adapter_factory import (
    TextExtractionAdapterFactory,
    register_text_extraction_adapter,
)
from docpipe.core.operators.extract.adapters.outbound.text_extraction.docling_adapter import DoclingAdapter
from docpipe.core.operators.extract.adapters.outbound.text_extraction.docling_serve_adapter import DoclingServeAdapter
from docpipe.core.operators.extract.domain.models import TextExtractionMode
from docpipe.core.operators.extract.ports.outbound.text_extraction import TextExtractionPort


def _create(mode: TextExtractionMode, provider_config: dict[str, Any], max_workers: int = 4) -> TextExtractionPort:
    """Call the public create_adapter with the given provider_config."""
    return TextExtractionAdapterFactory.create_adapter(
        mode=mode,
        text_extraction_config={OperatorConstants.Config.PROVIDER_CONFIG: provider_config},
        global_config={},
        max_workers=max_workers,
    )


class TestRegistry:
    """Tests for the adapter registry and the supported-mode listing."""

    @pytest.mark.parametrize("adapter_name", [None, ""], ids=["missing", "empty"])
    def test_register_rejects_adapter_without_name(self, adapter_name: str | None) -> None:
        """A class without a (non-empty) ADAPTER_NAME raises ValueError and is not added to the registry."""
        attrs = {} if adapter_name is None else {"ADAPTER_NAME": adapter_name}
        nameless = cast(type[TextExtractionPort], type("NamelessAdapter", (), attrs))
        before = TextExtractionAdapterFactory.list_adapters()

        with pytest.raises(ValueError, match=re.escape("Adapter NamelessAdapter must define ADAPTER_NAME")):
            register_text_extraction_adapter(nameless)

        assert TextExtractionAdapterFactory.list_adapters() == before

    def test_register_stores_adapter_under_lowercase_name(self) -> None:
        """The decorator returns the class unchanged and lists it under its lower-cased ADAPTER_NAME."""
        custom = cast(type[TextExtractionPort], type("CustomAdapter", (), {"ADAPTER_NAME": "My_Custom"}))

        with patch.dict(TextExtractionAdapterFactory._registry):
            assert register_text_extraction_adapter(custom) is custom
            assert "my_custom" in TextExtractionAdapterFactory.list_adapters()

        assert "my_custom" not in TextExtractionAdapterFactory.list_adapters()

    def test_list_adapters_includes_built_in_adapters(self) -> None:
        """Both built-in adapters self-register under their ADAPTER_NAME on import."""
        adapters = TextExtractionAdapterFactory.list_adapters()

        assert DoclingAdapter.ADAPTER_NAME in adapters
        assert DoclingServeAdapter.ADAPTER_NAME in adapters

    def test_get_supported_modes_lists_every_extraction_mode(self) -> None:
        """get_supported_modes returns the value of every TextExtractionMode."""
        assert TextExtractionAdapterFactory.get_supported_modes() == ["docling_library", "docling_serve"]


class TestBuildAdapterConfigOcrBlock:
    """Tests for the provider_config.ocr handling in build_adapter_config."""

    @pytest.mark.parametrize("mode", list(TextExtractionMode))
    @pytest.mark.parametrize("ocr_block", ["rapidocr", ["rapidocr"]], ids=["str", "list"])
    def test_non_object_ocr_block_is_rejected(self, mode: TextExtractionMode, ocr_block: object) -> None:
        """Both modes reject an ocr block that is not a JSON object and name the received type."""
        expected = f"provider_config.ocr must be a JSON object, got {type(ocr_block).__name__}"

        with pytest.raises(ValueError, match=re.escape(expected)):
            TextExtractionAdapterFactory.build_adapter_config(
                mode=mode,
                text_extraction_config={OperatorConstants.Config.PROVIDER_CONFIG: {"ocr": ocr_block}},
            )

    def test_docling_serve_forwards_valid_ocr_block(self) -> None:
        """For Docling Serve a valid ocr block is forwarded unchanged inside docling_serve_config."""
        ocr_block = {"engine": "tesseract", "mode": "default", "engine_options": {"lang": ["deu"]}}

        result = TextExtractionAdapterFactory.build_adapter_config(
            mode=TextExtractionMode.DOCLING_SERVE,
            text_extraction_config={OperatorConstants.Config.PROVIDER_CONFIG: {"ocr": ocr_block}},
        )

        assert result[OperatorConstants.Config.DOCLING_SERVE_CONFIG][OperatorConstants.Config.OCR_BLOCK] == ocr_block

    def test_docling_serve_validates_ocr_block(self) -> None:
        """For Docling Serve an ocr block with an unknown engine is rejected."""
        with pytest.raises(ValueError, match=re.escape("Invalid OCR engine 'no_such_engine'")):
            TextExtractionAdapterFactory.build_adapter_config(
                mode=TextExtractionMode.DOCLING_SERVE,
                text_extraction_config={
                    OperatorConstants.Config.PROVIDER_CONFIG: {"ocr": {"engine": "no_such_engine"}}
                },
            )

    def test_docling_serve_without_ocr_block_has_no_ocr_key(self) -> None:
        """Without an ocr block docling_serve_config carries no ocr key."""
        result = TextExtractionAdapterFactory.build_adapter_config(
            mode=TextExtractionMode.DOCLING_SERVE,
            text_extraction_config={OperatorConstants.Config.PROVIDER_CONFIG: {}},
        )

        assert OperatorConstants.Config.OCR_BLOCK not in result[OperatorConstants.Config.DOCLING_SERVE_CONFIG]


class TestUnsupportedMode:
    """Tests for a mode that is not a TextExtractionMode."""

    @pytest.mark.parametrize(
        "call",
        [
            lambda mode: TextExtractionAdapterFactory.build_adapter_config(mode=mode, text_extraction_config={}),
            lambda mode: TextExtractionAdapterFactory.create_adapter(
                mode=mode, text_extraction_config={}, global_config={}
            ),
        ],
        ids=["build_adapter_config", "create_adapter"],
    )
    def test_unknown_mode_is_rejected_with_supported_providers(self, call: Any) -> None:
        """An unknown mode raises ValueError naming the mode and listing the supported providers."""
        expected = (
            "Unsupported extraction provider: tesseract. Supported providers: ['docling_library', 'docling_serve']"
        )

        with pytest.raises(ValueError, match=re.escape(expected)):
            call(cast(TextExtractionMode, "tesseract"))


class TestCreateAdapterGpu:
    """Tests for create_adapter with an accelerator device and no VLM pipeline."""

    def test_gpu_device_without_vlm_builds_gpu_docling_adapter(self) -> None:
        """A valid, available CUDA device with max_workers=1 yields a DoclingAdapter bound to that device."""
        torch_mock = MagicMock()
        torch_mock.cuda.is_available.return_value = True
        provider_config = {"standard_pipeline": {"accelerator": {"device": "cuda", "num_threads": 2}}}

        with (
            patch.dict("sys.modules", {"torch": torch_mock}),
            patch.object(DoclingAdapter, "_build_gpu_converter_config", return_value={"format_options": {}}),
        ):
            adapter = _create(TextExtractionMode.DOCLING_LIBRARY, provider_config, max_workers=1)

        assert isinstance(adapter, DoclingAdapter)
        assert adapter.gpu_device == "cuda"
        assert adapter.gpu_num_threads == 2

    @pytest.mark.parametrize("device", [1, ["cuda"]], ids=["int", "list"])
    def test_non_string_device_is_rejected(self, device: object) -> None:
        """A truthy accelerator device that is not a string raises ValueError before any adapter is built."""
        provider_config = {"standard_pipeline": {"accelerator": {"device": device}}}

        with pytest.raises(ValueError, match=re.escape(f"Invalid GPU device {device!r}. Must be a string.")):
            _create(TextExtractionMode.DOCLING_LIBRARY, provider_config, max_workers=1)


class TestCreateAdapterVlmValidation:
    """Tests for the VLM pipeline type checks that create_adapter runs."""

    @pytest.mark.parametrize(
        ("vlm_pipeline", "message"),
        [
            ({"preset": 7}, "DoclingAdapter 'vlm_preset' must be a string"),
            ({"engine": ["api_openai"]}, "DoclingAdapter 'vlm_engine_type' must be a string"),
            ({"engine_options": "http://localhost:11434"}, "DoclingAdapter 'vlm_provider_config' must be a dictionary"),
        ],
        ids=["preset", "engine", "engine_options"],
    )
    def test_wrongly_typed_vlm_setting_is_rejected(self, vlm_pipeline: dict[str, Any], message: str) -> None:
        """A wrongly typed vlm_pipeline value raises ValueError naming the setting."""
        with pytest.raises(ValueError, match=re.escape(message)):
            _create(TextExtractionMode.DOCLING_LIBRARY, {"vlm_pipeline": vlm_pipeline})


class TestCreateAdapterDoclingServeValidation:
    """Tests for the Docling Serve config type checks that create_adapter runs."""

    @pytest.mark.parametrize(
        ("provider_config", "message"),
        [
            ({"base_url": 5001}, "docling_serve_config 'base_url' must be a string"),
            ({"timeout": "300"}, "docling_serve_config 'timeout' must be a number"),
            ({"poll_interval": "2"}, "docling_serve_config 'poll_interval' must be a number"),
            ({"max_retries": "3"}, "docling_serve_config 'max_retries' must be a number"),
            ({"do_ocr": "yes"}, "docling_serve_config 'do_ocr' must be a boolean"),
        ],
        ids=["base_url", "timeout", "poll_interval", "max_retries", "do_ocr"],
    )
    def test_wrongly_typed_docling_serve_setting_is_rejected(
        self, provider_config: dict[str, Any], message: str
    ) -> None:
        """A wrongly typed Docling Serve setting raises ValueError naming the setting."""
        with pytest.raises(ValueError, match=re.escape(message)):
            _create(TextExtractionMode.DOCLING_SERVE, provider_config)

    def test_valid_docling_serve_config_builds_adapter(self) -> None:
        """Valid settings yield a DoclingServeAdapter configured with them."""
        provider_config = {"base_url": "http://serve:5001", "timeout": 60.5, "max_retries": 1, "do_ocr": False}

        adapter = _create(TextExtractionMode.DOCLING_SERVE, provider_config)

        assert isinstance(adapter, DoclingServeAdapter)
        assert adapter.base_url == "http://serve:5001"
        assert adapter.timeout == 60.5
        assert adapter.max_retries == 1
        assert adapter.processing_options["do_ocr"] is False
