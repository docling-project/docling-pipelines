# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for DocumentClassifierOperator validation, row handling and progress reporting.

Every test runs the operator through its public API (``validate()`` / ``transform()``)
with a scripted :class:`ClassificationPort` fake, so no LLM, Docling or network call
is made.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, create_autospec, patch

import pyarrow as pa
import pytest

from docpipe.core.constants import DocpipeConstants, Metrics
from docpipe.core.job_management.adapters.config.job_management_factory import JobManagementFactory
from docpipe.core.job_management.domain.ports.job_stats_service import JobStatsService
from docpipe.core.operators.quality.classification.document_classifier import DocumentClassifierOperator
from docpipe.core.operators.quality.classification.domain.models import ClassificationResponse
from docpipe.core.operators.quality.classification.ports.outbound.classification_port import ClassificationPort
from docpipe.core.ports.document_class_provider import DocumentClassProvider

_GET_DEFAULT_FACTORY = "docpipe.core.job_management.adapters.config.job_management_factory.get_default_factory"

_BASE_CONFIG: dict[str, Any] = {"provider": "litellm", "document_types": ["invoice", "receipt"]}


class _ScriptedAdapter(ClassificationPort):
    """ClassificationPort fake that answers per document name and records every call."""

    ADAPTER_NAME = "_scripted"
    ADAPTER_DISPLAY_NAME = "Scripted"

    def __init__(self, respond: Callable[[str], ClassificationResponse]) -> None:
        self._respond = respond
        self.calls: list[dict[str, Any]] = []

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> "_ScriptedAdapter":
        """Not used: the adapter is injected directly."""
        raise NotImplementedError

    def classify_document(  # type: ignore[override]
        self, *, doc_name, binary_content, existing_text, document_types
    ) -> ClassificationResponse:
        """Record the call and return the scripted response for *doc_name*."""
        self.calls.append({"doc_name": doc_name, "binary_content": binary_content, "existing_text": existing_text})
        return self._respond(doc_name)


def _response(**overrides: Any) -> ClassificationResponse:
    """Return a successful invoice classification with *overrides* applied."""
    values: dict[str, Any] = {"document_type": "invoice", "confidence": 9, "reasoning": "line items", "success": True}
    values.update(overrides)
    return ClassificationResponse(**values)


def _operator(
    adapter: ClassificationPort, *, document_class_provider: DocumentClassProvider | None = None, **config: Any
) -> DocumentClassifierOperator:
    """Build the operator around *adapter* with ``_BASE_CONFIG`` plus *config*."""
    return DocumentClassifierOperator(
        {**_BASE_CONFIG, **config},
        classification_adapter=adapter,
        document_class_provider=document_class_provider,
    )


def _always(response: ClassificationResponse) -> _ScriptedAdapter:
    """Return an adapter that answers every document with *response*."""
    return _ScriptedAdapter(lambda _name: response)


def _validate(operator: DocumentClassifierOperator) -> list[str]:
    """Run ``validate()`` and return the collected errors."""
    errors: list[str] = []
    operator.validate(errors, [], ["content", "id", "name"])
    return errors


def _reasons(metadata: dict[str, Any], key: str) -> dict[str, str]:
    """Map document name to recorded reason for the failed or skipped docs list *key*."""
    return {entry["name"]: entry["reason"] for entry in metadata[key]}


# ---------------------------------------------------------------------------
# validate()
# ---------------------------------------------------------------------------


