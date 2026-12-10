# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Pydantic config model for the Docling Serve text extraction adapter."""

from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from docpipe.core.operators.extract.adapters.outbound.text_extraction.ocr_config import OcrConfig

ADAPTER_NAME = "docling_serve"


class DoclingServeVlmApiConfig(BaseModel):
    """Remote OpenAI-compatible VLM API configuration for docling_serve."""

    SECRET_FIELDS: ClassVar[tuple[str, ...]] = ("api_key",)

    model_config = ConfigDict(extra="ignore")

    url: str = Field(
        description="OpenAI-compatible chat completions endpoint URL (e.g., http://chandra-vllm:8000).",
    )
    model: str | None = Field(
        default=None,
        description="Model identifier passed in params['model'] when not already set in params.",
    )
    api_key: str | None = Field(
        default=None,
        description="Bearer API key mapped to headers['Authorization'] when not already set in headers.",
    )
    headers: dict[str, str] = Field(
        default_factory=dict,
        description="Additional HTTP headers sent to the remote VLM endpoint.",
    )
    params: dict[str, Any] = Field(
        default_factory=dict,
        description="Additional request parameters forwarded to the remote VLM endpoint.",
    )
    timeout: int = Field(
        default=90,
        description="Request timeout in seconds for remote VLM API calls.",
    )
    prompt: str | None = Field(
        default=None,
        description="Optional prompt override for the remote VLM model.",
    )
    response_format: str | None = Field(
        default=None,
        description="Optional VLM response format (e.g., 'chandra_html', 'markdown', 'doctags').",
    )
    concurrency: int | None = Field(
        default=None,
        description="Optional maximum concurrent requests to the remote VLM endpoint.",
    )

    @field_validator("url")
    @classmethod
    def _validate_url_non_empty(cls, value: str) -> str:
        """Ensure url is non-empty and not whitespace-only."""
        if not value or not value.strip():
            msg = "vlm_pipeline.api.url must be a non-empty string"
            raise ValueError(msg)
        return value.strip()


class DoclingServeVlmPipelineConfig(BaseModel):
    """VLM pipeline configuration for the docling_serve text extraction provider."""

    model_config = ConfigDict(extra="ignore")

    preset: str = Field(
        default="granite_docling",
        description="Docling Serve VLM preset name (e.g., 'granite_docling', 'chandra_ocr2').",
    )
    api: DoclingServeVlmApiConfig | None = Field(
        default=None,
        description="Optional per-request remote OpenAI-compatible VLM API configuration.",
    )


class DoclingServeConfig(BaseModel):
    """User-facing provider_config for the docling_serve text extraction provider.

    Describes the fields the user writes inside ``text_extraction.provider_config``
    when selecting the ``docling_serve`` provider in an Extract operator node.
    """

    # Secret-capable keys (design D2); see docpipe.core.operators.secret_fields.
    SECRET_FIELDS: ClassVar[tuple[str, ...]] = (
        "api_key",
        "base_url",
    )

    model_config = ConfigDict(extra="ignore")

    base_url: str = Field(
        default="http://0.0.0.0:5001",
        description="Base URL of the Docling Serve API (e.g., http://0.0.0.0:5001).",
    )
    api_key: str | None = Field(
        default=None,
        description="API key for authenticating with the Docling Serve endpoint (if required).",
    )
    timeout: int = Field(
        default=300,
        description="Request timeout in seconds.",
    )
    poll_interval: int = Field(
        default=2,
        description="Polling interval in seconds when waiting for async extraction results.",
    )
    max_retries: int = Field(
        default=3,
        description="Maximum number of retries on transient failures.",
    )
    verify_ssl: bool = Field(
        default=True,
        description="Whether to verify the server's SSL certificate.",
    )
    ocr: OcrConfig | None = Field(
        default=None,
        description="OCR configuration block. When present, overrides the deprecated do_ocr/ocr_engine/ocr_languages fields.",
    )
    do_ocr: bool = Field(
        default=True,
        description="Deprecated: use ocr.enabled instead. Whether to run OCR on document pages.",
    )
    pdf_backend: Literal["dlparse_v2", "pypdfium2"] = Field(
        default="dlparse_v2",
        description="PDF parsing backend.",
    )
    ocr_engine: str | None = Field(
        default=None,
        description="Deprecated: use ocr.engine instead. OCR engine override (leave unset to use the server default).",
    )
    ocr_languages: list[str] | None = Field(
        default=None,
        description="Deprecated: use ocr.engine_options.lang instead. List of language codes for OCR (e.g., ['en', 'fr']).",
    )
    table_mode: str | None = Field(
        default=None,
        description="Table extraction mode override (leave unset to use the server default).",
    )
    image_export_mode: Literal["placeholder", "embedded"] = Field(
        default="placeholder",
        description="How to export images found in the document.",
    )
    vlm_pipeline: DoclingServeVlmPipelineConfig | None = Field(
        default=None,
        description="Optional VLM pipeline configuration (server preset and/or remote OpenAI-compatible VLM API).",
    )
