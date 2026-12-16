# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Task 2.1: the ``xapp-`` configuration guard for the router and the answerer."""

import pytest

from slack_kafka_contracts import AppTokenConfiguredError, assert_no_app_token, find_app_token_keys

from .conftest import FAKE_APP_TOKEN


def test_raises_without_echoing_the_token() -> None:
    config = {"KAFKA_INPUT_TOPIC": "docpipe.input", "SLACK_APP_TOKEN": FAKE_APP_TOKEN}
    with pytest.raises(AppTokenConfiguredError) as excinfo:
        assert_no_app_token(config)
    message = str(excinfo.value)
    assert "SLACK_APP_TOKEN" in message
    assert FAKE_APP_TOKEN not in message
    assert "xapp-" not in message
    assert FAKE_APP_TOKEN not in repr(excinfo.value)


def test_passes_on_configuration_without_the_prefix() -> None:
    assert_no_app_token({"SLACK_BOT_TOKEN": "xoxb-not-an-app-token", "KAFKA_INPUT_TOPIC": "docpipe.input", "N": 3})


def test_empty_configuration_passes() -> None:
    assert_no_app_token({})


def test_nested_values_are_scanned_and_reported_by_path() -> None:
    config = {"slack": {"tokens": ["ok", FAKE_APP_TOKEN]}, "other": {"k": " " + FAKE_APP_TOKEN}}
    assert find_app_token_keys(config) == ["other.k", "slack.tokens[1]"]
    with pytest.raises(AppTokenConfiguredError, match=r"other\.k, slack\.tokens\[1\]"):
        assert_no_app_token(config)


def test_bytes_values_are_scanned() -> None:
    assert find_app_token_keys({"raw": FAKE_APP_TOKEN.encode(), "text": b"plain"}) == ["raw"]


def test_prefix_inside_a_value_is_not_a_token() -> None:
    assert find_app_token_keys({"note": "not an " + FAKE_APP_TOKEN}) == []


def test_defaults_to_the_process_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SLACK_APP_TOKEN", raising=False)
    assert_no_app_token()
    monkeypatch.setenv("SLACK_APP_TOKEN", FAKE_APP_TOKEN)
    with pytest.raises(AppTokenConfiguredError) as excinfo:
        assert_no_app_token()
    assert FAKE_APP_TOKEN not in str(excinfo.value)