class TestValidateDocumentTypesAndThreshold:
    """``validate()`` checks of document types and the confidence threshold."""

    def test_empty_document_types_from_provider_reported(self) -> None:
        """A provider that resolves to no document types yields 'document_types cannot be empty'."""
        provider = create_autospec(DocumentClassProvider, instance=True)
        provider.get_document_types.return_value = {}
        config = {key: value for key, value in _BASE_CONFIG.items() if key != "document_types"}
        operator = DocumentClassifierOperator(
            config, classification_adapter=_always(_response()), document_class_provider=provider
        )

        assert "document_types cannot be empty" in _validate(operator)

    def test_non_numeric_threshold_reported(self) -> None:
        """A non-numeric confidence threshold yields 'confidence_threshold must be a number'."""
        operator = _operator(_always(_response()), confidence_threshold="high")

        assert "confidence_threshold must be a number" in _validate(operator)

    @pytest.mark.parametrize(
        ("threshold", "in_range"),
        [(0.99, False), (1.0, True), (10.0, True), (10.01, False)],
    )
    def test_threshold_range_boundaries(self, threshold: float, in_range: bool) -> None:
        """Thresholds 1.0 and 10.0 are accepted; values just outside the range are reported."""
        errors = _validate(_operator(_always(_response()), confidence_threshold=threshold))

        assert ("confidence_threshold must be between 1.0 and 10.0" in errors) is not in_range

    def test_explicit_none_threshold_is_not_checked(self) -> None:
        """``confidence_threshold: None`` produces no threshold error."""
        errors = _validate(_operator(_always(_response()), confidence_threshold=None))

        assert [error for error in errors if "confidence_threshold" in error] == []

    @pytest.mark.parametrize(
        ("validating_flow", "expected_errors"),
        [
            pytest.param(True, [], id="flow-validation"),
            pytest.param(
                False,
                [
                    "provider must be one of ['litellm', 'watsonx'], got 'bogus'",
                    "document_types cannot be empty",
                    "confidence_threshold must be between 1.0 and 10.0",
                ],
                id="runtime",
            ),
        ],
    )
    def test_provider_document_type_and_threshold_checks_run_only_at_runtime(
        self, *, validating_flow: bool, expected_errors: list[str]
    ) -> None:
        """An unknown provider, missing document types and an out-of-range threshold are errors only at runtime."""
        provider = create_autospec(DocumentClassProvider, instance=True)
        provider.get_document_types.return_value = {}
        config = {key: value for key, value in _BASE_CONFIG.items() if key != "document_types"}
        operator = DocumentClassifierOperator(
            {**config, "confidence_threshold": 42, DocpipeConstants.VALIDATING_FLOW: validating_flow},
            classification_adapter=_always(_response()),
            document_class_provider=provider,
        )
        operator.provider = "bogus"

        assert _validate(operator) == expected_errors


class TestDocumentTypesSetter:
    """Assigning ``document_types`` replaces the resolved value."""

    def test_assigned_types_are_returned(self) -> None:
        """Assigned document types are returned without consulting the provider."""
        provider = create_autospec(DocumentClassProvider, instance=True)
        operator = _operator(_always(_response()), document_class_provider=provider)

        operator.document_types = {"memo": "An internal memo"}

        assert operator.document_types == {"memo": "An internal memo"}
        provider.get_document_types.assert_not_called()

    def test_assigning_empty_value_falls_back_to_provider(self) -> None:
        """Assigning an empty value clears the types, so the provider is consulted again."""
        provider = create_autospec(DocumentClassProvider, instance=True)
        provider.get_document_types.return_value = {"letter": "A letter"}
        operator = _operator(_always(_response()), document_class_provider=provider)

        operator.document_types = []

        assert operator.document_types == {"letter": "A letter"}


# ---------------------------------------------------------------------------
# transform(): rows with existing text
# ---------------------------------------------------------------------------


