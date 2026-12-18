# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Task 2.2: the pre-exec guard script that wraps the ingest worker."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from .conftest import FAKE_APP_TOKEN, GUARD_SCRIPT

WORKER = [sys.executable, "-c", "print('worker-started')"]


def _run(
    *args: str, extra_env: dict[str, str] | None = None, drop_env: tuple[str, ...] = ()
) -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items() if key not in drop_env and not value.startswith("xapp-")}
    env.update(extra_env or {})
    return subprocess.run(
        [sys.executable, str(GUARD_SCRIPT), *args], capture_output=True, text=True, env=env, check=False
    )


def test_starts_the_worker_without_a_token() -> None:
    result = _run("--", *WORKER)
    assert result.returncode == 0, result.stderr
    assert "worker-started" in result.stdout


def test_command_without_double_dash_is_also_accepted() -> None:
    assert "worker-started" in _run(*WORKER).stdout


def test_refuses_an_environment_with_an_app_token() -> None:
    result = _run("--", *WORKER, extra_env={"SLACK_APP_TOKEN": FAKE_APP_TOKEN})
    assert result.returncode == 78
    assert "worker-started" not in result.stdout


def test_refusal_names_the_variable_but_never_the_value() -> None:
    result = _run("--", *WORKER, extra_env={"SLACK_APP_TOKEN": FAKE_APP_TOKEN})
    assert "SLACK_APP_TOKEN" in result.stderr
    assert FAKE_APP_TOKEN not in result.stderr + result.stdout
    assert "xapp-" not in result.stderr + result.stdout


def test_refuses_any_variable_name_holding_the_token() -> None:
    result = _run("--", *WORKER, extra_env={"INNOCENT_LOOKING": "  " + FAKE_APP_TOKEN})
    assert result.returncode == 78
    assert "INNOCENT_LOOKING" in result.stderr


def test_refuses_a_command_argument_with_the_token() -> None:
    result = _run("--", sys.executable, "-c", "print(1)", FAKE_APP_TOKEN)
    assert result.returncode == 78
    assert "argument 4" in result.stderr
    assert FAKE_APP_TOKEN not in result.stderr


def test_refuses_a_file_secret_holding_the_token(tmp_path: Path) -> None:
    secret = tmp_path / "token"
    secret.write_text(FAKE_APP_TOKEN + "\n", encoding="utf-8")
    result = _run("--", *WORKER, extra_env={"SLACK_APP_TOKEN_FILE": str(secret)})
    assert result.returncode == 78
    assert "SLACK_APP_TOKEN_FILE" in result.stderr
    assert FAKE_APP_TOKEN not in result.stderr


def test_unreadable_or_clean_file_secret_is_allowed(tmp_path: Path) -> None:
    clean = tmp_path / "bot"
    clean.write_text("xoxb-not-an-app-token", encoding="utf-8")
    result = _run("--", *WORKER, extra_env={"SLACK_BOT_TOKEN_FILE": str(clean), "MISSING_FILE": str(tmp_path / "nope")})
    assert result.returncode == 0, result.stderr


def test_other_slack_tokens_are_not_blocked() -> None:
    assert _run("--", *WORKER, extra_env={"SLACK_BOT_TOKEN": "xoxb-1-2-3"}).returncode == 0


def test_requires_a_command() -> None:
    assert _run().returncode == 64
    assert _run("--").returncode == 64


def test_worker_exit_status_is_preserved() -> None:
    result = _run("--", sys.executable, "-c", "raise SystemExit(3)")
    assert result.returncode == 3


@pytest.mark.parametrize("value", ["xapp-", "xapp-x"])
def test_prefix_alone_is_enough_to_refuse(value: str) -> None:
    assert _run("--", *WORKER, extra_env={"ANY": value}).returncode == 78
