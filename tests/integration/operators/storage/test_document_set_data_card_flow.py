# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""End-to-end data card recording through a real flow run.

Flow: ingest_source (filesystem) -> extract_operator -> chunker -> document_set, run by the Python orchestrator against a temporary
DuckDB file. The extract step is part of the flow because flow validation requires the ``content`` column the chunker
reads. The card is read back from the repository the operator wrote to.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from docpipe.core.assets.common.factories.asset_repository_factory import AssetRepositoryFactory
from docpipe.core.assets.document_sets.application.services.data_card_service import DataCardService
from docpipe.core.assets.document_sets.domain.models.document_set import DocumentSet
from docpipe.core.constants.operator_constants import OperatorConstants

_FIXTURES_DIR = Path(__file__).parents[3] / "fixtures" / "customer_support_docs"
_SET_NAME = "Data Card End To End"


@pytest.mark.integration
class TestDocumentSetDataCardFlow:
    @pytest.fixture(autouse=True)
    def _isolated_storage(self, tmp_path, monkeypatch):
        if not _FIXTURES_DIR.exists():
            pytest.skip(f"Fixture directory not found: {_FIXTURES_DIR}")
        monkeypatch.setenv("DOCPIPE_DATA_PATH", str(tmp_path / "data"))
        monkeypatch.chdir(tmp_path)

    @staticmethod
    def _flow(
        *, database_path: str, flow_id: str | None, micro_batching: bool = False, micro_batch_size: int | None = None
    ) -> dict:
        global_config: dict = {
            "doc_column": "doc_content",
            "data_storage_type": "local",
            "enable_micro_batching": micro_batching,
        }
        if micro_batch_size is not None:
            global_config["micro_batch_size"] = micro_batch_size
        flow: dict = {"flow_name": "data-card-e2e", "global_config": global_config}
        if flow_id is not None:
            flow["flow_id"] = flow_id
        return flow | {
            "flow": [
                {
                    "type": "ingest_source",
                    "name": "ingest",
                    "config": {
                        "provider": "filesystem",
                        "provider_config": {"paths": [str(_FIXTURES_DIR)]},
                        "include_filter": "txt",
                        "max_files": 3,
                        "force_ingest": True,
                    },
                },
                {
                    "type": "extract_operator",
                    "name": "extract",
                    "depends_on": ["ingest"],
                    "config": {
                        "text_extraction": {"provider": "docling_library", "doc_column": "doc_content"},
                        "entity_extraction": {"provider": "none"},
                    },
                },
                {"type": "chunker", "name": "chunk", "depends_on": ["extract"], "config": {}},
                {
                    "type": "document_set",
                    "name": "store",
                    "depends_on": ["chunk"],
                    "config": {"document_set_name": _SET_NAME, "database_path": database_path},
                },
            ],
        }

    @staticmethod
    def _run(*, flow_def: dict, job_id: str) -> None:
        from docpipe.lib.docpipe_flow_manager import DocpipeFlowManager

        DocpipeFlowManager(
            flow_def=flow_def, job_id=job_id, enable_execution_reporter=False, configure_logging=False
        ).execute()

    @staticmethod
    def _card(*, database_path: str):
        repository = AssetRepositoryFactory.create_repository(
            asset_type=DocumentSet,
            config_override={OperatorConstants.DocumentSet.DATABASE_PATH: database_path},
        )
        document_sets = [doc_set for doc_set in repository.find_all() if doc_set.name == _SET_NAME]
        assert len(document_sets) == 1
        return DataCardService(repository=repository).get_card(document_set_id=document_sets[0].asset_id)

    def test_flow_run_records_the_card(self, tmp_path):
        database_path = str(tmp_path / "sets.duckdb")
        flow_id = str(uuid.uuid4())
        job_id = str(uuid.uuid4())

        self._run(flow_def=self._flow(database_path=database_path, flow_id=flow_id), job_id=job_id)

        card = self._card(database_path=database_path)
        assert len(card.flows) == 1
        flow = card.flows[0]
        assert flow.details.id == flow_id
        assert flow.details.name == "data-card-e2e"
        assert [job.id for job in flow.details.jobs] == [job_id]
        (run,) = flow.details.jobs[0].runs
        assert run.id
        assert [operator.type for operator in run.operators] == ["ingest_source", "extract_operator", "chunker"]
        assert run.operators[0].sources[0].paths == [str(_FIXTURES_DIR)]
        assert run.operators[2].chunk_details is not None
        assert flow.details.jobs[0].documents is not None
        assert flow.details.jobs[0].documents.processed_count

    def test_flow_without_flow_id_groups_runs_under_one_flow(self, tmp_path):
        # A flow file without a flow_id is compiled with a random one, which must not key the card.
        database_path = str(tmp_path / "sets.duckdb")
        job_id = str(uuid.uuid4())

        for _ in range(2):
            self._run(flow_def=self._flow(database_path=database_path, flow_id=None), job_id=job_id)

        card = self._card(database_path=database_path)
        assert len(card.flows) == 1
        flow = card.flows[0]
        assert (flow.details.id, flow.details.name) == ("data-card-e2e", "data-card-e2e")
        assert [job.id for job in flow.details.jobs] == [job_id]
        assert len(flow.details.jobs[0].runs) == 2

    def test_micro_batches_aggregate_their_counts(self, tmp_path):
        baseline_path = str(tmp_path / "baseline.duckdb")
        batched_path = str(tmp_path / "batched.duckdb")
        self._run(flow_def=self._flow(database_path=baseline_path, flow_id=str(uuid.uuid4())), job_id=str(uuid.uuid4()))
        batched_flow = self._flow(
            database_path=batched_path, flow_id=str(uuid.uuid4()), micro_batching=True, micro_batch_size=1
        )

        self._run(flow_def=batched_flow, job_id=str(uuid.uuid4()))

        (baseline_job,) = self._card(database_path=baseline_path).flows[0].details.jobs
        (batched_job,) = self._card(database_path=batched_path).flows[0].details.jobs
        assert baseline_job.documents is not None
        assert batched_job.documents is not None
        assert batched_job.documents.processed_count == baseline_job.documents.processed_count
        assert [run.id for run in batched_job.runs] != []