class TestTransformWithTextColumn:
    """Rows classified from an existing text column."""

    def test_rows_without_name_column_are_all_classified(self) -> None:
        """Without a ``name`` column no extension check happens and every text row is classified."""
        adapter = _always(_response())
        table = pa.table({"content": ["Total due: 10", "Total due: 20"]})

        out, metadata = _operator(adapter).transform(table)

        assert out[0]["document_type"].to_pylist() == ["invoice", "invoice"]
        assert [call["doc_name"] for call in adapter.calls] == ["document_0", "document_1"]
        assert metadata[Metrics.External.PROCESSED_DOCS] == 2

    @pytest.mark.parametrize("content", ["", "   ", None])
    def test_blank_text_row_is_skipped_without_calling_adapter(self, content: str | None) -> None:
        """Empty or whitespace-only text is skipped with reason 'Empty content' and never sent to the adapter."""
        adapter = _always(_response())
        table = pa.table({"id": ["d1"], "name": ["a.pdf"], "content": pa.array([content], type=pa.string())})

        out, metadata = _operator(adapter, include_reasoning=True).transform(table)

        assert adapter.calls == []
        assert out[0]["document_type"].to_pylist() == [None]
        assert out[0]["document_type_reasoning"].to_pylist() == ["Empty content"]
        assert _reasons(metadata, Metrics.External.SKIPPED_DOCS) == {"a.pdf": "Empty content"}

    def test_blank_text_row_is_skipped_under_its_document_id(self) -> None:
        """The skipped-document entry for an empty text row carries the row's ``id`` value."""
        table = pa.table({"id": ["doc-42"], "name": ["a.pdf"], "content": [""]})

        _, metadata = _operator(_always(_response())).transform(table)

        assert [entry["id"] for entry in metadata[Metrics.External.SKIPPED_DOCS]] == ["doc-42"]

    @pytest.mark.parametrize(
        ("confidence", "expected_type"),
        [(6.9, None), (7.0, "invoice")],
    )
    def test_confidence_threshold_boundary(self, confidence: float, expected_type: str | None) -> None:
        """A confidence equal to the threshold (7.0) keeps the type; one just below yields None."""
        table = pa.table({"id": ["d1"], "name": ["a.pdf"], "content": ["Total due: 10"]})

        out, metadata = _operator(_always(_response(confidence=confidence))).transform(table)

        assert out[0]["document_type"].to_pylist() == [expected_type]
        assert out[0]["document_type_confidence"].to_pylist() == [confidence]
        assert metadata[Metrics.External.PROCESSED_DOCS] == 1

    def test_below_threshold_reasoning_names_predicted_type(self) -> None:
        """A below-threshold result explains the confidence, the threshold and the predicted type."""
        table = pa.table({"id": ["d1"], "name": ["a.pdf"], "content": ["Total due: 10"]})

        out, _ = _operator(_always(_response(confidence=3)), include_reasoning=True).transform(table)

        assert out[0]["document_type_reasoning"].to_pylist() == [
            "Confidence 3 below threshold 7.0 to classify as invoice"
        ]

    def test_confidence_column_omitted_when_disabled(self) -> None:
        """``include_confidence: False`` leaves out the ``<output_column>_confidence`` column."""
        table = pa.table({"id": ["d1"], "name": ["a.pdf"], "content": ["Total due: 10"]})

        out, _ = _operator(_always(_response()), include_confidence=False).transform(table)

        assert "document_type_confidence" not in out[0].column_names
        assert out[0]["document_type"].to_pylist() == ["invoice"]

    def test_unprocessable_adapter_response_fails_only_that_document(self) -> None:
        """A response the operator cannot process fails that document and the rest are still classified."""

        def respond(doc_name: str) -> ClassificationResponse:
            if doc_name == "bad.pdf":
                # Violates the port contract: extracted_content must be a string or None.
                return _response(success=False, error="boom", extracted_content={"text": "x"})
            return _response()

        table = pa.table({"id": ["d1", "d2"], "name": ["bad.pdf", "good.pdf"], "content": ["x", "y"]})

        out, metadata = _operator(_ScriptedAdapter(respond), include_reasoning=True).transform(table)

        assert out[0]["document_type"].to_pylist() == [None, "invoice"]
        assert list(_reasons(metadata, Metrics.External.FAILED_DOCS)) == ["bad.pdf"]
        assert metadata[Metrics.External.PROCESSED_DOCS] == 1


# ---------------------------------------------------------------------------
# transform(): rows fetched as binaries
# ---------------------------------------------------------------------------


class TestTransformWithFetchedBinaries:
    """Rows without a text column, fetched from their ``path``."""

    def test_fetch_outcomes_are_recorded_per_row(self, tmp_path: Path) -> None:
        """A readable file is classified, an unsupported extension is skipped and a missing file is failed."""
        readable = tmp_path / "ok.pdf"
        readable.write_bytes(b"%PDF-fake")
        table = pa.table(
            {
                "id": ["d1", "d2", "d3"],
                "name": ["ok.pdf", "notes.xyz", "missing.pdf"],
                "path": [str(readable), str(tmp_path / "notes.xyz"), str(tmp_path / "missing.pdf")],
            }
        )
        adapter = _always(_response(extracted_content="text", extraction_metadata={}))

        out, metadata = _operator(adapter, include_reasoning=True).transform(table)

        assert [(call["doc_name"], call["binary_content"]) for call in adapter.calls] == [("ok.pdf", b"%PDF-fake")]
        assert out[0]["document_type"].to_pylist() == ["invoice", None, None]
        assert out[0]["document_type_reasoning"].to_pylist()[1:] == [
            "Unsupported file extension",
            "Failed to fetch document content",
        ]
        assert _reasons(metadata, Metrics.External.SKIPPED_DOCS) == {"notes.xyz": "Unsupported file extension: .xyz"}
        assert list(_reasons(metadata, Metrics.External.FAILED_DOCS)) == ["missing.pdf"]
        # Not every row was extracted, so no reuse columns are written for the extract operator.
        assert DocpipeConstants.TEMP_CONTENT_COLUMN not in out[0].column_names

    def test_null_binary_content_is_skipped_as_empty(self) -> None:
        """A row whose ``binary_content`` is null is skipped as empty and never sent to the adapter."""
        adapter = _always(_response())
        table = pa.table({"id": ["d1"], "name": ["a.pdf"], "binary_content": pa.array([None], type=pa.binary())})

        out, metadata = _operator(adapter).transform(table)

        assert adapter.calls == []
        assert out[0]["document_type"].to_pylist() == [None]
        assert _reasons(metadata, Metrics.External.SKIPPED_DOCS) == {"a.pdf": "Empty content"}

    @pytest.mark.parametrize(
        ("extraction_metadata", "expected_pages"),
        [({"page_count": 4}, 4), ({"page_count": 0}, 1), ({"page_count": "4"}, 1), (None, 1)],
    )
    def test_pages_processed_prefers_positive_native_page_count(
        self, extraction_metadata: dict[str, Any] | None, expected_pages: int
    ) -> None:
        """A positive numeric ``page_count`` is used as-is; otherwise the count is estimated from the text."""
        table = pa.table({"id": ["d1"], "name": ["a.pdf"], "binary_content": [b"%PDF"]})
        adapter = _always(_response(extracted_content="short text", extraction_metadata=extraction_metadata))

        out, _ = _operator(adapter).transform(table)

        assert out[0][DocpipeConstants.TEMP_CONTENT_COLUMN].to_pylist() == ["short text"]
        assert out[0][DocpipeConstants.TEMP_PAGES_PROCESSED_COLUMN].to_pylist() == [expected_pages]


