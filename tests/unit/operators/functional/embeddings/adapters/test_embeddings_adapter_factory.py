# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the embeddings LLMAdapterFactory registry: rejected registrations and unknown names."""

import re

import pytest

from docpipe.core.operators.functional.embeddings.adapters.outbound.factories.llm_adapter_factory import (
    LLMAdapterFactory,
    register_llm_adapter,
)
from docpipe.core.operators.functional.embeddings.ports.outbound.llm_service import LLMServicePort


@pytest.fixture(autouse=True)
def _restore_registry(monkeypatch):
    """Run each test against a copy of the registry so registrations do not leak."""
    monkeypatch.setattr(LLMAdapterFactory, "_registry", dict(LLMAdapterFactory._registry))


class _UnnamedAdapter(LLMServicePort):
    """Adapter that declares no ADAPTER_NAME at all."""


class _BlankNameAdapter(LLMServicePort):
    """Adapter whose ADAPTER_NAME is empty."""

    ADAPTER_NAME = ""


class TestRegister:
    """Registration through the ``register_llm_adapter`` decorator."""

    @pytest.mark.parametrize("adapter_class", [_UnnamedAdapter, _BlankNameAdapter], ids=["missing", "empty"])
    def test_adapter_without_name_is_rejected(self, adapter_class):
        """An adapter with a missing or empty ADAPTER_NAME raises ValueError and is not registered."""
        before = LLMAdapterFactory.list_adapters()

        with pytest.raises(ValueError, match=re.escape(f"Adapter {adapter_class.__name__} must define ADAPTER_NAME")):
            register_llm_adapter(adapter_class)

        assert LLMAdapterFactory.list_adapters() == before


class TestCreate:
    """Creating adapters by name."""

    def test_unknown_adapter_lists_registered_names(self):
        """An unknown adapter name raises ValueError listing every registered adapter."""
        available = ", ".join(LLMAdapterFactory.list_adapters())

        with pytest.raises(
            ValueError, match=re.escape(f"Unknown LLM adapter: 'nope'. Available adapters: {available}")
        ):
            LLMAdapterFactory.create("nope", "some-model")
