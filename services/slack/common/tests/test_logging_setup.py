# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Task 1.3: structured logging never writes tokens."""

import io
import json
import logging
from collections.abc import Iterator

import pytest

from slack_common.logging_setup import configure_logging
from slack_common.testing import FAKE_APP_TOKEN, FAKE_BOT_TOKEN


@pytest.fixture
def stream() -> Iterator[io.StringIO]:
    root = logging.getLogger()
    saved_handlers, saved_level = list(root.handlers), root.level
    buffer = io.StringIO()
    configure_logging(service="test-service", level="debug", stream=buffer)
    yield buffer
    root.handlers[:] = saved_handlers
    root.setLevel(saved_level)


def _lines(stream: io.StringIO) -> list[dict[str, object]]:
    return [json.loads(line) for line in stream.getvalue().splitlines()]


def test_records_are_json_lines_with_service_and_level(stream: io.StringIO) -> None:
    logging.getLogger("slack.test").info("processed %s records", 3, extra={"partition": 2})
    (line,) = _lines(stream)
    assert line["service"] == "test-service"
    assert line["level"] == "INFO"
    assert line["logger"] == "slack.test"
    assert line["message"] == "processed 3 records"
    assert line["partition"] == 2
    assert "time" in line


def test_tokens_are_redacted_in_message_args_extras_and_exceptions(stream: io.StringIO) -> None:
    logger = logging.getLogger("slack.test")
    logger.warning("token %s and %s", FAKE_APP_TOKEN, FAKE_BOT_TOKEN, extra={"detail": FAKE_APP_TOKEN})
    try:
        raise RuntimeError(FAKE_BOT_TOKEN)
    except RuntimeError:
        logger.exception("failed with %s", FAKE_APP_TOKEN)
    output = stream.getvalue()
    assert "xapp-" not in output
    assert "xoxb-" not in output
    first, second = _lines(stream)
    assert first["message"] == "token <token> and <token>"
    assert first["detail"] == "<token>"
    assert "RuntimeError: <token>" in str(second["exception"])


def test_uris_passwords_bearer_headers_and_nested_extras_are_redacted(stream: io.StringIO) -> None:
    logger = logging.getLogger("slack.test")

    class _SecretHolder:
        def __str__(self) -> str:
            return "Bearer supersecrettoken1234"

    logger.error(
        "db failed postgresql+psycopg2://slack:hunter2@db:5432/slack "  # pragma: allowlist secret
        "password=mysecret Authorization: Bearer abcdef123456",  # pragma: allowlist secret
        extra={
            "nested": {
                "creds": "postgresql://u:pw123@host:5432/db",  # pragma: allowlist secret
                "items": [FAKE_BOT_TOKEN, "password=nestedpw"],
            },
            "obj": _SecretHolder(),
            "count": 7,
        },
    )
    output = stream.getvalue()
    for secret in (
        "hunter2",
        "mysecret",
        "abcdef123456",  # pragma: allowlist secret
        "pw123",
        "nestedpw",
        "supersecrettoken1234",
        FAKE_BOT_TOKEN,
    ):
        assert secret not in output
    (line,) = _lines(stream)
    assert line["count"] == 7
    assert isinstance(line["nested"], dict)


def test_reconfiguring_replaces_the_handler(stream: io.StringIO) -> None:
    other = io.StringIO()
    configure_logging(service="again", stream=other)
    logging.getLogger("x").warning("hello")
    assert stream.getvalue() == ""
    assert json.loads(other.getvalue())["service"] == "again"


def test_default_stream_is_stderr(capsys: pytest.CaptureFixture[str]) -> None:
    root = logging.getLogger()
    saved_handlers, saved_level = list(root.handlers), root.level
    try:
        configure_logging(service="svc")
        logging.getLogger("x").error("to stderr")
        assert "to stderr" in capsys.readouterr().err
    finally:
        root.handlers[:] = saved_handlers
        root.setLevel(saved_level)
