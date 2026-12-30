# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for PIIAndHAPAnnotator row handling, failure handling and validation edge cases.

A scripted dual-capability adapter is registered with the real
``PIIAndHAPDetectionFactory`` for each test, so the operator runs end to end
(factory, ``PIIHAPService``, annotator) without any model or network call.
"""

from collections.abc import Iterator
from typing import Any

import pyarrow as pa
import pytest
from pydantic import BaseModel

from docpipe.core.constants.constants import DocpipeConstants, Metrics
from docpipe.core.operators.quality.pii_and_hap.adapters.outbound.factories.pii_and_hap_detection_factory import (
    PIIAndHAPDetectionFactory,
)
from docpipe.core.operators.quality.pii_and_hap.domain.models import DetectionResult, PIIHAPDetectionResponse
from docpipe.core.operators.quality.pii_and_hap.pii_and_hap_annotator import PIIAndHAPAnnotator
from docpipe.core.operators.quality.pii_and_hap.pii_and_hap_helper import GuardRailsPIIAndHAPExtractor
from docpipe.core.operators.quality.pii_and_hap.ports.outbound.pii_and_hap_detection_port import (
    PIIAndHAPDetectionPort,
)

# Detections the scripted adapter returns, keyed by the exact input text.
_SCRIPT: dict[str, list[DetectionResult]] = {}

_EMAIL = "mail me at a@b.io"


class _ScriptedConfig(BaseModel):
    """Config schema of the scripted adapter: no fields."""


class _ScriptedDetectionAdapter(PIIAndHAPDetectionPort):
    """Dual-capability adapter that returns the detections scripted for the input text."""

    ADAPTER_NAME = "scripted"
    ADAPTER_DISPLAY_NAME = "Scripted"
    SUPPORTS_PII = True
    SUPPORTS_HAP = True
    REQUIRES_MODEL_ID = False

    @staticmethod
    def get_config_schema() -> type[BaseModel]:
        """Return the scripted adapter's (empty) config schema."""
        return _ScriptedConfig

    def validate(self) -> dict[str, Any]:
        """Always valid."""
        return {"valid": True, "errors": [], "warnings": []}

    def detect(self, *, payload: dict[str, Any]) -> PIIHAPDetectionResponse:
        """Return the detections scripted for ``payload['input']`` (none by default)."""
        text = payload["input"]
        return PIIHAPDetectionResponse(detections=list(_SCRIPT.get(text, [])), input_text=text)


@pytest.fixture(autouse=True)
def _scripted_provider() -> Iterator[None]:
    """Register the scripted adapter for one test, then restore the registry and clear the script."""
    original = dict(PIIAndHAPDetectionFactory._registry)
    PIIAndHAPDetectionFactory.register(_ScriptedDetectionAdapter)
    yield
    _SCRIPT.clear()
    PIIAndHAPDetectionFactory._registry.clear()
    PIIAndHAPDetectionFactory._registry.update(original)


def _annotator(**config: Any) -> PIIAndHAPAnnotator:
    """Build the annotator on the scripted provider for PII only, with *config* overrides."""
    return PIIAndHAPAnnotator(
        {"provider": "scripted", "expected_redactions": ["pii"], "pii_list": ["EmailAddress"], **config}
    )


def _table(contents: list[str], *, ids: list[str] | None = None) -> pa.Table:
    """Return a table with ``id``, ``name`` and ``content`` columns for *contents*."""
    ids = ids or [f"d{i}" for i in range(len(contents))]
    return pa.table({"id": ids, "name": [f"doc{i}.txt" for i in range(len(contents))], "content": contents})


def _email_detection(**overrides: Any) -> DetectionResult:
    """Return an EmailAddress detection covering 'a@b.io' in ``_EMAIL``, with *overrides* applied."""
    values: dict[str, Any] = {
        "detection": "EmailAddress",
        "detection_type": "pii",
        "score": 0.9,
        "start": 11,
        "end": 17,
        "text": "a@b.io",
    }
    values.update(overrides)
    return DetectionResult(**values)


def _validate(operator: PIIAndHAPAnnotator) -> list[str]:
    """Run ``validate()`` and return the collected errors."""
    errors: list[str] = []
    operator.validate(errors, [], ["content"])
    return errors


# ---------------------------------------------------------------------------
# transform(): detections and configured fields
# ---------------------------------------------------------------------------


def test_unsupported_pii_list_entry_gets_no_output_column():
    """A pii_list entry without a column mapping adds no column, while supported entries are counted."""
    _SCRIPT[_EMAIL] = [_email_detection()]

    out, metadata = _annotator(pii_list=["EmailAddress", "ShoeSize"]).transform(_table([_EMAIL]))

    assert out[0]["pii_email_address"].to_pylist() == [1]
    assert [name for name in out[0].column_names if "shoe" in name.lower()] == []
    assert metadata["ShoeSize"] == 0
    assert metadata[Metrics.External.PROCESSED_DOCS] == 1


def test_unsupported_expected_redaction_is_ignored():
    """An expected redaction other than PII or HAP adds no field; PII is still detected."""
    _SCRIPT[_EMAIL] = [_email_detection()]

    out, metadata = _annotator(expected_redactions=["pii", "spam"]).transform(_table([_EMAIL]))

    assert out[0]["pii_email_address"].to_pylist() == [1]
    assert "hap" not in out[0].column_names
    assert "spam" not in metadata


