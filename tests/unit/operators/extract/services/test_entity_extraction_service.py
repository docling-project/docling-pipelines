# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for EntityExtractionService.

Covers:
- __init__ / configuration wiring
- prepare_schemas: custom_schema path, document_type column path, missing-both error
- _prepare_document_tasks: normal rows, empty-content skip, missing id fallback
- _handle_extraction_result: success, failure result, exception raised by future
- _record_extraction_failure: metadata mutation under lock
- _finalize_table: entities column added, expand path, no-success path, hash id
- _set_execution_status: completed / with-errors / with-warnings
- expand_entities_columns: happy path, empty entities list, non-dict entries
- validate_loaded_schemas: missing-schema warning, success log
- _load_schema_templates: delegates to DocumentClassUtils
- _process_documents_parallel (mocked executor): progress tracking, final update
- _submit_extraction_task: custom_schema used, schema_template used, fallback
- transform: end-to-end with mocked adapter
- _update_extraction_progress: skipped when no job_run_id, stage status counts failed documents as finished
- transform with job context: running/completed entity stage, failed documents, merge with an
  existing text extraction stage, unusable or unreadable existing node stats
- transform: template fallback to custom_schema, existing doc_id_hash column kept
"""

import json
from concurrent.futures import Future
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, create_autospec, patch

import pyarrow as pa
import pytest

from docpipe.core.constants.constants import ExecutionStatus, Metrics
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.extract.services.entity_extraction_service import EntityExtractionService

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_metadata(*, n: int = 2) -> dict[str, Any]:
    """Return a minimal metadata dict matching AbstractOperator.create_base_metadata."""
    return {
        Metrics.External.TOTAL_DOCS: n,
        Metrics.External.PROCESSED_DOCS: 0,
        Metrics.External.FAILED_DOCS_COUNT: 0,
        Metrics.External.FAILED_DOCS: [],
        Metrics.External.SKIPPED_DOCS_COUNT: 0,
        Metrics.External.SKIPPED_DOCS: [],
        Metrics.External.NODE_STATUS: ExecutionStatus.COMPLETED.value,
    }


def _make_table(*, n: int = 2, with_document_type: bool = False, content_col: str = "content") -> pa.Table:
    data: dict[str, list] = {
        "id": [f"doc_{i}" for i in range(n)],
        "name": [f"doc_{i}.txt" for i in range(n)],
        content_col: [f"text for doc {i}" for i in range(n)],
    }
    if with_document_type:
        data["document_type"] = [f"type_{i % 2}" for i in range(n)]
    return pa.table(data)


def _make_adapter(*, success: bool = True, entities: dict | None = None) -> MagicMock:
    adapter = MagicMock()
    adapter.ADAPTER_DISPLAY_NAME = "MockAdapter"
    adapter.extract_entities_single = MagicMock(
        return_value={
            OperatorConstants.Extraction.SUCCESS: success,
            OperatorConstants.Misc.ENTITIES: entities or {"title": "Test"},
            "error": None if success else "extraction failed",
        }
    )
    return adapter


def _make_service(
    *,
    adapter=None,
    config: dict | None = None,
    max_workers: int = 2,
    job_run_id: str | None = None,
    node_id: str | None = None,
    node_name: str | None = None,
    batch_id: str | None = None,
) -> EntityExtractionService:
    if adapter is None:
        adapter = _make_adapter()
    if config is None:
        config = {"custom_schema": {"title": "string"}}
    return EntityExtractionService(
        adapter=adapter,
        config=config,
        max_workers=max_workers,
        job_run_id=job_run_id,
        node_id=node_id,
        node_name=node_name,
        batch_id=batch_id,
    )


def _report_entity_stage(*, completed: int, failed: int, total: int) -> dict[str, Any]:
    """Call _update_extraction_progress and return the entity_extraction stage sent to the job tracker."""
    service = _make_service(job_run_id="jr-1", node_id="n-1", node_name="extract", batch_id="b-1")
    factory = MagicMock()
    factory.create_job_stats_store.return_value.get_node_stats_by_batch_and_node.return_value = None
    job_tracker = factory.create_job_stats_service.return_value

    with patch(
        "docpipe.core.job_management.adapters.config.job_management_factory.get_default_factory",
        return_value=factory,
    ):
        service._update_extraction_progress(
            completed=completed,
            total=total,
            progress_percentage=(completed + failed) / total * 100,
            failed_count=failed,
        )

    job_tracker.update_node_stats.assert_called_once()
    node_stats = job_tracker.update_node_stats.call_args.kwargs["node_stats"]
    node_metadata = node_stats[OperatorConstants.Metadata.NODE_METADATA]["node_metadata"]
    stage_progress = node_metadata[OperatorConstants.Metadata.EXTRACTION_STAGE_PROGRESS]
    return stage_progress[OperatorConstants.Extraction.STAGE_ENTITY_EXTRACTION]


# ---------------------------------------------------------------------------
# __init__
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_init_defaults():
    """Service stores config values and defaults correctly."""
    service = _make_service()

    assert service.doc_column == OperatorConstants.Columns.DOC_COLUMN_DEFAULT
    assert service.output_column == OperatorConstants.Misc.ENTITIES
    assert service.expand_extracted_data is False
    assert service.custom_schema == {"title": "string"}
    assert service.max_workers == 2
    assert service.job_run_id is None
    assert service.node_id is None


@pytest.mark.unit
def test_init_custom_config():
    """Non-default config values are stored correctly."""
    config = {
        "custom_schema": {"amount": "number"},
        OperatorConstants.Columns.DOC_COLUMN: "body",
        OperatorConstants.Columns.OUTPUT_COLUMN: "my_entities",
        OperatorConstants.Config.EXPAND_EXTRACTED_DATA: True,
        OperatorConstants.Columns.DOC_ID_HASH: "my_hash",
    }
    service = _make_service(config=config, job_run_id="jr-1", node_id="n-1", node_name="extractor", batch_id="b-1")

    assert service.doc_column == "body"
    assert service.output_column == "my_entities"
    assert service.expand_extracted_data is True
    assert service.doc_id_hash_column == "my_hash"
    assert service.job_run_id == "jr-1"
    assert service.node_id == "n-1"
    assert service.node_name == "extractor"
    assert service.batch_id == "b-1"


# ---------------------------------------------------------------------------
# prepare_schemas
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_prepare_schemas_with_custom_schema_only():
    """When custom_schema is set and no document_type column, returns empty types/templates."""
    service = _make_service(config={"custom_schema": {"title": "string"}})
    table = _make_table(n=2, with_document_type=False)

    doc_types, templates = service.prepare_schemas(table=table)

    assert doc_types == []
    assert templates == {}


@pytest.mark.unit
def test_prepare_schemas_with_document_type_column():
    """When document_type column exists, loads schemas via DocumentClassUtils and validates."""
    service = _make_service(config={})
    table = _make_table(n=2, with_document_type=True)

    with patch(
        "docpipe.utils.document_class_utils.DocumentClassUtils.get_schema_templates",
        return_value={"type_0": {"field": "string"}},
    ) as mock_get:
        doc_types, templates = service.prepare_schemas(table=table)

    assert len(doc_types) == 2
    mock_get.assert_called_once()
    assert "type_0" in templates


@pytest.mark.unit
def test_prepare_schemas_raises_when_neither_schema_nor_column():
    """ConfigurationError is raised when no custom_schema and no document_type column."""
    from docpipe.exceptions.docpipe_exceptions import ConfigurationError

    service = _make_service(config={})
    table = _make_table(n=2, with_document_type=False)

    with pytest.raises(ConfigurationError):
        service.prepare_schemas(table=table)


# ---------------------------------------------------------------------------
# _prepare_document_tasks
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_prepare_document_tasks_normal():
    """All rows with content produce task dicts."""
    service = _make_service()
    table = _make_table(n=3)
    metadata = _make_metadata(n=3)

    tasks = service._prepare_document_tasks(table, [], metadata)

    assert len(tasks) == 3
    assert tasks[0]["idx"] == 0
    assert tasks[0]["doc_id"] == "doc_0"
    assert tasks[0]["doc_name"] == "doc_0.txt"
    assert "text for doc 0" in tasks[0]["content"]


@pytest.mark.unit
def test_prepare_document_tasks_empty_content_skipped():
    """Rows with empty content are skipped and recorded in metadata."""
    service = _make_service()
    table = pa.table(
        {
            "id": ["doc_0", "doc_1"],
            "name": ["doc_0.txt", "doc_1.txt"],
            "content": ["hello", ""],  # second is empty
        }
    )
    metadata = _make_metadata(n=2)

    tasks = service._prepare_document_tasks(table, [], metadata)

    assert len(tasks) == 1
    assert tasks[0]["doc_id"] == "doc_0"
    assert metadata[Metrics.External.SKIPPED_DOCS_COUNT] == 1


@pytest.mark.unit
def test_prepare_document_tasks_none_content_skipped():
    """Rows with None content are skipped."""
    service = _make_service()
    table = pa.table(
        {
            "id": ["doc_0"],
            "name": ["doc_0.txt"],
            "content": pa.array([None], type=pa.string()),
        }
    )
    metadata = _make_metadata(n=1)

    tasks = service._prepare_document_tasks(table, [], metadata)

    assert len(tasks) == 0
    assert metadata[Metrics.External.SKIPPED_DOCS_COUNT] == 1


@pytest.mark.unit
def test_prepare_document_tasks_missing_id_falls_back_to_path():
    """When id column is absent, path column is used as doc_id."""
    service = _make_service()
    table = pa.table(
        {
            "path": ["/docs/file.txt"],
            "name": ["file.txt"],
            "content": ["some content"],
        }
    )
    metadata = _make_metadata(n=1)

    tasks = service._prepare_document_tasks(table, [], metadata)

    assert tasks[0]["doc_id"] == "/docs/file.txt"


@pytest.mark.unit
def test_prepare_document_tasks_document_type_included():
    """document_type from the list is attached to the task."""
    service = _make_service()
    table = _make_table(n=2)
    metadata = _make_metadata(n=2)
    doc_types = ["invoice", "receipt"]

    tasks = service._prepare_document_tasks(table, doc_types, metadata)

    assert tasks[0]["document_type"] == "invoice"
    assert tasks[1]["document_type"] == "receipt"


# ---------------------------------------------------------------------------
# _handle_extraction_result
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_handle_extraction_result_success():
    """Successful future populates entities_list and increments processed_docs."""
    service = _make_service()
    metadata = _make_metadata(n=1)
    entities_list: list[dict] = [{}]

    task = {"idx": 0, "doc_id": "d1", "doc_name": "d1.txt"}
    future: Future = Future()
    future.set_result(
        {
            OperatorConstants.Extraction.SUCCESS: True,
            OperatorConstants.Misc.ENTITIES: {"title": "Hello"},
        }
    )

    service._handle_extraction_result(future, task, entities_list, metadata)

    assert entities_list[0] == {"title": "Hello"}
    assert metadata[Metrics.External.PROCESSED_DOCS] == 1
    assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 0


@pytest.mark.unit
def test_handle_extraction_result_failure_result():
    """Failed result (success=False) records a failure."""
    service = _make_service()
    metadata = _make_metadata(n=1)
    entities_list: list[dict] = [{}]

    task = {"idx": 0, "doc_id": "d1", "doc_name": "d1.txt"}
    future: Future = Future()
    future.set_result(
        {
            OperatorConstants.Extraction.SUCCESS: False,
            "error": "model timeout",
        }
    )

    service._handle_extraction_result(future, task, entities_list, metadata)

    assert entities_list[0] == {}
    assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 1


@pytest.mark.unit
def test_handle_extraction_result_exception_from_future():
    """An exception thrown by the future is caught and recorded as failure."""
    service = _make_service()
    metadata = _make_metadata(n=1)
    entities_list: list[dict] = [{}]

    task = {"idx": 0, "doc_id": "d1", "doc_name": "d1.txt"}
    future: Future = Future()
    future.set_exception(RuntimeError("GPU OOM"))

    service._handle_extraction_result(future, task, entities_list, metadata)

    assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 1


# ---------------------------------------------------------------------------
# _record_extraction_failure
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_record_extraction_failure_updates_metadata():
    """Failure is recorded and metadata counters increment."""
    service = _make_service()
    metadata = _make_metadata(n=1)
    task = {"doc_id": "d1", "doc_name": "d1.txt"}

    service._record_extraction_failure(task=task, error="something broke", metadata=metadata)

    assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 1
    assert len(metadata[Metrics.External.FAILED_DOCS]) == 1


# ---------------------------------------------------------------------------
# _set_execution_status
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_set_execution_status_completed():
    """No failures/skips → COMPLETED."""
    service = _make_service()
    metadata = _make_metadata(n=2)
    metadata[Metrics.External.PROCESSED_DOCS] = 2

    result = service._set_execution_status(metadata=metadata)

    assert result[Metrics.External.NODE_STATUS] == ExecutionStatus.COMPLETED.value


@pytest.mark.unit
def test_set_execution_status_completed_with_errors():
    """Failed docs → COMPLETED_WITH_ERRORS."""
    service = _make_service()
    metadata = _make_metadata(n=2)
    metadata[Metrics.External.FAILED_DOCS_COUNT] = 1

    result = service._set_execution_status(metadata=metadata)

    assert result[Metrics.External.NODE_STATUS] == ExecutionStatus.COMPLETED_WITH_ERRORS.value


@pytest.mark.unit
def test_set_execution_status_completed_with_warnings():
    """Skipped docs (no failures) → COMPLETED_WITH_WARNINGS."""
    service = _make_service()
    metadata = _make_metadata(n=2)
    metadata[Metrics.External.SKIPPED_DOCS_COUNT] = 1

    result = service._set_execution_status(metadata=metadata)

    assert result[Metrics.External.NODE_STATUS] == ExecutionStatus.COMPLETED_WITH_WARNINGS.value


@pytest.mark.unit
def test_set_execution_status_errors_take_priority_over_warnings():
    """Both failures and skips → COMPLETED_WITH_ERRORS (errors win)."""
    service = _make_service()
    metadata = _make_metadata(n=3)
    metadata[Metrics.External.FAILED_DOCS_COUNT] = 1
    metadata[Metrics.External.SKIPPED_DOCS_COUNT] = 1

    result = service._set_execution_status(metadata=metadata)

    assert result[Metrics.External.NODE_STATUS] == ExecutionStatus.COMPLETED_WITH_ERRORS.value


# ---------------------------------------------------------------------------
# _finalize_table
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_finalize_table_adds_entities_column():
    """When docs are processed, entities column is added to the table."""
    service = _make_service()
    table = _make_table(n=2)
    metadata = _make_metadata(n=2)
    metadata[Metrics.External.PROCESSED_DOCS] = 2
    entities_list = [{"title": "Doc A"}, {"title": "Doc B"}]

    result = service._finalize_table(table=table, entities_list=entities_list, metadata=metadata)

    assert OperatorConstants.Misc.ENTITIES in result.column_names
    parsed = [json.loads(v) for v in result[OperatorConstants.Misc.ENTITIES].to_pylist()]
    assert parsed[0] == {"title": "Doc A"}
    assert parsed[1] == {"title": "Doc B"}


@pytest.mark.unit
def test_finalize_table_empty_entity_becomes_empty_json():
    """Rows with no entities get '{}' as their entity JSON."""
    service = _make_service()
    table = _make_table(n=2)
    metadata = _make_metadata(n=2)
    metadata[Metrics.External.PROCESSED_DOCS] = 1
    entities_list = [{"title": "Doc A"}, {}]  # second row empty

    result = service._finalize_table(table=table, entities_list=entities_list, metadata=metadata)

    raw = result[OperatorConstants.Misc.ENTITIES].to_pylist()
    assert json.loads(raw[1]) == {}


@pytest.mark.unit
def test_finalize_table_no_success_skips_entities_column():
    """When processed_docs == 0, no entities column is added."""
    service = _make_service()
    table = _make_table(n=2)
    metadata = _make_metadata(n=2)
    # processed_docs stays 0
    entities_list: list[dict] = [{}, {}]

    result = service._finalize_table(table=table, entities_list=entities_list, metadata=metadata)

    assert OperatorConstants.Misc.ENTITIES not in result.column_names


@pytest.mark.unit
def test_finalize_table_adds_doc_id_hash_when_missing():
    """When doc_id_hash column is absent, it is generated and added."""
    service = _make_service()
    table = _make_table(n=2)
    metadata = _make_metadata(n=2)
    metadata[Metrics.External.PROCESSED_DOCS] = 2
    entities_list = [{"k": "v"}, {"k": "v2"}]

    result = service._finalize_table(table=table, entities_list=entities_list, metadata=metadata)

    assert service.doc_id_hash_column in result.column_names
    hashes = result[service.doc_id_hash_column].to_pylist()
    assert all(h is not None for h in hashes)


@pytest.mark.unit
def test_finalize_table_expand_entities():
    """With expand_extracted_data=True, entity keys become individual columns."""
    config = {
        "custom_schema": {"amount": "number"},
        OperatorConstants.Config.EXPAND_EXTRACTED_DATA: True,
    }
    service = _make_service(config=config)
    table = _make_table(n=2)
    metadata = _make_metadata(n=2)
    metadata[Metrics.External.PROCESSED_DOCS] = 2
    entities_list = [{"amount": "100", "currency": "USD"}, {"amount": "200", "currency": "EUR"}]

    result = service._finalize_table(table=table, entities_list=entities_list, metadata=metadata)

    assert "entity_amount" in result.column_names
    assert "entity_currency" in result.column_names


# ---------------------------------------------------------------------------
# expand_entities_columns
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_expand_entities_columns_happy_path():
    """Each unique key in entities_list gets its own entity_ column."""
    service = _make_service()
    table = _make_table(n=2)
    entities_list = [{"name": "Alice", "age": "30"}, {"name": "Bob", "age": "25"}]

    result = service.expand_entities_columns(table=table, entities_list=entities_list)

    assert "entity_name" in result.column_names
    assert "entity_age" in result.column_names
    names = result["entity_name"].to_pylist()
    assert names == ["Alice", "Bob"]


@pytest.mark.unit
def test_expand_entities_columns_empty_list():
    """When entities_list has no keys, the table is returned unchanged."""
    service = _make_service()
    table = _make_table(n=2)
    entities_list: list[dict] = [{}, {}]

    result = service.expand_entities_columns(table=table, entities_list=entities_list)

    assert result.column_names == table.column_names


@pytest.mark.unit
def test_expand_entities_columns_missing_key_becomes_none():
    """When a key is absent in some rows, those positions become None."""
    service = _make_service()
    table = _make_table(n=2)
    entities_list = [{"title": "Doc A"}, {}]  # second row has no 'title'

    result = service.expand_entities_columns(table=table, entities_list=entities_list)

    assert "entity_title" in result.column_names
    values = result["entity_title"].to_pylist()
    assert values[0] == "Doc A"
    assert values[1] is None


@pytest.mark.unit
def test_expand_entities_columns_non_dict_entity_skipped():
    """Non-dict entries in entities_list don't contribute keys."""
    service = _make_service()
    table = _make_table(n=2)
    entities_list: list[Any] = [{"title": "Doc A"}, None]

    result = service.expand_entities_columns(table=table, entities_list=entities_list)

    assert "entity_title" in result.column_names
    values = result["entity_title"].to_pylist()
    assert values[1] is None


