# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Pydantic config model for the SingleStore vector store adapter."""

import re
from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from docpipe.core.operators.operator_utils import resolve_env_var

ADAPTER_NAME = "singlestore"

IDENTIFIER_REGEX = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
MAX_IDENTIFIER_LENGTH = 64
IDENTIFIER_ERROR = "must start with a letter or underscore and contain only alphanumeric characters and underscores"

SingleStoreSslMode = Literal["disable", "require", "verify_ca", "verify_identity"]
SingleStoreIndexType = Literal["hnsw_flat", "ivf_flat", "flat"]
SingleStoreDistanceMetric = Literal["dot_product", "euclidean_distance"]

PLAINTEXT_CREDENTIALS_ERROR = (
    "ssl_mode 'disable' is not allowed when a password is configured; "
    "credentials must not be sent over an unencrypted connection"
)


class SingleStoreConfig(BaseModel):
    """User-facing configuration for the SingleStore vector store adapter.

    Describes the fields the user writes inside ``provider_config`` when
    selecting the ``singlestore`` provider in a VectorDB operator node.
    """

    # Secret-capable keys; see docpipe.core.operators.secret_fields.
    SECRET_FIELDS: ClassVar[tuple[str, ...]] = ("password",)

    model_config = ConfigDict(extra="ignore")

    database: str = Field(
        description="Name of the existing SingleStore database to write to. The database is not created.",
    )
    table_name: str = Field(
        description="Name of the table to write to. The table is created when it does not exist.",
    )
    host: str = Field(
        default="localhost",
        description="SingleStore server hostname or IP address.",
    )
    port: int = Field(
        default=3306,
        ge=1,
        le=65535,
        description="SingleStore server port.",
    )
    user: str = Field(
        default="root",
        description="Database user name.",
    )
    password: str | None = Field(
        default=None,
        json_schema_extra={"sensitive": True},
        description="Database user password. Accepts a literal, an environment variable reference, or a vault:// reference.",
    )
    ssl_mode: SingleStoreSslMode = Field(
        default="require",
        description=(
            "TLS mode: 'disable' sends no encryption, 'require' encrypts without verifying the server certificate, "
            "'verify_ca' also verifies the certificate chain, and 'verify_identity' also verifies the host name."
        ),
    )
    ssl_ca: str | None = Field(
        default=None,
        description=(
            "Filesystem path to a CA certificate bundle used by 'verify_ca' and 'verify_identity'. "
            "When omitted, the system trust store is used."
        ),
    )
    index_type: SingleStoreIndexType = Field(
        default="hnsw_flat",
        description="Vector index type created on new tables.",
    )
    distance_metric: SingleStoreDistanceMetric = Field(
        default="dot_product",
        description=(
            "Distance metric of the vector index. It must match the metric used at query time "
            "for SingleStore to use the index."
        ),
    )
    batch_size: int = Field(
        default=100,
        ge=1,
        description="Number of rows to insert per batch.",
    )
    timeout_connect: int = Field(
        default=10,
        ge=1,
        description="Timeout in seconds for establishing the connection to SingleStore.",
    )
    timeout_query: int = Field(
        default=60,
        ge=1,
        description="Timeout in seconds for queries to SingleStore.",
    )

    @field_validator("database")
    @classmethod
    def _validate_database(cls, v: str) -> str:
        """Require a plain SQL identifier so the name is safe to quote into DDL."""
        return cls._check_identifier(field_name="database", value=v)

    @field_validator("table_name")
    @classmethod
    def _validate_table_name(cls, v: str) -> str:
        """Require a plain SQL identifier so the name is safe to quote into DDL."""
        return cls._check_identifier(field_name="table_name", value=v)

    @field_validator("index_type", "distance_metric", "ssl_mode", mode="before")
    @classmethod
    def _normalise_case(cls, v: object) -> object:
        """Accept the upper-case SQL spellings (for example ``DOT_PRODUCT``) used by the UI and SingleStore docs."""
        return v.strip().lower() if isinstance(v, str) else v

    @field_validator("host")
    @classmethod
    def _validate_host(cls, v: str) -> str:
        """Reject URL syntax, which the driver would parse as credentials or a different endpoint."""
        if not v.strip() or any(char in v for char in "/@?"):
            raise ValueError("host must be a host name or IP address, not a URL")
        return v

    @model_validator(mode="after")
    def _validate_cross_field(self) -> "SingleStoreConfig":
        """Check the password and TLS settings that depend on each other."""
        if self.password:
            self._check_env_reference(field_name="password", value=self.password)
            if self.ssl_mode == "disable":
                raise ValueError(PLAINTEXT_CREDENTIALS_ERROR)
        return self

    @staticmethod
    def _check_identifier(*, field_name: str, value: str) -> str:
        """Return value when it is a valid SQL identifier, else raise a ValueError naming the field."""
        if len(value) > MAX_IDENTIFIER_LENGTH or not IDENTIFIER_REGEX.match(value):
            raise ValueError(f"{field_name} {IDENTIFIER_ERROR}")
        return value

    @staticmethod
    def _check_env_reference(*, field_name: str, value: str) -> None:
        """Fail when an environment reference is unset, naming the field and not the variable.

        resolve_env_var's message carries the reference name, which would otherwise reach every rendered error.
        A value that starts with ``$`` is read as a reference, so a literal secret written that way would be
        echoed as its own variable name. The cost is that the message no longer names the unset variable.
        """
        try:
            resolve_env_var(value)
        except ValueError:
            raise ValueError(f"{field_name} references an environment variable that is not set") from None