# ---------------------------------------------------------------------------
# transform(): progress reporting
# ---------------------------------------------------------------------------


class TestClassificationProgress:
    """Progress updates sent to the job stats service during ``transform()``."""

    @staticmethod
    def _job_tracker() -> tuple[MagicMock, MagicMock]:
        """Return an autospec job management factory wired to an autospec job stats service."""
        factory = create_autospec(JobManagementFactory, instance=True)
        tracker = create_autospec(JobStatsService, instance=True)
        factory.create_job_stats_service.return_value = tracker
        return factory, tracker

    def test_progress_sent_per_classified_document(self) -> None:
        """With job context, each classified document sends cumulative progress for the node."""
        factory, tracker = self._job_tracker()
        operator = _operator(
            _always(_response()), job_run_id="run-1", id="node-1", name="classify", batch_id="batch-7", max_workers=1
        )
        table = pa.table({"id": ["d1", "d2"], "name": ["a.pdf", "b.pdf"], "content": ["x", "y"]})

        with patch(_GET_DEFAULT_FACTORY, return_value=factory):
            operator.transform(table)

        progress = [
            (call.kwargs["job_run_id"], call.kwargs["node_id"], call.kwargs["batch_id"], call.kwargs["node_stats"])
            for call in tracker.update_node_stats.call_args_list
        ]
        assert [entry[:3] for entry in progress] == [("run-1", "node-1", "batch-7")] * 2
        node_metadata = [entry[3]["node_metadata"] for entry in progress]
        assert [item["id"] for item in node_metadata] == ["node-1", "node-1"]
        assert [item["operator"] for item in node_metadata] == ["classify", "classify"]
        assert [item["node_metadata"] for item in node_metadata] == [
            {"classification_running": 2, "classification_completed": 1, "progress_percentage": "50.00%"},
            {"classification_running": 2, "classification_completed": 2, "progress_percentage": "100.00%"},
        ]

    def test_operator_name_defaults_when_node_has_no_name(self) -> None:
        """Without a node name, progress is attributed to 'DocumentClassifierOperator'."""
        factory, tracker = self._job_tracker()
        operator = _operator(_always(_response()), job_run_id="run-1", id="node-1")
        table = pa.table({"id": ["d1"], "name": ["a.pdf"], "content": ["x"]})

        with patch(_GET_DEFAULT_FACTORY, return_value=factory):
            operator.transform(table)

        (call,) = tracker.update_node_stats.call_args_list
        assert call.kwargs["node_stats"]["node_metadata"]["operator"] == "DocumentClassifierOperator"

    def test_progress_failure_does_not_fail_classification(self) -> None:
        """An error from the job stats service is swallowed and the document is still classified."""
        factory, tracker = self._job_tracker()
        tracker.update_node_stats.side_effect = RuntimeError("stats store unavailable")
        operator = _operator(_always(_response()), job_run_id="run-1", id="node-1")
        table = pa.table({"id": ["d1"], "name": ["a.pdf"], "content": ["x"]})

        with patch(_GET_DEFAULT_FACTORY, return_value=factory):
            out, metadata = operator.transform(table)

        assert out[0]["document_type"].to_pylist() == ["invoice"]
        assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 0

    def test_no_progress_without_node_id(self) -> None:
        """Without a node id no job stats service is created."""
        operator = _operator(_always(_response()), job_run_id="run-1")
        table = pa.table({"id": ["d1"], "name": ["a.pdf"], "content": ["x"]})

        with patch(_GET_DEFAULT_FACTORY) as get_default_factory:
            operator.transform(table)

        get_default_factory.assert_not_called()
