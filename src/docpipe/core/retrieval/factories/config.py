# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Typed access to the ``retrieval`` block of ``docling-pipelines-config.yaml``."""

import os
import re
from collections.abc import Mapping
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.retrieval.domain.models.query import MAX_LIMIT
from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

DEFAULT_CONNECTION = "default"
_PLACEHOLDER = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


class _ConfigBlock(BaseModel):
    """Read-only settings whose validation errors leave out the input, which can hold credentials."""

    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)


class _ModelConfig(_ConfigBlock):
    """A model and the settings for reaching or loading it."""

    model_id: str
    provider_config: dict[str, Any] = Field(default_factory=dict, repr=False)

    @field_validator("provider_config")
    @classmethod
    def _expand(cls, value: dict[str, Any]) -> dict[str, Any]:
        """Read placeholders from the environment."""
        return _expand_placeholders(settings=value)


class LLMConfig(_ModelConfig):
    """The model that writes answers."""

    provider: str


class RerankerConfig(_ModelConfig):
    """The model that sorts hits by how well they answer the question."""

    provider: Literal["cross_encoder", "litellm"]


class VectorConfig(_ConfigBlock):
    """Settings for choosing the hits of a store."""

    reranker: Literal["none"] | RerankerConfig = "none"
    rerank_candidates: int = Field(default=30, ge=1)
    focus_documents: int = Field(default=2, ge=0)
    focus_sections: int = Field(default=20, ge=1)


class SynthesisConfig(_ConfigBlock):
    """Bounds on the context an answer is written from."""

    max_context_characters: int = Field(default=60_000, ge=1)
    max_sql_rows: int = Field(default=50, ge=1)


class SqlConfig(_ConfigBlock):
    """Limits on generated queries. Each one locks the document set database file while it runs."""

    enabled: bool = False
    timeout_seconds: float = Field(default=15, gt=0, le=3600)
    interrupt_grace_seconds: float = Field(default=5, gt=0, le=3600)
    lock_timeout_seconds: float = Field(default=5, gt=0, le=3600)
    max_retries: int = Field(default=2, ge=0)
    max_rows: int = Field(default=1000, ge=1)
    # Written into a SET statement, which takes no parameters, so nothing but a size may pass.
    max_memory: str = Field(default="512MB", pattern=r"^[1-9][0-9]*(KB|MB|GB|TB|KiB|MiB|GiB|TiB)$")
    threads: int = Field(default=2, ge=1)


class AgentConfig(_ConfigBlock):
    """Limits on a run of the agent. The last model call and the reserved time are kept for the answer."""

    enabled: bool = False
    max_llm_calls: int = Field(default=16, ge=2)
    max_tool_calls: int = Field(default=24, ge=1)
    timeout_seconds: float = Field(default=120, gt=0, le=3600)
    answer_reserve_seconds: float = Field(default=15, gt=0)
    max_result_characters: int = Field(default=8_000, ge=1_000)
    max_context_characters: int = Field(default=60_000, ge=10_000)
    max_concurrent_runs: int = Field(default=4, ge=1)

    @model_validator(mode="after")
    def _leave_time_to_search(self) -> Self:
        if self.answer_reserve_seconds >= self.timeout_seconds:
            raise ValueError("answer_reserve_seconds must be smaller than timeout_seconds")
        return self


