# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""
End-to-end check that after_batch_complete fires once per batch on the Prefect thread-pool path.

Pipeline: ingest_source (filesystem, txt) -> noop. No external services; Prefect runs in-process.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from unittest.mock import patch

import pytest

from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.orchestration.flow_execution_event_handler import FlowExecutionEventHandler
from docpipe.lib.docpipe_flow_manager import DocpipeFlowManager


def _flow(*, docs_path: Path, micro_batching: bool) -> dict:
    return {
        "flow_name": "after-batch-complete-it",
        "flow_id": str(uuid.uuid4()),
        "global_config": {
            "doc_column": "content",
            "storage": "in-memory",
            "force_ingest": True,
            "enable_micro_batching": micro_batching,
            "micro_batch_size": 1,
            "max_concurrent_batches": 2,
        },
        "flow": [
            {
                "type": "ingest_source",
                "name": "ingest",
                "config": {
                    "provider": "filesystem",
                    "provider_config": {"paths": [str(docs_path)]},
                    "include_filter": "txt",
                    "force_ingest": True,
                },
            },
            {"type": "noop", "name": "passthrough", "depends_on": ["ingest"], "config": {"sleep_sec": 0}},
        ],
    }


def _run(*, tmp_path: Path, micro_batching: bool) -> list[dict]:
    for n in range(3):
        (tmp_path / f"doc{n}.txt").write_text(f"document {n}")
    events: list[dict] = []

    def record(_self, *, global_config, success):
        events.append({"global_config": dict(global_config), "success": success})

    with patch.object(FlowExecutionEventHandler, "after_batch_complete", record):
        DocpipeFlowManager(
            flow_def=_flow(docs_path=tmp_path, micro_batching=micro_batching),
            enable_execution_reporter=False,
            configure_logging=False,
        ).execute()
    return events


@pytest.mark.integration
class TestAfterBatchCompleteIntegration:
    def test_micro_batching_fires_once_per_batch(self, tmp_path):
        events = _run(tmp_path=tmp_path, micro_batching=True)

        assert len(events) == 3
        assert all(e["success"] for e in events)
        assert sorted(e["global_config"][DocpipeConstants.BATCH_NUM] for e in events) == [0, 1, 2]
        batch_ids = {e["global_config"][DocpipeConstants.BATCH_ID] for e in events}
        assert len(batch_ids) == 3 and None not in batch_ids

    def test_no_micro_batching_fires_once(self, tmp_path):
        events = _run(tmp_path=tmp_path, micro_batching=False)

        assert len(events) == 1
        assert events[0]["success"] is True
        assert events[0]["global_config"].get(DocpipeConstants.BATCH_ID) is None
