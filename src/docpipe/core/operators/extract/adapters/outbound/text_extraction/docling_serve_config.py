# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Pydantic config model for the Docling Serve text extraction adapter."""

from typing import Any, ClassVar, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator

from docpipe.core.operators.extract.adapters.outbound.text_extraction.ocr_config import OcrConfig

ADAPTER_NAME = "docling_serve"


class DoclingServeVlmApiConfig(BaseModel):
    """Remote OpenAI-compatible VLM API configuration for docling_serve."""

    model_config = ConfigDict(extra="forbid")

    url: str = Field(
        description="OpenAI-compatible chat completions endpoint URL (e.g., http://vllm-server:8000).",
    )
    model: str | None = Field(
        default=None,
        description="Model identifier passed in params['model'] when not already set in params.",
    )
    api_key: str | None = Field(
        default=None,
        description="Bearer API key mapped to headers['Authorization'] when not already set in headers.",
        json_schema_extra={"sensitive": True},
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
        gt=0,
        description="Request timeout in seconds for remote VLM API calls.",
    )
    prompt: str | None = Field(
        default=None,
        description="Optional prompt override for the remote VLM model.",
    )
    response_format: (
        Literal[
            "doctags",
            "doclang",
            "markdown",
            "deepseekocr_markdown",
            "html",
            "otsl",
            "plaintext",
            "chandra_html",
            "dots_json",
        ]
        | None
    ) = Field(
        default=None,
        description=(
            "Optional VLM response format (e.g., 'doclang', 'doctags', 'markdown', 'chandra_html', "
            "'html', 'plaintext', 'otsl', 'deepseekocr_markdown', 'dots_json')."
        ),
    )
    concurrency: int | None = Field(
        default=None,
        ge=1,
        description="Optional maximum concurrent requests to the remote VLM endpoint.",
    )

    @field_validator("url")
    @classmethod
    def _validate_url_non_empty(cls, value: str) -> str:
        """Ensure url is a non-empty HTTP(S) URL with a valid network location."""
        stripped = value.strip() if value else ""
        if not stripped:
            msg = "vlm_pipeline.api.url must be a non-empty string"
            raise ValueError(msg)
        parsed = urlparse(stripped)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            msg = f"vlm_pipeline.api.url must be a valid http(s) URL with a host, got: {stripped!r}"
            raise ValueError(msg)
        return stripped


class DoclingServeVlmPipelineConfig(BaseModel):
    """VLM pipeline configuration for the docling_serve text extraction provider."""

    model_config = ConfigDict(extra="forbid")

    preset: str = Field(
        default="granite_docling",
        description=(
            "Docling Serve VLM preset name (e.g., 'granite_docling', 'chandra_ocr2'). "
            "When 'api' is set, 'preset' is NOT forwarded to docling-serve and only selects "
            "the default 'response_format'."
        ),
    )
    api: DoclingServeVlmApiConfig | None = Field(
        default=None,
        description="Optional per-request remote OpenAI-compatible VLM API configuration.",
    )

    @field_validator("preset")
    @classmethod
    def _validate_preset_non_empty(cls, value: str) -> str:
        """Ensure preset is non-empty and not whitespace-only."""
        stripped = value.strip() if value else ""
        if not stripped:
            msg = "vlm_pipeline.preset must be a non-empty string"
            raise ValueError(msg)
        return stripped


class DoclingServeConfig(BaseModel):
    """User-facing provider_config for the docling_serve text extraction provider.

    Describes the fields the user writes inside ``text_extraction.provider_config``
    when selecting the ``docling_serve`` provider in an Extract operator node.
    """

    # Secret-capable keys (design D2); see docpipe.core.operators.secret_fields.
    SECRET_FIELDS: ClassVar[tuple[str, ...]] = (
        "api_key",
        "base_url",
        "vlm_pipeline.api.api_key",
        "vlm_pipeline.api.url",
    )

    model_config = ConfigDict(extra="ignore")

    base_url: str = Field(
        default="http://localhost:5001",
        description="Base URL of the Docling Serve API (e.g., http://localhost:5001).",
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
    additional_formats: list[Literal["markdown", "html", "json", "text", "doctags", "doclang"]] = Field(
        default_factory=list,
        description=(
            "Additional output formats to generate beyond the primary format. "
            "When doc_format=markdown (default), markdown is already the primary format so including "
            "it here is a no-op. When doc_format=doclang, add 'markdown' here to also produce a "
            "markdown column alongside the primary DocLang content column."
        ),
    )
    keep_page_headers_footers: bool = Field(
        default=False,
        description=(
            "Keep page headers and footers in the extracted content. Turn it on for invoices, receipts and forms, "
            "where the last line of a page can matter. Leave it off for long documents, where every page repeats "
            "them. For HTML input it also keeps menus and the text before the first heading."
        ),
    )
