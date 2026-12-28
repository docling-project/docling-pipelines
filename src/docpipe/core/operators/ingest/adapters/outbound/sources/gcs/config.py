# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Configuration model for the Google Cloud Storage source adapter."""

import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import ConfigDict, Field, field_validator, model_validator

from docpipe.core.operators.ingest.adapters.outbound.sources.object_store_common import ObjectStoreSourceConfig

CREDENTIAL_MODES_MESSAGE = "provide exactly one of 'service_account_json' or 'service_account_json_path'"


class GcsSourceConfig(ObjectStoreSourceConfig):
    """
    Type-safe configuration for a Google Cloud Storage bucket source.

    Exactly one service account credential mode is accepted: an inline JSON key or a path to a key file.
    Application Default Credentials are never used.
    """

    # Secret-capable keys (design D2); see docpipe.core.operators.secret_fields.
    SECRET_FIELDS: ClassVar[tuple[str, ...]] = (
        "service_account_json",
        "service_account_json_path",
        "bucket",
    )

    bucket: str = Field(..., description="Google Cloud Storage bucket name")

    service_account_json: dict[str, Any] | None = Field(
        None,
        description="Inline service account key as a JSON object or JSON string (credential mode 1)",
        repr=False,
        json_schema_extra={"sensitive": True},
    )

    service_account_json_path: str | None = Field(
        None,
        description="Path to a service account key file (credential mode 2)",
        repr=False,
        json_schema_extra={"sensitive": True},
    )

    project_id: str | None = Field(
        None, description="Google Cloud project ID. If None, the project in the service account key is used"
    )

    @field_validator("service_account_json", mode="before")
    @classmethod
    def parse_service_account_json(cls, v: object) -> object:
        """Accept a JSON object or a JSON string holding an object; treat blank as not provided."""
        if v is None:
            return None
        if isinstance(v, str):
            if not v.strip():
                return None
            try:
                v = json.loads(v)
            except ValueError:
                raise ValueError("service_account_json must be a JSON object") from None
        if not isinstance(v, dict) or not v:
            raise ValueError("service_account_json must be a non-empty JSON object")
        return v

    @field_validator("service_account_json_path", "project_id", mode="before")
    @classmethod
    def blank_to_none(cls, v: object) -> object:
        """Treat blank values as not provided."""
        if isinstance(v, str):
            return v.strip() or None
        return v

    @field_validator("bucket")
    @classmethod
    def validate_bucket(cls, v: str) -> str:
        """Validate that the bucket name is not blank."""
        if not v or not v.strip():
            raise ValueError("bucket cannot be empty")
        return v.strip()

    @field_validator("service_account_json_path")
    @classmethod
    def expand_service_account_path(cls, v: str | None) -> str | None:
        """Expand the user home directory only; relative paths resolve from the working directory."""
        return str(Path(v).expanduser()) if v else None

    @model_validator(mode="after")
    def validate_credential_mode(self) -> "GcsSourceConfig":
        """Require exactly one credential mode."""
        has_json = bool(self.service_account_json)
        has_path = bool(self.service_account_json_path)
        if not has_json and not has_path:
            raise ValueError(f"No Google Cloud credentials configured: {CREDENTIAL_MODES_MESSAGE}")
        if has_json and has_path:
            raise ValueError(f"Mixed Google Cloud credential modes: {CREDENTIAL_MODES_MESSAGE}")
        return self

    model_config = ConfigDict(
        hide_input_in_errors=True,
        json_schema_extra={
            "example": {
                "bucket": "my-documents",
                "service_account_json_path": "/secrets/gcs-reader.json",
                "project_id": "my-project",
                "prefix": "documents/reports/",
                "recursive": True,
                "file_extensions": [".pdf", ".docx", ".txt"],
                "exclude_patterns": ["*.tmp", "~$*"],
                "max_file_size_mb": 100,
                "skip_hidden_files": True,
                "skip_empty_files": True,
            }
        },
    )
