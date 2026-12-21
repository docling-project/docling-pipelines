# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Task 1.4 (shared part): the guard exits with 78 and never echoes the token."""

import logging

import pytest

from slack_common.startup import EXIT_APP_TOKEN_CONFIGURED, guard_against_app_token
from slack_common.testing import FAKE_APP_TOKEN


def test_clean_configuration_passes(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        guard_against_app_token(service="slack-router", config={"SLACK_BOT_TOKEN": "xoxb-ok"})
    assert caplog.records == []


def test_app_token_in_configuration_exits_without_echoing_it(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.ERROR), pytest.raises(SystemExit) as exit_info:
        guard_against_app_token(service="slack-router", config={"SLACK_APP_TOKEN": FAKE_APP_TOKEN, "A": "b"})
    assert exit_info.value.code == EXIT_APP_TOKEN_CONFIGURED == 78
    assert "SLACK_APP_TOKEN" in caplog.text
    assert "slack-router refuses to start" in caplog.text
    assert FAKE_APP_TOKEN not in caplog.text
    assert FAKE_APP_TOKEN not in str(exit_info.value)


def test_default_configuration_is_the_process_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SLACK_APP_TOKEN", FAKE_APP_TOKEN)
    with pytest.raises(SystemExit):
        guard_against_app_token(service="slack-answerer")
