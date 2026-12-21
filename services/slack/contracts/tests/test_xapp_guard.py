# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Task 2.1: the ``xapp-`` configuration guard for the router and the answerer."""

import os
from pathlib import Path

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


def test_bytes_and_bytearray_values_are_scanned() -> None:
    assert find_app_token_keys(
        {"raw": FAKE_APP_TOKEN.encode(), "buf": bytearray(FAKE_APP_TOKEN.encode()), "text": b"plain"}
    ) == ["buf", "raw"]


def test_sets_and_frozensets_are_scanned() -> None:
    config = {
        "mutable": {"ok", FAKE_APP_TOKEN},
        "frozen": frozenset({"ok", FAKE_APP_TOKEN, " " + FAKE_APP_TOKEN}),
        "clean": {"xoxb-123"},
    }
    assert find_app_token_keys(config) == ["frozen", "mutable"]


def test_file_secret_keys_are_scanned(tmp_path: Path) -> None:
    secret = tmp_path / "secret"
    secret.write_text(f"  {FAKE_APP_TOKEN}\n", encoding="utf-8")
    clean = tmp_path / "clean"
    clean.write_text("xoxb-not-an-app-token\n", encoding="utf-8")
    subdir = tmp_path / "dir"
    subdir.mkdir()

    config = {
        "SLACK_APP_TOKEN_FILE": str(secret),
        "nested": {"app_token_file": secret},
        "CLEAN_FILE": str(clean),
        "MISSING_FILE": str(tmp_path / "missing"),
        "DIR_FILE": str(subdir),
        "NULL_FILE": "bad\x00path",
        "NON_FILE_KEY": str(secret),
    }
    assert find_app_token_keys(config) == ["SLACK_APP_TOKEN_FILE", "nested.app_token_file"]
    with pytest.raises(AppTokenConfiguredError) as excinfo:
        assert_no_app_token(config)
    assert FAKE_APP_TOKEN not in str(excinfo.value)


def test_fifo_file_secret_does_not_block(tmp_path: Path) -> None:
    if not hasattr(os, "mkfifo"):  # pragma: no cover - non-POSIX only
        pytest.skip("os.mkfifo is not available on this platform")
    fifo = tmp_path / "token.fifo"
    os.mkfifo(fifo)
    assert find_app_token_keys({"SLACK_APP_TOKEN_FILE": str(fifo)}) == []


def test_prefix_inside_a_value_is_not_a_token() -> None:
    assert find_app_token_keys({"note": "not an " + FAKE_APP_TOKEN}) == []


def test_defaults_to_the_process_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in find_app_token_keys(os.environ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.delenv("SLACK_APP_TOKEN", raising=False)
    assert_no_app_token()
    monkeypatch.setenv("SLACK_APP_TOKEN", FAKE_APP_TOKEN)
    with pytest.raises(AppTokenConfiguredError) as excinfo:
        assert_no_app_token()
    assert FAKE_APP_TOKEN not in str(excinfo.value)