# ---------------------------------------------------------------------------
# validate_loaded_schemas
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_validate_loaded_schemas_logs_warning_for_missing(caplog):
    """Missing schemas emit a warning."""
    import logging

    service = _make_service()
    with caplog.at_level(logging.WARNING):
        service.validate_loaded_schemas(
            document_types=["invoice", "receipt"],
            schema_templates={"invoice": {"field": "string"}},
        )

    assert any("receipt" in r.message for r in caplog.records if r.levelno == logging.WARNING)


@pytest.mark.unit
def test_validate_loaded_schemas_logs_success(caplog):
    """When all schemas are loaded, an info message is logged."""
    import logging

    service = _make_service()
    with caplog.at_level(logging.INFO):
        service.validate_loaded_schemas(
            document_types=["invoice"],
            schema_templates={"invoice": {"field": "string"}},
        )

    assert any("invoice" in r.message for r in caplog.records if r.levelno == logging.INFO)


# ---------------------------------------------------------------------------
# _load_schema_templates
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_load_schema_templates_delegates_to_document_class_utils():
    """_load_schema_templates populates schema_templates via DocumentClassUtils."""
    service = _make_service()
    templates: dict[str, dict] = {}
    with patch(
        "docpipe.utils.document_class_utils.DocumentClassUtils.get_schema_templates",
        return_value={"invoice": {"amount": "number"}},
    ) as mock_get:
        service._load_schema_templates(document_types=["invoice"], schema_templates=templates)

    mock_get.assert_called_once_with(["invoice"])
    assert "invoice" in templates


