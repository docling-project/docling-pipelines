# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Guard the SingleStore sample flow against drift from the adapter config schema."""

import json
from pathlib import Path
from typing import Any

import pytest

from docpipe.core.operators.vectordb.adapters.outbound.singlestore.config import SingleStoreConfig

SAMPLE_FLOW_PATH = Path(__file__).resolve().parents[4] / "sample_flows" / "vectordb" / "singlestore_integration.json"


@pytest.fixture(scope="module")
def vectordb_node() -> dict[str, Any]:
    flow = json.loads(SAMPLE_FLOW_PATH.read_text(encoding="utf-8"))
    nodes = [node for node in flow["flow"] if node["type"] == "vectordb"]
    assert len(nodes) == 1
    return nodes[0]


def test_sample_flow_uses_singlestore_provider(vectordb_node: dict[str, Any]) -> None:
    assert vectordb_node["config"]["provider"] == "singlestore"


def test_sample_flow_provider_config_is_valid(vectordb_node: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SINGLESTORE_PASSWORD", "unit-test-value")
    config = SingleStoreConfig(**vectordb_node["config"]["provider_config"])
    assert config.ssl_mode == "require"
    assert config.password == "${SINGLESTORE_PASSWORD}"


def test_sample_flow_provider_config_has_no_unknown_keys(vectordb_node: dict[str, Any]) -> None:
    """SingleStoreConfig ignores extra keys, so a renamed field would otherwise go unnoticed."""
    unknown = set(vectordb_node["config"]["provider_config"]) - set(SingleStoreConfig.model_fields)
    assert not unknown
