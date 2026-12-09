# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the defaults of the LLMServicePort embeddings port."""

from pydantic import BaseModel

from docpipe.core.operators.functional.embeddings.ports.outbound.llm_service import LLMServicePort


class _MinimalService(LLMServicePort):
    """Concrete port that implements only the abstract methods and relies on the base constructor."""

    ADAPTER_NAME = "minimal"
    ADAPTER_DISPLAY_NAME = "Minimal"

    @staticmethod
    def get_config_schema() -> type[BaseModel]:
        """Return a plain schema."""
        return BaseModel

    def generate_embeddings(self, text: str) -> list[float]:
        """Return a fixed vector."""
        return [0.0]

    def generate_embeddings_batch(self, texts: list[str]) -> list[list[float]]:
        """Return one fixed vector per text."""
        return [[0.0] for _ in texts]

    def get_model_token_limit(self) -> int:
        """Return a fixed limit."""
        return 512


def test_base_constructor_keeps_model_name_and_ignores_extra_options():
    """The base constructor stores the model name and accepts adapter-specific keyword options."""
    service = _MinimalService(model_name="tiny-embedder", batch_size=8)

    assert service.model_name == "tiny-embedder"


def test_embedding_dimension_is_unknown_by_default():
    """Without an override the port reports the embedding dimension as unknown (None)."""
    assert _MinimalService(model_name="tiny-embedder").get_embedding_dimension() is None