# ---------------------------------------------------------------------------
# _submit_extraction_task
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_submit_extraction_task_uses_custom_schema_when_no_templates():
    """Without schema_templates, custom_schema is forwarded to the adapter."""
    from concurrent.futures import ThreadPoolExecutor

    adapter = _make_adapter()
    config = {"custom_schema": {"title": "string"}}
    service = _make_service(adapter=adapter, config=config)

    task = {
        "idx": 0,
        "doc_id": "d1",
        "doc_name": "d1.txt",
        "content": "hello world",
        "document_type": None,
    }

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = service._submit_extraction_task(executor=executor, task=task, schema_templates={})
        future.result()  # consume future

    call_kwargs = adapter.extract_entities_single.call_args.kwargs
    assert call_kwargs["schema"] == {"title": "string"}


@pytest.mark.unit
def test_submit_extraction_task_uses_template_schema_when_available():
    """When schema_templates has a match, that schema overrides custom_schema."""
    from concurrent.futures import ThreadPoolExecutor

    adapter = _make_adapter()
    config = {"custom_schema": {"default": "string"}}
    service = _make_service(adapter=adapter, config=config)

    task = {
        "idx": 0,
        "doc_id": "d1",
        "doc_name": "d1.txt",
        "content": "hello world",
        "document_type": "invoice",
    }
    schema_templates = {"invoice": {"amount": "number"}}

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = service._submit_extraction_task(executor=executor, task=task, schema_templates=schema_templates)
        future.result()

    call_kwargs = adapter.extract_entities_single.call_args.kwargs
    assert call_kwargs["schema"] == {"amount": "number"}


