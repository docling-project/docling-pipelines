# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Pydantic config model for the Chroma vector store adapter. Never imports the Chroma client package."""

import ipaddress
import re
from collections import Counter
from typing import Any, ClassVar, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator
from pydantic.json_schema import SkipJsonSchema

from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.operator_utils import resolve_env_var
from docpipe.core.operators.vectordb.adapters.outbound.chroma.constants import (
    CLOUD_MAX_COLLECTION_NAME_LENGTH,
    CLOUD_MAX_MAPPED_COLUMNS,
    CLOUD_MAX_METADATA_KEY_BYTES,
    DEFAULT_BATCH_SIZE,
    DEFAULT_TIMEOUT_SECONDS,
    MAX_BATCH_SIZE,
    MAX_TIMEOUT_SECONDS,
    RESERVED_METADATA_KEYS,
    RESERVED_METADATA_PREFIXES,
)
from docpipe.utils.operators.vectordb_utils import (
    feature_mapping_items,
    is_binary_vector_feature,
    is_dense_or_binary_vector_feature,
)

ADAPTER_NAME = OperatorConstants.VectorDB.CHROMA

CONNECTION_SERVER: Final = "server"
CONNECTION_CLOUD: Final = "cloud"
AUTH_NONE: Final = "none"
AUTH_TOKEN: Final = "token"  # nosec B105 - an auth type name, not a credential
HEADER_AUTHORIZATION: Final = "authorization"
HEADER_CHROMA_TOKEN: Final = "x-chroma-token"  # nosec B105 - a header name, not a credential

ACL_FEATURE: Final[str] = "allowed_users"

INDEX_PARAMETER_NAMES: Final[tuple[str, ...]] = (
    "ef_construction",
    "max_neighbors",
    "ef_search",
    "batch_size",
    "sync_threshold",
)

_CONTENT = OperatorConstants.Columns.DOC_COLUMN_DEFAULT
_PK = OperatorConstants.VectorDB.DEFAULT_PRIMARY_KEY_FIELD

_COLLECTION_NAME_REGEX = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{1,510}[a-zA-Z0-9]")
_COLLECTION_NAME_RULE = (
    "collection_name must be 3 to 512 characters from [a-zA-Z0-9._-], start and end with a letter or digit, "
    "contain no '..', and not be an IP address"
)
_HOST_NAME_REGEX = re.compile(r"[a-zA-Z0-9]([a-zA-Z0-9._-]*[a-zA-Z0-9])?")
_NAMESPACE_REGEX = re.compile(r"[a-zA-Z0-9._-]+")
_KEY_REGEX = re.compile(r"[!-~]+")


def _is_ip_address(value: str) -> bool:
    """Return True when value is a literal IPv4 or IPv6 address."""
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


def _is_loopback_host(host: str) -> bool:
    """Return True when host can only reach this machine."""
    if host.lower() == "localhost":
        return True
    return _is_ip_address(host) and ipaddress.ip_address(host).is_loopback


def binary_vector_error(*, features: list[str]) -> str:
    """Return the message for binary vector features."""
    return (
        f"Chroma does not support binary vector features (found: {', '.join(features)}). Remove 'quantization' "
        "from the embeddings operator or use a provider that supports binary vectors (e.g. Milvus)."
    )


def several_vectors_error(*, features: list[str]) -> str:
    """Return the message for more than one vector feature."""
    return f"Chroma stores one vector per record, but several are available: {', '.join(features)}"


