# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Configuration model for the Azure Blob Storage source adapter."""

from typing import ClassVar
from urllib.parse import urlsplit

from pydantic import ConfigDict, Field, field_validator, model_validator

from docpipe.core.operators.ingest.adapters.outbound.sources.object_store_common import ObjectStoreSourceConfig

CREDENTIAL_MODES_MESSAGE = (
    "provide exactly one credential mode: 'connection_string', or 'account_url' with 'account_key', "
    "or 'account_url' with 'sas_token'"
)


class AzureBlobSourceConfig(ObjectStoreSourceConfig):
    """
    Type-safe configuration for an Azure Blob Storage container source.

    Exactly one credential mode is accepted: a connection string, an account URL with an account key, or an
    account URL with a SAS token. Ambient identity (managed identity, ``DefaultAzureCredential``) is never used.
    """

    # Secret-capable keys (design D2); see docpipe.core.operators.secret_fields.
    SECRET_FIELDS: ClassVar[tuple[str, ...]] = (
        "connection_string",
        "account_url",
        "account_key",
        "sas_token",
        "container",
    )

    container: str = Field(..., description="Azure Blob Storage container name")

    connection_string: str | None = Field(
        None,
        description="Storage account connection string (credential mode 1)",
        repr=False,
        json_schema_extra={"sensitive": True},
    )

    account_url: str | None = Field(
        None,
        description=(
            "Blob service endpoint, e.g. https://<account>.blob.core.windows.net. "
            "Must not carry a query string or user information; pass a SAS token in 'sas_token'."
        ),
    )

    account_key: str | None = Field(
        None,
        description="Storage account key, used with 'account_url' (credential mode 2)",
        repr=False,
        json_schema_extra={"sensitive": True},
    )

    sas_token: str | None = Field(
        None,
        description="Shared access signature token, used with 'account_url' (credential mode 3)",
        repr=False,
        json_schema_extra={"sensitive": True},
    )

    @field_validator("connection_string", "account_url", "account_key", "sas_token", mode="before")
    @classmethod
    def blank_to_none(cls, v: object) -> object:
        """Treat blank credential values as not provided."""
        if isinstance(v, str) and not v.strip():
            return None
        return v.strip() if isinstance(v, str) else v

    @field_validator("container")
    @classmethod
    def validate_container(cls, v: str) -> str:
        """Validate that the container name is not blank."""
        if not v or not v.strip():
            raise ValueError("container cannot be empty")
        return v.strip()

    @field_validator("account_url")
    @classmethod
    def validate_account_url(cls, v: str | None) -> str | None:
        """Require an http(s) URL without query string, fragment or user information."""
        if v is None:
            return None
        if not v.startswith(("http://", "https://")):
            raise ValueError("account_url must start with http:// or https://")
        try:
            parts = urlsplit(v)
        except ValueError:
            raise ValueError("account_url is not a valid URL") from None
        if "?" in v or "#" in v or "@" in parts.netloc:
            raise ValueError(
                "account_url must not contain a query string, fragment or user information; "
                "pass a SAS token in 'sas_token'"
            )
        if not parts.hostname:
            raise ValueError("account_url must include a host name")
        return v.rstrip("/")

    @model_validator(mode="after")
    def validate_credential_mode(self) -> "AzureBlobSourceConfig":
        """Require exactly one credential mode."""
        given = [bool(self.connection_string), bool(self.account_key), bool(self.sas_token)]
        if not any(given):
            raise ValueError(f"No Azure credentials configured: {CREDENTIAL_MODES_MESSAGE}")
        if sum(given) > 1 or (self.connection_string and self.account_url):
            raise ValueError(f"Mixed Azure credential modes: {CREDENTIAL_MODES_MESSAGE}")
        if not self.connection_string and not self.account_url:
            raise ValueError(f"'account_url' is required with 'account_key' or 'sas_token': {CREDENTIAL_MODES_MESSAGE}")
        return self

    model_config = ConfigDict(
        hide_input_in_errors=True,
        json_schema_extra={
            "example": {
                "container": "my-documents",
                "account_url": "https://myaccount.blob.core.windows.net",
                "sas_token": "<sas-token>",  # pragma: allowlist secret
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