# ---------------------------------------------------------------------------
# _update_extraction_progress — no job context
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_update_extraction_progress_skipped_without_job_context():
    """When job_run_id or node_id is absent, the method returns without any DB call."""
    service = _make_service()  # job_run_id=None, node_id=None

    # Should complete without error and without attempting a DB call
    service._update_extraction_progress(completed=1, total=2, progress_percentage=50.0, failed_count=0)


@pytest.mark.unit
def test_update_extraction_progress_suppresses_exceptions():
    """If the progress update itself raises, the exception is swallowed (warning logged)."""
    service = _make_service(job_run_id="jr-1", node_id="n-1")

    with patch(
        "docpipe.core.job_management.adapters.config.job_management_factory.get_default_factory",
        side_effect=RuntimeError("DB unavailable"),
    ):
        # Must not propagate
        service._update_extraction_progress(completed=1, total=2, progress_percentage=50.0, failed_count=0)


@pytest.mark.unit
def test_update_extraction_progress_completed_when_remaining_document_failed():
    """1 completed + 1 failed of 2 finishes the stage at 100%."""
    stage = _report_entity_stage(completed=1, failed=1, total=2)

    assert stage[OperatorConstants.Extraction.STAGE_STATUS] == "completed"
    assert stage[OperatorConstants.Extraction.STAGE_PROGRESS_PERCENTAGE] == 100


