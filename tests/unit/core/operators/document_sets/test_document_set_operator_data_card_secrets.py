# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""A vault reference in an upstream node never reaches the data card (design D6, executor path).

The operator is built by a real ``PythonOperatorExecutor``, so the configuration the builder reads is the one the
executor prepares: the node's own fields resolved, the flow definition left as written.
"""

import json

import pyarrow as pa
import pytest

from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.operators.document_sets.data_card_run_builder import DataCardRunBuilder
from docpipe.core.operators.document_sets.document_set_operator import DocumentSetOperator
from docpipe.core.orchestration.python.python_operator_executor import PythonOperatorExecutor
from docpipe.integrations.secrets.secret_provider import SecretProvider, clear_providers, register_provider
from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader

CANARY = "CANARY_BUCKET_VALUE_4242"
REFERENCE = "vault://fake/s3/creds#bucket"  # pragma: allowlist secret
NODE_ID = "node_store"


class _CanaryProvider(SecretProvider):
    def __init__(self) -> None:
        self.calls: list[tuple[str, str | None]] = []

    def authenticate(self) -> None:
        pass

    def get_secret(self, *, path: str, key: str | None = None) -> str:
        self.calls.append((path, key))
        return CANARY

    def is_available(self) -> bool:
        return True


@pytest.fixture(autouse=True)
def _isolated_providers():
    clear_providers()
    DocpipeConfigLoader.reset()
    yield
    clear_providers()
    DocpipeConfigLoader.reset()


def _flow_definition() -> dict:
    return {
        "name": "secret-flow",
        "flow_id": "flow-1",
        "dag": [
            {
                "id": "node_ingest",
                "name": "Ingest",
                "operator": "ingest_source",
                "config": {
                    "provider": "s3",
                    "provider_config": {"bucket": REFERENCE, "prefix": "incoming/"},
                },
                "input_edges": [],
            },
            {
                "id": NODE_ID,
                "name": "Store",
                "operator": "document_set",
                "config": {},
                "input_edges": [{"node_id_ref": "node_ingest"}],
            },
        ],
    }


def test_upstream_reference_and_resolved_value_stay_out_of_the_card(tmp_path):
    provider = _CanaryProvider()
    register_provider(name="fake", provider=provider)
    params = {
        "document_set_name": "Secret Set",
        "database_path": str(tmp_path / "sets.duckdb"),
        "id": NODE_ID,
        "job_id": "job-1",
        "job_run_id": "run-1",
        DocpipeConstants.FLOW_DEFINITION: _flow_definition(),
    }
    executor = PythonOperatorExecutor(name="Store", operator="document_set", params=params)

    operator = executor.get_operator()
    assert isinstance(operator, DocumentSetOperator)
    record = DataCardRunBuilder.build(config=operator.config, table=pa.table({"id": ["a", "b"]}), start_time=None)

    serialized = json.dumps(record.run.to_dict()) + json.dumps(
        {"flow_id": record.flow_id, "flow_name": record.flow_name, "job_id": record.job_id}
    )
    assert REFERENCE not in serialized
    assert "vault://" not in serialized
    assert CANARY not in serialized
    assert provider.calls == [], "the document_set node must not resolve another node's reference"
    ingest = record.run.operators[0]
    assert ingest.type == "ingest_source"
    assert ingest.sources[0].name is None
    assert ingest.sources[0].paths == ["incoming/"]


def test_resolving_an_upstream_node_does_not_leak_into_the_persisted_card(tmp_path):
    """Run the upstream node first, then ``document_set`` over the same flow definition, and read the stored card.

    A resolver that wrote the resolved value back into the shared ``flow_definition`` dict would only show up here.
    """
    from docpipe.core.assets.common.factories.asset_repository_factory import AssetRepositoryFactory
    from docpipe.core.assets.document_sets.application.services.data_card_service import DataCardService
    from docpipe.core.assets.document_sets.domain.models.document_set import DocumentSet
    from docpipe.core.constants.operator_constants import OperatorConstants

    provider = _CanaryProvider()
    register_provider(name="fake", provider=provider)
    DocpipeConfigLoader._config = {
        **DocpipeConfigLoader.get_config(),
        "secrets": {"vault": {"allowed_paths": ["*:**"], "allowed_destinations": ["*"]}},
    }
    database_path = str(tmp_path / "sets.duckdb")
    definition = _flow_definition()
    shared = {
        "database_path": database_path,
        "job_id": "job-1",
        "job_run_id": "run-1",
        DocpipeConstants.FLOW_DEFINITION: definition,
    }

    ingest = PythonOperatorExecutor(
        name="Ingest",
        operator="ingest_source",
        params={**shared, "id": "node_ingest", **definition["dag"][0]["config"]},
    ).get_operator()
    assert provider.calls, "the upstream node must resolve its own reference"
    assert ingest.config["provider_config"]["bucket"].reveal() == CANARY, "the canary must reach the upstream node"

    store = PythonOperatorExecutor(
        name="Store",
        operator="document_set",
        params={**shared, "document_set_name": "Secret Set", "id": NODE_ID},
    ).get_operator()
    assert isinstance(store, DocumentSetOperator)
    _, metadata = store.transform(pa.table({"id": ["a", "b"], "size": [1, 2], "pages_processed": [1, 1]}))

    repository = AssetRepositoryFactory.create_repository(
        asset_type=DocumentSet, config_override={OperatorConstants.DocumentSet.DATABASE_PATH: database_path}
    )
    card = DataCardService(repository=repository).get_card(document_set_id=metadata["document_set_id"])
    assert metadata[OperatorConstants.DocumentSet.META_DATA_CARD_STATUS] == (
        OperatorConstants.DocumentSet.DATA_CARD_STATUS_RECORDED
    ), "recording must have succeeded, or the leak checks below prove nothing"
    recorded_run = card.flows[0].details.jobs[0].runs[0]
    recorded_ingest = recorded_run.operators[0]
    assert recorded_ingest.type == "ingest_source"
    assert recorded_ingest.sources[0].paths == ["incoming/"]
    stored = json.dumps(card.to_dict())
    assert CANARY not in stored
    assert REFERENCE not in stored
    assert "vault://" not in stored
    assert CANARY not in json.dumps(definition), "the shared flow definition must stay unresolved"