class ChromaConfig(BaseModel):
    """User-facing configuration for the Chroma vector store adapter.

    Describes the fields the user writes inside ``provider_config`` when selecting the ``chroma`` provider in a
    VectorDB operator node.
    """

    # Secret-capable keys; see docpipe.core.operators.secret_fields. ``host`` is one so that a literal host is
    # checked against ``allowed_destinations`` when the key is a secret-store reference.
    SECRET_FIELDS: ClassVar[tuple[str, ...]] = ("api_key", "host")

    model_config = ConfigDict(extra="ignore")

    collection_name: str = Field(description="Name of the Chroma collection to write to.")
    connection_type: Literal["server", "cloud"] = Field(
        default=CONNECTION_SERVER,
        description="Connection type: 'server' for a local or remote Chroma server, or 'cloud' for Chroma Cloud.",
    )
    host: str = Field(
        default="localhost",
        description="Chroma server hostname or IP address, without a scheme, port or path. Used by 'server'.",
    )
    port: int = Field(default=8000, ge=1, le=65535, description="Chroma server port. Used by 'server'.")
    secure: bool = Field(
        default=False,
        description="Use HTTPS for a 'server' connection. Chroma Cloud always uses HTTPS.",
    )
    tenant: str | None = Field(
        default=None,
        description="Chroma tenant. Defaults to Chroma's default tenant, or is inferred from the key for 'cloud'.",
    )
    database: str | None = Field(
        default=None,
        description="Chroma database. Defaults to Chroma's default database, or is inferred from the key for 'cloud'.",
    )
    auth_type: Literal["none", "token"] = Field(
        default=AUTH_NONE,
        description="Authentication for a 'server' connection: 'none' or 'token'.",
    )
    auth_header: Literal["authorization", "x-chroma-token"] = Field(
        default=HEADER_AUTHORIZATION,
        description="Header that carries the token: 'authorization' (as a bearer token) or 'x-chroma-token'.",
    )
    api_key: str | None = Field(
        default=None,
        repr=False,
        json_schema_extra={"sensitive": True},
        description="Chroma Cloud API key, or the token for a 'server' connection.",
    )
    distance_metric: Literal["cosine", "l2", "ip"] = Field(
        default="cosine",
        description="Distance metric for vector search. Fixed when the collection is created.",
    )
    index_parameters: dict[str, int] = Field(
        default_factory=dict,
        description=(
            "HNSW settings used when a 'server' collection is created: ef_construction, max_neighbors, ef_search, "
            "batch_size, sync_threshold. Chroma Cloud ignores them."
        ),
    )
    batch_size: int = Field(
        default=DEFAULT_BATCH_SIZE,
        ge=1,
        le=MAX_BATCH_SIZE,
        description="Maximum number of chunks per write request. The server limit applies when it is lower.",
    )
    timeout: int = Field(
        default=DEFAULT_TIMEOUT_SECONDS,
        ge=1,
        le=MAX_TIMEOUT_SECONDS,
        description="Timeout in seconds for connecting and for each request.",
    )

    # Added by the operator, not by the user, and left out of the published schema. They are declared so that an
    # unusable mapping is reported without a connection. ``feature_mappings`` is checked against
    # ``available_features``, so it has to come after it.
    add_sparse_vector: SkipJsonSchema[bool] = Field(default=False, repr=False)
    available_features: SkipJsonSchema[dict[str, Any]] = Field(default_factory=dict, repr=False)
    feature_mappings: SkipJsonSchema[list[dict[str, Any]]] = Field(default_factory=list, repr=False)
    schema_template_path: SkipJsonSchema[Any] = Field(default=None, repr=False)
    # Set by the adapter when the host came from a secret store, so that messages mask it.
    mask_host: SkipJsonSchema[bool] = Field(default=False, repr=False)

    @field_validator("collection_name")
    @classmethod
    def _validate_collection_name(cls, value: str) -> str:
        """Require a name that the Chroma server accepts."""
        if not _COLLECTION_NAME_REGEX.fullmatch(value) or ".." in value or _is_ip_address(value):
            raise ValueError(_COLLECTION_NAME_RULE)
        return value

    @field_validator("host")
    @classmethod
    def _validate_host(cls, value: str) -> str:
        """Require a bare host: the client would otherwise ignore the configured port or scheme."""
        if value == DocpipeConstants.VALIDATION_SECRET_SENTINEL:
            return value  # a reference that is not resolved during flow validation
        host = cls._resolve(field_name="host", value=value)
        if not _HOST_NAME_REGEX.fullmatch(host) and not _is_ip_address(host):
            raise ValueError("host must be a host name or IP address without a scheme, port or path")
        return value

    @field_validator("tenant", "database")
    @classmethod
    def _validate_namespace(cls, value: str | None, info: ValidationInfo) -> str | None:
        """Require a name that stays one segment of the request path."""
        if not value:
            return None
        name = cls._resolve(field_name=str(info.field_name), value=value)
        if not _NAMESPACE_REGEX.fullmatch(name) or not name.strip("."):
            raise ValueError(f"{info.field_name} must hold only characters from [a-zA-Z0-9._-], and not only dots")
        return value

    @field_validator("api_key")
    @classmethod
    def _validate_api_key(cls, value: str | None) -> str | None:
        """Require a key that fits in a header. HTTP libraries quote an illegal header value in their error."""
        if not value:
            return None
        if not _KEY_REGEX.fullmatch(cls._resolve(field_name="api_key", value=value)):
            raise ValueError("api_key must not be empty or hold spaces, line breaks or non-ASCII characters")
        return value

    @field_validator("index_parameters")
    @classmethod
    def _validate_index_parameters(cls, value: dict[str, int]) -> dict[str, int]:
        """Accept only known HNSW settings with positive values."""
        unknown = sorted(set(value) - set(INDEX_PARAMETER_NAMES))
        if unknown:
            raise ValueError(
                f"unknown index_parameters: {', '.join(unknown)}. Use one of: {', '.join(INDEX_PARAMETER_NAMES)}"
            )
        not_positive = sorted(name for name, number in value.items() if number < 1)
        if not_positive:
            raise ValueError(f"index_parameters must be positive: {', '.join(not_positive)}")
        return value

    @field_validator("add_sparse_vector")
    @classmethod
    def _validate_dense_only(cls, value: bool) -> bool:
        """Reject sparse mode."""
        if value:
            raise ValueError("Chroma supports dense vectors only: set add_sparse_vector to false")
        return value

    @field_validator("available_features", "feature_mappings", mode="before")
    @classmethod
    def _default_when_null(cls, value: Any, info: ValidationInfo) -> Any:
        """Read null as absent."""
        if value is None:
            return {} if info.field_name == "available_features" else []
        return value

    @field_validator("available_features")
    @classmethod
    def _validate_vectors(cls, value: dict[str, Any]) -> dict[str, Any]:
        """Require at most one vector per record, and no binary one."""
        vectors = cls._vector_features(value)
        binary = [name for name in vectors if is_binary_vector_feature(feature_config=value[name])]
        if binary:
            raise ValueError(binary_vector_error(features=binary))
        if len(vectors) > 1:
            raise ValueError(several_vectors_error(features=vectors))
        return value

    @field_validator("feature_mappings")
    @classmethod
    def _validate_mappings(cls, value: list[dict[str, Any]], info: ValidationInfo) -> list[dict[str, Any]]:
        """Reject column names that cannot be stored."""
        features = info.data.get("available_features")
        if features is None:
            return value  # already reported
        columns = cls._metadata_columns(features=features, mappings=value)
        # The primary feature is not in columns, so features that share its column are counted separately.
        to_pk = [name for name, column in feature_mapping_items(value) if column == _PK]
        problems = [f"several features are mapped to the column '{_PK}'"] if len(to_pk) > 1 else []
        problems += [
            f"several features are mapped to the column '{column}'"
            for column, uses in Counter(columns.values()).items()
            if uses > 1 and column != _PK
        ]
        for name, column in columns.items():
            if column == _PK:
                problems.append(f"only the primary feature can be mapped to '{_PK}', not '{name}'")
            elif column in RESERVED_METADATA_KEYS or column.startswith(RESERVED_METADATA_PREFIXES):
                problems.append(f"the column name '{column}' is reserved by Chroma or docpipe")
        if problems:
            raise ValueError("; ".join(problems))
        return value

    @model_validator(mode="after")
    def _validate_cross_field(self) -> "ChromaConfig":
        """Check credential and Chroma Cloud settings that depend on each other."""
        if self.connection_type == CONNECTION_CLOUD:
            if not self.api_key:
                raise ValueError("api_key is required when connection_type is 'cloud'")
            if len(self.collection_name) > CLOUD_MAX_COLLECTION_NAME_LENGTH:
                raise ValueError(
                    f"collection_name must be at most {CLOUD_MAX_COLLECTION_NAME_LENGTH} characters on Chroma Cloud"
                )
        elif self.auth_type == AUTH_TOKEN:
            if not self.api_key:
                raise ValueError("api_key is required when auth_type is 'token'")
            unresolved = self.host == DocpipeConstants.VALIDATION_SECRET_SENTINEL
            if not self.secure and not unresolved and not _is_loopback_host(self.resolved("host") or ""):
                raise ValueError(
                    "secure must be true when auth_type is 'token' and host is not a loopback address; "
                    "credentials must not be sent over an unencrypted connection"
                )
        return self

    @staticmethod
    def _resolve(*, field_name: str, value: str) -> str:
        """Resolve an environment reference, naming the field and not the variable when it is unset."""
        try:
            return str(resolve_env_var(value))
        except ValueError:
            raise ValueError(f"{field_name} references an environment variable that is not set") from None

    @staticmethod
    def _vector_features(features: dict[str, Any]) -> list[str]:
        """Return the dense and binary vector features that the operator would write."""
        return [
            name
            for name, feature in features.items()
            if is_dense_or_binary_vector_feature(feature_config=feature or {})
            and feature.get(OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB, False)
        ]

    @staticmethod
    def _is_primary(feature: dict[str, Any]) -> bool:
        """Return True for the feature that identifies a document."""
        return bool(feature.get(OperatorConstants.Misc.IS_PRIMARY, False)) or OperatorConstants.Misc.PRIMARY in (
            feature.get(OperatorConstants.Misc.TAGS) or []
        )

    @staticmethod
    def _metadata_columns(*, features: dict[str, Any], mappings: list[dict[str, Any]]) -> dict[str, str]:
        """Return feature -> metadata key for the mapped features that are stored as metadata.

        Left out: vectors, the text (stored as the Chroma document), access control, and the primary feature
        when it is mapped to ``pk`` (the record ID is the key). Flow validation does not say which feature is
        primary. Then any feature that is mapped to ``pk`` counts as such, and the run checks it again.
        """
        primary_is_known = any(ChromaConfig._is_primary(feature or {}) for feature in features.values())
        vector_columns = (
            OperatorConstants.Columns.EMBEDDINGS_COLUMN_DEFAULT,
            OperatorConstants.Columns.SPARSE_EMBEDDINGS_COLUMN_DEFAULT,
        )
        columns: dict[str, str] = {}
        for name, column in feature_mapping_items(mappings):
            feature = features.get(name) or {}
            is_vector = str(feature.get(OperatorConstants.Misc.TYPE) or "").startswith("vector")
            if not name or not column or is_vector or name in (*vector_columns, _CONTENT, ACL_FEATURE):
                continue
            if column == _PK and (ChromaConfig._is_primary(feature) or not primary_is_known):
                continue
            columns[name] = column
        return columns

    @property
    def vector_feature(self) -> str:
        """Return the name of the column that holds the vector."""
        return next(iter(self._vector_features(self.available_features)), None) or (
            OperatorConstants.Columns.EMBEDDINGS_COLUMN_DEFAULT
        )

    @property
    def metadata_columns(self) -> dict[str, str]:
        """Return feature -> metadata key for the features that are stored as metadata."""
        return self._metadata_columns(features=self.available_features, mappings=self.feature_mappings)

    @property
    def store_text(self) -> bool:
        """Return False when the chunk text is excluded from the vector store."""
        content = self.available_features.get(_CONTENT) or {}
        return content.get(OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB) is not False

    def resolved(self, field_name: str) -> str | None:
        """Return a string field with its environment reference resolved, or None when it is unset or blank."""
        value = getattr(self, field_name)
        return self._resolve(field_name=field_name, value=value) or None if value else None

    def notices(self) -> list[str]:
        """Return warnings about settings that are ignored or may exceed a Chroma Cloud quota."""
        notices: list[str] = []
        if any(name == ACL_FEATURE for name, _ in feature_mapping_items(self.feature_mappings)):
            notices.append("Chroma does not enforce access control: the allowed_users mapping is ignored")
        if self.schema_template_path:
            notices.append("schema_template_path is OpenSearch-specific and is ignored by Chroma")
        if self.connection_type != CONNECTION_CLOUD:
            if self.auth_type != AUTH_TOKEN:
                unused = [name for name in ("api_key", "auth_header") if name in self.model_fields_set]
                notices += [
                    f"{name} is ignored because auth_type is '{self.auth_type}'"
                    for name in unused
                    if getattr(self, name)
                ]
            return notices
        if self.index_parameters:
            notices.append("Chroma Cloud ignores index_parameters")
        columns = list(self.metadata_columns.values())
        long_names = [column for column in columns if len(column.encode()) > CLOUD_MAX_METADATA_KEY_BYTES]
        if long_names:
            notices.append(
                f"Chroma Cloud allows {CLOUD_MAX_METADATA_KEY_BYTES} bytes per metadata key by default; "
                f"longer mapped columns: {', '.join(long_names)}"
            )
        if len(columns) > CLOUD_MAX_MAPPED_COLUMNS:
            notices.append(
                f"Chroma Cloud allows {CLOUD_MAX_MAPPED_COLUMNS} mapped metadata columns by default; "
                f"this flow maps {len(columns)}"
            )
        return notices