class EmbeddingsConfig(_ConfigBlock):
    """Which embedding models the server may load, and how to reach them.

    ``allowed_models`` maps a provider to exact model IDs, or ``"*"``. A provider that is not listed allows nothing.
    """

    default_provider: str | None = None
    allowed_models: dict[str, list[str]] = Field(default_factory=dict)
    providers: dict[str, dict[str, Any]] = Field(default_factory=dict, repr=False)

    @field_validator("providers")
    @classmethod
    def _expand(cls, value: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
        """Read placeholders from the environment, for each provider."""
        return {provider: _expand_placeholders(settings=settings) for provider, settings in value.items()}


class CacheConfig(_ConfigBlock):
    """Result cache settings."""

    enabled: bool = True
    ttl_seconds: int = Field(default=300, ge=1)
    max_size: int = Field(default=512, ge=1)


class AsyncQueueConfig(_ConfigBlock):
    """Bounds on asynchronous searches."""

    max_depth: int = Field(default=100, ge=1)
    result_ttl_seconds: int = Field(default=900, ge=1)
    max_results: int = Field(default=2048, ge=1)


class RetrievalConfig(_ConfigBlock):
    """The whole ``retrieval`` block.

    ``vector_stores`` is always ``{provider: {connection name: settings}}``, whichever form the file uses.
    """

    enabled: bool = False
    default_limit: int = Field(default=10, ge=1, le=MAX_LIMIT)
    max_document_sets: int = Field(default=20, ge=1)
    max_concurrent_searches: int = Field(default=8, ge=1)
    search_timeout_seconds: float = Field(default=20, gt=0)
    vector: VectorConfig = Field(default_factory=VectorConfig)
    vector_stores: dict[str, dict[str, dict[str, Any]]] = Field(default_factory=dict, repr=False)
    llm: LLMConfig | None = None
    synthesis: SynthesisConfig = Field(default_factory=SynthesisConfig)
    sql: SqlConfig = Field(default_factory=SqlConfig)
    agent: AgentConfig = Field(default_factory=AgentConfig)
    embeddings: EmbeddingsConfig = Field(default_factory=EmbeddingsConfig)
    cache: CacheConfig = Field(default_factory=CacheConfig)
    async_queue: AsyncQueueConfig = Field(default_factory=AsyncQueueConfig)

    @classmethod
    def load(cls) -> "RetrievalConfig":
        """Read the block from the config file.

        Raises:
            pydantic.ValidationError: If the block is invalid. The message holds no configured values.
        """
        return cls.model_validate(DocpipeConfigLoader.get(key="retrieval", default={}))

    @field_validator("vector_stores", mode="before")
    @classmethod
    def _normalize_vector_stores(cls, value: Any) -> dict[str, Any]:
        """Turn flat and nested provider blocks into named connections."""
        if not isinstance(value, Mapping):
            raise ValueError("must map each provider to its connection settings")
        return {provider: _usable_connections(provider=provider, block=block) for provider, block in value.items()}

    @property
    def sql_enabled(self) -> bool:
        """Whether document set tables are queried, which needs a model to write the SQL."""
        return self.sql.enabled and self.llm is not None


def _usable_connections(*, provider: str, block: Any) -> dict[str, dict[str, Any]]:
    """Return a provider's named connections, without those whose environment variables are not set."""
    usable = {}
    for name, settings in _named_connections(block=block).items():
        if _has_unset_variable(settings=settings):
            logger.warning("Ignoring a %s retrieval connection: it uses an unset environment variable", provider)
            continue
        usable[name] = _expand_placeholders(settings=settings)
    return usable


def _named_connections(*, block: Any) -> Mapping[str, Mapping[str, Any]]:
    """Wrap a flat block as the ``default`` connection; a nested one already has names."""
    if not isinstance(block, Mapping):
        raise ValueError("a provider block must be a mapping")

    is_nested = {isinstance(value, Mapping) for value in block.values()}
    if is_nested == {True, False}:
        raise ValueError("a provider block must hold either settings or named connections, not both")
    if is_nested == {False}:
        return {DEFAULT_CONNECTION: block}

    # The names are left out of the message, because a mistyped one can be a URL with credentials.
    if not all(re.fullmatch(OperatorConstants.VectorDB.CONNECTION_LABEL_PATTERN, str(name)) for name in block):
        raise ValueError("a connection name may hold only letters, digits, '.', '_' and '-', up to 64 characters")
    return block


def _placeholder_variable(value: Any) -> str | None:
    """Return NAME when the whole value is ``${NAME}``; ``$NAME`` can be a real password, so it stays literal."""
    match = _PLACEHOLDER.fullmatch(value) if isinstance(value, str) else None
    return match[1] if match else None


def _has_unset_variable(*, settings: Mapping[str, Any]) -> bool:
    """Tell whether any value names an environment variable that is not set."""
    variables = [_placeholder_variable(value) for value in settings.values()]
    return any(variable not in os.environ for variable in variables if variable)


def _expand_placeholders(*, settings: Mapping[str, Any]) -> dict[str, Any]:
    """Replace each ``${NAME}`` value with its environment variable.

    An unset variable leaves the value as written. Dropping it would make the LLM clients fall back to other
    credentials in the server's environment.
    """
    expanded = {}
    for key, value in settings.items():
        variable = _placeholder_variable(value)
        expanded[key] = os.environ.get(variable, value) if variable else value
    return expanded