def test_detection_with_unknown_label_is_ignored():
    """A detection whose label matches no configured PII type is not counted or redacted."""
    _SCRIPT[_EMAIL] = [_email_detection(detection="FavouriteColour")]

    out, metadata = _annotator(redaction=True).transform(_table([_EMAIL]))

    assert out[0]["pii_email_address"].to_pylist() == [0]
    assert out[0]["content"].to_pylist() == [_EMAIL]
    assert metadata["EmailAddress"] == 0
    assert metadata[Metrics.External.PROCESSED_DOCS] == 1


# ---------------------------------------------------------------------------
# transform(): failures
# ---------------------------------------------------------------------------


def test_unapplicable_detection_fails_and_removes_only_that_document():
    """A detection that cannot be redacted (no positions) fails its document; other rows are kept."""
    _SCRIPT["bad a@b.io"] = [_email_detection(start=None, end=None)]

    out, metadata = _annotator(redaction=True).transform(_table(["bad a@b.io", _EMAIL]))

    assert out[0]["content"].to_pylist() == [_EMAIL]
    assert [doc["name"] for doc in metadata[Metrics.External.FAILED_DOCS]] == ["doc0.txt"]
    assert metadata[Metrics.External.NODE_STATUS] == "CompletedWithErrors"


def test_failed_rows_sharing_an_id_are_all_removed():
    """Without partial ingest, failed rows sharing an id are removed and the other documents are kept."""
    _SCRIPT["bad1"] = [_email_detection(start=None, end=None)]
    _SCRIPT["bad2"] = [_email_detection(start=None, end=None)]
    table = _table(["bad1", "bad2", "ok"], ids=["same", "same", "other"])

    out, metadata = _annotator(redaction=True).transform(table)

    assert out[0]["content"].to_pylist() == ["ok"]
    assert out[0]["pii_email_address"].to_pylist() == [0]
    assert [doc["name"] for doc in metadata[Metrics.External.FAILED_DOCS]] == ["doc0.txt", "doc1.txt"]


def test_partial_ingest_removes_only_failed_rows_of_a_shared_id():
    """With partial ingest, only the failed row is removed; a successful row with the same id is kept."""
    _SCRIPT["bad"] = [_email_detection(start=None, end=None)]
    table = _table(["bad", "fine", "ok"], ids=["same", "same", "other"])

    out, _ = _annotator(redaction=True, partial_ingest=True).transform(table)

    assert out[0]["content"].to_pylist() == ["fine", "ok"]
    assert out[0]["pii_email_address"].to_pylist() == [0, 0]


@pytest.mark.xfail(
    strict=True, reason="#802: non-partial ingest crashes (ArrowInvalid) when a failed id also has successful rows"
)
def test_non_partial_ingest_drops_every_row_of_a_failed_id():
    """Without partial ingest, a failed row removes all rows sharing its id and the output stays consistent."""
    _SCRIPT["bad"] = [_email_detection(start=None, end=None)]
    table = _table(["bad", "fine", "ok"], ids=["same", "same", "other"])

    out, _ = _annotator(redaction=True).transform(table)

    assert out[0]["content"].to_pylist() == ["ok"]
    assert out[0]["pii_email_address"].to_pylist() == [0]


def test_uninitialised_service_fails_every_document():
    """When the provider selection was invalid during flow validation, transform() fails every document."""
    operator = _annotator(pii_provider="nonexistent", **{DocpipeConstants.VALIDATING_FLOW: True})

    out, metadata = operator.transform(_table([_EMAIL, "second"]))

    assert out[0].num_rows == 0
    reasons = [doc["reason"] for doc in metadata[Metrics.External.FAILED_DOCS]]
    assert len(reasons) == 2
    assert all("PII/HAP service is not initialized" in reason for reason in reasons)
    assert all("Unknown PII/HAP detection provider: 'nonexistent'" in reason for reason in reasons)


# ---------------------------------------------------------------------------
# validate()
# ---------------------------------------------------------------------------


def test_validate_reports_unsupported_expected_redactions():
    """expected_redactions outside PII/HAP yields the 'Invalid list of redaction types' error."""
    errors = _validate(_annotator(expected_redactions=["pii", "spam"]))

    assert any(error.startswith("Invalid list of redaction types.") for error in errors)


def test_validate_reports_unsupported_pii_list_entries():
    """A pii_list entry outside the supported PII types yields the 'Invalid list of fields' error."""
    errors = _validate(_annotator(pii_list=["EmailAddress", "ShoeSize"]))

    assert any(error.startswith("Invalid list of fields for redaction.") for error in errors)


def test_validate_accepts_supported_redactions_and_pii_list():
    """Supported expected_redactions and pii_list values produce no redaction/field-list error."""
    errors = _validate(_annotator())

    assert [error for error in errors if error.startswith("Invalid list of")] == []


# ---------------------------------------------------------------------------
# GuardRailsPIIAndHAPExtractor.redact_batch()
# ---------------------------------------------------------------------------


def test_redact_batch_accepts_arrow_scalar_content():
    """A pyarrow string scalar is redacted like the equivalent Python string."""
    extractor = GuardRailsPIIAndHAPExtractor({})

    redacted = extractor.redact_batch(pa.scalar(_EMAIL), [{"start": 11, "end": 17, "text": "a@b.io"}], ["EmailAddress"])

    assert redacted == "mail me at ******"


def test_redact_batch_returns_content_unchanged_when_text_not_found():
    """A position-less detection whose text does not occur in the content changes nothing."""
    extractor = GuardRailsPIIAndHAPExtractor({})

    assert extractor.redact_batch(_EMAIL, [{"text": "x@y.io"}], ["EmailAddress"]) == _EMAIL
