# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for per-node scoping when the merged flow definition holds irregular DAG entries.

Uses the recording fake provider of ``test_resolver``; no vault is contacted.
"""

from typing import Any

import pytest

from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.operators.ingest.ingest_source import IngestSourceOperator
from docpipe.integrations.secrets.node_config import resolve_operator_config
from docpipe.integrations.secrets.secret_provider import clear_providers, register_provider
from docpipe.integrations.secrets.secret_value import SecretValue
from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader
from tests.unit.integrations.secrets.test_resolver import RecordingProvider

CANARY = "CANARY_DAG_SECRET_67890"  # pragma: allowlist secret
REFERENCE = "vault://fake/s3/creds#secret_key"  # pragma: allowlist secret


@pytest.fixture(autouse=True)
def _isolate():
    """Start and end every test without registered providers or a loaded configuration."""
    clear_providers()
    DocpipeConfigLoader.reset()
    yield
    clear_providers()
    DocpipeConfigLoader.reset()


@pytest.fixture
def provider() -> RecordingProvider:
    """Register a fake provider holding the S3 secret key and permit every path."""
    fake = RecordingProvider(secrets={"s3/creds": {"secret_key": CANARY}})
    register_provider(name="fake", provider=fake)
    DocpipeConfigLoader._config = {"secrets": {"vault": {"allowed_paths": ["*:**"]}}}
    return fake


def test_own_reference_is_resolved_when_dag_names_no_override_entry(provider: RecordingProvider) -> None:
    """Non-dict DAG entries and non-string ids are ignored; with no override entry the own field resolves."""
    dag: list[Any] = [
        "not-a-node",
        {"id": 7, "name": "ingest_a", "operator": "ingest_source"},
        {"name": None, "id": "n2", "operator": None},
    ]
    config = {
        "name": "ingest_a",
        "provider": "s3",
        "provider_config": {"bucket": "b", "access_key": "AKIA", "secret_key": REFERENCE},
        DocpipeConstants.FLOW_DEFINITION: {DocpipeConstants.DAG: dag},
    }

    resolved = resolve_operator_config(operator_class=IngestSourceOperator, config=config)

    secret = resolved["provider_config"]["secret_key"]
    assert isinstance(secret, SecretValue)
    assert secret.reveal() == CANARY
    assert resolved[DocpipeConstants.FLOW_DEFINITION] == {DocpipeConstants.DAG: dag}
    assert provider.calls == [("s3/creds", "secret_key")]
