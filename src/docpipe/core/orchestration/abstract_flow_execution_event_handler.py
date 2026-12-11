# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Abstract event handler for flow execution lifecycle hooks."""

from abc import ABC, abstractmethod
from typing import Any


class AbstractFlowExecutionEventHandler(ABC):
    """
    This abstract class provides methods that handles events triggered while flow is executed.
    """

    @abstractmethod
    def before_flow_execution_start(self, *, orchestrator, flow_def: dict | None = None, user_id: str | None = None):
        """Before flow execution start."""
        ...

    @abstractmethod
    def after_flow_execution_complete(self, op_flow, present_job_status: str, message, global_config=None):
        """After flow execution complete."""
        ...

    @abstractmethod
    def before_step_execution_start(self, *, node_id, node_name, global_config, job_status, prev_results):
        """Before step execution start."""
        ...

    @abstractmethod
    def after_step_execution_complete(
        self,
        *,
        node_id,
        node_name,
        operator_category,
        operator,
        global_config,
        is_last_step,
        metadata,
        start_time,
        tables=None,
    ):
        """After step execution complete."""
        ...

    @abstractmethod
    def after_node_skipped(
        self,
        *,
        node_id,
        node_name,
        operator_type,
        global_config,
        start_time,
        end_time,
        column_names,
        reason: str | None = None,
    ):
        """
        Record node as SKIPPED.

        Args:
            node_id: Node identifier
            node_name: Human-readable node name
            operator_type: Operator type
            global_config: Global configuration containing batch context
            start_time: Start timestamp
            end_time: End timestamp
            column_names: Column names from node output
            reason: Optional reason for skipping (defaults to "Skipped - no input data to process")
        """
        ...

    @abstractmethod
    def after_node_failure(self, *, node_id, node_name, global_config, e):
        """After node failure."""
        ...

    @abstractmethod
    def after_batches_prepared(
        self, *, batches: list[Any], op_flow: list[dict[str, Any]], global_config: dict[str, Any]
    ) -> None:
        """
        Initialize pending batch node stats after batches are materialized.

        Creates PENDING stats for all batch/node combinations for downstream
        batch-participating nodes (excludes ingest operator).

        Args:
            batches: List of BatchInfo objects with batch_id, batch_num, and table
            op_flow: Operator flow definition (DAG)
            global_config: Global configuration dictionary
        """
        ...

    def after_batch_complete(self, *, global_config: dict[str, Any]) -> None:
        """
        Called once when a batch finishes, however it ended. Does nothing by default.

        The engine does not say how the batch ended; an override decides that. The in-memory job
        status is on the orchestrator, readable as ``get_session_info().orchestrator.job_status``.
        With micro-batching on and ``continue_on_batch_failure`` true, a failed batch leaves the job
        status unchanged; check ``orchestrator.has_batch_failed(batch_num=...)`` for that case.

        With micro-batching on, batches run on parallel threads, so this method can be called
        concurrently on the same handler instance. Overrides must be thread-safe.

        Args:
            global_config: The batch's global configuration; carries BATCH_ID and BATCH_NUM
                when micro-batching is enabled
        """
