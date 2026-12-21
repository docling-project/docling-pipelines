# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Task 1.4: raw-header defaults."""

from datetime import UTC, datetime, timedelta, timezone, tzinfo
from typing import Any

import pytest

from slack_kafka_contracts import RAW_HEADER_NAMES, build_raw_headers, format_received_at

RECEIVED_AT = datetime(2026, 1, 2, 3, 4, 5, 678901, tzinfo=UTC)


def test_headers_have_the_five_contract_names() -> None:
    headers = build_raw_headers(envelope={"envelope_id": "e1", "team_id": "T1"}, received_at=RECEIVED_AT)
    assert tuple(headers) == RAW_HEADER_NAMES
    assert all(isinstance(value, str) for value in headers.values())


def test_first_delivery_defaults() -> None:
    headers = build_raw_headers(envelope={"envelope_id": "e1", "team_id": "T1"}, received_at=RECEIVED_AT)
    assert headers == {
        "envelope_id": "e1",
        "team_id": "T1",
        "received_at": "2026-01-02T03:04:05.678901Z",
        "retry_num": "0",
        "retry_reason": "",
    }


def test_redelivery_carries_retry_attempt_and_reason() -> None:
    envelope = {"envelope_id": "e1", "team_id": "T1", "retry_attempt": 2, "retry_reason": "timeout"}
    headers = build_raw_headers(envelope=envelope, received_at=RECEIVED_AT)
    assert headers["retry_num"] == "2"
    assert headers["retry_reason"] == "timeout"


def test_team_id_fallback_to_payload_team() -> None:
    envelope = {"envelope_id": "e1", "payload": {"team": {"id": "TPAY"}}}
    assert build_raw_headers(envelope=envelope, received_at=RECEIVED_AT)["team_id"] == "TPAY"


def test_team_id_fallback_to_unknown() -> None:
    assert build_raw_headers(envelope={"envelope_id": "e1"}, received_at=RECEIVED_AT)["team_id"] == "unknown"


@pytest.mark.parametrize(
    ("retry_attempt", "expected"),
    [(None, "0"), (0, "0"), (3, "3"), ("4", "4"), (-1, "0"), (True, "0"), ("x", "0"), (1.5, "0")],
)
def test_retry_num_defaults(retry_attempt: Any, expected: str) -> None:
    envelope = {"envelope_id": "e1", "retry_attempt": retry_attempt}
    assert build_raw_headers(envelope=envelope, received_at=RECEIVED_AT)["retry_num"] == expected


def test_retry_reason_defaults_to_empty_string() -> None:
    envelope = {"envelope_id": "e1", "retry_reason": None}
    assert build_raw_headers(envelope=envelope, received_at=RECEIVED_AT)["retry_reason"] == ""


def test_missing_envelope_id_is_empty_string() -> None:
    assert build_raw_headers(envelope={}, received_at=RECEIVED_AT)["envelope_id"] == ""


def test_received_at_is_converted_to_utc() -> None:
    offset = datetime(2026, 1, 2, 5, 4, 5, 678901, tzinfo=timezone(timedelta(hours=2)))
    assert format_received_at(offset) == "2026-01-02T03:04:05.678901Z"


def test_received_at_requires_timezone() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        format_received_at(datetime(2026, 1, 2, 3, 4, 5))  # noqa: DTZ001


def test_received_at_rejects_tzinfo_with_none_utcoffset() -> None:
    class UnspecifiedOffsetTz(tzinfo):
        def utcoffset(self, dt: datetime | None) -> timedelta | None:
            return None

        def dst(self, dt: datetime | None) -> timedelta | None:
            return None

        def tzname(self, dt: datetime | None) -> str | None:
            return None

    with pytest.raises(ValueError, match="timezone-aware"):
        format_received_at(datetime(2026, 1, 2, 3, 4, 5, tzinfo=UnspecifiedOffsetTz()))