@pytest.mark.unit
def test_update_extraction_progress_completed_when_all_documents_failed():
    """0 completed + 2 failed of 2 still finishes the stage."""
    stage = _report_entity_stage(completed=0, failed=2, total=2)

    assert stage[OperatorConstants.Extraction.STAGE_STATUS] == "completed"


@pytest.mark.unit
def test_update_extraction_progress_running_while_documents_remain():
    """1 completed + 1 failed of 3 leaves one document pending, so the stage is running."""
    stage = _report_entity_stage(completed=1, failed=1, total=3)

    assert stage[OperatorConstants.Extraction.STAGE_STATUS] == "running"


# ---------------------------------------------------------------------------
# transform — end-to-end
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_transform_happy_path():
    """transform() returns a single table with entities column and metadata."""
    adapter = _make_adapter(success=True, entities={"title": "My Doc"})
    service = _make_service(adapter=adapter, config={"custom_schema": {"title": "string"}})

    table = _make_table(n=2)
    metadata = _make_metadata(n=2)

    result_tables, result_meta = service.transform(table=table, metadata=metadata)

    assert len(result_tables) == 1
    out = result_tables[0]
    assert OperatorConstants.Misc.ENTITIES in out.column_names
    assert result_meta[Metrics.External.PROCESSED_DOCS] == 2
    assert result_meta[Metrics.External.NODE_STATUS] == ExecutionStatus.COMPLETED.value


@pytest.mark.unit
def test_transform_all_failures():
    """When all extractions fail, entities column is absent and status is errors."""
    adapter = _make_adapter(success=False)
    service = _make_service(adapter=adapter, config={"custom_schema": {"title": "string"}})

    table = _make_table(n=2)
    metadata = _make_metadata(n=2)

    result_tables, result_meta = service.transform(table=table, metadata=metadata)

    assert len(result_tables) == 1
    out = result_tables[0]
    assert OperatorConstants.Misc.ENTITIES not in out.column_names
    assert result_meta[Metrics.External.FAILED_DOCS_COUNT] == 2
    assert result_meta[Metrics.External.NODE_STATUS] == ExecutionStatus.COMPLETED_WITH_ERRORS.value


