# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Shared state reset for the secret conformance suite."""

import importlib.util
import sys
from collections.abc import Generator

import pytest

from docpipe.core.orchestration.operator_loader.isolation.worker_client import get_worker_pool
from docpipe.integrations.secrets.registry import get_registry
from docpipe.integrations.secrets.secret_provider import clear_providers
from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader
from tests.unit.operators.vectordb.chroma.fakes import FakeServer, build_modules

# Chroma is an optional extra. One set of modules for the whole run, because the adapter keeps a reference to it.
_CHROMA_STAND_IN = {} if importlib.util.find_spec("chromadb") else build_modules(FakeServer())


@pytest.fixture(autouse=True)
def _chroma_stand_in(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let the Chroma entries run where the optional client is not installed, each with its own client pool."""
    for name, module in _CHROMA_STAND_IN.items():
        monkeypatch.setitem(sys.modules, name, module)
    from docpipe.core.operators.vectordb.adapters.outbound.chroma import client_pool

    monkeypatch.setattr(client_pool, "_POOL", client_pool.ChromaClientPool())


@pytest.fixture(autouse=True)
def _clean_secret_state() -> Generator[None, None, None]:
    """Start and end every test without providers, policy, registry entries or isolation workers."""
    clear_providers()
    DocpipeConfigLoader.reset()
    get_registry().clear_all()
    yield
    get_worker_pool().release_all()
    get_registry().clear_all()
    clear_providers()
    DocpipeConfigLoader.reset()
