# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for cooperative flow cancellation in streaming orchestrator."""

import threading
from uuid import uuid4

import pyarrow as pa
import pytest

from docpipe.core.orchestration.streaming.graph.execution_engine import GraphExecutionEngine
from docpipe.core.orchestration.streaming.graph.flow_model import FlowGraph, Node
from docpipe.core.orchestration.streaming.graph.output_buffer import OperatorOutput
from docpipe.exceptions.docpipe_exceptions import FlowCancelledException, FlowExecutionFailedException


def test_execution_engine_stops_when_cancel_signal_is_set() -> None:
    """GraphExecutionEngine halts before starting the next node with unwrapped FlowCancelledException."""
    node1_id = uuid4()
    node2_id = uuid4()

    node1 = Node(id=node1_id, name="node1", operator_name="noop", operator_config={})
    node2 = Node(id=node2_id, name="node2", operator_name="noop", operator_config={})

    graph = FlowGraph()
    graph.add_node(node1)
    graph.add_node(node2)

    cancel_signal = threading.Event()

    engine = GraphExecutionEngine(
        flow_graph=graph,
        ordered_operator_ids=[node1_id, node2_id],
        cancel_signal=cancel_signal,
    )

    cancel_signal.set()

    with pytest.raises(FlowCancelledException) as exc_info:
        engine.execute()

    assert isinstance(exc_info.value, FlowExecutionFailedException)
    assert str(exc_info.value) == "Flow execution was cancelled."


def test_execution_engine_runs_normally_without_cancel_signal(monkeypatch: pytest.MonkeyPatch) -> None:
    """GraphExecutionEngine completes all nodes when cancel signal is not set."""
    node_id = uuid4()
    node = Node(id=node_id, name="node1", operator_name="noop", operator_config={})

    graph = FlowGraph()
    graph.add_node(node)

    engine = GraphExecutionEngine(
        flow_graph=graph,
        ordered_operator_ids=[node_id],
        cancel_signal=None,
    )

    monkeypatch.setattr(
        engine,
        "_execute_simple_node",
        lambda node, input_table: OperatorOutput(tables=[pa.table({"a": [1]})], metadata={}),
    )

    results = engine.execute()
    assert node_id in results


def test_execution_engine_halts_before_node_2_when_cancelled_during_node_1(monkeypatch: pytest.MonkeyPatch) -> None:
    """When cancel_signal is set while node 1 is running, node 1 completes and node 2 never starts."""
    node1_id = uuid4()
    node2_id = uuid4()

    node1 = Node(id=node1_id, name="node1", operator_name="noop", operator_config={})
    node2 = Node(id=node2_id, name="node2", operator_name="noop", operator_config={})

    graph = FlowGraph()
    graph.add_node(node1)
    graph.add_node(node2)

    cancel_signal = threading.Event()
    node1_executed = False
    node2_executed = False

    def _execute_node(node: Node, input_table: pa.Table | None) -> OperatorOutput:
        nonlocal node1_executed, node2_executed
        if node.id == node1_id:
            node1_executed = True
            cancel_signal.set()
            return OperatorOutput(tables=[pa.table({"col1": [10]})], metadata={})
        if node.id == node2_id:
            node2_executed = True
            return OperatorOutput(tables=[pa.table({"col2": [20]})], metadata={})
        return OperatorOutput(tables=[], metadata={})

    engine = GraphExecutionEngine(
        flow_graph=graph,
        ordered_operator_ids=[node1_id, node2_id],
        cancel_signal=cancel_signal,
    )
    monkeypatch.setattr(engine, "_execute_simple_node", _execute_node)

    with pytest.raises(FlowCancelledException, match=r"^Flow execution was cancelled\.$"):
        engine.execute()

    assert node1_executed is True
    assert node2_executed is False