@pytest.mark.unit
def test_transform_skipped_docs_produce_warnings_status():
    """All-empty-content table gives COMPLETED_WITH_WARNINGS."""
    adapter = _make_adapter()
    service = _make_service(adapter=adapter, config={"custom_schema": {"title": "string"}})

    table = pa.table(
        {
            "id": ["d1", "d2"],
            "name": ["a.txt", "b.txt"],
            "content": ["", ""],  # both empty → skipped
        }
    )
    metadata = _make_metadata(n=2)

    _result_tables, result_meta = service.transform(table=table, metadata=metadata)

    assert result_meta[Metrics.External.SKIPPED_DOCS_COUNT] == 2
    assert result_meta[Metrics.External.NODE_STATUS] == ExecutionStatus.COMPLETED_WITH_WARNINGS.value


@pytest.mark.unit
def test_transform_with_document_type_column():
    """transform() works end-to-end when table has a document_type column."""
    adapter = _make_adapter(success=True)
    service = _make_service(adapter=adapter, config={})

    table = _make_table(n=2, with_document_type=True)
    metadata = _make_metadata(n=2)

    with patch(
        "docpipe.utils.document_class_utils.DocumentClassUtils.get_schema_templates",
        return_value={"type_0": {"field": "string"}, "type_1": {"field": "string"}},
    ):
        result_tables, result_meta = service.transform(table=table, metadata=metadata)

    assert len(result_tables) == 1
    assert result_meta[Metrics.External.PROCESSED_DOCS] == 2


@pytest.mark.unit
def test_transform_mixed_success_and_failure():
    """One success + one failure → COMPLETED_WITH_ERRORS, one entity row filled."""
    call_count = {"n": 0}

    def side_effect(*, doc_id, doc_name, content, schema):
        call_count["n"] += 1
        if call_count["n"] == 1:
            return {OperatorConstants.Extraction.SUCCESS: True, OperatorConstants.Misc.ENTITIES: {"k": "v"}}
        return {OperatorConstants.Extraction.SUCCESS: False, "error": "oops"}

    adapter = MagicMock()
    adapter.ADAPTER_DISPLAY_NAME = "MockAdapter"
    adapter.extract_entities_single = MagicMock(side_effect=side_effect)

    service = _make_service(adapter=adapter, config={"custom_schema": {"k": "string"}})

    table = _make_table(n=2)
    metadata = _make_metadata(n=2)

    _result_tables, result_meta = service.transform(table=table, metadata=metadata)

    assert result_meta[Metrics.External.PROCESSED_DOCS] == 1
    assert result_meta[Metrics.External.FAILED_DOCS_COUNT] == 1
    assert result_meta[Metrics.External.NODE_STATUS] == ExecutionStatus.COMPLETED_WITH_ERRORS.value


# ---------------------------------------------------------------------------
# transform — progress reporting with job tracking context
# ---------------------------------------------------------------------------

_FACTORY_PATH = "docpipe.core.job_management.adapters.config.job_management_factory.get_default_factory"
_STAGE_PROGRESS = OperatorConstants.Metadata.EXTRACTION_STAGE_PROGRESS
_ENTITY_STAGE = OperatorConstants.Extraction.STAGE_ENTITY_EXTRACTION
_TEXT_STAGE = OperatorConstants.Extraction.STAGE_TEXT_EXTRACTION
_TEXT_STAGE_PROGRESS = {
    OperatorConstants.Extraction.STAGE_STATUS: OperatorConstants.Extraction.STAGE_STATUS_COMPLETED,
    OperatorConstants.Extraction.STAGE_DOCUMENTS_TOTAL: 2,
}


def _job_tracking(*, existing_node: Any = None, read_error: Exception | None = None) -> tuple[Any, Any, Any]:
    """Return an autospecced job management factory with its stats service and stats store."""
    from docpipe.core.job_management.adapters.config.job_management_factory import JobManagementFactory
    from docpipe.core.job_management.domain.ports.job_stats_service import JobStatsService
    from docpipe.core.job_management.domain.ports.job_stats_store import JobStatsStore

    factory = create_autospec(JobManagementFactory, instance=True)
    job_tracker = create_autospec(JobStatsService, instance=True)
    store = create_autospec(JobStatsStore, instance=True)
    factory.create_job_stats_service.return_value = job_tracker
    factory.create_job_stats_store.return_value = store
    if read_error is not None:
        store.get_node_stats_by_batch_and_node.side_effect = read_error
    else:
        store.get_node_stats_by_batch_and_node.return_value = existing_node
    return factory, job_tracker, store


def _reported_node_stats(job_tracker: Any) -> list[dict[str, Any]]:
    """Return the node_stats payload of every update_node_stats call, in call order."""
    for call in job_tracker.update_node_stats.call_args_list:
        assert call.kwargs["job_run_id"] == "jr-1"
        assert call.kwargs["node_id"] == "n-1"
        assert call.kwargs["batch_id"] == "b-1"
    return [call.kwargs["node_stats"] for call in job_tracker.update_node_stats.call_args_list]


def _stage_progress(node_stats: dict[str, Any]) -> dict[str, Any]:
    """Return the extraction_stage_progress dict of one reported node_stats payload."""
    return node_stats[OperatorConstants.Metadata.NODE_METADATA][OperatorConstants.Metadata.NODE_METADATA][
        _STAGE_PROGRESS
    ]


