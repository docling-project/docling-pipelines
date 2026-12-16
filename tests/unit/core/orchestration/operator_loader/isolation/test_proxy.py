# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Parent-side isolation proxy: node-config scoping and the requests refused before a worker is started."""

import re
from collections.abc import Generator

import pyarrow as pa
import pytest

from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.orchestration.operator_loader.isolation.proxy import IsolatedOperatorProxy, extract_own_config
from docpipe.core.orchestration.operator_loader.isolation.worker_client import get_worker_pool
from docpipe.core.orchestration.operator_loader.ports.operator_source import OperatorInfo, TrustClass
from docpipe.exceptions.docpipe_exceptions import DocpipeException


@pytest.fixture(autouse=True)
def _release_workers() -> Generator[None, None, None]:
    """No test here may leave a worker in the process-wide pool."""
    yield
    get_worker_pool().release_all()


def _info(*, source_file: str | None) -> OperatorInfo:
    return OperatorInfo(
        name="IsoOp",
        short_name="iso_op",
        module_path="iso_op.py",
        category="Functional",
        source_location="filesystem:/uploads",
        trust_class=TrustClass.UNTRUSTED,
        source_file=source_file,
    )


class TestExtractOwnConfig:
    """Only the node's own entry of the flow definition is attributed to it."""

    def test_node_missing_from_the_flow_definition_gets_no_config(self) -> None:
        """A node name that matches no DAG entry yields an empty config, even if another node has config."""
        merged = {
            "name": "n9",
            DocpipeConstants.FLOW_DEFINITION: {
                DocpipeConstants.DAG: [{"name": "n1", "id": "id1", "config": {"mode": "echo"}}]
            },
            "n1": {"mode": "override"},
        }

        assert extract_own_config(merged_config=merged) == {}


class TestTransformRefusals:
    """Requests the proxy refuses itself, without acquiring a worker."""

    def test_several_input_tables_are_refused_with_400(self) -> None:
        """Passing ``tables`` raises a 400 ``DocpipeException`` naming the operator and starts no worker."""
        proxy = IsolatedOperatorProxy({}, operator_info=_info(source_file="/uploads/iso_op.py"), run_id="run-1")

        with pytest.raises(DocpipeException, match=re.escape("'iso_op' cannot run with several input tables")) as info:
            proxy.transform(pa.table({"text": ["a"]}), tables={"other": pa.table({"text": ["b"]})})

        assert info.value.status_code == 400
        assert get_worker_pool().size() == 0

    def test_operator_without_a_source_file_is_refused_with_500(self) -> None:
        """An operator info without ``source_file`` raises a 500 ``DocpipeException`` and starts no worker."""
        proxy = IsolatedOperatorProxy({}, operator_info=_info(source_file=None), run_id="run-1")

        with pytest.raises(DocpipeException, match=re.escape("Untrusted custom operator has no source file")) as info:
            proxy.transform(pa.table({"text": ["a"]}))

        assert info.value.status_code == 500
        assert get_worker_pool().size() == 0