def _entity_stage(*, status: str, completed: int, failed: int, percentage: float) -> dict[str, Any]:
    """Return the expected entity extraction stage entry for two documents."""
    return {
        OperatorConstants.Extraction.STAGE_STATUS: status,
        OperatorConstants.Extraction.STAGE_DOCUMENTS_TOTAL: 2,
        OperatorConstants.Extraction.STAGE_DOCUMENTS_COMPLETED: completed,
        OperatorConstants.Extraction.STAGE_DOCUMENTS_FAILED: failed,
        OperatorConstants.Extraction.STAGE_PROGRESS_PERCENTAGE: percentage,
    }


@pytest.mark.unit
def test_transform_reports_running_then_completed_entity_stage():
    """With job context the entity stage is reported as running after the first and completed after the last doc."""
    factory, job_tracker, _ = _job_tracking()
    service = _make_service(max_workers=1, job_run_id="jr-1", node_id="n-1", node_name="extractor", batch_id="b-1")

    with patch(_FACTORY_PATH, return_value=factory):
        service.transform(table=_make_table(n=2), metadata=_make_metadata(n=2))

    reports = _reported_node_stats(job_tracker)
    assert [_stage_progress(r) for r in reports] == [
        {
            _ENTITY_STAGE: _entity_stage(
                status=OperatorConstants.Extraction.STAGE_STATUS_RUNNING, completed=1, failed=0, percentage=50.0
            )
        },
        {
            _ENTITY_STAGE: _entity_stage(
                status=OperatorConstants.Extraction.STAGE_STATUS_COMPLETED, completed=2, failed=0, percentage=100.0
            )
        },
    ]
    node_metadata = reports[-1][OperatorConstants.Metadata.NODE_METADATA]
    assert node_metadata["id"] == "n-1"
    assert node_metadata["operator"] == "extractor"


@pytest.mark.unit
def test_transform_counts_adapter_exceptions_as_failed_documents():
    """Documents whose extraction raises are recorded as failed and reported as failed in the entity stage."""
    factory, job_tracker, _ = _job_tracking()
    adapter = _make_adapter()
    adapter.extract_entities_single.side_effect = RuntimeError("model crashed")
    service = _make_service(adapter=adapter, max_workers=1, job_run_id="jr-1", node_id="n-1", batch_id="b-1")

    with patch(_FACTORY_PATH, return_value=factory):
        [table], metadata = service.transform(table=_make_table(n=2), metadata=_make_metadata(n=2))

    assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 2
    assert [doc["reason"] for doc in metadata[Metrics.External.FAILED_DOCS]] == ["model crashed", "model crashed"]
    assert metadata[Metrics.External.NODE_STATUS] == ExecutionStatus.COMPLETED_WITH_ERRORS.value
    assert OperatorConstants.Misc.ENTITIES not in table.column_names
    final_stage = _stage_progress(_reported_node_stats(job_tracker)[-1])[_ENTITY_STAGE]
    assert final_stage[OperatorConstants.Extraction.STAGE_DOCUMENTS_COMPLETED] == 0
    assert final_stage[OperatorConstants.Extraction.STAGE_DOCUMENTS_FAILED] == 2
    assert final_stage[OperatorConstants.Extraction.STAGE_PROGRESS_PERCENTAGE] == 100.0


@pytest.mark.unit
def test_transform_final_entity_stage_is_completed_when_documents_failed():
    """Once every document was processed the final entity stage is completed, even if some documents failed."""
    factory, job_tracker, _ = _job_tracking()
    adapter = _make_adapter()
    adapter.extract_entities_single.side_effect = [
        {OperatorConstants.Extraction.SUCCESS: True, OperatorConstants.Misc.ENTITIES: {"title": "ok"}},
        {OperatorConstants.Extraction.SUCCESS: False, OperatorConstants.Misc.ENTITIES: {}, "error": "bad doc"},
    ]
    service = _make_service(adapter=adapter, max_workers=1, job_run_id="jr-1", node_id="n-1", batch_id="b-1")

    with patch(_FACTORY_PATH, return_value=factory):
        service.transform(table=_make_table(n=2), metadata=_make_metadata(n=2))

    final_stage = _stage_progress(_reported_node_stats(job_tracker)[-1])[_ENTITY_STAGE]
    assert final_stage == _entity_stage(
        status=OperatorConstants.Extraction.STAGE_STATUS_COMPLETED, completed=1, failed=1, percentage=100.0
    )


@pytest.mark.unit
def test_transform_keeps_existing_text_extraction_stage():
    """An existing text extraction stage of the node is kept next to the reported entity stage."""
    existing_node = SimpleNamespace(
        node_metadata={OperatorConstants.Metadata.NODE_METADATA: {_STAGE_PROGRESS: {_TEXT_STAGE: _TEXT_STAGE_PROGRESS}}}
    )
    factory, job_tracker, store = _job_tracking(existing_node=existing_node)
    service = _make_service(max_workers=1, job_run_id="jr-1", node_id="n-1", batch_id="b-1")

    with patch(_FACTORY_PATH, return_value=factory):
        service.transform(table=_make_table(n=2), metadata=_make_metadata(n=2))

    store.get_node_stats_by_batch_and_node.assert_called_with(job_run_id="jr-1", node_id="n-1", batch_id="b-1")
    final = _reported_node_stats(job_tracker)[-1]
    assert _stage_progress(final) == {
        _TEXT_STAGE: _TEXT_STAGE_PROGRESS,
        _ENTITY_STAGE: _entity_stage(
            status=OperatorConstants.Extraction.STAGE_STATUS_COMPLETED, completed=2, failed=0, percentage=100.0
        ),
    }
    assert final[OperatorConstants.Metadata.NODE_METADATA]["operator"] == "ExtractOperator"


@pytest.mark.unit
@pytest.mark.parametrize(
    "existing_node",
    [
        None,
        SimpleNamespace(node_metadata=None),
        SimpleNamespace(node_metadata=[_TEXT_STAGE_PROGRESS]),
        SimpleNamespace(node_metadata={OperatorConstants.Metadata.NODE_METADATA: [_TEXT_STAGE_PROGRESS]}),
        SimpleNamespace(node_metadata={OperatorConstants.Metadata.NODE_METADATA: {_STAGE_PROGRESS: {}}}),
        SimpleNamespace(node_metadata={OperatorConstants.Metadata.NODE_METADATA: {_STAGE_PROGRESS: ["stale"]}}),
    ],
    ids=[
        "no_node",
        "no_node_metadata",
        "node_metadata_not_dict",
        "inner_metadata_not_dict",
        "empty_stage_progress",
        "stage_progress_not_dict",
    ],
)
def test_transform_reports_only_entity_stage_without_usable_existing_progress(existing_node):
    """Without a usable existing stage progress the report contains only the entity extraction stage."""
    factory, job_tracker, _ = _job_tracking(existing_node=existing_node)
    service = _make_service(max_workers=1, job_run_id="jr-1", node_id="n-1", batch_id="b-1")

    with patch(_FACTORY_PATH, return_value=factory):
        service.transform(table=_make_table(n=2), metadata=_make_metadata(n=2))

    assert list(_stage_progress(_reported_node_stats(job_tracker)[-1])) == [_ENTITY_STAGE]


@pytest.mark.unit
def test_transform_reports_progress_when_existing_node_stats_cannot_be_read():
    """A failing read of the existing node stats does not stop the entity stage from being reported."""
    factory, job_tracker, _ = _job_tracking(read_error=RuntimeError("store offline"))
    service = _make_service(max_workers=1, job_run_id="jr-1", node_id="n-1", batch_id="b-1")

    with patch(_FACTORY_PATH, return_value=factory):
        _, metadata = service.transform(table=_make_table(n=2), metadata=_make_metadata(n=2))

    assert metadata[Metrics.External.PROCESSED_DOCS] == 2
    assert _stage_progress(_reported_node_stats(job_tracker)[-1]) == {
        _ENTITY_STAGE: _entity_stage(
            status=OperatorConstants.Extraction.STAGE_STATUS_COMPLETED, completed=2, failed=0, percentage=100.0
        )
    }


# ---------------------------------------------------------------------------
# transform — schema selection and doc_id_hash column
# ---------------------------------------------------------------------------

_SCHEMA_UTILS_PATH = (
    "docpipe.core.operators.extract.services.entity_extraction_service.DocumentClassUtils.get_schema_templates"
)


def _schemas_by_doc_id(adapter: MagicMock) -> dict[str, Any]:
    """Map each doc_id the adapter was called for to the schema it received."""
    return {call.kwargs["doc_id"]: call.kwargs["schema"] for call in adapter.extract_entities_single.call_args_list}


@pytest.mark.unit
def test_transform_falls_back_to_custom_schema_for_document_type_without_template():
    """A document whose type has no loaded template is extracted with the custom_schema."""
    adapter = _make_adapter()
    service = _make_service(adapter=adapter, config={"custom_schema": {"title": "string"}})

    with patch(_SCHEMA_UTILS_PATH, return_value={"type_0": {"amount": "number"}}):
        service.transform(table=_make_table(n=2, with_document_type=True), metadata=_make_metadata(n=2))

    assert _schemas_by_doc_id(adapter) == {"doc_0": {"amount": "number"}, "doc_1": {"title": "string"}}


@pytest.mark.unit
def test_transform_uses_custom_schema_when_no_template_loads():
    """When no template loads for any document type, every document is extracted with the custom_schema."""
    adapter = _make_adapter()
    service = _make_service(adapter=adapter, config={"custom_schema": {"title": "string"}})

    with patch(_SCHEMA_UTILS_PATH, return_value={}):
        _, metadata = service.transform(table=_make_table(n=2, with_document_type=True), metadata=_make_metadata(n=2))

    assert _schemas_by_doc_id(adapter) == {"doc_0": {"title": "string"}, "doc_1": {"title": "string"}}
    assert metadata[Metrics.External.PROCESSED_DOCS] == 2


@pytest.mark.unit
def test_transform_keeps_existing_doc_id_hash_column():
    """An existing doc_id_hash column is kept as is instead of being regenerated."""
    table = _make_table(n=2).append_column(OperatorConstants.Columns.DOC_ID_HASH_DEFAULT, pa.array(["h0", "h1"]))
    service = _make_service()

    [out], _ = service.transform(table=table, metadata=_make_metadata(n=2))

    assert out.column(OperatorConstants.Columns.DOC_ID_HASH_DEFAULT).to_pylist() == ["h0", "h1"]
    assert out.column_names.count(OperatorConstants.Columns.DOC_ID_HASH_DEFAULT) == 1
    assert OperatorConstants.Misc.ENTITIES in out.column_names
